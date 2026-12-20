import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_admin
from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.db.session import get_session
from app.models.daraz import DarazOrder
from app.models.enums import (
    ColorMatchMode,
    LedgerEntryType,
    MatchingReviewReason,
    MatchingReviewStatus,
)
from app.models.finance import LedgerEntry, OrderItemAllocation
from app.models.inventory import InventoryItem
from app.models.matching import MatchingReview
from app.models.operations import AppUser
from app.models.vendor import Vendor
from app.schemas.finance import (
    AllocationCreate,
    AllocationReverse,
    ConfirmMatchRequest,
    LedgerReverse,
    ManualLedgerEntry,
    VendorCreate,
    VendorUpdate,
)
from app.services.audit import record_audit
from app.services.finance import allocation as alloc
from app.services.finance import ledger
from app.services.matching.service import _open_or_update_review, confirm_review

router = APIRouter(tags=["finance"], dependencies=[Depends(require_admin)])
Session = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[AppUser, Depends(require_admin)]


def allocation_out(a: OrderItemAllocation, vendor: Vendor | None = None) -> dict[str, Any]:
    v = vendor or a.vendor
    return {
        "id": a.id,
        "order_id": a.order_id,
        "order_item_id": a.order_item_id,
        "kind": a.kind.value,
        "inventory_item_id": a.inventory_item_id,
        "vendor": {"id": v.id, "code": v.code, "name": v.name, "is_personal": v.is_personal},
        "qty": a.qty,
        "unit_vendor_price": a.unit_vendor_price,
        "payable_amount": a.payable_amount,
        "currency": a.currency,
        "is_personal": a.is_personal,
        "status": a.status.value,
        "reversal_type": a.reversal_type.value if a.reversal_type else None,
        "reversal_reason": a.reversal_reason,
        "reversed_by": a.reversed_by,
        "reversed_at": a.reversed_at,
        "note": a.note,
        "snapshot": a.product_snapshot,
        "created_by": a.created_by,
        "created_at": a.created_at,
    }


def entry_out(e: LedgerEntry, vendor: Vendor | None = None) -> dict[str, Any]:
    v = vendor or e.vendor
    return {
        "id": e.id,
        "vendor": {"id": v.id, "code": v.code, "name": v.name},
        "entry_type": e.entry_type.value,
        "amount": e.amount,
        "currency": e.currency,
        "effective_date": e.effective_date,
        "description": e.description,
        "reference": e.reference,
        "allocation_id": e.allocation_id,
        "order_id": e.order_id,
        "order_item_id": e.order_item_id,
        "sourcing_request_id": e.sourcing_request_id,
        "reverses_entry_id": e.reverses_entry_id,
        "created_by": e.created_by,
        "created_at": e.created_at,
    }


# ---------------------------------------------------------------- allocations
@router.get("/order-items/{order_item_id}/allocation-options")
async def allocation_options(order_item_id: UUID, session: Session) -> dict[str, Any]:
    return await alloc.build_options(session, order_item_id)


@router.get("/order-items/{order_item_id}/allocations")
async def list_item_allocations(order_item_id: UUID, session: Session) -> list[dict[str, Any]]:
    rows = (
        await session.scalars(
            select(OrderItemAllocation)
            .where(OrderItemAllocation.order_item_id == order_item_id)
            .order_by(OrderItemAllocation.created_at)
        )
    ).all()
    vendors = {v.id: v for v in (await session.scalars(select(Vendor))).all()}
    return [allocation_out(a, vendors[a.vendor_id]) for a in rows]


@router.post("/allocations/confirm-match")
async def confirm_match(
    body: ConfirmMatchRequest, session: Session, admin: Admin
) -> dict[str, Any]:
    """Admin confirms 'this Daraz product == this inventory row' for that row's source.

    Reuses the Matching Review pipeline so validation, audit and learning stay identical.
    """
    order_item = await alloc.load_order_item(session, body.order_item_id)
    item = await session.get(InventoryItem, body.inventory_item_id)
    if item is None:
        raise NotFoundError("Inventory item not found")
    review = await session.scalar(
        select(MatchingReview).where(
            MatchingReview.order_item_id == order_item.id,
            MatchingReview.status == MatchingReviewStatus.OPEN,
        )
    )
    if review is None:
        review = await _open_or_update_review(
            session, order_item, MatchingReviewReason.SOURCE_UNSPECIFIED, []
        )
        await session.commit()
    _, mapping = await confirm_review(
        session,
        review.id,
        inventory_item_id=item.id,
        inventory_source_id=item.source_id,
        color_match_mode=ColorMatchMode.EXACT,
        actor_id=admin.username,
        reason="Confirmed from the allocation screen",
    )
    return {"mapping_id": mapping.id if mapping else None, "confirmed": mapping is not None}


@router.post("/allocations", status_code=201)
async def create_allocation(
    body: AllocationCreate, session: Session, admin: Admin
) -> dict[str, Any]:
    allocation, created = await alloc.create_inventory_allocation(
        session,
        order_item_id=body.order_item_id,
        inventory_item_id=body.inventory_item_id,
        vendor_id=body.vendor_id,
        qty=body.qty,
        actor=admin.username,
        idempotency_key=(f"alloc:{body.client_request_id}" if body.client_request_id else None),
        note=body.note,
    )
    await session.commit()
    vendor = await session.get(Vendor, allocation.vendor_id)
    return {**allocation_out(allocation, vendor), "created": created}


@router.post("/allocations/{allocation_id}/reverse")
async def reverse_allocation(
    allocation_id: UUID, body: AllocationReverse, session: Session, admin: Admin
) -> dict[str, Any]:
    allocation = await alloc.reverse_allocation(
        session,
        allocation_id,
        reversal_type=body.reversal_type,
        reason=body.reason,
        actor=admin.username,
    )
    await session.commit()
    vendor = await session.get(Vendor, allocation.vendor_id)
    return allocation_out(allocation, vendor)


@router.get("/orders/{order_id}/financials")
async def order_financials(order_id: UUID, session: Session) -> dict[str, Any]:
    order = await session.get(DarazOrder, order_id)
    if order is None:
        raise NotFoundError("Order not found")
    vendors = {v.id: v for v in (await session.scalars(select(Vendor))).all()}
    allocations = (
        await session.scalars(
            select(OrderItemAllocation)
            .where(OrderItemAllocation.order_id == order_id)
            .order_by(OrderItemAllocation.created_at)
        )
    ).all()
    entries = (
        await session.scalars(
            select(LedgerEntry)
            .where(LedgerEntry.order_id == order_id)
            .order_by(LedgerEntry.created_at)
        )
    ).all()
    by_vendor: dict[UUID, Decimal] = {}
    for e in entries:
        by_vendor[e.vendor_id] = by_vendor.get(e.vendor_id, Decimal("0")) + e.amount
    return {
        "order_id": order_id,
        "allocations": [allocation_out(a, vendors[a.vendor_id]) for a in allocations],
        "ledger_entries": [entry_out(e, vendors[e.vendor_id]) for e in entries],
        "net_payable_by_vendor": [
            {"vendor_id": vid, "code": vendors[vid].code, "name": vendors[vid].name, "net": net}
            for vid, net in by_vendor.items()
        ],
        "net_payable_total": sum(by_vendor.values(), Decimal("0.00")),
    }


# -------------------------------------------------------------------- vendors
def _balance_out(b: ledger.VendorBalance) -> dict[str, Any]:
    return {
        "id": b.vendor_id,
        "code": b.code,
        "name": b.name,
        "is_personal": b.is_personal,
        "kind": "personal" if b.is_personal else "external",
        "active": b.active,
        "accrued_total": b.payable_total,
        "paid_total": b.paid_total,
        "adjustments_total": b.adjustments_total,
        "balance": b.balance,
        "entry_count": b.entry_count,
        "last_entry_at": b.last_entry_at,
    }


@router.get("/vendors")
async def list_vendors(session: Session) -> list[dict[str, Any]]:
    return [_balance_out(b) for b in await ledger.vendor_balances(session)]


@router.post("/vendors", status_code=201)
async def create_vendor(body: VendorCreate, session: Session, admin: Admin) -> dict[str, Any]:
    base = re.sub(r"[^A-Z0-9]+", "_", body.name.upper()).strip("_")[:24] or "VENDOR"
    code, n = base, 1
    while await session.scalar(select(Vendor.id).where(Vendor.code == code)):
        n += 1
        code = f"{base}_{n}"
    vendor = Vendor(code=code, name=body.name, is_personal=False, active=True, notes=body.notes)
    session.add(vendor)
    await session.flush()
    record_audit(
        session,
        action="vendor.created",
        entity_type="vendor",
        entity_id=str(vendor.id),
        actor=admin.username,
        after_state={"code": code, "name": body.name},
    )
    await session.commit()
    return {"id": vendor.id, "code": vendor.code, "name": vendor.name, "is_personal": False}


@router.post("/vendors/{vendor_id}/update")
async def update_vendor(
    vendor_id: UUID, body: VendorUpdate, session: Session, admin: Admin
) -> dict[str, Any]:
    vendor = await session.get(Vendor, vendor_id)
    if vendor is None:
        raise NotFoundError("Vendor not found")
    before = {"name": vendor.name, "active": vendor.active, "notes": vendor.notes}
    if body.name is not None:
        vendor.name = body.name
    if body.active is not None:
        vendor.active = body.active
    if body.notes is not None:
        vendor.notes = body.notes
    record_audit(
        session,
        action="vendor.updated",
        entity_type="vendor",
        entity_id=str(vendor.id),
        actor=admin.username,
        before_state=before,
        after_state={"name": vendor.name, "active": vendor.active, "notes": vendor.notes},
    )
    await session.commit()
    return {"id": vendor.id, "code": vendor.code, "name": vendor.name, "active": vendor.active}


@router.get("/vendors/{vendor_id}/statement")
async def vendor_statement(
    vendor_id: UUID,
    session: Session,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    vendor = await session.get(Vendor, vendor_id)
    if vendor is None:
        raise NotFoundError("Vendor not found")
    order = (LedgerEntry.effective_date, LedgerEntry.created_at, LedgerEntry.id)
    filters = [LedgerEntry.vendor_id == vendor_id]
    if date_from:
        filters.append(LedgerEntry.effective_date >= date_from)
    if date_to:
        filters.append(LedgerEntry.effective_date <= date_to)
    total = await session.scalar(select(func.count()).select_from(LedgerEntry).where(*filters))
    # Opening balance = everything before the first row of this page (transparent running sum).
    page_ids = (
        await session.execute(
            select(LedgerEntry.effective_date, LedgerEntry.created_at, LedgerEntry.id)
            .where(*filters)
            .order_by(*order)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    rows = (
        await session.scalars(
            select(LedgerEntry).where(LedgerEntry.id.in_([r[2] for r in page_ids])).order_by(*order)
        )
    ).all()
    opening = Decimal("0.00")
    if offset:
        prior = select(LedgerEntry.amount).where(*filters).order_by(*order).limit(offset).subquery()
        opening = Decimal(
            await session.scalar(select(func.coalesce(func.sum(prior.c.amount), 0))) or 0
        )
    elif date_from:
        opening = Decimal(
            await session.scalar(
                select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(
                    LedgerEntry.vendor_id == vendor_id, LedgerEntry.effective_date < date_from
                )
            )
        )
    if offset and date_from:
        opening += Decimal(
            await session.scalar(
                select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(
                    LedgerEntry.vendor_id == vendor_id, LedgerEntry.effective_date < date_from
                )
            )
        )
    running = opening
    out = []
    for e in rows:
        running += e.amount
        out.append({**entry_out(e, vendor), "running_balance": running})
    balance = next(b for b in await ledger.vendor_balances(session) if b.vendor_id == vendor_id)
    return {
        "vendor": _balance_out(balance),
        "opening_balance": opening,
        "entries": out,
        "total": total,
        "limit": limit,
        "offset": offset,
    }


# --------------------------------------------------------------------- ledger
@router.get("/ledger/entries")
async def list_entries(
    session: Session,
    vendor_id: UUID | None = None,
    entry_type: LedgerEntryType | None = None,
    order_id: UUID | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    filters = []
    if vendor_id:
        filters.append(LedgerEntry.vendor_id == vendor_id)
    if entry_type:
        filters.append(LedgerEntry.entry_type == entry_type)
    if order_id:
        filters.append(LedgerEntry.order_id == order_id)
    if q:
        like = f"%{q.strip()}%"
        filters.append(or_(LedgerEntry.description.ilike(like), LedgerEntry.reference.ilike(like)))
    total = await session.scalar(select(func.count()).select_from(LedgerEntry).where(*filters))
    rows = (
        await session.scalars(
            select(LedgerEntry)
            .where(*filters)
            .order_by(LedgerEntry.created_at.desc(), LedgerEntry.id)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    vendors = {v.id: v for v in (await session.scalars(select(Vendor))).all()}
    reversed_ids = set(
        (
            await session.scalars(
                select(LedgerEntry.reverses_entry_id).where(
                    LedgerEntry.reverses_entry_id.in_([r.id for r in rows])
                )
            )
        ).all()
    )
    return {
        "total": total,
        "items": [
            {**entry_out(e, vendors[e.vendor_id]), "is_reversed": e.id in reversed_ids}
            for e in rows
        ],
    }


@router.post("/ledger/entries", status_code=201)
async def post_manual_entry(
    body: ManualLedgerEntry, session: Session, admin: Admin
) -> dict[str, Any]:
    entry_type = LedgerEntryType(body.entry_type)
    if entry_type is LedgerEntryType.CORRECTION:
        if body.direction is None:
            raise ValidationError("A correction needs a direction (increase or decrease)")
        sign = 1 if body.direction == "increase" else -1
    else:
        if body.direction is not None:
            raise ValidationError("Direction is only used for corrections")
        sign = 1 if entry_type in ledger.POSITIVE_TYPES else -1
    entry, created = await ledger.post_entry(
        session,
        vendor_id=body.vendor_id,
        entry_type=entry_type,
        amount=body.amount * sign,
        description=body.description,
        actor=admin.username,
        effective_date=body.effective_date,
        reference=body.reference,
        idempotency_key=(f"manual:{body.client_request_id}" if body.client_request_id else None),
    )
    await session.commit()
    vendor = await session.get(Vendor, entry.vendor_id)
    return {**entry_out(entry, vendor), "created": created}


@router.post("/ledger/entries/{entry_id}/reverse")
async def reverse_entry(
    entry_id: UUID, body: LedgerReverse, session: Session, admin: Admin
) -> dict[str, Any]:
    entry, _ = await ledger.reverse_entry(
        session, entry_id, actor=admin.username, reason=body.reason
    )
    await session.commit()
    vendor = await session.get(Vendor, entry.vendor_id)
    return entry_out(entry, vendor)


@router.get("/ledger/summary")
async def ledger_summary(session: Session) -> dict[str, Any]:
    balances = await ledger.vendor_balances(session)
    external = [b for b in balances if not b.is_personal]
    sourcing = await session.scalar(
        select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(
            LedgerEntry.entry_type == LedgerEntryType.SOURCING_EXPENSE
        )
    )
    return {
        "total_payable": sum((b.balance for b in external), Decimal("0.00")),
        "total_accrued": sum((b.payable_total for b in external), Decimal("0.00")),
        "total_paid": sum((b.paid_total for b in external), Decimal("0.00")),
        "sourcing_expenses": Decimal(sourcing or 0),
        "vendors": [_balance_out(b) for b in balances],
    }


_ = ConflictError
