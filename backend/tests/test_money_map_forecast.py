"""The Money Map to the end of the month under way, and its way to the cash
plan (ADR 0228)."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.models.asset import Asset
from app.models.budget import Budget
from app.models.recurring_transaction import RecurringTransaction
from app.services.cash_plan_service import build_cash_plan
from app.services.money_map_forecast_service import _Filing, _Flags
from app.services.money_map_service import _Map, _Rules, build_money_map, node_transactions
from tests.test_card_recurring import _tx
from tests.test_cash_plan import _card_tx, _category, _workspace

ZERO = Decimal("0")
TODAY = date(2026, 11, 18)
START, END = date(2026, 11, 1), date(2026, 11, 30)
GROUPS = ("income", "expenses", "contributions", "withdrawals", "moved_in", "moved_out")


def _transfer(user_id, ws, name, *, saved=False, two_sided=False):
    category = _category(user_id, ws, name)
    category.treat_as_transfer = True
    category.counts_as_saved = saved
    category.separate_directions = two_sided
    return category


async def _scene(session):
    user_id, ws, checking, savings, card = await _workspace(session)
    cats = {
        "salary": _category(user_id, ws, "Salary"),
        "groceries": _category(user_id, ws, "Groceries"),
        "home": _category(user_id, ws, "Home"),
        "fun": _category(user_id, ws, "Fun"),
        "invested": _transfer(user_id, ws, "Invested", saved=True),
        "own": _transfer(user_id, ws, "Between my accounts"),
    }
    session.add_all(cats.values())
    await session.flush()

    def tx(name, amount, on, category=None, kind="debit", account=checking, **kw):
        make = _card_tx if account is card else _tx
        row = make(
            user_id, ws, account, name, amount, on, type=kind,
            category_id=cats[category].id if category else None, **kw,
        )
        session.add(row)
        return row

    def rule(name, amount, day, category=None, kind="debit", account=checking, **kw):
        session.add(RecurringTransaction(
            id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=account.id, description=name,
            amount=Decimal(amount), currency="BRL", type=kind, frequency="monthly", start_date=date(2026, 1, day),
            next_occurrence=date(2026, 11, day), category_id=cats[category].id if category else None, **kw,
        ))

    def budget(category, amount):
        session.add(Budget(
            id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, category_id=cats[category].id,
            amount=Decimal(amount), month=START, is_recurring=True,
        ))

    for month in (9, 10, 11):
        tx("ACME", "10000.00", date(2026, month, 5), "salary", "credit")
    return user_id, ws, checking, savings, card, cats, tx, rule, budget


async def _map(session, ws, **kw):
    """The map to the end of the month, after checking that everything on it
    closes: nodes, rows, the three views and the way to the cash plan."""
    report = await build_money_map(session, ws.id, START, END, reference_date=TODAY, forecast=True, **kw)
    ahead = report.forecast
    assert ahead is not None and report.end == END
    for group in GROUPS:
        nodes = [n for n in report.nodes if n.group == group]
        assert sum((n.amount for n in nodes), ZERO) == getattr(report, group), group
        assert sum((n.forecast for n in nodes), ZERO) == getattr(ahead, group), group
        for node in nodes:
            opened = await node_transactions(
                session, ws.id, START, END, group, node.key, reference_date=TODAY, forecast=True, **kw
            )
            assert opened.total == node.amount
            assert sum((r.amount for r in opened.forecast), ZERO) == node.forecast
            assert sum((t.amount for t in opened.transactions), ZERO) == node.amount - node.forecast
            assert len(opened.transactions) == node.count
            assert sum((c.forecast for c in node.categories), ZERO) in (ZERO, node.forecast)
    assert report.result == report.income - report.expenses
    so_far = await build_money_map(session, ws.id, START, END, reference_date=TODAY, **kw)
    assert ahead.result_today == so_far.result
    plan = await build_cash_plan(session, ws.id, months=2, reference_date=TODAY)
    assert ahead.cash_result == plan.months[0].result
    assert report.result + sum((line.amount for line in ahead.bridge), ZERO) == ahead.cash_result
    return report


def _nodes(report, group="expenses"):
    return {n.name or n.key: (n.amount, n.forecast) for n in report.nodes if n.group == group}


def _bridge(report):
    return {line.key: line.amount for line in report.forecast.bridge}


async def _rows(session, ws, group="expenses"):
    opened = await node_transactions(session, ws.id, START, END, group, reference_date=TODAY, forecast=True)
    return {(r.kind, r.name or r.category_name): (r.amount, r.date, r.on_card) for r in opened.forecast}


@pytest.mark.asyncio
async def test_what_the_accounts_still_expect_is_the_cash_plans(session):
    """A dated bill, what is left of a budget and the pace of the last months."""
    _, ws, _, _, _, _, tx, rule, budget = await _scene(session)
    rule("RENT", "2000.00", 25, "home")
    budget("groceries", "900.00")
    tx("MARKET", "300.00", date(2026, 11, 8), "groceries")
    for name, month, day in (("CINEMA", 9, 27), ("BOWLING", 10, 9), ("THEATRE", 11, 10)):
        tx(name, "90.00", date(2026, month, day), "fun")
    await session.commit()

    report = await _map(session, ws)
    plan = await build_cash_plan(session, ws.id, months=2, reference_date=TODAY)
    pace = plan.months[0].typical_spending

    assert pace > 0
    assert _nodes(report) == {
        "Home": (Decimal("2000.00"), Decimal("2000.00")),
        "Groceries": (Decimal("900.00"), Decimal("600.00")),
        "Fun": (Decimal("90.00") + pace, pace),
    }
    assert _bridge(report) == {}
    rows = await _rows(session, ws)
    assert rows[("dated", "RENT")] == (Decimal("2000.00"), date(2026, 11, 25), False)
    assert rows[("budget", "Groceries")] == (Decimal("600.00"), None, False)


@pytest.mark.asyncio
async def test_a_card_counts_its_purchases_and_the_plan_its_bill(session):
    _, ws, _, _, card, _, tx, _, _ = await _scene(session)
    # Bought before the 3rd, due on the 10th: paid already.
    tx("SHOES", "400.00", date(2026, 10, 20), "fun", account=card)
    tx("PAGAMENTO DE FATURA", "400.00", date(2026, 11, 10))
    tx("PAGAMENTO RECEBIDO", "400.00", date(2026, 11, 10), kind="credit", account=card)
    tx("SOFA 1/6", "150.00", date(2026, 10, 24), "home", account=card, installment_number=1, total_installments=6)
    for month in (7, 8, 9, 10):
        tx("NETFLIX.COM", "44.90", date(2026, month, 26), "fun", account=card)
    tx("DINNER", "80.00", date(2026, 11, 12), "fun", account=card)
    await session.commit()

    report = await _map(session, ws)
    rows = await _rows(session, ws)

    assert rows[("installment", "SOFA 2/6")] == (Decimal("150.00"), date(2026, 11, 24), True)
    assert rows[("subscription", "NETFLIX.COM")] == (Decimal("44.90"), date(2026, 11, 26), True)
    bridge = _bridge(report)
    assert bridge["card_purchases"] == report.expenses
    assert bridge["card_bills"] == Decimal("-400.00")
    assert set(bridge) == {"card_purchases", "card_bills"}


@pytest.mark.asyncio
async def test_a_budget_paid_on_the_card_is_expected_once(session):
    """Its installment still to come is inside the budget, never on top of it,
    and the category has no pace of its own."""
    _, ws, _, _, card, _, tx, _, budget = await _scene(session)
    budget("home", "1000.00")
    tx("SOFA 1/6", "150.00", date(2026, 10, 24), "home", account=card, installment_number=1, total_installments=6)
    for month, day in ((9, 20), (10, 12), (11, 10)):
        tx("PAINT", "200.00", date(2026, month, day), "home", account=card)
    await session.commit()

    report = await _map(session, ws)

    assert _nodes(report)["Home"] == (Decimal("1000.00"), Decimal("800.00"))
    assert {kind: amount for (kind, _), (amount, _, _) in (await _rows(session, ws)).items()} == {
        "installment": Decimal("150.00"), "budget": Decimal("650.00"),
    }
    # The plan waits for the whole budget in the accounts: said, not hidden.
    assert _bridge(report) == {"card_purchases": Decimal("350.00"), "budget_on_card": Decimal("-350.00")}


@pytest.mark.asyncio
async def test_the_budgets_card_part_goes_on_the_card(session):
    user_id, ws, _, _, card, cats, tx, _, _ = await _scene(session)
    session.add(Budget(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, category_id=cats["home"].id, amount=Decimal("1000.00"),
        card_amount=Decimal("600.00"), month=START, is_recurring=True,
    ))
    tx("PAINT", "200.00", date(2026, 11, 10), "home", account=card)
    await session.commit()

    report = await _map(session, ws)
    opened = await node_transactions(session, ws.id, START, END, "expenses", reference_date=TODAY, forecast=True)

    assert _nodes(report)["Home"] == (Decimal("1000.00"), Decimal("800.00"))
    assert {(r.kind, r.on_card, r.amount) for r in opened.forecast} == {
        ("budget", True, Decimal("400.00")), ("budget", False, Decimal("400.00")),
    }
    assert _bridge(report) == {"card_purchases": Decimal("600.00")}


@pytest.mark.asyncio
async def test_the_three_views_forecast_the_same_and_only_nature_parts_the_budget(session):
    _, ws, _, _, card, cats, tx, rule, budget = await _scene(session)
    cats["groceries"].spending_type = "essential_variable"
    rule("RENT", "2000.00", 25, "home")
    budget("groceries", "900.00")
    tx("MARKET", "300.00", date(2026, 11, 8), "groceries")
    tx("SOFA 1/6", "150.00", date(2026, 10, 24), "home", account=card, installment_number=1, total_installments=6)
    await session.commit()

    plain = await _map(session, ws)
    types = await _map(session, ws, group_by="spending_type")
    natures = await _map(session, ws, group_by="nature")

    for other in (types, natures):
        assert other.model_dump(exclude={"nodes"}) == plain.model_dump(exclude={"nodes"})
    assert _nodes(types)["essential_variable"] == (Decimal("900.00"), Decimal("600.00"))
    assert _nodes(natures) == {
        "recurring": (Decimal("2000.00"), Decimal("2000.00")),
        "budget": (Decimal("600.00"), Decimal("600.00")),
        "one_off": (Decimal("300.00"), ZERO),
        "installment": (Decimal("150.00"), Decimal("150.00")),
    }


@pytest.mark.asyncio
async def test_the_bridge_names_what_parts_the_two_results(session):
    user_id, ws, _, savings, _, _, tx, _, _ = await _scene(session)
    tx("BROKER", "3000.00", date(2026, 11, 9), "invested")
    tx("BROKER", "500.00", date(2026, 11, 11), "invested", "credit")
    tx("MY OTHER BANK", "700.00", date(2026, 11, 12), "own")
    # Paid now, for the month that comes: the plan has the money, the map has not earned it.
    tx("ACME ADVANCE", "1200.00", date(2026, 11, 16), "salary", "credit", reporting_date_override=date(2026, 12, 1))
    # Bought now, counted the month before.
    tx("LATE BILL", "60.00", date(2026, 11, 2), "home", reporting_date_override=date(2026, 10, 31))
    pair = uuid.uuid4()
    tx("TO SAVINGS", "250.00", date(2026, 11, 13), "own", transfer_pair_id=pair)
    tx("FROM CHECKING", "250.00", date(2026, 11, 13), "own", "credit", account=savings, transfer_pair_id=pair)
    await session.commit()

    report = await _map(session, ws)

    assert _bridge(report) == {
        "withdrawals": Decimal("500.00"),
        "contributions": Decimal("-3000.00"),
        "other_month": Decimal("1140.00"),
        "own_accounts": Decimal("-700.00"),
    }


@pytest.mark.asyncio
async def test_a_payment_into_an_asset_still_to_come_is_money_set_aside(session):
    user_id, ws, _, _, _, _, _, rule, _ = await _scene(session)
    asset = Asset(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Flat", type="real_estate", currency="BRL"
    )
    session.add(asset)
    await session.flush()
    rule("BUILDER", "1500.00", 24, "home", asset_id=asset.id)
    await session.commit()

    report = await _map(session, ws)

    assert _nodes(report, "contributions") == {"Home": (Decimal("1500.00"), Decimal("1500.00"))}
    assert _nodes(report) == {}
    assert _bridge(report) == {"contributions": Decimal("-1500.00")}


@pytest.mark.asyncio
async def test_a_row_moved_to_a_day_still_to_come_is_forecast(session):
    _, ws, _, _, _, _, tx, _, _ = await _scene(session)
    tx("GIFT", "75.00", date(2026, 11, 15), "fun", reporting_date_override=date(2026, 11, 28))
    await session.commit()

    await _map(session, ws)

    assert (await _rows(session, ws))[("booked", "GIFT")] == (Decimal("75.00"), date(2026, 11, 28), False)


@pytest.mark.asyncio
async def test_only_the_month_under_way_whole_and_with_every_account_is_forecast(session):
    _, ws, checking, _, _, _, _, rule, _ = await _scene(session)
    rule("RENT", "2000.00", 25, "home")
    await session.commit()

    async def ask(start, end, **kw):
        return await build_money_map(session, ws.id, start, end, reference_date=TODAY, forecast=True, **kw)

    for report in (
        await ask(date(2026, 10, 1), date(2026, 10, 31)),
        await ask(date(2026, 10, 1), END),
        await ask(START, date(2026, 12, 31)),
        await ask(START, END, account_ids=[checking.id]),
    ):
        assert report.forecast is None
        assert report.expenses == ZERO
        assert all(not n.forecast for n in report.nodes)
    assert (await ask(START, TODAY)).forecast is not None
    assert (await build_money_map(session, ws.id, START, END, reference_date=TODAY)).forecast is None


@pytest.mark.asyncio
async def test_on_the_last_day_nothing_is_left_to_come(session):
    _, ws, _, _, _, _, tx, rule, budget = await _scene(session)
    budget("groceries", "900.00")
    tx("MARKET", "300.00", date(2026, 11, 8), "groceries")
    await session.commit()

    report = await build_money_map(session, ws.id, START, END, reference_date=END, forecast=True)

    assert report.forecast is not None
    assert report.forecast.result_today - report.result == report.forecast.expenses
    assert report.result + sum((line.amount for line in report.forecast.bridge), ZERO) == report.forecast.cash_result


def test_what_is_to_come_from_an_asset_is_invested_or_withdrawn():
    """ADR 0233: the asset wins over a category of moves between own accounts."""
    own = uuid.uuid4()
    filing = _Filing(
        _Map([], [], [], _Rules(set(), set(), set(), {})),
        {own: _Flags(True, False, False, False, "Between my accounts")},
        date(2026, 12, 31),
    )
    assert filing.group(own, Decimal("10"), True) == "withdrawals"
    assert filing.group(own, Decimal("-10"), True) == "contributions"
    assert filing.group(own, Decimal("10"), False) is None
