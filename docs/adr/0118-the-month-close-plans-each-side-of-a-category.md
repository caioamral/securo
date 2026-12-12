# 0118. The month close plans each side of a category with money in and out apart

- Status: Accepted
- Date: 2026-12-12
- Supersedes in part: [0107](0107-category-with-separate-directions.md) (its consequence "does not take part in the month close")
- Extends: [0086](0086-closing-the-month.md)

## Context

ADR 0107 lets a category keep what came in and what went out apart, with a budget per side (`Budget.direction` `inflow` or `outflow`), and left such a category out of the month close, which read one budget per category (`resolved_budgets`, `auto` only). That was not a clean exclusion. The close listed no row for the category, so the person could not plan its next month there. A request that named it all the same wrote an `auto` budget no other screen reads: the budgets page, the budget report and the cash plan kept planning the old side's amount, while the close and the `budget-missing` notice saw the orphan. A month budgeted only on sides was also never offered for closing.

## Decision

- **A row per side.** `month_close_service.build_month_close` reads the budgets by side (`budget_service.resolved_budgets_by_side`). A category with `separate_directions` gets a row for each side budgeted in the month or the next one, each with its own budget and the actual of that direction from the budget report's line. Any other category keeps one row, `auto`. `MonthCloseBudgetRow.direction` names the side. Rows of the same category sit together, the side to pay first.
- **The close writes the side it is given.** `MonthCloseBudgetItem.direction` (`auto` by default) names the side. `close_month` checks it with `budget_service.check_direction` (a side only in a category that keeps them, `auto` only in one that does not), refuses the same category and side twice, and writes or updates that side's override for the next month. Nothing is written when one item is refused.
- **Pending by side.** `pending_month` counts a month budgeted only on sides.
- **The page** (`pages/month-close.tsx`) shows the side next to the name ("to pay", "to receive"), keys its plan by category and side, sends `direction`, and leaves money to receive out of the planned total.
- **The MCP** `get_month_close` returns `direction` on each row; `propose_close_month` takes `direction` per item and previews and applies that side.

## Consequences

- The next month's budget of such a category can be set when closing, as on the budgets page.
- An `auto` budget of a category that keeps sides apart, left from before the switch or by the old close, is not shown and is not touched by the close.
- `cash_plan_service`, `notification_service` (the next month without a budget) and `budget_service._build_budget_map` still read `auto` budgets only; this decision does not change them.

## Enforced by

`backend/tests/test_month_close.py` (a row per side; closing writes the side and updates it on a second close, with no `auto` row; a side the category does not keep, `auto` on a sided category and the same side twice are refused and nothing is written; a month budgeted only on sides is pending), `backend/tests/test_mcp_planning_proposals.py` (preview and apply by side, a request without a side refused), `frontend/src/pages/month-close.test.tsx` (two rows, the side sent).
