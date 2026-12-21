# WhatsApp integration

## Decision: Baileys (retained), not OpenWA
Baileys was already the implementation in `whatsapp-service/`, so there was nothing to replace. For this job
(text messages to **one** group from a dedicated number) it is also the better fit:

| | Baileys | OpenWA |
|---|---|---|
| Runtime | Pure Node, talks the WhatsApp Web protocol directly | Browser automation (Chromium via puppeteer / whatsapp-web.js) |
| Footprint | Small container, low memory | Heavy; a browser must stay alive |
| Session | Credentials in a folder, resumes after restart without a QR | Browser profile; more moving parts to keep healthy |
| Fit here | Send text, list groups, QR pairing, delivery acks | More features than needed (media, bulk tools) that we deliberately do not want |

Switching would add weight and risk for no benefit. The same unofficial-client risks apply to both.

## Risks you must accept (unofficial integration)
* WhatsApp does not endorse Baileys/OpenWA. **Accounts using unofficial clients can be restricted or banned.**
  Use a dedicated number that is not your personal or main business number.
* **Delivery is not guaranteed.** "Sent" means the WhatsApp service reported success; a timeout produces an
  *uncertain* result that you must check in WhatsApp.
* WhatsApp can change its protocol; Baileys may need updating (pinned at 6.7.18).
* Keep volume low and human-like. The service allows at most `WHATSAPP_MAX_SENDS_PER_HOUR` (default 30) and waits
  5 seconds between messages.

## How an order is sent
1. Allocate the order's items (Orders page).
2. The **Send to vendor** card shows one message per external vendor (EVO, SARLZ, ...): product, exact variation,
   SKU, quantity, order number. No customer name/phone/address and no prices. MTF (own stock) needs no message.
3. You press **Send**. The click approves exactly the text shown (bound to its SHA-256 hash). If the order changed
   in the meantime the send is refused and you review again.
4. The API records the attempt, claims it in the database, then calls the WhatsApp service. The result is stored
   and linked to the order: **Sent**, **Failed: not delivered**, or **Uncertain**.

| State | Meaning | What you can do |
|---|---|---|
| Sent | Service confirmed it sent the message | nothing |
| Dry run | Dry-run mode: logged only, **nothing was sent** | switch dry-run off when ready |
| Failed | Definitely not delivered (e.g. not connected, rate limit) | Send again |
| Uncertain | Timeout/crash: may or may not have arrived | **Check delivery** (asks the service what it recorded), or look in the group and press *I saw it* / *Not in group*. No new draft is allowed until resolved |

Duplicate protection: items are tracked per allocation, so an item that was already sent is never included again;
a database unique index blocks the same text for the same order and vendor; the service refuses to send the same
`clientMessageId` twice; two simultaneous clicks produce exactly one message (tested).

## Connection and session

Run one WhatsApp service process per linked session. PostgreSQL records the approved message and commits the sending claim before contacting the service. The service writes a pending receipt to the persistent session directory before handing text to Baileys. If it restarts during that handoff, the receipt stays uncertain. Keep this directory on the same persistent volume across restarts.

Use **Refresh receipt** in message history to check a sent message. Submission, server acknowledgement, delivery and read receipts are distinct. For an uncertain attempt, check delivery or inspect the selected group. After verifying non-delivery, prepare a fresh draft and approve its text again. A dry-run draft keeps its dry-run setting if the server later enables sending.
* QR pairing from **WhatsApp > Start pairing**. The linked session is stored in `WHATSAPP_SESSION_DIR`
  (Docker: the `whatsapp_session` volume) and **resumes automatically after a restart** (no new QR).
* Temporary disconnects reconnect with capped exponential backoff (max 8 attempts), then wait for you.
  If the phone unlinks the device the state becomes *closed* and you must pair again.
* Session files are **not encrypted**. Keep the folder private; it is git- and docker-ignored.

## Group
Choose the group on the WhatsApp page (listed from the paired account). The service only ever sends to a group
(`@g.us`) the account belongs to (or the optional `WHATSAPP_GROUP_JID`), never to individuals.

## Security
* API to service calls are HMAC-signed over the real request body with a 5-minute replay window.
* Secrets and session data are never returned by the API or written to logs; errors shown to you are fixed,
  plain-language messages.
* Sending needs **both** `WHATSAPP_DRY_RUN=false` (API) and `WHATSAPP_ALLOW_SEND=true` (service).
* Docker: the service binds `0.0.0.0` inside its container, the API reaches it at `http://whatsapp:3001`, and the
  host port is published on `127.0.0.1` only.

## Not verified
Pairing, real delivery and acknowledgement tracking require a real phone and were **not** tested. Use the manual
checklist (test group containing only you first).
