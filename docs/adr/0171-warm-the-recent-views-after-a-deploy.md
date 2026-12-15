# 0171. Warm the recent views after a deploy

- Status: Accepted
- Date: 2026-12-15
- Builds on: [0098](0098-heavy-views-kept-until-the-data-changes.md)

## Context

The answers kept by the view cache are keyed by the code version and the data version (ADR 0098), so a deploy never serves an answer the previous code worked out. The cost is that the first visit to each heavy screen after a deploy works everything out from scratch: on the Render host, several seconds per screen, many at once. The background pass already works out the recent views again, but only the eight most recent ones, and its first run came a minute after the start.

## Decision

- The first background pass after the process starts runs after 20 seconds. Later passes, after a change to the data, work out the 8 most recent views (`WARM_AT_MOST`).
- Where the single container runs its worker in windows (`SINGLE_WORKER_EVERY_HOURS` set, ADR 0097), the first pass also keeps to the 8 most recent views, and a second pass, of the 24 most recent (`WARM_AFTER_START_AT_MOST`), waits until the worker's first window has closed (`worker_window_closes_after`: its start delay, its length and a minute). The window is the memory peak of a 512 MB host: after a deploy all its scheduled jobs are due at once, and the container was seen to reach the limit and restart with 24 views warmed before it opened.
- Where the worker does not run in windows, the first pass goes through the 24 at once.
- Nothing else changes: it waits while a person's request is being answered, works one view at a time, reads only what the views remembered, and an answer is still kept under the current code and data version, so no answer worked out under an earlier code is ever served.
- The pass logs one line, `view cache: worked out N recent views in Xs (after start | data changed)`, so the effect can be read in the host's logs.

## Consequences

- The first visit after a deploy finds the screens the person opened last ready, instead of working them out.
- Memory and processor are used for a short while right after the start, in the background and in turn with requests.
- A view nobody opened in the last seven days is not warmed.

## Enforced by

`backend/tests/test_view_cache.py`.
