from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require_admin
from app.core.config import Settings, get_settings
from app.db.session import get_session
from app.models.daraz import DarazChannel, DarazOrder, DarazOrderItem, DarazSyncRun
from app.models.enums import (
    AllocationStatus,
    MatchingReviewStatus,
    SourcingStatus,
    SyncRunStatus,
    WhatsAppMessageStatus,
)
from app.models.finance import OrderItemAllocation
from app.models.inventory import InventoryItem, InventorySource, InventorySyncRun
from app.models.matching import MatchingReview
from app.models.operations import AuditLog
from app.models.sourcing import SourcingRequest, WhatsAppMessage
from app.services.finance import ledger, reconcile
from app.services.orders import fulfilment as fulfilment_service
from app.services.orders.health import integration_alerts
from app.services.whatsapp.client import get_whatsapp_client

router = APIRouter(tags=["dashboard"], dependencies=[Depends(require_admin)])
Session = Annotated[AsyncSession, Depends(get_session)]
Config = Annotated[Settings, Depends(get_settings)]


@router.get("/dashboard/summary")
async def dashboard_summary(session: Session, settings: Config) -> dict[str, Any]:
    async def count(stmt: Any) -> int:
        return int(await session.scalar(stmt) or 0)

    orders_total = await count(select(func.count()).select_from(DarazOrder))
    items_total = await count(select(func.count()).select_from(DarazOrderItem))
    alloc_rows = (
        await session.execute(
            select(
                DarazOrderItem.id,
                DarazOrderItem.qty,
                func.coalesce(func.sum(OrderItemAllocation.qty), 0),
            )
            .outerjoin(
                OrderItemAllocation,
                (OrderItemAllocation.order_item_id == DarazOrderItem.id)
                & (OrderItemAllocation.status == AllocationStatus.CONFIRMED),
            )
            .group_by(DarazOrderItem.id, DarazOrderItem.qty)
        )
    ).all()
    state = {"unallocated": 0, "partial": 0, "allocated": 0, "over_allocated": 0}
    for _id, qty, allocated in alloc_rows:
        allocated = int(allocated)
        key = (
            "unallocated"
            if allocated == 0
            else "allocated"
            if allocated == qty
            else "partial"
            if allocated < qty
            else "over_allocated"
        )
        state[key] += 1

    since = datetime.now(UTC) - timedelta(days=13)
    day = func.date(DarazOrder.first_seen_at)
    per_day = {
        str(d): int(n)
        for d, n in (
            await session.execute(
                select(day, func.count()).where(DarazOrder.first_seen_at >= since).group_by(day)
            )
        ).all()
    }
    series = []
    for i in range(14):
        d = (since + timedelta(days=i)).date()
        series.append({"date": d.isoformat(), "orders": per_day.get(str(d), 0)})

    balances = await ledger.vendor_balances(session)
    last_daraz = await session.scalar(
        select(DarazSyncRun).order_by(DarazSyncRun.started_at.desc()).limit(1)
    )
    sources = []
    for src in (await session.scalars(select(InventorySource).order_by(InventorySource.key))).all():
        run = await session.scalar(
            select(InventorySyncRun)
            .where(
                InventorySyncRun.source_id == src.id,
                InventorySyncRun.status == SyncRunStatus.SUCCEEDED,
            )
            .order_by(InventorySyncRun.started_at.desc())
            .limit(1)
        )
        items = await count(
            select(func.count()).select_from(InventoryItem).where(InventoryItem.source_id == src.id)
        )
        sources.append(
            {
                "key": src.key,
                "name": src.name,
                "items": items,
                "last_success_at": run.started_at if run else None,
            }
        )
    audit = (
        await session.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(8))
    ).all()
    all_orders = list(
        (
            await session.scalars(
                select(DarazOrder)
                .options(selectinload(DarazOrder.items))
                .order_by(DarazOrder.first_seen_at.desc())
                .limit(3000)
            )
        ).all()
    )
    states = await fulfilment_service.compute(session, all_orders)
    fulfilment_counts = {key: 0 for key in fulfilment_service.STATUSES}
    attention_orders: list[dict[str, Any]] = []
    for order in all_orders:
        st = states[order.id]
        fulfilment_counts[st["status"]] += 1
        if st["status"] == "attention" and len(attention_orders) < 6:
            attention_orders.append(
                {
                    "id": order.id,
                    "platform_order_id": order.platform_order_id,
                    "reason": st["reason"],
                }
            )
    failed = (
        await session.scalars(
            select(WhatsAppMessage)
            .where(
                WhatsAppMessage.status.in_(
                    (
                        WhatsAppMessageStatus.FAILED,
                        WhatsAppMessageStatus.UNKNOWN,
                        WhatsAppMessageStatus.SENDING,
                    )
                )
            )
            .order_by(WhatsAppMessage.created_at.desc())
            .limit(5)
        )
    ).all()
    alerts = await integration_alerts(session, settings, get_whatsapp_client(settings))
    return {
        "fulfilment": fulfilment_counts,
        "fulfilment_labels": fulfilment_service.LABELS,
        "attention_orders": attention_orders,
        "failed_messages": [
            {
                "id": m.id,
                "status": m.status.value,
                "kind": m.kind.value,
                "order_id": m.order_id,
                "sourcing_request_id": m.sourcing_request_id,
                "error_message": m.error_message,
                "created_at": m.created_at,
            }
            for m in failed
        ],
        "integration_alerts": alerts,
        "orders_total": orders_total,
        "order_items_total": items_total,
        "allocation_state": state,
        "stock_pools_needing_decision": await reconcile.count_needing_decision(session),
        "open_matching_reviews": await count(
            select(func.count())
            .select_from(MatchingReview)
            .where(MatchingReview.status == MatchingReviewStatus.OPEN)
        ),
        "open_sourcing_requests": await count(
            select(func.count())
            .select_from(SourcingRequest)
            .where(
                SourcingRequest.status.in_(
                    (SourcingStatus.DRAFT, SourcingStatus.AWAITING_RESPONSE, SourcingStatus.QUOTED)
                )
            )
        ),
        "uncertain_whatsapp_messages": await count(
            select(func.count())
            .select_from(WhatsAppMessage)
            .where(
                WhatsAppMessage.status.in_(
                    (WhatsAppMessageStatus.UNKNOWN, WhatsAppMessageStatus.SENDING)
                )
            )
        ),
        "orders_per_day": series,
        "vendor_balances": [
            {
                "code": b.code,
                "name": b.name,
                "is_personal": b.is_personal,
                "balance": b.balance,
            }
            for b in balances
        ],
        "total_payable": sum((b.balance for b in balances if not b.is_personal), 0),
        "inventory_sources": sources,
        "last_daraz_sync": (
            {"status": last_daraz.status.value, "at": last_daraz.started_at} if last_daraz else None
        ),
        "recent_activity": [
            {"action": a.action, "actor": a.actor, "entity_type": a.entity_type, "at": a.created_at}
            for a in audit
        ],
    }


@router.get("/settings/overview")
async def settings_overview(settings: Config, session: Session) -> dict[str, Any]:
    """Configuration *status* only. Secret values are never returned."""
    channels = (await session.scalars(select(DarazChannel))).all()
    return {
        "environment": settings.app_env.value,
        "daraz_data_mode": settings.daraz_data_mode.value,
        "sheets_data_mode": settings.sheets_data_mode.value,
        "whatsapp": {
            "dry_run": settings.whatsapp_dry_run,
            "connection_enabled": settings.whatsapp_enable_connection,
            "service_configured": bool(settings.whatsapp_service_url),
            "token_configured": bool(settings.whatsapp_internal_token.get_secret_value()),
            "group_configured": bool(settings.whatsapp_group_jid),
        },
        "daraz_channels": [
            {"code": c.code, "name": c.name, "status": c.status.value} for c in channels
        ],
        "business_rules": [
            "Vendor Price is the only price used for external vendor payables.",
            "MTF is personal stock and never creates a vendor payable.",
            "Taha Qty is SARLZ stock.",
            "Only Ready to Ship orders are synchronised (To Pack stays disabled until whitelisted).",
            "Nothing is allocated, mapped or sent without explicit admin confirmation.",
        ],
    }
