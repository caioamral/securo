# 0229. The net worth is broken down by class, a financed asset by the person's own part

- Status: Accepted
- Date: 2026-12-24

## Context

The net worth's composition was a two-ring donut with one slice per account, holding and debt. With thirty of them no slice could be read, and debts were drawn as slices of the same whole as what is owned. A financed house showed its full value, with its loan elsewhere in the ring, so it looked as if the whole house were the person's.

## Decision

- **The net worth report draws bars by class**: fixed income, stocks, funds, properties, being paid, cash and so on, largest first, then the debts, then the net worth. A click opens the items of a class. The other reports keep their donut.
- **An asset with a debt linked to it (`Account.secured_asset_id`) counts by the person's own part**, value less debt, and that debt is not repeated among the debts. What the debt has beyond the asset's value stays a debt.
- **The server says both**: each `ReportCompositionItem` of the net worth carries `kind` (the class its bar belongs to, `net_worth_kind` in `asset_classification.py`) and `offset`, the part a loan and its asset cancel out, the same on both. Any sum of `value - offset` closes on the net worth, at every point of the trend.
- **The totals at the top stay whole**: accounts, assets and liabilities are not netted.
- Percentages are of what is owned, after the loans; debts have none.

## Alternatives considered

- **Netting in the browser** from `secured_asset_id`. The assistant's `get_net_worth` would need the same rule written again.
- **A donut by class.** Debts still have no place in it, and lengths compare better than angles.

## Consequences

- No number changes: the same items, grouped and netted. No new query.
- A loan that is not linked to its asset still shows whole among the debts; the link is set in the loan's form.
- A property still shows its full value in Assets and in the Analysis tab.

## Enforced by

`backend/tests/test_net_worth_by_kind.py` and `frontend/src/components/net-worth-breakdown.test.tsx`.
