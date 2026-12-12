import asyncio
import logging

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import get_session_factory
from app.services.sheets.factory import build_sheets_reader
from app.services.sheets.sync import InventorySyncService

logger = logging.getLogger(__name__)


async def run_worker() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    if not settings.worker_scheduler_enabled:
        logger.info("Worker scheduler is disabled; exiting")
        return
    service = InventorySyncService(
        build_sheets_reader(settings),
        get_session_factory(),
        settings,
    )
    logger.info(
        "Worker started; inventory sync interval=%ss",
        settings.sheets_sync_interval_seconds,
    )
    while True:
        try:
            results = await service.sync_all(triggered_by="worker")
            logger.info("Worker inventory sync finished: %s run(s)", len(results))
        except Exception:
            logger.exception("Worker inventory sync failed; retrying next interval")
        await asyncio.sleep(settings.sheets_sync_interval_seconds)


def main() -> None:
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
