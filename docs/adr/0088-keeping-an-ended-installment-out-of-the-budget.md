# 0088. Keeping an ended installment's money takes it out of the budget, with no savings category

- Status: Accepted
- Date: 2026-12-10
- Supersedes, in part: [0086](0086-closing-the-month.md) (sending an ended installment to a savings category)

## Context

ADR 0086 let the month close send the money of an installment purchase that ended to savings: it left the budget of the category the installment fell on and was added to a savings category, on the accounts side. That category was one the person picked, guessed from names such as "poupança" or "savings". A person without one could still choose "Send to savings": with no category the choice was stored as "leave it free", changing no budget and counting nothing in the savings achieved (ADR 0087), with no sign that it had not happened. Choosing any other category to make it work put the money in a spending budget.

Saving is not spending either: a savings category in the budget looks under its budget every month, since moving money to a savings account is a transfer, not a charge on that category. Goals (the Goals module) do not fit yet: their monthly contribution is computed from the target and its date, not stored, so there is nothing a closing could raise.

## Decision

- **"Keep it" replaces "Send to savings"** for an ended installment. It takes the installment out of the next month's budget of the category it fell on, on the side where it was paid (the card, for installments on a card), the way "I'll cancel" does for a subscription. The money is no longer planned to be spent; nothing else receives it.
- **There is no savings category.** The month close no longer guesses one (`savings_category_id` leaves the response) and no longer asks for one. The installment decision stores the installment's own category.
- The savings achieved count a kept installment as ADR 0087 counted one sent to savings: its amount every month.

## Consequences

- Money kept this way shows in the savings rate, which is income less spending, and in the savings achieved; the budget does not show where it went.
- Nothing sets the money aside in Free to spend (ADR 0085), which does not subtract budgets. Doing so, or raising a goal's contribution, would need a later decision.
- An installment whose category has no budget next month changes no budget when kept; it still counts in the savings achieved.
- Closings saved before this change keep the savings category they recorded; their kept installments count as before.
