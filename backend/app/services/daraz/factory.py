from dataclasses import dataclass

from app.core.config import DarazDataMode, Settings
from app.core.errors import ConfigurationError
from app.services.daraz.client import (
    DEFAULT_DARAZ_BASE_URL,
    DarazClientAdapter,
    FixtureDarazClient,
    HttpDarazClient,
)


def build_daraz_client(settings: Settings) -> DarazClientAdapter:
    if settings.daraz_data_mode is DarazDataMode.FIXTURES:
        if settings.is_production:
            raise ConfigurationError("Fixture Daraz mode is not allowed in production")
        if settings.daraz_fixture_dir is None:
            raise ConfigurationError("DARAZ_FIXTURE_DIR is required in fixture mode")
        return FixtureDarazClient(settings.daraz_fixture_dir)

    if settings.daraz_app_key is None or settings.daraz_app_secret is None:
        raise ConfigurationError(
            "Daraz API credentials are not configured. Set DARAZ_APP_KEY and DARAZ_APP_SECRET."
        )
    return HttpDarazClient(
        app_key=settings.daraz_app_key.get_secret_value(),
        app_secret=settings.daraz_app_secret.get_secret_value(),
        base_url=settings.daraz_base_url or DEFAULT_DARAZ_BASE_URL,
        timeout_seconds=settings.daraz_request_timeout_seconds,
    )


@dataclass(frozen=True)
class DarazConfigurationHealth:
    mode: str
    base_url: str
    app_key_configured: bool
    app_secret_configured: bool
    access_token_configured: bool
    refresh_token_configured: bool
    fixture_directory_configured: bool
    ready: bool


def daraz_configuration_health(settings: Settings) -> DarazConfigurationHealth:
    fixture_dir_ok = bool(settings.daraz_fixture_dir and settings.daraz_fixture_dir.is_dir())
    app_key_ok = settings.daraz_app_key is not None
    app_secret_ok = settings.daraz_app_secret is not None
    access_ok = settings.daraz_access_token is not None
    refresh_ok = settings.daraz_refresh_token is not None

    if settings.daraz_data_mode is DarazDataMode.FIXTURES:
        ready = fixture_dir_ok
    else:
        ready = app_key_ok and app_secret_ok

    return DarazConfigurationHealth(
        mode=settings.daraz_data_mode.value,
        base_url=settings.daraz_base_url or DEFAULT_DARAZ_BASE_URL,
        app_key_configured=app_key_ok,
        app_secret_configured=app_secret_ok,
        access_token_configured=access_ok,
        refresh_token_configured=refresh_ok,
        fixture_directory_configured=fixture_dir_ok,
        ready=ready,
    )
