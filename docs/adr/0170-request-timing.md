# 0170. Request timing

- Status: Accepted
- Date: 2026-12-15
- Builds on: [0016](0016-outbound-calls-and-no-telemetry.md)

## Context

The slow screens were measured only in a local harness (an in-memory database and generated data), where a database round trip costs almost nothing. On the real host the database is another service, so the number of statements counts as much as the work in Python, and nothing in the logs said how long a request took or how much of it was the database.

## Decision

- One setting, `REQUEST_TIMING_ENABLED`, off by default.
- With it on, every `/api` answer (except `/api/health`) carries a `Server-Timing` header with `total`, `db` and the number of statements, and the app logs one line per request: `timing GET /api/forecast/debts 200 1234ms db=800ms queries=38`.
- The line goes to the app's own log, where the other lines go. Nothing is sent anywhere else, so ADR 0016 holds: no telemetry.
- `db` is the time the statements took on the connection, summed; `queries` counts them.
- At start-up, with the same switch, the app logs one line with the cost of a bare `SELECT 1` on its connection to the database (`timing database round trip: first=… min=… median=… max=…`), run in the background so the start is not delayed. It tells whether the database is far from the app: a statement that costs tens of milliseconds there costs that much on every query of every request.

## Consequences

- A slow screen can be read in the browser's network panel, or in the host's logs, with the real database.
- The cost is one clock read per request and two per statement, which is why it is off unless asked for.
- The log line carries the path, not the query string, so no filter, amount or search text is written.

## Enforced by

`backend/tests/test_request_timing.py`.
