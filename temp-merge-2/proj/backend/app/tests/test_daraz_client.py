import hashlib
import hmac
import json

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import AppEnvironment, DarazDataMode, Settings
from app.core.crypto import decrypt_token, encrypt_token, rotate_token_ciphertext
from app.core.errors import ConfigurationError, DarazApiError, DarazTokenError
from app.services.daraz.client import HttpDarazClient
from app.services.daraz.factory import build_daraz_client
from app.services.daraz.signing import sign_daraz_request


def test_daraz_request_signing_matches_expected_hmac() -> None:
    params = {
        "app_key": "123456",
        "access_token": "tok-abc",
        "timestamp": "1517820392000",
        "sign_method": "sha256",
        "order_id": "1234",
        "sign": "IGNORED",
        "empty": "",
        "missing": None,
    }
    expected_concat = (
        "/order/get"
        "access_tokentok-abc"
        "app_key123456"
        "order_id1234"
        "sign_methodsha256"
        "timestamp1517820392000"
    )
    expected = (
        hmac.new(b"helloworld", expected_concat.encode("utf-8"), hashlib.sha256).hexdigest().upper()
    )
    assert sign_daraz_request("helloworld", "/order/get", params) == expected


def test_fixture_mode_rejected_in_production() -> None:
    settings = Settings(
        _env_file=None,
        app_env=AppEnvironment.PRODUCTION,
        database_url="postgresql+asyncpg://unused@127.0.0.1/unused",
        session_secret=SecretStr("x" * 40),
        token_encryption_key=SecretStr("y" * 40),
        daraz_data_mode=DarazDataMode.FIXTURES,
    )
    with pytest.raises(ConfigurationError):
        build_daraz_client(settings)


def test_token_encryption_and_key_rotation(test_settings: Settings) -> None:
    old_settings = test_settings.model_copy(
        update={"token_encryption_key": SecretStr("old-secret-key-" + "a" * 32)}
    )
    ciphertext = encrypt_token("daraz-secret-access-token", old_settings)
    assert b"daraz-secret-access-token" not in ciphertext

    rotated_settings = test_settings.model_copy(
        update={
            "token_encryption_key": SecretStr("new-secret-key-" + "b" * 32),
            "token_encryption_key_previous": SecretStr("old-secret-key-" + "a" * 32),
        }
    )
    assert decrypt_token(ciphertext, rotated_settings) == "daraz-secret-access-token"
    rotated = rotate_token_ciphertext(ciphertext, rotated_settings)

    new_only_settings = test_settings.model_copy(
        update={
            "token_encryption_key": SecretStr("new-secret-key-" + "b" * 32),
            "token_encryption_key_previous": None,
        }
    )
    assert decrypt_token(rotated, new_only_settings) == "daraz-secret-access-token"
    with pytest.raises(ConfigurationError):
        decrypt_token(ciphertext, new_only_settings)


async def test_http_client_retries_429_and_503_then_succeeds() -> None:
    attempts = 0
    seen_signs: list[str] = []
    seen_params: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        seen_signs.append(request.url.params["sign"])
        seen_params.append(dict(request.url.params))
        assert request.url.path == "/rest/orders/get"
        assert request.url.params["sign_method"] == "sha256"
        assert request.url.params["app_key"] == "key-1"
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={"code": "ApiCallLimit"})
        if attempts == 2:
            return httpx.Response(503, json={"code": "503", "message": "Service unavailable"})
        return httpx.Response(
            200,
            json={"code": "0", "data": {"countTotal": 1, "orders": [{"order_id": "101"}]}},
        )

    client = HttpDarazClient(
        app_key="key-1",
        app_secret="secret-1",
        base_url="https://api.daraz.pk/rest",
        max_retries=3,
        backoff_base_seconds=0.01,
        transport=httpx.MockTransport(handler),
    )
    resp = await client.get_orders(
        access_token="tok-1",
        created_after="2026-12-01T00:00:00+00:00",
        status="ready_to_ship",
        limit=25,
    )
    assert attempts == 3
    assert len(seen_signs) == 3
    assert resp["data"]["orders"][0]["order_id"] == "101"
    assert seen_params[-1]["status"] == "ready_to_ship"
    assert seen_params[-1]["limt"] == "25"
    assert "limit" not in seen_params[-1]


async def test_http_client_does_not_retry_auth_or_signature_errors() -> None:
    attempts = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(
            200,
            content=json.dumps({"code": "IllegalAccessToken", "message": "Expired"}).encode(
                "utf-8"
            ),
            headers={"content-type": "application/json"},
        )

    client = HttpDarazClient(
        app_key="key-1",
        app_secret="secret-1",
        max_retries=3,
        backoff_base_seconds=0.01,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(DarazTokenError):
        await client.get_orders(access_token="expired-tok")
    assert attempts == 1

    sig_attempts = 0

    def bad_sig_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal sig_attempts
        sig_attempts += 1
        return httpx.Response(200, json={"code": "InvalidSignature", "message": "Bad sign"})

    client_sig = HttpDarazClient(
        app_key="key-1",
        app_secret="secret-1",
        max_retries=3,
        backoff_base_seconds=0.01,
        transport=httpx.MockTransport(bad_sig_handler),
    )
    with pytest.raises(DarazApiError):
        await client_sig.get_orders(access_token="tok-1")
    assert sig_attempts == 1
