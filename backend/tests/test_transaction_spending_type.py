"""A transaction's own spending type over its category's (ADR 0124).

Income × Consumption reads it; the budget report keeps the category's and
counts the month's spending that differs; the API and the series edit carry
it; the MCP proposes it."""
import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select

import mcp_server.tools  # noqa: F401
from app.models.transaction import Transaction
from app.models.transaction_category_line import TransactionCategoryLine
from app.services.budget_report_service import build_budget_report
from app.services.income_consumption_service import build_income_consumption
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.test_cash_plan import MONTH, TODAY as PLAN_TODAY, _budget, _category, _workspace
from tests.test_card_recurring import _tx
from tests.test_income_consumption_spending_types import NOV, TODAY, _month, _world

pytestmark = pytest.mark.asyncio


def _sum(b) -> Decimal:
    return b.fixed + b.essential_variable + b.reducible + b.cuttable + b.untyped


# Income × Consumption --------------------------------------------------------


async def test_an_own_type_moves_the_amount_and_the_parts_still_add_up(session):
    user_id, ws, checking, savings, card, cats = await _world(session)
    # A repair filed under the fixed Rent category, marked reducible.
    session.add(
        _tx(user_id, ws, checking, "CONSERTO", "400.00", date(2026, 11, 21),
            category_id=cats["rent"].id, spending_type_override="reducible")
    )
    await session.commit()

    nov = _month(await build_income_consumption(session, ws.id, reference_date=TODAY), NOV)
    b = nov.by_spending_type
    assert b.fixed == Decimal("3000.00")
    assert b.reducible == Decimal("1000.00")  # 600 delivery + 400 repair
    assert _sum(b) == nov.consumption


async def test_a_split_row_with_an_own_type_counts_every_part_in_it(session):
    user_id, ws, checking, savings, card, cats = await _world(session)
    split = _tx(user_id, ws, checking, "ATACADAO", "400.00", date(2026, 11, 20),
                spending_type_override="cuttable")
    session.add(split)
    await session.flush()
    session.add_all([
        TransactionCategoryLine(workspace_id=ws.id, transaction_id=split.id, category_id=cats["groceries"].id,
                                amount=Decimal("300.00"), position=0),
        TransactionCategoryLine(workspace_id=ws.id, transaction_id=split.id, category_id=cats["delivery"].id,
                                amount=Decimal("100.00"), position=1),
    ])
    await session.commit()

    b = _month(await build_income_consumption(session, ws.id, reference_date=TODAY), NOV).by_spending_type
    assert b.essential_variable == Decimal("1500.00")
    assert b.reducible == Decimal("600.00")
    assert b.cuttable == Decimal("450.00")  # 50 streaming + 400 split


async def test_each_installment_counts_in_its_own_type(session):
    user_id, ws, checking, savings, card, cats = await _world(session)
    for n, day in ((1, date(2026, 11, 3)), (2, date(2026, 12, 3))):
        session.add(
            _tx(user_id, ws, card, "TV LOJA", "500.00", day, category_id=cats["delivery"].id,
                installment_number=n, total_installments=2, installment_purchase_date=date(2026, 11, 3),
                spending_type_override="cuttable" if n == 1 else None)
        )
    await session.commit()

    report = await build_income_consumption(session, ws.id, reference_date=TODAY)
    # Each installment in its own month (ADR 0125), in its own type: November's
    # is cuttable; December's counts in December.
    nov = _month(report, NOV)
    assert nov.by_spending_type.cuttable == Decimal("550.00")
    assert nov.by_spending_type.reducible == Decimal("600.00")
    assert _sum(nov.by_spending_type) == nov.consumption
    # December's installment, in the month under way, does not move November.
    assert nov.consumption == Decimal("6000.00")  # 5500 + one installment


async def test_an_own_type_is_not_read_on_income(session):
    user_id, ws, checking, savings, card, cats = await _world(session)
    session.add(
        _tx(user_id, ws, checking, "BONUS", "800.00", date(2026, 11, 22), type="credit",
            category_id=cats["salary"].id, spending_type_override="fixed")
    )
    await session.commit()
    nov = _month(await build_income_consumption(session, ws.id, reference_date=TODAY), NOV)
    assert nov.by_spending_type.fixed == Decimal("3000.00")
    assert nov.income == Decimal("10800.00")


async def test_changing_the_category_type_keeps_the_own_type(session):
    user_id, ws, checking, savings, card, cats = await _world(session)
    session.add(
        _tx(user_id, ws, checking, "CONSERTO", "400.00", date(2026, 11, 21),
            category_id=cats["rent"].id, spending_type_override="reducible")
    )
    cats["rent"].spending_type = "essential_variable"
    await session.commit()
    b = _month(await build_income_consumption(session, ws.id, reference_date=TODAY), NOV).by_spending_type
    assert b.fixed == Decimal("0.00")
    assert b.essential_variable == Decimal("4500.00")  # 3000 rent + 1500 groceries
    assert b.reducible == Decimal("1000.00")


# Budget vs. actual ------------------------------------------------------------


async def test_the_budget_report_keeps_the_category_type_and_counts_the_own_ones(session):
    user_id, ws, checking, _, card = await _workspace(session)
    rent = _category(user_id, ws, "Rent")
    rent.spending_type = "fixed"
    session.add(rent)
    session.add(_budget(user_id, ws, rent, "2500.00"))
    session.add_all([
        _tx(user_id, ws, checking, "RENT", "2000.00", MONTH, category_id=rent.id),
        _tx(user_id, ws, checking, "REPAIR", "300.00", MONTH, category_id=rent.id,
            spending_type_override="reducible"),
        # The same type as the category's is no exception.
        _tx(user_id, ws, checking, "FEE", "50.00", MONTH, category_id=rent.id, spending_type_override="fixed"),
    ])
    await session.commit()

    [month] = (await build_budget_report(session, ws.id, reference_date=PLAN_TODAY)).months
    subtotals = {s.spending_type: s.actual for s in month.by_spending_type}
    assert subtotals == {"fixed": Decimal("2350.00")}
    assert month.own_spending_types == 1


# API ---------------------------------------------------------------------------


def _body(account_id, **extra):
    return {
        "account_id": str(account_id), "description": "Conserto", "amount": "120.00",
        "date": "2026-11-10", "type": "debit", **extra,
    }


async def test_set_clear_and_refuse_through_the_api(client: AsyncClient, auth_headers, test_account):
    created = await client.post(
        "/api/transactions", headers=auth_headers, json=_body(test_account.id, spending_type_override="reducible")
    )
    assert created.status_code == 201, created.text
    tx_id = created.json()["id"]
    assert created.json()["spending_type_override"] == "reducible"

    # An edit that leaves it out keeps it.
    kept = await client.patch(f"/api/transactions/{tx_id}", headers=auth_headers, json={"notes": "x"})
    assert kept.json()["spending_type_override"] == "reducible"

    changed = await client.patch(
        f"/api/transactions/{tx_id}", headers=auth_headers, json={"spending_type_override": "cuttable"}
    )
    assert changed.json()["spending_type_override"] == "cuttable"

    cleared = await client.patch(
        f"/api/transactions/{tx_id}", headers=auth_headers, json={"spending_type_override": None}
    )
    assert cleared.json()["spending_type_override"] is None

    bad = await client.patch(
        f"/api/transactions/{tx_id}", headers=auth_headers, json={"spending_type_override": "luxury"}
    )
    assert bad.status_code == 422


async def test_a_viewer_cannot_set_it(client: AsyncClient, auth_headers, viewer_auth_headers, test_account):
    created = await client.post("/api/transactions", headers=auth_headers, json=_body(test_account.id))
    resp = await client.patch(
        f"/api/transactions/{created.json()['id']}", headers=viewer_auth_headers,
        json={"spending_type_override": "cuttable"},
    )
    assert resp.status_code == 403


async def test_a_series_edit_for_all_installments_carries_it(
    client: AsyncClient, auth_headers, session, test_account
):
    created = await client.post(
        "/api/transactions/installments", headers=auth_headers,
        json={"installments": 3, "base": _body(test_account.id)},
    )
    assert created.status_code == 201, created.text
    first = created.json()[0]["id"]
    resp = await client.patch(
        f"/api/transactions/{first}", headers=auth_headers,
        json={"spending_type_override": "cuttable", "apply_to": "all"},
    )
    assert resp.status_code == 200, resp.text
    session.expire_all()
    ids = [uuid.UUID(row["id"]) for row in created.json()]
    types = (
        await session.execute(select(Transaction.spending_type_override).where(Transaction.id.in_(ids)))
    ).scalars().all()
    assert types == ["cuttable"] * 3


# MCP ---------------------------------------------------------------------------


async def _own_type(session, pk):
    session.expire_all()
    return (
        await session.execute(select(Transaction.spending_type_override).where(Transaction.id == pk))
    ).scalar_one()


@pytest_asyncio.fixture
async def ext_ctx(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


async def test_mcp_proposes_applies_and_clears_it(session, ext_ctx, test_user, test_workspace, test_account):
    tx = _tx(test_user.id, test_workspace, test_account, "CONSERTO", "120.00", date(2026, 11, 10))
    session.add(tx)
    await session.commit()
    propose = REGISTRY["propose_update_transaction"].handler
    tx_id = str(tx.id)

    preview = await propose(session=session, ctx=ext_ctx, transaction_id=tx_id, spending_type="reducible")
    assert preview["changes"] == {"spending_type_override": "reducible"}
    assert preview["target"]["spending_type"] is None

    applied = await propose(
        session=session, ctx=ext_ctx, transaction_id=tx_id, spending_type="reducible", apply=True
    )
    assert applied["applied"] is True
    assert await _own_type(session, uuid.UUID(tx_id)) == "reducible"

    listed = await REGISTRY["list_transactions"].handler(session=session, ctx=ext_ctx)
    row = next(t for t in listed["items"] if t["id"] == tx_id)
    assert row["spending_type_override"] == "reducible"

    cleared = await propose(session=session, ctx=ext_ctx, transaction_id=tx_id, spending_type="", apply=True)
    assert cleared["applied"] is True
    assert await _own_type(session, uuid.UUID(tx_id)) is None

    nothing = await propose(session=session, ctx=ext_ctx, transaction_id=tx_id, spending_type="")
    assert "error" in nothing
    bad = await propose(session=session, ctx=ext_ctx, transaction_id=tx_id, spending_type="luxury")
    assert "error" in bad
