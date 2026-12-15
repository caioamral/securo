# 0163. The Analysis return by period, by holdings and by method

- Status: Accepted
- Date: 2026-12-14
- Builds on: [0133](0133-the-portfolio-read-as-a-whole.md), [0142](0142-the-monthly-return-against-the-ipca-and-only-what-has-a-price.md), [0144](0144-the-monthly-return-starts-at-the-first-reported-value.md)

## Context

The Assets page had two tabs that answered close questions. Performance let the person pick a period from 3 months to 5 years, one or more holdings instead of the whole portfolio, and a time-weighted or money-weighted return. The Analysis tab read the portfolio month by month against the CDI and the IPCA, which Performance does not make easy, but only for 12 or 24 months, always the whole portfolio, always time-weighted. The plan is to move everything into Analysis and remove Performance, in steps.

## Decision

The month-by-month return in Analysis takes three controls, all optional and with today's values as defaults:

- **Period**: `months` is one of 3, 6, 12, 24, 36 or 60 (it was 12 or 24). The tables and cards keep reading calendar months, the current one up to today.
- **Holdings**: `asset_ids` limits the read to those holdings. Only what the return already reads can be picked: a property, a vehicle, something being paid off or a holding valued at what was paid into it is left out, as before (ADR 0142). An id outside the portfolio is ignored, not an error, so a stale pick shows an empty read.
- **Method**: `method` is `twr` (money put in or taken out is not gain, as before) or `mwr` (money-weighted), the same two methods the Performance screen already computes. The monthly figures are read from the cumulative series of the method chosen.

The CDI and the IPCA stay one tap each in the screen, over the same period and holdings. The same parameters are on the MCP read `get_portfolio_monthly_returns`.

## Consequences

- With no parameter beyond `months` the numbers are the ones of ADR 0133, 0142 and 0144: the QA snapshot of the `demo` and `edge` worlds shows no difference.
- The Performance tab is not removed yet. Its daily chart, its other indices and the risk figures move into Analysis in the next steps, and the tab goes last.
- The IPCA is published once a month, so a daily line against it can only join the monthly points; that is for the chart, not for this decision.
