# 0192. List the statements a request ran again and again

- Status: Accepted
- Date: 2026-12-17
- Builds on: [0170](0170-request-timing.md), [0189](0189-time-spent-getting-a-connection.md)

## Context

The request line says how many statements a request ran (`queries=179`) but not which ones. On the real host a cold view runs 80 to 230 statements, at 40 to 50 ms each on a tenth of a core, and the repeated small reads (the same small table asked once per month the view works out) are the cheapest thing to remove. A test world shows the shape of that repetition, not how often it happens with a person's real history, and reading the person's database to find out is not an option.

## Decision

- A second switch, `REQUEST_TIMING_STATEMENTS` (off by default, and only with `REQUEST_TIMING_ENABLED`, ADR 0004), makes the request line followed by up to 12 lines `timing statements <method> <path> xN same=M <statement>` for a request that ran 20 statements or more, one per statement that ran 3 times or more: `xN` how many times in all, `same` how many of them with the very same parameters (the ones a memo would answer).
- The statement is shown by its shape: the table, the conditions, the lists of an `IN (...)` folded and any quoted literal dropped. Parameters are compared by a hash kept in memory for the request and are never written anywhere. Nothing leaves the instance (ADR 0016).
- When the switch is off nothing is recorded.

## Consequences

- The repeated statements of every screen can be read from the host's log after one walk through the app, with no access to the data.
- With the switch on, each statement pays a regular expression and a hash: it is for a measuring session, not to leave on.

## Enforced by

`backend/tests/test_request_timing.py`.
