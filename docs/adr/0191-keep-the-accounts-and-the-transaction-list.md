# 0191. Keep the accounts and the transaction list until the data changes

- Status: Accepted
- Date: 2026-12-17
- Builds on: [0098](0098-view-cache.md), [0189](0189-time-spent-getting-a-connection.md)

## Context

The logs of ADR 0189 showed the pool (3 + 2 connections) saturated on the first opening of the dashboard. Besides the forecast views, `GET /api/accounts` (17 statements, up to 4.7 s) and `GET /api/transactions` (17 to 20 statements, 3 to 5 s) held connections for seconds on every load, and neither was cached.

## Decision

- `GET /api/accounts` takes `@cached_view`. It returns the `AccountRead` models, so the kept JSON writes each amount exactly as the uncached answer does (`"1500.00"`, not a float).
- `GET /api/transactions` takes `@cached_view(skip=..., remember=False)`. A free-text search (`q`) is never kept, and its questions are not remembered for the background pass: the filters of a list vary without bound (ADR 0098).
- `cached_view` accepts `skip` (a function of the question that bypasses the cache) and `remember` (whether the question is filed for the warm-up).
- The data version invalidates both, as for every cached view.

## Consequences

- The second and later loads of the accounts and of a list page cost no connection until the data changes.
- The first load after a change still computes them; the transaction lists are not warmed.

## Enforced by

`backend/tests/test_view_cache.py`.
