"""Daily-workflow tests: order -> allocation -> hisaab -> WhatsApp dispatch (isolated DB, fake WhatsApp)."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.errors import ConflictError
from app.db.session import dispose_engine, get_session
from app.main import app
from app.models import (
    DarazOrder,
    DarazOrderItem,
    InventoryItem,
    LedgerEntry,
    LedgerEntryType,
    OrderItemAllocation,
    Vendor,
    WhatsAppMessage,
)
from app.models.operations import AuditLog
from app.services.daraz.sync import DarazOrderSyncService
from app.services.finance import ledger
from app.services.sheets.sync import InventorySyncService
from app.services.whatsapp.client import SendResult
from app.tests.helpers import get_or_fail, scalar_or_fail
from app.tests.test_daraz_sync import DynamicFakeDarazClient, _relative_orders
from app.tests.test_finance_api import _live_settings, login, world

SF = async_sessionmaker[AsyncSession]


@pytest.mark.parametrize(
    ("vendor", "product", "color", "price"),
    [
        ("EVO", "Hybrid Lamp", "White", "500"),
        ("MTF", "MTF Personal Notebook", "Green", "0"),
        ("SARLZ", "Gel Pen Set", "Red", "150"),
    ],
)
async def test_synced_order_through_vendor_balance(
    api: httpx.AsyncClient,
    session_factory: SF,
    sync_service: InventorySyncService,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    vendor: str,
    product: str,
    color: str,
    price: str,
) -> None:
    fake = FakeWhatsApp()
    use_fake(monkeypatch, fake)
    await login(api, session_factory)
    await sync_service.sync_all(triggered_by="test")
    orders, items = _relative_orders()
    raw = items["5001"][0]
    raw.update(name=product, variation=f"Color Family: {color}", quantity=1)
    if vendor == "SARLZ":
        raw["variation"] += "; Color Family: Blue"
    sync = DarazOrderSyncService(
        DynamicFakeDarazClient(orders[:1], items), session_factory, test_settings
    )
    for _ in range(2):
        run = await sync.sync_default_channel(triggered_by="test", force_full_backfill=True)
        assert run.status.value == "succeeded"
    async with session_factory() as session:
        oi = (await session.scalars(select(DarazOrderItem))).one()
        inventory = (
            await session.scalars(select(InventoryItem).where(InventoryItem.name == product))
        ).one()
        owner = (await session.scalars(select(Vendor).where(Vendor.code == vendor))).one()
    selection = {"order_item_id": str(oi.id), "inventory_item_id": str(inventory.id)}
    if vendor == "SARLZ":
        assert oi.color_extraction_status.value == "ambiguous"
        path = f"/api/v1/orders/{oi.order_id}/items/{oi.id}/verify-variation"
        assert (await api.post(path, json={"Color Family": "Yellow"})).status_code == 422
        assert (await api.post(path, json={"Color Family": color})).status_code == 200
        run = await sync.sync_default_channel(triggered_by="test", force_full_backfill=True)
        assert run.status.value == "succeeded"
        detail = (await api.get(f"/api/v1/orders/{oi.order_id}")).json()
        assert detail["items"][0]["color_family_raw"] == color
        assert detail["items"][0]["allocated_qty"] == 0
    response = await api.post("/api/v1/allocations/confirm-match", json=selection)
    assert response.status_code == 200 and response.json()["confirmed"]
    request = {
        **selection,
        "vendor_id": str(owner.id),
        "qty": 1,
        "client_request_id": uuid.uuid4().hex,
    }
    replies = await asyncio.gather(
        *(api.post("/api/v1/allocations", json=request) for _ in range(2))
    )
    assert all(r.status_code in (200, 201) for r in replies)
    assert len({r.json()["id"] for r in replies}) == 1
    overview = (await api.get(f"/api/v1/orders/{oi.order_id}/dispatch")).json()
    entries = await ledger_rows(session_factory)
    if vendor == "MTF":
        assert entries == [] and overview["vendors"] == [] and fake.sent == []
    else:
        assert len(entries) == 1 and entries[0].amount == Decimal(price)
        sent = await _send(api, str(oi.order_id), str(owner.id), overview)
        assert sent.json()["status"] == "sent" and len(fake.sent) == 1
        balances = (await api.get("/api/v1/vendors")).json()
        assert Decimal(next(v["balance"] for v in balances if v["code"] == vendor)) == Decimal(
            price
        )


class FakeWhatsApp:
    """Stands in for the WhatsApp service. Records every send; never touches a network."""

    def __init__(self, result: SendResult | None = None) -> None:
        self.result = result or SendResult(True, provider_message_id="wamid-1")
        self.sent: list[tuple[str, str, str]] = []
        self.known: dict[str, dict[str, Any]] = {}
        self.group_list: list[dict[str, Any]] = [
            {"jid": "120363111111@g.us", "name": "Vendors", "size": 5},
            {"jid": "120363222222@g.us", "name": "Test group", "size": 2},
        ]

    async def status(self) -> dict[str, Any]:
        return {"reachable": True, "state": "open", "connected": True}

    async def send(self, jid: str, text: str, client_message_id: str) -> SendResult:
        self.sent.append((jid, text, client_message_id))
        await asyncio.sleep(0.05)  # widen the window so concurrent double-clicks really overlap
        return self.result

    async def connect(self) -> dict[str, Any]:
        return {"ok": True}

    async def qr(self) -> str | None:
        return None

    async def groups(self) -> list[dict[str, Any]] | None:
        return self.group_list

    async def message_status(self, client_message_id: str) -> dict[str, Any] | None:
        return self.known.get(
            client_message_id, {"known": False, "status": None, "message_id": None}
        )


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


def use_fake(monkeypatch: pytest.MonkeyPatch, fake: FakeWhatsApp, *, live: bool = True) -> None:
    monkeypatch.setattr("app.api.v1.sourcing.get_whatsapp_client", lambda _s: fake)
    monkeypatch.setattr("app.api.v1.dashboard.get_whatsapp_client", lambda _s: fake)
    if live:
        app.dependency_overrides[get_settings] = _live_settings


async def allocate(
    api: httpx.AsyncClient, w: Any, item_id: str, oi_id: str, code: str, qty: int
) -> dict[str, Any]:
    r = await api.post(
        "/api/v1/allocations",
        json={
            "order_item_id": oi_id,
            "inventory_item_id": item_id,
            "vendor_id": str(w.v[code].id),
            "qty": qty,
            "client_request_id": uuid.uuid4().hex,
        },
    )
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


async def ledger_rows(sf: SF) -> list[LedgerEntry]:
    async with sf() as s:
        return list((await s.scalars(select(LedgerEntry).order_by(LedgerEntry.created_at))).all())


# ===================================================================== hisaab (A-G)
async def test_a_external_allocation_creates_exactly_one_linked_payable(
    api: httpx.AsyncClient, session_factory: SF
) -> None:
    await login(api, session_factory)
    w, item_id, oi_id, order_id = await world(
        session_factory, stock={"EVO": 5}, qty=3, rate="125.50"
    )
    a = await allocate(api, w, item_id, oi_id, "EVO", 3)
    rows = await ledger_rows(session_factory)
    assert len(rows) == 1
    entry = rows[0]
    assert entry.entry_type is LedgerEntryType.ALLOCATION_PAYABLE
    assert entry.amount == Decimal("376.50")  # 3 x 125.50
    assert str(entry.vendor_id) == str(w.v["EVO"].id)
    assert str(entry.order_id) == order_id and str(entry.allocation_id) == a["id"]


async def test_b_mtf_allocation_creates_no_external_payable(
    api: httpx.AsyncClient, session_factory: SF
) -> None:
    await login(api, session_factory)
    w, item_id, oi_id, order_id = await world(
        session_factory, stock={"EVO": 0, "MTF": 3}, rate=None
    )
    a = await allocate(api, w, item_id, oi_id, "MTF", 2)
    assert a["is_personal"] is True and Decimal(a["payable_amount"]) == 0
    assert await ledger_rows(session_factory) == []
    dispatch = (await api.get(f"/api/v1/orders/{order_id}/dispatch")).json()
    assert dispatch["vendors"] == [] and len(dispatch["own_stock"]) == 1  # nothing to send out
    vendors = {v["code"]: v for v in (await api.get("/api/v1/vendors")).json()}
    assert vendors["MTF"]["kind"] == "personal"


async def test_c_repeated_processing_cannot_duplicate_the_payable(
    api: httpx.AsyncClient, session_factory: SF
) -> None:
    await login(api, session_factory)
    w, item_id, oi_id, _ = await world(session_factory, stock={"EVO": 9}, qty=2)
    body = {
        "order_item_id": oi_id,
        "inventory_item_id": item_id,
        "vendor_id": str(w.v["EVO"].id),
        "qty": 2,
        "client_request_id": "same-click-0001",
    }
    first, second = (
        await api.post("/api/v1/allocations", json=body),
        await api.post("/api/v1/allocations", json=body),
    )
    assert first.json()["id"] == second.json()["id"] and second.json()["created"] is False
    # A fresh request id cannot allocate the already-fully-allocated item again either.
    third = await api.post(
        "/api/v1/allocations", json={**body, "client_request_id": "other-click-02"}
    )
    assert third.status_code in (409, 422)
    rows = await ledger_rows(session_factory)
    assert len(rows) == 1
    # Posting the same payable again (same idempotency key) returns the original, never a second row.
    async with session_factory() as s:
        again, created = await ledger.post_entry(
            s,
            vendor_id=rows[0].vendor_id,
            entry_type=LedgerEntryType.ALLOCATION_PAYABLE,
            amount=rows[0].amount,
            description=rows[0].description,
            actor="t",
            allocation_id=rows[0].allocation_id,
            idempotency_key=f"alloc-payable:{rows[0].allocation_id}",
        )
        assert created is False and again.id == rows[0].id
        with pytest.raises(ConflictError):
            await ledger.post_entry(
                s,
                vendor_id=rows[0].vendor_id,
                entry_type=LedgerEntryType.MANUAL_ADDITION,
                amount=Decimal("1"),
                description="different transaction",
                actor="t",
                idempotency_key=rows[0].idempotency_key,
            )
    # ...and the database itself refuses a duplicate key.
    async with session_factory() as s:
        s.add(
            LedgerEntry(
                vendor_id=rows[0].vendor_id,
                entry_type=LedgerEntryType.ALLOCATION_PAYABLE,
                amount=Decimal("1"),
                effective_date=rows[0].effective_date,
                description="x",
                created_by="t",
                idempotency_key=rows[0].idempotency_key,
            )
        )
        with pytest.raises(IntegrityError):
            await s.flush()


async def test_d_vendor_price_snapshot_survives_sheet_price_change(
    api: httpx.AsyncClient, session_factory: SF
) -> None:
    await login(api, session_factory)
    w, item_id, oi_id, _ = await world(session_factory, stock={"EVO": 9}, qty=2, rate="100.00")
    a = await allocate(api, w, item_id, oi_id, "EVO", 1)
    async with session_factory() as s:
        item = await get_or_fail(s, InventoryItem, uuid.UUID(item_id))
        item.purchase_rate = Decimal("180.00")  # the sheet price changes
        await s.commit()
    evo = str(w.v["EVO"].id)
    statement = (await api.get(f"/api/v1/vendors/{evo}/statement")).json()
    assert Decimal(statement["entries"][0]["amount"]) == Decimal("100.00")  # history unchanged
    second = await allocate(api, w, item_id, oi_id, "EVO", 1)
    assert Decimal(second["unit_vendor_price"]) == Decimal("180.00")  # new work uses the new price
    assert Decimal(a["unit_vendor_price"]) == Decimal("100.00")
    async with session_factory() as s:
        old = await get_or_fail(s, OrderItemAllocation, uuid.UUID(a["id"]))
        assert old.unit_vendor_price == Decimal("100.00")


async def _entry(
    api: httpx.AsyncClient, vendor: str, kind: str, amount: str, **extra: Any
) -> httpx.Response:
    return await api.post(
        "/api/v1/ledger/entries",
        json={
            "vendor_id": vendor,
            "entry_type": kind,
            "amount": amount,
            "description": f"{kind} test",
            **extra,
        },
    )


async def test_e_manual_debit_and_credit_adjustments_update_running_balance(
    api: httpx.AsyncClient, session_factory: SF
) -> None:
    await login(api, session_factory)
    async with session_factory() as s:
        evo = str((await scalar_or_fail(s, select(Vendor).where(Vendor.code == "EVO"))).id)
    assert (
        await _entry(api, evo, "manual_addition", "1000")
    ).status_code == 201  # debit: we owe more
    assert (
        await _entry(api, evo, "manual_deduction", "250.25")
    ).status_code == 201  # credit: we owe less
    st = (await api.get(f"/api/v1/vendors/{evo}/statement")).json()
    assert [Decimal(e["running_balance"]) for e in st["entries"]] == [
        Decimal("1000.00"),
        Decimal("749.75"),
    ]
    assert Decimal(st["vendor"]["balance"]) == Decimal("749.75")


async def test_f_vendor_payment_updates_balance(
    api: httpx.AsyncClient, session_factory: SF
) -> None:
    await login(api, session_factory)
    w, item_id, oi_id, _ = await world(session_factory, stock={"EVO": 5}, qty=2, rate="100.00")
    await allocate(api, w, item_id, oi_id, "EVO", 2)
    evo = str(w.v["EVO"].id)
    pay = await _entry(api, evo, "payment", "150", reference="TX-77")
    assert pay.status_code == 201 and Decimal(pay.json()["amount"]) == Decimal("-150.00")
    vendors = {v["code"]: v for v in (await api.get("/api/v1/vendors")).json()}
    assert Decimal(vendors["EVO"]["balance"]) == Decimal("50.00")  # 200 owed - 150 paid
    assert Decimal(vendors["EVO"]["paid_total"]) == Decimal("150.00")


async def test_g_reversals_preserve_history_and_audit(
    api: httpx.AsyncClient, session_factory: SF
) -> None:
    await login(api, session_factory)
    w, item_id, oi_id, _ = await world(session_factory, stock={"EVO": 5}, qty=2, rate="100.00")
    a = await allocate(api, w, item_id, oi_id, "EVO", 2)
    original = (await ledger_rows(session_factory))[0]
    r = await api.post(
        f"/api/v1/allocations/{a['id']}/reverse",
        json={"reversal_type": "return", "reason": "customer returned"},
    )
    assert r.status_code == 200
    rows = await ledger_rows(session_factory)
    assert len(rows) == 2  # nothing deleted, nothing overwritten
    assert rows[0].id == original.id and rows[0].amount == Decimal("200.00")
    assert rows[1].reverses_entry_id == original.id and rows[1].amount == Decimal("-200.00")
    async with session_factory() as s:
        actions = {x.action for x in (await s.scalars(select(AuditLog))).all()}
        assert {"allocation.created", "allocation.reversed"} <= actions
        assert any(x.startswith("ledger.") for x in actions)
        with pytest.raises(DBAPIError, match="append-only"):
            await s.execute(text("UPDATE ledger_entries SET amount = 1"))


# ============================================================ WhatsApp dispatch (I-K)
async def _dispatch_ready(
    api: httpx.AsyncClient, session_factory: SF, *, qty: int = 2
) -> tuple[Any, str, str, str, dict[str, Any]]:
    await login(api, session_factory)
    w, item_id, oi_id, order_id = await world(session_factory, stock={"EVO": 5, "MTF": 3}, qty=qty)
    async with session_factory() as s:  # customer details must never reach the group
        order = await get_or_fail(s, DarazOrder, uuid.UUID(order_id))
        order.shipping_city = "Karachi"
        order.shipping_region = "Sindh"
        await s.commit()
    await allocate(api, w, item_id, oi_id, "EVO", qty)
    ov = (await api.get(f"/api/v1/orders/{order_id}/dispatch")).json()
    return w, item_id, oi_id, order_id, ov


async def _send(
    api: httpx.AsyncClient, order_id: str, vendor: str, ov: dict[str, Any], **kw: Any
) -> httpx.Response:
    group = next(g for g in ov["vendors"] if g["vendor"]["id"] == vendor)
    draft = (
        await api.post(
            f"/api/v1/orders/{order_id}/dispatch/{vendor}/drafts",
            json={"expected_body_hash": group["preview"]["body_hash"]},
        )
    ).json()
    return await api.post(
        f"/api/v1/whatsapp/messages/{draft['id']}/send",
        json={"expected_body_hash": draft["body_hash"], "confirm": kw.get("confirm", True)},
    )


async def test_dispatch_message_content_and_privacy(
    api: httpx.AsyncClient, session_factory: SF, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeWhatsApp()
    use_fake(monkeypatch, fake)
    w, _, _, order_id, ov = await _dispatch_ready(api, session_factory, qty=2)
    group = ov["vendors"][0]
    body = group["preview"]["body"]
    assert "Order for EVO" in body and "Matte Cover" in body and "Color Family: Pink" in body
    assert "Qty: 2" in body and ov["platform_order_id"] in body
    for private in ("Karachi", "Sindh", "phone", "address", "Rs", "100.00"):
        assert private not in body  # no customer details and no prices
    assert fake.sent == []  # previewing sends nothing


async def test_i_failed_send_never_appears_successful(
    api: httpx.AsyncClient, session_factory: SF, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeWhatsApp(SendResult(False, error_code="not_connected", definitive_failure=True))
    use_fake(monkeypatch, fake)
    w, _, _, order_id, ov = await _dispatch_ready(api, session_factory)
    r = await _send(api, order_id, str(w.v["EVO"].id), ov)
    assert r.json()["status"] == "failed" and "Pair the device" in r.json()["error_message"]
    order = (await api.get(f"/api/v1/orders/{order_id}")).json()
    assert order["fulfilment"] == "attention" and "failed" in order["fulfilment_reason"]
    dashboard = (await api.get("/api/v1/dashboard/summary")).json()
    assert dashboard["fulfilment"]["sent"] == 0 and dashboard["fulfilment"]["attention"] == 1
    assert [m["status"] for m in dashboard["failed_messages"]] == ["failed"]


async def test_dry_run_is_not_reported_as_sent(
    api: httpx.AsyncClient, session_factory: SF, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeWhatsApp()
    use_fake(monkeypatch, fake, live=False)  # default settings: dry-run ON
    w, _, _, order_id, ov = await _dispatch_ready(api, session_factory)
    r = await _send(api, order_id, str(w.v["EVO"].id), ov)
    assert r.json()["status"] == "dry_run" and fake.sent == []
    assert (await api.get(f"/api/v1/orders/{order_id}")).json()["fulfilment"] == "to_send"


async def test_j_repeated_and_concurrent_sends_never_duplicate(
    api: httpx.AsyncClient, session_factory: SF, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeWhatsApp()
    use_fake(monkeypatch, fake)
    w, _, _, order_id, ov = await _dispatch_ready(api, session_factory)
    vendor = str(w.v["EVO"].id)
    draft = (await api.post(f"/api/v1/orders/{order_id}/dispatch/{vendor}/drafts", json={})).json()
    payload = {"expected_body_hash": draft["body_hash"], "confirm": True}
    # Two simultaneous clicks on Send.
    results = await asyncio.gather(
        api.post(f"/api/v1/whatsapp/messages/{draft['id']}/send", json=payload),
        api.post(f"/api/v1/whatsapp/messages/{draft['id']}/send", json=payload),
    )
    assert sorted(r.status_code for r in results) == [200, 409]
    assert len(fake.sent) == 1
    # A later click, and re-drafting the same order, are both refused.
    assert (
        await api.post(f"/api/v1/whatsapp/messages/{draft['id']}/send", json=payload)
    ).status_code == 409
    again = await api.post(f"/api/v1/orders/{order_id}/dispatch/{vendor}/drafts", json={})
    assert again.status_code == 409 and "already been sent" in again.text
    assert len(fake.sent) == 1
    async with session_factory() as s:
        assert (await s.scalar(select(func.count()).select_from(WhatsAppMessage))) == 1
    assert (await api.get(f"/api/v1/orders/{order_id}")).json()["fulfilment"] == "sent"


async def test_k_nothing_is_sent_without_explicit_approval(
    api: httpx.AsyncClient, session_factory: SF, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeWhatsApp()
    use_fake(monkeypatch, fake)
    w, item_id, oi_id, order_id, ov = await _dispatch_ready(api, session_factory)
    vendor = str(w.v["EVO"].id)
    # Everything the admin does short of pressing Send must leave the group untouched.
    await api.get(f"/api/v1/orders/{order_id}/dispatch")
    draft = (await api.post(f"/api/v1/orders/{order_id}/dispatch/{vendor}/drafts", json={})).json()
    await api.get("/api/v1/dashboard/summary")
    await api.get("/api/v1/whatsapp/status")
    assert fake.sent == []
    # Approval is explicit and bound to the exact text.
    no = await api.post(
        f"/api/v1/whatsapp/messages/{draft['id']}/send",
        json={"expected_body_hash": draft["body_hash"], "confirm": False},
    )
    wrong = await api.post(
        f"/api/v1/whatsapp/messages/{draft['id']}/send",
        json={"expected_body_hash": "0" * 64, "confirm": True},
    )
    assert no.status_code in (400, 422) and wrong.status_code == 409 and fake.sent == []
    ok = await api.post(
        f"/api/v1/whatsapp/messages/{draft['id']}/approve",
        json={"expected_body_hash": draft["body_hash"], "confirm": True},
    )
    assert ok.status_code == 200 and ok.json()["status"] == "approved" and fake.sent == []
    ok = await api.post(
        f"/api/v1/whatsapp/messages/{draft['id']}/send",
        json={"expected_body_hash": draft["body_hash"], "confirm": True},
    )
    assert ok.status_code == 200 and len(fake.sent) == 1


async def test_changing_the_order_after_preview_blocks_the_send(
    api: httpx.AsyncClient, session_factory: SF, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeWhatsApp()
    use_fake(monkeypatch, fake)
    w, _, oi_id, order_id, ov = await _dispatch_ready(api, session_factory)
    vendor = str(w.v["EVO"].id)
    draft = (await api.post(f"/api/v1/orders/{order_id}/dispatch/{vendor}/drafts", json={})).json()
    alloc_id = ov["vendors"][0]["allocations"][0]["allocation_id"]
    await api.post(
        f"/api/v1/allocations/{alloc_id}/reverse",
        json={"reversal_type": "admin_correction", "reason": "wrong vendor"},
    )
    r = await api.post(
        f"/api/v1/whatsapp/messages/{draft['id']}/send",
        json={"expected_body_hash": draft["body_hash"], "confirm": True},
    )
    assert r.status_code == 409 and "reversed" in r.text and fake.sent == []


async def test_uncertain_send_needs_a_delivery_check_before_any_retry(
    api: httpx.AsyncClient, session_factory: SF, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeWhatsApp(SendResult(False, error_code="unknown_outcome", definitive_failure=False))
    use_fake(monkeypatch, fake)
    w, _, _, order_id, ov = await _dispatch_ready(api, session_factory)
    vendor = str(w.v["EVO"].id)
    r = await _send(api, order_id, vendor, ov)
    mid = (await api.get("/api/v1/whatsapp/messages")).json()[0]["id"]
    assert r.json()["status"] == "unknown"
    assert (await api.get(f"/api/v1/orders/{order_id}")).json()["fulfilment"] == "attention"
    # No new draft while the old one is uncertain (that is how double-sends would happen).
    blocked = await api.post(f"/api/v1/orders/{order_id}/dispatch/{vendor}/drafts", json={})
    assert blocked.status_code == 409 and "uncertain" in blocked.text
    # The service has no record: stays uncertain, tells the admin to look at WhatsApp.
    unknown = (await api.post(f"/api/v1/whatsapp/messages/{mid}/check-delivery")).json()
    assert unknown["status"] == "unknown" and "check" in unknown["check_result"]
    fake.known[mid] = {"known": True, "status": "uncertain", "message_id": None}
    pending = (await api.post(f"/api/v1/whatsapp/messages/{mid}/check-delivery")).json()
    assert pending["status"] == "unknown"
    # The service recorded the send: it becomes sent, with no resend.
    fake.known[mid] = {"known": True, "status": "delivered", "message_id": "wamid-9"}
    confirmed = (await api.post(f"/api/v1/whatsapp/messages/{mid}/check-delivery")).json()
    assert confirmed["status"] == "sent" and confirmed["provider_status"] == "delivered"
    assert len(fake.sent) == 1
    assert (await api.get(f"/api/v1/orders/{order_id}")).json()["fulfilment"] == "sent"


async def test_changed_product_blocks_prepared_dispatch(
    api: httpx.AsyncClient, session_factory: SF, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeWhatsApp()
    use_fake(monkeypatch, fake)
    w, _, item_id, order_id, _ = await _dispatch_ready(api, session_factory)
    draft = (
        await api.post(f"/api/v1/orders/{order_id}/dispatch/{w.v['EVO'].id}/drafts", json={})
    ).json()
    async with session_factory() as session:
        item = await get_or_fail(session, DarazOrderItem, uuid.UUID(item_id))
        item.seller_sku = "updated-sku"
        await session.commit()
    response = await api.post(
        f"/api/v1/whatsapp/messages/{draft['id']}/send",
        json={"confirm": True, "expected_body_hash": draft["body_hash"]},
    )
    assert response.status_code == 409 and fake.sent == []
    overview = (await api.get(f"/api/v1/orders/{order_id}/dispatch")).json()
    assert overview["vendors"][0]["product_changed"] and overview["vendors"][0]["preview"] is None


async def test_group_is_configurable_and_used_for_sending(
    api: httpx.AsyncClient, session_factory: SF, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeWhatsApp()
    use_fake(monkeypatch, fake)
    w, _, _, order_id, ov = await _dispatch_ready(api, session_factory)
    groups = (await api.get("/api/v1/whatsapp/groups")).json()
    assert groups["available"] and {g["name"] for g in groups["groups"]} == {
        "Vendors",
        "Test group",
    }
    bad = await api.post("/api/v1/whatsapp/group", json={"jid": "120363999999@g.us"})
    assert bad.status_code == 422  # the paired account is not in that group
    assert (await api.post("/api/v1/whatsapp/group", json={"jid": "123@c.us"})).status_code == 422
    ok = await api.post("/api/v1/whatsapp/group", json={"jid": "120363222222@g.us"})
    assert ok.json()["name"] == "Test group"
    assert (await _send(api, order_id, str(w.v["EVO"].id), ov)).json()["status"] == "sent"
    assert fake.sent[0][0] == "120363222222@g.us"  # the admin's choice, not the env default


async def test_fulfilment_status_progression(
    api: httpx.AsyncClient, session_factory: SF, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeWhatsApp()
    use_fake(monkeypatch, fake)
    await login(api, session_factory)
    w, item_id, oi_id, order_id = await world(session_factory, stock={"EVO": 5, "MTF": 3}, qty=2)

    async def status() -> str:
        return str((await api.get(f"/api/v1/orders/{order_id}")).json()["fulfilment"])

    assert await status() == "to_allocate"
    await allocate(api, w, item_id, oi_id, "EVO", 1)
    assert await status() == "to_allocate"  # partly done is still to-do
    await allocate(api, w, item_id, oi_id, "MTF", 1)
    assert await status() == "to_send"
    ov = (await api.get(f"/api/v1/orders/{order_id}/dispatch")).json()
    assert "Qty: 1" in ov["vendors"][0]["preview"]["body"] and len(ov["own_stock"]) == 1
    await _send(api, order_id, str(w.v["EVO"].id), ov)
    assert await status() == "sent"
    listing = (await api.get("/api/v1/orders?fulfilment=sent")).json()
    assert listing["total"] == 1 and listing["items"][0]["fulfilment_label"] == "Sent to vendor"
    assert (await api.get("/api/v1/orders?fulfilment=to_allocate")).json()["total"] == 0


async def test_orders_with_only_own_stock_need_no_message(
    api: httpx.AsyncClient, session_factory: SF
) -> None:
    await login(api, session_factory)
    w, item_id, oi_id, order_id = await world(
        session_factory, stock={"EVO": 0, "MTF": 4}, qty=2, rate=None
    )
    await allocate(api, w, item_id, oi_id, "MTF", 2)
    assert (await api.get(f"/api/v1/orders/{order_id}")).json()["fulfilment"] == "own_stock"
