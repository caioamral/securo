"""Each category's average over the six closed months, for the dashboard card."""
from datetime import date
from decimal import Decimal

from httpx import AsyncClient

from app.services import budget_service
from app.services.budget_service import get_budget_suggestions, get_category_averages
from tests.test_dashboard_service import _add_txn, _make_account, _make_category

TODAY = date(2026, 12, 22)
CLOSED = [date(2026, month, 10) for month in (6, 7, 8, 9, 10, 11)]


def _today(monkeypatch, day: date = TODAY):
    monkeypatch.setattr(budget_service, "app_today", lambda: day)


async def _spending(session, test_user, name, rows):
    account = await _make_account(session, test_user.id, f"Average {name}")
    category = await _make_category(session, test_user.id, name)
    for amount, kind, when in rows:
        await _add_txn(session, test_user.id, account.id, amount, kind, when, category_id=category.id)
    return account, category


def _of(response, category):
    return next((item for item in response.items if item.category_id == str(category.id)), None)


async def test_the_average_is_the_six_closed_months_divided_by_six(session, test_user, test_workspace, monkeypatch):
    _today(monkeypatch)
    _, food = await _spending(session, test_user, "Food", [
        (100, "debit", CLOSED[0]),
        (200, "debit", CLOSED[2]),
        (300, "debit", CLOSED[5]),
        # The month in progress and the seventh month back stay out.
        (9000, "debit", date(2026, 12, 5)),
        (9000, "debit", date(2026, 5, 31)),
    ])

    got = await get_category_averages(session, test_workspace.id, test_user.id)

    assert got.months_analyzed == 6
    assert (_of(got, food).average, _of(got, food).months_with_spend) == (100.0, 3)


async def test_two_months_with_spending_are_no_average(session, test_user, test_workspace, monkeypatch):
    _today(monkeypatch)
    _, gifts = await _spending(session, test_user, "Gifts", [
        (100, "debit", CLOSED[1]), (50, "debit", CLOSED[1]), (80, "debit", CLOSED[4]),
    ])

    got = await get_category_averages(session, test_workspace.id, test_user.id)

    assert (_of(got, gifts).average, _of(got, gifts).months_with_spend) == (None, 2)


async def test_money_back_comes_off_and_a_refunded_month_has_no_spending(session, test_user, test_workspace, monkeypatch):
    _today(monkeypatch)
    _, pet = await _spending(session, test_user, "Pet", [
        (100, "debit", CLOSED[0]), (100, "debit", CLOSED[1]), (100, "debit", CLOSED[2]),
        (60, "debit", CLOSED[3]), (60, "credit", CLOSED[3]),
        (40, "credit", CLOSED[2]),
    ])

    got = await get_category_averages(session, test_workspace.id, test_user.id)

    assert _of(got, pet).months_with_spend == 3
    assert _of(got, pet).average == 43.33  # (300 - 40) / 6


async def test_the_total_is_the_budget_suggestions_own(session, test_user, test_workspace, monkeypatch):
    _today(monkeypatch)
    _, rent = await _spending(session, test_user, "Rent", [(1000, "debit", when) for when in CLOSED])

    got = await get_category_averages(session, test_workspace.id, test_user.id)
    budget = await get_budget_suggestions(session, test_workspace.id, test_user.id, months=6)
    suggestion = next(s for s in budget.suggestions if s.category_id == rent.id)

    assert _of(got, rent).average == float(suggestion.total_spent / Decimal(6))


async def test_an_account_filter_reads_only_those_accounts(session, test_user, test_workspace, monkeypatch):
    _today(monkeypatch)
    account, food = await _spending(session, test_user, "Food", [(100, "debit", when) for when in CLOSED])
    other = await _make_account(session, test_user.id, "Other")
    for when in CLOSED:
        await _add_txn(session, test_user.id, other.id, 500, "debit", when, category_id=food.id)

    got = await get_category_averages(session, test_workspace.id, test_user.id, account_ids=[account.id])

    assert _of(got, food).average == 100.0


async def test_a_past_month_is_set_against_the_six_before_it(session, test_user, test_workspace, monkeypatch):
    _today(monkeypatch)
    _, food = await _spending(session, test_user, "Food", [
        (60, "debit", date(2026, 3, 1)), (60, "debit", date(2026, 4, 1)), (60, "debit", date(2026, 8, 31)),
        (9000, "debit", date(2026, 9, 1)),
    ])

    got = await get_category_averages(session, test_workspace.id, test_user.id, date(2026, 9, 1))

    assert _of(got, food).average == 30.0


async def test_the_route_answers(client: AsyncClient, auth_headers, test_account):
    res = await client.get("/api/dashboard/category-average", headers=auth_headers)

    assert res.status_code == 200
    assert set(res.json()) == {"month", "months_analyzed", "items"}
