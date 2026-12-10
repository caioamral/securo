# 0090. A transaction linked to an asset is a payment into it, not spending

- Status: Accepted
- Date: 2026-12-10

## Context

Some assets are bought in parts, from an ordinary account: a consortium's monthly installments, the payments to a builder for a property under construction, a fund's capital calls. An asset was valued by hand, by a growth rule, or by a market quote, and nothing tied it to the transactions that paid for it. Those payments counted as expenses in the budget, in Budget vs. actual and in Income × Consumption, and the asset did not know how much had gone into it. The buy/sell ledger (`asset_transactions`) does not help: it records units and prices of a market holding and does not touch the accounts.

A category flagged `treat_as_transfer` already takes a row out of income and expense, but it says nothing about which asset the money went to.

## Decision

- **A transaction can be linked to an asset** (`transactions.asset_id`). A debit linked to an asset is a payment into it; a credit is money back from it (a distribution, a refund).
- **A linked row is a transfer for the reports.** It stays in its account's balance, and the single definitions in `_query_filters.py` (`is_transfer`, `is_not_transfer`, `counts_as_pnl`, `user_pnl_parts`) treat it as a transfer, so it leaves income and expense everywhere they are used. The calendar reads it the same way.
- **The asset sums its links.** `Asset.contributed_amount` caches what was paid in less what came back, in the asset's currency, and the asset's cost is its purchase price plus that amount, so the gain of a fund valued by hand is its value less what was paid in.
- **A new valuation, `contributions`**: the asset is worth what was paid into it. Its value history is written from the links: the purchase price on the purchase date (what was paid before the first linked row), then one point for each day the links move it. A value typed by hand on a day replaces the running total from that day on, so a revaluation holds and later payments add to it.
- **Only an asset the person values takes links**: not a market-priced, synced or ledger-kept holding, whose value comes from somewhere else and would count the money twice. A transfer leg, an opening balance and a loan's principal entry are never linked, and neither is a payment already split into a loan's principal and interest: that one belongs to the loan.
- **Links are made by hand or by a rule.** `POST /api/assets/{id}/contributions` and `DELETE /api/assets/{id}/contributions/{transaction_id}` link and unlink; the rule action `link_asset` links rows as they arrive, never moving a link already made. A rule links a row while an import or a sync is still writing it, so the asset is recounted by a task queued after that commit (`asset_tasks.refresh_asset_contributions`), as the recurring detection is (ADR 0077). Editing or deleting a linked row recounts its asset at once.

## Consequences

- A payment into a consortium or a property under construction no longer looks like spending in the budget or in the savings rate, and the asset shows what was paid into it.
- A row's reading as a transfer now also depends on `asset_id`. A row shared from another workspace (ADR 0043) is classified by its owner's categories through `securo_shared_classification`, which does not read `asset_id`; such a row keeps its owner's reading there.
- The value history of a `contributions` asset is derived: a value written by its links (`source = "contribution"`) is rewritten whenever the links change.
- A loan secured against a property still has its own breakdown of each payment into principal and interest (`mortgage_payments`), and the property's page can now create that loan by entering the amount still owed.
