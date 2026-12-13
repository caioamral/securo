# 0142. The monthly return against the IPCA, and only what has a price

- Status: Accepted
- Date: 2026-12-13
- Builds on: [0133](0133-the-portfolio-read-as-a-whole.md), [0025](0025-performance-benchmark-sources.md), [0016](0016-outbound-calls-and-no-telemetry.md)

## Context

The Analysis tab's return month by month (ADR 0133) compared the portfolio with the CDI only. A portfolio of fixed income tied to inflation and of stocks is read against the IPCA as often: what was earned above inflation.

The comparison also counted every holding of the portfolio's classes, a fund paid in by capital calls included. Such a fund is valued at what was paid into it (the `contributions` valuation, ADR 0090): it has no market price, so it reads as 0% every month until it pays something back. On real data it was half of the portfolio, and the comparison with any index said more about that than about the holdings that have a price. Property, vehicles and things being paid off were already out.

## Decision

- **The IPCA, month by month.** `build_monthly_returns` returns each month's IPCA change (`ipca`) and the difference (`ipca_excess`), and over the range `ipca_return`, `real_return` ((1 + portfolio) / (1 + IPCA) − 1, over the months both were measured), `months_above_ipca` and `months_compared_ipca`. The running month has no IPCA: the IBGE publishes it the month after, and the screen says so.
- **Where it comes from.** The Central Bank's SGS series 433, the IPCA's monthly change, through the same host and transports as the Índice DI (`ipca_monthly` in `backend/app/providers/benchmark.py`: SOAP first, the JSON API as a fallback, kept six hours), and behind the same switch, `PERFORMANCE_BENCHMARKS_ENABLED` (ADR 0025). No new host is contacted.
- **Only what has a price is compared.** A holding valued at what was paid into it leaves the monthly return; `excluded_count` says how many, and the screen too. It stays in the allocation, the targets and the payouts.
- **The screen** chooses CDI or IPCA; the portfolio's numbers are the same, the index, its column and the summary change (`% do CDI` for the CDI, the return above inflation for the IPCA).
- **The illiquid holdings' own return** (a property sold, a consortium drawn, a fund that distributes) is not in this comparison. When one is realized, its return over the years it was held is a read of its own, apart from the month by month of what has a price.

## Consequences

- MCP `get_portfolio_monthly_returns` returns the IPCA fields and `excluded_count`.
- The monthly return can change for a workspace with a contributions-valued fund among its financial holdings: that fund no longer weighs on it.
- Tests never reach the Central Bank: `tests/conftest.py` stubs `ipca_monthly`.
