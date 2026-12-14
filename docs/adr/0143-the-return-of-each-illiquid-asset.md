# 0143. The return of each illiquid asset, against the same money in an index

- Status: Accepted
- Date: 2026-12-13
- Builds on: [0142](0142-the-monthly-return-against-the-ipca-and-only-what-has-a-price.md), [0090](0090-payments-linked-to-an-asset.md), [0139](0139-payouts-read-from-the-account-they-were-paid-into.md), [0025](0025-performance-benchmark-sources.md)

## Context

ADR 0142 took what has no market price out of the monthly return: a property, a property bought off-plan, a consortium quota, a fund paid in by capital calls. Month by month such an asset reads 0% and then jumps on the day it is sold, contemplated or distributes, so a monthly comparison says when money came back, not how it did. Left there, the person had no read of these assets' return at all, though they are most of the wealth and are paid for over years.

## Decision

- **One card per asset**, on the Analysis tab, for every asset of class `real_estate` or `in_payment` and every holding valued at what was paid into it (`contributions`), sold ones included. A vehicle is illiquid too but it is spent, not invested; a pension plan has a market quota and stays in the monthly return. A class set by hand moves an asset in or out.
- **The return of the money** (`backend/app/services/illiquid_return_service.py`, `build_illiquid_returns`). Money in: the purchase price on the purchase date (for an asset paid in parts, what was paid before any linked payment) and every payment linked to it (ADR 0090). Money back before the end: every credit linked to it and every payout recorded for it (ADR 0139). The end: what it was sold for on the sale date, or what it is worth today (the last appraisal typed, or what was paid in). One rate solves them, the money-weighted return of the performance screen (`money_weighted_return`), shown as a rate a year.
- **The index bought with the same money.** Every amount put in buys the CDI (the Índice DI) or the IPCA on its own day, and every amount that came back is taken out of it on its own day. What that position would be worth at the end is shown next to the asset's value, with its own rate a year, except under a year held: a rate a year read off a few months is the index's own rate, not what the money returned so far, so the card then leads with the return over the period (the rate a year comes back at one year). So twenty years of installments compare each installment for the time it was invested, which neither the index's return over the period nor the monthly return can do. The IPCA of a month is spread evenly over its days; a month the IBGE has not published does not move it.
- **Status**: `unrealized` (nothing came back), `partial` (something came back and it is still held), `realized` (sold).
- **What it is not.** A property's return is the property's own: its loan is not counted (the financing is a debt, on the Debts page). An asset valued at what was paid returns 0% until money comes back; the card says so instead of hiding it. Assets in another currency than BRL get no index comparison. No advice: the card says what the asset returned and what the same money would have returned.
- The indices come from the same sources and switch as the monthly return (ADR 0142, `PERFORMANCE_BENCHMARKS_ENABLED`); no new host.

## Consequences

- `GET /api/assets/analysis/illiquid-returns`; MCP `get_illiquid_returns` in `backend/mcp_server/tools/portfolio.py`.
- No number already shown changes: this is a new read.
- A receipt that is not linked to the asset nor recorded as a payout (a quota of a consortium group contemplated and paid into an account) is not counted yet; marking such a credit as the asset's is the next step.
- Tests never reach the Central Bank: `tests/conftest.py` stubs both indices for this service too.
