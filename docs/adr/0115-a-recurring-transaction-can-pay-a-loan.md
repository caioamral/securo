# 0115. A recurring transaction can pay a loan

- Status: Accepted
- Date: 2026-12-12
- Extends: [0091](0091-recurring-transactions-that-pay-into-an-asset.md)

## Context

A loan's installment is paid from a checking account, usually as a recurring transaction. Each payment holds principal, which lowers the debt, and interest, which is a cost. The app keeps that split in a payment's loan breakdown (`MortgagePaymentAllocation`), typed in the transaction form or, since the MCP proposal `propose_split_loan_payments`, worked out from the loan's contract schedule on request. Either way it was done one payment at a time, by hand: every month the person, or the assistant, had to split the new installment, or the loan's debt and the interest paid drifted from the bank's.

The bill already knows which payments are installments: they are linked to it. What it did not know was which loan they pay.

## Decision

- **A recurring transaction may name the loan account it pays** (`loan_account_id` on `recurring_transactions`, null by default, set null when the loan is deleted). It must be an open loan account of the same workspace, in the bill's currency.
- **Its posted debits are split by the loan's schedule** (`mortgage_service.split_linked_payments`): the principal of the contract installment due nearest the payment's date, within 20 days; the rest is interest. It goes through `replace_allocations`, the same code as the form, so the rule on which principal lowers the debt now (only a payment after the loan's balance date, on a loan not connected to a bank) does not change.
- **When**: right after the bill is tied to a loan, for the payments it already has; then every hour (`app.tasks.loan_tasks.split_loan_payments`), for the ones that post later, such as a debit the bank scheduled ahead (ADR 0114) once it posts.
- **What is never touched**: a payment that already has a breakdown, typed or made before; a pending payment, until it posts; a payment the schedule cannot explain (no contract terms, no installment near its date, more principal than paid), which is left without a breakdown for the person to split.
- **Untying the bill** stops new splits and keeps the ones made.
- The bill's form offers the loan when the workspace has one; the MCP recurring proposals take `loan_account_id`, and `list_recurring_transactions` returns it.

This is a link, like a bill paying into an asset (ADR 0091), not a rule tied to one bank or one contract: any loan with its terms filled in is split this way.

## Consequences

- A financing paid by a recurring transaction keeps its debt and its interest paid in step with the schedule with no hand work.
- A payment that differs from the schedule's installment (a fee, an extra amortization) still takes the schedule's principal; the difference lands on interest. The person can correct it in the form, and the correction stays.
- One more hourly job; it reads only payments of bills tied to a loan and without a breakdown, and does nothing when there are none.

## Enforced by

`tests/test_recurring_loan_split.py`: tying a bill splits its posted payments by the schedule and leaves a typed breakdown and a pending payment alone, the hourly pass splitting the payment once it posts and not again, untying keeping the breakdowns, a payment the schedule cannot explain left alone, the loan refused when it is not an open loan in the bill's currency, the API taking and returning the loan, and the job splitting every workspace. `src/pages/recurring-form.test.tsx`: the form's loan select.
