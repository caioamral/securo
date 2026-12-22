# 0217. A person can owe by the card bill instead of by a fixed day

- Status: Accepted
- Date: 2026-12-22
- Amends: ADR 0175

## Context

ADR 0175 gives each person one optional closing day (`charges_until_day`): on their pay day they owe what was dated up to the last such day. Cards close on different days, a bank may close a bill earlier than the card says, and the person can move a purchase "from here on" to the next bill. A fixed day follows none of that, so the money expected in the cash plan lands a month early.

## Decision

- A person has a second cutoff, `group_members.charges_by_card_bill` (migration 199), off by default. It and `charges_until_day` exclude each other; choosing one clears the other.
- With it on, a row on a credit card that has closing and due days is owed on the first pay day on or after the close of the bill it sits on: `close_date_for_bill(effective_date, statement_close_day)`. `effective_date` already carries the bank's bill and `effective_bill_date`, so moving a purchase to the next bill moves the pay day too. Each purchase follows its own card.
- Every other row (account, Pix, card with no cycle) is owed by its date.
- An installment with no row yet is owed by the close of the bill the cash plan projects it on.
- The rule lives in `balance_service.compute_balances(by_card_bill=...)`, so the cash plan and the "Settlements with people" block of the budget report cannot disagree.

## Consequences

- Nobody's numbers change until the option is chosen on the People page.
- A purchase of today on a card is not expected until its bill closes, which may be a month after what "the day they pay" would show.
- Changing a card's closing day moves the pay days of what is already on it.
- The splits query joins the account; no new query.
