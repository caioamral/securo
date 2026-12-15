# 0172. The windowed worker keeps its state in Redis

- Status: Accepted
- Date: 2026-12-15
- Supersedes in part: [0097](0097-worker-in-windows.md) (where the last-queued times are kept)

## Context

The single-container worker runs in windows (ADR 0097): at the start of each window `backend/app/tasks/windowed_schedule.py` queues the scheduled tasks whose interval has passed since they were last queued. Those times were kept in a JSON file in `/tmp`. A deploy replaces the container, so the file was gone and every scheduled task (17 of them, among them the bank sync, the exchange rates and the backups) was due again in the first window after each start. With several deploys in a day that is the same work repeated, and on a 512 MB host the first window is the memory peak: after a deploy the container was seen to reach its limit and restart.

## Decision

- The last-queued times are kept in a Redis hash (`securo:windowed-schedule`) as well as in the file. Redis is already there (the queue lives in it) and a deploy does not clear it.
- At the start of a window the times are read from Redis; when Redis cannot be read, from the file, as before. Both are written after queueing.
- With nothing in either place (a new Redis, a first start) every task is due, as before.
- Nothing is added to the app's outward calls (ADR 0016): it is the Redis the app already uses.

## Consequences

- After a deploy only the tasks whose interval has really passed run in the first window. A bank sync that ran twenty minutes before a deploy waits for its turn, so a fresh transaction can appear in the next window instead of right after the deploy.
- The first window after a deploy is light, which keeps the memory peak down.
- If Redis loses its data, every task runs once in the next window, as it did after any deploy before.

## Enforced by

`backend/tests/test_windowed_schedule.py`: a new container with the same Redis queues only what is due; with Redis out of reach the file is used.
