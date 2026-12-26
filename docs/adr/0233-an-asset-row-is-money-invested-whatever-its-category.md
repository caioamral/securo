# 0233. A row linked to an asset is money invested or withdrawn, whatever its category

- Status: Accepted
- Date: 2026-12-26

## Context

The Money Map (ADR 0223) left out a row linked to an asset when its category was a move between own accounts. A bank reserve filled by a category that counts as saved and emptied by one that does not showed every deposit and no withdrawal, and the surplus read far below what really happened. Income × Consumption counts the linked asset whatever the category (ADR 0090), so the two screens disagreed on what was set aside.

## Decision

On the accounts Income × Consumption reads (checking, wallet, card), a row linked to an asset is money invested (out) or withdrawn (in), whatever its category, in the Map and in what the month still expects. An ignored category stays out. On a savings account a transfer category still wins: that screen does not read those rows, and the two legs of one move, both linked, would cancel each other.

## Alternatives considered

- **File each withdrawal under a category that counts as saved.** It fixes the rows one at a time and breaks again on the next one.

## Consequences

- The Map's withdrawals and surplus rise in months with such rows, past months included.
- A row linked to an asset in a category with its directions apart moves from that category's name to the invested or withdrawn node. The surplus does not change for it.
