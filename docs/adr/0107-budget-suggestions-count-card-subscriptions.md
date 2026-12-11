# 0107. Budget suggestions count card subscriptions

- Status: Accepted
- Date: 2026-12-11
- Extends: [0105](0105-budget-suggestions-count-registered-recurring-transactions.md), [0106](0106-the-past-of-a-detected-schedule-leaves-the-budget-average.md)

## Context

ADR 0102 and 0105 took installments and registered recurring transactions out of the budget average and added what is due in the month. A subscription billed to a card that nobody registered (Netflix, a streaming plan) still weighed like ordinary spending: one that began last month was diluted over three, one that ended kept weighing. Securo already finds them (`card_recurring_service.detect_card_recurring`, used by the cash plan and the card bills), but it stores no link between a subscription and the transactions it was read from.

## Decision

- **The detection says which transactions it read.** Each item of `detect_card_recurring` carries `transaction_ids` (the rows of its band; a one-off purchase of the same brand is not among them). The field is internal: it is excluded from the API response.
- **A subscription is read by the budget only when it is billing now** (`is_active`), has a category (the last charge's) and a price in the viewer's currency. A stopped subscription stays in the average, as history.
- **Nothing is counted twice.** A subscription adds nothing, and takes nothing out of the average, when any transaction it was read from is already claimed by another source (an installment row, a transaction linked to a registered recurring transaction, or one found by `unlinked_ids` of ADR 0106), or when an active registered expense schedule on the same card has the same brand (`brand_key`), whether its payments are linked or not. The order of claims is installments, registered recurring transactions, card subscriptions.
- **What it claims leaves the average once, and its monthly price is added once**: `monthly_cost` of the item (the current price; the average of a bill that varies), always as card spending. `get_budget_suggestions` returns `subscriptions_amount`, `subscriptions_count` and `has_subscription_history`, and the page shows it in the composition of the suggestion.
- **Habits are never read here.** Frequent purchases of any amount (a bakery, rides) stay in the average.

## Consequences

- The subscription's whole price lands in the category of its last charge, even if older charges were filed under another category; their history leaves the category they were in.
- A subscription detected on a card with a registered schedule of the same brand adds nothing: the schedule stands for it, and the charges stay where they were (in the average, unless linked).
- The suggestion now runs the card detection, as the cash plan does.

## Enforced by

`tests/test_budget_suggestions_card_subscriptions.py`: a subscription counted once at its price, a new one not waiting for the average, a habit staying in the average, charges linked to a schedule of another name and a schedule of the same brand each keeping the subscription out, installments and subscriptions leaving once each, and a category-less subscription changing nothing.
