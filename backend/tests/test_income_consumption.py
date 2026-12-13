"""Income against consumption, month by month (ADR 0082)."""
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.schemas.income_consumption import SeasonalityState, TrendDirection
from app.services.income_consumption_service import build_income_consumption
from app.services.loan_schedule import add_months
from tests.test_cash_plan import _card_tx, _category, _workspace
from tests.test_card_recurring import _tx

TODAY = date(2026, 12, 9)
NOV = date(2026, 11, 1)


def _month_day(month: date, day: int = 5) -> date:
    return month.replace(day=day)


async def _salary_and_spending(session, months: dict[date, tuple[str, str]], first_extra=None):
    """A workspace with a salary and groceries each month: {month: (salary, groceries)}."""
    user_id, ws, checking, _, card = await _workspace(session)
    salary = _category(user_id, ws, "Salary")
    groceries = _category(user_id, ws, "Groceries")
    session.add_all([salary, groceries])
    for month, (pay, spent) in months.items():
        session.add(_tx(user_id, ws, checking, "ACME", pay, _month_day(month), type="credit", category_id=salary.id))
        session.add(_tx(user_id, ws, checking, "MARKET", spent, _month_day(month, 8), category_id=groceries.id))
    return user_id, ws, checking, card, salary, groceries


@pytest.mark.asyncio
async def test_the_savings_rate_and_the_month_against_the_average(session):
    months = {add_months(NOV, -n): ("10000.00", "6000.00") for n in range(1, 7)}
    months[NOV] = ("10000.00", "6000.00")
    user_id, ws, checking, card, _, groceries = await _salary_and_spending(session, months)
    dining = _category(user_id, ws, "Dining")
    session.add(dining)
    # November: a card dinner on the 28th counts in November, though its bill comes later.
    session.add(_card_tx(user_id, ws, card, "BISTRO", "1200.00", date(2026, 11, 28), category_id=dining.id))
    # Paying the card is not consumption.
    session.add(_tx(user_id, ws, checking, "PAGAMENTO FATURA", "900.00", date(2026, 11, 10)))
    await session.commit()

    report = await build_income_consumption(session, ws.id, reference_date=TODAY)

    assert report.month == NOV  # the last closed month
    assert len(report.months) == 12 and report.months[-1].month == NOV
    nov = report.months[-1]
    assert (nov.income, nov.consumption, nov.net) == (Decimal("10000.00"), Decimal("7200.00"), Decimal("2800.00"))
    assert report.savings.rate == Decimal("0.2800")
    assert report.savings.months_6 == 6
    # Six months: 5 × 4000 + 2800 out of 60000.
    assert report.savings.average_6 == Decimal("0.3800")

    comparison = report.comparison
    assert comparison is not None and comparison.months == 6
    assert (comparison.average, comparison.actual) == (Decimal("6000.00"), Decimal("7200.00"))
    assert comparison.share == Decimal("0.2000")
    [driver] = comparison.drivers
    assert driver.category_name == "Dining" and driver.difference == Decimal("1200.00")
    assert driver.top is not None and driver.top.name == "BISTRO" and driver.top.on_card
    assert sum((d.difference for d in comparison.drivers), Decimal("0")) == comparison.difference


@pytest.mark.asyncio
async def test_a_purchase_in_installments_counts_each_installment_in_its_month(session):
    """ADR 0122: an installment counts in its own month, not the purchase whole."""
    months = {add_months(NOV, -n): ("10000.00", "6000.00") for n in range(0, 4)}
    user_id, ws, _, card, _, _ = await _salary_and_spending(session, months)
    shopping = _category(user_id, ws, "Shopping")
    session.add(shopping)
    bought = date(2026, 9, 20)
    for number in (1, 2, 3):
        session.add(
            _card_tx(
                user_id, ws, card, f"NOTEBOOK {number:02d}/10", "600.00", add_months(bought, number - 1),
                category_id=shopping.id, installment_number=number, total_installments=10,
                installment_purchase_date=bought,
            )
        )
    await session.commit()

    report = await build_income_consumption(session, ws.id, reference_date=TODAY)

    by_month = {m.month: m for m in report.months}
    assert by_month[date(2026, 9, 1)].consumption == Decimal("6600.00")
    assert by_month[date(2026, 10, 1)].consumption == Decimal("6600.00")
    assert by_month[NOV].consumption == Decimal("6600.00")
    # November's purchases: none in installments.
    assert report.new_installments is None

    september = await build_income_consumption(session, ws.id, month=date(2026, 9, 1), reference_date=TODAY)
    assert september.comparison is not None
    [driver] = [d for d in september.comparison.drivers if d.category_name == "Shopping"]
    assert driver.top is not None
    assert (driver.top.name, driver.top.amount, driver.top.installment_number, driver.top.installments) == (
        "NOTEBOOK", Decimal("600.00"), 1, 10,
    )
    # The month it was bought says what the purchase commits for the months after.
    new = september.new_installments
    assert new is not None and new.count == 1
    assert (new.total, new.this_month, new.later) == (Decimal("6000.00"), Decimal("600.00"), Decimal("5400.00"))
    [purchase] = new.purchases
    assert (purchase.name, purchase.installments, purchase.installment_amount, purchase.date, purchase.on_card) == (
        "NOTEBOOK", 10, Decimal("600.00"), bought, True,
    )


@pytest.mark.asyncio
async def test_a_category_with_money_in_and_out_apart_never_nets_one_against_the_other(session):
    """ADR 0107 and 0122: a two-sided category's inflows are income, its outflows consumption."""
    months = {NOV: ("10000.00", "6000.00")}
    user_id, ws, checking, _, _, _ = await _salary_and_spending(session, months)
    side_job = _category(user_id, ws, "Side job")
    side_job.separate_directions = True
    session.add(side_job)
    # More came in than went out: before, the category was income net of its costs.
    session.add(_tx(user_id, ws, checking, "CLIENT", "3000.00", date(2026, 11, 12), type="credit", category_id=side_job.id))
    session.add(_tx(user_id, ws, checking, "SUPPLIES", "800.00", date(2026, 11, 14), category_id=side_job.id))
    await session.commit()

    report = await build_income_consumption(session, ws.id, reference_date=TODAY)

    nov = report.months[-1]
    assert (nov.income, nov.consumption, nov.net) == (Decimal("13000.00"), Decimal("6800.00"), Decimal("6200.00"))


@pytest.mark.asyncio
async def test_the_trend_says_how_many_months_the_net_fell(session):
    spent = {8: "5700.00", 9: "6100.00", 10: "6500.00", 11: "8500.00", 7: "6000.00", 6: "6000.00"}
    months = {date(2026, m, 1): ("10000.00", v) for m, v in spent.items()}
    _, ws, *_ = await _salary_and_spending(session, months)
    await session.commit()

    report = await build_income_consumption(session, ws.id, reference_date=TODAY)

    trend = report.trend
    assert trend is not None
    assert trend.direction == TrendDirection.FALLING
    assert trend.streak == 3
    assert (trend.streak_start, trend.streak_from, trend.net_now) == (
        date(2026, 8, 1), Decimal("4300.00"), Decimal("1500.00"),
    )
    # Sep to Nov against Jun to Aug.
    assert trend.consumption_change == Decimal("0.1921")
    assert trend.income_change == Decimal("0.0000")
    assert report.months[-1].net_trend == Decimal("2966.67")


@pytest.mark.asyncio
async def test_the_months_that_weigh_wait_for_a_year_of_history(session):
    months = {date(2026, m, 1): ("10000.00", "6000.00") for m in range(4, 12)}
    _, ws, *_ = await _salary_and_spending(session, months)
    await session.commit()

    report = await build_income_consumption(session, ws.id, reference_date=TODAY)

    season = report.seasonality
    assert season.state == SeasonalityState.WAITING
    assert season.history_months == 8
    assert season.shown_from == date(2027, 4, 1)
    assert [m.month for m in season.months if m.recorded] == list(range(4, 12))


@pytest.mark.asyncio
async def test_a_year_of_history_shows_what_each_month_did(session):
    months = {add_months(NOV, -n): ("10000.00", "6000.00") for n in range(12)}
    months[date(2026, 1, 1)] = ("10000.00", "9000.00")
    user_id, ws, checking, _, _, _ = await _salary_and_spending(session, months)
    taxes = _category(user_id, ws, "Taxes")
    session.add(taxes)
    session.add(_tx(user_id, ws, checking, "IPVA", "1500.00", date(2026, 1, 20), category_id=taxes.id))
    await session.commit()

    report = await build_income_consumption(session, ws.id, reference_date=TODAY)

    season = report.seasonality
    assert season.state == SeasonalityState.ONE_YEAR
    assert season.typical == Decimal("6000.00")
    january = season.months[0]
    assert january.share == Decimal("0.7500")  # 10500 against 6000
    assert january.categories[:2] == ["Groceries", "Taxes"]
    assert season.months[5].share == Decimal("0.0000")


@pytest.mark.asyncio
async def test_the_bridge_reads_what_the_cards_still_owe_from_their_bills(session):
    months = {NOV: ("10000.00", "6000.00")}
    user_id, ws, _, card, _, _ = await _salary_and_spending(session, months)
    shop = _category(user_id, ws, "Shop")
    session.add(shop)
    session.add(_card_tx(user_id, ws, card, "SHOES", "400.00", TODAY - timedelta(days=1), category_id=shop.id))
    await session.commit()

    report = await build_income_consumption(session, ws.id, reference_date=TODAY)

    bridge = report.bridge
    assert bridge is not None
    [bill] = bridge.bills
    assert bill.account_name == "Card"
    assert bill.bought == Decimal("400.00")
    assert bridge.total == Decimal("400.00")


@pytest.mark.asyncio
async def test_the_bridge_leaves_the_later_installments_out_of_its_total(session):
    """ADR 0122: installments on later bills are not consumed yet; listed apart."""
    months = {NOV: ("10000.00", "6000.00")}
    user_id, ws, _, card, _, _ = await _salary_and_spending(session, months)
    shop = _category(user_id, ws, "Shop")
    session.add(shop)
    bought = TODAY - timedelta(days=1)
    session.add(
        _card_tx(
            user_id, ws, card, "TV 01/05", "500.00", bought, category_id=shop.id,
            installment_number=1, total_installments=5, installment_purchase_date=bought,
        )
    )
    await session.commit()

    report = await build_income_consumption(session, ws.id, reference_date=TODAY)

    bridge = report.bridge
    assert bridge is not None
    assert bridge.total == Decimal("500.00")
    assert bridge.later_installments == Decimal("2000.00")


@pytest.mark.asyncio
async def test_an_empty_workspace_has_nothing_to_compare(session):
    _, ws, *_ = await _workspace(session)
    await session.commit()

    report = await build_income_consumption(session, ws.id, reference_date=TODAY)

    assert report.first_month is None
    assert report.comparison is None and report.trend is None and report.bridge is None
    assert report.seasonality.state == SeasonalityState.WAITING
    assert all(m.before_history for m in report.months)


@pytest.mark.asyncio
async def test_the_route_reads_the_callers_workspace(client: AsyncClient, auth_headers):
    response = await client.get("/api/forecast/income-consumption", headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert len(body["months"]) == 12
    assert body["seasonality"]["state"] == "waiting"
    assert uuid.UUID(body["workspace_id"])
