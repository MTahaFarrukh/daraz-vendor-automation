"""Manual sourcing workflow: request -> (optional WhatsApp) -> record quotes -> decide."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.models.daraz import DarazOrder
from app.models.enums import (
    ColorExtractionStatus,
    SourcingResponseChannel,
    SourcingStatus,
)
from app.models.sourcing import SourcingRequest, SourcingResponse
from app.models.vendor import Vendor
from app.services.audit import record_audit
from app.services.finance import allocation as alloc
from app.services.finance import ledger

ACTIVE_STATUSES = (
    SourcingStatus.DRAFT,
    SourcingStatus.AWAITING_RESPONSE,
    SourcingStatus.QUOTED,
)


async def get_request(
    session: AsyncSession, request_id: UUID, *, lock: bool = False
) -> SourcingRequest:
    stmt = (
        select(SourcingRequest)
        .where(SourcingRequest.id == request_id)
        .options(
            selectinload(SourcingRequest.responses).selectinload(SourcingResponse.vendor),
            selectinload(SourcingRequest.chosen_vendor),
        )
    )
    if lock:
        stmt = stmt.with_for_update(of=SourcingRequest)
    req = await session.scalar(stmt)
    if req is None:
        raise NotFoundError("Sourcing request not found")
    return req


async def create_request(
    session: AsyncSession,
    *,
    order_item_id: UUID,
    qty_required: int,
    notes: str | None,
    actor: str,
) -> SourcingRequest:
    order_item = await alloc.load_order_item(session, order_item_id, lock=True)
    if (
        order_item.color_extraction_status is not ColorExtractionStatus.PRESENT
        or not order_item.color_family_raw
    ):
        raise ValidationError(
            "Color Family is missing or ambiguous. Resolve it in Matching Review first; "
            "a sourcing request must never guess a color."
        )
    remaining = order_item.qty - await alloc.allocated_qty(session, order_item.id)
    if qty_required <= 0 or qty_required > remaining:
        raise ValidationError(
            f"Quantity must be between 1 and {remaining} (the unallocated quantity)"
        )
    order = await session.get(DarazOrder, order_item.order_id)
    assert order is not None

    # Record what we knew about stock at request time (informational, never authoritative).
    options = await alloc.build_options(session, order_item.id)
    shortage = [
        {
            "inventory_item": c["name"],
            "source": c["source_key"],
            "vendor": p["vendor_code"],
            "personal": p["is_personal"],
            "available": p["available_qty"],
        }
        for c in options["candidates"]
        if c["match_confirmed"]
        for p in c["pools"]
    ][:12]
    req = SourcingRequest(
        order_id=order.id,
        order_item_id=order_item.id,
        qty_required=qty_required,
        status=SourcingStatus.DRAFT,
        product_snapshot={
            "title": order_item.title,
            "color_family_raw": order_item.color_family_raw,
            "variation_key": order_item.variation_key,
            "seller_sku": order_item.seller_sku,
            "platform_order_id": order.platform_order_id,
            "order_number": order.order_number,
        },
        shortage_context={"checked_at": datetime.now(UTC).isoformat(), "pools": shortage},
        notes=(notes or "").strip() or None,
        created_by=actor,
    )
    try:
        async with session.begin_nested():
            session.add(req)
            await session.flush()
    except IntegrityError as exc:
        raise ConflictError(
            "This order item already has an active sourcing request"
        ) from exc
    record_audit(
        session,
        action="sourcing.request_created",
        entity_type="sourcing_request",
        entity_id=str(req.id),
        actor=actor,
        after_state={"order_item_id": str(order_item.id), "qty": qty_required},
    )
    return req


async def record_response(
    session: AsyncSession,
    request_id: UUID,
    *,
    vendor_id: UUID | None,
    vendor_label: str | None,
    available_qty: int,
    unit_vendor_price: Decimal | None,
    channel: SourcingResponseChannel,
    raw_text: str | None,
    note: str | None,
    actor: str,
) -> SourcingResponse:
    req = await get_request(session, request_id, lock=True)
    if req.status not in ACTIVE_STATUSES:
        raise ConflictError(f"This request is {req.status.value}; responses can no longer be added")
    label = (vendor_label or "").strip()
    if vendor_id is not None:
        vendor = await session.get(Vendor, vendor_id)
        if vendor is None:
            raise NotFoundError("Vendor not found")
        if vendor.is_personal:
            raise ValidationError("Personal inventory cannot quote as an external vendor")
        label = label or vendor.name
    if not label:
        raise ValidationError("Choose a vendor or enter who replied")
    if available_qty < 0:
        raise ValidationError("Available quantity cannot be negative")
    if unit_vendor_price is not None:
        unit_vendor_price = ledger.to_money(unit_vendor_price)
        if unit_vendor_price <= 0:
            raise ValidationError("Vendor price must be greater than zero")
    response = SourcingResponse(
        request_id=req.id,
        vendor_id=vendor_id,
        vendor_label=label[:160],
        available_qty=available_qty,
        unit_vendor_price=unit_vendor_price,
        channel=channel,
        raw_text=(raw_text or "").strip()[:4000] or None,
        note=(note or "").strip() or None,
        recorded_by=actor,
    )
    session.add(response)
    if req.status in (SourcingStatus.DRAFT, SourcingStatus.AWAITING_RESPONSE):
        req.status = SourcingStatus.QUOTED
    await session.flush()
    record_audit(
        session,
        action="sourcing.response_recorded",
        entity_type="sourcing_request",
        entity_id=str(req.id),
        actor=actor,
        after_state={
            "vendor": label,
            "available_qty": available_qty,
            "price": str(unit_vendor_price) if unit_vendor_price is not None else None,
        },
    )
    return response


async def decide(
    session: AsyncSession,
    request_id: UUID,
    *,
    vendor_id: UUID,
    qty: int,
    unit_vendor_price: Decimal,
    note: str | None,
    actor: str,
) -> tuple[SourcingRequest, Any]:
    """Final decision: allocates from the chosen external vendor and books the expense."""
    req = await get_request(session, request_id, lock=True)
    if req.status is SourcingStatus.DECIDED:
        raise ConflictError("A decision was already recorded for this request")
    if req.status is SourcingStatus.CANCELLED:
        raise ConflictError("This request was cancelled")
    if qty <= 0 or qty > req.qty_required:
        raise ValidationError(f"Quantity must be between 1 and {req.qty_required}")
    allocation = await alloc.create_sourced_allocation(
        session,
        order_item_id=req.order_item_id,
        vendor_id=vendor_id,
        qty=qty,
        unit_price=unit_vendor_price,
        sourcing_request_id=req.id,
        actor=actor,
        note=note,
    )
    req.status = SourcingStatus.DECIDED
    req.chosen_vendor_id = vendor_id
    req.chosen_qty = qty
    req.chosen_unit_price = ledger.to_money(unit_vendor_price)
    req.decision_note = (note or "").strip() or None
    req.decided_by = actor
    req.decided_at = datetime.now(UTC)
    await session.flush()
    record_audit(
        session,
        action="sourcing.decided",
        entity_type="sourcing_request",
        entity_id=str(req.id),
        actor=actor,
        after_state={"vendor_id": str(vendor_id), "qty": qty, "price": str(unit_vendor_price)},
    )
    return req, allocation


async def cancel(session: AsyncSession, request_id: UUID, *, actor: str, reason: str) -> SourcingRequest:
    req = await get_request(session, request_id, lock=True)
    if req.status not in ACTIVE_STATUSES:
        raise ConflictError(f"A {req.status.value} request cannot be cancelled")
    if not reason.strip():
        raise ValidationError("A reason is required")
    req.status = SourcingStatus.CANCELLED
    req.decision_note = reason.strip()
    req.decided_by = actor
    req.decided_at = datetime.now(UTC)
    await session.flush()
    record_audit(
        session,
        action="sourcing.cancelled",
        entity_type="sourcing_request",
        entity_id=str(req.id),
        actor=actor,
        after_state={"reason": reason.strip()},
    )
    return req
