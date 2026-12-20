"""Independent reservation ledger + explicit reconciliation (isolated test DB, real sync service)."""

import asyncio
import json
import shutil
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import ConflictError, ValidationError
from app.models import (
    AllocationReversalType,
    InventoryItem,
    InventorySource,
    InventoryStockLevel,
    LedgerEntry,
    OrderItemAllocation,
    StockPoolState,
    StockReconciliationEvent,
    StockReflectedAllocation,
)
from app.services.finance import allocation as alloc
from app.services.finance import ledger, reconcile
from app.services.finance.stock import PoolNumbers, compute_numbers
from app.services.sheets.fixture import FixtureSheetsReader
from app.services.sheets.sync import InventorySyncService
from app.tests.helpers import get_or_fail, scalar_or_fail
from app.tests.test_finance import World, allocate, confirm, make_item, seed_world
from app.tests.test_matching_service import _make_order_item

SF = async_sessionmaker[AsyncSession]
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "sheets"
ITEM = "Gel Pen Set"  # SARLZ fixture row: SARLZ Qty 1 + Laiba Qty 4 = pool of 5


class EditableSheet:
    """A throw-away copy of the fixture sheets: simulates the owner editing the spreadsheet."""

    def __init__(self, tmp_path: Path) -> None:
        self.dir = tmp_path / "sheets"
        shutil.copytree(FIXTURES, self.dir)

    def bump(self, delta: int, name: str = ITEM, column: str = "Laiba Qty") -> None:
        path = self.dir / "sarlz.json"
        data = json.loads(path.read_text())
        header = data["values"][1]
        for row in data["values"]:
            if len(row) > 3 and row[1] == name:
                row[header.index(column)] = str(int(row[header.index(column)]) + delta)
                row[header.index("Total Quantity")] = str(
                    int(row[header.index("Total Quantity")]) + delta
                )
                break
        else:  # pragma: no cover
            raise AssertionError("fixture row not found")
        path.write_text(json.dumps(data))


@dataclass
class Env:
    sf: SF
    w: World
    item_id: UUID
    vendor_id: UUID
    oi_ids: list[UUID]
    sheet: EditableSheet
    service: InventorySyncService

    async def sync(self) -> None:
        await self.service.sync_all(triggered_by="test")

    async def nums(self) -> PoolNumbers:
        async with self.sf() as s:
            return (await compute_numbers(s, [self.item_id]))[(self.item_id, self.vendor_id)]

    async def take(self, idx: int, qty: int) -> tuple[UUID, bool]:
        return await allocate(self.sf, self.w, self.item_id, self.oi_ids[idx], "SARLZ", qty)

    async def decide(self, **kw: Any) -> tuple[dict[str, Any], bool]:
        kw.setdefault("accept_imported", True)
        kw.setdefault("reflected_allocation_ids", [])
        kw.setdefault("acknowledge_difference", False)
        kw.setdefault("note", None)
        async with self.sf() as s:
            if "expected_imported_qty" not in kw:
                kw["expected_imported_qty"] = (await self.nums()).imported_qty
            event, created = await reconcile.confirm_reconciliation(
                s, item_id=self.item_id, vendor_id=self.vendor_id, actor="admin", **kw
            )
            out = reconcile.event_out(event)
            await s.commit()
            return out, created

    async def counts(self) -> tuple[int, int, int, int]:
        out: list[int] = []
        async with self.sf() as s:
            for model in (
                OrderItemAllocation,
                StockReconciliationEvent,
                StockPoolState,
                StockReflectedAllocation,
            ):
                out.append(int(await s.scalar(select(func.count()).select_from(model)) or 0))
        return (out[0], out[1], out[2], out[3])


async def build(sf: SF, settings: Settings, tmp_path: Path, qtys: list[int]) -> Env:
    sheet = EditableSheet(tmp_path)
    service = InventorySyncService(FixtureSheetsReader(sheet.dir), sf, settings)
    await service.sync_all(triggered_by="test")
    async with sf() as s:
        w = await seed_world(s)
        item = await s.scalar(
            select(InventoryItem)
            .join(InventorySource)
            .where(InventorySource.key == "sarlz", InventoryItem.name == ITEM)
        )
        assert item is not None
        ois = []
        for qty in qtys:
            ois.append(
                await _make_order_item(
                    s,
                    w.channel,
                    title=ITEM,
                    qty=qty,
                    variation_key="color_family=blue",
                    color_raw="Blue",
                )
            )
        await confirm(s, w, ois[0], item)  # one admin-confirmed match covers the same product
        await s.commit()
        env = Env(sf, w, item.id, w.v["SARLZ"].id, [o.id for o in ois], sheet, service)
    assert (await env.nums()).imported_qty == 5, "fixture changed: pool size is expected to be 5"
    return env


# ------------------------------------------------------------------ the 7 scenarios
async def test_sheet_updated_before_allocation(
    session_factory: SF, test_settings: Settings, tmp_path: Path
) -> None:
    env = await build(session_factory, test_settings, tmp_path, [1])
    # You sold 2 elsewhere and lowered the sheet BEFORE this order was allocated.
    env.sheet.bump(-2)
    await env.sync()
    n = await env.nums()
    assert (n.imported_qty, n.accepted_qty, n.available_qty) == (3, 5, 3)  # drop applies at once

    await env.take(0, 1)  # allocated after the sheet edit: the sheet cannot include it
    n = await env.nums()
    assert (n.outstanding_qty, n.available_qty) == (1, 2)

    # The 2-unit drop is NOT explained by allocations: admin must say so explicitly.
    with pytest.raises(ValidationError, match="differs|difference"):
        await env.decide()
    event, _ = await env.decide(acknowledge_difference=True, note="sold 2 elsewhere")
    assert event["unexplained_difference"] == -2 and event["acknowledged_difference"] is True
    n = await env.nums()
    assert (n.accepted_qty, n.reflected_qty, n.available_qty) == (3, 0, 2)  # no double count


async def test_sheet_updated_after_allocation(
    session_factory: SF, test_settings: Settings, tmp_path: Path
) -> None:
    env = await build(session_factory, test_settings, tmp_path, [2])
    alloc_id, _ = await env.take(0, 2)
    assert (await env.nums()).available_qty == 3

    env.sheet.bump(-2)  # the owner later deducts the 2 allocated units from the sheet
    await env.sync()
    n = await env.nums()
    # Nothing is released silently: still 2 reserved, so we conservatively count them twice.
    assert (n.allocated_qty, n.reflected_qty, n.outstanding_qty) == (2, 0, 2)
    assert (n.pending_difference, n.available_qty) == (-2, 1)
    assert (await env.counts())[0] == 1  # the allocation row was neither reset nor duplicated

    event, created = await env.decide(
        reflected_allocation_ids=[alloc_id], note="sheet already deducted it"
    )
    assert created and event["reflected_qty"] == 2 and event["unexplained_difference"] == 0
    assert (event["available_before"], event["available_after"]) == (1, 3)
    n = await env.nums()
    assert (n.reflected_qty, n.outstanding_qty, n.accepted_qty, n.available_qty) == (2, 0, 3, 3)


async def test_sheet_not_updated_after_multiple_allocations(
    session_factory: SF, test_settings: Settings, tmp_path: Path
) -> None:
    env = await build(session_factory, test_settings, tmp_path, [2, 1, 1, 2])
    for idx, qty in ((0, 2), (1, 1), (2, 1)):
        await env.take(idx, qty)
    before = await env.nums()
    assert (before.allocated_qty, before.outstanding_qty, before.available_qty) == (4, 4, 1)
    await env.sync()
    await env.sync()  # the sheet is never updated: reservations must stay exactly as they are
    assert await env.nums() == before
    with pytest.raises(ValidationError, match="Insufficient stock: 1 available"):
        await env.take(3, 2)  # a 5th and 6th unit cannot be sold
    async with env.sf() as s:
        report = await reconcile.pool_report(
            s, view="reserved", source_key="sarlz", q=ITEM, limit=10, offset=0
        )
    row = report["items"][0]
    assert row["status"] == "reserved_not_in_sheet" and row["needs_decision"] is False
    assert row["outstanding_qty"] == 4 and "none are confirmed" in " ".join(row["explanation"])


async def test_repeated_sync_with_unchanged_quantities_changes_nothing(
    session_factory: SF, test_settings: Settings, tmp_path: Path
) -> None:
    env = await build(session_factory, test_settings, tmp_path, [2])
    await env.take(0, 2)
    before_numbers, before_counts = await env.nums(), await env.counts()
    for _ in range(3):
        await env.sync()
    assert await env.nums() == before_numbers
    assert await env.counts() == before_counts  # no new events, states, allocations or reflections


async def test_sheet_quantity_increase_is_held_until_confirmed(
    session_factory: SF, test_settings: Settings, tmp_path: Path
) -> None:
    env = await build(session_factory, test_settings, tmp_path, [1, 6])
    await env.take(0, 1)
    env.sheet.bump(+3)  # restock written into the sheet
    await env.sync()
    n = await env.nums()
    assert (n.imported_qty, n.accepted_qty, n.held_increase_qty, n.available_qty) == (8, 5, 3, 4)
    with pytest.raises(ValidationError, match="Insufficient stock: 4 available"):
        await env.take(1, 6)  # the +3 is NOT usable until the admin confirms it
    with pytest.raises(ValidationError):
        await env.decide()  # unexplained +3 needs an explicit acknowledgement
    await env.decide(acknowledge_difference=True, note="restocked 3")
    assert (await env.nums()).available_qty == 7
    await env.take(1, 6)
    assert (await env.nums()).available_qty == 1


async def test_sheet_quantity_decrease_applies_immediately_and_never_releases(
    session_factory: SF, test_settings: Settings, tmp_path: Path
) -> None:
    env = await build(session_factory, test_settings, tmp_path, [1])
    await env.take(0, 1)
    env.sheet.bump(-2)
    await env.sync()
    n = await env.nums()
    assert (n.available_qty, n.outstanding_qty) == (2, 1)  # min(3,5) - 1 : conservative
    await env.decide(acknowledge_difference=True, note="2 units damaged")
    n = await env.nums()
    assert (n.accepted_qty, n.outstanding_qty, n.available_qty) == (3, 1, 2)


async def test_reconciliation_confirmation_rules_and_audit(
    session_factory: SF, test_settings: Settings, tmp_path: Path
) -> None:
    env = await build(session_factory, test_settings, tmp_path, [2, 1])
    with pytest.raises(ValidationError, match="nothing to decide"):
        await env.decide()  # sheet already matches
    a1, _ = await env.take(0, 2)
    env.sheet.bump(-2)
    await env.sync()

    with pytest.raises(ConflictError, match="changed"):
        await env.decide(expected_imported_qty=99, reflected_allocation_ids=[a1])
    with pytest.raises(ValidationError, match="Nothing to confirm"):
        await env.decide(accept_imported=False, reflected_allocation_ids=[a1])

    event, _ = await env.decide(reflected_allocation_ids=[a1], note="matches")
    assert event["actor"] == "admin" and event["source"] == "admin_confirmation"
    assert event["sheet_source_key"] == "sarlz" and event["sheet_synced_at"] is not None
    assert (event["imported_qty"], event["previous_accepted_qty"], event["new_accepted_qty"]) == (
        3,
        5,
        3,
    )
    assert event["created_at"] is not None and event["note"] == "matches"

    # An already-confirmed allocation cannot be confirmed twice.
    with pytest.raises(ValidationError, match="already confirmed|do not belong"):
        await env.decide(reflected_allocation_ids=[a1])

    # A reversed allocation cannot be marked as reflected.
    a2, _ = await env.take(1, 1)
    async with env.sf() as s:
        await alloc.reverse_allocation(
            s, a2, reversal_type=AllocationReversalType.ADMIN_CORRECTION, reason="x", actor="admin"
        )
        await s.commit()
    env.sheet.bump(-1)
    await env.sync()
    with pytest.raises(ValidationError):
        await env.decide(reflected_allocation_ids=[a2])


async def test_history_is_append_only_and_idempotent(
    session_factory: SF, test_settings: Settings, tmp_path: Path
) -> None:
    env = await build(session_factory, test_settings, tmp_path, [2])
    a1, _ = await env.take(0, 2)
    env.sheet.bump(-2)
    await env.sync()
    async with session_factory() as s:
        e1, c1 = await reconcile.confirm_reconciliation(
            s,
            item_id=env.item_id,
            vendor_id=env.vendor_id,
            actor="admin",
            expected_imported_qty=3,
            accept_imported=True,
            reflected_allocation_ids=[a1],
            acknowledge_difference=False,
            note=None,
            idempotency_key="recon:double-click-1",
        )
        e2, c2 = await reconcile.confirm_reconciliation(
            s,
            item_id=env.item_id,
            vendor_id=env.vendor_id,
            actor="admin",
            expected_imported_qty=3,
            accept_imported=True,
            reflected_allocation_ids=[a1],
            acknowledge_difference=False,
            note=None,
            idempotency_key="recon:double-click-1",
        )
        await s.commit()
    assert (c1, c2) == (True, False) and e1.id == e2.id
    for stmt in (
        "UPDATE stock_reconciliation_events SET note='tampered'",
        "DELETE FROM stock_reconciliation_events",
        "UPDATE stock_reflected_allocations SET created_at = now()",
        "DELETE FROM stock_reflected_allocations",
    ):
        async with session_factory() as s:
            with pytest.raises(DBAPIError, match="append-only"):
                await s.execute(text(stmt))


async def test_manual_adjustments_are_tracked_separately_and_survive_sync(
    session_factory: SF, test_settings: Settings, tmp_path: Path
) -> None:
    env = await build(session_factory, test_settings, tmp_path, [1])

    async def adjust(qty: int, note: str = "stocktake") -> dict[str, Any]:
        async with session_factory() as s:
            ev, _ = await reconcile.adjust_stock(
                s, item_id=env.item_id, vendor_id=env.vendor_id, qty=qty, note=note, actor="admin"
            )
            out = reconcile.event_out(ev)
            await s.commit()
            return out

    ev = await adjust(+2)
    assert (ev["available_before"], ev["available_after"], ev["adjustment_qty"]) == (5, 7, 2)
    await env.sync()
    n = await env.nums()
    assert (n.imported_qty, n.adjustment_qty, n.available_qty) == (5, 2, 7)  # sheet untouched
    with pytest.raises(ValidationError, match="reason"):
        await adjust(-1, note="  ")
    with pytest.raises(ValidationError):
        await adjust(0)
    await adjust(-10)
    n = await env.nums()
    assert n.raw_available_qty == -3 and n.available_qty == 0  # clamped, never negative
    with pytest.raises(ValidationError, match="Insufficient stock"):
        await env.take(0, 1)
    async with session_factory() as s:
        assert (await s.scalar(select(func.count()).select_from(LedgerEntry))) == 0


# ---------------------------------------------------------------- concurrency
async def test_concurrent_allocations_and_reconciliation_cannot_oversell(
    session_factory: SF, test_settings: Settings, tmp_path: Path
) -> None:
    env = await build(session_factory, test_settings, tmp_path, [2] + [1] * 6)
    await env.take(0, 2)  # available 3
    env.sheet.bump(-1)
    await env.sync()  # imported 4, accepted 5 -> available min(4,5) - 2 = 2
    assert (await env.nums()).available_qty == 2

    async def attempt(idx: int) -> bool:
        try:
            await env.take(idx, 1)
            return True
        except (ValidationError, ConflictError):
            return False

    async def reconcile_now() -> bool:
        try:
            await env.decide(acknowledge_difference=True, note="concurrent")
            return True
        except (ValidationError, ConflictError):
            return False

    results = await asyncio.gather(*(attempt(i) for i in range(1, 7)), reconcile_now())
    assert results[:6].count(True) == 2  # exactly the 2 available units, however it interleaves
    n = await env.nums()
    assert n.outstanding_qty == 4 and n.available_qty == 0
    async with session_factory() as s:
        confirmed = await s.scalar(select(func.coalesce(func.sum(OrderItemAllocation.qty), 0)))
        assert confirmed == 4


# ------------------------------------------------- pools, MTF, snapshots (synthetic rows)
async def _synthetic(
    session_factory: SF, *, stock: dict[str, int], rate: str = "100.00", qty: int = 2
) -> tuple[World, UUID, UUID]:
    async with session_factory() as s:
        w = await seed_world(s)
        item = await make_item(s, w, "evo_mtf", stock=stock, rate=rate)
        oi = await _make_order_item(s, w.channel, title="Matte Cover", qty=qty)
        await confirm(s, w, oi, item)
        await s.commit()
        return w, item.id, oi.id


async def test_pools_stay_separate_and_mtf_never_creates_a_payable(session_factory: SF) -> None:
    w, item_id, oi_id = await _synthetic(session_factory, stock={"EVO": 3, "MTF": 2})
    a_mtf, _ = await allocate(session_factory, w, item_id, oi_id, "MTF", 2)

    async def pool(code: str) -> PoolNumbers:
        async with session_factory() as s:
            return (await compute_numbers(s, [item_id]))[(item_id, w.v[code].id)]

    # MTF stock is edited in the sheet to 0 (it was deducted there).
    async with session_factory() as s:
        level = await scalar_or_fail(
            s,
            select(InventoryStockLevel).where(
                InventoryStockLevel.inventory_item_id == item_id,
                InventoryStockLevel.owner_id == w.v["MTF"].id,
            ),
        )
        level.qty = 0
        await s.commit()
    assert (await pool("EVO")).available_qty == 3  # EVO untouched by MTF changes
    mtf = await pool("MTF")
    assert (mtf.imported_qty, mtf.accepted_qty, mtf.outstanding_qty, mtf.available_qty) == (
        0,
        2,
        2,
        0,
    )

    async with session_factory() as s:
        ev, _ = await reconcile.confirm_reconciliation(
            s,
            item_id=item_id,
            vendor_id=w.v["MTF"].id,
            actor="admin",
            expected_imported_qty=0,
            accept_imported=True,
            reflected_allocation_ids=[a_mtf],
            acknowledge_difference=False,
            note=None,
        )
        await s.commit()
    assert ev.unexplained_difference == 0
    assert (await pool("EVO")).available_qty == 3 and (await pool("MTF")).outstanding_qty == 0
    async with session_factory() as s:
        assert (await s.scalar(select(func.count()).select_from(LedgerEntry))) == 0  # nothing owed
        assert all(b.balance == 0 for b in await ledger.vendor_balances(s))


async def test_allocation_price_and_snapshot_survive_reconciliation(session_factory: SF) -> None:
    w, item_id, oi_id = await _synthetic(session_factory, stock={"EVO": 5}, rate="100.00", qty=2)
    a_id, _ = await allocate(session_factory, w, item_id, oi_id, "EVO", 2)
    async with session_factory() as s:
        item = await get_or_fail(s, InventoryItem, item_id)
        item.purchase_rate = Decimal("999.00")  # sheet price changes later
        level = await scalar_or_fail(
            s, select(InventoryStockLevel).where(InventoryStockLevel.inventory_item_id == item_id)
        )
        level.qty = 3  # and the sheet quantity drops by 2
        await s.commit()
    async with session_factory() as s:
        await reconcile.confirm_reconciliation(
            s,
            item_id=item_id,
            vendor_id=w.v["EVO"].id,
            actor="admin",
            expected_imported_qty=3,
            accept_imported=True,
            reflected_allocation_ids=[a_id],
            acknowledge_difference=False,
            note=None,
        )
        await s.commit()
    async with session_factory() as s:
        a = await get_or_fail(s, OrderItemAllocation, a_id)
        assert a.unit_vendor_price == Decimal("100.00") and a.payable_amount == Decimal("200.00")
        assert a.product_snapshot["price"]["unit_vendor_price"] == "100.00"
        assert a.product_snapshot["pool"]["breakdown_before"]["available_qty"] == 5
        assert (await s.scalar(select(LedgerEntry.amount))) == Decimal("200.00")


# ------------------------------------------------ H: reversal vs. "sheet already included it"
async def test_h_reversing_a_reflected_allocation_does_not_restore_stock(
    session_factory: SF, test_settings: Settings, tmp_path: Path
) -> None:
    """Allocation -> sheet already deducted it (confirmed) -> allocation reversed later.

    The sheet's lower quantity already accounts for those units, so reversing the allocation
    must NOT make them sellable again on its own. Otherwise stock would be counted twice.
    """
    env = await build(session_factory, test_settings, tmp_path, [2])
    alloc_id, _ = await env.take(0, 2)
    assert (await env.nums()).available_qty == 3

    env.sheet.bump(-2)  # the owner deducts the 2 allocated units in the sheet
    await env.sync()
    await env.decide(reflected_allocation_ids=[alloc_id], note="sheet already deducted it")
    n = await env.nums()
    assert (n.imported_qty, n.reflected_qty, n.outstanding_qty, n.available_qty) == (3, 2, 0, 3)
    events_before = (await env.counts())[1]

    async with env.sf() as s:  # the order is later returned: allocation reversed
        await alloc.reverse_allocation(
            s,
            alloc_id,
            reversal_type=AllocationReversalType.RETURN,
            reason="customer returned",
            actor="admin",
        )
        await s.commit()

    n = await env.nums()
    assert (n.allocated_qty, n.reflected_qty, n.outstanding_qty) == (0, 0, 0)
    assert n.imported_qty == 3 and n.available_qty == 3  # NOT 5: the sheet still says 3
    assert (await env.counts())[1] == events_before  # no hidden stock event was created
    async with env.sf() as s:  # the reflection decision itself stays on record
        assert (await s.scalar(select(func.count()).select_from(StockReflectedAllocation))) == 1

    # The goods really are back: the admin adds them back explicitly, with a reason.
    async with env.sf() as s:
        await reconcile.adjust_stock(
            s,
            item_id=env.item_id,
            vendor_id=env.vendor_id,
            qty=2,
            note="returned goods restocked",
            actor="admin",
        )
        await s.commit()
    assert (await env.nums()).available_qty == 5

    # A later sync of the same sheet changes nothing.
    await env.sync()
    assert (await env.nums()).available_qty == 5


async def test_reversing_an_allocation_the_sheet_never_included_restores_it(
    session_factory: SF, test_settings: Settings, tmp_path: Path
) -> None:
    env = await build(session_factory, test_settings, tmp_path, [2])
    alloc_id, _ = await env.take(0, 2)
    await env.sync()  # sheet unchanged: it does not know about the allocation
    assert (await env.nums()).available_qty == 3
    async with env.sf() as s:
        await alloc.reverse_allocation(
            s,
            alloc_id,
            reversal_type=AllocationReversalType.ADMIN_CORRECTION,
            reason="wrong item",
            actor="admin",
        )
        await s.commit()
    n = await env.nums()
    assert (n.outstanding_qty, n.available_qty) == (0, 5)  # the units were only reserved here
