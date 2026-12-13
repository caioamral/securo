# 0122. Essential cost and money set aside in Income × Consumption

- Status: Accepted
- Date: 2026-12-13

## Context

ADR 0119 marks each category by how flexible its spending is. Income × Consumption (ADR 0082) says how much was consumed and what was left; with the types it can also say what essential living costs and what could be cut. Money moved to a savings pot or an investment is a transfer (`treat_as_transfer`): it rightly stays out of consumption, and so it disappears from the report, though it is what the person did with what was left.

## Decision

- **Each month's consumption by type** (`by_spending_type`): the same consumption the report already counts (a card purchase on the day it was made, an installment purchase whole on that day, refunds netted, ADR 0082), summed by the type of each part's category; a split row counts each part by its category (ADR 0017). Categories without a type go to `untyped`. The five always add up to the consumption, a rule checked by the number check's invariants (ADR 0116).
- **Essential cost** is fixed plus essential variable, **cut potential** reducible plus cuttable, each for the month shown and on average over the closed months before it (the comparison's window). Both and the untyped part are given as shares of the consumption; the report asks to classify when the untyped share is 10% or more.
- **Emergency months**: the money in the liquid accounts today (`liquid_and_card_balances`, as the cash plan reads it) over the average essential cost. A goal named as an emergency fund is not read: the balance is what is there.
- **Saved this month** is net money set aside, from the accounts people spend from (checking, wallet, card): (1) a transfer leg whose other side is a `savings` account (a withdrawal back subtracts); (2) an outflow under a transfer-like category with the new switch `counts_as_saved` (on by default for the default Investments category, by migration 176 where it is still transfer-like); (3) a payment into an asset (ADR 0090), also shown apart as `into_assets`. A row that fits more than one is counted once. A card bill paid, a cash withdrawal and the plain Transfers category are not saved. The switch is only offered and only read with `treat_as_transfer`: on a spending category the money is already consumption.
- **Nothing that was counted before changes**: consumption, income, net and savings rate stay as they were; saved is shown beside the net, with its share of it.
- **A dashboard widget**, "Essential cost of living", optional and off by default, reads the same report (same route and cache, no new route).
- The assistant gets the same fields through `get_income_consumption`, and `counts_as_saved` through `list_categories`, `propose_create_category` and `propose_update_category`.

## Consequences

- The essential cost is only as good as the classification; the untyped share and the link to the "Classify spending" screen say so on the screen.
- A savings account that is also spent from directly (a debit card on it) counts its transfers in as saved and its purchases as consumption, which is what happened.
- Budget vs. actual by type and budget suggestions that cut by type come next, in their own decision.
