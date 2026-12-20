# 0205. A card subscription that changed its name can be joined with the new one

- Status: Accepted
- Date: 2026-12-20
- Builds on: [0203](0203-card-habits-joined-by-hand.md), [0148](0148-an-imported-line-and-a-stepped-price-do-not-end-a-card-subscription.md)

## Context

A subscription is found by the name the bank prints on the card. When the seller changes that name (a new company, a new gateway), the old name stops charging and a new one starts: the screen shows one subscription stopped and another started, although it is the same plan. The months of the old name are lost to the new one and the old one looks cancelled. Only the person knows the two names are the same plan, so nothing is joined automatically (as in 0203).

## Decision

- The table of 0203, `card_recurring_merges`, gets a `kind` column (`habit`, the default, or `subscription`); the unique key is now workspace + kind + brand. Migration 194.
- A habit join (0203) still happens after the detection. A subscription join happens **before** it: the charges of the old brand are moved under the new brand, then the detection runs as usual. So the plan keeps its months, its count and first date, its current price (the new name's) and is active as long as the new name charges; the old name is no longer listed as stopped. The target lists what it took in `merged` (`brand`, `name`) and puts the name it is charged under now first in `merchant_names`.
- `PUT /api/forecast/card-recurring/merge` takes an optional `kind` (default `habit`); same write gate, scopes and demo decision as before. A blank `into_brand`, or equal to `brand`, undoes it.
- Screen: on a stopped subscription, "Join with…" lists the active ones; the target shows "Includes: NAME ×" to separate it again.
- Assistant: `propose_merge_card_subscriptions` (subscription, into; into empty undoes it) previews the plan's occurrences, first date and costs, warns when both names are still charging, and applies only when the person confirms, with its chat card.

## Consequences

- The plan's monthly and annual cost are those of the new name, not a sum: joining two names of one plan does not double it. Joining two plans that both still charge is possible; the preview warns about it.
- The old charges leave the "variable spending" average of the budget suggestions, because they now belong to a subscription already counted as fixed (the Assinaturas suggestion drops by the old name's share; checked with `qa_snapshot.py`, ADR 0116).
- The merges stay out of the backup, like in 0203: the detection finds the names again.
