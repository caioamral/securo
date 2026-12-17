# 0189. The time a request spends getting a connection

- Status: Accepted
- Date: 2026-12-17
- Builds on: [0170](0170-request-timing.md)

## Context

The request line of ADR 0170 says how long the statements took (`db`). In production, cached dashboard answers with 3 statements and 0.1 to 0.2 s of `db` took from 2 to 13 s, while the CPU was not at its limit and the database answers a `SELECT 1` in 2 ms. The single container's pool holds 3 connections and 2 more (`deploy/single/entrypoint.sh`), and the dashboard asks for ten or more things at once, so a request may wait for a free connection. `db` does not count that wait, and no log told it apart from CPU.

## Decision

- With `REQUEST_TIMING_ENABLED`, the pool's `connect` is timed per request: the line and the `Server-Timing` header carry `pool` (the milliseconds spent getting connections, which include waiting for a free one, the ping and opening a new one), `checkouts` (how many) and `in_use` (the most connections in use at once when the request got one).
- At start-up one line says what the pool allows (`size`, `overflow`, `timeout`).
- Nothing is sent outside the instance (ADR 0016) and nothing changes when the switch is off.

## Consequences

- A slow answer can be told apart: a high `pool` with a low `db` is a wait for a connection; a low `pool` and a low `db` is the CPU or the event loop.
- The decision to raise the pool, or to cache the reads that hold connections, rests on the logs.

## Enforced by

`backend/tests/test_request_timing.py`.
