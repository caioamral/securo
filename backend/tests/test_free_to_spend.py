"""Free to spend until the end of the month (ADR 0085): cash basis, from the cash plan."""
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.core.app_clock import app_today
from app.models.goal import Goal
from app.models.recurring_transaction import RecurringTransaction
from app.services.free_to_spend_service import build_free_to_spend
from app.services.loan_schedule import add_months
from tests.test_card_recurring import _tx
from tests.test_cash_plan import _card_tx, _workspace

# A day between the card's close (the 3rd) and its due date (the 10th).
NOV = date(2026, 11, 5)
TODAY = app_today()


def _rent(user_id, ws, checking, amount="2000.00"):
    return RecurringTransaction(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=checking.id,
        description="Rent", amount=Decimal(amount), currency="BRL", type="debit", frequency="monthly",
        day_of_month=20, start_date=date(2026, 1, 1), next_occurrence=date(2026, 11, 20), is_active=True,
    )


def _salary(user_id, ws, checking, on, amount="3720.00", **extra):
    return RecurringTransaction(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=checking.id,
        description="Aluguel recebido", amount=Decimal(amount), currency="BRL", type="credit",
        frequency="monthly", day_of_month=on.day, start_date=date(2026, 1, 1), next_occurrence=on,
        is_active=True, **extra,
    )


def _goal(user_id, ws, name, target, target_date, status="active"):
    return Goal(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name=name,
        target_amount=Decimal(target), current_amount=Decimal("0"), initial_amount=Decimal("0"),
        currency="BRL", target_date=target_date, tracking_type="manual", status=status, position=0,
    )


@pytest.mark.asyncio
async def test_the_free_amount_is_the_money_less_bills_commitments_and_goals(session):
    user_id, ws, checking, _, card = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Salário", "8000.00", date(2026, 10, 1), type="credit"))
    # The bill closed on the 3rd, due on the 10th: it falls due this month.
    session.add(_card_tx(user_id, ws, card, "MERCADO", "1200.00", date(2026, 10, 25)))
    session.add(_rent(user_id, ws, checking))
    await session.commit()

    result = await build_free_to_spend(session, ws.id, user_id, reference_date=NOV)

    assert result.available_now == Decimal("8000.00")
    [bill] = result.bills
    assert bill.due_date == date(2026, 11, 10) and bill.amount == Decimal("1200.00")
    assert [(c.name, c.amount) for c in result.commitments] == [("Rent", Decimal("2000.00"))]
    assert result.free == Decimal("4800.00")
    # 26 days from the 5th to the 30th, today included.
    assert result.days_left == 26
    assert result.per_day == Decimal("184.62")
    assert result.month_end == date(2026, 11, 30)


@pytest.mark.asyncio
async def test_a_purchase_on_a_bill_due_next_month_does_not_reduce_this_months_free(session):
    user_id, ws, checking, _, card = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Salário", "8000.00", date(2026, 10, 1), type="credit"))
    session.add(_card_tx(user_id, ws, card, "MERCADO", "1200.00", date(2026, 10, 25)))
    # After the close on the 3rd: lands on the bill due on 10 December.
    session.add(_card_tx(user_id, ws, card, "LOJA", "300.00", date(2026, 11, 4)))
    await session.commit()

    result = await build_free_to_spend(session, ws.id, user_id, reference_date=NOV)

    assert result.free == Decimal("6800.00")  # 8000 less the November bill only
    assert result.next_cycle_card == Decimal("300.00")
    assert result.next_month == date(2026, 12, 1)


@pytest.mark.asyncio
async def test_a_month_that_owes_more_than_the_accounts_hold_is_negative_with_no_daily_figure(session):
    user_id, ws, checking, _, card = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Salário", "500.00", date(2026, 10, 1), type="credit"))
    session.add(_rent(user_id, ws, checking))
    await session.commit()

    result = await build_free_to_spend(session, ws.id, user_id, reference_date=NOV)

    assert result.free == Decimal("-1500.00")
    assert result.per_day is None


@pytest.mark.asyncio
async def test_a_goal_with_a_date_sets_its_monthly_contribution_aside(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Salário", "5000.00", TODAY - timedelta(days=2), type="credit"))
    session.add(_goal(user_id, ws, "Reserva", "3000.00", add_months(TODAY, 3)))
    await session.commit()

    result = await build_free_to_spend(session, ws.id, user_id, reference_date=TODAY)

    [goal] = result.goals
    assert goal.name == "Reserva" and goal.amount == Decimal("1000.00")
    assert result.goals_total == Decimal("1000.00")
    assert result.free == result.available_now - Decimal("1000.00") - result.bills_total - result.commitments_total


@pytest.mark.asyncio
async def test_goals_without_a_date_or_not_active_set_nothing_aside(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Salário", "5000.00", TODAY - timedelta(days=2), type="credit"))
    session.add(_goal(user_id, ws, "No date", "3000.00", None))
    session.add(_goal(user_id, ws, "Paused", "3000.00", add_months(TODAY, 3), status="paused"))
    session.add(_goal(user_id, ws, "Late", "3000.00", TODAY - timedelta(days=10)))
    await session.commit()

    result = await build_free_to_spend(session, ws.id, user_id, reference_date=TODAY)

    assert result.goals == [] and result.goals_total == Decimal("0.00")


@pytest.mark.asyncio
async def test_the_route_reads_only_the_callers_workspace(client: AsyncClient, auth_headers, session):
    other_user, other_ws, other_checking, _, _ = await _workspace(session)
    session.add(_tx(other_user, other_ws, other_checking, "Salário", "99999.00", TODAY, type="credit"))
    await session.commit()

    response = await client.get("/api/forecast/free-to-spend", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert Decimal(body["available_now"]) != Decimal("99999.00")
    assert set(body) >= {"free", "per_day", "bills", "commitments", "goals", "next_cycle_card", "days_left"}


@pytest.mark.asyncio
async def test_income_still_to_come_this_month_is_listed_but_not_added_to_the_free_amount(session):
    user_id, ws, checking, _, card = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Salário", "500.00", date(2026, 10, 1), type="credit"))
    session.add(_rent(user_id, ws, checking))
    session.add(_salary(user_id, ws, checking, date(2026, 11, 15)))
    await session.commit()

    result = await build_free_to_spend(session, ws.id, user_id, reference_date=NOV)

    assert result.free == Decimal("-1500.00")  # the 3720 is not counted
    [item] = result.incoming
    assert (item.name, item.date, item.amount) == ("Aluguel recebido", date(2026, 11, 15), Decimal("3720.00"))
    assert result.incoming_total == Decimal("3720.00")
    assert result.free_with_incoming == Decimal("2220.00")


@pytest.mark.asyncio
async def test_income_outside_the_month_or_already_past_is_left_out(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Salário", "500.00", date(2026, 10, 1), type="credit"))
    session.add(_salary(user_id, ws, checking, date(2026, 12, 15)))  # next month
    await session.commit()

    result = await build_free_to_spend(session, ws.id, user_id, reference_date=NOV)

    assert result.incoming == []
    assert result.incoming_total == Decimal("0.00")
    assert result.free_with_incoming is None


@pytest.mark.asyncio
async def test_spent_so_far_leaves_out_investments_own_moves_and_asset_payments(session):
    from app.models.asset import Asset
    from app.models.category import Category

    user_id, ws, checking, savings, _ = await _workspace(session)
    today = date(2026, 11, 20)

    def category(name, transfer=False, two_sided=False):
        return Category(
            id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name=name,
            treat_as_transfer=transfer, separate_directions=two_sided,
        )

    food = category("Food")
    investing = category("Aplicação", transfer=True, two_sided=True)
    assets = category("Investimentos não financeiros", transfer=True, two_sided=True)
    own = category("PIX entre contas próprias", transfer=True)
    consortium = Asset(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Consórcio", type="consortium",
        currency="BRL", valuation_method="contributions", purchase_price=Decimal("10000.00"),
        purchase_date=date(2026, 1, 1), position=0,
    )
    session.add_all([food, investing, assets, own, consortium])
    session.add(_tx(user_id, ws, checking, "Salário", "20000.00", date(2026, 11, 1), type="credit"))
    # Spending: a purchase from the account and a bill paid.
    session.add(_tx(user_id, ws, checking, "MERCADO", "300.00", date(2026, 11, 3), category_id=food.id))
    session.add(_tx(user_id, ws, checking, "PAGAMENTO FATURA OUTRO BANCO", "900.00", date(2026, 11, 9)))
    # Money set aside in a savings box and moved between one's own accounts.
    session.add(_tx(user_id, ws, checking, "Dinheiro reservado", "5000.00", date(2026, 11, 10), category_id=investing.id))
    session.add(_tx(user_id, ws, checking, "PIX MESMA TITULARIDADE", "400.00", date(2026, 11, 12), category_id=own.id))
    session.add(_tx(user_id, ws, savings, "PIX MESMA TITULARIDADE", "400.00", date(2026, 11, 12), type="credit", category_id=own.id))
    # Paid into an asset: a consortium's installment, filed as an investment,
    # and a property's installment left in a spending category.
    session.add(_tx(user_id, ws, checking, "CONSORCIO", "615.00", date(2026, 11, 7), category_id=assets.id, asset_id=consortium.id))
    session.add(_tx(user_id, ws, checking, "CONSTRUTORA", "1776.48", date(2026, 11, 7), category_id=food.id, asset_id=consortium.id))
    await session.commit()

    result = await build_free_to_spend(session, ws.id, user_id, reference_date=today)

    assert result.spent_so_far == Decimal("1200.00")
    assert result.committed_so_far == Decimal("2391.48")
    # The cash plan still shows every real that left the accounts.
    from app.services.cash_plan_service import build_cash_plan

    month = (await build_cash_plan(session, ws.id, reference_date=today)).months[0]
    assert month.done_spending == Decimal("1200.00")
    assert month.done_committed == Decimal("2391.48")
    assert month.done_outflow == Decimal("8591.48")


@pytest.mark.asyncio
async def test_a_deposit_linked_to_a_reserve_is_moved_not_committed(session):
    """A reserve is money put away (ADR 0202): linked to it or not, its
    deposit is neither spending nor committed."""
    from app.models.asset import Asset
    from app.models.category import Category

    user_id, ws, checking, _, _ = await _workspace(session)
    today = date(2026, 11, 20)
    investing = Category(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Aplicação",
        treat_as_transfer=True, separate_directions=True,
    )
    food = Category(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Food")
    reserve = Asset(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Casamento", type="investment",
        currency="BRL", valuation_method="manual", source="pluggy",
        external_id="reserve:acc:wedding:BRL",
        external_metadata={"type": "FIXED_INCOME", "subtype": "RESERVE"}, position=0,
    )
    session.add_all([investing, food, reserve])
    session.add(_tx(user_id, ws, checking, "Salário", "20000.00", date(2026, 11, 1), type="credit"))
    session.add(_tx(user_id, ws, checking, "Dinheiro reservado Casamento", "5000.00", date(2026, 11, 10),
                    category_id=investing.id, asset_id=reserve.id))
    # Filed in a category that spends: still money put away once linked.
    session.add(_tx(user_id, ws, checking, "Dinheiro reservado Casamento", "700.00", date(2026, 11, 11),
                    category_id=food.id, asset_id=reserve.id))
    await session.commit()

    result = await build_free_to_spend(session, ws.id, user_id, reference_date=today)

    assert result.spent_so_far == Decimal("0.00")
    assert result.committed_so_far == Decimal("0.00")
