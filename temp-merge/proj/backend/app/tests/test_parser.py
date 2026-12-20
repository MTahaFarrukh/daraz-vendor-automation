import json
from pathlib import Path

from app.models.enums import IdentityStatus, TotalQuantityValidation
from app.services.sheets.config import EVO_MTF_SOURCE_CONFIG, SARLZ_SOURCE_CONFIG
from app.services.sheets.constants import SARLZ_QUANTITY_COLUMNS
from app.services.sheets.parser import ParsedWorkbook, parse_workbook

FIXTURE_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "sheets"


def _fixture(name: str) -> list[list[object]]:
    payload = json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))
    return payload["values"]


def _sarlz() -> ParsedWorkbook:
    return parse_workbook(_fixture("sarlz.json"), SARLZ_SOURCE_CONFIG)


def _evo() -> ParsedWorkbook:
    return parse_workbook(_fixture("evo_mtf.json"), EVO_MTF_SOURCE_CONFIG)


def test_sarlz_aggregation_includes_all_ten_columns() -> None:
    row = next(item for item in _sarlz().rows if item.name == "Premium Handbag")
    assert sum(row.quantities.values()) == 10
    assert row.quantities["Taha Qty"] == 3
    assert row.quantities["Zainab Qty"] == 4
    assert len(row.quantities) == len(SARLZ_QUANTITY_COLUMNS)
    assert row.reported_total_quantity == 10
    assert row.total_quantity_validation is TotalQuantityValidation.OK


def test_taha_qty_is_sarlz_owned_not_personal() -> None:
    assert all(
        column.owner_code.value == "SARLZ" for column in SARLZ_SOURCE_CONFIG.quantity_columns
    )


def test_evostore_and_mtf_are_separate_owners() -> None:
    row = next(item for item in _evo().rows if item.name == "Hybrid Lamp")
    assert row.quantities == {"EvoStore": 2, "MTF": 1}
    assert EVO_MTF_SOURCE_CONFIG.quantity_columns[0].owner_code.value == "EVO"
    assert EVO_MTF_SOURCE_CONFIG.quantity_columns[1].owner_code.value == "MTF"


def test_mtf_personal_row_is_tracked_without_owner_merge() -> None:
    row = next(item for item in _evo().rows if item.name == "MTF Personal Notebook")
    assert row.quantities["MTF"] == 3
    assert row.quantities["EvoStore"] == 0
    assert sum(row.quantities.values()) == row.reported_total_quantity


def test_total_quantity_is_validation_only() -> None:
    row = next(item for item in _sarlz().rows if item.name == "Gel Pen Set")
    assert row.quantities["Laiba Qty"] == 4
    assert sum(row.quantities.values()) == 5
    assert row.reported_total_quantity == 5


def test_blank_quantities_are_zero_and_missing_total_is_unavailable() -> None:
    row = next(item for item in _sarlz().rows if item.name == "Travel Kit Pro")
    assert row.quantities["Office Qty"] == 2
    assert row.quantities["SARLZ Qty"] == 0
    assert row.quantities["Taha Qty"] == 0
    assert row.reported_total_quantity is None
    assert row.total_quantity_validation is TotalQuantityValidation.MISSING


def test_invalid_quantity_produces_warning_and_zero() -> None:
    workbook = _sarlz()
    row = next(item for item in workbook.rows if item.name == "Office Chair")
    assert row.quantities["SARLZ Qty"] == 0
    warnings = [
        warning for warning in workbook.warnings if warning.code == "invalid_stock_quantity"
    ]
    assert warnings
    assert any(warning.column == "SARLZ Qty" for warning in warnings)


def test_mismatch_is_reported_without_altering_quantities() -> None:
    workbook = _sarlz()
    row = next(item for item in workbook.rows if item.name == "Office Chair")
    assert sum(row.quantities.values()) == 1
    assert row.reported_total_quantity == 5
    assert row.total_quantity_validation is TotalQuantityValidation.MISMATCH


def test_known_and_unknown_category_headings_are_excluded() -> None:
    workbook = _sarlz()
    names = {row.name for row in workbook.rows}
    assert "WOMEN BAGS" not in names
    assert "Travel Kits" not in names
    assert "PENS COLOURS" not in names
    assert workbook.category_rows_skipped == 3
    travel_kit = next(row for row in workbook.rows if row.name == "Travel Kit Pro")
    assert travel_kit.category_path == "Travel Kits"
    pens = next(row for row in workbook.rows if row.name == "Gel Pen Set")
    assert pens.category_path == "PENS COLOURS"


def test_duplicate_identity_rows_are_flagged_and_not_merged() -> None:
    workbook = _sarlz()
    duplicates = [
        row for row in workbook.rows if row.identity_status is IdentityStatus.DUPLICATE_UNRESOLVED
    ]
    assert len(duplicates) == 2
    assert len({row.external_key for row in duplicates}) == 2
    assert {row.external_key.split(":")[0] for row in duplicates} == {duplicates[0].fingerprint}
    assert any(warning.code == "duplicate_identity_fingerprint" for warning in workbook.warnings)


def test_vendor_price_is_rate_and_actual_price_is_not_used() -> None:
    row = next(item for item in _sarlz().rows if item.name == "Premium Handbag")
    assert str(row.purchase_rate) == "1250.50"
    evo_row = next(item for item in _evo().rows if item.name == "Evo Wireless Mouse")
    assert str(evo_row.purchase_rate) == "800.00"
    assert "Actual Price With Packing" in EVO_MTF_SOURCE_CONFIG.non_stock_headers


def test_invalid_vendor_price_blocks_payable_eligibility() -> None:
    headers = [
        "",
        "ITEM",
        "VARIATIONS",
        "Vendor Price",
        "Total Quantity",
        *SARLZ_QUANTITY_COLUMNS,
    ]
    row = ["", "Bad Rate Item", "Color: Black", "not-a-number", "1", *([0] * 10)]
    workbook = parse_workbook([headers, row], SARLZ_SOURCE_CONFIG)
    parsed = workbook.rows[0]
    assert parsed.purchase_rate is None
    assert any(warning.code == "invalid_vendor_price" for warning in workbook.warnings)


def test_unmapped_quantity_like_column_warns() -> None:
    headers = [
        "",
        "ITEM",
        "VARIATIONS",
        "Vendor Price",
        "Total Quantity",
        *SARLZ_QUANTITY_COLUMNS,
        "Extra Qty",
    ]
    row = ["", "Drift Item", "", "100", "1", *([0] * 10), "9"]
    workbook = parse_workbook([headers, row], SARLZ_SOURCE_CONFIG)
    assert any(warning.code == "unmapped_quantity_column" for warning in workbook.warnings)
