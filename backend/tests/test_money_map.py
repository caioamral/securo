"""The Money Map: where the money came from and where it went (ADR 0223, 0226)."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.models.account import Account
from app.models.asset import Asset
from app.models.card_recurring_hidden import CardRecurringHidden
from app.models.group import Group, GroupMember
from app.models.mortgage_payment_allocation import MortgagePaymentAllocation
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction_split import TransactionSplit
from app.services.card_recurring_service import detect_card_recurring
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
    """ADR 0090, 0233: it leaves income and spending, whatever its category, so
    the map says where it went, and what came back from it, even under a
    category of moves between own accounts. Income × Consumption agrees."""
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
    assert report.withdrawals == Decimal("500.00")
    assert report.expenses == Decimal("2000.00")
    await _assert_adds_up(session, ws, report)
    other = (await build_income_consumption(session, ws.id, month=START, reference_date=TODAY)).months[-1]
    assert other.saved == report.contributions - report.withdrawals


@pytest.mark.asyncio
async def test_the_savings_leg_of_a_move_is_not_the_asset_coming_back(session):
    """ADR 0233: both legs linked to the asset would cancel each other."""
    user_id, ws, _, _, cats, tx = await _scene(session)
    asset = Asset(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Flat", type="real_estate", currency="BRL"
    )
    savings = Account(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Savings", type="savings",
        balance=Decimal("0"), currency="BRL",
    )
    session.add_all([asset, savings])
    await session.flush()
    tx("RESERVE", "500.00", 12, "own", asset_id=asset.id)
    session.add(_tx(
        user_id, ws, savings, "RESERVE", "500.00", date(2026, 11, 12), type="credit",
        category_id=cats["own"].id, asset_id=asset.id,
    ))
    await session.commit()

    report = await _map(session, ws)

    assert (report.contributions, report.withdrawals, report.round_trips) == (Decimal("500.00"), 0, 0)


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


async def _by(session, ws, group_by, **kw):
    """The expenses' nodes of a view, after checking that they, the
    categories in them and the rows of both add up, and that the view
    changes no total."""
    report = await _map(session, ws, group_by=group_by, **kw)
    plain = await _map(session, ws, **kw)
    assert report.model_dump(exclude={"nodes"}) == plain.model_dump(exclude={"nodes"})
    others = [[n for n in r.nodes if n.group != "expenses"] for r in (report, plain)]
    assert others[0] == others[1]
    nodes = [n for n in report.nodes if n.group == "expenses"]
    assert sum((n.amount for n in nodes), Decimal("0")) == report.expenses

    async def rows(key, category=None):
        return await node_transactions(
            session, ws.id, START, END, "expenses", key, reference_date=TODAY, group_by=group_by, category=category
        )

    seen = []
    for node in nodes:
        opened = await rows(node.key)
        assert (opened.total, len(opened.transactions)) == (node.amount, node.count)
        seen += [t.transaction_id for t in opened.transactions]
        assert sum((c.amount for c in node.categories), Decimal("0")) == node.amount
        for category in node.categories:
            inside = await rows(node.key, category.key)
            assert (inside.total, len(inside.transactions)) == (category.amount, category.count)
    assert len(seen) == len(set(seen))
    return {n.key: n for n in nodes}


@pytest.mark.asyncio
async def test_spending_by_type_takes_the_transactions_own_type_first(session):
    user_id, ws, _, _, cats, tx = await _scene(session)
    cats["groceries"].spending_type = "essential_variable"
    tx("PARTY", "200.00", 9, "groceries", spending_type_override="cuttable")
    tx("GIFT", "30.00", 9, spending_type_override="cuttable")
    tx("UNKNOWN", "70.00", 10)
    await session.commit()

    nodes = await _by(session, ws, "spending_type")

    assert {key: node.amount for key, node in nodes.items()} == {
        "essential_variable": Decimal("2000.00"), "cuttable": Decimal("230.00"), "untyped": Decimal("70.00"),
    }
    assert [(c.name, c.amount) for c in nodes["cuttable"].categories] == [
        ("Groceries", Decimal("200.00")), (None, Decimal("30.00")),
    ]


async def _natures_scene(session):
    """One expense of each nature, and those that could be of two."""
    user_id, ws, checking, card, cats, tx = await _scene(session)
    loan = Account(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Loan", type="loan", balance=Decimal("0"),
        currency="BRL",
    )
    session.add(loan)
    await session.flush()

    def bill(name, **kw):
        row = RecurringTransaction(
            id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=checking.id, description=name,
            amount=Decimal("100.00"), currency="BRL", type="debit", frequency="monthly",
            start_date=date(2026, 1, 10), next_occurrence=date(2026, 12, 10), **kw,
        )
        session.add(row)
        return row

    rent, loan_bill, streaming = bill("RENT"), bill("LOAN BILL", loan_account_id=loan.id), bill("NETFLIX")
    await session.flush()
    tx("RENT", "1000.00", 10, recurring_transaction_id=rent.id)
    tx("LOAN BILL", "800.00", 10, recurring_transaction_id=loan_bill.id)
    split = tx("BANK", "400.00", 11)
    await session.flush()
    session.add(MortgagePaymentAllocation(
        id=uuid.uuid4(), workspace_id=ws.id, payment_transaction_id=split.id, loan_account_id=loan.id,
        principal_amount=Decimal("300.00"), interest_amount=Decimal("100.00"),
    ))
    session.add(_card_tx(
        user_id, ws, card, "SOFA 02/10", "150.00", date(2026, 11, 7), installment_number=2, total_installments=10,
    ))
    for month in range(6, 12):
        # Registered as a bill too: a subscription comes first.
        session.add(_card_tx(
            user_id, ws, card, "NETFLIX.COM", "44.90", date(2026, month, 17), recurring_transaction_id=streaming.id,
        ))
        for day in (3, 9, 15, 22):
            session.add(_card_tx(
                user_id, ws, card, "DL*UberRides", f"{12 + month * 1.3 + day * 0.7:.2f}", date(2026, month, day),
            ))
    await session.commit()
    return user_id, ws, card


@pytest.mark.asyncio
async def test_each_expense_is_of_one_nature(session):
    _, ws, _ = await _natures_scene(session)

    nodes = await _by(session, ws, "nature")

    rides = sum((Decimal(f"{12 + 11 * 1.3 + day * 0.7:.2f}") for day in (3, 9, 15, 22)), Decimal("0"))
    assert {key: (node.amount, node.count) for key, node in nodes.items()} == {
        "debt": (Decimal("1200.00"), 2),
        "recurring": (Decimal("1000.00"), 1),
        "installment": (Decimal("150.00"), 1),
        "subscription": (Decimal("44.90"), 1),
        "habit": (rides, 4),
        "one_off": (Decimal("2000.00"), 2),
    }
    assert [c.name for c in nodes["one_off"].categories] == ["Groceries"]


@pytest.mark.asyncio
async def test_what_the_person_said_is_no_subscription_falls_to_the_next_nature(session):
    user_id, ws, _ = await _natures_scene(session)
    found = await detect_card_recurring(session, ws.id, reference_date=TODAY)
    for item in found.items:
        session.add(CardRecurringHidden(id=uuid.uuid4(), workspace_id=ws.id, key=item.key))
    await session.commit()

    nodes = await _by(session, ws, "nature")

    assert {"subscription", "habit"}.isdisjoint(nodes)
    assert nodes["recurring"].amount == Decimal("1044.90")


@pytest.mark.asyncio
async def test_a_period_older_than_the_detections_year_keeps_its_natures(session):
    _, ws, _ = await _natures_scene(session)

    report = await build_money_map(
        session, ws.id, START, END, reference_date=date(2028, 2, 1), group_by="nature"
    )

    assert {"subscription", "habit"} <= {n.key for n in report.nodes}
