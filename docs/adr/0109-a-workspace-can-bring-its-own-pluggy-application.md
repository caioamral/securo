# 0109. A workspace can bring its own Pluggy application

- Status: Accepted
- Date: 2026-12-12
- Extends: [0006](0006-bank-sync-providers.md), [0004](0004-optional-capabilities.md), [0002](0002-workspace-is-the-data-boundary.md)

## Context

Bank provider credentials belong to the instance: an administrator sets them under Admin Settings or in the environment, and every workspace connects through them. On a self-hosted instance shared with family or friends, each person's bank connections then run on the administrator's Pluggy application and count against the administrator's Pluggy plan, and each person's items appear in the administrator's Pluggy dashboard. Someone with a Pluggy application of their own has no way to use it.

## Decision

- **A switch, off by default**: `WORKSPACE_BANK_CREDENTIALS=true`. Off, nothing is imported or mounted and every workspace uses the instance's credentials, as before. It is never on for a managed instance (`MANAGED_INSTANCE`), whose operator sets the providers up (ADR 0045).
- **Only Pluggy**, the provider whose plan counts connections. The list is `WORKSPACE_PROVIDER_FIELDS` in `backend/app/services/provider_settings.py`; another provider joins it with its own decision.
- **The workspace's owner saves them** in the workspace settings (`/api/workspace-bank-credentials`, owner and write gate, closed to access tokens). Both fields are saved at once, so one application's id never meets another's secret. They are stored encrypted like the instance's, in `workspace_provider_credentials`, one row per field, and never returned: the routes answer whether they are set, whether the instance has some, and how many connections run on them. They are not backed up, like the connections that use them.
- **A new connection uses the workspace's own credentials when it has them**, the instance's otherwise: the connect token, the institutions list, the providers the connect dialog offers and the callback all resolve through `resolve_for_workspace`.
- **An existing connection keeps the application it was made on.** A Pluggy item cannot be read with another application's keys, so a connection made on the workspace's credentials is marked (`provider_credentials: "workspace"` in its settings) and every later call for it (sync, holdings, trades, reconnect, the webhook's status refresh) resolves through `resolve_for_connection`. Connections without the mark, every one made before this existed, keep running on the instance's. A marked connection never falls back to the instance's: with the workspace's credentials removed, or the switch off, its provider reads as not configured and the sync says so. A reconnect stays on the connection's application and the mark follows what the callback was made on.
- **The webhook follows a notification from either application.** The signing secret is still the instance's. A notification that names a client id is followed only for the connections on the item that run on that application; one that names none is followed as before.
- **Pluggy API keys are kept per application** (keyed by client id and secret), so the instance's and a workspace's do not throw each other's key away.

## Consequences

- A family member with a Pluggy application of their own connects their banks on it, counted on their plan, and the administrator's Pluggy dashboard no longer lists their items.
- Replacing a workspace's credentials with another application's, or removing them, stops the connections made on them from syncing until the same credentials are saved again; the settings section says how many connections that is.
- A workspace application's webhook can point at the instance only if its holder signs with the instance's secret; otherwise its connections sync on the hourly schedule.
- `GET /api/connections/providers` stays open to anyone; for a signed-in member it also counts the workspace's own credentials.

## Enforced by

`backend/tests/test_workspace_bank_credentials.py`: the routes exist only with the switch and never on a managed instance; only the owner saves, lists and clears them, a partial body is refused without echo, and no value is ever returned or stored in clear; a workspace with its own credentials makes new connections on them and marks them, one without makes them on the instance's; an existing connection, a reconnect and a reconnect token stay on the connection's application, and a marked connection never falls back to the instance's; the webhook follows a notification only for the connections on the named application; two applications keep their Pluggy API keys side by side. The contract sweep (`backend/tests/api_contract/baseline.json`) covers the new routes as owner, viewer and anonymous.
