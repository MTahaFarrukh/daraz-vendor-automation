from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppEnvironment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    PRODUCTION = "production"


class SheetsDataMode(StrEnum):
    GOOGLE = "google"
    FIXTURES = "fixtures"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Daraz Vendor Automation"
    app_env: AppEnvironment = AppEnvironment.LOCAL
    app_base_url: str = "http://localhost:3000"
    log_level: str = "INFO"
    api_v1_prefix: str = "/api/v1"

    database_url: str
    session_secret: SecretStr
    token_encryption_key: SecretStr
    api_internal_token: SecretStr = SecretStr("")
    session_ttl_minutes: int = 480
    session_cookie_name: str = "daraz_admin_session"
    cookie_secure: bool | None = None
    cors_origins: str = ""

    admin_username: str | None = None
    admin_password_bootstrap: SecretStr | None = None

    daraz_base_url: str | None = None
    daraz_app_key: SecretStr | None = None
    daraz_app_secret: SecretStr | None = None
    daraz_access_token: SecretStr | None = None
    daraz_refresh_token: SecretStr | None = None
    daraz_shop_id: str | None = None

    google_service_account_file: Path | None = None
    google_sheet_sarlz_spreadsheet_id: str | None = None
    google_sheet_evomtf_spreadsheet_id: str | None = None
    google_sheet_sarlz_tab: str = "Consolidated Inventory"
    google_sheet_evomtf_tab: str = "Consolidated Inventory"
    sheets_data_mode: SheetsDataMode = SheetsDataMode.GOOGLE
    sheets_fixture_dir: Path | None = None
    sheets_sync_interval_seconds: int = 900
    worker_scheduler_enabled: bool = False

    whatsapp_service_url: str | None = None
    whatsapp_internal_token: SecretStr = SecretStr("")
    whatsapp_group_jid: str | None = None
    whatsapp_session_dir: Path | None = None
    whatsapp_session_encryption_key: SecretStr | None = None
    whatsapp_enable_connection: bool = False
    whatsapp_dry_run: bool = True

    @field_validator(
        "admin_username",
        "admin_password_bootstrap",
        "daraz_base_url",
        "daraz_app_key",
        "daraz_app_secret",
        "daraz_access_token",
        "daraz_refresh_token",
        "daraz_shop_id",
        "google_service_account_file",
        "google_sheet_sarlz_spreadsheet_id",
        "google_sheet_evomtf_spreadsheet_id",
        "sheets_fixture_dir",
        "whatsapp_service_url",
        "whatsapp_group_jid",
        "whatsapp_session_dir",
        "whatsapp_session_encryption_key",
        mode="before",
    )
    @classmethod
    def empty_string_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("session_secret", "token_encryption_key")
    @classmethod
    def validate_secret_strength(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("secret values must be at least 32 characters")
        return value

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        allowed = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}
        normalized = value.upper()
        if normalized not in allowed:
            raise ValueError(f"LOG_LEVEL must be one of {sorted(allowed)}")
        return normalized

    @field_validator("sheets_sync_interval_seconds")
    @classmethod
    def validate_sync_interval(cls, value: int) -> int:
        if value < 60:
            raise ValueError("SHEETS_SYNC_INTERVAL_SECONDS must be at least 60")
        return value

    @property
    def is_production(self) -> bool:
        return self.app_env is AppEnvironment.PRODUCTION

    @property
    def secure_cookie(self) -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        return self.is_production

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
