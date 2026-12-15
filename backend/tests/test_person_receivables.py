"""What the people you split with owe you, in the cash plan (ADR 0175)."""
from datetime import date
from decimal import Decimal

from app.services import cash_plan_service, free_to_spend_service
from app.services.person_receivable_service import next_pay_day, receivables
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
    assert lines == [("dated", "inflow", Decimal("700.00"), [(date(2026, 12, 5), Decimal("700.00"))])]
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
