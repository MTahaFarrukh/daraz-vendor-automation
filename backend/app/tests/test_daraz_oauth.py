from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.v1.integrations import _channel_health_out
from app.core.config import Settings
from app.core.crypto import decrypt_token
from app.core.errors import DarazTokenError
from app.core.logging import REDACTED, redact_value
from app.core.security import hash_password
from app.db.session import dispose_engine, get_session
from app.main import app
from app.models.daraz import DarazChannel, DarazOAuthState
from app.models.enums import DarazChannelStatus, UserRole
from app.models.operations import AppUser, AuditLog
from app.services.daraz.client import HttpDarazClient
from app.services.daraz.signing import sign_daraz_request
from app.services.daraz.tokens import refresh_channel_token

ADMIN_PASSWORD = "OAuthTestPassword!2026"


def test_channel_health_token_readiness_uses_non_empty_encrypted_fields() -> None:
    empty_channel = DarazChannel(
        id=uuid4(),
        code="empty-readiness-test",
        name="Empty Readiness Test",
        region="pk",
        base_url="https://api.daraz.pk",
        status=DarazChannelStatus.ACTIVE,
        active=True,
        access_token_enc=None,
        refresh_token_enc=b"",
    )
    empty_health = _channel_health_out(empty_channel, None)
    assert empty_health.access_token_configured is False
    assert empty_health.refresh_token_configured is False

    channel = DarazChannel(
        id=uuid4(),
        code="readiness-test",
        name="Readiness Test",
        region="pk",
        base_url="https://api.daraz.pk",
        status=DarazChannelStatus.ACTIVE,
        active=True,
        access_token_enc=b"encrypted-access",
        refresh_token_enc=b"",
    )

    health = _channel_health_out(channel, None)

    assert health.access_token_configured is True
    assert health.refresh_token_configured is False
    assert health.has_refresh_token is False
    assert not hasattr(health, "access_token_enc")
    assert not hasattr(health, "refresh_token_enc")


@pytest.fixture()
async def oauth_client(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[httpx.AsyncClient]:
    async def override_session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
    app.dependency_overrides.clear()
    await dispose_engine()


async def _seed_and_login(
    client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    username: str = "oauth-admin",
) -> AppUser:
    async with session_factory() as session:
        user = AppUser(
            username=username,
            password_hash=hash_password(ADMIN_PASSWORD),
            role=UserRole.ADMIN,
            active=True,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)

    login = await client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": ADMIN_PASSWORD},
        headers={"Origin": "http://localhost:3000"},
    )
    assert login.status_code == 200
    return user


async def test_http_client_create_token_from_code_signing() -> None:
    captured_params: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/rest/auth/token/create"
        for k, v in request.url.params.items():
            captured_params[k] = v
        assert "access_token" not in captured_params
        expected_sign = sign_daraz_request(
            "secret-1",
            "/auth/token/create",
            {k: v for k, v in captured_params.items() if k != "sign"},
        )
        assert captured_params["sign"] == expected_sign
        return httpx.Response(
            200,
            json={
                "code": "0",
                "access_token": "live-access-1",
                "refresh_token": "live-refresh-1",
                "expires_in": 604800,
                "refresh_expires_in": 2592000,
                "country_user_info": [{"country": "pk", "seller_id": "pk-1001"}],
            },
        )

    http_client = HttpDarazClient(
        app_key="app-1",
        app_secret="secret-1",
        transport=httpx.MockTransport(handler),
    )
    resp = await http_client.create_token_from_code(code="auth-code-xyz")
    assert resp["access_token"] == "live-access-1"
    assert captured_params["code"] == "auth-code-xyz"


async def test_oauth_start_callback_replay_expiry_and_encryption(
    oauth_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    test_settings: Settings,
) -> None:
    # Starting authorization remains admin-only; callbacks are state-authenticated.
    assert (await oauth_client.post("/api/v1/integrations/daraz/oauth/start")).status_code == 401
    unauth_callback = await oauth_client.get(
        "/api/v1/integrations/daraz/oauth/callback?code=c1&state=wrong-state",
        headers={"Accept": "application/json"},
    )
    assert unauth_callback.status_code == 400
    assert unauth_callback.json()["error"]["code"] != "authentication_error"

    await _seed_and_login(oauth_client, session_factory)

    # Origin CSRF protection
    bad_origin = await oauth_client.post(
        "/api/v1/integrations/daraz/oauth/start",
        headers={"Origin": "https://evil.example"},
    )
    assert bad_origin.status_code == 403

    start_resp = await oauth_client.post(
        "/api/v1/integrations/daraz/oauth/start",
        headers={"Origin": "http://localhost:3000"},
    )
    assert start_resp.status_code == 200
    start_data = start_resp.json()
    parsed = urlparse(start_data["authorize_url"])
    qs = parse_qs(parsed.query)
    raw_state = qs["state"][0]
    assert not raw_state.startswith("oauth2:")
    assert qs["response_type"] == ["code"]
    assert qs["redirect_uri"] == [start_data["redirect_uri"]]
    oauth_client.cookies.clear()

    # Invalid state rejected without an admin session cookie.
    bad_state = await oauth_client.get(
        "/api/v1/integrations/daraz/oauth/callback?code=c1&state=wrong-state",
        headers={"Accept": "application/json"},
    )
    assert bad_state.status_code == 400

    # Browser HTML error redirects cleanly without exposing tokens
    bad_html = await oauth_client.get(
        "/api/v1/integrations/daraz/oauth/callback?code=c1&state=wrong-state",
        headers={"Accept": "text/html"},
        follow_redirects=False,
    )
    assert bad_html.status_code == 302
    assert "daraz_oauth=error" in bad_html.headers["location"]
    assert "reason=invalid_state" in bad_html.headers["location"]

    # Valid callback exchanges code and stores encrypted tokens
    cb_resp = await oauth_client.get(
        f"/api/v1/integrations/daraz/oauth/callback?code=goodcode123&state={raw_state}",
        headers={"Accept": "application/json"},
    )
    assert cb_resp.status_code == 200
    cb_json = cb_resp.json()
    assert cb_json["status"] == "authorized"
    assert cb_json["channel"]["seller_id"] == "fixture-seller-1"
    assert cb_json["channel"]["has_refresh_token"] is True
    assert cb_json["channel"]["access_token_configured"] is True
    assert cb_json["channel"]["refresh_token_configured"] is True
    assert "oauth-access-" not in cb_resp.text
    assert "oauth-refresh-" not in cb_resp.text

    # Replay / duplicate callback must be rejected
    replay_resp = await oauth_client.get(
        f"/api/v1/integrations/daraz/oauth/callback?code=goodcode123&state={raw_state}",
        headers={"Accept": "application/json"},
    )
    assert replay_resp.status_code == 400

    async with session_factory() as session:
        channel = await session.scalar(select(DarazChannel))
        assert channel is not None
        assert channel.access_token_enc is not None
        assert channel.refresh_token_enc is not None
        assert decrypt_token(channel.access_token_enc, test_settings) == "oauth-access-goodcode"
        assert decrypt_token(channel.refresh_token_enc, test_settings) == "oauth-refresh-goodcode"

        audit_actions = (await session.scalars(select(AuditLog.action))).all()
        assert "daraz.oauth_started" in audit_actions
        assert "daraz.oauth_authorized" in audit_actions
        assert "daraz.oauth_callback_rejected" in audit_actions


async def test_oauth_expired_state_rejected_without_session(
    oauth_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await _seed_and_login(oauth_client, session_factory, username="admin-one")
    start_resp = await oauth_client.post(
        "/api/v1/integrations/daraz/oauth/start",
        headers={"Origin": "http://localhost:3000"},
    )
    assert start_resp.status_code == 200
    raw_state = parse_qs(urlparse(start_resp.json()["authorize_url"]).query)["state"][0]

    # Force expiry
    async with session_factory() as session:
        state_row = await session.scalar(select(DarazOAuthState))
        assert state_row is not None
        state_row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await session.commit()

    oauth_client.cookies.clear()
    expired = await oauth_client.get(
        f"/api/v1/integrations/daraz/oauth/callback?code=c1&state={raw_state}",
        headers={"Accept": "application/json"},
    )
    assert expired.status_code == 400
    assert expired.json()["error"]["message"] == ("OAuth state expired. Start authorization again.")


async def test_oauth_callback_rejects_state_with_unavailable_channel(
    oauth_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    await _seed_and_login(oauth_client, session_factory)
    start_resp = await oauth_client.post(
        "/api/v1/integrations/daraz/oauth/start",
        headers={"Origin": "http://localhost:3000"},
    )
    assert start_resp.status_code == 200
    raw_state = parse_qs(urlparse(start_resp.json()["authorize_url"]).query)["state"][0]

    async with session_factory() as session:
        state_row = await session.scalar(select(DarazOAuthState))
        assert state_row is not None
        state_row.channel_code = "removed-channel"
        await session.commit()

    oauth_client.cookies.clear()
    callback = await oauth_client.get(
        f"/api/v1/integrations/daraz/oauth/callback?code=c2&state={raw_state}",
        headers={"Accept": "application/json"},
    )
    assert callback.status_code == 400
    assert callback.json()["error"]["message"] == (
        "The inventory channel for this authorization is no longer available."
    )

    async with session_factory() as session:
        original_channel = await session.scalar(select(DarazChannel))
        assert original_channel is not None
        assert original_channel.access_token_enc is None


async def test_refresh_never_overwrites_valid_refresh_token_on_incomplete_response(
    session_factory: async_sessionmaker[AsyncSession],
    test_settings: Settings,
) -> None:
    class IncompleteRefreshClient(HttpDarazClient):
        async def refresh_token(self, *, refresh_token: str) -> dict[str, object]:
            return {
                "code": "0",
                "access_token": "rotated-access-only",
                # Intentionally omit refresh_token!
                "expires_in": 86400,
            }

    from app.services.daraz.tokens import ensure_daraz_channel

    seeded = test_settings.model_copy(
        update={
            "daraz_access_token": SecretStr("initial-access"),
            "daraz_refresh_token": SecretStr("valid-refresh-keep-me"),
        }
    )
    async with session_factory() as session:
        channel = await ensure_daraz_channel(session, seeded)
        await session.commit()
        channel_id = channel.id

    client = IncompleteRefreshClient(app_key="k", app_secret="s")
    updated = await refresh_channel_token(
        session_factory,
        channel_id,
        client,
        seeded,
        force=True,
        actor="test",
    )
    assert updated.access_token_enc is not None
    assert decrypt_token(updated.access_token_enc, seeded) == "rotated-access-only"
    assert updated.refresh_token_enc is not None
    assert decrypt_token(updated.refresh_token_enc, seeded) == "valid-refresh-keep-me"

    class MissingAccessClient(HttpDarazClient):
        async def refresh_token(self, *, refresh_token: str) -> dict[str, object]:
            return {"code": "0"}

    with pytest.raises(DarazTokenError):
        await refresh_channel_token(
            session_factory,
            channel_id,
            MissingAccessClient(app_key="k", app_secret="s"),
            seeded,
            force=True,
            actor="test",
        )

    async with session_factory() as session:
        still_intact = await session.get(DarazChannel, channel_id)
        assert still_intact is not None
        assert still_intact.refresh_token_enc is not None
        assert decrypt_token(still_intact.refresh_token_enc, seeded) == "valid-refresh-keep-me"


def test_oauth_query_redaction_preserves_business_codes() -> None:
    redacted = redact_value(
        {
            "code": "SARLZ",
            "authorization_code": "secret-auth-code",
            "callback": "http://localhost:3000/api/v1/integrations/daraz/oauth/callback?code=abc&state=xyz",
        }
    )
    assert redacted["code"] == "SARLZ"
    assert redacted["authorization_code"] == REDACTED
    assert "abc" not in redacted["callback"]
    assert "xyz" not in redacted["callback"]
