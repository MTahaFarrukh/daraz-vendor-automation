from datetime import UTC

from app.core.logging import REDACTED, redact_value
from app.models.enums import ColorExtractionStatus, NormalizedOrderStatus
from app.services.daraz.normalize import (
    extract_shipping_location,
    extract_variation_and_color,
    get_order_sync_api_filters,
    is_order_sync_status_allowed,
    normalize_color_family,
    normalize_order_status,
    parse_utc_datetime,
    sanitize_daraz_payload,
)


def test_color_family_surface_normalization_never_merges_semantics() -> None:
    assert normalize_color_family("  Light\u00a0  Pink ") == "light pink"
    assert normalize_color_family("Pink") == "pink"
    assert normalize_color_family("Rose") == "rose"
    assert normalize_color_family("Grey") != normalize_color_family("Gray")


def test_strict_color_family_extraction_cases() -> None:
    exact = extract_variation_and_color(
        {
            "name": "Squishy Toy",
            "variation": "Color Family:  Light Pink ; Size: M",
        }
    )
    assert exact.color_extraction_status is ColorExtractionStatus.PRESENT
    assert exact.color_family_raw == "Light Pink"
    assert exact.color_family_normalized == "light pink"
    assert exact.variation_key == "Color Family=light pink;Size=M"

    comma_sep = extract_variation_and_color(
        {
            "name": "Shirt",
            "variation": "Size: L, Color Family: Navy Blue",
        }
    )
    assert comma_sep.color_extraction_status is ColorExtractionStatus.PRESENT
    assert comma_sep.color_family_raw == "Navy Blue"
    assert comma_sep.color_family_normalized == "navy blue"

    # Never substitute unapproved keys or infer from product title / SKU
    unapproved_key = extract_variation_and_color(
        {
            "name": "Pink Flamingo Gel Pen",
            "sku": "PEN-PINK-01",
            "variation": "Colour Family: Pink; Size: 0.5mm",
        }
    )
    assert unapproved_key.color_extraction_status is ColorExtractionStatus.MISSING
    assert unapproved_key.color_family_raw is None
    assert unapproved_key.color_family_normalized is None
    assert unapproved_key.variation_payload is not None

    ambiguous = extract_variation_and_color(
        {
            "name": "Mat",
            "variation": "Color Family: Red; Color Family: Blue; Size: L",
        }
    )
    assert ambiguous.color_extraction_status is ColorExtractionStatus.AMBIGUOUS
    assert ambiguous.color_family_raw is None
    assert ambiguous.color_family_normalized is None
    assert ambiguous.variation_payload is not None
    assert ambiguous.variation_payload["color_family_candidates"] == ["Red", "Blue"]


def test_conflicting_non_color_variations_are_not_collapsed_to_first_value() -> None:
    extracted = extract_variation_and_color(
        {
            "name": "Cotton Shirt",
            "variation": "Color Family: Blue; Size: M; size: L",
        }
    )

    assert extracted.color_extraction_status is ColorExtractionStatus.PRESENT
    assert extracted.color_family_raw == "Blue"
    assert extracted.variation_key == "Color Family=blue;Size=__ambiguous__"
    assert extracted.variation_payload is not None
    assert extracted.variation_payload["variation_conflicts"] == [
        {"name": "Size", "values": ["M", "L"]}
    ]


def test_recursive_pii_redaction_and_location_extraction() -> None:
    raw_order = {
        "order_id": "999",
        "buyer_name": "Secret Person",
        "customer_first_name": "Secret",
        "customer_last_name": "Person",
        "address_shipping": {
            "first_name": "Secret",
            "phone": "03001234567",
            "email": "buyer@example.invalid",
            "address1": "House 1 Street 2",
            "city": "Lahore",
            "region": "Punjab",
            "country": "Pakistan",
        },
        "nested": {"mobile": "03009999999", "access_token": "tok-secret"},
    }
    region, city = extract_shipping_location(raw_order)
    assert region == "Punjab"
    assert city == "Lahore"

    cleaned = sanitize_daraz_payload(raw_order)
    assert "buyer_name" not in cleaned
    assert "customer_first_name" not in cleaned
    assert "mobile" not in cleaned["nested"]
    assert cleaned["address_shipping"] == {
        "city": "Lahore",
        "region": "Punjab",
        "country": "Pakistan",
    }
    assert cleaned["nested"]["access_token"] == REDACTED

    logged = redact_value(
        {
            "url": "https://api.daraz.pk/rest/orders/get?access_token=abc123&sign=XYZ",
            "nested": {"buyer_name": "Hidden"},
        }
    )
    assert "abc123" not in logged["url"]
    assert "XYZ" not in logged["url"]
    assert logged["nested"]["buyer_name"] == REDACTED


def test_status_normalization_and_utc_timestamps() -> None:
    assert normalize_order_status(["ready_to_ship"]) is NormalizedOrderStatus.PROCESSING
    assert normalize_order_status(["pending", "canceled"]) is NormalizedOrderStatus.UNKNOWN
    assert normalize_order_status(["canceled"]) is NormalizedOrderStatus.CANCELLED
    assert normalize_order_status(["delivered"]) is NormalizedOrderStatus.DELIVERED
    assert normalize_order_status(["returned"]) is NormalizedOrderStatus.RETURNED
    assert normalize_order_status(["unexpected_new_state"]) is NormalizedOrderStatus.UNKNOWN
    assert is_order_sync_status_allowed({"statuses": ["ready_to_ship"]})
    assert not is_order_sync_status_allowed({"status": "pending"})
    assert not is_order_sync_status_allowed({"status": "rts"})
    assert not is_order_sync_status_allowed({"statuses": ["delivered"]})
    assert not is_order_sync_status_allowed({"statuses": ["canceled"]})
    assert not is_order_sync_status_allowed({"statuses": ["unexpected_new_state"]})

    dt = parse_utc_datetime("2026-12-01T10:15:00+05:00")
    assert dt is not None
    assert dt.tzinfo == UTC
    assert dt.hour == 5


def test_order_sync_status_allowlist_fails_closed_for_mixed_and_unverified_statuses() -> None:
    assert is_order_sync_status_allowed({"status": "ready_to_ship"})
    assert not is_order_sync_status_allowed({"status": "shipped"})
    assert not is_order_sync_status_allowed({"status": "delivered"})
    assert not is_order_sync_status_allowed({"status": "cancelled"})
    assert not is_order_sync_status_allowed({"statuses": ["ready_to_ship", "cancelled"]})
    assert not is_order_sync_status_allowed({"status": "pending"})

    assert get_order_sync_api_filters() == ("ready_to_ship",)
    assert not is_order_sync_status_allowed({"status": "topack"})
    assert is_order_sync_status_allowed(
        {"status": "topack"},
        whitelist_statuses_enabled=True,
    )
    assert get_order_sync_api_filters(whitelist_statuses_enabled=True) == (
        "ready_to_ship",
        "topack",
    )
