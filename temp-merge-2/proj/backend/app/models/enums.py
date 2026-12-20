from enum import StrEnum


class VendorCode(StrEnum):
    SARLZ = "SARLZ"
    EVO = "EVO"
    MTF = "MTF"


class SourceKey(StrEnum):
    SARLZ = "sarlz"
    EVO_MTF = "evo_mtf"


class IdentityStatus(StrEnum):
    NORMAL = "normal"
    DUPLICATE_UNRESOLVED = "duplicate_unresolved"
    REVIEW_REQUIRED = "review_required"


class TotalQuantityValidation(StrEnum):
    NOT_APPLICABLE = "not_applicable"
    OK = "ok"
    MISMATCH = "mismatch"
    MISSING = "missing"


class SyncRunStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class UserRole(StrEnum):
    ADMIN = "admin"


class JobRunStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class DarazChannelStatus(StrEnum):
    ACTIVE = "active"
    TOKEN_EXPIRED = "token_expired"
    DISABLED = "disabled"
    ERROR = "error"


class NormalizedOrderStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"
    RETURNED = "returned"
    UNKNOWN = "unknown"


class OrderIngestSource(StrEnum):
    POLL = "poll"
    RECONCILE = "reconcile"
    MANUAL = "manual"


class ColorExtractionStatus(StrEnum):
    PRESENT = "present"
    MISSING = "missing"
    AMBIGUOUS = "ambiguous"


class ColorMatchMode(StrEnum):
    EXACT = "exact"
    INVENTORY_COLOR_NOT_LISTED = "inventory_color_not_listed"
    MANUAL_OVERRIDE = "manual_override"


class MappingSource(StrEnum):
    MANUAL_CONFIRMATION = "manual_confirmation"
    KEYWORD_RULE = "keyword_rule"
    AI_SUGGESTION = "ai_suggestion"
    SEEDED = "seeded"


class MappingStatus(StrEnum):
    PROPOSED = "proposed"
    CONFIRMED = "confirmed"
    CONFLICT = "conflict"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


class MatchingReviewReason(StrEnum):
    NO_MATCH = "no_match"
    LOW_CONFIDENCE = "low_confidence"
    MAPPING_CONFLICT = "mapping_conflict"
    VARIATION_AMBIGUOUS = "variation_ambiguous"
    MISSING_COLOR = "missing_color"
    UNKNOWN_COLOR = "unknown_color"
    COLOR_AMBIGUOUS = "color_ambiguous"
    COLOR_CONFLICT = "color_conflict"
    MISSING_RATE = "missing_rate"
    AI_UNCERTAIN = "ai_uncertain"
    SOURCE_UNSPECIFIED = "source_unspecified"


class MatchingReviewStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class OrderItemMatchStatus(StrEnum):
    UNMATCHED = "unmatched"
    MATCHED_CONFIRMED = "matched_confirmed"
    NEEDS_REVIEW = "needs_review"
    RESOLVED_MANUAL_ONLY = "resolved_manual_only"
    DISMISSED = "dismissed"


class AllocationKind(StrEnum):
    INVENTORY = "inventory"  # fulfilled from a synced inventory row
    SOURCED = "sourced"  # fulfilled by manually sourcing from a chosen vendor


class AllocationStatus(StrEnum):
    CONFIRMED = "confirmed"
    REVERSED = "reversed"


class AllocationReversalType(StrEnum):
    ADMIN_CORRECTION = "admin_correction"
    CANCELLATION = "cancellation"
    RETURN = "return"


class LedgerEntryType(StrEnum):
    ALLOCATION_PAYABLE = "allocation_payable"  # +  we owe the vendor
    SOURCING_EXPENSE = "sourcing_expense"  # +  we owe the vendor (manual sourcing)
    MANUAL_ADDITION = "manual_addition"  # +  admin adds to hisaab
    PAYMENT = "payment"  # -  we paid the vendor
    SETTLEMENT = "settlement"  # -  payment that closes a period
    MANUAL_DEDUCTION = "manual_deduction"  # -  admin removes from hisaab
    CANCELLATION_CREDIT = "cancellation_credit"  # -  order cancelled
    RETURN_CREDIT = "return_credit"  # -  order returned
    CORRECTION = "correction"  # +/- explicit correction
    REVERSAL = "reversal"  # +/- exact opposite of a linked entry


class SourcingStatus(StrEnum):
    DRAFT = "draft"
    AWAITING_RESPONSE = "awaiting_response"
    QUOTED = "quoted"
    DECIDED = "decided"
    CANCELLED = "cancelled"


class SourcingResponseChannel(StrEnum):
    MANUAL = "manual"
    WHATSAPP = "whatsapp"


class WhatsAppMessageStatus(StrEnum):
    DRAFT = "draft"  # rendered, not approved
    APPROVED = "approved"  # admin approved the exact body hash
    SENDING = "sending"  # claimed by a single sender
    SENT = "sent"  # provider confirmed
    DRY_RUN = "dry_run"  # approved while dry-run is on; nothing was sent
    FAILED = "failed"  # provider definitively rejected / not delivered
    UNKNOWN = "unknown"  # outcome unknown (timeout); needs manual verification
    CANCELLED = "cancelled"


class StockEventType(StrEnum):
    INITIAL_BASELINE = "initial_baseline"  # system: first time a pool is tracked
    ACCEPT_SHEET = "accept_sheet"  # admin accepted the imported sheet quantity
    MANUAL_ADJUSTMENT = "manual_adjustment"  # admin added/removed stock by hand


class WhatsAppMessageKind(StrEnum):
    SOURCING = "sourcing"  # ask the group for stock for a sourcing request
    ORDER_DISPATCH = "order_dispatch"  # tell a vendor which order items to prepare
