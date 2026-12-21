"""The notifications are evaluated at a minimum interval kept in Redis (ADR 0207)."""
from unittest.mock import MagicMock, patch

import pytest

from app.tasks import notification_tasks


@pytest.fixture
def settings():
    with patch.object(notification_tasks, "get_settings") as get:
        get.return_value.redis_url = "redis://x"
        get.return_value.notification_evaluation_min_interval_hours = 12
        yield get.return_value


def test_off_by_default_runs_every_time_without_touching_redis(settings):
    settings.notification_evaluation_min_interval_hours = 0
    with patch("redis.Redis.from_url") as redis_client, patch.object(
        notification_tasks, "_evaluate_all", return_value=1
    ):
        assert notification_tasks.evaluate_notifications() == {"workspaces": 1}
    redis_client.assert_not_called()


def test_the_first_run_takes_the_key_and_evaluates(settings):
    client = MagicMock()
    client.set.return_value = True
    with patch("redis.Redis.from_url", return_value=client), patch.object(
        notification_tasks, "_evaluate_all", return_value=2
    ):
        assert notification_tasks.evaluate_notifications() == {"workspaces": 2}
    client.set.assert_called_once_with(notification_tasks.EVALUATED_KEY, "1", nx=True, ex=12 * 3600)


def test_a_run_inside_the_interval_reads_nothing(settings):
    client = MagicMock()
    client.set.return_value = None
    reads = MagicMock()
    with patch("redis.Redis.from_url", return_value=client), patch.object(
        notification_tasks, "_evaluate_all", reads
    ):
        assert notification_tasks.evaluate_notifications() == {"workspaces": 0, "skipped": True}
    reads.assert_not_called()


def test_when_redis_is_out_of_reach_it_evaluates(settings):
    with patch("redis.Redis.from_url", side_effect=OSError("down")), patch.object(
        notification_tasks, "_evaluate_all", return_value=3
    ):
        assert notification_tasks.evaluate_notifications() == {"workspaces": 3}
