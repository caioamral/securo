# 0130. The share of what was left counts the loan principal on both sides

- Status: Accepted
- Date: 2026-12-13

## Context

ADR 0128 counts the principal of a split loan payment in "Saved this month" while the whole payment stays consumption. Consumption comes out of the net (income − consumption), so the principal is already out of what was left, and it is also in what was saved. The share shown under "Saved this month", `saved / net`, then passed 100% whenever the principal was bigger than what was left: 133% in the public demo, 240% for a person whose principal is 4,800 over a net of 2,000. The other parts of `saved` (transfers to savings, payments into assets) are not consumption, stay inside the net, and never caused it.

## Decision

- `share_of_net` is `saved / (net + into_loans)`: the principal is put back on the side of what was left, as it is already on the side of what was saved. With no principal the formula is the old one.
- The share is empty when `net + into_loans` is not positive.
- Consumption, the savings rate, the budget and the month close do not change (ADR 0128 keeps the payment as an expense, and moving the principal out of it is still a decision of its own).
- The text under the figure stays "of what was left"; the line below it names the principal that was counted.

## Consequences

- The share cannot pass 100% because of a loan: saved is at most what was left plus the principal.
- A month with a large principal and a negative net shows a share where it showed none.
- The savings rate (net over income) is still the rate before the principal; it is not the same number as the share.
