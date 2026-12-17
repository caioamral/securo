# 0190. Warm what the dashboard page asks for

- Status: Accepted
- Date: 2026-12-17
- Builds on: [0186](0186-warm-only-the-current-month-dashboard-first.md), [0188](0188-warm-the-dashboards-month-before.md)

## Context

The dashboard page asks for more than its own `app.api.dashboard.*` views: the cash plan and free to spend cards, installments and card subscriptions, the budget comparison and net worth. They were worked out only in the pass 10 minutes after a start, so a first visit a few minutes after a deploy found them cold: the cash plan took 19 s (144 statements) and free to spend 19.6 s (137), each holding a database connection while the pool of 5 had others waiting (ADR 0189 measured waits of 4 to 8.7 s for a connection with 0.1 s of statements).

## Decision

- `DASHBOARD_PAGE_VIEWS` in `app/core/view_cache.py` names those reads, and the accounts and transactions lists the page also asks for.
- In the passes after a start (the first and the one after the worker window) they are worked out after the dashboard's own views, and, with them, all go through up to `DASHBOARD_WARM_AT_MOST` (30), past the usual 8.
- In the pass after a change to the data nothing changes: only the dashboard's own views, as before. A pass that repeated the page's heavy reads after every edit would compete with the person who is editing.

## Consequences

- A first visit after a deploy finds the page's heavy reads kept, with fewer statements holding connections.
- After a change to the data these reads are worked out when someone asks, as before.

## Enforced by

`backend/tests/test_view_cache.py`.
