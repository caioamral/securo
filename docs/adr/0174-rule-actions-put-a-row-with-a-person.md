# 0174. Rule actions put a row's money with a person

- Status: Accepted
- Date: 2026-12-15

## Context

Money that passes through the person's accounts and is someone else's comes in two kinds that repeat: an expense paid for another person (a card charge for a partner), and the Pix that pays someone back. Splitting the first and registering the second took one dialog per row, though the same seller or the same sender recurs every month. The rules already file categories, payees and assets by what a description says; the splits and paybacks of ADR 0173 had no rule behind them.

## Decision

- Two rule actions, both naming a person of the people group (the one group, found by the note `securo:people`, that holds the people you split with; never a trip or event group, whose split changes every time):
  - `split_with_person` on an expense: the whole row is that person's, one 100% split (`split_service.replace_splits`).
  - `receive_from_person` on a credit: the whole credit is that person paying back, one settlement of its amount to the person's own member (`settlement_service.replace_receiver_settlements`), so it stops counting as income (ADR 0173).
- They write rows, and the engine (`rule_engine.apply_rule_actions`) is pure and synchronous, so they run after it in `app/services/rule_people_service.py`, in the two paths that can wait for the database: a new row (`apply_rules_to_transaction`: sync, import, recurring, manual) and a rule applied to history (`apply_single_rule`, after a rule is saved). `apply_all_rules` does not run them: it resets categories and notes first, and a person action never needs a reset.
- A row that already carries a split, a payback or a reimbursement is left alone, and so is a transfer, a row split across categories and a settlement's own credit: what was set by hand, or by an earlier rule, stays. The set of rows already taken is `own_share_service.rows_with_others_share`, read once and kept by data version (ADR 0169); a rule that names no person never reads it nor the people tables.
- A person is validated when the rule is saved: a member of the people group other than the person themselves, or "Person not found".
- The preview counts a row as changing when it matches, can take the action and has nothing yet, so the table of the editor is what saving does.
- A credit that comes from a source that is not always a payback (a company's Pix that is sometimes a reimbursement and sometimes pay) is registered by hand in the "Recebido de pessoa" dialog; a rule on it would register what is not.
- The assistant: `propose_create_rule` and `propose_update_rule` accept the actions, and `list_groups` marks the people group with `is_people_group` so the member ids can be found.

## Consequences

- "Description contains ALEXANDRINA, split with Shay" files the expense as hers when it arrives and, on saving, over the history it matches.
- Income × Consumption, the budget and the month's closing read the result as ADR 0173 says; the cash plan keeps the full amounts until its own step.
- A rule that names a person who is later removed from the group matches and writes nothing.

## To do in the history conversion (step 6)

When Shay and Avaaz stop being categories (`separate_directions` turned off, their inflow budgets deleted), review the automatic categorization before and after: the rules, the "Não sei" fallback and the agent's suggestions (ADR 0076, 0083) were filing those rows under the person's category, so what they file instead has to be checked, rule by rule, with the preview and a comparison of the totals per category (`qa-numeros`). A rule that sets the person's category must be replaced by `split_with_person` / `receive_from_person`, or its rows fall into the wrong category.

## Enforced by

`backend/tests/test_rule_people_actions.py` (validation, a new expense and a new credit, each action only on its kind of row, preview and history leaving a row split by hand alone, the assistant, and no read of the people tables without a person action) and `frontend/src/components/rule-dialog-people.test.tsx`.
