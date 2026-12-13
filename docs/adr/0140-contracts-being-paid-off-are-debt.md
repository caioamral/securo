# 0140. Contracts being paid off are debt

- Status: Accepted
- Date: 2026-12-13
- Builds on: [0126](0126-debts-in-one-view.md), [0091](0091-recurring-transactions-that-pay-into-an-asset.md), [0134](0134-commitments-against-the-liquid-reserve.md)

## Context

The Debts page (ADR 0126) read loans, revolving credit, overdraft and card installments. A property bought off-plan, a consortium quota or capital committed to a fund was left out: their installments are bills linked to the asset (ADR 0091), money put into it, so they were only on the Analysis tab's commitments against the liquid reserve (ADR 0134). On real data that hid most of what the person had signed to pay: two properties off-plan with about 770 thousand still to pay until 2035, three consortium quotas until 2042 and a fund call, against a single mortgage of 333 thousand on the Debts page. The person reads a contract they cannot walk away from as debt, interest or not.

## Decision

- **A third block, contracts.** `build_debt_overview` lists `contracts`, items of kind `contract`, apart from the blocks with and without interest.
- **What counts.** An asset not archived and not sold that has a contract total (`committed_amount`), or whose class is `in_payment` (a property off-plan, a consortium, or a class set by hand; `asset_classification.classify`). An asset with linked bills but no contract and another class, a monthly contribution the person can stop, is not debt. Nothing is named in the code: the person decides by the asset's contract total, its class and the bills linked to it.
- **What is owed.** From `asset_contribution_service.summary`, in the asset's currency, converted to the workspace's:
  - bills with an end: what they still pay plus the part of the contract no bill schedules yet (`unscheduled`, the positive `uncovered`; a contract below what the bills pay adds nothing);
  - a bill with no end, or none, and a contract total: the contract less what was paid;
  - a bill with no end and no contract total: listed with `balance_unknown`, at zero.
  `monthly_payment` is what its monthly bills pay, `next_payment` and `next_payment_date` the next payment of any bill (a yearly capital call too), `payoff_date` the last, `progress` what was paid over the contract (or over paid plus owed).
- **Totals.** `total_debt` is the block with interest plus the contracts (`total_contracts`); `grand_total` all three blocks. `monthly_cost` adds what the contracts' bills pay in the next 30 days (`due_next_30_days`), so a yearly call counts in the month it falls and not in every month; `income_share` and `debt_free_on` follow.
- **Net worth does not change.** Such an asset is valued at what was paid (the `contributions` valuation), so the amount still owed is not a liability there: taking it off again would count it twice. A property valued at its full price while unpaid would need the liability, and is left for when that case appears.
- **The Analysis tab keeps its commitments.** The same bills are read there against the liquid reserve, the cash side; the Debts page is the obligation. Both read the same summary, so the amounts agree.

## Consequences

- The MCP `get_debt_overview` returns `contracts` and `total_contracts`; its description says what counts.
- The demo's sample consortium (ADR 0134) appears on its Debts page, and its total owed and monthly cost rise with it.
- A consortium is debt from its first installment, before it is drawn; the person who sees it otherwise can drop the contract total and set another class.
- A bill corrected by an index (INCC, CUB) owes what its latest payment says times what is left (`follows_last_payment`, ADR 0112); the correction still to come is not projected.
