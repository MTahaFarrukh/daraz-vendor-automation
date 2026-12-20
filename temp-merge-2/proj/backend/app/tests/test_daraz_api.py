from collections.abc import AsyncIterator

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import hash_password
from app.db.session import dispose_engine, get_session
from app.main import app
from app.models.enums import UserRole
from app.models.operations import AppUser, AuditLog

ADMIN_PASSWORD = "OrdersApiPassword!2026"


@pytest.fixture()
async def orders_client(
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


async def test_orders_api_sync_filters_detail_reprocess_and_audit(
    orders_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    unauthenticated = await orders_client.get("/api/v1/orders")
    assert unauthenticated.status_code == 401

    async with session_factory() as session:
        session.add(
            AppUser(
                username="orders-admin",
                password_hash=hash_password(ADMIN_PASSWORD),
                role=UserRole.ADMIN,
                active=True,
            )
        )
        await session.commit()

    login = await orders_client.post(
        "/api/v1/auth/login",
        json={"username": "orders-admin", "password": ADMIN_PASSWORD},
        headers={"Origin": "http://localhost:3000"},
    )
    assert login.status_code == 200

    bad_origin = await orders_client.post(
        "/api/v1/orders/sync",
        headers={"Origin": "https://evil.example"},
    )
    assert bad_origin.status_code == 403

    sync_resp = await orders_client.post(
        "/api/v1/orders/sync",
        json={"lookback_days": 3650},
        headers={"Origin": "http://localhost:3000"},
    )
    assert sync_resp.status_code == 200
    assert sync_resp.json()["status"] == "succeeded"
    # Fixture order 200001004 is "canceled": the strict Ready-to-Ship-only filter must reject it.
    assert sync_resp.json()["orders_created"] == 3

    all_orders = await orders_client.get("/api/v1/orders")
    assert all_orders.status_code == 200
    assert all_orders.json()["total"] == 3
    assert "200001004" not in {o["platform_order_id"] for o in all_orders.json()["items"]}
    first_order = all_orders.json()["items"][0]
    assert "buyer_name" not in first_order

    missing_color = await orders_client.get("/api/v1/orders?color_status=missing")
    assert missing_color.status_code == 200
    assert missing_color.json()["total"] == 1
    assert missing_color.json()["items"][0]["platform_order_id"] == "200001002"

    pink_orders = await orders_client.get("/api/v1/orders?color=Pink")
    assert pink_orders.status_code == 200
    assert pink_orders.json()["total"] == 1
    pink_id = pink_orders.json()["items"][0]["id"]

    detail = await orders_client.get(f"/api/v1/orders/{pink_id}")
    assert detail.status_code == 200
    detail_json = detail.json()
    assert detail_json["items"][0]["color_family_raw"] == "Pink"
    assert detail_json["items"][0]["color_family_normalized"] == "pink"
    assert len(detail_json["status_history"]) == 1

    reprocess = await orders_client.post(
        f"/api/v1/orders/{pink_id}/reprocess",
        headers={"Origin": "http://localhost:3000"},
    )
    assert reprocess.status_code == 200
    assert reprocess.json()["id"] == pink_id

    reconcile = await orders_client.post(
        "/api/v1/orders/reconcile",
        json={"lookback_days": 3650},
        headers={"Origin": "http://localhost:3000"},
    )
    assert reconcile.status_code == 200
    assert reconcile.json()["status"] == "succeeded"

    health = await orders_client.get("/api/v1/integrations/health")
    assert health.status_code == 200
    daraz_health = health.json()["daraz"]
    assert daraz_health["mode"] == "fixtures"
    assert daraz_health["ready"] is True
    assert len(daraz_health["channels"]) == 1

    runs = await orders_client.get("/api/v1/integrations/daraz/sync-runs")
    assert runs.status_code == 200
    assert len(runs.json()) == 2

    async with session_factory() as session:
        audit_actions = (await session.scalars(select(AuditLog.action))).all()
        assert "daraz.sync_started" in audit_actions
        assert "daraz.order_reprocessed" in audit_actions
