"""Append-only vendor ledger. Positive amount = payable to the vendor increases."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationError
from app.models.enums import LedgerEntryType
from app.models.finance import LedgerEntry
from app.models.vendor import Vendor
from app.services.audit import record_audit

POSITIVE_TYPES = frozenset(
    {
        LedgerEntryType.ALLOCATION_PAYABLE,
        LedgerEntryType.SOURCING_EXPENSE,
        LedgerEntryType.MANUAL_ADDITION,
    }
)
NEGATIVE_TYPES = frozenset(
    {
        LedgerEntryType.PAYMENT,
        LedgerEntryType.SETTLEMENT,
        LedgerEntryType.MANUAL_DEDUCTION,
        LedgerEntryType.CANCELLATION_CREDIT,
        LedgerEntryType.RETURN_CREDIT,
    }
)
EITHER_SIGN_TYPES = frozenset({LedgerEntryType.CORRECTION, LedgerEntryType.REVERSAL})
# Types an admin may post by hand through the UI/API (the rest are system-generated).
MANUAL_TYPES = frozenset(
    {
        LedgerEntryType.MANUAL_ADDITION,
        LedgerEntryType.MANUAL_DEDUCTION,
        LedgerEntryType.PAYMENT,
        LedgerEntryType.SETTLEMENT,
        LedgerEntryType.CORRECTION,
    }
)
ZERO = Decimal("0.00")


def to_money(value: Any) -> Decimal:
    """Strict money parsing: finite, at most two decimals, never silently rounded."""
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValidationError("Amount is not a valid number") from exc
    if not amount.is_finite():
        raise ValidationError("Amount must be a finite number")
    if abs(amount) >= Decimal("1000000000000"):
        raise ValidationError("Amount is too large")
    quantized = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if quantized != amount:
        raise ValidationError("Amount can have at most two decimal places")
    return quantized


def check_sign(entry_type: LedgerEntryType, amount: Decimal) -> None:
    if amount == 0:
        raise ValidationError("Amount cannot be zero")
    if entry_type in POSITIVE_TYPES and amount < 0:
        raise ValidationError(f"{entry_type.value} must be a positive amount")
    if entry_type in NEGATIVE_TYPES and amount > 0:
        raise ValidationError(f"{entry_type.value} must be a negative amount")


async def get_payable_vendor(session: AsyncSession, vendor_id: UUID) -> Vendor:
    vendor = await session.get(Vendor, vendor_id)
    if vendor is None:
        raise NotFoundError("Vendor not found")
    if vendor.is_personal:
        raise ValidationError(
            f"{vendor.name} is personal inventory and can never have vendor payables"
        )
    if not vendor.active:
        raise ValidationError(f"{vendor.name} is inactive")
    return vendor


async def post_entry(
    session: AsyncSession,
    *,
    vendor_id: UUID,
    entry_type: LedgerEntryType,
    amount: Decimal,
    description: str,
    actor: str,
    effective_date: date | None = None,
    reference: str | None = None,
    allocation_id: UUID | None = None,
    order_id: UUID | None = None,
    order_item_id: UUID | None = None,
    sourcing_request_id: UUID | None = None,
    reverses_entry_id: UUID | None = None,
    idempotency_key: str | None = None,
    audit: bool = True,
) -> tuple[LedgerEntry, bool]:
    """Append one entry. Returns (entry, created); created=False on an idempotent replay."""
    amount = to_money(amount)
    check_sign(entry_type, amount)
    description = description.strip()
    if not description:
        raise ValidationError("A description is required")

    def replay(existing: LedgerEntry) -> tuple[LedgerEntry, bool]:
        if (
            existing.vendor_id != vendor_id
            or existing.entry_type != entry_type
            or existing.amount != amount
            or existing.allocation_id != allocation_id
            or existing.reverses_entry_id != reverses_entry_id
            or existing.description != description[:2000]
            or existing.reference != ((reference or "").strip()[:120] or None)
            or (effective_date is not None and existing.effective_date != effective_date)
        ):
            raise ConflictError("This request ID belongs to a different ledger transaction")
        return existing, False

    if idempotency_key:
        existing = await session.scalar(
            select(LedgerEntry).where(LedgerEntry.idempotency_key == idempotency_key)
        )
        if existing is not None:
            return replay(existing)

    await get_payable_vendor(session, vendor_id)
    entry = LedgerEntry(
        vendor_id=vendor_id,
        entry_type=entry_type,
        amount=amount,
        effective_date=effective_date or datetime.now(UTC).date(),
        description=description[:2000],
        reference=(reference or "").strip()[:120] or None,
        allocation_id=allocation_id,
        order_id=order_id,
        order_item_id=order_item_id,
        sourcing_request_id=sourcing_request_id,
        reverses_entry_id=reverses_entry_id,
        idempotency_key=idempotency_key,
        created_by=actor,
    )
    try:
        async with session.begin_nested():
            session.add(entry)
            await session.flush()
    except IntegrityError as exc:
        if idempotency_key:
            existing = await session.scalar(
                select(LedgerEntry).where(LedgerEntry.idempotency_key == idempotency_key)
            )
            if existing is not None:
                return replay(existing)
        if reverses_entry_id is not None:
            raise ConflictError("This ledger entry has already been reversed") from exc
        raise ConflictError("The ledger entry could not be recorded") from exc
    if audit:
        record_audit(
            session,
            action=f"ledger.{entry_type.value}",
            entity_type="ledger_entry",
            entity_id=str(entry.id),
            actor=actor,
            after_state={
                "vendor_id": str(vendor_id),
                "amount": str(amount),
                "entry_type": entry_type.value,
                "order_id": str(order_id) if order_id else None,
            },
        )
    return entry, True


async def reverse_entry(
    session: AsyncSession,
    entry_id: UUID,
    *,
    actor: str,
    reason: str,
    entry_type: LedgerEntryType = LedgerEntryType.REVERSAL,
    idempotency_key: str | None = None,
) -> tuple[LedgerEntry, bool]:
    """Undo an entry by appending its exact opposite, linked to the original."""
    reason = reason.strip()
    if not reason:
        raise ValidationError("A reason is required to reverse an entry")
    original = await session.scalar(
        select(LedgerEntry).where(LedgerEntry.id == entry_id).with_for_update()
    )
    if original is None:
        raise NotFoundError("Ledger entry not found")
    if original.entry_type is LedgerEntryType.REVERSAL or original.reverses_entry_id:
        raise ConflictError("A reversal cannot itself be reversed; post a correction entry instead")
    already = await session.scalar(
        select(LedgerEntry.id).where(LedgerEntry.reverses_entry_id == original.id)
    )
    if already is not None:
        raise ConflictError("This ledger entry has already been reversed")
    return await post_entry(
        session,
        vendor_id=original.vendor_id,
        entry_type=entry_type,
        amount=-original.amount,
        description=f"Reversal of {original.entry_type.value}: {reason}",
        actor=actor,
        effective_date=datetime.now(UTC).date(),
        allocation_id=original.allocation_id,
        order_id=original.order_id,
        order_item_id=original.order_item_id,
        sourcing_request_id=original.sourcing_request_id,
        reverses_entry_id=original.id,
        idempotency_key=idempotency_key,
    )


@dataclass
class VendorBalance:
    vendor_id: UUID
    code: str
    name: str
    is_personal: bool
    active: bool
    payable_total: Decimal  # all positive entries (what accrued)
    paid_total: Decimal  # payments + settlements (as a positive number)
    adjustments_total: Decimal  # everything else, signed
    balance: Decimal  # SUM(amount): what we still owe the vendor
    entry_count: int
    last_entry_at: datetime | None


async def vendor_balances(session: AsyncSession) -> list[VendorBalance]:
    vendors = (
        await session.scalars(select(Vendor).order_by(Vendor.is_personal, Vendor.code))
    ).all()
    paid_types = (LedgerEntryType.PAYMENT, LedgerEntryType.SETTLEMENT)
    accrual_types = (LedgerEntryType.ALLOCATION_PAYABLE, LedgerEntryType.SOURCING_EXPENSE)
    rows = await session.execute(
        select(
            LedgerEntry.vendor_id,
            func.coalesce(func.sum(LedgerEntry.amount), 0),
            func.coalesce(
                func.sum(LedgerEntry.amount).filter(LedgerEntry.entry_type.in_(accrual_types)), 0
            ),
            func.coalesce(
                func.sum(LedgerEntry.amount).filter(LedgerEntry.entry_type.in_(paid_types)), 0
            ),
            func.count(LedgerEntry.id),
            func.max(LedgerEntry.created_at),
        ).group_by(LedgerEntry.vendor_id)
    )
    agg = {r[0]: r for r in rows}
    result: list[VendorBalance] = []
    for vendor in vendors:
        row = agg.get(vendor.id)
        balance = Decimal(row[1]) if row else ZERO
        accrued = Decimal(row[2]) if row else ZERO
        paid = -Decimal(row[3]) if row else ZERO
        result.append(
            VendorBalance(
                vendor_id=vendor.id,
                code=vendor.code,
                name=vendor.name,
                is_personal=vendor.is_personal,
                active=vendor.active,
                payable_total=accrued,
                paid_total=paid,
                adjustments_total=balance - accrued + paid,
                balance=balance,
                entry_count=int(row[4]) if row else 0,
                last_entry_at=row[5] if row else None,
            )
        )
    return result
