# 0230. The Money Map shows the people as nodes of their own

- Status: Accepted
- Date: 2026-12-24
- Changes: ADR 0178, which left the map out of the reports with a scope

## Context

The Money Map reads only the person's own part of what is split with someone (ADR 0223, 0173). Whoever pays on their card for a partner or a company cannot see in it the money that went out for them and came back. ADR 0178 left the map out because "mine", "everything" and "only others'" drawn over the same categories would confuse more than explain: a category would grow with the scope, and nobody could tell whose money the difference is.

## Decision

- **Two scopes, not three.** "Only mine" is the default and what the map already showed. "Everything" adds the people. "Only others'" is what the people's nodes already say.
- **The person's own side never changes.** In "everything" each category keeps the person's own part, and what is someone else's goes to a node with their name: `advanced` (paid for them) on the way out and `paid_back` (given back by them) on the way in. The two groups are in the result; `income` and `expenses` stay the person's own.
- **A split is what was paid for someone**, and a refund of a split purchase takes off it. **A settlement is what they gave back.** Only the settled part of a credit is theirs; the rest stays the person's income.
- **A linked reimbursement (ADR 0033) names no one**: the counterpart is a row and not a person, and it can be a shop. It is one node on each side, "Reimbursements".
- **The same name is the same person.** A group member belongs to one group, so someone in two groups has two members. They are read as one by name, ignoring case and spaces.
- **The forecast includes the people** (ADR 0228) where it is known: what a person pays on their day, which the cash plan already expects, and their part of the installments and subscriptions still to fall on the cards. The rest of a budget and the pace of the last months stay the person's own. With that, the bridge to Cash has no line for people: it is already in the map's result.
- `own_share_service.others_shares` says whose the others' part of a row is, next to the function that says how much it is.

## Alternatives considered

- **Whole rows in each category, as the other reports do in "everything".** It is the reading ADR 0178 refused for the map.
- **Net what was advanced with what was paid back in one node.** What is advanced in one month usually comes back in another, so the net would show a debt as spending and a payback as income.
- **Tell people apart by e-mail or linked account.** Most members have neither, and the same person would be drawn twice with the same name.

## Consequences

- Two different people with the same name in different groups are drawn as one.
- The two sides of a person need not match in a period; the opened node says so. Who owes what is still read in Splits.
- What someone paid in cash, or a settlement with no transaction linked to it, is not on the map: it did not go through an account.
- A credit in a category that moves money without being income (ADR 0107), such as a company's refund, keeps its own node even when it is settled.
