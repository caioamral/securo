# 0197. Measure the rows each origin reads from the database

- Status: Accepted
- Date: 2026-12-18
- Builds on: [0098](0098-heavy-view-cache.md), [0170](0170-request-timing.md), [0189](0189-time-getting-a-connection.md)

## Context

The Supabase free plan counts the bytes the database sends back (egress), and from the next cycle keeps a fair-use ceiling of 5.5 GB. The organisation used 10.7 GB in one cycle, all of it query results through the pooler. `pg_stat_statements` shows which statements return the rows (full `transactions` rows, hundreds to thousands per call) but not which origin asked: a screen, an MCP tool, the background warm-up or a Celery task. ADR 0170 times requests but does not say how much each one read, and it covers only `/api/`.

## Decision

With the switch that already turns the timing on (`REQUEST_TIMING_ENABLED`, off by default, free when off) the rows and the estimated KB each origin reads from the database are counted, by wrapping how SQLAlchemy reads a result, and logged:

- every `/api/` request and every `/mcp` request: `rows=N kb=M` on the `timing` line and `rows`/`kb` in `Server-Timing`;
- every MCP tool call: `timing mcp tool <name> rows=N kb=M`;
- every view the background pass works out: the `warmed` entry ends with `rows=N kb=M`;
- every Celery task: `timing task <name> rows=N kb=M`.

The size of a row is an estimate (the length of text and bytes, a few bytes for other values, a header per column), enough to tell a thousand wide rows from ten narrow ones. `scripts/egress_probe.py` is the same count over a world grown to the size of production, with `--compare` between two checkouts, so a change that reads less shows it before it ships.

No setting is added and nothing leaves the host.

## Consequences

- The logs can be summed by origin and set against the Supabase dashboard, so each cut is chosen by the megabytes it removes.
- When the switch is on, each row read costs a pass over its values; it is off by default.
