"""The month's result "up to day N": this month so far against the previous one up to the same day."""
from datetime import date

import pytest
from httpx import AsyncClient

from app.services import dashboard_service
from app.services.dashboard_service import get_month_compare, get_summary
from tests.test_dashboard_service import _add_txn, _make_account


def _today(monkeypatch, day: date):
    monkeypatch.setattr(dashboard_service, "app_today", lambda: day)


async def _flows(session, test_user, rows):
    account = await _make_account(session, test_user.id, "Compare")
    for amount, kind, when in rows:
        await _add_txn(session, test_user.id, account.id, amount, kind, when)
    return account


async def test_the_previous_month_stops_at_the_same_day(session, test_user, test_workspace, monkeypatch):
    _today(monkeypatch, date(2026, 12, 22))
    await _flows(session, test_user, [
        (1000, "credit", date(2026, 12, 5)),
        (300, "debit", date(2026, 12, 10)),
        (900, "credit", date(2026, 11, 5)),
        (200, "debit", date(2026, 11, 22)),
        # After the 22nd: in November's whole month, out of its "up to the 22nd".
        (5000, "debit", date(2026, 11, 23)),
        (7000, "credit", date(2026, 11, 30)),
    ])

    got = await get_month_compare(session, test_workspace.id, test_user.id)

    assert (got.through_day, got.previous_through_day) == (22, 22)
    assert (got.income, got.expenses, got.result) == (1000.0, 300.0, 700.0)
    assert (got.previous_income, got.previous_expenses, got.previous_result) == (900.0, 200.0, 700.0)


async def test_this_month_so_far_is_the_summarys_own_number(session, test_user, test_workspace, monkeypatch):
    _today(monkeypatch, date(2026, 12, 22))
    await _flows(session, test_user, [
        (1234.56, "credit", date(2026, 12, 2)),
        (234.5, "debit", date(2026, 12, 9)),
        (50, "debit", date(2026, 12, 22)),
    ])

    got = await get_month_compare(session, test_workspace.id, test_user.id)
    summary = await get_summary(session, test_workspace.id, test_user.id, date(2026, 12, 1))

    assert got.income == pytest.approx(summary.monthly_income_primary)
    assert got.expenses == pytest.approx(summary.monthly_expenses_primary)


async def test_a_whole_past_month_is_the_summarys_own_number(session, test_user, test_workspace, monkeypatch):
    _today(monkeypatch, date(2026, 12, 22))
    await _flows(session, test_user, [
        (900, "credit", date(2026, 11, 5)),
        (200, "debit", date(2026, 11, 29)),
        (7000, "credit", date(2026, 11, 30)),
        (80, "debit", date(2026, 10, 31)),
        (60, "credit", date(2026, 10, 3)),
    ])

    got = await get_month_compare(session, test_workspace.id, test_user.id, date(2026, 11, 1))
    nov = await get_summary(session, test_workspace.id, test_user.id, date(2026, 11, 1))
    oct_ = await get_summary(session, test_workspace.id, test_user.id, date(2026, 10, 1))

    # November is over, so it is read whole, and so is October, a day longer.
    assert got.through_day == 30 and got.previous_through_day == 31
    assert got.income == pytest.approx(nov.monthly_income_primary)
    assert got.expenses == pytest.approx(nov.monthly_expenses_primary)
    assert got.previous_income == pytest.approx(oct_.monthly_income_primary)
    assert got.previous_expenses == pytest.approx(oct_.monthly_expenses_primary)


async def test_a_short_previous_month_is_read_whole(session, test_user, test_workspace, monkeypatch):
    _today(monkeypatch, date(2027, 3, 30))
    await _flows(session, test_user, [
        (100, "debit", date(2027, 3, 29)),
        (40, "debit", date(2027, 2, 28)),
        (60, "debit", date(2027, 2, 27)),
    ])

    got = await get_month_compare(session, test_workspace.id, test_user.id)

    assert (got.through_day, got.previous_through_day) == (30, 28)
    assert got.expenses == 100.0
    assert got.previous_expenses == 100.0


async def test_new_year_looks_back_to_december(session, test_user, test_workspace, monkeypatch):
    _today(monkeypatch, date(2027, 1, 10))
    await _flows(session, test_user, [
        (500, "credit", date(2027, 1, 3)),
        (70, "debit", date(2026, 12, 9)),
        (90, "debit", date(2026, 12, 20)),
    ])

    got = await get_month_compare(session, test_workspace.id, test_user.id)

    assert got.income == 500.0
    assert got.previous_expenses == 70.0


async def test_opening_balance_and_pending_future_rows_stay_out(session, test_user, test_workspace, monkeypatch):
    _today(monkeypatch, date(2026, 12, 22))
    account = await _make_account(session, test_user.id, "Compare")
    await _add_txn(session, test_user.id, account.id, 9000, "credit", date(2026, 12, 1), source="opening_balance")
    await _add_txn(session, test_user.id, account.id, 100, "debit", date(2026, 12, 20))
    await _add_txn(session, test_user.id, account.id, 777, "debit", date(2026, 12, 28), status="pending")

    got = await get_month_compare(session, test_workspace.id, test_user.id)

    assert (got.income, got.expenses) == (0.0, 100.0)


async def test_a_future_month_has_nothing_yet(session, test_user, test_workspace, monkeypatch):
    _today(monkeypatch, date(2026, 12, 22))
    await _flows(session, test_user, [(100, "debit", date(2026, 12, 3))])

    got = await get_month_compare(session, test_workspace.id, test_user.id, date(2027, 2, 1))

    assert (got.through_day, got.income, got.expenses, got.previous_expenses) == (0, 0.0, 0.0, 0.0)


async def test_the_route_returns_the_comparison(client: AsyncClient, auth_headers, test_account):
    res = await client.get("/api/dashboard/month-compare", headers=auth_headers)

    assert res.status_code == 200
    body = res.json()
    assert set(body) == {
        "currency", "month", "through_day", "previous_through_day", "income", "expenses",
        "result", "previous_income", "previous_expenses", "previous_result",
    }
