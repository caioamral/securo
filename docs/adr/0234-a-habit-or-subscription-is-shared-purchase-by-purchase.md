# 0234. A habit or subscription is shared purchase by purchase

- Status: Accepted
- Date: 2026-12-26

Amends ADR 0179 (whose part the Recorrentes screens read).

## Context

ADR 0179 read a group of rows (a subscription, a habit) by the average own fraction of its rows, each row counting the same. That is exact when every charge is split the same way, which habits are not: two purchases of one airline, a small one almost all someone else's and a large one all the person's, came out as half each. The others' view showed several times what they owed of it, the person's own view showed less than theirs, and the number history raised a notice for each.

## Decision

- A subscription's or habit's cost takes the own fraction of its purchases **by value** (`own_share_service.weighted_fraction`): others' part of the cost is what is theirs in the purchases, over what the purchases came to.
- A habit is what was bought, so in a scope its months, their purchase counts, its categories, its trend and its last purchase are built from each purchase's own part (`recurring_scope_service.scope_habit`). A purchase with no part in the scope is not counted.
- The card bills' expected subscription charges and the Money Map's still-to-be-bought on the cards weigh by value too, so the screens agree.
- The detection keeps, for each item, what each purchase came to and in which categories (`CardRecurringItem.purchases`, never sent to clients). No query is added: the scope still loads only the split rows.
- Installment purchases keep ADR 0179's rule (the fraction of the latest parcel).
- `WEQ*` joins the payment codes that are dropped from a shop's name (`card_recurring_service._ACQUIRER_PREFIX`): two shops behind it were read as one habit.

## Consequences

- With nothing split, and in `all`, no number changes.
- "mine" and "others" add up to "all" again, to the cent of rounding.
- The first reading after the deploy moves the figures of items split unevenly, and the number history may raise one notice for the step.
- A merge or a "not this" kept for a brand named `weq` no longer finds it.
