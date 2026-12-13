# 0082. Income against consumption, looking back

- Status: Accepted
- Date: 2026-12-09
- Extends: [0081](0081-budget-against-actual-by-accounts-and-cards.md)
- Superseded in part by: [0125](0125-income-consumption-counts-installments-month-by-month.md) (installments counted month by month)

## Context

Reports → Income vs Expenses drew income and expenses by month with projected bars ahead, a breakdown by category and a sparkline per category. Since the cash plan (ADR 0079, ADR 0080) and the budget report (ADR 0081), each part of it is answered better elsewhere: the months ahead and the money in the accounts by the cash plan, a category's month by the budget report and the statement. What none of them answers is whether the household lives within what it earns, and whether that is getting better or worse.

## Decision

- **The tab becomes Income × Consumption** (`income_expenses` keeps its key, so arranged report lists keep their order). It looks back at consumption, never ahead: `GET /api/forecast/income-consumption` (`app/services/income_consumption_service.py`, `build_income_consumption`) for one month, the last closed one by default.
- **Consumption** is read as in the budget report (`budget_report_service._done`): posted, categorized transactions on their reporting period, a card purchase on the day it was made, card bill payments and moves between accounts left out. One difference: **a purchase in installments counts whole on the day it was made** (an installment's value times their number, once per purchase, grouped as in `installment_overview_service`), not one installment a month. A category is income when it brought in more than went out over the months read.
- The screen shows, for that month: the **savings rate** (net over income) beside the rate over the last 6 and 12 months; the month's consumption **against the average** of the 6 months before it, with the categories that moved it (every month counts, an empty one as zero, so the categories' differences add up to the month's); the **net's trend** (how many months in a row it fell or rose, and the last three months against the three before); the **months that weigh** (each calendar month against the median month, shown once there are 12 closed months, said as a habit from 24); and a **bridge to the cash plan**: what was consumed on the cards and has not left the accounts, read from the cash plan's own bills.
- It projects nothing: no date when consumption would reach income.
- Like the other forecast reports, it takes `current_workspace` and is closed to access tokens until mapped.

## Consequences

- A month with a large purchase in installments reads heavier here than in the budget report, which counts each installment in its month; the drivers say "in N installments" so the reason is visible.
- The average beside a category here counts empty months as zero; the budget report's category detail averages only the months that moved money.
- The projected bars, the category breakdown and the sparklines leave this tab; the money map and the statement keep their own tabs.
