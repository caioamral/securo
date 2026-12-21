# 0127. A loan declares its correction index, and the schedule does not compute it

- Status: Superseded by the contract readjustments of the original project (`loan_readjustments`, migration 197): the index is no longer read or written, and the column is kept only so the stored values are not lost
- Date: 2026-12-13
- Builds on: [0115](0115-a-recurring-transaction-can-pay-a-loan.md), [0126](0126-debts-in-one-view.md)

## Context

Many Brazilian financing contracts correct the balance by an index every month: TR on most housing loans, IPCA, INCC during construction, IGP-M on older contracts. The loan schedule (`loan_schedule.build_schedule`) is computed from the rate alone, so on such a contract the real balance sits above the schedule and the gap grows month after month. The loan card on the account page then read the gap as "behind the contract", in red, and its projected payoff in red as well, though every payment was made. The lender's statement already wins over the ledger (`account_service.adjust_loan_balance`): the problem is only how the gap is read.

## Decision

- **A loan declares its index.** `Account.loan_index` (migration 178): `tr`, `ipca`, `incc`, `igpm`, `other`, or empty. It is one more contract term (`LOAN_TERM_FIELDS`): set in the account form under the contract terms, through `propose_create_loan_account` and `propose_update_loan_account`, cleared with the type.
- **The index is not computed.** The schedule, `ahead_by`, the projected payoff and the interest still to pay stay as they were. Future index values are unknown (TR has been near zero for years, IPCA moves), and a guess would put a made-up number on every screen.
- **It changes how the gap reads.** `get_loan_schedule` returns `index` and `index_correction`, the part of the debt above the schedule (`max(0, -ahead_by)`), on an indexed contract only. The loan card shows "R$ X of TR correction" in neutral instead of "behind the contract" in red. A payment really missing on an indexed contract reads as correction too; the person who declared the index knows which it is, and the lender's statement still corrects the balance.
- **The Debts screen says what its interest leaves out.** A debt row carries `index`, and next to the interest still to pay the page says it is without the index still to come: the projection starts from the real balance, which already holds the correction so far, not the correction ahead.

## Consequences

- No number moves: only fields are added to the schedule, the account and the debt rows.
- On an indexed loan the interest still to pay and the payoff date are lower bounds; the page says so instead of estimating the index.
- `get_loan_schedule` tells an assistant that a negative `ahead_by` on an indexed contract is the correction.
