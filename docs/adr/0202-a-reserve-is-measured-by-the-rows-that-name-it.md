# 0202. A reserve is measured by the rows that name it

- Status: Accepted
- Date: 2026-12-19
- Amends: [0151](0151-a-provider-reserve-is-an-asset.md), [0090](0090-payments-linked-to-an-asset.md)

## Context

Each bank reserve (a Mercado Pago cofrinho) is an asset worth what the bank reports (ADR 0151), with no cost, so its gain is unknown: the Assets list shows no return for it, and the Analysis guesses its deposits from the balance (a rise of more than 0.1% in a day counts as one).

The account the reserve sits beside says what went in and out. Mercado Pago writes each move as a pair of rows of the same amount on the same day: one names the reserve ("Dinheiro reservado Casamento", a debit, is a deposit; "Dinheiro retirado Casamento", a credit, is a withdrawal) and the other mirrors it, usually without the name. The mirror sometimes carries the name too, on the other side ("Dinheiro reservado Casamento" as a credit), and is not the move. The categories of the pair are whatever the person or the rules gave them, often different on each side.

## Decision

- **The named row is a contribution to the reserve's asset** (ADR 0090). After each sync, `reserve_contribution_service.match` links, on the same account, a debit "<deposit prefix> <name>" and a credit "<withdrawal prefix> <name>" to the reserve of that exact name (accents, case and spacing aside). The mirror is left alone. A name two reserves of one account share links nothing. `contributed_amount` is then what went in less what came out, and the gain is the value less that.
- **Only Mercado Pago's wording is known.** The prefixes are kept per institution in `RESERVE_DESCRIPTION_PATTERNS`, looked up by the account's institution, else the account's own name, else the connection's institution: through an aggregator such as MeuPluggy the institution is the aggregator, and only the account's name ("Mercado Pago") says which bank wrote the rows. A reserve at another bank keeps no links and reads as before (no gain; the Analysis keeps its guess). To add a bank: read how its statement describes a move into and out of a reserve, add its entry to the map, and add a test with a real pair of rows.
- **A reserve can take a row linked by hand.** `check_linkable_asset` refuses a synced asset, whose value its connection keeps; a reserve is the exception, since the bank reports its value but not what went in. The person can so link the rows of a reserve renamed at the bank ("Salário Nov" no longer matches its old rows), which `match` does not.
- **A gain the history cannot explain is not shown.** A reserve opened before the account's first synced row has deposits nobody linked, and its gain reads inflated. `match` keeps, in the asset's metadata (`reserve_return_measured`), whether the gain fits between a loss of 0.5% and a gain of 2% a month since the first linked row, of what went in; past either, the asset reads with `return_unmeasured` true and no `gain_loss` or `total_invested`, and the list says "Return not measured".
- **The Analysis takes the linked rows as the reserve's flows.** A reserve with links no longer has its flows guessed from its balance. A linked row dated on or before the reserve's first valuation is already in that valuation (the bank's balance) and is not counted again.
- **The linked rows count as saved.** A row linked to an asset counts as money put away in Income × Consumption (ADR 0090), whatever its category: a deposit into a reserve is saved and a withdrawal subtracts. Income and expense do not change, since a linked row is a transfer for them.
- **A reserve's moves are not committed.** The cash plan and Free to spend count a row linked to an asset as committed to it (a consortium's installment). A reserve is money put away, like money moved to investments: a row linked to one is moved, in neither spending nor committed, whatever its category (`_reserve_asset_ids` in `cash_plan_service.py`).

## Consequences

- The Assets list shows each Mercado Pago reserve's gain and return after the next sync, or "Return not measured".
- Saved money in Income × Consumption moves to the months the reserves were filled or emptied.
- `match` costs a fixed handful of queries per sync (the reserves, their balances, one search per account whose bank has a pattern, one first date per reserve with links), plus one refresh per reserve it linked something to.
- MCP: `list_assets` returns `return_unmeasured` and explains a reserve's `contributed_amount`, `total_invested` and `gain_loss`; `get_portfolio_monthly_returns` says how a reserve's flows are read.
