# Local setup on Windows (PowerShell)

Nothing here deploys anything or contacts Daraz/WhatsApp until you explicitly configure and trigger it.

## 1. Install once
- Python 3.12, Node.js 22 LTS, Git, and PostgreSQL 16 (local) for development and tests.
- Create two **local** databases (pgAdmin or `psql`):
  `daraz_vendor` (the app) and `daraz_vendor_test` (disposable, used only by pytest).

## 2. Backend (terminal 1)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
copy ..\.env.example .env        # then edit .env (see below)
alembic upgrade head          # includes the stock reconciliation tables (c3e8a1b95d27)
python -m app.scripts.seed_reference_data
python -m app.scripts.seed_admin
uvicorn app.main:app --reload --port 8000
```
Required `.env` values: `DATABASE_URL` (`postgresql+asyncpg://USER:PASS@localhost:5432/daraz_vendor`),
`SESSION_SECRET`, `TOKEN_ENCRYPTION_KEY` (long random strings), `ADMIN_USERNAME`,
`ADMIN_PASSWORD_BOOTSTRAP`, `CORS_ORIGINS=http://localhost:3000`.

To try the app with **no external accounts**, set `DARAZ_DATA_MODE=fixtures`, `DARAZ_FIXTURE_DIR=./fixtures/daraz`,
`SHEETS_DATA_MODE=fixtures`, `SHEETS_FIXTURE_DIR=./fixtures/sheets`. For real data use `live` / `google`
and follow the manual checklist.

## 3. Frontend (terminal 2)
```powershell
cd frontend
npm ci
npm run dev        # http://localhost:3000  (proxies /api to http://127.0.0.1:8000)
```
If the backend is not on port 8000, set `API_PROXY_TARGET` **before** `npm run build`/`npm run dev`.

## 4. WhatsApp service (terminal 3, optional)
```powershell
cd whatsapp-service
npm ci
$env:WHATSAPP_INTERNAL_TOKEN = "<same value as backend .env>"
$env:WHATSAPP_ENABLE_CONNECTION = "true"     # only when you want to pair
npm run dev
```
Keep `WHATSAPP_DRY_RUN=true` in the backend until you have followed the manual checklist.

## 5. Tests
```powershell
# Backend (uses ONLY the database named daraz_vendor_test on localhost)
cd backend
$env:TEST_DATABASE_URL = "postgresql+asyncpg://USER:PASS@localhost:5432/daraz_vendor_test"
pytest -q
# Frontend
cd ..\frontend
npm test; npm run lint; npx tsc --noEmit; npm run build
# WhatsApp service
cd ..\whatsapp-service
npm run typecheck
```
**Never point `TEST_DATABASE_URL` at Supabase or your app database.** The test fixtures drop and truncate tables;
the harness refuses any name other than `daraz_vendor_test[_suffix]`, any remote host, and any URL parameters.

### Reproduce the isolated release checks

From the repository root, with the backend development environment installed, run:

```powershell
Push-Location whatsapp-service
npm.cmd ci
npm.cmd run typecheck
npm.cmd test
Pop-Location
Push-Location backend
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m mypy app
Pop-Location
.\backend\test-postgres.ps1 -PostgresBin 'C:\Program Files\PostgreSQL\16\bin'
Push-Location frontend
npm.cmd ci
npm.cmd run lint
npm.cmd run typecheck
npm.cmd test
npm.cmd run build
$env:PLAYWRIGHT_CHANNEL = 'msedge'
npm.cmd run test:browser
Pop-Location
```

The PostgreSQL runner needs `initdb.exe` and `pg_ctl.exe` in the specified directory and `psql.exe` on PATH. It initializes a fresh cluster in the Windows temporary directory, binds it to loopback, and creates separate databases for the migration round trip and workflow tests. It stops that cluster on exit. The migration downgrade removes schema objects and their data. Use this runner for downgrade verification. A production rollback requires a tested backup and restoration procedure.

Browser tests start the built frontend on port 31579 and intercept business API requests. On a machine without Edge, install Chromium with `npx playwright install chromium` and clear `PLAYWRIGHT_CHANNEL`.

## 6. Day-to-day workflow
1. Sync Google Sheets (Integrations > Google Sheets) and Daraz orders (Orders > Sync). Sheet syncs can be run any time;
   they only refresh the imported quantity (see `docs/STOCK_RECONCILIATION.md`).
2. Matching review: confirm each product/color match (nothing is auto-confirmed).
3. Open an order > **Allocate stock**: pick EVO / SARLZ / MTF pool, confirm. Short on stock? **Source from vendor**.
4. After you edit a sheet and sync: open **Stock reconciliation**, review changed pools, and record your decision
   (did the sheet already deduct my allocations? is it a real restock/loss?). Nothing is released automatically.
5. Vendors & payables / Ledger: see what you owe; record payments; add or remove hisaab entries.

## Upgrading an existing database
Run `alembic upgrade head`, then sync Google Sheets once. Every pool gets a starting baseline, and any allocations
you already made stay reserved until you confirm them on the Stock reconciliation page.
