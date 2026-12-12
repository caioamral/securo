# 0111. Notices for bills coming due, large expenses and the month's budget

- Status: Accepted
- Date: 2026-12-12
- Extends: [0041](0041-in-app-notifications.md), [0086](0086-closing-the-month.md), [0110](0110-notifications-by-email.md)

## Context

The notifications of ADR 0041 tell what went wrong: a bill left behind, a budget past its limit, a connection that stopped. Someone who wants to be warned by email (ADR 0110) also wants to hear before things happen: a bill about to fall due, a large charge that just landed, the month that ended and waits to be closed, and the next month about to start without a budget.

## Decision

Four kinds, found by the hourly evaluation like the others (`notification_service._CHECKS`), each on or off per person inside the app and by email:

- **`bill_due`** (any workspace, writers): a recurring outflow from an account whose next date, moved off the weekend as its schedule says, falls within the next 3 days; and a card bill due within the next 3 days with something to pay (the bank's total when it has one, else the bill's projected total, from `card_bill_report_service.build_card_bills`). A recurring charge on a card is told as part of that card's bill, not on its own. Told once per bill and date; over when the date moves on (generated, paid, edited) or passes.
- **`large_transaction`** (transactions module, viewers too): an expense (`counts_as_pnl`, not opening balances, not money in) that arrived in the last 3 days, dated in the last 7 (an import of old statements is no news), and at least the 98th percentile of the workspace's expenses of the last 90 days by `amount_primary`. With fewer than 20 expenses in those 90 days nothing is large. Told once as news (`_EVENTS`): it stays until read, whatever comes after. The bar follows each workspace's own history instead of a fixed amount, so it needs no setting; a person who finds it noisy turns the kind off.
- **`month_close_pending`** (budgets, writers): the month just over had a budget and is not closed yet (`month_close_service.pending_month`, the banner's rule). Over once the month is closed or the next one begins.
- **`budget_missing`** (budgets, writers): in the last 7 days of a month that has a budget, the next month has none (`budget_service.resolved_budgets`, so a recurring budget covers it). Over once one is set.

None of them is reminded a week later (`_TOLD_ONCE_A_MONTH`): each is about a date that passes on its own. The texts are written by the client in each language and, for email, by `notification_email` in English and Portuguese, each with a link to where it is acted on.

## Consequences

- No table, column or route changes: the kinds go through the existing notifications, preferences and deliveries.
- A card's bill amount is the estimate the Bills tab shows until the bank sends the real one.
- The large-expense bar moves with the history: a month of big purchases raises it for the next ones.

## Enforced by

`backend/tests/test_notification_notices.py`: a bill due in the next days told once and over when it moves on; far off, past, money in and inactive ones not told; a recurring charge on a card waiting for the card's bill; a large expense told once to owner and viewer; an old import, money in, a transfer and an ordinary expense not told; nothing large without history; the month told until closed and not without a budget; next month without a budget told at the end of the month, not when a recurring budget covers it, not early in the month. `backend/tests/test_notification_email.py` for their emails, `frontend/src/lib/notification-text.test.ts` for their texts and links.
