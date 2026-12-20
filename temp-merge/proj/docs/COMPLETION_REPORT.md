# Completion report

## Implemented and verified (automated)
Backend 127 tests pass (1 skipped: no non-admin role exists), run only against a disposable local Postgres.
- Allocation with row locking, per-owner stock pools, price snapshot, idempotency, reversal.
- **Independent stock reservation ledger + reconciliation** (sheet never auto-releases or adds stock; explicit,
  append-only admin decisions; manual adjustments; baseline on first import; Stock reconciliation page).
- Append-only ledger enforced **inside PostgreSQL** (no UPDATE/DELETE/TRUNCATE), personal-vendor guard,
  immutable allocation snapshots; linked reversals; separate vendor ledgers; manual hisaab entries.
- MTF stock never produces a payable (service + database trigger).
- Sourcing requests, manual quotes, final decision (books a sourcing expense once).
- WhatsApp outbox: preview, exact-hash approval, dry-run default, duplicate-send index, UNKNOWN state for
  timeouts, manual resolution, sanitized errors, single configured group only.
- Dashboard / settings endpoints use real data only; secrets never returned.
- Every new endpoint requires an admin session (tested); strict request validation.
- Migrations `9b1d5e3a7c42` and `c3e8a1b95d27`: tested upgrade, downgrade, upgrade, and no schema drift.
Frontend: production build (18 routes), ESLint, TypeScript, 15 unit tests pass; all routes serve and the API
proxy, origin guard and cookie login were verified against a running backend.
WhatsApp service: typecheck + build; verified signature checks (valid/wrong token/tampered body), send refusal
without pairing, with the real Python client.
End-to-end run on a DB created only from migrations, using fixtures: confirm match -> allocate -> ledger ->
reverse -> hisaab -> statement -> dashboard.

## Bugs found and fixed in existing code
- Confirming a match with "save alias" crashed (`alias_text` vs `alias`).
- 11 failing baseline tests (stale expectations + test-isolation leaks).
- Candidate stock ignored existing allocations and counted personal MTF stock as one pool (now per-owner pools).
- WhatsApp shell hashed an empty body (replayable signatures); now covers the real body.

## Design decisions to confirm
1. **Stock reservations (superseded)**: the earlier "only allocations after the latest sync" rule was removed.
   Stock is now an independent reservation ledger with explicit reconciliation; see `STOCK_RECONCILIATION.md`.
2. Allocation requires an admin-**confirmed mapping for that source**; the UI offers a one-click confirm.
3. Cancellations/returns are admin-entered reversals (orders leaving Ready-to-Ship are never re-fetched).
4. Existing stock gating in matching was kept (drives EVO -> SARLZ fallback suggestion).

## Remaining limitations (honest list)
- **Not run**: real Google Sheets, real Daraz, WhatsApp pairing/sending (no credentials/phone). See checklist.
- **No browser E2E tests** (no browser available). UI behaviour was verified by build/type/lint, route serving,
  and API-level flows, not by clicking. Expect small visual polish items; please review each page.
- Redesign scope: new shell + design tokens apply everywhere; Dashboard, Order detail, Vendors, Statement,
  Payments, Ledger, Sourcing (2), WhatsApp, Settings, Daraz/Sheets split were **rewritten**.
  Matching review, Mappings, Inventory, Orders list, and the Daraz/Sheets cards were **re-themed** (plus an
  allocation column on Orders) but keep their previous layouts.
- Review reason `no_match` for "insufficient stock" is still shown on the Matching review page.
- WhatsApp session files are **not encrypted** (`WHATSAPP_SESSION_ENCRYPTION_KEY` is unused). Protect the folder.
- WhatsApp service default bind changed to 127.0.0.1 (was 0.0.0.0).
- No To-Pack support (whitelist-only), by design.
- Import-order auto-fix (ruff) touched some existing backend files; behaviour unchanged (tests pass).
- No sourcing-request QR/image support, no multi-user roles (admin only).
