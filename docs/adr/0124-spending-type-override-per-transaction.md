# 0124. A transaction's own spending type over its category's

- Status: Accepted
- Date: 2026-12-13
- Amended by: [0125](0125-income-consumption-counts-installments-month-by-month.md) (each installment counts in its own month, in its own type)

## Context

ADR 0119 gives each category a spending type (fixed, essential variable, reducible, cuttable), and the analyses read it per category. Some categories mix spending of different kinds: Housing holds the rent, which is fixed, and a repair, which could have been smaller. Splitting the category in two works, but only when the exceptions come again and again. For a one-off, the person wants to mark that one transaction.

## Decision

- **An exception, not a second classification.** `Transaction.spending_type_override` (migration 177) takes the same four values; null means the transaction takes its category's type. The effective type is the transaction's, if any, else its category's. Nothing fills it in: sync, rules and imports never set it, and changing the category's type does not clear it.
- **It applies where the category's type does**: to money out that counts as consumption. On money in, ignored rows and transfer-like categories it is not read, and the dialog hides it.
- **A split row** (ADR 0017): the transaction's type, when set, applies to every part; without one each part takes its own category's type.
- **An installment purchase**: each installment is a row and carries its own type; an edit to every installment of the series copies it, as it does the category. While Income × Consumption counts a purchase whole on the day it was made (ADR 0082), it takes the first installment's type.
- **Income × Consumption reads it** (`backend/app/services/income_consumption_service.py`): the month by type, the essential cost, the cut potential, the months the accounts cover and the dashboard widget. The parts still add up to the month's consumption.
- **The budget does not.** Budget vs. actual and the suggestion with a cut (ADR 0123) stay by category, because a budget is a category's: moving the actual of one transaction to another type while its budget stays would make the subtotals by type incomparable. The month says how many of its transactions have a type of their own (`own_spending_types`), and the screen shows a note when there are any.
- Set in the transaction dialog, shown as a small mark in the transactions list, and through the assistant: `spending_type` on `propose_update_transaction`, an empty string going back to the category's; `list_transactions` returns it.

## Consequences

- The same month can show a different amount for a type in Income × Consumption and in Budget vs. actual when there are exceptions; the note in the budget says why.
- An exception is kept when the person later changes the category's type, so a reclassified category does not undo the choices made on its transactions.
