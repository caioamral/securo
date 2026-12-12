# 0107. A category can show what came in and what went out apart, with a budget per side

- Status: Accepted; the month close part superseded by [0118](0118-the-month-close-plans-each-side-of-a-category.md)
- Date: 2026-12-11
- Extends: [0081](0081-budget-against-actual-by-accounts-and-cards.md), [0080](0080-the-cash-plan-follows-the-budget.md)

## Context

Someone else's purchases often go on the user's card and are paid back by transfer: a partner's course, a relative's appointment in installments. The user wants both in one category and wants to see them both whole: what went out on the card and what came back, each against what was expected. The budget views read a category on one side only, chosen from its history (more came in than went out over the last 180 days, `cash_plan_service.budget_history`), and add up its credits and debits there. So the category's payments took its purchases off (or the other way around), its budget showed a net that matched neither forecast, and its side could flip from one month to the next as old installments left the window. A budget had no side of its own, so a forecast of money to receive could be planned as spending in the cash plan.

Refunds are different: a store's refund should still come off what was spent in that category.

## Decision

- `categories.separate_directions` (off by default) marks a category whose money in and money out are shown apart. Nothing guesses it: a refund and a repayment look alike in the data.
- `budgets.direction` is `auto`, `inflow` or `outflow` (`auto` by default, checked by `ck_budgets_direction`). An `auto` budget follows its category's side, as before. A category with separate directions takes budgets with a side, one per side, so it can plan what it expects to receive and what it expects to pay; the unique constraint includes the direction. `budget_service.check_direction` refuses an `auto` budget in such a category and a sided one in any other.
- Turning the option on asks which side the category's existing budgets plan (`existing_budgets_direction` on the category update) and moves them there; turning it off moves the budgets of the only side left back to `auto`, and is refused while both sides have budgets. Merging categories is refused when either has sided budgets.
- `budget_service.resolved_budgets_by_side` resolves budgets by (category, direction); `resolved_budgets` keeps returning the `auto` ones, so the views that read one budget per category are unchanged.
- In such a category, money in and money out are never taken off each other:
  - the budget report (`build_budget_report`) gives it a line per side, each with its own budget and the whole of its transactions in that direction (`separate_directions` on the line); the category detail opens one side (`direction`, outflow by default) with only that side's transactions;
  - the budgets page (`get_budget_vs_actual`) gives a row per side, with the posted and expected amounts of that direction, without split or reimbursement offsets (the category is there to show both people's money whole);
  - the cash plan plans each sided budget on its own side, whatever the category's history says.
- Any other category keeps one side and nets its credits against its debits, so a refund still lowers its spending.
- A transfer-like category (`treat_as_transfer`) with separate directions is how money invested and money back from investments enter the budget: "Aplicação em ativos financeiros" planned as `outflow`, "Resgate de investimento" as `inflow`. It still counts toward no P&L (income, consumption, the dashboard). In the budget views it is an Investments section of its own (`investment` on the line and the row), left out of the month's income and spending totals, and the cash plan plans it like any sided budget. Its transactions are read by `cash_plan_service.moved` from the accounts and cards only, so the leg of a move that lands in an investment account is not counted twice. A side's dated transactions (a recurring redemption on its day) count inside its budget, by direction, and money that comes back on a side does not stand in for the income average.
- The budgets page edits each side on its own row; money to receive has no card part. The multi-month editor leaves these categories out: it plans one limit per category.

## Consequences

- A category with separate directions does not take part in the month close, which reads one budget per category. (Superseded by ADR 0118: the close plans each side.)
- The MCP `propose_create_budget` tool takes `direction`; `list_budgets` and `get_budget_vs_actual` return it.
- Downgrading the migration deletes the inflow budgets, since one budget per category is all the old shape can hold.

## Enforced by

`backend/tests/test_separate_directions.py`: investments in a section of their own in the budget report and on the budgets page, a dated redemption inside its budget in the cash plan; both sides whole in the budget report while a refund still nets elsewhere; a side opened lists its own transactions; the cash plan receives what an inflow budget plans despite the history; the budgets page gives a row per side; a budget names its side only in such a category; turning the option on asks the side of existing budgets, and off keeps a single side and refuses two. `frontend/src/pages/budgets.test.tsx` and `frontend/src/pages/categories-separate-directions.test.tsx` cover the two screens.
