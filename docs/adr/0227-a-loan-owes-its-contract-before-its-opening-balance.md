# 0227. Before its opening balance, a loan owes what its contract says

- Status: Accepted
- Date: 2026-12-24

## Context

A loan kept by hand starts with an opening balance: what is owed on the day it was added. On the days before, its ledger is empty and its balance reads zero. The property it pays for has its purchase and its values from years back, so the past net worth counted the house and not its debt, and fell by the whole debt on the day the loan was added. Today's net worth was right; its history and its twelve-month change were not.

## Decision

- **For a day before the opening balance, a loan with its whole contract owes what the schedule says for that day**, plus the difference between the opening balance and the schedule on the opening's day. That difference (an extra payment, an index) is kept on every earlier day, so there is no jump when the ledger begins.
- **Nothing is owed before the contract starts**, a month before the first installment. An installment counts from the day after it is due and a readjustment from its own day, as on the loan's screen.
- **It is worked out on read** (`loans_before_opening` in `backend/app/services/loan_history.py`). No transaction is created, so income, expense and the loan's own page do not change.
- **Only a net worth reads it**: the net worth report, and the dashboard's total for a past month. Balances that are walked on day by day (balance history, calendar) keep reading the ledger: the opening balance is still ahead of them, and the debt would count twice. Cash balances never included loans.
- **Left as they were**: a loan synced from a bank, one with a contract term missing, one with nothing owed at the opening, one added before its first installment was due, and one whose ledger has any row before the opening balance, since that ledger tells its own past.

## Alternatives considered

- **Dating the opening balance at the contract's start**, with one transaction per past installment. It would write years of rows the person never entered and move past reports.
- **Spreading the difference over the past.** Nobody knows when it arose, and a constant one is simple to explain.

## Consequences

- Past net worth falls by the debt that was missing, and its change over a period moves with it. Today's does not.
- An extra payment made before the loan was added lowers the debt on all earlier days, also those before it was made.
- A property whose value was first recorded recently still jumps on that day; older values can be entered by hand.
- One more query per read of a past net worth, only in a workspace with such a loan. The dashboard's current month asks nothing more.

## Enforced by

`backend/tests/test_loan_before_opening_balance.py` and `backend/tests/test_report_net_worth_balances_postgres.py`.
