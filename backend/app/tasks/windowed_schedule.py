"""Queue the scheduled tasks that are due, for a worker that runs in windows (ADR 0097).

On a small host (the single-container image, ADR 0093) the worker can run only
for a few minutes every few hours instead of all the time. There is no beat in
that mode: at the start of each window this module queues every task of the
beat schedule whose interval has passed since it was last queued, and the
worker that starts next runs them. Tasks the API queued while the worker was
off wait in Redis for the same window.

Every scheduled task is idempotent (each says so in `app.worker`), so running
one later than its interval, or once after a restart, changes nothing but the
timing. The last-queued times live in Redis (ADR 0172), which a deploy does not
clear, so a deploy no longer makes every task due; with Redis out of reach they
live in a small JSON file, which a restart forgets, and then every task runs in
the first window.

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
STATE_REDIS_KEY = "securo:windowed-schedule"


class RedisState:
    """The last-queued times kept in a Redis hash, which outlives a deploy."""

    def __init__(self, client: Any, key: str = STATE_REDIS_KEY):
        self.client = client
        self.key = key

    def read(self) -> dict[str, float] | None:
        """The times, or None when Redis cannot be read (the file is used then)."""
        try:
            raw = self.client.hgetall(self.key)
        except Exception:
            logger.warning("windowed schedule: could not read the state from Redis", exc_info=True)
            return None
        state = {}
        for name, value in raw.items():
            try:
                state[name.decode() if isinstance(name, bytes) else str(name)] = float(value)
            except (TypeError, ValueError):
                continue
        return state

    def write(self, state: Mapping[str, float]) -> None:
        if not state:
            return
        try:
            self.client.hset(self.key, mapping={name: repr(float(value)) for name, value in state.items()})
        except Exception:
            logger.warning("windowed schedule: could not write the state to Redis", exc_info=True)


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


def queue_due(
    celery_app: Any, path: Path, now: float | None = None, redis_state: RedisState | None = None
) -> list[str]:
    """Queue the due tasks of `celery_app`'s beat schedule and remember when,
    in Redis when it is given and answers, and always in the file."""
    now = time.time() if now is None else now
    schedule = celery_app.conf.beat_schedule or {}
    kept = redis_state.read() if redis_state is not None else None
    state = _read_state(path) if kept is None else kept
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
    if redis_state is not None:
        redis_state.write(state)
    return queued


def _redis_state() -> RedisState | None:
    """The Redis state, or None when there is no Redis to reach."""
    try:
        import redis

        from app.core.config import get_settings

        return RedisState(redis.Redis.from_url(get_settings().redis_url, socket_timeout=3))
    except Exception:
        logger.warning("windowed schedule: no Redis for the state, using the file", exc_info=True)
        return None


def main() -> None:
    from app.worker import celery_app

    path = Path(os.environ.get(STATE_PATH_ENV) or DEFAULT_STATE_PATH)
    queued = queue_due(celery_app, path, redis_state=_redis_state())
    print(f"securo-single: queued {len(queued)} scheduled task(s): {', '.join(queued) or 'none'}")


if __name__ == "__main__":
    main()
