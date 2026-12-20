# Manual integration checklist

These steps need your real accounts/devices and could **not** be executed during development.
Tick each one yourself. Stop and investigate if any result differs from "Expected".

## A. Google Sheets (read-only)
- [ ] Service account has **Viewer** access to both spreadsheets only; env IDs/tabs set.
- [ ] `SHEETS_DATA_MODE=google`, Integrations > Google Sheets > Sync both sources.
  Expected: success, row counts plausible, nothing in the sheets changed.
- [ ] Spot-check 5 SARLZ rows: all ten owner columns **and Taha Qty** are listed under SARLZ.
- [ ] Spot-check 5 EVO&MTF rows: EvoStore under EVO, MTF under MTF (personal badge).
- [ ] A row with empty/0 Vendor Price shows "Vendor Price missing" and cannot be allocated to EVO/SARLZ.
- [ ] Duplicate rows stay separate and are flagged (not merged).
- [ ] Change a Vendor Price in the sheet, re-sync: **old allocations keep their old price**.
- [ ] Re-sync twice without editing: Stock reconciliation shows no new decisions and numbers do not move.
- [ ] Allocate 1 unit, lower that row's sheet quantity by 1, re-sync: row appears under "Needs your decision";
  available is NOT raised. Confirm "the sheet already deducted it": available returns to the sheet figure.
- [ ] Raise a sheet quantity and re-sync: available does **not** increase until you confirm.
- [ ] MTF and EVO of the same row are separate pools; MTF decisions never create ledger entries.

## B. Daraz
- [ ] OAuth: Integrations > Daraz > connect; state check works; token shows healthy (no token text on screen).
- [ ] Sync only returns **Ready to Ship**. No cancelled/delivered/etc. appear.
- [ ] `topack` stays disabled unless Daraz confirms your account is whitelisted.
- [ ] Re-run sync: no duplicate orders (idempotent).
- [ ] A Daraz order you know was cancelled **after** it was synced: it keeps its last status here. Reverse its
  allocation with type "Order cancelled" and confirm a linked credit appears in the vendor ledger.

## C. WhatsApp (do last; uses a real phone)
- [ ] Backend `WHATSAPP_DRY_RUN=true`. Create a sourcing request, prepare + approve a message.
  Expected: status "Dry run", **nothing in WhatsApp**.
- [ ] Set service/backend tokens identical, `WHATSAPP_ENABLE_CONNECTION=true`; WhatsApp page > Start pairing,
  scan the QR (use a spare/test number first). Expected: "Connected".
- [ ] Create a **test group** containing only you; copy its JID into `WHATSAPP_GROUP_JID`.
- [ ] Set backend `WHATSAPP_DRY_RUN=false` and service `WHATSAPP_ALLOW_SEND=true`; send one request.
  Expected: exactly one message arrives; status Sent; request becomes "Awaiting response".
- [ ] Click approve again / prepare the same text again: **refused** (no second send).
- [ ] Stop the service and try to send: clear error, status Failed, nothing sent.
- [ ] Only after all of the above, point `WHATSAPP_GROUP_JID` at the real vendor group.
- [ ] Keep `whatsapp-service/.whatsapp-session` private; it is NOT encrypted (see limitations).

## D. Accounting sanity check (10 minutes)
- [ ] Allocate 1 unit from EVO: EVO balance rises by exactly qty x Vendor Price.
- [ ] Allocate from MTF: no ledger entry, no balance change.
- [ ] Record a payment; balance falls; reverse it; balance restored; both lines visible.
- [ ] Vendor statement running balance matches the Balance card.
