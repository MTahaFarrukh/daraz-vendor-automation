"""HTTP client for the internal WhatsApp service. Never logs bodies, tokens or raw errors."""

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.core.config import Settings

SAFE_ERRORS = {
    "not_connected": "WhatsApp is not connected. Pair the device first.",
    "group_not_found": "The configured WhatsApp group was not found or is not accessible.",
    "send_disabled": "Sending is disabled on the WhatsApp service.",
    "rejected": "WhatsApp rejected the message.",
    "service_unreachable": "The WhatsApp service could not be reached; nothing was sent.",
    "unauthorized": "The WhatsApp service rejected our credentials.",
    "unknown_outcome": "The result is unknown. Check the group in WhatsApp before resending.",
    "rate_limited": "The hourly sending limit was reached. Try again later.",
}


@dataclass
class SendResult:
    ok: bool
    provider_message_id: str | None = None
    error_code: str | None = None
    # True when we are certain the message was NOT delivered (safe to retry on request).
    definitive_failure: bool = False

    @property
    def error_message(self) -> str | None:
        return SAFE_ERRORS.get(self.error_code or "", None)


class WhatsAppClient(Protocol):
    async def status(self) -> dict[str, Any]: ...

    async def send(self, jid: str, text: str, client_message_id: str) -> SendResult: ...

    async def connect(self) -> dict[str, Any]: ...

    async def qr(self) -> str | None: ...

    async def groups(self) -> list[dict[str, Any]] | None: ...

    async def message_status(self, client_message_id: str) -> dict[str, Any] | None: ...


class HttpWhatsAppClient:
    def __init__(self, base_url: str, token: str, timeout: float = 15.0) -> None:
        self._base = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout

    def _headers(self, method: str, path: str, body: bytes) -> dict[str, str]:
        timestamp = int(time.time())
        digest = hashlib.sha256(body).hexdigest()
        payload = f"{timestamp}\n{method.upper()}\n{path}\n{digest}"
        signature = hmac.new(self._token.encode(), payload.encode(), hashlib.sha256).hexdigest()
        return {
            "Authorization": f"Bearer {self._token}",
            "X-Internal-Timestamp": str(timestamp),
            "X-Internal-Signature": signature,
            "Content-Type": "application/json",
        }

    async def status(self) -> dict[str, Any]:
        path = "/internal/status"
        try:
            async with httpx.AsyncClient(timeout=5.0) as http:
                resp = await http.get(self._base + path, headers=self._headers("GET", path, b""))
            if resp.status_code == 401:
                return {"reachable": True, "state": "unauthorized"}
            data = resp.json()
            return {
                "reachable": True,
                "state": str(data.get("state", "unknown")),
                "connected": bool(data.get("connected", False)),
                "pairing_required": bool(data.get("pairingRequired", False)),
            }
        except (httpx.HTTPError, ValueError):
            return {"reachable": False, "state": "unreachable"}

    async def connect(self) -> dict[str, Any]:
        path = "/internal/connect"
        try:
            async with httpx.AsyncClient(timeout=15.0) as http:
                resp = await http.post(
                    self._base + path, content=b"", headers=self._headers("POST", path, b"")
                )
            data = resp.json()
        except (httpx.HTTPError, ValueError):
            return {"ok": False, "code": "service_unreachable"}
        if resp.status_code == 200:
            return {"ok": True, "state": str(data.get("state", "unknown"))}
        code = str(data.get("code") or "rejected")
        return {
            "ok": False,
            "code": code if code in SAFE_ERRORS or code == "connection_disabled" else "rejected",
        }

    async def groups(self) -> list[dict[str, Any]] | None:
        """Groups the paired account belongs to, or None if they cannot be listed."""
        path = "/internal/groups"
        try:
            async with httpx.AsyncClient(timeout=15.0) as http:
                resp = await http.get(self._base + path, headers=self._headers("GET", path, b""))
            if resp.status_code != 200:
                return None
            raw = resp.json().get("groups")
        except (httpx.HTTPError, ValueError):
            return None
        if not isinstance(raw, list):
            return None
        return [
            {
                "jid": str(g["jid"]),
                "name": str(g.get("name") or "")[:120],
                "size": int(g.get("size") or 0),
            }
            for g in raw
            if isinstance(g, dict) and str(g.get("jid", "")).endswith("@g.us")
        ]

    async def message_status(self, client_message_id: str) -> dict[str, Any] | None:
        """What the WhatsApp service itself recorded for a send. None = could not be asked."""
        path = f"/internal/messages/{client_message_id}"
        try:
            async with httpx.AsyncClient(timeout=8.0) as http:
                resp = await http.get(self._base + path, headers=self._headers("GET", path, b""))
            if resp.status_code != 200:
                return None
            data = resp.json()
        except (httpx.HTTPError, ValueError):
            return None
        return {
            "known": bool(data.get("known")),
            "status": str(data["status"]) if data.get("status") else None,
            "message_id": str(data["messageId"])[:160] if data.get("messageId") else None,
        }

    async def qr(self) -> str | None:
        path = "/internal/qr"
        try:
            async with httpx.AsyncClient(timeout=5.0) as http:
                resp = await http.get(self._base + path, headers=self._headers("GET", path, b""))
            qr = resp.json().get("qr")
        except (httpx.HTTPError, ValueError):
            return None
        return qr if isinstance(qr, str) and qr.startswith("data:image/png;base64,") else None

    async def send(self, jid: str, text: str, client_message_id: str) -> SendResult:
        path = "/internal/send"
        body = json.dumps(
            {"jid": jid, "text": text, "clientMessageId": client_message_id}, separators=(",", ":")
        ).encode()
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as http:
                resp = await http.post(
                    self._base + path, content=body, headers=self._headers("POST", path, body)
                )
        except httpx.ConnectError:
            return SendResult(False, error_code="service_unreachable", definitive_failure=True)
        except httpx.HTTPError:
            # Request may have reached the service: outcome genuinely unknown.
            return SendResult(False, error_code="unknown_outcome", definitive_failure=False)
        if resp.status_code == 401:
            return SendResult(False, error_code="unauthorized", definitive_failure=True)
        try:
            data = resp.json()
        except ValueError:
            return SendResult(False, error_code="unknown_outcome", definitive_failure=False)
        if resp.status_code == 200 and data.get("ok") is True:
            return SendResult(True, provider_message_id=str(data.get("messageId") or "")[:160])
        code = str(data.get("code") or "rejected")
        code = code if code in SAFE_ERRORS else "rejected"
        return SendResult(
            False, error_code=code, definitive_failure=bool(data.get("definitive", False))
        )


def get_whatsapp_client(settings: Settings) -> WhatsAppClient | None:
    token = settings.whatsapp_internal_token.get_secret_value()
    if not settings.whatsapp_service_url or not token:
        return None
    return HttpWhatsAppClient(settings.whatsapp_service_url, token)
