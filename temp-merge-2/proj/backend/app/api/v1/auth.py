from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_admin
from app.core.config import Settings, get_settings
from app.core.errors import AuthenticationError
from app.core.security import create_access_token, verify_password
from app.db.session import get_session
from app.models.operations import AppUser
from app.schemas.auth import LoginRequest, UserOut
from app.services.audit import record_audit
from app.services.auth import login_rate_limiter

router = APIRouter(prefix="/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    if request.client is None:
        return "unknown"
    return request.client.host


@router.post("/login", response_model=UserOut)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AppUser:
    ip_address = _client_ip(request)
    ip_key = f"ip:{ip_address}"
    user_key = f"user:{payload.username.lower()}"
    login_rate_limiter.check(ip_key)
    login_rate_limiter.check(user_key)

    user = await session.scalar(select(AppUser).where(AppUser.username == payload.username))
    if user is None or not user.active or not verify_password(payload.password, user.password_hash):
        login_rate_limiter.record_failure(ip_key)
        login_rate_limiter.record_failure(user_key)
        record_audit(
            session,
            action="auth.login_failed",
            entity_type="app_user",
            actor=payload.username,
            ip_address=ip_address,
        )
        await session.commit()
        raise AuthenticationError("Invalid username or password")

    login_rate_limiter.reset(ip_key)
    login_rate_limiter.reset(user_key)
    user.last_login_at = datetime.now(UTC)
    record_audit(
        session,
        action="auth.login_succeeded",
        entity_type="app_user",
        actor=user.username,
        entity_id=str(user.id),
        ip_address=ip_address,
    )
    await session.commit()

    token = create_access_token(
        str(user.id),
        settings.session_secret.get_secret_value(),
        settings.session_ttl_minutes,
    )
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        max_age=settings.session_ttl_minutes * 60,
        httponly=True,
        secure=settings.secure_cookie,
        samesite="lax",
        path="/",
    )
    return user


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def logout(
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        secure=settings.secure_cookie,
        httponly=True,
        samesite="lax",
    )
    return response


@router.get("/me", response_model=UserOut)
async def me(user: Annotated[AppUser, Depends(get_current_user)]) -> AppUser:
    return user


@router.get("/admin-check", response_model=UserOut, include_in_schema=False)
async def admin_check(user: Annotated[AppUser, Depends(require_admin)]) -> AppUser:
    return user
