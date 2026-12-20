import hashlib
import hmac
from collections.abc import Mapping
from typing import Any


def sign_daraz_request(
    app_secret: str,
    api_path: str,
    parameters: Mapping[str, Any],
    body: str | None = None,
) -> str:
    """Compute uppercase HMAC-SHA256 Daraz Open Platform request signature.

    Algorithm verified from the Daraz Open Platform spec and Daraz Multi-Store:
    concatenate `api_path + sorted(key + value) [+ body]`, excluding `sign` and empty values.
    """
    filtered: dict[str, str] = {}
    for key, value in parameters.items():
        if key == "sign" or value is None:
            continue
        text = value if isinstance(value, str) else str(value)
        if text == "":
            continue
        filtered[str(key)] = text

    ordered = "".join(f"{key}{filtered[key]}" for key in sorted(filtered))
    payload = f"{api_path}{ordered}{body or ''}"
    digest = hmac.new(
        app_secret.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return digest.upper()
