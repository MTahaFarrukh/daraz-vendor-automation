from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.types import JsonType, UuidType, enum_type
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import (
    ColorExtractionStatus,
    DarazChannelStatus,
    NormalizedOrderStatus,
    OrderIngestSource,
    OrderItemMatchStatus,
    SyncRunStatus,
)


class DarazChannel(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "daraz_channels"

    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    region: Mapped[str] = mapped_column(String(32), nullable=False, default="pk")
    base_url: Mapped[str] = mapped_column(String(255), nullable=False)
    shop_id: Mapped[str | None] = mapped_column(String(120))
    seller_id: Mapped[str | None] = mapped_column(String(120))
    app_key_ref: Mapped[str] = mapped_column(String(120), nullable=False, default="DARAZ_APP_KEY")
    access_token_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    refresh_token_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    token_key_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    refresh_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[DarazChannelStatus] = mapped_column(
        enum_type(DarazChannelStatus, "daraz_channel_status"),
        nullable=False,
        default=DarazChannelStatus.ACTIVE,
    )
    poll_watermark_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_reconciled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sync_run_id: Mapped[UUID | None] = mapped_column(UuidType)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    orders: Mapped[list["DarazOrder"]] = relationship(back_populates="channel")
    sync_runs: Mapped[list["DarazSyncRun"]] = relationship(back_populates="channel")


class DarazOrder(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "daraz_orders"
    __table_args__ = (
        UniqueConstraint(
            "channel_id",
            "platform_order_id",
            name="uq_daraz_orders_channel_platform_id",
        ),
        Index("ix_daraz_orders_normalized_status", "normalized_status"),
        Index("ix_daraz_orders_platform_updated_at", "platform_updated_at"),
        Index("ix_daraz_orders_channel_created_at", "channel_id", "platform_created_at"),
    )

    channel_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("daraz_channels.id", ondelete="RESTRICT"), nullable=False
    )
    platform_order_id: Mapped[str] = mapped_column(String(120), nullable=False)
    order_number: Mapped[str | None] = mapped_column(String(120))
    platform_status: Mapped[str] = mapped_column(String(120), nullable=False)
    normalized_status: Mapped[NormalizedOrderStatus] = mapped_column(
        enum_type(NormalizedOrderStatus, "normalized_order_status"),
        nullable=False,
        default=NormalizedOrderStatus.UNKNOWN,
    )
    platform_statuses: Mapped[list[str]] = mapped_column(JsonType, nullable=False, default=list)
    payment_method: Mapped[str | None] = mapped_column(String(80))
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="PKR")
    total_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    shipping_region: Mapped[str | None] = mapped_column(String(120))
    shipping_city: Mapped[str | None] = mapped_column(String(120))
    platform_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    platform_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    raw_payload: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False, default=dict)
    ingest_source: Mapped[OrderIngestSource] = mapped_column(
        enum_type(OrderIngestSource, "order_ingest_source"),
        nullable=False,
        default=OrderIngestSource.POLL,
    )
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    channel: Mapped["DarazChannel"] = relationship(back_populates="orders")
    items: Mapped[list["DarazOrderItem"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="DarazOrderItem.platform_order_item_id",
    )
    status_history: Mapped[list["OrderStatusHistory"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderStatusHistory.created_at",
    )


class DarazOrderItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "daraz_order_items"
    __table_args__ = (
        UniqueConstraint(
            "channel_id",
            "platform_order_item_id",
            name="uq_daraz_order_items_channel_platform_item_id",
        ),
        CheckConstraint("qty > 0", name="ck_daraz_order_items_qty_positive"),
        Index("ix_daraz_order_items_order_id", "order_id"),
        Index("ix_daraz_order_items_color_status", "color_extraction_status"),
        Index("ix_daraz_order_items_color_normalized", "color_family_normalized"),
    )

    order_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("daraz_orders.id", ondelete="CASCADE"), nullable=False
    )
    channel_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("daraz_channels.id", ondelete="RESTRICT"), nullable=False
    )
    platform_order_item_id: Mapped[str] = mapped_column(String(120), nullable=False)
    platform_item_id: Mapped[str | None] = mapped_column(String(120))
    platform_sku_id: Mapped[str | None] = mapped_column(String(120))
    seller_sku: Mapped[str | None] = mapped_column(String(160))
    title: Mapped[str] = mapped_column(Text, nullable=False)
    variation: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    variation_key: Mapped[str | None] = mapped_column(String(512))
    color_family_raw: Mapped[str | None] = mapped_column(String(160))
    color_family_normalized: Mapped[str | None] = mapped_column(String(160))
    color_extraction_status: Mapped[ColorExtractionStatus] = mapped_column(
        enum_type(ColorExtractionStatus, "color_extraction_status"),
        nullable=False,
        default=ColorExtractionStatus.MISSING,
    )
    qty: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    paid_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    item_status: Mapped[str | None] = mapped_column(String(80))
    match_status: Mapped[OrderItemMatchStatus] = mapped_column(
        enum_type(OrderItemMatchStatus, "order_item_match_status"),
        nullable=False,
        default=OrderItemMatchStatus.UNMATCHED,
    )
    matched_mapping_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("product_mappings.id", ondelete="SET NULL")
    )
    raw_payload: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False, default=dict)

    order: Mapped["DarazOrder"] = relationship(back_populates="items")


class OrderStatusHistory(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "order_status_history"
    __table_args__ = (Index("ix_order_status_history_order_created", "order_id", "created_at"),)

    order_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("daraz_orders.id", ondelete="CASCADE"), nullable=False
    )
    old_status: Mapped[str | None] = mapped_column(String(120))
    new_status: Mapped[str] = mapped_column(String(120), nullable=False)
    old_normalized_status: Mapped[NormalizedOrderStatus | None] = mapped_column(
        enum_type(NormalizedOrderStatus, "old_normalized_order_status")
    )
    new_normalized_status: Mapped[NormalizedOrderStatus] = mapped_column(
        enum_type(NormalizedOrderStatus, "new_normalized_order_status"),
        nullable=False,
    )
    source: Mapped[OrderIngestSource] = mapped_column(
        enum_type(OrderIngestSource, "order_status_history_source"),
        nullable=False,
        default=OrderIngestSource.POLL,
    )
    event_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    order: Mapped["DarazOrder"] = relationship(back_populates="status_history")


class DarazSyncRun(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "daraz_sync_runs"
    __table_args__ = (Index("ix_daraz_sync_runs_channel_started", "channel_id", "started_at"),)

    channel_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("daraz_channels.id", ondelete="RESTRICT"), nullable=False
    )
    job_run_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("job_runs.id", ondelete="SET NULL")
    )
    status: Mapped[SyncRunStatus] = mapped_column(
        enum_type(SyncRunStatus, "daraz_sync_run_status"),
        nullable=False,
        default=SyncRunStatus.RUNNING,
    )
    ingest_source: Mapped[OrderIngestSource] = mapped_column(
        enum_type(OrderIngestSource, "daraz_sync_ingest_source"),
        nullable=False,
        default=OrderIngestSource.POLL,
    )
    triggered_by: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    query_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="update_after")
    window_start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    window_end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    watermark_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    watermark_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    orders_fetched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    orders_created: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    orders_updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_upserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    missing_color_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ambiguous_color_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    quarantined_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(JsonType, nullable=False, default=list)
    error_summary: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    channel: Mapped["DarazChannel"] = relationship(back_populates="sync_runs")


class DarazOAuthState(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "daraz_oauth_states"
    __table_args__ = (Index("ix_daraz_oauth_states_user_expires", "user_id", "expires_at"),)

    state_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    user_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("app_users.id", ondelete="CASCADE"), nullable=False
    )
    channel_code: Mapped[str] = mapped_column(String(64), nullable=False)
    redirect_uri: Mapped[str] = mapped_column(String(500), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
