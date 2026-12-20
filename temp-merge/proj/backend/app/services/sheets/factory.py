from dataclasses import dataclass

from app.core.config import Settings, SheetsDataMode
from app.core.errors import ConfigurationError
from app.services.sheets.config import SourceConfig
from app.services.sheets.constants import SHEETS_READONLY_SCOPE
from app.services.sheets.fixture import FixtureSheetsReader
from app.services.sheets.read_only import GoogleSheetsReadOnlyClient, SheetsReadOnlyAdapter


def build_sheets_reader(settings: Settings) -> SheetsReadOnlyAdapter:
    if settings.sheets_data_mode is SheetsDataMode.FIXTURES:
        if settings.is_production:
            raise ConfigurationError("Fixture sheet mode is not allowed in production")
        if settings.sheets_fixture_dir is None:
            raise ConfigurationError("SHEETS_FIXTURE_DIR is required in fixture mode")
        return FixtureSheetsReader(settings.sheets_fixture_dir)
    if settings.google_service_account_file is None:
        raise ConfigurationError(
            "Google Sheets is not configured. Set GOOGLE_SERVICE_ACCOUNT_FILE to the "
            "service-account JSON path, set both spreadsheet ID variables, and share both "
            "spreadsheets with the service-account email as Viewer."
        )
    return GoogleSheetsReadOnlyClient.from_service_account(settings.google_service_account_file)


def resolve_spreadsheet_id(settings: Settings, source: SourceConfig) -> str:
    if settings.sheets_data_mode is SheetsDataMode.FIXTURES:
        return source.key
    mapping = {
        "GOOGLE_SHEET_SARLZ_SPREADSHEET_ID": settings.google_sheet_sarlz_spreadsheet_id,
        "GOOGLE_SHEET_EVOMTF_SPREADSHEET_ID": settings.google_sheet_evomtf_spreadsheet_id,
    }
    spreadsheet_id = mapping.get(source.spreadsheet_id_env_ref)
    if not spreadsheet_id:
        raise ConfigurationError(
            f"{source.spreadsheet_id_env_ref} is not configured for source {source.name}"
        )
    return spreadsheet_id


@dataclass(frozen=True)
class SheetsConfigurationHealth:
    mode: str
    read_only_scope: str
    service_account_file_configured: bool
    sarlz_spreadsheet_id_configured: bool
    evo_mtf_spreadsheet_id_configured: bool
    fixture_directory_configured: bool
    ready: bool


def sheets_configuration_health(settings: Settings) -> SheetsConfigurationHealth:
    file_configured = bool(
        settings.google_service_account_file and settings.google_service_account_file.is_file()
    )
    if settings.sheets_data_mode is SheetsDataMode.FIXTURES:
        ready = bool(settings.sheets_fixture_dir and settings.sheets_fixture_dir.is_dir())
    else:
        ready = bool(
            file_configured
            and settings.google_sheet_sarlz_spreadsheet_id
            and settings.google_sheet_evomtf_spreadsheet_id
        )
    return SheetsConfigurationHealth(
        mode=settings.sheets_data_mode.value,
        read_only_scope=SHEETS_READONLY_SCOPE,
        service_account_file_configured=file_configured,
        sarlz_spreadsheet_id_configured=bool(settings.google_sheet_sarlz_spreadsheet_id),
        evo_mtf_spreadsheet_id_configured=bool(settings.google_sheet_evomtf_spreadsheet_id),
        fixture_directory_configured=bool(
            settings.sheets_fixture_dir and settings.sheets_fixture_dir.is_dir()
        ),
        ready=ready,
    )
