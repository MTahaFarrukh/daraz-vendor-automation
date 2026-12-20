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
from app.db.types import JsonType, StringArrayType, UuidType, enum_type
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import (
    ColorMatchMode,
    MappingSource,
    MappingStatus,
    MatchingReviewReason,
    MatchingReviewStatus,
)

if TYPE_CHECKING:
    from app.models.daraz import DarazChannel, DarazOrderItem
    from app.models.inventory import InventoryItem, InventorySource
    from app.models.vendor import Vendor


class ProductMapping(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "product_mappings"
    __table_args__ = (
        Index(
            "uq_product_mappings_confirmed_source_identity",
            "channel_id",
            "inventory_source_id",
            "identity_key",
            unique=True,
            postgresql_where=text("status = 'confirmed'"),
            sqlite_where=text("status = 'confirmed'"),
        ),
        Index("ix_product_mappings_inventory_item", "inventory_item_id"),
        Index("ix_product_mappings_color_norm", "color_family_normalized"),
        Index("ix_product_mappings_status", "status"),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1", name="ck_product_mappings_confidence"
        ),
        CheckConstraint("version >= 1", name="ck_product_mappings_version"),
    )

    channel_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("daraz_channels.id", ondelete="RESTRICT"), nullable=False
    )
    identity_key: Mapped[str] = mapped_column(String(600), nullable=False)
    daraz_title: Mapped[str] = mapped_column(Text, nullable=False)
    title_normalized: Mapped[str] = mapped_column(Text, nullable=False)
    daraz_sku: Mapped[str | None] = mapped_column(String(160))
    color_family_raw: Mapped[str] = mapped_column(String(160), nullable=False)
    color_family_normalized: Mapped[str] = mapped_column(String(160), nullable=False)
    variation_key: Mapped[str] = mapped_column(String(512), nullable=False)
    variation_label: Mapped[str | None] = mapped_column(Text)
    inventory_item_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("inventory_items.id", ondelete="RESTRICT"), nullable=False
    )
    inventory_source_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("inventory_sources.id", ondelete="RESTRICT"), nullable=False
    )
    owner_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("vendors.id", ondelete="RESTRICT")
    )
    is_personal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    inventory_color_raw: Mapped[str | None] = mapped_column(String(160))
    inventory_color_normalized: Mapped[str | None] = mapped_column(String(160))
    color_match_mode: Mapped[ColorMatchMode] = mapped_column(
        enum_type(ColorMatchMode, "color_match_mode"),
        nullable=False,
        default=ColorMatchMode.EXACT,
    )
    inventory_variation_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JsonType, nullable=False, default=dict
    )
    keywords: Mapped[list[str]] = mapped_column(StringArrayType, nullable=False, default=list)
    aliases: Mapped[list[str]] = mapped_column(StringArrayType, nullable=False, default=list)
    confidence: Mapped[Decimal] = mapped_column(
        Numeric(4, 3), nullable=False, default=Decimal("1.000")
    )
    confidence_breakdown: Mapped[dict[str, Any]] = mapped_column(
        JsonType, nullable=False, default=dict
    )
    source: Mapped[MappingSource] = mapped_column(
        enum_type(MappingSource, "mapping_source"),
        nullable=False,
        default=MappingSource.MANUAL_CONFIRMATION,
    )
    status: Mapped[MappingStatus] = mapped_column(
        enum_type(MappingStatus, "mapping_status"),
        nullable=False,
        default=MappingStatus.PROPOSED,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    supersedes_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("product_mappings.id", ondelete="SET NULL")
    )
    superseded_by_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("product_mappings.id", ondelete="SET NULL")
    )
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    confirmed_by: Mapped[str | None] = mapped_column(String(120))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    use_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    channel: Mapped["DarazChannel"] = relationship(foreign_keys=[channel_id])
    inventory_item: Mapped["InventoryItem"] = relationship(foreign_keys=[inventory_item_id])
    inventory_source: Mapped["InventorySource"] = relationship(foreign_keys=[inventory_source_id])
    owner: Mapped["Vendor | None"] = relationship(foreign_keys=[owner_id])
    audit_logs: Mapped[list["MappingAuditLog"]] = relationship(
        back_populates="mapping",
        cascade="all, delete-orphan",
        order_by="MappingAuditLog.created_at",
    )


class MappingAuditLog(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "mapping_audit_logs"
    __table_args__ = (Index("ix_mapping_audit_logs_mapping_created", "mapping_id", "created_at"),)

    mapping_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("product_mappings.id", ondelete="CASCADE"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False, default="user")
    actor_id: Mapped[str] = mapped_column(String(120), nullable=False)
    before_state: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    after_state: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    mapping: Mapped["ProductMapping"] = relationship(back_populates="audit_logs")


class SourceSelectionLearning(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "source_selection_learning"
    __table_args__ = (
        Index(
            "ix_source_selection_learning_identity_source",
            "channel_id",
            "identity_key",
            "inventory_source_id",
        ),
    )

    channel_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("daraz_channels.id", ondelete="RESTRICT"), nullable=False
    )
    identity_key: Mapped[str] = mapped_column(String(600), nullable=False)
    inventory_source_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("inventory_sources.id", ondelete="RESTRICT"), nullable=False
    )
    inventory_item_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("inventory_items.id", ondelete="RESTRICT"), nullable=False
    )
    mapping_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("product_mappings.id", ondelete="SET NULL")
    )
    order_item_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("daraz_order_items.id", ondelete="SET NULL")
    )
    suggested_source_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("inventory_sources.id", ondelete="SET NULL")
    )
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    selected_by: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class MatchingReview(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "matching_reviews"
    __table_args__ = (
        Index(
            "uq_matching_reviews_open_item",
            "order_item_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
            sqlite_where=text("status = 'open'"),
        ),
        Index("ix_matching_reviews_status_created", "status", "created_at"),
    )

    order_item_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("daraz_order_items.id", ondelete="CASCADE"), nullable=False
    )
    reason: Mapped[MatchingReviewReason] = mapped_column(
        enum_type(MatchingReviewReason, "matching_review_reason"),
        nullable=False,
    )
    candidate_snapshot: Mapped[list[dict[str, Any]]] = mapped_column(
        JsonType, nullable=False, default=list
    )
    status: Mapped[MatchingReviewStatus] = mapped_column(
        enum_type(MatchingReviewStatus, "matching_review_status"),
        nullable=False,
        default=MatchingReviewStatus.OPEN,
    )
    resolution_mapping_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("product_mappings.id", ondelete="SET NULL")
    )
    resolved_by: Mapped[str | None] = mapped_column(String(120))
    resolution_notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    order_item: Mapped["DarazOrderItem"] = relationship(foreign_keys=[order_item_id])
    resolution_mapping: Mapped["ProductMapping | None"] = relationship(
        foreign_keys=[resolution_mapping_id]
    )
