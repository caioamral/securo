# 0102. Budget suggestions count the installments that are scheduled

- Status: Accepted
- Date: 2026-12-11
- Extends: [0081](0081-budget-against-actual-by-accounts-and-cards.md)

## Context

The budget suggestion (`budget_service.get_budget_suggestions`) was the average of what a category spent in the last closed months. Installments were in that average like any other purchase, and an installment is not a habit: its next amounts and its end are known. A phone paid off last month still raised the suggestion for months, and a purchase made last week did not raise it until it had weighed in a few closed months. On a card, where installments sit, the account-and-card split the budget asks for (ADR 0081) was guessed from the last 90 days instead of from what was owed.

## Decision

- **A suggestion is two parts.** `BudgetSuggestion.suggested_amount` is `installments_amount` plus `variable_amount`. The variable part is the same average as before over the spending that is not an installment; the installments are the ones that fall due in the month asked for.
- **Installments leave the average.** `get_budget_suggestions` takes the rows of every installment purchase (`installment_overview_service.budget_installments`, built on the purchase grouping the installments overview and the cash plan use) and subtracts them, by category, from the window's total, with the window's own filters, so the same rows are removed that were counted.
- **Installments come from the schedule.** `budget_installments(...).month` lists, per category, what falls due in the month by the bill's due date (`effective_date`): the installment's own row when there is one (a manual series, or one already charged), else the latest amount, a month after the previous one. A purchase whose installments stopped short is left out, as everywhere else. A purchase with no category, or one that cannot be converted to the viewer's currency (no stored rate), adds nothing.
- **The card follows the account type.** An installment on a credit card account counts in `installments_card_amount`; one paid from another account does not. Creating budgets from the suggestions (`items[].card_amount`) sends the card part: the installments on a card, plus the category's usual card share of the rest (`payment_mix`), except for a category with installments, whose rest goes to the accounts, because its 90-day share is mostly its installments.
- **The screen says what the number is.** The suggestion dialog and the budgets page show `R$ 370 = R$ 250 in installments + R$ 120 average` when a category has installments due.
- **Out of scope:** subscriptions and recurring transactions stay in the average as before, and the Budget vs. actual report, which compares what was planned with what was done (ADR 0089), does not change: it reads the budgets as saved.

## Consequences

- A suggestion is for one month. Saved as "repeats every month" it fixes that month's installments, which go stale when a purchase ends; it fits best when the next month's budget is made, as in closing the month (ADR 0086).
- The `usual` column of Budget vs. actual keeps counting installments, so it can read above a budget that dropped them. That is the reading of what was spent.
- A category split across lines counts under the category of the installment's row, as the cash plan does.

## Enforced by

`tests/test_budget_suggestions_installments.py` (the schedule added, an ended purchase out of the average, card against account), `src/pages/budgets.test.tsx` (the composition and the card part sent).
