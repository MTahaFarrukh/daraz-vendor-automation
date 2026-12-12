import asyncio
import logging

from sqlalchemy import select

from app.core.config import get_settings
from app.core.crypto import rotate_token_ciphertext
from app.core.logging import configure_logging
from app.db.session import dispose_engine, get_session_factory
from app.models.daraz import DarazChannel
from app.services.audit import record_audit

logger = logging.getLogger(__name__)


async def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    rotated_count = 0
    async with get_session_factory()() as session:
        channels = (await session.scalars(select(DarazChannel))).all()
        for channel in channels:
            changed = False
            if channel.access_token_enc is not None:
                channel.access_token_enc = rotate_token_ciphertext(
                    channel.access_token_enc, settings
                )
                changed = True
            if channel.refresh_token_enc is not None:
                channel.refresh_token_enc = rotate_token_ciphertext(
                    channel.refresh_token_enc, settings
                )
                changed = True
            if changed:
                channel.token_key_version += 1
                rotated_count += 1
                record_audit(
                    session,
                    action="daraz.token_ciphertext_rotated",
                    entity_type="daraz_channel",
                    entity_id=str(channel.id),
                    actor="cli",
                    after_state={"token_key_version": channel.token_key_version},
                )
        await session.commit()
    await dispose_engine()
    logger.info("Rotated encrypted tokens for %s Daraz channel(s)", rotated_count)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
