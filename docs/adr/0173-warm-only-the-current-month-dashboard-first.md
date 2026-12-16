# 0173. Warm only the current month, the dashboard first

- Status: Accepted
- Date: 2026-12-16
- Builds on: [0171](0171-warm-the-recent-views-after-a-deploy.md)

## Context

The background pass works out the most recent views (8 after a change, 24 after a start). A recent view is whatever a person opened last, so a past month looked at once, or a report over an old period, took a place from the screens opened every day. The dashboard, the first screen after signing in, was warmed only if it happened to be among the last opened.

## Decision

- A remembered question is worked out ahead of time only when it is about the current month or no month: a `month` or `primary_month` it names is the current one, and an `end_date` or `to_date` it names is not before the month's start (`_is_current`). A question about an older month stays remembered and is answered when someone asks.
- The dashboard's views (`app.api.dashboard.*`) come first in the pass, then the rest by recency. The limits of 8 and 24 do not change.

## Consequences

- The dashboard of the current month is ready after a deploy or a change, before other screens.
- Browsing past months no longer spends the background pass.
- A screen opened only for a past month opens cold, as before.

## Enforced by

`backend/tests/test_view_cache.py`.
