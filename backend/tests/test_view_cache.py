"""The heavy read views kept until the data changes (ADR 0098)."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core import view_cache
from app.core.config import get_settings
from app.models.notification import Notification
from app.models.transaction import Transaction
from app.services import installment_overview_service
from tests.conftest import TestSessionLocal


class _FakeRedis:
    """The commands the view cache uses, in memory, async and sync alike."""

    def __init__(self, store: dict, down: bool = False):
        self.store = store
        self.down = down

    def _check(self):
        if self.down:
            raise ConnectionError("redis is down")

    def _get(self, key):
        self._check()
        return self.store.get(key)

    def _set(self, key, value, nx=False, ex=None):
        self._check()
        if nx and key in self.store:
            return None
        self.store[key] = value.encode() if isinstance(value, str) else value
        return True


class _AsyncFake(_FakeRedis):
    async def get(self, key):
        return self._get(key)

    async def set(self, key, value, nx=False, ex=None):
        return self._set(key, value, nx=nx, ex=ex)

    async def exists(self, key):
        self._check()
        return int(key in self.store)

    async def hset(self, name, field, value):
        self._check()
        self.store.setdefault(name, {})[field.encode()] = str(value).encode()

    async def hgetall(self, name):
        self._check()
        return dict(self.store.get(name, {}))

    async def hdel(self, name, field):
        self._check()
        self.store.get(name, {}).pop(field if isinstance(field, bytes) else field.encode(), None)


class _SyncFake(_FakeRedis):
    def set(self, key, value, nx=False, ex=None):
        return self._set(key, value, nx=nx, ex=ex)


@pytest.fixture
def store():
    return {}


@pytest_asyncio.fixture
async def cache_on(monkeypatch, store):
    """The cache on, over an in-memory Redis, watching every session."""
    monkeypatch.setattr(get_settings(), "view_cache_enabled", True)
    monkeypatch.setattr(view_cache, "_async_redis", _AsyncFake(store))
    monkeypatch.setattr(view_cache, "_sync_redis", _SyncFake(store))
    monkeypatch.setattr(view_cache, "_installed", False)
    monkeypatch.setattr(view_cache, "_seen_version", None)
    view_cache.install()
    yield store
    for name, listener in (
        ("before_flush", view_cache._changes_data),
        ("do_orm_execute", view_cache._statement_changes_data),
        ("after_commit", view_cache._committed),
        ("after_rollback", view_cache._rolled_back),
    ):
        if event.contains(Session, name, listener):
            event.remove(Session, name, listener)


@pytest.fixture
def calls(monkeypatch):
    """Count how many times the installments are worked out."""
    counted = []
    original = installment_overview_service.installment_overview

    async def counting(**kwargs):
        counted.append(kwargs)
        return await original(**kwargs)

    monkeypatch.setattr(installment_overview_service, "installment_overview", counting)
    return counted


def _version(store) -> bytes | None:
    return store.get(view_cache.VERSION_KEY)


def _answers(store) -> list[str]:
    return [k for k in store if k.startswith(f"{view_cache.PREFIX}:answer:")]


async def _add_transaction(session, user, account, description="Coffee") -> None:
    session.add(
        Transaction(
            id=uuid.uuid4(),
            user_id=user.id,
            workspace_id=account.workspace_id,
            account_id=account.id,
            description=description,
            amount=Decimal("10.00"),
            currency="BRL",
            date=date(2026, 12, 1),
            type="debit",
            source="manual",
        )
    )
    await session.commit()


@pytest.mark.asyncio
async def test_a_view_opened_twice_is_worked_out_once(cache_on, calls, client, auth_headers, test_account):
    first = await client.get("/api/forecast/installments", headers=auth_headers)
    second = await client.get("/api/forecast/installments", headers=auth_headers)

    assert first.status_code == second.status_code == 200
    assert second.json() == first.json()
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_a_change_to_the_data_works_the_view_out_again(
    cache_on, calls, client, auth_headers, session, test_user, test_account
):
    await client.get("/api/forecast/installments", headers=auth_headers)
    before = _version(cache_on)

    await _add_transaction(session, test_user, test_account)

    assert _version(cache_on) != before
    await client.get("/api/forecast/installments", headers=auth_headers)
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_a_change_that_is_rolled_back_keeps_the_answer(cache_on, session, test_user, test_account):
    version = await view_cache.data_version()
    session.add(
        Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_account.workspace_id,
            account_id=test_account.id, description="Never", amount=Decimal("1.00"),
            currency="BRL", date=date(2026, 12, 1), type="debit", source="manual",
        )
    )
    await session.flush()
    await session.rollback()

    assert await view_cache.data_version() == version


@pytest.mark.asyncio
async def test_a_notification_does_not_change_the_data(cache_on, session, test_user, test_workspace):
    version = await view_cache.data_version()
    session.add(
        Notification(
            workspace_id=test_workspace.id, user_id=test_user.id, kind="test",
            dedup_key="view-cache-test", data={},
        )
    )
    await session.commit()

    assert await view_cache.data_version() == version


@pytest.mark.asyncio
async def test_other_parameters_and_other_people_get_their_own_answer(
    cache_on, client, auth_headers, viewer_auth_headers, test_account
):
    await client.get("/api/forecast/cash-plan", params={"months": 6}, headers=auth_headers)
    await client.get("/api/forecast/cash-plan", params={"months": 3}, headers=auth_headers)
    await client.get("/api/forecast/cash-plan", params={"months": 6}, headers=viewer_auth_headers)

    assert len(_answers(cache_on)) == 3


@pytest.mark.asyncio
async def test_a_lost_version_never_brings_back_an_old_answer(cache_on, calls, client, auth_headers, test_account):
    await client.get("/api/forecast/installments", headers=auth_headers)
    old = _version(cache_on)
    del cache_on[view_cache.VERSION_KEY]

    await client.get("/api/forecast/installments", headers=auth_headers)

    assert _version(cache_on) not in (None, old)
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_a_deploy_that_changes_the_code_never_serves_an_answer_kept_before_it(
    cache_on, calls, monkeypatch, client, auth_headers, test_account
):
    """An answer kept by the previous code may lack a field the new screens
    read: after a deploy it is worked out again, even with the data unchanged."""
    await client.get("/api/forecast/installments", headers=auth_headers)
    version = _version(cache_on)

    monkeypatch.setattr(view_cache, "_code_version", "the-next-deploy")
    await client.get("/api/forecast/installments", headers=auth_headers)
    await client.get("/api/forecast/installments", headers=auth_headers)

    assert _version(cache_on) == version
    assert len(calls) == 2


def test_the_code_version_is_the_same_for_the_same_code(monkeypatch):
    monkeypatch.setattr(view_cache, "_code_version", None)
    first = view_cache.code_version()
    monkeypatch.setattr(view_cache, "_code_version", None)

    assert view_cache.code_version() == first
    assert len(first) == 16


def test_a_data_file_the_code_reads_is_part_of_the_code_version(monkeypatch, tmp_path):
    """A deploy that changes only a fiscal jurisdiction (.toml) or a data file
    (.json) changes the code version too; other files do not."""
    (tmp_path / "core").mkdir()
    (tmp_path / "core" / "view_cache.py").write_text("")
    data = tmp_path / "rates.toml"
    data.write_text("rate = 1")
    notes = tmp_path / "notes.md"
    notes.write_text("a")
    monkeypatch.setattr(view_cache, "__file__", str(tmp_path / "core" / "view_cache.py"))

    def fresh() -> str:
        monkeypatch.setattr(view_cache, "_code_version", None)
        return view_cache.code_version()

    first = fresh()
    notes.write_text("b")
    assert fresh() == first
    data.write_text("rate = 2")
    assert fresh() != first


@pytest.mark.asyncio
async def test_without_redis_the_view_is_worked_out_as_before(
    cache_on, calls, monkeypatch, client, auth_headers, test_account
):
    monkeypatch.setattr(view_cache, "_async_redis", _AsyncFake({}, down=True))

    first = await client.get("/api/forecast/installments", headers=auth_headers)
    second = await client.get("/api/forecast/installments", headers=auth_headers)

    assert first.status_code == second.status_code == 200
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_off_nothing_is_kept(monkeypatch, store, calls, client, auth_headers, test_account):
    monkeypatch.setattr(view_cache, "_async_redis", _AsyncFake(store))

    await client.get("/api/forecast/installments", headers=auth_headers)
    await client.get("/api/forecast/installments", headers=auth_headers)

    assert len(calls) == 2
    assert store == {}


@pytest.mark.asyncio
async def test_after_a_change_the_recent_views_are_worked_out_in_the_background(
    cache_on, calls, client, auth_headers, session, test_user, test_account
):
    await client.get("/api/forecast/installments", headers=auth_headers)
    await client.get("/api/forecast/card-bills", headers=auth_headers)
    await _add_transaction(session, test_user, test_account)

    assert await view_cache.warm_once(TestSessionLocal) == 2
    assert len(calls) == 2

    await client.get("/api/forecast/installments", headers=auth_headers)
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_the_pass_can_be_limited_to_the_most_recent_views(
    cache_on, calls, client, auth_headers, session, test_user, test_account
):
    await client.get("/api/forecast/installments", headers=auth_headers)
    await client.get("/api/forecast/card-bills", headers=auth_headers)
    await _add_transaction(session, test_user, test_account)

    assert await view_cache.warm_once(TestSessionLocal, at_most=1) == 1


class _Clock:
    """A fake clock: each sleep moves it, and the loop ends after ``stop_after`` sleeps."""

    def __init__(self, stop_after: int):
        self.now = 0.0
        self.sleeps: list[float] = []
        self.stop_after = stop_after
        self.page_views: list[bool] = []

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds
        if len(self.sleeps) > self.stop_after:
            raise asyncio.CancelledError

    def monotonic(self):
        return self.now


async def _run_loop(monkeypatch, stop_after: int, versions: list[str]):
    clock = _Clock(stop_after)
    passes: list[tuple[float, int]] = []
    page_views: list[bool] = []

    async def warm_once(session_maker=None, at_most=view_cache.WARM_AT_MOST, with_page_views=False):
        passes.append((clock.now, at_most))
        page_views.append(with_page_views)
        return 0

    sequence = iter(versions)
    last = {"v": versions[0]}

    async def data_version():
        last["v"] = next(sequence, last["v"])
        return last["v"]

    monkeypatch.setattr(view_cache.asyncio, "sleep", clock.sleep)
    monkeypatch.setattr(view_cache.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(view_cache, "warm_once", warm_once)
    monkeypatch.setattr(view_cache, "data_version", data_version)
    with pytest.raises(asyncio.CancelledError):
        await view_cache.warm_loop()
    clock.page_views = page_views
    return clock, passes


@pytest.mark.asyncio
async def test_the_first_pass_after_the_start_goes_through_more_views_and_soon(cache_on, monkeypatch):
    monkeypatch.delenv("SINGLE_WORKER_EVERY_HOURS", raising=False)
    clock, passes = await _run_loop(monkeypatch, 2, ["a", "b", "c"])

    assert clock.sleeps[0] == view_cache.WARM_AFTER_START_DELAY_SECONDS
    assert clock.sleeps[1] == view_cache.WARM_EVERY_SECONDS
    assert passes[0][1] == view_cache.WARM_AFTER_START_AT_MOST
    assert passes[1][1] == view_cache.WARM_AT_MOST
    # The dashboard page's other reads are worked out after a start, not after every change.
    assert clock.page_views[:2] == [True, False]


@pytest.mark.asyncio
async def test_with_a_windowed_worker_the_first_pass_is_small_and_the_rest_waits_for_the_window(
    cache_on, monkeypatch
):
    monkeypatch.setenv("SINGLE_WORKER_EVERY_HOURS", "6")
    monkeypatch.delenv("SINGLE_WORKER_START_DELAY_SECONDS", raising=False)
    monkeypatch.delenv("SINGLE_WORKER_WINDOW_MINUTES", raising=False)
    closes = 300 + 15 * 60 + view_cache.WORKER_WINDOW_MARGIN_SECONDS
    assert view_cache.worker_window_closes_after() == closes

    # The data never changes, so only the first pass and the one after the window run.
    clock, passes = await _run_loop(monkeypatch, 30, ["a"])

    assert passes[0] == (view_cache.WARM_AFTER_START_DELAY_SECONDS, view_cache.WARM_AT_MOST)
    assert len(passes) == 2
    when, limit = passes[1]
    assert limit == view_cache.WARM_AFTER_START_AT_MOST
    assert closes <= when < closes + view_cache.WARM_EVERY_SECONDS + view_cache.WARM_AFTER_START_DELAY_SECONDS


def test_the_worker_window_is_read_from_the_entrypoints_settings(monkeypatch):
    monkeypatch.delenv("SINGLE_WORKER_EVERY_HOURS", raising=False)
    assert view_cache.worker_window_closes_after() is None
    monkeypatch.setenv("SINGLE_WORKER_EVERY_HOURS", "nope")
    assert view_cache.worker_window_closes_after() is None
    monkeypatch.setenv("SINGLE_WORKER_EVERY_HOURS", "6")
    monkeypatch.setenv("SINGLE_WORKER_START_DELAY_SECONDS", "0")
    monkeypatch.setenv("SINGLE_WORKER_WINDOW_MINUTES", "10")
    assert view_cache.worker_window_closes_after() == 600 + view_cache.WORKER_WINDOW_MARGIN_SECONDS


@pytest.mark.asyncio
async def test_a_view_asked_with_an_access_token_is_not_remembered(cache_on, client, auth_headers, test_account):
    from app.core import shared_scope

    with shared_scope.bound_to_workspace(test_account.workspace_id):
        ctx = type("Ctx", (), {"user_id": uuid.uuid4(), "id": test_account.workspace_id, "role": "owner"})()

        async def view(ctx, session):
            return {"ok": True}

        await view_cache._answer("test.view", view, ctx, {}, {"ctx": ctx, "session": None})

    assert view_cache.RECENT_KEY not in cache_on


HEAVY_VIEWS = [
    "/api/forecast/recurring",
    "/api/forecast/card-recurring",
    "/api/forecast/installments",
    "/api/forecast/card-bills",
    "/api/forecast/cash-plan",
    "/api/forecast/free-to-spend",
    "/api/forecast/income-consumption",
    "/api/forecast/budget-report",
    "/api/forecast/cashflow",
    "/api/reports/data-range",
    "/api/reports/net-worth",
    "/api/reports/income-expenses",
    "/api/reports/category-statement",
    "/api/reports/money-map",
    "/api/dashboard/summary",
    "/api/dashboard/spending-by-category",
    "/api/dashboard/monthly-trend",
    "/api/dashboard/balance-history",
    "/api/dashboard/balance-history/months",
    "/api/dashboard/projected-transactions",
    "/api/dashboard/category-average",
    "/api/dashboard/month-compare",
    "/api/dashboard/upcoming",
]


def test_every_heavy_view_is_kept():
    from fastapi.routing import APIRoute

    from app.api import dashboard, forecast, reports

    kept = {
        route.path
        for router in (forecast.router, reports.router, dashboard.router)
        for route in router.routes
        if isinstance(route, APIRoute)
        and view_cache._view_id(getattr(route.endpoint, "__wrapped__", route.endpoint)) in view_cache._views
        and hasattr(route.endpoint, "__wrapped__")
    }
    assert set(HEAVY_VIEWS) <= kept


@pytest.mark.asyncio
@pytest.mark.parametrize("path", HEAVY_VIEWS)
async def test_opening_a_view_does_not_change_the_data(
    cache_on, path, client, auth_headers, test_transactions
):
    """A view that wrote on every visit would replace the version each time
    and never be served from the cache."""
    first = await client.get(path, headers=auth_headers)
    assert first.status_code == 200, first.text
    version = _version(cache_on)
    answers = len(_answers(cache_on))

    second = await client.get(path, headers=auth_headers)

    assert second.json() == first.json()
    assert _version(cache_on) == version
    assert len(_answers(cache_on)) == answers == 1


# --- What a person does on screen: edit a transaction, open the dashboard ---------


@pytest.mark.asyncio
async def test_editing_a_transaction_shows_on_the_dashboard_at_once(
    cache_on, client, auth_headers, test_transactions
):
    """The dashboard is kept between visits, yet an edit made through the app's own
    route is on it the next time it opens: the number never stays old."""
    uber = next(t for t in test_transactions if t.description == "UBER TRIP")  # a 25.50 expense

    first = (await client.get("/api/dashboard/summary", headers=auth_headers)).json()
    again = (await client.get("/api/dashboard/summary", headers=auth_headers)).json()
    assert again == first  # the second visit is the kept answer
    assert _answers(cache_on)

    edited = await client.patch(
        f"/api/transactions/{uber.id}", headers=auth_headers, json={"amount": "1025.50"}
    )
    assert edited.status_code == 200

    after_edit = (await client.get("/api/dashboard/summary", headers=auth_headers)).json()
    assert after_edit["monthly_expenses"] == pytest.approx(first["monthly_expenses"] + 1000)

    deleted = await client.delete(f"/api/transactions/{uber.id}", headers=auth_headers)
    assert deleted.status_code == 204

    after_delete = (await client.get("/api/dashboard/summary", headers=auth_headers)).json()
    assert after_delete["monthly_expenses"] == pytest.approx(first["monthly_expenses"] - 25.50)


def test_starting_with_the_cache_on_says_so_in_the_log(monkeypatch, caplog):
    from sqlalchemy import event as sa_event

    monkeypatch.setattr(view_cache, "_installed", False)
    monkeypatch.setattr(sa_event, "listen", lambda *a, **k: None)  # leave the real sessions alone
    with caplog.at_level("INFO", logger="uvicorn.error"):
        view_cache.install()
        view_cache.install()  # a second call says nothing more

    assert [r.getMessage() for r in caplog.records].count("view cache: on (answers kept until a commit changes the data)") == 1


def test_the_start_up_line_reaches_the_output_uvicorn_writes(monkeypatch, capsys):
    """The app sets no log level, so only uvicorn's own logger prints at INFO."""
    import logging
    import logging.config

    from sqlalchemy import event as sa_event
    from uvicorn.config import LOGGING_CONFIG

    monkeypatch.setattr(view_cache, "_installed", False)
    monkeypatch.setattr(sa_event, "listen", lambda *a, **k: None)
    logging.config.dictConfig(LOGGING_CONFIG)  # what uvicorn does at start
    view_cache.install()

    assert "view cache: on" in capsys.readouterr().err


# ---------------------------------------------------------------- shared steps (ADR 0169)


@pytest.mark.asyncio
async def test_a_shared_step_is_worked_out_once_and_handed_out_as_a_copy(cache_on):
    view_cache.clear_shared()
    workspace = uuid.uuid4()
    runs = []

    async def producer():
        runs.append(1)
        return {"lines": [1, 2, 3]}

    first = await view_cache.shared_result("step", workspace, {"month": "2026-12"}, producer)
    first["lines"].append(99)  # the caller may change what it got
    second = await view_cache.shared_result("step", workspace, {"month": "2026-12"}, producer)
    assert second == {"lines": [1, 2, 3]}
    assert len(runs) == 1
    await view_cache.shared_result("step", workspace, {"month": "2027-01"}, producer)
    await view_cache.shared_result("step", uuid.uuid4(), {"month": "2026-12"}, producer)
    assert len(runs) == 3


@pytest.mark.asyncio
async def test_a_change_to_the_data_works_a_shared_step_out_again(cache_on, store):
    view_cache.clear_shared()
    workspace = uuid.uuid4()
    runs = []

    async def producer():
        runs.append(1)
        return [len(runs)]

    assert await view_cache.shared_result("step", workspace, {}, producer) == [1]
    view_cache.bump_version()
    assert await view_cache.shared_result("step", workspace, {}, producer) == [2]


@pytest.mark.asyncio
async def test_a_shared_step_is_not_kept_with_the_cache_off(monkeypatch):
    monkeypatch.setattr(get_settings(), "view_cache_enabled", False)
    view_cache.clear_shared()
    runs = []

    async def producer():
        runs.append(1)
        return 1

    await view_cache.shared_result("step", uuid.uuid4(), {}, producer)
    await view_cache.shared_result("step", uuid.uuid4(), {}, producer)
    assert len(runs) == 2


@pytest.mark.asyncio
async def test_a_failing_shared_step_keeps_nothing(cache_on):
    view_cache.clear_shared()
    workspace = uuid.uuid4()

    async def broken():
        raise ValueError("no")

    with pytest.raises(ValueError):
        await view_cache.shared_result("step", workspace, {}, broken)

    async def fine():
        return 5

    assert await view_cache.shared_result("step", workspace, {}, fine) == 5


@pytest.mark.asyncio
async def test_a_saved_budget_shows_at_once_though_the_list_is_kept(
    cache_on, client, auth_headers, test_categories
):
    month = "2026-12-01"
    empty = (await client.get("/api/budgets", headers=auth_headers, params={"month": month})).json()
    assert (await client.get("/api/budgets", headers=auth_headers, params={"month": month})).json() == empty
    assert _answers(cache_on)

    created = await client.post(
        "/api/budgets",
        headers=auth_headers,
        json={"category_id": str(test_categories[0].id), "amount": "300.00", "month": month},
    )
    assert created.status_code == 201
    after = (await client.get("/api/budgets", headers=auth_headers, params={"month": month})).json()
    assert len(after) == len(empty) + 1


@pytest.mark.asyncio
async def test_the_allocation_and_the_targets_share_one_calculation(cache_on, session, test_workspace, monkeypatch):
    from app.services import allocation_target_service, portfolio_analysis_service

    view_cache.clear_shared()
    runs = []
    real = portfolio_analysis_service._compute_allocation

    async def counting(*args, **kwargs):
        runs.append(1)
        return await real(*args, **kwargs)

    monkeypatch.setattr(portfolio_analysis_service, "_compute_allocation", counting)
    first = await portfolio_analysis_service.build_allocation(session, test_workspace.id, "USD")
    await allocation_target_service.build_targets(session, test_workspace.id, "USD")
    again = await portfolio_analysis_service.build_allocation(session, test_workspace.id, "USD")
    assert len(runs) == 1
    assert again == first
    await portfolio_analysis_service.build_allocation(session, test_workspace.id, "BRL")
    assert len(runs) == 2


def test_only_a_question_about_the_current_month_is_worked_out_ahead():
    from datetime import date

    today = date(2026, 12, 16)
    current = view_cache._is_current
    assert current({}, today)
    assert current({"month": None}, today)
    assert current({"month": "2026-12-01"}, today)
    assert not current({"month": "2026-11-01"}, today)
    assert not current({"primary_month": "2026-11-01"}, today)
    assert current({"start_date": "2026-01-01", "end_date": "2026-12-31"}, today)
    assert not current({"start_date": "2026-01-01", "end_date": "2026-11-30"}, today)
    assert current({"months": 12}, today)


def test_the_dashboard_also_works_out_the_month_before():
    from datetime import date

    today = date(2026, 12, 16)
    worth = view_cache._worth_warming
    dash = "app.api.dashboard.get_summary"
    assert worth(dash, {"month": "2026-12-01"}, today)
    assert worth(dash, {"month": "2026-11-01"}, today)
    assert not worth(dash, {"month": "2026-10-01"}, today)
    assert not worth("app.api.forecast.get_budget_report", {"month": "2026-11-01"}, today)
    assert worth(dash, {"month": "2026-12-01"}, date(2027, 1, 5))
    assert not worth(dash, {"month": "2026-11-01"}, date(2027, 1, 5))
    assert view_cache._previous_month(date(2027, 1, 5)) == "2026-12"


@pytest.mark.asyncio
async def test_a_past_month_is_not_worked_out_in_the_background(
    cache_on, calls, client, auth_headers, session, test_user, test_account
):
    await client.get("/api/forecast/budget-report", params={"month": "2020-01-01"}, headers=auth_headers)
    await client.get("/api/forecast/installments", headers=auth_headers)
    await _add_transaction(session, test_user, test_account)

    assert await view_cache.warm_once(TestSessionLocal) == 1


@pytest.mark.asyncio
async def test_the_dashboard_is_worked_out_before_the_other_views(
    cache_on, client, auth_headers, session, test_user, test_account, monkeypatch
):
    await client.get("/api/dashboard/summary", headers=auth_headers)
    await client.get("/api/forecast/installments", headers=auth_headers)  # the most recent
    await _add_transaction(session, test_user, test_account)

    worked = []
    real = view_cache._answer

    async def spy(view, *args, **kwargs):
        worked.append(view)
        return await real(view, *args, **kwargs)

    monkeypatch.setattr(view_cache, "_answer", spy)
    assert await view_cache.warm_once(TestSessionLocal, at_most=1) == 1
    assert worked[0].startswith("app.api.dashboard.")


@pytest.mark.asyncio
async def test_the_dashboard_month_before_is_worked_out_past_the_limit(
    cache_on, client, auth_headers, session, test_user, test_account, monkeypatch
):
    from app.core.app_clock import app_today

    today = app_today()
    previous = (today.replace(day=1) - __import__("datetime").timedelta(days=1)).replace(day=1)
    await client.get("/api/dashboard/summary", headers=auth_headers)
    await client.get("/api/dashboard/summary", params={"month": previous.isoformat()}, headers=auth_headers)
    await _add_transaction(session, test_user, test_account)

    worked = []
    real = view_cache._answer

    async def spy(view, func, ctx, question, *args, **kwargs):
        worked.append(question.get("month"))
        return await real(view, func, ctx, question, *args, **kwargs)

    monkeypatch.setattr(view_cache, "_answer", spy)
    assert await view_cache.warm_once(TestSessionLocal, at_most=1) == 2
    assert previous.isoformat() in worked


@pytest.fixture
def counted_reads(monkeypatch):
    """Count how many times the accounts and the transactions are read."""
    from app.services import account_service, transaction_service

    counted = {"accounts": 0, "transactions": 0}
    accounts, transactions = account_service.get_accounts, transaction_service.get_transactions

    async def counting_accounts(*args, **kwargs):
        counted["accounts"] += 1
        return await accounts(*args, **kwargs)

    async def counting_transactions(*args, **kwargs):
        counted["transactions"] += 1
        return await transactions(*args, **kwargs)

    monkeypatch.setattr(account_service, "get_accounts", counting_accounts)
    monkeypatch.setattr(transaction_service, "get_transactions", counting_transactions)
    return counted


@pytest.mark.asyncio
async def test_the_accounts_are_kept_until_the_data_changes(
    cache_on, counted_reads, client, auth_headers, session, test_user, test_account
):
    first = await client.get("/api/accounts", headers=auth_headers)
    second = await client.get("/api/accounts", headers=auth_headers)
    assert first.status_code == second.status_code == 200
    assert second.json() == first.json()
    assert counted_reads["accounts"] == 1

    await _add_transaction(session, test_user, test_account)
    third = await client.get("/api/accounts", headers=auth_headers)
    assert counted_reads["accounts"] == 2
    assert third.status_code == 200


@pytest.mark.asyncio
async def test_a_transaction_list_is_kept_but_a_search_never_is(
    cache_on, counted_reads, client, auth_headers, session, test_user, test_account
):
    await _add_transaction(session, test_user, test_account)
    first = await client.get("/api/transactions", params={"limit": 50}, headers=auth_headers)
    second = await client.get("/api/transactions", params={"limit": 50}, headers=auth_headers)
    assert first.status_code == second.status_code == 200
    assert second.json() == first.json() and first.json()["items"]
    assert counted_reads["transactions"] == 1

    await client.get("/api/transactions", params={"q": "Coff"}, headers=auth_headers)
    await client.get("/api/transactions", params={"q": "Coff"}, headers=auth_headers)
    assert counted_reads["transactions"] == 3

    await _add_transaction(session, test_user, test_account, "Tea")
    changed = await client.get("/api/transactions", params={"limit": 50}, headers=auth_headers)
    assert counted_reads["transactions"] == 4
    assert len(changed.json()["items"]) == len(first.json()["items"]) + 1


@pytest.mark.asyncio
async def test_the_transaction_lists_are_not_remembered_for_the_background_pass(
    cache_on, counted_reads, client, auth_headers, test_account
):
    await client.get("/api/transactions", params={"limit": 50}, headers=auth_headers)
    await client.get("/api/accounts", headers=auth_headers)
    remembered = [entry for entry in await view_cache._redis().hgetall(view_cache.RECENT_KEY)]
    views = {json.loads(entry)["view"] for entry in remembered}
    assert "app.api.accounts.list_accounts" in views
    assert "app.api.transactions.list_transactions" not in views


@pytest.mark.asyncio
async def test_what_the_dashboard_page_also_asks_for_is_worked_out_after_a_start(
    cache_on, client, auth_headers, session, test_user, test_account, monkeypatch
):
    await client.get("/api/dashboard/summary", headers=auth_headers)
    await client.get("/api/forecast/cash-plan", headers=auth_headers)
    await client.get("/api/forecast/installments", headers=auth_headers)
    await client.get("/api/reports/net-worth", headers=auth_headers)
    await client.get("/api/forecast/income-consumption", headers=auth_headers)  # not on the dashboard page
    await _add_transaction(session, test_user, test_account)

    worked = []
    real = view_cache._answer

    async def spy(view, *args, **kwargs):
        worked.append(view)
        return await real(view, *args, **kwargs)

    monkeypatch.setattr(view_cache, "_answer", spy)
    # Without the page's views (a pass after a change) only the dashboard's own come first.
    assert await view_cache.warm_once(TestSessionLocal, at_most=1) == 1
    assert worked == ["app.api.dashboard.get_summary"]

    await _add_transaction(session, test_user, test_account)
    worked.clear()
    assert await view_cache.warm_once(TestSessionLocal, at_most=1, with_page_views=True) == 4
    assert worked[0].startswith("app.api.dashboard.")
    assert set(worked[1:]) == {
        "app.api.forecast.get_cash_plan",
        "app.api.forecast.get_installments",
        "app.api.reports.get_net_worth",
    }


@pytest.mark.asyncio
async def test_the_dashboards_many_questions_do_not_take_the_places_of_its_pages_reads(
    cache_on, client, auth_headers, session, test_user, test_account, monkeypatch
):
    # In production the dashboard alone asks a couple of dozen questions; the
    # reads its page also asks for must still get their places (ADR 0193).
    monkeypatch.setattr(view_cache, "DASHBOARD_WARM_AT_MOST", 3)
    for day in range(1, 6):
        await client.get("/api/dashboard/summary", params={"balance_date": f"2020-01-0{day}"}, headers=auth_headers)
    await client.get("/api/forecast/cash-plan", headers=auth_headers)
    await client.get("/api/forecast/installments", headers=auth_headers)
    await client.get("/api/reports/net-worth", headers=auth_headers)
    await _add_transaction(session, test_user, test_account)

    worked = []
    real = view_cache._answer

    async def spy(view, *args, **kwargs):
        worked.append(view)
        return await real(view, *args, **kwargs)

    monkeypatch.setattr(view_cache, "_answer", spy)
    assert await view_cache.warm_once(TestSessionLocal, at_most=1, with_page_views=True) == 6
    assert [v for v in worked if v.startswith("app.api.dashboard.")] == ["app.api.dashboard.get_summary"] * 3
    assert {
        "app.api.forecast.get_cash_plan",
        "app.api.forecast.get_installments",
        "app.api.reports.get_net_worth",
    } <= set(worked)

    # A pass after a change still works out the dashboard's own only.
    await _add_transaction(session, test_user, test_account)
    worked.clear()
    await view_cache.warm_once(TestSessionLocal, at_most=1)
    assert worked and all(v.startswith("app.api.dashboard.") for v in worked)
async def test_an_accounts_summary_is_kept_until_the_data_changes(
    cache_on, monkeypatch, client, auth_headers, session, test_user, test_account
):
    from app.services import account_service

    reads = []
    real = account_service.get_account_summary

    async def counting(*args, **kwargs):
        reads.append(1)
        return await real(*args, **kwargs)

    monkeypatch.setattr(account_service, "get_account_summary", counting)
    url = f"/api/accounts/{test_account.id}/summary"
    first = await client.get(url, headers=auth_headers)
    second = await client.get(url, headers=auth_headers)
    assert first.status_code == second.status_code == 200
    assert second.json() == first.json()
    assert len(reads) == 1

    await _add_transaction(session, test_user, test_account)
    await client.get(url, headers=auth_headers)
    assert len(reads) == 2

    # Never remembered for the background pass: its dates vary without bound.
    remembered = {json.loads(e)["view"] for e in await view_cache._redis().hgetall(view_cache.RECENT_KEY)}
    assert "app.api.accounts.get_account_summary" not in remembered


@pytest.mark.asyncio
async def test_the_log_names_the_table_that_replaced_the_data_version(
    cache_on, session, test_user, test_account, caplog
):
    caplog.set_level("INFO", logger="uvicorn.error")
    await _add_transaction(session, test_user, test_account)
    lines = [r.getMessage() for r in caplog.records if "data version replaced" in r.getMessage()]
    assert lines and "transactions" in lines[-1]


@pytest.mark.asyncio
async def test_the_log_lists_the_views_that_were_warmed_with_their_filters(
    cache_on, calls, client, auth_headers, session, test_user, test_account, caplog
):
    await client.get("/api/forecast/installments", headers=auth_headers)
    await _add_transaction(session, test_user, test_account)
    caplog.set_level("INFO", logger="uvicorn.error")
    caplog.clear()

    assert await view_cache.warm_once(TestSessionLocal) == 1
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("view cache: warmed")]
    assert len(lines) == 1 and "forecast" in lines[0]


@pytest.mark.asyncio
async def test_a_version_replaced_by_another_process_is_logged(cache_on, caplog):
    caplog.set_level("INFO", logger="uvicorn.error")
    await view_cache.data_version()
    view_cache.bump_version()  # this process's own change is not "another process"
    await view_cache.data_version()
    assert not [r for r in caplog.records if "replaced by another process" in r.getMessage()]

    view_cache._redis_sync().set(view_cache.VERSION_KEY, "written-by-the-worker")
    await view_cache.data_version()
    lines = [r.getMessage() for r in caplog.records if "replaced by another process" in r.getMessage()]
    assert len(lines) == 1

    await view_cache.data_version()  # read again, no new line
    assert len([r for r in caplog.records if "replaced by another process" in r.getMessage()]) == 1


def test_a_miss_after_the_warm_up_says_which_part_of_the_key_differs(caplog):
    caplog.set_level("INFO", logger="uvicorn.error")
    view_cache._warmed_parts.clear()
    view_cache._reported_misses.clear()
    warmed = {"data version": "aaaa", "timezone": "UTC", "role": "owner"}
    asked = {"data version": "aaaa", "timezone": "America/Sao_Paulo", "role": "owner"}

    view_cache._note_warmed("app.api.dashboard.get_summary", {"month": "2026-12-01"}, warmed)
    view_cache._report_miss("app.api.dashboard.get_summary", {"month": "2026-12-01"}, asked)
    view_cache._report_miss("app.api.dashboard.get_summary", {"month": "2026-12-01"}, asked)

    lines = [r.getMessage() for r in caplog.records if "a request missed" in r.getMessage()]
    assert len(lines) == 1  # said once per question
    assert "timezone: UTC -> America/Sao_Paulo" in lines[0]
    assert "role" not in lines[0].split("differs in")[1]

    # A question the background pass never worked out says nothing.
    caplog.clear()
    view_cache._report_miss("app.api.dashboard.other", {}, asked)
    assert not [r for r in caplog.records if "a request missed" in r.getMessage()]


@pytest.mark.asyncio
async def test_the_warm_line_says_how_long_each_view_took(
    cache_on, calls, client, auth_headers, session, test_user, test_account, caplog
):
    await client.get("/api/forecast/installments", headers=auth_headers)
    await _add_transaction(session, test_user, test_account)
    caplog.set_level("INFO", logger="uvicorn.error")
    caplog.clear()

    await view_cache.warm_once(TestSessionLocal)
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("view cache: warmed"))
    import re

    # With the timing switch on (ADR 0197) it also says what the view read.
    assert re.search(r"\(\d+\.\ds(, rows=\d+ kb=\d+\.\d)?\)", line)


def test_a_dashboard_miss_says_why_it_was_not_worked_out_ahead(caplog):
    caplog.set_level("INFO", logger="uvicorn.error")
    view_cache._warmed_parts.clear()
    view_cache._reported_misses.clear()
    parts = {"data version": "aaaa"}

    view_cache._report_miss("app.api.dashboard.get_summary", {"month": "2020-01-01"}, parts)
    view_cache._report_miss("app.api.dashboard.get_summary", {"month": "2020-01-01"}, parts)  # once
    view_cache._report_miss("app.api.dashboard.get_summary", {"month": None}, parts)
    view_cache._report_miss("app.api.forecast.get_cash_plan", {}, parts)  # not the dashboard: silent

    lines = [r.getMessage() for r in caplog.records if "a dashboard request missed" in r.getMessage()]
    assert len(lines) == 2
    assert "not the current month" in lines[0]
    assert "not among the views worked out ahead of time" in lines[1]
    assert not [r for r in caplog.records if "get_cash_plan" in r.getMessage()]


@pytest.mark.asyncio
@pytest.mark.parametrize("zone", [None, "America/Sao_Paulo", "Pacific/Auckland"])
async def test_a_request_finds_what_the_background_pass_worked_out(
    cache_on, calls, client, auth_headers, session, test_user, test_account, test_workspace, zone
):
    """The background pass and a request must file an answer under the same
    key, whatever the workspace's timezone."""
    test_workspace.timezone = zone
    await session.commit()

    await client.get("/api/forecast/installments", headers=auth_headers)  # remembered
    await _add_transaction(session, test_user, test_account)  # the data version changes
    before = len(calls)
    assert await view_cache.warm_once(TestSessionLocal) == 1
    assert len(calls) == before + 1  # the pass worked it out

    await client.get("/api/forecast/installments", headers=auth_headers)
    assert len(calls) == before + 1  # the request found it kept


@pytest.mark.asyncio
async def test_a_viewer_finds_what_the_background_pass_worked_out(
    cache_on, calls, client, viewer_auth_headers, session, test_user, test_account
):
    await client.get("/api/forecast/installments", headers=viewer_auth_headers)
    await _add_transaction(session, test_user, test_account)
    before = len(calls)
    assert await view_cache.warm_once(TestSessionLocal) == 1
    await client.get("/api/forecast/installments", headers=viewer_auth_headers)
    assert len(calls) == before + 1


@pytest.mark.asyncio
async def test_the_background_pass_files_its_answers_under_the_application_timezone(
    cache_on, calls, client, auth_headers, session, test_user, test_account, monkeypatch
):
    """The application's saved timezone differs from the server's: a request
    has the saved one, so the pass must work under it, or its answers are
    never found."""
    from zoneinfo import ZoneInfo

    from app.core import app_clock
    from app.models.app_settings import AppSetting

    monkeypatch.setattr(app_clock, "environment_timezone", lambda: ZoneInfo("UTC"))
    session.add(AppSetting(key="timezone", value="Pacific/Auckland"))
    await session.commit()
    app_clock.invalidate_timezone_cache()

    await client.get("/api/forecast/installments", headers=auth_headers)  # remembered
    await _add_transaction(session, test_user, test_account)  # the data version changes
    before = len(calls)
    assert await view_cache.warm_once(TestSessionLocal) == 1
    assert len(calls) == before + 1

    await client.get("/api/forecast/installments", headers=auth_headers)
    assert len(calls) == before + 1  # found what the pass worked out


def test_the_same_question_asked_by_two_people_is_not_mistaken_for_one(caplog):
    caplog.set_level("INFO", logger="uvicorn.error")
    view_cache._warmed_parts.clear()
    view_cache._reported_misses.clear()
    question = {"month": "2026-12-01"}
    other = {"data version": "aaaa", "user": "u1", "workspace": "w1", "timezone": "UTC"}
    mine = {"data version": "aaaa", "user": "u2", "workspace": "w2", "timezone": "UTC"}

    view_cache._note_warmed("app.api.dashboard.get_summary", question, other)
    view_cache._report_miss("app.api.dashboard.get_summary", question, mine)

    lines = [r.getMessage() for r in caplog.records if "missed" in r.getMessage()]
    # Warmed for the other person only: for this one it is a question nobody worked out.
    assert len(lines) == 1 and "a dashboard request missed" in lines[0]
    assert "the key differs" not in lines[0]


@pytest.mark.asyncio
async def test_opening_a_new_row_keeps_every_view_but_the_list_that_shows_the_marker(
    cache_on, counted_reads, client, auth_headers, session, test_user, test_account
):
    # A synced row starts unread; opening it clears the marker (ADR 0195).
    row = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_account.workspace_id,
        account_id=test_account.id, description="Synced", amount=Decimal("10.00"), currency="BRL",
        date=date(2026, 12, 1), type="debit", source="sync", is_read=False,
    )
    session.add(row)
    await session.commit()

    await client.get("/api/forecast/installments", headers=auth_headers)
    await client.get("/api/accounts", headers=auth_headers)
    first = await client.get("/api/transactions", params={"limit": 50}, headers=auth_headers)
    assert [r["is_read"] for r in first.json()["items"]] == [False]
    assert counted_reads["accounts"] == 1 and counted_reads["transactions"] == 1
    version = await view_cache.data_version()

    opened = await client.patch(f"/api/transactions/{row.id}/read", headers=auth_headers)
    assert opened.status_code == 200

    # Nothing but the list is worked out again, and the list shows the marker cleared.
    assert await view_cache.data_version() == version
    await client.get("/api/accounts", headers=auth_headers)
    assert counted_reads["accounts"] == 1
    again = await client.get("/api/transactions", params={"limit": 50}, headers=auth_headers)
    assert [r["is_read"] for r in again.json()["items"]] == [True]
    assert counted_reads["transactions"] == 2

    # A real edit still drops everything.
    await client.patch(f"/api/transactions/{row.id}", json={"description": "Renamed"}, headers=auth_headers)
    assert await view_cache.data_version() != version


@pytest.mark.asyncio
async def test_a_view_named_in_the_skip_setting_is_left_to_whoever_opens_it(
    cache_on, calls, client, auth_headers, session, test_user, test_account, monkeypatch
):
    """ADR 0208: the cash plan is not worked out ahead of time, but the other views are."""
    await client.get("/api/forecast/cash-plan", headers=auth_headers)
    await client.get("/api/forecast/installments", headers=auth_headers)
    await _add_transaction(session, test_user, test_account)

    monkeypatch.setattr(view_cache.get_settings(), "view_cache_warm_skip", "get_cash_plan, get_free_to_spend")
    worked = []
    real = view_cache._answer

    async def spy(view, *args, **kwargs):
        worked.append(view)
        return await real(view, *args, **kwargs)

    monkeypatch.setattr(view_cache, "_answer", spy)
    assert await view_cache.warm_once(TestSessionLocal, with_page_views=True) == 1
    assert worked == ["app.api.forecast.get_installments"]

    # Opened later, it is worked out then, as any other view.
    assert (await client.get("/api/forecast/cash-plan", headers=auth_headers)).status_code == 200


@pytest.mark.asyncio
async def test_by_default_every_recent_view_is_worked_out(
    cache_on, client, auth_headers, session, test_user, test_account
):
    await client.get("/api/forecast/cash-plan", headers=auth_headers)
    await client.get("/api/forecast/installments", headers=auth_headers)
    await _add_transaction(session, test_user, test_account)
    assert await view_cache.warm_once(TestSessionLocal) == 2


@pytest.mark.asyncio
async def test_the_cash_history_is_kept_but_not_worked_out_again_ahead_of_time(
    cache_on, client, auth_headers, session, test_user, test_account
):
    """ADR 0219: it reads months of movements for a choice made now and then,
    and the Cash flow report no screen reads any more is not kept at all."""
    assert (await client.get("/api/forecast/cash-plan/history", headers=auth_headers)).status_code == 200
    assert (await client.get("/api/reports/cash-flow", headers=auth_headers)).status_code == 200
    await _add_transaction(session, test_user, test_account)

    assert await view_cache.warm_once(TestSessionLocal) == 0
