from pathlib import Path

import pytest

from app.core.config import AppEnvironment, Settings, SheetsDataMode
from app.core.errors import ConfigurationError
from app.services.sheets.constants import SHEETS_READONLY_SCOPE
from app.services.sheets.factory import build_sheets_reader
from app.services.sheets.read_only import GoogleSheetsReadOnlyClient

ADAPTER_SOURCE = Path(__file__).resolve().parents[1] / "services" / "sheets" / "read_only.py"


def test_scope_is_read_only() -> None:
    assert SHEETS_READONLY_SCOPE == "https://www.googleapis.com/auth/spreadsheets.readonly"


def test_adapter_source_contains_no_write_calls() -> None:
    source = ADAPTER_SOURCE.read_text(encoding="utf-8")
    for forbidden in (
        ".append(",
        ".batchUpdate(",
        ".clear(",
        ".create(",
        ".delete(",
        ".update(",
    ):
        assert forbidden not in source


def test_adapter_exposes_no_write_methods() -> None:
    public_methods = {name for name in dir(GoogleSheetsReadOnlyClient) if not name.startswith("_")}
    assert "read_values" in public_methods
    assert not public_methods.intersection(
        {"write", "write_values", "update", "update_values", "append", "clear", "batch_update"}
    )


def test_fixture_mode_is_rejected_in_production() -> None:
    settings = Settings(
        _env_file=None,
        app_env=AppEnvironment.PRODUCTION,
        database_url="postgresql+asyncpg://unused@127.0.0.1/unused",
        session_secret="x" * 40,
        token_encryption_key="y" * 40,
        sheets_data_mode=SheetsDataMode.FIXTURES,
    )
    with pytest.raises(ConfigurationError):
        build_sheets_reader(settings)


def test_google_mode_requires_service_account_file() -> None:
    settings = Settings(
        _env_file=None,
        app_env=AppEnvironment.LOCAL,
        database_url="postgresql+asyncpg://unused@127.0.0.1/unused",
        session_secret="x" * 40,
        token_encryption_key="y" * 40,
        sheets_data_mode=SheetsDataMode.GOOGLE,
    )
    with pytest.raises(ConfigurationError):
        build_sheets_reader(settings)
