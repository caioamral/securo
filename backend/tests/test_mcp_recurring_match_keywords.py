"""The words a bank writes on a bill's charge, set and read through the MCP.

A bill named after the bank ("ITAU UNIBANCO S.A.") is matched to its charge
by these words (ADR 0113 / `keyword_hit`), so the statement's
"Crédito Imobiliário" reaches the placeholder the bill generated.
"""
import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

import mcp_server.tools  # noqa: F401
from app.models.account import Account
from app.models.payee import Payee
from app.models.recurring_transaction import RecurringTransaction
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def account(session: AsyncSession, test_user, test_workspace) -> Account:
    acc = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Itaú", type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(acc)
    await session.commit()
    return acc


@pytest_asyncio.fixture
async def ext(test_user, test_workspace) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)


async def test_the_keywords_are_set_on_create_and_listed(session, ext, account):
    created = await REGISTRY["propose_create_recurring_transaction"].handler(
        session=session, ctx=ext, description="ITAU UNIBANCO S.A.", amount=4855.16,
        type="debit", frequency="monthly", day_of_month=22, account_id=str(account.id),
        start_date="2027-01-22", match_keywords=" Crédito Imobiliário ,  FINANC ", apply=True,
    )
    assert created["applied"] is True, created
    assert created["proposed"]["match_keywords"] == "Crédito Imobiliário, FINANC"

    listed = await REGISTRY["list_recurring_transactions"].handler(session=session, ctx=ext)
    row = next(r for r in listed["items"] if r["id"] == created["id"])
    assert row["match_keywords"] == "Crédito Imobiliário, FINANC"


async def test_the_keywords_are_changed_and_cleared_on_update(
    session, test_user, test_workspace, ext, account
):
    bill = RecurringTransaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        account_id=account.id, description="ITAU UNIBANCO S.A.", amount=Decimal("4855.16"),
        currency="BRL", type="debit", frequency="monthly", day_of_month=22,
        start_date=date(2027, 1, 22), next_occurrence=date(2027, 1, 22), is_active=True,
        auto_generate=True, amount_primary=Decimal("4855.16"), fx_rate_used=Decimal("1"),
    )
    session.add(bill)
    await session.commit()
    tool = REGISTRY["propose_update_recurring_transaction"].handler
    rid = str(bill.id)

    preview = await tool(session=session, ctx=ext, recurring_id=rid, match_keywords="Crédito Imobiliário")
    assert preview["changes"] == {"match_keywords": "Crédito Imobiliário"}
    assert "applied" not in preview

    done = await tool(session=session, ctx=ext, recurring_id=rid,
                      match_keywords="Crédito Imobiliário", apply=True)
    assert done["applied"] is True, done
    await session.refresh(bill)
    assert bill.match_keywords == "Crédito Imobiliário"

    same = await tool(session=session, ctx=ext, recurring_id=rid,
                      match_keywords="Crédito Imobiliário")
    assert same["error"] == "no changes provided"

    cleared = await tool(session=session, ctx=ext, recurring_id=rid, match_keywords="", apply=True)
    assert cleared["applied"] is True, cleared
    await session.refresh(bill)
    assert bill.match_keywords is None


async def test_the_expected_payee_is_set_listed_and_cleared(
    session, test_user, test_workspace, ext, account
):
    """The payee a bill's charges come from (ADR 0238)."""
    payee = Payee(user_id=test_user.id, workspace_id=test_workspace.id, name="Itaú Unibanco")
    session.add(payee)
    await session.commit()
    payee_id = str(payee.id)

    created = await REGISTRY["propose_create_recurring_transaction"].handler(
        session=session, ctx=ext, description="Financiamento", amount=4855.16,
        type="debit", frequency="monthly", day_of_month=22, account_id=str(account.id),
        start_date="2027-01-22", payee_id=payee_id, apply=True,
    )
    assert created["applied"] is True, created
    assert created["proposed"]["payee_name"] == "Itaú Unibanco"
    listed = await REGISTRY["list_recurring_transactions"].handler(session=session, ctx=ext)
    assert next(r for r in listed["items"] if r["id"] == created["id"])["payee_id"] == payee_id

    tool = REGISTRY["propose_update_recurring_transaction"].handler
    missing = await tool(session=session, ctx=ext, recurring_id=created["id"], payee_id=str(uuid.uuid4()))
    assert missing["error"] == "payee not found"
    cleared = await tool(session=session, ctx=ext, recurring_id=created["id"], payee_id="", apply=True)
    assert cleared["applied"] is True, cleared
    bill = await session.get(RecurringTransaction, uuid.UUID(created["id"]), populate_existing=True)
    assert bill is not None and bill.payee_id is None
