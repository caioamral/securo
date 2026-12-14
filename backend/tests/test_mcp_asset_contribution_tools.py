"""MCP reads for assets bought in parts: contributions, commitments, loans (ADR 0090, 0091)."""
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from dateutil.relativedelta import relativedelta
from sqlalchemy.ext.asyncio import AsyncSession

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.models.account import Account
from app.models.asset import Asset
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.schemas.account import AccountCreate
from app.services import account_service, asset_contribution_service
from app.services.module_service import ModuleId
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from mcp_server.tool_modules import TOOL_MODULES

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def ctx(test_user, test_workspace) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4())


@pytest_asyncio.fixture
async def checking(session: AsyncSession, test_user, test_workspace) -> Account:
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Conta", type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(account)
    await session.commit()
    return account


@pytest_asyncio.fixture
async def consortium(session: AsyncSession, test_user, test_workspace) -> Asset:
    asset = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Consórcio", type="consortium", currency="BRL", valuation_method="contributions",
        purchase_price=Decimal("10000.00"), purchase_date=app_today() - timedelta(days=400),
        committed_amount=Decimal("60000.00"), position=0,
    )
    session.add(asset)
    await session.commit()
    return asset


async def test_tools_registered_and_gated_by_the_assets_module():
    spec = REGISTRY["get_asset_contributions"]
    assert not spec.is_proposal and "read" in spec.tags
    assert TOOL_MODULES["get_asset_contributions"] == ModuleId.ASSETS


async def test_contributions_unknown_asset(session, ctx):
    handler = REGISTRY["get_asset_contributions"].handler
    assert await handler(session=session, ctx=ctx, asset_id=str(uuid.uuid4())) == {"error": "asset not found"}


async def test_linked_payments_and_bills_show_up_in_the_tools(
    session, ctx, test_user, test_workspace, checking, consortium
):
    first = app_today().replace(day=10) - relativedelta(months=1)
    bill = RecurringTransaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=checking.id,
        description="PARCELA CONSORCIO", amount=Decimal("1500.00"), currency="BRL", type="debit",
        frequency="monthly", day_of_month=10, start_date=first,
        end_date=first + relativedelta(months=4), next_occurrence=first + relativedelta(months=1),
        is_active=True, auto_generate=True,
    )
    session.add(bill)
    tx = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=checking.id,
        description="PARCELA CONSORCIO", amount=Decimal("1500.00"), currency="BRL", date=first,
        type="debit", source="manual", recurring_transaction_id=bill.id,
    )
    session.add(tx)
    await session.commit()
    await asset_contribution_service.link_recurring(session, test_workspace.id, consortium, [bill.id])
    await session.commit()

    summary = await REGISTRY["get_asset_contributions"].handler(
        session=session, ctx=ctx, asset_id=str(consortium.id)
    )
    assert summary["paid_in"] == 1500.0
    assert summary["total"] == 11500.0
    assert summary["committed_amount"] == 60000.0
    assert summary["next_amount"] == 1500.0
    assert summary["remaining"] is not None
    assert [row["transaction_id"] for row in summary["items"]] == [str(tx.id)]

    assets = await REGISTRY["list_assets"].handler(session=session, ctx=ctx)
    item = next(i for i in assets["items"] if i["id"] == str(consortium.id))
    assert item["type"] == "consortium"
    assert item["valuation_method"] == "contributions"
    assert item["purchase_price"] == 10000.0
    assert item["committed_amount"] == 60000.0
    assert item["contributed_amount"] == 1500.0
    assert "loans" not in item

    recurring = await REGISTRY["list_recurring_transactions"].handler(session=session, ctx=ctx)
    assert recurring["items"][0]["asset_id"] == str(consortium.id)

    rows = await REGISTRY["list_transactions"].handler(session=session, ctx=ctx)
    assert next(r for r in rows["items"] if r["id"] == str(tx.id))["asset_id"] == str(consortium.id)


async def test_property_shows_the_loan_secured_on_it(
    session, ctx, test_user, test_workspace
):
    house = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Apartamento", type="pre_construction", currency="BRL", valuation_method="manual",
        position=0,
    )
    session.add(house)
    await session.commit()
    loan = await account_service.create_account(
        session, test_workspace.id, test_user.id,
        AccountCreate(
            name="Financiamento", type="loan", balance=Decimal("120000.00"), currency="BRL",
            secured_asset_id=house.id,
        ),
    )
    await session.commit()

    accounts = await REGISTRY["list_accounts"].handler(session=session, ctx=ctx)
    assert next(a for a in accounts["items"] if a["id"] == str(loan.id))["secured_asset_id"] == str(house.id)

    assets = await REGISTRY["list_assets"].handler(session=session, ctx=ctx)
    item = next(i for i in assets["items"] if i["id"] == str(house.id))
    assert item["outstanding_debt_primary"] == 120000.0
    assert [loan_row["account_id"] for loan_row in item["loans"]] == [str(loan.id)]


async def test_the_contributions_read_says_what_the_contract_still_owes(session, ctx, consortium):
    """`contract_owed` is the balance Debts lists, and `valued_by_payments` says
    the asset is worth only what was paid, so that balance is not in its value
    (ADR 0149)."""
    handler = REGISTRY["get_asset_contributions"].handler
    result = await handler(session=session, ctx=ctx, asset_id=str(consortium.id))
    # 60 000 contract, 10 000 paid, no bill: the contract says what is left.
    assert result["contract_owed"] == pytest.approx(50000)
    assert result["valued_by_payments"] is True
    assert "contract_owed" in REGISTRY["get_asset_contributions"].description
