# 0081. Budget against actual, accounts and cards apart

- Status: Accepted
- Date: 2026-12-09
- Extends: [0080](0080-the-cash-plan-follows-the-budget.md)

## Context

A budget now says how much of each category is paid on a card (ADR 0080, `Budget.card_amount`), so the cash plan can place the card part in the bills. The budgets page used to show, beside each limit, the month's spending and a progress bar: setting the budget and checking it were one screen, crowded on both counts, and the spending it showed did not say whether money left the accounts or went on a card. People who plan by cash set the budget once and compare it later, month by month.

## Decision

- **The budgets page only sets the budget.** Each category takes two amounts, what the accounts pay and what goes on a card; the limit stored is their sum and the card part is `card_amount`. Beside them, what helps decide: the category's usual amount, its last six months, and how it was paid lately (`payment_mix`: the share bought on a card over the last 90 days). The spending column and its progress bar leave the page.
- **Comparing is a report.** Reports → Budget vs. actual (`budget_report`) reads `GET /api/forecast/budget-report` (`app/services/budget_report_service.py`, `build_budget_report`): for one month or the six up to it, each category's budget (the accounts' part and the card's) against what was done, from the accounts and on a card, and the categories with no budget that moved money anyway. What was done is read from the posted transactions in the workspace's accounts and cards, a card purchase on its purchase date, and a transaction whose reporting period the user set (`reporting_date_override`) on that date instead, as in the other reports; card bill payments and moves between accounts are neither. Income and spending are told apart as in the cash plan.
- The report is read-only and takes `current_workspace`; like the cash plan, it is closed to access tokens until mapped.

## Consequences

- A purchase on a card counts in the month it was made here and in the month its bill is paid on the cash plan: the report says how the month went, the cash plan when the money leaves.
- A category split across lines counts under the transaction's category, as on the cash plan.
- People who arranged their reports keep their list: the new report is added from Reports → Manage.
