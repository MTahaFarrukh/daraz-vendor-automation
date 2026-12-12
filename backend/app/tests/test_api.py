import hashlib
import hmac
import time
from collections.abc import AsyncIterator

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.session import dispose_engine, get_session
from app.main import app
from app.models.enums import UserRole
from app.models.operations import AppUser

ADMIN_PASSWORD = "ApiTestPassword!2026"


def _internal_headers(path: str, timestamp: int | None = None) -> dict[str, str]:
    token = get_settings().api_internal_token.get_secret_value()
    signed_at = int(time.time()) if timestamp is None else timestamp
    body_digest = hashlib.sha256(b"").hexdigest()
    payload = f"{signed_at}\nGET\n{path}\n{body_digest}"
    signature = hmac.new(token.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return {
        "Authorization": f"Bearer {token}",
        "X-Internal-Timestamp": str(signed_at),
        "X-Internal-Signature": signature,
    }


@pytest.fixture()
async def api_client(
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


async def test_login_inventory_and_health_endpoints(
    api_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        session.add(
            AppUser(
                username="api-admin",
                password_hash=hash_password(ADMIN_PASSWORD),
                role=UserRole.ADMIN,
                active=True,
            )
        )
        await session.commit()

    rejected = await api_client.post(
        "/api/v1/auth/login",
        json={"username": "api-admin", "password": ADMIN_PASSWORD},
        headers={"Origin": "https://evil.example"},
    )
    assert rejected.status_code == 403

    login = await api_client.post(
        "/api/v1/auth/login",
        json={"username": "api-admin", "password": ADMIN_PASSWORD},
        headers={"Origin": "http://localhost:3000"},
    )
    assert login.status_code == 200
    assert login.json()["username"] == "api-admin"
    assert "daraz_admin_session" in api_client.cookies

    me = await api_client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["role"] == "admin"

    sync = await api_client.post(
        "/api/v1/inventory/sync",
        headers={"Origin": "http://localhost:3000"},
    )
    assert sync.status_code == 200
    runs = sync.json()["runs"]
    assert len(runs) == 2
    assert all(run["status"] == "succeeded" for run in runs)

    items = await api_client.get("/api/v1/inventory/items?limit=100")
    assert items.status_code == 200
    payload = items.json()
    assert payload["total"] == 11
    premium = next(item for item in payload["items"] if item["name"] == "Premium Handbag")
    assert premium["owner_code"] == "SARLZ"
    taha = next(level for level in premium["stock_levels"] if level["column_key"] == "Taha Qty")
    assert taha["qty"] == 3
    assert taha["owner_code"] == "SARLZ"
    assert any(item["identity_status"] == "duplicate_unresolved" for item in payload["items"])

    sources = await api_client.get("/api/v1/inventory/sources")
    assert sources.status_code == 200
    assert len(sources.json()) == 2
    assert all(source["read_only"] for source in sources.json())

    integration = await api_client.get("/api/v1/integrations/health")
    assert integration.status_code == 200
    assert integration.json()["sheets_mode"] == "fixtures"
    assert integration.json()["ready"] is True

    warnings = await api_client.get("/api/v1/inventory/validation-warnings")
    assert warnings.status_code == 200
    assert len(warnings.json()) == 2

    logout = await api_client.post("/api/v1/auth/logout")
    assert logout.status_code == 204

    unauthenticated = await api_client.get("/api/v1/inventory/items")
    assert unauthenticated.status_code == 401


async def test_health_live_and_ready(api_client: httpx.AsyncClient) -> None:
    live = await api_client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "ok"

    ready = await api_client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["checks"]["database"] == "ok"


async def test_internal_health_requires_valid_hmac(api_client: httpx.AsyncClient) -> None:
    missing = await api_client.get("/internal/v1/health")
    assert missing.status_code == 401

    stale = await api_client.get(
        "/internal/v1/health",
        headers=_internal_headers("/internal/v1/health", timestamp=int(time.time()) - 3600),
    )
    assert stale.status_code == 401

    unsigned = await api_client.get(
        "/internal/v1/health",
        headers={
            "Authorization": f"Bearer {get_settings().api_internal_token.get_secret_value()}",
            "X-Internal-Timestamp": str(int(time.time())),
        },
    )
    assert unsigned.status_code == 401

    accepted = await api_client.get(
        "/internal/v1/health",
        headers=_internal_headers("/internal/v1/health"),
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "ok"

