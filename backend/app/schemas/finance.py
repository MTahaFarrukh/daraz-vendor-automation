from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import AllocationReversalType, LedgerEntryType, SourcingResponseChannel

Money = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
ShortText = Annotated[str, Field(min_length=1, max_length=2000)]
OptText = Annotated[str | None, Field(default=None, max_length=2000)]
RequestKey = Annotated[str | None, Field(default=None, min_length=8, max_length=64)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AllocationCreate(Strict):
    order_item_id: UUID
    inventory_item_id: UUID
    vendor_id: UUID
    qty: Annotated[int, Field(ge=1, le=100000)]
    note: OptText = None
    client_request_id: RequestKey = None


class ConfirmMatchRequest(Strict):
    order_item_id: UUID
    inventory_item_id: UUID


class AllocationReverse(Strict):
    reversal_type: AllocationReversalType
    reason: ShortText


class VendorCreate(Strict):
    name: Annotated[str, Field(min_length=2, max_length=120)]
    notes: OptText = None


class VendorUpdate(Strict):
    name: Annotated[str | None, Field(default=None, min_length=2, max_length=120)] = None
    active: bool | None = None
    notes: OptText = None


ManualType = Literal["manual_addition", "manual_deduction", "payment", "settlement", "correction"]


class ManualLedgerEntry(Strict):
    vendor_id: UUID
    entry_type: ManualType
    amount: Money  # always a positive magnitude; the sign comes from the entry type
    direction: Literal["increase", "decrease"] | None = None  # corrections only
    description: ShortText
    effective_date: date | None = None
    reference: Annotated[str | None, Field(default=None, max_length=120)] = None
    client_request_id: RequestKey = None


class LedgerReverse(Strict):
    reason: ShortText


class SourcingCreate(Strict):
    order_item_id: UUID
    qty_required: Annotated[int, Field(ge=1, le=100000)]
    notes: Annotated[str | None, Field(default=None, max_length=500)] = None


class SourcingResponseCreate(Strict):
    vendor_id: UUID | None = None
    vendor_label: Annotated[str | None, Field(default=None, max_length=160)] = None
    available_qty: Annotated[int, Field(ge=0, le=100000)]
    unit_vendor_price: Annotated[
        Decimal | None, Field(default=None, gt=0, max_digits=14, decimal_places=2)
    ] = None
    channel: SourcingResponseChannel = SourcingResponseChannel.MANUAL
    raw_text: Annotated[str | None, Field(default=None, max_length=4000)] = None
    note: OptText = None


class SourcingDecision(Strict):
    vendor_id: UUID
    qty: Annotated[int, Field(ge=1, le=100000)]
    unit_vendor_price: Money
    note: OptText = None


class SourcingCancel(Strict):
    reason: ShortText


class DraftCreate(Strict):
    client_request_id: RequestKey = None


class SendApproval(Strict):
    expected_body_hash: Annotated[str, Field(min_length=64, max_length=64)]
    confirm: bool


class ResolveMessage(Strict):
    outcome: Literal["sent", "not_sent"]


__all__ = [n for n in dir() if not n.startswith("_")]
_ = LedgerEntryType


class ReconcileConfirm(Strict):
    inventory_item_id: UUID
    vendor_id: UUID
    # The sheet quantity the admin saw. Rejected if a sync changed it meanwhile.
    expected_imported_qty: Annotated[int, Field(ge=0)]
    accept_imported: bool
    reflected_allocation_ids: Annotated[list[UUID], Field(max_length=200)] = []
    acknowledge_difference: bool = False
    note: Annotated[str | None, Field(default=None, max_length=1000)] = None
    client_request_id: RequestKey = None


class StockAdjustment(Strict):
    inventory_item_id: UUID
    vendor_id: UUID
    qty: Annotated[int, Field(ge=-100000, le=100000)]
    note: Annotated[str, Field(min_length=3, max_length=1000)]
    client_request_id: RequestKey = None


class GroupSelect(Strict):
    jid: Annotated[str, Field(min_length=8, max_length=80)]
    name: Annotated[str | None, Field(default=None, max_length=120)] = None


class DispatchDraft(Strict):
    # Hash of the preview the admin saw: the draft is refused if the order changed since.
    expected_body_hash: Annotated[str | None, Field(default=None, min_length=64, max_length=64)] = (
        None
    )
    client_request_id: RequestKey = None
