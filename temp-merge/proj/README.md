# Daraz Vendor Automation

Internal, single-admin application for read-only Google Sheets inventory and,
in later phases, Daraz order ingestion, matching, vendor accounting, and
WhatsApp notifications.

**Current implementation: Phase 0 foundations and Phase 1 read-only inventory
only.** Daraz order access, matching, ledger, and WhatsApp pairing/sending are
not implemented. The approved scope and business rules are in
[`PROJECT_PLAN.md`](PROJECT_PLAN.md).

## Safety boundaries

- Google Sheets is read-only. The only requested OAuth scope is
  `https://www.googleapis.com/auth/spreadsheets.readonly`.
- No Sheets write method exists in the codebase; a test enumerates the public
  adapter surface to enforce this.
- The existing Daraz Multi-Store codebase, database, and configuration are not
  imported, reused, or modified.
- Real spreadsheet IDs and credentials are supplied at runtime and are never
  committed.
- Fixture mode is available for local development and tests.
- WhatsApp connection, pairing, and message sending remain disabled in this
  phase. The service is a health-checked shell only.
- No deployment is performed by this repository state.

See [`docs/adr/0001-read-only-sheets-boundary.md`](docs/adr/0001-read-only-sheets-boundary.md)
for the read-only enforcement decisions.

## Architecture

```text
Next.js admin UI (:3000)
        |
        | /api/* rewrite
        v
FastAPI API (:8000)  --->  PostgreSQL 16
        ^                     |
        |                     +-- inventory + sync history (Phase 1)
        |                     +-- users, audit, jobs
        |
        +-- read-only Google Sheets adapter (or fixture adapter)
        |
        +-- internal HMAC contract ---> WhatsApp Fastify shell (:3001)
```

The Python worker runs the same inventory sync service on an interval when
`WORKER_SCHEDULER_ENABLED=true`.

## Quick start with Docker Compose

Docker was not available in the implementation environment, so the Compose
stack has not been executed here. The local manual path below was verified.

```powershell
Copy-Item .env.example .env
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

### 4. WhatsApp shell

```powershell
cd whatsapp-service
npm install
npm run build
$env:WHATSAPP_INTERNAL_TOKEN="replace-with-internal-token"
$env:WHATSAPP_ENABLE_CONNECTION="false"
npm start
```

The shell exposes `GET /health` and signed `GET /internal/health`. It does not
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

Public/admin endpoints (cookie session, all Phase 1 reads are admin-visible):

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
npm run build
```

WhatsApp shell:

```powershell
cd whatsapp-service
npm run typecheck
npm run build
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
- WhatsApp shell: `WHATSAPP_SERVICE_URL`, `WHATSAPP_INTERNAL_TOKEN`,
  `WHATSAPP_ENABLE_CONNECTION`, `WHATSAPP_DRY_RUN`

Generate secrets locally, not in committed files:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## Project layout

```text
backend/            FastAPI app, SQLAlchemy models, Alembic, tests, fixtures
frontend/           Next.js admin UI
whatsapp-service/   Fastify health shell
infra/              Dockerfiles and optional Caddy config
docs/adr/           Architecture decision records
```

## Known limitations in this phase

- Docker Compose is defined but unverified in this environment (Docker was
  unavailable).
- No real Google Sheets sync was executed without a service account; fixture
  mode and the read-only adapter tests are verified.
- No Daraz API client, matching engine, allocations, ledger, or WhatsApp
  pairing exists yet.
- The admin is single-role; finer-grained permissions are later-phase work.
- API and worker share one sync service; distributed locking is not implemented
  for multiple worker replicas.

## Stock reservations and spreadsheet updates

The Google Sheets are edited by hand at irregular times, so this system keeps its own reservation ledger and never
assumes a sync includes earlier allocations. Available stock = the lower of (sheet, last confirmed) + manual
adjustments - allocations not confirmed as already in the sheet. A spreadsheet increase is held until you confirm it,
a decrease applies at once, and nothing is released without a recorded decision. See
[docs/STOCK_RECONCILIATION.md](docs/STOCK_RECONCILIATION.md); the UI is under **Stock & money > Stock reconciliation**.
