// Response shapes of the finance / sourcing / WhatsApp / dashboard endpoints.
// Money values are decimal strings (never floats).

export interface VendorRef {
  id: string;
  code: string;
  name: string;
  is_personal?: boolean;
}

export interface VendorBalance {
  id: string;
  code: string;
  name: string;
  is_personal: boolean;
  kind: "personal" | "external";
  active: boolean;
  accrued_total: string;
  paid_total: string;
  adjustments_total: string;
  balance: string;
  entry_count: number;
  last_entry_at: string | null;
}

export interface LedgerEntry {
  id: string;
  vendor: VendorRef;
  entry_type: string;
  amount: string;
  currency: string;
  effective_date: string;
  description: string;
  reference: string | null;
  allocation_id: string | null;
  order_id: string | null;
  order_item_id: string | null;
  sourcing_request_id: string | null;
  reverses_entry_id: string | null;
  created_by: string;
  created_at: string;
  is_reversed?: boolean;
  running_balance?: string;
}

export interface LedgerList {
  total: number;
  items: LedgerEntry[];
}

export interface LedgerSummary {
  total_payable: string;
  total_accrued: string;
  total_paid: string;
  sourcing_expenses: string;
  vendors: VendorBalance[];
}

export interface VendorStatement {
  vendor: VendorBalance;
  opening_balance: string;
  entries: LedgerEntry[];
  total: number;
  limit: number;
  offset: number;
}

export interface Allocation {
  id: string;
  order_id: string;
  order_item_id: string;
  kind: "inventory" | "sourced";
  vendor: VendorRef & { is_personal: boolean };
  qty: number;
  unit_vendor_price: string | null;
  payable_amount: string;
  is_personal: boolean;
  status: "confirmed" | "reversed";
  reversal_type: string | null;
  reversal_reason: string | null;
  reversed_by: string | null;
  reversed_at: string | null;
  note: string | null;
  created_by: string;
  created_at: string;
  snapshot: Record<string, unknown>;
}

export interface StockPool {
  vendor_id: string;
  vendor_code: string;
  vendor_name: string;
  is_personal: boolean;
  sheet_qty: number;
  reserved_qty: number;
  available_qty: number;
  shortage: number;
  imported_qty: number;
  accepted_qty: number;
  allocated_qty: number;
  reflected_qty: number;
  outstanding_qty: number;
  adjustment_qty: number;
  pending_difference: number;
  formula: string;
  explanation: string[];
  columns: { column_key: string; qty: number }[];
  eligible: boolean;
  can_allocate_partial: boolean;
  blockers: string[];
  will_create_payable: boolean;
  unit_vendor_price: string | null;
  payable_preview: string | null;
}

export interface AllocationCandidate {
  inventory_item_id: string;
  name: string;
  source_id: string;
  source_key: string;
  source_name: string;
  variation_text_raw: string | null;
  color_values_raw: string[];
  purchase_rate: string | null;
  rate_available: boolean;
  identity_status: string;
  confidence: number;
  confidence_breakdown: Record<string, unknown>;
  reasons: string[];
  match_confirmed: boolean;
  confirmed_mapping_id: string | null;
  pools: StockPool[];
}

export interface AllocationOptions {
  order_item_id: string;
  order_id: string;
  platform_order_id: string;
  title: string;
  color_family_raw: string | null;
  color_extraction_status: string;
  qty: number;
  allocated_qty: number;
  remaining_qty: number;
  candidates: AllocationCandidate[];
}

export interface OrderFinancials {
  order_id: string;
  allocations: Allocation[];
  ledger_entries: LedgerEntry[];
  net_payable_by_vendor: { vendor_id: string; code: string; name: string; net: string }[];
  net_payable_total: string;
}

export interface SourcingResponse {
  id: string;
  vendor_id: string | null;
  vendor_label: string;
  available_qty: number;
  unit_vendor_price: string | null;
  channel: string;
  raw_text: string | null;
  note: string | null;
  recorded_by: string;
  created_at: string;
}

export interface WhatsAppMessage {
  id: string;
  kind: "sourcing" | "order_dispatch";
  order_id: string | null;
  vendor_id: string | null;
  provider_status: string | null;
  platform_order_id?: string | null;
  vendor_name?: string | null;
  sourcing_request_id: string;
  body: string;
  body_hash: string;
  status: string;
  dry_run: boolean;
  created_by: string;
  approved_by: string | null;
  approved_at: string | null;
  attempt_count: number;
  sent_at: string | null;
  error_code: string | null;
  error_message: string | null;
  created_at: string;
}

export interface SourcingRequest {
  id: string;
  order_id: string;
  order_item_id: string;
  qty_required: number;
  status: "draft" | "awaiting_response" | "quoted" | "decided" | "cancelled";
  product: {
    title?: string;
    color_family_raw?: string;
    seller_sku?: string | null;
    platform_order_id?: string;
  };
  shortage_context: {
    checked_at?: string;
    pools?: { inventory_item: string; source: string; vendor: string; personal: boolean; available: number }[];
  };
  notes: string | null;
  chosen_vendor: VendorRef | null;
  chosen_qty: number | null;
  chosen_unit_price: string | null;
  decision_note: string | null;
  decided_by: string | null;
  decided_at: string | null;
  created_by: string;
  created_at: string;
  responses: SourcingResponse[];
  messages: WhatsAppMessage[];
  whatsapp?: {
    dry_run: boolean;
    service_configured: boolean;
    group_configured: boolean;
    can_send_for_real: boolean;
    preview_body: string;
  };
}

export interface WhatsAppStatus {
  dry_run: boolean;
  service_configured: boolean;
  group_configured: boolean;
  can_send_for_real: boolean;
  connection_enabled: boolean;
  group: { name: string | null; source: string | null; id_tail: string };
  service: {
    reachable: boolean;
    state: string;
    connected?: boolean;
    pairing_required?: boolean;
  };
}

export interface DashboardSummary {
  fulfilment: Record<"attention" | "to_allocate" | "sourcing" | "to_send" | "sent" | "own_stock", number>;
  fulfilment_labels: Record<string, string>;
  attention_orders: { id: string; platform_order_id: string; reason: string | null }[];
  failed_messages: {
    id: string;
    status: string;
    kind: string;
    order_id: string | null;
    sourcing_request_id: string | null;
    error_message: string | null;
    created_at: string;
  }[];
  integration_alerts: { area: string; severity: "error" | "warning"; message: string; href: string }[];
  orders_total: number;
  stock_pools_needing_decision: number;
  open_matching_reviews: number;
  open_sourcing_requests: number;
  vendor_balances: { code: string; name: string; is_personal: boolean; balance: string }[];
  total_payable: string | number;
}

export interface DispatchAllocation {
  allocation_id: string;
  title: string;
  qty: number;
  variation: string[];
  state: "to_send" | "drafted" | "failed" | "sent" | "uncertain";
  message_id: string | null;
}

export interface DispatchOverview {
  order_id: string;
  platform_order_id: string;
  vendors: {
    vendor: { id: string; code: string; name: string };
    allocations: DispatchAllocation[];
    blocked_by_uncertain: boolean;
    product_changed: boolean;
    preview: { body: string; body_hash: string } | null;
  }[];
  own_stock: { allocation_id: string; title: string; qty: number; variation: string[]; vendor_code: string }[];
  whatsapp: {
    dry_run: boolean;
    service_configured: boolean;
    group_configured: boolean;
    can_send_for_real: boolean;
    group_name: string | null;
  };
}

export interface WhatsAppGroups {
  available: boolean;
  groups: { jid: string; name: string; size: number }[];
  selected: { jid: string | null; name: string | null; source: string | null };
}

export interface SettingsOverview {
  environment: string;
  daraz_data_mode: string;
  sheets_data_mode: string;
  whatsapp: {
    dry_run: boolean;
    connection_enabled: boolean;
    service_configured: boolean;
    token_configured: boolean;
    group_configured: boolean;
  };
  daraz_channels: { code: string; name: string; status: string }[];
  business_rules: string[];
}

export interface StockPoolRow {
  inventory_item_id: string;
  name: string;
  variation_text_raw: string | null;
  source_key: string;
  source_name: string;
  vendor: { id: string; code: string; name: string; is_personal: boolean };
  status: "sheet_lowered" | "sheet_raised" | "reserved_not_in_sheet" | "in_sync";
  needs_decision: boolean;
  imported_qty: number;
  accepted_qty: number;
  allocated_qty: number;
  reflected_qty: number;
  outstanding_qty: number;
  adjustment_qty: number;
  pending_difference: number;
  available_qty: number;
  formula: string;
  explanation: string[];
}

export interface StockPoolList {
  total: number;
  items: StockPoolRow[];
  summary: {
    pools_needing_decision: number;
    pools_with_unreflected_reservations: number;
    units_reserved_not_in_sheet: number;
  };
}

export interface StockEvent {
  id: string;
  event_type: "initial_baseline" | "accept_sheet" | "manual_adjustment";
  actor: string;
  source: string;
  sheet_source_key: string | null;
  sheet_synced_at: string | null;
  imported_qty: number;
  previous_accepted_qty: number | null;
  new_accepted_qty: number | null;
  reflected_qty: number;
  adjustment_qty: number;
  unexplained_difference: number;
  acknowledged_difference: boolean;
  available_before: number;
  available_after: number;
  note: string | null;
  created_at: string;
}

export interface StockPoolDetail extends StockPoolRow {
  columns: { column_key: string; qty: number }[];
  unreflected_allocations: {
    id: string;
    qty: number;
    order_id: string;
    platform_order_id: string | null;
    created_at: string;
    created_by: string;
  }[];
  last_sheet_sync_at: string | null;
  events: StockEvent[];
}
