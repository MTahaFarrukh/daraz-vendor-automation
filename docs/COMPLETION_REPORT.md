# Completion report (current state)

Passing automated tests does **not** make this production-ready. See "Not verified".

## What exists
* **Orders:** one status per order (Needs attention / To allocate / Waiting for quote / Ready to send / Sent /
  Own stock) with a plain next step; one-click allocation per stock source; exact Color Family preserved.
* **WhatsApp order dispatch:** per-vendor message preview (no customer data, no prices), explicit Send bound to the
  text hash, per-item duplicate protection, Sent / Failed / Uncertain states, delivery check before any retry,
  configurable group, rate cap. Baileys retained (see `WHATSAPP.md`).
* **Hisaab:** one payable per external-vendor allocation (qty x snapshotted Vendor Price), none for MTF, payments,
  manual debit/credit, linked reversals, running balances, order-wise history. Ledger append-only in PostgreSQL.
* **Stock:** separate EVO/SARLZ/MTF pools, independent reservation ledger, explicit reconciliation, manual
  adjustments (`STOCK_RECONCILIATION.md`).
* **Dashboard:** orders by stage, orders needing attention, failed WhatsApp messages, vendor balances, connection
  alerts. **Navigation:** Dashboard, Orders, Vendor Hisaab, WhatsApp, Inventory / Stock, Settings.

## December 21 verification

The full PostgreSQL run passed 160 tests. Two subsequent runs covered the final sheet-import and container configuration changes. Their 42 and 8 passing cases bring the combined coverage to 162 distinct passing backend tests. The runs used newly initialized PostgreSQL 16 clusters, fixture inventory and Daraz clients, and mock WhatsApp sends.

| Check | Result |
|---|---|
| Ruff lint and format | Passed |
| Mypy | Passed across 115 source files |
| PostgreSQL migrations | Nine revisions, single head `d5a9b7c2e418`. Upgrade, downgrade to base, and second upgrade passed. Alembic detected no schema drift. This update requires no new migration. |
| Backend packaging | Python wheel built |
| WhatsApp | Typecheck, build and 14 service tests passed |
| Frontend | Lint, typecheck, 19 unit tests and Next.js production build passed |
| Browser workflows | Four headless Edge tests passed across desktop and mobile viewports. Covered stage filtering, SKU search and rejected sign-in with mocked APIs. |

## Changes in this checkout

- Orders preserve an admin-verified variation across repeated imports of the same product and source variation. A conflicting listed colour blocks allocation. Changes to an allocated product, SKU or variation flag it for review and block pending vendor dispatch.
- Fulfilment filters and counts scan all orders in batches. Order search cancels outdated requests.
- Inventory imports honor each configured sheet tab, serialize persistence by source, and reject an older response after a newer import. Existing reservations remain tied to their allocations.
- Allocation and ledger replay checks reject a request ID reused for another transaction. Concurrent matching decisions use transaction-scoped locks.
- The Baileys sender persists an uncertain receipt before network handoff, shares concurrent attempts, and retains its send budget across restarts. A verified non-delivery requires a fresh draft. Admins can save approval separately and check a submitted message for delivery receipts. Internal sourcing notes stay out of messages.
- Docker wiring includes an API readiness probe, an explicit frontend bind address and HTTPS access to Baileys Git dependencies during image build. CI includes disposable migration round trips and browser tests.

## External setup and limits

The existing schema provisions administrators only. The access-control tests cover anonymous requests, disallowed roles and the internal service boundary. The deployment assumes one WhatsApp process per persistent session. Keep the service enabled for dry runs until the selected group, paired device and delivery receipts have been checked.

Google Sheets requires Viewer access for the service account and the two spreadsheet IDs and tab names. Daraz requires a registered application, matching OAuth redirect and seller authorization. Real provider behavior, QR pairing and live delivery require those accounts and a phone. Container startup and restart remain unverified on this Windows host. Docker was unavailable and the registered Ubuntu distribution was missing its WSL disk.

See [the integration checklist](MANUAL_INTEGRATION_CHECKLIST.md) for external checks and [the Windows guide](LOCAL_SETUP_WINDOWS.md#reproduce-the-isolated-release-checks) for exact local test commands. The Compose quick start in the README applies migrations on startup. Use a fresh staging database for its first run.

## Files changed

- `.dockerignore`
- `.github/workflows/ci.yml`
- `.gitignore`
- `README.md`
- `backend/app/api/v1/dashboard.py`
- `backend/app/api/v1/inventory.py`
- `backend/app/api/v1/orders.py`
- `backend/app/api/v1/sourcing.py`
- `backend/app/db/locks.py`
- `backend/app/services/daraz/normalize.py`
- `backend/app/services/daraz/sync.py`
- `backend/app/services/finance/allocation.py`
- `backend/app/services/finance/ledger.py`
- `backend/app/services/matching/service.py`
- `backend/app/services/orders/fulfilment.py`
- `backend/app/services/sheets/config.py`
- `backend/app/services/sheets/normalization.py`
- `backend/app/services/sheets/sync.py`
- `backend/app/services/whatsapp/dispatch.py`
- `backend/app/services/whatsapp/service.py`
- `backend/app/tests/conftest.py`
- `backend/app/tests/test_docker_networking.py`
- `backend/app/tests/test_finance_api.py`
- `backend/app/tests/test_matching_service.py`
- `backend/app/tests/test_order_workflow.py`
- `backend/app/tests/test_sync.py`
- `backend/test-postgres.ps1`
- `docker-compose.yml`
- `docs/COMPLETION_REPORT.md`
- `docs/LOCAL_SETUP_WINDOWS.md`
- `docs/MANUAL_INTEGRATION_CHECKLIST.md`
- `docs/WHATSAPP.md`
- `frontend/app/(dashboard)/orders/[id]/page.tsx`
- `frontend/app/(dashboard)/orders/page.tsx`
- `frontend/app/(dashboard)/sourcing/[id]/page.tsx`
- `frontend/app/(dashboard)/whatsapp/page.tsx`
- `frontend/app/login/page.tsx`
- `frontend/browser-tests/orders.spec.ts`
- `frontend/components/allocation-panel.tsx`
- `frontend/components/dispatch-card.tsx`
- `frontend/components/verify-variation.tsx`
- `frontend/lib/finance-types.ts`
- `frontend/lib/matching-review.ts`
- `frontend/package-lock.json`
- `frontend/package.json`
- `frontend/playwright.config.ts`
- `infra/docker/whatsapp.Dockerfile`
- `whatsapp-service/src/service.test.ts`
- `whatsapp-service/src/whatsapp.ts`
