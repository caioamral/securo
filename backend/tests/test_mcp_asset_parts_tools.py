"""MCP proposals for assets bought in parts, the links to their payments and loans.

ADR 0090 (contributions), ADR 0091 (commitments and recurring bills).
"""
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from dateutil.relativedelta import relativedelta
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.models.account import Account
from app.models.asset import Asset
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.services.module_service import ModuleId
from mcp_server.auth import CallContext
from mcp_server.protocol import tool_annotations
from mcp_server.registry import REGISTRY
from mcp_server.tool_modules import TOOL_MODULES

pytestmark = pytest.mark.asyncio

_LINK_TOOLS = (
    "propose_link_asset_transactions",
    "propose_unlink_asset_transactions",
    "propose_link_asset_recurring",
    "propose_unlink_asset_recurring",
)


def _h(name: str):
    return REGISTRY[name].handler


@pytest_asyncio.fixture
async def ctx(test_user, test_workspace) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id)


@pytest_asyncio.fixture
async def ext(test_user, test_workspace) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)


@pytest_asyncio.fixture
async def checking(session: AsyncSession, test_user, test_workspace) -> Account:
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Conta", type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(account)
    await session.commit()
    return account


async def _consortium(session, ext, **extra) -> Asset:
    result = await _h("propose_create_asset")(
        session=session, ctx=ext, name="Consórcio HS", type="consortium", currency="BRL",
        valuation_method="contributions", purchase_price=3075, committed_amount=200000,
        purchase_date=(app_today() - timedelta(days=100)).isoformat(), apply=True, **extra,
    )
    assert result.get("applied") is True, result
    return await session.get(Asset, uuid.UUID(result["id"]))


def _tx(test_user, test_workspace, account, amount, *, days_ago=10, **extra) -> Transaction:
    return Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        account_id=account.id, description=extra.pop("description", "PARCELA"),
        amount=Decimal(amount), currency="BRL", date=app_today() - timedelta(days=days_ago),
        type=extra.pop("type", "debit"), source="manual", **extra,
    )


async def test_new_tools_are_registered_proposals_gated_by_assets():
    for name in _LINK_TOOLS:
        assert REGISTRY[name].is_proposal
        assert TOOL_MODULES[name] == ModuleId.ASSETS
    for name in ("propose_create_loan_account", "propose_update_loan_account"):
        assert REGISTRY[name].is_proposal
    assert tool_annotations("propose_create_loan_account", is_proposal=True)["destructiveHint"] is False
    assert "destructiveHint" not in tool_annotations("propose_link_asset_transactions", is_proposal=True)
    types = REGISTRY["propose_create_asset"].parameters["properties"]["type"]["enum"]
    assert {"pre_construction", "consortium"} <= set(types)


async def test_create_contributions_asset_with_commitment(session, ctx, ext):
    preview = await _h("propose_create_asset")(
        session=session, ctx=ctx, name="White Tower", type="pre_construction", currency="BRL",
        valuation_method="contributions", purchase_price=40000, committed_amount=400000,
        maturity_date="2029-12-31",
    )
    assert "applied" not in preview
    assert preview["proposed"]["valuation_method"] == "contributions"
    assert preview["proposed"]["committed_amount"] == 400000.0
    assert preview["proposed"]["maturity_date"] == "2029-12-31"

    refused = await _h("propose_create_asset")(
        session=session, ctx=ext, name="X", type="consortium",
        valuation_method="contributions", current_value=10, apply=True,
    )
    assert "current_value" in refused["error"]
    refused = await _h("propose_create_asset")(
        session=session, ctx=ext, name="X", type="consortium",
        valuation_method="contributions", growth_type="percentage", apply=True,
    )
    assert "growth" in refused["error"]

    asset = await _consortium(session, ext)
    assert asset.type == "consortium"
    assert asset.valuation_method == "contributions"
    assert asset.committed_amount == Decimal("200000.00")

    listed = await _h("list_assets")(session=session, ctx=ctx)
    item = next(i for i in listed["items"] if i["id"] == str(asset.id))
    assert item["current_value"] == 3075.0
    assert item["committed_amount"] == 200000.0


async def test_update_sets_and_clears_the_commitment(session, ext):
    asset = await _consortium(session, ext)
    result = await _h("propose_update_asset")(
        session=session, ctx=ext, asset_id=str(asset.id), committed_amount=250000, apply=True,
    )
    assert result["applied"] is True
    assert result["target"]["committed_amount"] == 200000.0
    await session.refresh(asset)
    assert asset.committed_amount == Decimal("250000.00")

    result = await _h("propose_update_asset")(
        session=session, ctx=ext, asset_id=str(asset.id), committed_amount=0, apply=True,
    )
    assert result["changes"] == {"committed_amount": None}
    await session.refresh(asset)
    assert asset.committed_amount is None


async def test_link_and_unlink_transactions(session, ctx, ext, test_user, test_workspace, checking):
    asset = await _consortium(session, ext)
    other = await _consortium(session, ext, group_id=None)
    first = _tx(test_user, test_workspace, checking, "615.00")
    second = _tx(test_user, test_workspace, checking, "615.00", days_ago=40, asset_id=other.id)
    session.add_all([first, second])
    await session.commit()

    preview = await _h("propose_link_asset_transactions")(
        session=session, ctx=ctx, asset_id=str(asset.id),
        transaction_ids=[str(first.id), str(second.id), str(first.id)],
    )
    assert "applied" not in preview
    assert [t["id"] for t in preview["transactions"]] == [str(first.id), str(second.id)]
    assert preview["moves_from"] == [
        {"transaction_id": str(second.id), "asset_id": str(other.id), "asset_name": other.name}
    ]
    await session.refresh(first)
    assert first.asset_id is None  # a preview writes nothing

    applied = await _h("propose_link_asset_transactions")(
        session=session, ctx=ext, asset_id=str(asset.id),
        transaction_ids=[str(first.id), str(second.id)], apply=True,
    )
    assert applied["applied"] is True
    assert applied["contributions"]["paid_in"] == 1230.0
    assert applied["contributions"]["total"] == 3075.0 + 1230.0
    await session.refresh(asset)
    assert asset.contributed_amount == Decimal("1230.00")

    again = await _h("propose_link_asset_transactions")(
        session=session, ctx=ext, asset_id=str(asset.id), transaction_ids=[str(first.id)],
    )
    assert "nothing to change" in again["error"]

    unlinked = await _h("propose_unlink_asset_transactions")(
        session=session, ctx=ext, asset_id=str(asset.id), transaction_ids=[str(first.id)], apply=True,
    )
    assert unlinked["applied"] is True
    assert unlinked["contributions"]["paid_in"] == 615.0
    wrong = await _h("propose_unlink_asset_transactions")(
        session=session, ctx=ext, asset_id=str(asset.id), transaction_ids=[str(first.id)],
    )
    assert wrong["error"] == "transaction not linked to this asset"


async def test_link_refusals(session, ext, test_user, test_workspace, checking):
    asset = await _consortium(session, ext)
    transfer = _tx(test_user, test_workspace, checking, "100.00", transfer_pair_id=uuid.uuid4())
    session.add(transfer)
    await session.commit()
    result = await _h("propose_link_asset_transactions")(
        session=session, ctx=ext, asset_id=str(asset.id), transaction_ids=[str(transfer.id)], apply=True,
    )
    assert "transfer" in result["error"]

    missing = await _h("propose_link_asset_transactions")(
        session=session, ctx=ext, asset_id=str(asset.id), transaction_ids=[str(uuid.uuid4())],
    )
    assert missing["error"] == "transaction not found"
    assert (await _h("propose_link_asset_transactions")(
        session=session, ctx=ext, asset_id=str(uuid.uuid4()), transaction_ids=[str(transfer.id)],
    )) == {"error": "asset not found"}
    bad = await _h("propose_link_asset_transactions")(
        session=session, ctx=ext, asset_id=str(asset.id), transaction_ids=["nope"],
    )
    assert bad["error"] == "invalid transaction_ids"

    market = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="PETR4",
        type="stock", currency="BRL", valuation_method="market_price", ticker="PETR4", position=0,
    )
    plain = _tx(test_user, test_workspace, checking, "50.00")
    session.add_all([market, plain])
    await session.commit()
    result = await _h("propose_link_asset_transactions")(
        session=session, ctx=ext, asset_id=str(market.id), transaction_ids=[str(plain.id)],
    )
    assert "market-priced" in result["error"]


async def test_link_and_unlink_recurring(session, ctx, ext, test_user, test_workspace, checking):
    asset = await _consortium(session, ext)
    start = app_today().replace(day=10) - relativedelta(months=2)
    bill = RecurringTransaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=checking.id,
        description="PARCELA HS", amount=Decimal("615.00"), currency="BRL", type="debit",
        frequency="monthly", day_of_month=10, start_date=start,
        end_date=start + relativedelta(months=199), next_occurrence=start + relativedelta(months=2),
        is_active=True, auto_generate=True,
    )
    session.add(bill)
    paid = [
        _tx(test_user, test_workspace, checking, "615.00", recurring_transaction_id=bill.id,
            days_ago=0)
        for _ in range(2)
    ]
    for i, tx in enumerate(paid):
        tx.date = start + relativedelta(months=i)
    session.add_all(paid)
    await session.commit()

    preview = await _h("propose_link_asset_recurring")(
        session=session, ctx=ctx, asset_id=str(asset.id), recurring_ids=[str(bill.id)],
    )
    assert preview["payments_to_link_count"] == 2
    assert preview["recurring"][0]["description"] == "PARCELA HS"
    await session.refresh(bill)
    assert bill.asset_id is None

    applied = await _h("propose_link_asset_recurring")(
        session=session, ctx=ext, asset_id=str(asset.id), recurring_ids=[str(bill.id)], apply=True,
    )
    assert applied["applied"] is True
    assert applied["contributions"]["paid_in"] == 1230.0
    assert applied["contributions"]["next_amount"] == 615.0
    assert applied["contributions"]["remaining"] is not None

    summary = await _h("get_asset_contributions")(session=session, ctx=ctx, asset_id=str(asset.id))
    assert [r["recurring_id"] for r in summary["recurring"]] == [str(bill.id)]

    unlinked = await _h("propose_unlink_asset_recurring")(
        session=session, ctx=ext, asset_id=str(asset.id), recurring_id=str(bill.id), apply=True,
    )
    assert unlinked["payments_to_unlink_count"] == 2
    assert unlinked["contributions"]["paid_in"] == 0.0
    await session.refresh(bill)
    assert bill.asset_id is None
    gone = await _h("propose_unlink_asset_recurring")(
        session=session, ctx=ext, asset_id=str(asset.id), recurring_id=str(bill.id),
    )
    assert gone["error"] == "recurring transaction not linked to this asset"


async def test_rule_links_new_rows_to_the_asset(session, ext, test_user, test_workspace, checking):
    asset = await _consortium(session, ext)
    tx = _tx(test_user, test_workspace, checking, "750.00", description="ISOALAVANCA PARCELA")
    session.add(tx)
    await session.commit()
    assert "link_asset" in REGISTRY["propose_create_rule"].description

    result = await _h("propose_create_rule")(
        session=session, ctx=ext, name="Isoalavanca",
        conditions=[{"field": "description", "op": "contains", "value": "ISOALAVANCA"}],
        actions=[{"op": "link_asset", "value": str(asset.id)}], apply=True,
    )
    assert result["applied"] is True
    await session.refresh(tx)
    assert tx.asset_id == asset.id


async def test_create_loan_secured_on_a_property(session, ctx, ext, test_user, test_workspace):
    house = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Geminado Alagoas", type="real_estate", currency="BRL", valuation_method="manual",
        position=0,
    )
    session.add(house)
    await session.commit()
    preview = await _h("propose_create_loan_account")(
        session=session, ctx=ctx, name="Financiamento Geminado", currency="brl",
        outstanding_balance=330000, secured_asset_id=str(house.id), loan_kind="mortgage",
        loan_original_amount=396000, loan_interest_rate=10.5, loan_rate_period="yearly_effective",
        loan_term_months=360, loan_first_payment_date="2024-02-10", loan_amortization="sac",
    )
    assert "applied" not in preview
    assert preview["proposed"]["type"] == "loan"
    assert preview["proposed"]["secured_asset_name"] == "Geminado Alagoas"
    assert preview["proposed"]["loan_first_payment_date"] == "2024-02-10"

    applied = await _h("propose_create_loan_account")(
        session=session, ctx=ext, name="Financiamento Geminado", currency="BRL",
        outstanding_balance=330000, secured_asset_id=str(house.id), loan_kind="mortgage",
        loan_original_amount=396000, loan_interest_rate=10.5, loan_rate_period="yearly_effective",
        loan_term_months=360, loan_first_payment_date="2024-02-10", loan_amortization="sac",
        apply=True,
    )
    assert applied["applied"] is True
    loan = await session.get(Account, uuid.UUID(applied["id"]))
    assert loan.type == "loan" and loan.secured_asset_id == house.id
    assert loan.loan_amortization == "sac" and loan.loan_term_months == 360

    assets = await _h("list_assets")(session=session, ctx=ctx)
    item = next(i for i in assets["items"] if i["id"] == str(house.id))
    assert item["outstanding_debt_primary"] == 330000.0

    schedule = await _h("get_loan_schedule")(session=session, ctx=ctx, account_id=str(loan.id))
    assert schedule["configured"] is True


async def test_loan_refusals_and_update(session, ext, test_user, test_workspace):
    consortium = await _consortium(session, ext)
    refused = await _h("propose_create_loan_account")(
        session=session, ctx=ext, name="F", currency="BRL", outstanding_balance=10,
        secured_asset_id=str(consortium.id),
    )
    assert "property or vehicle" in refused["error"]
    refused = await _h("propose_create_loan_account")(
        session=session, ctx=ext, name="F", currency="BRL", outstanding_balance=-10,
    )
    assert "negative" in refused["error"]
    refused = await _h("propose_create_loan_account")(
        session=session, ctx=ext, name="F", currency="BRL", outstanding_balance=10,
        loan_amortization="german",
    )
    assert "loan_amortization" in refused["error"]

    car = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Ecosport",
        type="vehicle", currency="BRL", valuation_method="manual", position=0,
    )
    session.add(car)
    await session.commit()
    created = await _h("propose_create_loan_account")(
        session=session, ctx=ext, name="CDC", currency="BRL", outstanding_balance=20000, apply=True,
    )
    loan_id = created["id"]

    updated = await _h("propose_update_loan_account")(
        session=session, ctx=ext, account_id=loan_id, secured_asset_id=str(car.id),
        loan_kind="auto", loan_term_months=48, outstanding_balance=18000, apply=True,
    )
    assert updated["applied"] is True
    assert updated["change_labels"] == {"secured_asset": "Ecosport"}
    loan = await session.get(Account, uuid.UUID(loan_id))
    await session.refresh(loan)
    assert loan.secured_asset_id == car.id and loan.loan_kind == "auto"
    assert loan.balance == Decimal("18000.00")

    cleared = await _h("propose_update_loan_account")(
        session=session, ctx=ext, account_id=loan_id, secured_asset_id="", apply=True,
    )
    assert cleared["changes"] == {"secured_asset_id": None}
    await session.refresh(loan)
    assert loan.secured_asset_id is None

    assert (await _h("propose_update_loan_account")(
        session=session, ctx=ext, account_id=loan_id,
    )) == {"error": "no changes provided"}

    checking = (await session.execute(select(Account).where(Account.type == "checking"))).scalars().first()
    if checking is not None:
        result = await _h("propose_update_loan_account")(
            session=session, ctx=ext, account_id=str(checking.id), name="X",
        )
        assert "only edits loan accounts" in result["error"]


async def test_renaming_a_synced_holding_keeps_the_providers_name(session, test_user, test_workspace, ext):
    """The provider's name comes back on every sync, so the person's is kept apart (ADR 0237)."""
    synced = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="CDB PRE DU",
        type="investment", currency="BRL", valuation_method="manual", source="pluggy", position=0,
    )
    session.add(synced)
    await session.commit()

    done = await _h("propose_update_asset")(
        session=session, ctx=ext, asset_id=str(synced.id), name="Reserva da casa", apply=True,
    )

    assert done.get("applied") is True, done
    await session.refresh(synced)
    assert (synced.name, synced.display_name) == ("CDB PRE DU", "Reserva da casa")
