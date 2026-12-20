import hashlib
import json
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from app.core.errors import SheetsSchemaError
from app.models.enums import IdentityStatus, TotalQuantityValidation
from app.services.sheets.config import SourceConfig
from app.services.sheets.constants import HEADER_SCAN_LIMIT
from app.services.sheets.normalization import (
    identity_fingerprint,
    normalize_header,
    normalize_text,
    parse_variation_text,
)

NUMERIC_CLEANUP_PATTERN = re.compile(r"[\s,]")
CURRENCY_TOKENS = ("PKR", "Rs.", "Rs", "\u20a8", "\u00a3", "$")


@dataclass(frozen=True)
class ParseWarning:
    code: str
    message: str
    row_number: int | None = None
    column: str | None = None
    value: str | None = None
    severity: str = "warning"

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "row_number": self.row_number,
            "column": self.column,
            "value": self.value,
            "severity": self.severity,
        }


@dataclass
class ParsedInventoryRow:
    source_row_number: int
    name: str
    normalized_name: str
    variation_text_raw: str | None
    variation_text_normalized: str | None
    parsed_variations: list[dict[str, Any]]
    color_values_raw: list[str]
    color_values_normalized: list[str]
    category_path: str | None
    purchase_rate: Decimal | None
    quantities: dict[str, int]
    reported_total_quantity: int | None
    total_quantity_validation: TotalQuantityValidation
    raw_row: dict[str, Any]
    fingerprint: str
    identity_status: IdentityStatus = IdentityStatus.NORMAL
    duplicate_count: int = 1
    duplicate_occurrence: int = 1
    warnings: list[ParseWarning] = field(default_factory=list)

    @property
    def external_key(self) -> str:
        if self.duplicate_count == 1:
            return self.fingerprint
        return f"{self.fingerprint}:occurrence:{self.duplicate_occurrence}"


@dataclass(frozen=True)
class ParsedWorkbook:
    source: SourceConfig
    headers: tuple[str, ...]
    header_row_number: int
    header_signature: str
    rows: tuple[ParsedInventoryRow, ...]
    warnings: tuple[ParseWarning, ...]
    rows_read: int
    category_rows_skipped: int


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _has_any_value(values: list[Any]) -> bool:
    return any(_cell_text(value) for value in values)


def _detect_header_row(
    values: list[list[Any]], required_headers: tuple[str, ...]
) -> tuple[int, list[str], dict[str, int]]:
    required = {normalize_header(header) for header in required_headers}
    best_missing = set(required)
    best_headers: list[str] = []

    for row_index, row in enumerate(values[:HEADER_SCAN_LIMIT]):
        headers = [_cell_text(cell) for cell in row]
        normalized = [normalize_header(cell) for cell in headers]
        non_empty = [cell for cell in normalized if cell]
        if not non_empty:
            continue
        if len(non_empty) != len(set(non_empty)):
            duplicates = sorted({cell for cell in non_empty if non_empty.count(cell) > 1})
            if required.intersection(duplicates):
                raise SheetsSchemaError(
                    "Header row contains duplicate required columns: " + ", ".join(duplicates)
                )
        present = set(non_empty)
        missing = required - present
        if len(missing) < len(best_missing):
            best_missing = missing
            best_headers = headers
        if not missing:
            header_map: dict[str, int] = {}
            for index, header in enumerate(normalized):
                if header and header not in header_map:
                    header_map[header] = index
            return row_index, headers, header_map

    missing_text = ", ".join(
        sorted(
            required_headers[i]
            for i, h in enumerate(required_headers)
            if normalize_header(h) in best_missing
        )
    )
    if not missing_text:
        missing_text = ", ".join(sorted(best_missing))
    raise SheetsSchemaError(
        "Could not detect the source header row. Missing required columns: "
        f"{missing_text}. Found headers: {', '.join(cell for cell in best_headers if cell)}"
    )


def _clean_numeric_text(value: Any) -> str:
    text = _cell_text(value)
    for token in CURRENCY_TOKENS:
        text = text.replace(token, "")
    return NUMERIC_CLEANUP_PATTERN.sub("", text)


def _parse_money(value: Any) -> tuple[Decimal | None, ParseWarning | None]:
    text = _cell_text(value)
    if not text:
        return None, ParseWarning(
            code="missing_vendor_price",
            message="Vendor Price is blank; payable eligibility is blocked",
            value="",
        )
    cleaned = _clean_numeric_text(text)
    try:
        amount = Decimal(cleaned)
    except InvalidOperation:
        return None, ParseWarning(
            code="invalid_vendor_price",
            message="Vendor Price is not a valid number; payable eligibility is blocked",
            value=text,
        )
    if not amount.is_finite() or amount < 0:
        return None, ParseWarning(
            code="invalid_vendor_price",
            message="Vendor Price is negative or non-finite; payable eligibility is blocked",
            value=text,
        )
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), None


def _parse_quantity(value: Any, column: str) -> tuple[int, ParseWarning | None]:
    text = _cell_text(value)
    if not text:
        return 0, None
    cleaned = _clean_numeric_text(text)
    try:
        quantity = Decimal(cleaned)
    except InvalidOperation:
        return 0, ParseWarning(
            code="invalid_stock_quantity",
            message=f"{column} contains a non-numeric value; treated as zero",
            column=column,
            value=text,
        )
    if not quantity.is_finite() or quantity != quantity.to_integral_value():
        return 0, ParseWarning(
            code="invalid_stock_quantity",
            message=f"{column} is not a whole number; treated as zero",
            column=column,
            value=text,
        )
    if quantity < 0:
        return 0, ParseWarning(
            code="negative_stock_quantity",
            message=f"{column} is negative; treated as zero",
            column=column,
            value=text,
        )
    return int(quantity), None


def _parse_total(value: Any) -> tuple[int | None, TotalQuantityValidation, ParseWarning | None]:
    text = _cell_text(value)
    if not text:
        return (
            None,
            TotalQuantityValidation.MISSING,
            ParseWarning(
                code="missing_total_quantity",
                message="Total Quantity is blank; validation is unavailable and stock is unchanged",
                column="Total Quantity",
                value="",
            ),
        )
    cleaned = _clean_numeric_text(text)
    try:
        quantity = Decimal(cleaned)
    except InvalidOperation:
        return (
            None,
            TotalQuantityValidation.MISSING,
            ParseWarning(
                code="invalid_total_quantity",
                message="Total Quantity is not a valid number; validation is unavailable",
                column="Total Quantity",
                value=text,
            ),
        )
    if not quantity.is_finite() or quantity != quantity.to_integral_value() or quantity < 0:
        return (
            None,
            TotalQuantityValidation.MISSING,
            ParseWarning(
                code="invalid_total_quantity",
                message="Total Quantity is invalid; validation is unavailable",
                column="Total Quantity",
                value=text,
            ),
        )
    return int(quantity), TotalQuantityValidation.OK, None


def _looks_like_unknown_heading(
    name: str,
    rate: str,
    variation: str,
    total: str,
    quantity_values: list[str],
) -> bool:
    if not name or name != name.upper() or len(name) < 3:
        return False
    if not any(char.isalpha() for char in name) or any(char.isdigit() for char in name):
        return False
    return not any(
        [
            rate.strip(),
            variation.strip(),
            total.strip(),
            *[value.strip() for value in quantity_values],
        ]
    )


def _parse_data_row(
    row: list[Any],
    raw_headers: list[str],
    header_map: dict[str, int],
    source: SourceConfig,
    category_path: str | None,
) -> tuple[ParsedInventoryRow | None, list[ParseWarning], bool, str | None]:
    values = [_cell_text(cell) for cell in row]
    padded = values + [""] * max(0, len(raw_headers) - len(values))

    def cell(header: str) -> str:
        index = header_map[normalize_header(header)]
        return padded[index] if index < len(padded) else ""

    name = cell(source.product_header)
    rate_raw = cell(source.rate_header)
    variation_raw = cell(source.variation_header)
    total_raw = cell(source.total_quantity_header)
    quantity_values = [cell(column.header) for column in source.quantity_columns]

    if not name:
        if _has_any_value(padded):
            return (
                None,
                [
                    ParseWarning(
                        code="blank_product_name",
                        message="Row has data but no ITEM value; row skipped",
                    )
                ],
                False,
                category_path,
            )
        return None, [], False, category_path

    heading_key = normalize_header(name)
    if heading_key in {normalize_header(item) for item in source.category_headings}:
        return None, [], True, name

    if _looks_like_unknown_heading(
        name, rate_raw, variation_raw, total_raw, [value for value in quantity_values if value]
    ):
        return (
            None,
            [
                ParseWarning(
                    code="ambiguous_category_heading",
                    message=(
                        "Heading-like row skipped and not imported as a product; "
                        "category context was not changed"
                    ),
                    value=name,
                )
            ],
            True,
            category_path,
        )

    warnings: list[ParseWarning] = []
    purchase_rate, rate_warning = _parse_money(rate_raw)
    if rate_warning is not None:
        warnings.append(rate_warning)

    quantities: dict[str, int] = {}
    for column, raw_value in zip(source.quantity_columns, quantity_values, strict=True):
        quantity, quantity_warning = _parse_quantity(raw_value, column.header)
        quantities[column.header] = quantity
        if quantity_warning is not None:
            warnings.append(quantity_warning)

    reported_total, validation, total_warning = _parse_total(total_raw)
    if total_warning is not None:
        warnings.append(total_warning)

    calculated_total = sum(quantities.values())
    if reported_total is not None and calculated_total != reported_total:
        validation = TotalQuantityValidation.MISMATCH
        warnings.append(
            ParseWarning(
                code="total_quantity_mismatch",
                message=(
                    f"Total Quantity {reported_total} does not match mapped quantity sum "
                    f"{calculated_total}; quantities were not altered"
                ),
                column="Total Quantity",
                value=total_raw,
            )
        )

    variation_data = parse_variation_text(variation_raw)
    fingerprint = identity_fingerprint(source.key, name, variation_raw or "")
    variation_text_raw = variation_raw or None
    variation_text_normalized = normalize_text(variation_raw) or None

    return (
        ParsedInventoryRow(
            source_row_number=0,
            name=name,
            normalized_name=normalize_text(name),
            variation_text_raw=variation_text_raw,
            variation_text_normalized=variation_text_normalized,
            parsed_variations=[attribute.as_dict() for attribute in variation_data.attributes],
            color_values_raw=list(variation_data.color_values_raw),
            color_values_normalized=list(variation_data.color_values_normalized),
            category_path=category_path,
            purchase_rate=purchase_rate,
            quantities=quantities,
            reported_total_quantity=reported_total,
            total_quantity_validation=validation,
            raw_row={},
            fingerprint=fingerprint,
            warnings=warnings,
        ),
        warnings,
        False,
        category_path,
    )


def parse_workbook(values: list[list[Any]] | None, source: SourceConfig) -> ParsedWorkbook:
    if not values:
        raise SheetsSchemaError(f"Source {source.name} returned no values")
    header_row_index, raw_headers, header_map = _detect_header_row(values, source.required_headers)
    header_signature = hashlib.sha256(
        json.dumps([normalize_header(header) for header in raw_headers]).encode("utf-8")
    ).hexdigest()

    parsed_rows: list[ParsedInventoryRow] = []
    warnings: list[ParseWarning] = []
    rows_read = 0
    category_rows_skipped = 0
    category_path: str | None = None
    required_normalized = {normalize_header(header) for header in source.required_headers}
    for raw_header in raw_headers:
        normalized_header = normalize_header(raw_header)
        if (
            normalized_header
            and normalized_header not in required_normalized
            and any(token in normalized_header for token in ("qty", "quantity", "stock"))
        ):
            warnings.append(
                ParseWarning(
                    code="unmapped_quantity_column",
                    message=(
                        f"Unmapped quantity-like column {raw_header!r} was found. "
                        "It is not used for stock until explicitly mapped."
                    ),
                    row_number=header_row_index + 1,
                    column=raw_header,
                )
            )

    for offset, row in enumerate(values[header_row_index + 1 :], start=header_row_index + 2):
        if not _has_any_value(row):
            continue
        rows_read += 1
        parsed, row_warnings, is_heading, new_category = _parse_data_row(
            row=row,
            raw_headers=raw_headers,
            header_map=header_map,
            source=source,
            category_path=category_path,
        )
        warnings.extend(
            ParseWarning(
                code=warning.code,
                message=warning.message,
                row_number=offset,
                column=warning.column,
                value=warning.value,
                severity=warning.severity,
            )
            for warning in row_warnings
        )
        if is_heading:
            category_rows_skipped += 1
            if new_category is not None:
                category_path = new_category
            continue
        if parsed is not None:
            parsed.source_row_number = offset
            padded = [_cell_text(cell) for cell in row]
            parsed.raw_row = {
                "source_row_number": offset,
                "headers": raw_headers,
                "values": padded,
            }
            parsed.warnings = [
                ParseWarning(
                    code=warning.code,
                    message=warning.message,
                    row_number=offset,
                    column=warning.column,
                    value=warning.value,
                    severity=warning.severity,
                )
                for warning in parsed.warnings
            ]
            parsed_rows.append(parsed)

    by_fingerprint: dict[str, list[ParsedInventoryRow]] = {}
    for parsed_row in parsed_rows:
        by_fingerprint.setdefault(parsed_row.fingerprint, []).append(parsed_row)

    for fingerprint, group in by_fingerprint.items():
        if len(group) <= 1:
            continue
        group.sort(key=lambda item: item.source_row_number)
        row_numbers = ", ".join(str(item.source_row_number) for item in group)
        for index, item in enumerate(group, start=1):
            item.identity_status = IdentityStatus.DUPLICATE_UNRESOLVED
            item.duplicate_count = len(group)
            item.duplicate_occurrence = index
            item.warnings.append(
                ParseWarning(
                    code="duplicate_identity_fingerprint",
                    message=(
                        f"Duplicate identity fingerprint {fingerprint[:12]}... appears on rows "
                        f"{row_numbers}; rows are flagged and excluded from automatic allocation"
                    ),
                    row_number=item.source_row_number,
                )
            )
            warnings.append(
                ParseWarning(
                    code="duplicate_identity_fingerprint",
                    message=(
                        f"Duplicate identity fingerprint {fingerprint[:12]}... appears on rows "
                        f"{row_numbers}; no rows were merged"
                    ),
                    row_number=item.source_row_number,
                )
            )

    return ParsedWorkbook(
        source=source,
        headers=tuple(raw_headers),
        header_row_number=header_row_index + 1,
        header_signature=header_signature,
        rows=tuple(parsed_rows),
        warnings=tuple(warnings),
        rows_read=rows_read,
        category_rows_skipped=category_rows_skipped,
    )


class WorkbookParser:
    def parse(self, values: list[list[Any]] | None, source: SourceConfig) -> ParsedWorkbook:
        return parse_workbook(values, source)
