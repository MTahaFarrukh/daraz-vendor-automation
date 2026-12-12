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

export type IntegrationHealth = {
  sheets_mode: string;
  read_only_scope: string;
  service_account_file_configured: boolean;
  sarlz_spreadsheet_id_configured: boolean;
  evo_mtf_spreadsheet_id_configured: boolean;
  fixture_directory_configured: boolean;
  ready: boolean;
  sources: SourceHealth[];
};

export type ApiErrorBody = {
  error?: {
    code?: string;
    message?: string;
    request_id?: string;
  };
};
