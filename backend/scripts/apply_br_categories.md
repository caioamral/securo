# apply_br_categories.py

Adds a Brazilian category pack (21 groups, 119 categories, data in `data/br_categories.json`) to one workspace. Run it inside the backend container:

```bash
docker compose exec backend python scripts/apply_br_categories.py --email you@example.com --dry-run
docker compose exec backend python scripts/apply_br_categories.py --email you@example.com
```

Safe to repeat: groups match by name (ignoring case), categories by exact name inside the group. Nothing existing is changed or removed. The groups for transfers, card payments and investments are created with `treat_as_transfer`, so they never count as income or expense.
