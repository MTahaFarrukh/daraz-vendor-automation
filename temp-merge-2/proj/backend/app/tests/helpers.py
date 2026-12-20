"""Small typed helpers so tests assert that a row exists instead of ignoring None."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession


async def get_or_fail[T](session: AsyncSession, model: type[T], pk: Any) -> T:
    obj = await session.get(model, pk)
    assert obj is not None, f"{model.__name__} {pk} not found"
    return obj


async def scalar_or_fail(session: AsyncSession, statement: Any) -> Any:
    value = await session.scalar(statement)
    assert value is not None, "expected a row but the query returned nothing"
    return value
