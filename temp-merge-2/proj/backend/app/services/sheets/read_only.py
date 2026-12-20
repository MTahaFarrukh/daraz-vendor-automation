import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.core.errors import ConfigurationError, SheetsReadError
from app.services.sheets.constants import SHEETS_READONLY_SCOPE

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SheetReadRequest:
    source_key: str
    spreadsheet_id: str
    tab_name: str


class SheetsReadOnlyAdapter(Protocol):
    def read_values(self, request: SheetReadRequest) -> list[list[Any]]: ...


def _quoted_tab(tab_name: str) -> str:
    escaped = tab_name.replace("'", "''")
    return f"'{escaped}'"


class GoogleSheetsReadOnlyClient:
    def __init__(
        self,
        service_account_file: Path,
        service: Any | None = None,
    ) -> None:
        self._service_account_file = service_account_file
        self._service = service

    @classmethod
    def from_service_account(cls, service_account_file: Path) -> "GoogleSheetsReadOnlyClient":
        if not service_account_file.is_file():
            raise ConfigurationError(
                "GOOGLE_SERVICE_ACCOUNT_FILE does not point to a readable service-account JSON file"
            )
        return cls(service_account_file=service_account_file)

    def _get_service(self) -> Any:
        if self._service is None:
            if not self._service_account_file.is_file():
                raise ConfigurationError(
                    "GOOGLE_SERVICE_ACCOUNT_FILE does not point to a readable "
                    "service-account JSON file"
                )
            credentials = Credentials.from_service_account_file(
                str(self._service_account_file),
                scopes=[SHEETS_READONLY_SCOPE],
            )
            self._service = build(
                "sheets",
                "v4",
                credentials=credentials,
                cache_discovery=False,
            )
        return self._service

    def read_values(self, request: SheetReadRequest) -> list[list[Any]]:
        if not request.spreadsheet_id:
            raise ConfigurationError(
                f"Spreadsheet ID is not configured for source {request.source_key}"
            )
        try:
            response = (
                self._get_service()
                .spreadsheets()
                .values()
                .get(
                    spreadsheetId=request.spreadsheet_id,
                    range=_quoted_tab(request.tab_name),
                    majorDimension="ROWS",
                    valueRenderOption="FORMATTED_VALUE",
                )
                .execute()
            )
        except HttpError as exc:
            logger.warning(
                "Google Sheets read failed for source %s: status=%s",
                request.source_key,
                getattr(exc.resp, "status", "unknown"),
            )
            raise SheetsReadError(
                f"Google Sheets read failed for source {request.source_key}"
            ) from exc
        values = response.get("values", [])
        if not isinstance(values, list):
            raise SheetsReadError("Google Sheets returned an invalid values payload")
        return values
