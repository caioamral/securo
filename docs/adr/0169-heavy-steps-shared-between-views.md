# 0169. Heavy steps shared between views

- Status: Accepted
- Date: 2026-12-14
- Builds on: [0098](0098-heavy-views-kept-until-the-data-changes.md)

## Context

The view cache (ADR 0098) keeps a route's answer under its exact question. Opening another card, another bill or another category of the budget report is a new question, so each one worked out again what the screen's other questions had already worked out: every card's twelve months of bills, or the report of seven months of every category read only to pick one line. On a small host that made each click wait as long as the first load. The background pass also worked out up to 30 views in the API process right after any save, competing with the person who had just saved.

## Decision

- `view_cache.shared_result(name, workspace_id, args, producer)` keeps the result of a heavy step in the process, under a key with the code version, the data version, the workspace, the shared-workspace binding, the day, the timezone and `args`. It follows the same invalidation as a view's answer (any commit that changes data replaces the data version), holds at most 48 entries for 15 minutes, hands out a copy, and calls `producer` directly with the cache off or Redis down.
- It is only for a step that depends on the workspace and its arguments, never on who reads it.
- The background pass works out at most 8 views (was 30) and waits while a person is waiting on a view.

- Also shared: the card subscriptions and habits (`detect_card_recurring`) and the month's items of Income × Consumption (`_items`), which the cash plan, free to spend, the month close and Debts all read after one change.

## Consequences

- A screen that opens many parts of the same data (cards, bills, categories, debts, analysis) pays for the heavy part once per data change.
- The memory is the process's own; with several API processes each keeps its copy.
- A new heavy step that serves several views uses `shared_result` instead of a second `@cached_view`.

## Enforced by

`backend/tests/test_view_cache.py` (`test_a_shared_step_is_worked_out_once_and_handed_out_as_a_copy`, `test_a_change_to_the_data_works_a_shared_step_out_again`, `test_a_shared_step_is_not_kept_with_the_cache_off`).
