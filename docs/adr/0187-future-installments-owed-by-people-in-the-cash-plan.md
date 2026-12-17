# 0187. Future installments owed by people, in the cash plan

- Status: Accepted
- Date: 2026-12-17

Adjusts ADR 0176: what a person owes on each pay day ahead also counts the installments the card has not charged yet.

## Context

ADR 0176 projects a person's payment on every pay day up to the plan's horizon, from "the installments already registered as rows dated ahead". That holds for a manual series, which has a row per installment, but not for a purchase synced from the bank: it has rows only up to the installment already charged, and the ones still to come are projected by `pending_installments` (ADR 0185), with no row and so no split. A person who pays every month for a synced installment purchase showed up on the first pay day only (the rows already charged) and as zero on the next ones, while the cash plan counted those same installments in the card's bill.

## Decision

- `person_receivable_service.receivables` takes `projected_rows`: each installment still to come, as the day it is charged and the latest row of its purchase. The cash plan builds the list from `projected_card_installments` and passes it.
- An installment repeats its purchase's latest row, so it is owed in the shares of that row's splits and goes into the person's window by the day it is charged, as a row dated that day would (`_add_projected`, one query for all the rows whatever the number of installments).
- Payments already registered are taken off the oldest window first, as before; `balance_service.compute_balances` now returns the settled amount also for a person whose windows hold only projected installments.
- A purchase that is neither registered nor an installment of a registered one is still not projected.

## Consequences

- The plan's "A receber de pessoas" in the months after the first, the Cash flow report that reads the plan's days and the dashboard's cash forecast card count what the person owes on the installments ahead; they drop as the installments run out.
- "Livre para gastar" is unchanged: it reads the current month, where the installments ahead of a later pay day do not fall.
- The queries stay flat as the horizon and the number of installments grow (`tests/test_person_receivables.py`).

## Enforced by

`tests/test_person_receivables.py` (`test_installments_not_charged_yet_are_owed_on_their_own_pay_days`) and the `edge` world of the before/after check (ADR 0116, "Curso 03/10" split with Ana).
