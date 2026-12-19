# 0198. "Still missing" is the account of the period's last month

- Status: Accepted
- Date: 2026-12-19
- Builds on: [0177](0177-settlements-with-people-in-budget-vs-actual.md)

## Context

ADR 0177 defined `still_missing` of a person with a pay day as everything they owed through the last window of the period less everything they had paid by its end, with no starting date. Next to it the block shows, for the month chosen, what was expected and what was received. With one month on the screen the person reads "expected 3,056.42, received 2,784.64" and expects the difference, 271.78, but the screen said 1,099.05: the rest was older, and it also took into account a payment the user had made to the person in the other direction. The number did not follow the month filter, and it could not be read from what the table shows.

## Decision

For a person with a pay day, `still_missing` is the account of the **last month the screen shows**: what was expected in it less what they paid in it, never below zero. With "Month" it is that month's difference; with several months it is the closing month's, and the earlier months are read in their own columns.

- In a month whose pay day is still ahead, the expected amount is the cash plan's projection (ADR 0176), which already carries what was left unpaid before, so the older months are not added on top.
- A person with **no pay day** keeps what they owe now, since they have nothing expected.
- The settlements read are the ones to the user dated in the months shown. A payment made to the person, in the other direction, no longer enters the number.

## Consequences

- The number follows the month filter and can be recomputed from the two columns beside it.
- An old debt no longer shows in "still missing". It stays in the person's balance (`get_group_balances`, the People page) and in the cash plan, which carries the unpaid windows into the next pay day.
- A month paid in full reads "Up to date" even with older months unpaid; reading older months means moving the selector back.
- Changes a number on the screen and in `get_budget_report`; checked with `qa_snapshot.py` before and after (ADR 0116).
