# 0179. Whose part the Recorrentes screens read

- Status: Accepted
- Date: 2026-12-15

Builds on ADR 0178 (the scope of a report) and ADR 0169 (heavy steps kept per data version). Amended by ADR 0233: a subscription or habit is read purchase by purchase, by value, not by the average of its rows.

## Context

Someone who pays on a card for a partner or a company sees, in Recorrentes, subscriptions, habits, installment purchases and card bills that are partly or wholly someone else's. They need to tell their own from the others', and each screen must stay fast: the habits, subscriptions and installments are detected once per data version and shared with the cash plan, the budget and the month's closing.

## Decision

- The four card tabs of Recorrentes (subscriptions, habits, installments, bills) take `scope`: `all`, `mine` or `others`. Here the default is `all` (what is charged to the card), unlike the reports of ADR 0178, which default to `mine`; the scheduled tab has no scope. One control above the tabs, the same component as ADR 0178.
- The scope is applied after the detection, never inside it (`app/services/recurring_scope_service.py`, `GET /api/forecast/card-recurring`, `/card-recurring/charges`, `/installments`, `/card-bills` with `?scope=`). The detection, the cash plan, the budget suggestions and the month's closing are untouched and still read the whole rows.
- A group of rows read as one item (a subscription, a habit, an installment purchase) takes the average own fraction of its rows, so a purchase split the same way on every charge keeps its split exactly; an item nothing is left of in the scope is left out. A charge opened on its own (`/card-recurring/charges`) takes its own fraction.
- Cost: `own_share_service.fractions_for_ids` asks only about the rows that have a part that is someone else's (`rows_with_others_share`, kept per data version) and loads only those: a fixed handful of queries however many items there are, none when nothing is split, none for `all`. The answer of a route is kept per scope (`cached_view` keys by the parameters).
- Bills are assembled again from their lines with each line scaled (`card_bill_report_service._scoped`); the bank's own total is the whole bill and is left out of a scoped read. Loans in the installments screen are the person's own debt and are not someone else's.
- The assistant: `get_card_recurring`, `get_installments` and `get_card_bills` take `scope`.

## Consequences

- The default does not change anything: every number stays as it was until the person picks another scope.
- An item split unevenly between its charges is read by the average of its rows, not charge by charge. It is exact for what is split the same way each time, which is what a subscription or an installment purchase is.
