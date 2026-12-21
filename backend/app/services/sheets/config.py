from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from app.core.config import Settings
from app.core.errors import SheetsSchemaError
from app.models.enums import SourceKey, VendorCode
from app.services.sheets.constants import (
    EVO_MTF_QUANTITY_COLUMNS,
    HEADER_SCAN_LIMIT,
    KNOWN_CATEGORY_HEADINGS,
    NON_STOCK_COLUMNS,
    SARLZ_QUANTITY_COLUMNS,
)

if TYPE_CHECKING:
    from app.models.inventory import InventorySource


@dataclass(frozen=True)
class QuantityColumn:
    header: str
    owner_code: VendorCode


@dataclass(frozen=True)
class SourceConfig:
    key: str
    name: str
    spreadsheet_id_env_ref: str
    tab_name: str
    product_header: str
    rate_header: str
    variation_header: str
    total_quantity_header: str
    quantity_columns: tuple[QuantityColumn, ...]
    non_stock_headers: tuple[str, ...]
    category_headings: tuple[str, ...]
    default_owner_code: VendorCode | None

    @property
    def required_headers(self) -> tuple[str, ...]:
        headers = [
            self.product_header,
            self.rate_header,
            self.variation_header,
            self.total_quantity_header,
        ]
        headers.extend(column.header for column in self.quantity_columns)
        headers.extend(self.non_stock_headers)
        return tuple(dict.fromkeys(headers))

    @property
    def quantity_headers(self) -> tuple[str, ...]:
        return tuple(column.header for column in self.quantity_columns)

    @property
    def owner_codes(self) -> tuple[VendorCode, ...]:
        return tuple(dict.fromkeys(column.owner_code for column in self.quantity_columns))


def _quantity_columns_from_map(source: "InventorySource") -> tuple[QuantityColumn, ...]:
    raw_columns = source.column_map.get("quantity_columns")
    if not isinstance(raw_columns, list) or not raw_columns:
        raise SheetsSchemaError(f"Inventory source {source.key} has no quantity columns configured")
    columns: list[QuantityColumn] = []
    for raw_column in raw_columns:
        if not isinstance(raw_column, dict):
            raise SheetsSchemaError(f"Inventory source {source.key} has an invalid quantity map")
        header = raw_column.get("column")
        owner_code = raw_column.get("owner_code")
        if not isinstance(header, str) or not header.strip():
            raise SheetsSchemaError(f"Inventory source {source.key} has an invalid quantity header")
        if not isinstance(owner_code, str):
            raise SheetsSchemaError(
                f"Inventory source {source.key} has an invalid owner for {header}"
            )
        try:
            owner = VendorCode(owner_code)
        except (ValueError, TypeError) as exc:
            raise SheetsSchemaError(
                f"Inventory source {source.key} has an invalid owner for {header}"
            ) from exc
        columns.append(QuantityColumn(header=header, owner_code=owner))
    return tuple(columns)


def configured_tab(source: "InventorySource", settings: Settings) -> str:
    fields = {"sarlz": "google_sheet_sarlz_tab", "evo_mtf": "google_sheet_evomtf_tab"}
    field = fields.get(source.key)
    if field and field in settings.model_fields_set:
        tab = str(getattr(settings, field)).strip()
        if not tab:
            raise SheetsSchemaError(f"The configured tab name for {source.key} is empty")
        return tab
    return source.tab_name


def source_config_from_model(source: "InventorySource") -> SourceConfig:
    column_map: dict[str, Any] = source.column_map
    required_keys = ("item", "rate", "variation", "total_quantity_validation")
    missing = [key for key in required_keys if not isinstance(column_map.get(key), str)]
    if missing:
        raise SheetsSchemaError(
            f"Inventory source {source.key} is missing column map keys: {', '.join(missing)}"
        )

    default_owner_code: VendorCode | None = None
    if source.default_owner is not None:
        try:
            default_owner_code = VendorCode(source.default_owner.code)
        except ValueError as exc:
            raise SheetsSchemaError(
                f"Inventory source {source.key} has an invalid default owner"
            ) from exc

    non_stock = column_map.get("non_stock_columns", [])
    if not isinstance(non_stock, list) or not all(isinstance(item, str) for item in non_stock):
        raise SheetsSchemaError(
            f"Inventory source {source.key} has an invalid non-stock column map"
        )

    category_headings = source.category_headings
    if not isinstance(category_headings, list) or not all(
        isinstance(item, str) for item in category_headings
    ):
        raise SheetsSchemaError(
            f"Inventory source {source.key} has invalid category heading configuration"
        )

    return SourceConfig(
        key=source.key,
        name=source.name,
        spreadsheet_id_env_ref=source.spreadsheet_id_env_ref,
        tab_name=source.tab_name,
        product_header=column_map["item"],
        rate_header=column_map["rate"],
        variation_header=column_map["variation"],
        total_quantity_header=column_map["total_quantity_validation"],
        quantity_columns=_quantity_columns_from_map(source),
        non_stock_headers=tuple(non_stock),
        category_headings=tuple(category_headings),
        default_owner_code=default_owner_code,
    )


def _column_map(
    quantity_columns: tuple[QuantityColumn, ...],
    non_stock_columns: tuple[str, ...] = (),
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "item": "ITEM",
        "rate": "Vendor Price",
        "variation": "VARIATIONS",
        "total_quantity_validation": "Total Quantity",
        "quantity_columns": [
            {"column": column.header, "owner_code": column.owner_code.value}
            for column in quantity_columns
        ],
    }
    if non_stock_columns:
        payload["non_stock_columns"] = list(non_stock_columns)
    return payload


SARLZ_SOURCE_CONFIG = SourceConfig(
    key=SourceKey.SARLZ.value,
    name="Daraz Hisaab Automation",
    spreadsheet_id_env_ref="GOOGLE_SHEET_SARLZ_SPREADSHEET_ID",
    tab_name="Consolidated Inventory",
    product_header="ITEM",
    rate_header="Vendor Price",
    variation_header="VARIATIONS",
    total_quantity_header="Total Quantity",
    quantity_columns=tuple(
        QuantityColumn(header=header, owner_code=VendorCode.SARLZ)
        for header in SARLZ_QUANTITY_COLUMNS
    ),
    non_stock_headers=(),
    category_headings=KNOWN_CATEGORY_HEADINGS,
    default_owner_code=VendorCode.SARLZ,
)

EVO_MTF_SOURCE_CONFIG = SourceConfig(
    key=SourceKey.EVO_MTF.value,
    name="Evo & MTF",
    spreadsheet_id_env_ref="GOOGLE_SHEET_EVOMTF_SPREADSHEET_ID",
    tab_name="Consolidated Inventory",
    product_header="ITEM",
    rate_header="Vendor Price",
    variation_header="VARIATIONS",
    total_quantity_header="Total Quantity",
    quantity_columns=(
        QuantityColumn(header=EVO_MTF_QUANTITY_COLUMNS[0], owner_code=VendorCode.EVO),
        QuantityColumn(header=EVO_MTF_QUANTITY_COLUMNS[1], owner_code=VendorCode.MTF),
    ),
    non_stock_headers=NON_STOCK_COLUMNS,
    category_headings=KNOWN_CATEGORY_HEADINGS,
    default_owner_code=None,
)

SOURCE_SPECS: dict[str, SourceConfig] = {
    SARLZ_SOURCE_CONFIG.key: SARLZ_SOURCE_CONFIG,
    EVO_MTF_SOURCE_CONFIG.key: EVO_MTF_SOURCE_CONFIG,
}

SOURCE_COLUMN_MAPS: dict[str, dict[str, Any]] = {
    SARLZ_SOURCE_CONFIG.key: _column_map(SARLZ_SOURCE_CONFIG.quantity_columns),
    EVO_MTF_SOURCE_CONFIG.key: _column_map(
        EVO_MTF_SOURCE_CONFIG.quantity_columns, EVO_MTF_SOURCE_CONFIG.non_stock_headers
    ),
}

HEADER_DETECTION_CONFIG = {
    "strategy": "required_headers",
    "max_scan_rows": HEADER_SCAN_LIMIT,
}
