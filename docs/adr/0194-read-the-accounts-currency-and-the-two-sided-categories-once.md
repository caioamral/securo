# 0194. Read an account's currency and the two-sided categories once per request

- Status: Accepted
- Date: 2026-12-17
- Builds on: [0099](0099-view-reads-answered-once-per-request.md), [0107](0107-category-with-separate-directions.md)

## Context

The statements a request ran again and again (ADR 0192, measured in production) showed two repeats that cost most of a heavy view's round trips:

- `recurring_detector_service.amount_in_currency` loaded the account (with its reserved balances and connection links) for every foreign-currency row it converted. The session's identity map lets go of an account between two asks, so each ask was three statements with the same parameter: 44 times in Budget vs. actual (179 statements), 56 in a category opened (233), 38 in Income × Consumption (151).
- The categories that keep money in and out apart (ADR 0107) were read again by the cash plan (24), the cash flow (14), the budget report, Income × Consumption and free to spend.

The account's summary, which the account page asks once per bill (about ten questions, 20 statements each), was not kept at all.

## Decision

- `_account_currency` (recurring detector) and `budget_service.separate_direction_ids` read once per session through `session_memo`, forgotten on any flush, commit or rollback (ADR 0099); the budget report and Income × Consumption use the second.
- `GET /api/accounts/{id}/summary` takes `@cached_view(remember=False)`: its dates vary without bound, so it is never remembered for the background pass.
- Out of scope, by measurement: the statements that run once per account or per asset (about 9 and 8 of 140 to 180 per screen).

## Consequences

- A heavy view makes dozens of statements fewer and holds its database connection for less time; answers are the same (`qa_snapshot` on `demo` and `edge`: no differences).
- A second visit to an account is answered from the kept view until the data changes.

## Enforced by

`backend/tests/test_view_performance.py`, `backend/tests/test_view_cache.py`.
