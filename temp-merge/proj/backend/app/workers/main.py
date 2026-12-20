import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.locks import advisory_lock
from app.db.session import dispose_engine, get_session_factory
from app.models.daraz import DarazChannel
from app.services.daraz.factory import build_daraz_client
from app.services.daraz.sync import DarazOrderSyncService
from app.services.daraz.tokens import refresh_channel_token, token_expires_soon
from app.services.sheets.factory import build_sheets_reader
from app.services.sheets.sync import InventorySyncService

logger = logging.getLogger(__name__)


async def run_inventory_sync_job(settings: Settings) -> None:
    session_factory = get_session_factory()
    async with session_factory() as lock_session:
        async with advisory_lock(lock_session, "inventory_sync_all") as acquired:
            if not acquired:
                logger.info("Skipping scheduled inventory sync; lock held by another run")
                return
            service = InventorySyncService(
                build_sheets_reader(settings),
                session_factory,
                settings,
            )
            results = await service.sync_all(triggered_by="worker")
            logger.info("Worker inventory sync finished: %s run(s)", len(results))


async def run_daraz_poll_job(settings: Settings) -> None:
    service = DarazOrderSyncService(
        build_daraz_client(settings),
        get_session_factory(),
        settings,
    )
    result = await service.sync_default_channel(triggered_by="worker")
    logger.info(
        "Worker Daraz order poll %s finished: status=%s created=%s updated=%s",
        result.id,
        result.status.value,
        result.orders_created,
        result.orders_updated,
    )


async def run_daraz_reconcile_job(settings: Settings) -> None:
    service = DarazOrderSyncService(
        build_daraz_client(settings),
        get_session_factory(),
        settings,
    )
    result = await service.reconcile_open_orders(triggered_by="worker")
    logger.info(
        "Worker Daraz open-order reconcile %s finished: status=%s updated=%s",
        result.id,
        result.status.value,
        result.orders_updated,
    )


async def run_daraz_token_refresh_job(settings: Settings) -> None:
    session_factory = get_session_factory()
    client = build_daraz_client(settings)
    async with session_factory() as session:
        channels = (
            await session.scalars(select(DarazChannel).where(DarazChannel.active.is_(True)))
        ).all()
    for channel in channels:
        if not token_expires_soon(
            channel, within_minutes=settings.daraz_token_refresh_within_minutes
        ):
            continue
        await refresh_channel_token(
            session_factory,
            channel.id,
            client,
            settings,
            force=False,
            actor="worker",
        )


async def _safe_run(name: str, coro_factory: Callable[[], Awaitable[None]]) -> None:
    try:
        await coro_factory()
    except Exception:
        logger.exception("Scheduled job '%s' failed; will retry on next interval", name)


def build_scheduler(settings: Settings) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(
        timezone=UTC,
        job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 60},
    )
    scheduler.add_job(
        _safe_run,
        "interval",
        id="inventory_sync",
        seconds=settings.sheets_sync_interval_seconds,
        args=["inventory_sync", lambda: run_inventory_sync_job(settings)],
    )
    scheduler.add_job(
        _safe_run,
        "interval",
        id="daraz_order_poll",
        seconds=settings.order_poll_interval_seconds,
        args=["daraz_order_poll", lambda: run_daraz_poll_job(settings)],
    )
    scheduler.add_job(
        _safe_run,
        "interval",
        id="daraz_open_order_reconcile",
        seconds=settings.daraz_reconcile_interval_seconds,
        args=["daraz_open_order_reconcile", lambda: run_daraz_reconcile_job(settings)],
    )
    scheduler.add_job(
        _safe_run,
        "interval",
        id="daraz_token_refresh",
        seconds=3600,
        args=["daraz_token_refresh", lambda: run_daraz_token_refresh_job(settings)],
    )
    return scheduler


async def run_worker() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    if not settings.worker_scheduler_enabled:
        logger.info("Worker scheduler is disabled; exiting")
        return

    scheduler = build_scheduler(settings)
    scheduler.start()
    logger.info(
        "APScheduler worker started: sheets=%ss daraz_poll=%ss daraz_reconcile=%ss",
        settings.sheets_sync_interval_seconds,
        settings.order_poll_interval_seconds,
        settings.daraz_reconcile_interval_seconds,
    )
    try:
        await asyncio.Event().wait()
    finally:
        scheduler.shutdown(wait=False)
        await dispose_engine()


def main() -> None:
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
