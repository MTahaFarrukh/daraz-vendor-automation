import hashlib
import json
import logging
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.core.crypto import decrypt_token
from app.core.logging import JsonFormatter
from app.models.daraz import (
    DarazChannel,
    DarazOrder,
    DarazOrderItem,
    DarazSyncRun,
    OrderStatusHistory,
)
from app.models.enums import (
    ColorExtractionStatus,
    DarazChannelStatus,
    NormalizedOrderStatus,
    OrderIngestSource,
    SyncRunStatus,
)
from app.services.daraz.client import FixtureDarazClient
from app.services.daraz.sync import (
    DarazOrderSyncService,
    _log_unexpected_sync_failure,
    _RunCounters,
)
from app.services.matching import service as matching_service
from app.workers.main import build_scheduler


def test_unexpected_sync_diagnostics_redact_sensitive_exception_details(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.ERROR, logger="app.services.daraz.sync")
    run_id = uuid4()
    raw_message = (
        "Bearer bearer-secret access_token=access-secret buyer_name=Private Person "
        "email=private@example.com order_id=order-secret-123 phone=+15551234567"
    )
    try:
        raise RuntimeError(raw_message)
    except RuntimeError as error:
        _log_unexpected_sync_failure(error, stage="upsert", sync_run_id=run_id)

    record = caplog.records[-1]
    diagnostic = json.loads(JsonFormatter().format(record))
    assert diagnostic["message"] == "Unexpected Daraz order sync failure"
    assert diagnostic["event"] == "daraz_order_sync_unexpected_failure"
    assert diagnostic["error_type"] == "RuntimeError"
    assert diagnostic["source_file"] == "tests/test_daraz_sync.py"
    assert diagnostic["source_line"] > 0
    assert diagnostic["sync_stage"] == "upsert"
    assert diagnostic["sync_run_ref"] == hashlib.sha256(run_id.bytes).hexdigest()[:16]
    for sensitive_value in (
        raw_message,
        "bearer-secret",
        "access-secret",
        "Private Person",
        "private@example.com",
        "order-secret-123",
        "+15551234567",
        str(run_id),
    ):
        assert sensitive_value not in json.dumps(diagnostic)


class DynamicFakeDarazClient:
    def __init__(
        self, orders: list[dict[str, Any]], items_by_order: dict[str, list[dict[str, Any]]]
    ) -> None:
        self.orders = orders
        self.items_by_order = items_by_order
        self.fail_on_offset: int | None = None
        self.expire_once_token: str | None = None
        self.refresh_calls = 0
        self.get_orders_calls: list[dict[str, Any]] = []

    async def get_orders(
        self,
        *,
        access_token: str,
        created_after: str | None = None,
        created_before: str | None = None,
        update_after: str | None = None,
        update_before: str | None = None,
        status: str = "all",
        limit: int = 100,
        offset: int = 0,
        sort_by: str = "created_at",
        sort_direction: str = "ASC",
    ) -> dict[str, Any]:
        from app.core.errors import DarazApiError, DarazTokenError

        if self.expire_once_token and access_token == self.expire_once_token:
            self.expire_once_token = None
            raise DarazTokenError("Access token expired")
        if self.fail_on_offset is not None and offset >= self.fail_on_offset:
            raise DarazApiError("Simulated page failure", http_status=503, retryable=True)

        self.get_orders_calls.append(
            {
                "created_after": created_after,
                "update_after": update_after,
                "status": status,
                "offset": offset,
                "limit": limit,
            }
        )
        filtered = []
        for order in self.orders:
            c_dt = datetime.fromisoformat(order["created_at"])
            u_dt = datetime.fromisoformat(order.get("updated_at") or order["created_at"])
            if created_after and c_dt < datetime.fromisoformat(created_after):
                continue
            if created_before and c_dt > datetime.fromisoformat(created_before):
                continue
            if update_after and u_dt < datetime.fromisoformat(update_after):
                continue
            if update_before and u_dt > datetime.fromisoformat(update_before):
                continue
            if status != "all" and status not in (order.get("statuses") or []):
                continue
            filtered.append(order)
        sort_key = "updated_at" if sort_by == "updated_at" else "created_at"
        filtered.sort(
            key=lambda o: o.get(sort_key, o["created_at"]), reverse=sort_direction == "DESC"
        )
        page = filtered[offset : offset + limit]
        return {
            "code": "0",
            "data": {"countTotal": len(filtered), "count": len(page), "orders": page},
        }

    async def get_order(self, *, access_token: str, order_id: str) -> dict[str, Any]:
        for order in self.orders:
            if str(order["order_id"]) == str(order_id):
                return {"code": "0", "data": deepcopy(order)}
        raise KeyError(order_id)

    async def get_order_items(self, *, access_token: str, order_id: str) -> dict[str, Any]:
        return {"code": "0", "data": deepcopy(self.items_by_order.get(str(order_id), []))}

    async def get_multiple_order_items(
        self, *, access_token: str, order_ids: list[str]
    ) -> dict[str, Any]:
        # Intentionally omit the last order id to verify per-order fallback!
        subset = order_ids[:-1] if len(order_ids) > 1 else order_ids
        return {
            "code": "0",
            "data": [
                {"order_id": oid, "order_items": deepcopy(self.items_by_order.get(oid, []))}
                for oid in subset
                if oid in self.items_by_order
            ],
        }

    async def get_seller(self, *, access_token: str) -> dict[str, Any]:
        return {"code": "0", "data": {"seller_id": "1", "name": "Fake Store"}}

    async def create_token_from_code(self, *, code: str) -> dict[str, Any]:
        return {
            "code": "0",
            "access_token": f"access-{code[:8]}",
            "refresh_token": f"refresh-{code[:8]}",
            "expires_in": 86400,
            "refresh_expires_in": 864000,
        }

    async def refresh_token(self, *, refresh_token: str) -> dict[str, Any]:
        self.refresh_calls += 1
        return {
            "code": "0",
            "access_token": "fresh-access-token",
            "refresh_token": "fresh-refresh-token",
            "expires_in": 86400,
            "refresh_expires_in": 864000,
        }


def _relative_orders() -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    now = datetime.now(UTC).replace(microsecond=0)
    orders: list[dict[str, Any]] = [
        {
            "order_id": "5001",
            "order_number": "5001",
            "statuses": ["ready_to_ship"],
            "created_at": (now - timedelta(days=10)).isoformat(),
            "updated_at": (now - timedelta(days=10)).isoformat(),
            "price": "1200.00",
            "currency": "PKR",
            "address_shipping": {"city": "Lahore", "region": "Punjab", "phone": "03001111111"},
        },
        {
            "order_id": "5002",
            "order_number": "5002",
            "statuses": ["ready_to_ship"],
            "created_at": (now - timedelta(hours=4)).isoformat(),
            "updated_at": (now - timedelta(hours=3)).isoformat(),
            "price": "500.00",
            "currency": "PKR",
            "address_shipping": {"city": "Karachi", "region": "Sindh"},
        },
        {
            "order_id": "5003",
            "order_number": "5003",
            "statuses": ["delivered"],
            "created_at": (now - timedelta(hours=2)).isoformat(),
            "updated_at": (now - timedelta(hours=1)).isoformat(),
            "price": "900.00",
            "currency": "PKR",
        },
    ]
    items: dict[str, list[dict[str, Any]]] = {
        "5001": [
            {
                "order_item_id": "5001-1",
                "name": "Squishy Toy",
                "variation": "Color Family: Pink; Size: M",
                "sku": "SQ-P",
                "quantity": 1,
                "item_price": "1200.00",
                "status": "ready_to_ship",
            }
        ],
        "5002": [
            {
                "order_item_id": "5002-1",
                "name": "Pink Pen",
                "variation": "Size: 0.5mm",
                "quantity": 2,
                "item_price": "250.00",
                "status": "ready_to_ship",
            }
        ],
        "5003": [
            {
                "order_item_id": "5003-1",
                "name": "Mat",
                "variation": "Color Family: Blue",
                "quantity": 1,
                "item_price": "900.00",
                "status": "delivered",
            }
        ],
    }
    return orders, items


async def test_fixture_backfill_is_idempotent_and_preserves_colors(
    daraz_sync_service: DarazOrderSyncService,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    first = await daraz_sync_service.sync_default_channel(triggered_by="test", lookback_days=3650)
    assert first.status is SyncRunStatus.SUCCEEDED
    assert first.query_mode == "created_after"
    assert first.orders_created == 3
    assert first.items_upserted == 4
    assert first.missing_color_items == 1
    assert first.ambiguous_color_items == 1

    second = await daraz_sync_service.sync_default_channel(triggered_by="test")
    assert second.status is SyncRunStatus.SUCCEEDED
    assert second.query_mode == "update_after"

    async with session_factory() as session:
        order_count = await session.scalar(select(func.count(DarazOrder.id)))
        item_count = await session.scalar(select(func.count(DarazOrderItem.id)))
        history_count = await session.scalar(select(func.count(OrderStatusHistory.id)))
        assert order_count == 3
        assert item_count == 4
        assert history_count == 3

        item = await session.scalar(
            select(DarazOrderItem).where(DarazOrderItem.platform_order_item_id == "300001001")
        )
        assert item is not None
        assert item.color_extraction_status is ColorExtractionStatus.PRESENT
        assert item.color_family_raw == "Pink"
        assert item.color_family_normalized == "pink"


async def test_pagination_status_history_and_quarantined_missing_item_id(
    monkeypatch: pytest.MonkeyPatch,
    session_factory: async_sessionmaker[AsyncSession],
    test_settings: Settings,
) -> None:
    monkeypatch.setattr("app.services.daraz.sync.PAGE_SIZE", 2)
    orders, items = _relative_orders()
    items["5002"].append({"name": "Broken Item Without ID", "quantity": 1})
    fake_client = DynamicFakeDarazClient(orders, items)
    service = DarazOrderSyncService(fake_client, session_factory, test_settings)

    run1 = await service.sync_default_channel(triggered_by="test")
    assert run1.status is SyncRunStatus.SUCCEEDED
    assert run1.orders_created == 2
    assert run1.items_upserted == 2
    assert run1.quarantined_items == 1
    assert {call["status"] for call in fake_client.get_orders_calls} == {"ready_to_ship"}

    # A later disallowed status must not overwrite previously stored order history.
    orders[1]["statuses"] = ["canceled"]
    orders[1]["updated_at"] = datetime.now(UTC).replace(microsecond=0).isoformat()
    run2 = await service.sync_default_channel(triggered_by="test")
    assert run2.status is SyncRunStatus.SUCCEEDED

    async with session_factory() as session:
        order = await session.scalar(
            select(DarazOrder)
            .where(DarazOrder.platform_order_id == "5002")
            .options(selectinload(DarazOrder.status_history))
        )
        assert order is not None
        assert order.platform_status == "ready_to_ship"
        assert order.platform_statuses == ["ready_to_ship"]
        assert order.normalized_status is NormalizedOrderStatus.PROCESSING
        assert len(order.status_history) == 1


async def test_partial_failure_does_not_advance_watermark(
    monkeypatch: pytest.MonkeyPatch,
    session_factory: async_sessionmaker[AsyncSession],
    test_settings: Settings,
) -> None:
    monkeypatch.setattr("app.services.daraz.sync.PAGE_SIZE", 2)
    orders, items = _relative_orders()
    orders[2]["statuses"] = ["ready_to_ship"]
    fake_client = DynamicFakeDarazClient(orders, items)
    fake_client.fail_on_offset = 2
    service = DarazOrderSyncService(fake_client, session_factory, test_settings)

    failed_run = await service.sync_default_channel(triggered_by="test")
    assert failed_run.status is SyncRunStatus.FAILED
    assert failed_run.orders_created == 2

    async with session_factory() as session:
        channel = await session.scalar(select(DarazChannel))
        assert channel is not None
        assert channel.poll_watermark_at is None
        saved_orders = await session.scalar(select(func.count(DarazOrder.id)))
        assert saved_orders == 2

    fake_client.fail_on_offset = None
    recovered_run = await service.sync_default_channel(triggered_by="test")
    assert recovered_run.status is SyncRunStatus.SUCCEEDED
    async with session_factory() as session:
        channel = await session.scalar(select(DarazChannel))
        assert channel is not None
        assert channel.poll_watermark_at is not None
        saved_orders = await session.scalar(select(func.count(DarazOrder.id)))
        assert saved_orders == 3


async def test_token_expiry_refreshes_under_lock_and_persists_encrypted(
    session_factory: async_sessionmaker[AsyncSession],
    test_settings: Settings,
) -> None:
    orders, items = _relative_orders()
    fake_client = DynamicFakeDarazClient(orders, items)
    fake_client.expire_once_token = "old-access-token"
    seeded_settings = test_settings.model_copy(
        update={
            "daraz_access_token": SecretStr("old-access-token"),
            "daraz_refresh_token": SecretStr("old-refresh-token"),
        }
    )
    service = DarazOrderSyncService(fake_client, session_factory, seeded_settings)
    run = await service.sync_default_channel(triggered_by="test")
    assert run.status is SyncRunStatus.SUCCEEDED
    assert fake_client.refresh_calls == 1

    async with session_factory() as session:
        channel = await session.scalar(select(DarazChannel))
        assert channel is not None
        assert channel.status is DarazChannelStatus.ACTIVE
        assert channel.access_token_enc is not None
        assert decrypt_token(channel.access_token_enc, seeded_settings) == "fresh-access-token"
        assert channel.refresh_token_enc is not None
        assert decrypt_token(channel.refresh_token_enc, seeded_settings) == "fresh-refresh-token"


async def test_open_order_reconcile_catches_older_stale_rts_orders(
    session_factory: async_sessionmaker[AsyncSession],
    test_settings: Settings,
) -> None:
    now = datetime.now(UTC).replace(microsecond=0)
    orders, items = _relative_orders()
    # Suppose incremental watermark is already at now - 1 day; order 5001 (10 days old, RTS)
    # was never returned by update_after, while local order 5002 is still Ready to Ship locally
    # and changed remotely to delivered without an update_after poll.
    fake_client = DynamicFakeDarazClient(orders, items)
    service = DarazOrderSyncService(fake_client, session_factory, test_settings)

    async with session_factory() as session:
        from app.services.daraz.tokens import ensure_daraz_channel

        channel = await ensure_daraz_channel(session, test_settings)
        channel.poll_watermark_at = now - timedelta(days=1)
        await session.commit()

    # Incremental poll misses 10-day-old RTS order 5001
    poll_run = await service.sync_default_channel(triggered_by="worker")
    assert poll_run.status is SyncRunStatus.SUCCEEDED
    async with session_factory() as session:
        missing_old = await session.scalar(
            select(DarazOrder).where(DarazOrder.platform_order_id == "5001")
        )
        assert missing_old is None

    # Now mutate 5002 remotely to delivered while its local state is Ready to Ship
    orders[1]["statuses"] = ["delivered"]
    reconcile_run = await service.reconcile_open_orders(triggered_by="worker", lookback_days=30)
    assert reconcile_run.status is SyncRunStatus.SUCCEEDED
    assert reconcile_run.ingest_source is OrderIngestSource.RECONCILE

    async with session_factory() as session:
        found_old = await session.scalar(
            select(DarazOrder).where(DarazOrder.platform_order_id == "5001")
        )
        refreshed_5002 = await session.scalar(
            select(DarazOrder).where(DarazOrder.platform_order_id == "5002")
        )
        loaded_channel = await session.scalar(select(DarazChannel))
        runs = (await session.scalars(select(DarazSyncRun))).all()
        assert found_old is not None
        assert found_old.normalized_status is NormalizedOrderStatus.PROCESSING
        assert refreshed_5002 is not None
        assert refreshed_5002.normalized_status is NormalizedOrderStatus.PROCESSING
        assert loaded_channel is not None
        assert loaded_channel.last_reconciled_at is not None
        assert len(runs) == 2


async def test_apscheduler_registers_required_jobs(test_settings: Settings) -> None:
    scheduler = build_scheduler(test_settings)
    scheduler.start()
    try:
        jobs = {job.id: job for job in scheduler.get_jobs()}
        assert {
            "inventory_sync",
            "daraz_order_poll",
            "daraz_open_order_reconcile",
            "daraz_token_refresh",
        } <= set(jobs)
        for job in jobs.values():
            assert job.coalesce is True
            assert job.misfire_grace_time == 60
            assert job.max_instances == 1
    finally:
        scheduler.shutdown(wait=False)


async def test_inventory_snapshot_is_loaded_once_per_page_and_shared(
    monkeypatch: pytest.MonkeyPatch,
    session_factory: async_sessionmaker[AsyncSession],
    test_settings: Settings,
) -> None:
    orders, items = _relative_orders()
    orders[0]["statuses"] = ["ready_to_ship"]
    fake_client = DynamicFakeDarazClient(orders, items)
    service = DarazOrderSyncService(fake_client, session_factory, test_settings)
    loaded_snapshots: list[list[Any]] = []
    evaluation_snapshots: list[list[Any] | None] = []
    original_loader = matching_service._load_active_inventory_items
    original_evaluate = matching_service.evaluate_order_item

    async def load_snapshot(session: AsyncSession) -> list[Any]:
        snapshot = await original_loader(session)
        loaded_snapshots.append(snapshot)
        return snapshot

    async def evaluate_with_snapshot(
        session: AsyncSession,
        order_item: DarazOrderItem,
        *,
        inventory_source_id: Any = None,
        inventory_items: list[Any] | None = None,
    ) -> Any:
        evaluation_snapshots.append(inventory_items)
        return await original_evaluate(
            session,
            order_item,
            inventory_source_id=inventory_source_id,
            inventory_items=inventory_items,
        )

    monkeypatch.setattr(
        "app.services.daraz.sync._load_active_inventory_items",
        load_snapshot,
    )
    monkeypatch.setattr("app.services.daraz.sync.evaluate_order_item", evaluate_with_snapshot)

    result = await service.sync_default_channel(triggered_by="test", lookback_days=3650)

    assert result.status is SyncRunStatus.SUCCEEDED
    assert len(loaded_snapshots) == 1
    assert len(evaluation_snapshots) == 2
    assert all(snapshot is loaded_snapshots[0] for snapshot in evaluation_snapshots)


async def test_disallowed_status_is_not_persisted_by_backend_guard(
    session_factory: async_sessionmaker[AsyncSession],
    test_settings: Settings,
) -> None:
    orders, _ = _relative_orders()
    service = DarazOrderSyncService(
        DynamicFakeDarazClient(orders, {}),
        session_factory,
        test_settings,
    )

    counters = _RunCounters()
    await service._persist_orders_page(
        channel_id=uuid4(),
        orders=[
            {
                "order_id": "disallowed",
                "statuses": ["delivered"],
                "created_at": datetime.now(UTC).isoformat(),
            }
        ],
        ingest_source=OrderIngestSource.POLL,
        now=datetime.now(UTC),
        counters=counters,
        warnings=[],
    )
    assert counters.orders_fetched == 0


async def test_fixture_client_roundtrip(daraz_fixture_client: FixtureDarazClient) -> None:
    resp = await daraz_fixture_client.get_orders(access_token="unused", limit=2, offset=0)
    assert resp["data"]["countTotal"] == 4
    assert len(resp["data"]["orders"]) == 2
