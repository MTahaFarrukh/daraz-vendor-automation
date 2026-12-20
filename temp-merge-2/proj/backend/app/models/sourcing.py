from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.types import JsonType, UuidType, enum_type
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import (
    SourcingResponseChannel,
    SourcingStatus,
    WhatsAppMessageKind,
    WhatsAppMessageStatus,
)

if TYPE_CHECKING:
    from app.models.vendor import Vendor


class SourcingRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "sourcing_requests"
    __table_args__ = (
        CheckConstraint("qty_required > 0", name="ck_sourcing_qty_positive"),
        Index(
            "uq_sourcing_active_per_order_item",
            "order_item_id",
            unique=True,
            postgresql_where=text("status IN ('draft', 'awaiting_response', 'quoted')"),
        ),
        Index("ix_sourcing_status_created", "status", "created_at"),
    )

    order_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("daraz_orders.id", ondelete="RESTRICT"), nullable=False
    )
    order_item_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("daraz_order_items.id", ondelete="RESTRICT"), nullable=False
    )
    qty_required: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[SourcingStatus] = mapped_column(
        enum_type(SourcingStatus, "sourcing_status"),
        nullable=False,
        default=SourcingStatus.DRAFT,
    )
    product_snapshot: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False, default=dict)
    shortage_context: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False, default=dict)
    notes: Mapped[str | None] = mapped_column(Text)
    chosen_vendor_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("vendors.id", ondelete="RESTRICT")
    )
    chosen_qty: Mapped[int | None] = mapped_column(Integer)
    chosen_unit_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    decision_note: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[str | None] = mapped_column(String(120))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(120), nullable=False)

    responses: Mapped[list["SourcingResponse"]] = relationship(
        back_populates="request", order_by="SourcingResponse.created_at"
    )
    chosen_vendor: Mapped["Vendor | None"] = relationship(foreign_keys=[chosen_vendor_id])


class SourcingResponse(UUIDPrimaryKeyMixin, Base):
    """A quote/availability answer recorded by the admin (never parsed automatically)."""

    __tablename__ = "sourcing_responses"
    __table_args__ = (
        CheckConstraint("available_qty >= 0", name="ck_sourcing_response_qty"),
        CheckConstraint(
            "unit_vendor_price IS NULL OR unit_vendor_price > 0",
            name="ck_sourcing_response_price",
        ),
        Index("ix_sourcing_responses_request", "request_id", "created_at"),
    )

    request_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("sourcing_requests.id", ondelete="RESTRICT"), nullable=False
    )
    vendor_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("vendors.id", ondelete="RESTRICT")
    )
    vendor_label: Mapped[str] = mapped_column(String(160), nullable=False)
    available_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unit_vendor_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    channel: Mapped[SourcingResponseChannel] = mapped_column(
        enum_type(SourcingResponseChannel, "sourcing_response_channel"),
        nullable=False,
        default=SourcingResponseChannel.MANUAL,
    )
    raw_text: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    recorded_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    request: Mapped["SourcingRequest"] = relationship(back_populates="responses")
    vendor: Mapped["Vendor | None"] = relationship(foreign_keys=[vendor_id])


class WhatsAppMessage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Outbox row. Nothing is sent unless an admin approves this exact body hash."""

    __tablename__ = "whatsapp_messages"
    __table_args__ = (
        CheckConstraint(
            "(kind = 'sourcing' AND sourcing_request_id IS NOT NULL) OR "
            "(kind = 'order_dispatch' AND order_id IS NOT NULL AND vendor_id IS NOT NULL)",
            name="ck_whatsapp_message_target",
        ),
        Index(
            "uq_whatsapp_no_duplicate_dispatch",
            "order_id",
            "vendor_id",
            "body_hash",
            unique=True,
            postgresql_where=text(
                "kind = 'order_dispatch' AND status IN ('sending', 'sent', 'unknown')"
            ),
        ),
        Index(
            "uq_whatsapp_no_duplicate_send",
            "sourcing_request_id",
            "body_hash",
            unique=True,
            postgresql_where=text("status IN ('sending', 'sent', 'unknown')"),
        ),
        Index(
            "uq_whatsapp_idempotency",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        Index("ix_whatsapp_status_created", "status", "created_at"),
    )

    kind: Mapped[WhatsAppMessageKind] = mapped_column(
        enum_type(WhatsAppMessageKind, "whatsapp_message_kind"),
        nullable=False,
        default=WhatsAppMessageKind.SOURCING,
    )
    sourcing_request_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("sourcing_requests.id", ondelete="RESTRICT")
    )
    order_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("daraz_orders.id", ondelete="RESTRICT")
    )
    vendor_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("vendors.id", ondelete="RESTRICT")
    )
    allocation_ids: Mapped[list[str]] = mapped_column(JsonType, nullable=False, default=list)
    provider_status: Mapped[str | None] = mapped_column(String(30))
    target_group_jid: Mapped[str | None] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    body_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[WhatsAppMessageStatus] = mapped_column(
        enum_type(WhatsAppMessageStatus, "whatsapp_message_status"),
        nullable=False,
        default=WhatsAppMessageStatus.DRAFT,
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    dry_run: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False)
    approved_by: Mapped[str | None] = mapped_column(String(120))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider_message_id: Mapped[str | None] = mapped_column(String(160))
    error_code: Mapped[str | None] = mapped_column(String(60))
    error_message: Mapped[str | None] = mapped_column(String(300))
