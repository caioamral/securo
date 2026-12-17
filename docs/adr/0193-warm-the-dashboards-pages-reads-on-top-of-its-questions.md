# 0193. Warm the dashboard page's reads on top of the dashboard's questions

- Status: Accepted
- Date: 2026-12-17
- Builds on: [0190](0190-warm-what-the-dashboard-page-asks-for.md)

## Context

ADR 0190 made the passes after a start work out the reads the dashboard page also asks for, but counted them together with the dashboard's own questions under one cap (`DASHBOARD_WARM_AT_MOST`, 30). In production the dashboard alone asks about 25 questions (this month and the last, one per account), so the cap was spent on them and the cash plan, free to spend and the budget comparison were never warmed: the log of the first pass listed only `dashboard.*` views, and a first visit found them cold (14.7 s with 144 statements, 14.3 s with 137, 9 s). The test of ADR 0190 passed because its world has few dashboard questions.

## Decision

- In a pass with the page's views, the dashboard's own questions go first, up to `DASHBOARD_WARM_AT_MOST`, and the page's reads get their places on top of those, not out of them. Any room left under the usual cap is filled by the other recent views.
- A pass after a change to the data is unchanged: no page reads.

## Consequences

- A first visit after a deploy finds the page's heavy reads kept, as ADR 0190 meant. A pass after the start works out a few more views (seven at most), before the worker's window opens, when memory has room.

## Enforced by

`backend/tests/test_view_cache.py` (`test_the_dashboards_many_questions_do_not_take_the_places_of_its_pages_reads`).
