# 0185. A late installment stays, and each one follows the bill of the one before

- Status: Accepted
- Date: 2026-12-16

Adds to ADR 0079 (the cash plan pays cards by their bills), ADR 0102 (installments in the budget suggestions) and ADR 0126 (debts).

## Context

The installments a synced purchase has not shown yet are projected for the card bills, the cash plan (so free to spend and the dashboard's cash forecast) and Income × Consumption. Two things made those numbers wrong:

- An installment expected a month after the latest row's purchase date was dropped as soon as that date had passed without the row arriving. A late installment (the bank charges a few days after the usual day) vanished from the bills and the cash plan while the Installments screen still listed it as owed.
- The bill of a projected installment came from the latest row's purchase date and the card's closing day, not from the bill the bank put the previous installment on. When the bank's bill differed from the closing day's (a day set by hand, a purchase on the close), two installments of one purchase landed on the same bill.

## Decision

- `pending_installments` (`installment_overview_service.py`) lists every installment of a synced purchase not yet seen, with no date filter. It leaves out a purchase paid off at once (`_stopped_short`, unchanged) and one refunded: a credit on the same card, after the latest installment, naming the purchase and worth at least one installment (same currency).
- `projected_card_installments` (`cash_plan_service.py`) places them: the first on the bill after the bill of the latest row (`_Card.bill_of`), each next on the bill after the previous one, so a purchase never charges twice on one bill. An installment whose bill already closed without it is late and waits on the first bill still open; the ones after it follow, one bill each.
- The card bills and the cash plan read that placement, so they agree with each other; the budget suggestions already followed the previous installment's bill and do not change.

## Consequences

- Future bills, the cash plan, free to spend and the cash forecast rise by the late installments they used to forget, and an installment shifted off a bill it shared moves to the next.
- A late installment that never arrives stays in the open bill until the old stopped-short rule (two months and the card kept charging) or a refund removes it. Nothing marks a purchase as cancelled by hand yet.
- The closing day set on a card is still overwritten by the bank's on every sync; this ADR does not protect it.
