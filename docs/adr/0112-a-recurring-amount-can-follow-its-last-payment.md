# 0112. A recurring amount can follow its last payment

- Status: Accepted
- Date: 2026-12-12
- Extends: [0091](0091-recurring-transactions-that-pay-into-an-asset.md)

## Context

Installments corrected by an index (CUB for a property under construction, INCC for a consortium, IPCA for a loan) change every month. A recurring transaction kept the amount it was created with, so the next occurrence, the cash plan, free to spend and what an asset still owes (ADR 0091) went on with a figure months old. Securo could compute the index, but that needs outside data (ADR 0016), and the correction a builder applies rarely matches the published index to the cent. The person already has the real figure: the last payment.

## Decision

- **A switch on the recurring transaction**: `follows_last_payment`, off by default. When on, the amount of the recurring transaction becomes the amount of its latest payment.
- **One place carries the figure**: a `before_flush` hook in `recurring_transaction_service` (`_follow_last_payment`). Generation, a sync's match, an import, a reconciliation and a person linking or correcting a payment each write the transaction; the hook reads it, so none of them has to know.
- **Only the latest payment up to today counts**: a payment dated after today, or one older than another payment already linked (an old row imported late), changes nothing. Correcting the amount of the latest payment moves the bill again.
- **Only a payment of the same bill**: same workspace, same currency and same type (a refund does not lower the installment); an opening balance is never a payment.
- **A bill split across categories cannot follow** (ADR 0017): its lines would have to be resized as well. Create and update refuse the combination.
- The converted amount (`amount_primary`) follows with the rate already stamped on the bill. No index is computed and no outside call is made.
- **What the hook leaves to the matcher** (2026-12-28, with [0238](0238-recurring-payee-and-followed-amount.md)): an ignored row, a charge still pending on or after its date (it counts when it posts; one the bank scheduled ahead counts at once, ADR 0114), a generated row being filled, a card purchase of a sync under way (it may turn out to be a mirror) and every charge of a bill with an expected payee. `recurring_match_service.follow_last_amount` decides those.

## Consequences

- An asset's remaining amount and next installment (ADR 0091), the cash plan and free to spend read the last real installment, not the one at the start of the contract.
- The figure lags one month behind the correction: the next occurrence is projected at the last amount paid.
- The MCP proposals for recurring transactions take the switch, and `list_recurring_transactions` returns it.

## Enforced by

`tests/test_recurring_follows_last_payment.py`: the latest payment moving the bill, an older one imported late not moving it, a correction moving it, linking an existing transaction moving it, future, other-currency and refund rows not moving it, the split refusal, an asset's remaining amount following, and the MCP setting and listing the switch.
