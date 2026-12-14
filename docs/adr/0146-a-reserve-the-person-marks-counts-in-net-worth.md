# 0146. A provider reserve the person marks counts in net worth, and nowhere else

- Status: Superseded by [0151](0151-a-provider-reserve-is-an-asset.md)
- Date: 2026-12-14
- Amends: ADR 0022

## Context

ADR 0022 keeps a provider's reserves (Mercado Pago cofrinhos, earmarked funds) out of every total, because Pluggy does not say whether `balance` already includes them and a reserve can be a judicial hold or a scheduled Pix. It asked for evidence and a new decision before any inclusion.

The evidence now exists for one institution: Mercado Pago's `balance` of R$ 2.404,66 does not include its cofrinhos, which total R$ 74.851,30. The person's net worth was missing about R$ 75 mil, while only R$ 7 mil of CDB showed as an investment.

A reserve is not always savings, so the rule cannot be "count them all", and it is not always cash either, so it cannot join the available balance.

## Decision

Each reserve has a switch, `counts_in_net_worth`, off by default and never set by a sync. The person turns it on from the account screen, or an assistant proposes it with `propose_set_reserved_balance_net_worth`.

A marked reserve on an open account counts in net worth for today and later, in the primary currency:

- the dashboard's `total_balance_primary` and `projected_balance`, with the amount apart as `reserved_counted_primary` and its line in the net worth tooltip;
- the net worth report, as an item of the accounts group (`_net_worth_at`).

It never enters an account's balance, the cash balance, the available balance, free to spend, the cash plan or the forecast. An earlier month has no stored amount to carry, so a past date does not count it.

- **Storage**: `account_reserved_balances.counts_in_net_worth`, migration 182.
- **Service**: the `reserved_balance_service` module (removed by ADR 0151).
- **Route**: `PATCH /api/accounts/{account_id}/reserved-balances/{reserved_id}`, behind the write gate.
- **MCP**: `id` and `counts_in_net_worth` of each reserve in `list_accounts`; `propose_set_reserved_balance_net_worth`, several at once.

## Consequences

- With no reserve marked, no number moves.
- The allocation analysis of the Assets page does not yet count marked reserves; that follows in its own change.
- The past is not rebuilt: net worth history shows the reserve only from the day it is marked.
