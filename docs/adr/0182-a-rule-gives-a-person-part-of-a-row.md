# 0182. A rule gives a person a part of a row

- Status: Accepted
- Date: 2026-12-15

Adds to ADR 0174 (rule actions that put a row with a person) and ADR 0181 (the assistant splits a part of a row).

## Context

`split_with_person` gave the person the whole row. A shared cost is rarely all theirs: half of the vet, a third of the fuel, a third of the home insurance. The assistant could split one such row by hand (ADR 0181), but a rule could not, so every new charge of a recurring shared cost needed the same edit again.

## Decision

- The value of `split_with_person` may be `{"member_id": "<id>", "percent": 33.33}`, the person's part of the row; a plain id (or a percent of 100) is still the whole row. The value stays free-form JSON, so no migration and no change to stored rules.
- `rule_people_service._target` reads and validates it (a percent above 0 and at most 100); `check_member` refuses a percent on `receive_from_person`. `apply` writes a `percent` split of two lines, you with the rest and the person with their part, through `split_service.replace_splits`. A row that already has a split, a payback or a reimbursement is left alone, as before.
- The rule form shows a percent field next to the person on a split action, the rules list shows it in the summary, and `propose_create_rule` / `propose_update_rule` describe the object value.

## Consequences

- A recurring shared cost is split on its own as it arrives, with the share the person agreed to.
- The percent is applied to the row's amount, so each line rounds to the cent (the person's share is rounded, yours is what is left).
