# Daraz Vendor Automation

Internal, single-admin tool for one job: **process Daraz orders quickly, send each order to the right vendor on
WhatsApp, and keep every vendor's hisaab (what you owe) correct automatically.**

> This project is an internal operations tool. Passing the automated tests does **not** make it production-ready:
> the real Daraz, Google Sheets and WhatsApp integrations have not been exercised with live accounts (see
> [Current limitations](#current-limitations)). Approved scope and business rules: [`PROJECT_PLAN.md`](PROJECT_PLAN.md).

## What it does today

**Orders.** Fetches Ready-to-Ship Daraz orders (To Pack stays off until Daraz whitelists the account). Each order shows
one plain status: *Needs attention*, *To allocate*, *Waiting for vendor quote*, *Ready to send*, *Sent to vendor* or
*Own stock*. Matching never guesses: a missing, unknown or ambiguous Color Family goes to manual review.

**Allocation.** On the order page, one click per stock source (EVO, SARLZ or your own MTF stock) allocates the item.
Nothing is allocated without your click. Stock is conservative and per owner pool; short on stock? start a sourcing
request instead.

**WhatsApp.** The order page shows the exact message for each vendor (product, exact variation, quantity, order
number: no customer details, no prices). You press Send; it goes to the one group you chose. See
[docs/WHATSAPP.md](docs/WHATSAPP.md).

**Hisaab.** Allocating to an external vendor posts one payable (quantity x snapshotted Vendor Price). MTF (your own
stock) never creates a payable. Payments, manual debit/credit entries and corrections are append-only and linked;
vendor statements show running balances.

**Stock.** Google Sheets are read-only input. The system keeps its own reservations and asks you to confirm what a
sheet change means; it never silently releases or adds stock. See [docs/STOCK_RECONCILIATION.md](docs/STOCK_RECONCILIATION.md).

The admin console has six areas: Dashboard, Orders, Vendor Hisaab, WhatsApp, Inventory / Stock, Settings.

## Safety boundaries

- Google Sheets is read-only (`spreadsheets.readonly` scope; a test enforces that no write method exists).
- Every API route requires an admin session except login/logout, liveness and the signed Daraz OAuth redirect. A test
  walks all registered routes to prove it.
- No WhatsApp message is sent without an admin click bound to the exact text; dry-run is the default; the same
  message can never be sent twice; uncertain results are never retried automatically.
- The financial ledger is append-only and enforced in PostgreSQL (no UPDATE/DELETE/TRUNCATE); personal (MTF) stock
  can never receive a ledger entry; allocation prices and quantities are immutable.
- Secrets (tokens, WhatsApp session) are never returned by the API and must never be committed.
- Nothing in this repository deploys anything.

## Architecture

```text
Next.js admin UI (:3000)
        |  /api/* rewrite
        v
FastAPI API (:8000) ---> PostgreSQL 16 (orders, allocations, ledger, stock, audit, outbox)
        |   ^
        |   +-- worker: scheduled Google Sheets sync (optional)
        |
        +-- read-only Google Sheets adapter (or fixtures)
        +-- Daraz Open Platform client (or fixtures)
        +-- signed HMAC calls ---> WhatsApp service (:3001, Baileys) ---> WhatsApp Web
```

Stack: Next.js (App Router) + TypeScript + Tailwind; FastAPI + SQLAlchemy 2 + Alembic; PostgreSQL / Supabase;
Baileys for WhatsApp (OpenWA was considered and not chosen; see [docs/WHATSAPP.md](docs/WHATSAPP.md)).

## Quick start with Docker Compose

Docker was not available in the implementation environment, so `docker compose up` has **not been executed**. The
compose wiring (service-name networking, loopback-only published ports, persistent WhatsApp session volume) is
covered by static tests, and the real WhatsApp service was tested over a non-loopback network address. The local
manual path below was exercised.

```powershell
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
# Fill APP_ENV, APP_BASE_URL, SESSION_SECRET, TOKEN_ENCRYPTION_KEY,
# API_INTERNAL_TOKEN, ADMIN_USERNAME, ADMIN_PASSWORD_BOOTSTRAP, and
# SHEETS_* values. Use long random values; never commit .env.
docker compose up --build -d
docker compose exec api python -m app.scripts.seed_admin
```

The API container applies Alembic migrations and seeds reference vendors and
source configuration on startup. Open `http://127.0.0.1:3000/login`.

Health checks:

- `http://127.0.0.1:8000/health/live`
- `http://127.0.0.1:8000/health/ready`
- `http://127.0.0.1:3001/health`
- `http://127.0.0.1:3000/login`

## Local development

### 1. PostgreSQL

Create a local database and role, for example:

```sql
CREATE ROLE daraz LOGIN PASSWORD 'replace-with-local-password';
CREATE DATABASE daraz_vendor OWNER daraz;
CREATE DATABASE daraz_vendor_test OWNER daraz;
```

Set `DATABASE_URL` in `.env`, for example:

```text
DATABASE_URL=postgresql+asyncpg://daraz:replace-with-local-password@127.0.0.1:5432/daraz_vendor
```

### 2. Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m alembic upgrade head
python -m app.scripts.seed_reference_data
python -m app.scripts.seed_admin
python -m app.scripts.sync_inventory
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`seed_admin` requires `ADMIN_USERNAME` and `ADMIN_PASSWORD_BOOTSTRAP` (minimum
12 characters). `sync_inventory` prints created/updated/deactivated counts and
warnings per source.

### 3. Frontend

```powershell
cd frontend
npm install
npm run dev
```

Open `http://127.0.0.1:3000/login`. The Next.js rewrite proxies `/api/*` to
`API_PROXY_TARGET`, defaulting to `http://127.0.0.1:8000`.

### 4. WhatsApp service

```powershell
cd whatsapp-service
npm install
npm run build
$env:WHATSAPP_INTERNAL_TOKEN="replace-with-internal-token"
$env:WHATSAPP_ENABLE_CONNECTION="false"
npm start
```

The service exposes `GET /health` and signed `/internal/*` endpoints (status, pairing, groups, send). It does not
connect to WhatsApp, pair a number, or send messages.

## Google Sheets configuration

Copy `.env.example` to `.env` and set:

```text
SHEETS_DATA_MODE=google
GOOGLE_SERVICE_ACCOUNT_FILE=C:/path/to/google-service-account.json
GOOGLE_SHEET_SARLZ_SPREADSHEET_ID=...
GOOGLE_SHEET_EVOMTF_SPREADSHEET_ID=...
GOOGLE_SHEET_SARLZ_TAB=Consolidated Inventory
GOOGLE_SHEET_EVOMTF_TAB=Consolidated Inventory
```

1. Create a Google Cloud service account and enable the Google Sheets API.
2. Share both spreadsheets with the service account email as **Viewer**.
3. Keep the JSON key outside the repository (for example `secrets/`).
4. Restart the API and run a sync from the integration page or CLI.

Never grant edit access and never add a write scope. If a spreadsheet ID or
service-account file is missing, the adapter reports not-ready instead of
falling back to writes.

For local fixture mode:

```text
SHEETS_DATA_MODE=fixtures
SHEETS_FIXTURE_DIR=fixtures/sheets
```

Fixtures contain deliberately duplicated identities, a missing rate, invalid
quantity text, and `Total Quantity` mismatches so validation warnings are
visible.

## Inventory semantics

- The unnamed first spreadsheet column is ignored and is not a SKU.
- SARLZ source: all ten quantity columns are owned by SARLZ, including
  `Taha Qty`. Each column is stored separately in `inventory_stock_levels`.
- EVO & MTF source: `EvoStore` is owned by EVO; `MTF` is personal Taha stock.
- `inventory_items.owner_id` is nullable because one EVO/MTF row can contain
  both owners. Stock-level owners are authoritative.
- SARLZ owner total is the sum of its ten columns for display, but the
  individual columns remain intact.
- `Vendor Price` is the only purchase/payable rate. `Actual Price With Packing`
  is not imported as a rate.
- `Total Quantity` is validation only: `ok`, `mismatch`, `missing`, or
  `not_applicable`. It never creates stock.
- Blank quantities become zero. Invalid quantities remain visible as warnings.
- Category heading rows are skipped; their text is preserved as category
  context for following rows.
- Duplicate identity fingerprints are flagged and kept as separate unresolved
  rows. Rows are never merged across the two spreadsheets.
- Re-sync is idempotent by source plus `external_key`.

## API summary

Public/admin endpoints (cookie session, all reads are admin-visible):

- `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`
- `GET /api/v1/inventory/items`
- `GET /api/v1/inventory/items/{item_id}`
- `GET /api/v1/inventory/sources`
- `GET /api/v1/inventory/validation-warnings`
- `POST /api/v1/inventory/sync`
- `GET /api/v1/integrations/health`
- `GET /api/v1/integrations/sync-runs`

Internal endpoint:

- `GET /internal/v1/health` requires a bearer token plus timestamped HMAC
  signature headers.

Health endpoints are unauthenticated: `/health/live` and `/health/ready`.

## Testing and quality gates

Backend:

```powershell
cd backend
python -m ruff check .
python -m ruff format --check .
python -m mypy app
python -m pytest -q
```

Frontend:

```powershell
cd frontend
npm run lint
npm run typecheck
npm test
npm run build
```

WhatsApp service:

```powershell
cd whatsapp-service
npm run typecheck
npm test        # builds, then runs the safety-logic tests
```

GitHub Actions runs these gates in `.github/workflows/ci.yml`, including a
PostgreSQL 16 service for backend tests.

## Environment variables

All names are listed in `.env.example`. Key runtime groups:

- Application: `APP_ENV`, `APP_BASE_URL`, `LOG_LEVEL`, `CORS_ORIGINS`
- Security: `SESSION_SECRET`, `TOKEN_ENCRYPTION_KEY`, `API_INTERNAL_TOKEN`,
  `COOKIE_SECURE`, `SESSION_TTL_MINUTES`
- Database: `DATABASE_URL` and Compose-only `POSTGRES_*`
- Admin bootstrap: `ADMIN_USERNAME`, `ADMIN_PASSWORD_BOOTSTRAP`
- Google Sheets: `SHEETS_DATA_MODE`, `SHEETS_FIXTURE_DIR`,
  `GOOGLE_SERVICE_ACCOUNT_FILE`, spreadsheet IDs, tab names
- Worker: `WORKER_SCHEDULER_ENABLED`, `SHEETS_SYNC_INTERVAL_SECONDS`
- WhatsApp: `WHATSAPP_SERVICE_URL`, `WHATSAPP_INTERNAL_TOKEN`, `WHATSAPP_GROUP_JID` (optional default; the group is
  normally chosen in the UI), `WHATSAPP_ENABLE_CONNECTION`, `WHATSAPP_DRY_RUN` (default true),
  `WHATSAPP_ALLOW_SEND` (default false), `WHATSAPP_MAX_SENDS_PER_HOUR`

Generate secrets locally, not in committed files:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## Project layout

```text
backend/            FastAPI app, SQLAlchemy models, Alembic, tests, fixtures
frontend/           Next.js admin UI
whatsapp-service/   Baileys WhatsApp service (Fastify, signed internal API)
infra/              Dockerfiles and optional Caddy config
docs/adr/           Architecture decision records
```

## Current limitations

- **Never run against live accounts.** Daraz sync, Google Sheets and WhatsApp pairing/sending were tested with
  fixtures, fakes and an unpaired service. Follow [docs/MANUAL_INTEGRATION_CHECKLIST.md](docs/MANUAL_INTEGRATION_CHECKLIST.md).
- **`docker compose up` was not executed** (no Docker where this was built).
- **WhatsApp uses an unofficial WhatsApp Web connection (Baileys).** WhatsApp may restrict or ban numbers that use
  unofficial clients, and delivery is not guaranteed. Use a dedicated number. Session files in
  `.whatsapp-session/` are **not encrypted**: protect that folder and never commit it.
- Orders that leave Ready-to-Ship are never re-fetched, so cancellations and returns are entered by hand (reverse the
  allocation; a linked credit is posted).
- Order fulfilment status and counts are computed over the most recent 3000 orders.
- No browser-level (end-to-end UI) tests; the UI is covered by type, lint, build and unit checks plus API-level flows.
- Single admin role. API and worker share one sync service; there is no distributed locking for multiple workers.
- The Daraz To Pack status is unsupported until Daraz whitelists the account.

## Stock reservations and spreadsheet updates

The Google Sheets are edited by hand at irregular times, so this system keeps its own reservation ledger and never
assumes a sync includes earlier allocations. Available stock = the lower of (sheet, last confirmed) + manual
adjustments - allocations not confirmed as already in the sheet. A spreadsheet increase is held until you confirm it,
a decrease applies at once, and nothing is released without a recorded decision. See
[docs/STOCK_RECONCILIATION.md](docs/STOCK_RECONCILIATION.md); the UI is under **Stock & money > Stock reconciliation**.
