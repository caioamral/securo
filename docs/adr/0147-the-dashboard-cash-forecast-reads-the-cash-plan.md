# 0147. The dashboard's cash forecast reads the cash plan

- Status: Accepted
- Date: 2026-12-14

## Context

Two projections of the money ahead lived side by side. The dashboard card "Cash forecast" read `GET /api/forecast/cashflow` (`generate_cashflow_forecast`), which subtracts the typical daily spending (a 90-day average) but adds only the recurring income it detects. Without a registered salary, three months brought R$ 27 mil in and R$ 70 mil of spending out, and the card showed a balance of about R$ -90 mil. The Cash screen (`build_cash_plan`, ADR 0079) adds the typical income too and showed no such hole. The same question had two answers.

## Decision

The card reads the cash plan: `GET /api/forecast/cash-plan` for six months, the same read and default as the Cash screen. It shows the first day the money goes negative (`first_negative_date`), the lowest balance and its date, and the balance at the end of the last month of the plan.

The forecast endpoint `/api/forecast/cashflow` stays for its other readers (the MCP `get_cashflow_forecast`, whose description now points to `get_cash_plan`). The card no longer shows "how many days the money lasts": the cash plan has no such figure.

## Consequences

- The card and the Cash screen always agree.
- No backend calculation changes, so the QA snapshot does not move; what the card shows changes.
- A salary missing from the recurring transactions no longer drives a shortfall on the dashboard.
