# 0105. Budget suggestions count registered recurring transactions

- Status: Accepted
- Date: 2026-12-11
- Extends: [0102](0102-budget-suggestions-count-scheduled-installments.md)

## Context

ADR 0102 took installments out of a suggestion's average and counted them from their schedule. A recurring bill (rent, a plan) had the same flaw: its past payments sat in the average, so a bill that ended kept weighing, and one that began took months to show. The risk of doing the same for a recurring bill is counting it twice, or not at all, if the payments taken from the average and the amount added from the schedule do not match.

## Decision

- **A payment is taken out of the average once, and its bill is counted once.** The rows linked to a registered recurring transaction (`Transaction.recurring_transaction_id`) leave the window's total, by category, with the window's own filters and only the debits. A row already taken out as an installment (ADR 0102) is not taken out again. What the schedule puts in the month is added in their place.
- **Only what is registered counts.** A transaction that looks like the bill but is not linked stays in the average. Recurring transactions that Securo detected and registered (ADR 0077) count like those a person made.
- **The schedule alone says what is due.** `budget_recurring_service.budget_recurring` lists, per category, the occurrences of every active debit schedule that fall in the month (`get_occurrences_in_range`, so a yearly bill appears only in its month), at the schedule's amount converted to the viewer's currency. A transaction already generated for the month is never added: the schedule is the only source of the month's amount.
- **Ended or switched-off schedules add nothing**, and their past payments still leave the average, so a bill that stopped stops weighing.
- **The card follows the account.** A schedule on a credit card account counts in `recurring_card_amount`; creating budgets from the suggestions sends the card part of installments and recurring transactions together.
- **The screen shows the parts.** The suggestion reads `R$ 500 = R$ 250 in installments + R$ 150 recurring + R$ 100 average`, in the dialog and on the budgets page.
- **Out of scope, as before:** subscriptions Securo only detects on a card, which have no link to their rows, and the Budget vs. actual report. A schedule with no category, an income schedule, or an amount with no stored rate adds nothing.

## Consequences

- `suggested_amount` is `installments_amount + recurring_amount + variable_amount`; the new fields are `recurring_amount`, `recurring_card_amount`, `recurring_count`, `has_recurring_history`.
- A bill paid by a row nobody linked to its schedule is counted twice unless the row is recognised as the bill: once in the average, once from the schedule. Linking (or the bill's automatic matching, which already links real transactions to their bill) is what keeps it right. A row is recognised by its description **or its payee** (a bank prints "Pagamento de conta ROCHA IMOVEIS" for a bill whose schedule is named after the payee), with a company form ("S.A.", "LTDA") not telling two names apart, and always within the amount band. A payment the bank files under another payee name (a renamed company) is still not recognised until it is linked.
- A saved "repeats every month" budget fixes the month's amounts, as in ADR 0102.

## Enforced by

`tests/test_budget_suggestions_recurring.py`: a bill counted once from its schedule, a look-alike row left in the average, an ended or switched-off schedule, a yearly bill in its month only, the occurrence already generated for the month not added twice, the card part and income left out, and a payment that is also an installment taken out once. `src/pages/budgets.test.tsx` for the composition and the card part.
