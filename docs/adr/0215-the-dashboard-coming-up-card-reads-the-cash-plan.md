# 0215. The dashboard's "coming up" card reads the cash plan and shows the first dated flows

- Status: Accepted
- Date: 2026-12-22

## Context

The dashboard had two cards about the future: "Próximas", the recurring transactions due in the next 30 days (`GET /api/dashboard/projected-transactions`), and "O que vem por aí", a summary of subscriptions, installments and bills that got dearer. Neither listed what actually leaves and enters the accounts: card bills on their due date, what the people you split with owe on the day they pay, a redemption. The Cash screen already knows all of it (ADR 0079, 0080, 0176), and the plan is kept per data version and shared with Free to spend (ADR 0169).

## Decision

- One card, `upcoming`, replaces both (the saved `commitments` id moves to it, `resolveLayout` in `frontend/src/lib/library.ts`).
- It reads `build_cash_plan(months=2)`, the same question Free to spend asks, and slices the dated flows of the months' sheets (`app/services/upcoming_service.py`, `GET /api/dashboard/upcoming`). It computes no amount of its own, so the card and the Cash screen cannot disagree, and a flow with no day (a budget's remainder, the averages) is not listed.
- The window ends with the month; in the month's last ten days it ends on the 10th of the next one (`window_end`).
- Each side shows its first flows by date, the larger amount first on the same day: **4 going out and 2 coming in**, counting the current month's too. The rest is one line with how many and how much, and a link to the Cash screen. Flows are never grouped.
- A flow is named by its own name (the bank's prefixes "Pagamento de conta", "Pagamento com Pix" and "Pix -" dropped) with its category under it; a card bill is "Fatura <card>", marked estimated while the bill is open; what a person owes is marked "pessoa".
- `CashPlanSheetItem` gains `category_id` so the line can name the category; the categories of the few lines shown are read in one query.
- The card does not follow a collection's accounts: the cash plan has no account filter.

## Consequences

- One request for the card, and nothing computed when the plan is already kept; the statements are the plan's plus one (pinned in `tests/test_view_performance.py`).
- Whatever the plan projects for a person (their pay day and cutoff, ADR 0176) is what the card shows; a change to that rule changes the card with no work of its own.
- The 30-day recurring list, the subscription total and the list of installments about to end are no longer on the dashboard; their screens (Recurring, Installments) are unchanged.
