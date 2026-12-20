from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class DarazOrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    platform_order_item_id: str
    platform_item_id: str | None
    platform_sku_id: str | None
    seller_sku: str | None
    title: str
    variation: dict[str, Any] | None
    variation_key: str | None
    color_family_raw: str | None
    color_family_normalized: str | None
    color_extraction_status: str
    match_status: str
    matched_mapping_id: UUID | None = None
    qty: int
    allocated_qty: int = 0
    unit_price: Decimal | None
    paid_price: Decimal | None
    item_status: str | None
    created_at: datetime
    updated_at: datetime


class OrderStatusHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    old_status: str | None
    new_status: str
    old_normalized_status: str | None
    new_normalized_status: str
    source: str
    event_at: datetime
    created_at: datetime


class DarazOrderSummaryOut(BaseModel):
    id: UUID
    channel_id: UUID
    channel_code: str
    channel_name: str
    platform_order_id: str
    order_number: str | None
    platform_status: str
    normalized_status: str
    platform_statuses: list[str]
    payment_method: str | None
    currency: str
    total_amount: Decimal | None
    shipping_region: str | None
    shipping_city: str | None
    platform_created_at: datetime | None
    platform_updated_at: datetime | None
    ingest_source: str
    first_seen_at: datetime
    last_synced_at: datetime
    items_count: int
    missing_color_count: int
    ambiguous_color_count: int
    color_values_raw: list[str]
    total_qty: int = 0
    allocated_qty: int = 0
    first_item_title: str | None = None
    fulfilment: str = "to_allocate"
    fulfilment_label: str = ""
    fulfilment_reason: str | None = None
    fulfilment_vendors: list[dict[str, Any]] = []


class DarazOrderDetailOut(DarazOrderSummaryOut):
    items: list[DarazOrderItemOut]
    status_history: list[OrderStatusHistoryOut]


class DarazOrderListOut(BaseModel):
    items: list[DarazOrderSummaryOut]
    total: int
    limit: int
    offset: int


class DarazSyncRequest(BaseModel):
    lookback_days: int | None = Field(default=None, ge=1, le=3650)
    force_full_backfill: bool = False


class DarazReconcileRequest(BaseModel):
    lookback_days: int | None = Field(default=None, ge=1, le=3650)


class DarazSyncRunOut(BaseModel):
    id: UUID
    channel_id: UUID
    channel_code: str
    channel_name: str
    status: str
    ingest_source: str
    query_mode: str
    orders_fetched: int
    orders_created: int
    orders_updated: int
    items_upserted: int
    missing_color_items: int
    ambiguous_color_items: int
    quarantined_items: int
    warnings_count: int
    error_summary: str | None
    started_at: datetime
    finished_at: datetime | None


class DarazChannelHealthOut(BaseModel):
    id: UUID
    code: str
    name: str
    region: str
    base_url: str
    shop_id: str | None
    seller_id: str | None = None
    has_refresh_token: bool = False
    access_token_configured: bool = False
    refresh_token_configured: bool = False
    status: str
    active: bool
    token_expires_at: datetime | None
    poll_watermark_at: datetime | None
    last_reconciled_at: datetime | None
    last_sync_run_id: UUID | None
    last_sync_status: str | None
    last_sync_at: datetime | None


class DarazIntegrationHealthOut(BaseModel):
    mode: str
    base_url: str
    redirect_uri: str
    app_key_configured: bool
    app_secret_configured: bool
    access_token_configured: bool
    refresh_token_configured: bool
    fixture_directory_configured: bool
    ready: bool
    channels: list[DarazChannelHealthOut]


class DarazOAuthStartOut(BaseModel):
    authorize_url: str
    redirect_uri: str
    channel_code: str
    expires_at: datetime


class DarazOAuthCallbackOut(BaseModel):
    status: str
    message: str
    channel: DarazChannelHealthOut
