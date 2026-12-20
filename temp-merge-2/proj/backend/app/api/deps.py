import hashlib
import hmac
import secrets
import time
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import AuthenticationError, ConfigurationError
from app.core.security import decode_access_token
from app.db.session import get_session
from app.models.enums import UserRole
from app.models.operations import AppUser

INTERNAL_TIMESTAMP_WINDOW_SECONDS = 300


async def get_current_user(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AppUser:
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise AuthenticationError("Authentication required")
    payload = decode_access_token(token, settings.session_secret.get_secret_value())
    try:
        user_id = UUID(str(payload["sub"]))
    except (ValueError, KeyError) as exc:
        raise AuthenticationError("Invalid session subject") from exc
    user = await session.get(AppUser, user_id)
    if user is None or not user.active:
        raise AuthenticationError("User is not active")
    return user


async def require_admin(
    user: Annotated[AppUser, Depends(get_current_user)],
) -> AppUser:
    if user.role is not UserRole.ADMIN:
        raise AuthenticationError("Admin access required")
    return user


async def require_internal_auth(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header()] = None,
    x_internal_timestamp: Annotated[str | None, Header()] = None,
    x_internal_signature: Annotated[str | None, Header()] = None,
) -> None:
    configured = settings.api_internal_token.get_secret_value()
    if not configured:
        raise ConfigurationError("API_INTERNAL_TOKEN is not configured")
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AuthenticationError("Missing internal bearer token")
    supplied = authorization.split(" ", 1)[1]
    if not secrets.compare_digest(supplied, configured):
        raise AuthenticationError("Invalid internal bearer token")
    if not x_internal_timestamp or not x_internal_signature:
        raise AuthenticationError("Missing internal request signature headers")
    try:
        timestamp = int(x_internal_timestamp)
    except ValueError as exc:
        raise AuthenticationError("Invalid internal request timestamp") from exc
    if abs(int(time.time()) - timestamp) > INTERNAL_TIMESTAMP_WINDOW_SECONDS:
        raise AuthenticationError("Internal request timestamp is outside the allowed window")
    body = await request.body()
    body_digest = hashlib.sha256(body).hexdigest()
    payload = f"{timestamp}\n{request.method.upper()}\n{request.url.path}\n{body_digest}"
    expected = hmac.new(
        configured.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, x_internal_signature):
        raise AuthenticationError("Invalid internal request signature")
