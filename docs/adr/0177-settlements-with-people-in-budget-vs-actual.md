# 0177. Settlements with people, in Budget vs. actual

- Status: Accepted
- Date: 2026-12-15
- Changed by: [0198](0198-still-missing-is-the-last-months-account.md) (what "still missing" means)

Builds on ADR 0173 (the planning screens read the person's own part), ADR 0175 and ADR 0176 (what people owe you, in the cash plan).

## Context

Since ADR 0173 Budget vs. actual counts only the person's own part of a split purchase. What the other person owes, and whether they have paid, left the screen with it. Someone who pays on a card for a partner has to see, next to the budget, whether the account between them is up to date.

## Decision

- A block "Acertos com pessoas" at the end of Budget vs. actual (`components/reports/budget-report-settlements.tsx`), part of `GET /api/forecast/budget-report` as `settlements`. **No selector of its own**: it follows the one the screen has. With "Month" it shows that month; with "Last 6 months" the whole period; the month arrows move it with the rest.
- Per person of the people group, per month shown: `expected` (previsto), `received` (recebido) and, at the period's end, `still_missing`.
  - **Expected** is what the splits of the person's window add up to, with the same windows and cutoffs as ADR 0176 (`owed_until`): the window of a pay day runs from the previous cutoff to this one. It may differ from what was received, because payments are late or early.
  - **Received** is what was registered as paid back by them (the settlements to you, dated in the month, "Recebido de pessoa"). It is empty in a month still ahead.
  - **Still missing** is the account of the period's last month: expected in it less received in it, never below zero (ADR 0198; it first read everything owed through the last window less everything paid by its end).
  - In a month whose pay day is ahead, expected is what the cash plan projects for it (`due_by_window`, the oldest unpaid window first): what was left unpaid before is carried into it, so it can be larger than that window's splits.
  - A person with **no pay day** has nothing expected: they are listed "a receber, sem previsão" with what they still owe now, and what they paid back each month.
- One pass whatever the number of months (`person_settlement_service.build_settlements`): the splits are read once with the windows of all the months (`compute_balances(split_windows=...)`, window 0 being what came before the first month) and the settlements once, so the queries stay flat as the months grow (pinned in `tests/test_budget_report_settlements.py`). It is inside the report's `shared_result`, so it is kept per data version like the rest.
- The assistant: `get_budget_report` returns `settlements` and its description says what they are; read-only, so no chat card.

## Consequences

- The report counts only the person's own part (ADR 0173) and the block next to it says what the others owe and paid, with the same numbers as the cash plan.
- A person with nothing expected, received or missing in the period does not appear.
- Money in other currencies is converted at the rate of the pay day or of the settlement; one with no rate is left out of the block.
