import asyncio
import logging

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import dispose_engine, get_session_factory
from app.services.sheets.factory import build_sheets_reader
from app.services.sheets.sync import InventorySyncService


async def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    service = InventorySyncService(
        build_sheets_reader(settings),
        get_session_factory(),
        settings,
    )
    results = await service.sync_all(triggered_by="cli")
    for result in results:
        print(
            f"{result.source_key}: {result.status.value} "
            f"created={result.items_created} updated={result.items_updated} "
            f"deactivated={result.items_deactivated} warnings={result.warnings_count}"
        )
    await dispose_engine()
    return 0 if all(result.status.value == "succeeded" for result in results) else 1


if __name__ == "__main__":
    logging.getLogger(__name__).info("Inventory sync CLI finished")
    raise SystemExit(asyncio.run(main()))
