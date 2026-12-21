# 0208. Views can be left out of the background pass

- Status: Accepted
- Date: 2026-12-21

## Context

After every change to the data, and after every start, the background pass works out again the views opened lately (ADR 0098, 0171). On the Free plan of Supabase, where what the database sends back is what counts (ADR 0197), the cash plan and free to spend are the heaviest of them: each reads about 4,600 rows (1.9 MB) from the database to answer in 1 to 58 KB. Over 20 hours of 21 December they were worked out ahead of time in most of 28 passes, 7 to 11 MB each, for views that were opened on a few of those occasions.

## Decision

- A setting, `VIEW_CACHE_WARM_SKIP`, a comma-separated list of view names (`get_cash_plan,get_free_to_spend`). The pass leaves those out; they stay remembered, so they are kept again as soon as someone opens them, as any view is. Empty, the default, changes nothing (ADR 0004).
- The cost moves from "after every change" to "the first open after a change": that open takes the time of a cold read (20 to 25 s on the free plan, as an unwarmed view does today).
- Nothing is added to the app's outward calls (ADR 0016).

## Consequences

- With the two views of the cash plan left out, each pass saves their reads. The dashboard's own views are still worked out ahead of time, so the first screen after signing in opens at once.
- A person who opens the cash plan right after a change waits for it; the answer is then kept until the next change.
- A finer way, where a write that does not change what a view shows stops invalidating it, remains possible and would make this setting unnecessary.

## Enforced by

`backend/tests/test_view_cache.py` (`test_a_view_named_in_the_skip_setting_is_left_to_whoever_opens_it`, `test_by_default_every_recent_view_is_worked_out`).
