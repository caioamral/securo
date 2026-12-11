# 0100. Each transaction keeps who filed its category

- Status: Accepted
- Date: 2026-12-11

## Context

Rules file most transactions (bank syncs, imports, typed rows), and the person fixes the rest by hand. When a category looks wrong in the transactions list there was no way to tell whether a rule put it there, and which one, short of reading every rule's conditions against the row. Fixing a wrong rule meant guessing it first.

## Decision

- `transactions.category_source` (`"rule"`, `"manual"`, `"agent"` or null) and `transactions.category_rule_id` (foreign key to `rules`, `ON DELETE SET NULL`) say who filed the current category.
- `apply_rule_actions` stamps both whenever a `set_category` action writes the category; every rule pass (a new row, a sync, a settled pending row, applying one rule or all of them) passes the rule's id. A preview copied onto a recurring placeholder carries its stamp with it.
- An import's review fills each row with the category the rules suggest, so the rule pass on the new row has nothing left to write. `stamp_rule_category_origin` credits that category to the first matching rule that files it, the same one the suggestion came from. A category the person picked in the review is `"manual"`.
- A category the person sets (create, edit, bulk categorize, a split across categories, accepting or correcting the fallback agent's suggestion) is `"manual"` and clears the rule. Saving the row with the same category keeps the stamp. The fallback agent filing on its own (ADR 0076) is `"agent"`.
- Paths that keep no origin (an import's category column, merging categories, rows filed before this) leave it null, and the list shows nothing for them rather than a guess.
- The transactions list shows, next to the category, a link to the rule that filed it (opening it in the rules page for editing), "Manual", or "Agent".

## Consequences

- A deleted rule leaves `category_source = "rule"` with no rule; the list says the rule was deleted.
- Editing a rule's actions afterwards does not restamp the rows it filed until a rule pass runs again.
- Bulk writes that go around the ORM and change `category_id` must decide the origin themselves; `bulk_update_category` takes it as `category_source`.

## Enforced by

`backend/tests/test_category_origin.py`: a rule's category keeps the rule; a category given on create, changed on edit, set in bulk or picked in an import review is manual; saving the same category keeps the rule; applying all rules and importing with the suggested category stamp the rule.
