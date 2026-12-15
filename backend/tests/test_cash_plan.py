"""The cash plan: liquid money day by day and month by month, card bills on their due dates."""
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.budget import Budget
from app.models.category import Category
from app.models.category_group import CategoryGroup
from app.models.recurring_transaction import RecurringTransaction
from app.models.workspace import Workspace
from app.schemas.forecast import CashPlanEventKind, FlowDirectionEnum
from app.services.cash_plan_service import TYPICAL_WINDOW_DAYS, build_cash_plan
from app.services.credit_card_service import close_date_for_bill, compute_effective_date
from app.services.loan_schedule import add_months
from tests.test_card_recurring import _tx

TODAY = app_today()
CLOSE_DAY, DUE_DAY = 3, 10


async def _workspace(session, *, cycle=True):
    user_id = uuid.uuid4()
    ws = Workspace(id=uuid.uuid4(), name="Cash WS", default_currency="BRL")
    checking = Account(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Checking",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    savings = Account(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Savings",
        type="savings", balance=Decimal("0"), currency="BRL",
    )
    card = Account(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Card",
        type="credit_card", balance=Decimal("0"), currency="BRL",
        statement_close_day=CLOSE_DAY if cycle else None,
        payment_due_day=DUE_DAY if cycle else None,
    )
    session.add_all([ws, checking, savings, card])
    await session.flush()
    return user_id, ws, checking, savings, card


def _card_tx(user_id, ws, card, description, amount, charged_on, **kw):
    tx = _tx(user_id, ws, card, description, amount, charged_on, **kw)
    if card.statement_close_day:
        tx.effective_date = compute_effective_date(charged_on, CLOSE_DAY, DUE_DAY)
    return tx


def _monthly(day, count):
    """The last `count` monthly dates on `day` (up to the 28th), the latest the most recent one up to today.

    A month back from today clamps at the end of the month (the 31st becomes the 30th, then the
    31st again) and blurs the day. A fixed day keeps the series steady, and its next date is
    always still ahead.
    """
    latest = TODAY.replace(day=day)
    if latest > TODAY:
        latest = add_months(latest, -1)
    return [add_months(latest, -k) for k in range(count)]


@pytest.mark.asyncio
async def test_the_money_available_leaves_card_debt_out(session):
    user_id, ws, checking, savings, card = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Salário", "5000.00", TODAY - timedelta(days=3), type="credit"))
    session.add(_tx(user_id, ws, savings, "Reserva", "2000.00", TODAY - timedelta(days=3), type="credit"))
    session.add(_card_tx(user_id, ws, card, "LOJA", "1000.00", TODAY - timedelta(days=2)))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    assert plan.available_now == Decimal("7000.00")
    assert plan.card_debt == Decimal("-1000.00")
    # Today's point of the month's history is the money there now.
    today_point = next(d for d in plan.days if d.date == TODAY)
    assert today_point.actual and today_point.balance == Decimal("7000.00")


@pytest.mark.asyncio
async def test_a_future_bill_adds_installments_subscriptions_and_typical_spending(session):
    user_id, ws, checking, _, card = await _workspace(session)
    # An installment purchase, 2 of 6 charged: the rest are projected.
    session.add(_card_tx(user_id, ws, card, "MAGAZINE 1/6", "300.00", add_months(TODAY, -1) - timedelta(days=1)))
    session.add(_card_tx(user_id, ws, card, "MAGAZINE 2/6", "300.00", TODAY - timedelta(days=1)))
    # A subscription billed every month, on the 15th.
    for charged_on in _monthly(15, 4):
        session.add(_card_tx(user_id, ws, card, "NETFLIX.COM", "44.90", charged_on))
    # Everyday spending, 900 in the window.
    for n in range(1, 4):
        session.add(_card_tx(user_id, ws, card, f"PADARIA {n}", "300.00", TODAY - timedelta(days=10 * n)))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    # A bill whose whole cycle is still ahead.
    due = add_months(compute_effective_date(TODAY, CLOSE_DAY, DUE_DAY), 2)
    [bill] = [b for b in plan.bills if b.due_date == due]
    assert bill.estimated and not bill.cycle_assumed
    assert bill.posted == Decimal("0.00")
    assert bill.installments == Decimal("300.00")  # one installment, never counted twice
    assert bill.subscriptions == Decimal("44.90")
    first, close = close_date_for_bill(add_months(due, -1), CLOSE_DAY), close_date_for_bill(due, CLOSE_DAY)
    expected_typical = (Decimal("900") / TYPICAL_WINDOW_DAYS * (close - first).days).quantize(Decimal("0.01"))
    assert bill.typical == expected_typical
    assert bill.amount == bill.installments + bill.subscriptions + bill.typical
    # The bill reaches the accounts on its due date, as one outflow.
    bill_events = [e for e in plan.agenda if e.kind == CashPlanEventKind.BILL]
    assert all(e.direction == FlowDirectionEnum.OUTFLOW for e in bill_events)


@pytest.mark.asyncio
async def test_a_closed_bill_is_what_the_card_holds_up_to_the_debt_owed(session):
    user_id, ws, checking, _, card = await _workspace(session)
    # Between the bill's close (the 3rd) and its due date (the 10th).
    today = date(2026, 11, 5)
    session.add(_tx(user_id, ws, checking, "Salário", "8000.00", date(2026, 10, 1), type="credit"))
    session.add(_card_tx(user_id, ws, card, "MERCADO", "1200.00", date(2026, 10, 25)))
    # Paid part of it already: only 700 is still owed on the card.
    session.add(_tx(user_id, ws, card, "PAGAMENTO RECEBIDO", "500.00", date(2026, 11, 4), type="credit"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=today)

    [bill] = [b for b in plan.bills if b.due_date == date(2026, 11, 10)]
    assert not bill.estimated
    assert bill.posted == Decimal("1200.00")
    assert bill.amount == Decimal("700.00")
    assert bill.typical == bill.installments == bill.subscriptions == Decimal("0.00")


@pytest.mark.asyncio
async def test_a_card_without_cycle_days_is_billed_on_an_assumed_cycle(session):
    user_id, ws, _, _, card = await _workspace(session, cycle=False)
    session.add(_card_tx(user_id, ws, card, "LOJA", "100.00", TODAY - timedelta(days=1)))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    assert plan.cards_without_cycle == ["Card"]
    assert plan.bills and all(b.cycle_assumed for b in plan.bills)


@pytest.mark.asyncio
async def test_a_monthly_paycheck_enters_the_months_ahead(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    for paid_on in _monthly(15, 4):
        session.add(_tx(user_id, ws, checking, "ACME LTDA SALARIO", "10000.00", paid_on, type="credit"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    later = plan.months[2]
    assert later.inflow == Decimal("10000.00")
    assert any(e.kind == CashPlanEventKind.INCOME for e in plan.agenda)


@pytest.mark.asyncio
async def test_income_without_a_regular_day_enters_as_a_daily_average(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    # Profit shares from the same sender: every month, but never on the same day.
    for days_ago, amount in ((8, "36000.00"), (30, "33000.00"), (55, "30000.00")):
        session.add(_tx(user_id, ws, checking, "MY COMPANY LTDA", amount, TODAY - timedelta(days=days_ago), type="credit"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    expected = (Decimal("99000.00") / TYPICAL_WINDOW_DAYS).quantize(Decimal("0.01"))
    assert plan.daily_typical_income == expected
    later = plan.months[2]
    assert later.typical_income > Decimal("30000")
    assert later.inflow == later.typical_income


@pytest.mark.asyncio
async def test_a_detected_paycheck_is_not_counted_again_as_typical_income(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    for n in range(1, 5):
        session.add(_tx(user_id, ws, checking, "ACME LTDA SALARIO", "10000.00", add_months(TODAY, -n), type="credit"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    assert plan.daily_typical_income == Decimal("0.00")


@pytest.mark.asyncio
async def test_paying_the_card_is_not_spending_from_the_accounts(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Salário", "9000.00", TODAY - timedelta(days=60), type="credit"))
    session.add(_tx(user_id, ws, checking, "PAGAMENTO FATURA CARTAO", "900.00", TODAY - timedelta(days=20)))
    session.add(_tx(user_id, ws, checking, "FARMACIA", "90.00", TODAY - timedelta(days=20)))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    # Only the pharmacy counts as the accounts' typical spending.
    assert plan.daily_typical_spending == (Decimal("90") / TYPICAL_WINDOW_DAYS).quantize(Decimal("0.01"))


@pytest.mark.asyncio
async def test_months_chain_their_balances(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    session.add(_tx(user_id, ws, checking, "Salário", "3000.00", TODAY - timedelta(days=5), type="credit"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, months=3, reference_date=TODAY)

    assert len(plan.months) == 3 and plan.months[0].partial
    previous = plan.available_now
    for month in plan.months:
        # Each figure is rounded to the cent on its own.
        assert abs(month.balance - (previous + month.inflow - month.outflow)) <= Decimal("0.01")
        previous = month.balance
    assert plan.end_of_month == plan.months[0].balance


@pytest.mark.asyncio
async def test_the_route_reads_only_the_callers_workspace(client: AsyncClient, auth_headers, session):
    other_user, other_ws, other_checking, _, _ = await _workspace(session)
    session.add(_tx(other_user, other_ws, other_checking, "Salário", "99999.00", TODAY, type="credit"))
    await session.commit()

    response = await client.get("/api/forecast/cash-plan?months=2", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert len(body["months"]) == 2
    assert Decimal(body["available_now"]) != Decimal("99999.00")


# --- The budget (ADR 0080) ---------------------------------------------------

MONTH = TODAY.replace(day=1)


def _category(user_id, ws, name, group=None):
    return Category(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name=name, group_id=group.id if group else None)


def _budget(user_id, ws, category, amount, month=MONTH, recurring=True, card="0"):
    return Budget(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, category_id=category.id,
        amount=Decimal(amount), month=month, is_recurring=recurring, currency="BRL",
        card_amount=Decimal(card),
    )


@pytest.mark.asyncio
async def test_budgeted_income_with_no_history_takes_its_groups_side(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    group = CategoryGroup(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Work income")
    paid = _category(user_id, ws, "Salary", group)
    planned = _category(user_id, ws, "Work income (general)", group)
    session.add_all([group, paid, planned])
    session.add(_tx(user_id, ws, checking, "ACME", "500.00", TODAY - timedelta(days=150), type="credit", category_id=paid.id))
    session.add(_budget(user_id, ws, planned, "36000.00"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    later = plan.months[2]
    assert later.budget_income == Decimal("36000.00")
    line = later.budget_lines[0]
    assert line.direction == FlowDirectionEnum.INFLOW
    assert line.remaining == Decimal("36000.00")


@pytest.mark.asyncio
async def test_budgeted_spending_replaces_its_average(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    groceries = _category(user_id, ws, "Groceries")
    session.add(groceries)
    for n in range(1, 4):
        session.add(_tx(user_id, ws, checking, f"MARKET {n}", "3000.00", TODAY - timedelta(days=n * 20), category_id=groceries.id))
    session.add(_budget(user_id, ws, groceries, "1000.00"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    later = plan.months[2]
    assert later.budget_spending == Decimal("1000.00")
    assert later.typical_spending == Decimal("0.00")
    assert later.outflow == Decimal("1000.00")


@pytest.mark.asyncio
async def test_a_dated_recurring_record_counts_inside_its_budget(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    debts = _category(user_id, ws, "Loans")
    session.add(debts)
    session.add(
        RecurringTransaction(
            id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=checking.id, category_id=debts.id,
            description="Mortgage", amount=Decimal("2160.00"), currency="BRL", type="debit", frequency="monthly",
            day_of_month=15, start_date=MONTH, next_occurrence=add_months(MONTH, 1).replace(day=15), is_active=True,
        )
    )
    session.add(_budget(user_id, ws, debts, "5000.00"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    later = plan.months[2]
    line = later.budget_lines[0]
    assert line.dated == Decimal("2160.00")
    assert line.remaining == Decimal("2840.00")
    assert later.outflow == Decimal("5000.00")


@pytest.mark.asyncio
async def test_this_month_counts_what_already_went_out(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    fun = _category(user_id, ws, "Leisure")
    session.add(fun)
    session.add(_tx(user_id, ws, checking, "BAR", "400.00", MONTH, category_id=fun.id))
    session.add(_budget(user_id, ws, fun, "1000.00"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    line = plan.months[0].budget_lines[0]
    assert line.actual == Decimal("400.00")
    if TODAY < _end_of(MONTH):
        assert line.remaining == Decimal("600.00")


@pytest.mark.asyncio
async def test_a_one_month_budget_lands_only_in_that_month(session):
    user_id, ws, _, _, _ = await _workspace(session)
    tax = _category(user_id, ws, "Property tax")
    session.add(tax)
    march = add_months(MONTH, 3)
    session.add(_budget(user_id, ws, tax, "1200.00", month=march, recurring=False))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    assert plan.months[3].budget_spending == Decimal("1200.00")
    assert plan.months[2].budget_spending == Decimal("0.00")
    assert plan.months[4].budget_spending == Decimal("0.00")


@pytest.mark.asyncio
async def test_the_budget_is_what_the_accounts_pay_and_the_card_is_estimated(session):
    user_id, ws, checking, _, card = await _workspace(session)
    groceries = _category(user_id, ws, "Groceries")
    session.add(groceries)
    for n in (10, 40):
        session.add(_card_tx(user_id, ws, card, f"MARKET {n}", f"{140 + n}.00", TODAY - timedelta(days=n), category_id=groceries.id))
    # Bought on the card this month: paid with next month's bill, not here.
    session.add(_card_tx(user_id, ws, card, "MARKET NOW", "100.00", MONTH, category_id=groceries.id))
    session.add(_tx(user_id, ws, checking, "FAIR", "50.00", MONTH, category_id=groceries.id))
    session.add(_budget(user_id, ws, groceries, "900.00"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    [line] = plan.months[0].budget_lines
    assert line.actual == Decimal("50.00")
    # The current month plans what is left of it: nothing on its last day.
    assert plan.months[0].budget_spending >= 0
    assert all(m.budget_spending > 0 for m in plan.months[1:])
    assert plan.months[2].budget_spending == Decimal("900.00")
    # The card's bill counts what is usually bought on it, budgeted or not.
    full_cycle = [b for b in plan.bills if b.due_date >= add_months(MONTH, 3)]
    assert full_cycle and full_cycle[0].typical > 0
    assert [c.category_name for c in full_cycle[0].typical_lines] == ["Groceries"]


@pytest.mark.asyncio
async def test_a_budgets_card_part_goes_to_the_bills_and_leaves_the_accounts(session):
    user_id, ws, checking, _, card = await _workspace(session)
    groceries = _category(user_id, ws, "Groceries")
    fuel = _category(user_id, ws, "Fuel")
    session.add_all([groceries, fuel])
    # Counted back from the first of the month, so they stay in earlier months whatever day the test runs.
    for n in (10, 40):
        session.add(_card_tx(user_id, ws, card, f"MARKET {n}", f"{140 + n}.00", MONTH - timedelta(days=n), category_id=groceries.id))
        session.add(_card_tx(user_id, ws, card, f"GAS {n}", f"{60 + n}.00", MONTH - timedelta(days=n), category_id=fuel.id))
    session.add(_card_tx(user_id, ws, card, "MARKET NOW", "100.00", MONTH, category_id=groceries.id))
    session.add(_tx(user_id, ws, checking, "FAIR", "50.00", MONTH, category_id=groceries.id))
    session.add(_budget(user_id, ws, groceries, "900.00", card="600.00"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    # The accounts pay only the part off the card.
    later = plan.months[2]
    assert later.budget_spending == Decimal("300.00")
    [line] = [x for x in later.sheet if x.kind == "budget"]
    assert (line.planned, line.due) == (Decimal("900.00"), Decimal("300.00"))
    assert (line.card_planned, line.card_done, line.card_due) == (Decimal("600.00"), Decimal("0.00"), Decimal("600.00"))
    # What was bought on the card this month counts inside the card part.
    [now] = [x for x in plan.months[0].sheet if x.kind == "budget"]
    assert (now.done, now.card_done) == (Decimal("50.00"), Decimal("100.00"))
    # A full cycle's bill takes the card part in place of the category's
    # typical spending: the other categories stay typical.
    full_cycle = [b for b in plan.bills if b.due_date >= add_months(MONTH, 3)][0]
    assert [c.category_name for c in full_cycle.typical_lines] == ["Fuel"]
    assert [c.category_name for c in full_cycle.budgeted_lines] == ["Groceries"]
    assert Decimal("500") < full_cycle.budgeted < Decimal("700")
    assert full_cycle.amount == full_cycle.posted + full_cycle.installments + full_cycle.subscriptions + full_cycle.typical + full_cycle.budgeted


def _end_of(m):
    return add_months(m, 1) - timedelta(days=1)


@pytest.mark.asyncio
async def test_budgeted_income_stands_for_deposits_in_another_category(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    group = CategoryGroup(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Work income")
    profit = _category(user_id, ws, "Profit share", group)
    planned = _category(user_id, ws, "Work income (general)", group)
    session.add_all([group, profit, planned])
    # The deposits land in another category than the budgeted one, on no regular day.
    for days_ago, amount in ((8, "36000.00"), (30, "33000.00"), (55, "30000.00")):
        session.add(_tx(user_id, ws, checking, "MY COMPANY LTDA", amount, TODAY - timedelta(days=days_ago), type="credit", category_id=profit.id))
    session.add(_budget(user_id, ws, planned, "36000.00"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    later = plan.months[2]
    assert later.budget_income == Decimal("36000.00")
    # The average (33k a month) is inside the budget, not on top of it.
    assert later.typical_income == Decimal("0.00")
    assert later.inflow == Decimal("36000.00")


@pytest.mark.asyncio
async def test_a_month_with_budgeted_income_takes_income_from_the_budget_alone(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    group = CategoryGroup(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Income")
    work = _category(user_id, ws, "Work income (general)", group)
    rent = _category(user_id, ws, "Rent received", group)
    session.add_all([group, work, rent])
    # Rent comes every month on the same day: a detected pattern, outside the budget.
    for n in range(1, 5):
        session.add(_tx(user_id, ws, checking, "TENANT LTDA", "3720.00", add_months(TODAY, -n), type="credit", category_id=rent.id))
    # A deposit with no regular day, for the average.
    session.add(_tx(user_id, ws, checking, "SOMEONE", "9000.00", TODAY - timedelta(days=12), type="credit"))
    session.add(_budget(user_id, ws, work, "36000.00"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    later = plan.months[2]
    assert later.inflow == Decimal("36000.00")
    assert later.typical_income == Decimal("0.00")


@pytest.mark.asyncio
async def test_a_recurring_income_outside_the_budget_stays_on_its_day_and_comes_off_the_budget(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    work = _category(user_id, ws, "Work income (general)")
    rent = _category(user_id, ws, "Rent received")
    session.add_all([work, rent])
    session.add(
        RecurringTransaction(
            id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=checking.id, category_id=rent.id,
            description="Rent", amount=Decimal("3720.00"), currency="BRL", type="credit", frequency="monthly",
            day_of_month=5, start_date=MONTH, next_occurrence=add_months(MONTH, 1).replace(day=5), is_active=True,
        )
    )
    session.add(_tx(user_id, ws, checking, "MY COMPANY LTDA", "36000.00", TODAY - timedelta(days=20), type="credit", category_id=work.id))
    session.add(_budget(user_id, ws, work, "36000.00"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    later = plan.months[2]
    # The budget's income is the month's income: the rent is inside it.
    assert later.inflow == Decimal("36000.00")
    assert later.budget_lines[0].remaining == Decimal("32280.00")


@pytest.mark.asyncio
async def test_a_recurring_income_generated_today_but_pending_is_still_to_come(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    rent = _category(user_id, ws, "Rent received")
    session.add(rent)
    rule = RecurringTransaction(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=checking.id, category_id=rent.id,
        description="Rent", amount=Decimal("3720.00"), currency="BRL", type="credit", frequency="monthly",
        day_of_month=TODAY.day, start_date=TODAY, next_occurrence=add_months(TODAY, 1), is_active=True,
    )
    session.add(rule)
    # The row the recurring record generated today, not settled yet.
    pending = _tx(user_id, ws, checking, "Rent", "3720.00", TODAY, type="credit", category_id=rent.id)
    pending.status = "pending"
    pending.source = "recurring"
    pending.recurring_transaction_id = rule.id
    session.add(pending)
    session.add(_budget(user_id, ws, rent, "3720.00", month=(TODAY + timedelta(days=1)).replace(day=1)))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    coming = [e for e in plan.agenda if e.name == "Rent"]
    if (TODAY + timedelta(days=1)).month == TODAY.month:
        assert [(e.done, e.amount) for e in coming] == [(False, Decimal("3720.00"))]
    month = next(m for m in plan.months if m.month == (TODAY + timedelta(days=1)).replace(day=1))
    [line] = [x for x in month.budget_lines if x.category_id == rent.id]
    assert (line.dated, line.remaining) == (Decimal("3720.00"), Decimal("0.00"))


@pytest.mark.asyncio
async def test_a_recurring_income_in_a_budgeted_category_stays_on_its_day(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    work = _category(user_id, ws, "Work income (general)")
    session.add(work)
    session.add(
        RecurringTransaction(
            id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=checking.id, category_id=work.id,
            description="Payroll", amount=Decimal("1621.00"), currency="BRL", type="credit", frequency="monthly",
            day_of_month=5, start_date=MONTH, next_occurrence=add_months(MONTH, 1).replace(day=5), is_active=True,
        )
    )
    session.add(_budget(user_id, ws, work, "36000.00"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    later = plan.months[2]
    line = later.budget_lines[0]
    assert line.dated == Decimal("1621.00")
    assert line.remaining == Decimal("34379.00")
    assert later.inflow == Decimal("36000.00")


@pytest.mark.asyncio
async def test_spending_that_did_not_repeat_leaves_the_average(session):
    user_id, ws, checking, _, card = await _workspace(session)
    names = ("Personal loan", "Food", "Repair", "Parking", "Car service")
    loan, food, repair, parking, service = (_category(user_id, ws, n) for n in names)
    session.add_all([loan, food, repair, parking, service])
    # Small and once: one of the many little things of every month, it stays.
    session.add(_tx(user_id, ws, checking, "GARAGE PARK", "2.00", TODAY - timedelta(days=15), category_id=parking.id))
    # Paid off within one month: not a habit.
    for n in (5, 12, 20):
        session.add(_tx(user_id, ws, checking, f"LOAN {n}", "5000.00", TODAY - timedelta(days=n), category_id=loan.id))
    session.add(_card_tx(user_id, ws, card, "GARAGE", "1700.00", TODAY - timedelta(days=40), category_id=repair.id))
    # Two months, but almost all of it one service: not a habit either.
    session.add(_tx(user_id, ws, checking, "AUTO SERVICE", "1500.00", TODAY - timedelta(days=60), category_id=service.id))
    session.add(_tx(user_id, ws, checking, "AUTO PARTS", "80.00", TODAY - timedelta(days=25), category_id=service.id))
    # Food in two of the three months, part on the card: a habit.
    session.add(_tx(user_id, ws, checking, "MARKET", "300.00", TODAY - timedelta(days=10), category_id=food.id))
    session.add(_card_tx(user_id, ws, card, "BAKERY", "150.00", TODAY - timedelta(days=70), category_id=food.id))
    # Without a category it always counts.
    session.add(_tx(user_id, ws, checking, "SHOP", "90.00", TODAY - timedelta(days=50)))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    assert plan.daily_typical_spending == (Decimal("392") / TYPICAL_WINDOW_DAYS).quantize(Decimal("0.01"))
    assert plan.one_off_categories == ["Car service", "Personal loan", "Repair"]
    assert [(line.category_name, line.amount) for line in plan.one_off_lines] == [
        ("Personal loan", Decimal("15000.00")),
        ("Repair", Decimal("1700.00")),
        ("Car service", Decimal("1580.00")),
    ]
    due = add_months(compute_effective_date(TODAY, CLOSE_DAY, DUE_DAY), 2)
    [bill] = [b for b in plan.bills if b.due_date == due]
    first, close = close_date_for_bill(add_months(due, -1), CLOSE_DAY), close_date_for_bill(due, CLOSE_DAY)
    assert bill.typical == (Decimal("150") / TYPICAL_WINDOW_DAYS * (close - first).days).quantize(Decimal("0.01"))


@pytest.mark.asyncio
async def test_typical_figures_are_broken_down_by_category(session):
    user_id, ws, checking, _, card = await _workspace(session)
    food, fun, groceries = (_category(user_id, ws, n) for n in ("Food", "Fun", "Groceries"))
    session.add_all([food, fun, groceries])
    for n in (10, 40, 70):
        session.add(_tx(user_id, ws, checking, f"MARKET {n}", "300.00", TODAY - timedelta(days=n), category_id=food.id))
        session.add(_tx(user_id, ws, checking, f"CINEMA {n}", "60.00", TODAY - timedelta(days=n + 1), category_id=fun.id))
        session.add(_card_tx(user_id, ws, card, f"BAKERY {n}", f"{80 + n}.00", TODAY - timedelta(days=n), category_id=food.id))
        session.add(_card_tx(user_id, ws, card, f"SUPER {n}", f"{100 + n}.00", TODAY - timedelta(days=n), category_id=groceries.id))
    # Charged today, these land on the bill due next month, which is open and
    # holds them. The charges above can fall on a bill due today, which the plan
    # does not list, so this one is what makes the bill check day-independent.
    session.add(_card_tx(user_id, ws, card, "TODAY BAKERY", "40.00", TODAY, category_id=food.id))
    session.add(_card_tx(user_id, ws, card, "TODAY SUPER", "60.00", TODAY, category_id=groceries.id))
    session.add(_budget(user_id, ws, groceries, "600.00"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    later = plan.months[2]
    assert [line.category_name for line in later.typical_lines] == ["Food", "Fun"]
    assert abs(sum(line.amount for line in later.typical_lines) - later.typical_spending) <= Decimal("0.02")
    due = add_months(compute_effective_date(TODAY, CLOSE_DAY, DUE_DAY), 2)
    [bill] = [b for b in plan.bills if b.due_date == due]
    # A card's typical spending counts its budgeted categories too.
    assert {line.category_name for line in bill.typical_lines} == {"Food", "Groceries"}
    assert abs(sum(line.amount for line in bill.typical_lines) - bill.typical) <= Decimal("0.02")
    # What a bill already holds says which categories it is.
    held = [b for b in plan.bills if b.posted > 0]
    assert held
    for b in held:
        assert {line.category_name for line in b.posted_lines} == {"Food", "Groceries"}
        assert sum(line.amount for line in b.posted_lines) == b.posted


@pytest.mark.asyncio
async def test_the_month_so_far_shows_the_money_that_already_came_and_went(session):
    user_id, ws, checking, savings, card = await _workspace(session)
    today = date(2026, 11, 20)
    food = _category(user_id, ws, "Food")
    session.add(food)
    session.add(_tx(user_id, ws, checking, "ACME", "8000.00", date(2026, 11, 1), type="credit"))
    session.add(_tx(user_id, ws, checking, "MARKET", "250.00", date(2026, 11, 3), category_id=food.id))
    # The card bill paid from the account, matched with the card's credit.
    paid = uuid.uuid4()
    session.add(_tx(user_id, ws, checking, "PAGAMENTO FATURA", "1200.00", date(2026, 11, 10), transfer_pair_id=paid))
    session.add(_tx(user_id, ws, card, "PAGAMENTO RECEBIDO", "1200.00", date(2026, 11, 10), type="credit", transfer_pair_id=paid))
    # What that bill held, bought on the card the month before.
    session.add(_card_tx(user_id, ws, card, "BAKERY", "700.00", date(2026, 10, 5), category_id=food.id))
    session.add(_card_tx(user_id, ws, card, "CINEMA", "500.00", date(2026, 10, 8)))
    # A move between two accounts: no money came or went.
    moved = uuid.uuid4()
    session.add(_tx(user_id, ws, checking, "TED", "500.00", date(2026, 11, 12), transfer_pair_id=moved))
    session.add(_tx(user_id, ws, savings, "TED", "500.00", date(2026, 11, 12), type="credit", transfer_pair_id=moved))
    # Last month and after today: not this month so far.
    session.add(_tx(user_id, ws, checking, "OLD", "90.00", date(2026, 10, 30), category_id=food.id))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=today)

    month = plan.months[0]
    assert month.done_inflow == Decimal("8000.00")
    assert month.done_outflow == Decimal("1450.00")
    assert [(line.kind, line.name, line.amount) for line in month.done_lines] == [
        ("bill", "Card", Decimal("1200.00")),
        ("category", "Food", Decimal("250.00")),
        ("category", None, Decimal("8000.00")),
    ]
    bill, food_line, income = month.done_lines
    # The bill paid says what it held, by category.
    assert [(line.category_name, line.amount) for line in bill.lines] == [
        ("Food", Decimal("700.00")),
        (None, Decimal("500.00")),
    ]
    # A category that moved a large sum lists its transactions; a small one does not.
    assert [(i.name, i.amount) for i in income.items] == [("ACME", Decimal("8000.00"))]
    assert food_line.items == []
    assert plan.months[1].done_lines == []


@pytest.mark.asyncio
async def test_the_month_so_far_reads_unlinked_bills_and_own_transfers(session):
    user_id, ws, checking, savings, card = await _workspace(session)
    today = date(2026, 11, 20)
    food = _category(user_id, ws, "Food")
    bill_category = _category(user_id, ws, "Pagamento de fatura (conciliada)")
    own = _category(user_id, ws, "PIX entre contas próprias")
    own.treat_as_transfer = True
    investing = _category(user_id, ws, "Investimentos")
    investing.treat_as_transfer = True
    session.add_all([food, bill_category, own, investing])
    # A bill paid and filed in a bill category, never linked to the card: the
    # card got a credit of the same amount two days later.
    session.add(_tx(user_id, ws, checking, "BANCO X", "900.00", date(2026, 11, 8), category_id=bill_category.id))
    session.add(_tx(user_id, ws, card, "PAGAMENTO RECEBIDO", "900.00", date(2026, 11, 10), type="credit"))
    session.add(_card_tx(user_id, ws, card, "BAKERY", "900.00", date(2026, 10, 5), category_id=food.id))
    # A bill to a card the workspace does not have: named after its payee.
    session.add(_tx(user_id, ws, checking, "PAGAMENTO FATURA OUTRO BANCO", "300.00", date(2026, 11, 9)))
    # Own money moved between two accounts and never linked: nets to nothing.
    session.add(_tx(user_id, ws, checking, "PIX MESMA TITULARIDADE", "400.00", date(2026, 11, 12), category_id=own.id))
    session.add(_tx(user_id, ws, savings, "PIX MESMA TITULARIDADE", "400.00", date(2026, 11, 12), type="credit", category_id=own.id))
    # Money put into an investment leaves the accounts.
    session.add(_tx(user_id, ws, checking, "APLICACAO", "1000.00", date(2026, 11, 14), category_id=investing.id))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=today)

    month = plan.months[0]
    assert [(line.kind, line.name, line.direction, line.amount) for line in month.done_lines] == [
        ("bill", "Card", FlowDirectionEnum.OUTFLOW, Decimal("900.00")),
        ("bill", "PAGAMENTO FATURA OUTRO BANCO", FlowDirectionEnum.OUTFLOW, Decimal("300.00")),
        ("transfer", "Investimentos", FlowDirectionEnum.OUTFLOW, Decimal("1000.00")),
    ]
    card_bill = month.done_lines[0]
    assert [(line.category_name, line.amount) for line in card_bill.lines] == [("Food", Decimal("900.00"))]
    assert month.done_inflow == Decimal("0")
    assert month.done_outflow == Decimal("2200.00")
    # Of it, spending is the bills: the investment is neither spending nor
    # committed to an asset.
    assert month.done_spending == Decimal("1200.00")
    assert month.done_committed == Decimal("0")


@pytest.mark.asyncio
async def test_each_month_reads_as_a_cash_sheet(session):
    user_id, ws, checking, _, card = await _workspace(session)
    group = CategoryGroup(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Work")
    work = _category(user_id, ws, "Work income", group)
    homes = _category(user_id, ws, "Mortgages")
    food, eating_out = _category(user_id, ws, "Food"), _category(user_id, ws, "Eating out")
    session.add_all([group, work, homes, food, eating_out])
    # Paid this month in a category with no budget.
    session.add(_tx(user_id, ws, checking, "BISTRO", "45.00", MONTH, category_id=eating_out.id))
    session.add(_tx(user_id, ws, checking, "ACME", "9000.00", TODAY - timedelta(days=40), type="credit", category_id=work.id))
    # Food is paid half from the account, half on the card.
    for n in (10, 40, 70):
        session.add(_tx(user_id, ws, checking, f"MARKET {n}", f"{100 + n}.00", TODAY - timedelta(days=n), category_id=food.id))
        session.add(_card_tx(user_id, ws, card, f"BAKERY {n}", f"{100 + n}.00", TODAY - timedelta(days=n), category_id=food.id))
    # Spending outside the budget, from the account.
    # From the first of the month back: none of them lands in this month.
    for n in (15, 45, 75):
        session.add(_tx(user_id, ws, checking, f"SHOP {n}", "90.00", MONTH - timedelta(days=n)))
    session.add(
        RecurringTransaction(
            id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=checking.id, category_id=homes.id,
            description="Mortgage", amount=Decimal("2160.00"), currency="BRL", type="debit", frequency="monthly",
            day_of_month=20, start_date=MONTH, next_occurrence=add_months(MONTH, 1).replace(day=20), is_active=True,
        )
    )
    session.add_all([
        _budget(user_id, ws, work, "9000.00"),
        _budget(user_id, ws, homes, "3000.00"),
        _budget(user_id, ws, food, "1000.00"),
    ])
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    previous = plan.available_now
    for month in plan.months:
        assert month.start == previous.quantize(Decimal("0.01"))
        ins = sum((line.due for line in month.sheet if line.direction == FlowDirectionEnum.INFLOW), Decimal(0))
        outs = sum((line.due for line in month.sheet if line.direction == FlowDirectionEnum.OUTFLOW), Decimal(0))
        cents = Decimal("0.01") * len(month.sheet)
        assert abs(ins - month.inflow) <= cents and abs(outs - month.outflow) <= cents
        previous = month.balance

    later = plan.months[2]
    by_key = {line.name: line for line in later.sheet}
    assert by_key["Work income"].direction == FlowDirectionEnum.INFLOW
    assert by_key["Work income"].due == Decimal("9000.00")
    mortgages = by_key["Mortgages"]
    assert [item.name for item in mortgages.dated] == ["Mortgage"]
    assert abs(mortgages.due - Decimal("3000.00")) <= Decimal("0.02")
    # What has no day is told apart from what has one.
    assert abs(mortgages.undated - (mortgages.due - Decimal("2160.00"))) <= Decimal("0.02")
    assert by_key["Food"].undated == by_key["Food"].due
    [outside] = [line for line in later.sheet if line.kind == "outside" and line.direction == FlowDirectionEnum.OUTFLOW]
    assert outside.undated == outside.due
    # The budget is what the accounts pay: the card's share is in its bill.
    assert by_key["Food"].due == Decimal("1000.00")
    # In the order of the person's own sheet: bills, then the budget, then the rest.
    outs = [line.kind for line in later.sheet if line.direction == FlowDirectionEnum.OUTFLOW]
    assert outs.index("bill") < outs.index("budget") < outs.index("outside")
    kinds = {line.kind for line in later.sheet}
    assert {"budget", "bill", "outside"} <= kinds
    # What moved this month in a category with no budget: planned zero.
    [unplanned] = [line for line in plan.months[0].sheet if line.kind == "unplanned"]
    assert (unplanned.name, unplanned.planned, unplanned.done, unplanned.due) == (
        "Eating out", Decimal("0"), Decimal("45.00"), Decimal("0"),
    )
    assert all(line.kind != "unplanned" for line in later.sheet)


@pytest.mark.asyncio
async def test_names_follow_the_payee_as_renamed(session):
    from app.models.payee import Payee

    user_id, ws, checking, _, _ = await _workspace(session)
    today = date(2026, 12, 9)
    therapist = Payee(id=uuid.uuid4(), workspace_id=ws.id, name="Dra. Silva")
    friend = Payee(id=uuid.uuid4(), workspace_id=ws.id, name="João")
    session.add_all([therapist, friend])
    # A monthly payment the bank names by the person's CPF.
    for n in range(1, 5):
        session.add(_tx(user_id, ws, checking, "160.216.298-09", "660.00", add_months(date(2026, 12, 10), -n), payee_id=therapist.id))
    # A large sum this month, listed item by item.
    session.add(_tx(user_id, ws, checking, "104.345.029-79", "2547.00", date(2026, 12, 8), type="credit", payee_id=friend.id))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=today)

    assert [e.name for e in plan.agenda if e.date == date(2026, 12, 10)] == ["Dra. Silva"]
    [income] = [line for line in plan.months[0].done_lines if line.direction == FlowDirectionEnum.INFLOW]
    assert [i.name for i in income.items] == ["João"]


@pytest.mark.asyncio
async def test_money_going_both_ways_with_one_person_has_no_date(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    today = date(2026, 12, 9)
    # A friend who pays back and is paid, about once a month each way.
    for n in range(1, 5):
        session.add(_tx(user_id, ws, checking, "ANA CLARA", "80.00", add_months(date(2026, 12, 19), -n), type="credit"))
        session.add(_tx(user_id, ws, checking, "ANA CLARA", "50.00", add_months(date(2026, 12, 24), -n)))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=today)

    assert not [e for e in plan.agenda if e.name == "ANA CLARA" and not e.done]


@pytest.mark.asyncio
async def test_payments_that_only_average_to_a_month_have_no_date(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    today = date(2026, 12, 9)
    # Four transfers in five months, two of them days apart.
    for on in (date(2026, 8, 10), date(2026, 9, 12), date(2026, 9, 15), date(2026, 11, 8)):
        session.add(_tx(user_id, ws, checking, "BETO", "80.00", on, type="credit"))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=today)

    assert not [e for e in plan.agenda if e.name == "BETO"]


@pytest.mark.asyncio
async def test_a_bill_paid_to_a_bank_by_name_is_read_by_category(session):
    user_id, ws, checking, _, card = await _workspace(session)
    card.name = "C6 Carbon"
    today = date(2026, 12, 9)
    food = _category(user_id, ws, "Food")
    session.add(food)
    session.add(_card_tx(user_id, ws, card, "BAKERY", "700.00", date(2026, 11, 5), category_id=food.id))
    session.add(_card_tx(user_id, ws, card, "SHOP", "300.00", date(2026, 11, 6)))
    # Paid under the bank's name, a different amount than the bill (part of
    # it), and no credit of that amount on the card.
    session.add(_tx(user_id, ws, checking, "Fatura BANCO C6 S.A.", "600.00", date(2026, 12, 5)))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=today)

    [bill] = [line for line in plan.months[0].done_lines if line.kind == "bill"]
    assert bill.name == "C6 Carbon"
    assert [(line.category_name, line.amount) for line in bill.lines] == [
        ("Food", Decimal("700.00")),
        (None, Decimal("300.00")),
    ]


@pytest.mark.asyncio
async def test_a_bill_paid_without_a_name_is_found_by_its_amount(session):
    user_id, ws, checking, _, card = await _workspace(session)
    today = date(2026, 12, 9)
    session.add(_card_tx(user_id, ws, card, "SHOP", "1000.00", date(2026, 11, 6)))
    session.add(_tx(user_id, ws, checking, "PAGAMENTO FATURA", "1000.00", date(2026, 12, 9)))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=today)

    [bill] = [line for line in plan.months[0].done_lines if line.kind == "bill"]
    assert bill.name == "Card"


@pytest.mark.asyncio
async def test_a_large_one_off_does_not_raise_the_bar_for_the_others(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    loan, food, repair = (_category(user_id, ws, n) for n in ("Personal loan", "Food", "Repair"))
    session.add_all([loan, food, repair])
    session.add(_tx(user_id, ws, checking, "LOAN", "40000.00", TODAY - timedelta(days=20), category_id=loan.id))
    for name, n in (("MARKET", 10), ("BAKERY", 45), ("GROCER", 70)):
        session.add(_tx(user_id, ws, checking, name, "3000.00", TODAY - timedelta(days=n), category_id=food.id))
    # Most of it one repair, a part bought a month later: 2% of everything
    # (the loan included) would keep it in the average.
    session.add(_tx(user_id, ws, checking, "GARAGE", "850.00", TODAY - timedelta(days=60), category_id=repair.id))
    session.add(_tx(user_id, ws, checking, "PARTS", "100.00", TODAY - timedelta(days=25), category_id=repair.id))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    assert plan.one_off_categories == ["Personal loan", "Repair"]


@pytest.mark.asyncio
async def test_a_car_service_leaves_the_average_of_a_household_that_spends_a_lot(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    food, service, gifts = (_category(user_id, ws, n) for n in ("Food", "Car service", "Gifts"))
    session.add_all([food, service, gifts])
    # R$ 30,000 a month of habitual spending: 2% of the window was R$ 1,800.
    for n in (5, 35, 65):
        session.add(_tx(user_id, ws, checking, f"MARKET {n}", "30000.00", TODAY - timedelta(days=n), category_id=food.id))
    session.add(_tx(user_id, ws, checking, "AUTO SERVICE", "1700.00", TODAY - timedelta(days=20), category_id=service.id))
    # A small gift once still stays: the "there is always something".
    session.add(_tx(user_id, ws, checking, "GIFT SHOP", "30.00", TODAY - timedelta(days=40), category_id=gifts.id))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    assert plan.one_off_categories == ["Car service"]


@pytest.mark.asyncio
async def test_a_budget_set_to_zero_plans_nothing_for_its_category(session):
    from app.models.budget import Budget

    user_id, ws, checking, _, card = await _workspace(session)
    today = date(2026, 12, 9)
    rent, cleaning = _category(user_id, ws, "Rent"), _category(user_id, ws, "Cleaning")
    session.add_all([rent, cleaning])
    for n in (10, 40, 70):
        session.add(_tx(user_id, ws, checking, f"RENT {n}", "3000.00", today - timedelta(days=n), category_id=rent.id))
        session.add(_card_tx(user_id, ws, card, f"CLEANER {n}", "300.00", today - timedelta(days=n), category_id=cleaning.id))
    # Rent budgeted until January, taken out of the budget from February;
    # cleaning taken out from now on.
    session.add_all([
        Budget(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, category_id=rent.id, amount=Decimal("3000"),
               month=date(2026, 12, 1), is_recurring=True, currency="BRL"),
        Budget(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, category_id=rent.id, amount=Decimal("0"),
               month=date(2027, 2, 1), is_recurring=True, currency="BRL"),
        Budget(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, category_id=cleaning.id, amount=Decimal("0"),
               month=date(2026, 12, 1), is_recurring=True, currency="BRL"),
    ])
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=today)

    by_month = {m.month: m for m in plan.months}
    for month in (date(2027, 2, 1), date(2027, 3, 1)):
        assert not [line for line in by_month[month].typical_lines if line.category_name in ("Rent", "Cleaning")]
    assert any(line.name == "Rent" and line.kind == "budget" for line in by_month[date(2027, 1, 1)].sheet)
    assert all(not b.typical_lines or "Cleaning" not in {line.category_name for line in b.typical_lines} for b in plan.bills)


@pytest.mark.asyncio
async def test_a_category_kept_by_side_reads_only_the_budgets_of_its_sides(session):
    """A category with money in and out apart is budgeted by side (ADR 0107):
    an `auto` budget left on it, which the budgets page does not show, neither
    zeroes it nor is planned, and it is zeroed when its sides are."""
    from app.models.budget import Budget

    user_id, ws, checking, _, card = await _workspace(session)
    today = date(2026, 12, 9)
    rent, cleaning, gym = (_category(user_id, ws, name) for name in ("Rent", "Cleaning", "Gym"))
    for category in (rent, cleaning, gym):
        category.separate_directions = True
    session.add_all([rent, cleaning, gym])
    for n in (10, 40, 70):
        session.add(_tx(user_id, ws, checking, f"RENT {n}", "3000.00", today - timedelta(days=n), category_id=rent.id))
        session.add(_card_tx(user_id, ws, card, f"CLEANER {n}", "300.00", today - timedelta(days=n), category_id=cleaning.id))

    def budget(category, amount, direction):
        return Budget(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, category_id=category.id,
                      amount=Decimal(amount), month=date(2026, 12, 1), is_recurring=True, currency="BRL",
                      direction=direction)

    session.add_all([
        budget(rent, "0", "auto"),          # left over: not a budget of Rent's
        budget(cleaning, "0", "outflow"),   # Cleaning taken out of the budget
        budget(gym, "500", "auto"),         # left over: nothing planned for Gym
    ])
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=today)

    by_month = {m.month: m for m in plan.months}
    for month in (date(2027, 2, 1), date(2027, 3, 1)):
        names = {line.category_name for line in by_month[month].typical_lines}
        assert "Rent" in names
        assert "Cleaning" not in names
        assert not [line for line in by_month[month].sheet if line.name == "Gym" and line.kind == "budget"]
    assert all(not b.typical_lines or "Cleaning" not in {line.category_name for line in b.typical_lines} for b in plan.bills)


@pytest.mark.asyncio
async def test_a_bill_tells_its_posted_installments_apart(session):
    user_id, ws, _, _, card = await _workspace(session)
    session.add(_card_tx(user_id, ws, card, "MAGAZINE 2/6", "300.00", TODAY - timedelta(days=1)))
    session.add(_card_tx(user_id, ws, card, "BAKERY", "50.00", TODAY - timedelta(days=1)))
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=TODAY)

    [bill] = [b for b in plan.bills if b.due_date == compute_effective_date(TODAY - timedelta(days=1), CLOSE_DAY, DUE_DAY)]
    assert bill.posted == Decimal("350.00")
    assert bill.posted_installments == Decimal("300.00")
    assert sum(line.amount for line in bill.posted_lines) == Decimal("50.00")


@pytest.mark.asyncio
async def test_a_purchase_abroad_counts_on_the_bill_by_what_the_card_was_charged(session):
    """A USD purchase on a BRL card, with no USD rate stored: the bill holds
    what the bank charged in reais (ADR 0027), not nothing."""
    user_id, ws, checking, _, card = await _workspace(session)
    today = date(2026, 11, 5)  # after the close on the 3rd, before the due date on the 10th
    session.add(_tx(user_id, ws, checking, "Salário", "8000.00", date(2026, 10, 1), type="credit"))
    session.add(_card_tx(user_id, ws, card, "MERCADO", "1200.00", date(2026, 10, 25)))
    abroad = _card_tx(user_id, ws, card, "AIR TRANS NEWARK", "713.62", date(2026, 10, 20))
    abroad.currency = "USD"
    abroad.amount_primary = Decimal("4176.03")
    abroad.amount_account = Decimal("4176.03")
    abroad.amount_account_source = "bank"
    session.add(abroad)
    await session.commit()

    plan = await build_cash_plan(session, ws.id, reference_date=today)

    [bill] = [b for b in plan.bills if b.due_date == date(2026, 11, 10)]
    assert bill.posted == Decimal("5376.03")
    assert "USD" not in plan.unconverted_currencies


@pytest.mark.asyncio
async def test_a_part_of_a_purchase_abroad_takes_its_share_of_the_charge(session):
    from app.services.recurring_detector_service import amount_in_currency

    user_id, ws, _, _, card = await _workspace(session)
    abroad = _card_tx(user_id, ws, card, "HOTEL", "100.00", date(2026, 10, 20))
    abroad.currency = "USD"
    abroad.amount_account = Decimal("560.00")
    session.add(abroad)
    await session.commit()

    assert await amount_in_currency(session, abroad, "BRL") == Decimal("560.00")
    assert await amount_in_currency(session, abroad, "BRL", Decimal("25.00")) == Decimal("140.00")
