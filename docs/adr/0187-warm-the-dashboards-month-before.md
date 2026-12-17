# 0187. Warm the dashboard's month before

- Status: Accepted
- Date: 2026-12-17
- Builds on: [0186](0186-warm-only-the-current-month-dashboard-first.md)

## Context

The dashboard compares the current month with the one before: its summary and its spending by category are asked for both months on every open. ADR 0186 warmed only the current month, so after a deploy the two questions about the previous month were the only ones worked out on the person's request (47 and 17 queries, 8.8 s and 3.5 s in production), and they held the single small CPU while the cached answers waited behind them.

## Decision

- For the dashboard's views (`app.api.dashboard.*`) a question about the month before the current one is also worked out ahead of time (`_worth_warming`). Other views keep the rule of 0186.
- The dashboard asks about a dozen questions on one open, more than the 8 of the pass after a change: its questions are all worked out, up to `DASHBOARD_WARM_AT_MOST` (12), even past the limit; the rest fill what is left up to 8 (or 24 after a start).

## Consequences

- The dashboard opens from what was kept after a deploy, with no question worked out on the request.
- Every pass after a change to the data works out two more dashboard questions, the heavier ones; they wait for a person's request as the rest do.

## Enforced by

`backend/tests/test_view_cache.py`.
