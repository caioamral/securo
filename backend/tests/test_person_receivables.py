"""What the people you split with owe you, in the cash plan (ADR 0175)."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.models.account import Account
from app.schemas.group import GroupMemberUpdate
from app.services import card_bill_report_service, cash_plan_service, free_to_spend_service, group_service
from app.services.credit_card_service import apply_effective_date
from app.services.person_receivable_service import cutoff_before, next_pay_day, owed_until, receivables
from tests.test_rule_people_actions import _tx, _world
from app.schemas.transaction_split import TransactionSplitInput, TransactionSplitsInput
from app.services import split_service

TODAY = date(2026, 11, 20)


async def _owing(session, test_user, test_workspace, account, shay, amounts):
    """Expenses of the user's, each wholly the person's."""
    for i, amount in enumerate(amounts):
        tx = _tx(test_user, test_workspace, account, f"Compra {i}", amount=amount, day=5 + i)
        session.add(tx)
        await session.flush()
        await split_service.replace_splits(
            session, tx,
            TransactionSplitsInput(
                share_type="percent",
                splits=[TransactionSplitInput(group_member_id=shay.id, share_pct=Decimal("100"))],
            ),
            test_user.id,
        )
    await session.flush()


def test_next_pay_day_is_after_today_and_short_months_pay_on_their_last_day():
    assert next_pay_day(5, date(2026, 11, 20)) == date(2026, 12, 5)
    assert next_pay_day(25, date(2026, 11, 20)) == date(2026, 11, 25)
    assert next_pay_day(20, date(2026, 11, 20)) == date(2026, 12, 20)
    assert next_pay_day(31, date(2027, 1, 31)) == date(2027, 2, 28)
    assert next_pay_day(5, date(2026, 12, 20)) == date(2027, 1, 5)


async def test_nobody_owing_means_no_receivable(session, test_user, test_workspace):
    assert await receivables(session, test_workspace.id, "BRL", TODAY) == ([], [])
    await _world(session, test_user, test_workspace)
    assert await receivables(session, test_workspace.id, "BRL", TODAY) == ([], [])


async def test_the_whole_balance_is_due_on_the_next_pay_day(session, test_user, test_workspace):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 5
    await _owing(session, test_user, test_workspace, account, shay, ["100.00", "600.00"])

    rows, unconverted = await receivables(session, test_workspace.id, "BRL", TODAY)

    assert unconverted == []
    assert [(r.name, r.amount, r.date) for r in rows] == [("Shay", Decimal("700.00"), date(2026, 12, 5))]

    plan = await cash_plan_service.build_cash_plan(session, test_workspace.id, months=2, reference_date=TODAY)
    assert plan.receivables_without_date == []
    without = {m.month: m.inflow for m in plan.months}
    sheet = next(m for m in plan.months if m.month == date(2026, 12, 1))
    lines = [(line.kind, line.direction.value, line.due, [(i.date, i.amount) for i in line.dated])
             for line in sheet.sheet if line.name == "Shay"]
    assert lines == [("person", "inflow", Decimal("700.00"), [(date(2026, 12, 5), Decimal("700.00"))])]
    assert without[date(2026, 12, 1)] >= Decimal("700.00")


async def test_a_person_without_a_day_is_listed_apart_and_never_projected(session, test_user, test_workspace):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    await _owing(session, test_user, test_workspace, account, shay, ["600.00"])

    with_person = await cash_plan_service.build_cash_plan(session, test_workspace.id, months=2, reference_date=TODAY)
    assert [(r.name, r.amount) for r in with_person.receivables_without_date] == [("Shay", Decimal("600.00"))]
    assert not any(e.name == "Shay" for e in with_person.agenda)

    shay.pays_on_day = 5
    await session.flush()
    plan = await cash_plan_service.build_cash_plan(session, test_workspace.id, months=2, reference_date=date(2026, 11, 21))
    assert plan.receivables_without_date == []
    december = next(m for m in plan.months if m.month == date(2026, 12, 1))
    assert any(line.name == "Shay" for line in december.sheet)


async def test_a_person_who_pays_this_month_shows_in_free_to_spend_beside_the_figure(
    session, test_user, test_workspace
):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 25
    await _owing(session, test_user, test_workspace, account, shay, ["600.00"])

    result = await free_to_spend_service.build_free_to_spend(
        session, test_workspace.id, test_user.id, reference_date=TODAY
    )

    assert [(i.name, i.date, i.amount) for i in result.incoming] == [("Shay", date(2026, 11, 25), Decimal("600.00"))]
    assert result.free_with_incoming == result.free + Decimal("600.00")
    assert result.awaiting == []


async def test_a_person_who_owes_nothing_or_is_owed_adds_nothing(session, test_user, test_workspace):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 5
    await session.flush()
    plan = await cash_plan_service.build_cash_plan(session, test_workspace.id, months=2, reference_date=TODAY)
    assert plan.receivables_without_date == []
    assert not any(e.name == "Shay" for e in plan.agenda)


async def test_a_workspace_without_people_costs_one_lookup_and_a_balance_costs_a_flat_few(
    session, test_user, test_workspace
):
    from sqlalchemy import event

    async def count() -> int:
        seen: list[str] = []
        engine = session.bind.sync_engine
        listener = lambda conn, cursor, statement, *args: seen.append(statement)  # noqa: E731
        event.listen(engine, "before_cursor_execute", listener)
        try:
            await receivables(session, test_workspace.id, "BRL", TODAY)
        finally:
            event.remove(engine, "before_cursor_execute", listener)
        return len(seen)

    assert await count() == 1

    account, _, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 5
    await _owing(session, test_user, test_workspace, account, shay, ["100.00"])
    few = await count()
    await _owing(session, test_user, test_workspace, account, shay, ["50.00"] * 5)
    assert await count() == few


async def test_the_pix_a_person_paid_back_is_not_counted_again_as_typical_income(
    session, test_user, test_workspace
):
    from app.services import rule_people_service

    account, group, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 5
    await _owing(session, test_user, test_workspace, account, shay, ["700.00"])
    before = await cash_plan_service.build_cash_plan(session, test_workspace.id, months=2, reference_date=TODAY)

    pix = _tx(test_user, test_workspace, account, "Pix Shay", kind="credit", amount="700.00", day=15)
    session.add(pix)
    await session.flush()
    assert await rule_people_service.apply(
        session, pix, [{"op": "receive_from_person", "value": str(shay.id)}]
    )
    after = await cash_plan_service.build_cash_plan(session, test_workspace.id, months=2, reference_date=TODAY)

    assert after.receivables_without_date == []
    assert (await receivables(session, test_workspace.id, "BRL", TODAY))[0] == []
    assert after.daily_typical_income == before.daily_typical_income


def test_the_cutoff_is_the_last_closing_before_the_pay_day():
    assert cutoff_before(date(2027, 1, 5), 30) == date(2026, 12, 30)
    assert cutoff_before(date(2026, 12, 5), 3) == date(2026, 12, 3)
    assert cutoff_before(date(2026, 12, 5), 5) == date(2026, 11, 5)
    assert cutoff_before(date(2026, 3, 5), 31) == date(2026, 2, 28)
    assert owed_until(date(2027, 1, 5), None) == date(2027, 1, 5)
    assert owed_until(date(2027, 1, 5), 30) == date(2026, 12, 30)


async def test_a_future_installment_is_not_owed_yet(session, test_user, test_workspace):
    """A purchase in 3 installments: the first dated, the other two ahead."""
    account, _, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 5
    for day_offset, when in enumerate((date(2026, 11, 10), date(2026, 12, 10), date(2027, 1, 10))):
        tx = _tx(test_user, test_workspace, account, f"Parcela {day_offset + 1}/3", amount="200.00", day=10)
        tx.date = when
        session.add(tx)
        await session.flush()
        await split_service.replace_splits(
            session, tx,
            TransactionSplitsInput(
                share_type="percent",
                splits=[TransactionSplitInput(group_member_id=shay.id, share_pct=Decimal("100"))],
            ),
            test_user.id,
        )

    rows, _ = await receivables(session, test_workspace.id, "BRL", TODAY)
    # Pays on 5 Dec: what was dated up to that day; the 10 Dec and 10 Jan ones come later.
    assert [(r.date, r.amount) for r in rows] == [(date(2026, 12, 5), Decimal("200.00"))]

    shay.charges_until_day = 30
    await session.flush()
    rows, _ = await receivables(session, test_workspace.id, "BRL", TODAY)
    # Cutoff on 30 Nov: the 10 Nov installment only, same here; the next payment (5 Jan)
    # will take the one of 10 Dec, never the one of 10 Jan.
    assert [(r.date, r.amount) for r in rows] == [(date(2026, 12, 5), Decimal("200.00"))]


async def test_a_purchase_after_the_closing_waits_for_the_next_payment(session, test_user, test_workspace):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 5
    shay.charges_until_day = 30
    for amount, when in (("300.00", date(2026, 11, 28)), ("150.00", date(2026, 12, 3))):
        tx = _tx(test_user, test_workspace, account, "Compra", amount=amount, day=1)
        tx.date = when
        session.add(tx)
        await session.flush()
        await split_service.replace_splits(
            session, tx,
            TransactionSplitsInput(
                share_type="percent",
                splits=[TransactionSplitInput(group_member_id=shay.id, share_pct=Decimal("100"))],
            ),
            test_user.id,
        )

    rows, _ = await receivables(session, test_workspace.id, "BRL", TODAY)

    # Pays on 5 Dec what closed on 30 Nov: the 28 Nov purchase; the 3 Dec one goes on 5 Jan.
    assert [(r.date, r.amount) for r in rows] == [(date(2026, 12, 5), Decimal("300.00"))]


async def _installments(session, test_user, test_workspace, account, shay, dates, amount="200.00"):
    for i, when in enumerate(dates):
        tx = _tx(test_user, test_workspace, account, f"Parcela {i + 1}/{len(dates)}", amount=amount, day=10)
        tx.date = when
        session.add(tx)
        await session.flush()
        await split_service.replace_splits(
            session, tx,
            TransactionSplitsInput(
                share_type="percent",
                splits=[TransactionSplitInput(group_member_id=shay.id, share_pct=Decimal("100"))],
            ),
            test_user.id,
        )


def test_what_was_paid_goes_to_the_oldest_window_and_an_overpayment_carries_on():
    from app.services.person_receivable_service import due_by_window

    gross = [Decimal("200"), Decimal("300"), Decimal("100")]
    assert due_by_window(gross, Decimal("0")) == [Decimal("200"), Decimal("300"), Decimal("100")]
    assert due_by_window(gross, Decimal("150")) == [Decimal("50"), Decimal("300"), Decimal("100")]
    assert due_by_window(gross, Decimal("200")) == [Decimal("0"), Decimal("300"), Decimal("100")]
    assert due_by_window(gross, Decimal("350")) == [Decimal("0"), Decimal("150"), Decimal("100")]
    assert due_by_window(gross, Decimal("900")) == [Decimal("0"), Decimal("0"), Decimal("0")]


async def test_each_pay_day_ahead_owes_what_was_dated_in_its_own_window(session, test_user, test_workspace):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 5
    shay.charges_until_day = 30
    await _installments(
        session, test_user, test_workspace, account, shay,
        (date(2026, 11, 10), date(2026, 12, 10), date(2027, 1, 10), date(2027, 2, 10)),
    )

    rows, _ = await receivables(session, test_workspace.id, "BRL", TODAY, date(2027, 2, 28))

    # 5 Dec closes 30 Nov (the 10 Nov one), 5 Jan closes 30 Dec (the 10 Dec one),
    # 5 Feb closes 30 Jan (the 10 Jan one); the 10 Feb one is not owed within the horizon.
    assert [(r.date, r.amount) for r in rows] == [
        (date(2026, 12, 5), Decimal("200.00")),
        (date(2027, 1, 5), Decimal("200.00")),
        (date(2027, 2, 5), Decimal("200.00")),
    ]
    # Without a horizon only the next one is read, as before.
    rows, _ = await receivables(session, test_workspace.id, "BRL", TODAY)
    assert [(r.date, r.amount) for r in rows] == [(date(2026, 12, 5), Decimal("200.00"))]


async def test_a_payment_already_registered_takes_the_oldest_window_first(session, test_user, test_workspace):
    from app.services import rule_people_service

    account, _, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 5
    shay.charges_until_day = 30
    await _installments(
        session, test_user, test_workspace, account, shay,
        (date(2026, 11, 10), date(2026, 12, 10)),
    )
    pix = _tx(test_user, test_workspace, account, "Pix Shay", kind="credit", amount="200.00", day=15)
    session.add(pix)
    await session.flush()
    assert await rule_people_service.apply(
        session, pix, [{"op": "receive_from_person", "value": str(shay.id)}]
    )

    rows, _ = await receivables(session, test_workspace.id, "BRL", TODAY, date(2027, 1, 31))

    # The Pix settles the November installment, so 5 Dec owes nothing and 5 Jan keeps its own.
    assert [(r.date, r.amount) for r in rows] == [(date(2027, 1, 5), Decimal("200.00"))]


async def test_the_plan_projects_the_person_on_every_pay_day_in_the_horizon(session, test_user, test_workspace):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 5
    shay.charges_until_day = 30
    await _installments(
        session, test_user, test_workspace, account, shay,
        (date(2026, 11, 10), date(2026, 12, 10), date(2027, 1, 10)),
    )

    plan = await cash_plan_service.build_cash_plan(session, test_workspace.id, months=4, reference_date=TODAY)

    shay_days = [
        (i.date, i.amount)
        for month in plan.months
        for line in month.sheet
        if line.name == "Shay"
        for i in line.dated
    ]
    assert shay_days == [
        (date(2026, 12, 5), Decimal("200.00")),
        (date(2027, 1, 5), Decimal("200.00")),
        (date(2027, 2, 5), Decimal("200.00")),
    ]
    assert plan.receivables_without_date == []


async def test_the_queries_stay_flat_as_the_horizon_grows(session, test_user, test_workspace):
    from sqlalchemy import event

    account, _, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 5
    shay.charges_until_day = 30
    await _installments(
        session, test_user, test_workspace, account, shay,
        (date(2026, 11, 10), date(2026, 12, 10), date(2027, 1, 10)),
    )

    async def count(horizon_end) -> int:
        seen: list[str] = []
        engine = session.bind.sync_engine
        listener = lambda conn, cursor, statement, *args: seen.append(statement)  # noqa: E731
        event.listen(engine, "before_cursor_execute", listener)
        try:
            await receivables(session, test_workspace.id, "BRL", TODAY, horizon_end)
        finally:
            event.remove(engine, "before_cursor_execute", listener)
        return len(seen)

    await count(None)  # the first read warms what the session keeps
    assert await count(date(2027, 1, 31)) == await count(date(2029, 12, 31)) == await count(None)


async def test_installments_not_charged_yet_are_owed_on_their_own_pay_days(session, test_user, test_workspace):
    """A synced purchase has no row for the installments to come: they are owed
    in the shares of its latest row, on the pay day of the window they fall in."""
    from sqlalchemy import select

    from app.models.transaction import Transaction

    account, _, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 5
    shay.charges_until_day = 30
    await _installments(session, test_user, test_workspace, account, shay, (date(2026, 11, 10),))
    row = (await session.execute(select(Transaction).where(Transaction.workspace_id == test_workspace.id))).scalars().first()

    projected = [(date(2026, 12, 10), None, row), (date(2027, 1, 10), None, row), (date(2027, 2, 10), None, row)]
    rows, _ = await receivables(
        session, test_workspace.id, "BRL", TODAY, date(2027, 3, 31), projected_rows=projected
    )

    assert [(r.date, r.amount) for r in rows] == [
        (date(2026, 12, 5), Decimal("200.00")),
        (date(2027, 1, 5), Decimal("200.00")),
        (date(2027, 2, 5), Decimal("200.00")),
        (date(2027, 3, 5), Decimal("200.00")),
    ]


async def _card(session, test_user, test_workspace, close_day=30, due_day=7, name="Cartão"):
    card = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name=name,
        type="credit_card", balance=Decimal("0"), currency="BRL",
        statement_close_day=close_day, payment_due_day=due_day,
    )
    session.add(card)
    await session.flush()
    return card


async def _bought(session, test_user, test_workspace, account, shay, amount, day):
    """A purchase wholly the person's, on the bill the card's cycle puts it on."""
    tx = _tx(test_user, test_workspace, account, f"Compra {amount}", amount=amount, day=day)
    apply_effective_date(tx, account)
    session.add(tx)
    await session.flush()
    await split_service.replace_splits(
        session, tx,
        TransactionSplitsInput(
            share_type="percent",
            splits=[TransactionSplitInput(group_member_id=shay.id, share_pct=Decimal("100"))],
        ),
        test_user.id,
    )
    await session.flush()
    return tx


async def _due(session, test_workspace, horizon=date(2027, 3, 31)):
    rows, _ = await receivables(session, test_workspace.id, "BRL", TODAY, horizon)
    return [(r.date, r.amount) for r in rows]


async def test_by_card_bill_a_purchase_is_owed_once_its_bill_closed(session, test_user, test_workspace):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 5
    shay.charges_by_card_bill = True
    card = await _card(session, test_user, test_workspace)
    # Closes on the 30th: the 29th is on the bill closing 30/11, the 30th opens the next.
    await _bought(session, test_user, test_workspace, card, shay, "100.00", 29)
    await _bought(session, test_user, test_workspace, card, shay, "40.00", 30)
    # Another card follows its own bill: 29/11 is on the one closing 10/12, after the pay day.
    other = await _card(session, test_user, test_workspace, close_day=10, due_day=20, name="Outro")
    await _bought(session, test_user, test_workspace, other, shay, "7.00", 29)
    # Money from the account has no bill: by its date.
    await _bought(session, test_user, test_workspace, account, shay, "5.00", 29)

    assert await _due(session, test_workspace) == [
        (date(2026, 12, 5), Decimal("105.00")),
        (date(2027, 1, 5), Decimal("47.00")),
    ]


async def test_by_card_bill_moving_a_purchase_to_the_next_bill_moves_the_pay_day(
    session, test_user, test_workspace
):
    _, _, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 5
    shay.charges_by_card_bill = True
    card = await _card(session, test_user, test_workspace)
    tx = await _bought(session, test_user, test_workspace, card, shay, "100.00", 29)
    assert await _due(session, test_workspace) == [(date(2026, 12, 5), Decimal("100.00"))]

    await card_bill_report_service.move_to_next_bill(session, test_workspace.id, tx.id)

    assert await _due(session, test_workspace) == [(date(2027, 1, 5), Decimal("100.00"))]
    plan = await cash_plan_service.build_cash_plan(session, test_workspace.id, months=3, reference_date=TODAY)
    assert [
        (i.date, i.amount) for m in plan.months for line in m.sheet if line.name == "Shay" for i in line.dated
    ] == [(date(2027, 1, 5), Decimal("100.00"))]


async def test_by_card_bill_an_installment_to_come_is_owed_after_its_bill_closes(
    session, test_user, test_workspace
):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 5
    shay.charges_by_card_bill = True
    row = await _bought(session, test_user, test_workspace, account, shay, "10.00", 10)

    # Charged on 10/12 on the bill that closes on 30/12: paid on 5/1, not 5/12.
    rows, _ = await receivables(
        session, test_workspace.id, "BRL", TODAY, date(2027, 2, 28),
        projected_rows=[(date(2026, 12, 10), date(2026, 12, 30), row)],
    )

    assert [(r.date, r.amount) for r in rows] == [
        (date(2026, 12, 5), Decimal("10.00")),
        (date(2027, 1, 5), Decimal("10.00")),
    ]


async def test_choosing_one_cutoff_clears_the_other(session, test_user, test_workspace):
    _, group, _, shay = await _world(session, test_user, test_workspace)

    async def update(**fields):
        member = await group_service.update_member(
            session, group.id, shay.id, test_workspace.id, GroupMemberUpdate(**fields)
        )
        assert member is not None
        return member.charges_until_day, member.charges_by_card_bill

    assert await update(charges_until_day=30) == (30, False)
    assert await update(charges_by_card_bill=True) == (None, True)
    assert await update(pays_on_day=5) == (None, True)
    assert await update(charges_until_day=25) == (25, False)
    with pytest.raises(ValueError):
        GroupMemberUpdate(charges_until_day=30, charges_by_card_bill=True)
