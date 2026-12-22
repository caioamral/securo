# 0131. A card purchase already made counts as done while the bank still reports it pending

- Status: Accepted
- Date: 2026-12-13

## Context

What was spent was read from posted transactions only (`Transaction.status == "posted"`), on every screen that totals it: the budget and Budget vs. actual, Income × Consumption, the month close, the dashboard's cards and widgets, the reports and the category statement. A pending row was forecast, whatever its date.

On a card that leaves spending out. A purchase is owed the moment it is authorized, which is why the card's balance already counts pending card rows (`counts_in_current_balance` in `backend/app/services/_query_filters.py`), but its category did not move until the bank posted it. Banks differ in when they do: some keep the whole open bill pending until it closes, and a Pluggy C6 connection kept months of history pending without a bill id, so the spending of those months was in the card's balance and nowhere else. In the current month every card purchase read as zero against the budget until the bill closed.

A pending row is not always money spent, though. A recurring placeholder (`source == "recurring"`) is invented from a schedule on a synced account and held pending until the bank's charge matches it (`recurring_transaction_service.generate_pending`). A scheduled installment is pending and dated ahead. A debit the bank scheduled on a checking account has not left yet.

## Decision

- **One rule** in `backend/app/services/_query_filters.py`: `is_pending_card_purchase(as_of)` is a pending row on a `credit_card` account, dated on or before `as_of`, that is not a recurring placeholder. `counts_as_done(as_of)` is a posted row or one of those, and `counts_as_done_value` is the same in Python for loaded rows. `as_of` is today, never the end of the period read.
- **Who reads it**: the readers of what was done and the history they average.
  - `budget_report_service._done`, `_refunded_on_cards`, the subscriptions expected in a category (a pending charge already made is `done`), and its pending guesses (a counted row is no longer one).
  - `cash_plan_service.budget_history` and `moved`.
  - `income_consumption_service`, through `_done` and `_saved`.
  - `budget_service`: `get_budget_vs_actual`, `_separate_sides` and the suggestions.
  - `dashboard_service`: `get_summary`, `get_spending_by_category` and `get_monthly_trend`.
  - `report_service`: the income and expenses report and the investments in it, plus the baseline averages.
  - `category_statement_service.get_category_statement`.
  - The MCP `aggregate` tool, whose default status is now `done`.
- **Counted once**: `dashboard_service._get_forecast_transactions` takes `pending_card_purchases_done`, which leaves those rows out of the forecast unless their period is after today. Every reader of income and expense passes it; the balance readers do not.
- **Balances do not change.** The account and card balances, the balance history and the cash plan's bills keep their own rules.

## Consequences

- Months whose card spending only the balance showed now show it in consumption, savings rate, averages and budget suggestions. For the connection that motivated this, that is 10,000 to 14,000 a month more consumption in January to August 2026.
- A hold the merchant cancels and the bank never removes stays counted until the row goes, as it already did in the card's balance. Enable Banking removes such rows (`_expire_cancelled_holds`); with Pluggy they are removed when the provider drops them.
- A pending row on any other kind of account is still forecast. A bank that keeps checking-account debits pending past their date would need its own decision.
- A new query that totals what was spent uses `counts_as_done`, not `Transaction.status == "posted"`.
- The share-only rule follows the same line: what a split takes off the owner's total (`_owner_split_rows`, and so the offsets by category and the other members' shares) is read for every row `counts_as_done` counts. Left at `posted`, a pending card purchase split with a friend counted whole while its split took nothing off (#300).

## Enforced by

`backend/tests/test_pending_card_purchases.py`: one world with the five kinds of row, read by the dashboard, Budget vs. actual, the income and expenses report, the category statement, the budget report, Income × Consumption and the MCP `aggregate`. Each counts only the posted and the pending card purchase as done, and nothing twice. `backend/tests/test_credit_card_accounting_mode.py` (`test_pending_credit_card_spend_is_available_in_projected_total`) covers both accounting modes. The `edge` world of `backend/tests/qa_support/scenarios.py` has a pending card subscription.
