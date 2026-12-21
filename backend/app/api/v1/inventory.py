from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require_admin
from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError
from app.db.session import get_session, get_session_factory
from app.models.enums import IdentityStatus
from app.models.inventory import (
    InventoryItem,
    InventorySource,
    InventoryStockLevel,
    InventorySyncRun,
)
from app.models.operations import AppUser
from app.schemas.inventory import (
    InventoryItemListOut,
    InventoryItemOut,
    InventorySourceOut,
    InventoryWarningGroupOut,
    OwnerTotalOut,
    StockLevelOut,
    SyncResponse,
    SyncRunOut,
)
from app.services.sheets.config import configured_tab
from app.services.sheets.factory import build_sheets_reader
from app.services.sheets.sync import InventorySyncService, SyncRunResult

router = APIRouter(tags=["inventory"])


def _run_out(result: SyncRunResult) -> SyncRunOut:
    return SyncRunOut(
        id=result.id,
        source_key=result.source_key,
        source_name=result.source_name,
        status=result.status.value,
        rows_read=result.rows_read,
        items_created=result.items_created,
        items_updated=result.items_updated,
        items_deactivated=result.items_deactivated,
        category_rows_skipped=result.category_rows_skipped,
        warnings_count=result.warnings_count,
        error_summary=result.error_summary,
        started_at=result.started_at,
        finished_at=result.finished_at,
    )


def _item_out(item: InventoryItem) -> InventoryItemOut:
    owner_totals: dict[str, OwnerTotalOut] = {}
    for level in item.stock_levels:
        level_owner = level.owner
        existing = owner_totals.get(level_owner.code)
        if existing is None:
            owner_totals[level_owner.code] = OwnerTotalOut(
                owner_code=level_owner.code,
                owner_name=level_owner.name,
                is_personal=level_owner.is_personal,
                qty=level.qty,
            )
        else:
            existing.qty += level.qty
    item_owner = item.owner
    return InventoryItemOut(
        id=item.id,
        source_id=item.source_id,
        source_key=item.source.key,
        source_name=item.source.name,
        name=item.name,
        normalized_name=item.normalized_name,
        external_key=item.external_key,
        identity_fingerprint=item.identity_fingerprint,
        identity_status=item.identity_status.value,
        source_row_number=item.source_row_number,
        variation_text_raw=item.variation_text_raw,
        variation_text_normalized=item.variation_text_normalized,
        parsed_variations=item.parsed_variations,
        color_values_raw=item.color_values_raw,
        color_values_normalized=item.color_values_normalized,
        category_path=item.category_path,
        owner_code=item_owner.code if item_owner is not None else None,
        owner_name=item_owner.name if item_owner is not None else None,
        purchase_rate=item.purchase_rate,
        rate_available=item.rate_available,
        payable_eligible=item.payable_eligible,
        currency=item.currency,
        reported_total_quantity=item.reported_total_quantity,
        total_quantity_validation=item.total_quantity_validation.value,
        active=item.active,
        stock_levels=[
            StockLevelOut(
                column_key=level.column_key,
                owner_code=level.owner.code,
                owner_name=level.owner.name,
                is_personal=level.owner.is_personal,
                qty=level.qty,
            )
            for level in item.stock_levels
        ],
        owner_totals=sorted(owner_totals.values(), key=lambda total: total.owner_code),
        last_synced_at=item.last_synced_at,
    )


async def _latest_run(session: AsyncSession, source_id: UUID) -> InventorySyncRun | None:
    return await session.scalar(
        select(InventorySyncRun)
        .where(InventorySyncRun.source_id == source_id)
        .order_by(InventorySyncRun.started_at.desc())
        .limit(1)
    )


@router.get("/inventory/items", response_model=InventoryItemListOut)
async def list_inventory_items(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[AppUser, Depends(require_admin)],
    source_key: str | None = None,
    search: str | None = Query(default=None, max_length=120),
    active: bool | None = Query(default=True),
    identity_status: IdentityStatus | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> InventoryItemListOut:
    conditions: list[Any] = []
    if source_key is not None:
        conditions.append(InventoryItem.source.has(InventorySource.key == source_key))
    if search:
        conditions.append(InventoryItem.name.ilike(f"%{search.strip()}%"))
    if active is not None:
        conditions.append(InventoryItem.active.is_(active))
    if identity_status is not None:
        conditions.append(InventoryItem.identity_status == identity_status)

    total = await session.scalar(select(func.count(InventoryItem.id)).where(*conditions))
    items = (
        await session.scalars(
            select(InventoryItem)
            .where(*conditions)
            .options(
                selectinload(InventoryItem.source),
                selectinload(InventoryItem.owner),
                selectinload(InventoryItem.stock_levels).selectinload(InventoryStockLevel.owner),
            )
            .order_by(InventoryItem.name, InventoryItem.external_key)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return InventoryItemListOut(
        items=[_item_out(item) for item in items],
        total=int(total or 0),
        limit=limit,
        offset=offset,
    )


@router.get("/inventory/items/{item_id}", response_model=InventoryItemOut)
async def get_inventory_item(
    item_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[AppUser, Depends(require_admin)],
) -> InventoryItemOut:
    item = await session.scalar(
        select(InventoryItem)
        .where(InventoryItem.id == item_id)
        .options(
            selectinload(InventoryItem.source),
            selectinload(InventoryItem.owner),
            selectinload(InventoryItem.stock_levels).selectinload(InventoryStockLevel.owner),
        )
    )
    if item is None:
        raise NotFoundError("Inventory item not found")
    return _item_out(item)


@router.get("/inventory/sources", response_model=list[InventorySourceOut])
async def list_inventory_sources(
    settings: Annotated[Settings, Depends(get_settings)],
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[AppUser, Depends(require_admin)],
) -> list[InventorySourceOut]:
    sources = (await session.scalars(select(InventorySource).order_by(InventorySource.key))).all()
    output: list[InventorySourceOut] = []
    for source in sources:
        run = await _latest_run(session, source.id)
        output.append(
            InventorySourceOut(
                id=source.id,
                key=source.key,
                name=source.name,
                spreadsheet_id_env_ref=source.spreadsheet_id_env_ref,
                tab_name=configured_tab(source, settings),
                read_only=source.read_only,
                active=source.active,
                schema_signature=source.schema_signature,
                last_sync_run_id=run.id if run is not None else None,
                last_sync_status=run.status.value if run is not None else None,
                last_sync_at=((run.finished_at or run.started_at) if run is not None else None),
            )
        )
    return output


@router.get(
    "/inventory/validation-warnings",
    response_model=list[InventoryWarningGroupOut],
)
async def list_validation_warnings(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[AppUser, Depends(require_admin)],
) -> list[InventoryWarningGroupOut]:
    sources = (await session.scalars(select(InventorySource).order_by(InventorySource.key))).all()
    output: list[InventoryWarningGroupOut] = []
    for source in sources:
        run = await _latest_run(session, source.id)
        if run is None:
            continue
        output.append(
            InventoryWarningGroupOut(
                source_key=source.key,
                source_name=source.name,
                run_id=run.id,
                status=run.status.value,
                started_at=run.started_at,
                finished_at=run.finished_at,
                warnings=run.warnings,
                error_summary=run.error_summary,
            )
        )
    return output


@router.post("/inventory/sync", response_model=SyncResponse)
async def sync_inventory(
    _user: Annotated[AppUser, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> SyncResponse:
    reader = build_sheets_reader(settings)
    service = InventorySyncService(reader, get_session_factory(), settings)
    results = await service.sync_all(triggered_by=_user.username)
    return SyncResponse(runs=[_run_out(result) for result in results])
