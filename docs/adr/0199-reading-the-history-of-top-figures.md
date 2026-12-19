# 0199. Reading the history of top figures

- Status: Accepted
- Date: 2026-12-19
- Builds on: [0198](0198-history-of-each-screens-top-figures.md), [0012](0012-authentication.md), [0101](0101-public-demo.md)

## Context

ADR 0198 keeps the top figures of a screen when they change, and left the reading for later. The reading has to stay as cheap as the writing: opening a history must not work a screen out again nor read transactions, and a token or the public demo must not reach more than they already do.

## Decision

- `GET /api/number-history?view=<screen read>` (`app/api/number_history.py`) returns the kept records of one screen, newest first, from `number_history` alone: one query on the index of workspace, view, question and time, `limit + 1` rows (default 50, at most 200), paged by `before` (the previous answer's `next_before`). `view` is the short name of the screen's read (`get_card_recurring`, `get_installments`); an unknown one is a 422 that lists the known names. The workspace is always the caller's (`current_workspace`), never a parameter.
- Each record carries its figures as exact text, and is compared with the record before it **in the same series** (same screen and question) **inside the same answer**: `changes` (name, before, after) and `code_changed`. A deploy between the two records leaves the cause open (`code_changed: true`); the same code means the data moved it. The oldest record of each series in an answer has nothing to compare with (`null`), and the figures of other series never mix.
- Access: a token reads it with `reports:read` (the resource is read-only, so no write scope opens it); a viewer may read it; the public demo may reach it (it has no history kept, so it is empty). The route has no write.
- `get_number_history` (`mcp_server/tools/planning.py`) calls the same service, so the assistant reads what a screen would.

## Consequences

- Reading is one indexed query of at most 201 small rows; it adds nothing to a screen's own requests.
- Comparing only inside an answer keeps the read to that one query, at the price of no comparison for the oldest record of a page; the next page's first record still shows its own `changes`.
- A screen joins the read the day it registers an extractor (ADR 0198): `screen_names()` reads the registry, so the route, the tool and the error text need no change for a new screen.

## Enforced by

`tests/test_number_history_read.py`: order, comparison inside a series, paging, another workspace never read, one `number_history` query and no `transactions` read, the token scope, the demo and the viewer, and the MCP tool. The contract baseline (`tests/api_contract/baseline.json`) pins the route's statuses.
