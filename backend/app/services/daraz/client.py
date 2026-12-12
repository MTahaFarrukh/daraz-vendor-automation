import asyncio
import json
import random
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

import httpx

from app.core.errors import ConfigurationError, DarazApiError, DarazTokenError
from app.services.daraz.signing import sign_daraz_request

DEFAULT_DARAZ_BASE_URL = "https://api.daraz.pk/rest"

TOKEN_ERROR_CODES = {
    "IllegalAccessToken",
    "InvalidAccessToken",
    "TokenExpired",
    "AccessTokenExpired",
    "InvalidRefreshToken",
}
THROTTLE_ERROR_CODES = {
    "ApiCallLimit",
    "AppCallLimit",
    "TooManyRequests",
    "Throttling",
    "ISP.SERVICE-UNAVAILABLE",
}


class DarazClientAdapter(Protocol):
    async def get_orders(
        self,
        *,
        access_token: str,
        created_after: str | None = None,
        created_before: str | None = None,
        update_after: str | None = None,
        update_before: str | None = None,
        status: str = "all",
        limit: int = 100,
        offset: int = 0,
        sort_by: str = "created_at",
        sort_direction: str = "ASC",
    ) -> dict[str, Any]: ...

    async def get_order(self, *, access_token: str, order_id: str) -> dict[str, Any]: ...

    async def get_order_items(self, *, access_token: str, order_id: str) -> dict[str, Any]: ...

    async def get_multiple_order_items(
        self, *, access_token: str, order_ids: list[str]
    ) -> dict[str, Any]: ...

    async def get_seller(self, *, access_token: str) -> dict[str, Any]: ...

    async def create_token_from_code(self, *, code: str) -> dict[str, Any]: ...

    async def refresh_token(self, *, refresh_token: str) -> dict[str, Any]: ...


class HttpDarazClient:
    """Async signed REST client for Daraz Open Platform."""

    def __init__(
        self,
        *,
        app_key: str,
        app_secret: str,
        base_url: str = DEFAULT_DARAZ_BASE_URL,
        timeout_seconds: float = 30.0,
        max_retries: int = 3,
        backoff_base_seconds: float = 0.75,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not app_key or not app_secret:
            raise ConfigurationError("DARAZ_APP_KEY and DARAZ_APP_SECRET are required")
        self._app_key = app_key
        self._app_secret = app_secret
        self._base_url = base_url.rstrip("/")
        self._timeout = httpx.Timeout(timeout_seconds, connect=min(10.0, timeout_seconds))
        self._max_retries = max_retries
        self._backoff_base_seconds = backoff_base_seconds
        self._transport = transport

    def _common_params(self) -> dict[str, str]:
        return {
            "app_key": self._app_key,
            "sign_method": "sha256",
            "timestamp": str(int(time.time() * 1000)),
        }

    def _retry_delay(self, attempt: int, retry_after: int | None = None) -> float:
        if retry_after is not None and retry_after > 0:
            return float(min(retry_after, 60))
        base = self._backoff_base_seconds * (2**attempt)
        return base + random.uniform(0.0, base * 0.25)

    @staticmethod
    def _parse_retry_after(response: httpx.Response) -> int | None:
        raw = response.headers.get("Retry-After")
        if raw and raw.strip().isdigit():
            return int(raw.strip())
        return None

    async def _request(
        self,
        api_path: str,
        *,
        access_token: str | None = None,
        business_params: dict[str, Any] | None = None,
        require_token: bool = True,
    ) -> dict[str, Any]:
        last_error: DarazApiError | None = None
        for attempt in range(self._max_retries + 1):
            params: dict[str, str] = self._common_params()
            if require_token:
                if not access_token:
                    raise DarazTokenError("Daraz access token is required")
                params["access_token"] = access_token
            if business_params:
                for key, value in business_params.items():
                    if value is not None and str(value) != "":
                        params[str(key)] = value if isinstance(value, str) else str(value)
            params["sign"] = sign_daraz_request(self._app_secret, api_path, params)
            url = f"{self._base_url}{api_path}"

            try:
                async with httpx.AsyncClient(
                    timeout=self._timeout,
                    transport=self._transport,
                    follow_redirects=True,
                ) as client:
                    response = await client.get(url, params=params)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = DarazApiError(
                    f"Daraz transport error on {api_path}: {type(exc).__name__}",
                    retryable=True,
                )
                if attempt < self._max_retries:
                    await asyncio.sleep(self._retry_delay(attempt))
                    continue
                raise last_error from exc

            retry_after = self._parse_retry_after(response)
            try:
                payload = response.json()
            except ValueError as exc:
                retryable = response.status_code == 429 or response.status_code >= 500
                last_error = DarazApiError(
                    f"Daraz returned non-JSON response (HTTP {response.status_code}) for {api_path}",
                    http_status=response.status_code,
                    retryable=retryable,
                    retry_after_seconds=retry_after,
                )
                if retryable and attempt < self._max_retries:
                    await asyncio.sleep(self._retry_delay(attempt, retry_after))
                    continue
                raise last_error from exc

            if not isinstance(payload, dict):
                raise DarazApiError(
                    f"Daraz returned unexpected JSON type for {api_path}",
                    http_status=response.status_code,
                )

            code = str(payload.get("code", "0"))
            message = str(payload.get("message") or payload.get("type") or "")
            if response.status_code == 429 or code in THROTTLE_ERROR_CODES:
                last_error = DarazApiError(
                    f"Daraz rate limit on {api_path}: [{code}] {message}".strip(),
                    daraz_code=code,
                    http_status=response.status_code,
                    retryable=True,
                    retry_after_seconds=retry_after,
                )
                if attempt < self._max_retries:
                    await asyncio.sleep(self._retry_delay(attempt, retry_after))
                    continue
                raise last_error

            if response.status_code >= 500:
                last_error = DarazApiError(
                    f"Daraz server error HTTP {response.status_code} on {api_path}: {message}".strip(),
                    daraz_code=code,
                    http_status=response.status_code,
                    retryable=True,
                    retry_after_seconds=retry_after,
                )
                if attempt < self._max_retries:
                    await asyncio.sleep(self._retry_delay(attempt, retry_after))
                    continue
                raise last_error

            if response.status_code == 401 or code in TOKEN_ERROR_CODES:
                raise DarazTokenError(
                    f"Daraz token error on {api_path}: [{code}] {message}".strip()
                )

            if response.status_code >= 400 or code != "0":
                raise DarazApiError(
                    f"Daraz API error on {api_path}: [{code}] {message}".strip(),
                    daraz_code=code,
                    http_status=response.status_code,
                    retryable=False,
                )

            return payload

        if last_error is not None:
            raise last_error
        raise DarazApiError(f"Daraz request failed on {api_path}")

    async def get_orders(
        self,
        *,
        access_token: str,
        created_after: str | None = None,
        created_before: str | None = None,
        update_after: str | None = None,
        update_before: str | None = None,
        status: str = "all",
        limit: int = 100,
        offset: int = 0,
        sort_by: str = "created_at",
        sort_direction: str = "ASC",
    ) -> dict[str, Any]:
        business: dict[str, Any] = {
            "status": status,
            "limit": limit,
            "offset": offset,
            "sort_by": sort_by,
            "sort_direction": sort_direction,
        }
        if created_after:
            business["created_after"] = created_after
        if created_before:
            business["created_before"] = created_before
        if update_after:
            business["update_after"] = update_after
        if update_before:
            business["update_before"] = update_before
        return await self._request(
            "/orders/get",
            access_token=access_token,
            business_params=business,
        )

    async def get_order(self, *, access_token: str, order_id: str) -> dict[str, Any]:
        return await self._request(
            "/order/get",
            access_token=access_token,
            business_params={"order_id": order_id},
        )

    async def get_order_items(self, *, access_token: str, order_id: str) -> dict[str, Any]:
        return await self._request(
            "/order/items/get",
            access_token=access_token,
            business_params={"order_id": order_id},
        )

    async def get_multiple_order_items(
        self, *, access_token: str, order_ids: list[str]
    ) -> dict[str, Any]:
        joined = ",".join(str(order_id) for order_id in order_ids)
        return await self._request(
            "/orders/items/get",
            access_token=access_token,
            business_params={"order_ids": f"[{joined}]"},
        )

    async def get_seller(self, *, access_token: str) -> dict[str, Any]:
        return await self._request("/seller/get", access_token=access_token)

    async def create_token_from_code(self, *, code: str) -> dict[str, Any]:
        return await self._request(
            "/auth/token/create",
            business_params={"code": code},
            require_token=False,
        )

    async def refresh_token(self, *, refresh_token: str) -> dict[str, Any]:
        return await self._request(
            "/auth/token/refresh",
            business_params={"refresh_token": refresh_token},
            require_token=False,
        )


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


class FixtureDarazClient:
    """Offline fixture-backed Daraz adapter for local development and tests."""

    def __init__(self, fixture_dir: Path) -> None:
        self._fixture_dir = fixture_dir

    def _load_json(self, filename: str) -> Any:
        path = self._fixture_dir / filename
        if not path.is_file():
            raise ConfigurationError(f"Daraz fixture file not found: {path}")
        return json.loads(path.read_text(encoding="utf-8"))

    async def get_orders(
        self,
        *,
        access_token: str,  # noqa: ARG002
        created_after: str | None = None,
        created_before: str | None = None,
        update_after: str | None = None,
        update_before: str | None = None,
        status: str = "all",
        limit: int = 100,
        offset: int = 0,
        sort_by: str = "created_at",
        sort_direction: str = "ASC",
    ) -> dict[str, Any]:
        raw = self._load_json("orders.json")
        orders = list(raw.get("orders", []))

        ca = _parse_iso(created_after)
        cb = _parse_iso(created_before)
        ua = _parse_iso(update_after)
        ub = _parse_iso(update_before)

        filtered: list[dict[str, Any]] = []
        for order in orders:
            created_dt = _parse_iso(order.get("created_at"))
            updated_dt = _parse_iso(order.get("updated_at") or order.get("created_at"))
            if ca and created_dt and created_dt < ca:
                continue
            if cb and created_dt and created_dt > cb:
                continue
            if ua and updated_dt and updated_dt < ua:
                continue
            if ub and updated_dt and updated_dt > ub:
                continue
            if status != "all":
                order_statuses = {
                    str(s).strip().lower() for s in (order.get("statuses") or []) if s is not None
                }
                if status.strip().lower() not in order_statuses:
                    continue
            filtered.append(order)

        sort_field = "updated_at" if sort_by == "updated_at" else "created_at"
        reverse = sort_direction.upper() == "DESC"
        filtered.sort(
            key=lambda item: (str(item.get(sort_field) or item.get("created_at") or ""),),
            reverse=reverse,
        )

        page = filtered[offset : offset + limit]
        return {
            "code": "0",
            "data": {
                "countTotal": len(filtered),
                "count": len(page),
                "orders": page,
            },
        }

    async def get_order(
        self,
        *,
        access_token: str,  # noqa: ARG002
        order_id: str,
    ) -> dict[str, Any]:
        raw = self._load_json("orders.json")
        for order in raw.get("orders", []):
            if str(order.get("order_id")) == str(order_id):
                return {"code": "0", "data": order}
        raise DarazApiError(f"Fixture order {order_id} not found", daraz_code="NotFound")

    async def get_order_items(
        self,
        *,
        access_token: str,  # noqa: ARG002
        order_id: str,
    ) -> dict[str, Any]:
        raw = self._load_json("order_items.json")
        items = list(raw.get("items_by_order", {}).get(str(order_id), []))
        return {"code": "0", "data": items}

    async def get_multiple_order_items(
        self,
        *,
        access_token: str,  # noqa: ARG002
        order_ids: list[str],
    ) -> dict[str, Any]:
        raw = self._load_json("order_items.json")
        by_order = raw.get("items_by_order", {})
        data = [
            {"order_id": str(order_id), "order_items": list(by_order.get(str(order_id), []))}
            for order_id in order_ids
            if str(order_id) in by_order
        ]
        return {"code": "0", "data": data}

    async def get_seller(self, *, access_token: str) -> dict[str, Any]:  # noqa: ARG002
        return {
            "code": "0",
            "data": {"seller_id": "fixture-seller-1", "name": "Fixture Store", "short_code": "FIX"},
        }

    async def create_token_from_code(self, *, code: str) -> dict[str, Any]:
        return {
            "code": "0",
            "access_token": f"oauth-access-{code[:8]}",
            "refresh_token": f"oauth-refresh-{code[:8]}",
            "expires_in": 604800,
            "refresh_expires_in": 2592000,
            "account_platform": "seller_center",
            "country_user_info": [{"country": "pk", "seller_id": "fixture-seller-1"}],
        }

    async def refresh_token(self, *, refresh_token: str) -> dict[str, Any]:
        return {
            "code": "0",
            "access_token": f"refreshed-{refresh_token[:8]}",
            "refresh_token": f"rotated-{refresh_token[:8]}",
            "expires_in": 604800,
            "refresh_expires_in": 2592000,
        }
