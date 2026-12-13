# Tokens for the MCP server and the REST API

Securo has two kinds of token, for two different doors. They are not
interchangeable: a token for one is refused by the other.

| | MCP token | Access token |
|---|---|---|
| Opens | `POST /mcp` | `/api/...` (REST) |
| Format | a JWT signed with `AGENTS_MCP_JWT_SECRET` | `sct_` followed by random characters |
| Made in | Agents > Connections > External MCP access | `POST /api/access-tokens`, from a signed-in session |
| Lasts | `AGENTS_MCP_EXTERNAL_TTL_DAYS` days (default 90) | until it is revoked or reaches its own expiry |
| Reach | the user's tools in the workspace, checked on every call | only the scopes it was given (`transactions:read`, ...) |
| Revoke | rotate `AGENTS_MCP_JWT_SECRET` (this revokes every MCP token) | revoke that token |

Code: `backend/mcp_server/auth.py` (MCP), `backend/app/services/access_token_service.py`
and `backend/app/core/access_token_scopes.py` (access tokens).

## Which one do I need

- An agent or client that speaks MCP (Claude Code, Claude Desktop, n8n): the MCP token.
- A script or tool that calls the REST API: an access token, with the narrowest scopes it needs.
- Sending an MCP token to `/api/...`, or an `sct_` token to `/mcp`, answers 401. That is expected.

## What an access token reaches

An access token carries scopes named `<resource>:read` or `<resource>:write` (write includes read). The route map is deny by default (ADR 0012, ADR 0120):

- **Read and write**: `accounts`, `connections`, `transactions`, `categories`, `payees`, `rules`, `budgets`, `goals`, `recurring`, `assets`, `invoices`, and, since ADR 0121, `forecast` (the names of detected installments and subscriptions; moving a purchase to the next bill takes `transactions:write`), `groups` (members and settlements too), `collections`, `products` and `notifications` (marking as read, the preferences).
- **Read only**: `reports`, `onboarding`, `search`, `category_fallback`, `documents` (what they change costs a model call, configures the model or is the first-run conversation).
- **Any token, no scope**: currencies, time zones, FX rates, the fiscal packs, `GET /api/users/me` and `GET /api/workspaces/current`.
- **Session only**: administration, the operator, tokens, sign-in, users and workspaces' members, invitations, backups and exports, plugins, and the assistant (`/api/agents`).

`GET /api/access-tokens/scopes` lists the scopes a token can be given.

## Using the MCP token from a Claude Code cloud session

The repository's `.mcp.json` points the `securo` server at `/mcp`. It holds no
token: the session's outbound proxy adds the `Authorization` header for the
host, from a secret saved on the cloud environment.

1. In Securo, open Agents > Connections > External MCP access and generate a token. It is shown once.
2. Save it on the cloud environment as a network secret for the Securo host, header `Authorization`, type bearer (in a session, the `request_credential` form does this; in the app, the environment's settings, under network secrets). Never paste it into a chat, a commit or `.mcp.json`.
3. Open a new session. MCP servers are read when a session starts.

The proxy keeps one value per host and header. A second secret for the same
host and `Authorization` would replace the MCP token, so do not save an
`sct_` token there for the REST API.

## When it stops working

- **401 from `/mcp` after months**: the MCP token expired. Generate a new one (step 1) and save it again (step 2). No new session setup is needed beyond opening a new one.
- **401 with "signed with a public default key"**: the token comes from an old install that used a default key. Generate a new one.
- **401 from `/api/...` with the MCP token saved**: expected, see above. Use an access token for the REST API, sent by the client itself under another host or a separate variable, not through the same proxy secret.
- **`/mcp` answers 404 or 405**: the built-in server is off. It needs `AGENTS_ENABLED` and `AGENTS_MCP_IN_PROCESS` on the instance (ADR 0092).
