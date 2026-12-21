import hashlib
import logging
import re
import traceback
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.core.errors import (
    ApplicationError,
    ConfigurationError,
    DarazTokenError,
    NotFoundError,
    ValidationError,
)
from app.core.logging import redact_value
from app.db.locks import advisory_lock
from app.models.daraz import (
    DarazChannel,
    DarazOrder,
    DarazOrderItem,
    DarazSyncRun,
    OrderStatusHistory,
)
from app.models.enums import (
    ColorExtractionStatus,
    DarazChannelStatus,
    JobRunStatus,
    OrderIngestSource,
    SyncRunStatus,
)
from app.models.inventory import InventoryItem
from app.models.operations import JobRun
from app.services.audit import record_audit
from app.services.daraz.client import DarazClientAdapter
from app.services.daraz.normalize import (
    extract_shipping_location,
    extract_status_list,
    extract_variation_and_color,
    get_order_sync_allowed_statuses,
    get_order_sync_api_filters,
    is_order_sync_status_allowed,
    normalize_order_status,
    parse_decimal,
    parse_positive_qty,
    parse_utc_datetime,
    sanitize_daraz_payload,
)
from app.services.daraz.tokens import (
    ensure_daraz_channel,
    refresh_channel_token,
    resolve_access_token,
    token_expires_soon,
)
from app.services.matching.service import _load_active_inventory_items, evaluate_order_item

logger = logging.getLogger(__name__)

SyncStage = Literal["setup", "fetch", "parse", "load", "upsert", "matching", "commit"]
_sync_stage: ContextVar[SyncStage] = ContextVar("daraz_sync_stage", default="setup")

PAGE_SIZE = 100
MAX_OFFSET = 5000
MAX_COUNT_BEFORE_SPLIT = 4500
ITEMS_BATCH_SIZE = 50
RECONCILE_MAX_PAGES_PER_STATUS = 5
RECONCILE_LOCAL_BATCH_LIMIT = 100


@dataclass(frozen=True)
class DarazSyncRunResult:
    id: UUID
    channel_id: UUID
    channel_code: str
    channel_name: str
    status: SyncRunStatus
    ingest_source: OrderIngestSource
    query_mode: str
    orders_fetched: int
    orders_created: int
    orders_updated: int
    items_upserted: int
    missing_color_items: int
    ambiguous_color_items: int
    quarantined_items: int
    warnings_count: int
    error_summary: str | None
    started_at: datetime
    finished_at: datetime | None


class DarazOrderSyncService:
    def __init__(
        self,
        client: DarazClientAdapter,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self._client = client
        self._session_factory = session_factory
        self._settings = settings

    async def sync_default_channel(
        self,
        *,
        triggered_by: str = "manual",
        lookback_days: int | None = None,
        force_full_backfill: bool = False,
    ) -> DarazSyncRunResult:
        async with self._session_factory() as session:
            channel = await ensure_daraz_channel(session, self._settings)
            await session.commit()
            channel_id = channel.id
        return await self.sync_channel(
            channel_id,
            triggered_by=triggered_by,
            lookback_days=lookback_days,
            force_full_backfill=force_full_backfill,
        )

    async def sync_channel(
        self,
        channel_id: UUID,
        *,
        triggered_by: str = "manual",
        lookback_days: int | None = None,
        force_full_backfill: bool = False,
    ) -> DarazSyncRunResult:
        ingest_source = (
            OrderIngestSource.MANUAL
            if triggered_by not in ("worker", "scheduler", "system")
            else OrderIngestSource.POLL
        )
        async with self._session_factory() as lock_session:
            async with advisory_lock(lock_session, f"daraz_order_sync:{channel_id}") as acquired:
                if not acquired:
                    raise ConfigurationError(
                        "A Daraz order sync is already running for this channel."
                    )
                return await self._run_locked_poll(
                    channel_id=channel_id,
                    triggered_by=triggered_by,
                    ingest_source=ingest_source,
                    lookback_days=lookback_days,
                    force_full_backfill=force_full_backfill,
                )

    async def reconcile_open_orders(
        self,
        channel_id: UUID | None = None,
        *,
        triggered_by: str = "worker",
        lookback_days: int | None = None,
    ) -> DarazSyncRunResult:
        """Bounded, idempotent reconciliation for older non-terminal orders."""
        async with self._session_factory() as session:
            if channel_id is None:
                channel = await ensure_daraz_channel(session, self._settings)
                await session.commit()
                target_channel_id = channel.id
            else:
                target_channel_id = channel_id

        async with self._session_factory() as lock_session:
            async with advisory_lock(
                lock_session, f"daraz_order_reconcile:{target_channel_id}"
            ) as acquired:
                if not acquired:
                    raise ConfigurationError(
                        "A Daraz open-order reconciliation is already running for this channel."
                    )
                return await self._run_locked_reconcile(
                    channel_id=target_channel_id,
                    triggered_by=triggered_by,
                    lookback_days=lookback_days,
                )

    async def reprocess_order(
        self,
        order_id: UUID,
        *,
        actor: str,
    ) -> DarazOrder:
        """Re-fetch a single order and items from Daraz and refresh normalization/history."""
        async with self._session_factory() as session:
            existing = await session.scalar(
                select(DarazOrder)
                .where(DarazOrder.id == order_id)
                .options(selectinload(DarazOrder.channel))
            )
            if existing is None:
                raise NotFoundError("Order not found")
            existing_statuses = existing.platform_statuses or [existing.platform_status]
            if not is_order_sync_status_allowed(
                {"statuses": existing_statuses},
                whitelist_statuses_enabled=self._settings.daraz_whitelist_statuses_enabled,
            ):
                raise ValidationError("Order status is not enabled for reprocessing.")
            channel_id = existing.channel_id
            platform_order_id = existing.platform_order_id
            before_status = existing.platform_status

        order_resp = await self._call_with_token_retry(
            channel_id,
            lambda token: self._client.get_order(access_token=token, order_id=platform_order_id),
        )
        raw_order = order_resp.get("data")
        if not isinstance(raw_order, dict):
            raise ConfigurationError("Daraz returned an invalid single-order payload")
        if not is_order_sync_status_allowed(
            raw_order,
            whitelist_statuses_enabled=self._settings.daraz_whitelist_statuses_enabled,
        ):
            raise ValidationError("Order status is not enabled for reprocessing.")
        items_resp = await self._call_with_token_retry(
            channel_id,
            lambda token: self._client.get_order_items(
                access_token=token, order_id=platform_order_id
            ),
        )
        raw_items = _extract_order_items_list(items_resp)

        async with self._session_factory() as session:
            now = datetime.now(UTC)
            warnings: list[dict[str, Any]] = []
            counters = _RunCounters()
            inventory_snapshot = await _load_active_inventory_items(session)
            await self._upsert_order_bundle(
                session=session,
                channel_id=channel_id,
                raw_order=raw_order,
                raw_items=raw_items,
                ingest_source=OrderIngestSource.MANUAL,
                now=now,
                warnings=warnings,
                counters=counters,
                inventory_items=inventory_snapshot,
            )
            refreshed = await session.scalar(
                select(DarazOrder)
                .where(
                    DarazOrder.channel_id == channel_id,
                    DarazOrder.platform_order_id == platform_order_id,
                )
                .options(
                    selectinload(DarazOrder.items),
                    selectinload(DarazOrder.status_history),
                    selectinload(DarazOrder.channel),
                )
            )
            if refreshed is None:
                raise ConfigurationError("Order could not be reloaded after reprocessing")
            record_audit(
                session,
                action="daraz.order_reprocessed",
                entity_type="daraz_order",
                entity_id=str(refreshed.id),
                actor=actor,
                before_state={"platform_status": before_status},
                after_state={
                    "platform_status": refreshed.platform_status,
                    "normalized_status": refreshed.normalized_status.value,
                    "items_count": len(refreshed.items),
                },
            )
            await session.commit()
            return refreshed

    async def _run_locked_poll(
        self,
        *,
        channel_id: UUID,
        triggered_by: str,
        ingest_source: OrderIngestSource,
        lookback_days: int | None,
        force_full_backfill: bool,
    ) -> DarazSyncRunResult:
        now = datetime.now(UTC)
        async with self._session_factory() as session:
            channel = await session.get(DarazChannel, channel_id)
            if channel is None:
                raise ConfigurationError("Daraz channel no longer exists")
            if not channel.active:
                raise ConfigurationError(f"Daraz channel '{channel.code}' is disabled")

            watermark_before = None if force_full_backfill else channel.poll_watermark_at
            if watermark_before is None:
                days = lookback_days or self._settings.daraz_initial_lookback_days
                window_start = now - timedelta(days=days)
                query_mode = "created_after"
            else:
                window_start = watermark_before - timedelta(
                    minutes=self._settings.daraz_poll_overlap_minutes
                )
                query_mode = "update_after"

            job_run = JobRun(
                job_type="daraz_order_poll",
                status=JobRunStatus.RUNNING,
                triggered_by=triggered_by,
                started_at=now,
                stats={"channel_code": channel.code, "query_mode": query_mode},
            )
            session.add(job_run)
            await session.flush()

            sync_run = DarazSyncRun(
                channel_id=channel.id,
                job_run_id=job_run.id,
                status=SyncRunStatus.RUNNING,
                ingest_source=ingest_source,
                triggered_by=triggered_by,
                query_mode=query_mode,
                window_start_at=window_start,
                window_end_at=now,
                watermark_before=watermark_before,
                started_at=now,
            )
            session.add(sync_run)
            await session.flush()
            run_id = sync_run.id
            job_run_id = job_run.id
            channel_code = channel.code
            channel_name = channel.name
            if triggered_by not in ("worker", "scheduler", "system"):
                record_audit(
                    session,
                    action="daraz.sync_started",
                    entity_type="daraz_sync_run",
                    entity_id=str(run_id),
                    actor=triggered_by,
                    after_state={"query_mode": query_mode, "channel_code": channel_code},
                )
            await session.commit()

        counters = _RunCounters()
        warnings: list[dict[str, Any]] = []
        stage_token = _sync_stage.set("fetch")
        try:
            max_updated_at = await self._fetch_and_persist_window(
                channel_id=channel_id,
                query_mode=query_mode,
                window_start=window_start,
                window_end=now,
                ingest_source=ingest_source,
                counters=counters,
                warnings=warnings,
            )
            watermark_after = (
                min(max_updated_at, now)
                if max_updated_at is not None
                else (watermark_before if watermark_before is not None else now)
            )
            finished = datetime.now(UTC)
            _set_sync_stage("load")
            async with self._session_factory() as session:
                saved_channel = await session.get(DarazChannel, channel_id)
                saved_sync_run = await session.get(DarazSyncRun, run_id)
                saved_job_run = await session.get(JobRun, job_run_id)
                if saved_channel is not None:
                    saved_channel.poll_watermark_at = watermark_after
                    saved_channel.last_sync_run_id = run_id
                    saved_channel.status = DarazChannelStatus.ACTIVE
                if saved_sync_run is not None:
                    _populate_run_success(
                        saved_sync_run,
                        finished=finished,
                        watermark_after=watermark_after,
                        counters=counters,
                        warnings=warnings,
                    )
                if saved_job_run is not None:
                    saved_job_run.status = JobRunStatus.SUCCEEDED
                    saved_job_run.finished_at = finished
                    saved_job_run.stats = counters.as_dict()
                _set_sync_stage("commit")
                await session.commit()
            return DarazSyncRunResult(
                id=run_id,
                channel_id=channel_id,
                channel_code=channel_code,
                channel_name=channel_name,
                status=SyncRunStatus.SUCCEEDED,
                ingest_source=ingest_source,
                query_mode=query_mode,
                orders_fetched=counters.orders_fetched,
                orders_created=counters.orders_created,
                orders_updated=counters.orders_updated,
                items_upserted=counters.items_upserted,
                missing_color_items=counters.missing_color_items,
                ambiguous_color_items=counters.ambiguous_color_items,
                quarantined_items=counters.quarantined_items,
                warnings_count=len(warnings),
                error_summary=None,
                started_at=now,
                finished_at=finished,
            )
        except Exception as exc:
            finished = datetime.now(UTC)
            safe_msg = _safe_error(exc)[:1000]
            if isinstance(exc, ApplicationError):
                logger.error(
                    "Daraz order sync failed",
                    extra={
                        "event": "daraz_order_sync_failed",
                        "error_code": exc.code,
                    },
                )
            else:
                _log_unexpected_sync_failure(
                    exc,
                    stage=_sync_stage.get(),
                    sync_run_id=run_id,
                )
            async with self._session_factory() as session:
                failed_channel = await session.get(DarazChannel, channel_id)
                failed_sync_run = await session.get(DarazSyncRun, run_id)
                failed_job_run = await session.get(JobRun, job_run_id)
                if failed_channel is not None and isinstance(exc, DarazTokenError):
                    failed_channel.status = DarazChannelStatus.TOKEN_EXPIRED
                if failed_sync_run is not None:
                    failed_sync_run.status = SyncRunStatus.FAILED
                    failed_sync_run.finished_at = finished
                    failed_sync_run.orders_fetched = counters.orders_fetched
                    failed_sync_run.orders_created = counters.orders_created
                    failed_sync_run.orders_updated = counters.orders_updated
                    failed_sync_run.items_upserted = counters.items_upserted
                    failed_sync_run.missing_color_items = counters.missing_color_items
                    failed_sync_run.ambiguous_color_items = counters.ambiguous_color_items
                    failed_sync_run.quarantined_items = counters.quarantined_items
                    failed_sync_run.warnings = warnings
                    failed_sync_run.error_summary = safe_msg
                if failed_job_run is not None:
                    failed_job_run.status = JobRunStatus.FAILED
                    failed_job_run.finished_at = finished
                    failed_job_run.error_summary = safe_msg
                    failed_job_run.stats = counters.as_dict()
                await session.commit()
            return DarazSyncRunResult(
                id=run_id,
                channel_id=channel_id,
                channel_code=channel_code,
                channel_name=channel_name,
                status=SyncRunStatus.FAILED,
                ingest_source=ingest_source,
                query_mode=query_mode,
                orders_fetched=counters.orders_fetched,
                orders_created=counters.orders_created,
                orders_updated=counters.orders_updated,
                items_upserted=counters.items_upserted,
                missing_color_items=counters.missing_color_items,
                ambiguous_color_items=counters.ambiguous_color_items,
                quarantined_items=counters.quarantined_items,
                warnings_count=len(warnings),
                error_summary=safe_msg,
                started_at=now,
                finished_at=finished,
            )
        finally:
            _sync_stage.reset(stage_token)

    async def _run_locked_reconcile(
        self,
        *,
        channel_id: UUID,
        triggered_by: str,
        lookback_days: int | None,
    ) -> DarazSyncRunResult:
        now = datetime.now(UTC)
        days = lookback_days or self._settings.daraz_reconcile_lookback_days
        window_start = now - timedelta(days=days)
        async with self._session_factory() as session:
            channel = await session.get(DarazChannel, channel_id)
            if channel is None:
                raise ConfigurationError("Daraz channel no longer exists")
            if not channel.active:
                raise ConfigurationError(f"Daraz channel '{channel.code}' is disabled")
            job_run = JobRun(
                job_type="daraz_open_order_reconcile",
                status=JobRunStatus.RUNNING,
                triggered_by=triggered_by,
                started_at=now,
                stats={"channel_code": channel.code},
            )
            session.add(job_run)
            await session.flush()

            sync_run = DarazSyncRun(
                channel_id=channel.id,
                job_run_id=job_run.id,
                status=SyncRunStatus.RUNNING,
                ingest_source=OrderIngestSource.RECONCILE,
                triggered_by=triggered_by,
                query_mode="open_reconcile",
                window_start_at=window_start,
                window_end_at=now,
                watermark_before=channel.poll_watermark_at,
                started_at=now,
            )
            session.add(sync_run)
            await session.flush()
            run_id = sync_run.id
            job_run_id = job_run.id
            channel_code = channel.code
            channel_name = channel.name
            watermark_snapshot = channel.poll_watermark_at
            await session.commit()

        counters = _RunCounters()
        warnings: list[dict[str, Any]] = []
        stage_token = _sync_stage.set("fetch")
        try:
            # 1. Remote sweep for older non-terminal orders (especially ready_to_ship)
            # whose updated_at did not advance into update_after polling windows.
            seen_remote_ids: set[str] = set()
            reconcile_statuses = get_order_sync_api_filters(
                whitelist_statuses_enabled=self._settings.daraz_whitelist_statuses_enabled
            )
            for daraz_status in reconcile_statuses:
                offset = 0
                for _page in range(RECONCILE_MAX_PAGES_PER_STATUS):
                    _set_sync_stage("fetch")
                    resp = await self._call_with_token_retry(
                        channel_id,
                        lambda token, s=daraz_status, off=offset: self._client.get_orders(
                            access_token=token,
                            created_after=window_start.isoformat(),
                            created_before=now.isoformat(),
                            status=s,
                            limit=PAGE_SIZE,
                            offset=off,
                            sort_by="created_at",
                            sort_direction="ASC",
                        ),
                    )
                    _set_sync_stage("parse")
                    orders = _extract_orders_list(resp)
                    if not orders:
                        break
                    fresh_orders = [
                        order
                        for order in orders
                        if str(order.get("order_id") or "")
                        and str(order.get("order_id")) not in seen_remote_ids
                    ]
                    for order in fresh_orders:
                        seen_remote_ids.add(str(order["order_id"]))
                    if fresh_orders:
                        await self._persist_orders_page(
                            channel_id=channel_id,
                            orders=fresh_orders,
                            ingest_source=OrderIngestSource.RECONCILE,
                            now=now,
                            counters=counters,
                            warnings=warnings,
                        )
                    if len(orders) < PAGE_SIZE or offset + PAGE_SIZE > MAX_OFFSET:
                        break
                    offset += PAGE_SIZE

            # 2. Refresh stale local allowed-status orders that the remote sweep omitted.
            _set_sync_stage("load")
            async with self._session_factory() as session:
                stale_open_ids = (
                    await session.scalars(
                        select(DarazOrder.platform_order_id)
                        .where(
                            DarazOrder.channel_id == channel_id,
                            DarazOrder.normalized_status.in_(
                                get_order_sync_allowed_statuses(
                                    whitelist_statuses_enabled=self._settings.daraz_whitelist_statuses_enabled
                                )
                            ),
                        )
                        .order_by(DarazOrder.last_synced_at.asc())
                        .limit(RECONCILE_LOCAL_BATCH_LIMIT)
                    )
                ).all()

            pending_local = [oid for oid in stale_open_ids if oid not in seen_remote_ids]
            if pending_local:
                local_orders: list[dict[str, Any]] = []
                for oid in pending_local:
                    try:
                        _set_sync_stage("fetch")
                        single = await self._call_with_token_retry(
                            channel_id,
                            lambda token, target=oid: self._client.get_order(
                                access_token=token, order_id=target
                            ),
                        )
                        _set_sync_stage("parse")
                        order_data = single.get("data")
                        if isinstance(order_data, dict) and order_data.get("order_id"):
                            local_orders.append(order_data)
                    except ApplicationError as exc:
                        warnings.append(
                            {
                                "code": "reconcile_order_fetch_failed",
                                "order_id": oid,
                                "message": exc.message,
                            }
                        )
                if local_orders:
                    await self._persist_orders_page(
                        channel_id=channel_id,
                        orders=local_orders,
                        ingest_source=OrderIngestSource.RECONCILE,
                        now=now,
                        counters=counters,
                        warnings=warnings,
                    )

            finished = datetime.now(UTC)
            _set_sync_stage("load")
            async with self._session_factory() as session:
                saved_channel = await session.get(DarazChannel, channel_id)
                saved_sync_run = await session.get(DarazSyncRun, run_id)
                saved_job_run = await session.get(JobRun, job_run_id)
                if saved_channel is not None:
                    saved_channel.last_reconciled_at = finished
                    saved_channel.last_sync_run_id = run_id
                if saved_sync_run is not None:
                    _populate_run_success(
                        saved_sync_run,
                        finished=finished,
                        watermark_after=watermark_snapshot,
                        counters=counters,
                        warnings=warnings,
                    )
                if saved_job_run is not None:
                    saved_job_run.status = JobRunStatus.SUCCEEDED
                    saved_job_run.finished_at = finished
                    saved_job_run.stats = counters.as_dict()
                _set_sync_stage("commit")
                await session.commit()

            return DarazSyncRunResult(
                id=run_id,
                channel_id=channel_id,
                channel_code=channel_code,
                channel_name=channel_name,
                status=SyncRunStatus.SUCCEEDED,
                ingest_source=OrderIngestSource.RECONCILE,
                query_mode="open_reconcile",
                orders_fetched=counters.orders_fetched,
                orders_created=counters.orders_created,
                orders_updated=counters.orders_updated,
                items_upserted=counters.items_upserted,
                missing_color_items=counters.missing_color_items,
                ambiguous_color_items=counters.ambiguous_color_items,
                quarantined_items=counters.quarantined_items,
                warnings_count=len(warnings),
                error_summary=None,
                started_at=now,
                finished_at=finished,
            )
        except Exception as exc:
            finished = datetime.now(UTC)
            safe_msg = _safe_error(exc)[:1000]
            if isinstance(exc, ApplicationError):
                logger.error(
                    "Daraz order reconciliation failed",
                    extra={
                        "event": "daraz_order_reconcile_failed",
                        "error_code": exc.code,
                    },
                )
            else:
                _log_unexpected_sync_failure(
                    exc,
                    stage=_sync_stage.get(),
                    sync_run_id=run_id,
                )
            async with self._session_factory() as session:
                failed_sync_run = await session.get(DarazSyncRun, run_id)
                failed_job_run = await session.get(JobRun, job_run_id)
                if failed_sync_run is not None:
                    failed_sync_run.status = SyncRunStatus.FAILED
                    failed_sync_run.finished_at = finished
                    failed_sync_run.warnings = warnings
                    failed_sync_run.error_summary = safe_msg
                if failed_job_run is not None:
                    failed_job_run.status = JobRunStatus.FAILED
                    failed_job_run.finished_at = finished
                    failed_job_run.error_summary = safe_msg
                await session.commit()
            return DarazSyncRunResult(
                id=run_id,
                channel_id=channel_id,
                channel_code=channel_code,
                channel_name=channel_name,
                status=SyncRunStatus.FAILED,
                ingest_source=OrderIngestSource.RECONCILE,
                query_mode="open_reconcile",
                orders_fetched=counters.orders_fetched,
                orders_created=counters.orders_created,
                orders_updated=counters.orders_updated,
                items_upserted=counters.items_upserted,
                missing_color_items=counters.missing_color_items,
                ambiguous_color_items=counters.ambiguous_color_items,
                quarantined_items=counters.quarantined_items,
                warnings_count=len(warnings),
                error_summary=safe_msg,
                started_at=now,
                finished_at=finished,
            )
        finally:
            _sync_stage.reset(stage_token)

    async def _fetch_and_persist_window(
        self,
        *,
        channel_id: UUID,
        query_mode: str,
        window_start: datetime,
        window_end: datetime,
        ingest_source: OrderIngestSource,
        counters: "_RunCounters",
        warnings: list[dict[str, Any]],
        depth: int = 0,
    ) -> datetime | None:
        seen_ids: set[str] = set()
        max_updated: datetime | None = None
        for status_filter in get_order_sync_api_filters(
            whitelist_statuses_enabled=self._settings.daraz_whitelist_statuses_enabled
        ):
            status_max = await self._fetch_and_persist_status_window(
                channel_id=channel_id,
                query_mode=query_mode,
                window_start=window_start,
                window_end=window_end,
                ingest_source=ingest_source,
                counters=counters,
                warnings=warnings,
                status_filter=status_filter,
                seen_ids=seen_ids,
                depth=depth,
            )
            max_updated = _max_dt(max_updated, status_max)
        return max_updated

    async def _fetch_and_persist_status_window(
        self,
        *,
        channel_id: UUID,
        query_mode: str,
        window_start: datetime,
        window_end: datetime,
        ingest_source: OrderIngestSource,
        counters: "_RunCounters",
        warnings: list[dict[str, Any]],
        status_filter: str,
        seen_ids: set[str],
        depth: int,
    ) -> datetime | None:
        sort_by = "updated_at" if query_mode == "update_after" else "created_at"
        _set_sync_stage("fetch")
        first_resp = await self._call_orders_window(
            channel_id=channel_id,
            query_mode=query_mode,
            window_start=window_start,
            window_end=window_end,
            offset=0,
            sort_by=sort_by,
            status_filter=status_filter,
        )
        _set_sync_stage("parse")
        total_reported = _extract_count_total(first_resp)
        span_seconds = (window_end - window_start).total_seconds()
        if (
            total_reported is not None
            and total_reported > MAX_COUNT_BEFORE_SPLIT
            and span_seconds > 60
            and depth < 8
        ):
            mid = window_start + (window_end - window_start) / 2
            left_max = await self._fetch_and_persist_status_window(
                channel_id=channel_id,
                query_mode=query_mode,
                window_start=window_start,
                window_end=mid,
                ingest_source=ingest_source,
                counters=counters,
                warnings=warnings,
                status_filter=status_filter,
                seen_ids=seen_ids,
                depth=depth + 1,
            )
            right_max = await self._fetch_and_persist_status_window(
                channel_id=channel_id,
                query_mode=query_mode,
                window_start=mid,
                window_end=window_end,
                ingest_source=ingest_source,
                counters=counters,
                warnings=warnings,
                status_filter=status_filter,
                seen_ids=seen_ids,
                depth=depth + 1,
            )
            return _max_dt(left_max, right_max)

        max_updated: datetime | None = None
        offset = 0
        resp = first_resp

        while True:
            _set_sync_stage("parse")
            orders = _extract_orders_list(resp)
            if not orders:
                break
            unique_page_orders: list[dict[str, Any]] = []
            for order in orders:
                oid = str(order.get("order_id") or "").strip()
                if not oid:
                    warnings.append(
                        {"code": "missing_order_id", "message": "Skipped order without order_id"}
                    )
                    continue
                if oid in seen_ids:
                    continue
                seen_ids.add(oid)
                updated_dt = parse_utc_datetime(order.get("updated_at") or order.get("created_at"))
                max_updated = _max_dt(max_updated, updated_dt)
                if is_order_sync_status_allowed(
                    order,
                    whitelist_statuses_enabled=self._settings.daraz_whitelist_statuses_enabled,
                ):
                    unique_page_orders.append(order)

            if unique_page_orders:
                await self._persist_orders_page(
                    channel_id=channel_id,
                    orders=unique_page_orders,
                    ingest_source=ingest_source,
                    now=datetime.now(UTC),
                    counters=counters,
                    warnings=warnings,
                )

            if len(orders) < PAGE_SIZE:
                break
            offset += PAGE_SIZE
            if offset > MAX_OFFSET:
                warnings.append(
                    {
                        "code": "pagination_offset_cap",
                        "message": f"Reached Daraz offset limit {MAX_OFFSET} in {query_mode} window.",
                    }
                )
                break
            resp = await self._call_orders_window(
                channel_id=channel_id,
                query_mode=query_mode,
                window_start=window_start,
                window_end=window_end,
                offset=offset,
                sort_by=sort_by,
                status_filter=status_filter,
            )

        return max_updated

    async def _call_orders_window(
        self,
        *,
        channel_id: UUID,
        query_mode: str,
        window_start: datetime,
        window_end: datetime,
        offset: int,
        sort_by: str,
        status_filter: str,
    ) -> dict[str, Any]:
        _set_sync_stage("fetch")
        start_iso = window_start.replace(microsecond=0).isoformat()
        end_iso = window_end.replace(microsecond=0).isoformat()
        if query_mode == "update_after":
            return await self._call_with_token_retry(
                channel_id,
                lambda token: self._client.get_orders(
                    access_token=token,
                    update_after=start_iso,
                    update_before=end_iso,
                    status=status_filter,
                    limit=PAGE_SIZE,
                    offset=offset,
                    sort_by=sort_by,
                    sort_direction="ASC",
                ),
            )
        return await self._call_with_token_retry(
            channel_id,
            lambda token: self._client.get_orders(
                access_token=token,
                created_after=start_iso,
                created_before=end_iso,
                status=status_filter,
                limit=PAGE_SIZE,
                offset=offset,
                sort_by=sort_by,
                sort_direction="ASC",
            ),
        )

    async def _persist_orders_page(
        self,
        *,
        channel_id: UUID,
        orders: list[dict[str, Any]],
        ingest_source: OrderIngestSource,
        now: datetime,
        counters: "_RunCounters",
        warnings: list[dict[str, Any]],
    ) -> None:
        orders = [
            order
            for order in orders
            if is_order_sync_status_allowed(
                order,
                whitelist_statuses_enabled=self._settings.daraz_whitelist_statuses_enabled,
            )
        ]
        if not orders:
            return

        order_ids = [str(order["order_id"]) for order in orders]
        _set_sync_stage("fetch")
        items_by_order = await self._fetch_items_for_orders(channel_id, order_ids)
        _set_sync_stage("upsert")
        async with self._session_factory() as session:
            inventory_snapshot = await _load_active_inventory_items(session)
            for order in orders:
                oid = str(order["order_id"])
                counters.orders_fetched += 1
                await self._upsert_order_bundle(
                    session=session,
                    channel_id=channel_id,
                    raw_order=order,
                    raw_items=items_by_order.get(oid, []),
                    ingest_source=ingest_source,
                    now=now,
                    warnings=warnings,
                    counters=counters,
                    inventory_items=inventory_snapshot,
                )
            _set_sync_stage("commit")
            await session.commit()

    async def _fetch_items_for_orders(
        self,
        channel_id: UUID,
        order_ids: list[str],
    ) -> dict[str, list[dict[str, Any]]]:
        by_order: dict[str, list[dict[str, Any]]] = {oid: [] for oid in order_ids}
        for start in range(0, len(order_ids), ITEMS_BATCH_SIZE):
            chunk = order_ids[start : start + ITEMS_BATCH_SIZE]
            returned: set[str] = set()
            try:
                _set_sync_stage("fetch")
                multi = await self._call_with_token_retry(
                    channel_id,
                    lambda token, ids=chunk: self._client.get_multiple_order_items(
                        access_token=token, order_ids=ids
                    ),
                )
                _set_sync_stage("parse")
                data = multi.get("data")
                if isinstance(data, list):
                    for entry in data:
                        if not isinstance(entry, dict):
                            continue
                        oid = str(entry.get("order_id") or "").strip()
                        entries = (
                            entry.get("order_items")
                            or entry.get("orderItems")
                            or entry.get("items")
                            or []
                        )
                        if oid and isinstance(entries, list):
                            by_order[oid] = [item for item in entries if isinstance(item, dict)]
                            returned.add(oid)
            except ApplicationError as exc:
                logger.warning(
                    "Batch order items call failed; using per-order fallback",
                    extra={
                        "event": "daraz_order_items_fallback",
                        "error_code": exc.code,
                    },
                )

            for oid in chunk:
                if oid in returned:
                    continue
                _set_sync_stage("fetch")
                resp = await self._call_with_token_retry(
                    channel_id,
                    lambda token, target=oid: self._client.get_order_items(
                        access_token=token, order_id=target
                    ),
                )
                _set_sync_stage("parse")
                by_order[oid] = _extract_order_items_list(resp)
        return by_order

    async def _upsert_order_bundle(
        self,
        *,
        session: AsyncSession,
        channel_id: UUID,
        raw_order: dict[str, Any],
        raw_items: list[dict[str, Any]],
        ingest_source: OrderIngestSource,
        now: datetime,
        warnings: list[dict[str, Any]],
        counters: "_RunCounters",
        inventory_items: list[InventoryItem],
    ) -> None:
        _set_sync_stage("parse")
        if not is_order_sync_status_allowed(
            raw_order,
            whitelist_statuses_enabled=self._settings.daraz_whitelist_statuses_enabled,
        ):
            raise ValidationError("Order status is not enabled for ingestion.")
        platform_order_id = str(raw_order.get("order_id") or "").strip()
        statuses = extract_status_list(raw_order)
        platform_status = ",".join(statuses)[:120] if statuses else "unknown"
        normalized_status = normalize_order_status(statuses)
        shipping_region, shipping_city = extract_shipping_location(raw_order)
        sanitized_order = sanitize_daraz_payload(raw_order)
        created_dt = parse_utc_datetime(raw_order.get("created_at"))
        updated_dt = parse_utc_datetime(raw_order.get("updated_at") or raw_order.get("created_at"))
        event_at = updated_dt or created_dt or now

        _set_sync_stage("upsert")
        order_row = await session.scalar(
            select(DarazOrder)
            .where(
                DarazOrder.channel_id == channel_id,
                DarazOrder.platform_order_id == platform_order_id,
            )
            .options(selectinload(DarazOrder.items))
            .with_for_update()
        )
        if order_row is None:
            order_row = DarazOrder(
                channel_id=channel_id,
                platform_order_id=platform_order_id,
                order_number=(
                    str(raw_order.get("order_number")).strip()[:120]
                    if raw_order.get("order_number")
                    else None
                ),
                platform_status=platform_status,
                normalized_status=normalized_status,
                platform_statuses=statuses,
                payment_method=(
                    str(raw_order.get("payment_method")).strip()[:80]
                    if raw_order.get("payment_method")
                    else None
                ),
                currency=str(raw_order.get("currency") or "PKR").strip()[:8],
                total_amount=parse_decimal(raw_order.get("price")),
                shipping_region=shipping_region,
                shipping_city=shipping_city,
                platform_created_at=created_dt,
                platform_updated_at=updated_dt,
                raw_payload=sanitized_order if isinstance(sanitized_order, dict) else {},
                ingest_source=ingest_source,
                first_seen_at=now,
                last_synced_at=now,
                items=[],
            )
            session.add(order_row)
            await session.flush()
            session.add(
                OrderStatusHistory(
                    order_id=order_row.id,
                    old_status=None,
                    new_status=platform_status,
                    old_normalized_status=None,
                    new_normalized_status=normalized_status,
                    source=ingest_source,
                    event_at=event_at,
                )
            )
            counters.orders_created += 1
        else:
            prev_status = order_row.platform_status
            prev_norm = order_row.normalized_status
            order_row.order_number = (
                str(raw_order.get("order_number")).strip()[:120]
                if raw_order.get("order_number")
                else order_row.order_number
            )
            order_row.platform_status = platform_status
            order_row.normalized_status = normalized_status
            order_row.platform_statuses = statuses
            order_row.payment_method = (
                str(raw_order.get("payment_method")).strip()[:80]
                if raw_order.get("payment_method")
                else order_row.payment_method
            )
            order_row.total_amount = parse_decimal(raw_order.get("price"))
            order_row.shipping_region = shipping_region
            order_row.shipping_city = shipping_city
            order_row.platform_created_at = created_dt or order_row.platform_created_at
            order_row.platform_updated_at = updated_dt or order_row.platform_updated_at
            order_row.raw_payload = sanitized_order if isinstance(sanitized_order, dict) else {}
            order_row.ingest_source = ingest_source
            order_row.last_synced_at = now
            if prev_status != platform_status or prev_norm is not normalized_status:
                session.add(
                    OrderStatusHistory(
                        order_id=order_row.id,
                        old_status=prev_status,
                        new_status=platform_status,
                        old_normalized_status=prev_norm,
                        new_normalized_status=normalized_status,
                        source=ingest_source,
                        event_at=event_at,
                    )
                )
            counters.orders_updated += 1

        existing_items_by_id = {item.platform_order_item_id: item for item in order_row.items}
        for raw_item in raw_items:
            _set_sync_stage("parse")
            item_id = str(
                raw_item.get("order_item_id") or raw_item.get("orderItemId") or ""
            ).strip()
            if not item_id:
                counters.quarantined_items += 1
                warnings.append(
                    {
                        "code": "missing_order_item_id",
                        "order_id": platform_order_id,
                        "message": "Quarantined Daraz order item without stable order_item_id.",
                    }
                )
                continue

            extracted = extract_variation_and_color(raw_item)
            if extracted.color_extraction_status is ColorExtractionStatus.MISSING:
                counters.missing_color_items += 1
            elif extracted.color_extraction_status is ColorExtractionStatus.AMBIGUOUS:
                counters.ambiguous_color_items += 1

            sanitized_item = sanitize_daraz_payload(raw_item)
            title = str(
                raw_item.get("name") or raw_item.get("product_name") or "Untitled Daraz Item"
            ).strip()
            seller_sku_raw = (
                raw_item.get("sku") or raw_item.get("SellerSku") or raw_item.get("seller_sku")
            )
            seller_sku = (
                str(seller_sku_raw).strip()[:160]
                if seller_sku_raw is not None and str(seller_sku_raw).strip()
                else None
            )
            item_status_raw = raw_item.get("status") or raw_item.get("Status")
            item_status = (
                str(item_status_raw).strip()[:80]
                if item_status_raw is not None and str(item_status_raw).strip()
                else None
            )
            qty = parse_positive_qty(raw_item.get("quantity") or raw_item.get("qty"), 1)
            unit_price = parse_decimal(raw_item.get("item_price") or raw_item.get("ItemPrice"))
            paid_price = parse_decimal(raw_item.get("paid_price") or raw_item.get("PaidPrice"))
            platform_item_id = (
                str(raw_item.get("product_id") or raw_item.get("item_id") or "").strip()[:120]
                or None
            )
            platform_sku_id = (
                str(raw_item.get("sku_id") or raw_item.get("SkuId") or "").strip()[:120] or None
            )

            _set_sync_stage("upsert")
            item_row = existing_items_by_id.get(item_id)
            if item_row is None:
                item_row = DarazOrderItem(
                    order_id=order_row.id,
                    channel_id=channel_id,
                    platform_order_item_id=item_id,
                    platform_item_id=platform_item_id,
                    platform_sku_id=platform_sku_id,
                    seller_sku=seller_sku,
                    title=title,
                    variation=extracted.variation_payload,
                    variation_key=extracted.variation_key,
                    color_family_raw=extracted.color_family_raw,
                    color_family_normalized=extracted.color_family_normalized,
                    color_extraction_status=extracted.color_extraction_status,
                    qty=qty,
                    unit_price=unit_price,
                    paid_price=paid_price,
                    item_status=item_status,
                    raw_payload=sanitized_item if isinstance(sanitized_item, dict) else {},
                )
                session.add(item_row)
                existing_items_by_id[item_id] = item_row
            else:
                prior = item_row.variation or {}
                keep_verified = (
                    "manual_source" in prior
                    and prior["manual_source"] == extracted.variation_payload
                    and item_row.title == title
                    and item_row.seller_sku == seller_sku
                    and item_row.platform_sku_id == platform_sku_id
                )
                item_row.platform_item_id = platform_item_id
                item_row.platform_sku_id = platform_sku_id
                item_row.seller_sku = seller_sku
                item_row.title = title
                if not keep_verified:
                    item_row.variation = extracted.variation_payload
                    item_row.variation_key = extracted.variation_key
                    item_row.color_family_raw = extracted.color_family_raw
                    item_row.color_family_normalized = extracted.color_family_normalized
                    item_row.color_extraction_status = extracted.color_extraction_status
                item_row.qty = qty
                item_row.unit_price = unit_price
                item_row.paid_price = paid_price
                item_row.item_status = item_status
                item_row.raw_payload = sanitized_item if isinstance(sanitized_item, dict) else {}
            await session.flush()
            _set_sync_stage("matching")
            await evaluate_order_item(session, item_row, inventory_items=inventory_items)
            counters.items_upserted += 1
            _set_sync_stage("upsert")

    async def _call_with_token_retry(
        self,
        channel_id: UUID,
        caller: Any,
    ) -> dict[str, Any]:
        async with self._session_factory() as session:
            channel = await session.get(DarazChannel, channel_id)
            if channel is None:
                raise ConfigurationError("Daraz channel no longer exists")
            if token_expires_soon(
                channel, within_minutes=self._settings.daraz_token_refresh_within_minutes
            ):
                channel = await refresh_channel_token(
                    self._session_factory,
                    channel_id,
                    self._client,
                    self._settings,
                    force=False,
                    actor="system",
                )
            token = resolve_access_token(channel, self._settings)

        try:
            return await caller(token)
        except DarazTokenError:
            refreshed = await refresh_channel_token(
                self._session_factory,
                channel_id,
                self._client,
                self._settings,
                force=True,
                actor="system",
            )
            fresh_token = resolve_access_token(refreshed, self._settings)
            return await caller(fresh_token)


class _RunCounters:
    def __init__(self) -> None:
        self.orders_fetched = 0
        self.orders_created = 0
        self.orders_updated = 0
        self.items_upserted = 0
        self.missing_color_items = 0
        self.ambiguous_color_items = 0
        self.quarantined_items = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "orders_fetched": self.orders_fetched,
            "orders_created": self.orders_created,
            "orders_updated": self.orders_updated,
            "items_upserted": self.items_upserted,
            "missing_color_items": self.missing_color_items,
            "ambiguous_color_items": self.ambiguous_color_items,
            "quarantined_items": self.quarantined_items,
        }


def _populate_run_success(
    run: DarazSyncRun,
    *,
    finished: datetime,
    watermark_after: datetime | None,
    counters: _RunCounters,
    warnings: list[dict[str, Any]],
) -> None:
    run.status = SyncRunStatus.SUCCEEDED
    run.finished_at = finished
    run.watermark_after = watermark_after
    run.orders_fetched = counters.orders_fetched
    run.orders_created = counters.orders_created
    run.orders_updated = counters.orders_updated
    run.items_upserted = counters.items_upserted
    run.missing_color_items = counters.missing_color_items
    run.ambiguous_color_items = counters.ambiguous_color_items
    run.quarantined_items = counters.quarantined_items
    run.warnings = redact_value(warnings)
    run.error_summary = None


def _extract_orders_list(resp: dict[str, Any]) -> list[dict[str, Any]]:
    data = resp.get("data")
    if isinstance(data, dict):
        orders = data.get("orders")
        if isinstance(orders, list):
            return [order for order in orders if isinstance(order, dict)]
    return []


def _extract_order_items_list(resp: dict[str, Any]) -> list[dict[str, Any]]:
    data = resp.get("data")
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        items = data.get("order_items") or data.get("items") or []
        if isinstance(items, list):
            return [item for item in items if isinstance(item, dict)]
    return []


def _extract_count_total(resp: dict[str, Any]) -> int | None:
    data = resp.get("data")
    if not isinstance(data, dict):
        return None
    raw = data.get("countTotal")
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _max_dt(first: datetime | None, second: datetime | None) -> datetime | None:
    if first is None:
        return second
    if second is None:
        return first
    return first if first >= second else second


def _safe_error(error: Exception) -> str:
    if isinstance(error, ApplicationError):
        return error.message
    return "Unexpected Daraz sync failure. Check server logs for details."


def _set_sync_stage(stage: SyncStage) -> None:
    _sync_stage.set(stage)


def _log_unexpected_sync_failure(
    error: Exception,
    *,
    stage: SyncStage,
    sync_run_id: UUID,
) -> None:
    source_file, source_line = _sanitized_exception_location(error)
    error_type = type(error).__name__
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,79}", error_type) is None:
        error_type = "UnexpectedError"
    logger.error(
        "Unexpected Daraz order sync failure",
        extra={
            "event": "daraz_order_sync_unexpected_failure",
            "error_type": error_type,
            "source_file": source_file,
            "source_line": source_line,
            "sync_stage": stage,
            "sync_run_ref": hashlib.sha256(sync_run_id.bytes).hexdigest()[:16],
        },
    )


def _sanitized_exception_location(error: Exception) -> tuple[str, int]:
    app_root = Path(__file__).resolve().parents[2]
    for frame in reversed(traceback.extract_tb(error.__traceback__)):
        try:
            relative_path = Path(frame.filename).resolve().relative_to(app_root)
        except (OSError, RuntimeError, ValueError):
            continue
        source_file = relative_path.as_posix()
        if (
            re.fullmatch(r"[A-Za-z0-9_./-]{1,160}", source_file) is not None
            and ".." not in relative_path.parts
            and frame.lineno is not None
        ):
            return source_file, frame.lineno
    return "external", 0
