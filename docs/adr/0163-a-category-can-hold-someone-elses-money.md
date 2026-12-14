# 0163. A category can hold someone else's money

- Status: Accepted
- Date: 2026-12-14
- Extends: [0033](0033-reimbursement-allocations.md), [0107](0107-category-with-separate-directions.md)
- Related: [0119](0119-spending-type-is-a-category-flexibility-scale.md), [0131](0131-a-card-purchase-already-made-counts-while-pending.md)

## Context

A partner's or a company's expenses often go on the person's account or card and are paid back by Pix. Both legs land as the person's own money: the purchase as consumption, the repayment as income. The two fall in different months, so the savings rate swings, the months that weigh and the untyped line are inflated, and the averages that feed the suggested budget learn a spending the person never had.

The shortcuts do not fit. A transfer category (`treat_as_transfer`) removes both legs from the Dashboard, Reports, Cash flow, Income × Consumption and the category statement, so the control is lost. A split between people (ADR 0033's allocations and `split_service`) only shows the person's own share, which is zero when the money is entirely someone else's, needs work row by row, and does not reach the planning screens (Income × Consumption, Budget vs. actual, Month close, Installments, Habits, Subscriptions), which read the whole row.

ADR 0107 already keeps money in and out apart per category, without netting, for exactly this situation, but it shows the two sides inside the budget and keeps counting them as spending and income.

## Decision

- `categories.third_party` (migration 191, off by default) marks a category whose money is someone else's, advanced and paid back. Nothing guesses it: a person's own purchase and a friend's look alike in the data.
- A third-party category is neither a transfer nor ignored: `category_service` refuses `third_party` together with `treat_as_transfer` or `is_ignored` (400 on the routes, an error in the MCP proposals), because its rows must stay visible to be shown as money to receive.
- It takes no spending type (ADR 0119): the dialog and the classifier leave it out, so it never enters the essential cost or the cut potential.
- The rows are never hidden: Transactions, the category statement, Cash flow, balances, card bills and the cash plan keep them.
- Planned for the next pull requests, in this order: the income and expense filters leave third-party rows out of consumption and income and report them in a block of their own, "Adiantado para terceiros" (out, back, to receive, by category or person), first in Income × Consumption and the Dashboard, then the budget views and the month close, the cash plan and Free to spend (the amount to receive as expected money in a line of its own, never added to the free amount), and the installments, habits and subscriptions (a badge and a separate sum).
- What was decided for those steps:
  - **Repayments** are a running balance per person: a Pix pays back the oldest advance still open of that person. There is no row-to-row link.
  - **Splits and reimbursements already made** (ADR 0033) in a third-party category stay recorded and visible, and the category wins: the whole row leaves consumption and income, and the splits and reimbursements do not move the block, so nothing counts twice.
  - **Other currencies** sum by `amount_primary` (ADR 0008). Installments not yet charged stay out of the amount to receive until the installments screens read the category.
  - **MCP**: the block is a field of `get_income_consumption`, not a separate tool.
- The mark is on the category only. A mark on a single transaction is left for later.

## Consequences

- This pull request changes no number: the field is stored, shown in the category dialog and the list, and returned by the MCP, and no calculation reads it yet.
- The MCP `list_categories`, `propose_create_category` and `propose_update_category` carry `third_party`.
- Downgrading the migration drops the column and with it the mark.

## Enforced by

`backend/tests/test_categories_api.py` (round trip and the refusal with transfer or ignored), `backend/tests/test_mcp_category_proposals.py` (read, proposed, refused), `frontend/src/pages/categories-spending-type.test.tsx` (badge, no spending type, the dialog sends it).
