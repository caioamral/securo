# 0184. One balance per person on the People page

- Status: Accepted
- Date: 2026-12-15

Adds to ADR 0175 (what people owe you) and ADR 0177 (settlements with people).

## Context

A person's balance is kept per currency, because a row is split in its own currency. A person who paid you in reais for a trip lined in dollars shows as "you owe R$ 11.011,88" and "they owe US$ 699,20", two sides of the same payment, and the card said you owe and they owe at once.

## Decision

- The People page shows one amount per person: the sum of `amount_in_default_currency` of their lines, in the group's currency. The per-currency amounts stay under it as small text. The two totals on top add each person's net, not each line.
- "Paguei" / "Recebi" on a person with several currencies settles the net in full: one settlement per currency line, each clearing its line (the amount field is fixed), none creating a transaction. A person with one currency keeps the editable amount.
- The balances API and the MCP `get_group_balances` are unchanged: they still return the lines, so a partial settlement in one currency stays possible through the API.

## Consequences

- The card no longer says that you owe and are owed at once. The net uses the day's rate of the conversion the API already makes, so it moves with the rate while a foreign-currency line stays open.
- Settling clears the currency lines, not a rate-converted partial amount: settling less than the net needs the API or the MCP.
