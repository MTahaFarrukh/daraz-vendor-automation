import asyncio
import logging
import sys

from sqlalchemy import select

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.security import hash_password
from app.db.session import dispose_engine, get_session_factory
from app.models.operations import AppUser


async def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    if not settings.admin_username or not settings.admin_password_bootstrap:
        print(
            "ADMIN_USERNAME and ADMIN_PASSWORD_BOOTSTRAP must be set at runtime. "
            "No admin account was created.",
            file=sys.stderr,
        )
        return 2
    password = settings.admin_password_bootstrap.get_secret_value()
    if len(password) < 12:
        print("ADMIN_PASSWORD_BOOTSTRAP must be at least 12 characters.", file=sys.stderr)
        return 2
    async with get_session_factory()() as session:
        user = await session.scalar(
            select(AppUser).where(AppUser.username == settings.admin_username)
        )
        if user is None:
            user = AppUser(
                username=settings.admin_username,
                password_hash=hash_password(password),
            )
            session.add(user)
            action = "created"
        else:
            user.password_hash = hash_password(password)
            user.active = True
            action = "updated"
        await session.commit()
    await dispose_engine()
    logging.getLogger(__name__).info("Admin account %s", action)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
