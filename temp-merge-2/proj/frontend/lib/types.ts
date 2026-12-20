export type User = {
  id: string;
  username: string;
  role: string;
  active: boolean;
};

export type StockLevel = {
  column_key: string;
  owner_code: string;
  owner_name: string;
  is_personal: boolean;
  qty: number;
};

export type OwnerTotal = {
  owner_code: string;
  owner_name: string;
  is_personal: boolean;
  qty: number;
};

export type ParsedVariation = {
  name: string | null;
  name_normalized: string | null;
  value: string;
};

export type InventoryItem = {
  id: string;
  source_id: string;
  source_key: string;
  source_name: string;
  name: string;
  normalized_name: string;
  external_key: string;
  identity_fingerprint: string;
  identity_status: string;
  source_row_number: number;
  variation_text_raw: string | null;
  variation_text_normalized: string | null;
  parsed_variations: ParsedVariation[];
  color_values_raw: string[];
  total_qty: number;
  color_values_normalized: string[];
  category_path: string | null;
  owner_code: string | null;
  owner_name: string | null;
  purchase_rate: string | null;
  rate_available: boolean;
  payable_eligible: boolean;
  currency: string;
  reported_total_quantity: number | null;
  total_quantity_validation: string;
  active: boolean;
  stock_levels: StockLevel[];
  owner_totals: OwnerTotal[];
  last_synced_at: string;
};

export type InventoryItemList = {
  items: InventoryItem[];
  total: number;
  limit: number;
  offset: number;
};

export type InventorySource = {
  id: string;
  key: string;
  name: string;
  spreadsheet_id_env_ref: string;
  tab_name: string;
  read_only: boolean;
  active: boolean;
  schema_signature: string | null;
  last_sync_run_id: string | null;
  last_sync_status: string | null;
  last_sync_at: string | null;
};

export type SyncRun = {
  id: string;
  source_key: string;
  source_name: string;
  status: string;
  rows_read: number;
  items_created: number;
  items_updated: number;
  items_deactivated: number;
  category_rows_skipped: number;
  warnings_count: number;
  error_summary: string | null;
  started_at: string;
  finished_at: string | null;
};

export type SyncResponse = {
  runs: SyncRun[];
};

export type ValidationWarning = {
  code: string;
  message: string;
  row_number: number | null;
  column: string | null;
  value: string | null;
  severity: string;
};

export type WarningGroup = {
  source_key: string;
  source_name: string;
  run_id: string;
  status: string;
  started_at: string;
  finished_at: string | null;
  warnings: ValidationWarning[];
  error_summary: string | null;
};

export type SourceHealth = {
  source_key: string;
  source_name: string;
  last_sync_run_id: string | null;
  last_sync_status: string | null;
  last_sync_at: string | null;
  schema_signature: string | null;
};

export type DarazChannelHealth = {
  id: string;
  code: string;
  name: string;
  region: string;
  base_url: string;
  shop_id: string | null;
  seller_id: string | null;
  has_refresh_token: boolean;
  access_token_configured: boolean;
  refresh_token_configured: boolean;
  status: string;
  active: boolean;
  token_expires_at: string | null;
  poll_watermark_at: string | null;
  last_reconciled_at: string | null;
  last_sync_run_id: string | null;
  last_sync_status: string | null;
  last_sync_at: string | null;
};

export type DarazIntegrationHealth = {
  mode: string;
  base_url: string;
  redirect_uri: string;
  app_key_configured: boolean;
  app_secret_configured: boolean;
  access_token_configured: boolean;
  refresh_token_configured: boolean;
  fixture_directory_configured: boolean;
  ready: boolean;
  channels: DarazChannelHealth[];
};

export type DarazOAuthStart = {
  authorize_url: string;
  redirect_uri: string;
  channel_code: string;
  expires_at: string;
};

export type IntegrationHealth = {
  sheets_mode: string;
  read_only_scope: string;
  service_account_file_configured: boolean;
  sarlz_spreadsheet_id_configured: boolean;
  evo_mtf_spreadsheet_id_configured: boolean;
  fixture_directory_configured: boolean;
  ready: boolean;
  sources: SourceHealth[];
  daraz?: DarazIntegrationHealth | null;
};

export type DarazOrderItem = {
  id: string;
  platform_order_item_id: string;
  platform_item_id: string | null;
  platform_sku_id: string | null;
  seller_sku: string | null;
  title: string;
  variation: Record<string, unknown> | null;
  variation_key: string | null;
  color_family_raw: string | null;
  color_family_normalized: string | null;
  color_extraction_status: string;
  match_status: string;
  matched_mapping_id: string | null;
  qty: number;
  allocated_qty: number;
  unit_price: string | null;
  paid_price: string | null;
  item_status: string | null;
  created_at: string;
  updated_at: string;
};

export type OrderStatusHistory = {
  id: string;
  old_status: string | null;
  new_status: string;
  old_normalized_status: string | null;
  new_normalized_status: string;
  source: string;
  event_at: string;
  created_at: string;
};

export type DarazOrderSummary = {
  id: string;
  channel_id: string;
  channel_code: string;
  channel_name: string;
  platform_order_id: string;
  order_number: string | null;
  platform_status: string;
  normalized_status: string;
  platform_statuses: string[];
  payment_method: string | null;
  currency: string;
  total_amount: string | null;
  shipping_region: string | null;
  shipping_city: string | null;
  platform_created_at: string | null;
  platform_updated_at: string | null;
  ingest_source: string;
  first_seen_at: string;
  last_synced_at: string;
  items_count: number;
  missing_color_count: number;
  ambiguous_color_count: number;
  color_values_raw: string[];
  total_qty: number;
  allocated_qty: number;
  first_item_title: string | null;
  fulfilment: FulfilmentStatus;
  fulfilment_label: string;
  fulfilment_reason: string | null;
  fulfilment_vendors: { code: string; is_personal: boolean }[];
};

export type DarazOrderDetail = DarazOrderSummary & {
  items: DarazOrderItem[];
  status_history: OrderStatusHistory[];
};

export type DarazOrderList = {
  items: DarazOrderSummary[];
  total: number;
  limit: number;
  offset: number;
};

export type DarazSyncRun = {
  id: string;
  channel_id: string;
  channel_code: string;
  channel_name: string;
  status: string;
  ingest_source: string;
  query_mode: string;
  orders_fetched: number;
  orders_created: number;
  orders_updated: number;
  items_upserted: number;
  missing_color_items: number;
  ambiguous_color_items: number;
  quarantined_items: number;
  warnings_count: number;
  error_summary: string | null;
  started_at: string;
  finished_at: string | null;
};

export type MatchingCandidate = {
  inventory_item_id: string;
  source_id: string;
  source_key: string | null;
  source_name: string | null;
  name: string;
  variation_text_raw: string | null;
  color_values_raw: string[];
  color_values_normalized: string[];
  identity_status: string;
  duplicate_inventory_identity: boolean;
  owner_code: string | null;
  owner_name: string | null;
  purchase_rate: string | null;
  available_stock: number;
  stock_sufficient: boolean;
  payable_eligible: boolean;
  prior_source_decisions: number;
  confidence: number;
  confidence_breakdown: Record<string, unknown>;
};

export type MatchingReview = {
  id: string;
  order_item_id: string;
  order_id: string;
  platform_order_id: string;
  channel_id: string;
  title: string;
  requested_quantity: number;
  seller_sku: string | null;
  variation_key: string | null;
  color_family_raw: string | null;
  color_family_normalized: string | null;
  color_extraction_status: string;
  match_status: string;
  reason: string;
  status: string;
  candidates: MatchingCandidate[];
  resolution_mapping_id: string | null;
  resolved_by: string | null;
  resolution_notes: string | null;
  created_at: string;
  resolved_at: string | null;
};

export type MatchingReviewList = {
  items: MatchingReview[];
  total: number;
};

export type ProductMapping = {
  id: string;
  channel_id: string;
  identity_key: string;
  daraz_title: string;
  title_normalized: string;
  daraz_sku: string | null;
  color_family_raw: string;
  color_family_normalized: string;
  variation_key: string;
  variation_label: string | null;
  inventory_item_id: string;
  inventory_item_name: string | null;
  inventory_source_id: string;
  owner_id: string | null;
  is_personal: boolean;
  inventory_color_raw: string | null;
  inventory_color_normalized: string | null;
  color_match_mode: string;
  keywords: string[];
  aliases: string[];
  confidence: string;
  confidence_breakdown: Record<string, unknown>;
  source: string;
  status: string;
  version: number;
  supersedes_id: string | null;
  superseded_by_id: string | null;
  created_by: string;
  confirmed_by: string | null;
  confirmed_at: string | null;
  last_used_at: string | null;
  use_count: number;
  created_at: string;
  updated_at: string;
};

export type ProductMappingList = {
  items: ProductMapping[];
  total: number;
};

export type MappingAuditLog = {
  id: string;
  mapping_id: string;
  action: string;
  actor_type: string;
  actor_id: string;
  before_state: Record<string, unknown> | null;
  after_state: Record<string, unknown> | null;
  reason: string | null;
  created_at: string;
};

export type EvaluateMatchingResult = {
  evaluated: number;
  matched: number;
  needs_review: number;
};

export type ApiErrorBody = {
  error?: {
    code?: string;
    message?: string;
    request_id?: string;
  };
};

export type FulfilmentStatus = "attention" | "to_allocate" | "sourcing" | "to_send" | "sent" | "own_stock";
