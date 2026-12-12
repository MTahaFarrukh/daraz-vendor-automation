import asyncio
import logging

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import dispose_engine, get_session_factory
from app.services.daraz.factory import build_daraz_client
from app.services.daraz.sync import DarazOrderSyncService

logger = logging.getLogger(__name__)


async def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    service = DarazOrderSyncService(
        build_daraz_client(settings),
        get_session_factory(),
        settings,
    )
    result = await service.sync_default_channel(triggered_by="cli")
    print(
        f"{result.channel_code}: {result.status.value} "
        f"created={result.orders_created} updated={result.orders_updated} "
        f"items={result.items_upserted} missing_color={result.missing_color_items}"
    )
    await dispose_engine()
    return 0 if result.status.value == "succeeded" else 1


if __name__ == "__main__":
    logger.info("Daraz order sync CLI finished")
    raise SystemExit(asyncio.run(main()))
