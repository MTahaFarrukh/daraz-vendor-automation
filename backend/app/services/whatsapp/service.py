"""WhatsApp outbox: preview -> explicit approval of the exact body -> single guarded send.

One outbox serves two kinds of message:
  * sourcing       - ask the group for stock for a sourcing request
  * order_dispatch - tell a vendor which order items to prepare (see dispatch.py)

Nothing is ever sent unless an admin approves that exact body hash.
"""

import hashlib
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.models.daraz import DarazOrder, DarazOrderItem
from app.models.enums import (
    AllocationStatus,
    SourcingStatus,
    WhatsAppMessageKind,
    WhatsAppMessageStatus,
)
from app.models.finance import OrderItemAllocation
from app.models.operations import AppSetting
from app.models.sourcing import SourcingRequest, WhatsAppMessage
from app.services.audit import record_audit
from app.services.finance.allocation import product_changed
from app.services.sourcing.service import ACTIVE_STATUSES, get_request
from app.services.whatsapp.client import WhatsAppClient

STUCK_SENDING_AFTER = timedelta(seconds=90)
GROUP_SETTING_KEY = "whatsapp.group"
GROUP_JID_PATTERN = re.compile(r"^\d{5,}(-\d+)?@g\.us$")


def render_sourcing_message(req: SourcingRequest) -> str:
    snap = req.product_snapshot
    lines = [
        "*Sourcing request*",
        f"Product: {snap.get('title', '')}",
        f"Color Family: {snap.get('color_family_raw', '')}",
        f"SKU: {snap.get('seller_sku') or 'Unavailable'}",
        f"Order: {snap.get('order_number') or snap.get('platform_order_id') or 'Unavailable'}",
        f"Quantity needed: {req.qty_required}",
        f"Ref: {str(req.id)[:8]}",
    ]
    lines.append("Please reply with availability and your price per piece.")
    return "\n".join(lines)


def body_hash(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ group choice
async def get_group(session: AsyncSession, settings: Settings) -> dict[str, str | None]:
    """The group messages go to: the admin's saved choice, else the WHATSAPP_GROUP_JID value."""
    row = await session.scalar(select(AppSetting).where(AppSetting.key == GROUP_SETTING_KEY))
    if row is not None and isinstance(row.value, dict) and row.value.get("jid"):
        return {"jid": str(row.value["jid"]), "name": row.value.get("name"), "source": "admin"}
    if settings.whatsapp_group_jid:
        return {"jid": settings.whatsapp_group_jid, "name": None, "source": "environment"}
    return {"jid": None, "name": None, "source": None}


async def set_group(
    session: AsyncSession,
    *,
    jid: str,
    name: str | None,
    actor: str,
    client: WhatsAppClient | None,
) -> dict[str, str | None]:
    jid = jid.strip()
    if not GROUP_JID_PATTERN.match(jid):
        raise ValidationError("That is not a WhatsApp group ID (it should end with @g.us)")
    if client is not None:
        groups = await client.groups()
        if groups is not None and jid not in {g["jid"] for g in groups}:
            raise ValidationError("The paired WhatsApp account is not a member of that group")
        if groups is not None and not name:
            name = next((g["name"] for g in groups if g["jid"] == jid), None)
    value = {"jid": jid, "name": (name or "")[:120] or None, "set_by": actor}
    row = await session.scalar(select(AppSetting).where(AppSetting.key == GROUP_SETTING_KEY))
    before = row.value if row is not None else None
    if row is None:
        session.add(AppSetting(key=GROUP_SETTING_KEY, value=value))
    else:
        row.value = value
    record_audit(
        session,
        action="whatsapp.group_selected",
        entity_type="app_setting",
        entity_id=GROUP_SETTING_KEY,
        actor=actor,
        before_state={"jid": before.get("jid")} if isinstance(before, dict) else None,
        after_state={"jid": jid, "name": value["name"]},
    )
    await session.flush()
    return {"jid": jid, "name": value["name"], "source": "admin"}


def readiness(
    settings: Settings, client: WhatsAppClient | None, group_jid: str | None
) -> dict[str, Any]:
    return {
        "dry_run": settings.whatsapp_dry_run,
        "service_configured": client is not None,
        "group_configured": bool(group_jid),
        "can_send_for_real": (
            not settings.whatsapp_dry_run and client is not None and bool(group_jid)
        ),
    }


# ----------------------------------------------------------------------- drafts
async def create_draft(
    session: AsyncSession,
    request_id: UUID,
    *,
    actor: str,
    settings: Settings,
    idempotency_key: str | None,
) -> tuple[WhatsAppMessage, bool]:
    req = await get_request(session, request_id, lock=True)
    if idempotency_key:
        existing = await session.scalar(
            select(WhatsAppMessage).where(WhatsAppMessage.idempotency_key == idempotency_key)
        )
        if existing is not None:
            if existing.sourcing_request_id != request_id:
                raise ConflictError("This request ID belongs to another sourcing request")
            return existing, False
    if req.status not in ACTIVE_STATUSES:
        raise ConflictError(f"This request is {req.status.value}; no message can be drafted")
    pending = await session.scalar(
        select(WhatsAppMessage.id)
        .where(
            WhatsAppMessage.sourcing_request_id == req.id,
            WhatsAppMessage.status.in_(
                (WhatsAppMessageStatus.SENDING, WhatsAppMessageStatus.UNKNOWN)
            ),
        )
        .limit(1)
    )
    if pending:
        raise ConflictError("Check the group and resolve the uncertain sourcing message first.")
    # Only one live draft per request: older drafts are superseded, never silently sent.
    await session.execute(
        update(WhatsAppMessage)
        .where(
            WhatsAppMessage.sourcing_request_id == req.id,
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
    body = render_sourcing_message(req)
    group = await get_group(session, settings)
    msg = WhatsAppMessage(
        kind=WhatsAppMessageKind.SOURCING,
        sourcing_request_id=req.id,
        target_group_jid=group["jid"],
        body=body,
        body_hash=body_hash(body),
        status=WhatsAppMessageStatus.DRAFT,
        idempotency_key=idempotency_key,
        dry_run=settings.whatsapp_dry_run,
        created_by=actor,
        allocation_ids=[],
    )
    session.add(msg)
    await session.flush()
    record_audit(
        session,
        action="whatsapp.draft_created",
        entity_type="whatsapp_message",
        entity_id=str(msg.id),
        actor=actor,
        after_state={"sourcing_request_id": str(req.id), "body_hash": msg.body_hash},
    )
    return msg, True


async def _lock_message(session: AsyncSession, message_id: UUID) -> WhatsAppMessage:
    msg = await session.scalar(
        select(WhatsAppMessage)
        .where(WhatsAppMessage.id == message_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if msg is None:
        raise NotFoundError("Message not found")
    return msg


async def _check_still_valid(session: AsyncSession, msg: WhatsAppMessage) -> SourcingRequest | None:
    """The thing the message is about must still be what the admin previewed."""
    if msg.kind is WhatsAppMessageKind.SOURCING:
        assert msg.sourcing_request_id is not None
        req = await get_request(session, msg.sourcing_request_id)
        if req.status not in ACTIVE_STATUSES:
            raise ConflictError(f"The sourcing request is {req.status.value}")
        if render_sourcing_message(req) != msg.body:
            raise ConflictError("The sourcing message changed. Prepare and approve a new draft.")
        return req
    ids = [UUID(i) for i in msg.allocation_ids]
    live = (
        await session.execute(
            select(OrderItemAllocation, DarazOrderItem)
            .join(DarazOrderItem, DarazOrderItem.id == OrderItemAllocation.order_item_id)
            .where(
                OrderItemAllocation.id.in_(ids),
                OrderItemAllocation.status == AllocationStatus.CONFIRMED,
            )
        )
    ).all()
    if len(live) != len(ids):
        raise ConflictError(
            "An allocation in this message was reversed since you previewed it. Prepare the message again."
        )
    if any(product_changed(allocation, item) for allocation, item in live):
        raise ConflictError("Daraz product details changed. Review the allocation before dispatch.")
    return None


async def approve_and_send(
    session: AsyncSession,
    message_id: UUID,
    *,
    actor: str,
    expected_body_hash: str,
    confirm: bool,
    settings: Settings,
    client: WhatsAppClient | None,
    approve_only: bool = False,
) -> WhatsAppMessage:
    """Commits internally: the SENDING claim must be durable before any network call."""
    if not confirm:
        raise ValidationError("Explicit confirmation is required to send")
    # Take the same parent lock as draft creation before claiming a child message.
    target = await session.get(WhatsAppMessage, message_id)
    if target is not None and target.order_id is not None:
        await session.execute(
            select(DarazOrder.id).where(DarazOrder.id == target.order_id).with_for_update()
        )
    elif target is not None and target.sourcing_request_id is not None:
        await get_request(session, target.sourcing_request_id, lock=True)
    msg = await _lock_message(session, message_id)
    if msg.status not in (
        WhatsAppMessageStatus.DRAFT,
        WhatsAppMessageStatus.APPROVED,
        WhatsAppMessageStatus.FAILED,
    ):
        raise ConflictError(
            f"This message is {msg.status.value} and cannot be sent again. "
            "Create a new draft if you really need to resend."
        )
    if msg.body_hash != expected_body_hash:
        raise ConflictError("The message changed since you previewed it. Review it again.")
    if msg.error_code == "verified_not_sent":
        raise ConflictError("Prepare a fresh draft for a verified non-delivery.")
    await _check_still_valid(session, msg)

    dry = settings.whatsapp_dry_run or msg.dry_run
    msg.dry_run = dry
    msg.approved_by = actor
    msg.approved_at = datetime.now(UTC)
    record_audit(
        session,
        action="whatsapp.approved",
        entity_type="whatsapp_message",
        entity_id=str(msg.id),
        actor=actor,
        after_state={"body_hash": msg.body_hash},
    )
    if approve_only:
        msg.status = WhatsAppMessageStatus.APPROVED
        await session.commit()
        return msg
    msg.attempt_count += 1
    msg.last_attempt_at = datetime.now(UTC)
    msg.error_code = None
    msg.error_message = None

    if dry:
        msg.status = WhatsAppMessageStatus.DRY_RUN
        record_audit(
            session,
            action="whatsapp.dry_run",
            entity_type="whatsapp_message",
            entity_id=str(msg.id),
            actor=actor,
            after_state={"sent": False},
        )
        await session.commit()
        return msg

    group = (await get_group(session, settings))["jid"]
    if not group:
        raise ValidationError("No WhatsApp group is selected. Choose one on the WhatsApp page.")
    if client is None:
        raise ValidationError("The WhatsApp service is not configured")
    if msg.target_group_jid != group:
        raise ConflictError("The destination group changed. Prepare and approve a new draft.")
    msg.target_group_jid = group

    msg.status = WhatsAppMessageStatus.SENDING
    try:
        await session.commit()  # durable claim; unique indexes block a duplicate of this body
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("This exact message was already sent") from exc

    result = await client.send(group, msg.body, str(msg.id))
    msg = await _lock_message(session, message_id)
    if msg.status is not WhatsAppMessageStatus.SENDING:
        return msg
    if result.ok:
        await _mark_sent(session, msg, provider_message_id=result.provider_message_id)
    else:
        msg.status = (
            WhatsAppMessageStatus.FAILED
            if result.definitive_failure
            else WhatsAppMessageStatus.UNKNOWN
        )
        msg.error_code = result.error_code
        msg.error_message = result.error_message
    record_audit(
        session,
        action=f"whatsapp.{msg.status.value}",
        entity_type="whatsapp_message",
        entity_id=str(msg.id),
        actor=actor,
        after_state={"error_code": msg.error_code},
    )
    await session.commit()
    return msg


async def _mark_sent(
    session: AsyncSession, msg: WhatsAppMessage, *, provider_message_id: str | None
) -> None:
    msg.status = WhatsAppMessageStatus.SENT
    msg.sent_at = msg.sent_at or datetime.now(UTC)
    msg.provider_message_id = provider_message_id
    msg.error_code = None
    msg.error_message = None
    if msg.kind is WhatsAppMessageKind.SOURCING and msg.sourcing_request_id:
        req = await get_request(session, msg.sourcing_request_id, lock=True)
        if req.status is SourcingStatus.DRAFT:
            req.status = SourcingStatus.AWAITING_RESPONSE


def _is_uncertain(msg: WhatsAppMessage) -> bool:
    if msg.status is WhatsAppMessageStatus.UNKNOWN:
        return True
    return bool(
        msg.status is WhatsAppMessageStatus.SENDING
        and msg.last_attempt_at is not None
        and datetime.now(UTC) - msg.last_attempt_at > STUCK_SENDING_AFTER
    )


async def check_delivery(
    session: AsyncSession, message_id: UUID, *, actor: str, client: WhatsAppClient | None
) -> tuple[WhatsAppMessage, str]:
    """Ask the WhatsApp service what it recorded for an uncertain send (read-only check)."""
    msg = await _lock_message(session, message_id)
    if msg.status != WhatsAppMessageStatus.SENT and not _is_uncertain(msg):
        raise ConflictError("Only a sent or uncertain message can be checked")
    if client is None:
        raise ValidationError("The WhatsApp service is not configured")
    info = await client.message_status(str(msg.id))
    if info is None:
        return msg, "The WhatsApp service could not be asked. Check the group in WhatsApp yourself."
    if info["known"] and info["status"] in (
        "submitted",
        "server_ack",
        "delivered",
        "read",
        "played",
    ):
        if msg.status != WhatsAppMessageStatus.SENT:
            await _mark_sent(session, msg, provider_message_id=info["message_id"])
        msg.provider_status = info["status"]
        record_audit(
            session,
            action="whatsapp.delivery_confirmed",
            entity_type="whatsapp_message",
            entity_id=str(msg.id),
            actor=actor,
            after_state={"provider_status": info["status"]},
        )
        return msg, "The WhatsApp service confirms it sent this message."
    return (
        msg,
        "The WhatsApp service cannot confirm this message was sent. "
        "Open the group in WhatsApp and check before deciding.",
    )


async def resolve_uncertain(
    session: AsyncSession, message_id: UUID, *, outcome: str, actor: str
) -> WhatsAppMessage:
    """Admin verified in WhatsApp itself whether an uncertain message went out."""
    msg = await _lock_message(session, message_id)
    if not _is_uncertain(msg):
        raise ConflictError("Only an uncertain message can be resolved manually")
    if outcome == "sent":
        await _mark_sent(session, msg, provider_message_id=msg.provider_message_id)
    elif outcome == "not_sent":
        msg.status = WhatsAppMessageStatus.FAILED
        msg.error_code = "verified_not_sent"
        msg.error_message = "Admin verified the message was not delivered."
    else:
        raise ValidationError("Outcome must be 'sent' or 'not_sent'")
    record_audit(
        session,
        action="whatsapp.resolved",
        entity_type="whatsapp_message",
        entity_id=str(msg.id),
        actor=actor,
        after_state={"outcome": outcome},
    )
    return msg


async def cancel_draft(session: AsyncSession, message_id: UUID, *, actor: str) -> WhatsAppMessage:
    msg = await _lock_message(session, message_id)
    if msg.status not in (
        WhatsAppMessageStatus.DRAFT,
        WhatsAppMessageStatus.APPROVED,
        WhatsAppMessageStatus.FAILED,
    ):
        raise ConflictError(f"A {msg.status.value} message cannot be cancelled")
    msg.status = WhatsAppMessageStatus.CANCELLED
    record_audit(
        session,
        action="whatsapp.cancelled",
        entity_type="whatsapp_message",
        entity_id=str(msg.id),
        actor=actor,
        after_state={},
    )
    return msg
