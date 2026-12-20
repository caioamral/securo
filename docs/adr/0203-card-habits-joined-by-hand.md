# 0203. Card habits can be joined by hand

- Status: Accepted
- Date: 2026-12-19
- Builds on: [0148](0148-an-imported-line-and-a-stepped-price-do-not-end-a-card-subscription.md), [0016](0016-outbound-calls-and-no-telemetry.md)

## Context

A habit is a seller the person buys from more than three times a month on a card (`card_recurring_service`). The same seller often shows up under two names: two card machines, or two CNPJs, so the bank sends different descriptions. The brand key tells them apart and the Habits screen shows two habits whose cost is really one.

## Decision

The person joins habits by hand; nothing is joined automatically, because only the person knows two names are the same seller.

- A new table `card_recurring_merges` (workspace, `brand`, `into_brand`, unique per brand) keeps each join. Migration 193. It is left out of the backup like `display_names` (it only names how detected rows are read).
- Detection is unchanged. After it, each habit joined into another is dropped and the target is rebuilt from the rows of both, so cost, count, series, categories and trend sum them. The target lists what it includes in `merged`. Chains are followed, loops are ignored. Subscriptions are not joined here; see [0205](0205-renamed-card-subscriptions-joined-by-hand.md).
- `PUT /api/forecast/card-recurring/merge` (`brand`, `into_brand`; blank or equal to `brand` undoes it), behind the write gate.
- Screen: "Join with…" on a habit, and an "Includes: NAME ×" chip to separate it again.
- Assistant: `get_card_recurring` returns `merged`; `propose_merge_card_habits` (habit, into; into empty undoes it) previews the joined cost and applies only when the person confirms, with its chat card.

## Consequences

- A joined habit's cost is the sum of both; the other's row disappears from the list. Nothing else (reports, budgets, transactions) changes.
- Checked with `qa_snapshot.py` before and after (ADR 0116): only the habit joined in the fixed world changes, +128 per year, the sum of the other habit.
- When both habits have a purchase on the last date, the joined habit's `last_amount` is the one of the later row in the order of the rows.
