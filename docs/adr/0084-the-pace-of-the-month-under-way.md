# 0084. The pace of the month under way

- Status: Superseded by 0089
- Date: 2026-12-10
- Extends: [0081](0081-budget-against-actual-by-accounts-and-cards.md), [0041](0041-in-app-notifications.md)

## Context

Budget vs. actual (ADR 0081) compares a budget with what was done. In the month under way that comparison says little: 69% of a budget spent on the 9th and on the 28th read the same, and "R$ 188 left" hides that the category is headed R$ 310 past its limit. The budget notification (ADR 0041) speaks only once what was spent reaches 80% or 100%, which is too late to change anything that month.

## Decision

- **Each spending category of the month under way gets a projection** in `build_budget_report` (`app/services/budget_report_service.py`): `projected = actual + scheduled + daily_typical × days_left`.
  - `daily_typical` is what the category spent a day over the last 90 days, only for a category bought often (`PACE_MIN_PURCHASES`, six purchases) and on a habit (`_habitual`, the cash plan's test that tells a habit from a one-off). Installments and rows of a recurring transaction are left out of it.
  - `scheduled` is what is known to come this month: pending rows, posted rows dated after today (installments already on the card) and occurrences of active recurring transactions due after today that no row of the month answers yet.
  - `projection_kind` says which applied: `pace`, `scheduled` (a bill or an installment, nothing guessed) or `none` (a purchase now and then: the projection is what was done).
  - `daily_allowance` is what can still be spent a day to stay within the budget, for a category with a pace.
  - The month carries `days_left`, `days_in_month` and `projected_outflow`; the opened category (`build_category_detail`) carries the same fields. Other months have none of them.
- **The projection follows the report's reading**: by purchase date, card and accounts together. It is not the cash plan's money left (ADR 0079), which follows the bills; the two are not shown together.
- **A new notification, `budget_pace`**, for everyone the budgets reach: a spending category with a pace whose projection passes its budget by at least 5% and R$ 10 while what was spent is still within it (from there, `budget_threshold` speaks). Only from the 7th of the month; once a month per category; a told one stays while it is still headed past the budget at all, and is told again only when the projection is worse by another 25% of the budget. It is never reminded weekly.

## Consequences

- A monthly bill is never "ahead of its pace": it has no pace, only what is known to come.
- The habit is the last 90 days, not this month: a category already high this month is projected as if the rest of it went as usual, which is the reading that asks for a change of habit.
- Turning `budget_pace` off in the preferences leaves `budget_threshold` as it was.
