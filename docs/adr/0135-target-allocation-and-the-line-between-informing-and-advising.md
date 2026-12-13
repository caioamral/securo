# 0135. A target allocation by asset class, and the line between informing and advising

- Status: Accepted
- Date: 2026-12-13

## Context

The Analysis tab (ADR 0133) says what the portfolio is made of. A person who decided to keep, say, 40% on the CDI, 30% on inflation and 30% in stocks has no way to see how far today is from that decision, and drift is how a plan is lost: one class grows, another is never topped up. Comparable apps answer with a target and a deviation. Some go further and suggest what to buy; that is advice, which the app does not give.

## Decision

- **A target per asset class, kept per workspace**: table `allocation_targets` (migration 180, model `backend/app/models/allocation_target.py`), one row per class with `target_pct`, unique by workspace and class. The rows of a workspace add up to exactly 100, or there are none. A target names a portfolio class (ADR 0133): not `real_estate`, `vehicle` or `in_payment`, which are wealth but not money to reallocate.
- **Set as a whole**: `PUT /api/assets/analysis/targets` replaces every target at once, behind the write gate; an empty list drops them. `GET` returns the targets and the deviation. `backend/app/services/allocation_target_service.py` (`validate`, `set_targets`, `deviation`).
- **The deviation is arithmetic on the person's own plan**: for each class with a target or a holding, today's share of the portfolio (from `build_allocation`), the target (0 for a class held with no target), the difference in percentage points and in money (positive is above the target). A class more than 5 percentage points away is out of plan, shown with an icon and a label, not color alone. The tolerance is fixed for now; making it a setting is a later decision.
- **Facts, not advice.** The screen and the assistant say which classes are off and by how much in money. They never name a product, an issuer or a trade, and the assistant sets targets only by proposal (`propose_set_allocation_targets` in `backend/mcp_server/tools/portfolio_proposals.py`) with the split the person asked for. `get_portfolio_allocation` returns the deviation as `plan`.
- **Backed up and restored** with the workspace, like the custom benchmarks.
- **No demo rows**: the demo starts with no targets and a visitor can set them, which is the point of the block.

## Consequences

- No existing value changes; the deviation reads the allocation the tab already shows.
- A class with a target and nothing held reads as fully below it, so a plan that names a class not yet bought is honest about it.

## Enforced by

`backend/tests/test_allocation_targets.py` (deviation, a class with no target, refused targets, the routes and the viewer's 403), `backend/tests/test_mcp_allocation_target_tools.py`, `backend/tests/test_backup_money_tables.py` (every workspace table backed up or excluded), `backend/tests/test_schema_matches_migrations_postgres.py`, `frontend/src/components/allocation-targets.test.tsx`.
