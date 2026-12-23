# 0221. A reserve move is dated by the balance that shows it

- Status: Accepted
- Date: 2026-12-23
- Amends: [0202](0202-a-reserve-is-measured-by-the-rows-that-name-it.md)

## Context

A bank reserve (a Mercado Pago cofrinho) takes the account rows that name it as its money in and out (ADR 0202). Each row was a flow on its own day, and one dated on or before the reserve's first balance was taken to be in that balance already.

The bank's balance of a day is read at some hour, before or after that day's moves. When the first balance was read before a withdrawal of the same day, the withdrawal was left out and the drop showed on the next balance with nothing to explain it: a reserve of 60,000 with 10,000 taken out read as a loss of about 17%, and the whole portfolio's month with it. The same happens on any later day: a deposit the balance shows a day late reads as a loss and then a gain.

## Decision

- **A move lands on the balance that shows it.** `reserve_linked_flows` in `portfolio_performance_service.py` looks, from the first balance on, for a change that a reserve's yield cannot explain (`_RESERVE_MAX_DAILY_YIELD`, 0.1% a day) and that the waiting moves, in order, add up to. Those moves become flows on that balance's day. The day's moves are matched one by one, so a balance read between two of them holds the first and shows the second later.
- **It waits a week at most** (`_SHOWN_WITHIN`, the wait a trade already has). A move nothing shows by then lands on its own day, or on the first balance after it, as before.
- **A move of the first balance's day that no later balance shows was in that balance**, and is left out. One from an earlier day always was.
- **A move the latest balances have not shown yet is left out until they do.** Counting it before the balance moves would read as a gain or a loss for a day or two.
- Only bank reserves change. A holding valued at what was paid into it (`valuation_method` "contributions") keeps the old rule, and so does any other holding with linked payments.

## Consequences

- A withdrawal or deposit on the day the reserve first appears is no longer a loss or a gain, on the Performance and Analysis tabs, in the MCP tools and in the risk figures (the false drop was the portfolio's largest drawdown).
- Nothing stored changes: the flows are worked out on reading. Balances, net worth and what went into each reserve are the same.
- It costs no query: the balances were already loaded for the reserve.
- A move the bank shows more than a week late, or together with another nobody linked, still reads on its own day.

## Enforced by

`backend/tests/test_portfolio_performance_service.py` (`test_a_reserve_move_lands_on_the_balance_that_shows_it`), `backend/tests/test_reserve_contributions.py` and the reserve "Viagem" of the `edge` world in `backend/tests/qa_support/scenarios.py`, whose return `qa_snapshot.py` now reads (`assets.performance`).
