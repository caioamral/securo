# 0146. Money an asset paid back that no ticker names

- Status: Accepted
- Date: 2026-12-14
- Builds on: [0139](0139-payouts-read-from-the-account-they-were-paid-into.md), [0143](0143-the-return-of-each-illiquid-asset.md)

## Context

A consortium group pays its members when one of its quotas is drawn: a credit on the account, described in the bank's own words, with no ticker. The illiquid asset's return (ADR 0143) counted what was paid in and the asset's value, but nothing came back, so the card kept reading "not realized" and a return of zero however many quotas the group had drawn. The payouts read from the account (ADR 0139) need a ticker in the description, which these credits do not have.

On real data, the person holds half a quota in a group of 24 worth R$ 533,819.00 each, paid at R$ 750 a month. Each drawing pays back to them only their part, and the final return comes only at the end of the group's 24 drawings, so the useful facts while it runs are how many quotas were drawn, how much came back and the share they hold.

## Decision

- **The person marks the credit.** `asset_income_service.mark_received` links a credit of the workspace to the asset as an `asset_incomes` row of kind `distribution` and source `manual`. It must be money in, not a transfer, not linked into an asset as a payment (it would count twice), and not already another holding's payout. The transaction stays income; `unmark_received` takes the link off. `match` (ADR 0139) never touches a manual row.
- **The return counts it as money back**, as it counts every payout (ADR 0143): the asset becomes `partial`, and `distributions` says how many of its payouts were marked.
- **The group's size and the person's share are declared**, never computed: `Asset.group_quotas` (a whole number) and `Asset.held_quotas` (a fraction of one quota, 0.5 is half), migration 182. The card reads "1 of 24 quotas drawn · your share: 0.5 quota". What a drawing pays is what lands on the account: nothing is multiplied or split by the share.
- **Where.** Routes `GET /api/assets/{id}/received`, `GET .../received/candidates?search=`, `POST .../received` and `DELETE .../received/{transaction_id}` (the writes behind `current_writable_workspace`); the dialog `frontend/src/components/asset-received-dialog.tsx` on the illiquid card; the two fields in the asset form of a consortium; MCP `get_asset_received` and `propose_mark_asset_received`, and the two fields on `propose_create_asset`, `propose_update_asset` and `list_assets`.

## Consequences

- A group's drawings show up in the return when the person marks them; before that nothing changes.
- No automatic guess of which credit is a drawing: the description is the bank's and varies, so a wrong guess would put money in the return that is not there. The dialog searches the last two years' credits by text instead.
- The final return of the group still appears only when the money comes back; the card says what is known so far, not a forecast.
