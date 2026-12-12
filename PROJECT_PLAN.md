# Daraz Vendor Automation — Project Plan

| Field | Value |
|---|---|
| Project | Daraz Vendor Automation (internal, single-admin) |
| Status | Draft v0.2 — revised against confirmed sheet schemas and Color Family rules — awaiting approval |
| Date | 2026-12-12 |
| Repository | `D:\Daraz Hisaab & Whatsapp\daraz-vendor-automation` (new, standalone) |
| Existing application | Daraz Multi-Store application is **not** modified, imported, or reused. New code, new database, new repo. |
| Deployment | Not part of this phase. Local development setup only after approval. |

---

## 1. Purpose

A private internal web application that:

1. Pulls orders from Daraz using the existing Daraz Open Platform credentials.
2. Reads inventory and purchase rates, read-only, from two known Google Sheets:
   - Spreadsheet **Daraz Hisaab Automation**, tab **Consolidated Inventory** (the SARLZ source).
   - Spreadsheet **Evo & MTF**, tab **Consolidated Inventory**.
3. Attributes each order item to the correct owner using the confirmed rules:
   - Every vendor-named quantity column in the SARLZ sheet belongs to **SARLZ** (third-party vendor): `SARLZ Qty`, `Office Qty`, `Ammara Qty`, `Ammi Qty`, `Khurram Pervez Saas Qty`, `Raahim Qty`, `Home Goods Qty`, `Taha Qty`, `Zainab Qty`, and `Laiba Qty`. `Taha Qty` is **not** personal Taha stock.
   - `EvoStore` in the EVO & MTF sheet belongs to **EVO** (third-party vendor).
   - `MTF` in the EVO & MTF sheet belongs to **Taha's personal inventory** (no vendor payable, no normal vendor notification).
4. Matches Daraz product titles, **Color Family**, and other variations to inventory products using keywords, aliases, and a persistent learning system built on manual confirmations.
5. Treats `Total Quantity` strictly as a validation/cross-check field, never as another stock column to add.
6. Extracts and displays the exact Daraz `Color Family` value, treats color as part of product identity, and never assumes two colors are interchangeable.
7. Sends vendor-specific notifications, including the exact color, to an existing WhatsApp group through a separate WhatsApp number.
8. Maintains an independent, vendor-wise accounting ledger (manual additions, deductions, payments, settlements).
9. Raises manual sourcing requests when personal MTF stock is zero; once another vendor is chosen as the actual supplier, the payable is created against that supplier.
10. Never writes to Google Sheets.

### 1.1 Hard constraints

- Google Sheets are **strictly read-only**. The integration must request only read-only scopes and must expose no write code path.
- The application uses a direct Google Sheets API integration with a dedicated service account. It does not assume the ChatGPT/SheetDB connector is available to the standalone application.
- Do not modify or reuse the existing Daraz Multi-Store codebase, database, or configuration.
- No API secrets/tokens in the repository, plan, logs, or frontend. Runtime secrets come from environment variables or a secret store.
- Confirmed product mappings are permanent PostgreSQL data, not in-memory or cache-only state.
- An uncertain AI guess can never become a confirmed mapping, a payable, or a notification by itself.
- No verified stable inventory SKU exists. The unnamed/index-like first column is not a SKU. Inventory identity must use a deterministic fingerprint strategy, and ambiguous duplicates must be flagged for review.
- The two spreadsheets are separate inventory universes. Identical-looking products must never be silently merged across them.
- `Total Quantity` must never be posted as stock or added to per-column quantities.
- Category heading rows (for example `PENS COLOURS`, `Travel Kits`) are not products and must not be imported as products; category context should be preserved for the rows beneath them.
- `Color Family` is mandatory product-identity data. Missing, ambiguous, or unknown colors require manual review. A confirmed pink mapping can never be reused for blue.
- No deployment in this phase.
- One admin user. This is not a multi-tenant SaaS product.

### 1.2 Non-goals for v1

- Writing stock, prices, or anything else to Google Sheets.
- Customer-facing WhatsApp auto-replies or marketing blasts.
- Daraz catalog/listing management, shipping labels, or fulfillment automation.
- Multi-tenant accounts, mobile apps, or public registration.
- Full accounting/tax reporting beyond vendor payables and settlements.
- Automated vendor negotiation.

---

## 2. Confirmed Source Schemas, Business Rules, and Traceability

### 2.1 Locked Google Sheets schemas

The following source structure is now treated as the confirmed contract. Parsing is header-driven, not position-driven.

| Source | Spreadsheet | Tab | Relevant columns |
|---|---|---|---|
| SARLZ | **Daraz Hisaab Automation** | **Consolidated Inventory** | `ITEM`, `Vendor Price`, `VARIATIONS`, `Total Quantity`, `SARLZ Qty`, `Office Qty`, `Ammara Qty`, `Ammi Qty`, `Khurram Pervez Saas Qty`, `Raahim Qty`, `Home Goods Qty`, `Taha Qty`, `Zainab Qty`, `Laiba Qty` |
| EVO & MTF | **Evo & MTF** | **Consolidated Inventory** | `ITEM`, `Actual Price With Packing`, `Vendor Price`, `TOTAL`, `VARIATIONS`, `Total Quantity`, `EvoStore`, `MTF` |

Spreadsheet IDs are known from the existing configuration/conversation, but their literal values and all credentials stay out of committed files and are supplied through environment variables. Both tab names are exactly `Consolidated Inventory`.

### 2.2 Locked parsing, attribution, price, and color rules

1. **Product name:** `ITEM` is the product-name field. The unnamed/index-like first column is not a SKU and must be ignored. No stable SKU column has been verified.
2. **Inventory identity:** because no verified SKU exists, each row uses a deterministic fingerprint derived from source identity, normalized `ITEM`, and normalized `VARIATIONS`. Duplicate fingerprints are flagged for review and are never silently merged. A provisional row can exist for traceability, but it is excluded from automatic allocation until resolved.
3. **SARLZ ownership:** every vendor-named quantity column in the SARLZ sheet belongs to SARLZ, including `SARLZ Qty`, `Office Qty`, `Ammara Qty`, `Ammi Qty`, `Khurram Pervez Saas Qty`, `Raahim Qty`, `Home Goods Qty`, `Taha Qty`, `Zainab Qty`, and `Laiba Qty`. Individual column quantities are retained for traceability; SARLZ's available stock is their aggregate.
4. **Taha Qty clarity:** `Taha Qty` is a SARLZ quantity column. It is **not** personal Taha inventory and must never be treated as MTF or as a personal-stock signal.
5. **EvoStore / MTF ownership:** `EvoStore` belongs to EVO (third-party). `MTF` belongs to Taha's personal inventory.
6. **Total Quantity:** this is a validation/cross-check field only. It is never posted as stock and never added to the individual quantity columns. For the SARLZ source, the sum of the ten mapped quantity columns should reconcile to `Total Quantity`. For the EVO & MTF source, `EvoStore + MTF` should reconcile to `Total Quantity`. A mismatch produces a visible sync warning.
7. **Purchase rate:** the payable rate is `Vendor Price` from the respective inventory row. The rate is snapshotted at allocation time. `Actual Price With Packing` is informational only, is retained only in raw source data, and is never used for vendor payables.
8. **Variations:** `VARIATIONS` is retained exactly and normalized for matching. It is part of product identity, not discarded metadata.
9. **Category headings:** heading rows such as `PENS COLOURS` and `Travel Kits` are excluded from inventory product records. The category context is stored and associated with subsequent product rows where possible. Ambiguous heading-like rows produce warnings rather than being guessed into products.
10. **No cross-sheet merging:** the same or similar product appearing in both spreadsheets remains two separate inventory records. A product mapping must explicitly choose one inventory source.
11. **Warnings:** missing `Vendor Price`, duplicate identity fingerprints, inconsistent quantity totals, unmapped quantity-like columns, and category-heading ambiguities all create visible sync warnings. A missing rate blocks automatic payable creation until resolved.
12. **Color Family:** every Daraz order item's `Color Family` attribute is extracted exactly, stored raw and normalized, included in variation identity, and snapshotted into allocation and audit history. It is shown in the order dashboard, matching review, inventory matching UI, and vendor WhatsApp messages. Missing, ambiguous, or unknown colors require manual review; a confirmed mapping for one color never auto-applies to another color.
13. **MTF sourcing:** MTF stock never creates a vendor payable or normal vendor notification. If MTF stock is unavailable and the admin chooses another vendor as the actual supplier, a new allocation is created against that supplier and the payable is created against that supplier.

### 2.3 Requirement traceability

| # | Requirement | Primary modules / tables |
|---|---|---|
| R1 | Fetch Daraz orders with existing credentials | `services/daraz`, `daraz_channels`, `daraz_orders`, `daraz_order_items`, polling + webhook |
| R2 | Read the two confirmed Google Sheets and tabs, read-only | `services/sheets`, `inventory_sources`, `inventory_items`, `inventory_stock_levels` |
| R3 | Confirmed vendor attribution rules per sheet/column | `inventory_sources.column_map`, `vendors`, `order_item_allocations` |
| R4 | Purchase rates from `Vendor Price`; snapshot on allocation; never use `Actual Price With Packing` | `inventory_items.purchase_rate`, `order_item_allocations.purchase_rate` |
| R5 | Title, variation, and Color Family matching via keywords, aliases, and learned corrections | `services/matching`, `product_mappings`, `inventory_aliases`, `matching_reviews` |
| R6 | Vendor notifications via separate WhatsApp number, including exact color | `notification_outbox`, `whatsapp-service` (Node + Baileys), `whatsapp_group_targets` |
| R7 | Vendor-wise accounting ledger | `ledger_entries`, `settlement_batches`, `services/ledger` |
| R8 | Personal MTF never creates a vendor payable or normal vendor notification | `vendors.is_personal`, allocation ownership guard, ledger and notification validations |
| R9 | Personal stock zero → manual sourcing; payable against the chosen supplier | `sourcing_requests`, `services/allocations/sourcing`, supplier allocation |
| R10 | Google Sheets strictly read-only through a direct service-account integration | Read-only OAuth scope, read-only service wrapper, Viewer share, no write client |
| R11 | Persistent product + color learning, audit, conflicts, variations | `product_mappings`, `mapping_audit_logs`, `matching_reviews`, color-aware identity keys, supersede flow |
| R12 | Security, duplicate-order, and retry handling | Unique constraints, idempotency keys, outbox, leases, reconciliation jobs |
| R13 | Exact Color Family extraction, normalization, identity, snapshot, and notification | `daraz_order_items`, `product_mappings`, `order_item_allocations`, `notification_outbox` |
| R14 | Real-sheet identity handling: ITEM names, no SKU assumption, category headings, Total Quantity validation | `services/sheets`, `inventory_items`, `inventory_sync_runs` |

---

## 3. Architecture

### 3.1 Components

| Component | Technology | Responsibility |
|---|---|---|
| `web` | Next.js (App Router) + TypeScript + Tailwind + TanStack Query + Zod | Admin UI: orders, matching review, inventory, ledger, sourcing, health |
| `api` | Python + FastAPI + SQLAlchemy 2 (async) + Alembic + Pydantic v2 | REST API, validation, auth, order pipeline entry points, webhooks |
| `worker` | Python worker (APScheduler + PostgreSQL advisory locks) | Scheduled Daraz polling, sheet sync, reconciliation, retries, outbox preparation |
| `whatsapp-service` | Node.js + TypeScript + Fastify + Baileys | WhatsApp session, group sending, receipt of send results, health |
| `postgres` | PostgreSQL 16 | Source of truth for orders, inventory, mappings, ledger, outbox, audit |
| Reverse proxy | Caddy (local/optional) | Single origin routing and local HTTPS |

**Queue decision:** PostgreSQL is the durable job/outbox store in v1, using `SELECT ... FOR UPDATE SKIP LOCKED` and advisory locks. No Redis dependency is required for a single-instance internal deployment. Redis/Celery can be introduced later if scale demands it; service boundaries support that migration.

### 3.2 System context

```text
                    +---------------------------+
                    |    Daraz Open Platform    |
                    | (official API + webhooks) |
                    +-------------+-------------+
                                  | poll / signed webhook
                                  v
+----------------+      +---------------------+       +------------------+
| Google Sheets  | ---> |  FastAPI API        | <---> |  PostgreSQL      |
| (read-only)    |      |  + background worker|       |  (source of truth)|
+----------------+      +----+-----------+----+       +------------------+
                             |           |
                   internal  |           +------------------> Next.js admin UI
                   auth      v
                   +---------------------+
                   | whatsapp-service    |
                   | Node + Baileys      |
                   +----------+----------+
                              | sends only to configured group(s)
                              v
                   +---------------------+
                   | Existing WhatsApp   |
                   | group / vendor      |
                   +---------------------+
```

### 3.3 Order lifecycle (high level)

```text
Fetch order (poll or webhook)
  -> verify signature / deduplicate source event
  -> extract exact Color Family raw value + normalized value for every item
  -> upsert Daraz order + items (unique platform IDs)
  -> rate-limit-safe detail fetch
  -> match each item:
       confirmed mapping for the same product + Color Family (+ other variation)
         -> allocate automatically
       color missing / ambiguous / unknown, no color-specific mapping,
       low confidence, or conflict
         -> open matching review (never guess the color)
  -> allocation:
       snapshot color, owner, source, and Vendor Price
       third-party owner  -> create idempotent vendor payable
       personal owner     -> no ledger entry, no normal vendor notification
       personal stock 0   -> allocation "awaiting sourcing" + sourcing request
  -> notification outbox row per (order, vendor), including the exact color
  -> WhatsApp service claims and sends; result recorded
  -> reconcile later; cancellations/returns/color corrections create reversals
     or corrected versions, never silent edits
```

### 3.4 Architectural principles

1. **PostgreSQL is authoritative.** Learning, order state, and ledger state survive restarts and database sessions.
2. **Idempotency everywhere.** Every external event has a stable identity; every financial effect has an idempotency key; every outbox row is uniquely keyed.
3. **Append-only financial and learning history.** Corrections create new versions or reversal entries. Nothing confirmed is silently overwritten.
4. **Read-only at the boundary.** Google credentials cannot write; the application layer implements only read operations.
5. **Uncertainty is visible.** Low-confidence matches, conflicts, and missing/ambiguous/unknown Color Family values block automation and enter a review queue. AI output is always `proposed`.
6. **Snapshot what matters.** Vendor, ownership, purchase rate, color, and matching evidence are snapshotted onto allocations so later sheet edits do not rewrite history.
7. **Sources never blend.** Inventory identity and vendor attribution stay scoped to their spreadsheet row; similar products across the two sheets are not merged.
8. **Color is identity, not decoration.** A confirmed mapping is valid only for its confirmed normalized color; it cannot be inherited by another color.

---

## 4. Proposed Repository Structure

```text
daraz-vendor-automation/
├── PROJECT_PLAN.md
├── README.md
├── .gitignore
├── .env.example                      # variable names only, no secrets
├── docker-compose.yml                # postgres, api, worker, whatsapp, web, caddy
├── Makefile                          # dev shortcuts (up, migrate, test, lint)
├── docs/
│   ├── architecture.md
│   ├── data-model.md
│   ├── matching-engine.md
│   ├── security.md
│   ├── operations.md
│   └── adr/
├── backend/
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── alembic/
│   │   └── versions/
│   ├── app/
│   │   ├── main.py
│   │   ├── core/
│   │   │   ├── config.py             # env settings
│   │   │   ├── logging.py            # structured logs, request IDs, redaction
│   │   │   ├── security.py           # JWT, hashing, internal auth
│   │   │   ├── crypto.py             # encrypted token storage
│   │   │   └── errors.py
│   │   ├── db/
│   │   │   ├── base.py
│   │   │   ├── session.py
│   │   │   └── locks.py
│   │   ├── models/                   # vendors, inventory, daraz, mapping, order,
│   │   │                             # allocation, sourcing, ledger, notifications,
│   │   │                             # whatsapp, jobs, audit
│   │   ├── schemas/                  # Pydantic schemas
│   │   ├── api/
│   │   │   ├── deps.py
│   │   │   └── v1/
│   │   │       ├── auth.py
│   │   │       ├── dashboard.py
│   │   │       ├── orders.py
│   │   │       ├── inventory.py
│   │   │       ├── matching.py
│   │   │       ├── mappings.py
│   │   │       ├── vendors.py
│   │   │       ├── ledger.py
│   │   │       ├── sourcing.py
│   │   │       ├── notifications.py
│   │   │       ├── integrations.py
│   │   │       ├── audit.py
│   │   │       ├── admin.py
│   │   │       ├── webhooks.py
│   │   │       └── internal.py       # WhatsApp service-to-service API
│   │   ├── services/
│   │   │   ├── daraz/                # auth, client, sync_orders, webhooks, normalize
│   │   │   ├── sheets/               # read-only client, schema, validation, sync, normalize
│   │   │   ├── matching/             # identity, normalization, variation, colors,
│   │   │   │                         # candidates, scorer, service, learning,
│   │   │   │                         # conflicts, ai_suggest
│   │   │   ├── orders/               # ingest, pipeline, status_events
│   │   │   ├── allocations/          # service, sourcing
│   │   │   ├── ledger/               # service, reversals, reports
│   │   │   ├── notifications/        # outbox, templates, dispatch
│   │   │   └── reconciliation.py
│   │   ├── jobs/
│   │   │   ├── scheduler.py
│   │   │   ├── poll_orders.py
│   │   │   ├── sync_sheets.py
│   │   │   ├── retry_outbox.py
│   │   │   └── daily_reconcile.py
│   │   ├── workers/
│   │   │   └── main.py
│   │   └── tests/
│   │       ├── unit/
│   │       ├── integration/
│   │       ├── e2e/
│   │       └── fixtures/             # fake Daraz payloads, sheet CSVs
│   └── scripts/
│       ├── seed_admin.py
│       └── export_mappings.py
├── whatsapp-service/
│   ├── package.json
│   ├── tsconfig.json
│   ├── Dockerfile
│   ├── src/
│   │   ├── index.ts
│   │   ├── server.ts                 # health + session status
│   │   ├── config.ts
│   │   ├── logging.ts
│   │   ├── baileys/
│   │   │   ├── session.ts            # multi-device auth state, reconnect
│   │   │   └── sender.ts             # group send, rate limit, result
│   │   ├── client/backend-api.ts     # claim outbox / report result
│   │   ├── queue/claim-loop.ts
│   │   └── templates/
│   └── test/
├── frontend/
│   ├── package.json
│   ├── next.config.ts
│   ├── tsconfig.json
│   ├── Dockerfile
│   ├── src/
│   │   ├── app/
│   │   │   ├── (auth)/login/page.tsx
│   │   │   └── (dashboard)/
│   │   │       ├── layout.tsx
│   │   │       ├── dashboard/page.tsx
│   │   │       ├── orders/page.tsx
│   │   │       ├── orders/[id]/page.tsx
│   │   │       ├── matching/review/page.tsx
│   │   │       ├── matching/mappings/page.tsx
│   │   │       ├── inventory/page.tsx
│   │   │       ├── vendors/page.tsx
│   │   │       ├── vendors/[id]/ledger/page.tsx
│   │   │       ├── sourcing/page.tsx
│   │   │       ├── notifications/page.tsx
│   │   │       ├── audit/page.tsx
│   │   │       └── settings/page.tsx
│   │   ├── components/
│   │   ├── lib/
│   │   ├── hooks/
│   │   └── types/
│   └── e2e/
└── infra/
    ├── docker/
    │   ├── backend.Dockerfile
    │   └── frontend.Dockerfile
    ├── caddy/Caddyfile
    └── scripts/
        ├── backup.ps1
        ├── restore.ps1
        └── healthcheck.ps1
```

---

## 5. Database Design

### 5.1 Conventions

- PostgreSQL 16; UUID primary keys (`gen_random_uuid()`).
- `timestamptz` for instants, `date` for accounting entry dates; store UTC, display in `Asia/Karachi`.
- Money: `numeric(12,2)`, currency `PKR` in v1. Purchase rates are snapshotted on allocation.
- Quantities: integer, constrained `>= 0`.
- Soft-deactivation for synced reference data (`active`), never destructive deletes for financial/audit records.
- Native enums or checked text values, defined once in the backend model layer.
- Alembic migrations only; no ad-hoc schema edits.
- PII (buyer name/phone/address) is minimized, redacted from logs, and retention-limited.

### 5.2 Entity-relationship overview

```mermaid
erDiagram
    VENDORS ||--o{ INVENTORY_ITEMS : owns
    INVENTORY_SOURCES ||--o{ INVENTORY_ITEMS : contains
    INVENTORY_ITEMS ||--o{ INVENTORY_STOCK_LEVELS : stock
    INVENTORY_ITEMS ||--o{ INVENTORY_ALIASES : aliases
    INVENTORY_ITEMS ||--o{ PRODUCT_MAPPINGS : "mapped from Daraz"
    INVENTORY_SOURCES ||--o{ INVENTORY_SYNC_RUNS : syncs
    DARAZ_CHANNELS ||--o{ DARAZ_ORDERS : receives
    DARAZ_ORDERS ||--o{ DARAZ_ORDER_ITEMS : contains
    DARAZ_ORDERS ||--o{ ORDER_STATUS_HISTORY : history
    DARAZ_ORDER_ITEMS ||--o| ORDER_ITEM_ALLOCATIONS : allocates
    DARAZ_ORDER_ITEMS ||--o{ MATCHING_REVIEWS : review
    PRODUCT_MAPPINGS ||--o{ ORDER_ITEM_ALLOCATIONS : resolves
    PRODUCT_MAPPINGS ||--o{ MAPPING_AUDIT_LOGS : audited
    PRODUCT_MAPPINGS ||--o{ MATCHING_REVIEWS : candidate
    ORDER_ITEM_ALLOCATIONS ||--o{ LEDGER_ENTRIES : payable
    ORDER_ITEM_ALLOCATIONS ||--o{ NOTIFICATION_OUTBOX : notifies
    DARAZ_ORDER_ITEMS ||--o{ SOURCING_REQUESTS : sourcing
    VENDORS ||--o{ LEDGER_ENTRIES : ledger
    VENDORS ||--o{ NOTIFICATION_OUTBOX : target
    VENDORS ||--o{ WHATSAPP_GROUP_TARGETS : routing
    VENDORS ||--o{ SETTLEMENT_BATCHES : settles
```

### 5.3 Core and inventory tables

#### `vendors`

Owner registry. Contains third-party vendors and one personal-owner record.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `code` | text unique | `SARLZ`, `EVO`, `MTF` |
| `name` | text | Display name |
| `is_personal` | boolean | `true` only for MTF; never payable, never notified |
| `default_group_jid` | text null | Optional WhatsApp routing |
| `active` | boolean | |
| `notes` | text null | |
| `created_at`, `updated_at` | timestamptz | |

Guard: ledger and notification services reject any operation whose vendor `is_personal = true`.

#### `inventory_sources`

One row per confirmed Google Sheet source, with explicit header-to-owner mapping based on the real headers.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `key` | text unique | `sarlz`, `evo_mtf` |
| `name` | text | `Daraz Hisaab Automation` or `Evo & MTF` |
| `spreadsheet_id_env_ref` | text | Environment variable name, not the ID value |
| `tab_name` | text | Fixed `Consolidated Inventory` |
| `header_detection` | jsonb | Detect the header row by required header names rather than assuming a position |
| `column_map` | jsonb | `ITEM`, `Vendor Price`, `VARIATIONS`, quantity-to-owner map, Total Quantity validation, ignored non-stock columns |
| `category_headings` | jsonb | Known/suspected heading rows such as `PENS COLOURS`, `Travel Kits` |
| `default_owner_id` | UUID FK vendors null | SARLZ source default; EVO/MTF uses per-column owner |
| `read_only` | boolean | Fixed `true`; validated at startup |
| `schema_signature` | text | Hash of headers; drift detection |
| `last_sync_run_id` | UUID null | |
| `active` | boolean | |
| `created_at`, `updated_at` | timestamptz | |

Example `column_map` (SARLZ source, spreadsheet **Daraz Hisaab Automation**, tab **Consolidated Inventory**):

```json
{
  "item": "ITEM",
  "rate": "Vendor Price",
  "variation": "VARIATIONS",
  "total_quantity_validation": "Total Quantity",
  "quantity_columns": [
    { "column": "SARLZ Qty", "owner_code": "SARLZ" },
    { "column": "Office Qty", "owner_code": "SARLZ" },
    { "column": "Ammara Qty", "owner_code": "SARLZ" },
    { "column": "Ammi Qty", "owner_code": "SARLZ" },
    { "column": "Khurram Pervez Saas Qty", "owner_code": "SARLZ" },
    { "column": "Raahim Qty", "owner_code": "SARLZ" },
    { "column": "Home Goods Qty", "owner_code": "SARLZ" },
    { "column": "Taha Qty", "owner_code": "SARLZ" },
    { "column": "Zainab Qty", "owner_code": "SARLZ" },
    { "column": "Laiba Qty", "owner_code": "SARLZ" }
  ],
  "category_headings": ["PENS COLOURS", "Travel Kits"]
}
```

Example `column_map` (EVO & MTF source, spreadsheet **Evo & MTF**, tab **Consolidated Inventory**):

```json
{
  "item": "ITEM",
  "rate": "Vendor Price",
  "variation": "VARIATIONS",
  "total_quantity_validation": "Total Quantity",
  "quantity_columns": [
    { "column": "EvoStore", "owner_code": "EVO" },
    { "column": "MTF", "owner_code": "MTF" }
  ],
  "non_stock_columns": ["Actual Price With Packing", "TOTAL"],
  "category_headings": ["PENS COLOURS", "Travel Kits"]
}
```

`Actual Price With Packing` and `TOTAL` are retained only as raw source context and are never treated as stock or payable rates. `Total Quantity` is used only for reconciliation against the mapped quantity columns. Any quantity-like column not explicitly mapped produces a schema-drift alert and blocks automatic re-attribution. All ten SARLZ vendor quantity columns are mapped to SARLZ; if the sheet reveals additional vendor-like quantity columns, they are flagged until confirmed, not silently assigned.

#### `inventory_items`

Synced product master; read-only from the application's perspective. One row belongs to exactly one source; products are never merged across spreadsheets.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `source_id` | UUID FK inventory_sources | |
| `external_key` | text | Deterministic identity key for this source row |
| `identity_fingerprint` | text | Hash of source + normalized `ITEM` + normalized `VARIATIONS`; duplicates flagged |
| `identity_status` | enum | `normal`, `duplicate_unresolved`, `review_required` |
| `source_row_number` | int | Traceability only; not part of identity and not assumed stable |
| `name` | text | Exact `ITEM` value |
| `normalized_name` | text | For matching/indexing |
| `external_sku` | text null | Reserved; not populated from the unnamed index-like column and not used for matching in v1 |
| `variation_text_raw` | text null | Exact `VARIATIONS` value |
| `variation_text_normalized` | text null | Normalized variation text |
| `parsed_variations` | jsonb | Parsed variation attributes retained for matching |
| `color_values_raw` | text[] | Colors found in the inventory `VARIATIONS` cell |
| `color_values_normalized` | text[] | Normalized comparison forms; no automatic cross-color equivalence |
| `category_path` | text null | Category context inherited from the nearest heading row |
| `owner_id` | UUID FK vendors | SARLZ, EVO, or personal MTF |
| `purchase_rate` | numeric(12,2) | From `Vendor Price`; `Actual Price With Packing` is never used here |
| `currency` | text | Default `PKR` |
| `reported_total_quantity` | int null | `Total Quantity` value kept only for validation |
| `total_quantity_validation` | enum | `not_applicable`, `ok`, `mismatch`, `missing` |
| `active` | boolean | False if it disappeared from the sheet |
| `raw_row` | jsonb | Snapshot of last-seen row, including informational columns |
| `first_seen_sync_run_id`, `last_seen_sync_run_id` | UUID | |
| `last_synced_at` | timestamptz | |
| `created_at`, `updated_at` | timestamptz | |

Constraints and rules:

- Unique `(source_id, external_key)`; no unique identity across sources.
- Rate must be `>= 0` when present. A missing `Vendor Price` is allowed for inventory display but blocks automatic allocation and payable creation.
- A fingerprint collision creates a sync warning and marks colliding rows `duplicate_unresolved`; they are visible but excluded from automatic matching/allocation until an admin resolves the identity.
- The unnamed/index-like first column is ignored. `ITEM` is the only product-name source.
- `reported_total_quantity` is not stock; it exists only to validate the sum of mapped quantity columns.
- Category heading rows are never inserted into this table.

#### `inventory_stock_levels`

Current stock by item and mapped quantity column. Only real quantity columns are stored here.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `inventory_item_id` | UUID FK | |
| `column_key` | text | Original quantity header, e.g. `Taha Qty`, `EvoStore`, `MTF` |
| `owner_id` | UUID FK vendors | Snapshot of column ownership (`Taha Qty` → SARLZ) |
| `qty` | int | Current quantity |
| `sync_run_id` | UUID FK | |
| `updated_at` | timestamptz | |

Unique `(inventory_item_id, column_key)`. `Total Quantity` is **never** inserted as a stock level. Owner availability is the sum of that owner's mapped column rows; for SARLZ this aggregates all ten vendor-named columns. A stock history table can be added later if trend reporting is needed.

#### `inventory_aliases`

Reusable keywords/aliases attached to an inventory item, used for candidate generation.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `inventory_item_id` | UUID FK | |
| `alias` | text | |
| `normalized_alias` | text | |
| `weight` | numeric(3,2) | Default 1.00 |
| `source` | text | `manual`, `learned` |
| `active` | boolean | |
| `created_at` | timestamptz | |

Unique `(inventory_item_id, normalized_alias)`.

#### `inventory_sync_runs`

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `source_id` | UUID FK | |
| `status` | enum | `running`, `succeeded`, `failed` |
| `started_at`, `finished_at` | timestamptz | |
| `rows_read`, `items_created`, `items_updated`, `items_deactivated` | int | |
| `category_rows_skipped` | int | Heading rows excluded from products |
| `header_signature` | text | |
| `warnings` | jsonb | Duplicate identities, missing rates, inconsistent quantity totals, unmapped columns, category ambiguities |
| `error_summary` | text null | |

#### Inventory sync identity and validation rules

1. Read the exact source tab `Consolidated Inventory`; detect the header row by required header names, never by fixed position alone.
2. Map columns by header text. Ignore unnamed/index-like columns entirely; `ITEM` is the product name.
3. Detect known category heading rows and skip them. Apply the heading label as `category_path` context to subsequent product rows until the next heading. Unknown empty-looking rows are flagged, not imported silently.
4. Compute a deterministic identity fingerprint from source + normalized `ITEM` + normalized `VARIATIONS`. Fingerprint collisions become visible duplicates requiring review; do not merge or overwrite.
5. Create one stock level per explicitly mapped quantity column. `Taha Qty`, `Office Qty`, and every other SARLZ vendor column are stored individually with owner SARLZ, then aggregated for availability.
6. Never create a stock level for `Total Quantity`. Validate:
   - SARLZ: sum of all ten mapped quantity columns versus `Total Quantity`.
   - EVO & MTF: `EvoStore + MTF` versus `Total Quantity`.
   - Any mismatch produces a warning and a review flag; it does not alter quantities.
7. Read `Vendor Price` as the purchase rate. Ignore `Actual Price With Packing` and `TOTAL` for stock and payables.
8. Retain and parse `VARIATIONS`; store raw and normalized forms and detected color values. Color parsing never assumes unlisted colors.
9. Do not create or merge products across the two sources.
10. A sync run is idempotent: re-reading identical rows updates the same source-scoped items, levels, and validation results without creating duplicates.

### 5.4 Daraz tables

#### `daraz_channels`

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `name` | text | Store/channel label |
| `region` | text | Configurable |
| `base_url` | text | From env/config |
| `app_key_ref` | text | Name of env var, not the secret |
| `access_token_enc`, `refresh_token_enc` | bytea | Encrypted at application level |
| `token_expires_at` | timestamptz | |
| `status` | enum | `active`, `token_expired`, `disabled`, `error` |
| `poll_watermark_at` | timestamptz null | Last successfully committed update cursor |
| `active` | boolean | |
| `created_at`, `updated_at` | timestamptz | |

#### `daraz_webhook_events`

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `channel_id` | UUID FK | |
| `fingerprint` | text | Event ID if provided, else payload hash + timestamp |
| `event_type` | text | |
| `payload` | jsonb | Raw |
| `status` | enum | `received`, `processed`, `ignored`, `failed` |
| `attempts` | int | |
| `received_at`, `processed_at` | timestamptz | |
| `last_error` | text null | |

Unique `(channel_id, fingerprint)` for replay protection. Signature and timestamp freshness verified before storage.

#### `daraz_orders`

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `channel_id` | UUID FK | |
| `platform_order_id` | text | Daraz order number |
| `platform_status` | text | Raw platform status |
| `normalized_status` | enum | `pending`, `processing`, `shipped`, `delivered`, `cancelled`, `returned`, `unknown` |
| `payment_status` | text null | |
| `buyer_name` | text null | PII, minimized |
| `shipping_address` | jsonb null | PII, retention-limited |
| `currency` | text | |
| `total_amount` | numeric(12,2) | |
| `platform_created_at`, `platform_updated_at` | timestamptz | |
| `raw_payload` | jsonb | Source record |
| `ingest_source` | enum | `poll`, `webhook`, `manual` |
| `first_seen_at`, `last_synced_at` | timestamptz | |

Unique `(channel_id, platform_order_id)`; indexes on status and `platform_updated_at`.

#### `daraz_order_items`

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `order_id` | UUID FK | |
| `channel_id` | UUID FK (denormalized) | For unique scoping |
| `platform_order_item_id` | text | Daraz item ID |
| `title` | text | Original Daraz title |
| `seller_sku` | text null | Daraz seller SKU if present; stored but not an inventory identity |
| `variation` | jsonb null | Exact raw variation attributes |
| `variation_key` | text null | Canonical variation including normalized Color Family |
| `color_family_raw` | text null | Exact original `Color Family` value, unmodified |
| `color_family_normalized` | text null | Surface-normalized comparison value; never a semantic synonym |
| `color_extraction_status` | enum | `present`, `missing`, `ambiguous` |
| `qty` | int | |
| `unit_price` | numeric(12,2) | |
| `item_status` | text null | |
| `raw_payload` | jsonb | |
| `created_at`, `updated_at` | timestamptz | |

Unique `(channel_id, platform_order_item_id)`. Extraction rules:

- Find the variation attribute whose name matches `Color Family` (case-insensitive, whitespace-tolerant).
- Store the exact value in `color_family_raw`.
- Store only surface normalization (NFKC, trim, collapse whitespace, lowercase) in `color_family_normalized`; do not replace Pink with Rose, Light Pink, etc.
- No matching Color Family attribute → `missing`; conflicting/multiple values → `ambiguous`.
- Missing or ambiguous values always create a matching review and cannot auto-allocate or auto-confirm a reusable mapping.
- If the order item's color changes later, reprocessing creates a corrected allocation/notification flow; historical snapshots are not silently mutated.

#### `order_status_history`

Append-only transition log per order: `id`, `order_id`, `old_status`, `new_status`, `source` (`poll`/`webhook`/`manual`), `event_at`, `created_at`.

### 5.5 Product matching and learning tables (core feature)

#### `product_mappings`

The durable product + color learning base. One inventory item may have many Daraz mappings; one Daraz product + color + variation identity has at most one active confirmed mapping per channel.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `channel_id` | UUID FK | Mappings are scoped per Daraz channel |
| `identity_key` | text | Deterministic `title:<normalized_title>\|variation:<variation_key>`; `variation_key` includes normalized Color Family. No SKU-based identity in v1 |
| `daraz_title` | text | Representative title |
| `title_normalized` | text | Normalized form |
| `daraz_sku` | text null | Raw Daraz seller SKU for reference only; not an inventory key |
| `color_family_raw` | text | Exact confirmed Daraz color |
| `color_family_normalized` | text | Exact surface-normalized color used for matching |
| `variation_key` | text | Canonical variation identity including color |
| `variation_label` | text null | Human-readable variation |
| `inventory_item_id` | UUID FK | |
| `inventory_source_id` | UUID FK | Snapshot for audit; cross-source merge is impossible |
| `owner_id` | UUID FK vendors | Snapshot of ownership |
| `is_personal` | boolean | Snapshot; must match owner at creation |
| `inventory_color_raw` | text null | Inventory color chosen/observed for this mapping |
| `inventory_color_normalized` | text null | Normalized inventory color; compared only to the same color |
| `color_match_mode` | enum | `exact`, `inventory_color_not_listed`, `manual_override` |
| `inventory_variation_snapshot` | jsonb | Inventory `VARIATIONS` and parsed values at confirmation |
| `keywords` | text[] | Matching keywords for this identity |
| `aliases` | text[] | Alias terms for this identity |
| `confidence` | numeric(4,3) | 0.000–1.000 |
| `confidence_breakdown` | jsonb | Explainable score components, including color evidence |
| `source` | enum | `manual_confirmation`, `keyword_rule`, `ai_suggestion`, `seeded`; no SKU rule in v1. Reuse is a usage event, not a source change |
| `status` | enum | `proposed`, `confirmed`, `conflict`, `rejected`, `superseded` |
| `version` | int | Starts at 1 |
| `supersedes_id` | UUID FK self null | Previous mapping replaced by a correction |
| `superseded_by_id` | UUID FK self null | |
| `created_by` / `confirmed_by` | text | Admin user ID or `system` |
| `confirmed_at` | timestamptz null | |
| `last_used_at` | timestamptz null | |
| `use_count` | int | Non-destructive usage metric |
| `created_at`, `updated_at` | timestamptz | |

**Critical constraints:**

- Partial unique index: one `status = 'confirmed'` row per `(channel_id, identity_key)`.
- Multiple confirmed rows may point at the same inventory item (one inventory product ↔ many Daraz titles/colors).
- Every confirmed reusable mapping is color-specific: `color_family_normalized` and `color_family_raw` must be present. Missing/ambiguous-color items may be manually allocated for that order, but they do not produce an auto-reusable confirmed mapping.
- A mapped color never applies to a different color. A confirmed Pink mapping cannot match Blue, and an unknown color cannot fall back to another confirmed color mapping.
- If inventory variations list colors, the selected inventory color must be compatible with the Daraz color; an override is possible only as an explicit, reason-capturing manual action with `color_match_mode = manual_override`.
- A confirmed row's identity, target item, owner, color, and variation are immutable. Changes create a new version and mark the old row `superseded`.
- AI suggestions can only exist as `proposed`; the service layer never allows an `ai_suggestion` row to become `confirmed` without a real admin action.

#### `mapping_audit_logs`

Append-only audit for every creation, confirmation, rejection, correction, supersede, conflict, keyword/alias change, color correction, and resolution.

Columns: `id`, `mapping_id`, `action`, `actor_type` (`user`/`system`), `actor_id`, `before_state` jsonb, `after_state` jsonb, `reason` text null, `created_at`. Before/after snapshots include `daraz_title`, `color_family_raw`, `color_family_normalized`, `variation_key`, inventory item/source, owner, and rate context.

#### `matching_reviews`

Review queue for unresolved items.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `order_item_id` | UUID FK | |
| `reason` | enum | `no_match`, `low_confidence`, `mapping_conflict`, `variation_ambiguous`, `missing_color`, `unknown_color`, `color_ambiguous`, `color_conflict`, `missing_rate`, `ai_uncertain` |
| `candidate_snapshot` | jsonb | Top candidates with score evidence, color compatibility, inventory, stock, owner, rate |
| `status` | enum | `open`, `resolved`, `dismissed` |
| `resolution_mapping_id` | UUID FK null | |
| `resolved_by` | text null | |
| `resolution_notes` | text null | |
| `created_at`, `resolved_at` | timestamptz | |

Partial unique index prevents duplicate open reviews for the same order item.

#### `order_item_allocations`

The resolved ownership/rate decision for an order item. Versioned, append-only history.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `order_item_id` | UUID FK | |
| `version` | int | |
| `status` | enum | `active`, `awaiting_sourcing`, `superseded`, `cancelled`, `reversed` |
| `mapping_id` | UUID FK null | Null only when blocked/unresolved |
| `inventory_item_id` | UUID FK | |
| `inventory_source_id` | UUID FK | |
| `owner_id` | UUID FK vendors | |
| `ownership` | enum | `third_party`, `personal` |
| `color_family_raw` | text | Exact Daraz color snapshot for this allocation |
| `color_family_normalized` | text | Normalized Daraz color snapshot |
| `inventory_color_raw` | text null | Inventory color snapshot |
| `inventory_color_normalized` | text null | Inventory color comparison form |
| `color_match_mode` | enum | `exact`, `inventory_color_not_listed`, `manual_override` |
| `qty` | int | |
| `purchase_rate` | numeric(12,2) null | Snapshot from `Vendor Price`; never from `Actual Price With Packing` |
| `rate_captured_at` | timestamptz | |
| `match_confidence` | numeric(4,3) | |
| `match_source` | text | `learned_product_color_mapping`, `manual`, `sourcing` |
| `assignment_source` | enum | `auto_confirmed_mapping`, `manual_resolution`, `sourcing_request` |
| `sourcing_request_id` | UUID null | |
| `created_at`, `updated_at` | timestamptz | |

Partial unique index: one `status = 'active'` allocation per order item. Corrections supersede the old allocation and create a new one; ledger/notification effects are corrected only through explicit, audited reversals or updates. Allocation color fields are immutable snapshots. A third-party allocation creates a payable only when a valid `Vendor Price` is present. A personal MTF allocation never creates a ledger entry; a sourcing resolution creates a new allocation against the selected supplier and a payable only against that supplier.

### 5.6 Accounting tables

#### `ledger_entries` (append-only)

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `vendor_id` | UUID FK | External vendors only |
| `entry_type` | enum | `order_payable`, `order_reversal`, `manual_addition`, `manual_deduction`, `payment_received`, `adjustment` |
| `amount` | numeric(12,2) | Signed; see convention below |
| `currency` | text | `PKR` |
| `entry_date` | date | Business date |
| `allocation_id` | UUID FK null | For order-driven entries |
| `description` | text | |
| `reference_type`, `reference_id` | text null | Order, payment, batch, etc. |
| `reverses_entry_id` | UUID FK self null | Unique; a reversal happens at most once |
| `idempotency_key` | text unique | Deterministic per business effect |
| `created_by` | text | Admin or `system` |
| `created_at` | timestamptz | |

**Sign convention:** positive increases what we owe the vendor; negative reduces it.

- `order_payable`: `+qty × purchase_rate`, where `purchase_rate` is the allocation's snapshot of `Vendor Price`. `Actual Price With Packing` is never used.
- `order_reversal`: negative of the original payable
- `manual_addition`: positive
- `manual_deduction`: negative
- `payment_received`: negative
- `adjustment`: signed with a mandatory reason

**Invariants:**

- No UPDATE or DELETE endpoints. Mistakes are corrected with linked reversal entries.
- Unique idempotency key examples:
  - `payable:allocation:<allocation_id>`
  - `reversal:payable:<ledger_entry_id>`
  - `manual:<uuid>` generated server-side once
- Personal MTF allocations never produce ledger entries. Enforced in the ledger service against `vendors.is_personal` and allocation ownership.
- If personal MTF stock is unavailable and another vendor supplies the item, the new supplier allocation produces the payable against that supplier; MTF itself still produces nothing.
- Balance = `SUM(amount)` for the vendor; positive means payable outstanding.

#### `settlement_batches`

Groups a settlement review for a period: `id`, `vendor_id`, `period_start`, `period_end`, `opening_balance`, `closing_balance`, `status` (`open`, `closed`, `reopened`), `notes`, `created_by`, timestamps. Closing a batch is a reporting/confirmation action; actual money movement is represented by `payment_received` ledger entries.

### 5.7 Notification / WhatsApp tables

#### `notification_outbox`

Durable outbox; the only path to sending WhatsApp messages.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `event_type` | enum | `order_allocation`, `order_update`, `order_cancellation`, `sourcing_request` |
| `vendor_id` | UUID FK null | Never set for personal |
| `group_jid` | text | Resolved target |
| `aggregate_key` | text | e.g. `order:<platform_order_id>:vendor:<code>` |
| `template_key` | text | |
| `payload` | jsonb | Template variables; includes exact `color_family_raw` for every item; no secrets |
| `rendered_body` | text null | Rendered on preparation or at send time; must show the exact color |
| `idempotency_key` | text unique | Prevents duplicate notifications per logical event |
| `status` | enum | `pending`, `claimed`, `sent`, `needs_review`, `failed`, `dead`, `cancelled` |
| `attempts` | int | |
| `max_attempts` | int | |
| `next_attempt_at` | timestamptz | Backoff |
| `lease_expires_at` | timestamptz null | Stale claim recovery |
| `last_error` | text null | |
| `provider_message_id` | text null | Baileys message key if available |
| `sent_at`, `created_at`, `updated_at` | timestamptz | |

#### `whatsapp_group_targets`

`id`, `name`, `group_jid` unique, `vendor_id` FK null (null = shared group, with vendor sections in the message), `active`, `notes`, timestamps. Supports one shared existing group or per-vendor groups without code changes.

Vendor order messages always include the product title, exact Color Family value, quantity, order reference, and the necessary variation details. Messages never include items belonging to another vendor, never notify for personal MTF allocations, and never display `Actual Price With Packing` as a payable rate. Color is rendered from the exact raw value, not an invented description.

### 5.8 Operations tables

- `sourcing_requests`: `id`, `order_item_id`, `qty`, `color_family_raw`, `color_family_normalized`, `requested_by`, `target_vendor_id` null, `status` (`open`, `requested`, `approved`, `fulfilled`, `rejected`, `cancelled`), `reason`, `resolution_allocation_id` null, `created_at`, `resolved_at`. Sourcing is a manual workflow for unavailable personal MTF stock; it creates no payable until a supplier is selected and a new supplier allocation is confirmed.
- `job_runs`: `id`, `job_type`, `status`, `started_at`, `finished_at`, `triggered_by`, `stats` jsonb, `error_summary`.
- `app_users`: single admin supported; `id`, `username`, `password_hash` (Argon2id), `totp_secret_enc` null, `role`, `active`, `last_login_at`.
- `audit_logs`: generic admin/config audit (`actor`, `action`, `entity_type`, `entity_id`, `before`/`after` jsonb, `ip`, `created_at`). Specialized mapping audit lives in `mapping_audit_logs`.
- `app_settings`: key/value JSONB for matching thresholds, noise-word dictionary, templates, retention settings.

### 5.9 Key idempotency and uniqueness invariants

| Concern | Constraint |
|---|---|
| Duplicate order | unique `(channel_id, platform_order_id)` |
| Duplicate order item | unique `(channel_id, platform_order_item_id)` |
| Webhook replay | unique `(channel_id, fingerprint)` |
| Duplicate payable | unique ledger `idempotency_key`; one active allocation per item |
| Duplicate notification | unique outbox `idempotency_key` |
| Duplicate confirmed mapping | partial unique `(channel_id, identity_key)` where status = `confirmed`; identity includes normalized Color Family |
| Conflicting confirmation | conflict review row + service validation before confirm; no cross-color fallback |
| Double reversal | unique `reverses_entry_id` |
| Stale job claims | lease expiry + `SKIP LOCKED` claim query |
| One active allocation | partial unique index on `order_item_id` where status = `active` |
| Duplicate inventory identity | same-source fingerprint collisions flagged; no silent merge |
| Cross-source merge | impossible by source-scoped keys and mapping source selection |
| Total Quantity double count | `Total Quantity` never inserted into stock levels; only mapped quantity columns exist |
| Color isolation | confirmed mapping keyed by normalized color; product + color is the reuse unit |

---

## 6. Product Matching and Persistent Learning (Core)

### 6.1 Matching identities

Each Daraz order item produces:

- `color_family_raw` and `color_family_normalized` from the item's `Color Family` variation attribute.
- A normalized title derived from the Daraz title.
- A canonical `variation_key` that includes the normalized Color Family plus other variation attributes, sorted deterministically.
- An `identity_key` of `title:<normalized_title>|variation:<variation_key>`.

No inventory SKU is assumed. The unnamed/index-like first column in either spreadsheet is ignored, and Daraz `seller_sku` is stored for reference only. A mapping identity is based on the Daraz title + variations + Color Family and always points to one source-scoped inventory item.

Normalization:

- Unicode NFKC, lowercase, collapse spaces, standard punctuation.
- Strip marketplace noise configured in `app_settings` (e.g. "free delivery", "cod available", "best seller", "new" — only when safe).
- Canonicalize variation names and deterministic ordering.
- Color normalization is **surface-only** (NFKC, trim, collapse whitespace, lowercase). It must never replace one color family with a semantically different one (for example Pink vs Light Pink vs Rose).
- Preserve meaningful model numbers, pack sizes, and units.
- `variation_key` example: `Color Family=Blue;Size=M`.
- Inventory matching operates on `ITEM`, `VARIATIONS`, and parsed inventory colors, and never merges items across the two source spreadsheets.

### 6.2 Color Family rules

1. Extract the exact `Color Family` value from every Daraz order item and store it unmodified.
2. Store both the raw and normalized value. The raw value is used for display and WhatsApp notifications; the normalized value is used for exact color matching.
3. Color Family is a mandatory part of `variation_key` and `identity_key`.
4. All reusable confirmed mappings are product + color mappings. A confirmed mapping for Pink is reused only for the same product + Pink identity.
5. Color matching is exact at the normalized string level. Known synonyms require an explicit admin mapping; they are never applied automatically.
6. An unknown, missing, or ambiguous color always goes to manual review. It must never fall back to another confirmed color mapping or to a color-agnostic product mapping.
7. If an inventory row's `VARIATIONS` support colors, the candidate color must match the Daraz normalized color exactly. A mismatch is visibly shown and is not auto-eligible.
8. If an inventory row's `VARIATIONS` do not list colors, the admin may still confirm a product + color mapping manually; the mapping records `inventory_color_not_listed` so the decision remains transparent.
9. Manual color correction creates a new mapping version and audit entry. Historical allocations and ledger entries are not silently changed.
10. Color appears prominently in the order dashboard, order detail, matching review, inventory matching view, allocation snapshots, audit history, and vendor messages.

### 6.3 Resolution order (highest priority first)

1. **Confirmed mapping for the exact product + Color Family + variation identity** (same `channel_id` and `identity_key`).
2. Candidate generation for review only:
   - Title, alias, keyword, and fuzzy similarity against inventory `ITEM` and `VARIATIONS`.
   - Color compatibility as a hard evidence gate; mismatched colors are never presented as an automatic match.
   - No inventory SKU equality rule in v1.
   - Optional semantic/LLM suggestions (propose-only).
3. Manual review whenever no exact confirmed product + color mapping exists, the color is missing/ambiguous/unknown, a conflict exists, or confidence is insufficient.

**v1 safety rule:** only a previously confirmed exact product + color mapping auto-allocates. A first-time match is shown as a review candidate, even if the title and color look exact. Once the admin confirms it, the product + color mapping is permanent and future identical identities auto-allocate. There is no automatic SKU rule and no color-agnostic fallback.

### 6.4 Confidence

`confidence` is an explainable score, stored with a JSON breakdown:

```json
{
  "color_exact_match": true,
  "inventory_color_supported": true,
  "alias_coverage": 0.45,
  "token_similarity": 0.82,
  "fuzzy_ratio": 0.79,
  "variation_compatible": true,
  "final": 0.81
}
```

- Confirmed exact product + color mapping reuse: confidence `1.000`, allocation `match_source = learned_product_color_mapping`; the mapping's own source remains unchanged.
- Color mismatch, unknown color, or missing color: not auto-eligible regardless of title score.
- AI suggestion: capped at `0.75` and always `proposed`.
- Review bands are configurable; defaults: `>= 0.85` high, `0.55–0.85` medium, `< 0.55` low. High confidence does not auto-confirm unless the exact product + color mapping is already confirmed.

### 6.5 Learning flow (manual confirmation)

1. Server locks the Daraz identity scope (`channel_id` + `identity_key`).
2. Validate that the inventory item exists, the owner is valid, a rate is available for payable creation (when third-party), and the variation is compatible.
3. Require a present, unambiguous normalized Color Family. Missing or ambiguous color cannot produce a reusable confirmed mapping; the order may still be resolved manually, but every later item with the same missing/ambiguous color returns to review.
4. Check for an existing active confirmed mapping with the same identity:
   - same inventory item and same color → idempotent success;
   - different inventory item or color → **conflict**, blocked, review required.
5. If inventory variations list colors, require the selected inventory color to match the Daraz normalized color. A deliberate exception is allowed only through a reason-capturing manual override, recorded as `manual_override`.
6. Insert a new `product_mappings` row with `status = confirmed`, source `manual_confirmation`, version incremented, and raw/normalized color + variation + keywords/aliases persisted.
7. If this is a correction, mark the previous mapping `superseded`, link both directions, and never mutate its identity, target, color, or variation.
8. Write `mapping_audit_logs` before/after states, including colors.
9. Resolve the review; allocate the current order item; create a payable only for a third-party allocation with a valid Vendor Price snapshot, and create a notification only for the applicable vendor.
10. Future identical product + color identities reuse the confirmed mapping with confidence 1.0. A different color is evaluated separately and cannot use this mapping.

### 6.6 Corrections and conflict handling

- **Color-specific correction:** admin changes the mapped inventory item and/or inventory color for the same Daraz product + color. The old confirmed row becomes `superseded`; a new row is created and audited with old/new color values. Historical allocations and ledger entries remain untouched; open items are re-evaluated. If the old vendor was already notified or paid, an explicit reversal/correction flow is required and audited.
- **Color change on an order item:** reprocessing creates a corrected allocation and notice. It never edits the historical color snapshot in place.
- **Conflict:** the same Daraz identity (including color) would be confirmed to two different inventory items. The system blocks the second confirmation, marks the case `mapping_conflict`, and opens a review. No automated allocation occurs until a human resolves it. Resolution supersedes one side with full audit.
- **Unknown color:** no fallback. The item is reviewed manually; a new color-specific confirmed mapping is created only after explicit confirmation.
- **No silent overwrite:** fields on confirmed rows (identity, target item, owner, color, variation) are immutable. Status transitions and supersede links are the only mutations, and all are audited.

### 6.7 Color- and variation-specific mapping behavior

- Daraz variation properties, especially `Color Family`, are stored both raw and normalized.
- A mapping is specific to the full product + color + variation identity. Separate colors may map to different inventory items.
- Example: `Cartoon Squishy Toy` + `Color Family: Pink` is confirmed to inventory `Strawberry Squishy` with variation Pink. A future Pink item reuses that mapping. A future Blue item is a separate review case until Blue has its own confirmed mapping.
- If Daraz color is missing or ambiguous, the review shows the raw variation payload and flags it; the system does not infer a color from the product title.
- Inventory items with no listed colors may still be mapped manually, but the mapping records that the inventory color was not listed; subsequent colors remain separate mappings.

### 6.8 Persistence, replay, and audit guarantees

- Confirmed product + color mappings, conflicts, reviews, keywords, aliases, and audit history live only in PostgreSQL.
- The matching index is rebuilt from PostgreSQL after every restart; losing an in-memory index cannot lose learning.
- Re-running the same order pipeline reuses the same confirmed product + color mapping and produces no duplicate ledger/notification effects.
- Mapping creation/confirmation/correction events are recorded with actor, timestamp, reason, and old/new state, including color values.
- A confirmed mapping can be deactivated only through an audited action; its row is retained for history.
- Missing/ambiguous-color resolutions are not converted into silent reusable mappings.

### 6.9 Uncertainty boundary

- Candidate scoring produces evidence, not truth.
- Only an admin-confirmed exact product + color mapping may auto-allocate.
- AI suggestions never get `status = confirmed`, never create payables, and never send notifications.
- Missing, ambiguous, or unknown colors always remain review cases; they never fall back to a different color.
- `matching_reviews.candidate_snapshot` is a frozen copy of the evidence presented at review time, including raw and normalized colors, so later changes cannot hide what the operator saw.

### 6.10 Worked color example

```text
Daraz order item:
  Title: Cartoon Squishy Toy
  Color Family raw: Pink
  Color Family normalized: pink

Confirmed mapping:
  Inventory item: Strawberry Squishy
  Inventory variation: Pink
  Owner: SARLZ
  Vendor Price snapshot: available from the SARLZ row

Future order:
  Cartoon Squishy Toy + Pink  -> reuses the confirmed mapping automatically
  Cartoon Squishy Toy + Blue  -> no color-specific mapping; goes to manual review
  Cartoon Squishy Toy + missing/ambiguous color -> manual review, never guessed
```

---

## 7. External Integrations and Credentials Required

No secrets are requested now. The following will be configured through environment variables or a secret store only when the relevant phase begins.

### 7.1 Daraz Open Platform

| Item | Purpose | Notes |
|---|---|---|
| App Key | API authentication | Existing credentials |
| App Secret | Request signing | Existing credentials; never logged |
| Access Token | Authorized seller calls | Existing; encrypted at rest |
| Refresh Token | Token renewal | Encrypted; refresh job + failure alert |
| Region/base URL | Correct Daraz endpoint | Region-specific; configurable |
| Seller/channel identity | Scope orders to the right store | May be one channel in v1; schema supports more |
| Webhook secret/config | Verify callbacks (if available) | Optional in v1; polling is the baseline |
| App permissions | Order read access | Read-only order scope; no catalog writes |

Integration rules:

- Use only the official Daraz API; no scraping.
- Sign every request according to the current Daraz Open Platform spec; refresh tokens proactively before expiry.
- Respect rate limits with bounded concurrency, exponential backoff, jitter, and `Retry-After` when provided.
- Persist raw payloads for audit, but redact tokens and minimize PII.

### 7.2 Google Sheets (read-only)

The application will use a **direct Google Sheets API integration**. The SheetDB connector used inside ChatGPT is not assumed to be available to this standalone application, and it is not part of this architecture.

| Item | Purpose |
|---|---|
| Google Cloud service account JSON | API authentication |
| OAuth scope `spreadsheets.readonly` | Read-only API access |
| Spreadsheet **Daraz Hisaab Automation** | SARLZ inventory and rates |
| Tab **Consolidated Inventory** | Exact SARLZ data tab |
| Spreadsheet **Evo & MTF** | EVO and personal MTF inventory and rates |
| Tab **Consolidated Inventory** | Exact EVO & MTF data tab |
| Header-driven column configuration | SARLZ: `ITEM`, `Vendor Price`, `VARIATIONS`, `Total Quantity`, and all ten confirmed quantity columns; EVO & MTF: `ITEM`, `Actual Price With Packing`, `Vendor Price`, `TOTAL`, `VARIATIONS`, `Total Quantity`, `EvoStore`, `MTF` |
| Category heading configuration | Exclude `PENS COLOURS`, `Travel Kits`, and similar rows |

Spreadsheet IDs are known from the existing configuration/conversation but are supplied at runtime through environment variables; literal IDs are not committed. Tab names are fixed as shown above.

Read-only enforcement (defense in depth):

1. The service account requests **only** `https://www.googleapis.com/auth/spreadsheets.readonly`.
2. Each spreadsheet is shared with the service account email as **Viewer**.
3. The backend exposes a narrow Sheets wrapper with only read operations (`values.get`); no write/update client is part of the codebase.
4. Automated tests assert that only read operations are called by the integration layer, and a static guard checks for accidental write-method usage.
5. Header schema is validated on every sync; drift raises a visible alert instead of silently guessing columns.
6. The unnamed/index-like first column is ignored and is never treated as a SKU.
7. The application never asks for or stores a Google user's personal credentials.
8. No worksheet state, formatting, values, or metadata are ever modified.

### 7.3 WhatsApp (separate number)

| Item | Purpose |
|---|---|
| Dedicated phone number/SIM | Separate WhatsApp account, as required |
| Pairing method | QR or pairing code at first setup; session persisted |
| Existing group JID(s) | Destination group(s) |
| Internal service token | Authenticate backend ↔ WhatsApp service calls |
| Session encryption key | Protect persisted Baileys auth state |

Baileys is an unofficial WhatsApp Web multi-device client. Risks and mitigations:

- **Account ban/restriction risk** is real. Use the dedicated number only for internal vendor notifications, low volume, human-triggered patterns, no customer marketing, and conservative send pacing.
- Session auth files are sensitive; store them encrypted, restrict filesystem permissions, and back them up securely.
- One service instance owns the session; avoid duplicate instances connecting with the same session.
- On logout/invalid session, stop sending and alert the admin for re-pairing.
- Rate-limit sends, add jitter, batch per order/vendor, and never retry an ambiguous send blindly (to avoid duplicate messages).
- Official WhatsApp Business Cloud API does not support group messaging the way this workflow needs; if group support becomes unreliable, fallback options are individual vendor chats or another internal channel. This is an accepted-risk decision to confirm before Phase 5.
- Baileys is used only for outbound notifications; no automated replies to customers.

### 7.4 Infrastructure / application credentials

| Item | Purpose |
|---|---|
| PostgreSQL connection URL | Database |
| App encryption key (e.g. Fernet) | Encrypt Daraz tokens and stored secrets |
| JWT/session signing secret | Admin auth |
| Admin account bootstrap settings | Initial login (password provided at runtime, not committed) |
| Internal API token/HMAC key | WhatsApp service ↔ backend |
| Optional TOTP secret | 2FA for admin |
| Optional login rate-limit backend | In-memory or Postgres-based; Redis optional |

### 7.5 `.env.example` variable names (values omitted)

```text
APP_ENV=
APP_BASE_URL=
API_INTERNAL_TOKEN=
SESSION_SECRET=
TOKEN_ENCRYPTION_KEY=
DATABASE_URL=
ADMIN_USERNAME=
ADMIN_PASSWORD_BOOTSTRAP=
DARAZ_BASE_URL=
DARAZ_APP_KEY=
DARAZ_APP_SECRET=
DARAZ_ACCESS_TOKEN=
DARAZ_REFRESH_TOKEN=
DARAZ_SHOP_ID=
GOOGLE_SERVICE_ACCOUNT_FILE=
# Real spreadsheet IDs are supplied at runtime; never commit them.
GOOGLE_SHEET_SARLZ_SPREADSHEET_ID=
GOOGLE_SHEET_EVOMTF_SPREADSHEET_ID=
GOOGLE_SHEET_SARLZ_TAB="Consolidated Inventory"
GOOGLE_SHEET_EVOMTF_TAB="Consolidated Inventory"
WHATSAPP_SERVICE_URL=
WHATSAPP_INTERNAL_TOKEN=
WHATSAPP_GROUP_JID=
WHATSAPP_SESSION_DIR=
WHATSAPP_SESSION_ENCRYPTION_KEY=
ORDER_POLL_INTERVAL_SECONDS=
SHEETS_SYNC_INTERVAL_SECONDS=
```
Actual values are supplied only at runtime and never committed.

---

## 8. API Surface (Draft)

### Public/admin API (`/api/v1`)

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/login`, `POST /auth/logout`, `GET /auth/me` |
| Dashboard | `GET /dashboard/summary`, `GET /dashboard/integration-health` |
| Orders | `GET /orders`, `GET /orders/{id}`, `POST /orders/{id}/reprocess`, `GET /orders/{id}/items` |
| Matching review | `GET /matching/reviews`, `GET /matching/reviews/{id}`, `POST /matching/reviews/{id}/resolve` (requires product + color decision), `POST /matching/reviews/{id}/dismiss` |
| Mappings | `GET /mappings` (filter by product, color, source), `GET /mappings/{id}`, `GET /mappings/{id}/audit`, `POST /mappings/{id}/keywords`, `POST /mappings/{id}/aliases`, `POST /mappings/{id}/correct` (audited color/item correction/supersede), `POST /mappings/{id}/deactivate` |
| Inventory | `GET /inventory/items` (filter by source/color/duplicate state), `GET /inventory/items/{id}`, `GET /inventory/sources`, `GET /inventory/validation-warnings`, `POST /inventory/sync` |
| Vendors | `GET /vendors`, `GET /vendors/{id}`, `GET /vendors/{id}/ledger`, `GET /vendors/{id}/balance` |
| Ledger | `POST /ledger/entries` (addition/deduction/adjustment), `POST /ledger/payments`, `POST /ledger/entries/{id}/reverse`, `GET /ledger/entries`, `POST /settlements`, `GET /settlements` |
| Sourcing | `GET /sourcing-requests`, `POST /sourcing-requests`, `POST /sourcing-requests/{id}/resolve`, `POST /sourcing-requests/{id}/cancel` |
| Notifications | `GET /notifications/outbox`, `POST /notifications/{id}/retry`, `POST /notifications/{id}/cancel`, `GET /notifications/outbox/{id}` |
| Integrations | `GET /integrations/health`, `GET /integrations/sync-runs` |
| Audit | `GET /audit/mappings`, `GET /audit/admin` |
| WhatsApp status | `GET /whatsapp/status`, `POST /whatsapp/pair/start`, `POST /whatsapp/pair/code` |
| Webhooks | `POST /webhooks/daraz` (signature verified) |

### Internal API for the WhatsApp service (`/internal/v1`)

| Endpoint | Purpose |
|---|---|
| `POST /internal/outbox/claim` | Atomically claim due messages (`SKIP LOCKED`, lease) |
| `POST /internal/outbox/{id}/result` | Report `sent`, `failed`, or `needs_review` with provider message ID/error |
| `GET /internal/health` | Service and queue health |
| `GET /internal/session/status` | Baileys connection/pairing state |

Internal endpoints are restricted to the private network and authenticated with a bearer token plus HMAC/timestamp replay protection.

---

## 9. Frontend (Admin UI)

| Page | Purpose |
|---|---|
| Login | Single-admin authentication; optional TOTP |
| Dashboard | Pending reviews (including color issues), unmatched items, payable balances, WhatsApp health, last sync/order fetch, failed outbox |
| Orders | Filter by date/status/vendor/match state/Color Family; show exact color on each row; open detail |
| Order detail | Items with exact raw and normalized Color Family, variations, matched inventory/color, owner, Vendor Price, allocation state, notification state, ledger linkage, history |
| Matching review | Exact Color Family prominently displayed; candidate evidence including color compatibility, inventory stock/rate/owner, keywords/aliases; confirm a color-specific mapping, choose another item/color, reject, request sourcing |
| Mappings | Browse confirmed/proposed/superseded/conflict mappings with exact color; audit timeline; keyword/alias editing and audited color corrections |
| Inventory | Read-only mirrored sheet data, category context, raw `VARIATIONS` and parsed colors, per-column quantities, owner aggregates, Vendor Price, Total Quantity validation, duplicate warnings, last sync warnings; trigger sync |
| Vendors | Balances and routing settings (WhatsApp group mapping) |
| Vendor ledger | Entries, running balance, manual addition/deduction/payment, reversal, settlement batches, CSV export |
| Sourcing | Open/requested/fulfilled requests showing exact color; resolve to a supplier and reallocate with a payable against that supplier |
| Notifications | Outbox states, exact rendered color/message preview, errors, retry/cancel, WhatsApp session status |
| Audit | Mapping/color correction and administrative audit history |
| Settings | Matching thresholds/noise words, category heading rules, integration health, retention; no secrets displayed |

UI rules:

- Destructive or financially material actions require explicit confirmation and show a preview.
- Confirmed-mapping edits are never inline silent saves; correction is a dedicated, reason-capturing flow.
- Color Family is always visible on order and matching screens. Raw values are displayed; normalized values may be shown as secondary technical detail. Missing/ambiguous/unknown colors get a clear review badge.
- Color mismatches are visually distinct and cannot be confirmed as exact matches without an explicit manual override and reason.
- Personal MTF allocations are visually distinct and show "no vendor payable"; MTF is never shown as a vendor and never appears in vendor notification targets.
- Inventory views separate per-column quantities from owner aggregates and show `Total Quantity` only as a validation cross-check, not as stock.
- Duplicate fingerprint warnings, missing Vendor Price, and inconsistent totals are prominent and actionable.
- Amounts display in PKR with two decimals; dates in Asia/Karachi.

---

## 10. Background Jobs, Duplicate Handling, and Retries

### 10.1 Scheduled jobs

| Job | Default cadence | Responsibility |
|---|---|---|
| Daraz order poll | 5 minutes (configurable) | Fetch updates since watermark with overlap window; upsert; run pipeline |
| Google Sheets sync | 15–30 minutes (configurable) | Read-only snapshot of both confirmed tabs; validate headers, category headings, duplicate fingerprints, Total Quantity, rates, variations, and colors; update items/stock/rates |
| Outbox dispatcher | Continuous / 30 seconds | Prepare due notifications with exact Color Family; WhatsApp service claims them |
| Reconciliation | Daily and on demand | Compare recent Daraz orders with local DB; detect missed/changed orders |
| Token refresh | Before expiry + hourly check | Refresh Daraz token safely; alert on failure |
| Retention cleanup | Daily | Delete/redact expired raw PII payloads; never delete ledger/mapping history |

Each job uses:
- a `job_runs` record with status and metrics;
- a PostgreSQL advisory lock to prevent concurrent duplicate runs;
- lease-based claims for outbox rows;
- cursor/watermark updates only after a successful commit.

### 10.2 Duplicate orders

Sources of duplication:

- Poll overlap (same order fetched twice).
- Webhook redelivery or webhook + poll race.
- Worker crashes/retries.
- Manual reprocessing.

Mitigations:

1. Stable unique keys: `(channel_id, platform_order_id)` and `(channel_id, platform_order_item_id)`; insert/upsert is idempotent.
2. Webhook fingerprint unique constraint, with signature and timestamp verification.
3. Per-order advisory lock during pipeline execution.
4. Financial effects keyed uniquely: one payable per allocation; one reversal per original entry; one notification per logical event.
5. State machine only moves forward; reprocessing reuses existing rows and effects.
6. Reconciliation job flags local orders missing from Daraz and vice versa.

### 10.3 Retry policy by integration

| Integration | Retry behavior |
|---|---|
| Daraz API | Retry transient errors (timeouts, 5xx, 429) with exponential backoff + jitter; honor `Retry-After`; cap attempts; dead-letter and alert. Do not retry validation/auth errors blindly. |
| Google Sheets | Retry transient read failures; alert on persistent failure or schema drift. Never write. |
| WhatsApp service | At-least-once outbox with bounded automatic retries only for clear connection failures. If send state is ambiguous, mark `needs_review` and require an operator decision to avoid duplicate messages. |
| Ledger | Not retried directly; idempotency keys make safe re-execution possible. Reversals are explicit. |
| Matching | Re-evaluate unresolved items when inventory changes; never retroactively change confirmed mappings or historical allocations. |

### 10.4 Order changes, cancellations, returns

- Status changes are recorded in `order_status_history`.
- Cancellation/return of a previously payable item creates an `order_reversal` ledger entry (idempotent) and a cancellation/update notification; the original entries remain.
- Quantity reductions reverse only the reduced portion with an audited adjustment.
- A corrected Color Family or variation triggers re-matching. Historical allocation snapshots are preserved; a new allocation version is created and any affected notification/ledger effect is corrected explicitly.
- Corrections after notification/payment require an explicit reversal and new allocation; no silent edits.

### 10.5 Failure visibility

- Dashboard cards for: failed jobs, token expiry, Sheets schema drift, duplicate fingerprints, missing rates, Total Quantity mismatches, missing/unknown colors, WhatsApp disconnected, pending/failed/ambiguous notifications, unmatched order items, overdue sourcing requests.
- Admin receives an alert through the same internal WhatsApp channel only if the session is healthy; otherwise the failure is visible in the dashboard and logs.
- Dead-lettered outbox rows and failed sync runs are never silently dropped.

---

## 11. Security and Privacy

### 11.1 Application security

| Area | Control |
|---|---|
| Admin auth | Single seeded admin; Argon2id password hashing; short-lived JWT in httpOnly/SameSite cookie; optional TOTP; login rate limiting |
| Authorization | All admin routes require authentication; internal routes require service auth; no public write endpoints |
| CSRF/XSS | Cookie-based auth with CSRF protection; React escaping; strict Content-Security-Policy |
| Secrets | Runtime env/secret store; encrypted DB fields for Daraz tokens; never logged; `.env` gitignored |
| Encryption in transit | HTTPS when remote; internal services on private Docker network |
| Database | Least-privilege app role; backups encrypted; migrations reviewed |
| Webhooks | Signature verification, timestamp freshness, dedupe by fingerprint, rate limiting |
| Internal service | Bearer token + HMAC signature + timestamp to prevent spoofing/replay; expose only on private network |
| Audit | Append-only mapping and ledger audit; admin action log; no destructive financial endpoints |
| Dependency safety | Pinned versions; CI vulnerability scan; backend lint/type checks; frontend lint/type checks |
| Network exposure | Bind to localhost/private interface by default; recommend Tailscale/private access rather than public internet |

### 11.2 Google Sheets read-only protection

- Direct Google Sheets API integration with a dedicated service account; the ChatGPT/SheetDB connector is not used or assumed.
- Service account requests only `spreadsheets.readonly`.
- Both spreadsheets are shared as Viewer (not Editor).
- The code contains only read calls, with tests enforcing that assumption and a static guard against write scopes/methods.
- The application displays a clear "Read-only source" label and never offers an editing control.
- Sync errors never modify the source; they only report.
- Credentials and spreadsheet IDs are supplied at runtime and excluded from version control.

### 11.3 WhatsApp and account-risk controls

- Separate dedicated number; no reuse of a personal primary number.
- Outbound-only to configured internal groups; no unsolicited customer messaging.
- Rate limiting, jitter, batching, and retained message logs.
- Session files encrypted and excluded from git; backups protected.
- Automatic stop on logout/auth failure; manual re-pair.
- Explicit operator acknowledgment of the unofficial-client risk before enabling production sends.
- Dry-run mode: render and store messages in the outbox without sending until enabled.

### 11.4 Privacy and retention

- Buyer PII (name/phone/address) is stored only if operationally necessary; logs redact it.
- Raw payload retention is configurable (e.g. 90 days); financial summaries and mapping history are retained.
- Exports are generated on demand and never publicly served.
- No secrets or PII in frontend bundle, error messages, or audit snapshots.

---

## 12. Testing and Quality

### 12.1 Backend

- Unit tests: title normalization, color extraction and surface normalization, identity keys including Color Family, variation parsing, category heading detection, Total Quantity validation, owner attribution, rate parsing, ledger signs, idempotency keys, color/item conflict rules.
- Integration tests against a disposable PostgreSQL (testcontainers or CI service):
  - duplicate order insertion;
  - webhook + poll race;
  - duplicate payable prevention;
  - mapping confirmation conflict;
  - supersede/correction audit including color;
  - color-specific mapping priority and isolation;
  - unknown/missing/ambiguous color review;
  - personal MTF never creates a payable or normal notification;
  - workbook sync with missing/renamed columns, duplicate fingerprints, category headings, and inconsistent totals;
  - outbox claim/lease/retry;
  - MTF sourcing resolution creating a payable against the selected supplier.
- Golden fixtures mirror the actual headers: all ten SARLZ vendor quantity columns, `Actual Price With Packing`, `TOTAL`, `Total Quantity`, `EvoStore`, `MTF`, `VARIATIONS`, and sample category heading rows.
- No test may require real Daraz/Google/WhatsApp credentials; use fakes/fixtures.

### 12.2 Required regression test matrix

| # | Test | Required proof |
|---|---|---|
| 1 | All SARLZ quantity columns aggregate under SARLZ | Each of `SARLZ Qty`, `Office Qty`, `Ammara Qty`, `Ammi Qty`, `Khurram Pervez Saas Qty`, `Raahim Qty`, `Home Goods Qty`, `Taha Qty`, `Zainab Qty`, `Laiba Qty` creates a stock level owned by SARLZ; SARLZ availability is their sum |
| 2 | `Taha Qty` is not personal stock | `Taha Qty` maps to owner SARLZ; it never maps to MTF and never suppresses an MTF-zero sourcing request |
| 3 | `EvoStore` belongs to EVO | Every `EvoStore` stock level has owner EVO, never SARLZ or MTF |
| 4 | `MTF` belongs to personal Taha inventory | Every `MTF` stock level has owner MTF with `is_personal = true`; allocation creates no ledger entry and no normal vendor notification |
| 5 | `Total Quantity` is not double-counted | No stock level or stock-level sum includes `Total Quantity`; only mapped quantity columns are stock; validation compares totals without altering quantities |
| 6 | Category heading rows are excluded | Rows such as `PENS COLOURS` and `Travel Kits` create no inventory item; the following product rows inherit the category context |
| 7 | No Google Sheets write operation exists | Static scan and mocked client tests show only read operations (`values.get`/spreadsheets.read) are called; requested scope is `spreadsheets.readonly`; no writer method exists in the wrapper |
| 8 | Exact Color Family extraction | The exact original `Color Family` value is stored raw; the normalized value is surface-only; extraction handles case/whitespace without losing the original |
| 9 | Color is part of identity | Pink and Blue for the same Daraz product produce different identity keys and different confirmed mappings |
| 10 | Distinct colors are never interchangeable | A confirmed Pink mapping does not auto-allocate a Blue order; Blue goes to review unless it has its own confirmed mapping |
| 11 | Unknown color never falls back | A color with no exact mapping or inventory support is flagged `unknown_color`, never mapped to another confirmed color |
| 12 | Missing/ambiguous color goes to review | Missing Color Family → `missing_color`; multiple/conflicting values → `color_ambiguous`; neither auto-confirms nor auto-allocates |
| 13 | Persistent product + color learning | A confirmed product + color mapping survives application restart/new DB session and auto-reuses for a future identical color; other colors remain separate |
| 14 | Color is snapshotted and audited | Allocation stores raw/normalized Daraz and inventory color; audit before/after states include color changes |
| 15 | Vendor messages contain exact color | Rendered outbox message for a vendor includes the raw Color Family value and only that vendor's items |
| 16 | Payable uses Vendor Price only | Payable rate equals the `Vendor Price` snapshot; `Actual Price With Packing` and `TOTAL` never affect payables |
| 17 | Duplicate fingerprints are not merged | Two rows with the same deterministic fingerprint produce a warning and `duplicate_unresolved` state; neither is silently merged or auto-allocated |
| 18 | Sources are not merged | Same-looking product names in the two spreadsheets remain separate inventory items; a mapping selects exactly one source |
| 19 | MTF sourcing follows the supplier | When MTF stock is zero and a supplier is selected, the resulting supplier allocation creates a payable against that supplier, not MTF |
| 20 | Missing rate blocks payable | A missing/invalid `Vendor Price` creates a visible warning and prevents automatic payable creation until resolved |

### 12.3 Frontend

- TypeScript strict mode; Zod validation at boundaries.
- Component tests for matching review (especially color display/selection), inventory validation views, and ledger forms.
- Playwright smoke tests for core flows, including confirmation that a color mismatch cannot be silently accepted.

### 12.4 WhatsApp service

- Unit tests for message rendering with exact color and only eligible vendor items.
- Unit tests for retry classification with a mocked Baileys layer.
- Integration smoke test against the internal API using a fake sender.
- No automated test connects to a real WhatsApp account.

### 12.5 CI gates

- Backend: Ruff + mypy + pytest.
- Frontend: ESLint + `tsc` + tests.
- WhatsApp: ESLint + `tsc` + tests.
- Migration check, dependency audit, and Google Sheets read-only static guard.
- The project is not considered done until lint/typechecks/tests pass.

---

## 13. Implementation Phases

Estimates are indicative for a part-time solo project and will be refined after approval and credential/sheet inspection.

### Phase 0 — Foundations and safety rails (approx. 2–4 days)

Deliverables:

- New repository scaffold, `docker-compose`, `.env.example`, `.gitignore`.
- PostgreSQL, Alembic baseline migration, FastAPI skeleton, Next.js shell, WhatsApp service shell.
- Health endpoints, structured logging, config validation, internal-service auth contract.
- Admin auth skeleton and CI (lint/typecheck/test).
- Security baseline: secrets not committed, read-only Sheets policy documented.

Exit criteria: stack starts locally; health checks pass; CI green; no connection to real external services yet.

### Phase 1 — Read-only Google Sheets inventory (approx. 3–5 days)

Deliverables:

- Service account read-only client for the exact spreadsheets/tab `Consolidated Inventory` and header/schema validation.
- Sync **Daraz Hisaab Automation** and **Evo & MTF** sources; explicit owner attribution per real quantity column.
- SARLZ aggregation across all ten vendor columns; `Taha Qty` owned by SARLZ; `EvoStore` owned by EVO; `MTF` personal.
- Inventory items, per-column stock levels, owner aggregates, `Vendor Price` rates, variation/color parsing, `Total Quantity` validation, category heading exclusion, duplicate fingerprint warnings, drift alerts.
- Read-only enforcement tests and no-write static guard.

Exit criteria: both sheets sync without writes; every SARLZ quantity column aggregates to SARLZ; Taha Qty is not personal; EvoStore is EVO; MTF is personal; `Total Quantity` is never stock; category headings are not products; duplicate fingerprints and missing rates are visible; re-sync is idempotent.

### Phase 2 — Daraz order ingestion (approx. 4–6 days)

Deliverables:

- Daraz auth/signing/client with rate limiting and token refresh.
- Polling sync with watermark overlap; optional webhook receiver with signature verification and dedupe.
- Order/item persistence and duplicate protection.
- Exact extraction and storage of Daraz `Color Family` raw and normalized values, with missing/ambiguous flags.
- Order list/detail UI (initial), showing Color Family.

Exit criteria: test and real orders appear once; reruns create no duplicates; token refresh works; webhook replay is ignored safely; every order item retains its exact Color Family value or is flagged for review.

### Phase 3 — Matching engine and persistent learning (core, approx. 1.5–2.5 weeks)

Deliverables:

- Title, `VARIATIONS`, and Color Family normalization, identity keys, candidate generation, explainable scoring.
- Review queue UI with exact color, evidence, inventory color support, and source context.
- Manual confirm/correct/reject of product + color mappings; durable mappings; aliases/keywords; variation-specific mappings.
- Conflict detection, color mismatch handling, supersede flow, audited history.
- Learned reuse of confirmed product + color mappings; AI suggestions gated as propose-only (optional/configurable).
- Restart-persistence tests, color extraction tests, and conflict/golden tests.

Exit criteria: confirmed product + color mappings survive restarts; identical future product + color auto-allocates; different colors stay separate and go to review; no silent overwrite; conflicts block automation; audit shows every correction including color; uncertain/AI results never confirm themselves.

### Phase 4 — Allocations, ledger, and sourcing (approx. 1–1.5 weeks)

Deliverables:

- Order-item allocation with vendor/ownership/Vendor Price/color snapshots.
- Vendor payables, personal-MTF exclusion, reversal flow for cancellations/corrections.
- Manual additions/deductions/payments/adjustments and settlement batches.
- Sourcing requests when personal MTF stock is zero; resolution to another vendor with reallocation, color preservation, and payable against the selected supplier.
- Vendor ledger UI with running balance and CSV export.

Exit criteria: payable math is correct and uses only the snapshotted Vendor Price; personal MTF creates zero ledger entries; reversals are idempotent; sourcing creates a payable against the actual supplier, never MTF; balances reconcile to entries.

### Phase 5 — WhatsApp notifications (approx. 1–1.5 weeks)

Deliverables:

- Node/Fastify/Baileys service with persistent session, encrypted auth files, reconnect logic.
- Internal claim/result endpoints and outbox dispatch.
- Vendor-specific batching per order (only that vendor's items); shared or per-vendor groups.
- Messages include the exact Color Family value and never use `Actual Price With Packing` as a payable rate.
- Dry-run mode, rate limiting, retries, ambiguous-send review, health/pairing UI.
- Dedicated separate number pairing.

Exit criteria: only allocated vendor items are notified; every message shows the exact color; no personal MTF notifications/payables; duplicate prevention proven; disconnects and failures are visible and recoverable; canary messages validated before enabling all sends.

### Phase 6 — Admin workflows and reporting polish (approx. 1–1.5 weeks)

Deliverables:

- Complete dashboard, filters (including Color Family and sync warnings), search, pagination, exports.
- Mapping management with color-correctable audit timelines; integration health pages.
- Error states, empty states, confirmation dialogs, responsive layout.
- Documentation for daily operation.

Exit criteria: daily tasks can be completed entirely through the UI; operator runbook is accurate.

### Phase 7 — Hardening and UAT (approx. 1 week)

Deliverables:

- End-to-end rehearsal with real orders and real sheets (read-only) in local environment.
- Reconciliation checks, backup/restore drill, security checklist, performance sanity.
- Run the complete Section 12.2 regression matrix, including color persistence across restarts and the read-only proof.
- Fix list from UAT; final documentation.

Exit criteria: duplicate/retry/color/security scenarios pass; all source-schema regression tests pass; backups restore; sign-off from owner. Deployment remains out of scope until separately approved.

Suggested sequence: 0 → 1 → 2 → 3 → 4 → 5 → 6 → 7. Phase 5 can run in parallel with 4 only after Phase 3 is stable. No phase touches either Google Sheet or the existing Multi-Store codebase.

---

## 14. Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Baileys restrictions/ban on the dedicated number | Vendor notifications stop | Dedicated number, low volume, jitter/rate limits, dry-run canary, session backup, alert on disconnect, fallback channel plan |
| Daraz token expiry/API changes/rate limits | Missed/late orders | Proactive refresh, backoff, reconciliation, configurable endpoints, alerting, allow manual re-sync |
| Google Sheet structure changes | Wrong mapping/rates | Header signature validation, explicit column map, drift alerts, block auto-attribution on ambiguity |
| No verified SKU / duplicate product rows | Wrong inventory identity and stock | Deterministic source-scoped fingerprint, duplicate review state, no merge, manual resolution |
| Category heading imported as a product | Phantom products and stock | Heading configuration plus structural detection, warnings, and explicit tests |
| `Total Quantity` double-counted | Inflated stock or payables | Store only mapped quantity columns; `Total Quantity` is validation-only and never a stock level |
| Color missing, ambiguous, unknown, or mismatched | Wrong product/vendor/payable | Color-specific identity, exact normalized gate, hard review for missing/unknown, no cross-color fallback, snapshots/audit |
| ChatGPT/SheetDB connector assumed available | Inventory integration fails | Direct Google Sheets API with a dedicated read-only service account |
| Wrong product match creates wrong payable | Financial error | Confirmed-only auto-allocation, review queue, conflict blocking, color/rate/owner snapshots, reversal workflow, audit |
| Buyer/vendor entitlement disputes | Accounting mismatch | Append-only ledger, settlement batches, evidence/timestamps, exportable history |
| Duplicate orders/notifications | Double payables/spam | Stable keys, idempotency keys, unique constraints, leases, reconciliation |
| Worker crash mid-send | Ambiguous WhatsApp state | Small lease window, `needs_review` instead of blind retry, operator resend |
| Secrets exposure | Account compromise | Runtime secrets, encryption at rest, redaction, least privilege, no secrets in repo/logs |
| Google Sheet accidentally modified by future code | Violates hard constraint | Read-only scope + Viewer share + read-only wrapper + tests + code review checklist |
| Too much manual review at launch | Slow adoption | Seed aliases from real `ITEM`/`VARIATIONS` names, batch review UI, color-aware candidates; optional future auto-confirm only with explicit owner approval, unique exact color match, and full audit |
| PII exposure | Privacy risk | Minimize fields, redact logs, retention policy, private access, encrypted backups |

---

## 15. Open Questions (genuinely unresolved)

These do not block plan approval; answers are needed before their relevant phase. Previously ambiguous items are now locked and removed from this list: vendor ownership, purchase-rate column, sheet/tab names, MTF personal status, direct Google Sheets API usage, no stable SKU, and no cross-sheet merging.

### Daraz

1. Region/base URL and whether the existing Daraz app credentials are active (do not share secret values).
2. Are webhooks available for this app, or is polling the only option?
3. Which Daraz statuses represent cancellation, return, and refund, and at what point should payables be reversed?
4. Should multiple stores use one channel or one channel per store? (Schema supports multiple.)
5. Is `Color Family` always present and single-valued for every product? If some categories omit it, those items will always require manual review; confirm that is acceptable.

### WhatsApp

6. One existing group for all vendors, or separate groups per vendor?
7. Should vendor messages include the purchase rate/payable amount, or only order, product, exact color, and quantity information?
8. Preferred pairing method (QR or phone pairing code) and expected daily message volume.
9. Formal acceptance of Baileys account risk, or should an official API/alternative channel be evaluated first?

### Accounting

10. Is `Vendor Price` net of tax/packing/delivery, or are any additions expected? (`Actual Price With Packing` is explicitly not the payable rate.)
11. Should a payable be created at order placement or only after order confirmation/delivery?
12. Settlement cadence and whether opening vendor balances already exist.
13. Policy for partial returns/refunds, cancellations, and vendor deductions.
14. Which suppliers may be used for MTF sourcing, and should sourcing send a separate supplier inquiry message? (MTF itself never receives normal vendor notifications.)

### Matching and color

15. What does the EVO & MTF `TOTAL` column represent (for example, total price)? The plan currently treats it as non-stock and non-payable and does not use it as a rate.
16. Are there additional category heading rows beyond `PENS COLOURS` and `Travel Kits`?
17. Should a first-time exact `ITEM` + exact Color Family match remain manual in v1 (current plan), or may a later policy auto-confirm unique exact matches with full audit?
18. Can one inventory row's `VARIATIONS` list multiple colors, and how are multi-color or variant-heavy rows represented? Should each color be a separate row, or is one row with multiple color tokens expected?
19. Are inventory color values written using the same naming conventions as Daraz Color Family, or will per-product manual color mapping be the normal workflow? (No automatic synonym assumption will be made either way.)
20. Acceptable review confidence thresholds and the initial source for keyword/alias seeds.

---

## 16. Approval Gate

This document defines the architecture and plan only. No application code, database schema, integrations, or deployments have been created.

Revision v0.2 locks in the actual Google Sheets schemas and tabs, the SARLZ/EVO/MTF ownership rules, `Vendor Price` as the only payable rate, `Total Quantity` as validation-only, category-heading exclusion, the no-SKU deterministic identity strategy, and Color Family as a mandatory part of product identity and learned mappings.

On approval, implementation starts with Phase 0 (foundations) and Phase 1 (read-only inventory sync) unless a different order is requested. Google Sheets and the existing Daraz Multi-Store application remain untouched.

