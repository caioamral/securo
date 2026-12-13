# 0133. The portfolio read as a whole: allocation and the return month by month

- Status: Accepted
- Date: 2026-12-13

## Context

The Assets page lists holdings one by one and the performance chart draws one cumulative line. Neither says what the portfolio is made of (how much is fixed income on the CDI, on inflation, stocks, abroad), how much of it can be turned into money soon, or how each month went against the CDI, which is how a Brazilian investor reads a return ("110% do CDI"). Those questions need every holding to say what it is, which ADR 0132 settled.

A home, a car or a property still being paid off are part of what a person owns, but not money one can reallocate. Mixing them into the portfolio would make a house worth ten times the investments read as "90% real estate" and hide the allocation that matters.

## Decision

- **A third tab on the Assets page, Analysis** (`?view=analysis`, `frontend/src/components/portfolio-analysis.tsx`), with two reads in `backend/app/services/portfolio_analysis_service.py`.
- **Allocation** (`build_allocation`, `GET /api/assets/analysis/allocation`): today's value of each held holding in the person's primary currency, summed by class and by liquidity as `classify` resolves them, in two views:
  - `portfolio`: the financial holdings, every class but `real_estate`, `vehicle` and `in_payment`. `other` stays in, since a holding the bank did not describe is usually an investment, and its count is shown so the person can classify it.
  - `wealth`: every holding, plus the money in the accounts as the cash plan counts it (`liquid_and_card_balances`, card debt left out) as `cash`, liquid.
  Sold holdings are out. A holding whose currency has no rate is listed apart, never counted 1:1 (#574).
- **Return month by month** (`build_monthly_returns`, `GET /api/assets/analysis/monthly-returns?months=12|24`): the last 12 or 24 calendar months, the current one up to today, each with the portfolio's return, the CDI's and the difference in percentage points. The return is the performance screen's time-weighted one (`get_portfolio_performance_multi`, now also over `2y`), over the `portfolio` holdings only, so money put in or taken out is not gain, and a house's revaluation does not move it. A month's return is the cumulative series at its last day over the one before it began. The totals compound the months; `pct_of_cdi` compares the portfolio with the CDI over the months both were measured.
- **CDI only.** The CDI comes from the source the performance screen already uses (B3 DI, under `PERFORMANCE_BENCHMARKS_ENABLED`); with the switch off the months have no comparison and say so. IPCA has no source in the app yet: adding one is a new outbound call and needs its own decision (ADR 0016).
- **Not kept in the view cache**: like the performance route, the month-by-month read depends on an index that changes without a row changing, and the allocation is a handful of rows.
- **The assistant reads the same**: `get_portfolio_allocation` and `get_portfolio_monthly_returns` in `backend/mcp_server/tools/portfolio.py`. The screen shows facts about the person's own holdings; it does not recommend products.

## Consequences

- Nothing already shown changes. The allocation's numbers are the holdings' own values and the cash plan's money in the accounts; the monthly returns are the performance chart's line, cut by month.
- A target allocation and the distance from it, and what the holdings still ask to be paid against the liquid reserve, read `build_allocation` rather than summing holdings again.
- A holding read as `other` weighs in the portfolio until classified; the screen counts them.

## Enforced by

`backend/tests/test_portfolio_analysis.py` (both views, liquidity, money in the accounts, an unpriced currency, the months against a fake CDI, a property's revaluation kept out, no benchmarks), `backend/tests/test_mcp_portfolio_tools.py`, `frontend/src/components/portfolio-analysis.test.tsx`, and the `assets.allocation` read of `backend/tests/qa_support/runner.py`.
