# 0123. Budgets by spending type and a tighter suggestion

- Status: Accepted
- Date: 2026-12-13

## Context

ADR 0119 marks each category by how flexible its spending is, and ADR 0122 uses it in Income × Consumption. Planning is the other place the types answer a question: in Budget vs. actual, how the budget of each kind of spending went; and when the person wants to spend less, where the money should come from. The budget suggestion (ADR 0102, 0105, 0108) is the average of the usual spending plus what is already scheduled in the month, and it had no way to aim lower.

## Decision

- **Budget vs. actual by type.** Each spending line carries its category's `spending_type`, and each month `by_spending_type`: per type, rigid to free and then untyped, the budget, what was done in the budgeted categories and what was spent with no budget. They add up to the month's `planned_outflow`, `actual_outflow` and `unbudgeted_outflow`, a rule checked by the number check's invariants (ADR 0116). Income and investment lines take no type. On the screen a block shows the subtotals, and an option splits the spending table into one table per type.
- **A tighter suggestion takes a target in money**: `cut` on `GET /api/budgets/suggestions` (and on the assistant's `get_budget_suggestions`), the amount to spend less a month. A target in money is what a person can say ("I need 500 a month less"); a share or a savings rate would be worked out back to money anyway.
- **Where it comes from**, in order: the cuttable categories, down to zero; then the reducible ones, down to half; never the fixed, essential variable or untyped ones. Within a level the cut is shared in proportion to each category's average, in cents, the leftover cents to the categories with the most room.
- **Only the average is cut.** What is already scheduled in the month (installments, registered recurring transactions, card subscriptions, ADR 0102, 0105, 0108) stays in the suggestion: a budget does not stop a charge that will come; only cancelling it does. When the averages do not reach the target, the answer says what is `short` and lists the flexible categories with scheduled charges (`commitments`), which only cancelling would save.
- **Only the suggestions that can still be accepted are cut**: a category with a budget for the month keeps it, since the suggestion dialog does not change existing budgets.
- The rule lives in `backend/app/services/budget_cut_service.py` (`apply_cut`), a pure function on the suggestions `budget_service.get_budget_suggestions` builds.

## Consequences

- Without `cut` the suggestions are as before; nothing that was counted changes.
- A person who has not classified their categories gets no cut: the answer says the whole target is short, and the screens already ask to classify.
- Half as the floor of the reducible spending is a fixed choice; a setting can come if people ask for it.
