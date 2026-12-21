import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.core.errors import ValidationError
from app.core.logging import redact_value
from app.models.enums import ColorExtractionStatus, NormalizedOrderStatus

WHITESPACE_RE = re.compile(r"\s+")
SEGMENT_SPLIT_RE = re.compile(r"[\n;|]+|,\s*(?=[^,:=]+[:=])")

ORDER_PII_KEYS = {
    "address",
    "address1",
    "address2",
    "address3",
    "address4",
    "address5",
    "address_billing",
    "billing_address",
    "buyer_name",
    "customer_email",
    "customer_first_name",
    "customer_last_name",
    "email",
    "first_name",
    "last_name",
    "mobile",
    "national_registration_number",
    "phone",
    "phone2",
    "post_code",
    "tax_code",
    "telephone",
}

_PENDING_TOKENS = frozenset({"unpaid", "pending", "pending_payment", "payment_pending", "topack"})
_PROCESSING_TOKENS = frozenset(
    {"processing", "packed", "repacked", "ready_to_ship", "ready to ship", "rts", "toship"}
)
_SHIPPED_TOKENS = frozenset({"shipped", "shipping", "in_transit", "in transit"})
_DELIVERED_TOKENS = frozenset({"delivered", "confirmed", "completed"})
_CANCELLED_TOKENS = frozenset({"canceled", "cancelled", "cancel"})
_RETURNED_TOKENS = frozenset(
    {"returned", "returned_to_seller", "return", "failed", "failed_delivery", "lost", "damaged"}
)

ORDER_SYNC_STATUS_API_FILTERS = {
    "ready_to_ship": NormalizedOrderStatus.PROCESSING,
    "topack": NormalizedOrderStatus.PENDING,
}
WHITELIST_ONLY_ORDER_SYNC_STATUSES = frozenset({"topack"})

NON_TERMINAL_ORDER_STATUSES = (
    NormalizedOrderStatus.PENDING,
    NormalizedOrderStatus.PROCESSING,
    NormalizedOrderStatus.SHIPPED,
    NormalizedOrderStatus.UNKNOWN,
)


def normalize_color_family(value: str) -> str:
    """Surface-only normalization for Color Family: NFKC, trim, collapse spaces, lowercase."""
    text = unicodedata.normalize("NFKC", value)
    return WHITESPACE_RE.sub(" ", text).strip().casefold()


def _normalize_attr_key(key: str) -> str:
    text = unicodedata.normalize("NFKC", key)
    return WHITESPACE_RE.sub(" ", text).strip().casefold()


def parse_utc_datetime(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def parse_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None


def parse_positive_qty(value: Any, default: int = 1) -> int:
    if value is None or value == "":
        return default
    try:
        parsed = int(str(value).strip())
    except ValueError:
        return default
    return parsed if parsed > 0 else default


def extract_shipping_location(order: dict[str, Any]) -> tuple[str | None, str | None]:
    shipping = order.get("address_shipping")
    if not isinstance(shipping, dict):
        return None, None
    city_raw = shipping.get("city")
    region_raw = shipping.get("region") or shipping.get("state")
    city = str(city_raw).strip()[:120] if city_raw is not None and str(city_raw).strip() else None
    region = (
        str(region_raw).strip()[:120]
        if region_raw is not None and str(region_raw).strip()
        else None
    )
    return region, city


def sanitize_daraz_payload(payload: Any, *, depth: int = 0) -> Any:
    """Recursively scrub customer PII and secrets from raw Daraz payloads."""
    if depth > 12:
        return "[TRUNCATED]"
    if isinstance(payload, dict):
        cleaned: dict[str, Any] = {}
        for key, value in payload.items():
            key_str = str(key)
            low = key_str.lower().strip()
            if low in {"address_shipping", "shipping_address"} and isinstance(value, dict):
                city = value.get("city")
                region = value.get("region") or value.get("state")
                country = value.get("country")
                cleaned[key_str] = {
                    k: v
                    for k, v in {
                        "city": str(city).strip()
                        if city is not None and str(city).strip()
                        else None,
                        "region": (
                            str(region).strip()
                            if region is not None and str(region).strip()
                            else None
                        ),
                        "country": (
                            str(country).strip()
                            if country is not None and str(country).strip()
                            else None
                        ),
                    }.items()
                    if v is not None
                }
                continue
            if low in ORDER_PII_KEYS:
                continue
            cleaned_val = sanitize_daraz_payload(value, depth=depth + 1)
            cleaned[key_str] = (
                redact_value({key_str: cleaned_val})[key_str]
                if not isinstance(cleaned_val, dict | list)
                else cleaned_val
            )
        return cleaned
    if isinstance(payload, list):
        return [sanitize_daraz_payload(item, depth=depth + 1) for item in payload]
    return redact_value(payload)


def extract_status_list(order: dict[str, Any]) -> list[str]:
    raw = order.get("statuses")
    if raw is None:
        raw = order.get("status")
    if raw is None:
        return []
    if isinstance(raw, str):
        stripped = raw.strip()
        return [stripped] if stripped else []
    if isinstance(raw, list | tuple | set):
        return [str(entry).strip() for entry in raw if entry is not None and str(entry).strip()]
    stripped = str(raw).strip()
    return [stripped] if stripped else []


def _classify_status_token(token: str) -> NormalizedOrderStatus:
    norm = token.strip().lower()
    compact = norm.replace("-", "_").replace(" ", "_")
    if norm in _PENDING_TOKENS or compact in _PENDING_TOKENS:
        return NormalizedOrderStatus.PENDING
    if norm in _PROCESSING_TOKENS or compact in _PROCESSING_TOKENS:
        return NormalizedOrderStatus.PROCESSING
    if norm in _SHIPPED_TOKENS or compact in _SHIPPED_TOKENS:
        return NormalizedOrderStatus.SHIPPED
    if norm in _DELIVERED_TOKENS or compact in _DELIVERED_TOKENS:
        return NormalizedOrderStatus.DELIVERED
    if norm in _CANCELLED_TOKENS or compact in _CANCELLED_TOKENS:
        return NormalizedOrderStatus.CANCELLED
    if norm in _RETURNED_TOKENS or compact in _RETURNED_TOKENS:
        return NormalizedOrderStatus.RETURNED
    return NormalizedOrderStatus.UNKNOWN


def normalize_order_status(statuses: list[str]) -> NormalizedOrderStatus:
    """Map a uniform Daraz status set; mixed status classes are ambiguous."""
    if not statuses:
        return NormalizedOrderStatus.UNKNOWN
    mapped = {_classify_status_token(token) for token in statuses}
    if len(mapped) != 1:
        return NormalizedOrderStatus.UNKNOWN
    return next(iter(mapped))


def get_order_sync_api_filters(*, whitelist_statuses_enabled: bool = False) -> tuple[str, ...]:
    return tuple(
        status
        for status in ORDER_SYNC_STATUS_API_FILTERS
        if whitelist_statuses_enabled or status not in WHITELIST_ONLY_ORDER_SYNC_STATUSES
    )


def get_order_sync_allowed_statuses(
    *, whitelist_statuses_enabled: bool = False
) -> frozenset[NormalizedOrderStatus]:
    return frozenset(
        normalized_status
        for api_status, normalized_status in ORDER_SYNC_STATUS_API_FILTERS.items()
        if whitelist_statuses_enabled or api_status not in WHITELIST_ONLY_ORDER_SYNC_STATUSES
    )


def is_order_sync_status_allowed(
    order: dict[str, Any],
    *,
    whitelist_statuses_enabled: bool = False,
) -> bool:
    statuses = extract_status_list(order)
    if not statuses:
        return False

    allowed_api_statuses = frozenset(
        get_order_sync_api_filters(whitelist_statuses_enabled=whitelist_statuses_enabled)
    )
    normalized_statuses = {normalize_order_status([status]) for status in statuses}
    return (
        len(normalized_statuses) == 1
        and all(status.casefold() in allowed_api_statuses for status in statuses)
        and next(iter(normalized_statuses))
        in get_order_sync_allowed_statuses(whitelist_statuses_enabled=whitelist_statuses_enabled)
    )


@dataclass(frozen=True)
class ExtractedVariation:
    variation_payload: dict[str, Any] | None
    variation_key: str | None
    color_family_raw: str | None
    color_family_normalized: str | None
    color_extraction_status: ColorExtractionStatus


def verified_variation(source: dict[str, Any] | None, values: dict[str, str]) -> ExtractedVariation:
    """Select one verified value for every imported attribute of this order item."""
    options: dict[str, set[str]] = {}
    for attr in (source or {}).get("attributes", []):
        key = normalize_color_family(attr["name"])
        if key == "color family":
            continue
        options.setdefault(key, set()).add(normalize_color_family(attr["value"]))
    options["color family"] = {
        normalize_color_family(v) for v in (source or {}).get("color_family_candidates", [])
    }
    chosen = {normalize_color_family(k): normalize_color_family(v) for k, v in values.items()}
    if (
        len(chosen) != len(values)
        or chosen.keys() != options.keys()
        or any(
            not v or len(v) > 160 or (options[k] and v not in options[k]) for k, v in chosen.items()
        )
    ):
        raise ValidationError(
            "Select one original value for each attribute and verify the Color Family."
        )
    result = extract_variation_and_color({"variation": values})
    if (
        result.color_extraction_status != ColorExtractionStatus.PRESENT
        or result.variation_payload is None
    ):
        raise ValidationError("A verified Color Family is required")
    result.variation_payload["manual_source"] = source
    return result


def _append_attribute(
    attributes: list[tuple[str, str]],
    name: str,
    raw_value: Any,
) -> None:
    if raw_value is None:
        return
    key_clean = name.strip()
    val_str = str(raw_value)
    if not key_clean or not val_str.strip():
        return
    attributes.append((key_clean, val_str))


def _parse_variation_attributes(raw_variation: Any) -> list[tuple[str, str]]:
    attributes: list[tuple[str, str]] = []
    if isinstance(raw_variation, dict):
        for key, value in raw_variation.items():
            if isinstance(value, list):
                for item in value:
                    _append_attribute(attributes, str(key), item)
            else:
                _append_attribute(attributes, str(key), value)
        return attributes

    if isinstance(raw_variation, list):
        for entry in raw_variation:
            if isinstance(entry, dict):
                name = entry.get("name") or entry.get("key") or entry.get("label")
                value = entry.get("value")
                if name is not None:
                    _append_attribute(attributes, str(name), value)
        return attributes

    if isinstance(raw_variation, str):
        text = raw_variation.strip()
        if not text:
            return attributes
        for segment in SEGMENT_SPLIT_RE.split(text):
            part = segment.strip()
            if not part:
                continue
            separator = ":" if ":" in part else "=" if "=" in part else None
            if separator is None:
                continue
            name, value = part.split(separator, 1)
            name = name.strip()
            # Preserve exact value text while trimming only separator padding if needed
            raw_val = value.strip()
            if name and raw_val:
                attributes.append((name, raw_val))
    return attributes


def extract_variation_and_color(item: dict[str, Any]) -> ExtractedVariation:
    """Strictly extract `Color Family` and preserve complete raw variation data.

    Rules:
    - Never infer color from product title or SKU.
    - Never substitute `Colour Family`, `color_family`, or other keys unless explicitly supported.
    - Surface-normalize only (NFKC, trim, collapse whitespace, lowercase).
    - Flag missing or conflicting/ambiguous values for manual review.
    """
    raw_variation = item.get("variation")
    raw_color_field = item.get("Color Family")
    attributes = _parse_variation_attributes(raw_variation)
    if raw_color_field is not None and str(raw_color_field).strip():
        attributes.append(("Color Family", str(raw_color_field).strip()))

    color_raw_candidates: list[str] = []
    color_norm_candidates: list[str] = []
    canonical_pairs: dict[str, str] = {}
    non_color_values: dict[str, tuple[str, list[tuple[str, str]]]] = {}

    for attr_name, attr_value in attributes:
        norm_key = _normalize_attr_key(attr_name)
        if norm_key == "color family":
            if attr_value.strip().casefold() in {"", "not specified", "n/a", "none", "null"}:
                continue
            norm_val = normalize_color_family(attr_value)
            if norm_val:
                color_raw_candidates.append(attr_value)
                color_norm_candidates.append(norm_val)
        else:
            canonical_pairs.setdefault(attr_name.strip(), attr_value.strip())
            if norm_key:
                display_name, values = non_color_values.setdefault(
                    norm_key, (attr_name.strip(), [])
                )
                normalized_value = normalize_color_family(attr_value)
                if normalized_value and all(
                    existing_norm != normalized_value for _, existing_norm in values
                ):
                    values.append((attr_value.strip(), normalized_value))

    distinct_norms = list(dict.fromkeys(color_norm_candidates))
    distinct_raws = list(dict.fromkeys(color_raw_candidates))

    if not distinct_norms:
        color_status = ColorExtractionStatus.MISSING
        color_raw: str | None = None
        color_norm: str | None = None
    elif len(distinct_norms) > 1:
        color_status = ColorExtractionStatus.AMBIGUOUS
        color_raw = None
        color_norm = None
    else:
        color_status = ColorExtractionStatus.PRESENT
        color_raw = distinct_raws[0][:160]
        color_norm = distinct_norms[0][:160]

    variation_conflicts = [
        {"name": display_name, "values": [raw_value for raw_value, _ in values]}
        for normalized_name, (display_name, values) in non_color_values.items()
        if len(values) > 1
    ]
    conflicting_names = {
        normalized_name
        for normalized_name, (_, values) in non_color_values.items()
        if len(values) > 1
    }

    key_parts: list[str] = []
    if color_norm is not None:
        key_parts.append(f"Color Family={color_norm}")
    elif color_status is ColorExtractionStatus.AMBIGUOUS:
        key_parts.append("Color Family=__ambiguous__")
    for name in sorted(canonical_pairs, key=lambda k: k.casefold()):
        if _normalize_attr_key(name) not in conflicting_names:
            key_parts.append(f"{name}={canonical_pairs[name]}")
    key_parts.extend(
        f"{display_name}=__ambiguous__"
        for normalized_name, (display_name, values) in sorted(non_color_values.items())
        if len(values) > 1
    )
    variation_key = ";".join(key_parts)[:512] if key_parts else None

    if raw_variation is None and not attributes:
        variation_payload: dict[str, Any] | None = None
    else:
        variation_payload = {
            "raw": redact_value(raw_variation),
            "attributes": [{"name": name, "value": val} for name, val in attributes],
            "color_family_candidates": distinct_raws,
            "variation_conflicts": variation_conflicts,
        }

    return ExtractedVariation(
        variation_payload=variation_payload,
        variation_key=variation_key,
        color_family_raw=color_raw,
        color_family_normalized=color_norm,
        color_extraction_status=color_status,
    )
