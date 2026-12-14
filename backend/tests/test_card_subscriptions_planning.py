"""A subscription found on a card counts where a registered recurring
transaction does: its price change in the month close (ADR 0086) and its
charge in the category opened in Budget vs. actual (ADR 0081), without the
person registering it as a recurring transaction."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.models.recurring_transaction import RecurringTransaction
from app.schemas.month_close import MonthCloseDecisions, MonthCloseRequest
from app.services.budget_report_service import build_category_detail
from app.services.month_close_service import build_month_close, close_month
from tests.test_cash_plan import _card_tx, _category, _workspace

OCT = date(2026, 10, 1)
NOV = date(2026, 11, 1)
DEC = date(2026, 12, 1)
# Monthly on the 17th: 39.90 until September, 44.90 from October.
PRICES = {6: "39.90", 7: "39.90", 8: "39.90", 9: "39.90", 10: "44.90"}


async def _streaming(session, months=PRICES, *, category=True, recurring=False):
    user_id, ws, _, _, card = await _workspace(session)
    fun = _category(user_id, ws, "Streaming")
    session.add(fun)
    series = None
    if recurring:
        series = RecurringTransaction(
            id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=card.id,
            description="Netflix", amount=Decimal("44.90"), currency="BRL", type="debit",
            frequency="monthly", day_of_month=17, start_date=date(2026, 6, 17),
            next_occurrence=date(2026, 11, 17), is_active=True, category_id=fun.id,
        )
        session.add(series)
    rows = []
    for month, amount in months.items():
        rows.append(_card_tx(
            user_id, ws, card, "NETFLIX.COM", amount, date(2026, month, 17),
            category_id=fun.id if category else None,
            recurring_transaction_id=series.id if series else None,
        ))
    session.add_all(rows)
    await session.commit()
    return user_id, ws, fun, rows


@pytest.mark.asyncio
async def test_a_card_subscription_that_got_dearer_is_in_the_month_close(session):
    _, ws, fun, _ = await _streaming(session)

    result = await build_month_close(session, ws.id, OCT, reference_date=date(2026, 11, 5))

    [change] = result.price_changes
    assert change.recurring_id is None and change.key
    assert change.direction == "up" and change.on_card
    assert (change.previous_amount, change.current_amount) == (Decimal("39.90"), Decimal("44.90"))
    assert change.monthly_amount == Decimal("44.90")
    assert change.category_id == fun.id
    assert change.description
    # Not the month after: the price held.
    assert (await build_month_close(session, ws.id, NOV, reference_date=date(2026, 12, 5))).price_changes == []


@pytest.mark.asyncio
async def test_a_card_subscription_that_got_cheaper_says_what_it_saves(session):
    _, ws, _, _ = await _streaming(session, {6: "55.90", 7: "55.90", 8: "55.90", 9: "55.90", 10: "44.90"})

    [change] = (await build_month_close(session, ws.id, OCT, reference_date=date(2026, 11, 5))).price_changes

    assert change.direction == "down"
    assert change.monthly_saving == Decimal("11.00")


@pytest.mark.asyncio
async def test_a_subscription_registered_as_recurring_is_listed_once(session):
    _, ws, _, _ = await _streaming(session, recurring=True)

    changes = (await build_month_close(session, ws.id, OCT, reference_date=date(2026, 11, 5))).price_changes

    assert len(changes) == 1 and changes[0].recurring_id is not None


@pytest.mark.asyncio
async def test_cancelling_a_card_subscription_counts_while_it_stops_charging(session):
    user_id, ws, _, _ = await _streaming(session)
    [change] = (await build_month_close(session, ws.id, OCT, reference_date=date(2026, 11, 5))).price_changes
    decisions = MonthCloseDecisions(
        subscriptions=[{
            "key": change.key, "action": "cancel", "description": "Netflix", "monthly_amount": "44.90",
        }],
        savings_found_monthly=Decimal("44.90"),
    )
    await close_month(session, ws.id, user_id, OCT, MonthCloseRequest(decisions=decisions), reference_date=date(2026, 11, 5))

    savings = (await build_month_close(session, ws.id, NOV, reference_date=date(2026, 12, 5))).savings

    [item] = savings.items
    assert item.kind == "cancelled" and item.held
    assert item.accumulated == Decimal("44.90")


@pytest.mark.asyncio
async def test_a_cancelled_card_subscription_that_still_charges_is_flagged(session):
    user_id, ws, _, rows = await _streaming(session, {**PRICES, 11: "44.90"})
    decisions = MonthCloseDecisions(
        subscriptions=[{"key": "netflix:monthly", "action": "cancel", "description": "Netflix", "monthly_amount": "44.90"}],
    )
    await close_month(session, ws.id, user_id, OCT, MonthCloseRequest(decisions=decisions), reference_date=date(2026, 11, 5))

    [item] = (await build_month_close(session, ws.id, NOV, reference_date=date(2026, 12, 5))).savings.items

    assert not item.held and item.last_charge == date(2026, 11, 17)


@pytest.mark.asyncio
async def test_a_card_subscription_is_expected_in_its_category(session):
    _, ws, fun, rows = await _streaming(session)

    detail = await build_category_detail(session, ws.id, fun.id, OCT, reference_date=date(2026, 11, 5))

    [expected] = detail.expected
    assert expected.recurring_id is None and expected.key
    assert expected.status == "done" and expected.on_card
    assert expected.date == date(2026, 10, 17) and expected.amount == Decimal("44.90")
    assert expected.transaction_ids == [rows[-1].id]


@pytest.mark.asyncio
async def test_a_card_subscription_not_charged_yet_this_month_is_upcoming(session):
    _, ws, fun, _ = await _streaming(session)

    detail = await build_category_detail(session, ws.id, fun.id, NOV, reference_date=date(2026, 11, 5))

    [expected] = detail.expected
    assert expected.status == "upcoming" and expected.date == date(2026, 11, 17)
    assert expected.transaction_ids == [] and expected.guess is None


async def _split_last_charge(session, user_id, ws, fun, rows):
    """October's charge split 70/30 between the subscription's category and another."""
    from app.schemas.transaction_category_line import (
        TransactionCategoryLineInput as Line,
        TransactionCategoryLinesInput as Lines,
    )
    from app.services import category_line_service

    work = _category(user_id, ws, "Work")
    session.add(work)
    await session.flush()
    await category_line_service.replace_lines(session, rows[-1], Lines(share_type="exact", lines=[
        Line(category_id=fun.id, amount=Decimal("31.43")),
        Line(category_id=work.id, amount=Decimal("13.47")),
    ]))
    await session.commit()
    return work


@pytest.mark.asyncio
async def test_a_split_card_subscription_is_expected_part_by_part(session):
    user_id, ws, fun, rows = await _streaming(session)
    work = await _split_last_charge(session, user_id, ws, fun, rows)

    for category, part in ((fun, "31.43"), (work, "13.47")):
        detail = await build_category_detail(session, ws.id, category.id, OCT, reference_date=date(2026, 11, 5))
        [expected] = detail.expected
        assert expected.status == "done" and expected.amount == Decimal(part)
        assert detail.actual == Decimal(part)


@pytest.mark.asyncio
async def test_a_split_card_subscription_not_charged_yet_takes_the_last_split(session):
    user_id, ws, fun, rows = await _streaming(session)
    work = await _split_last_charge(session, user_id, ws, fun, rows)

    for category, part in ((fun, "31.43"), (work, "13.47")):
        detail = await build_category_detail(session, ws.id, category.id, NOV, reference_date=date(2026, 11, 5))
        [expected] = detail.expected
        assert expected.status == "upcoming" and expected.amount == Decimal(part)


@pytest.mark.asyncio
async def test_a_card_charge_already_made_but_pending_counts_as_done(session):
    """ADR 0131: a card purchase already made still counts as done while the
    card reports it as pending."""
    _, ws, fun, rows = await _streaming(session)
    rows[-1].status = "pending"
    await session.commit()

    detail = await build_category_detail(session, ws.id, fun.id, OCT, reference_date=date(2026, 11, 5))

    [expected] = detail.expected
    assert expected.status == "done" and expected.date == date(2026, 10, 17)
    assert expected.amount == Decimal("44.90") and expected.transaction_ids == [rows[-1].id]
    assert detail.actual == Decimal("44.90")


@pytest.mark.asyncio
async def test_a_pending_card_charge_dated_after_today_is_upcoming_not_done(session):
    """A pending charge that has not happened yet (dated after today) stays
    upcoming on its own date, and is not part of the actual."""
    _, ws, fun, rows = await _streaming(session)
    rows[-1].status = "pending"
    await session.commit()

    detail = await build_category_detail(session, ws.id, fun.id, OCT, reference_date=date(2026, 10, 10))

    [expected] = detail.expected
    assert expected.status == "upcoming" and expected.date == date(2026, 10, 17)
    assert expected.transaction_ids == []
    assert detail.actual == Decimal("0")
