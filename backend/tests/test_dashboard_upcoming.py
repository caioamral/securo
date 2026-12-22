"""The dashboard's "what is coming" card: dated flows from the cash plan, up to the end of the month."""
import uuid
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.models.category import Category
from app.models.recurring_transaction import RecurringTransaction
from app.schemas.dashboard import UpcomingItem
from app.services import upcoming_service
from app.services.upcoming_service import _side, clean_title, get_upcoming, window_end
from tests.test_card_recurring import _tx
from tests.test_cash_plan import _card_tx, _workspace

NOV = date(2026, 11, 5)


@pytest.mark.parametrize(
    "today,expected",
    [
        (date(2026, 12, 1), date(2026, 12, 31)),
        (date(2026, 12, 21), date(2026, 12, 31)),
        # The last ten days of the month reach the 10th of the next one.
        (date(2026, 12, 22), date(2027, 1, 10)),
        (date(2026, 12, 31), date(2027, 1, 10)),
        (date(2026, 6, 21), date(2026, 7, 10)),
        (date(2026, 6, 20), date(2026, 6, 30)),
        # February, 28 days: the last ten start on the 19th.
        (date(2026, 2, 18), date(2026, 2, 28)),
        (date(2026, 2, 19), date(2026, 3, 10)),
    ],
)
def test_the_window_reaches_next_month_only_in_the_last_ten_days(today, expected):
    assert window_end(today) == expected


def test_the_banks_prefixes_are_dropped_from_a_name():
    assert clean_title("Pagamento de conta CELESC") == "CELESC"
    assert clean_title("PAGAMENTO COM PIX Arlete") == "Arlete"
    assert clean_title("Pix - Alan") == "Alan"
    assert clean_title("Parcela White Tower") == "Parcela White Tower"
    assert clean_title("Pix -") == "Pix -"


def _item(day, title, amount):
    return UpcomingItem(date=day, title=title, kind="dated", amount=Decimal(amount))


def test_a_side_shows_its_first_flows_and_totals_the_rest_without_grouping():
    items = [
        _item(date(2026, 12, 7), "HS Consórcios", "615.00"),
        _item(date(2026, 12, 7), "HS Consórcios", "615.00"),
        _item(date(2026, 12, 7), "ISOALAVANCA", "750.00"),
        _item(date(2026, 12, 5), "Fatura", "10927.48"),
        _item(date(2026, 12, 10), "ROCHA", "3300.54"),
        _item(date(2026, 12, 10), "CELESC", "196.89"),
    ]

    side = _side(items, 4)

    # By date, and on the same day the larger amount first; each flow is a line of its own.
    assert [(i.date.day, i.title) for i in side.items] == [
        (5, "Fatura"), (7, "ISOALAVANCA"), (7, "HS Consórcios"), (7, "HS Consórcios"),
    ]
    assert side.hidden_count == 2
    assert side.hidden_total == Decimal("3497.43")
    assert side.total == Decimal("16404.91")


def test_a_side_with_few_flows_hides_nothing():
    side = _side([_item(date(2026, 12, 7), "Pix", "10.00")], 2)

    assert side.hidden_count == 0 and side.hidden_total == Decimal("0")
    assert side.total == Decimal("10.00")


@pytest.mark.asyncio
async def test_the_card_lists_dated_flows_bills_and_names_the_category(session):
    user_id, ws, checking, _, card = await _workspace(session)
    category = Category(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Moradia", icon="home", color="#000000")
    session.add(category)
    session.add(_tx(user_id, ws, checking, "Salário", "8000.00", date(2026, 10, 1), type="credit"))
    session.add(_card_tx(user_id, ws, card, "MERCADO", "1200.00", date(2026, 10, 25)))
    session.add(
        RecurringTransaction(
            id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=checking.id,
            description="Pagamento de conta ALUGUEL", amount=Decimal("2000.00"), currency="BRL", type="debit",
            frequency="monthly", day_of_month=20, start_date=date(2026, 1, 1), next_occurrence=date(2026, 11, 20),
            is_active=True, category_id=category.id,
        )
    )
    await session.commit()

    result = await get_upcoming(session, ws.id, today=NOV)

    assert result.window_end == date(2026, 11, 30)
    assert [(i.date, i.title, i.kind, i.amount) for i in result.outflow.items] == [
        (date(2026, 11, 10), "Card", "bill", Decimal("1200.00")),
        (date(2026, 11, 20), "ALUGUEL", "dated", Decimal("2000.00")),
    ]
    assert result.outflow.items[1].subtitle == "Moradia"
    assert result.outflow.total == Decimal("3200.00")
    assert result.outflow.hidden_count == 0
    assert result.inflow.items == []


@pytest.mark.asyncio
async def test_a_flow_past_the_window_is_left_out(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Salário", "8000.00", date(2026, 10, 1), type="credit"))
    session.add(
        RecurringTransaction(
            id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=checking.id,
            description="Plano", amount=Decimal("100.00"), currency="BRL", type="debit", frequency="monthly",
            day_of_month=12, start_date=date(2026, 1, 1), next_occurrence=date(2026, 12, 12), is_active=True,
        )
    )
    await session.commit()

    in_november = await get_upcoming(session, ws.id, today=NOV)
    # On the 22nd the window runs to the 10th of the next month: the 12th is still out.
    late = await get_upcoming(session, ws.id, today=date(2026, 11, 22))

    assert in_november.outflow.items == [] and late.outflow.items == []
    assert upcoming_service.window_end(date(2026, 11, 22)) == date(2026, 12, 10)


@pytest.mark.asyncio
async def test_the_route_answers_for_the_callers_workspace(client: AsyncClient, auth_headers):
    response = await client.get("/api/dashboard/upcoming", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert set(body) >= {"currency", "today", "window_end", "outflow", "inflow"}
    assert set(body["outflow"]) == {"total", "items", "hidden_count", "hidden_total"}
