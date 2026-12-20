# Files changed in this update (vs. the previously delivered ZIP)

Merge these into your local folder. Nothing was deleted. Your `.env`, WhatsApp session folder and database are not in the ZIP and are untouched.

## Added (16)
- `backend/alembic/versions/d5a9b7c2e418_whatsapp_order_dispatch.py`
- `backend/app/services/orders/__init__.py`
- `backend/app/services/orders/fulfilment.py`
- `backend/app/services/orders/health.py`
- `backend/app/services/whatsapp/dispatch.py`
- `backend/app/tests/helpers.py`
- `backend/app/tests/test_docker_networking.py`
- `backend/app/tests/test_order_workflow.py`
- `backend/app/tests/test_route_authorization.py`
- `docs/WHATSAPP.md`
- `frontend/app/(dashboard)/whatsapp/page.tsx`
- `frontend/components/dispatch-card.tsx`
- `frontend/components/section-tabs.tsx`
- `frontend/lib/sections.test.mjs`
- `frontend/lib/sections.ts`
- `whatsapp-service/src/service.test.ts`

## Modified (44)
- `.dockerignore`
- `.env.example`
- `.github/workflows/ci.yml`
- `.gitignore`
- `README.md`
- `backend/alembic/versions/9b1d5e3a7c42_add_allocations_ledger_sourcing_whatsapp.py`
- `backend/alembic/versions/c3e8a1b95d27_stock_reconciliation_ledger.py`
- `backend/app/api/v1/dashboard.py`
- `backend/app/api/v1/finance.py`
- `backend/app/api/v1/orders.py`
- `backend/app/api/v1/sourcing.py`
- `backend/app/models/__init__.py`
- `backend/app/models/enums.py`
- `backend/app/models/sourcing.py`
- `backend/app/schemas/daraz.py`
- `backend/app/schemas/finance.py`
- `backend/app/services/finance/allocation.py`
- `backend/app/services/finance/ledger.py`
- `backend/app/services/finance/reconcile.py`
- `backend/app/services/finance/stock.py`
- `backend/app/services/sourcing/service.py`
- `backend/app/services/whatsapp/client.py`
- `backend/app/services/whatsapp/service.py`
- `backend/app/tests/test_finance.py`
- `backend/app/tests/test_finance_api.py`
- `backend/app/tests/test_stock_reconciliation.py`
- `backend/pyproject.toml`
- `docker-compose.yml`
- `docs/MANUAL_INTEGRATION_CHECKLIST.md`
- `frontend/app/(dashboard)/integrations/whatsapp/page.tsx`
- `frontend/app/(dashboard)/layout.tsx`
- `frontend/app/(dashboard)/orders/[id]/page.tsx`
- `frontend/app/(dashboard)/orders/page.tsx`
- `frontend/app/(dashboard)/page.tsx`
- `frontend/app/(dashboard)/settings/page.tsx`
- `frontend/app/(dashboard)/sourcing/[id]/page.tsx`
- `frontend/app/(dashboard)/vendors/page.tsx`
- `frontend/components/allocation-panel.tsx`
- `frontend/lib/finance-types.ts`
- `frontend/lib/types.ts`
- `infra/docker/whatsapp.Dockerfile`
- `whatsapp-service/package.json`
- `whatsapp-service/src/index.ts`
- `whatsapp-service/src/whatsapp.ts`

Note: about 17 of the modified backend files changed only because `ruff format` / import sorting was applied so the CI gates (`ruff format --check`, `mypy`) pass. Behaviour is unchanged.
