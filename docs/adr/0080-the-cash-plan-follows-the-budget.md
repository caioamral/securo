# 0080. The cash plan follows the budget

- Status: Accepted
- Date: 2026-12-08
- Extends: [0079](0079-the-cash-plan-pays-cards-by-their-bills.md)

## Context

The cash plan (ADR 0079) projects what has no date, income that arrives on no regular day and everyday spending, by the average of the last 90 days, on the accounts and on each card. People who keep a budget have already decided those numbers: what they expect to earn from work, what they allow for groceries, a tax paid once a year in a given month. An average guesses what the budget already says. Categories carry no income or spending kind, so the plan has to tell which side a budgeted category is on.

## Decision

- **A category with a budget for a month is planned by its budget, not by its average.** The budget of each month in the horizon is read as on the budgets page (`_build_budget_map` in `backend/app/services/budget_service.py`): a limit set for that month alone wins over the recurring one. Categories treated as transfers or ignored are left out.
- **What has a date counts inside the budget.** Manual recurring records, detected patterns, installments still to come and card subscriptions in that category keep their own days, and only `budget − dated` is spread over the month, never below zero. A recurring record and a budget in the same category are never added together.
- **This month counts what already happened.** What already came in or went out in the category this month is taken from the budget, and the rest is spread over the days still ahead.
- **Income or spending comes from the category's own history.** Over the last 180 days, more in than out makes it income, more out than in makes it spending. With no history it follows most of its group's categories, and failing that it is spending. Each budgeted line is returned with its side so a wrong guess shows on screen.
- **Spending is paid where the category is usually paid.** The rest of a spending budget is split between the accounts and the cards by where that category was paid over the last 90 days; a card's share joins that card's bill, by the cycle it falls in, and is shown as the bill's budgeted part.
- **In a month with income in the budget, income comes from the budget alone.** Whoever budgets their income has said what they expect to receive. Deposits are often filed under another category than the one budgeted, so any average or detected income on top would count the same money twice. In such a month the average of income without a regular day is zero, and dated income outside budgeted categories (detected patterns, recurring records) is left out; dated income inside a budgeted category keeps its day and counts toward the budget. A month with no income budgeted is planned as before.
- **A category a recurring income is filed under is income**, even with no history, alongside the history and the group.
- **A budgeted category leaves the averages** for the months it is budgeted: the accounts' typical income and spending and each card's typical spending are computed without it. Months and categories with no budget are planned as before.
- **Spending that did not repeat leaves the averages.** The 90-day window is cut into three 30-day blocks counted back from today; a category counts in the accounts' and the cards' typical spending only if it was spent on in at least two of them. A loan paid off or a car repair would otherwise come back as a third of itself every month for three months. Only a large one leaves: at least 2% of all the spending in the window (`ONE_OFF_SHARE`). Small spending that did not repeat stays, because each small thing alone is a one-off but together they are the "there is always something" of every month, and leaving them all out made the forecast spend less than the person does. Spending without a category always counts, since nothing tells a habit from a one-off there. The categories left out are returned as `one_off_categories` and `one_off_lines` (with what each spent in the window) and named under the month's everyday spending.
- **Every estimate says what it is made of.** A month's everyday spending and each bill's typical and budgeted parts are returned category by category (`typical_lines`, `budgeted_lines`), largest first, so a figure that looks wrong can be traced to the category behind it.
- **The month under way shows what already happened.** Its flows count from tomorrow, from the money there today, so what came in and went out before is shown beside them, not in them: `done_inflow`, `done_outflow` and `done_lines`, read from the accounts' own posted transactions this month. It is money, not spending: a card's purchases show when its bill is paid, named after the card, and a move between two of the accounts is neither in nor out. The rest is grouped by category.
- All in `build_cash_plan` (`backend/app/services/cash_plan_service.py`); no new route, no migration. Each month carries `budget_income`, `budget_spending` and `budget_lines` (planned, dated, already, remaining).

## Consequences

- Planned income replaces the guess from irregular deposits, and a one-off budget lands only in its month.
- A recurring record without the budget's category is not linked to it and still adds to it: the record and the budget must share the category.
- A one-off spread over three months (three payments in three different blocks) still reads as a habit until it leaves the window; a habit that skipped two months reads as a one-off until it comes back.
- The side of a category with no history and no group is guessed as spending; a new income category should sit in an income group.
