# 0235. What was marked "not this" is out of the number history

- Status: Accepted
- Date: 2026-12-26
- Amends: [0210](0210-not-this-on-card-habits-is-kept-on-the-server-and-listed.md), [0198](0198-history-of-each-screens-top-figures.md)

## Context

The screens leave a row marked "not this" out of their totals (ADR 0210), but the number history of Recorrentes counted every row. A notice could then report a variation made by something the person had said was not a habit and does not see in any total.

## Decision

- `number_history_service.card_recurring_toplines` leaves the marked rows out of every figure, the subscriptions' totals included. The API's own figures do not change.
- Marking or unmarking raises no notice. The answer carries every marked key (`CardRecurringResponse.not_this`, never sent to clients); a digest of it is kept with the record (`question.not_this`, outside `question_key`, so the series goes on) and next to the last figures in Redis. When it differs from the one before, the figures are kept and no notice is sent.
- The subscriptions summary of Recorrentes and the dashboard's subscriptions card leave the marked rows out too, which they did not.

## Consequences

- Earlier records stay as they were written.
- The first record after this change has no digest before it: for a workspace with something marked, that one step raises no notice, and neither would a change in the data arriving in the same reading.
- A mark that moves no figure is remembered in Redis only. If Redis forgets it before the next change, that change raises no notice.
- Card bills, the cash plan and the budget suggestions still expect the charges of a subscription marked "not this"; this decision does not change them.
