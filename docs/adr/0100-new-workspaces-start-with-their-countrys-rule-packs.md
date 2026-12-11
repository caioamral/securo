# 0100. New workspaces start with their country's rule packs

- Status: Accepted
- Date: 2026-12-11
- Extends: [0072](0072-first-run-conversation.md)

## Context

A new workspace came with six universal rules (streaming, Uber, Amazon, Apple and Google, salary, investments). The country packs (`backend/app/data/rule_packs/*.json`, 30 rules for Brazil) were there, but only for someone who opened Rules and found the packs dialog. A person nobody showed the product to imported a statement and saw most of it uncategorized, and the first number of theirs the app could show (the biggest category, the budget it suggests) came out thin.

## Decision

- **A workspace being created gets its country's packs**, chosen by the language it is created in (`rule_packs.DEFAULT_PACKS_BY_LANGUAGE`): `pt-BR` (and `pt`) gets Brazil and Brazil: merchants, `en-US` the United States, `en-GB` Great Britain. A language with no country of its own (`en`) gets none. `create_default_rules(..., install_packs=True)` installs them with the same sync a pack installed by hand goes through (`rule_packs.install_default_packs`), in the caller's transaction; every path that seeds a new workspace passes it (sign-up, first setup, OIDC, an account an admin creates, `workspace_service.create_workspace`). A workspace that already exists is never touched; its people still install packs from Rules.
- **A new built-in pack, Brazil: merchants** (`br_merchants.json`, code `BR_MERCHANTS`, manifest id ending in `rules-br-merchants`): chains and keywords for restaurants and bakeries, food delivery, supermarkets, pharmacies, clinics, fuel, parking and tolls, ride apps, airlines, lodging, streaming and digital subscriptions, gyms, tickets and games, online stores, clothing, home stores, pets, beauty, education and internet. Like every built-in pack it contributes rules only, each pointing at a default category. Its rules run at priority 15, after the Brazil pack's 10, so where both match the narrower one wins. Names of people (Araújo, Pacheco) and words too common to mean a merchant are left out of the patterns.
- **A pack's flag is its country's**: the code before the underscore (`BR_MERCHANTS` shows Brazil's).

## Consequences

- A Brazilian workspace starts with about 55 rules instead of six, all of them listed under Rules with their pack and removable with it.
- Adding a country's default is a line in `DEFAULT_PACKS_BY_LANGUAGE`; adding a pack is a file in `rule_packs/` and its name in `PACK_FILES`.

## Enforced by

`backend/tests/test_default_rule_packs.py` (the packs by language, a Portuguese workspace with both Brazilian packs pointing at its own categories, an English one with none, what the merchants pack matches and leaves alone); `backend/tests/test_rule_pack_provenance.py` (every pack file listed and named after its id).
