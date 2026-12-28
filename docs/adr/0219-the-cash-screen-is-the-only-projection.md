# 0219. The Cash screen is the only screen of the money ahead, and shows each month's result

- Status: Accepted
- Date: 2026-12-22

## Context

Reports had two tabs for the same question. Cash (ADR 0079, 0080) and Cash Flow drew the same future, since the report reads the cash plan (ADR 0137), but not the same past. The report worked its past back from today's balance by the income and spending of every account, cards included, and no transfer, so a past month could end far from what the accounts had held. The Cash screen reads the past from the accounts' own movements (ADR 0138). The report also had an estimate toggle (the daily average of the past year in place of the plan) and a composition chart that summed only the recurring records.

What the report did better was its two charts: money in against money out, and the balance over time. The Cash screen showed only where each month ended, not what the month itself did.

## Decision

- **The Cash Flow tab is removed.** A saved arrangement keeps its place as Cash (`MERGED_ITEMS` in `frontend/src/lib/library.ts`), and a link to `?tab=cash_flow` opens Cash, from the address bar (`frontend/src/pages/reports.tsx`) and from the assistant (`app/agents/runtime/app_map.py`).
- **A month has a result**: what the money in the accounts changes in it. It is the month's end less its start, plus, in the month under way, what already moved before today. It is worked out from the balances, so it closes to the cent. `moved` says how much of it came from (or went to) investments and transfers, which are inside the result and are not income or spending. Both are on each month of `GET /api/forecast/cash-plan` and `/cash-plan/history`, and in the MCP's `get_cash_plan` and `get_cash_plan_history`.
- **The two charts move to Cash.** Month by month: money in against money out, each column ending at the month's result, and the balance day by day, solid up to today and dashed after it.
- **The daily balances travel in the answers the screen already asks for**, as one figure a day with the dates implied: `balances_ahead` (the days after this month) and `balances` (the history). No new query, request or cache entry. The MCP drops both, since `get_cash_plan_daily` is the tool for days.
- **The Cash plan keeps planning by budget and the 90-day average.** The estimate toggle, the collection filter, invoices to receive, the weekly interval and the composition chart do not come along.
- **The endpoint and the MCP tool stay** (`GET /api/reports/cash-flow`, `get_cash_flow`), for saved agents and routines, but the tool points to `get_cash_plan` and says its past is not what the accounts held. The route is no longer kept in the view cache, so the warm-up does not work out again a screen that no longer exists.
- **The history is kept but not warmed** (`@cached_view(remember=False)`): the charts read it only when the person picks months back.

This amends ADR 0137 (the report has no screen left) and ADR 0138 (the history is no longer warmed).

## Consequences

- One screen and one past: the accounts' own.
- A workspace that narrows Reports to a collection has no projection of those accounts any more; the report that did it was the one removed.
- The first opening of the past after a change is computed then, not ahead of time.

**Against the original project (2026-12-28).** Its comparison of the cash flow with a payment moved to another day belongs to the Cash Flow tab removed here, so it was not taken. Its detailed view of the dashboard's balance card was, closed until the person opens it: it estimates how the month ends from the month's own rows ([0239](0239-a-read-can-ask-for-the-other-card-accounting-mode.md)), not from the budget, so it can differ from Cash, which stays the projection to plan by.

## Enforced by

`backend/tests/test_cash_plan_result.py`, `backend/tests/test_view_cache.py`, `backend/tests/test_agent_navigation.py`, `frontend/src/lib/library.test.ts`, `frontend/src/lib/cash-plan-balance.test.ts`, `frontend/src/components/reports/cash-plan.test.tsx`, `frontend/src/components/reports/cash-plan-charts.test.tsx`.
