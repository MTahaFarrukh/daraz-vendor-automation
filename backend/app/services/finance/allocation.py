"""Admin-confirmed stock allocation with price snapshots, row locking and ledger posting."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.models.daraz import DarazOrder, DarazOrderItem
from app.models.enums import (
    AllocationKind,
    AllocationReversalType,
    AllocationStatus,
    ColorExtractionStatus,
    ColorMatchMode,
    IdentityStatus,
    LedgerEntryType,
    MappingStatus,
)
from app.models.finance import LedgerEntry, OrderItemAllocation
from app.models.inventory import InventoryItem, InventorySource, InventoryStockLevel
from app.models.matching import ProductMapping
from app.models.vendor import Vendor
from app.services.audit import record_audit
from app.services.finance import ledger
from app.services.finance.stock import (
    StockPool,
    build_pools,
    compute_numbers,
    ensure_pool_state,
    load_item_with_stock,
    reserved_by_item,
)
from app.services.matching.candidates import has_variation_conflicts, variation_compatible
from app.services.matching.identity import build_daraz_identity_key

SYSTEM_REVERSAL_TYPES = {
    AllocationReversalType.CANCELLATION: LedgerEntryType.CANCELLATION_CREDIT,
    AllocationReversalType.RETURN: LedgerEntryType.RETURN_CREDIT,
    AllocationReversalType.ADMIN_CORRECTION: LedgerEntryType.REVERSAL,
}


def _s(value: Any) -> Any:
    if isinstance(value, Decimal | UUID):
        return str(value)
    return value


async def allocated_qty(session: AsyncSession, order_item_id: UUID) -> int:
    total = await session.scalar(
        select(func.coalesce(func.sum(OrderItemAllocation.qty), 0)).where(
            OrderItemAllocation.order_item_id == order_item_id,
            OrderItemAllocation.status == AllocationStatus.CONFIRMED,
        )
    )
    return int(total or 0)


async def load_active_inventory(session: AsyncSession) -> list[InventoryItem]:
    stmt = (
        select(InventoryItem)
        .options(
            selectinload(InventoryItem.aliases),
            selectinload(InventoryItem.source),
            selectinload(InventoryItem.owner),
            selectinload(InventoryItem.stock_levels).selectinload(InventoryStockLevel.owner),
        )
        .where(
            InventoryItem.active.is_(True),
            InventoryItem.source.has(InventorySource.active.is_(True)),
        )
    )
    return list((await session.scalars(stmt)).all())


async def confirmed_mapping_for(
    session: AsyncSession, order_item: DarazOrderItem, source_id: UUID
) -> ProductMapping | None:
    identity_key = build_daraz_identity_key(order_item.title, order_item.variation_key)
    return await session.scalar(
        select(ProductMapping).where(
            ProductMapping.channel_id == order_item.channel_id,
            ProductMapping.inventory_source_id == source_id,
            ProductMapping.identity_key == identity_key,
            ProductMapping.status == MappingStatus.CONFIRMED,
        )
    )


@dataclass
class PoolEvaluation:
    pool: StockPool
    blockers: list[str] = field(default_factory=list)
    unit_vendor_price: Decimal | None = None
    payable_amount: Decimal = Decimal("0.00")
    will_create_payable: bool = False

    @property
    def eligible(self) -> bool:
        return not self.blockers


def evaluate_pool(
    *,
    order_item: DarazOrderItem,
    item: InventoryItem,
    pool: StockPool,
    mapping: ProductMapping | None,
    qty: int,
    remaining: int,
) -> PoolEvaluation:
    """Single source of truth for "can this much be taken from this pool?"."""
    ev = PoolEvaluation(pool=pool)
    if has_variation_conflicts(order_item.variation) or not variation_compatible(order_item, item):
        ev.blockers.append(
            "Variation attributes conflict. Verify the exact variation before allocating."
        )
    if order_item.color_extraction_status is not ColorExtractionStatus.PRESENT or not (
        order_item.color_family_normalized
    ):
        ev.blockers.append(
            "Daraz Color Family is missing or ambiguous; resolve it in Matching Review first"
        )
    if not item.active:
        ev.blockers.append("Inventory row is inactive")
    if item.identity_status is not IdentityStatus.NORMAL:
        ev.blockers.append("Duplicate/unresolved inventory identity; resolve before allocating")
    if mapping is None:
        ev.blockers.append(
            "No confirmed match for this product in this inventory source; confirm it first"
        )
    elif mapping.inventory_item_id != item.id:
        ev.blockers.append(
            "The confirmed match for this source points to a different inventory row"
        )
    else:
        if mapping.color_family_normalized != order_item.color_family_normalized:
            ev.blockers.append("The confirmed match was made for a different Color Family")
        if (
            mapping.color_match_mode is ColorMatchMode.EXACT or item.color_values_normalized
        ) and order_item.color_family_normalized not in (item.color_values_normalized or []):
            ev.blockers.append("Daraz color is not listed on this inventory row")
    if qty > remaining:
        ev.blockers.append(f"Only {remaining} unit(s) of this order item are still unallocated")
    if qty > pool.available_qty:
        ev.blockers.append(
            f"Insufficient stock: {pool.available_qty} available "
            f"(sheet {pool.numbers.imported_qty}, confirmed {pool.numbers.accepted_qty}, "
            f"reserved {pool.numbers.outstanding_qty}, adjustments {pool.numbers.adjustment_qty:+d}), "
            f"{qty} requested"
        )
    if pool.is_personal:
        ev.will_create_payable = False
    else:
        ev.will_create_payable = True
        if item.purchase_rate is None or item.purchase_rate <= 0:
            ev.blockers.append("Vendor Price is missing or zero; no payable can be created")
        else:
            ev.unit_vendor_price = item.purchase_rate
            ev.payable_amount = (item.purchase_rate * qty).quantize(Decimal("0.01"))
    return ev


def explain_candidate(breakdown: dict[str, Any], *, color_raw: str | None) -> list[str]:
    """Human-readable reasons for a candidate, derived only from stored scoring facts."""
    reasons: list[str] = []
    if not color_raw:
        reasons.append(
            "The Daraz order has no Color Family; resolve it in Matching Review (no color is ever guessed)"
        )
    elif breakdown.get("color_exact_match"):
        reasons.append(f"Exact Color Family match ({color_raw})")
    elif breakdown.get("inventory_color_supported"):
        reasons.append(f"Daraz color '{color_raw}' is not listed on this inventory row")
    else:
        reasons.append("Inventory row lists no color, so color cannot be confirmed")
    reasons.append(
        "Variation attributes are compatible"
        if breakdown.get("variation_compatible")
        else "Variation attributes conflict with the Daraz order"
    )
    identity = breakdown.get("product_identity_confidence")
    if identity is not None:
        reasons.append(f"Product name similarity {round(float(identity) * 100)}%")
    prior = int(breakdown.get("prior_source_decisions") or 0)
    if prior:
        reasons.append(f"You previously chose this source {prior} time(s) for this product")
    if breakdown.get("duplicate_inventory_identity"):
        reasons.append("Duplicate inventory rows exist; excluded from allocation until resolved")
    if breakdown.get("payable_eligible") is False:
        reasons.append("Vendor Price missing or zero")
    return reasons


async def load_order_item(
    session: AsyncSession, order_item_id: UUID, *, lock: bool = False
) -> DarazOrderItem:
    stmt = select(DarazOrderItem).where(DarazOrderItem.id == order_item_id)
    if lock:
        stmt = stmt.with_for_update()
    order_item = await session.scalar(stmt)
    if order_item is None:
        raise NotFoundError("Order item not found")
    return order_item


def _daraz_snapshot(order: DarazOrder, order_item: DarazOrderItem) -> dict[str, Any]:
    return {
        "platform_order_id": order.platform_order_id,
        "order_number": order.order_number,
        "platform_order_item_id": order_item.platform_order_item_id,
        "title": order_item.title,
        "color_family_raw": order_item.color_family_raw,
        "color_family_normalized": order_item.color_family_normalized,
        "variation_key": order_item.variation_key,
        "seller_sku": order_item.seller_sku,
        "qty_ordered": order_item.qty,
    }


def product_changed(allocation: OrderItemAllocation, item: DarazOrderItem) -> bool:
    saved = (allocation.product_snapshot or {}).get("daraz") or {}
    return any(
        key in saved and saved[key] != getattr(item, key)
        for key in ("title", "variation_key", "seller_sku", "color_family_normalized")
    )


async def create_inventory_allocation(
    session: AsyncSession,
    *,
    order_item_id: UUID,
    inventory_item_id: UUID,
    vendor_id: UUID,
    qty: int,
    actor: str,
    idempotency_key: str | None = None,
    note: str | None = None,
) -> tuple[OrderItemAllocation, bool]:
    if qty <= 0:
        raise ValidationError("Quantity must be at least 1")
    order_item = await load_order_item(session, order_item_id, lock=True)
    if idempotency_key:
        existing = await session.scalar(
            select(OrderItemAllocation).where(
                OrderItemAllocation.idempotency_key == idempotency_key
            )
        )
        if existing is not None:
            if (
                existing.order_item_id,
                existing.inventory_item_id,
                existing.vendor_id,
                existing.qty,
            ) != (order_item_id, inventory_item_id, vendor_id, qty):
                raise ConflictError("This request ID belongs to a different allocation")
            return existing, False

    # Lock order: order item first, then inventory item (always), to avoid deadlocks.
    await session.execute(
        select(InventoryItem.id).where(InventoryItem.id == inventory_item_id).with_for_update()
    )
    item = await load_item_with_stock(session, inventory_item_id)
    if item is None:
        raise NotFoundError("Inventory item not found")
    order = await session.get(DarazOrder, order_item.order_id)
    assert order is not None

    mapping = await confirmed_mapping_for(session, order_item, item.source_id)
    first_look = next((p for p in build_pools(item, None) if p.vendor_id == vendor_id), None)
    if first_look is None:
        raise ValidationError("This inventory row has no stock listed for the selected owner")
    # Persist the pool baseline once (under the item lock), then read the live numbers.
    await ensure_pool_state(session, item, vendor_id, first_look.numbers.imported_qty)
    pools = build_pools(item, await compute_numbers(session, [item.id]))
    pool = next(p for p in pools if p.vendor_id == vendor_id)
    remaining = order_item.qty - await allocated_qty(session, order_item.id)
    ev = evaluate_pool(
        order_item=order_item, item=item, pool=pool, mapping=mapping, qty=qty, remaining=remaining
    )
    if not ev.eligible:
        raise ValidationError("; ".join(ev.blockers))

    snapshot = {
        "daraz": _daraz_snapshot(order, order_item),
        "inventory": {
            "inventory_item_id": str(item.id),
            "name": item.name,
            "source_key": item.source.key,
            "source_name": item.source.name,
            "source_row_number": item.source_row_number,
            "external_key": item.external_key,
            "variation_text_raw": item.variation_text_raw,
            "category_path": item.category_path,
        },
        "pool": {
            "vendor_code": pool.vendor_code,
            "is_personal": pool.is_personal,
            "sheet_qty": pool.sheet_qty,
            "reserved_before": pool.reserved_qty,
            "available_before": pool.available_qty,
            "breakdown_before": pool.breakdown(),
            "columns": pool.columns,
        },
        "price": {
            "basis": "Vendor Price",
            "unit_vendor_price": _s(ev.unit_vendor_price),
            "currency": item.currency,
            "snapshot_at": datetime.now(UTC).isoformat(),
        },
        "mapping_id": str(mapping.id) if mapping else None,
    }
    allocation = OrderItemAllocation(
        order_id=order.id,
        order_item_id=order_item.id,
        kind=AllocationKind.INVENTORY,
        inventory_item_id=item.id,
        inventory_source_id=item.source_id,
        vendor_id=pool.vendor_id,
        is_personal=pool.is_personal,
        qty=qty,
        unit_vendor_price=ev.unit_vendor_price,
        payable_amount=ev.payable_amount,
        currency=item.currency,
        product_snapshot=snapshot,
        status=AllocationStatus.CONFIRMED,
        idempotency_key=idempotency_key,
        note=(note or "").strip() or None,
        created_by=actor,
    )
    try:
        async with session.begin_nested():
            session.add(allocation)
            await session.flush()
    except IntegrityError as exc:
        raise ConflictError("This allocation was already submitted") from exc

    if ev.will_create_payable:
        await ledger.post_entry(
            session,
            vendor_id=pool.vendor_id,
            entry_type=LedgerEntryType.ALLOCATION_PAYABLE,
            amount=ev.payable_amount,
            description=(
                f"{qty} x {item.name}"
                f"{' / ' + order_item.color_family_raw if order_item.color_family_raw else ''}"
                f" @ {ev.unit_vendor_price} for order {order.platform_order_id}"
            ),
            actor=actor,
            allocation_id=allocation.id,
            order_id=order.id,
            order_item_id=order_item.id,
            idempotency_key=f"alloc-payable:{allocation.id}",
            audit=False,
        )
    record_audit(
        session,
        action="allocation.created",
        entity_type="order_item_allocation",
        entity_id=str(allocation.id),
        actor=actor,
        after_state={
            "order_item_id": str(order_item.id),
            "inventory_item_id": str(item.id),
            "vendor": pool.vendor_code,
            "qty": qty,
            "unit_vendor_price": _s(ev.unit_vendor_price),
            "payable_amount": _s(ev.payable_amount),
            "personal_stock": pool.is_personal,
        },
    )
    return allocation, True


async def create_sourced_allocation(
    session: AsyncSession,
    *,
    order_item_id: UUID,
    vendor_id: UUID,
    qty: int,
    unit_price: Decimal,
    sourcing_request_id: UUID,
    actor: str,
    note: str | None = None,
) -> OrderItemAllocation:
    """Fulfil an order item from a manually sourced external vendor (no inventory row)."""
    if qty <= 0:
        raise ValidationError("Quantity must be at least 1")
    unit_price = ledger.to_money(unit_price)
    if unit_price <= 0:
        raise ValidationError("A positive vendor price is required to source from a vendor")
    vendor = await ledger.get_payable_vendor(session, vendor_id)
    order_item = await load_order_item(session, order_item_id, lock=True)
    order = await session.get(DarazOrder, order_item.order_id)
    if (
        order_item.color_extraction_status != ColorExtractionStatus.PRESENT
        or has_variation_conflicts(order_item.variation)
    ):
        raise ValidationError(
            "Verify the order item's variation before confirming vendor fulfilment."
        )
    assert order is not None
    remaining = order_item.qty - await allocated_qty(session, order_item.id)
    if qty > remaining:
        raise ValidationError(f"Only {remaining} unit(s) of this order item are still unallocated")
    payable = (unit_price * qty).quantize(Decimal("0.01"))
    allocation = OrderItemAllocation(
        order_id=order.id,
        order_item_id=order_item.id,
        kind=AllocationKind.SOURCED,
        vendor_id=vendor.id,
        is_personal=False,
        qty=qty,
        unit_vendor_price=unit_price,
        payable_amount=payable,
        currency="PKR",
        product_snapshot={
            "daraz": _daraz_snapshot(order, order_item),
            "price": {
                "basis": "Manually entered vendor price (sourcing)",
                "unit_vendor_price": str(unit_price),
                "snapshot_at": datetime.now(UTC).isoformat(),
            },
            "vendor": {"code": vendor.code, "name": vendor.name},
        },
        sourcing_request_id=sourcing_request_id,
        status=AllocationStatus.CONFIRMED,
        note=(note or "").strip() or None,
        created_by=actor,
    )
    session.add(allocation)
    await session.flush()
    await ledger.post_entry(
        session,
        vendor_id=vendor.id,
        entry_type=LedgerEntryType.SOURCING_EXPENSE,
        amount=payable,
        description=(
            f"Sourced {qty} x {order_item.title}"
            f"{' / ' + order_item.color_family_raw if order_item.color_family_raw else ''}"
            f" @ {unit_price} for order {order.platform_order_id}"
        ),
        actor=actor,
        allocation_id=allocation.id,
        order_id=order.id,
        order_item_id=order_item.id,
        sourcing_request_id=sourcing_request_id,
        idempotency_key=f"alloc-payable:{allocation.id}",
        audit=False,
    )
    record_audit(
        session,
        action="allocation.sourced",
        entity_type="order_item_allocation",
        entity_id=str(allocation.id),
        actor=actor,
        after_state={
            "order_item_id": str(order_item.id),
            "vendor": vendor.code,
            "qty": qty,
            "unit_vendor_price": str(unit_price),
            "payable_amount": str(payable),
        },
    )
    return allocation


async def reverse_allocation(
    session: AsyncSession,
    allocation_id: UUID,
    *,
    reversal_type: AllocationReversalType,
    reason: str,
    actor: str,
) -> OrderItemAllocation:
    reason = reason.strip()
    if not reason:
        raise ValidationError("A reason is required")
    allocation = await session.scalar(
        select(OrderItemAllocation).where(OrderItemAllocation.id == allocation_id).with_for_update()
    )
    if allocation is None:
        raise NotFoundError("Allocation not found")
    if allocation.status is AllocationStatus.REVERSED:
        raise ConflictError("This allocation has already been reversed")

    allocation.status = AllocationStatus.REVERSED
    allocation.reversal_type = reversal_type
    allocation.reversal_reason = reason[:2000]
    allocation.reversed_by = actor
    allocation.reversed_at = datetime.now(UTC)
    await session.flush()

    payable_entries = (
        await session.scalars(
            select(LedgerEntry).where(
                LedgerEntry.allocation_id == allocation.id,
                LedgerEntry.entry_type.in_(
                    (LedgerEntryType.ALLOCATION_PAYABLE, LedgerEntryType.SOURCING_EXPENSE)
                ),
            )
        )
    ).all()
    for entry in payable_entries:
        await ledger.reverse_entry(
            session,
            entry.id,
            actor=actor,
            reason=f"{reversal_type.value}: {reason}",
            entry_type=SYSTEM_REVERSAL_TYPES[reversal_type],
            idempotency_key=f"alloc-reversal:{entry.id}",
        )
    record_audit(
        session,
        action="allocation.reversed",
        entity_type="order_item_allocation",
        entity_id=str(allocation.id),
        actor=actor,
        before_state={"status": "confirmed"},
        after_state={"status": "reversed", "type": reversal_type.value, "reason": reason},
    )
    return allocation


async def build_options(session: AsyncSession, order_item_id: UUID) -> dict[str, Any]:
    """Everything the admin needs to choose a stock pool for one order item."""
    from app.services.matching.service import _score_all_sources  # local: avoid import cycle

    order_item = await load_order_item(session, order_item_id)
    order = await session.get(DarazOrder, order_item.order_id)
    assert order is not None
    allocated = await allocated_qty(session, order_item.id)
    remaining = max(order_item.qty - allocated, 0)

    inventory = await load_active_inventory(session)
    by_id = {i.id: i for i in inventory}
    candidates = await _score_all_sources(session, order_item, inventory)
    numbers = await compute_numbers(session, None)

    out: list[dict[str, Any]] = []
    for cand in candidates:
        item = by_id[cand.inventory_item_id]
        mapping = await confirmed_mapping_for(session, order_item, item.source_id)
        confirmed_here = mapping is not None and mapping.inventory_item_id == item.id
        want = max(min(order_item.qty, remaining) if remaining else order_item.qty, 1)
        pools_out = []
        for pool in build_pools(item, numbers):
            ev = evaluate_pool(
                order_item=order_item,
                item=item,
                pool=pool,
                mapping=mapping,
                qty=want,
                remaining=remaining,
            )
            pools_out.append(
                {
                    "vendor_id": pool.vendor_id,
                    "vendor_code": pool.vendor_code,
                    "vendor_name": pool.vendor_name,
                    "is_personal": pool.is_personal,
                    "sheet_qty": pool.sheet_qty,
                    "reserved_qty": pool.reserved_qty,
                    "available_qty": pool.available_qty,
                    **pool.breakdown(),
                    "shortage": max(want - pool.available_qty, 0),
                    "columns": pool.columns,
                    "eligible": ev.eligible,
                    "can_allocate_partial": remaining > 0
                    and pool.available_qty > 0
                    and evaluate_pool(
                        order_item=order_item,
                        item=item,
                        pool=pool,
                        mapping=mapping,
                        qty=1,
                        remaining=remaining,
                    ).eligible,
                    "blockers": ev.blockers,
                    "will_create_payable": ev.will_create_payable,
                    "unit_vendor_price": ev.unit_vendor_price,
                    "payable_preview": ev.payable_amount if ev.will_create_payable else None,
                }
            )
        out.append(
            {
                "inventory_item_id": item.id,
                "name": item.name,
                "source_id": item.source_id,
                "source_key": item.source.key,
                "source_name": item.source.name,
                "variation_text_raw": item.variation_text_raw,
                "color_values_raw": list(item.color_values_raw or []),
                "purchase_rate": item.purchase_rate,
                "rate_available": item.rate_available,
                "identity_status": item.identity_status.value,
                "confidence": cand.confidence,
                "confidence_breakdown": cand.confidence_breakdown,
                "reasons": explain_candidate(
                    cand.confidence_breakdown, color_raw=order_item.color_family_raw
                ),
                "confirmed_mapping_id": mapping.id if confirmed_here and mapping else None,
                "match_confirmed": confirmed_here,
                "pools": pools_out,
            }
        )
    return {
        "order_item_id": order_item.id,
        "order_id": order.id,
        "platform_order_id": order.platform_order_id,
        "title": order_item.title,
        "color_family_raw": order_item.color_family_raw,
        "color_extraction_status": order_item.color_extraction_status.value,
        "qty": order_item.qty,
        "allocated_qty": allocated,
        "remaining_qty": remaining,
        "candidates": out,
    }


async def allocation_summary_for_items(
    session: AsyncSession, order_item_ids: list[UUID]
) -> dict[UUID, int]:
    if not order_item_ids:
        return {}
    rows = await session.execute(
        select(OrderItemAllocation.order_item_id, func.sum(OrderItemAllocation.qty))
        .where(
            OrderItemAllocation.order_item_id.in_(order_item_ids),
            OrderItemAllocation.status == AllocationStatus.CONFIRMED,
        )
        .group_by(OrderItemAllocation.order_item_id)
    )
    return {item_id: int(total) for item_id, total in rows}


__all__ = [
    "Vendor",
    "allocated_qty",
    "allocation_summary_for_items",
    "build_options",
    "create_inventory_allocation",
    "create_sourced_allocation",
    "evaluate_pool",
    "reserved_by_item",
    "reverse_allocation",
]
