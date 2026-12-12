from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import DarazDataMode, Settings
from app.core.crypto import decrypt_token, encrypt_token
from app.core.errors import ConfigurationError, DarazApiError, DarazTokenError
from app.db.locks import advisory_lock
from app.models.daraz import DarazChannel
from app.models.enums import DarazChannelStatus
from app.services.audit import record_audit
from app.services.daraz.client import DEFAULT_DARAZ_BASE_URL, DarazClientAdapter

DEFAULT_CHANNEL_CODE = "default"


async def ensure_daraz_channel(
    session: AsyncSession,
    settings: Settings,
    *,
    force_seed_tokens: bool = False,
) -> DarazChannel:
    """Load or bootstrap the default DarazChannel without clobbering rotated tokens."""
    code = _channel_code(settings)
    channel = await session.scalar(select(DarazChannel).where(DarazChannel.code == code))
    base_url = settings.daraz_base_url or DEFAULT_DARAZ_BASE_URL
    name = (
        f"Daraz Store ({settings.daraz_shop_id})"
        if settings.daraz_shop_id
        else "Daraz Store (Default)"
    )

    if channel is None:
        channel = DarazChannel(
            code=code,
            name=name,
            region="pk",
            base_url=base_url,
            shop_id=settings.daraz_shop_id,
            app_key_ref="DARAZ_APP_KEY",
            status=DarazChannelStatus.ACTIVE,
            active=True,
        )
        session.add(channel)
    else:
        channel.base_url = base_url
        if settings.daraz_shop_id:
            channel.shop_id = settings.daraz_shop_id

    if settings.daraz_access_token is not None and (
        force_seed_tokens or channel.access_token_enc is None
    ):
        channel.access_token_enc = encrypt_token(
            settings.daraz_access_token.get_secret_value(), settings
        )
        channel.token_key_version = 1
        channel.status = DarazChannelStatus.ACTIVE

    if settings.daraz_refresh_token is not None and (
        force_seed_tokens or channel.refresh_token_enc is None
    ):
        channel.refresh_token_enc = encrypt_token(
            settings.daraz_refresh_token.get_secret_value(), settings
        )

    await session.flush()
    return channel


def _channel_code(settings: Settings) -> str:
    if settings.daraz_shop_id:
        cleaned = "".join(
            ch if ch.isalnum() or ch in ("-", "_") else "_"
            for ch in settings.daraz_shop_id.strip().lower()
        ).strip("_")
        if cleaned:
            return cleaned[:64]
    return DEFAULT_CHANNEL_CODE


def resolve_access_token(channel: DarazChannel, settings: Settings) -> str:
    if channel.access_token_enc is not None:
        return decrypt_token(channel.access_token_enc, settings)
    if settings.daraz_access_token is not None:
        return settings.daraz_access_token.get_secret_value()
    if settings.daraz_data_mode is DarazDataMode.FIXTURES:
        return "fixture-access-token"
    raise DarazTokenError(
        f"Daraz channel '{channel.code}' has no access token configured. "
        "Supply DARAZ_ACCESS_TOKEN or authorize the channel."
    )


def resolve_refresh_token(channel: DarazChannel, settings: Settings) -> str | None:
    if channel.refresh_token_enc is not None:
        return decrypt_token(channel.refresh_token_enc, settings)
    if settings.daraz_refresh_token is not None:
        return settings.daraz_refresh_token.get_secret_value()
    return None


def token_expires_soon(
    channel: DarazChannel,
    *,
    within_minutes: int = 60,
    now: datetime | None = None,
) -> bool:
    if channel.token_expires_at is None:
        return False
    current = now or datetime.now(UTC)
    return channel.token_expires_at <= current + timedelta(minutes=within_minutes)


async def refresh_channel_token(
    session_factory: async_sessionmaker[AsyncSession],
    channel_id: UUID,
    client: DarazClientAdapter,
    settings: Settings,
    *,
    force: bool = False,
    actor: str = "system",
) -> DarazChannel:
    """Refresh a channel's Daraz OAuth token under a PostgreSQL advisory lock."""
    async with session_factory() as session:
        async with advisory_lock(session, f"daraz_token_refresh:{channel_id}") as acquired:
            if not acquired:
                channel = await session.get(DarazChannel, channel_id)
                if channel is None:
                    raise ConfigurationError("Daraz channel no longer exists")
                return channel

            channel = await session.get(DarazChannel, channel_id)
            if channel is None:
                raise ConfigurationError("Daraz channel no longer exists")

            if not force and not token_expires_soon(
                channel, within_minutes=settings.daraz_token_refresh_within_minutes
            ):
                return channel

            refresh_value = resolve_refresh_token(channel, settings)
            if not refresh_value:
                if force or token_expires_soon(channel, within_minutes=0):
                    channel.status = DarazChannelStatus.TOKEN_EXPIRED
                    record_audit(
                        session,
                        action="daraz.token_expired_no_refresh",
                        entity_type="daraz_channel",
                        entity_id=str(channel.id),
                        actor=actor,
                        after_state={"status": channel.status.value},
                    )
                    await session.commit()
                raise DarazTokenError(
                    f"Daraz channel '{channel.code}' has no refresh_token; re-authorization required."
                )

            try:
                response = await client.refresh_token(refresh_token=refresh_value)
            except (DarazApiError, DarazTokenError) as exc:
                channel.status = DarazChannelStatus.TOKEN_EXPIRED
                record_audit(
                    session,
                    action="daraz.token_refresh_failed",
                    entity_type="daraz_channel",
                    entity_id=str(channel.id),
                    actor=actor,
                    after_state={"status": channel.status.value, "error": exc.message[:200]},
                )
                await session.commit()
                raise DarazTokenError(
                    f"Daraz token refresh failed for '{channel.code}': {exc.message}"
                ) from exc

            new_access = str(response.get("access_token") or "").strip()
            new_refresh = str(response.get("refresh_token") or "").strip()
            if not new_access:
                channel.status = DarazChannelStatus.TOKEN_EXPIRED
                await session.commit()
                raise DarazTokenError("Daraz token refresh response omitted access_token")

            now = datetime.now(UTC)
            expires_in = _parse_positive_int(response.get("expires_in"))
            refresh_expires_in = _parse_positive_int(response.get("refresh_expires_in"))

            channel.access_token_enc = encrypt_token(new_access, settings)
            if new_refresh:
                channel.refresh_token_enc = encrypt_token(new_refresh, settings)
            channel.token_key_version = 1
            if expires_in is not None:
                channel.token_expires_at = now + timedelta(seconds=expires_in)
            if refresh_expires_in is not None:
                channel.refresh_expires_at = now + timedelta(seconds=refresh_expires_in)
            channel.status = DarazChannelStatus.ACTIVE

            record_audit(
                session,
                action="daraz.token_refreshed",
                entity_type="daraz_channel",
                entity_id=str(channel.id),
                actor=actor,
                after_state={
                    "status": channel.status.value,
                    "token_expires_at": (
                        channel.token_expires_at.isoformat() if channel.token_expires_at else None
                    ),
                },
            )
            await session.commit()
            return channel


def _parse_positive_int(value: object) -> int | None:
    if value is None or value == "":
        return None
    try:
        parsed = int(str(value))
    except ValueError:
        return None
    return parsed if parsed > 0 else None
