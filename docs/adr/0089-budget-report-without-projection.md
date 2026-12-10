# 0089. The budget report says what was done, not where it is headed

- Status: Accepted
- Date: 2026-12-10
- Supersedes: [0084](0084-the-pace-of-the-month-under-way.md)
- Extends: [0081](0081-budget-against-actual-by-accounts-and-cards.md)

## Context

ADR 0084 projected each spending category's close of the month from its daily habit over the last 90 days. In use the projection was a straight line from a few purchases to the end of the month: a category with one big purchase early read as headed far past its budget, and the "per day" allowance followed from the same guess. The columns it added made the report harder to read, not easier.

## Decision

- **The report compares only what was done with what was planned.** A line of `build_budget_report` (`app/services/budget_report_service.py`) carries the budget, the actual and, new, `average`: what the category usually comes to, the mean of the three closed months before the month shown (`AVERAGE_MONTHS`), empty with no history. The opened category (`build_category_detail`) carries it too.
- **Gone from the report and the schemas:** `projected`, `scheduled`, `daily_typical`, `daily_allowance`, `projection_kind`, and the month's `days_left`, `days_in_month` and `projected_outflow`.
- **The notification `budget_pace` is gone.** `budget_threshold` (ADR 0041) stays: it tells, from what was spent and never from a projection, when a category reaches 80% and 100% of its budget, once a month each. Migration 166 deletes the `budget_pace` rows already stored.
- **The month under way and a closed month read alike**: one table of the categories, with Budget, Actual, Left and %, the bar showing the share spent. A category with no budget that spent is told as over (Left is negative).

## Consequences

- Nothing in the report says where a month is going; someone who wants that has the cash plan (ADR 0079) and free to spend (ADR 0085).
- A category's average is of the report's own reading (by purchase date, card and accounts together), not of the budget suggestions on the budgets page, which read the posted PnL; the two can differ by a few cents or a card purchase near a month's edge.

## Enforced by

`tests/test_budget_report.py` (the average and the lines without projection), `tests/test_notifications.py` (the kinds offered), `src/components/reports/budget-report.test.tsx`.
