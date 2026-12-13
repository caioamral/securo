# 0125. Income × Consumption counts installments month by month

- Status: Accepted
- Date: 2026-12-13
- Supersedes: part of [0082](0082-income-against-consumption.md) (a purchase in installments counted whole)
- Extends: [0107](0107-category-with-separate-directions.md)

## Context

ADR 0082 counted a purchase in installments whole, on the day it was made. In practice one large purchase (a trip, furniture, a wedding supplier on the card) inflated its month several times over and then vanished: the month read as a collapse of the savings rate, the following months as a recovery, and the drivers pointed to a purchase whose installments were still being paid. The budget report, the month close and the cash plan all count an installment in its own month, so the same month read differently on each screen.

A second problem: a category was income when, over the months read, more came in than went out. A category that keeps money in and out apart (ADR 0107), say a side job with its own costs, had its costs netted against its receipts, so they vanished from consumption, and when the costs were larger its receipts were taken as negative consumption.

## Decision

- **Each installment counts in its own month**, on its reporting period, as in the budget report. The drivers name the installment ("installment 3 of 10").
- **The month's new installment purchases are listed apart** (`new_installments`): each purchase made in the month shown, its installments, the installment's value, what it commits whole, the part counted in the month and the part left for the months after, with the totals. Purchases are grouped as in `installment_overview_service`. Nothing of what is left is added to the month's consumption.
- **A category with money in and out apart is never netted**: what came in is income, what went out is consumption. The net rule of ADR 0082 still decides the other categories, whose refunds keep netting against them.
- **Each installment takes its own spending type** (ADR 0119, ADR 0124): the one set on that installment, else its category's. The rule of ADR 0124 that a purchase counted whole takes its first installment's type no longer applies.
- **The bridge to the cash plan** totals only the next bills' purchases. The installments already bought for the later bills are not consumed yet; they stay in the card, outside the total, until the months they count in.

## Consequences

- A month with a large installment purchase now reads the same here, in the budget report and in the month close; how much it commits is visible on its own card instead of inside consumption.
- The savings rate of past months changes for anyone who bought in installments: lower in the month of the purchase, higher in the months after it.
- A category with money in and out apart can raise both income and consumption at once; the net is the same as before when its inflows exceeded its outflows.
