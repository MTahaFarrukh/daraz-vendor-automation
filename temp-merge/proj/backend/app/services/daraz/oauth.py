import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import DarazDataMode, Settings
from app.core.crypto import encrypt_token
from app.core.errors import ConfigurationError, DarazApiError, DarazOAuthError, DarazTokenError
from app.db.locks import advisory_lock
from app.models.daraz import DarazChannel, DarazOAuthState
from app.models.enums import DarazChannelStatus, UserRole
from app.models.operations import AppUser
from app.services.audit import record_audit
from app.services.daraz.client import DarazClientAdapter
from app.services.daraz.tokens import ensure_daraz_channel, parse_positive_int

OAUTH_STATE_TTL_MINUTES = 10


@dataclass(frozen=True)
class OAuthStartResult:
    authorize_url: str
    redirect_uri: str
    channel_code: str
    expires_at: datetime


def resolved_daraz_redirect_uri(settings: Settings) -> str:
    if settings.daraz_redirect_uri:
        return settings.daraz_redirect_uri.strip()
    base = settings.app_base_url.rstrip("/")
    return f"{base}{settings.api_v1_prefix}/integrations/daraz/oauth/callback"


def _hash_state(raw_state: str) -> str:
    return hashlib.sha256(raw_state.encode("utf-8")).hexdigest()


def build_daraz_authorize_url(
    *,
    app_key: str,
    redirect_uri: str,
    state: str,
    authorize_base: str = "https://api.daraz.pk/oauth/authorize",
) -> str:
    params = {
        "response_type": "code",
        "force_auth": "true",
        "client_id": app_key,
        "redirect_uri": redirect_uri,
        "state": state,
    }
    return f"{authorize_base.rstrip('?')}?{urlencode(params)}"


def _extract_seller_id(token_response: dict[str, Any]) -> str | None:
    raw = token_response.get("country_user_info")
    if isinstance(raw, list):
        fallback: str | None = None
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            seller_id = str(entry.get("seller_id") or "").strip()
            if not seller_id:
                continue
            if str(entry.get("country") or "").strip().lower() == "pk":
                return seller_id[:120]
            if fallback is None:
                fallback = seller_id[:120]
        return fallback
    return None


async def start_daraz_oauth(
    session: AsyncSession,
    settings: Settings,
    *,
    user: AppUser,
    ip_address: str | None = None,
) -> OAuthStartResult:
    if settings.daraz_data_mode is DarazDataMode.LIVE and (
        settings.daraz_app_key is None or settings.daraz_app_secret is None
    ):
        raise ConfigurationError(
            "Daraz OAuth requires DARAZ_APP_KEY and DARAZ_APP_SECRET to be configured."
        )

    channel = await ensure_daraz_channel(session, settings)
    redirect_uri = resolved_daraz_redirect_uri(settings)
    raw_state = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=OAUTH_STATE_TTL_MINUTES)

    session.add(
        DarazOAuthState(
            state_hash=_hash_state(raw_state),
            user_id=user.id,
            channel_code=channel.code,
            redirect_uri=redirect_uri,
            expires_at=expires_at,
        )
    )
    record_audit(
        session,
        action="daraz.oauth_started",
        entity_type="daraz_channel",
        entity_id=str(channel.id),
        actor=user.username,
        after_state={
            "channel_code": channel.code,
            "redirect_uri": redirect_uri,
            "expires_at": expires_at.isoformat(),
        },
        ip_address=ip_address,
    )
    await session.commit()

    app_key = (
        settings.daraz_app_key.get_secret_value()
        if settings.daraz_app_key is not None
        else "fixture-app-key"
    )
    authorize_url = build_daraz_authorize_url(
        app_key=app_key,
        redirect_uri=redirect_uri,
        state=raw_state,
        authorize_base=settings.daraz_oauth_authorize_url,
    )
    return OAuthStartResult(
        authorize_url=authorize_url,
        redirect_uri=redirect_uri,
        channel_code=channel.code,
        expires_at=expires_at,
    )


async def complete_daraz_oauth_callback(
    session_factory: async_sessionmaker[AsyncSession],
    client: DarazClientAdapter,
    settings: Settings,
    *,
    code: str | None,
    state: str | None,
    ip_address: str | None = None,
) -> DarazChannel:
    clean_code = (code or "").strip()
    clean_state = (state or "").strip()
    if not clean_code or not clean_state:
        raise DarazOAuthError(
            "Missing authorization code or state.",
            reason_code="missing_parameters",
        )

    now = datetime.now(UTC)
    state_hash = _hash_state(clean_state)

    # Atomically validate and consume the single-use OAuth state before calling Daraz.
    actor_name: str
    async with session_factory() as session:
        state_row = await session.scalar(
            select(DarazOAuthState)
            .where(DarazOAuthState.state_hash == state_hash)
            .with_for_update()
        )
        if state_row is None:
            record_audit(
                session,
                action="daraz.oauth_callback_rejected",
                entity_type="daraz_oauth_state",
                after_state={"reason": "invalid_state"},
                ip_address=ip_address,
            )
            await session.commit()
            raise DarazOAuthError("Invalid OAuth state.", reason_code="invalid_state")

        user = await session.get(AppUser, state_row.user_id)
        if user is None or not user.active or user.role is not UserRole.ADMIN:
            if state_row.consumed_at is None:
                state_row.consumed_at = now
            record_audit(
                session,
                action="daraz.oauth_callback_rejected",
                entity_type="daraz_oauth_state",
                entity_id=str(state_row.id),
                actor=user.username if user is not None else None,
                after_state={"reason": "state_admin_unavailable"},
                ip_address=ip_address,
            )
            await session.commit()
            raise DarazOAuthError(
                "The admin who started authorization is no longer active.",
                reason_code="state_admin_unavailable",
            )
        actor_name = user.username

        if state_row.consumed_at is not None:
            record_audit(
                session,
                action="daraz.oauth_callback_rejected",
                entity_type="daraz_oauth_state",
                entity_id=str(state_row.id),
                actor=actor_name,
                after_state={"reason": "state_reused"},
                ip_address=ip_address,
            )
            await session.commit()
            raise DarazOAuthError(
                "OAuth state has already been used. Start authorization again.",
                reason_code="state_reused",
            )

        if state_row.expires_at <= now:
            state_row.consumed_at = now
            record_audit(
                session,
                action="daraz.oauth_callback_rejected",
                entity_type="daraz_oauth_state",
                entity_id=str(state_row.id),
                actor=actor_name,
                after_state={"reason": "state_expired"},
                ip_address=ip_address,
            )
            await session.commit()
            raise DarazOAuthError(
                "OAuth state expired. Start authorization again.",
                reason_code="state_expired",
            )

        channel = await session.scalar(
            select(DarazChannel)
            .where(DarazChannel.code == state_row.channel_code)
            .with_for_update()
        )
        if channel is None:
            state_row.consumed_at = now
            record_audit(
                session,
                action="daraz.oauth_callback_rejected",
                entity_type="daraz_oauth_state",
                entity_id=str(state_row.id),
                actor=actor_name,
                after_state={"reason": "channel_unavailable"},
                ip_address=ip_address,
            )
            await session.commit()
            raise DarazOAuthError(
                "The inventory channel for this authorization is no longer available.",
                reason_code="channel_unavailable",
            )

        if state_row.redirect_uri != resolved_daraz_redirect_uri(settings):
            state_row.consumed_at = now
            record_audit(
                session,
                action="daraz.oauth_callback_rejected",
                entity_type="daraz_oauth_state",
                entity_id=str(state_row.id),
                actor=actor_name,
                after_state={"reason": "redirect_uri_mismatch"},
                ip_address=ip_address,
            )
            await session.commit()
            raise DarazOAuthError(
                "OAuth redirect configuration changed. Start authorization again.",
                reason_code="redirect_uri_mismatch",
            )

        state_row.consumed_at = now
        channel_code = channel.code
        await session.commit()

    try:
        token_response = await client.create_token_from_code(code=clean_code)
    except (DarazApiError, DarazTokenError) as exc:
        async with session_factory() as session:
            record_audit(
                session,
                action="daraz.oauth_exchange_failed",
                entity_type="daraz_channel",
                actor=actor_name,
                after_state={"channel_code": channel_code, "reason": "token_exchange_failed"},
                ip_address=ip_address,
            )
            await session.commit()
        raise DarazOAuthError(
            "Daraz token exchange failed. Check authorization and try again.",
            reason_code="token_exchange_failed",
        ) from exc

    access_token = str(token_response.get("access_token") or "").strip()
    refresh_token = str(token_response.get("refresh_token") or "").strip()
    if not access_token:
        raise DarazOAuthError(
            "Daraz token exchange response omitted access_token.",
            reason_code="incomplete_token_response",
        )

    expires_in = parse_positive_int(token_response.get("expires_in"))
    refresh_expires_in = parse_positive_int(token_response.get("refresh_expires_in"))
    seller_id = _extract_seller_id(token_response)

    async with session_factory() as session:
        channel = await session.scalar(
            select(DarazChannel).where(DarazChannel.code == channel_code)
        )
        if channel is None:
            raise DarazOAuthError(
                "The inventory channel for this authorization is no longer available.",
                reason_code="channel_unavailable",
            )

        async with advisory_lock(session, f"daraz_token_refresh:{channel.id}") as acquired:
            if not acquired:
                raise DarazOAuthError(
                    "Daraz channel token update is busy; retry authorization.",
                    reason_code="channel_busy",
                )
            persisted_at = datetime.now(UTC)
            channel.access_token_enc = encrypt_token(access_token, settings)
            if refresh_token:
                channel.refresh_token_enc = encrypt_token(refresh_token, settings)
                channel.refresh_expires_at = (
                    persisted_at + timedelta(seconds=refresh_expires_in)
                    if refresh_expires_in is not None
                    else None
                )
            channel.token_key_version = 1
            if expires_in is not None:
                channel.token_expires_at = persisted_at + timedelta(seconds=expires_in)
            if seller_id is not None:
                channel.seller_id = seller_id
            channel.status = DarazChannelStatus.ACTIVE

            record_audit(
                session,
                action="daraz.oauth_authorized",
                entity_type="daraz_channel",
                entity_id=str(channel.id),
                actor=actor_name,
                after_state={
                    "channel_code": channel.code,
                    "status": channel.status.value,
                    "seller_id": channel.seller_id,
                    "has_refresh_token": channel.refresh_token_enc is not None,
                    "token_expires_at": (
                        channel.token_expires_at.isoformat() if channel.token_expires_at else None
                    ),
                },
                ip_address=ip_address,
            )
            await session.commit()
            await session.refresh(channel)
            return channel
