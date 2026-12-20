from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require_admin
from app.core.config import Settings, get_settings
from app.core.errors import DarazOAuthError
from app.db.session import get_session, get_session_factory
from app.models.daraz import DarazChannel, DarazSyncRun
from app.models.inventory import InventorySource, InventorySyncRun
from app.models.operations import AppUser
from app.schemas.daraz import (
    DarazChannelHealthOut,
    DarazIntegrationHealthOut,
    DarazOAuthCallbackOut,
    DarazOAuthStartOut,
    DarazSyncRunOut,
)
from app.schemas.inventory import (
    IntegrationHealthOut,
    SourceHealthOut,
    SyncRunOut,
)
from app.services.daraz.factory import build_daraz_client, daraz_configuration_health
from app.services.daraz.oauth import (
    complete_daraz_oauth_callback,
    resolved_daraz_redirect_uri,
    start_daraz_oauth,
)
from app.services.sheets.factory import sheets_configuration_health

router = APIRouter(prefix="/integrations", tags=["integrations"])


def _client_ip(request: Request) -> str:
    if request.client is None:
        return "unknown"
    return request.client.host


def _channel_health_out(
    channel: DarazChannel,
    daraz_run: DarazSyncRun | None,
) -> DarazChannelHealthOut:
    return DarazChannelHealthOut(
        id=channel.id,
        code=channel.code,
        name=channel.name,
        region=channel.region,
        base_url=channel.base_url,
        shop_id=channel.shop_id,
        seller_id=channel.seller_id,
        has_refresh_token=bool(channel.refresh_token_enc),
        access_token_configured=bool(channel.access_token_enc),
        refresh_token_configured=bool(channel.refresh_token_enc),
        status=channel.status.value,
        active=channel.active,
        token_expires_at=channel.token_expires_at,
        poll_watermark_at=channel.poll_watermark_at,
        last_reconciled_at=channel.last_reconciled_at,
        last_sync_run_id=daraz_run.id if daraz_run is not None else None,
        last_sync_status=daraz_run.status.value if daraz_run is not None else None,
        last_sync_at=(
            (daraz_run.finished_at or daraz_run.started_at) if daraz_run is not None else None
        ),
    )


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
    daraz_config = daraz_configuration_health(settings)
    daraz_channels = (await session.scalars(select(DarazChannel).order_by(DarazChannel.code))).all()
    channel_health: list[DarazChannelHealthOut] = []
    for channel in daraz_channels:
        daraz_run = await session.scalar(
            select(DarazSyncRun)
            .where(DarazSyncRun.channel_id == channel.id)
            .order_by(DarazSyncRun.started_at.desc())
            .limit(1)
        )
        channel_health.append(_channel_health_out(channel, daraz_run))

    return IntegrationHealthOut(
        sheets_mode=config_health.mode,
        read_only_scope=config_health.read_only_scope,
        service_account_file_configured=config_health.service_account_file_configured,
        sarlz_spreadsheet_id_configured=config_health.sarlz_spreadsheet_id_configured,
        evo_mtf_spreadsheet_id_configured=config_health.evo_mtf_spreadsheet_id_configured,
        fixture_directory_configured=config_health.fixture_directory_configured,
        ready=config_health.ready,
        sources=source_health,
        daraz=DarazIntegrationHealthOut(
            mode=daraz_config.mode,
            base_url=daraz_config.base_url,
            redirect_uri=resolved_daraz_redirect_uri(settings),
            app_key_configured=daraz_config.app_key_configured,
            app_secret_configured=daraz_config.app_secret_configured,
            access_token_configured=daraz_config.access_token_configured,
            refresh_token_configured=daraz_config.refresh_token_configured,
            fixture_directory_configured=daraz_config.fixture_directory_configured,
            ready=daraz_config.ready,
            channels=channel_health,
        ),
    )


@router.post("/daraz/oauth/start", response_model=DarazOAuthStartOut)
async def daraz_oauth_start(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[AppUser, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> DarazOAuthStartOut:
    result = await start_daraz_oauth(
        session,
        settings,
        user=user,
        ip_address=_client_ip(request),
    )
    return DarazOAuthStartOut(
        authorize_url=result.authorize_url,
        redirect_uri=result.redirect_uri,
        channel_code=result.channel_code,
        expires_at=result.expires_at,
    )


@router.get(
    "/daraz/oauth/callback",
    response_model=DarazOAuthCallbackOut,
)
async def daraz_oauth_callback(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
) -> DarazOAuthCallbackOut | RedirectResponse:
    accept = request.headers.get("accept", "")
    wants_json = "application/json" in accept and "text/html" not in accept
    ui_base = settings.app_base_url.rstrip("/")

    try:
        channel = await complete_daraz_oauth_callback(
            get_session_factory(),
            build_daraz_client(settings),
            settings,
            code=code,
            state=state,
            ip_address=_client_ip(request),
        )
    except DarazOAuthError as exc:
        if wants_json:
            raise
        return RedirectResponse(
            url=f"{ui_base}/integration?daraz_oauth=error&reason={exc.reason_code}",
            status_code=302,
        )

    if wants_json:
        return DarazOAuthCallbackOut(
            status="authorized",
            message="Daraz seller authorized. Encrypted tokens saved.",
            channel=_channel_health_out(channel, None),
        )
    return RedirectResponse(
        url=f"{ui_base}/integration?daraz_oauth=connected",
        status_code=302,
    )


@router.get("/daraz/sync-runs", response_model=list[DarazSyncRunOut])
async def list_daraz_sync_runs(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[AppUser, Depends(require_admin)],
    limit: int = Query(default=20, ge=1, le=100),
) -> list[DarazSyncRunOut]:
    runs = (
        await session.scalars(
            select(DarazSyncRun)
            .options(selectinload(DarazSyncRun.channel))
            .order_by(DarazSyncRun.started_at.desc())
            .limit(limit)
        )
    ).all()
    return [
        DarazSyncRunOut(
            id=run.id,
            channel_id=run.channel_id,
            channel_code=run.channel.code,
            channel_name=run.channel.name,
            status=run.status.value,
            ingest_source=run.ingest_source.value,
            query_mode=run.query_mode,
            orders_fetched=run.orders_fetched,
            orders_created=run.orders_created,
            orders_updated=run.orders_updated,
            items_upserted=run.items_upserted,
            missing_color_items=run.missing_color_items,
            ambiguous_color_items=run.ambiguous_color_items,
            quarantined_items=run.quarantined_items,
            warnings_count=len(run.warnings),
            error_summary=run.error_summary,
            started_at=run.started_at,
            finished_at=run.finished_at,
        )
        for run in runs
    ]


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
