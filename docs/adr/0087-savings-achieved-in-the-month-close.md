# 0087. Savings achieved, in the month close

- Status: Accepted
- Date: 2026-12-10
- Extends: [0086](0086-closing-the-month.md)
- Amended by [0088](0088-keeping-an-ended-installment-out-of-the-budget.md): an installment is kept out of the budget instead of sent to savings, and counts the same.

## Context

Closing a month (ADR 0086) asks for decisions that save money: cancel a subscription that got dearer, send an ended installment to savings. Nothing showed afterwards what those decisions were worth, or whether they happened: a subscription marked "I'll cancel" may keep charging. A subscription can also get cheaper, which the closing did not list at all.

## Decision

- **Subscriptions that got cheaper** join the Recurring step, next to the dearer ones: the price-change detection's events with a lower new price, with the monthly drop in the report's currency (`monthly_saving`). By default the next month's budget follows the new price ("Lower the budget": the drop leaves the category, on the side where it is paid); "Keep the budget" leaves it.
- **Each closing records what its decisions save a month**: every price change and ended installment is stored with its description and monthly amount (the price cancelled, the drop, the installment), whatever was chosen.
- **"Savings achieved" is a block in the Summary step of the closing, not a screen of its own**, and not a card on the subscriptions tab: the savings come from the closing's decisions, which are not all subscriptions, and the closing is where they can be checked. It reads the closings of earlier months (`_savings` in `month_close_service.py`): a decision taken when closing month M counts from M + 1 to the month being closed.
  - A cancelled subscription counts its price for each of those months in which its recurring series charged nothing, and is flagged "still charged in <month>" when it charged in the month being closed; then it leaves the monthly total.
  - A cheaper subscription counts its drop every month, whatever was chosen for the budget: the price went down either way.
  - An installment sent to savings counts its amount every month.
  - Kept subscriptions and installments left free count nothing. Cuts in variable spending (groceries, leisure) are not savings here: they cannot be told apart from chance, and the Deviations step shows them.
- The block shows the total saved since the first closing with a decision, what the decisions that held save a month and a year from now on, and each decision with its status. It is absent until an earlier closing recorded one.

## Consequences

- Closings saved before this change recorded no amounts and count nothing.
- A subscription detected only from card charges, with no recurring series, has no price-change events and so never appears in either list.
- A cancelled subscription is checked by its recurring series' linked transactions; a charge the series did not catch does not flag it.
