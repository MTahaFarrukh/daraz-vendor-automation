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

## Migrations introduced
* `c3e8a1b95d27` stock reconciliation ledger (previous update).
* `d5a9b7c2e418` WhatsApp order dispatch: `whatsapp_messages` gains `kind`, `order_id`, `vendor_id`,
  `allocation_ids`, `provider_status`; `sourcing_request_id` becomes nullable; check constraint and a unique index
  against duplicate dispatches. Tested: upgrade, downgrade, upgrade, drift check, upgrade on a database that
  already contained a message (backfilled as `sourcing`), and the downgrade **refuses** if dispatch messages exist.

## Executed in this build (all against disposable local resources)
| Check | Result |
|---|---|
| Backend pytest (isolated Postgres 16) | 154 passed, 1 skipped (no non-admin role exists) |
| `ruff check`, `ruff format --check`, `mypy app` | clean (115 source files) |
| WhatsApp service typecheck + tests | clean, 9 passed |
| Frontend unit tests / lint / typecheck / production build | 19 passed / clean / clean / 20 routes built |
| Alembic head, drift check | `d5a9b7c2e418`, no drift |
| Live end-to-end on a migration-built DB with the real, unpaired WhatsApp service | order -> allocate -> preview -> send refused by service -> shown as failed, order "Needs attention", dashboard alert |
| Docker networking: compose wiring (static) and real service over a non-loopback address | passed |
| Mutation checks (explicit-approval, duplicate-send, failed-as-sent guards deliberately broken) | each caught by a test |

## Not verified
* **No real WhatsApp pairing or message was sent.** Delivery, acknowledgements and the uncertain-result paths with a
  real phone are untested.
* **`docker compose up` was never run** (no Docker here).
* No real Daraz sync/reconciliation and no real Google Sheets sync.
* No browser-level UI tests; screens were verified by type/lint/build and API-level flows.
* Migrations were never run against your Supabase database.

## Remaining blockers before live use
1. Run `MANUAL_INTEGRATION_CHECKLIST.md` (Sheets, Daraz, WhatsApp with a test group, Docker).
2. Decide how you will protect the WhatsApp session folder (unencrypted) and accept the unofficial-client risk.
3. Review each screen in a browser; expect small visual and wording fixes.
