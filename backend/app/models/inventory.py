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
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.types import JsonType, StringArrayType, UuidType, enum_type
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin
from app.models.enums import IdentityStatus, SyncRunStatus, TotalQuantityValidation

if TYPE_CHECKING:
    from app.models.vendor import Vendor


class InventorySource(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "inventory_sources"
    __table_args__ = (CheckConstraint("read_only = true", name="ck_inventory_sources_read_only"),)

    key: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    spreadsheet_id_env_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    tab_name: Mapped[str] = mapped_column(String(120), nullable=False)
    header_detection: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False)
    column_map: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False)
    category_headings: Mapped[list[str]] = mapped_column(JsonType, nullable=False)
    default_owner_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("vendors.id", ondelete="RESTRICT")
    )
    read_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    schema_signature: Mapped[str | None] = mapped_column(String(128))
    last_sync_run_id: Mapped[UUID | None] = mapped_column(UuidType)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    default_owner: Mapped["Vendor | None"] = relationship(
        back_populates="default_sources", foreign_keys=[default_owner_id]
    )
    items: Mapped[list["InventoryItem"]] = relationship(back_populates="source")
    sync_runs: Mapped[list["InventorySyncRun"]] = relationship(back_populates="source")


class InventoryItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "inventory_items"
    __table_args__ = (
        UniqueConstraint("source_id", "external_key", name="uq_inventory_items_source_external"),
        Index(
            "ix_inventory_items_source_fingerprint", "source_id", "identity_fingerprint"
        ),
        Index("ix_inventory_items_source_active", "source_id", "active"),
    )

    source_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("inventory_sources.id", ondelete="RESTRICT"), nullable=False
    )
    external_key: Mapped[str] = mapped_column(String(180), nullable=False)
    identity_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    identity_status: Mapped[IdentityStatus] = mapped_column(
        enum_type(IdentityStatus, "identity_status"),
        nullable=False,
        default=IdentityStatus.NORMAL,
    )
    source_row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_name: Mapped[str] = mapped_column(Text, nullable=False)
    external_sku: Mapped[str | None] = mapped_column(String(120))
    variation_text_raw: Mapped[str | None] = mapped_column(Text)
    variation_text_normalized: Mapped[str | None] = mapped_column(Text)
    parsed_variations: Mapped[list[dict[str, Any]]] = mapped_column(
        JsonType, nullable=False, default=list
    )
    color_values_raw: Mapped[list[str]] = mapped_column(
        StringArrayType, nullable=False, default=list
    )
    color_values_normalized: Mapped[list[str]] = mapped_column(
        StringArrayType, nullable=False, default=list
    )
    category_path: Mapped[str | None] = mapped_column(String(255))
    owner_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("vendors.id", ondelete="RESTRICT")
    )
    purchase_rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="PKR")
    reported_total_quantity: Mapped[int | None] = mapped_column(Integer)
    total_quantity_validation: Mapped[TotalQuantityValidation] = mapped_column(
        enum_type(TotalQuantityValidation, "total_quantity_validation"),
        nullable=False,
        default=TotalQuantityValidation.NOT_APPLICABLE,
    )
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    raw_row: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False)
    first_seen_sync_run_id: Mapped[UUID | None] = mapped_column(UuidType)
    last_seen_sync_run_id: Mapped[UUID | None] = mapped_column(UuidType)
    last_synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    source: Mapped["InventorySource"] = relationship(back_populates="items")
    owner: Mapped["Vendor | None"] = relationship(
        back_populates="inventory_items", foreign_keys=[owner_id]
    )
    stock_levels: Mapped[list["InventoryStockLevel"]] = relationship(
        back_populates="item",
        cascade="all, delete-orphan",
        order_by="InventoryStockLevel.column_key",
    )
    aliases: Mapped[list["InventoryAlias"]] = relationship(
        back_populates="item", cascade="all, delete-orphan"
    )

    @property
    def rate_available(self) -> bool:
        return self.purchase_rate is not None

    @property
    def payable_eligible(self) -> bool:
        return (
            self.active
            and self.identity_status is IdentityStatus.NORMAL
            and self.purchase_rate is not None
        )


class InventoryStockLevel(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "inventory_stock_levels"
    __table_args__ = (
        UniqueConstraint(
            "inventory_item_id", "column_key", name="uq_inventory_stock_item_column"
        ),
        CheckConstraint("qty >= 0", name="ck_inventory_stock_qty_non_negative"),
    )

    inventory_item_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("inventory_items.id", ondelete="CASCADE"), nullable=False
    )
    column_key: Mapped[str] = mapped_column(String(120), nullable=False)
    owner_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("vendors.id", ondelete="RESTRICT"), nullable=False
    )
    qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sync_run_id: Mapped[UUID | None] = mapped_column(UuidType)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    item: Mapped["InventoryItem"] = relationship(back_populates="stock_levels")
    owner: Mapped["Vendor"] = relationship(foreign_keys=[owner_id])


class InventoryAlias(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "inventory_aliases"
    __table_args__ = (
        UniqueConstraint(
            "inventory_item_id", "normalized_alias", name="uq_inventory_alias_item_normalized"
        ),
    )

    inventory_item_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("inventory_items.id", ondelete="CASCADE"), nullable=False
    )
    alias: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_alias: Mapped[str] = mapped_column(String(255), nullable=False)
    weight: Mapped[Decimal] = mapped_column(Numeric(3, 2), nullable=False, default=Decimal("1.00"))
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    item: Mapped["InventoryItem"] = relationship(back_populates="aliases")


class InventorySyncRun(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "inventory_sync_runs"

    source_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("inventory_sources.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[SyncRunStatus] = mapped_column(
        enum_type(SyncRunStatus, "sync_run_status"),
        nullable=False,
        default=SyncRunStatus.RUNNING,
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rows_read: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_created: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    items_deactivated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    category_rows_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    header_signature: Mapped[str | None] = mapped_column(String(128))
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(JsonType, nullable=False, default=list)
    error_summary: Mapped[str | None] = mapped_column(Text)

    source: Mapped["InventorySource"] = relationship(back_populates="sync_runs")
