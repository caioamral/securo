# 0110. Notifications by email

- Status: Accepted
- Date: 2026-12-12
- Extends: [0041](0041-in-app-notifications.md), [0004](0004-optional-capabilities.md), [0016](0016-outbound-calls-and-no-telemetry.md), [0046](0046-email-provider-and-templates.md)

## Context

ADR 0041 opened the place for channels outside the app and shipped none: a budget past its limit, a bill that was not recorded or a connection that stopped syncing reached only someone who opened the app. The instance can already send email for password recovery, through an SMTP relay or the Resend API (ADR 0044, 0046), and email is the channel every person already has an address for.

## Decision

- **A switch, off by default**: `NOTIFICATION_EMAIL_ENABLED=true`. It needs `EMAIL_ENABLED` (boot refuses it without), and sends through the same provider (`EMAIL_PROVIDER`, `smtp` or `resend`). Off, `notification_channels._register_configured` registers nothing, `backend/app/services/notification_email.py` is never imported, and the worker schedules no delivery task, as before.
- **The channel** is `EmailChannel` (`email`). It reaches a person at their account's email and sends the notification's facts as a plain-text message it writes itself, in English or Portuguese (the languages of the other messages, `template_language`): what happened, a link to where it is looked at in the app (`FRONTEND_URL`, the same paths as the bell), and how to turn it off. The subject is one line, whatever the names in it hold. Kinds without a text of their own say there is a new notification and link to the page.
- **Nobody gets an email they did not ask for.** As in ADR 0041, a channel outside the app is off for every kind until the person turns it on; the preferences tab shows an email switch beside the app's for each kind once the instance sends email. Each notification asks for attention as before (once, again after a week if it still holds, budget thresholds once a month), and each time is one email at most.
- **Delivery** is ADR 0041's: queued in the transaction that raises the notification, sent by `deliver_notifications` every minute (in the worker's next window on a worker that runs in windows, ADR 0097), skipped if it was read or resolved meanwhile. A refusal (a 4xx from the API other than 429, a refused address over SMTP) gives up; a rate limit or a provider error tries again later.
- **Outbound call** (extends ADR 0016): with the switch on, a message goes to the configured relay or API host when a notification the person chose by email asks for attention, and only then.

## Consequences

- With Resend's free plan (3,000 messages a month, 100 a day), a personal instance stays far below the limit.
- The texts live in the code, not in the admin's email templates: a notification has a text per kind, and the closed set of placeholders of ADR 0046 does not fit them.
- New kinds (a large transaction, the month closed, a budget missing for next month, a bill coming due) are notifications first; the email follows with a text in `_TEXTS`.

## Enforced by

`backend/tests/test_notification_email.py`: the switch needs email on and registers the channel only when on; the texts per kind in each language, the link and the way to stop; a line break never reaches the subject; the message posted to Resend with the key; a refusal gives up and a rate limit or provider error tries again; a notification asked for by email is delivered. `frontend/src/pages/notifications.test.tsx`: the email switch beside the app's.
