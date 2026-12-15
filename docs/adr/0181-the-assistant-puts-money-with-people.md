# 0181. The assistant puts money with the people you split with

- Status: Accepted
- Date: 2026-12-15

Adds to ADR 0174 (rule actions that put a row with a person) and ADR 0176 (`propose_set_person_schedule`).

## Context

The assistant could set a person's pay day, and a rule could give a person a whole expense (`split_with_person`) or a whole credit (`receive_from_person`). It could not create the person, give them only a part of an expense, or record only a part of a credit as their payback. Those are real cases: a company that pays back a trip except the tips (79% of each row is theirs), and one Pix that holds a reimbursement and a salary. Done by hand they are dozens of edits; the transaction proposal says "splits among people are not edited here".

## Decision

Three proposal tools in `mcp_server/tools/person_split_proposals.py`, the same writes the app makes, all or nothing and never overwriting:

- `propose_add_person` adds a person to the people group, creating the group (marked by `PEOPLE_GROUP_NOTE`) with you in it the first time, as `usePeople().addPerson` does; optional `pays_on_day` and `charges_until_day`.
- `propose_split_with_person` takes `items` (up to 100): per transaction a `percent` or an `amount` for the person, nothing meaning the whole row. A part is written as an `exact` split (the person, then you with the rest) through `split_service.replace_splits`; the whole row stays a 100% split, as the rule does.
- `propose_receive_from_person` takes `items` (up to 100): per credit an optional `amount`, nothing meaning all of it, through `settlement_service.replace_receiver_settlements`. What is not the payback stays income.
- A row that is a transfer, a settlement, split across categories, of the wrong direction, or already carries a split, a payback or a reimbursement (`own_share_service.rows_with_others_share`) is refused, with the reason per row, and nothing is written for the call. That is the rule actions' guard too.
- Their chat cards run the tool again with `apply=true` (`APPLIED_BY_THE_TOOL`, ADR 0161); the kinds are in `proposal-replay.ts` and `agent-proposals.ts`.

## Consequences

- The assistant can convert a history into the "own part" model (ADR 0173) without the person editing each row.
- A write is bounded (100 items); each item runs the same queries the app's save runs, so a call costs a few queries per row, not one per row in the workspace. The read of which rows are already taken is the cached `rows_with_others_share`, once per call.
- The percentage is a rounded amount on each row; a tip spread over a trip as one percentage is an approximation the person chooses.
