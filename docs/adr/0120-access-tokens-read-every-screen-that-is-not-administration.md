# 0120. Access tokens read every screen that is not administration

- Status: Accepted; the write on five of them is opened by ADR 0121
- Date: 2026-12-13
- Origin: #144

## Context

ADR 0012 made the route map of access tokens deny by default: a route is closed to a token until someone lists it in `backend/app/core/access_token_scopes.py`. That kept a leaked token from widening itself, but it left whole screens closed by omission, not by decision. The cash plan, free to spend, the budget against what happened, the shared expense groups and the notifications all answered 403 to a token carrying every scope, while the MCP server, which runs the same services, could read them. A script had less reach than the assistant, for no reason that protects anything.

## Decision

- What a person only **reads** on a screen is open to an access token, through nine read-only scopes: `forecast`, `groups`, `collections`, `products`, `notifications`, `onboarding`, `search`, `category_fallback` and `documents` (the extractions and the status, not the model connection). They are listed in `_READ_ONLY_RESOURCES`, so there is no `:write` for them and a write on those paths stays closed. They are new scopes, not added to `reports`, so a token that already exists keeps exactly the reach it was given.
- Reference data any token reads, without a scope: `fx-rates`, `fiscal`, `info` and the attachment settings, and, matched on the whole path and never as a prefix, `GET /api/users/me` and `GET /api/workspaces/current`: who the token acts for and in which workspace. `GET /api/users/me` is served by `app/api/users_me.py` so that it knows an access token; its `PATCH` still takes only a session.
- Still session-only, because it grants or changes access or holds a secret: administration and the operator, minting and listing tokens, the access log, sign-in and the second factor, users, the list of workspaces and their members, invitations, backups and exports, plugins, quotas, the interface layouts, and the whole assistant (`/api/agents`: model keys, memory, the MCP tokens it mints).
- The areas ADR 0012 already opened (accounts, transactions, categories, budgets, rules, recurring, assets, reports and the rest) keep their read and write scopes.
- Scopes still only narrow what the member who made the token can do, and a token stays pinned to its workspace (ADR 0002).

## Consequences

- A new read route on one of those screens is reachable by a token with no change here; a route outside every prefix is still closed until it is mapped.
- `search` crosses resources: a token with `search:read` sees what the search returns even without the scope of each resource. It is an explicit grant.
- A token still cannot open the app as a screen: the interface also calls the list of workspaces and the layouts, which stay with the session.
- Opening a write for one of these resources, or any of the session-only list, is a new decision with its own ADR.

## Enforced by

`tests/test_access_tokens.py` (the new scopes read and never write, the exact-path rule for the user and current-workspace reads, and the session-only list), `tests/test_notifications.py`, and `tests/api_contract`.
