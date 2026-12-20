from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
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
from app.models.base import UUIDPrimaryKeyMixin
from app.models.enums import (
    AllocationKind,
    AllocationReversalType,
    AllocationStatus,
    LedgerEntryType,
)

if TYPE_CHECKING:
    from app.models.vendor import Vendor


class OrderItemAllocation(UUIDPrimaryKeyMixin, Base):
    """An admin-confirmed decision: this much of an order item comes from this stock pool.

    Price, quantity and product details are snapshotted and never rewritten. A wrong
    allocation is *reversed* (status change + linked ledger reversal), not edited.
    """

    __tablename__ = "order_item_allocations"
    __table_args__ = (
        CheckConstraint("qty > 0", name="ck_allocations_qty_positive"),
        CheckConstraint(
            "(is_personal AND payable_amount = 0) OR "
            "(NOT is_personal AND unit_vendor_price IS NOT NULL AND unit_vendor_price > 0 "
            "AND payable_amount = qty * unit_vendor_price)",
            name="ck_allocations_payable_consistent",
        ),
        CheckConstraint(
            "kind <> 'inventory' OR inventory_item_id IS NOT NULL",
            name="ck_allocations_inventory_item_required",
        ),
        Index("ix_allocations_pool", "inventory_item_id", "vendor_id", "status"),
        Index("ix_allocations_order_item", "order_item_id", "status"),
        Index("ix_allocations_order", "order_id"),
        Index(
            "uq_allocations_idempotency",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )

    order_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("daraz_orders.id", ondelete="RESTRICT"), nullable=False
    )
    order_item_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("daraz_order_items.id", ondelete="RESTRICT"), nullable=False
    )
    kind: Mapped[AllocationKind] = mapped_column(
        enum_type(AllocationKind, "allocation_kind"), nullable=False
    )
    inventory_item_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("inventory_items.id", ondelete="RESTRICT")
    )
    inventory_source_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("inventory_sources.id", ondelete="RESTRICT")
    )
    vendor_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("vendors.id", ondelete="RESTRICT"), nullable=False
    )
    is_personal: Mapped[bool] = mapped_column(Boolean, nullable=False)
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_vendor_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    payable_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0")
    )
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="PKR")
    product_snapshot: Mapped[dict[str, Any]] = mapped_column(JsonType, nullable=False, default=dict)
    sourcing_request_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("sourcing_requests.id", ondelete="RESTRICT")
    )
    status: Mapped[AllocationStatus] = mapped_column(
        enum_type(AllocationStatus, "allocation_status"),
        nullable=False,
        default=AllocationStatus.CONFIRMED,
    )
    reversal_type: Mapped[AllocationReversalType | None] = mapped_column(
        enum_type(AllocationReversalType, "allocation_reversal_type")
    )
    reversal_reason: Mapped[str | None] = mapped_column(Text)
    reversed_by: Mapped[str | None] = mapped_column(String(120))
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    vendor: Mapped["Vendor"] = relationship(foreign_keys=[vendor_id])


class LedgerEntry(UUIDPrimaryKeyMixin, Base):
    """Append-only accounting entry. Positive = payable to vendor increases.

    UPDATE and DELETE are rejected by a database trigger; mistakes are fixed with a
    linked REVERSAL (or CORRECTION) entry. Personal (MTF) vendors can never receive entries.
    """

    __tablename__ = "ledger_entries"
    __table_args__ = (
        CheckConstraint("amount <> 0", name="ck_ledger_amount_non_zero"),
        Index("ix_ledger_vendor_effective", "vendor_id", "effective_date", "created_at"),
        Index("ix_ledger_order", "order_id"),
        Index("ix_ledger_allocation", "allocation_id"),
        Index(
            "uq_ledger_reverses_entry",
            "reverses_entry_id",
            unique=True,
            postgresql_where=text("reverses_entry_id IS NOT NULL"),
        ),
        Index(
            "uq_ledger_idempotency",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )

    vendor_id: Mapped[UUID] = mapped_column(
        UuidType, ForeignKey("vendors.id", ondelete="RESTRICT"), nullable=False
    )
    entry_type: Mapped[LedgerEntryType] = mapped_column(
        enum_type(LedgerEntryType, "ledger_entry_type"), nullable=False
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="PKR")
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    reference: Mapped[str | None] = mapped_column(String(120))
    allocation_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("order_item_allocations.id", ondelete="RESTRICT")
    )
    order_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("daraz_orders.id", ondelete="RESTRICT")
    )
    order_item_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("daraz_order_items.id", ondelete="RESTRICT")
    )
    sourcing_request_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("sourcing_requests.id", ondelete="RESTRICT")
    )
    reverses_entry_id: Mapped[UUID | None] = mapped_column(
        UuidType, ForeignKey("ledger_entries.id", ondelete="RESTRICT")
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    created_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    vendor: Mapped["Vendor"] = relationship(foreign_keys=[vendor_id])
