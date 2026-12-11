# 0099. View reads answered once per request

- Status: Accepted
- Date: 2026-12-11
- Extends: [0098](0098-heavy-views-kept-until-the-data-changes.md), [0008](0008-money-and-currencies.md)

## Context

ADR 0098 keeps a heavy view until the data changes, but the first visit after a change still works it out from scratch. Measured on a real workspace restored into Postgres, the slowest views spent most of their time in two places: hundreds of small queries that asked the same thing again (the exchange rate of one currency on one day, the budget of one category in one month, whether the workspace has members in another currency), and Python loops that compared every merchant name with every other one. They also loaded each transaction's raw payload from the bank, about 2.6 KB a row, that no view reads.

## Decision

- **Within one session, a read the views repeat is answered once** (`backend/app/core/session_memo.py`): a currency's rate series, the workspace's budgets, and the viewer-currency question are loaded once and looked up in memory. The memo lives in the session's `info`; it is forgotten on every flush, commit and rollback, and not used at all while the session holds changes it has not flushed, so a write in the same session is always seen. A session that is not a real SQLAlchemy session (a test's stand-in) takes the old path, one query at a time.
- **The answer is the same as the query's.** The in-memory lookups reproduce the SQL they replace: the rate on the date, else the latest before it, else the first after it; the budget of a month over the recurring one; a recurring budget only for a category that has one (a budget with no category never matched the SQL join and does not match here).
- **Pure functions are cached or made cheaper without changing their result**: `compute_effective_date` is memoized; similar merchant names are compared with `SequenceMatcher`'s cheap upper bounds first and the exact ratio only when those pass, with the same threshold; refunds are paired from a map by account and amount, keeping the first match in the same order; medians come from a sorted list.
- **View-only reads leave the raw payload out** with `without_payload()` (`backend/app/services/_query_filters.py`), which defers `Transaction.raw_data` with `raiseload`: code that reads it in those paths fails loudly instead of loading it silently. Paths that write (moving a purchase to the next bill, rules, imports, matching) keep loading it.

## Consequences

- On the measured workspace the slowest views took about half the time (income × consumption 913 ms to 448 ms, card bills 586 ms to 217 ms, card subscriptions 483 ms to 125 ms) with a quarter of the queries, and every view's answer was byte for byte the same as before.
- A new read that the views repeat can use `session_memo.memo(session, name)` the same way; a function that writes the data it memoizes must call `session_memo.forget(session)` (as `_upsert_rates` does), although a flush already forgets it.

## Enforced by

`backend/tests/test_view_performance.py`: each rewritten function against a copy of the old one on random inputs (similar merchant names, refund pairs, amount bands, resolved budgets, effective dates, rate lookups); a rate stored or a budget added in the same session is seen at once; the memo is forgotten on flush and commit and skipped with pending changes. The view tests (`tests/test_cash_plan.py`, `tests/test_card_bills.py`, `tests/test_income_consumption.py`, `tests/test_budget_report.py` and the rest) check the numbers.
