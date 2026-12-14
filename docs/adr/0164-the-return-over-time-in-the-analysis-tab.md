# 0164. The return over time in the Analysis tab

- Status: Accepted
- Date: 2026-12-14
- Builds on: [0133](0133-the-portfolio-read-as-a-whole.md), [0163](0163-the-analysis-return-by-period-holdings-and-method.md)

## Context

ADR 0163 gave the Analysis tab the period, the holdings and the method of the Performance tab, but only for the month-by-month table. The Performance tab's daily line and its risk figures were still there only.

## Decision

The Analysis tab has one block of controls (method, period from 3 months to 5 years, holdings, and a switch each for the CDI and the IPCA) that drives every return below it: a daily chart of the cumulative return and the month-by-month table. The chart reads the same `GET /api/assets/performance` as the Performance tab, so its numbers are the same; the route now accepts `period=2y` too, which the service already computed, so that the 24-month choice has a daily line.

The IPCA is published once a month, so it has no daily value. Its line joins the end of each month's cumulative change, drawn dashed, and the screen says so. Before the first published month, and after the last, there is no line. The risk figures (annualised return, volatility, drawdown, Sharpe, Sortino, Calmar) of the same response sit in a closed box under the chart.

The month table reads one index at a time: the IPCA when it is the only one switched on, the CDI otherwise.

## Consequences

- No number that the app computed before changes; the new route value and the chart are reads of existing series.
- The Performance tab still exists. Other indices (a search, custom indices) and its removal are the next steps.
