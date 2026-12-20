# 0205. The return over time can read the illiquid holdings

- Status: Accepted
- Date: 2026-12-20
- Builds on: [0163](0163-the-analysis-return-by-period-holdings-and-method.md), [0142](0142-the-monthly-return-against-the-ipca-and-only-what-has-a-price.md), [0143](0143-the-return-of-each-illiquid-asset.md)

## Context

The return over time in Analysis reads the financial holdings only: stocks, Tesouro, CDB, reserves. A property, a contract being paid (a consortium quota, a property off-plan) and a fund paid in by capital calls are left out (ADR 0142), and their own return is read apart, asset by asset (ADR 0143). The person wants to put them on the same line, or look at them alone.

## Decision

- **A scope**, `liquid` (the default, today's read), `all` or `illiquid`, on `GET /api/assets/analysis/monthly-returns`, on `GET /api/assets/performance` (the daily line) and on the MCP read `get_portfolio_monthly_returns`. `illiquid` is what the illiquid card reads (`illiquid_return_service.in_scope`): a property and something being paid off. `all` is that and the liquid portfolio together. A vehicle and a pension plan stay in whatever they were in before.
- **What has no return stays out of the line**, in every scope: a holding valued at what was paid into it reads 0% until money comes back, so it would only pull the line down (ADR 0142). It is counted in `excluded_count` and read in its own card (ADR 0143).
- A property and a contract being paid move on their appraisals and what was paid into them, as the performance series already reads them. With no appraisal the line is flat, and the screen says so.
- The scope joins the cache key through the query. With `liquid` no number changes.

## Consequences

- The picker of holdings follows the scope. The monthly cards and the daily line always read the same scope, so they do not disagree on one screen.
- A person who wants the return of the money put into one illiquid asset, against an index, still reads the card of ADR 0143.
