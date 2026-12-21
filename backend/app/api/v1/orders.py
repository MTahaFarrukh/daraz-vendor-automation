from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require_admin
from app.core.config import Settings, get_settings
from app.core.errors import ConflictError, NotFoundError
from app.db.session import get_session, get_session_factory
from app.models.daraz import DarazOrder, DarazOrderItem, OrderStatusHistory
from app.models.enums import ColorExtractionStatus, NormalizedOrderStatus
from app.models.operations import AppUser
from app.schemas.daraz import (
    DarazOrderDetailOut,
    DarazOrderItemOut,
    DarazOrderListOut,
    DarazOrderSummaryOut,
    DarazReconcileRequest,
    DarazSyncRequest,
    DarazSyncRunOut,
    OrderStatusHistoryOut,
)
from app.services.audit import record_audit
from app.services.daraz.factory import build_daraz_client
from app.services.daraz.normalize import normalize_color_family, verified_variation
from app.services.daraz.sync import DarazOrderSyncService, DarazSyncRunResult
from app.services.finance.allocation import allocated_qty, allocation_summary_for_items
from app.services.matching.candidates import has_variation_conflicts
from app.services.matching.service import evaluate_order_item
from app.services.orders import fulfilment as fulfilment_service

router = APIRouter(prefix="/orders", tags=["orders"])


fulfilment_labels = fulfilment_service.LABELS


def _sync_run_out(result: DarazSyncRunResult) -> DarazSyncRunOut:
    return DarazSyncRunOut(
        id=result.id,
        channel_id=result.channel_id,
        channel_code=result.channel_code,
        channel_name=result.channel_name,
        status=result.status.value,
        ingest_source=result.ingest_source.value,
        query_mode=result.query_mode,
        orders_fetched=result.orders_fetched,
        orders_created=result.orders_created,
        orders_updated=result.orders_updated,
        items_upserted=result.items_upserted,
        missing_color_items=result.missing_color_items,
        ambiguous_color_items=result.ambiguous_color_items,
        quarantined_items=result.quarantined_items,
        warnings_count=result.warnings_count,
        error_summary=result.error_summary,
        started_at=result.started_at,
        finished_at=result.finished_at,
    )


def _order_summary(
    order: DarazOrder,
    allocated: dict[UUID, int] | None = None,
    fulfilment: dict[str, Any] | None = None,
) -> DarazOrderSummaryOut:
    allocated = allocated or {}
    fulfilment = fulfilment or {"status": "to_allocate", "reason": None}
    missing_count = sum(
        1 for item in order.items if item.color_extraction_status is ColorExtractionStatus.MISSING
    )
    ambiguous_count = sum(
        1 for item in order.items if item.color_extraction_status is ColorExtractionStatus.AMBIGUOUS
    )
    colors = list(
        dict.fromkeys(item.color_family_raw for item in order.items if item.color_family_raw)
    )
    return DarazOrderSummaryOut(
        id=order.id,
        channel_id=order.channel_id,
        channel_code=order.channel.code,
        channel_name=order.channel.name,
        platform_order_id=order.platform_order_id,
        order_number=order.order_number,
        platform_status=order.platform_status,
        normalized_status=order.normalized_status.value,
        platform_statuses=list(order.platform_statuses or []),
        payment_method=order.payment_method,
        currency=order.currency,
        total_amount=order.total_amount,
        shipping_region=order.shipping_region,
        shipping_city=order.shipping_city,
        platform_created_at=order.platform_created_at,
        platform_updated_at=order.platform_updated_at,
        ingest_source=order.ingest_source.value,
        first_seen_at=order.first_seen_at,
        last_synced_at=order.last_synced_at,
        items_count=len(order.items),
        missing_color_count=missing_count,
        ambiguous_color_count=ambiguous_count,
        color_values_raw=colors,
        total_qty=sum(item.qty for item in order.items),
        allocated_qty=sum(allocated.get(item.id, 0) for item in order.items),
        first_item_title=order.items[0].title if order.items else None,
        fulfilment=fulfilment["status"],
        fulfilment_label=fulfilment_labels[fulfilment["status"]],
        fulfilment_reason=fulfilment["reason"],
        fulfilment_vendors=fulfilment.get("vendors", []),
    )


def _order_detail(
    order: DarazOrder,
    allocated: dict[UUID, int] | None = None,
    fulfilment: dict[str, Any] | None = None,
) -> DarazOrderDetailOut:
    allocated = allocated or {}
    summary = _order_summary(order, allocated, fulfilment)
    return DarazOrderDetailOut(
        **summary.model_dump(),
        items=[
            DarazOrderItemOut(
                id=item.id,
                platform_order_item_id=item.platform_order_item_id,
                platform_item_id=item.platform_item_id,
                platform_sku_id=item.platform_sku_id,
                seller_sku=item.seller_sku,
                title=item.title,
                variation=item.variation,
                variation_key=item.variation_key,
                color_family_raw=item.color_family_raw,
                color_family_normalized=item.color_family_normalized,
                color_extraction_status=item.color_extraction_status.value,
                match_status=item.match_status.value,
                matched_mapping_id=item.matched_mapping_id,
                qty=item.qty,
                allocated_qty=allocated.get(item.id, 0),
                unit_price=item.unit_price,
                paid_price=item.paid_price,
                item_status=item.item_status,
                created_at=item.created_at,
                updated_at=item.updated_at,
            )
            for item in order.items
        ],
        status_history=[
            OrderStatusHistoryOut(
                id=entry.id,
                old_status=entry.old_status,
                new_status=entry.new_status,
                old_normalized_status=(
                    entry.old_normalized_status.value if entry.old_normalized_status else None
                ),
                new_normalized_status=entry.new_normalized_status.value,
                source=entry.source.value,
                event_at=entry.event_at,
                created_at=entry.created_at,
            )
            for entry in order.status_history
        ],
    )


@router.get("", response_model=DarazOrderListOut)
async def list_orders(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[AppUser, Depends(require_admin)],
    status: NormalizedOrderStatus | None = None,
    fulfilment: str | None = Query(
        default=None, pattern="^(attention|to_allocate|sourcing|to_send|sent|own_stock)$"
    ),
    color_status: ColorExtractionStatus | None = None,
    color: str | None = Query(default=None, max_length=120),
    search: str | None = Query(default=None, max_length=120),
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> DarazOrderListOut:
    conditions: list[Any] = []
    if status is not None:
        conditions.append(DarazOrder.normalized_status == status)
    if color_status is not None:
        conditions.append(
            DarazOrder.items.any(DarazOrderItem.color_extraction_status == color_status)
        )
    if color and color.strip():
        norm_color = normalize_color_family(color)
        conditions.append(
            DarazOrder.items.any(DarazOrderItem.color_family_normalized == norm_color)
        )
    if search and search.strip():
        term = f"%{search.strip()}%"
        conditions.append(
            or_(
                DarazOrder.platform_order_id.ilike(term),
                DarazOrder.order_number.ilike(term),
                DarazOrder.items.any(DarazOrderItem.title.ilike(term)),
                DarazOrder.items.any(DarazOrderItem.seller_sku.ilike(term)),
            )
        )
    if from_date is not None:
        conditions.append(DarazOrder.platform_created_at >= from_date)
    if to_date is not None:
        conditions.append(DarazOrder.platform_created_at <= to_date)

    base = (
        select(DarazOrder)
        .where(*conditions)
        .options(selectinload(DarazOrder.channel), selectinload(DarazOrder.items))
        .order_by(
            DarazOrder.platform_created_at.desc().nullslast(),
            DarazOrder.first_seen_at.desc(),
            DarazOrder.id,
        )
    )
    if fulfilment is None:
        total = await session.scalar(select(func.count(DarazOrder.id)).where(*conditions))
        orders = list((await session.scalars(base.limit(limit).offset(offset))).all())
        states = await fulfilment_service.compute(session, orders)
    else:
        total = 0
        orders = []
        states = {}
        async for order, state in fulfilment_service.iter_states(session, base):
            if state["status"] == fulfilment:
                if offset <= total < offset + limit:
                    orders.append(order)
                    states[order.id] = state
                total += 1

    allocated = await allocation_summary_for_items(
        session, [item.id for order in orders for item in order.items]
    )
    return DarazOrderListOut(
        items=[_order_summary(order, allocated, states.get(order.id)) for order in orders],
        total=int(total or 0),
        limit=limit,
        offset=offset,
    )


@router.get("/fulfilment-counts")
async def fulfilment_counts(
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[AppUser, Depends(require_admin)],
) -> dict[str, Any]:
    counts, _ = await fulfilment_service.summary(session)
    return {
        "counts": counts,
        "labels": fulfilment_service.LABELS,
    }


@router.get("/{order_id}", response_model=DarazOrderDetailOut)
async def get_order_detail(
    order_id: UUID,
    session: Annotated[AsyncSession, Depends(get_session)],
    _user: Annotated[AppUser, Depends(require_admin)],
) -> DarazOrderDetailOut:
    order = await session.scalar(
        select(DarazOrder)
        .where(DarazOrder.id == order_id)
        .options(
            selectinload(DarazOrder.channel),
            selectinload(DarazOrder.items),
            selectinload(DarazOrder.status_history.and_(OrderStatusHistory.order_id == order_id)),
        )
    )
    if order is None:
        raise NotFoundError("Order not found")
    allocated = await allocation_summary_for_items(session, [item.id for item in order.items])
    states = await fulfilment_service.compute(session, [order])
    return _order_detail(order, allocated, states.get(order.id))


@router.post("/{order_id}/items/{item_id}/verify-variation")
async def verify_item_variation(
    order_id: UUID,
    item_id: UUID,
    values: Annotated[dict[str, str], Body(max_length=50)],
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[AppUser, Depends(require_admin)],
) -> dict[str, bool]:
    await session.execute(select(DarazOrder.id).where(DarazOrder.id == order_id).with_for_update())
    item = await session.scalar(
        select(DarazOrderItem)
        .where(DarazOrderItem.id == item_id, DarazOrderItem.order_id == order_id)
        .with_for_update()
    )
    if item is None:
        raise NotFoundError("Order item not found")
    if (
        item.color_extraction_status == ColorExtractionStatus.PRESENT
        and not has_variation_conflicts(item.variation)
    ) or await allocated_qty(session, item.id):
        raise ConflictError(
            "Only an unallocated item with an unresolved variation can be corrected."
        )
    corrected = verified_variation(item.variation, values)
    record_audit(
        session,
        actor=user.username,
        action="order_item.variation_verified",
        entity_type="daraz_order_item",
        entity_id=str(item.id),
        before_state={"variation_key": item.variation_key},
        after_state={"variation_key": corrected.variation_key},
    )
    item.variation = corrected.variation_payload
    item.variation_key = corrected.variation_key
    item.color_family_raw = corrected.color_family_raw
    item.color_family_normalized = corrected.color_family_normalized
    item.color_extraction_status = corrected.color_extraction_status
    await evaluate_order_item(session, item)
    await session.commit()
    return {"verified": True}


@router.post("/sync", response_model=DarazSyncRunOut)
async def sync_orders(
    user: Annotated[AppUser, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
    payload: Annotated[DarazSyncRequest | None, Body()] = None,
) -> DarazSyncRunOut:
    service = DarazOrderSyncService(
        build_daraz_client(settings),
        get_session_factory(),
        settings,
    )
    req = payload or DarazSyncRequest()
    result = await service.sync_default_channel(
        triggered_by=user.username,
        lookback_days=req.lookback_days,
        force_full_backfill=req.force_full_backfill,
    )
    return _sync_run_out(result)


@router.post("/reconcile", response_model=DarazSyncRunOut)
async def reconcile_orders(
    user: Annotated[AppUser, Depends(require_admin)],
    settings: Annotated[Settings, Depends(get_settings)],
    payload: Annotated[DarazReconcileRequest | None, Body()] = None,
) -> DarazSyncRunOut:
    service = DarazOrderSyncService(
        build_daraz_client(settings),
        get_session_factory(),
        settings,
    )
    req = payload or DarazReconcileRequest()
    result = await service.reconcile_open_orders(
        triggered_by=user.username,
        lookback_days=req.lookback_days,
    )
    return _sync_run_out(result)


@router.post("/{order_id}/reprocess", response_model=DarazOrderDetailOut)
async def reprocess_order(
    order_id: UUID,
    user: Annotated[AppUser, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> DarazOrderDetailOut:
    service = DarazOrderSyncService(
        build_daraz_client(settings),
        get_session_factory(),
        settings,
    )
    await service.reprocess_order(order_id, actor=user.username)
    return await get_order_detail(order_id, session, user)
