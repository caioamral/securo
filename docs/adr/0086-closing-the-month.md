# 0086. Closing the month

- Status: Accepted
- Date: 2026-12-10
- Superseded in part by [0088](0088-keeping-an-ended-installment-out-of-the-budget.md): an ended installment is kept out of the budget, with no savings category.
- Extends: [0080](0080-the-cash-plan-follows-the-budget.md), [0081](0081-budget-against-actual-by-accounts-and-cards.md)

## Context

The budget is set month by month on the budgets page (accounts and card apart, ADR 0080) and checked against what happened in Reports (ADR 0081). Between the two there was no moment that asked "the month is over: what changes for the next one?". Copying the previous month (`copy_monthly_budgets`) carries the amounts forward but not the reasons to change them: a subscription that got dearer, an installment purchase that ended and freed its money.

## Decision

- **Closing is an optional flow on its own page**, `/budgets/close/:month` (`frontend/src/pages/month-close.tsx`), in the budgets module. The budgets page does not change and never gives way to it: a banner (`frontend/src/components/month-close-banner.tsx`) on the budgets page and on the dashboard points to it from the first day of a month until the month before is closed. On the dashboard, "Not now" hides it for that month in that browser. Viewers do not see the banner and cannot save.
- **A month is waiting to be closed** when it is the month just over, it had a budget (a category resolving to a positive amount) and it has no `month_closes` row. Only a month that is over can be closed (409 otherwise).
- **Four steps**, read from one endpoint, `GET /api/budgets/close/{month}` (`app/services/month_close_service.py`, `build_month_close`):
  1. *Summary*: the month's budgeted spending, what was spent in the budgeted categories and outside them, from `build_budget_report`, and the savings rate with its 6-month average from `build_income_consumption`. The detail stays in Reports, which the step links to.
  2. *Deviations*: the three categories furthest over their budget and the two furthest under.
  3. *Recurring*: subscriptions whose price went up during the month (the price-change detection of the recurring series, bounded to the month) and installment purchases whose last installment fell due in the month (by the due date of the bill it lands in, as the installments overview counts them). For each subscription: keep, or "I'll cancel", which takes its price out of its category's budget, on the card or the accounts side where it is paid. For each installment: leave its money free, or send it to savings, which takes it out of its category's budget and adds it to a savings category on the accounts side.
  4. *Next month*: the next month's budget per category, filled in with what it resolves to now (override, else recurring default) with the decisions applied, in the same Accounts/Card split as the budgets page. Changed rows are highlighted.
- **There is no savings concept in the model**: the savings category is one the person picks, defaulting to the first visible category whose name looks like savings ("poupança", "investimento", "reserva", "savings"...). Without one, sending to savings does nothing.
- **Saving, `POST /api/budgets/close/{month}`**, writes the next month the way copying a month does: month overrides only (`is_recurring = false`), an existing override updated in place, a category that already resolves to the chosen amount and card part left alone. Recurring defaults and the months after do not change. It records the close in `month_closes` (one per workspace and month: who, when, and the decisions with the monthly savings they found, as JSON). Closing again updates both.
- Nothing is cancelled anywhere: "I'll cancel" is a note and a budget change; the subscription is cancelled by the person, at its provider.
- The routes are under `/api/budgets`, so they follow that prefix's access-token scope; reads take `current_workspace`, the close `current_writable_workspace`.

## Consequences

- A month that is never closed keeps its banner on the budgets page until the next month begins; then the reminder moves to the new month just over, and the older one is reachable only by its URL.
- The price-change step depends on the detection's own rules (three clean observations); a subscription that got dearer without enough history does not appear.
- The recorded decisions are what a later "savings achieved" view can sum, together with the subscriptions that stopped charging.
