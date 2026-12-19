# 0204. The History button and the notice of a big variation

- Status: Accepted
- Date: 2026-12-19
- Builds on: [0198](0198-history-of-each-screens-top-figures.md), [0199](0199-reading-the-history-of-top-figures.md), [0041](0041-in-app-notifications.md), [0111](0111-notices-for-bills-large-expenses-and-the-month.md)

## Context

The kept figures (ADR 0198) and their reading (ADR 0199) had no face: nobody could open them from a screen, and nobody was told when a figure jumped. Both had to cost the screens nothing: no request on entering a screen, no query added to its answer, no new job.

## Decision

- **The History button** (`frontend/src/components/number-history-button.tsx`) sits at the head of Subscriptions, Habits and Installments. It renders only a button. The dialog, and with it the request to `GET /api/number-history`, exist only after the person clicks, so entering a screen asks for nothing more. The dialog lists the moves against the previous record of the screen's scope (and, for Subscriptions and Habits, only the figures of that tab), marks the ones past the limit and says when a deploy happened in between.
- **The limit** is `NUMBER_HISTORY_VARIATION_PERCENT` (default 20; 0 turns the notice off). The read answers it as `variation_percent`, so the dialog marks what the server would have told.
- **The notice** is a new kind, `number_varied`, raised by the consumer of ADR 0198 at the moment it writes a changed set of figures. The last figures kept are held in Redis (as exact text, instead of the digest alone), so the comparison needs no query; after a restart it uses the one indexed row already read to avoid a duplicate. A figure with no earlier value, or whose earlier value was zero, has no share to measure and is left out. One notice per change, with up to three figures, biggest first; it goes through the existing channels and the person's preferences for the kind. It is written in the same transaction as the history row, outside the request, and a failure of the notice never stops the history.
- Nothing runs unless `NUMBER_HISTORY_ENABLED` is on (ADR 0004).

## Consequences

- A screen's own queries and requests do not change; the dialog costs one indexed read, only when asked.
- The notice costs, per change actually kept, the recipients lookup and one row per recipient: dozens a day at most, never per screen opening.
- A figure that jumps because of a deploy (not the data) also raises the notice; the dialog shows `code_changed` so the cause is not guessed.

## Enforced by

`tests/test_number_history.py` (the figures past the limit, the limit at 0, zero-based figures left out), `tests/test_notifications.py` (kind listed for writers only), `frontend/src/components/number-history-button.test.tsx` (nothing requested before opening; scope and tab filter; variation badge), `frontend/src/lib/notification-text.test.ts`, and the locale test for the keys.
