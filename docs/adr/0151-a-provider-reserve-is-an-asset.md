# 0151. A provider reserve is an asset, kept by the sync

- Status: Accepted
- Date: 2026-12-14
- Supersedes: [0146](0146-a-reserve-the-person-marks-counts-in-net-worth.md)
- Amends: [0022](0022-provider-reserved-balances.md)

## Context

A bank's reserves (Mercado Pago cofrinhos) were kept out of every total (ADR 0022). ADR 0146 let the person switch each one into net worth, and nowhere else. The person's view is simpler: a cofrinho is money they have, so it is an asset. It has to be in the Assets list, in its total and chart, in net worth and in the allocation, and a switch that has to be found and turned on hides it.

## Decision

- **Each reserve is an asset.** The holdings sync turns every reserve of the connection's open accounts into a holding (`_reserve_holdings` in `connection_service.py`), keyed by the account and the provider's identification (`reserve:{account}:{identification}:{currency}`) and valued at the amount the bank reports at each sync, in the bank's wallet beside its other holdings. It is a fixed income with no rate, so it classifies as liquid post-fixed fixed income (`rf_pos`).
- **A reserve that empties, or that the bank stops reporting, is archived** like a redeemed investment; its history stays.
- **Nothing else changes about the account.** The reserve is still not part of the account's balance, the cash balance, free to spend or the cash plan (ADR 0022). Those read the bank's balance, which does not include it.
- **The switch goes.** Net worth, the allocation analysis and the Assets totals read the asset, so the separate sum of ADR 0146 (`reserved_counted_primary`, `reserved_counted`, the net worth report's reserve lines, `PATCH /api/accounts/{account_id}/reserved-balances/{reserved_id}`, the MCP tool `propose_set_reserved_balance_net_worth`) is removed, or the reserve would count twice. Migration 183 drops `counts_in_net_worth`. A person who does not want a reserve archives its asset.
- **MCP**: `list_accounts` keeps the reserves under each account, and says they are also assets; `list_assets` returns them.

## Consequences

- Net worth and the Assets total rise by the reserves not marked before; the marked ones keep counting, now through the asset. Nothing is counted twice.
- A reserve becomes an asset on the next sync, so the existing ones appear after it.
- The value history of a reserve starts the day its asset is created: only today's amount was stored before (ADR 0146).
