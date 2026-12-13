"""Income × Consumption by spending type, and what was set aside (ADR 0119)."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.models.asset import Asset
from app.models.category import Category
from app.models.transaction_category_line import TransactionCategoryLine
from app.services.income_consumption_service import build_income_consumption
from app.services.loan_schedule import add_months
from tests.test_cash_plan import _card_tx, _workspace
from tests.test_card_recurring import _tx

pytestmark = pytest.mark.asyncio

TODAY = date(2026, 12, 9)
NOV = date(2026, 11, 1)
ZERO = Decimal("0")


def _cat(user_id, ws, name, **kw) -> Category:
    return Category(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name=name, **kw)


async def _world(session):
    """Six months of salary, rent (fixed), groceries (essential variable),
    delivery (reducible), streaming (cuttable) and gifts (no type)."""
    user_id, ws, checking, savings, card = await _workspace(session)
    cats = {
        "salary": _cat(user_id, ws, "Salary"),
        "rent": _cat(user_id, ws, "Rent", spending_type="fixed"),
        "groceries": _cat(user_id, ws, "Groceries", spending_type="essential_variable"),
        "delivery": _cat(user_id, ws, "Delivery", spending_type="reducible"),
        "streaming": _cat(user_id, ws, "Streaming", spending_type="cuttable"),
        "gifts": _cat(user_id, ws, "Gifts"),
    }
    session.add_all(cats.values())
    for n in range(0, 6):
        m = add_months(NOV, -n)
        session.add_all([
            _tx(user_id, ws, checking, "ACME", "10000.00", m.replace(day=5), type="credit", category_id=cats["salary"].id),
            _tx(user_id, ws, checking, "ALUGUEL", "3000.00", m.replace(day=6), category_id=cats["rent"].id),
            _tx(user_id, ws, checking, "MERCADO", "1500.00", m.replace(day=7), category_id=cats["groceries"].id),
            _card_tx(user_id, ws, card, "IFOOD", "600.00", m.replace(day=8), category_id=cats["delivery"].id),
            _card_tx(user_id, ws, card, "NETFLIX", "50.00", m.replace(day=9), category_id=cats["streaming"].id),
            _tx(user_id, ws, checking, "PRESENTE", "350.00", m.replace(day=10), category_id=cats["gifts"].id),
        ])
    return user_id, ws, checking, savings, card, cats


def _month(report, m):
    return next(x for x in report.months if x.month == m)


async def test_consumption_by_type_adds_up_to_the_consumption(session):
    user_id, ws, checking, savings, card, cats = await _world(session)
    # A split row: half groceries (essential variable), half delivery (reducible).
    split = _tx(user_id, ws, checking, "ATACADAO", "400.00", date(2026, 11, 20))
    session.add(split)
    await session.flush()
    session.add_all([
        TransactionCategoryLine(workspace_id=ws.id, transaction_id=split.id, category_id=cats["groceries"].id,
                                amount=Decimal("300.00"), position=0),
        TransactionCategoryLine(workspace_id=ws.id, transaction_id=split.id, category_id=cats["delivery"].id,
                                amount=Decimal("100.00"), position=1),
    ])
    await session.commit()

    report = await build_income_consumption(session, ws.id, reference_date=TODAY)
    nov = _month(report, NOV)
    parts = nov.by_spending_type
    assert (parts.fixed, parts.essential_variable, parts.reducible, parts.cuttable, parts.untyped) == (
        Decimal("3000.00"), Decimal("1800.00"), Decimal("700.00"), Decimal("50.00"), Decimal("350.00"),
    )
    for month in report.months:
        b = month.by_spending_type
        assert b.fixed + b.essential_variable + b.reducible + b.cuttable + b.untyped == month.consumption

    types = report.spending_types
    assert types is not None
    assert types.essential == Decimal("4800.00")
    assert types.cut_potential == Decimal("750.00")
    assert types.untyped == Decimal("350.00")
    # The five closed months before November: 3000 + 1500 a month.
    assert types.months == 5
    assert types.essential_average == Decimal("4500.00")
    assert types.cut_potential_average == Decimal("650.00")
    # Shares over those months: 4500 / 5500, 650 / 5500, 350 / 5500.
    assert types.essential_share == Decimal("0.8182")
    assert types.cut_potential_share == Decimal("0.1182")
    assert types.untyped_share == Decimal("0.0636")


async def test_emergency_months_read_the_liquid_balance(session):
    user_id, ws, checking, savings, card, cats = await _world(session)
    # Money already in savings, with no category: neither income nor consumption.
    session.add(_tx(user_id, ws, savings, "SALDO", "18000.00", date(2026, 5, 2), type="credit"))
    await session.commit()

    report = await build_income_consumption(session, ws.id, reference_date=TODAY)
    types = report.spending_types
    assert types is not None and types.liquid_balance is not None
    # Checking: 6 × (10000 − 3000 − 1500 − 350) = 30900; savings 18000.
    assert types.liquid_balance == Decimal("48900.00")
    assert types.emergency_months == (Decimal("48900.00") / Decimal("4500.00")).quantize(Decimal("0.1"))


async def test_a_type_on_an_income_category_is_not_read(session):
    user_id, ws, checking, savings, card, cats = await _world(session)
    cats["salary"].spending_type = "fixed"
    await session.commit()
    report = await build_income_consumption(session, ws.id, reference_date=TODAY)
    assert _month(report, NOV).by_spending_type.fixed == Decimal("3000.00")


async def test_saved_counts_savings_marked_categories_and_assets_once(session):
    user_id, ws, checking, savings, card, cats = await _world(session)
    invest = _cat(user_id, ws, "Investments", treat_as_transfer=True, counts_as_saved=True)
    moves = _cat(user_id, ws, "Transfers", treat_as_transfer=True)
    session.add_all([invest, moves])
    asset = Asset(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Apartamento na planta",
        type="pre_construction", currency="BRL", valuation_method="contributions",
    )
    session.add(asset)
    await session.flush()

    pair = uuid.uuid4()
    back = uuid.uuid4()
    session.add_all([
        # 1000 to savings; its two legs, the one on savings is not read.
        _tx(user_id, ws, checking, "PARA POUPANCA", "1000.00", date(2026, 11, 12), transfer_pair_id=pair,
            category_id=moves.id),
        _tx(user_id, ws, savings, "DE CORRENTE", "1000.00", date(2026, 11, 12), type="credit",
            transfer_pair_id=pair, category_id=moves.id),
        # 200 back from savings.
        _tx(user_id, ws, savings, "PARA CORRENTE", "200.00", date(2026, 11, 20), transfer_pair_id=back),
        _tx(user_id, ws, checking, "DA POUPANCA", "200.00", date(2026, 11, 20), type="credit", transfer_pair_id=back),
        # 500 into a broker under a category that counts as saved.
        _tx(user_id, ws, checking, "CORRETORA", "500.00", date(2026, 11, 14), category_id=invest.id),
        # 2000 paid into the off-plan apartment, also filed under Investments: counted once.
        _tx(user_id, ws, checking, "CONSTRUTORA", "2000.00", date(2026, 11, 15), asset_id=asset.id,
            category_id=invest.id),
        # Paying the card and a plain move are not set aside.
        _tx(user_id, ws, checking, "PAGAMENTO FATURA", "650.00", date(2026, 11, 16), category_id=moves.id),
        _tx(user_id, ws, checking, "SAQUE", "300.00", date(2026, 11, 17), category_id=moves.id),
    ])
    await session.commit()

    report = await build_income_consumption(session, ws.id, reference_date=TODAY)
    nov = _month(report, NOV)
    assert nov.saved == Decimal("3300.00")  # 1000 − 200 + 500 + 2000
    saved = report.saved
    assert saved is not None
    assert saved.amount == Decimal("3300.00")
    assert saved.into_assets == Decimal("2000.00")
    assert saved.average == ZERO
    # Consumption is untouched: setting money aside is not spending.
    assert nov.consumption == Decimal("5500.00")
    # Net 10000 − 5500 = 4500; 3300 of it was set aside.
    assert saved.share_of_net == Decimal("0.7333")


async def test_a_category_that_counts_as_saved_needs_to_be_transfer_like(session):
    user_id, ws, checking, savings, card, cats = await _world(session)
    # The switch on a spending category is not read: it is consumption.
    cats["streaming"].counts_as_saved = True
    await session.commit()
    report = await build_income_consumption(session, ws.id, reference_date=TODAY)
    assert _month(report, NOV).saved == ZERO
    assert _month(report, NOV).by_spending_type.cuttable == Decimal("50.00")
