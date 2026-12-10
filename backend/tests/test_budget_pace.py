"""The pace of the month under way in Budget vs. actual (ADR 0084)."""
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest

from app.models.recurring_transaction import RecurringTransaction
from app.schemas.forecast import ProjectionKindEnum
from app.services.budget_report_service import build_budget_report, build_category_detail
from app.services.loan_schedule import add_months
from tests.test_cash_plan import MONTH, _budget, _card_tx, _category, _tx, _workspace

REF = MONTH.replace(day=10)
LAST = add_months(MONTH, 1) - timedelta(days=1)
DAYS_LEFT = (LAST - REF).days


def _line(report, name):
    return next(line for line in report.months[-1].lines if line.category_name == name)


@pytest.mark.asyncio
async def test_a_category_bought_often_closes_the_month_at_its_daily_habit(session):
    user_id, ws, checking, _, card = await _workspace(session)
    dining = _category(user_id, ws, "Dining")
    session.add(dining)
    session.add(_budget(user_id, ws, dining, "300.00"))
    # Every week for 90 days: 13 purchases of 30, one of them this month.
    for n in range(3, 91, 7):
        session.add(_card_tx(user_id, ws, card, f"BISTRO {n}", "30.00", REF - timedelta(days=n), category_id=dining.id))
    await session.commit()

    report = await build_budget_report(session, ws.id, reference_date=REF)

    line = _line(report, "Dining")
    daily = (Decimal("390.00") / 90).quantize(Decimal("0.01"))
    assert line.projection_kind == ProjectionKindEnum.PACE
    assert line.daily_typical == daily
    assert line.actual == Decimal("30.00")
    assert line.projected == Decimal("30.00") + daily * DAYS_LEFT
    assert line.daily_allowance == ((Decimal("300.00") - Decimal("30.00")) / DAYS_LEFT).quantize(Decimal("0.01"))
    month = report.months[-1]
    assert month.days_left == DAYS_LEFT and month.days_in_month == LAST.day
    assert month.projected_outflow == line.projected


@pytest.mark.asyncio
async def test_a_monthly_bill_closes_at_what_is_known_to_come_not_at_a_pace(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    water = _category(user_id, ws, "Water")
    session.add(water)
    session.add(_budget(user_id, ws, water, "140.00"))
    bill = RecurringTransaction(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=checking.id, category_id=water.id,
        description="Water", amount=Decimal("138.28"), currency="BRL", type="debit", frequency="monthly",
        day_of_month=20, start_date=add_months(MONTH, -3), next_occurrence=MONTH.replace(day=20), is_active=True,
    )
    session.add(bill)
    await session.flush()
    for n in (1, 2, 3):
        session.add(_tx(user_id, ws, checking, "WATER", "138.28", add_months(MONTH, -n).replace(day=20),
                        category_id=water.id, recurring_transaction_id=bill.id))
    await session.commit()

    report = await build_budget_report(session, ws.id, reference_date=REF)

    line = _line(report, "Water")
    assert line.projection_kind == ProjectionKindEnum.SCHEDULED
    assert line.daily_typical is None and line.daily_allowance is None
    assert (line.actual, line.scheduled, line.projected) == (Decimal("0.00"), Decimal("138.28"), Decimal("138.28"))


@pytest.mark.asyncio
async def test_a_bill_already_paid_this_month_is_not_expected_again(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    rent = _category(user_id, ws, "Rent")
    session.add(rent)
    session.add(_budget(user_id, ws, rent, "2000.00"))
    rec = RecurringTransaction(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=checking.id, category_id=rent.id,
        description="Rent", amount=Decimal("2000.00"), currency="BRL", type="debit", frequency="monthly",
        day_of_month=28, start_date=add_months(MONTH, -3), next_occurrence=MONTH.replace(day=28), is_active=True,
    )
    session.add(rec)
    await session.flush()
    # Paid early, linked to the recurring one.
    session.add(_tx(user_id, ws, checking, "RENT", "2000.00", MONTH.replace(day=5), category_id=rent.id,
                    recurring_transaction_id=rec.id))
    await session.commit()

    line = _line(await build_budget_report(session, ws.id, reference_date=REF), "Rent")

    assert line.projection_kind == ProjectionKindEnum.NONE
    assert (line.actual, line.scheduled, line.projected) == (Decimal("2000.00"), Decimal("0.00"), Decimal("2000.00"))


@pytest.mark.asyncio
async def test_installments_and_pending_rows_still_to_come_are_known(session):
    user_id, ws, checking, _, card = await _workspace(session)
    home = _category(user_id, ws, "Home")
    session.add(home)
    session.add(_budget(user_id, ws, home, "500.00"))
    session.add(_card_tx(user_id, ws, card, "SOFA 2/10", "150.00", REF + timedelta(days=3), category_id=home.id,
                         installment_number=2, total_installments=10))
    lamp = _tx(user_id, ws, checking, "LAMP", "40.00", REF, category_id=home.id)
    lamp.status = "pending"
    session.add(lamp)
    session.add(_tx(user_id, ws, checking, "NAILS", "10.00", REF - timedelta(days=1), category_id=home.id))
    await session.commit()

    line = _line(await build_budget_report(session, ws.id, reference_date=REF), "Home")

    assert line.projection_kind == ProjectionKindEnum.SCHEDULED
    assert (line.actual, line.scheduled, line.projected) == (Decimal("10.00"), Decimal("190.00"), Decimal("200.00"))


@pytest.mark.asyncio
async def test_a_purchase_now_and_then_has_no_pace_and_closed_months_no_projection(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    shopping = _category(user_id, ws, "Shopping")
    session.add(shopping)
    session.add(_budget(user_id, ws, shopping, "250.00", month=add_months(MONTH, -1)))
    session.add(_tx(user_id, ws, checking, "SHOES", "180.00", REF - timedelta(days=20), category_id=shopping.id))
    session.add(_tx(user_id, ws, checking, "BAG", "90.00", REF - timedelta(days=2), category_id=shopping.id))
    await session.commit()

    report = await build_budget_report(session, ws.id, months=2, reference_date=REF)

    past, current = report.months
    assert not past.partial and past.projected_outflow is None and past.days_left is None
    assert all(line.projected is None and line.projection_kind is None for line in past.lines)
    line = _line(report, "Shopping")
    assert line.projection_kind == ProjectionKindEnum.NONE
    assert line.projected == line.actual == Decimal("90.00")


@pytest.mark.asyncio
async def test_the_opened_category_carries_the_projection(session):
    user_id, ws, checking, _, card = await _workspace(session)
    dining = _category(user_id, ws, "Dining")
    session.add(dining)
    session.add(_budget(user_id, ws, dining, "300.00"))
    for n in range(3, 91, 7):
        session.add(_card_tx(user_id, ws, card, f"BISTRO {n}", "30.00", REF - timedelta(days=n), category_id=dining.id))
    await session.commit()

    line = _line(await build_budget_report(session, ws.id, reference_date=REF), "Dining")
    detail = await build_category_detail(session, ws.id, dining.id, MONTH, reference_date=REF)

    assert detail.projection_kind == ProjectionKindEnum.PACE
    assert (detail.projected, detail.daily_allowance, detail.days_left) == (line.projected, line.daily_allowance, DAYS_LEFT)
    past = await build_category_detail(session, ws.id, dining.id, add_months(MONTH, -1), reference_date=REF)
    assert past.projected is None and past.projection_kind is None
