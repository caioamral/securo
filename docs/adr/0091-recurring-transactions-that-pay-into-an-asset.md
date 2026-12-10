# 0091. A recurring transaction linked to an asset passes the link to its payments, and its occurrences to come are what is left to pay

- Status: Accepted
- Date: 2026-12-10

## Context

ADR 0090 lets a transaction be linked to the asset it pays into. A consortium, a property under construction or a fund's capital calls are usually also a recurring transaction: the person schedules the installments once, and the cash plan (ADR 0079) and Free to spend (ADR 0085) already read them. Linking each payment by hand repeats what the schedule already says, and the asset could not tell how much is left to pay, when the next installment falls or when the last one does.

A transaction reaches its recurring transaction from many places: generation, a sync's match, an import, a reconciliation and a link made by hand.

## Decision

- **A recurring transaction can be linked to an asset** (`recurring_transactions.asset_id`), from the asset (`POST /api/assets/{id}/recurring`, `DELETE /api/assets/{id}/recurring/{recurring_id}`). The same assets as in ADR 0090 take it.
- **Its payments follow it.** Linking the bill links the transactions it already paid that are not linked to an asset; unlinking it takes back the ones linked to this asset. A transaction tied to the bill later is linked to the asset as it is written, by one `before_flush` hook in `asset_contribution_service` (`_inherit_from_recurring`), so generation, sync, import, reconciliation and a link by hand need no code of their own. A payment already linked to an asset keeps that link, and the asset is recounted once the work commits, as a rule's link is.
- **What is left is the schedule's own dates.** For each active bill, the occurrences from its next one up to its end date, computed with `get_occurrences_in_range` as generation and the cash plan do, at the bill's amount in the asset's currency. A bill without an end date has no last occurrence: what is left is reported as unknown rather than guessed.
- **An optional contract total** (`assets.committed_amount`) is shown against what was paid (including what was paid before the links) and what is left; the difference is what the contract still owes without a scheduled installment.
- **Nothing else reads the schedule anew.** The cash plan and Free to spend keep reading the recurring transactions as they did; the link only changes how their payments are classified once they happen (ADR 0090).

## Consequences

- A person who already scheduled the installments links the bill once, and every payment, past and future, counts as paid into the asset and out of their expenses.
- A correction of the installment by an index (CUB, INCC) is still made on the recurring transaction's amount; what is left follows it.
- A transaction's link to an asset can now come from its bill without anyone choosing it for that row; unlinking the row by hand keeps it unlinked, since the hook only acts when the row gets its bill.
