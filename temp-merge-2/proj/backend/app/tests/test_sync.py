from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.models.enums import IdentityStatus, SyncRunStatus
from app.models.inventory import (
    InventoryItem,
    InventorySource,
    InventoryStockLevel,
    InventorySyncRun,
)
from app.models.vendor import Vendor
from app.services.sheets.sync import InventorySyncService


async def _counts(
    session_factory: async_sessionmaker[AsyncSession],
) -> tuple[int, int, int]:
    async with session_factory() as session:
        items = await session.scalar(select(func.count(InventoryItem.id)))
        levels = await session.scalar(select(func.count(InventoryStockLevel.id)))
        runs = await session.scalar(select(func.count(InventorySyncRun.id)))
    return int(items or 0), int(levels or 0), int(runs or 0)


async def test_sync_persists_both_sources_and_is_idempotent(
    sync_service: InventorySyncService,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    first = await sync_service.sync_all(triggered_by="test")
    assert len(first) == 2
    assert all(run.status is SyncRunStatus.SUCCEEDED for run in first)
    assert all(run.items_created > 0 for run in first)
    items, levels, runs = await _counts(session_factory)
    assert items == 11
    assert levels == 70
    assert runs == 2

    second = await sync_service.sync_all(triggered_by="test")
    assert len(second) == 2
    assert all(run.items_updated > 0 for run in second)
    items, levels, runs = await _counts(session_factory)
    assert items == 11
    assert levels == 70
    assert runs == 4


async def test_sync_preserves_owner_columns_and_personal_mtf(
    sync_service: InventorySyncService,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await sync_service.sync_all(triggered_by="test")
    async with session_factory() as session:
        item = await session.scalar(
            select(InventoryItem)
            .join(InventorySource)
            .where(
                InventorySource.key == "sarlz",
                InventoryItem.name == "Premium Handbag",
            )
            .options(
                selectinload(InventoryItem.owner),
                selectinload(InventoryItem.stock_levels).selectinload(InventoryStockLevel.owner),
            )
        )
        assert item is not None
        assert item.owner is not None
        assert item.owner.code == "SARLZ"
        levels = {level.column_key: level for level in item.stock_levels}
        assert levels["Taha Qty"].qty == 3
        assert levels["Taha Qty"].owner.code == "SARLZ"

        personal = await session.scalar(
            select(InventoryItem)
            .join(InventorySource)
            .where(
                InventorySource.key == "evo_mtf",
                InventoryItem.name == "MTF Personal Notebook",
            )
            .options(
                selectinload(InventoryItem.stock_levels).selectinload(InventoryStockLevel.owner)
            )
        )
        assert personal is not None
        mtf_level = next(level for level in personal.stock_levels if level.column_key == "MTF")
        assert mtf_level.qty == 3
        assert mtf_level.owner.code == "MTF"
        assert mtf_level.owner.is_personal is True


async def test_duplicate_rows_remain_separate_and_flagged(
    sync_service: InventorySyncService,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await sync_service.sync_all(triggered_by="test")
    async with session_factory() as session:
        duplicates = (
            await session.scalars(
                select(InventoryItem).where(
                    InventoryItem.identity_status == IdentityStatus.DUPLICATE_UNRESOLVED
                )
            )
        ).all()
    assert len(duplicates) == 4
    assert len({item.external_key for item in duplicates}) == 4
    assert all(item.payable_eligible is False for item in duplicates)


async def test_missing_or_invalid_rate_is_not_payable(
    sync_service: InventorySyncService,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await sync_service.sync_all(triggered_by="test")
    async with session_factory() as session:
        travel_kit = await session.scalar(
            select(InventoryItem).where(InventoryItem.name == "Travel Kit Pro")
        )
        assert travel_kit is not None
        assert travel_kit.purchase_rate is None
        assert travel_kit.rate_available is False
        assert travel_kit.payable_eligible is False

        priced = await session.scalar(
            select(InventoryItem).where(InventoryItem.name == "Gel Pen Set")
        )
        assert priced is not None
        assert priced.payable_eligible is True


async def test_reference_data_is_seeded_with_read_only_sources(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        vendors = (await session.scalars(select(Vendor))).all()
        sources = (await session.scalars(select(InventorySource))).all()
    assert {vendor.code for vendor in vendors} == {"SARLZ", "EVO", "MTF"}
    assert {source.key for source in sources} == {"sarlz", "evo_mtf"}
    assert all(source.read_only for source in sources)
