"""WhatsApp outbox: preview -> explicit approval of the exact body -> single guarded send."""

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.models.enums import SourcingStatus, WhatsAppMessageStatus
from app.models.sourcing import SourcingRequest, WhatsAppMessage
from app.services.audit import record_audit
from app.services.sourcing.service import ACTIVE_STATUSES, get_request
from app.services.whatsapp.client import WhatsAppClient

STUCK_SENDING_AFTER = timedelta(seconds=90)


def render_sourcing_message(req: SourcingRequest) -> str:
    snap = req.product_snapshot
    lines = [
        "*Sourcing request*",
        f"Product: {snap.get('title', '')}",
        f"Color Family: {snap.get('color_family_raw', '')}",
        f"Quantity needed: {req.qty_required}",
        f"Ref: {str(req.id)[:8]}",
    ]
    if req.notes:
        lines.append(f"Note: {req.notes}")
    lines.append("Please reply with availability and your price per piece.")
    return "\n".join(lines)


def body_hash(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def readiness(settings: Settings, client: WhatsAppClient | None) -> dict[str, Any]:
    return {
        "dry_run": settings.whatsapp_dry_run,
        "service_configured": client is not None,
        "group_configured": bool(settings.whatsapp_group_jid),
        "can_send_for_real": (
            not settings.whatsapp_dry_run
            and client is not None
            and bool(settings.whatsapp_group_jid)
        ),
    }


async def create_draft(
    session: AsyncSession,
    request_id: UUID,
    *,
    actor: str,
    settings: Settings,
    idempotency_key: str | None,
) -> tuple[WhatsAppMessage, bool]:
    if idempotency_key:
        existing = await session.scalar(
            select(WhatsAppMessage).where(WhatsAppMessage.idempotency_key == idempotency_key)
        )
        if existing is not None:
            return existing, False
    req = await get_request(session, request_id, lock=True)
    if req.status not in ACTIVE_STATUSES:
        raise ConflictError(f"This request is {req.status.value}; no message can be drafted")
    # Only one live draft per request: older drafts are superseded, never silently sent.
    await session.execute(
        update(WhatsAppMessage)
        .where(
            WhatsAppMessage.sourcing_request_id == req.id,
            WhatsAppMessage.status == WhatsAppMessageStatus.DRAFT,
        )
        .values(status=WhatsAppMessageStatus.CANCELLED)
    )
    body = render_sourcing_message(req)
    msg = WhatsAppMessage(
        sourcing_request_id=req.id,
        target_group_jid=settings.whatsapp_group_jid,
        body=body,
        body_hash=body_hash(body),
        status=WhatsAppMessageStatus.DRAFT,
        idempotency_key=idempotency_key,
        dry_run=settings.whatsapp_dry_run,
        created_by=actor,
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
        select(WhatsAppMessage).where(WhatsAppMessage.id == message_id).with_for_update()
    )
    if msg is None:
        raise NotFoundError("Message not found")
    return msg


async def approve_and_send(
    session: AsyncSession,
    message_id: UUID,
    *,
    actor: str,
    expected_body_hash: str,
    confirm: bool,
    settings: Settings,
    client: WhatsAppClient | None,
) -> WhatsAppMessage:
    """Commits internally: the SENDING claim must be durable before any network call."""
    if not confirm:
        raise ValidationError("Explicit confirmation is required to send")
    msg = await _lock_message(session, message_id)
    if msg.status not in (WhatsAppMessageStatus.DRAFT, WhatsAppMessageStatus.FAILED):
        raise ConflictError(
            f"This message is {msg.status.value} and cannot be sent again. "
            "Create a new draft if you really need to resend."
        )
    if msg.body_hash != expected_body_hash:
        raise ConflictError("The message changed since you previewed it. Review it again.")
    req = await get_request(session, msg.sourcing_request_id)
    if req.status not in ACTIVE_STATUSES:
        raise ConflictError(f"The sourcing request is {req.status.value}")

    dry = settings.whatsapp_dry_run
    msg.dry_run = dry
    msg.approved_by = actor
    msg.approved_at = datetime.now(UTC)
    msg.attempt_count += 1
    msg.last_attempt_at = datetime.now(UTC)
    msg.error_code = None
    msg.error_message = None

    if dry:
        msg.status = WhatsAppMessageStatus.DRY_RUN
        record_audit(
            session, action="whatsapp.dry_run", entity_type="whatsapp_message",
            entity_id=str(msg.id), actor=actor, after_state={"sent": False},
        )
        await session.commit()
        return msg

    group = settings.whatsapp_group_jid
    if not group:
        raise ValidationError("WHATSAPP_GROUP_JID is not configured")
    if client is None:
        raise ValidationError("The WhatsApp service is not configured")
    msg.target_group_jid = group

    msg.status = WhatsAppMessageStatus.SENDING
    try:
        await session.commit()  # durable claim; unique index blocks a duplicate of this body
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("This exact message was already sent for this request") from exc

    result = await client.send(group, msg.body, str(msg.id))
    msg = await _lock_message(session, message_id)
    if result.ok:
        msg.status = WhatsAppMessageStatus.SENT
        msg.sent_at = datetime.now(UTC)
        msg.provider_message_id = result.provider_message_id
        req = await get_request(session, msg.sourcing_request_id, lock=True)
        if req.status is SourcingStatus.DRAFT:
            req.status = SourcingStatus.AWAITING_RESPONSE
    else:
        msg.status = (
            WhatsAppMessageStatus.FAILED
            if result.definitive_failure
            else WhatsAppMessageStatus.UNKNOWN
        )
        msg.error_code = result.error_code
        msg.error_message = result.error_message
    record_audit(
        session, action=f"whatsapp.{msg.status.value}", entity_type="whatsapp_message",
        entity_id=str(msg.id), actor=actor, after_state={"error_code": msg.error_code},
    )
    await session.commit()
    return msg


async def resolve_uncertain(
    session: AsyncSession, message_id: UUID, *, outcome: str, actor: str
) -> WhatsAppMessage:
    """Admin verified in WhatsApp itself whether an uncertain message went out."""
    msg = await _lock_message(session, message_id)
    stuck = (
        msg.status is WhatsAppMessageStatus.SENDING
        and msg.last_attempt_at is not None
        and datetime.now(UTC) - msg.last_attempt_at > STUCK_SENDING_AFTER
    )
    if msg.status is not WhatsAppMessageStatus.UNKNOWN and not stuck:
        raise ConflictError("Only an uncertain message can be resolved manually")
    if outcome == "sent":
        msg.status = WhatsAppMessageStatus.SENT
        msg.sent_at = msg.sent_at or datetime.now(UTC)
        req = await get_request(session, msg.sourcing_request_id, lock=True)
        if req.status is SourcingStatus.DRAFT:
            req.status = SourcingStatus.AWAITING_RESPONSE
    elif outcome == "not_sent":
        msg.status = WhatsAppMessageStatus.FAILED
        msg.error_code = "verified_not_sent"
        msg.error_message = "Admin verified the message was not delivered."
    else:
        raise ValidationError("Outcome must be 'sent' or 'not_sent'")
    record_audit(
        session, action="whatsapp.resolved", entity_type="whatsapp_message",
        entity_id=str(msg.id), actor=actor, after_state={"outcome": outcome},
    )
    return msg


async def cancel_draft(session: AsyncSession, message_id: UUID, *, actor: str) -> WhatsAppMessage:
    msg = await _lock_message(session, message_id)
    if msg.status not in (WhatsAppMessageStatus.DRAFT, WhatsAppMessageStatus.FAILED):
        raise ConflictError(f"A {msg.status.value} message cannot be cancelled")
    msg.status = WhatsAppMessageStatus.CANCELLED
    record_audit(
        session, action="whatsapp.cancelled", entity_type="whatsapp_message",
        entity_id=str(msg.id), actor=actor, after_state={},
    )
    return msg
