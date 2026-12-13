# 0121. Access tokens write the screens that keep what the person typed

- Status: Accepted
- Date: 2026-12-13
- Origin: #147
- Amends: ADR 0120

## Context

ADR 0120 opened every screen that is not administration to an access token, read only. Five of those resources hold things the person types and keeps, and a script that can read them but not add a collection, settle a group expense, rename a detected installment or mark a notification as read still has to go through the session or the assistant.

## Decision

- `forecast`, `groups`, `collections`, `products` and `notifications` also take a `:write` scope (write includes read), and leave `_READ_ONLY_RESOURCES`. The writes they open: the display names of detected installments and card subscriptions (`forecast`; moving a purchase to the next bill is the exception: it changes transactions, so it takes `transactions:write`); groups, members and settlements (`groups`); collections; products and their prices (`products`, behind the invoices module); marking as read and the notification preferences (`notifications`).
- Still read only, on purpose: `reports` (nothing to write), `search` (nothing to write), `onboarding` (the first-run conversation belongs to the person), `category_fallback` (setting it up and running it costs model calls; accepting its suggestions goes through the assistant's proposals) and `documents` (an upload runs the workspace's model on a file, and its settings are keys).
- Nothing else changes: a token only narrows what the member who made it can do, a viewer still mints read tokens only, writes still pass the write gate of the workspace (ADR 0003), and a token that exists keeps the reach it has.

## Consequences

- Tokens made with all scopes before this change get no new write: the new `:write` scopes have to be chosen.
- Opening a write for any of the resources that stay read only, or for the session-only list in ADR 0120, is a new decision with its own ADR.

## Enforced by

`tests/test_access_tokens.py` (the five resources take a write scope and the others do not; a read token cannot write, a write token can) and `tests/test_notifications.py`.
