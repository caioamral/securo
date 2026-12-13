# 0129. A rule can set a transaction's spending type

- Status: Accepted
- Date: 2026-12-13

## Context

ADR 0124 lets a transaction have a spending type of its own over its category's, set one by one in the transaction dialog or by the assistant. Some exceptions repeat: every repair filed under a fixed Housing category is reducible, every app purchase under Leisure is cuttable. Setting them one by one each month is the kind of work the rules exist to do.

## Decision

- **A new rule action, `set_spending_type`**, with one of the four types (`fixed`, `essential_variable`, `reducible`, `cuttable`); any other value is refused when the rule is saved, by the API and by the assistant.
- **It only fills an empty type.** A rule writes the type only on a transaction that has none of its own, the way `link_asset` never moves a link made by hand. A type chosen by hand, or by an earlier rule, stays; reapplying every rule never clears or changes one. Knowing who set the type would need a column like `category_source` (ADR 0100); without it, never overwriting is the rule that cannot undo a person's choice. To let a rule set it again, clear the type in the transaction.
- **Only on outflows that are not a transfer leg**, the only rows where the type is read (ADR 0124). Money coming in and transfer legs are skipped, and the rule's other actions still apply.
- It runs wherever rules run: on new rows from imports and syncs, when a rule is saved with "apply to existing", when every rule is reapplied, and when a pending row posts. The rule preview counts the rows it would change.
- The assistant proposes it through `propose_create_rule` and `propose_update_rule`.

## Consequences

- A rule changes Income × Consumption by type the same way a type set by hand does; Budget vs. actual keeps reading the category's type (ADR 0124).
- Editing a rule's type later does not move the rows it already typed, since they now have a type; the person clears them, or edits them, to change it.

## Note on the number

This ADR was written as 0127 and its pull request's commit message (#155) still says "ADR 0127". Main took 0127 (loan correction index) first, so it was renumbered to 0129 before the merge. Every reference in the code and docs says 0129.
