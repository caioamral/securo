# 0216. The month's result compares this month so far with the previous month up to the same day

- Status: Accepted
- Date: 2026-12-22

## Context

The dashboard's "Resultado do mês" card (`MonthResultWidget`) set the month in progress against the previous month **whole**: on the 22nd, a month that was three quarters over looked worse than it was. To get two numbers it also read two full `GET /api/dashboard/summary` responses, which build balances, projections and splits that the card never shows.

## Decision

- `GET /api/dashboard/month-compare` (`dashboard_service.get_month_compare`) returns income, expenses and the result of the month up to **today's day**, and of the previous month up to **the same day**. The previous month is read whole when it is shorter (on 30 March, all of February), and a month that is already over is compared whole with the whole one before it.
- The income/expense block of `get_summary` is now `_period_pnl`, called by both, so the month's number is defined once (ADR 0131): the card's current figure is the summary's own `monthly_income_primary` and `monthly_expenses_primary` (pinned in `tests/test_dashboard_month_compare.py`). The refactor moves no number: `qa_snapshot` on `main` and on the branch shows no difference in either world.
- The route takes the same collection filter as the summary (`account_ids`, `asset_group_ids`) and is a `@cached_view`; the card asks after the main numbers.
- The card shows the result large and neutral (no alert colours), the previous month's result under it, and income and spending as paired bars on one scale.
- The "Resumo do mês" sentences are not touched: they still compare with the whole previous month.

## Consequences

- The card runs two income/expense sums per period instead of two whole summaries: 33 statements against 61, flat as the rows grow (`tests/test_view_performance.py`).
- It is a request of its own, where the old card reused the summaries other cards had already loaded; as the card is optional and off by default, the default dashboard is unchanged.
- The "Resumo do mês" sentences keep the same bias until they read this route too.
