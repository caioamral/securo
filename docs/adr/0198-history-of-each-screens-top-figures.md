# 0198. History of each screen's top figures

- Status: Accepted
- Date: 2026-12-19
- Builds on: [0098](0098-heavy-view-cache.md), [0169](0169-heavy-steps-shared-between-views.md), [0197](0197-measure-the-rows-each-origin-reads.md)

## Context

The before/after number check (ADR 0116) shows what a change to the code moved. It cannot show what a change to the data moved: when the total of the Habits screen changed, nothing says when, nor whether a deploy or a new transaction did it. Keeping every item of every screen would answer more, and cost a table the size of the transactions, written on every recalculation, on a host whose database egress and pool are already the limit (ADR 0197, 0189).

## Decision

Keep only each screen's **top figures** (the numbers at the head of the screen), and only when they differ from the last ones kept.

- A screen opts in with `cached_view(toplines=...)`: a function that reads the figures off the answer already in memory, with no query (`app/services/number_history_service.py`; first screens: Habits and Subscriptions on `/api/forecast/card-recurring`, Installments on `/api/forecast/installments`).
- The hook sits in `view_cache._answer`, after the answer is worked out and kept, so it runs for a request and for the warm-up alike, and a kept answer never reaches it. It skips a shared workspace's reads, a demo visitor's workspace, and any failure of the extractor (logged, never raised).
- Records go to a bounded queue (200; a full queue drops the new record and logs it, never waits). One consumer per process pauses a moment (the response is leaving and the request still holds its connection), waits while a person is waiting on a screen, then writes a batch in one transaction on its own session. It compares each record with the last figures kept (a digest in Redis; after a restart, one indexed row) and writes only a different one.
- Table `number_history` (`workspace_id`, `view`, `question`, `question_key`, `values`, `code_version`, `data_version`, `recorded_at`), indexed by workspace, view, question and time. `values` are exact strings (amounts as decimals, counts as integers; ADR 0008). `code_version` and `data_version` tell a deploy from a change of data. The table is in `IGNORED_TABLES`, so writing it does not replace the data version, and it is left out of backups (a log of what was computed, not data). Rows older than a year are dropped, at most once a day per process.
- `NUMBER_HISTORY_ENABLED` turns it on (off by default, free when off: no queue, no consumer, no table writes; ADR 0004). It needs `VIEW_CACHE_ENABLED`. A visitor's throwaway workspace of the public demo keeps nothing (`Workspace.is_demo`), but an instance that runs the demo still keeps the history of its own workspaces: the first version tied it to `DEMO_ENABLED`, which turned it off for everyone on an instance with the demo on.

Not decided here, left to the next pull requests: the figures of the other screens, the read route and MCP tool, the screen's history button and the warning when a figure moves more than usual.

## Consequences

- A request that hits the cache does exactly what it did. One that works the screen out adds a read of figures it already holds (about 0.15 ms for 300 items) and a queue put; the database statements of the request do not change.
- The consumer adds, per changed set of figures, one Redis read and one insert, and one indexed read after a restart.
- Without the items, the history says when and by how much a total moved, not which item moved. If that is not enough, keep the largest few items as well.

## Enforced by

`tests/test_number_history.py`: a miss writes one row, a kept answer queues nothing, an unchanged recalculation writes nothing, a restart does not duplicate, the switch and the demo keep nothing, a failing extractor leaves the answer alone, a full queue drops without waiting, the request's own statements are the same with the history on or off, and writing it does not replace the data version. `tests/test_workspace_boundary_schema.py` and the backup coverage check keep the table honest.
