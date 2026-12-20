"""Every registered API route must reject unauthenticated requests, except a short allowlist."""

import re
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest

from app.db.session import dispose_engine
from app.main import app

# Public on purpose: login screen, liveness probe, and the OAuth redirect Daraz calls itself.
PUBLIC = {
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/logout"),  # clears the cookie; harmless without a session
    ("GET", "/health/live"),
    ("GET", "/health/ready"),
}
# Machine-to-machine routes protected by their own signed-token scheme (tested elsewhere).
SELF_AUTHENTICATED_PREFIXES = ("/api/v1/internal",)


@pytest.fixture()
async def anonymous() -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
    await dispose_engine()


def concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", lambda _m: str(uuid.uuid4()), path)


async def test_every_route_rejects_anonymous_requests(anonymous: httpx.AsyncClient) -> None:
    exposed: list[str] = []
    checked = 0
    # The OpenAPI schema lists every registered path and method, whatever FastAPI version wraps them.
    for path, operations in app.openapi()["paths"].items():
        for method in sorted(
            m.upper() for m in operations if m.upper() in {"GET", "POST", "PUT", "PATCH", "DELETE"}
        ):
            if (method, path) in PUBLIC or path.startswith(SELF_AUTHENTICATED_PREFIXES):
                continue
            if "/oauth/callback" in path:
                continue  # Daraz redirects the browser here; it validates a signed one-time state
            checked += 1
            response = await anonymous.request(
                method, concrete(path), json={} if method != "GET" else None
            )
            if response.status_code not in (401, 403):
                exposed.append(f"{method} {path} -> {response.status_code}")
    assert checked > 60, f"route discovery looks wrong ({checked} routes)"
    assert exposed == [], "Routes reachable without logging in:\n" + "\n".join(exposed)
