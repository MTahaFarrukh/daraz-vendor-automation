import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)

REDACTED = "[REDACTED]"
SENSITIVE_KEYS = {
    "address",
    "address1",
    "address2",
    "address_billing",
    "address_shipping",
    "access_token",
    "api_internal_token",
    "app_key",
    "app_secret",
    "authorization",
    "authorization_code",
    "billing_address",
    "buyer_name",
    "client_secret",
    "cookie",
    "customer_first_name",
    "customer_last_name",
    "daraz_app_key",
    "daraz_app_secret",
    "daraz_access_token",
    "daraz_refresh_token",
    "email",
    "first_name",
    "last_name",
    "mobile",
    "oauth_code",
    "password",
    "password_hash",
    "phone",
    "phone2",
    "post_code",
    "private_key",
    "refresh_token",
    "secret",
    "session_secret",
    "shipping_address",
    "sign",
    "telephone",
    "token",
    "token_encryption_key",
    "token_encryption_key_previous",
    "whatsapp_internal_token",
    "whatsapp_session_encryption_key",
}
BEARER_PATTERN = re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]+", re.IGNORECASE)
QUERY_SECRET_PATTERN = re.compile(
    r"([?&](?:access_token|refresh_token|app_key|app_secret|sign|token|code|state)=)([^&\s]+)",
    re.IGNORECASE,
)


def redact_value(value: Any, *, depth: int = 0) -> Any:
    if depth > 12:
        return REDACTED
    if isinstance(value, dict):
        return {
            key: REDACTED if _is_sensitive_key(str(key)) else redact_value(item, depth=depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_value(item, depth=depth + 1) for item in value]
    if isinstance(value, tuple):
        return [redact_value(item, depth=depth + 1) for item in value]
    if isinstance(value, str):
        redacted = BEARER_PATTERN.sub(r"\1[REDACTED]", value)
        return QUERY_SECRET_PATTERN.sub(r"\1[REDACTED]", redacted)
    return value


def _is_sensitive_key(key: str) -> bool:
    low = key.lower().strip()
    if low in SENSITIVE_KEYS:
        return True
    return any(marker in low for marker in ("token", "secret", "password", "phone", "email"))


def _redact(value: Any) -> Any:
    return redact_value(value)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": _redact(record.getMessage()),
        }
        request_id = request_id_ctx.get()
        if request_id:
            payload["request_id"] = request_id
        if record.exc_info:
            payload["exception"] = _redact(self.formatException(record.exc_info))
        for key in (
            "event",
            "method",
            "path",
            "status_code",
            "duration_ms",
            "user_id",
            "error_code",
            "error_type",
            "source_file",
            "source_line",
            "sync_stage",
            "sync_run_ref",
        ):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = _redact(value)
        return json.dumps(payload, ensure_ascii=True, default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
    logging.getLogger("uvicorn.access").disabled = True
    logging.getLogger("apscheduler").setLevel(logging.WARNING)
