# 0180. Whose part Debts reads

- Status: Accepted
- Date: 2026-12-15

Builds on ADR 0126 (Debts), ADR 0178 and ADR 0179 (whose part a screen reads).

## Context

Someone who pays installments on a card for a partner or a company owes the bank the whole purchase, but part of it is someone else's. They need to see which installments are whose, and the totals to say what is theirs.

## Decision

- Debts takes `scope`: `all` (default, what is owed), `mine` or `others` (`GET /api/forecast/debts?scope=`, `scope` in the response, MCP `get_debt_overview`). The control is the same component as ADR 0178, above the blocks.
- Only the installment purchases split with people have an owner. Loans, cards, overdrafts and contracts are the person's own: they stay in `all` and `mine`, and `others` shows none of them. A card's balance is the bank's whole, so it is not split.
- An installment purchase split with people carries `mine_balance`, `others_balance` and `others` (the names), each of the whole purchase whatever the scope, and the row says "yours X · Shay Y". Its `balance`, `monthly_payment` and share of `monthly_cost_parts` are the part the scope reads. The top totals (`total_commitments`, `grand_total`, `monthly_cost`, the cost parts, the end date) follow the scope.
- **`income_share` always reads the person's own part of the cost**, whatever the scope: it is "what my debts cost against what I earn" (ADR 0173 already reads the income by the person's part). With nothing split it does not change; with a split purchase it no longer counts the others' part of the installment against the person's income.
- The own fraction of a purchase comes from the split of its latest installment (`own_share_service.fractions_for_ids`, only for the rows that are split, `others_by_transaction` for the names): a few queries however many debts there are, the same for every scope.

## Consequences

- With the default scope nothing changes, except `income_share` for someone who splits installments with people, which now counts only their own part.
- The assistant sees the same parts the screen shows.
