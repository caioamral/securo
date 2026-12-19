# 0201. The settlements block shows what you paid a person

- Status: Accepted
- Date: 2026-12-19
- Builds on: [0177](0177-settlements-with-people-in-budget-vs-actual.md), [0199](0199-still-missing-is-the-last-months-account.md)

## Context

The "Settlements with people" block of Budget vs. actual (ADR 0177) showed only one direction: what each person paid back to the user (`received`). A payment the user made to a person, such as repaying what the person had paid on the user's behalf, appeared nowhere in the block. Since ADR 0199 it also no longer enters `still_missing`, so the block gave no sign of it at all. The payment's own transaction has source `settlement` and stays out of the spending reports, so it was not shown in any line either.

## Decision

Each month of a person gets `paid`: what the user paid that person in the month, converted to the report's currency at the date of each payment, in the same read as `received` (one query for both directions). A month still ahead has `paid` null, like `received`.

- The screen adds a "Paid by you" column in the one-month view, only when someone was paid in the period, and a "you paid X" line under the month in the several-month view.
- A person paid by the user and with nothing else in the period is still listed.
- `paid` is information only: it does not change `expected`, `received` or `still_missing`.
- `get_budget_report` returns `paid` in each month, with its description updated.

## Consequences

- Both directions of the money with a person are readable in one block, month by month.
- No existing number changes; the new field is added to each month. Checked with `qa_snapshot.py` before and after (ADR 0116).
- A payment made to a person who owed nothing is an advance: the balance then has the person owing the user (`still_missing` for a person with no pay day), as `get_group_balances` already says.
