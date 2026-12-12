from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require_admin
from app.core.config import Settings, get_settings
from app.db.session import get_session
from app.models.inventory import InventorySource, InventorySyncRun
from app.models.operations import AppUser
from app.schemas.inventory import (
    IntegrationHealthOut,
    SourceHealthOut,
    SyncRunOut,
)
from app.services.sheets.factory import sheets_configuration_health

router = APIRouter(prefix="/integrations", tags=["integrations"])


@router.get("/health", response_model=IntegrationHealthOut)
async def integration_health(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[AppUser, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> IntegrationHealthOut:
    config_health = sheets_configuration_health(settings)
    sources = (await session.scalars(select(InventorySource).order_by(InventorySource.key))).all()
    source_health: list[SourceHealthOut] = []
    for source in sources:
        run = await session.scalar(
            select(InventorySyncRun)
            .where(InventorySyncRun.source_id == source.id)
            .order_by(InventorySyncRun.started_at.desc())
            .limit(1)
        )
        source_health.append(
            SourceHealthOut(
                source_key=source.key,
                source_name=source.name,
                last_sync_run_id=run.id if run is not None else None,
                last_sync_status=run.status.value if run is not None else None,
                last_sync_at=(run.finished_at or run.started_at) if run is not None else None,
                schema_signature=source.schema_signature,
            )
        )
    return IntegrationHealthOut(
        sheets_mode=config_health.mode,
        read_only_scope=config_health.read_only_scope,
        service_account_file_configured=config_health.service_account_file_configured,
        sarlz_spreadsheet_id_configured=config_health.sarlz_spreadsheet_id_configured,
        evo_mtf_spreadsheet_id_configured=config_health.evo_mtf_spreadsheet_id_configured,
        fixture_directory_configured=config_health.fixture_directory_configured,
        ready=config_health.ready,
        sources=source_health,
    )


@router.get("/sync-runs", response_model=list[SyncRunOut])
async def list_sync_runs(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[AppUser, Depends(require_admin)],
    limit: int = Query(default=20, ge=1, le=100),
) -> list[SyncRunOut]:
    runs = (
        await session.scalars(
            select(InventorySyncRun)
            .options(selectinload(InventorySyncRun.source))
            .order_by(InventorySyncRun.started_at.desc())
            .limit(limit)
        )
    ).all()
    return [
        SyncRunOut(
            id=run.id,
            source_key=run.source.key,
            source_name=run.source.name,
            status=run.status.value,
            rows_read=run.rows_read,
            items_created=run.items_created,
            items_updated=run.items_updated,
            items_deactivated=run.items_deactivated,
            category_rows_skipped=run.category_rows_skipped,
            warnings_count=len(run.warnings),
            error_summary=run.error_summary,
            started_at=run.started_at,
            finished_at=run.finished_at,
        )
        for run in runs
    ]
