"""Allocation, ledger, price-snapshot, MTF and concurrency rules (isolated test DB only)."""

import asyncio
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import ConflictError, ValidationError
from app.models import (
    AllocationReversalType,
    ColorMatchMode,
    DarazChannel,
    InventoryItem,
    InventorySource,
    InventoryStockLevel,
    LedgerEntry,
    LedgerEntryType,
    MappingStatus,
    OrderItemAllocation,
    ProductMapping,
    Vendor,
)
from app.models.enums import AllocationStatus
from app.services.finance import allocation as alloc
from app.services.finance import ledger
from app.services.matching.identity import build_daraz_identity_key, normalize_variation_value
from app.tests.helpers import get_or_fail, scalar_or_fail
from app.tests.test_matching_service import _make_order_item

SF = async_sessionmaker[AsyncSession]


class World:
    def __init__(self) -> None:
        self.channel: DarazChannel
        self.v: dict[str, Vendor] = {}
        self.src: dict[str, InventorySource] = {}


async def seed_world(session: AsyncSession) -> World:
    w = World()
    w.channel = DarazChannel(
        code=f"ch-{uuid.uuid4().hex[:6]}", name="Store", base_url="https://api.daraz.pk"
    )
    session.add(w.channel)
    w.v = {v.code: v for v in (await session.scalars(select(Vendor))).all()}
    w.src = {s.key: s for s in (await session.scalars(select(InventorySource))).all()}
    await session.flush()
    return w


async def make_item(
    session: AsyncSession,
    w: World,
    source_key: str,
    *,
    name: str = "Matte Cover",
    color: str = "Pink",
    rate: str | None = "100.00",
    stock: dict[str, int],
) -> InventoryItem:
    source = w.src[source_key]
    item = InventoryItem(
        source_id=source.id,
        external_key=uuid.uuid4().hex,
        identity_fingerprint=uuid.uuid4().hex * 2,
        source_row_number=1,
        name=name,
        normalized_name=normalize_variation_value(name),
        variation_text_raw=color,
        color_values_raw=[color],
        color_values_normalized=[normalize_variation_value(color)],
        purchase_rate=Decimal(rate) if rate else None,
        raw_row={},
    )
    session.add(item)
    await session.flush()
    for code, qty in stock.items():
        session.add(
            InventoryStockLevel(
                inventory_item_id=item.id,
                column_key=f"{code}-qty",
                owner_id=w.v[code].id,
                qty=qty,
            )
        )
    await session.flush()
    return item


async def confirm(session: AsyncSession, w: World, order_item: Any, item: InventoryItem) -> None:
    session.add(
        ProductMapping(
            channel_id=w.channel.id,
            identity_key=build_daraz_identity_key(order_item.title, order_item.variation_key),
            daraz_title=order_item.title,
            title_normalized=order_item.title.lower(),
            color_family_raw=order_item.color_family_raw,
            color_family_normalized=order_item.color_family_normalized,
            variation_key=order_item.variation_key or "",
            inventory_item_id=item.id,
            inventory_source_id=item.source_id,
            status=MappingStatus.CONFIRMED,
            color_match_mode=ColorMatchMode.EXACT,
        )
    )
    await session.flush()


async def setup(
    sf: SF,
    *,
    stock: dict[str, int],
    rate: str | None = "100.00",
    qty: int = 2,
    source: str = "evo_mtf",
) -> tuple[World, Any, Any]:
    async with sf() as s:
        w = await seed_world(s)
        item = await make_item(s, w, source, rate=rate, stock=stock)
        oi = await _make_order_item(s, w.channel, title="Matte Cover", qty=qty)
        await confirm(s, w, oi, item)
        await s.commit()
        return w, item.id, oi.id


async def allocate(
    sf: SF, w: World, item_id: Any, oi_id: Any, vendor_code: str, qty: int, **kw: Any
) -> tuple[Any, bool]:
    async with sf() as s:
        a, created = await alloc.create_inventory_allocation(
            s,
            order_item_id=oi_id,
            inventory_item_id=item_id,
            vendor_id=w.v[vendor_code].id,
            qty=qty,
            actor="admin",
            **kw,
        )
        await s.commit()
        return a.id, created


async def balance(sf: SF, code: str) -> Decimal:
    async with sf() as s:
        return next(b.balance for b in await ledger.vendor_balances(s) if b.code == code)


async def test_evo_allocation_posts_payable_at_vendor_price(session_factory: SF) -> None:
    w, item_id, oi_id = await setup(session_factory, stock={"EVO": 5, "MTF": 0})
    a_id, _ = await allocate(session_factory, w, item_id, oi_id, "EVO", 2)
    async with session_factory() as s:
        a = await get_or_fail(s, OrderItemAllocation, a_id)
        assert a.unit_vendor_price == Decimal("100.00") and a.payable_amount == Decimal("200.00")
        assert a.product_snapshot["daraz"]["color_family_raw"] == "Pink"
        assert a.product_snapshot["price"]["basis"] == "Vendor Price"
    assert await balance(session_factory, "EVO") == Decimal("200.00")


async def test_historical_allocation_unchanged_when_sheet_price_changes(
    session_factory: SF,
) -> None:
    w, item_id, oi_id = await setup(session_factory, stock={"EVO": 5})
    a_id, _ = await allocate(session_factory, w, item_id, oi_id, "EVO", 1)
    async with session_factory() as s:
        item = await get_or_fail(s, InventoryItem, item_id)
        item.purchase_rate = Decimal("999.00")
        await s.commit()
    async with session_factory() as s:
        a = await get_or_fail(s, OrderItemAllocation, a_id)
        assert a.unit_vendor_price == Decimal("100.00")
    assert await balance(session_factory, "EVO") == Decimal("100.00")


async def test_mtf_personal_stock_never_creates_payable(session_factory: SF) -> None:
    w, item_id, oi_id = await setup(session_factory, stock={"EVO": 0, "MTF": 3}, rate=None)
    a_id, _ = await allocate(session_factory, w, item_id, oi_id, "MTF", 2)
    async with session_factory() as s:
        a = await get_or_fail(s, OrderItemAllocation, a_id)
        assert a.is_personal and a.payable_amount == 0 and a.unit_vendor_price is None
        assert (await s.scalar(select(LedgerEntry.id).limit(1))) is None
    assert await balance(session_factory, "MTF") == Decimal("0.00")


async def test_database_blocks_ledger_entries_for_personal_vendor(session_factory: SF) -> None:
    w, *_ = await setup(session_factory, stock={"MTF": 1})
    async with session_factory() as s:
        s.add(
            LedgerEntry(
                vendor_id=w.v["MTF"].id,
                entry_type=LedgerEntryType.MANUAL_ADDITION,
                amount=Decimal("5"),
                effective_date=__import__("datetime").date.today(),
                description="x",
                created_by="t",
            )
        )
        with pytest.raises(DBAPIError, match="personal"):
            await s.flush()
    async with session_factory() as s:
        with pytest.raises(ValidationError, match="personal inventory"):
            await ledger.post_entry(
                s,
                vendor_id=w.v["MTF"].id,
                entry_type=LedgerEntryType.MANUAL_ADDITION,
                amount=Decimal("5"),
                description="x",
                actor="t",
            )


async def test_ledger_is_append_only_in_the_database(session_factory: SF) -> None:
    w, item_id, oi_id = await setup(session_factory, stock={"EVO": 5})
    await allocate(session_factory, w, item_id, oi_id, "EVO", 1)
    for stmt in ("UPDATE ledger_entries SET description='tampered'", "DELETE FROM ledger_entries"):
        async with session_factory() as s:
            with pytest.raises(DBAPIError, match="append-only"):
                await s.execute(text(stmt))
    async with session_factory() as s:
        with pytest.raises(DBAPIError, match="append-only"):
            await s.execute(text("TRUNCATE ledger_entries"))


async def test_allocation_snapshot_is_immutable_in_the_database(session_factory: SF) -> None:
    w, item_id, oi_id = await setup(session_factory, stock={"EVO": 5})
    a_id, _ = await allocate(session_factory, w, item_id, oi_id, "EVO", 1)
    for stmt in (
        "UPDATE order_item_allocations SET qty = 2, payable_amount = 200",
        "UPDATE order_item_allocations SET unit_vendor_price = 1, payable_amount = 1",
        "DELETE FROM order_item_allocations",
    ):
        async with session_factory() as s:
            with pytest.raises(DBAPIError):
                await s.execute(text(stmt))
    assert a_id


async def test_insufficient_stock_and_overallocation_are_rejected(session_factory: SF) -> None:
    w, item_id, oi_id = await setup(session_factory, stock={"EVO": 1}, qty=2)
    with pytest.raises(ValidationError, match="Insufficient stock: 1 available"):
        await allocate(session_factory, w, item_id, oi_id, "EVO", 2)
    await allocate(session_factory, w, item_id, oi_id, "EVO", 1)
    with pytest.raises(ValidationError, match="Insufficient stock: 0 available"):
        await allocate(session_factory, w, item_id, oi_id, "EVO", 1)


async def test_cannot_allocate_more_than_order_quantity(session_factory: SF) -> None:
    w, item_id, oi_id = await setup(session_factory, stock={"EVO": 10}, qty=2)
    await allocate(session_factory, w, item_id, oi_id, "EVO", 2)
    with pytest.raises(ValidationError, match="still unallocated"):
        await allocate(session_factory, w, item_id, oi_id, "EVO", 1)


async def test_missing_or_zero_vendor_price_blocks_external_only(session_factory: SF) -> None:
    for rate in (None, "0.00"):
        w, item_id, oi_id = await setup(session_factory, stock={"EVO": 3, "MTF": 3}, rate=rate)
        with pytest.raises(ValidationError, match="Vendor Price is missing or zero"):
            await allocate(session_factory, w, item_id, oi_id, "EVO", 1)
        await allocate(session_factory, w, item_id, oi_id, "MTF", 1)  # personal is fine


async def test_requires_confirmed_mapping_and_exact_color(session_factory: SF) -> None:
    async with session_factory() as s:
        w = await seed_world(s)
        item = await make_item(s, w, "evo_mtf", stock={"EVO": 5})
        oi = await _make_order_item(s, w.channel, title="Matte Cover", qty=1)
        await s.commit()
    with pytest.raises(ValidationError, match="No confirmed match"):
        await allocate(session_factory, w, item.id, oi.id, "EVO", 1)

    # A mapping confirmed for Pink must not be usable for a Blue order item (no color fallback).
    async with session_factory() as s:
        await confirm(s, w, oi, item)
        blue = await _make_order_item(
            s, w.channel, title="Matte Cover", variation_key="color_family=blue", color_raw="Blue"
        )
        await s.commit()
    with pytest.raises(ValidationError):
        await allocate(session_factory, w, item.id, blue.id, "EVO", 1)


async def test_missing_color_requires_manual_review(session_factory: SF) -> None:
    from app.models.enums import ColorExtractionStatus

    async with session_factory() as s:
        w = await seed_world(s)
        item = await make_item(s, w, "evo_mtf", stock={"EVO": 5})
        oi = await _make_order_item(
            s,
            w.channel,
            title="Matte Cover",
            color_raw=None,
            variation_key=None,
            color_status=ColorExtractionStatus.MISSING,
        )
        # A mapping cannot even exist without a color (DB NOT NULL), so none is created.
        await s.commit()
    with pytest.raises(ValidationError, match="Color Family is missing"):
        await allocate(session_factory, w, item.id, oi.id, "EVO", 1)


async def test_same_product_in_two_sources_is_never_merged(session_factory: SF) -> None:
    async with session_factory() as s:
        w = await seed_world(s)
        evo = await make_item(s, w, "evo_mtf", stock={"EVO": 1})
        sarlz = await make_item(s, w, "sarlz", stock={"SARLZ": 5}, rate="120.00")
        oi = await _make_order_item(s, w.channel, title="Matte Cover", qty=2)
        await confirm(s, w, oi, evo)  # only the EVO source is confirmed
        await s.commit()
    with pytest.raises(ValidationError, match="No confirmed match"):
        await allocate(session_factory, w, sarlz.id, oi.id, "SARLZ", 1)
    await allocate(session_factory, w, evo.id, oi.id, "EVO", 1)


async def test_reversal_is_linked_zeroes_balance_and_cannot_repeat(session_factory: SF) -> None:
    w, item_id, oi_id = await setup(session_factory, stock={"EVO": 5})
    a_id, _ = await allocate(session_factory, w, item_id, oi_id, "EVO", 2)
    async with session_factory() as s:
        await alloc.reverse_allocation(
            s,
            a_id,
            reversal_type=AllocationReversalType.RETURN,
            reason="customer returned",
            actor="admin",
        )
        await s.commit()
    async with session_factory() as s:
        a = await get_or_fail(s, OrderItemAllocation, a_id)
        assert a.status is AllocationStatus.REVERSED
        entries = (await s.scalars(select(LedgerEntry).order_by(LedgerEntry.created_at))).all()
        assert [e.entry_type for e in entries] == [
            LedgerEntryType.ALLOCATION_PAYABLE,
            LedgerEntryType.RETURN_CREDIT,
        ]
        assert entries[1].reverses_entry_id == entries[0].id
        assert entries[1].amount == -entries[0].amount
    assert await balance(session_factory, "EVO") == Decimal("0.00")
    async with session_factory() as s:
        with pytest.raises(ConflictError):
            await alloc.reverse_allocation(
                s,
                a_id,
                reversal_type=AllocationReversalType.ADMIN_CORRECTION,
                reason="x",
                actor="a",
            )
    # Stock is released again after a reversal.
    await allocate(session_factory, w, item_id, oi_id, "EVO", 2)


async def test_ledger_manual_entries_signs_reversal_and_idempotency(session_factory: SF) -> None:
    async with session_factory() as s:
        w = await seed_world(s)
        await s.commit()
    evo = w.v["EVO"].id
    async with session_factory() as s:
        _, c1 = await ledger.post_entry(
            s,
            vendor_id=evo,
            entry_type=LedgerEntryType.MANUAL_ADDITION,
            amount=Decimal("500"),
            description="opening balance",
            actor="a",
            idempotency_key="k1",
        )
        _, c2 = await ledger.post_entry(
            s,
            vendor_id=evo,
            entry_type=LedgerEntryType.MANUAL_ADDITION,
            amount=Decimal("500"),
            description="opening balance",
            actor="a",
            idempotency_key="k1",
        )
        assert (c1, c2) == (True, False)  # double-click does not double-post
        pay, _ = await ledger.post_entry(
            s,
            vendor_id=evo,
            entry_type=LedgerEntryType.PAYMENT,
            amount=Decimal("-200"),
            description="bank transfer",
            actor="a",
            reference="TX1",
        )
        for bad in (
            (LedgerEntryType.PAYMENT, Decimal("10")),
            (LedgerEntryType.MANUAL_ADDITION, Decimal("-10")),
            (LedgerEntryType.MANUAL_ADDITION, Decimal("0")),
            (LedgerEntryType.MANUAL_ADDITION, Decimal("1.234")),
        ):
            with pytest.raises(ValidationError):
                await ledger.post_entry(
                    s, vendor_id=evo, entry_type=bad[0], amount=bad[1], description="x", actor="a"
                )
        rev, _ = await ledger.reverse_entry(s, pay.id, actor="a", reason="wrong vendor")
        assert rev.amount == Decimal("200.00") and rev.reverses_entry_id == pay.id
        with pytest.raises(ConflictError):
            await ledger.reverse_entry(s, pay.id, actor="a", reason="again")
        with pytest.raises(ConflictError):
            await ledger.reverse_entry(s, rev.id, actor="a", reason="undo undo")
        await s.commit()
    assert await balance(session_factory, "EVO") == Decimal("500.00")


async def test_vendor_ledgers_are_separate(session_factory: SF) -> None:
    w, item_id, oi_id = await setup(session_factory, stock={"EVO": 5})
    await allocate(session_factory, w, item_id, oi_id, "EVO", 1)
    assert await balance(session_factory, "EVO") == Decimal("100.00")
    assert await balance(session_factory, "SARLZ") == Decimal("0.00")


async def test_allocation_idempotency_key_prevents_double_allocation(session_factory: SF) -> None:
    w, item_id, oi_id = await setup(session_factory, stock={"EVO": 5}, qty=2)
    a1, c1 = await allocate(session_factory, w, item_id, oi_id, "EVO", 1, idempotency_key="same")
    a2, c2 = await allocate(session_factory, w, item_id, oi_id, "EVO", 1, idempotency_key="same")
    assert a1 == a2 and (c1, c2) == (True, False)
    assert await balance(session_factory, "EVO") == Decimal("100.00")


async def test_concurrent_allocations_cannot_oversell(session_factory: SF) -> None:
    async with session_factory() as s:
        w = await seed_world(s)
        item = await make_item(s, w, "evo_mtf", stock={"EVO": 3})
        ois = []
        for _ in range(4):
            oi = await _make_order_item(s, w.channel, title="Matte Cover", qty=2)
            await confirm_if_needed(s, w, oi, item)
            ois.append(oi.id)
        await s.commit()

    async def attempt(oi_id: Any) -> bool:
        try:
            await allocate(session_factory, w, item.id, oi_id, "EVO", 2)
            return True
        except (ValidationError, ConflictError):
            return False

    results = await asyncio.gather(*(attempt(i) for i in ois))
    assert results.count(True) == 1  # 3 in stock: only one 2-unit allocation can win
    async with session_factory() as s:
        total = (
            await s.scalars(
                select(OrderItemAllocation.qty).where(
                    OrderItemAllocation.status == AllocationStatus.CONFIRMED
                )
            )
        ).all()
        assert sum(total) <= 3


_confirmed_cache: set[tuple[uuid.UUID, str]] = set()


async def confirm_if_needed(s: AsyncSession, w: World, oi: Any, item: InventoryItem) -> None:
    key = (item.id, build_daraz_identity_key(oi.title, oi.variation_key))
    if key not in _confirmed_cache:
        await confirm(s, w, oi, item)
        _confirmed_cache.add(key)


# The old 'only allocations after the latest sync count' heuristic was replaced by the
# independent reservation ledger; see test_stock_reconciliation.py for the new behaviour.


async def test_sourced_allocation_creates_sourcing_expense(session_factory: SF) -> None:
    from app.models import SourcingRequest

    async with session_factory() as s:
        w = await seed_world(s)
        other = Vendor(code="ALI", name="Ali Traders", is_personal=False, active=True)
        s.add(other)
        oi = await _make_order_item(s, w.channel, title="Matte Cover", qty=3)
        await s.flush()
        req = SourcingRequest(
            order_id=oi.order_id, order_item_id=oi.id, qty_required=3, created_by="a"
        )
        s.add(req)
        await s.flush()
        a = await alloc.create_sourced_allocation(
            s,
            order_item_id=oi.id,
            vendor_id=other.id,
            qty=3,
            unit_price=Decimal("75.50"),
            sourcing_request_id=req.id,
            actor="a",
        )
        with pytest.raises(ValidationError):
            await alloc.create_sourced_allocation(
                s,
                order_item_id=oi.id,
                vendor_id=w.v["MTF"].id,
                qty=1,
                unit_price=Decimal("10"),
                sourcing_request_id=req.id,
                actor="a",
            )
        await s.commit()
        assert a.payable_amount == Decimal("226.50")
        entry = await scalar_or_fail(s, select(LedgerEntry))
        assert entry.entry_type is LedgerEntryType.SOURCING_EXPENSE
        assert entry.vendor_id == other.id
