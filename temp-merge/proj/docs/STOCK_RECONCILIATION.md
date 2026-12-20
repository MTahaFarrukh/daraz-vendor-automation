# Stock reservation & reconciliation architecture

**Status:** replaces the earlier rule "subtract only allocations made after the latest successful sync".
That rule assumed a sync means the sheet already reflects earlier allocations. Your sheets are edited by hand at
irregular times, so that assumption is false, and the system no longer makes it.

## Principles
1. The Google Sheet is **input**, never authority about our reservations. Sync only updates the *imported* quantity.
2. This system keeps its **own, independent reservation ledger** (allocations).
3. A sync **never** resets, duplicates, releases or "assumes" anything about reservations.
4. A spreadsheet change **never silently raises** available stock. Only a recorded admin decision can.
5. Every decision is **append-only history** (who, when, which sheet read, which quantities).
6. **EVO, SARLZ and MTF pools are never combined.** MTF never creates an external payable.

## The five numbers per stock pool
A pool = one inventory row x one owner (EVO, SARLZ, MTF, ...). Tracked separately:

| Number | Meaning | Changed by |
|---|---|---|
| **Imported** | What the sheet says now (sum of that owner's columns) | Sheet sync only |
| **Confirmed (accepted baseline)** | The sheet quantity you last confirmed | Your decision only (first import sets the starting baseline) |
| **Allocated** | Confirmed allocations in our ledger | Allocate / reverse |
| **Reflected** | Allocations you explicitly said the sheet already deducted | Your decision only |
| **Adjustments** | Manual signed corrections (stocktake, damage...) | Your adjustment only |

```
reserved  = allocated - reflected
available = max( min(imported, confirmed) + adjustments - reserved , 0 )
```
* Sheet **lowered** -> applied immediately (`min`). Conservative: it can never cause overselling.
* Sheet **raised** -> held back (`min`) until you confirm it.
* Reservations stay until you say the sheet already includes them (or you reverse the allocation).

## Worked examples (pool of 10 unless stated)
| Situation | Result |
|---|---|
| Allocate 3, sheet never updated | available = 10 - 3 = **7** (sheet does not know about the 3) |
| Allocate 3, later sheet lowered to 7 | until you decide: 7 - 3 = **4** (possible double count, safe). After you confirm "sheet includes my 3": **7** |
| Sheet lowered to 7 first, then allocate 2 | 7 - 2 = **5** (sheet cannot include a later allocation). Confirm the drop as a real change (acknowledge) |
| Sheet raised 10 -> 14 | stays **10** until you confirm the +4 |
| Sync run again, nothing changed | **no change at all** (no events, no state changes) |

## Reconciliation decision (UI: Stock > Stock reconciliation)
You see, per pool: sheet now, last confirmed, reserved, adjustments, available, and plain-language reasons.
In the decision dialog you:
1. Tick which allocations the sheet **already deducted** (unticked stay reserved).
2. If the sheet differs from what your ticks explain, you must **acknowledge** the difference
   (restock, damage, correction, sold elsewhere) - otherwise it is refused.
3. Press the button: the sheet quantity becomes the new confirmed baseline.

Safety checks: the sheet quantity you looked at must still be current (a newer sync -> asked to reload);
an allocation can be confirmed only once; reversed or foreign allocations are rejected; double-clicks are idempotent.

Decision record (`stock_reconciliation_events`, append-only, DB-enforced): timestamp, actor, source,
sheet source + time of the sheet read, imported / previous / new confirmed quantity, reflected qty, adjustment qty,
unexplained difference (+ acknowledged?), available before / after, note.

## Concurrency / overselling
Allocation locks the order item then the inventory row (`SELECT ... FOR UPDATE`), reads the live numbers, and
checks availability in the same transaction. Reconciliation and adjustments take the same inventory-row lock.
Tests run competing allocations and a concurrent reconciliation and assert exactly the available units are sold.

## What a sync does
After upserting items and imported quantities it creates a **starting baseline only for pools that have none**
(one `initial_baseline` event each). It never reads or changes allocations, reflections, adjustments or an
existing confirmed quantity. Upgrading an existing database: existing pools get their baseline on the next sheet sync
(or at their first allocation); existing allocations simply remain reserved until you confirm them.

## Data model (migration `c3e8a1b95d27`)
* `stock_pool_states` - confirmed quantity per pool (the only mutable table; changes only with an event).
* `stock_reconciliation_events` - append-only decisions / adjustments / baselines.
* `stock_reflected_allocations` - append-only "sheet already includes this allocation" decisions (unique per allocation).
Existing allocation and ledger tables are unchanged: **historical price snapshots stay immutable**; each new
allocation additionally snapshots the pool breakdown at the moment of allocation.

## API (all admin-only)
`GET /stock/pools?view=attention|reserved|all` - `GET /stock/pools/{item}/{vendor}` (detail + history) -
`POST /stock/reconcile` - `POST /stock/adjustments` - `GET /stock/events`.

## Known behaviours to be aware of
* A reversed allocation that was already marked "reflected" does **not** return stock automatically (the sheet
  deducted it). Add a manual adjustment (+) if the goods are back, or update the sheet and confirm.
* A sheet decrease that actually already includes your allocations counts them twice **until you confirm** -
  deliberately the safe direction (under-sell, never oversell).
* Quantities are per pool, summed across that owner's columns (e.g. all ten SARLZ columns incl. Taha Qty).
