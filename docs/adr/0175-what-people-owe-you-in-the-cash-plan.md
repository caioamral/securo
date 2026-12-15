# 0175. What people owe you, in the cash plan

- Status: Accepted
- Date: 2026-12-15

## Context

With the people you split with (ADR 0173, 0174) the balance of each person is known: what they owe you after the splits and the paybacks, the same number as "Saldo de X" in the "Recebido de pessoa" dialog. The cash plan and "Livre para gastar" kept the full amounts of the expenses and ignored that money: a partner who pays one Pix a month, on a fixed day, for everything put on the card, was invisible to the money ahead.

## Decision

- A person has two optional fields (migration 191, `group_members`), set on the People page: `pays_on_day` (1 to 31) and `charges_until_day` (1 to 31, the day their bill closes). Both are the person's to configure; nothing is required.
- `app/services/person_receivable_service.py` (`receivables`) reads the balance of each member of the people group (`balance_service.compute_balances`, one group) and keeps those who owe something, in the workspace currency (a currency with no rate is reported as unconverted, never guessed).
- A person with a day owes, on the next such day after today (a short month pays on its last day), the balance of **what was dated up to their cutoff**: the last `charges_until_day` before the pay day (a card that closes on the 30th, paid on the 5th: what was bought up to the 30th; the purchase of the 3rd waits for the next payment), or the pay day itself when no closing day is set. Installments of later months are separate rows dated ahead, so they are not owed yet. The payments already registered count whole. `balance_service.compute_balances` takes `split_cutoffs` (a date per member) for this; the People page and the "Recebido de pessoa" dialog keep showing the whole balance, installments ahead included. It is one dated income in the plan (`CashPlanEvent`, kind `income`), so it reaches the day-by-day balance, the month's inflow and sheet (a "dated" line named after the person), the cash flow report and, when it falls in the current month, `incoming` of "Livre para gastar" (beside the figure, never inside it, ADR 0085). 
- A person with no day (a company that pays when it pays) is **not projected**: `receivables_without_date` in the cash plan and `awaiting` in "Livre para gastar", listed apart and in no total.
- The plan puts a person's payment once, on the next day, and does not project it again in later months: what they will owe then depends on purchases that do not exist yet.
- The typical income taken from the last 90 days leaves out what a person with a day paid back (the part of a credit that settles their debt, `paid_back_by_dated_people`), or the next payment would be counted twice, once as the average and once on its day. A person with no day stays in the average, as any income with no date.
- Only a person who owes you counts: a negative balance (you owe them) is not an income.
- The assistant: `list_groups` members carry `pays_on_day`; the descriptions of `get_cash_plan` and `get_free_to_spend` say what the new fields mean. Setting the day is one field on a page, with no proposal tool for now.

## Consequences

- The cash plan's balance rises on the person's day by what they owe; once they pay (a "Recebi" or a rule, ADR 0174) the balance is zero and the next plan has nothing for them.
- A person who never pays on their day keeps being projected on the next one; the plan states what is owed, not a prediction of behavior.
- One extra lookup (the people group) per plan, kept by data version with the rest of the plan (ADR 0169); with a people group, a flat handful of queries that does not grow with the number of splits (pinned in `tests/test_person_receivables.py`).
