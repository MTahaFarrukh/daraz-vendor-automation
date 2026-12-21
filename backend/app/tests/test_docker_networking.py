"""API <-> WhatsApp container networking, verified without needing a Docker daemon.

Static: docker-compose.yml wires the services the way Docker networking requires.
Live:   the real WhatsApp service is started and called through a NON-loopback address,
        which is what another container does over the Docker bridge network.
"""

import os
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from app.services.whatsapp.client import HttpWhatsAppClient

ROOT = Path(__file__).resolve().parents[3]
COMPOSE = ROOT / "docker-compose.yml"
DIST = ROOT / "whatsapp-service" / "dist" / "index.js"
TOKEN = "docker-net-test-token-0123456789abcdef"


def compose() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    return data


def test_web_accepts_loopback_health_probe_and_waits_for_database_readiness() -> None:
    services = compose()["services"]
    assert services["web"]["environment"]["HOSTNAME"] == "0.0.0.0"
    assert "/health/ready" in services["api"]["healthcheck"]["test"][-1]


def test_compose_api_and_worker_reach_whatsapp_by_service_name() -> None:
    services = compose()["services"]
    assert "whatsapp" in services
    for name in ("api", "worker"):
        url = services[name]["environment"]["WHATSAPP_SERVICE_URL"]
        assert url == "http://whatsapp:3001", (
            f"{name} must use the Docker service hostname, got {url}"
        )
        assert "localhost" not in url and "127.0.0.1" not in url


def test_compose_whatsapp_binds_all_interfaces_but_publishes_to_loopback_only() -> None:
    wa = compose()["services"]["whatsapp"]
    assert wa["environment"]["HOST"] == "0.0.0.0"  # inside the container
    assert wa["environment"]["PORT"] == "3001"
    ports = wa["ports"]
    assert ports == ["127.0.0.1:3001:3001"]  # host side stays loopback-only
    assert all(
        p.startswith("127.0.0.1:")
        for svc in compose()["services"].values()
        for p in svc.get("ports", [])
    )


def test_compose_whatsapp_defaults_are_safe_and_consistent() -> None:
    services = compose()["services"]
    env = services["whatsapp"]["environment"]
    assert env["WHATSAPP_ENABLE_CONNECTION"].endswith(":-false}")
    assert env["WHATSAPP_ALLOW_SEND"].endswith(":-false}")
    assert env["WHATSAPP_DRY_RUN"].endswith(":-true}")
    # API and service must read the same dry-run switch so they can never disagree.
    assert services["api"]["environment"]["WHATSAPP_DRY_RUN"] == env["WHATSAPP_DRY_RUN"]


def test_compose_whatsapp_session_survives_rebuilds() -> None:
    cfg = compose()
    wa = cfg["services"]["whatsapp"]
    mount = next(v for v in wa["volumes"] if v.startswith("whatsapp_session:"))
    assert mount.split(":")[1] == wa["environment"]["WHATSAPP_SESSION_DIR"]
    assert "whatsapp_session" in cfg["volumes"]
    dockerfile = (ROOT / "infra" / "docker" / "whatsapp.Dockerfile").read_text(encoding="utf-8")
    assert "chown" in dockerfile and "/data/whatsapp-session" in dockerfile
    assert "HOST=0.0.0.0" in dockerfile
    assert dockerfile.index("chown") < dockerfile.index(
        "USER nodejs"
    )  # dir prepared before dropping root


def test_session_files_are_not_committable() -> None:
    for name in (".gitignore", ".dockerignore"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert ".whatsapp-session/" in text, f"{name} must exclude the WhatsApp session folder"


# ----------------------------------------------------------------------------- live
def outbound_ip() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # no packet is sent
            ip: str = s.getsockname()[0]
    except OSError:
        return None
    return None if ip.startswith("127.") else ip


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
    return port


@pytest.fixture()
def node_service(tmp_path: Path) -> Iterator[Any]:
    if shutil.which("node") is None or not DIST.exists():
        pytest.skip("Node or the built whatsapp-service (npm run build) is not available")
    procs: list[subprocess.Popen[bytes]] = []

    def start(host: str | None) -> int:
        port = free_port()
        env = {
            **os.environ,
            "PORT": str(port),
            "WHATSAPP_INTERNAL_TOKEN": TOKEN,
            "WHATSAPP_ENABLE_CONNECTION": "false",
            "WHATSAPP_ALLOW_SEND": "false",
            "WHATSAPP_DRY_RUN": "true",
            "WHATSAPP_SESSION_DIR": str(tmp_path),
            "LOG_LEVEL": "silent",
        }
        env.pop("HOST", None)
        if host is not None:
            env["HOST"] = host
        procs.append(
            subprocess.Popen(
                ["node", str(DIST)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
        )
        deadline = time.time() + 10
        while time.time() < deadline:  # wait on the loopback health endpoint
            try:
                if httpx.get(f"http://127.0.0.1:{port}/health", timeout=0.5).status_code == 200:
                    return port
            except httpx.HTTPError:
                time.sleep(0.2)
        raise AssertionError("whatsapp service did not start")

    yield start
    for p in procs:
        p.terminate()
        p.wait(timeout=5)


async def test_api_client_reaches_service_bound_to_all_interfaces(node_service: Any) -> None:
    ip = outbound_ip()
    if ip is None:
        pytest.skip("no non-loopback network address available")
    port = node_service("0.0.0.0")  # what the container now sets
    status = await HttpWhatsAppClient(f"http://{ip}:{port}", TOKEN).status()
    assert status["reachable"] is True and status["state"] == "idle"
    # Wrong credentials are rejected even when the network path works.
    denied = await HttpWhatsAppClient(
        f"http://{ip}:{port}", "wrong-token-wrong-token-wrong-token-1"
    ).status()
    assert denied["state"] == "unauthorized"


async def test_loopback_only_binding_is_unreachable_from_another_container(
    node_service: Any,
) -> None:
    """Documents the original Docker bug: HOST=127.0.0.1 cannot be reached over the network."""
    ip = outbound_ip()
    if ip is None:
        pytest.skip("no non-loopback network address available")
    port = node_service(None)  # the service's own default
    status = await HttpWhatsAppClient(f"http://{ip}:{port}", TOKEN).status()
    assert status["reachable"] is False
