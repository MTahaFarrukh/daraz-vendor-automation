"""Stock availability per owner pool, from an independent internal reservation ledger.

For every pool (inventory row x owner: EVO, SARLZ or MTF) five numbers are tracked separately:

  imported    what the Google Sheet currently says (the ONLY thing a sync changes)
  accepted    the sheet quantity the admin last confirmed (changes only by admin decision)
  allocated   confirmed allocations in our own ledger (a sync never resets or duplicates them)
  reflected   allocations the admin explicitly confirmed the sheet already includes
  adjustments manual, signed, audited stock corrections

  available = max( min(imported, accepted) + adjustments - (allocated - reflected), 0 )

Consequences (all deliberate):
  * A sync can lower the figure at once (conservative: it can never cause overselling) but a
    higher sheet quantity stays unavailable until the admin accepts it.
  * Allocations are never released because a sheet changed; only a recorded decision can.
  * Pools are never combined: EVO, SARLZ and MTF always stay separate.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.enums import (
    AllocationKind,
    AllocationStatus,
    StockEventType,
    SyncRunStatus,
)
from app.models.finance import OrderItemAllocation
from app.models.inventory import InventoryItem, InventoryStockLevel, InventorySyncRun
from app.models.stock import (
    StockPoolState,
    StockReconciliationEvent,
    StockReflectedAllocation,
)

PoolKey = tuple[UUID, UUID]  # (inventory_item_id, vendor_id)


@dataclass(frozen=True)
class PoolNumbers:
    imported_qty: int
    accepted_qty: int
    allocated_qty: int
    reflected_qty: int
    adjustment_qty: int
    baseline_exists: bool = True

    @property
    def outstanding_qty(self) -> int:
        """Allocations the sheet is NOT yet known to include."""
        return self.allocated_qty - self.reflected_qty

    @property
    def pending_difference(self) -> int:
        """Sheet minus the quantity the admin last confirmed (0 = nothing to reconcile)."""
        return self.imported_qty - self.accepted_qty

    @property
    def effective_sheet_qty(self) -> int:
        return min(self.imported_qty, self.accepted_qty)

    @property
    def raw_available_qty(self) -> int:
        return self.effective_sheet_qty + self.adjustment_qty - self.outstanding_qty

    @property
    def available_qty(self) -> int:
        return max(self.raw_available_qty, 0)

    @property
    def held_increase_qty(self) -> int:
        """Extra sheet stock waiting for admin confirmation (never silently usable)."""
        return max(self.pending_difference, 0)


def virtual_numbers(imported_qty: int) -> PoolNumbers:
    """A pool nobody has touched yet: accepted == imported, nothing allocated."""
    return PoolNumbers(imported_qty, imported_qty, 0, 0, 0, baseline_exists=False)


def explain_numbers(n: PoolNumbers) -> list[str]:
    """Plain-language reasons why available differs from the sheet quantity."""
    lines = [
        f"The sheet says {n.imported_qty}. You have allocated {n.allocated_qty} unit(s) in this system"
        + (
            f", of which {n.reflected_qty} are confirmed as already deducted in the sheet."
            if n.reflected_qty
            else ", and none are confirmed as deducted in the sheet yet."
        )
    ]
    if n.outstanding_qty:
        lines.append(
            f"{n.outstanding_qty} unit(s) are still reserved because the sheet is not known to include them."
        )
    if n.pending_difference < 0:
        lines.append(
            f"The sheet was lowered by {-n.pending_difference} since you last confirmed it "
            f"({n.accepted_qty} to {n.imported_qty}). The lower figure is used right away so you cannot oversell. "
            "Confirm whether that drop already includes your reserved units to avoid counting them twice."
        )
    elif n.pending_difference > 0:
        lines.append(
            f"The sheet was raised by {n.pending_difference} since you last confirmed it "
            f"({n.accepted_qty} to {n.imported_qty}). Those {n.pending_difference} extra unit(s) are held back "
            "until you confirm them. A spreadsheet edit never adds stock by itself."
        )
    if n.adjustment_qty:
        lines.append(f"Manual adjustments add {n.adjustment_qty:+d}.")
    return lines


def formula(n: PoolNumbers) -> str:
    return (
        f"{n.effective_sheet_qty} (sheet) {n.adjustment_qty:+d} (adjustments) "
        f"- {n.outstanding_qty} (reserved) = {n.available_qty}"
    )


@dataclass
class StockPool:
    vendor_id: UUID
    vendor_code: str
    vendor_name: str
    is_personal: bool
    numbers: PoolNumbers
    columns: list[dict[str, Any]] = field(default_factory=list)

    # Backwards-compatible accessors used by allocation checks and snapshots.
    @property
    def sheet_qty(self) -> int:
        return self.numbers.imported_qty

    @property
    def reserved_qty(self) -> int:
        return self.numbers.outstanding_qty

    @property
    def available_qty(self) -> int:
        return self.numbers.available_qty

    def breakdown(self) -> dict[str, Any]:
        n = self.numbers
        return {
            "imported_qty": n.imported_qty,
            "accepted_qty": n.accepted_qty,
            "allocated_qty": n.allocated_qty,
            "reflected_qty": n.reflected_qty,
            "outstanding_qty": n.outstanding_qty,
            "adjustment_qty": n.adjustment_qty,
            "pending_difference": n.pending_difference,
            "available_qty": n.available_qty,
            "formula": formula(n),
            "explanation": explain_numbers(n),
        }


async def compute_numbers(
    session: AsyncSession,
    item_ids: Iterable[UUID] | None,
    *,
    exclude_order_item_id: UUID | None = None,
) -> dict[PoolKey, PoolNumbers]:
    """Numbers for every pool of the given items (None = all items)."""
    ids = list(item_ids) if item_ids is not None else None
    if ids is not None and not ids:
        return {}

    def scoped(stmt: Any, column: Any) -> Any:
        return stmt.where(column.in_(ids)) if ids is not None else stmt

    imported = {
        (i, v): int(q)
        for i, v, q in await session.execute(
            scoped(
                select(
                    InventoryStockLevel.inventory_item_id,
                    InventoryStockLevel.owner_id,
                    func.coalesce(func.sum(InventoryStockLevel.qty), 0),
                ).group_by(InventoryStockLevel.inventory_item_id, InventoryStockLevel.owner_id),
                InventoryStockLevel.inventory_item_id,
            )
        )
    }

    def alloc_stmt(reflected_only: bool) -> Any:
        stmt = select(
            OrderItemAllocation.inventory_item_id,
            OrderItemAllocation.vendor_id,
            func.coalesce(func.sum(OrderItemAllocation.qty), 0),
        ).where(
            OrderItemAllocation.status == AllocationStatus.CONFIRMED,
            OrderItemAllocation.kind == AllocationKind.INVENTORY,
        )
        if reflected_only:
            stmt = stmt.join(
                StockReflectedAllocation,
                StockReflectedAllocation.allocation_id == OrderItemAllocation.id,
            )
        if exclude_order_item_id is not None:
            # An order item's own allocations must never count against itself.
            stmt = stmt.where(OrderItemAllocation.order_item_id != exclude_order_item_id)
        stmt = stmt.group_by(OrderItemAllocation.inventory_item_id, OrderItemAllocation.vendor_id)
        return scoped(stmt, OrderItemAllocation.inventory_item_id)

    allocated = {(i, v): int(q) for i, v, q in await session.execute(alloc_stmt(False))}
    reflected = {(i, v): int(q) for i, v, q in await session.execute(alloc_stmt(True))}
    adjustments = {
        (i, v): int(q)
        for i, v, q in await session.execute(
            scoped(
                select(
                    StockReconciliationEvent.inventory_item_id,
                    StockReconciliationEvent.vendor_id,
                    func.coalesce(func.sum(StockReconciliationEvent.adjustment_qty), 0),
                )
                .where(StockReconciliationEvent.event_type == StockEventType.MANUAL_ADJUSTMENT)
                .group_by(
                    StockReconciliationEvent.inventory_item_id, StockReconciliationEvent.vendor_id
                ),
                StockReconciliationEvent.inventory_item_id,
            )
        )
    }
    states = {
        (s.inventory_item_id, s.vendor_id): s.accepted_sheet_qty
        for s in (
            await session.scalars(scoped(select(StockPoolState), StockPoolState.inventory_item_id))
        ).all()
    }

    keys = set(imported) | set(allocated) | set(adjustments) | set(states)
    result: dict[PoolKey, PoolNumbers] = {}
    for key in keys:
        imp = imported.get(key, 0)
        has_state = key in states
        result[key] = PoolNumbers(
            imported_qty=imp,
            accepted_qty=states[key] if has_state else imp,
            allocated_qty=allocated.get(key, 0),
            reflected_qty=reflected.get(key, 0),
            adjustment_qty=adjustments.get(key, 0),
            baseline_exists=has_state,
        )
    return result


async def reserved_by_pool(
    session: AsyncSession,
    item_ids: Iterable[UUID] | None,
    exclude_order_item_id: UUID | None = None,
) -> dict[PoolKey, int]:
    """Units unavailable per pool (imported - available). Used by matching suggestions."""
    numbers = await compute_numbers(session, item_ids, exclude_order_item_id=exclude_order_item_id)
    return {k: n.imported_qty - n.available_qty for k, n in numbers.items()}


def reserved_by_item(reserved: dict[PoolKey, int]) -> dict[UUID, int]:
    totals: dict[UUID, int] = {}
    for (item_id, _vendor_id), qty in reserved.items():
        totals[item_id] = totals.get(item_id, 0) + qty
    return totals


def build_pools(
    item: InventoryItem, numbers: dict[PoolKey, PoolNumbers] | None = None
) -> list[StockPool]:
    """Group an item's stock columns by owner. `item.stock_levels[*].owner` must be loaded."""
    pools: dict[UUID, StockPool] = {}
    sheet_totals: dict[UUID, int] = {}
    for level in item.stock_levels:
        owner = level.owner
        sheet_totals[owner.id] = sheet_totals.get(owner.id, 0) + level.qty
        pool = pools.get(owner.id)
        if pool is None:
            pool = StockPool(
                vendor_id=owner.id,
                vendor_code=owner.code,
                vendor_name=owner.name,
                is_personal=owner.is_personal,
                numbers=virtual_numbers(0),
            )
            pools[owner.id] = pool
        pool.columns.append({"column_key": level.column_key, "qty": level.qty})
    for owner_id, pool in pools.items():
        pool.numbers = (numbers or {}).get((item.id, owner_id)) or virtual_numbers(
            sheet_totals[owner_id]
        )
    return sorted(pools.values(), key=lambda p: (p.is_personal, p.vendor_code))


async def latest_sync_time(session: AsyncSession, source_id: UUID) -> datetime | None:
    return await session.scalar(
        select(func.max(InventorySyncRun.started_at)).where(
            InventorySyncRun.source_id == source_id,
            InventorySyncRun.status == SyncRunStatus.SUCCEEDED,
        )
    )


async def ensure_pool_state(
    session: AsyncSession,
    item: InventoryItem,
    vendor_id: UUID,
    imported_qty: int,
) -> StockPoolState:
    """Create the pool's baseline the first time it is tracked. Caller holds the item lock."""
    state = await session.scalar(
        select(StockPoolState)
        .where(StockPoolState.inventory_item_id == item.id, StockPoolState.vendor_id == vendor_id)
        .with_for_update()
    )
    if state is not None:
        return state
    state = StockPoolState(
        inventory_item_id=item.id, vendor_id=vendor_id, accepted_sheet_qty=imported_qty
    )
    session.add(state)
    session.add(
        StockReconciliationEvent(
            inventory_item_id=item.id,
            vendor_id=vendor_id,
            event_type=StockEventType.INITIAL_BASELINE,
            actor="system",
            source="system",
            sheet_source_key=item.source.key if "source" in item.__dict__ else None,
            sheet_synced_at=await latest_sync_time(session, item.source_id),
            imported_qty=imported_qty,
            new_accepted_qty=imported_qty,
            available_before=imported_qty,
            available_after=imported_qty,
            note="First time this pool is tracked: the sheet quantity is taken as the starting baseline.",
        )
    )
    await session.flush()
    return state


async def load_item_with_stock(session: AsyncSession, item_id: UUID) -> InventoryItem | None:
    return await session.scalar(
        select(InventoryItem)
        .where(InventoryItem.id == item_id)
        .options(
            selectinload(InventoryItem.source),
            selectinload(InventoryItem.owner),
            selectinload(InventoryItem.stock_levels).selectinload(InventoryStockLevel.owner),
        )
        .execution_options(populate_existing=True)
    )


async def ensure_source_baselines(
    session: AsyncSession,
    *,
    source_id: UUID,
    source_key: str,
    sync_started_at: datetime,
) -> int:
    """Called inside a sheet sync. Creates the starting baseline for pools seen for the first time.

    This ONLY inserts rows for pools that have no state yet. It never reads, resets,
    duplicates or modifies allocations, reflections, adjustments or an existing accepted
    quantity, so a repeated sync with unchanged quantities changes nothing.
    """
    await session.flush()
    rows = (
        await session.execute(
            select(
                InventoryStockLevel.inventory_item_id,
                InventoryStockLevel.owner_id,
                func.coalesce(func.sum(InventoryStockLevel.qty), 0),
            )
            .join(InventoryItem, InventoryItem.id == InventoryStockLevel.inventory_item_id)
            .outerjoin(
                StockPoolState,
                (StockPoolState.inventory_item_id == InventoryStockLevel.inventory_item_id)
                & (StockPoolState.vendor_id == InventoryStockLevel.owner_id),
            )
            .where(InventoryItem.source_id == source_id, StockPoolState.id.is_(None))
            .group_by(InventoryStockLevel.inventory_item_id, InventoryStockLevel.owner_id)
        )
    ).all()
    for item_id, vendor_id, qty in rows:
        imported = int(qty)
        session.add(
            StockPoolState(
                inventory_item_id=item_id, vendor_id=vendor_id, accepted_sheet_qty=imported
            )
        )
        session.add(
            StockReconciliationEvent(
                inventory_item_id=item_id,
                vendor_id=vendor_id,
                event_type=StockEventType.INITIAL_BASELINE,
                actor="system",
                source="sheet_sync",
                sheet_source_key=source_key,
                sheet_synced_at=sync_started_at,
                imported_qty=imported,
                new_accepted_qty=imported,
                available_before=imported,
                available_after=imported,
                note="First import of this pool: the sheet quantity is the starting baseline.",
            )
        )
    await session.flush()
    return len(rows)
