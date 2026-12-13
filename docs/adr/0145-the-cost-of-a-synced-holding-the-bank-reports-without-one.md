# 0145. The cost of a synced holding the bank reports without one

- Status: Accepted
- Date: 2026-12-13
- Builds on: [0132](0132-what-a-holding-is-derived-and-overridden.md), [0144](0144-the-monthly-return-starts-at-the-first-reported-value.md)

## Context

A bank connection reports some holdings with their units and today's value but no purchase price or date. Stocks moved from another broker are the usual case: on real data, six stocks moved from one broker to another in 2026 came through the connection with no cost, so none of them had a gain, and the provider's trades import brought nothing back for them. The person knows the average price from the old broker or from the B3 statement.

The asset form already saves a purchase price and date on any holding that is not priced by the market, synced ones included, and the sync replaces those fields only when the provider sends a value. The assistant could not do the same: its asset proposals refuse synced holdings, because most of what a connection reports is the connection's to change.

## Decision

- **`holding_cost_service`** sets a synced holding's total cost and the date it refers to, through `asset_service.update_asset`, the path the form uses. It refuses where something else owns the cost: a manual asset (its own proposals edit it), a market-priced holding or one with trades in its ledger (the trades set the cost), and a holding whose connection reports a cost (the sync's purchase-date value is there, and the next sync would replace the edit).
- **MCP `propose_set_holding_cost`** takes up to 50 holdings at once, each with the total paid and the date, and previews each one's average price per unit and gain before anything is written.
- **No value is written at the purchase date.** The cost is a basis for the gain, not a valuation: the monthly return still starts at the first value the bank reported (ADR 0144), and nothing is made up between the two.
- A cost the provider starts reporting later replaces this one, as every synced field is the provider's when it speaks.

## Consequences

- Holdings moved from another broker show their gain once the person gives the cost, by hand on the form or through the assistant.
- Shares received as a bonus, which the statement lists without a cost, are left to the person: the cost given is the total they consider paid.
- Importing a broker's whole history (buys, sells, bonuses, conversions) into a synced holding stays out; it would compete with the connection's own trades.
