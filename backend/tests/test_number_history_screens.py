"""The figures each other screen keeps (ADR 0198, 0231)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.services import number_history_service
from tests.test_number_history import _rows, cache_only, history_on  # noqa: F401  (fixtures)
from tests.test_view_cache import cache_on, store  # noqa: F401  (fixtures)

SCREENS = {
    "get_cash_plan": ("/api/forecast/cash-plan", "end_of_month"),
    "get_budget_report": ("/api/forecast/budget-report", "actual_outflow"),
    "get_income_consumption": ("/api/forecast/income-consumption", "consumption"),
    "get_category_statement": ("/api/reports/category-statement", "expenses"),
    "get_money_map": ("/api/reports/money-map", "surplus"),
    "get_debt_overview": ("/api/forecast/debts", "total_debt"),
    "budget_comparison": ("/api/budgets/comparison", "budgeted"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("screen", list(SCREENS))
async def test_each_screen_keeps_its_head_figures(history_on, client, auth_headers, test_account, screen):  # noqa: F811
    url, figure = SCREENS[screen]
    response = await client.get(url, headers=auth_headers)
    assert response.status_code == 200
    await number_history_service.flush()

    rows = [r for r in await _rows() if r.view.endswith(f".{screen}")]
    assert len(rows) == 1
    Decimal(rows[0].values[figure])
    assert number_history_service.PERIOD not in rows[0].values


@pytest.mark.asyncio
async def test_another_month_shown_with_the_same_month_in_the_answer_is_one_series(
    history_on, client, auth_headers, test_account  # noqa: F811
):
    await client.get("/api/budgets/comparison?month=2026-11-01", headers=auth_headers)
    await client.get("/api/budgets/comparison?month=2026-12-01", headers=auth_headers)
    await number_history_service.flush()

    rows = await _rows()
    assert sorted(r.question["period"] for r in rows) == ["2026-11", "2026-12"]
    assert len({r.question_key for r in rows}) == 2


@pytest.mark.asyncio
async def test_a_screen_narrowed_to_some_accounts_keeps_nothing(history_on, client, auth_headers, test_account):  # noqa: F811
    await client.get(f"/api/reports/money-map?account_ids={test_account.id}", headers=auth_headers)
    await number_history_service.flush()

    assert await _rows() == []


def _card(*bills):
    return {"bills": [{"status": s, "due_date": d, "projected_total": Decimal(t)} for s, d, t in bills]}


def test_card_bills_add_the_open_bill_and_the_next_one_of_each_card():
    figures = number_history_service.card_bills_toplines(
        {
            "cards": [
                _card(("future", date(2027, 2, 5), "30"), ("open", date(2027, 1, 5), "100"), ("future", date(2027, 3, 5), "7")),
                _card(("open", date(2027, 1, 10), "50"), ("closed", date(2026, 12, 10), "999")),
            ]
        }
    )

    assert figures == {"_period": "2027-01-10", "current_bills": Decimal("150"), "next_bills": Decimal("30")}


def test_a_figure_still_adding_up_this_month_is_not_warned_about():
    before = {"actual_outflow": "100", "planned_outflow": "100"}
    after = {"actual_outflow": "900", "planned_outflow": "900"}

    assert [v["name"] for v in number_history_service.variations(before, after, 20)] == ["planned_outflow"]
