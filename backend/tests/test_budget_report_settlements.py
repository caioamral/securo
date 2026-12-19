"""The settlements with people in the budget against actual (ADR 0177)."""
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import event, select

from app.models.group import GroupMember
from app.schemas.transaction_split import TransactionSplitInput, TransactionSplitsInput
from app.models.group_settlement import GroupSettlement
from app.services import rule_people_service, split_service
from app.services.budget_report_service import build_budget_report
from tests.test_rule_people_actions import _tx, _world

TODAY = date(2026, 12, 15)


async def _split(session, test_user, test_workspace, account, member, when, amount="200.00"):
    tx = _tx(test_user, test_workspace, account, f"Parcela {when}", amount=amount, day=1)
    tx.date = when
    session.add(tx)
    await session.flush()
    await split_service.replace_splits(
        session, tx,
        TransactionSplitsInput(
            share_type="percent",
            splits=[TransactionSplitInput(group_member_id=member.id, share_pct=Decimal("100"))],
        ),
        test_user.id,
    )


async def _shay(session, test_user, test_workspace):
    account, group, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 5
    shay.charges_until_day = 30
    for when in (date(2026, 9, 10), date(2026, 10, 10), date(2026, 11, 10), date(2026, 12, 10)):
        await _split(session, test_user, test_workspace, account, shay, when)
    pix = _tx(test_user, test_workspace, account, "Pix Shay", kind="credit", amount="200.00", day=6)
    session.add(pix)
    await session.flush()
    assert await rule_people_service.apply(session, pix, [{"op": "receive_from_person", "value": str(shay.id)}])
    return account, group, shay


def _months(person):
    return {m.month: (m.pay_date, m.expected, m.received) for m in person.months}


async def test_a_person_with_a_day_shows_expected_and_received_per_month(session, test_user, test_workspace):
    await _shay(session, test_user, test_workspace)

    report = await build_budget_report(session, test_workspace.id, month=date(2026, 12, 1), months=3, reference_date=TODAY)

    assert [p.name for p in report.settlements] == ["Shay"]
    shay = report.settlements[0]
    assert _months(shay) == {
        date(2026, 10, 1): (date(2026, 10, 5), Decimal("200.00"), Decimal("0.00")),
        date(2026, 11, 1): (date(2026, 11, 5), Decimal("200.00"), Decimal("200.00")),
        date(2026, 12, 1): (date(2026, 12, 5), Decimal("200.00"), Decimal("0.00")),
    }
    # The last month's own account: expected in December, nothing received in it yet. The
    # older months and the Pix of November do not enter (ADR 0199).
    assert shay.still_missing == Decimal("200.00")


async def test_the_block_follows_the_months_the_report_shows(session, test_user, test_workspace):
    await _shay(session, test_user, test_workspace)

    report = await build_budget_report(session, test_workspace.id, month=date(2026, 12, 1), months=1, reference_date=TODAY)

    shay = report.settlements[0]
    assert list(_months(shay)) == [date(2026, 12, 1)]
    assert shay.still_missing == Decimal("200.00")


async def test_a_month_ahead_is_what_the_plan_projects_and_nothing_is_received(session, test_user, test_workspace):
    await _shay(session, test_user, test_workspace)

    report = await build_budget_report(session, test_workspace.id, month=date(2027, 1, 1), months=2, reference_date=TODAY)

    shay = report.settlements[0]
    dec, jan = shay.months
    assert (dec.expected, dec.received) == (Decimal("200.00"), Decimal("0.00"))
    # 5 Jan: what is unpaid up to its closing (30 Dec), the oldest first.
    assert (jan.pay_date, jan.expected, jan.received) == (date(2027, 1, 5), Decimal("600.00"), None)
    # The account of the last month: the 600 the plan projects for 5 Jan, with the unpaid
    # December carried into it, so December is not added on top.
    assert shay.still_missing == Decimal("600.00")


async def test_a_month_paid_in_full_is_up_to_date_even_with_older_debt(session, test_user, test_workspace):
    account, _, shay = await _shay(session, test_user, test_workspace)
    pix = _tx(test_user, test_workspace, account, "Pix Shay dez", kind="credit", amount="200.00", day=7)
    pix.date = date(2026, 12, 7)
    session.add(pix)
    await session.flush()
    assert await rule_people_service.apply(session, pix, [{"op": "receive_from_person", "value": str(shay.id)}])

    report = await build_budget_report(session, test_workspace.id, month=date(2026, 12, 1), months=1, reference_date=TODAY)

    person = report.settlements[0]
    assert (person.months[0].expected, person.months[0].received) == (Decimal("200.00"), Decimal("200.00"))
    # October's 200 is still unpaid, but the month's own account is closed (ADR 0199).
    assert person.still_missing == Decimal("0.00")


async def test_a_person_without_a_day_is_to_receive_with_no_forecast(session, test_user, test_workspace):
    account, group, _, shay = await _world(session, test_user, test_workspace)
    avaaz = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=test_workspace.id, name="Avaaz")
    session.add(avaaz)
    await session.flush()
    await _split(session, test_user, test_workspace, account, avaaz, date(2026, 11, 20), amount="300.00")

    report = await build_budget_report(session, test_workspace.id, month=date(2026, 12, 1), months=2, reference_date=TODAY)

    assert [p.name for p in report.settlements] == ["Avaaz"]
    person = report.settlements[0]
    assert person.pays_on_day is None
    assert person.still_missing == Decimal("300.00")
    assert [(m.expected, m.pay_date) for m in person.months] == [(None, None), (None, None)]


async def test_a_workspace_without_people_has_no_block(session, test_user, test_workspace):
    report = await build_budget_report(session, test_workspace.id, month=date(2026, 12, 1), months=1, reference_date=TODAY)
    assert report.settlements == []


async def test_the_queries_do_not_grow_with_the_months(session, test_user, test_workspace):
    from app.services.person_settlement_service import build_settlements

    await _shay(session, test_user, test_workspace)

    async def count(months: int) -> int:
        keys = [date(2026, 12 - months + 1 + i, 1) for i in range(months)] if months <= 12 else []
        seen: list[str] = []
        engine = session.bind.sync_engine
        listener = lambda conn, cursor, statement, *args: seen.append(statement)  # noqa: E731
        event.listen(engine, "before_cursor_execute", listener)
        try:
            await build_settlements(session, test_workspace.id, "BRL", keys, TODAY)
        finally:
            event.remove(engine, "before_cursor_execute", listener)
        return len(seen)

    await count(1)  # the first read warms what the session keeps
    assert await count(1) == await count(6) == await count(12)


async def test_what_the_user_paid_a_person_shows_in_its_own_column(session, test_user, test_workspace):
    """ADR 0201: a payment to the person, the other direction, is shown as `paid` and
    does not touch what they paid back or what is still missing."""
    _, group, shay = await _shay(session, test_user, test_workspace)
    me = next(m for m in (await session.execute(
        select(GroupMember).where(GroupMember.group_id == group.id))).scalars() if m.is_self)
    session.add(GroupSettlement(
        id=uuid.uuid4(), group_id=group.id, workspace_id=test_workspace.id, from_member_id=me.id,
        to_member_id=shay.id, amount=Decimal("75.50"), currency="BRL", date=date(2026, 12, 8),
    ))
    await session.flush()

    report = await build_budget_report(session, test_workspace.id, month=date(2026, 12, 1), months=2, reference_date=TODAY)

    person = report.settlements[0]
    nov, dec = person.months
    assert (nov.paid, dec.paid) == (Decimal("0.00"), Decimal("75.50"))
    assert (nov.received, dec.received) == (Decimal("200.00"), Decimal("0.00"))
    assert person.still_missing == Decimal("200.00")


async def test_a_person_only_paid_by_the_user_is_listed(session, test_user, test_workspace):
    _, group, _, shay = await _world(session, test_user, test_workspace)
    avaaz = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=test_workspace.id, name="Avaaz")
    session.add(avaaz)
    await session.flush()
    me = next(m for m in (await session.execute(
        select(GroupMember).where(GroupMember.group_id == group.id))).scalars() if m.is_self)
    session.add(GroupSettlement(
        id=uuid.uuid4(), group_id=group.id, workspace_id=test_workspace.id, from_member_id=me.id,
        to_member_id=avaaz.id, amount=Decimal("300.00"), currency="BRL", date=date(2026, 12, 3),
    ))
    await session.flush()

    report = await build_budget_report(session, test_workspace.id, month=date(2026, 12, 1), months=1, reference_date=TODAY)

    assert [p.name for p in report.settlements] == ["Avaaz"]
    assert report.settlements[0].months[0].paid == Decimal("300.00")
    # Paying someone who owed nothing is an advance: the balance now has them owing the user.
    assert report.settlements[0].still_missing == Decimal("300.00")
