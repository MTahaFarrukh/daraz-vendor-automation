"""Order dispatch: tell a vendor (in the group) which order items to prepare.

The message carries product, exact variation, quantity and the order reference only.
No customer name, phone, address or price is ever included.
"""

from collections import defaultdict
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError
from app.models.daraz import DarazOrder, DarazOrderItem
from app.models.enums import AllocationStatus, WhatsAppMessageKind, WhatsAppMessageStatus
from app.models.finance import OrderItemAllocation
from app.models.sourcing import WhatsAppMessage
from app.models.vendor import Vendor
from app.services.audit import record_audit
from app.services.finance.allocation import product_changed
from app.services.whatsapp.service import body_hash, get_group

# Statuses that mean "this allocation was (or may have been) delivered": never draft it again.
COVERING = (
    WhatsAppMessageStatus.SENT,
    WhatsAppMessageStatus.SENDING,
    WhatsAppMessageStatus.UNKNOWN,
)


async def _load_order(session: AsyncSession, order_id: UUID, *, lock: bool = False) -> DarazOrder:
    stmt = select(DarazOrder).where(DarazOrder.id == order_id)
    if lock:
        stmt = stmt.with_for_update()
    order = await session.scalar(stmt)
    if order is None:
        raise NotFoundError("Order not found")
    return order


def _variation_lines(item: DarazOrderItem) -> list[str]:
    attrs = (item.variation or {}).get("attributes") or []
    lines = [
        f"{a['name']}: {a['value']}"
        for a in attrs
        if isinstance(a, dict) and a.get("name") and a.get("value")
    ]
    if not lines and item.color_family_raw:
        lines = [f"Color Family: {item.color_family_raw}"]
    return lines


def render_dispatch_message(
    order: DarazOrder,
    vendor: Vendor,
    rows: list[tuple[DarazOrderItem, int]],
) -> str:
    lines = [
        f"*Order for {vendor.name}*",
        f"Order: {order.order_number or order.platform_order_id}",
        "",
    ]
    for index, (item, qty) in enumerate(rows, start=1):
        lines.append(f"{index}) {item.title}")
        lines.extend(f"   {line}" for line in _variation_lines(item))
        if item.seller_sku:
            lines.append(f"   SKU: {item.seller_sku}")
        lines.append(f"   Qty: {qty}")
    lines += ["", "Please prepare these items."]
    return "\n".join(lines)


async def _messages(session: AsyncSession, order_id: UUID) -> list[WhatsAppMessage]:
    return list(
        (
            await session.scalars(
                select(WhatsAppMessage)
                .where(
                    WhatsAppMessage.order_id == order_id,
                    WhatsAppMessage.kind == WhatsAppMessageKind.ORDER_DISPATCH,
                )
                .order_by(WhatsAppMessage.created_at)
            )
        ).all()
    )


def _allocation_state(
    allocation_id: str, messages: list[WhatsAppMessage]
) -> tuple[str, WhatsAppMessage | None]:
    """Most significant state for one allocation, judged from the messages that include it."""
    mine = [m for m in messages if allocation_id in m.allocation_ids]
    for wanted, label in (
        ((WhatsAppMessageStatus.SENT,), "sent"),
        ((WhatsAppMessageStatus.SENDING, WhatsAppMessageStatus.UNKNOWN), "uncertain"),
    ):
        hit = next((m for m in reversed(mine) if m.status in wanted), None)
        if hit:
            return label, hit
    latest = mine[-1] if mine else None
    if latest and latest.status is WhatsAppMessageStatus.FAILED:
        return "failed", latest
    if latest and latest.status in (WhatsAppMessageStatus.DRAFT, WhatsAppMessageStatus.APPROVED):
        return "drafted", latest
    return "to_send", latest


async def overview(session: AsyncSession, order_id: UUID) -> dict[str, Any]:
    """Per-vendor view of what has been sent and what is still to send for an order."""
    order = await _load_order(session, order_id)
    items = {
        i.id: i
        for i in (
            await session.scalars(select(DarazOrderItem).where(DarazOrderItem.order_id == order.id))
        ).all()
    }
    allocations = (
        await session.scalars(
            select(OrderItemAllocation)
            .where(
                OrderItemAllocation.order_id == order.id,
                OrderItemAllocation.status == AllocationStatus.CONFIRMED,
            )
            .order_by(OrderItemAllocation.created_at)
        )
    ).all()
    vendors = {v.id: v for v in (await session.scalars(select(Vendor))).all()}
    messages = await _messages(session, order.id)

    groups: dict[UUID, dict[str, Any]] = {}
    own_stock: list[dict[str, Any]] = []
    for a in allocations:
        item = items[a.order_item_id]
        row: dict[str, Any] = {
            "allocation_id": a.id,
            "title": item.title,
            "qty": a.qty,
            "variation": _variation_lines(item),
        }
        if a.is_personal:
            own_stock.append({**row, "vendor_code": vendors[a.vendor_id].code})
            continue
        state, msg = _allocation_state(str(a.id), messages)
        vendor = vendors[a.vendor_id]
        group = groups.setdefault(
            a.vendor_id,
            {
                "vendor": {"id": vendor.id, "code": vendor.code, "name": vendor.name},
                "allocations": [],
                "product_changed": False,
            },
        )
        group["allocations"].append({**row, "state": state, "message_id": msg.id if msg else None})
        if state != "sent" and product_changed(a, item):
            group["product_changed"] = True

    for vendor_id, group in groups.items():
        unsent = [x for x in group["allocations"] if x["state"] in ("to_send", "drafted", "failed")]
        uncertain = any(x["state"] == "uncertain" for x in group["allocations"])
        group["blocked_by_uncertain"] = uncertain
        group["preview"] = None
        if unsent and not uncertain and not group["product_changed"]:
            built = _build(
                order, vendors[vendor_id], allocations, items, {x["allocation_id"] for x in unsent}
            )
            group["preview"] = {"body": built[0], "body_hash": body_hash(built[0])}
    return {
        "order_id": order.id,
        "platform_order_id": order.platform_order_id,
        "vendors": list(groups.values()),
        "own_stock": own_stock,
    }


def _build(
    order: DarazOrder,
    vendor: Vendor,
    allocations: Any,
    items: dict[UUID, DarazOrderItem],
    allocation_ids: set[Any],
) -> tuple[str, list[str]]:
    qty_by_item: dict[UUID, int] = defaultdict(int)
    ids: list[str] = []
    for a in allocations:
        if a.id in allocation_ids and a.vendor_id == vendor.id:
            qty_by_item[a.order_item_id] += a.qty
            ids.append(str(a.id))
    rows = [(items[item_id], qty) for item_id, qty in qty_by_item.items()]
    rows.sort(key=lambda r: r[0].title)
    return render_dispatch_message(order, vendor, rows), ids


async def create_dispatch_draft(
    session: AsyncSession,
    order_id: UUID,
    vendor_id: UUID,
    *,
    actor: str,
    settings: Settings,
    expected_body_hash: str | None,
    idempotency_key: str | None,
) -> tuple[WhatsAppMessage, bool]:
    order = await _load_order(session, order_id, lock=True)
    if idempotency_key:
        existing = await session.scalar(
            select(WhatsAppMessage).where(WhatsAppMessage.idempotency_key == idempotency_key)
        )
        if existing is not None:
            if existing.order_id != order_id or existing.vendor_id != vendor_id:
                raise ConflictError("This request ID belongs to another dispatch")
            return existing, False
    ov = await overview(session, order.id)
    group = next((g for g in ov["vendors"] if g["vendor"]["id"] == vendor_id), None)
    if group is None:
        raise NotFoundError("This order has no allocation to that vendor")
    if group["product_changed"]:
        raise ConflictError("Daraz product details changed. Review the allocation before dispatch.")
    if group["blocked_by_uncertain"]:
        raise ConflictError(
            "A previous message to this vendor has an uncertain result. "
            "Check the group in WhatsApp and resolve it first, so nothing is sent twice."
        )
    if group["preview"] is None:
        raise ConflictError("Everything for this vendor has already been sent")
    unsent = {
        x["allocation_id"]
        for x in group["allocations"]
        if x["state"] in ("to_send", "drafted", "failed")
    }
    vendor = await session.get(Vendor, vendor_id)
    assert vendor is not None
    items = {
        i.id: i
        for i in (
            await session.scalars(select(DarazOrderItem).where(DarazOrderItem.order_id == order.id))
        ).all()
    }
    allocations = (
        await session.scalars(
            select(OrderItemAllocation).where(
                OrderItemAllocation.order_id == order.id,
                OrderItemAllocation.status == AllocationStatus.CONFIRMED,
            )
        )
    ).all()
    body, ids = _build(order, vendor, allocations, items, unsent)
    digest = body_hash(body)
    if expected_body_hash and expected_body_hash != digest:
        raise ConflictError("The order changed since you previewed this message. Review it again.")

    await session.execute(
        update(WhatsAppMessage)
        .where(
            WhatsAppMessage.order_id == order.id,
            WhatsAppMessage.vendor_id == vendor_id,
            WhatsAppMessage.kind == WhatsAppMessageKind.ORDER_DISPATCH,
            WhatsAppMessage.status.in_(
                (
                    WhatsAppMessageStatus.DRAFT,
                    WhatsAppMessageStatus.APPROVED,
                    WhatsAppMessageStatus.FAILED,
                )
            ),
        )
        .values(status=WhatsAppMessageStatus.CANCELLED)
    )
    jid = (await get_group(session, settings))["jid"]
    msg = WhatsAppMessage(
        kind=WhatsAppMessageKind.ORDER_DISPATCH,
        order_id=order.id,
        vendor_id=vendor_id,
        allocation_ids=ids,
        target_group_jid=jid,
        body=body,
        body_hash=digest,
        status=WhatsAppMessageStatus.DRAFT,
        idempotency_key=idempotency_key,
        dry_run=settings.whatsapp_dry_run,
        created_by=actor,
    )
    session.add(msg)
    await session.flush()
    record_audit(
        session,
        action="whatsapp.dispatch_draft_created",
        entity_type="whatsapp_message",
        entity_id=str(msg.id),
        actor=actor,
        after_state={"order_id": str(order.id), "vendor": vendor.code, "allocations": len(ids)},
    )
    return msg, True
