# 0092. The built-in MCP server can run inside the API process

- Status: Accepted
- Date: 2026-12-10
- Extends: [0014](0014-ai-agents-module.md), [0004](0004-optional-capabilities.md)

## Context

Securo's own MCP server (`POST /mcp`, ADR 0014) is how an outside assistant, Claude among them, reads and proposes changes to a workspace. It ran only as a second service: the `mcp-server` container behind the Compose `agents` profile. A host that gives an install one process, and charges or limits per service, cannot run it without a second instance, even though the code is small, stateless (one JSON answer per request, no session, no stream) and already built to be included elsewhere: the MCP surface is a router (`mcp_server/main.py`, `router`) and says so.

## Decision

- A setting, `AGENTS_MCP_IN_PROCESS` (`AgentSettings.mcp_in_process`, off by default), mounts that router on the API app. It adds to `AGENTS_ENABLED`, never replaces it: agents off means nothing here is imported or mounted (ADR 0004).
- `app/agents/mcp/in_process.py` (`mount_builtin_mcp`) does the mounting, called from the agents block of `app/main.py`. Paths stay absolute: the API answers `POST /mcp`, the contract clients and the Helm ingress are wired to. The router also brings its `GET /health`.
- Nothing about access changes. The same JWT, audience and issuer, the same per-call check of the user, the workspace and the role against the database (`mcp_server/auth.py`, `authorize_call`), the same propose-then-apply writes. The signing key is refused at startup when unsafe by the API's own lifespan, which already did so for agents on.
- The container stays the way to run it where a second service costs nothing; with the switch off, behavior is unchanged.
- The agent runtime reaches the built-in server through `AGENTS_BUILTIN_MCP_URL`, which defaults to the container's address. With the server in the API, whoever turns the switch on points it at the API (`http://127.0.0.1:8000/mcp`) and sets `AGENTS_EXTERNAL_MCP_URL` to the public address.

## Consequences

- One process serves the app and the MCP endpoint, so an MCP call shares the API's workers and database pool with the web traffic.
- With the switch on, the API's address exposes `/mcp` to anything that reaches it. It demands a token like the container does, and a reverse proxy can still keep it off the public side.
- Running both the container and the in-process mount is allowed and harmless; they answer alike.

## Enforced by

`backend/tests/test_mcp_in_process.py`: the switch defaults off; nothing is mounted with it off, or with agents off; the real API app has no `/mcp` by default; mounted, `/mcp` demands a token, stays at exactly that path, answers GET with 405, and lists and runs tools for a valid token. `backend/tests/test_mcp_router.py` keeps the router's paths.
