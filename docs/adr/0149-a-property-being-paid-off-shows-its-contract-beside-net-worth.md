# 0149. A property being paid off shows its contract beside net worth, and is a property once paid

- Status: Accepted
- Date: 2026-12-14
- Builds on: [0090](0090-payments-linked-to-an-asset.md), [0140](0140-contracts-being-paid-off-are-debt.md), [0141](0141-exposure-values-what-is-being-paid-off-in-full.md)

## Context

Two properties sit side by side in Assets and are measured differently. A financed one (the Geminado) is a property valued at what it is worth, with a loan account secured on it: its debt has interest and comes from the contract schedule. A property bought off-plan from the builder (Reserva, White Tower) has no bank in it: it is a contract worth what was paid into it, owing the rest with no interest, and the rest is on the Debts page, not in net worth (ADR 0140). The mechanics differ, and they should: one has a loan with a rate, the other a purchase contract.

What the person saw was the result, not the mechanics. In "All wealth" the financed property weighs its full value and the off-plan ones a fraction (a property of about 575 thousand weighed 144 thousand, ADR 0141), with nothing on the screen saying why, and the dashboard's net worth gave no sign of the contracts. The off-plan class also never ended: a contract paid to the last installment stayed "in payment" until someone changed it by hand.

## Decision

- **The two kinds stay apart.** A financed property is a property with a loan account; one bought from the builder is a contract being paid, class "in payment". Nothing about how either is valued or owed changes.
- **A contract paid off becomes a property.** A property under construction whose contract total is reached by what was paid in (the purchase price plus the linked payments, less what came back) is classed `real_estate` (`asset_classification.contract_paid_off`). It reads only the asset's own fields, so classification stays free of queries. A class set by hand wins, as always (ADR 0132); a consortium quota is not a property and keeps its class.
- **The dashboard shows the contract beside net worth.** The summary carries `contracts_owed_primary`, what the contracts of the assets worth what was paid still owe (the balance Debts lists), and the net worth tooltip reads: at the full contract, assets are the assets plus that, contracts to pay that, the same net worth. Net worth does not change: the asset in full less the debt is what was paid.
- **The asset says what it is worth.** The contributions read returns `contract_owed` and `valued_by_payments`; the asset's panel says it is valued at what was paid, what is left on the contract and what it would be in full. The assistant's `get_asset_contributions` returns the same two fields.
- **A value typed by hand is taken as typed.** An asset with an open contract whose value was entered by hand is counted at that value and left out of `contracts_owed_primary`; its panel warns that the balance is not taken off, so if the value is the full price, net worth is above the real figure by that balance.

## Considered and not done

Taking the contract's balance off net worth automatically for an asset valued by hand with its contract open (the case ADR 0140 left for when it appeared). A value typed by hand may be what was paid or the full price, and the record cannot tell which. The number check (ADR 0116) showed it on the public demo: its consortium is valued by hand at what was paid, and the rule took 27 thousand off, 40% of its assets, counting the debt twice; the dashboard and the net worth report disagreed with each other as well. Until the record says what a typed value means, the person is told, not corrected.

## Consequences

- The dashboard's `contracts_owed_primary` is today's balance only, and only for the unfiltered workspace or the collection's wallets; a past month shows none.
- The contract balance now sits on the contributions read, so every route that returns it (link, unlink, bills) computes it: one more read of the same plan per call.
- A property off-plan paid off moves from "in payment" to "properties" in the allocation, the exposure view and the illiquid returns, and drops out of Debts (it owed nothing already). Its value, still the amount paid, is now the contract total.
- The balance sheet in the classic sense, every property at full price with its liability, is still not done; net worth would not change with it, only the totals of assets and debts.
