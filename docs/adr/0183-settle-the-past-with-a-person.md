# 0183. Settle the past with a person

- Status: Accepted
- Date: 2026-12-15

Adds to ADR 0181 (the assistant puts money with people) and ADR 0177 (settlements with people).

## Context

A person can have sent more than what was put on them, and the rows behind the difference cannot always be linked one by one (rent help, an old instalment kept outside the app). The People page's "Paguei" / "Recebi" closes a balance with no transaction, but the balance it shows already counts what the person still owes for rows not yet paid, such as the next card bill. Settling the whole balance closes that too, and their next payment then shows as an excess again.

## Decision

- `propose_settle_with_person` (`mcp_server/tools/person_settlement_proposals.py`) records one settlement that moves no money (`create_receiver_transaction=false`, no account), through `settlement_service.create_settlement`, the call the People page makes.
- With `keep_from`, the amount brings the balance to exactly the person's part of the expenses counting on or after that date (`effective_date`, so a card purchase counts on its bill's day): `amount = still_due - balance`. The direction follows the sign: you pay when you owe them more than what stays open, they pay you otherwise. With `amount`, exactly that, in the direction of the balance. One currency per call.
- The preview shows the balance, what stays open and the settlement; nothing is written without `apply=true`. Its chat card runs the tool again (`APPLIED_BY_THE_TOOL`, ADR 0161).

## Consequences

- The past can be closed in one step while the next payment of the person still pays what is due.
- Only expense splits are counted as still due; paybacks already dated after `keep_from` are not subtracted, so the preview is read before applying.
