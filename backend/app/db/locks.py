from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def advisory_lock_key(name: str) -> int:
    value = 0
    for char in name:
        value = (value * 31 + ord(char)) & 0x7FFFFFFFFFFFFFFF
    return value


@asynccontextmanager
async def transaction_lock(session: AsyncSession, name: str) -> AsyncIterator[None]:
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:key)"), {"key": advisory_lock_key(name)}
    )
    yield


@asynccontextmanager
async def advisory_lock(session: AsyncSession, name: str) -> AsyncIterator[bool]:
    key = advisory_lock_key(name)
    result = await session.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": key})
    acquired = bool(result.scalar())
    try:
        yield acquired
    finally:
        if acquired:
            await session.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
