# 0079. The cash plan pays cards by their bills

- Status: Accepted
- Date: 2026-12-08
- Extends: [0008](0008-money-and-currencies.md), [0009](0009-time-and-today.md), [0018](0018-transfers-and-card-accounting.md)

## Context

The reports' cash flow starts from the balance of every account, cards included, so a person with ordinary card debt reads "already negative" while their checking accounts hold money. Its projection knows only manual recurring records or a flat daily average, and nothing of card bills, although Securo already knows the installments still to come (`backend/app/services/installment_overview_service.py`), the card subscriptions (`backend/app/services/card_recurring_service.py`) and each card's cycle (`statement_close_day`, `payment_due_day`, `effective_date`). People plan their month around one question: how much will be in the accounts to pay what is due.

## Decision

- **One service.** `build_cash_plan` in `backend/app/services/cash_plan_service.py`, served at `GET /api/forecast/cash-plan` (read-only, `current_workspace`).
- **The balance is liquid money.** It starts from checking, savings and wallet accounts (`liquid_and_card_balances` in `backend/app/services/cashflow_forecast_service.py`, shared with the runway forecast). Card debt is reported apart and never netted against it.
- **A card reaches the accounts as its bill, on its due date.** For each card and each due date in the horizon:
  - a bill already due is past and changes nothing ahead;
  - a closed bill not yet due is what the card holds for it (by `effective_date`, so bank bills and manual overrides hold), up to the debt still owed on the card, so a bill paid early is not paid twice;
  - an open or future bill is what the card holds for it, plus the installments still to come that land on it (`projected_installment_charges`), plus the active subscriptions charged before it closes, plus the card's typical spending for the days of its cycle still ahead. Typical spending is the card's purchases over the last 90 days, without installment rows or rows of a subscription's brand, divided by 90.
  - A card without close and due days is read as closing at the turn of the month and due on the 10th of the next, and is listed as assumed so the screen can say so.
- **Dated flows of the accounts.** Manual recurring records on the accounts (one on a card joins that card's bill) and patterns detected on the liquid accounts only, with the runway forecast's deduplication. A pending or late detected inflow, a paycheck whose day moves, is placed on its expected day, or tomorrow when late, marked estimated, instead of being left out.
- **The accounts' typical spending** is their debits over 90 days that count as income or expense, without recurring ones and without card bill payments, spread evenly over the days ahead.
- **Card bill payments are money moving between the person's own accounts.** Detected outflows and history rows named as a bill payment are left out of the accounts' flows, and payments arriving on a card are left out of its bill.
- Amounts are `Decimal` in the workspace currency; rows with no FX rate are left out and their currency reported (ADR 0008). Days are counted from `app_today()` (ADR 0009).

## Consequences

- The screen can show money available now, the end of the month, the lowest point and when the money first runs out, day by day and month by month, with each bill broken down.
- Estimates are only as good as the card's cycle days; the response names cards that have none.
- Recognising a bill payment by its name is a heuristic: a payment named otherwise counts as spending on the accounts. A paired transfer is already left out by `counts_as_pnl`.

## Enforced by

`backend/tests/test_cash_plan.py` (card debt left out of the balance, a future bill's parts without counting an installment twice, a closed bill capped by the debt owed, an assumed cycle, a paycheck in the months ahead, a bill payment not counted as spending, months chaining their balances, the workspace boundary), `backend/tests/test_cashflow_forecast.py`, `backend/tests/test_installment_overview.py`.
