"""The worker that runs in windows queues what is due at each window (ADR 0097)."""

import json
from datetime import timedelta
from types import SimpleNamespace

from app.tasks.windowed_schedule import due_entries, queue_due

HOUR = 60 * 60

SCHEDULE = {
    "hourly": {"task": "t.hourly", "schedule": HOUR},
    "daily": {"task": "t.daily", "schedule": 24 * HOUR},
    "minute": {"task": "t.minute", "schedule": 60, "args": [1], "kwargs": {"x": 2}},
    "as-timedelta": {"task": "t.td", "schedule": timedelta(hours=12)},
}


class FakeApp:
    def __init__(self, schedule):
        self.conf = SimpleNamespace(beat_schedule=schedule)
        self.sent = []

    def send_task(self, name, args=(), kwargs=None):
        self.sent.append((name, args, kwargs))


def test_everything_is_due_the_first_time():
    assert sorted(due_entries(SCHEDULE, {}, now=1000.0)) == sorted(SCHEDULE)


def test_an_entry_waits_its_interval():
    last = {name: 0.0 for name in SCHEDULE}
    six_hours = 6 * HOUR
    assert sorted(due_entries(SCHEDULE, last, now=six_hours)) == ["hourly", "minute"]
    assert sorted(due_entries(SCHEDULE, last, now=12 * HOUR)) == ["as-timedelta", "hourly", "minute"]
    assert "daily" in due_entries(SCHEDULE, last, now=24 * HOUR)


def test_a_schedule_that_is_not_an_interval_runs_every_window():
    schedule = {"cron": {"task": "t.cron", "schedule": object()}}
    assert due_entries(schedule, {"cron": 999.0}, now=1000.0) == ["cron"]


def test_queue_due_sends_the_tasks_with_their_arguments_and_remembers(tmp_path):
    app = FakeApp(SCHEDULE)
    state = tmp_path / "state.json"

    first = queue_due(app, state, now=0.0)
    assert sorted(first) == sorted(SCHEDULE)
    assert ("t.minute", (1,), {"x": 2}) in app.sent
    assert json.loads(state.read_text())["daily"] == 0.0

    app.sent.clear()
    second = queue_due(app, state, now=6 * HOUR)
    assert sorted(second) == ["hourly", "minute"]
    assert sorted(name for name, _, _ in app.sent) == ["t.hourly", "t.minute"]


def test_a_lost_or_broken_state_file_queues_everything_again(tmp_path):
    app = FakeApp(SCHEDULE)
    state = tmp_path / "state.json"
    state.write_text("not json")
    assert sorted(queue_due(app, state, now=5.0)) == sorted(SCHEDULE)


class FakeRedis:
    """What the state needs of Redis: a hash."""

    def __init__(self, broken=False):
        self.hashes: dict[str, dict] = {}
        self.broken = broken

    def hgetall(self, key):
        if self.broken:
            raise ConnectionError("down")
        return {k.encode(): v.encode() for k, v in self.hashes.get(key, {}).items()}

    def hset(self, key, mapping):
        if self.broken:
            raise ConnectionError("down")
        self.hashes.setdefault(key, {}).update(mapping)


def test_a_deploy_does_not_make_everything_due_when_the_state_is_in_redis(tmp_path):
    from app.tasks.windowed_schedule import RedisState

    redis = FakeRedis()
    first = FakeApp(SCHEDULE)
    assert sorted(queue_due(first, tmp_path / "a.json", now=0.0, redis_state=RedisState(redis))) == sorted(SCHEDULE)

    # A new container: no file, the same Redis. Only what has come due is queued.
    second = FakeApp(SCHEDULE)
    assert sorted(queue_due(second, tmp_path / "other.json", now=6 * HOUR, redis_state=RedisState(redis))) == [
        "hourly",
        "minute",
    ]


def test_with_redis_out_of_reach_the_file_is_used(tmp_path):
    from app.tasks.windowed_schedule import RedisState

    redis = FakeRedis(broken=True)
    app = FakeApp(SCHEDULE)
    state = tmp_path / "state.json"
    assert sorted(queue_due(app, state, now=0.0, redis_state=RedisState(redis))) == sorted(SCHEDULE)
    assert sorted(queue_due(FakeApp(SCHEDULE), state, now=6 * HOUR, redis_state=RedisState(redis))) == [
        "hourly",
        "minute",
    ]
