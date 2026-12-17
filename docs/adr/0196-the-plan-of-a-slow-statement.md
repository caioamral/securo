# 0196. The plan of a slow statement

- Status: Accepted
- Date: 2026-12-17
- Builds on: [0170](0170-request-timing.md), [0192](0192-list-the-statements-a-request-repeated.md), [0195](0195-navigating-asks-less-of-the-host.md)

## Context

The `timing slowest` lines (ADR 0195) showed that one statement carries most of the time of two screens: on the budget for a past month a single read of the category lines took 2.8 s of a 5.7 s request, and on the cash flow report one read of `transactions` took 2.4 s. The tables have the indexes their columns need, so the log says which statement is slow and not why: whether the planner reads a whole table, repeats a subquery per row or joins in a bad order.

## Decision

With `REQUEST_TIMING_STATEMENTS` (off by default, free when off), a statement that took 1 s or more is explained once per shape and process, at most two per request and 40 shapes per process: after the answer has gone out, on its own connection, PostgreSQL is asked for the plan of the same statement (`EXPLAIN`, which does not run it again) and the plan is logged on one line, `timing plan <method> <path> <ms> <shape> :: <plan>`. As in ADR 0192 the line holds no value: the quoted literals of the plan are dropped, so no id or date is written. Another database is never asked.

## Consequences

- The next slow open of a screen says how the database read it, which is what an index or a rewrite of the statement needs.
- A slow statement costs one planner call, once per shape; nothing runs when the switch is off.
