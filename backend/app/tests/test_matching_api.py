from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.security import hash_password
from app.db.session import dispose_engine, get_session
from app.main import app
from app.models.daraz import DarazChannel, DarazOrder, DarazOrderItem
from app.models.enums import (
    ColorExtractionStatus,
    DarazChannelStatus,
    IdentityStatus,
    NormalizedOrderStatus,
    OrderIngestSource,
    UserRole,
)
from app.models.inventory import InventoryItem, InventorySource
from app.models.operations import AppUser
from app.models.vendor import Vendor

ADMIN_PASSWORD = "MatchingApiTestPassword!2026"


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


async def test_matching_and_mappings_admin_workflow(
    api_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    unauth = await api_client.get("/api/v1/matching/reviews")
    assert unauth.status_code == 401

    async with session_factory() as session:
        session.add(
            AppUser(
                username="match_admin",
                password_hash=hash_password(ADMIN_PASSWORD),
                role=UserRole.ADMIN,
                active=True,
            )
        )
        suffix = uuid.uuid4().hex[:6]
        channel = DarazChannel(
            code=f"api-ch-{suffix}",
            name="API Store",
            base_url="https://api.daraz.pk",
            status=DarazChannelStatus.ACTIVE,
            active=True,
        )
        source = InventorySource(
            key=f"api-src-{suffix}",
            name="API Inventory",
            spreadsheet_id_env_ref="SHEET_API",
            tab_name="Inventory",
            header_detection={},
            column_map={},
            category_headings=[],
            active=True,
        )
        alternate_source = InventorySource(
            key=f"api-src-alt-{suffix}",
            name="Alternate API Inventory",
            spreadsheet_id_env_ref="SHEET_API_ALT",
            tab_name="Inventory",
            header_detection={},
            column_map={},
            category_headings=[],
            active=True,
        )
        vendor = Vendor(
            code=f"api-vnd-{suffix}",
            name="API Vendor",
            is_personal=False,
            active=True,
        )
        session.add_all([channel, source, alternate_source, vendor])
        await session.flush()

        inv1 = InventoryItem(
            source_id=source.id,
            owner_id=vendor.id,
            external_key=f"lamp-red-{suffix}",
            identity_fingerprint=("1" * 64),
            identity_status=IdentityStatus.NORMAL,
            source_row_number=1,
            name="Desk Lamp",
            normalized_name="desk lamp",
            variation_text_raw="Red",
            parsed_variations={"colors": ["Red"]},
            color_values_raw=["Red"],
            color_values_normalized=["red"],
            purchase_rate=Decimal("1200.00"),
            active=True,
            raw_row={},
        )
        inv2 = InventoryItem(
            source_id=source.id,
            owner_id=vendor.id,
            external_key=f"lamp-red-v2-{suffix}",
            identity_fingerprint=("2" * 64),
            identity_status=IdentityStatus.NORMAL,
            source_row_number=2,
            name="Desk Lamp Pro",
            normalized_name="desk lamp pro",
            variation_text_raw="Red",
            parsed_variations={"colors": ["Red"]},
            color_values_raw=["Red"],
            color_values_normalized=["red"],
            purchase_rate=Decimal("1400.00"),
            active=True,
            raw_row={},
        )
        inv3 = InventoryItem(
            source_id=alternate_source.id,
            owner_id=vendor.id,
            external_key=f"lamp-red-alt-{suffix}",
            identity_fingerprint=("3" * 64),
            identity_status=IdentityStatus.NORMAL,
            source_row_number=1,
            name="Desk Lamp",
            normalized_name="desk lamp",
            variation_text_raw="Red",
            parsed_variations={"colors": ["Red"]},
            color_values_raw=["Red"],
            color_values_normalized=["red"],
            purchase_rate=Decimal("1250.00"),
            active=True,
            raw_row={},
        )
        order = DarazOrder(
            channel_id=channel.id,
            platform_order_id=f"ORD-API-{suffix}",
            platform_status="pending",
            normalized_status=NormalizedOrderStatus.PENDING,
            platform_statuses=["pending"],
            ingest_source=OrderIngestSource.POLL,
            first_seen_at=datetime.now(UTC),
            last_synced_at=datetime.now(UTC),
            raw_payload={},
        )
        session.add_all([inv1, inv2, inv3, order])
        await session.flush()

        order_item = DarazOrderItem(
            order_id=order.id,
            channel_id=channel.id,
            platform_order_item_id=f"ITM-API-{suffix}",
            title="Desk Lamp",
            variation={"Color Family": "Red"},
            variation_key="color_family=red",
            color_family_raw="Red",
            color_family_normalized="red",
            color_extraction_status=ColorExtractionStatus.PRESENT,
            qty=3,
            raw_payload={},
        )
        session.add(order_item)
        await session.commit()

    login = await api_client.post(
        "/api/v1/auth/login",
        json={"username": "match_admin", "password": ADMIN_PASSWORD},
    )
    assert login.status_code == 200

    eval_res = await api_client.post("/api/v1/matching/evaluate")
    assert eval_res.status_code == 200
    assert eval_res.json()["needs_review"] == 1

    reviews_res = await api_client.get("/api/v1/matching/reviews?status=open")
    assert reviews_res.status_code == 200
    reviews = reviews_res.json()["items"]
    assert len(reviews) == 1
    review_id = reviews[0]["id"]
    assert reviews[0]["requested_quantity"] == 3
    assert reviews[0]["candidates"][0]["available_stock"] == 0
    assert reviews[0]["candidates"][0]["stock_sufficient"] is False
    assert {candidate["source_id"] for candidate in reviews[0]["candidates"]} == {
        str(source.id),
        str(alternate_source.id),
    }

    resolve_res = await api_client.post(
        f"/api/v1/matching/reviews/{review_id}/resolve",
        json={
            "inventory_item_id": str(inv1.id),
            "inventory_source_id": str(source.id),
            "color_match_mode": "exact",
            "keywords": ["lamp", "desk"],
            "save_inventory_alias": True,
        },
    )
    assert resolve_res.status_code == 200
    mapping_id = resolve_res.json()["mapping"]["id"]
    assert resolve_res.json()["mapping"]["version"] == 1

    correct_res = await api_client.post(
        f"/api/v1/mappings/{mapping_id}/correct",
        json={
            "inventory_item_id": str(inv2.id),
            "color_match_mode": "exact",
            "reason": "Actually Desk Lamp Pro",
        },
    )
    assert correct_res.status_code == 200
    new_mapping_id = correct_res.json()["id"]
    assert correct_res.json()["version"] == 2
    assert correct_res.json()["supersedes_id"] == mapping_id

    audit_res = await api_client.get(f"/api/v1/mappings/{new_mapping_id}/audit")
    assert audit_res.status_code == 200
    audit_actions = {entry["action"] for entry in audit_res.json()}
    assert "corrected_created" in audit_actions
    assert "source_selected" in audit_actions

    deact_res = await api_client.post(
        f"/api/v1/mappings/{new_mapping_id}/deactivate",
        json={"reason": "Obsolete SKU"},
    )
    assert deact_res.status_code == 200
    assert deact_res.json()["status"] == "rejected"
