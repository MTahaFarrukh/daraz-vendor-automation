"""One plain-language fulfilment status per order, derived from real records only."""

from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.daraz import DarazOrder
from app.models.enums import (
    AllocationStatus,
    ColorExtractionStatus,
    SourcingStatus,
    WhatsAppMessageKind,
    WhatsAppMessageStatus,
)
from app.models.finance import OrderItemAllocation
from app.models.sourcing import SourcingRequest, WhatsAppMessage
from app.models.vendor import Vendor
from app.services.finance.allocation import product_changed
from app.services.matching.candidates import has_variation_conflicts

# Display order for filters and counts.
STATUSES = ("attention", "to_allocate", "sourcing", "to_send", "sent", "own_stock")
LABELS = {
    "attention": "Needs attention",
    "to_allocate": "To allocate",
    "sourcing": "Waiting for vendor quote",
    "to_send": "Ready to send to vendor",
    "sent": "Sent to vendor",
    "own_stock": "Own stock (MTF)",
}
ACTIVE_SOURCING = (SourcingStatus.DRAFT, SourcingStatus.AWAITING_RESPONSE, SourcingStatus.QUOTED)


async def compute(session: AsyncSession, orders: list[DarazOrder]) -> dict[UUID, dict[str, Any]]:
    """Status + reason for each order. `orders[*].items` must be loaded."""
    if not orders:
        return {}
    order_ids = [o.id for o in orders]
    allocs: dict[UUID, list[OrderItemAllocation]] = defaultdict(list)
    for a in (
        await session.scalars(
            select(OrderItemAllocation).where(
                OrderItemAllocation.order_id.in_(order_ids),
                OrderItemAllocation.status == AllocationStatus.CONFIRMED,
            )
        )
    ).all():
        allocs[a.order_id].append(a)
    messages: dict[UUID, list[WhatsAppMessage]] = defaultdict(list)
    for m in (
        await session.scalars(
            select(WhatsAppMessage)
            .where(
                WhatsAppMessage.order_id.in_(order_ids),
                WhatsAppMessage.kind == WhatsAppMessageKind.ORDER_DISPATCH,
            )
            .order_by(WhatsAppMessage.created_at)
        )
    ).all():
        messages[m.order_id].append(m)  # type: ignore[index]
    vendor_by_id = {v.id: v for v in (await session.scalars(select(Vendor))).all()}
    sourcing_items = set(
        (
            await session.scalars(
                select(SourcingRequest.order_item_id).where(
                    SourcingRequest.order_id.in_(order_ids),
                    SourcingRequest.status.in_(ACTIVE_SOURCING),
                )
            )
        ).all()
    )

    out: dict[UUID, dict[str, Any]] = {}
    for order in orders:
        mine = allocs.get(order.id, [])
        items_by_id = {item.id: item for item in order.items}
        per_item: dict[UUID, int] = defaultdict(int)
        for a in mine:
            per_item[a.order_item_id] += a.qty
        msgs = messages.get(order.id, [])

        reason: str | None = None
        if any(
            m.status in (WhatsAppMessageStatus.UNKNOWN, WhatsAppMessageStatus.SENDING) for m in msgs
        ):
            reason = "A WhatsApp message has an uncertain result: check the group"
        elif not order.items:
            reason = "Order items have not been imported"
        elif any(product_changed(a, items_by_id[a.order_item_id]) for a in mine):
            reason = "Daraz product details changed after allocation"
        elif _latest_failed(msgs):
            reason = "A WhatsApp message failed to send"
        else:
            for item in order.items:
                done = per_item.get(item.id, 0)
                if done > item.qty:
                    reason = "Allocated more than was ordered"
                    break
                if done < item.qty and has_variation_conflicts(item.variation):
                    reason = "Order variation has conflicting values"
                    break
                if done < item.qty and (
                    item.color_extraction_status is not ColorExtractionStatus.PRESENT
                    or not item.color_family_normalized
                ):
                    reason = "Color Family is missing or unclear"
                    break
        if reason:
            out[order.id] = {"status": "attention", "reason": reason}
            continue

        remaining = [i for i in order.items if per_item.get(i.id, 0) < i.qty]
        if remaining:
            if all(i.id in sourcing_items for i in remaining):
                out[order.id] = {"status": "sourcing", "reason": None}
            else:
                out[order.id] = {"status": "to_allocate", "reason": None}
            continue

        external = [a for a in mine if not a.is_personal]
        if not external:
            out[order.id] = {"status": "own_stock", "reason": None}
            continue
        sent_ids = {
            alloc_id
            for m in msgs
            if m.status is WhatsAppMessageStatus.SENT
            for alloc_id in m.allocation_ids
        }
        covered = all(str(a.id) in sent_ids for a in external)
        out[order.id] = {"status": "sent" if covered else "to_send", "reason": None}
    for order in orders:
        codes = {
            (vendor_by_id[a.vendor_id].code, vendor_by_id[a.vendor_id].is_personal)
            for a in allocs.get(order.id, [])
        }
        out[order.id]["vendors"] = [
            {"code": code, "is_personal": personal} for code, personal in sorted(codes)
        ]
    return out


async def iter_states(
    session: AsyncSession, query: Select[tuple[DarazOrder]]
) -> AsyncIterator[tuple[DarazOrder, dict[str, Any]]]:
    result = await session.stream_scalars(query.execution_options(yield_per=250))
    try:
        async for batch in result.partitions(250):
            orders = list(batch)
            states = await compute(session, orders)
            for order in orders:
                yield order, states[order.id]
    finally:
        await result.close()


async def summary(session: AsyncSession) -> tuple[dict[str, int], list[dict[str, Any]]]:
    counts = {key: 0 for key in STATUSES}
    attention: list[dict[str, Any]] = []
    query = (
        select(DarazOrder)
        .options(selectinload(DarazOrder.items))
        .order_by(DarazOrder.first_seen_at.desc(), DarazOrder.id)
    )
    async for order, state in iter_states(session, query):
        counts[state["status"]] += 1
        if state["status"] == "attention" and len(attention) < 6:
            attention.append(
                {
                    "id": order.id,
                    "platform_order_id": order.platform_order_id,
                    "reason": state["reason"],
                }
            )
    return counts, attention


def _latest_failed(msgs: list[WhatsAppMessage]) -> bool:
    """Failed only matters if nothing later (or equal) covers it: judged per vendor."""
    by_vendor: dict[Any, WhatsAppMessage] = {}
    for m in msgs:
        if m.status in (WhatsAppMessageStatus.CANCELLED, WhatsAppMessageStatus.DRY_RUN):
            continue
        by_vendor[m.vendor_id] = m
    return any(m.status is WhatsAppMessageStatus.FAILED for m in by_vendor.values())
