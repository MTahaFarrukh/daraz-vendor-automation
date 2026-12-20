from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_admin
from app.core.config import Settings, get_settings
from app.core.errors import ValidationError
from app.db.session import get_session
from app.models.enums import SourcingStatus, WhatsAppMessageStatus
from app.models.operations import AppUser
from app.models.sourcing import SourcingRequest, WhatsAppMessage
from app.schemas.finance import (
    DraftCreate,
    ResolveMessage,
    SendApproval,
    SourcingCancel,
    SourcingCreate,
    SourcingDecision,
    SourcingResponseCreate,
)
from app.services.sourcing import service as sourcing
from app.services.whatsapp import service as wa
from app.services.whatsapp.client import get_whatsapp_client

router = APIRouter(tags=["sourcing"], dependencies=[Depends(require_admin)])
Session = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[AppUser, Depends(require_admin)]
Config = Annotated[Settings, Depends(get_settings)]


def message_out(m: WhatsAppMessage) -> dict[str, Any]:
    return {
        "id": m.id,
        "sourcing_request_id": m.sourcing_request_id,
        "body": m.body,
        "body_hash": m.body_hash,
        "status": m.status.value,
        "dry_run": m.dry_run,
        "created_by": m.created_by,
        "approved_by": m.approved_by,
        "approved_at": m.approved_at,
        "attempt_count": m.attempt_count,
        "sent_at": m.sent_at,
        "error_code": m.error_code,
        "error_message": m.error_message,
        "created_at": m.created_at,
    }


def request_out(r: SourcingRequest, messages: list[WhatsAppMessage] | None = None) -> dict[str, Any]:
    return {
        "id": r.id,
        "order_id": r.order_id,
        "order_item_id": r.order_item_id,
        "qty_required": r.qty_required,
        "status": r.status.value,
        "product": r.product_snapshot,
        "shortage_context": r.shortage_context,
        "notes": r.notes,
        "chosen_vendor": (
            {"id": r.chosen_vendor.id, "code": r.chosen_vendor.code, "name": r.chosen_vendor.name}
            if r.chosen_vendor
            else None
        ),
        "chosen_qty": r.chosen_qty,
        "chosen_unit_price": r.chosen_unit_price,
        "decision_note": r.decision_note,
        "decided_by": r.decided_by,
        "decided_at": r.decided_at,
        "created_by": r.created_by,
        "created_at": r.created_at,
        "responses": [
            {
                "id": x.id,
                "vendor_id": x.vendor_id,
                "vendor_label": x.vendor_label,
                "available_qty": x.available_qty,
                "unit_vendor_price": x.unit_vendor_price,
                "channel": x.channel.value,
                "raw_text": x.raw_text,
                "note": x.note,
                "recorded_by": x.recorded_by,
                "created_at": x.created_at,
            }
            for x in r.responses
        ],
        "messages": [message_out(m) for m in (messages or [])],
    }


async def _messages(session: AsyncSession, request_id: UUID) -> list[WhatsAppMessage]:
    return list(
        (
            await session.scalars(
                select(WhatsAppMessage)
                .where(WhatsAppMessage.sourcing_request_id == request_id)
                .order_by(WhatsAppMessage.created_at.desc())
            )
        ).all()
    )


@router.get("/sourcing/requests")
async def list_requests(
    session: Session,
    status: SourcingStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    filters = [SourcingRequest.status == status] if status else []
    total = await session.scalar(select(func.count()).select_from(SourcingRequest).where(*filters))
    rows = (
        await session.scalars(
            select(SourcingRequest)
            .where(*filters)
            .order_by(SourcingRequest.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    items = []
    for r in rows:
        full = await sourcing.get_request(session, r.id)
        items.append(request_out(full))
    return {"total": total, "items": items}


@router.post("/sourcing/requests", status_code=201)
async def create_request(body: SourcingCreate, session: Session, admin: Admin) -> dict[str, Any]:
    req = await sourcing.create_request(
        session,
        order_item_id=body.order_item_id,
        qty_required=body.qty_required,
        notes=body.notes,
        actor=admin.username,
    )
    await session.commit()
    return request_out(await sourcing.get_request(session, req.id))


@router.get("/sourcing/requests/{request_id}")
async def get_request(request_id: UUID, session: Session, settings: Config) -> dict[str, Any]:
    req = await sourcing.get_request(session, request_id)
    out = request_out(req, await _messages(session, req.id))
    out["whatsapp"] = {
        **wa.readiness(settings, get_whatsapp_client(settings)),
        "preview_body": wa.render_sourcing_message(req),
    }
    return out


@router.post("/sourcing/requests/{request_id}/responses", status_code=201)
async def add_response(
    request_id: UUID, body: SourcingResponseCreate, session: Session, admin: Admin
) -> dict[str, Any]:
    await sourcing.record_response(
        session,
        request_id,
        vendor_id=body.vendor_id,
        vendor_label=body.vendor_label,
        available_qty=body.available_qty,
        unit_vendor_price=body.unit_vendor_price,
        channel=body.channel,
        raw_text=body.raw_text,
        note=body.note,
        actor=admin.username,
    )
    await session.commit()
    return request_out(await sourcing.get_request(session, request_id))


@router.post("/sourcing/requests/{request_id}/decide")
async def decide(
    request_id: UUID, body: SourcingDecision, session: Session, admin: Admin
) -> dict[str, Any]:
    await sourcing.decide(
        session,
        request_id,
        vendor_id=body.vendor_id,
        qty=body.qty,
        unit_vendor_price=body.unit_vendor_price,
        note=body.note,
        actor=admin.username,
    )
    await session.commit()
    return request_out(await sourcing.get_request(session, request_id))


@router.post("/sourcing/requests/{request_id}/cancel")
async def cancel(
    request_id: UUID, body: SourcingCancel, session: Session, admin: Admin
) -> dict[str, Any]:
    await sourcing.cancel(session, request_id, actor=admin.username, reason=body.reason)
    await session.commit()
    return request_out(await sourcing.get_request(session, request_id))


# ------------------------------------------------------------------ WhatsApp
@router.get("/whatsapp/status")
async def whatsapp_status(settings: Config) -> dict[str, Any]:
    client = get_whatsapp_client(settings)
    live = await client.status() if client else {"reachable": False, "state": "not_configured"}
    return {
        **wa.readiness(settings, client),
        "connection_enabled": settings.whatsapp_enable_connection,
        "service": live,
    }


@router.post("/whatsapp/connect")
async def whatsapp_connect(settings: Config, admin: Admin) -> dict[str, Any]:
    """Ask the WhatsApp service to start pairing. Pairing never sends any message."""
    client = get_whatsapp_client(settings)
    if client is None:
        raise ValidationError("The WhatsApp service is not configured")
    if not settings.whatsapp_enable_connection:
        raise ValidationError("WHATSAPP_ENABLE_CONNECTION is off, so pairing is disabled")
    return await client.connect()


@router.get("/whatsapp/qr")
async def whatsapp_qr(settings: Config) -> dict[str, Any]:
    client = get_whatsapp_client(settings)
    return {"qr": await client.qr() if client else None}


@router.get("/whatsapp/messages")
async def list_messages(
    session: Session,
    status: WhatsAppMessageStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[dict[str, Any]]:
    stmt = select(WhatsAppMessage).order_by(WhatsAppMessage.created_at.desc()).limit(limit)
    if status:
        stmt = stmt.where(WhatsAppMessage.status == status)
    return [message_out(m) for m in (await session.scalars(stmt)).all()]


@router.post("/sourcing/requests/{request_id}/whatsapp/drafts", status_code=201)
async def create_draft(
    request_id: UUID, body: DraftCreate, session: Session, admin: Admin, settings: Config
) -> dict[str, Any]:
    msg, _ = await wa.create_draft(
        session,
        request_id,
        actor=admin.username,
        settings=settings,
        idempotency_key=(f"draft:{body.client_request_id}" if body.client_request_id else None),
    )
    await session.commit()
    return message_out(msg)


@router.post("/whatsapp/messages/{message_id}/send")
async def send_message(
    message_id: UUID, body: SendApproval, session: Session, admin: Admin, settings: Config
) -> dict[str, Any]:
    msg = await wa.approve_and_send(
        session,
        message_id,
        actor=admin.username,
        expected_body_hash=body.expected_body_hash,
        confirm=body.confirm,
        settings=settings,
        client=get_whatsapp_client(settings),
    )
    return message_out(msg)


@router.post("/whatsapp/messages/{message_id}/resolve")
async def resolve_message(
    message_id: UUID, body: ResolveMessage, session: Session, admin: Admin
) -> dict[str, Any]:
    msg = await wa.resolve_uncertain(session, message_id, outcome=body.outcome, actor=admin.username)
    await session.commit()
    return message_out(msg)


@router.post("/whatsapp/messages/{message_id}/cancel")
async def cancel_message(message_id: UUID, session: Session, admin: Admin) -> dict[str, Any]:
    msg = await wa.cancel_draft(session, message_id, actor=admin.username)
    await session.commit()
    return message_out(msg)
