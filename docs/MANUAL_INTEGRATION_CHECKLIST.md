# Manual integration checklist

These steps need your real accounts/devices and could **not** be executed during development.
Tick each one yourself. Stop and investigate if any result differs from "Expected".

## A. Google Sheets (read-only)

Use disposable copies for the price and quantity change scenarios below. Set `GOOGLE_SHEET_SARLZ_SPREADSHEET_ID` and `GOOGLE_SHEET_EVOMTF_SPREADSHEET_ID` to those copies. Set `GOOGLE_SHEET_SARLZ_TAB` and `GOOGLE_SHEET_EVOMTF_TAB` to their respective tab names. In an isolated staging database, confirm the names on Inventory / Stock before importing.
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
Use a dedicated number. Read `docs/WHATSAPP.md` first (unofficial-client risks).
- [ ] Backend `WHATSAPP_DRY_RUN=true`. Open an allocated order > Send to vendor > Send.
  Expected: status "Dry run", the notice says nothing was sent, **nothing in WhatsApp**.
- [ ] Same internal token in backend and service; `WHATSAPP_ENABLE_CONNECTION=true`. WhatsApp page > Start pairing,
  scan the QR. Expected: "Connected". Restart the service/container: it reconnects **without** a new QR.
- [ ] Create a **test group containing only you**. Pick it in "Group for vendor messages".
- [ ] Set backend `WHATSAPP_DRY_RUN=false` and service `WHATSAPP_ALLOW_SEND=true`. Send one order.
  Expected: exactly one message arrives; it contains product, variation, quantity, order number and **no customer
  details or prices**; the order becomes "Sent to vendor".
- [ ] Press Send again / prepare again: refused ("already sent"). Allocate a second item to the same vendor: only the
  new item appears in the next message.
- [ ] Stop the service and press Send: the page warns beforehand; if you send anyway it shows "Failed: not delivered"
  and the order moves to "Needs attention". Start the service and Send again: one message.
- [ ] Unplug the network right after pressing Send (or kill the service mid-send): result "Uncertain"; use
  "Check delivery" and compare with the group before choosing "I saw it" / "Not in group".
- [ ] Only after all of the above, choose the real vendor group.
- [ ] Docker only: `docker compose up --build`, then confirm the WhatsApp page shows "Service reachable" and that
  `http://127.0.0.1:3001/health` answers from the host but not from another computer.

## D. Accounting sanity check (10 minutes)
- [ ] Allocate 1 unit from EVO: EVO balance rises by exactly qty x Vendor Price.
- [ ] Allocate from MTF: no ledger entry, no balance change.
- [ ] Record a payment; balance falls; reverse it; balance restored; both lines visible.
- [ ] Vendor statement running balance matches the Balance card.
