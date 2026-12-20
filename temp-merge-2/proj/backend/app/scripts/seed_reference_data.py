import asyncio
import logging

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import dispose_engine, get_session_factory
from app.services.reference_data import seed_reference_data


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    async with get_session_factory()() as session:
        await seed_reference_data(session)
        await session.commit()
    await dispose_engine()
    logging.getLogger(__name__).info("Reference vendors and inventory sources are seeded")


if __name__ == "__main__":
    asyncio.run(main())
