"""Stock reconciliation: explicit admin decisions about what the spreadsheet means.

Nothing here runs during a sync. A sync only updates the imported quantity; the admin
then decides (and the decision is recorded) whether the new quantity already includes
earlier allocations, is a genuine restock, or is something else.
"""

import dataclasses
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.models.enums import AllocationKind, AllocationStatus, StockEventType
from app.models.finance import OrderItemAllocation
from app.models.inventory import InventoryItem, InventorySource, InventoryStockLevel
from app.models.stock import (
    StockPoolState,
    StockReconciliationEvent,
    StockReflectedAllocation,
)
from app.models.vendor import Vendor
from app.services.audit import record_audit
from app.services.finance.stock import (
    PoolNumbers,
    StockPool,
    build_pools,
    compute_numbers,
    ensure_pool_state,
    explain_numbers,
    formula,
    latest_sync_time,
    load_item_with_stock,
)


def _pool_row(item: InventoryItem, pool: StockPool) -> dict[str, Any]:
    n = pool.numbers
    status = (
        "sheet_lowered"
        if n.pending_difference < 0
        else "sheet_raised"
        if n.pending_difference > 0
        else "reserved_not_in_sheet"
        if n.outstanding_qty > 0
        else "in_sync"
    )
    return {
        "inventory_item_id": item.id,
        "name": item.name,
        "variation_text_raw": item.variation_text_raw,
        "source_key": item.source.key,
        "source_name": item.source.name,
        "vendor": {
            "id": pool.vendor_id,
            "code": pool.vendor_code,
            "name": pool.vendor_name,
            "is_personal": pool.is_personal,
        },
        "status": status,
        "needs_decision": n.pending_difference != 0,
        **pool.breakdown(),
    }


async def _active_items(session: AsyncSession, source_key: str | None) -> list[InventoryItem]:
    stmt = (
        select(InventoryItem)
        .options(
            selectinload(InventoryItem.source),
            selectinload(InventoryItem.stock_levels).selectinload(InventoryStockLevel.owner),
        )
        .where(InventoryItem.active.is_(True))
        .order_by(InventoryItem.name)
    )
    if source_key:
        stmt = stmt.where(InventoryItem.source.has(InventorySource.key == source_key))
    return list((await session.scalars(stmt)).all())


async def pool_report(
    session: AsyncSession,
    *,
    view: str,
    source_key: str | None,
    q: str | None,
    limit: int,
    offset: int,
) -> dict[str, Any]:
    items = await _active_items(session, source_key)
    numbers = await compute_numbers(session, None)
    needle = (q or "").strip().lower()
    rows: list[dict[str, Any]] = []
    for item in items:
        if needle and needle not in item.name.lower():
            continue
        for pool in build_pools(item, numbers):
            n = pool.numbers
            if view == "attention" and n.pending_difference == 0:
                continue
            if (
                view == "reserved"
                and n.outstanding_qty == 0
                and n.adjustment_qty == 0
                and n.pending_difference == 0
            ):
                continue
            rows.append(_pool_row(item, pool))
    rows.sort(key=lambda r: (not r["needs_decision"], r["name"].lower(), r["vendor"]["code"]))
    all_numbers = list(numbers.values())
    return {
        "total": len(rows),
        "items": rows[offset : offset + limit],
        "summary": {
            "pools_needing_decision": sum(1 for n in all_numbers if n.pending_difference != 0),
            "pools_with_unreflected_reservations": sum(
                1 for n in all_numbers if n.outstanding_qty > 0
            ),
            "units_reserved_not_in_sheet": sum(n.outstanding_qty for n in all_numbers),
        },
    }


async def count_needing_decision(session: AsyncSession) -> int:
    numbers = await compute_numbers(session, None)
    return sum(1 for n in numbers.values() if n.pending_difference != 0)


async def _unreflected_allocations(
    session: AsyncSession, item_id: UUID, vendor_id: UUID
) -> list[dict[str, Any]]:
    rows = (
        await session.scalars(
            select(OrderItemAllocation)
            .outerjoin(
                StockReflectedAllocation,
                StockReflectedAllocation.allocation_id == OrderItemAllocation.id,
            )
            .where(
                OrderItemAllocation.inventory_item_id == item_id,
                OrderItemAllocation.vendor_id == vendor_id,
                OrderItemAllocation.status == AllocationStatus.CONFIRMED,
                OrderItemAllocation.kind == AllocationKind.INVENTORY,
                StockReflectedAllocation.id.is_(None),
            )
            .order_by(OrderItemAllocation.created_at)
        )
    ).all()
    return [
        {
            "id": a.id,
            "qty": a.qty,
            "order_id": a.order_id,
            "platform_order_id": (a.product_snapshot.get("daraz") or {}).get("platform_order_id"),
            "created_at": a.created_at,
            "created_by": a.created_by,
        }
        for a in rows
    ]


def event_out(e: StockReconciliationEvent) -> dict[str, Any]:
    return {
        "id": e.id,
        "inventory_item_id": e.inventory_item_id,
        "vendor_id": e.vendor_id,
        "event_type": e.event_type.value,
        "actor": e.actor,
        "source": e.source,
        "sheet_source_key": e.sheet_source_key,
        "sheet_synced_at": e.sheet_synced_at,
        "imported_qty": e.imported_qty,
        "previous_accepted_qty": e.previous_accepted_qty,
        "new_accepted_qty": e.new_accepted_qty,
        "reflected_qty": e.reflected_qty,
        "adjustment_qty": e.adjustment_qty,
        "unexplained_difference": e.unexplained_difference,
        "acknowledged_difference": e.acknowledged_difference,
        "available_before": e.available_before,
        "available_after": e.available_after,
        "note": e.note,
        "created_at": e.created_at,
    }


async def list_events(
    session: AsyncSession,
    *,
    item_id: UUID | None,
    vendor_id: UUID | None,
    limit: int,
    offset: int,
) -> list[dict[str, Any]]:
    stmt = select(StockReconciliationEvent).order_by(
        StockReconciliationEvent.created_at.desc(), StockReconciliationEvent.id
    )
    if item_id:
        stmt = stmt.where(StockReconciliationEvent.inventory_item_id == item_id)
    if vendor_id:
        stmt = stmt.where(StockReconciliationEvent.vendor_id == vendor_id)
    return [event_out(e) for e in (await session.scalars(stmt.limit(limit).offset(offset))).all()]


async def pool_detail(session: AsyncSession, item_id: UUID, vendor_id: UUID) -> dict[str, Any]:
    item = await load_item_with_stock(session, item_id)
    if item is None:
        raise NotFoundError("Inventory item not found")
    numbers = await compute_numbers(session, [item.id])
    pool = next((p for p in build_pools(item, numbers) if p.vendor_id == vendor_id), None)
    if pool is None:
        raise NotFoundError("This inventory row has no stock listed for that owner")
    return {
        **_pool_row(item, pool),
        "columns": pool.columns,
        "unreflected_allocations": await _unreflected_allocations(session, item.id, vendor_id),
        "last_sheet_sync_at": await latest_sync_time(session, item.source_id),
        "events": await list_events(
            session, item_id=item.id, vendor_id=vendor_id, limit=50, offset=0
        ),
    }


async def _lock_pool(
    session: AsyncSession, item_id: UUID, vendor_id: UUID
) -> tuple[InventoryItem, StockPool]:
    await session.execute(
        select(InventoryItem.id).where(InventoryItem.id == item_id).with_for_update()
    )
    item = await load_item_with_stock(session, item_id)
    if item is None:
        raise NotFoundError("Inventory item not found")
    first = next((p for p in build_pools(item, None) if p.vendor_id == vendor_id), None)
    if first is None:
        raise NotFoundError("This inventory row has no stock listed for that owner")
    await ensure_pool_state(session, item, vendor_id, first.numbers.imported_qty)
    pool = next(
        p
        for p in build_pools(item, await compute_numbers(session, [item.id]))
        if p.vendor_id == vendor_id
    )
    return item, pool


async def _existing_event(
    session: AsyncSession, key: str | None
) -> StockReconciliationEvent | None:
    if not key:
        return None
    return await session.scalar(
        select(StockReconciliationEvent).where(StockReconciliationEvent.idempotency_key == key)
    )


async def confirm_reconciliation(
    session: AsyncSession,
    *,
    item_id: UUID,
    vendor_id: UUID,
    actor: str,
    expected_imported_qty: int,
    accept_imported: bool,
    reflected_allocation_ids: list[UUID],
    acknowledge_difference: bool,
    note: str | None,
    idempotency_key: str | None = None,
) -> tuple[StockReconciliationEvent, bool]:
    """Record the admin's explicit decision about the current spreadsheet quantity."""
    existing = await _existing_event(session, idempotency_key)
    if existing is not None:
        return existing, False
    item, pool = await _lock_pool(session, item_id, vendor_id)
    n = pool.numbers

    if n.imported_qty != expected_imported_qty:
        raise ConflictError(
            f"The sheet quantity changed to {n.imported_qty} while you were reviewing "
            f"(you saw {expected_imported_qty}). Reload and decide again."
        )
    if not accept_imported:
        raise ValidationError(
            "Nothing to confirm: tick 'accept the sheet quantity' to record a decision"
        )
    if n.pending_difference == 0 and not reflected_allocation_ids:
        raise ValidationError(
            "The sheet already matches your confirmed quantity; there is nothing to decide"
        )

    ids = list(dict.fromkeys(reflected_allocation_ids))
    reflected_qty = 0
    if ids:
        eligible = {
            a["id"]: a["qty"] for a in await _unreflected_allocations(session, item.id, vendor_id)
        }
        missing = [i for i in ids if i not in eligible]
        if missing:
            raise ValidationError(
                "Some selected allocations do not belong to this pool, are reversed, or were already confirmed"
            )
        reflected_qty = sum(eligible[i] for i in ids)

    # What the sheet SHOULD say if it deducted exactly the allocations the admin ticked.
    expected_sheet = n.accepted_qty - reflected_qty
    unexplained = n.imported_qty - expected_sheet
    if unexplained != 0 and not acknowledge_difference:
        raise ValidationError(
            f"The sheet says {n.imported_qty} but your decision implies {expected_sheet} "
            f"(difference {unexplained:+d}). Tick 'I understand this difference' to record it anyway."
        )

    after = dataclasses.replace(
        n,
        accepted_qty=n.imported_qty,
        reflected_qty=n.reflected_qty + reflected_qty,
        baseline_exists=True,
    )
    event = StockReconciliationEvent(
        inventory_item_id=item.id,
        vendor_id=vendor_id,
        event_type=StockEventType.ACCEPT_SHEET,
        actor=actor,
        source="admin_confirmation",
        sheet_source_key=item.source.key,
        sheet_synced_at=await latest_sync_time(session, item.source_id),
        imported_qty=n.imported_qty,
        previous_accepted_qty=n.accepted_qty,
        new_accepted_qty=n.imported_qty,
        reflected_qty=reflected_qty,
        unexplained_difference=unexplained,
        acknowledged_difference=unexplained != 0,
        available_before=n.available_qty,
        available_after=after.available_qty,
        note=(note or "").strip() or None,
        idempotency_key=idempotency_key,
    )
    try:
        async with session.begin_nested():
            session.add(event)
            await session.flush()
            for allocation_id in ids:
                session.add(
                    StockReflectedAllocation(allocation_id=allocation_id, event_id=event.id)
                )
            await session.flush()
    except IntegrityError as exc:
        raise ConflictError(
            "Another decision for these allocations was recorded at the same time"
        ) from exc

    state = await session.scalar(
        select(StockPoolState).where(
            StockPoolState.inventory_item_id == item.id, StockPoolState.vendor_id == vendor_id
        )
    )
    assert state is not None
    state.accepted_sheet_qty = n.imported_qty
    record_audit(
        session,
        action="stock.reconciled",
        entity_type="stock_pool",
        entity_id=f"{item.id}:{vendor_id}",
        actor=actor,
        before_state={"accepted": n.accepted_qty, "available": n.available_qty},
        after_state={
            "accepted": n.imported_qty,
            "reflected_qty": reflected_qty,
            "available": after.available_qty,
            "unexplained_difference": unexplained,
        },
    )
    await session.flush()
    return event, True


async def adjust_stock(
    session: AsyncSession,
    *,
    item_id: UUID,
    vendor_id: UUID,
    qty: int,
    note: str,
    actor: str,
    idempotency_key: str | None = None,
) -> tuple[StockReconciliationEvent, bool]:
    """Manual, audited stock correction (positive adds, negative removes)."""
    existing = await _existing_event(session, idempotency_key)
    if existing is not None:
        return existing, False
    if qty == 0 or abs(qty) > 100000:
        raise ValidationError("Adjustment must be a non-zero whole number (at most 100000)")
    if not note.strip():
        raise ValidationError("A reason is required for a manual stock adjustment")
    item, pool = await _lock_pool(session, item_id, vendor_id)
    n = pool.numbers
    after = dataclasses.replace(n, adjustment_qty=n.adjustment_qty + qty)
    event = StockReconciliationEvent(
        inventory_item_id=item.id,
        vendor_id=vendor_id,
        event_type=StockEventType.MANUAL_ADJUSTMENT,
        actor=actor,
        source="admin_adjustment",
        sheet_source_key=item.source.key,
        sheet_synced_at=await latest_sync_time(session, item.source_id),
        imported_qty=n.imported_qty,
        adjustment_qty=qty,
        available_before=n.available_qty,
        available_after=after.available_qty,
        note=note.strip(),
        idempotency_key=idempotency_key,
    )
    try:
        async with session.begin_nested():
            session.add(event)
            await session.flush()
    except IntegrityError as exc:
        raise ConflictError("This adjustment was already recorded") from exc
    record_audit(
        session,
        action="stock.adjusted",
        entity_type="stock_pool",
        entity_id=f"{item.id}:{vendor_id}",
        actor=actor,
        before_state={"available": n.available_qty},
        after_state={"adjustment": qty, "available": after.available_qty},
    )
    return event, True


__all__ = [
    "PoolNumbers",
    "Vendor",
    "adjust_stock",
    "confirm_reconciliation",
    "count_needing_decision",
    "explain_numbers",
    "formula",
    "list_events",
    "pool_detail",
    "pool_report",
]
