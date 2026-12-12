"""Closing a month (ADR 0086): how it went, what changed in it, and the next
month's budget written as month overrides."""
import uuid
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.app_clock import app_today
from app.models.budget import Budget
from app.models.category import Category
from app.models.month_close import MonthClose
from app.models.recurring_transaction import RecurringTransaction
from app.schemas.month_close import MonthCloseDecisions, MonthCloseRequest
from app.services import budget_service
from app.services.loan_schedule import add_months
from app.services.month_close_service import (
    MonthNotClosable,
    build_month_close,
    close_month,
    pending_month,
)
from tests.test_card_recurring import _tx
from tests.test_cash_plan import _budget, _card_tx, _category, _workspace

NOV = date(2026, 11, 5)
OCT = date(2026, 10, 1)
DEC = date(2026, 12, 1)


@pytest.mark.asyncio
async def test_the_summary_and_the_categories_furthest_from_their_budget(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    food, fun, bus = (_category(user_id, ws, n) for n in ("Mercado", "Lazer", "Transporte"))
    session.add_all([food, fun, bus])
    session.add_all([
        _budget(user_id, ws, food, "1000.00", month=OCT),
        _budget(user_id, ws, fun, "500.00", month=OCT),
        _budget(user_id, ws, bus, "400.00", month=OCT),
    ])
    session.add(_tx(user_id, ws, checking, "Salário", "5000.00", date(2026, 10, 1), type="credit"))
    session.add(_tx(user_id, ws, checking, "SUPER", "1300.00", date(2026, 10, 8), category_id=food.id))
    session.add(_tx(user_id, ws, checking, "CINE", "200.00", date(2026, 10, 9), category_id=fun.id))
    session.add(_tx(user_id, ws, checking, "UBER", "400.00", date(2026, 10, 10), category_id=bus.id))
    await session.commit()

    result = await build_month_close(session, ws.id, OCT, reference_date=NOV)

    assert result.closable and result.closed_at is None
    assert result.next_month == date(2026, 11, 1)
    assert result.summary.planned_outflow == Decimal("1900.00")
    assert result.summary.actual_outflow == Decimal("1900.00")
    assert [(d.category_name, d.difference) for d in result.over] == [("Mercado", Decimal("300.00"))]
    assert [(d.category_name, d.difference) for d in result.under] == [("Lazer", Decimal("-300.00"))]
    # The next month resolves to the recurring defaults.
    rows = {r.category_name: r for r in result.budgets}
    assert rows["Mercado"].amount == Decimal("1000.00") and rows["Mercado"].last_actual == Decimal("1300.00")


@pytest.mark.asyncio
async def test_an_installment_purchase_whose_last_installment_was_due_in_the_month_ended(session):
    user_id, ws, _, _, card = await _workspace(session)
    # Charged on 25 September, after the close on the 3rd: due on 10 October.
    session.add(_card_tx(user_id, ws, card, "LOJA 10/10", "150.00", date(2026, 9, 25),
                         installment_number=10, total_installments=10))
    session.add(_card_tx(user_id, ws, card, "LOJA 09/10", "150.00", date(2026, 8, 25),
                         installment_number=9, total_installments=10))
    # Still running: not ended.
    session.add(_card_tx(user_id, ws, card, "OUTRA 02/05", "80.00", date(2026, 9, 25),
                         installment_number=2, total_installments=5))
    await session.commit()

    result = await build_month_close(session, ws.id, OCT, reference_date=NOV)

    [ended] = result.ended_installments
    assert ended.description == "LOJA"
    assert ended.monthly_amount == Decimal("150.00") and ended.total_installments == 10
    assert ended.on_card and ended.ended_on == date(2026, 10, 10)


@pytest.mark.asyncio
async def test_a_subscription_that_got_dearer_in_the_month_is_listed(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    series = RecurringTransaction(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=checking.id,
        description="Streaming", amount=Decimal("45.00"), currency="BRL", type="debit",
        frequency="monthly", day_of_month=15, start_date=date(2026, 6, 15),
        next_occurrence=date(2026, 11, 15), is_active=True,
    )
    session.add(series)
    for when, amount in ((date(2026, 7, 15), "40.00"), (date(2026, 8, 15), "40.00"),
                         (date(2026, 9, 15), "40.00"), (date(2026, 10, 15), "45.00")):
        session.add(_tx(user_id, ws, checking, "STREAMING", amount, when, recurring_transaction_id=series.id))
    await session.commit()

    result = await build_month_close(session, ws.id, OCT, reference_date=NOV)

    [change] = result.price_changes
    assert change.description == "Streaming"
    assert (change.previous_amount, change.current_amount) == (Decimal("40.00"), Decimal("45.00"))
    assert change.monthly_amount == Decimal("45.00") and not change.on_card
    # Not the month after.
    assert (await build_month_close(session, ws.id, date(2026, 11, 1), reference_date=DEC)).price_changes == []


@pytest.mark.asyncio
async def test_closing_writes_only_the_changed_categories_as_next_month_overrides(session):
    user_id, ws, _, _, _ = await _workspace(session)
    food, fun, savings = (_category(user_id, ws, n) for n in ("Mercado", "Lazer", "Poupança"))
    session.add_all([food, fun, savings])
    session.add_all([
        _budget(user_id, ws, food, "1000.00", month=OCT, card="600.00"),
        _budget(user_id, ws, fun, "500.00", month=OCT),
    ])
    await session.commit()
    assert (await pending_month(session, ws.id, reference_date=NOV)).month == OCT

    request = MonthCloseRequest(
        budgets=[
            {"category_id": food.id, "amount": "1000.00", "card_amount": "600.00"},  # unchanged
            {"category_id": fun.id, "amount": "350.00", "card_amount": "0"},
            {"category_id": savings.id, "amount": "150.00", "card_amount": "0"},
        ],
        decisions=MonthCloseDecisions(
            installments=[{"key": "k", "action": "save", "category_id": savings.id}],
            savings_found_monthly=Decimal("150.00"),
        ),
    )
    await close_month(session, ws.id, user_id, OCT, request, reference_date=NOV)

    overrides = (await session.execute(
        select(Budget).where(Budget.workspace_id == ws.id, Budget.is_recurring.is_(False))
    )).scalars().all()
    assert {(b.category_id, b.amount, b.month) for b in overrides} == {
        (fun.id, Decimal("350.00"), date(2026, 11, 1)),
        (savings.id, Decimal("150.00"), date(2026, 11, 1)),
    }
    # The recurring defaults, and the months after, stay as they were.
    december = await budget_service.resolved_budgets(session, ws.id, DEC)
    assert december[str(fun.id)].amount == Decimal("500.00")
    assert (await pending_month(session, ws.id, reference_date=NOV)).month is None

    # Closing again updates the override and the record, adds no row.
    request.budgets[1].amount = Decimal("300.00")
    await close_month(session, ws.id, user_id, OCT, request, reference_date=NOV)
    rows = (await session.execute(
        select(Budget).where(Budget.category_id == fun.id, Budget.is_recurring.is_(False))
    )).scalars().all()
    assert [b.amount for b in rows] == [Decimal("300.00")]
    record = (await session.execute(select(MonthClose).where(MonthClose.workspace_id == ws.id))).scalars().all()
    assert len(record) == 1 and record[0].decisions["savings_found_monthly"] == "150.00"
    closed = await build_month_close(session, ws.id, OCT, reference_date=NOV)
    assert closed.closed_at is not None and closed.decisions is not None


@pytest.mark.asyncio
async def test_a_month_not_over_cannot_be_closed_and_a_month_with_no_budget_is_not_pending(session):
    user_id, ws, _, _, _ = await _workspace(session)
    with pytest.raises(MonthNotClosable):
        await close_month(session, ws.id, user_id, date(2026, 11, 1), MonthCloseRequest(), reference_date=NOV)
    assert (await pending_month(session, ws.id, reference_date=NOV)).month is None
    assert not (await build_month_close(session, ws.id, date(2026, 11, 1), reference_date=NOV)).closable


@pytest.mark.asyncio
async def test_closing_refuses_a_category_of_another_workspace(session):
    user_id, ws, _, _, _ = await _workspace(session)
    other_user, other_ws, _, _, _ = await _workspace(session)
    theirs = _category(other_user, other_ws, "Deles")
    session.add(theirs)
    await session.commit()
    request = MonthCloseRequest(budgets=[{"category_id": theirs.id, "amount": "10.00"}])
    with pytest.raises(ValueError):
        await close_month(session, ws.id, user_id, OCT, request, reference_date=NOV)


@pytest.mark.asyncio
async def test_the_routes_read_close_and_keep_viewers_out(
    client: AsyncClient, session, test_user, test_workspace, auth_headers, viewer_auth_headers
):
    last = add_months(app_today().replace(day=1), -1)
    food = Category(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Mercado")
    session.add(food)
    session.add(Budget(user_id=test_user.id, workspace_id=test_workspace.id, category_id=food.id,
                       amount=Decimal("800.00"), month=last, is_recurring=True, currency="BRL"))
    await session.commit()

    pending = await client.get("/api/budgets/close/pending", headers=auth_headers)
    assert pending.status_code == 200 and pending.json()["month"] == last.isoformat()

    opened = await client.get(f"/api/budgets/close/{last.isoformat()}", headers=auth_headers)
    assert opened.status_code == 200
    assert [r["category_name"] for r in opened.json()["budgets"]] == ["Mercado"]

    payload = {"budgets": [{"category_id": str(food.id), "amount": "700.00", "card_amount": "0"}]}
    denied = await client.post(f"/api/budgets/close/{last.isoformat()}", json=payload, headers=viewer_auth_headers)
    assert denied.status_code == 403

    bad = {"budgets": [{"category_id": str(food.id), "amount": "100.00", "card_amount": "200.00"}]}
    assert (await client.post(f"/api/budgets/close/{last.isoformat()}", json=bad, headers=auth_headers)).status_code == 422

    current = app_today().replace(day=1).isoformat()
    assert (await client.post(f"/api/budgets/close/{current}", json=payload, headers=auth_headers)).status_code == 409

    closed = await client.post(f"/api/budgets/close/{last.isoformat()}", json=payload, headers=auth_headers)
    assert closed.status_code == 200 and closed.json()["closed_at"]
    assert (await client.get("/api/budgets/close/pending", headers=auth_headers)).json()["month"] is None


@pytest.mark.asyncio
async def test_a_subscription_that_got_cheaper_is_listed_with_what_it_saves(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    series = RecurringTransaction(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=checking.id,
        description="Academia", amount=Decimal("89.90"), currency="BRL", type="debit",
        frequency="monthly", day_of_month=10, start_date=date(2026, 6, 10),
        next_occurrence=date(2026, 11, 10), is_active=True,
    )
    session.add(series)
    for when, amount in ((date(2026, 7, 10), "119.90"), (date(2026, 8, 10), "119.90"),
                         (date(2026, 9, 10), "119.90"), (date(2026, 10, 10), "89.90")):
        session.add(_tx(user_id, ws, checking, "ACADEMIA", amount, when, recurring_transaction_id=series.id))
    await session.commit()

    [change] = (await build_month_close(session, ws.id, OCT, reference_date=NOV)).price_changes

    assert change.direction == "down"
    assert change.monthly_saving == Decimal("30.00")


@pytest.mark.asyncio
async def test_the_decisions_of_earlier_closings_add_up_and_a_cancelled_one_that_still_charges_is_flagged(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    streaming = RecurringTransaction(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=checking.id,
        description="Streaming", amount=Decimal("45.00"), currency="BRL", type="debit",
        frequency="monthly", day_of_month=15, start_date=date(2026, 6, 15),
        next_occurrence=date(2027, 1, 15), is_active=True,
    )
    session.add(streaming)
    # Said to be cancelled when closing October, but still charged in December.
    session.add(_tx(user_id, ws, checking, "STREAMING", "45.00", date(2026, 12, 15), recurring_transaction_id=streaming.id))
    await session.commit()
    decisions = MonthCloseDecisions(
        subscriptions=[
            {"recurring_id": streaming.id, "action": "cancel", "description": "Streaming", "monthly_amount": "45.00"},
            {"recurring_id": uuid.uuid4(), "kind": "cheaper", "action": "lower", "description": "Academia", "monthly_amount": "10.00"},
            {"recurring_id": uuid.uuid4(), "action": "keep", "description": "Nuvem", "monthly_amount": "50.00"},
        ],
        installments=[{"key": "k", "action": "save", "description": "Notebook", "monthly_amount": "150.00"}],
        savings_found_monthly=Decimal("205.00"),
    )
    await close_month(session, ws.id, user_id, OCT, MonthCloseRequest(decisions=decisions), reference_date=NOV)

    # Closing December, two months after: November and December.
    savings = (await build_month_close(session, ws.id, DEC, reference_date=date(2027, 1, 5))).savings

    assert savings.since == OCT
    by_name = {i.description: i for i in savings.items}
    assert set(by_name) == {"Streaming", "Academia", "Notebook"}  # "keep" saved nothing
    assert by_name["Streaming"].accumulated == Decimal("45.00") and not by_name["Streaming"].held
    assert by_name["Streaming"].last_charge == date(2026, 12, 15)
    assert by_name["Academia"].accumulated == Decimal("20.00")
    assert by_name["Notebook"].accumulated == Decimal("300.00")
    assert savings.monthly == Decimal("160.00")  # the cancelled one that still charges is out
    assert savings.accumulated == Decimal("365.00")
    # The month that took the decisions does not count them as achieved.
    assert (await build_month_close(session, ws.id, OCT, reference_date=NOV)).savings.items == []


def _side(user_id, ws, category, amount, direction, month=OCT, card="0"):
    budget = _budget(user_id, ws, category, amount, month=month, card=card)
    budget.direction = direction
    return budget


async def _two_sided(session):
    """Someone's purchases paid for and her payments back, kept apart
    (ADR 0107), next to an ordinary category and an income one."""
    user_id, ws, checking, _, _ = await _workspace(session)
    shay, food, salary = (_category(user_id, ws, n) for n in ("Shay", "Mercado", "Salário"))
    shay.separate_directions = True
    session.add_all([shay, food, salary])
    session.add_all([
        _side(user_id, ws, shay, "900.00", "outflow"),
        _side(user_id, ws, shay, "600.00", "inflow"),
        _budget(user_id, ws, food, "1000.00", month=OCT),
        _budget(user_id, ws, salary, "5000.00", month=OCT),
    ])
    session.add(_tx(user_id, ws, checking, "CLINICA", "850.00", date(2026, 10, 8), category_id=shay.id))
    session.add(_tx(user_id, ws, checking, "PIX SHAY", "550.00", date(2026, 10, 12), type="credit", category_id=shay.id))
    session.add(_tx(user_id, ws, checking, "SUPER", "950.00", date(2026, 10, 9), category_id=food.id))
    session.add(_tx(user_id, ws, checking, "SALARIO", "5000.00", date(2026, 10, 1), type="credit", category_id=salary.id))
    await session.commit()
    return user_id, ws, shay, food, salary


@pytest.mark.asyncio
async def test_a_category_with_separate_directions_has_a_row_per_side(session):
    _, ws, shay, food, _ = await _two_sided(session)

    result = await build_month_close(session, ws.id, OCT, reference_date=NOV)

    rows = {(r.category_name, r.direction): r for r in result.budgets}
    # The income category stays out, as before; the two-sided one shows both sides.
    assert set(rows) == {("Shay", "outflow"), ("Shay", "inflow"), ("Mercado", "auto")}
    paid, received = rows[("Shay", "outflow")], rows[("Shay", "inflow")]
    assert (paid.amount, paid.last_amount, paid.last_actual) == (
        Decimal("900.00"), Decimal("900.00"), Decimal("850.00")
    )
    assert (received.amount, received.last_amount, received.last_actual) == (
        Decimal("600.00"), Decimal("600.00"), Decimal("550.00")
    )
    assert rows[("Mercado", "auto")].last_actual == Decimal("950.00")
    # The category's rows stay together, what it pays first.
    shay_rows = [r.direction for r in result.budgets if r.category_id == shay.id]
    assert shay_rows == ["outflow", "inflow"]


@pytest.mark.asyncio
async def test_closing_writes_each_side_of_a_category_with_separate_directions(session):
    user_id, ws, shay, food, _ = await _two_sided(session)
    request = MonthCloseRequest(budgets=[
        {"category_id": shay.id, "direction": "outflow", "amount": "700.00"},
        {"category_id": shay.id, "direction": "inflow", "amount": "600.00"},  # unchanged
        {"category_id": food.id, "amount": "900.00"},
    ])

    await close_month(session, ws.id, user_id, OCT, request, reference_date=NOV)

    overrides = (await session.execute(
        select(Budget).where(Budget.workspace_id == ws.id, Budget.is_recurring.is_(False))
    )).scalars().all()
    assert {(b.category_id, b.direction, b.amount) for b in overrides} == {
        (shay.id, "outflow", Decimal("700.00")),
        (food.id, "auto", Decimal("900.00")),
    }
    november = await budget_service.resolved_budgets_by_side(session, ws.id, date(2026, 11, 1))
    assert november[(str(shay.id), "outflow")].amount == Decimal("700.00")
    assert november[(str(shay.id), "inflow")].amount == Decimal("600.00")
    assert (str(shay.id), "auto") not in november
    closed = await build_month_close(session, ws.id, OCT, reference_date=NOV)
    rows = {(r.category_name, r.direction): r.amount for r in closed.budgets}
    assert rows[("Shay", "outflow")] == Decimal("700.00")

    # Closing again changes that side's override, never the other side's.
    request.budgets[0].amount = Decimal("650.00")
    await close_month(session, ws.id, user_id, OCT, request, reference_date=NOV)
    sides = (await session.execute(
        select(Budget.direction, Budget.amount).where(Budget.category_id == shay.id, Budget.is_recurring.is_(False))
    )).all()
    assert sides == [("outflow", Decimal("650.00"))]


@pytest.mark.asyncio
async def test_closing_refuses_a_side_the_category_does_not_keep(session):
    user_id, ws, shay, food, _ = await _two_sided(session)
    for budgets in (
        [{"category_id": shay.id, "amount": "700.00"}],  # no side for a two-sided category
        [{"category_id": food.id, "direction": "outflow", "amount": "700.00"}],  # a side for a one-sided one
        [
            {"category_id": shay.id, "direction": "outflow", "amount": "700.00"},
            {"category_id": shay.id, "direction": "outflow", "amount": "500.00"},
        ],
    ):
        with pytest.raises(ValueError):
            await close_month(session, ws.id, user_id, OCT, MonthCloseRequest(budgets=budgets), reference_date=NOV)
    written = (await session.execute(
        select(Budget).where(Budget.workspace_id == ws.id, Budget.is_recurring.is_(False))
    )).scalars().all()
    assert written == []
    assert (await session.execute(select(MonthClose).where(MonthClose.workspace_id == ws.id))).first() is None


@pytest.mark.asyncio
async def test_a_month_budgeted_only_on_separate_sides_is_pending(session):
    user_id, ws, _, _, _ = await _workspace(session)
    shay = _category(user_id, ws, "Shay")
    shay.separate_directions = True
    session.add(shay)
    session.add(_side(user_id, ws, shay, "900.00", "outflow"))
    await session.commit()
    assert (await pending_month(session, ws.id, reference_date=NOV)).month == OCT
