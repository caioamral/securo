# 0223. The Money Map reads what Income × Consumption reads

- Status: Accepted (amended by 0233)
- Date: 2026-12-23

## Context

The Money Map drew the composition of the income and expenses report, made for the dashboard's bars. Three things came of it:

- Rows projected until the end of the month entered the drawing and not the result above it, so the two did not add up.
- Moves between the person's own accounts, and money applied and redeemed by the bank on the same day, were drawn as money invested and withdrawn.
- Only eight categories a side have a node. The rest fell into "Other", which nothing could open.

Its spending also differed from that of Income × Consumption, the screen beside it, for no reason a person could see.

## Decision

- **Its own read.** `GET /api/reports/money-map` (`money_map_service.build_money_map`) answers with the nodes and the totals they add up to. The income and expenses report stays as it was, for the dashboard, the MCP and the agents.
- **Income and expenses are those of Income × Consumption** (ADR 0082, 0125, 0173): a card purchase on its day, each installment in its month, the person's own part, no bill payment. What has no category, which that screen leaves out of its lists, is a node of its own here.
- **Only what already happened.** A projection comes back to this screen as something told apart from it, not mixed in.
- **Result = income less expenses. Surplus = result plus what came back less what was set aside.** Investing is no spending, so it is not in the result.
- **Money that moved is told by its category.** A category that counts as saved, or a row linked to an asset, is money invested (out) or withdrawn (in). A category with its directions apart (money lent, a company refund) keeps its own name on the side of each row. Every other transfer is a move between the person's own accounts and is left out.
- **A round trip is on neither side**: money invested and withdrawn on the same day in the same amount, matched one to one. The screen says how much there was. A withdrawal with no such pair is drawn.
- **Every node opens.** A category opens the rows that make it, which add up to the node (`GET /api/reports/money-map/transactions`); "Other categories" opens the categories in it. Money invested, and money withdrawn, is one node each.
- **More back than spent.** A flow has no negative width, so a category whose refunds passed its purchases is drawn on the other side and named as reversed. The expenses total stays net of it.

## Alternatives considered

- **Fix the income and expenses report instead.** The dashboard, the MCP and the agents read it, and each fix would have moved their numbers.
- **Pair a redemption with an application within a few days.** Automatic applications are redeemed the same day; a longer window would hide real withdrawals.
- **Open a node on the transactions page.** That page lists whole rows by their date, so a split purchase or an installment would not add up to the node. It is linked from the panel instead.

## Consequences

- The Map's income and expenses are those of Income × Consumption plus what has no category, and can differ from the dashboard's, as that screen's do. The Map no longer follows the credit card accounting mode.
- A company refund kept in a transfer category with directions apart counts in the surplus, under its own name, and not in the result.
- The MCP reads the same thing with `get_money_map`.
