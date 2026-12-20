from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.daraz import DarazIntegrationHealthOut


class StockLevelOut(BaseModel):
    column_key: str
    owner_code: str
    owner_name: str
    is_personal: bool
    qty: int


class OwnerTotalOut(BaseModel):
    owner_code: str
    owner_name: str
    is_personal: bool
    qty: int


class InventoryItemOut(BaseModel):
    id: UUID
    source_id: UUID
    source_key: str
    source_name: str
    name: str
    normalized_name: str
    external_key: str
    identity_fingerprint: str
    identity_status: str
    source_row_number: int
    variation_text_raw: str | None
    variation_text_normalized: str | None
    parsed_variations: list[dict[str, Any]]
    color_values_raw: list[str]
    color_values_normalized: list[str]
    category_path: str | None
    owner_code: str | None
    owner_name: str | None
    purchase_rate: Decimal | None
    rate_available: bool
    payable_eligible: bool
    currency: str
    reported_total_quantity: int | None
    total_quantity_validation: str
    active: bool
    stock_levels: list[StockLevelOut]
    owner_totals: list[OwnerTotalOut]
    last_synced_at: datetime


class InventoryItemListOut(BaseModel):
    items: list[InventoryItemOut]
    total: int
    limit: int
    offset: int


class InventorySourceOut(BaseModel):
    id: UUID
    key: str
    name: str
    spreadsheet_id_env_ref: str
    tab_name: str
    read_only: bool
    active: bool
    schema_signature: str | None
    last_sync_run_id: UUID | None
    last_sync_status: str | None
    last_sync_at: datetime | None


class InventoryWarningGroupOut(BaseModel):
    source_key: str
    source_name: str
    run_id: UUID
    status: str
    started_at: datetime
    finished_at: datetime | None
    warnings: list[dict[str, Any]]
    error_summary: str | None


class SyncRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_key: str
    source_name: str
    status: str
    rows_read: int
    items_created: int
    items_updated: int
    items_deactivated: int
    category_rows_skipped: int
    warnings_count: int
    error_summary: str | None
    started_at: datetime
    finished_at: datetime | None


class SyncResponse(BaseModel):
    runs: list[SyncRunOut]


class SourceHealthOut(BaseModel):
    source_key: str
    source_name: str
    last_sync_run_id: UUID | None
    last_sync_status: str | None
    last_sync_at: datetime | None
    schema_signature: str | None


class IntegrationHealthOut(BaseModel):
    sheets_mode: str
    read_only_scope: str
    service_account_file_configured: bool
    sarlz_spreadsheet_id_configured: bool
    evo_mtf_spreadsheet_id_configured: bool
    fixture_directory_configured: bool
    ready: bool
    sources: list[SourceHealthOut]
    daraz: DarazIntegrationHealthOut | None = None


class PaginationQuery(BaseModel):
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)
