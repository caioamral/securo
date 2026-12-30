"""The top figures of the cached screens, kept when they change (ADR 0198)."""

from __future__ import annotations

import timeit
import uuid
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import event, func, select

from app.core import database, view_cache
from app.core.config import get_settings
from app.models.number_history import NumberHistory
from app.models.transaction import Transaction
from app.services import number_history_service
from tests.conftest import TestSessionLocal, engine
from tests.test_view_cache import cache_on, store  # noqa: F401  (fixtures)


@pytest_asyncio.fixture
async def cache_only(cache_on, monkeypatch):  # noqa: F811
    """The view cache on over an in-memory Redis (the fixture of its own tests)."""
    monkeypatch.setattr(database, "async_session_maker", TestSessionLocal)
    monkeypatch.setattr(number_history_service, "SETTLE_SECONDS", 0.05)
    number_history_service.reset()
    yield cache_on
    await number_history_service.flush()
    number_history_service.reset()


@pytest_asyncio.fixture
async def history_on(cache_only, monkeypatch):
    monkeypatch.setattr(get_settings(), "number_history_enabled", True)
    yield cache_only


async def _rows() -> list[NumberHistory]:
    async with TestSessionLocal() as session:
        return list((await session.execute(select(NumberHistory).order_by(NumberHistory.recorded_at))).scalars())


async def _add_transaction(session, user, account) -> None:
    session.add(
        Transaction(
            id=uuid.uuid4(), user_id=user.id, workspace_id=account.workspace_id, account_id=account.id,
            description="Coffee", amount=Decimal("10.00"), currency="BRL", date=date(2026, 12, 1),
            type="debit", source="manual",
        )
    )
    await session.commit()


@pytest.mark.asyncio
async def test_a_screen_worked_out_keeps_its_figures_once(history_on, client, auth_headers, test_account):
    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()

    rows = await _rows()
    assert len(rows) == 1
    assert rows[0].values["remaining_total"] == "0"
    assert rows[0].code_version == view_cache.code_version()
    assert rows[0].data_version


@pytest.mark.asyncio
async def test_a_kept_answer_writes_and_queues_nothing(history_on, client, auth_headers, test_account):
    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()

    queue = number_history_service._queue
    before = queue.qsize() if queue else 0
    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()

    assert (queue.qsize() if queue else 0) == before == 0
    assert len(await _rows()) == 1


@pytest.mark.asyncio
async def test_a_recalculation_that_changed_nothing_writes_nothing(
    history_on, client, auth_headers, session, test_user, test_account
):
    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()
    # New data replaces the version, so the screen is worked out again: same figures.
    await _add_transaction(session, test_user, test_account)
    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()

    assert len(await _rows()) == 1


@pytest.mark.asyncio
async def test_after_a_restart_the_last_row_stops_a_duplicate(history_on, client, auth_headers, test_account):
    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()
    for key in [k for k in history_on if k.startswith(number_history_service.LAST_KEY_PREFIX)]:
        del history_on[key]  # Redis forgot
    view_cache.bump_version()

    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()

    assert len(await _rows()) == 1


@pytest.mark.asyncio
async def test_a_change_in_the_figures_is_kept_as_a_second_row(history_on, monkeypatch, client, auth_headers, test_account):
    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()
    view = next(v for v in number_history_service._extractors if v.endswith("get_installments"))
    monkeypatch.setitem(number_history_service._extractors, view, lambda answer: {"remaining_total": Decimal("5.50")})
    view_cache.bump_version()

    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()

    rows = await _rows()
    assert [r.values["remaining_total"] for r in rows] == ["0", "5.50"]


@pytest.mark.asyncio
async def test_the_switch_off_keeps_nothing(cache_only, client, auth_headers, test_account):
    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()

    assert await _rows() == []
    assert number_history_service._queue is None


@pytest.mark.asyncio
async def test_a_demo_workspace_keeps_nothing(history_on, client, auth_headers, test_account):
    from app.models.workspace import Workspace

    async with TestSessionLocal() as session:
        workspace = await session.get(Workspace, test_account.workspace_id)
        assert workspace is not None
        workspace.is_demo = True
        await session.commit()
    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()

    assert await _rows() == []


@pytest.mark.asyncio
async def test_an_instance_running_the_demo_still_keeps_its_own_history(history_on, monkeypatch, client, auth_headers, test_account):
    monkeypatch.setattr(get_settings(), "demo_enabled", True)
    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()

    assert len(await _rows()) == 1


@pytest.mark.asyncio
async def test_writing_history_does_not_replace_the_data_version(history_on, client, auth_headers, test_account):
    await client.get("/api/forecast/installments", headers=auth_headers)
    version = history_on.get(view_cache.VERSION_KEY)
    await number_history_service.flush()

    assert len(await _rows()) == 1
    assert history_on.get(view_cache.VERSION_KEY) == version


@pytest.mark.asyncio
async def test_an_extractor_that_fails_does_not_break_the_answer(history_on, monkeypatch, client, auth_headers, test_account):
    def boom(answer):
        raise ValueError("nope")

    for view in list(number_history_service._extractors):
        monkeypatch.setitem(number_history_service._extractors, view, boom)

    response = await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()

    assert response.status_code == 200
    assert await _rows() == []


@pytest.mark.asyncio
async def test_a_full_queue_drops_the_record_without_waiting(history_on, monkeypatch):
    monkeypatch.setattr(number_history_service, "QUEUE_MAX", 1)
    number_history_service.reset()
    number_history_service.register("v", lambda answer: {"n": 1})
    # A consumer that never frees the queue.
    release = __import__("asyncio").Event()

    async def stuck(batch):
        await release.wait()

    monkeypatch.setattr(number_history_service, "_write", stuck)
    ws = uuid.uuid4()
    for i in range(5):
        number_history_service.note("v", ws, {"i": i}, object(), "dv", "cv")  # never raises
    release.set()
    await number_history_service.flush()


def test_the_extractors_read_the_top_figures_with_no_query_and_fast():
    items = [
        SimpleNamespace(
            kind="habit" if i % 2 else "subscription", is_active=True, maturity="emerging",
            monthly_cost=Decimal("10.10"), annual_cost=Decimal("121.20"), hidden=False,
        )
        for i in range(5000)
    ]
    # What was marked "not this" is in no figure (ADR 0235).
    items += [
        SimpleNamespace(
            kind=kind, is_active=True, maturity="emerging",
            monthly_cost=Decimal("999"), annual_cost=Decimal("999"), hidden=True,
        )
        for kind in ("habit", "subscription")
    ]
    answer = SimpleNamespace(items=items, not_this=["a:habit"])

    figures = number_history_service.card_recurring_toplines(answer)
    # The fastest of a few runs, with the garbage collector off: a single
    # timing on a busy CI runner measures the runner, not the extractor.
    took = min(timeit.repeat(lambda: number_history_service.card_recurring_toplines(answer), number=1, repeat=5))

    assert took < 0.05
    assert figures["habits_active"] == 2500
    assert figures["habits_monthly_active"] == Decimal("25250.00")
    assert figures["subscriptions_active"] == 2500
    assert figures["subscriptions_monthly"] == Decimal("25250.00")
    assert figures.pop(number_history_service.MARKS)
    assert all(isinstance(v, (Decimal, int)) for v in figures.values())


@pytest.mark.asyncio
async def test_the_screen_asks_the_database_the_same_with_history_on_or_off(
    cache_only, monkeypatch, client, auth_headers, test_account
):
    """The figures are read off the answer and written after it: the request's
    own statements do not change (the consumer's use its own connection)."""

    async def statements() -> int:
        seen: list[str] = []

        def record(conn, cursor, statement, *args):
            seen.append(statement)

        view_cache.bump_version()
        event.listen(engine.sync_engine, "before_cursor_execute", record)
        try:
            response = await client.get("/api/forecast/card-recurring", headers=auth_headers)
            assert response.status_code == 200
            # The consumer's own statements are on the same engine: only the
            # request's are counted.
            before_flush = len([q for q in seen if "number_history" not in q])
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", record)
        await number_history_service.flush()
        return before_flush

    monkeypatch.setattr(get_settings(), "number_history_enabled", False)
    off = await statements()
    monkeypatch.setattr(get_settings(), "number_history_enabled", True)
    number_history_service.reset()
    on = await statements()
    number_history_service.reset()

    assert on == off


@pytest.mark.asyncio
async def test_retention_drops_rows_older_than_a_year(history_on, test_workspace):
    from datetime import datetime, timedelta, timezone

    async with TestSessionLocal() as session:
        for days in (400, 10):
            session.add(
                NumberHistory(
                    workspace_id=test_workspace.id, view="v", question={}, question_key="k",
                    values={"n": "1"}, code_version="c", data_version="d",
                    recorded_at=datetime.now(timezone.utc) - timedelta(days=days),
                )
            )
        await session.commit()
        number_history_service._last_retention = None
        await number_history_service._retention(session)
        left = (await session.execute(select(func.count()).select_from(NumberHistory))).scalar_one()

    assert left == 1


# ---------------------------------------------------------------- variation


def test_variations_name_the_figures_past_the_limit_biggest_first():
    before = {"a": "100.00", "b": "10", "c": "0", "d": "50", "only_before": "5"}
    after = {"a": "130.00", "b": "7", "c": "9", "d": "55", "only_after": "5"}

    found = number_history_service.variations(before, after, 20)

    # a +30%, b -30%; c was zero (no share), d +10% is under the limit.
    assert [(v["name"], v["percent"]) for v in found] == [("a", "30"), ("b", "-30")]
    assert number_history_service.variations(before, after, 50) == []


@pytest.mark.asyncio
async def test_a_figure_past_the_limit_raises_one_notice_when_it_is_written(
    history_on, monkeypatch, session, client, auth_headers, test_account, test_user
):
    from app.models.notification import Notification

    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()
    view = next(v for v in number_history_service._extractors if v.endswith("get_installments"))
    monkeypatch.setitem(number_history_service._extractors, view, lambda answer: {"remaining_total": Decimal("0")})
    view_cache.bump_version()
    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()
    monkeypatch.setitem(number_history_service._extractors, view, lambda answer: {"remaining_total": Decimal("100")})
    view_cache.bump_version()
    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()
    # 0 -> 100 has no share to measure: no notice yet.
    monkeypatch.setitem(number_history_service._extractors, view, lambda answer: {"remaining_total": Decimal("150")})
    view_cache.bump_version()
    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()

    session.expire_all()
    notices = list((await session.execute(select(Notification).where(Notification.kind == "number_varied"))).scalars())
    assert len(notices) == 1
    data = notices[0].data
    assert data["screen"] == "get_installments"
    assert data["figures"] == [{"name": "remaining_total", "before": "100", "after": "150", "percent": "50"}]


@pytest.mark.asyncio
async def test_the_limit_at_zero_turns_the_notice_off(
    history_on, monkeypatch, session, client, auth_headers, test_account
):
    from app.models.notification import Notification

    monkeypatch.setattr(get_settings(), "number_history_variation_percent", 0)
    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()
    view = next(v for v in number_history_service._extractors if v.endswith("get_installments"))
    monkeypatch.setitem(number_history_service._extractors, view, lambda answer: {"remaining_total": Decimal("100")})
    view_cache.bump_version()
    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()
    monkeypatch.setitem(number_history_service._extractors, view, lambda answer: {"remaining_total": Decimal("900")})
    view_cache.bump_version()
    await client.get("/api/forecast/installments", headers=auth_headers)
    await number_history_service.flush()

    assert (await session.execute(select(func.count()).select_from(Notification))).scalar_one() == 0
    assert len(await _rows()) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("redis_forgets", [False, True])
async def test_marking_a_row_not_this_takes_it_out_of_the_history_with_no_notice(
    redis_forgets, history_on, session, client, auth_headers, test_user, test_workspace
):
    from app.core.app_clock import app_today
    from app.models.account import Account
    from app.models.notification import Notification

    card = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Card",
        type="credit_card", balance=Decimal("0"), currency=test_workspace.default_currency,
    )
    session.add(card)
    await session.flush()
    # Read now: `notices` expires these rows.
    ids = dict(user_id=test_user.id, workspace_id=test_workspace.id, account_id=card.id)
    currency = test_workspace.default_currency

    # A habit needs two months in a row: the last day of the one before, and today.
    last_month, today = app_today().replace(day=1) - timedelta(days=1), app_today()

    async def buy(description: str, amount: str, day: date) -> None:
        session.add(Transaction(
            id=uuid.uuid4(), **ids,
            description=description, amount=Decimal(amount), date=day, effective_date=day, type="debit",
            source="manual", currency=currency, status="posted",
        ))
        await session.commit()

    async def read() -> dict:
        await client.get("/api/forecast/card-recurring", headers=auth_headers)
        await number_history_service.flush()
        if redis_forgets:
            history_on.clear()
        return (await _rows())[-1].values

    async def mark(key: str) -> None:
        done = await client.put(
            "/api/forecast/card-recurring/hidden", headers=auth_headers, json={"keys": [key], "hidden": True}
        )
        assert done.status_code == 200

    async def notices() -> int:
        session.expire_all()
        query = select(func.count()).select_from(Notification).where(Notification.kind == "number_varied")
        return (await session.execute(query)).scalar_one()

    # Uneven amounts: the same price two months running would read as a subscription.
    for shop, first, second in (("CANTINA AURORA", "80.00", "120.00"), ("LIVRARIA BOREAL", "700.00", "1100.00")):
        await buy(shop, first, last_month)
        await buy(shop, second, today)
    before = await read()

    listed = (await client.get("/api/forecast/card-recurring", headers=auth_headers)).json()["items"]
    big = next(i["key"] for i in listed if i["brand"].startswith("livraria"))
    await mark(big)
    after = await read()
    assert Decimal(after["habits_spent_12m"]) == Decimal("200.00") < Decimal(before["habits_spent_12m"])
    assert await notices() == 0

    # A change in the data warns as before.
    await buy("CANTINA AURORA", "400.00", today)
    await read()
    assert await notices() == 1
    if not redis_forgets:
        # A mark that moves no figure is remembered all the same.
        await mark("nothing:habit")
        await read()
        await buy("CANTINA AURORA", "900.00", today)
        await read()
        assert await notices() == 2
