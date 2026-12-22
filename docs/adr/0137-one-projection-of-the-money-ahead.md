# 0137. One projection of the money ahead: the cash flow report reads the cash plan

- Status: Accepted; the report's screen is removed by [0219](0219-the-cash-screen-is-the-only-projection.md)
- Date: 2026-12-13

## Context

Three reads answered "how much will there be?" with different rules. The Cash flow report (`report_service.get_cash_flow_report`) summed every open account, loans and card debt included, and projected only recurring transactions, pending rows and invoices to receive. The cash plan (ADR 0079, 0080) starts from the money that can pay a bill, plans the months by budget, bill and installment, and keeps card debt apart as bills on their due dates. For the same workspace the report started hundreds of thousands below zero (a mortgage's balance is not cash) and the two screens ended the same month at different numbers.

## Decision

- **The report's future is the cash plan's.** For a chart that is not narrowed to some accounts and not the historical-mean baseline, `get_cash_flow_report` asks `build_cash_plan(..., with_daily=True)` for every projected day (`CashPlanDaily`: balance, inflow, outflow) and uses them from tomorrow on. The starting balance is the plan's `available_now`, and each day's balance is the plan's own, so the chart and the screen agree to the cent at every day. The report's past stays: the real flows of the last month.
- **The old projection stays where the plan cannot go**: a chart narrowed to accounts (a collection), the baseline (`baseline=true`), and a viewer whose currency is not the workspace's, which the plan does not take. Their starting balance leaves out loans and other non-cash accounts and keeps the cards' debt.
- **The plan reads rows already registered with a day ahead**, which it did not: a debit scheduled for later, a transfer booked ahead, on the liquid accounts, on their own day or on their competence date (`reporting_date_override`) when one was set, counted toward the category's budget like a recurring record is. A row a recurring transaction generated (`recurring_transaction_id`) is left out, since the record counts it. A posted row whose bank date has passed is money already in the balance: a competence date ahead makes it count toward that month's budget (and, for income, stand for part of the income planned there), never move the balance again; the Cash flow report still draws its bar on the competence date. Cards are left to their bills, as before.
- **What the report no longer does**: invoices to receive in the future (the plan has no such flow; the invoice module is not read by the cash plan), a card purchase pending on a bill date chosen by hand (the bill falls on the card's cycle, as in the cash plan), and the card's `effective_date` timing of a purchase. The composition by category is still read from the recurring projections.

## Consequences

- The Cash flow report's numbers move: its starting point is the cash, its future carries the plan's typical spending and income, and a month planned by budget shows it. The cash plan and the free to spend move only where a registered future row exists, by that row.
- A row registered ahead on a liquid account now counts in the plan whether or not it is a bill: an agendado debit of R$ 1.800 lowers free to spend by R$ 1.800.

## Enforced by

`backend/tests/test_cash_flow_matches_cash_plan.py` (the report's balance is the plan's, day by day), `backend/tests/test_cash_plan_registered_rows.py` (a row ahead, the competence date, a recurring's row not counted twice), `backend/tests/test_cash_flow_liquid_start.py`, `backend/tests/test_report_service.py` and `backend/tests/test_report_service_coverage.py`.
