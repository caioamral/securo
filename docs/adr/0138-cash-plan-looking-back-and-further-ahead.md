# 0138. The cash plan looks back and further ahead, without storing anything

- Status: Accepted; the history is no longer warmed ([0219](0219-the-cash-screen-is-the-only-projection.md))
- Date: 2026-12-13

## Context

The Cash screen looked six to twelve months ahead and only at the month under way behind it. Someone who follows it month by month wants to come back and see how a month went, and to look two or three years ahead for a plan (a wedding paid in April, a postponed annual installment). Both reads cost more data, and the instinct is to save a history of balances. A saved history is one more thing to keep right: it goes stale when a past transaction is edited, and it has to be backfilled.

## Decision

- **Nothing is stored.** The past is read from the movements the accounts already hold, on demand: `GET /api/forecast/cash-plan/history?months=N` (1 to 36, the current month not counted) in `app/services/cash_plan_history_service.py`. The balance of each day comes from one grouped query per liquid account for the whole window (`account_service.get_account_balance_history`), ending on today's balance as the month so far does; the movements are read once for the whole window and cut by month by `cash_plan_service._month_so_far`, the same read of the month under way, so a card's spending shows when its bill is paid and a move between one's own accounts is neither in nor out. Editing a past row changes the past at once.
- **The future reaches 36 months** (`GET /api/forecast/cash-plan?months=` up to 36). Months far out are planned by budget, recurring records and installments, like the near ones.
- **Both reads go through the view cache** (ADR 0098), which keeps the answer until a row changes, and the screen asks for the past only when the person picks it. The screen opens on the month under way and six months ahead, as before; the monthly view adds "Past" (none, 6, 12, 24 months) and "Ahead" (6, 12, 24, 36), keeps the previous answer while the next loads, and shows a skeleton for the past. The day view always reads the default six.
- **The assistant reads the same**: `get_cash_plan_history` (months back, without each month's lines) and `get_cash_plan_daily` (the balance of every day from `date_from` to `date_to`, at most 400 days, compact rows; the days before today are the accounts' own, the days after the plan's projection), and `get_cash_plan` takes up to 36 months.

## Consequences

- The cost is paid at read time. The history reads the movements once for the whole window, so the queries barely grow with the months (about 22 for 6 months back and 37 for 36, against 39 and 159 when each month read its own), and the cache serves the repeats.
- The history shows the accounts' real money, so it does not carry what the plan estimates (typical spending, budgets): a past month is "done", a coming one is "~".

## Enforced by

`backend/tests/test_cash_plan_history.py`, `backend/tests/test_mcp_planning_tools.py`, `frontend/src/components/reports/cash-plan.test.tsx`.
