# 0097. The single-container worker can run in windows

- Status: Accepted
- Date: 2026-12-11
- Extends: [0093](0093-single-container-image.md), [0095](0095-free-hosting-on-render-and-supabase.md)

## Context

On a 512 MB host (Render's free plan, ADR 0095) the single container holds the API and a worker with its beat (ADR 0093), about 370 MiB at rest. The worker grows while it runs a task, and a bank sync or a restore pushes the container past the limit; the host then kills it whole, API included. Most of the scheduled jobs are hourly and idempotent, and nothing a person does in the app waits on the worker: a sync asked for on the screen runs in the API.

## Decision

- `SINGLE_WORKER_EVERY_HOURS`, unset by default. When set, the entrypoint runs the worker in windows instead of all the time: every N hours it queues the scheduled jobs that are due, starts the worker without a beat, lets it work for `SINGLE_WORKER_WINDOW_MINUTES` (15 by default), stops it (TERM, then KILL after 120 seconds) and waits for the next window.
- What is due is decided by `backend/app/tasks/windowed_schedule.py` from the beat schedule itself, `app.worker.celery_app.conf.beat_schedule`: a job is due when it was never queued or its interval has passed since it was last queued; a schedule that is not an interval is queued every window. The times are kept in a small JSON file (`SINGLE_WORKER_STATE_FILE`, `/tmp` by default); a lost file only means every job is queued once more, which their idempotence allows. Celery's own beat is not used here because it counts a new entry's interval from the moment it starts, so a beat started for 15 minutes would never reach an hourly job.
- In both modes the worker is started with `oom_score_adj` 1000, so when memory runs out the kernel takes the worker, which the entrypoint restarts, and not the API.
- A value that is not a whole number of hours stops the start with a message.

## Consequences

- With the setting, scheduled jobs (the automatic bank sync, recurring transactions, FX rates, notifications, scheduled backups) run every N hours instead of every hour, and a job queued between windows waits for the next one. The API has the memory to itself outside the windows.
- Without the setting, nothing changes.
- The host must stay awake for the windows to happen; on Render the keep-alive of ADR 0095 does that.

## Enforced by

`backend/tests/test_windowed_schedule.py`: what is due, intervals respected, the state kept and a broken state file. `backend/tests/test_single_container_files.py`: the worker is started in one place, the windowed one without a beat, and with the highest OOM score; a bad value stops the start.
