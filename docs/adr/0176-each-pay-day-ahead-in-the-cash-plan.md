# 0176. Each pay day ahead, in the cash plan

- Status: Accepted
- Date: 2026-12-15

Adjusts ADR 0175: the plan no longer projects a person's payment once.

## Context

ADR 0175 put what a person owes you on the next day they pay and stopped there ("what they will owe then depends on purchases that do not exist yet"). For someone who pays every month for installments on your card, that left the months after the first looking as if the money would never come, although those installments already exist as rows dated ahead, each one split with the person.

## Decision

- A person with a `pays_on_day` pays on that day **every month** up to the plan's horizon (`person_receivable_service.pay_dates`). On each pay day they owe what was dated **between their previous cutoff and this one** (`owed_until`, ADR 0175), less what they already paid.
- What was already paid goes to the **oldest window first** (`due_by_window`): the balance after window k is its splits so far less every payment, and a window owes what that balance grew by; an overpayment carries into the next windows. A negative balance is never an income.
- A purchase not registered yet is not projected, so the amounts shrink as the installments run out; they come back when new purchases are registered.
- `balance_service.compute_balances` takes `split_windows` (the sorted cutoff dates per member, replacing `split_cutoffs`) and returns, per member and currency, what the splits add up to in each window and what was settled. The splits are read once, whatever the horizon, so the queries stay flat (pinned in `tests/test_person_receivables.py`).
- `receivables(..., horizon_end)` returns one row per person per pay day; without a horizon it returns the next one only, as before. "Livre para gastar" reads the current month of the plan and is unchanged.
- The plan marks the events from people (`CashPlanEvent.from_person`) and each month carries `from_people`, the part of its inflow that comes from them; the month row shows "inclui R$ … de pessoas". In the opened month the people come as one block, "A receber de pessoas", with its total and a sheet line per person (`CashPlanSheetLine.kind` `person`, no longer a `dated` line named after them as in ADR 0175), after the other lines of what is still to come in.
- A person with no day stays out, as in ADR 0175.
- The assistant: `get_cash_plan` describes the monthly projection, its months carry `from_people`, and `propose_set_person_schedule` sets `pays_on_day` and `charges_until_day` (the two selects of the People page, through `group_service.update_member`); its chat card runs the tool again with `apply=true` (ADR 0161).

## Consequences

- The plan shows, month by month, what the installments already registered will bring, without a budget line for it.
- The first month does not change; the months after it gain the amounts that were left out.
- A payment registered for a later month than the oldest window still lowers the oldest first; that is the rule, not a match between a Pix and its purchases.
