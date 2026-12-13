# 0136. Importing a statement through the assistant

- Status: Accepted
- Date: 2026-12-13

## Context

A bank connection can miss a stretch (a sync outage leaves a month of a card empty), and the fix is the statement file from the bank. The Import screen does that, but the assistant could only read the data and propose single edits: a person who found the hole with the assistant had to leave it, upload the file by hand and come back.

## Decision

- **One proposal tool, `propose_import_transactions`** (`backend/mcp_server/tools/import_proposals.py`, module `import`): takes the account, the file name and the file as text (`content`) or base64, plus the Import screen's CSV options (`date_format`, `flip_amount`, `inflow_column`, `outflow_column`, `column_mapping`, `detect_duplicates`). It reads OFX/QFX, QIF, CAMT and CSV; PDFs and images are refused here (document reading stays on its own screen).
- **Same code as the screen.** The format dispatch moved out of the preview route into `import_service.parse_statement`, used by both; the write is `import_service.import_transactions`, so duplicate detection, rules, installments, card statement handling, FX stamps and the import log (undo from the import history) behave as on the screen.
- **The preview is a real dry run.** It runs the import up to its last hook, reads how many rows landed and rolls back, so `would_import` and `would_skip_duplicates` are what `apply=true` will write, not an estimate. It also returns the period, totals and a sample. A CSV whose columns are not recognized answers `needs_column_mapping` with its headers.
- **Written only on `apply=true`**, by an external client, with a role that can write (ADR 0003); the in-app assistant never applies. The account must belong to the workspace. A file is capped at 1.5 MB.

## Consequences

- No calculation changes; the route's behavior is the same (its parsing moved into a function).
- A statement that overlaps what a sync already brought is safe to send: the overlap is skipped as duplicates.

## Enforced by

`backend/tests/test_mcp_import_proposals.py` (dry run writes nothing, apply only for external clients, a second run skips duplicates, OFX by base64, CSV mapping, a foreign account refused), `backend/tests/test_import_*.py` (the route still parses the same).
