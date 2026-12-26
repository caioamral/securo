# 0210. "Not this" on card habits and subscriptions is kept on the server and stays listed

- Status: Accepted
- Date: 2026-12-21
- Amended by: [0235](0235-what-was-marked-not-this-is-out-of-the-number-history.md) (the number history leaves marked rows out)
- Builds on: [0203](0203-card-habits-joined-by-hand.md), [0205](0205-renamed-card-subscriptions-joined-by-hand.md)

## Context

The detection reads some runs of purchases as a habit or a subscription that are neither. "Not this" took the row out of the list and the totals, but kept the choice in the browser's `localStorage`, per workspace, as "a hint, not data". In practice the choice vanished in a private window, on another browser or device, or after clearing site data, and the person had to mark the same rows again. Once hidden, a row also left the screen unless a "show hidden" toggle was pressed, so the decision could not be read or undone at a glance.

## Decision

- A new table `card_recurring_hidden` (workspace, `key`, unique per key) keeps each mark. Migration 195. The key is the one the detection gives the item, so habits and subscriptions share the table (their keys do not collide). It is left out of the backup like `display_names`: the detection finds the items again and the mark is set once more.
- `PUT /api/forecast/card-recurring/hidden` (`keys`, `hidden`), behind the write gate; it takes several keys so one call can carry a whole list.
- `GET /api/forecast/card-recurring` returns `hidden` on each item. The server's figures do not change: an item marked "not this" is still in `items` with the same cost; the screens leave it out of their totals, as before.
- Screens: a marked row leaves the list and goes to a section of its own, "Not this (N)", always on the page when there is one, each row with "Show again". The "show hidden" toggle is gone.
- A list an older version left in `localStorage` is sent to the server once, when the screen opens, and then dropped. A viewer cannot write, so a list stays in their browser until an editor's browser sends it.
- Assistant: `get_card_recurring` returns `hidden`, and its description says not to count a hidden item as the person's habit or subscription. Marking and unmarking from chat is not offered yet; it is a view of the list, undone on the screen.

## Consequences

- The choice follows the person to any browser and survives clearing site data.
- Nothing that sums on the server moves (reports, budgets, cash plan, number history): marking is still a view of the list, now stored on the server.
- Every call of the detection reads one more small table (one query per call, by workspace).
