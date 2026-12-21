"""HTTP-level tests: authorization, allocation->ledger flow, sourcing and WhatsApp safety."""

import uuid
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_current_user
from app.core.config import Settings, get_settings
from app.core.security import hash_password
from app.db.session import dispose_engine, get_session
from app.main import app
from app.models import (
    LedgerEntry,
    OrderItemAllocation,
    UserRole,
    Vendor,
    WhatsAppMessage,
)
from app.models.operations import AppUser
from app.services.whatsapp.client import SendResult
from app.tests.helpers import scalar_or_fail
from app.tests.test_finance import World, confirm, make_item, seed_world
from app.tests.test_matching_service import _make_order_item

PASSWORD = "FinanceApiTestPassword!2026"
SF = async_sessionmaker[AsyncSession]


class FakeWhatsApp:
    def __init__(self, result: SendResult | None = None) -> None:
        self.result = result or SendResult(True, provider_message_id="wamid-1")
        self.sent: list[tuple[str, str, str]] = []

    async def status(self) -> dict[str, Any]:
        return {"reachable": True, "state": "open", "connected": True}

    async def send(self, jid: str, text: str, client_message_id: str) -> SendResult:
        self.sent.append((jid, text, client_message_id))
        return self.result


@pytest.fixture()
async def api(session_factory: SF) -> AsyncIterator[httpx.AsyncClient]:
    async def override_session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override_session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
    app.dependency_overrides.clear()
    await dispose_engine()


async def login(api: httpx.AsyncClient, session_factory: SF) -> None:
    async with session_factory() as s:
        s.add(
            AppUser(
                username="fin_admin",
                password_hash=hash_password(PASSWORD),
                role=UserRole.ADMIN,
                active=True,
            )
        )
        await s.commit()
    r = await api.post("/api/v1/auth/login", json={"username": "fin_admin", "password": PASSWORD})
    assert r.status_code == 200


async def world(
    session_factory: SF, *, stock: dict[str, int], qty: int = 2, rate: str | None = "100.00"
) -> tuple[Any, str, str, str]:
    async with session_factory() as s:
        w: World = await seed_world(s)
        item = await make_item(s, w, "evo_mtf", stock=stock, rate=rate)
        oi = await _make_order_item(s, w.channel, title="Matte Cover", qty=qty)
        await confirm(s, w, oi, item)
        await s.commit()
        return w, str(item.id), str(oi.id), str(oi.order_id)


GET_ENDPOINTS = [
    "/api/v1/vendors",
    "/api/v1/ledger/entries",
    "/api/v1/ledger/summary",
    f"/api/v1/vendors/{uuid.uuid4()}/statement",
    f"/api/v1/orders/{uuid.uuid4()}/financials",
    f"/api/v1/order-items/{uuid.uuid4()}/allocation-options",
    "/api/v1/sourcing/requests",
    f"/api/v1/sourcing/requests/{uuid.uuid4()}",
    "/api/v1/whatsapp/status",
    "/api/v1/whatsapp/qr",
    "/api/v1/stock/pools",
    "/api/v1/orders/fulfilment-counts",
    "/api/v1/whatsapp/groups",
    f"/api/v1/orders/{uuid.uuid4()}/dispatch",
    "/api/v1/stock/events",
    f"/api/v1/stock/pools/{uuid.uuid4()}/{uuid.uuid4()}",
    "/api/v1/whatsapp/messages",
    "/api/v1/dashboard/summary",
    "/api/v1/settings/overview",
]
POST_ENDPOINTS = [
    "/api/v1/allocations",
    "/api/v1/allocations/confirm-match",
    "/api/v1/whatsapp/connect",
    "/api/v1/stock/reconcile",
    "/api/v1/whatsapp/group",
    f"/api/v1/orders/{uuid.uuid4()}/dispatch/{uuid.uuid4()}/drafts",
    f"/api/v1/whatsapp/messages/{uuid.uuid4()}/check-delivery",
    "/api/v1/stock/adjustments",
    f"/api/v1/allocations/{uuid.uuid4()}/reverse",
    "/api/v1/vendors",
    f"/api/v1/vendors/{uuid.uuid4()}/update",
    "/api/v1/ledger/entries",
    f"/api/v1/ledger/entries/{uuid.uuid4()}/reverse",
    "/api/v1/sourcing/requests",
    f"/api/v1/sourcing/requests/{uuid.uuid4()}/responses",
    f"/api/v1/sourcing/requests/{uuid.uuid4()}/decide",
    f"/api/v1/sourcing/requests/{uuid.uuid4()}/cancel",
    f"/api/v1/sourcing/requests/{uuid.uuid4()}/whatsapp/drafts",
    f"/api/v1/whatsapp/messages/{uuid.uuid4()}/send",
    f"/api/v1/whatsapp/messages/{uuid.uuid4()}/resolve",
    f"/api/v1/whatsapp/messages/{uuid.uuid4()}/cancel",
]


async def test_every_new_endpoint_requires_authentication(api: httpx.AsyncClient) -> None:
    for path in GET_ENDPOINTS:
        assert (await api.get(path)).status_code == 401, path
    for path in POST_ENDPOINTS:
        assert (await api.post(path, json={})).status_code == 401, path


async def test_non_admin_user_is_rejected(api: httpx.AsyncClient, session_factory: SF) -> None:
    roles = [r for r in UserRole if r is not UserRole.ADMIN]
    if not roles:
        # The current schema only provisions admins. Verify the database boundary
        # and exercise the route guard with a non-admin authentication result.
        async with session_factory() as s:
            from sqlalchemy import text

            with pytest.raises(IntegrityError):
                await s.execute(
                    text(
                        "INSERT INTO app_users (id, username, password_hash, role, active) VALUES (:id, 'viewer', 'fixture', 'staff', true)"
                    ),
                    {"id": uuid.uuid4()},
                )
        app.dependency_overrides[get_current_user] = lambda: AppUser(
            username="viewer", role="staff"
        )
        assert (await api.get("/api/v1/vendors")).status_code in (401, 403)
        return
    async with session_factory() as s:
        s.add(
            AppUser(
                username="viewer", password_hash=hash_password(PASSWORD), role=roles[0], active=True
            )
        )
        await s.commit()
    await api.post("/api/v1/auth/login", json={"username": "viewer", "password": PASSWORD})
    assert (await api.get("/api/v1/vendors")).status_code in (401, 403)


async def test_allocation_flow_over_http_with_ledger_and_reversal(
    api: httpx.AsyncClient, session_factory: SF
) -> None:
    await login(api, session_factory)
    w, item_id, oi_id, order_id = await world(session_factory, stock={"EVO": 2, "MTF": 3})

    opts = (await api.get(f"/api/v1/order-items/{oi_id}/allocation-options")).json()
    cand = next(c for c in opts["candidates"] if c["inventory_item_id"] == item_id)
    assert cand["match_confirmed"] and cand["reasons"]
    pools = {p["vendor_code"]: p for p in cand["pools"]}
    assert pools["EVO"]["eligible"] and pools["EVO"]["will_create_payable"]
    assert pools["MTF"]["is_personal"] and pools["MTF"]["will_create_payable"] is False

    body = {
        "order_item_id": oi_id,
        "inventory_item_id": item_id,
        "vendor_id": str(w.v["EVO"].id),
        "qty": 2,
        "client_request_id": "req-0001-abcd",
    }
    r1 = await api.post("/api/v1/allocations", json=body)
    r2 = await api.post("/api/v1/allocations", json=body)  # double-click / retry
    assert r1.status_code == 201 and r2.status_code == 201
    assert r1.json()["id"] == r2.json()["id"] and r2.json()["created"] is False
    assert Decimal(r1.json()["payable_amount"]) == Decimal("200.00")

    vendors = {v["code"]: v for v in (await api.get("/api/v1/vendors")).json()}
    assert Decimal(vendors["EVO"]["balance"]) == Decimal("200.00")
    assert vendors["MTF"]["kind"] == "personal" and Decimal(vendors["MTF"]["balance"]) == 0

    fin = (await api.get(f"/api/v1/orders/{order_id}/financials")).json()
    assert len(fin["allocations"]) == 1 and Decimal(fin["net_payable_total"]) == Decimal("200.00")

    over = await api.post(
        "/api/v1/allocations", json={**body, "client_request_id": "req-0002-abcd"}
    )
    assert over.status_code in (409, 422)  # nothing left to allocate

    rev = await api.post(
        f"/api/v1/allocations/{r1.json()['id']}/reverse",
        json={"reversal_type": "cancellation", "reason": "customer cancelled"},
    )
    assert rev.status_code == 200 and rev.json()["status"] == "reversed"
    vendors = {v["code"]: v for v in (await api.get("/api/v1/vendors")).json()}
    assert Decimal(vendors["EVO"]["balance"]) == 0
    again = await api.post(
        f"/api/v1/allocations/{r1.json()['id']}/reverse",
        json={"reversal_type": "cancellation", "reason": "again"},
    )
    assert again.status_code == 409


async def test_manual_hisaab_entries_statement_and_validation(
    api: httpx.AsyncClient, session_factory: SF
) -> None:
    await login(api, session_factory)
    async with session_factory() as s:
        evo = (await scalar_or_fail(s, select(Vendor).where(Vendor.code == "EVO"))).id
        mtf = (await scalar_or_fail(s, select(Vendor).where(Vendor.code == "MTF"))).id

    def entry(kind: str, amount: str, **kw: Any) -> dict[str, Any]:
        return {
            "vendor_id": str(evo),
            "entry_type": kind,
            "amount": amount,
            "description": "test",
            **kw,
        }

    assert (
        await api.post("/api/v1/ledger/entries", json=entry("manual_addition", "1000"))
    ).status_code == 201
    pay = await api.post("/api/v1/ledger/entries", json=entry("payment", "250.50", reference="TX9"))
    assert pay.status_code == 201 and Decimal(pay.json()["amount"]) == Decimal("-250.50")

    bad = [
        entry("manual_addition", "-5"),
        entry("manual_addition", "0"),
        entry("manual_addition", "1.999"),
        entry("correction", "5"),  # needs direction
        entry("payment", "5", direction="increase"),
        {**entry("manual_addition", "5"), "vendor_id": str(mtf)},  # personal vendor
        {**entry("manual_addition", "5"), "bogus": 1},  # unknown field
        {**entry("manual_addition", "5"), "description": ""},
    ]
    for payload in bad:
        r = await api.post("/api/v1/ledger/entries", json=payload)
        assert r.status_code in (400, 422), payload

    corr = await api.post(
        "/api/v1/ledger/entries", json=entry("correction", "50", direction="decrease")
    )
    assert Decimal(corr.json()["amount"]) == Decimal("-50.00")

    stmt = (await api.get(f"/api/v1/vendors/{evo}/statement")).json()
    assert Decimal(stmt["vendor"]["balance"]) == Decimal("699.50")
    assert [Decimal(e["running_balance"]) for e in stmt["entries"]] == [
        Decimal("1000.00"),
        Decimal("749.50"),
        Decimal("699.50"),
    ]
    paged = (await api.get(f"/api/v1/vendors/{evo}/statement?limit=1&offset=2")).json()
    assert Decimal(paged["opening_balance"]) == Decimal("749.50")
    assert Decimal(paged["entries"][0]["running_balance"]) == Decimal("699.50")

    rev = await api.post(
        f"/api/v1/ledger/entries/{pay.json()['id']}/reverse", json={"reason": "wrong amount"}
    )
    assert rev.status_code == 200 and Decimal(rev.json()["amount"]) == Decimal("250.50")
    assert (
        await api.post(
            f"/api/v1/ledger/entries/{pay.json()['id']}/reverse", json={"reason": "twice"}
        )
    ).status_code == 409
    listing = (await api.get("/api/v1/ledger/entries?limit=50")).json()
    assert listing["total"] == 4  # addition, payment, correction, reversal
    assert next(e for e in listing["items"] if e["id"] == pay.json()["id"])["is_reversed"] is True


async def test_create_vendor_is_never_personal_and_codes_are_unique(
    api: httpx.AsyncClient, session_factory: SF
) -> None:
    await login(api, session_factory)
    a = (await api.post("/api/v1/vendors", json={"name": "Ali Traders"})).json()
    b = (await api.post("/api/v1/vendors", json={"name": "Ali Traders"})).json()
    assert a["code"] != b["code"] and a["is_personal"] is False
    assert (
        await api.post("/api/v1/vendors", json={"name": "x", "is_personal": True})
    ).status_code == 422


async def _sourcing_world(
    api: httpx.AsyncClient, session_factory: SF
) -> tuple[Any, str, str, dict[str, Any], dict[str, Any]]:
    await login(api, session_factory)
    w, item_id, oi_id, order_id = await world(session_factory, stock={"EVO": 0, "MTF": 0}, qty=3)
    ali = (await api.post("/api/v1/vendors", json={"name": "Ali Traders"})).json()
    req = await api.post(
        "/api/v1/sourcing/requests", json={"order_item_id": oi_id, "qty_required": 3}
    )
    assert req.status_code == 201, req.text
    return w, oi_id, order_id, ali, req.json()


async def test_sourcing_flow_records_decision_and_expense(
    api: httpx.AsyncClient, session_factory: SF
) -> None:
    w, oi_id, order_id, ali, req = await _sourcing_world(api, session_factory)
    rid = req["id"]
    dup = await api.post(
        "/api/v1/sourcing/requests", json={"order_item_id": oi_id, "qty_required": 1}
    )
    assert dup.status_code == 409  # one active request per order item

    resp = await api.post(
        f"/api/v1/sourcing/requests/{rid}/responses",
        json={"vendor_id": ali["id"], "available_qty": 5, "unit_vendor_price": "80.00"},
    )
    assert resp.status_code == 201 and resp.json()["status"] == "quoted"

    decide = await api.post(
        f"/api/v1/sourcing/requests/{rid}/decide",
        json={"vendor_id": ali["id"], "qty": 3, "unit_vendor_price": "80.00"},
    )
    assert decide.status_code == 200 and decide.json()["status"] == "decided"
    again = await api.post(
        f"/api/v1/sourcing/requests/{rid}/decide",
        json={"vendor_id": ali["id"], "qty": 3, "unit_vendor_price": "80.00"},
    )
    assert again.status_code == 409  # no double-booking of the expense
    vendors = {v["code"]: v for v in (await api.get("/api/v1/vendors")).json()}
    assert Decimal(vendors[ali["code"]]["balance"]) == Decimal("240.00")
    summary = (await api.get("/api/v1/ledger/summary")).json()
    assert Decimal(summary["sourcing_expenses"]) == Decimal("240.00")


async def test_whatsapp_dry_run_never_sends_and_needs_exact_hash(
    api: httpx.AsyncClient, session_factory: SF, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeWhatsApp()
    monkeypatch.setattr("app.api.v1.sourcing.get_whatsapp_client", lambda _s: fake)
    _, _, _, _, req = await _sourcing_world(api, session_factory)  # default settings: dry-run ON
    detail = (await api.get(f"/api/v1/sourcing/requests/{req['id']}")).json()
    assert (
        detail["whatsapp"]["dry_run"] is True
        and "Color Family: Pink" in detail["whatsapp"]["preview_body"]
    )

    draft = (
        await api.post(f"/api/v1/sourcing/requests/{req['id']}/whatsapp/drafts", json={})
    ).json()
    no_confirm = await api.post(
        f"/api/v1/whatsapp/messages/{draft['id']}/send",
        json={"expected_body_hash": draft["body_hash"], "confirm": False},
    )
    assert no_confirm.status_code == 422 or no_confirm.status_code == 400
    wrong = await api.post(
        f"/api/v1/whatsapp/messages/{draft['id']}/send",
        json={"expected_body_hash": "0" * 64, "confirm": True},
    )
    assert wrong.status_code == 409
    ok = await api.post(
        f"/api/v1/whatsapp/messages/{draft['id']}/send",
        json={"expected_body_hash": draft["body_hash"], "confirm": True},
    )
    assert ok.status_code == 200 and ok.json()["status"] == "dry_run"
    assert fake.sent == []  # nothing left the building


def _live_settings() -> Settings:
    return get_settings().model_copy(
        update={"whatsapp_dry_run": False, "whatsapp_group_jid": "120363000000@g.us"}
    )


async def test_whatsapp_real_send_is_single_and_never_blindly_retried(
    api: httpx.AsyncClient, session_factory: SF, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeWhatsApp()
    monkeypatch.setattr("app.api.v1.sourcing.get_whatsapp_client", lambda _s: fake)
    app.dependency_overrides[get_settings] = _live_settings
    _, _, _, _, req = await _sourcing_world(api, session_factory)
    draft = (
        await api.post(f"/api/v1/sourcing/requests/{req['id']}/whatsapp/drafts", json={})
    ).json()
    payload = {"expected_body_hash": draft["body_hash"], "confirm": True}

    sent = await api.post(f"/api/v1/whatsapp/messages/{draft['id']}/send", json=payload)
    assert sent.status_code == 200 and sent.json()["status"] == "sent"
    again = await api.post(f"/api/v1/whatsapp/messages/{draft['id']}/send", json=payload)
    assert again.status_code == 409
    assert len(fake.sent) == 1 and fake.sent[0][0] == "120363000000@g.us"
    detail = (await api.get(f"/api/v1/sourcing/requests/{req['id']}")).json()
    assert detail["status"] == "awaiting_response"

    # Same text drafted again must not be sendable a second time.
    draft2 = (
        await api.post(f"/api/v1/sourcing/requests/{req['id']}/whatsapp/drafts", json={})
    ).json()
    dup = await api.post(
        f"/api/v1/whatsapp/messages/{draft2['id']}/send",
        json={"expected_body_hash": draft2["body_hash"], "confirm": True},
    )
    assert dup.status_code == 409 and len(fake.sent) == 1


async def test_whatsapp_timeout_is_unknown_and_requires_manual_resolution(
    api: httpx.AsyncClient, session_factory: SF, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeWhatsApp(SendResult(False, error_code="unknown_outcome", definitive_failure=False))
    monkeypatch.setattr("app.api.v1.sourcing.get_whatsapp_client", lambda _s: fake)
    app.dependency_overrides[get_settings] = _live_settings
    _, _, _, _, req = await _sourcing_world(api, session_factory)
    draft = (
        await api.post(f"/api/v1/sourcing/requests/{req['id']}/whatsapp/drafts", json={})
    ).json()
    payload = {"expected_body_hash": draft["body_hash"], "confirm": True}
    r = await api.post(f"/api/v1/whatsapp/messages/{draft['id']}/send", json=payload)
    assert r.json()["status"] == "unknown" and "unknown" in r.json()["error_message"].lower()
    assert (
        await api.post(f"/api/v1/whatsapp/messages/{draft['id']}/send", json=payload)
    ).status_code == 409
    assert len(fake.sent) == 1  # no blind retry
    res = await api.post(
        f"/api/v1/whatsapp/messages/{draft['id']}/resolve", json={"outcome": "not_sent"}
    )
    assert res.json()["status"] == "failed"
    retry = await api.post(f"/api/v1/whatsapp/messages/{draft['id']}/send", json=payload)
    assert retry.status_code == 409 and len(fake.sent) == 1
    fresh = (
        await api.post(f"/api/v1/sourcing/requests/{req['id']}/whatsapp/drafts", json={})
    ).json()
    assert fresh["id"] != draft["id"]
    retry = await api.post(f"/api/v1/whatsapp/messages/{fresh['id']}/send", json=payload)
    assert retry.status_code == 200 and len(fake.sent) == 2


async def test_whatsapp_definitive_failure_is_sanitized(
    api: httpx.AsyncClient, session_factory: SF, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeWhatsApp(SendResult(False, error_code="not_connected", definitive_failure=True))
    monkeypatch.setattr("app.api.v1.sourcing.get_whatsapp_client", lambda _s: fake)
    app.dependency_overrides[get_settings] = _live_settings
    _, _, _, _, req = await _sourcing_world(api, session_factory)
    draft = (
        await api.post(f"/api/v1/sourcing/requests/{req['id']}/whatsapp/drafts", json={})
    ).json()
    r = await api.post(
        f"/api/v1/whatsapp/messages/{draft['id']}/send",
        json={"expected_body_hash": draft["body_hash"], "confirm": True},
    )
    assert r.json()["status"] == "failed" and r.json()["error_code"] == "not_connected"
    assert "Pair the device" in r.json()["error_message"]


async def test_dashboard_and_settings_use_real_data_and_hide_secrets(
    api: httpx.AsyncClient, session_factory: SF
) -> None:
    await login(api, session_factory)
    empty = (await api.get("/api/v1/dashboard/summary")).json()
    assert empty["orders_total"] == 0 and len(empty["orders_per_day"]) == 14
    w, item_id, oi_id, _ = await world(session_factory, stock={"EVO": 5})
    await api.post(
        "/api/v1/allocations",
        json={
            "order_item_id": oi_id,
            "inventory_item_id": item_id,
            "vendor_id": str(w.v["EVO"].id),
            "qty": 1,
        },
    )
    s = (await api.get("/api/v1/dashboard/summary")).json()
    assert s["orders_total"] == 1 and s["allocation_state"]["partial"] == 1
    assert Decimal(str(s["total_payable"])) == Decimal("100.00")
    text = (await api.get("/api/v1/settings/overview")).text
    for secret in ("session_secret", "token_encryption_key", "password", "client_secret"):
        assert secret not in text.lower()
    assert (await api.get("/api/v1/whatsapp/status")).json()["dry_run"] is True


async def test_audit_trail_records_actor(api: httpx.AsyncClient, session_factory: SF) -> None:
    from app.models.operations import AuditLog

    await login(api, session_factory)
    w, item_id, oi_id, _ = await world(session_factory, stock={"EVO": 5})
    await api.post(
        "/api/v1/allocations",
        json={
            "order_item_id": oi_id,
            "inventory_item_id": item_id,
            "vendor_id": str(w.v["EVO"].id),
            "qty": 1,
        },
    )
    async with session_factory() as s:
        row = await s.scalar(select(AuditLog).where(AuditLog.action == "allocation.created"))
        assert row is not None and row.actor == "fin_admin"
        assert (await s.scalar(select(func.count()).select_from(LedgerEntry))) == 1
        assert (await s.scalar(select(func.count()).select_from(OrderItemAllocation))) == 1
        assert (await s.scalar(select(func.count()).select_from(WhatsAppMessage))) == 0


async def test_stock_reconciliation_flow_over_http(
    api: httpx.AsyncClient, session_factory: SF
) -> None:
    from app.models import InventoryStockLevel

    await login(api, session_factory)
    w, item_id, oi_id, _ = await world(session_factory, stock={"EVO": 5})
    evo = str(w.v["EVO"].id)
    r = await api.post(
        "/api/v1/allocations",
        json={"order_item_id": oi_id, "inventory_item_id": item_id, "vendor_id": evo, "qty": 2},
    )
    alloc_id = r.json()["id"]

    pools = (await api.get("/api/v1/stock/pools?view=reserved")).json()
    row = pools["items"][0]
    assert row["status"] == "reserved_not_in_sheet" and row["available_qty"] == 3
    assert "(sheet)" in row["formula"] and row["vendor"]["code"] == "EVO"

    # The owner deducts the 2 allocated units in the sheet; a sync updates the imported qty.
    async with session_factory() as s:
        level = await scalar_or_fail(
            s,
            select(InventoryStockLevel).where(
                InventoryStockLevel.inventory_item_id == uuid.UUID(item_id)
            ),
        )
        level.qty = 3
        await s.commit()

    att = (await api.get("/api/v1/stock/pools?view=attention")).json()
    assert att["summary"]["pools_needing_decision"] == 1
    row = att["items"][0]
    assert row["status"] == "sheet_lowered" and row["needs_decision"] and row["available_qty"] == 1
    assert any("lowered by 2" in line for line in row["explanation"])
    assert (await api.get("/api/v1/dashboard/summary")).json()["stock_pools_needing_decision"] == 1

    detail = (await api.get(f"/api/v1/stock/pools/{item_id}/{evo}")).json()
    assert [a["id"] for a in detail["unreflected_allocations"]] == [alloc_id]
    assert detail["events"][0]["event_type"] == "initial_baseline"

    body = {
        "inventory_item_id": item_id,
        "vendor_id": evo,
        "expected_imported_qty": 3,
        "accept_imported": True,
        "reflected_allocation_ids": [alloc_id],
        "note": "sheet already deducted it",
        "client_request_id": "recon-0001-abcd",
    }
    stale = await api.post("/api/v1/stock/reconcile", json={**body, "expected_imported_qty": 9})
    assert stale.status_code == 409
    ok = await api.post("/api/v1/stock/reconcile", json=body)
    assert (
        ok.status_code == 200
        and ok.json()["available_before"] == 1
        and ok.json()["available_after"] == 3
    )
    again = await api.post("/api/v1/stock/reconcile", json=body)
    assert (
        again.status_code == 200
        and again.json()["created"] is False
        and again.json()["id"] == ok.json()["id"]
    )
    assert (await api.get("/api/v1/stock/pools?view=attention")).json()["total"] == 0
    assert (await api.get("/api/v1/dashboard/summary")).json()["stock_pools_needing_decision"] == 0

    adj = await api.post(
        "/api/v1/stock/adjustments",
        json={
            "inventory_item_id": item_id,
            "vendor_id": evo,
            "qty": 2,
            "note": "found 2 in storage",
        },
    )
    assert adj.status_code == 201 and adj.json()["available_after"] == 5
    assert (
        await api.post(
            "/api/v1/stock/adjustments",
            json={"inventory_item_id": item_id, "vendor_id": evo, "qty": 1, "note": "x"},
        )
    ).status_code == 422
    events = (await api.get(f"/api/v1/stock/events?item_id={item_id}")).json()
    assert [e["event_type"] for e in events][:2] == ["manual_adjustment", "accept_sheet"]
    assert events[0]["actor"] == "fin_admin"
