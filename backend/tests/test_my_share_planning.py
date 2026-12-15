"""The planning screens read the person's own part of a row (ADR 0173).

Income × Consumption, budget against actual and the month's closing used to
add up the whole amount of a purchase split with someone, and the whole of a
Pix that paid someone's share back. Both now count only what is the person's.
"""
import uuid
from decimal import Decimal

import pytest

from app.models.group import Group, GroupMember
from app.models.group_settlement import GroupSettlement
from app.models.transaction_split import TransactionSplit
from app.services.budget_report_service import build_budget_report
from app.services.income_consumption_service import build_income_consumption
from app.services.own_share_service import my_share_fractions, scoped
from tests.test_cash_plan import MONTH, TODAY, _category, _tx, _workspace
from tests.test_view_cache import _AsyncFake, _SyncFake, cache_on, store  # noqa: F401


async def _people(session, user_id, ws):
    group = Group(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="People")
    session.add(group)
    await session.flush()
    me = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=ws.id, name="Me", is_self=True)
    shay = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=ws.id, name="Shay")
    session.add_all([me, shay])
    await session.flush()
    return group, me, shay


def _split(tx, ws, member, amount):
    return TransactionSplit(
        id=uuid.uuid4(), transaction_id=tx.id, workspace_id=ws.id,
        group_member_id=member.id, share_amount=Decimal(amount),
    )


@pytest.mark.asyncio
async def test_a_purchase_split_with_a_person_counts_only_my_part(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    food = _category(user_id, ws, "Groceries")
    salary = _category(user_id, ws, "Salary")
    session.add_all([food, salary])
    session.add(_tx(user_id, ws, checking, "PAY", "1000.00", MONTH, type="credit", category_id=salary.id))
    tx = _tx(user_id, ws, checking, "MARKET", "100.00", MONTH, category_id=food.id)
    session.add(tx)
    _, me, shay = await _people(session, user_id, ws)
    await session.flush()
    session.add_all([_split(tx, ws, me, "50.00"), _split(tx, ws, shay, "50.00")])
    await session.commit()

    report = await build_budget_report(session, ws.id, reference_date=TODAY)
    consumed = await build_income_consumption(session, ws.id, month=MONTH, reference_date=TODAY)

    by_name = {line.category_name: line for line in report.months[0].lines}
    assert by_name["Groceries"].actual == Decimal("50.00")
    shown = next(m for m in consumed.months if m.month == MONTH)
    assert shown.consumption == Decimal("50.00")
    assert shown.income == Decimal("1000.00")


@pytest.mark.asyncio
async def test_a_purchase_all_for_someone_else_leaves_the_budget_untouched(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    food = _category(user_id, ws, "Groceries")
    session.add(food)
    tx = _tx(user_id, ws, checking, "MARKET", "100.00", MONTH, category_id=food.id)
    session.add(tx)
    _, _, shay = await _people(session, user_id, ws)
    await session.flush()
    session.add(_split(tx, ws, shay, "100.00"))
    await session.commit()

    report = await build_budget_report(session, ws.id, reference_date=TODAY)

    assert all(line.category_name != "Groceries" or line.actual == 0 for line in report.months[0].lines)


@pytest.mark.asyncio
async def test_a_pix_that_pays_a_person_back_is_not_income(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    pix = _tx(user_id, ws, checking, "PIX SHAY", "800.00", MONTH, type="credit")
    session.add(pix)
    group, me, shay = await _people(session, user_id, ws)
    await session.flush()
    session.add(GroupSettlement(
        id=uuid.uuid4(), group_id=group.id, workspace_id=ws.id, from_member_id=shay.id,
        to_member_id=me.id, amount=Decimal("600.00"), currency=pix.currency, date=MONTH,
        receiver_transaction_id=pix.id,
    ))
    await session.commit()

    fractions = await my_share_fractions(session, [pix])

    # 600 of the 800 paid someone back; the other 200 stays income.
    assert fractions[pix.id] == Decimal("0.25")


def test_the_scope_picks_my_part_the_others_or_everything():
    half = Decimal("0.5")
    assert scoped(Decimal("100"), half, "mine") == Decimal("50.0")
    assert scoped(Decimal("100"), half, "others") == Decimal("50.0")
    assert scoped(Decimal("100"), Decimal("0.3"), "others") == Decimal("70.0")
    assert scoped(Decimal("100"), half, "all") == Decimal("100")


@pytest.mark.asyncio
async def test_only_the_rows_with_something_to_take_off_are_asked_about(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    plain = _tx(user_id, ws, checking, "PLAIN", "10.00", MONTH)
    shared = _tx(user_id, ws, checking, "SHARED", "100.00", MONTH)
    session.add_all([plain, shared])
    _, me, shay = await _people(session, user_id, ws)
    await session.flush()
    session.add_all([_split(shared, ws, me, "25.00"), _split(shared, ws, shay, "75.00")])
    await session.commit()

    from app.services.own_share_service import rows_with_others_share

    assert await rows_with_others_share(session, ws.id) == frozenset({shared.id})
    fractions = await my_share_fractions(session, [plain, shared], ws.id)
    assert fractions == {shared.id: Decimal("0.25")}


@pytest.mark.asyncio
async def test_rows_with_nothing_to_take_off_cost_no_further_query(session, monkeypatch):
    user_id, ws, checking, _, _ = await _workspace(session)
    plain = _tx(user_id, ws, checking, "PLAIN", "10.00", MONTH)
    session.add(plain)
    await session.commit()

    from app.services import _query_filters

    async def never(*args, **kwargs):
        raise AssertionError("asked about a row with nothing to take off")

    monkeypatch.setattr(_query_filters, "forecast_owner_share_fractions", never)

    assert await my_share_fractions(session, [plain], ws.id) == {}


@pytest.mark.asyncio
async def test_the_set_of_rows_to_ask_about_is_kept_and_follows_the_data(session, cache_on):  # noqa: F811
    """Read once per data version (ADR 0169), and again after a split is saved."""
    from sqlalchemy import event

    from app.core import view_cache
    from app.services.own_share_service import rows_with_others_share

    view_cache.clear_shared()
    user_id, ws, checking, _, _ = await _workspace(session)
    tx = _tx(user_id, ws, checking, "MARKET", "100.00", MONTH)
    session.add(tx)
    _, me, shay = await _people(session, user_id, ws)
    await session.commit()

    statements: list[str] = []

    def count(conn, cursor, statement, *rest):
        statements.append(statement)

    engine = session.bind.sync_engine
    event.listen(engine, "before_cursor_execute", count)
    try:
        assert await rows_with_others_share(session, ws.id) == frozenset()
        assert await rows_with_others_share(session, ws.id) == frozenset()
        assert len(statements) == 1  # one query, then the kept answer

        session.add_all([_split(tx, ws, me, "50.00"), _split(tx, ws, shay, "50.00")])
        await session.commit()
        assert await rows_with_others_share(session, ws.id) == frozenset({tx.id})
    finally:
        event.remove(engine, "before_cursor_execute", count)
