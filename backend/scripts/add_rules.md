# Adding categorization rules without replacing yours

The Rules page import replaces every rule when the workspace already has some.
`scripts/add_rules.py` only adds: it reads a file in the same format the Rules
page exports and skips any rule whose name (ignoring case) already exists, or
whose category is not found. Nothing is deleted.

```bash
docker compose cp ~/Downloads/rules.json backend:/tmp/rules.json
docker compose exec backend python scripts/add_rules.py --email you@example.com --file /tmp/rules.json --dry-run
docker compose exec backend python scripts/add_rules.py --email you@example.com --file /tmp/rules.json --apply-existing
```

- `set_category` values are category **names** (matched ignoring case), as in an export.
- `--apply-existing` categorizes past transactions that have no category yet; a
  category already set is never changed.
- `--dry-run` reports what would happen and writes nothing.
