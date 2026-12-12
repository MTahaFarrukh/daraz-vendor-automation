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
