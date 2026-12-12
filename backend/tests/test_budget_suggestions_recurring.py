"""Budget suggestions count registered recurring transactions once (ADR 0105).

What a registered schedule paid leaves the average and what it puts in the
month is added, so no payment is counted twice, and nothing it did not claim
is touched.
"""
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.services.budget_service import get_budget_suggestions

TARGET = date(2025, 6, 1)  # the window is March, April and May 2025


async def _account(session: AsyncSession, test_user, name: str, kind: str = "checking") -> Account:
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, name=name, type=kind, balance=Decimal("0"), currency="BRL"
    )
    session.add(account)
    await session.commit()
    return account


def _schedule(test_user, test_workspace, account, category, amount, *, frequency="monthly", start=date(2025, 1, 5),
              end=None, active=True, kind="debit", description="RENT"):
    return RecurringTransaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
        category_id=category.id, description=description, amount=Decimal(str(amount)), currency="BRL", type=kind,
        frequency=frequency, day_of_month=start.day, start_date=start, end_date=end, is_active=active,
        next_occurrence=start,
    )


def _row(test_user, account, category, amount, day, description="RENT", recurring=None, kind="debit"):
    return Transaction(
        id=uuid.uuid4(), user_id=test_user.id, account_id=account.id, category_id=category.id,
        description=description, amount=Decimal(str(amount)), currency="BRL", date=day, type=kind,
        source="manual", recurring_transaction_id=recurring.id if recurring else None,
        created_at=datetime.now(timezone.utc),
    )


async def _suggest(session, test_user, test_workspace):
    return await get_budget_suggestions(session, test_workspace.id, test_user.id, TARGET, 3)


def _of(response, category):
    return next(s for s in response.suggestions if s.category_id == category.id)


@pytest.mark.asyncio
async def test_a_recurring_bill_is_counted_once_from_its_schedule(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    checking = await _account(session, test_user, "Checking")
    home = test_categories[0]
    rent = _schedule(test_user, test_workspace, checking, home, 700)
    session.add(rent)
    await session.flush()
    session.add_all([
        # Three months of rent paid, linked to the schedule, and some other spending.
        *[_row(test_user, checking, home, 700, date(2025, m, 5), recurring=rent) for m in (3, 4, 5)],
        _row(test_user, checking, home, 90, date(2025, 4, 20), "HARDWARE"),
    ])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), home)

    assert suggestion.recurring_amount == Decimal("700.00")
    assert suggestion.recurring_count == 1
    assert suggestion.variable_amount == Decimal("30.00")  # only the 90 of hardware, over 3 months
    assert suggestion.suggested_amount == Decimal("730.00")  # not 700 + (2190 / 3)
    assert suggestion.has_recurring_history is True


@pytest.mark.asyncio
async def test_a_transaction_that_is_not_the_bill_stays_in_the_average(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    checking = await _account(session, test_user, "Checking")
    home = test_categories[0]
    rent = _schedule(test_user, test_workspace, checking, home, 700)
    session.add(rent)
    await session.flush()
    session.add_all([
        _row(test_user, checking, home, 700, date(2025, 4, 5), recurring=rent),
        # Same merchant, but nowhere near the bill's amount, and linked to nothing.
        _row(test_user, checking, home, 1500, date(2025, 5, 5)),
    ])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), home)

    assert suggestion.variable_amount == Decimal("500.00")  # the unlinked 1500 over 3 months
    assert suggestion.recurring_amount == Decimal("700.00")


@pytest.mark.asyncio
async def test_a_schedule_that_ended_leaves_the_average_and_adds_nothing(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    checking = await _account(session, test_user, "Checking")
    gym = test_categories[1]
    ended = _schedule(test_user, test_workspace, checking, gym, 150, end=date(2025, 5, 31), description="GYM")
    switched_off = _schedule(test_user, test_workspace, checking, gym, 40, active=False, description="APP")
    session.add_all([ended, switched_off])
    await session.flush()
    session.add_all([
        *[_row(test_user, checking, gym, 150, date(2025, m, 8), "GYM", recurring=ended) for m in (3, 4, 5)],
        _row(test_user, checking, gym, 40, date(2025, 5, 9), "APP", recurring=switched_off),
        _row(test_user, checking, gym, 30, date(2025, 5, 12), "TOWEL"),
    ])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), gym)

    assert suggestion.recurring_amount == Decimal("0.00")
    assert suggestion.variable_amount == Decimal("10.00")  # the towel only
    assert suggestion.suggested_amount == Decimal("10.00")


@pytest.mark.asyncio
async def test_a_yearly_bill_counts_only_in_its_month(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    checking = await _account(session, test_user, "Checking")
    insurance = test_categories[2]
    # Paid every June 5.
    policy = _schedule(test_user, test_workspace, checking, insurance, 1200, frequency="yearly",
                       start=date(2024, 6, 5), description="INSURANCE")
    session.add(policy)
    await session.commit()

    in_june = await _suggest(session, test_user, test_workspace)
    in_july = await get_budget_suggestions(session, test_workspace.id, test_user.id, date(2025, 7, 1), 3)

    assert _of(in_june, insurance).recurring_amount == Decimal("1200.00")
    assert all(s.category_id != insurance.id for s in in_july.suggestions)


@pytest.mark.asyncio
async def test_the_occurrence_already_generated_for_the_month_is_not_added_twice(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    checking = await _account(session, test_user, "Checking")
    home = test_categories[0]
    rent = _schedule(test_user, test_workspace, checking, home, 700)
    session.add(rent)
    await session.flush()
    session.add_all([
        _row(test_user, checking, home, 700, date(2025, 5, 5), recurring=rent),
        # The row generated ahead for June is the schedule's own, not a second payment.
        _row(test_user, checking, home, 700, date(2025, 6, 5), recurring=rent),
    ])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), home)

    assert suggestion.recurring_amount == Decimal("700.00")
    assert suggestion.variable_amount == Decimal("0.00")
    assert suggestion.suggested_amount == Decimal("700.00")


@pytest.mark.asyncio
async def test_a_bill_on_a_card_is_told_apart_and_income_is_left_out(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    card = await _account(session, test_user, "Card", "credit_card")
    checking = await _account(session, test_user, "Checking")
    fun = test_categories[1]
    streaming = _schedule(test_user, test_workspace, card, fun, 55, description="STREAMING")
    salary = _schedule(test_user, test_workspace, checking, fun, 5000, kind="credit", description="SALARY")
    session.add_all([streaming, salary])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), fun)

    assert suggestion.recurring_amount == Decimal("55.00")
    assert suggestion.recurring_card_amount == Decimal("55.00")


@pytest.mark.asyncio
async def test_a_payment_that_is_also_an_installment_leaves_the_average_once(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    card = await _account(session, test_user, "Card", "credit_card")
    home = test_categories[0]
    plan = _schedule(test_user, test_workspace, card, home, 250, description="SOFA 01/06")
    session.add(plan)
    await session.flush()
    first = _row(test_user, card, home, 250, date(2025, 5, 10), "SOFA 01/06", recurring=plan)
    first.installment_number, first.total_installments = 1, 6
    session.add(first)
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), home)

    # One 250 in the history, claimed by the installments and not again by the
    # schedule: the average is empty, never negative.
    assert suggestion.variable_amount == Decimal("0.00")


def _detected(test_user, test_workspace, account, category, amount, *, start=date(2025, 6, 5), description="RENT"):
    """What detection creates: a record that starts at the next charge, its past not linked."""
    record = _schedule(test_user, test_workspace, account, category, amount, start=start, description=description)
    record.source = "detected"
    record.auto_generate = False
    record.detected_key = description.lower()
    return record


@pytest.mark.asyncio
async def test_the_past_of_a_detected_schedule_is_not_counted_a_second_time(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    checking = await _account(session, test_user, "Checking")
    home = test_categories[0]
    session.add(_detected(test_user, test_workspace, checking, home, 700))
    # The payments it was detected from, linked to nothing.
    session.add_all([_row(test_user, checking, home, 700, date(2025, m, 5)) for m in (3, 4, 5)])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), home)

    assert suggestion.recurring_amount == Decimal("700.00")
    assert suggestion.variable_amount == Decimal("0.00")
    assert suggestion.suggested_amount == Decimal("700.00")  # not 1400


@pytest.mark.asyncio
async def test_a_linked_and_an_unlinked_payment_of_one_schedule_leave_the_average_once_each(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    checking = await _account(session, test_user, "Checking")
    home = test_categories[0]
    record = _detected(test_user, test_workspace, checking, home, 700)
    session.add(record)
    await session.flush()
    session.add_all([
        _row(test_user, checking, home, 700, date(2025, 3, 5)),  # before detection: no link
        _row(test_user, checking, home, 700, date(2025, 4, 5), recurring=record),
        _row(test_user, checking, home, 700, date(2025, 5, 5), recurring=record),
    ])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), home)

    assert suggestion.variable_amount == Decimal("0.00")
    assert suggestion.suggested_amount == Decimal("700.00")


@pytest.mark.asyncio
async def test_only_what_stands_for_the_schedule_is_taken_out(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    checking = await _account(session, test_user, "Checking")
    savings = await _account(session, test_user, "Savings")
    home = test_categories[0]
    session.add(_detected(test_user, test_workspace, checking, home, 700))
    session.add_all([
        _row(test_user, checking, home, 700, date(2025, 5, 5)),  # the bill
        _row(test_user, checking, home, 1500, date(2025, 5, 6), "RENT"),  # same merchant, far from the amount
        _row(test_user, savings, home, 700, date(2025, 5, 7), "RENT"),  # same merchant, another account
        _row(test_user, checking, home, 700, date(2025, 5, 8), "REPAIRS"),  # same amount, another merchant
    ])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), home)

    assert suggestion.variable_amount == Decimal("966.67")  # (1500 + 700 + 700) over 3 months
    assert suggestion.suggested_amount == Decimal("1666.67")


@pytest.mark.asyncio
async def test_a_schedule_that_adds_nothing_takes_nothing_out(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    checking = await _account(session, test_user, "Checking")
    gym = test_categories[1]
    ended = _detected(test_user, test_workspace, checking, gym, 150, description="GYM")
    ended.end_date = date(2025, 5, 31)
    session.add(ended)
    session.add_all([_row(test_user, checking, gym, 150, date(2025, m, 8), "GYM") for m in (3, 4, 5)])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), gym)

    # Nothing is added for the month, so nothing is taken from what was spent.
    assert suggestion.recurring_amount == Decimal("0.00")
    assert suggestion.variable_amount == Decimal("150.00")


# --- A payment the bank prints in its own words (the payee names the bill) --------


async def _payee(session, test_workspace, name: str):
    from app.models.payee import Payee

    payee = Payee(id=uuid.uuid4(), workspace_id=test_workspace.id, name=name)
    session.add(payee)
    await session.flush()
    return payee


def _bank_row(test_user, account, category, amount, day, description, payee):
    row = _row(test_user, account, category, amount, day, description)
    row.payee_id = payee.id
    row.source = "sync"
    return row


@pytest.mark.asyncio
async def test_a_payment_the_bank_describes_in_its_own_words_is_found_by_its_payee(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    """The bill's schedule is named after the payee; the bank prints "Pagamento de conta ..."."""
    checking = await _account(session, test_user, "Checking")
    home = test_categories[0]
    landlord = await _payee(session, test_workspace, "56.973.769 FRANCIELLY GONCALVES MEDEIROS")
    session.add(_detected(test_user, test_workspace, checking, home, 3222.88, description=landlord.name))
    session.add_all([
        _bank_row(test_user, checking, home, 3197, date(2025, 3, 10), "Pagamento de conta ROCHA IMOVEIS", landlord),
        _bank_row(test_user, checking, home, 3300.54, date(2025, 4, 10), "Pagamento de conta ROCHA IMOVEIS", landlord),
        _bank_row(test_user, checking, home, 3300.54, date(2025, 5, 10), "Pagamento com Pix ROCHA IMOVEIS", landlord),
    ])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), home)

    assert suggestion.recurring_amount == Decimal("3222.88")
    assert suggestion.variable_amount == Decimal("0.00")
    assert suggestion.suggested_amount == Decimal("3222.88")  # not twice the rent


@pytest.mark.asyncio
async def test_a_payee_does_not_claim_a_payment_far_from_the_bill(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    checking = await _account(session, test_user, "Checking")
    home = test_categories[0]
    utility = await _payee(session, test_workspace, "CELESC DISTRIBUICAO S.A")
    session.add(_detected(test_user, test_workspace, checking, home, 200, description=utility.name))
    session.add_all([
        _bank_row(test_user, checking, home, 199.96, date(2025, 5, 10), "Pagamento de conta CELESC", utility),
        _bank_row(test_user, checking, home, 900, date(2025, 5, 20), "Pagamento de conta CELESC", utility),  # a one-off
    ])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), home)

    assert suggestion.variable_amount == Decimal("300.00")  # only the 900, over 3 months
    assert suggestion.suggested_amount == Decimal("500.00")


@pytest.mark.asyncio
async def test_a_company_form_in_the_payee_does_not_tell_two_schedules_apart(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    """"TELEFONICA BRASIL S.A." and "TELEFONICA BRASIL" are one merchant; the amounts tell the two plans apart."""
    checking = await _account(session, test_user, "Checking")
    phone = test_categories[0]
    telco = await _payee(session, test_workspace, "TELEFONICA BRASIL S.A.")
    session.add(_detected(test_user, test_workspace, checking, phone, 41.17, description="TELEFONICA BRASIL S.A."))
    session.add(_detected(test_user, test_workspace, checking, phone, 54, description="TELEFONICA BRASIL"))
    session.add_all([
        _bank_row(test_user, checking, phone, 41.17, date(2025, 5, 10), "Pagamento com Pix TELEFONICA BRASIL S.A.", telco),
        _bank_row(test_user, checking, phone, 54, date(2025, 5, 10), "Pagamento com Pix TELEFONICA BRASIL S.A.", telco),
    ])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), phone)

    assert suggestion.recurring_amount == Decimal("95.17")
    assert suggestion.variable_amount == Decimal("0.00")


@pytest.mark.asyncio
async def test_a_payment_with_no_payee_and_another_description_stays_in_the_average(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    checking = await _account(session, test_user, "Checking")
    home = test_categories[0]
    session.add(_detected(test_user, test_workspace, checking, home, 700, description="LANDLORD"))
    session.add(_row(test_user, checking, home, 700, date(2025, 5, 5), "SOMETHING ELSE"))
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), home)

    assert suggestion.variable_amount == Decimal("233.33")


@pytest.mark.asyncio
async def test_the_payee_text_the_bank_sent_names_the_bill_when_the_filed_payee_has_another_name(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    """A sync files the payment under a payee named after its tax id; the schedule keeps the text the bank sent."""
    checking = await _account(session, test_user, "Checking")
    home = test_categories[0]
    filed = await _payee(session, test_workspace, "Francielly Goncalves Medeiros")
    session.add(_detected(test_user, test_workspace, checking, home, 3222.88,
                          description="56.973.769 FRANCIELLY GONCALVES MEDEIROS"))
    for month, amount in ((4, 3197), (5, 3300.54)):
        row = _bank_row(test_user, checking, home, amount, date(2025, month, 10),
                        "Pagamento de conta ROCHA IMOVEIS", filed)
        row.payee = "56.973.769 FRANCIELLY GONCALVES MEDEIROS"
        session.add(row)
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), home)

    assert suggestion.variable_amount == Decimal("0.00")
    assert suggestion.suggested_amount == Decimal("3222.88")


@pytest.mark.asyncio
async def test_a_payee_the_bank_renamed_is_found_by_the_bills_day_and_exact_amount(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    """"CLARO S.A." became "CLARO NXT TELECOMUNICACOES S/A": same day, same cents."""
    checking = await _account(session, test_user, "Checking")
    phone = test_categories[0]
    session.add(_detected(test_user, test_workspace, checking, phone, 105.80, start=date(2025, 6, 10), description="CLARO S A"))
    old = await _payee(session, test_workspace, "CLARO S.A.")
    new = await _payee(session, test_workspace, "CLARO NXT TELECOMUNICACOES S/A")
    session.add_all([
        _bank_row(test_user, checking, phone, 105.80, date(2025, 3, 10), "CLARO S.A.", old),
        _bank_row(test_user, checking, phone, 105.80, date(2025, 4, 10), "CLARO NXT TELECOMUNICACOES S/A", new),
        _bank_row(test_user, checking, phone, 105.80, date(2025, 5, 11), "CLARO NXT TELECOMUNICACOES S/A", new),
    ])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), phone)

    assert suggestion.recurring_amount == Decimal("105.80")
    assert suggestion.variable_amount == Decimal("0.00")


@pytest.mark.asyncio
async def test_the_same_amount_on_another_day_is_not_taken_for_the_bill(
    session: AsyncSession, test_user, test_workspace, test_categories
):
    checking = await _account(session, test_user, "Checking")
    other = await _account(session, test_user, "Other")
    phone = test_categories[0]
    session.add(_detected(test_user, test_workspace, checking, phone, 105.80, start=date(2025, 6, 10), description="CLARO S A"))
    payee = await _payee(session, test_workspace, "OFICINA DO ZE")
    session.add_all([
        _bank_row(test_user, checking, phone, 105.80, date(2025, 5, 25), "OFICINA DO ZE", payee),  # another day
        _bank_row(test_user, other, phone, 105.80, date(2025, 5, 10), "OFICINA DO ZE", payee),  # another account
        _bank_row(test_user, checking, phone, 105.81, date(2025, 4, 10), "OFICINA DO ZE", payee),  # a cent off
    ])
    await session.commit()

    suggestion = _of(await _suggest(session, test_user, test_workspace), phone)

    # none of the three is the bill's payment, so all stay in the average: (105.80 + 105.80 + 105.81) / 3
    assert suggestion.variable_amount == Decimal("105.80")
