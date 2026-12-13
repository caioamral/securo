# 0128. The principal paid down on a loan counts as saved

- Status: Accepted
- Date: 2026-12-13

## Context

ADR 0122 shows in Income × Consumption what was set aside in the month: transfers to savings accounts, outflows under a category that counts as saved, and payments into assets. A loan installment paid from checking is consumption, in its category, and that stays right: the money left. But part of it, the principal, paid the debt down and raised what the person owns as much as a deposit into savings would have. ADR 0115 already splits a loan payment into principal and interest (`MortgagePaymentAllocation`), by hand, through the assistant or from the contract schedule when a recurring bill is tied to the loan. Until now the report did not read that split, so a person paying a mortgage saw nothing saved.

## Decision

- **The principal of a split payment counts in `saved`**: for each posted outflow from an account people spend from (the same accounts and filters as the rest of `saved`) with a principal and interest breakdown, the sum of its principal parts, in the month the payment counts in. It is shown apart as `into_loans`, as `into_assets` is.
- **Consumption does not change.** The whole installment stays consumption, in its category and spending type; only `saved` reads the principal, as it reads a payment into an asset without taking it out of what was spent elsewhere. Moving the principal out of consumption would change the savings rate, the budget and the month close, each of which reads the payment as an expense today: that would be a decision of its own.
- **Only what the person split is read.** A payment without a breakdown counts nothing, since nothing tells its principal; a breakdown with only interest counts nothing. A row already counted as saved by another rule (a payment into an asset) is counted once.
- **The principal entry on the loan's own ledger is not read**: it is on the loan account, not on an account people spend from, and the payment is what the person did.
- The assistant reads `into_loans` through `get_income_consumption`.

## Consequences

- A mortgage paid every month now shows in "Saved this month" with its principal, and the share of the net that was set aside grows by it.
- A loan paid without a breakdown shows nothing saved; the report cannot guess the principal. The schedule split of ADR 0115 fills it for a recurring bill tied to the loan.
- The public demo's car loan has two or three paid installments, split into principal and interest by its own schedule, so the line "includes R$ X of loan principal" shows there (`_Seeder.debts` in `demo_service.py`). The principal entries the breakdown posts on the loan are left out of the onboarding trail's uncategorized count (`onboarding_trail_service._counted`): the payment is what gets a category.

## Note on the number

This ADR was written as 0126 and its pull request's commit message (#153) still says "ADR 0126". Main took 0126 (Debts) and 0127 (loan correction index) first, so it was renumbered to 0128 before the merge. Every reference in the code and docs says 0128.
