# 0173. The planning screens read the person's own part

- Status: Accepted
- Date: 2026-12-15
- Supersedes in part: [0033](0033-reimbursement-allocations.md) (the planning screens did not apply the offsets)

## Context

Money passes through the person's accounts that is not theirs: a market run paid on the card and split with a partner, an expense advanced for the company, the Pix that pays it back. The dashboard and the reports already take the others' part off (`owner_split_offset_*`, `reimbursement_offset_parts`, ADR 0033), as totals per month and category. The planning screens (Income × Consumption, budget against actual, the month's closing) read row by row through `budget_report_service._done` and did not: a 100 purchase split 50/50 counted 100 there and 50 in the dashboard, and the Pix that paid someone back counted as income.

## Decision

- One place says how much of a row is the person's own: `app/services/own_share_service.py` (`my_share_fractions`). It reads the fractions the forecasts already use (`forecast_owner_share_fractions`: splits with people and reimbursement allocations) and adds what a settlement takes off a credit: a Pix of 800 with 600 registered as a person paying back is 25% income.
- The fraction is the row owner's, not the viewer's: these screens are kept per workspace (ADR 0169), so they cannot depend on who looks.
- Only the rows that can have anything to take off are asked about: `rows_with_others_share` reads, in four small queries, the ids of the workspace's transactions that have a split, a settlement or a reimbursement allocation, kept until the data changes (ADR 0169), and `_done` crosses its rows with that set in memory. The queries that follow carry only those ids, not every row read.
- `_done` applies it to every row it returns, so Income × Consumption, budget against actual, the opened category and the month's closing read the same own part. A row that is all someone else's is left out.
- `scoped(value, fraction, scope)` is the same arithmetic for a scope of `all`, `mine` or `others`, ready for the reports' filter (not exposed yet).
- The cash plan and Free to spend keep the whole amounts: the money that leaves the account is the total, not the person's part. That is a later step.

## Consequences

- The three screens agree with the dashboard on a purchase split with a person: 100 with half to Shay counts 50 in each.
- Income × Consumption and the budget's income side fall by what people paid back, and a credit counted as income only for the part that is not a payback.
- Rows with no split, settlement or allocation are untouched.

## Enforced by

`backend/tests/test_my_share_planning.py`, `backend/tests/test_mcp_planning_tools.py`, and the invariant "a purchase split with a person: dashboard, budget and consumption read the same part" in `backend/tests/qa_support/invariants.py`, with its case in the `edge` scenario.
