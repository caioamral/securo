# 0141. Exposure values what is being paid off in full

- Status: Accepted
- Date: 2026-12-13
- Builds on: [0133](0133-the-portfolio-read-as-a-whole.md), [0140](0140-contracts-being-paid-off-are-debt.md)

## Context

An asset being paid off under a contract (a property off-plan, a consortium quota, a fund's committed capital) is valued at what was paid, and what is left is listed on the Debts page, not taken off net worth (ADR 0140). That keeps net worth free of estimates, but the allocation's "All wealth" view then shows such a property at a fraction of its size: on real data, a property of about 575 thousand weighed 144 thousand there. The person asked to see the size of what they own without changing how it is stored.

Bills corrected by an index also pay more than the original contract total. The Debts page measured the share paid against that old total and overstated it (28.3% where paid over paid plus what is left was 25.0%).

## Decision

- **A third allocation view, `exposure`.** `build_allocation` returns `exposure`: all wealth, with each asset being paid off counted at its value plus what its contract still owes, in its own class and liquidity; `contracts_owed` is the part added. The Analysis tab offers it as a third choice, "Exposure", only when something is owed.
- **One balance, shared.** What a contract still owes is `asset_contribution_service.contract_balance`, which the Debts page also reads, so the two always agree. An invariant of the number check (`tests/qa_support/invariants.py`) holds it.
- **Not net worth.** The balance owed is not taken off: exposure is the size of what is owned, and says so on the screen. Net worth, the portfolio, all wealth, the targets (ADR 0135) and the monthly return do not change.
- **The share paid** is what was paid over the larger of the contract total and paid plus what is left. A contract whose bills pay more than its total, corrected by an index, has nothing "unscheduled", and the Analysis tab's table shows a dash there instead of a negative amount.

## Consequences

- MCP `get_portfolio_allocation` returns `exposure` and `contracts_owed`.
- The progress of a contract on the Debts page falls where its bills pay more than its total.
- Valuing such a property at its full price as an asset with a liability, a balance sheet in the classic sense, is still not done (ADR 0140); this view answers the question of size without it.
