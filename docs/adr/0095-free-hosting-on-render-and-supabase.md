# 0095. A free hosting recipe: Render for the container, Supabase for the data

- Status: Accepted
- Date: 2026-12-10
- Extends: [0093](0093-single-container-image.md), [0092](0092-built-in-mcp-server-in-the-api-process.md)

## Context

The single-container image (ADR 0093) and the MCP server in the API (ADR 0092) make it possible to run Securo where a host gives one service. Someone who wants it online for free, reachable by an assistant over MCP, still has to pick a host, wire a database, Redis and file storage to it, and find which settings matter behind a public address. Each step is a place to go wrong for a person who is not an operator.

## Decision

- A Render Blueprint, `render.yaml` at the repository root, where Render looks for it. It declares one free web service built from `deploy/single/Dockerfile` (health check `/api/health`, deployed by hand, not on every merge) and one free Key Value instance, reachable only from the account, as `REDIS_URL`.
- The data lives in Supabase: Postgres through its session pooler (IPv4, keeps session settings, port 5432), and attachments in a private Storage bucket over its S3 API (`STORAGE_PROVIDER=s3`, path addressing). The Blueprint asks for those values on creation (`sync: false`) and never stores them in the repository.
- The Blueprint sets what a public address needs: a `SECRET_KEY` Render generates once, with `REQUIRE_SECRET_KEY` so a lost key stops the start instead of being replaced; `REGISTRATION_ENABLED=false`, since the first account is made on the first-run page; `TRUSTED_PROXY_HOPS=1` for Render's load balancer (ADR 0024); the agents module on only to serve the MCP server from the API.
- The image's entrypoint takes the public address from the host when `FRONTEND_URL` is not set (Render's `RENDER_EXTERNAL_URL`), and, with the MCP server in the API, derives `AGENTS_EXTERNAL_MCP_URL` (that address plus `/mcp`) and `AGENTS_BUILTIN_MCP_URL` (its own port). A value set by hand wins.
- Keeping both awake: a free Render service sleeps after 15 minutes without a request and a free Supabase project pauses after a week without activity. Supabase's `pg_cron` and `pg_net` call the app's `/api/health` every 10 minutes, and the app's hourly jobs query the database, so each keeps the other up with no third service.
- The guide is `docs/deploy-render-supabase.md`, in Portuguese, the language of the person this fork is for.

## Consequences

- Nothing changes for Compose or Helm installs: `render.yaml` is read only by Render, and the entrypoint's new defaults apply only when the host names its address or the MCP server runs in the API.
- The free plans bound what this install can do: 512 MB of memory, 0.1 CPU, 25 MB of Redis that loses its data on a restart (queued tasks are lost, the hourly jobs run again), 500 build minutes a month (each deploy builds the image), no persistent disk. Scheduled backups land on the container's disk and vanish on a restart; backups are downloaded from the app instead.
- A merge does not deploy (`autoDeployTrigger: off`). A change is tried on a local install first, then published with Render's Manual Deploy; a backup is downloaded first when it brings a migration, which runs against the real database on start. Publishing several merges at once spares the build minutes; if they run out, Render keeps the running build until the next month.
- The free plans and their limits are the hosts' to change. The guide says where each was checked; the recipe is a convenience, not a promise.

## Enforced by

`backend/tests/test_render_blueprint.py`: one free web service and one free Key Value, no instance count; the service builds `deploy/single/Dockerfile` from the repository root; the health check is the API's `/api/health`; `REDIS_URL` comes from the Blueprint's own Key Value, closed to the outside, in the same region; no secret has a value in the file; every variable is a setting the app reads and the fixed ones are valid; the guide names every value the Blueprint asks for; a merge does not deploy. `backend/tests/test_single_container_files.py` runs the entrypoint to check the addresses it derives and that a value set by hand wins.
