import json
from pathlib import Path
from typing import Any

from app.core.errors import ConfigurationError, SheetsReadError
from app.services.sheets.read_only import SheetReadRequest


class FixtureSheetsReader:
    def __init__(self, fixture_dir: Path) -> None:
        if not fixture_dir.is_dir():
            raise ConfigurationError("SHEETS_FIXTURE_DIR does not point to a readable directory")
        self._fixture_dir = fixture_dir

    def read_values(self, request: SheetReadRequest) -> list[list[Any]]:
        path = self._fixture_dir / f"{request.source_key}.json"
        if not path.is_file():
            raise SheetsReadError(f"Missing sheet fixture for source {request.source_key}")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SheetsReadError(
                f"Unable to read sheet fixture for source {request.source_key}"
            ) from exc
        values = payload.get("values") if isinstance(payload, dict) else payload
        if not isinstance(values, list):
            raise SheetsReadError(
                f"Sheet fixture for source {request.source_key} must contain a values list"
            )
        if not all(isinstance(row, list) for row in values):
            raise SheetsReadError(
                f"Sheet fixture for source {request.source_key} contains a non-list row"
            )
        return values
