# 0195. Navigating the app asks less of the host

- Status: Accepted
- Date: 2026-12-17
- Builds on: [0098](0098-heavy-views-kept-until-the-data-changes.md), [0170](0170-request-timing.md), [0192](0192-list-the-statements-a-request-repeated.md)

## Context

A walk through the app on the single small host (5 connections, a fraction of a CPU) showed four ways a plain visit made everything slower:

- Opening a transaction that came from a sync clears its "new" marker (`PATCH /transactions/{id}/read`). That commit changed a row of `transactions`, so the data version was replaced and every kept answer was dropped: the dashboard recomputed cold for 10 s with waits of 11 to 16 s for a connection.
- The account page asked for one summary per bill, about ten requests at once, each holding a connection and running 20 statements.
- The budget page asked for six months of comparison at once, each about 29 statements, and the other requests waited for a connection (16 s).
- The cash plan, its history and the cash flow loaded each liquid account (with its reserved balances and connection links) one by one to read its balance history.

## Decision

- A commit that changes only `is_read` on a transaction no longer replaces the data version. It replaces a separate read version, which is part of the key only of the views that carry the marker (`shows_read_state`, today the transaction list). Reports and totals do not read it and stay kept.
- `GET /api/accounts/{id}/summaries?cycles=` answers the summaries of up to 12 windows in order, on one connection, with the account and the exchange rate read once. The account page asks for its bill strip with it. It is kept like the single summary (`@cached_view(remember=False)`).
- The budget page's history asks two months at a time (`mapWithLimit`).
- `account_service.get_accounts_by_id` loads the accounts of the cash plan and its history in one query; `get_account_balance_history` takes the account when it has it.
- With `REQUEST_TIMING_STATEMENTS`, a request also lists its three slowest statements of 250 ms or more (`timing slowest`, by shape, never by value), to tell a heavy statement from a busy host.

## Consequences

- Browsing no longer drops what is kept; only a real edit does. A synced row opened by the person shows its marker cleared in the list at once.
- The batch makes the same statements as the single summaries, so the gain is in connections held at once, not in statements.
- Two months at a time make the first open of the budget page take about as long as before, with the rest of the app no longer waiting for a connection.
- The budget comparison itself is not changed: the log of slowest statements says whether one of its statements is heavy.

## Enforced by

`backend/tests/test_view_cache.py`, `backend/tests/test_account_summaries_batch.py`, `backend/tests/test_request_timing.py`, `frontend/src/lib/concurrency.test.ts`, `frontend/src/pages/account-detail-cycle.test.tsx`.
