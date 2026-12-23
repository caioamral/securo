"""The Money Map: where the money came from and where it went (ADR 0223)."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.models.asset import Asset
from app.models.group import Group, GroupMember
from app.models.transaction_split import TransactionSplit
from app.services.income_consumption_service import build_income_consumption
from app.services.money_map_service import build_money_map, node_transactions
from tests.test_card_recurring import _tx
from tests.test_cash_plan import _card_tx, _category, _workspace

TODAY = date(2026, 12, 9)
START, END = date(2026, 11, 1), date(2026, 11, 30)


def _transfer(user_id, ws, name, *, saved=False, two_sided=False):
    category = _category(user_id, ws, name)
    category.treat_as_transfer = True
    category.counts_as_saved = saved
    category.separate_directions = two_sided
    return category


async def _scene(session):
    """A month with a salary, spending on both sides, and money that moves."""
    user_id, ws, checking, _, card = await _workspace(session)
    cats = {
        "salary": _category(user_id, ws, "Salary"),
        "groceries": _category(user_id, ws, "Groceries"),
        "invested": _transfer(user_id, ws, "Invested", saved=True),
        "back": _transfer(user_id, ws, "Redemption", two_sided=True),
        "lent": _transfer(user_id, ws, "Lent", two_sided=True),
        "own": _transfer(user_id, ws, "Between my accounts"),
    }
    session.add_all(cats.values())

    def tx(name, amount, day, category=None, kind="debit", month=11, **kw):
        row = _tx(
            user_id, ws, checking, name, amount, date(2026, month, day), type=kind,
            category_id=cats[category].id if category else None, **kw,
        )
        session.add(row)
        return row

    tx("ACME", "10000.00", 5, "salary", "credit", month=10)
    tx("ACME", "10000.00", 5, "salary", "credit")
    tx("MARKET", "1500.00", 8, "groceries")
    session.add(_card_tx(
        user_id, ws, card, "MARKET", "500.00", date(2026, 11, 28), category_id=cats["groceries"].id
    ))
    return user_id, ws, checking, card, cats, tx


def _amounts(report):
    return {(n.group, n.name): n.amount for n in report.nodes}


async def _map(session, ws, **kw):
    return await build_money_map(session, ws.id, START, END, reference_date=TODAY, **kw)


async def _assert_adds_up(session, ws, report):
    """The nodes add up to the totals, and each node's rows to the node."""
    for group in ("income", "expenses", "contributions", "withdrawals", "moved_in", "moved_out"):
        nodes = [n for n in report.nodes if n.group == group]
        assert sum((n.amount for n in nodes), Decimal("0")) == getattr(report, group), group
        for node in nodes:
            opened = await node_transactions(
                session, ws.id, report.start, report.end, node.group, node.key, reference_date=TODAY
            )
            assert opened.total == node.amount
            assert sum((t.amount for t in opened.transactions), Decimal("0")) == node.amount
            assert len(opened.transactions) == node.count
    assert report.result == report.income - report.expenses
    assert report.surplus == (
        report.result + report.withdrawals + report.moved_in - report.contributions - report.moved_out
    )


@pytest.mark.asyncio
async def test_income_and_spending_are_those_of_income_consumption(session):
    _, ws, *_ = await _scene(session)
    await session.commit()

    report = await _map(session, ws)

    assert _amounts(report) == {
        ("income", "Salary"): Decimal("10000.00"), ("expenses", "Groceries"): Decimal("2000.00"),
    }
    other = (await build_income_consumption(session, ws.id, month=START, reference_date=TODAY)).months[-1]
    assert (report.income, report.expenses, report.result) == (other.income, other.consumption, other.net)
    await _assert_adds_up(session, ws, report)


@pytest.mark.asyncio
async def test_what_has_no_category_shows_on_both_sides_and_is_never_netted(session):
    _, ws, _, _, _, tx = await _scene(session)
    tx("UNKNOWN IN", "300.00", 10, kind="credit")
    tx("UNKNOWN OUT", "120.00", 11)
    await session.commit()

    report = await _map(session, ws)

    amounts = _amounts(report)
    assert amounts[("income", None)] == Decimal("300.00")
    assert amounts[("expenses", None)] == Decimal("120.00")
    assert {n.key for n in report.nodes if n.name is None} == {"uncategorized"}
    await _assert_adds_up(session, ws, report)


@pytest.mark.asyncio
async def test_money_that_moves_is_apart_from_the_result(session):
    """Invested and taken back are their own groups, money lent keeps its own
    name, and a move between own accounts is nowhere."""
    _, ws, _, _, _, tx = await _scene(session)
    tx("BROKER", "3000.00", 10, "invested")
    tx("BROKER", "700.00", 20, "invested", "credit")
    tx("BROKER", "400.00", 21, "back", "credit")
    tx("FRIEND", "250.00", 12, "lent")
    tx("MY OTHER BANK", "9999.00", 13, "own")
    await session.commit()

    report = await _map(session, ws)

    amounts = _amounts(report)
    assert amounts[("contributions", "Invested")] == Decimal("3000.00")
    assert amounts[("withdrawals", "Invested")] == Decimal("700.00")
    assert amounts[("moved_in", "Redemption")] == Decimal("400.00")
    assert amounts[("moved_out", "Lent")] == Decimal("250.00")
    assert "Between my accounts" not in {n.name for n in report.nodes}
    assert report.result == Decimal("8000.00")
    assert report.surplus == Decimal("5850.00")
    await _assert_adds_up(session, ws, report)


@pytest.mark.asyncio
async def test_money_invested_and_back_the_same_day_is_on_neither_side(session):
    _, ws, _, _, _, tx = await _scene(session)
    tx("BROKER", "900.00", 10, "back", "credit")
    tx("BROKER", "900.00", 10, "invested")
    # Another day, another amount, or no investment in the pair: real moves.
    tx("BROKER", "800.00", 14, "invested")
    tx("BROKER", "800.00", 15, "back", "credit")
    tx("BROKER", "600.00", 16, "invested")
    tx("BROKER", "601.00", 16, "back", "credit")
    tx("ANA", "50.00", 17, "lent")
    tx("BRUNO", "50.00", 17, "lent", "credit")
    await session.commit()

    report = await _map(session, ws)

    assert (report.round_trips, report.round_trip_count) == (Decimal("900.00"), 1)
    assert report.contributions == Decimal("1400.00")
    assert report.moved_in == Decimal("1451.00")
    assert report.moved_out == Decimal("50.00")
    await _assert_adds_up(session, ws, report)


@pytest.mark.asyncio
async def test_a_payment_into_an_asset_is_money_set_aside(session):
    """ADR 0090: it leaves income and spending, whatever its category, so the
    map has to say where it went. A move between own accounts still is not."""
    user_id, ws, _, _, _, tx = await _scene(session)
    asset = Asset(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Flat", type="real_estate", currency="BRL"
    )
    session.add(asset)
    await session.flush()
    tx("BUILDER", "2000.00", 10, "groceries", asset_id=asset.id)
    tx("BUILDER", "100.00", 11, asset_id=asset.id)
    tx("RESERVE", "500.00", 12, "own", "credit", asset_id=asset.id)
    await session.commit()

    report = await _map(session, ws)

    assert report.contributions == Decimal("2100.00")
    assert report.withdrawals == 0
    assert report.expenses == Decimal("2000.00")
    await _assert_adds_up(session, ws, report)


@pytest.mark.asyncio
async def test_a_category_that_got_back_more_than_it_spent_is_negative(session):
    user_id, ws, _, _, _, tx = await _scene(session)
    refund = _category(user_id, ws, "Clothes")
    session.add(refund)
    tx("STORE", "300.00", 20, month=10).category_id = refund.id
    tx("STORE", "200.00", 10, kind="credit").category_id = refund.id
    await session.commit()

    report = await _map(session, ws)

    assert _amounts(report)[("expenses", "Clothes")] == Decimal("-200.00")
    assert report.expenses == Decimal("1800.00")
    await _assert_adds_up(session, ws, report)


@pytest.mark.asyncio
async def test_only_the_persons_own_part_is_in_a_node(session):
    user_id, ws, _, _, _, tx = await _scene(session)
    dinner = tx("DINNER", "100.00", 15)
    group = Group(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="People")
    session.add(group)
    await session.flush()
    me = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=ws.id, name="Me", is_self=True)
    ana = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=ws.id, name="Ana")
    session.add_all([me, ana])
    await session.flush()
    for member, amount in ((me, "40.00"), (ana, "60.00")):
        session.add(TransactionSplit(
            id=uuid.uuid4(), transaction_id=dinner.id, workspace_id=ws.id, group_member_id=member.id,
            share_amount=Decimal(amount),
        ))
    await session.commit()

    report = await _map(session, ws)
    [row] = (
        await node_transactions(session, ws.id, START, END, "expenses", "uncategorized", reference_date=TODAY)
    ).transactions

    assert _amounts(report)[("expenses", None)] == Decimal("40.00")
    assert (row.amount, row.whole, row.whole_currency) == (Decimal("40.00"), Decimal("100.00"), "BRL")


@pytest.mark.asyncio
async def test_accounts_keep_only_their_rows(session):
    _, ws, checking, card, _, _ = await _scene(session)
    await session.commit()

    on_card = await _map(session, ws, account_ids=[card.id])
    assert _amounts(on_card) == {("expenses", "Groceries"): Decimal("500.00")}
    opened = await node_transactions(
        session, ws.id, START, END, "expenses", account_ids=[card.id], reference_date=TODAY
    )
    assert [t.amount for t in opened.transactions] == [Decimal("500.00")]
    assert (await _map(session, ws, account_ids=[])).nodes == []


@pytest.mark.asyncio
async def test_the_routes_answer_and_check_the_range(client, auth_headers, test_transactions):
    report = await client.get("/api/reports/money-map", headers=auth_headers)
    assert report.status_code == 200
    for node in report.json()["nodes"]:
        opened = await client.get(
            "/api/reports/money-map/transactions",
            params={"group": node["group"], "key": node["key"]}, headers=auth_headers,
        )
        assert opened.status_code == 200
        assert opened.json()["total"] == node["amount"]
    for params in ({"start_date": "2026-01-01"}, {"start_date": "2026-01-02", "end_date": "2026-01-01"}):
        assert (await client.get("/api/reports/money-map", params=params, headers=auth_headers)).status_code == 422
    bad = await client.get("/api/reports/money-map/transactions", params={"group": "x"}, headers=auth_headers)
    assert bad.status_code == 422
