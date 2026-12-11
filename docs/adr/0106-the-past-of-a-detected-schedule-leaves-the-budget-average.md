# 0106. The past of a detected schedule leaves the budget average

- Status: Accepted
- Date: 2026-12-11
- Extends: [0105](0105-budget-suggestions-count-registered-recurring-transactions.md)

## Context

ADR 0105 took out of the average only the payments linked to a registered recurring transaction (`recurring_transaction_id`). A recurring record that Securo detects (ADR 0077) is created starting at the next expected charge and its past charges are not linked, so for a few months the payments it was detected from stayed in the average while its schedule added the amount again: a R$ 700 bill read R$ 1.400.

## Decision

- **Payments that stand for a schedule leave the average with the linked ones.** For each schedule that adds to the month, an unlinked debit in the window counts as one of its payments when it is on the schedule's account, has its merchant key (`pattern_key` of the description, against the key of the record's description or its `detected_key`) and an amount in the detection's band (`AUTO_CREATE_AMOUNT_BAND`; any amount when the currencies differ), the test `matches_record` applies to a pattern. `budget_recurring_service.budget_recurring` returns them as `unlinked_ids`, and `get_budget_suggestions` takes them out together with the linked ones.
- **A schedule that adds nothing takes nothing out.** An ended or switched-off schedule, or one with no occurrence in the month, does not claim any payment, so what was spent stays in the average.
- **A payment is claimed once**: by the first schedule that matches it, and never again after the installments claimed it (ADR 0102).
- This replaces the sentence of ADR 0105 that a transaction which looks like the bill but is not linked stays in the average: now it leaves the average when its merchant, account and amount match a schedule that adds to the month.

## Consequences

- A same-merchant, same-account payment within the amount band of an active schedule is read as that bill even if a person never linked it. A payment far from the amount, on another account or of another merchant stays in the average.
- Once real payments are linked to the record, the two ways of claiming agree and a payment still counts once.

## Enforced by

`tests/test_budget_suggestions_recurring.py`: the past of a detected schedule not counted twice, a linked and an unlinked payment of one schedule each leaving once, only what stands for the schedule leaving, and a schedule that adds nothing taking nothing out.
