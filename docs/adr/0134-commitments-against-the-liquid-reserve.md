# 0134. What the assets being paid off ask for, against the liquid reserve

- Status: Accepted
- Date: 2026-12-13

## Context

A property bought off-plan, a consortium quota or a fund paid in installments is wealth that still asks for money every month. ADR 0091 links those installments, recurring transactions, to their asset, and each asset shows what is left to pay. What no screen answers is the sum: how much all of them ask for each month in the next years, and whether the money that can be used today would cover them. A person with several of them can have most of their wealth locked in assets while the installments run for a decade.

## Decision

- **A Commitments block on the Analysis tab** (ADR 0133), from `build_commitments` in `backend/app/services/investment_commitment_service.py`, `GET /api/assets/analysis/commitments?months=12|24|36|60` (36 by default), frontend `frontend/src/components/investment-commitments.tsx`.
- **The installments are the bills linked to an asset**, on the dates `asset_contribution_service.schedule` uses: its date scan is now `bill_dates(bill, until)`, which `schedule` calls with no `until` and gets what it got before. A bill with no end date pays every month of the range; a bill switched off or past its end, and a bill of a sold or archived asset, pay nothing. A payment due before this month and not yet made counts in this month. Each is converted to the primary currency; a currency with no rate is left out and named, never counted 1:1 (#574).
- **The reserve is what can be used today**: the money in the liquid accounts as the cash plan counts it (never below zero, card debt left out) plus the portfolio's holdings that are `liquid` (ADR 0132), both from `build_allocation`. Holdings until maturity are not in it.
- **No income is counted.** The month the running total of installments passes the reserve (`exceeds_reserve_month`) is the month it would if nothing else came in. The cash plan is the read with income, and the screen links to it rather than repeating it.
- **Per asset**: the next installment, what falls in the range, what is left up to the end (none when a bill has no end date) and `uncovered`, the contract's total less what was paid and what the bills still pay, as each asset already reports it.
- **A loan's installments are not here.** They are a debt, on the Debts page (ADR 0126) and in the cash plan, not money put into an asset.
- **Not kept in the view cache**, like the rest of the tab.
- **The assistant reads the same**: `get_investment_commitments` in `backend/mcp_server/tools/portfolio.py`, listing only the months with a payment.
- **The demo has one**: a consortium quota with 30 installments to come, so the block is not empty there.

## Consequences

- No value already shown changes: `schedule` and the asset's contributions read the same dates. The demo's world has one more recurring transaction, so its cash plan and recurring lists show the consortium's installment.
- The date the installments pass the reserve is a fact about today's money, not a forecast: it says nothing about income, and the screen says so.

## Enforced by

`backend/tests/test_investment_commitments.py` (months, reserve, the month it passes, an ended bill and a sold asset left out, an open-ended bill, `uncovered`, `bill_dates` as before), `backend/tests/test_asset_commitments.py` and `backend/tests/test_asset_contributions.py` (the schedule unchanged), `backend/tests/test_mcp_portfolio_tools.py`, `frontend/src/components/investment-commitments.test.tsx`, and the `assets.commitments` read of `backend/tests/qa_support/runner.py`.
