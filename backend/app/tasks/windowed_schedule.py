"""Queue the scheduled tasks that are due, for a worker that runs in windows (ADR 0097).

On a small host (the single-container image, ADR 0093) the worker can run only
for a few minutes every few hours instead of all the time. There is no beat in
that mode: at the start of each window this module queues every task of the
beat schedule whose interval has passed since it was last queued, and the
worker that starts next runs them. Tasks the API queued while the worker was
off wait in Redis for the same window.

Every scheduled task is idempotent (each says so in `app.worker`), so running
one later than its interval, or once after a restart, changes nothing but the
timing. The last-queued times live in a small JSON file; a restart forgets them
and every task runs in the first window, as it would after a deploy today.

Run as `python -m app.tasks.windowed_schedule`.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

STATE_PATH_ENV = "SINGLE_WORKER_STATE_FILE"
DEFAULT_STATE_PATH = "/tmp/securo-windowed-schedule.json"


def _interval(schedule: Any) -> float | None:
    """The entry's interval in seconds, or None for a schedule that is not one
    (a crontab, say), which is then queued in every window."""
    if isinstance(schedule, (int, float)):
        return float(schedule)
    seconds = getattr(schedule, "total_seconds", None)
    if callable(seconds):
        return float(seconds())
    run_every = getattr(schedule, "run_every", None)
    if run_every is not None and hasattr(run_every, "total_seconds"):
        return float(run_every.total_seconds())
    return None


def due_entries(
    beat_schedule: Mapping[str, Mapping[str, Any]],
    last_queued: Mapping[str, float],
    now: float,
) -> list[str]:
    """The names of the entries to queue now: never queued, or queued at least
    their interval ago."""
    due = []
    for name, entry in beat_schedule.items():
        interval = _interval(entry.get("schedule"))
        last = last_queued.get(name)
        if last is None or interval is None or now - last >= interval:
            due.append(name)
    return due


def _read_state(path: Path) -> dict[str, float]:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): float(v) for k, v in data.items() if isinstance(v, (int, float))}


def queue_due(celery_app: Any, path: Path, now: float | None = None) -> list[str]:
    """Queue the due tasks of `celery_app`'s beat schedule and remember when."""
    now = time.time() if now is None else now
    schedule = celery_app.conf.beat_schedule or {}
    state = _read_state(path)
    queued = []
    for name in due_entries(schedule, state, now):
        entry = schedule[name]
        celery_app.send_task(
            entry["task"],
            args=tuple(entry.get("args") or ()),
            kwargs=dict(entry.get("kwargs") or {}),
        )
        state[name] = now
        queued.append(name)
    try:
        path.write_text(json.dumps(state))
    except OSError:
        logger.warning("windowed schedule: could not write %s", path)
    return queued


def main() -> None:
    from app.worker import celery_app

    path = Path(os.environ.get(STATE_PATH_ENV) or DEFAULT_STATE_PATH)
    queued = queue_due(celery_app, path)
    print(f"securo-single: queued {len(queued)} scheduled task(s): {', '.join(queued) or 'none'}")


if __name__ == "__main__":
    main()
