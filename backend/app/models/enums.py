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
