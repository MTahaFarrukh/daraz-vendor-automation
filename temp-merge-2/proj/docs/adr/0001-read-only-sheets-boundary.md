# ADR 0001: Read-only Google Sheets boundary

- Status: Accepted
- Date: 2026-12-12
- Scope: Phase 0 and Phase 1

## Context

Inventory and purchase rates come from two Google Sheets that are maintained
outside this application. The approved project plan requires that the
application never writes to those sheets and never grants the integration a
mutable OAuth scope.

## Decision

1. The Google adapter requests only
   `https://www.googleapis.com/auth/spreadsheets.readonly`.
2. The adapter exposes a single public read operation. There is no update,
   append, clear, batch-update, or spreadsheet-creation method.
3. A regression test enumerates the adapter's public methods and fails if a
   write-shaped method is added without an explicit design review.
4. Inventory sources are persisted with `read_only` enforced by a database
   check constraint.
5. The sync service only reads remote values and writes to PostgreSQL. It never
   sends a mutating request to Google.
6. Missing credentials or spreadsheet configuration fail closed: the adapter
   reports not-ready or raises a configuration error. It never falls back to a
   write-capable path.
7. Real spreadsheet IDs and service-account keys are runtime configuration. They
   are gitignored and are not logged.

## Consequences

- The application cannot repair sheet data, add columns, or mark rows as
  synced. Any sheet correction remains a manual operator action.
- Real sync requires sharing each spreadsheet with the service account as
  Viewer, in addition to the read-only OAuth scope.
- Local development uses the fixture adapter, which implements the same read
  interface, so tests exercise parsing and sync without Google credentials.
- Adding any write capability later requires a new ADR, a new OAuth scope, and
  an explicit product decision. It is outside the approved v1 scope.
