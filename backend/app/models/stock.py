"""Internal stock reservation / reconciliation records.

The Google Sheet is an *input* (imported quantity). It is never trusted to tell us
whether earlier allocations were already subtracted; only an explicit, audited admin
decision can say so. Sync never touches any table in this module.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UuidType, enum_type
from app.models.base import UUIDPrimaryKeyMixin
from app.models.enums import StockEventType


class StockPoolState(UUIDPrimaryKeyMixin, Base):
    """The sheet quantity the admin has accepted for one (inventory row, owner) pool."""

    __tablename__ = "stock_pool_states"
    __table_args__ = (
        UniqueConstraint("inventory_item_id", "vendor_id", name="uq_stock_pool_state_pool"),
        CheckConstraint("accepted_sheet_qty >= 0", name="ck_stock_pool_accepted_non_negative"),
    )

    inventory_item_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("inventory_items.id", ondelete="RESTRICT"), nullable=False
    )
    vendor_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("vendors.id", ondelete="RESTRICT"), nullable=False
    )
    accepted_sheet_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class StockReconciliationEvent(UUIDPrimaryKeyMixin, Base):
    """Append-only audit record of every reconciliation decision."""

    __tablename__ = "stock_reconciliation_events"
    __table_args__ = (
        Index("ix_stock_events_pool", "inventory_item_id", "vendor_id", "created_at"),
        Index(
            "uq_stock_events_idempotency",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )

    inventory_item_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("inventory_items.id", ondelete="RESTRICT"), nullable=False
    )
    vendor_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("vendors.id", ondelete="RESTRICT"), nullable=False
    )
    event_type: Mapped[StockEventType] = mapped_column(
        enum_type(StockEventType, "stock_event_type"), nullable=False
    )
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    source: Mapped[str] = mapped_column(String(60), nullable=False)
    sheet_source_key: Mapped[str | None] = mapped_column(String(40))
    sheet_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    imported_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_accepted_qty: Mapped[int | None] = mapped_column(Integer)
    new_accepted_qty: Mapped[int | None] = mapped_column(Integer)
    reflected_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    adjustment_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unexplained_difference: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    acknowledged_difference: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    available_before: Mapped[int] = mapped_column(Integer, nullable=False)
    available_after: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class StockReflectedAllocation(UUIDPrimaryKeyMixin, Base):
    """Admin decision: 'the sheet already includes this allocation'. Append-only."""

    __tablename__ = "stock_reflected_allocations"
    __table_args__ = (UniqueConstraint("allocation_id", name="uq_stock_reflected_allocation"),)

    allocation_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("order_item_allocations.id", ondelete="RESTRICT"), nullable=False
    )
    event_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("stock_reconciliation_events.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
