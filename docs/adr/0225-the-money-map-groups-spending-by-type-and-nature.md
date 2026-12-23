# 0225. The Money Map groups spending by type and by nature

- Status: Accepted
- Date: 2026-12-23

## Context

The Money Map (ADR 0223) says which categories the money went to. Two other questions came up: how much of the spending could be cut, which the spending type answers (ADR 0119, 0124), and how much of it is already committed, which nothing on that screen answered. A subscription, an installment and a one-off purchase can all sit in the same category.

## Decision

- **One selector, three views**: category (the default), spending type and nature. Only the spending is regrouped; income and money that moved stay as they are, and no total changes.
- **Spending type** is the transaction's own when it has one, else its category's. What has none is a node named "Not set".
- **Nature** is what kind of commitment an expense is. Each expense is in one group, the first that fits:
  1. debt: a payment split into principal and interest, or linked to a bill that pays a loan account (ADR 0115);
  2. installment: a purchase in installments, as Income × Consumption reads them;
  3. subscription: a charge the card detection reads as one;
  4. recurring bill: a transaction linked to a registered recurring transaction;
  5. habit: a charge the card detection reads as one;
  6. one-off: the rest.
- **What the person said is no subscription or habit** (ADR 0210) falls to the next group that fits.
- **A group opens into its categories**, which add up to it, and each category into its rows. Those have no link to the transactions page, which cannot tell a category's subscriptions from the rest of it.
- **The detection looks one year back.** A period older than that is read as it was detected at the time, one year at a time, so a subscription since cancelled does not turn into a one-off.

## Alternatives considered

- **Let an expense count in several natures.** The nodes would add up to more than was spent.
- **Put the registered bill before the subscription.** A subscription registered as a bill would then leave the subscriptions, which is where the person looks for it.
- **Send the three views in one answer.** The detection would run for everyone who opens the map, to draw a view few of them ask for.

## Consequences

- A refund that is not matched to its purchase counts as a one-off, whatever the nature of what it returns.
- A charge paid from an account is a subscription only on a card: on an account it is a recurring bill when registered and a one-off when not.
- The MCP reads the views with `get_money_map`'s `group_by`.
