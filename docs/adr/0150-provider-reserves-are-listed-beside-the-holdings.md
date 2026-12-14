# 0150. Provider reserves are listed beside the holdings, and are still not assets

- Status: Accepted
- Date: 2026-12-14
- Builds on: [0022](0022-provider-reserved-balances.md), [0146](0146-a-reserve-the-person-marks-counts-in-net-worth.md)

## Context

A bank's reserves (Mercado Pago cofrinhos) are kept apart from every total (ADR 0022) and the person can mark each one to count in net worth (ADR 0146). Both the list and the switch lived only on the account screen, so someone looking at Assets for their cofrinhos found nothing and had no hint where they were.

## Decision

The Holdings view of the Assets page shows a read-only card, "Reserved balances", above the holdings: each open account that has reserves, with each reserve's name and amount in its own currency, and for people who can write the same switch as the account screen (`PATCH /api/accounts/{account_id}/reserved-balances/{reserved_id}`, ADR 0146).

- A reserve is not an asset: it is not a row of the holdings list, it has no wallet, price or performance, and it is not added to the page's totals or chart.
- Nothing about what counts changes. The switch still decides alone whether a reserve counts in net worth and in the Analysis allocation; it is off by default.
- The card reads `reserved_balances` from the accounts list the page already loads. No new route, table or setting, so no migration, access token scope, demo rule or MCP tool is needed: `list_accounts` already returns each reserve with its `id` and switch.

## Consequences

- With no reserves, the card is absent and the page is unchanged.
- No number moves.
