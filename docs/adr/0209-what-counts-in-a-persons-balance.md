# 0209. What counts in a person's balance, and what is still to come

- Status: Accepted
- Date: 2026-12-21
- Builds on: [0173](0173-the-persons-own-part-in-the-planning-screens.md), [0175](0175-what-people-owe-you-in-the-cash-plan.md), [0185](0185-installments-late-stay-and-follow-the-bill.md)

## Context

The Divisões page shows one number per person, from a ledger (every split and every settlement). A person cannot check it: which rows are still open, what is yet to arrive on the cards, and what the balance becomes when it arrives. The installments not charged yet already have a bill each in the cash plan (ADR 0185); nothing joins them to the people who share them.

## Decision

- **One read, `GET /api/groups/people/breakdown`** (MCP `get_people_breakdown`), from `person_breakdown_service.build_people_breakdown`. Nothing is stored. Per person:
  - `items`: the newest rows split with them, newest first, taken until their parts add up to the balance of each currency. A row only partly open is marked `partial`. What no row explains (older rows, payments that went to them, adjustments) is one `other` line per currency, so the list always adds up to the balance.
  - `bills`: the installments not charged yet, on the bill each lands on, from the same `projected_card_installments` the cash plan and the card bills use (one per bill, a late one on the open bill), in the shares of the row each repeats. A projection: it enters the balance only when the installment arrives.
  - `path`: the balance after each bill if everything arrives, and `later_total` for the bills past the first four.
- **The screen is not specific to anyone.** The same card serves a person who owes you, one you owe, one with a prepaid credit or one with nothing open; the sections that do not apply do not show.
- A negative balance (you owe them) moves toward zero as their parts come; a positive one grows.

## Consequences

- The breakdown reads the same rows as the balance, so it cannot disagree with it; it is a view, never a second ledger.
- Rows are matched to the balance newest-first. If an older row was settled while a newer one was not, the list shows the newer one as open; the `other` line carries the difference.
- One more read on the Divisões page, only when a person's details are opened: the splits of the people, the cards and the installment projection, flat in the number of rows listed (at most 25 per person).
