# 0119. A category's spending type is one scale of flexibility

- Status: Accepted
- Date: 2026-12-12

## Context

The reports say how much was spent and where, but not how much of it could change. Two questions need that: how much does essential living cost (the base for an emergency fund), and where could spending be cut if needed. Both need each expense marked by how flexible it is.

Two axes are easy to mix here: how flexible a spending is (can it change in the short run) and what it is for (living, building wealth). A property financing installment or a pre-construction installment builds wealth, but it cannot be changed next month. The wealth side already has its own place in the app: a financing payment is split into principal and interest (ADR 0115), and payments into an asset count as contributions (ADR 0090). Money moved to savings or investments is not spending at all (`treat_as_transfer`).

## Decision

- **One scale, four levels**, from the most rigid to the freest, in `Category.spending_type`:
  - `fixed`: a commitment that cannot change in the short run (rent, condo fee, a loan or mortgage installment, a property bought off-plan, a consortium, health plan, school fees);
  - `essential_variable`: needed, but the amount varies (groceries, energy, fuel, pharmacy);
  - `reducible`: can be spent less of without going to zero (restaurants, delivery, ride-hailing, clothes);
  - `cuttable`: can go to zero if needed (streaming, betting, hobbies, games).
  Null means not classified. There is no fifth level for "investment" or "future": it would measure purpose, not flexibility.
- **On the category**, not on the group nor the transaction. A group mixes levels (rent and furniture under Housing), and classifying each transaction is too much work. A transaction split across categories (ADR 0017) counts each part by its category's type. A per-transaction override is left for later.
- **Only consumption reads it.** Transfer-like (`treat_as_transfer`), ignored and income categories may keep a value, so switching one of them back does not lose what was chosen, but no analysis reads it, and the screens do not offer it there. In a category with money in and out apart (ADR 0107) it applies to the money going out.
- **The default categories come with a suggested type** in `backend/app/data/default_categories.json` (Housing, Education, Taxes fixed; Groceries, Transport, Health essential variable; Food, Shopping, Personal care reducible; Leisure, Subscriptions, Donations cuttable; Other, Salary, Transfers, Investments none). The defaults are broad (Housing also takes energy and water through the Brazil pack's rules), so the suggestion is the dominant use, and the person changes it. Migration 175 fills the suggestion on the default categories (by `source_key`) only where the column is empty; nothing chosen is ever overwritten. The values are written in the migration, not read from the file.
- **Where it is set**: the category dialog, the "Classify spending" screen on the categories page (every classifiable category with the four levels and "not set", saved on each click through `PATCH /api/categories/{id}`), and the assistant (`spending_type` on `list_categories`, `propose_create_category` and `propose_update_category`). No new route.

## Consequences

- The field changes no number by itself. Reports that sum consumption by type, the essential cost of living and the cut potential come in later changes, and they are measured before and after (ADR 0116).
- The sum by type plus the unclassified part equals the consumption of the period: a report that shows the split must keep that.
- A broad default category may hold spending of more than one level; the answer is a finer category, not a type per transaction.

## Enforced by

`backend/tests/test_category_spending_type.py` (the suggested types, seeded for a new workspace and for a default category a pack creates; set, kept, cleared and refused through the API; a viewer cannot change it; another workspace's category is not reached), `backend/tests/test_category_spending_type_migration_postgres.py` (the backfill fills only empty default categories and matches the defaults file), `backend/tests/test_mcp_category_proposals.py` (read, proposed, applied and cleared through the MCP), `frontend/src/pages/categories-spending-type.test.tsx`, `frontend/src/components/spending-type-classifier.test.tsx`.
