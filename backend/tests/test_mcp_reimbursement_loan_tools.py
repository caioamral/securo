"""MCP reads for reimbursements, reserved balances and loan schedules."""
import uuid
from datetime import date
from decimal import Decimal

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

import mcp_server.tools  # noqa: F401
from app.models.account import Account
from app.models.account_reserved_balance import AccountReservedBalance
from app.models.mortgage_payment_allocation import MortgagePaymentAllocation
from app.models.transaction import Transaction
from app.schemas.account import AccountCreate
from app.schemas.reimbursement import ReimbursementAllocationInput
from app.services import account_service, reimbursement_service
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY


TOOLS = [
    "get_transaction_reimbursements",
    "find_reimbursement_candidates",
    "get_loan_schedule",
    "get_mortgage_payment_breakdown",
]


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


def _tx(user, workspace, account, amount, type_, description, day):
    return Transaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=account.id,
        description=description, amount=Decimal(amount), currency="BRL", date=date(2026, 11, day),
        type=type_, source="manual",
    )


def test_tools_are_read_only():
    for name in TOOLS:
        assert name in REGISTRY, name
        assert not REGISTRY[name].is_proposal
        assert "read" in REGISTRY[name].tags


async def test_unknown_ids_answer_with_an_error(session, ctx):
    missing = str(uuid.uuid4())
    for name, key in (
        ("get_transaction_reimbursements", "transaction_id"),
        ("find_reimbursement_candidates", "transaction_id"),
        ("get_loan_schedule", "account_id"),
        ("get_mortgage_payment_breakdown", "payment_transaction_id"),
    ):
        result = await REGISTRY[name].handler(session=session, ctx=ctx, **{key: missing})
        assert "error" in result, name


async def test_reimbursement_links_and_candidates(session, ctx, test_user, test_workspace, checking):
    dinner = _tx(test_user, test_workspace, checking, "400.00", "debit", "Jantar", 3)
    alice = _tx(test_user, test_workspace, checking, "100.00", "credit", "Pix Alice", 4)
    bob = _tx(test_user, test_workspace, checking, "100.00", "credit", "Pix Bob", 6)
    session.add_all([dinner, alice, bob])
    await session.commit()

    before = await REGISTRY["find_reimbursement_candidates"].handler(
        session=session, ctx=ctx, transaction_id=str(dinner.id)
    )
    assert {row["description"] for row in before["items"]} == {"Pix Alice", "Pix Bob"}

    await reimbursement_service.replace_allocations(
        session, dinner, [ReimbursementAllocationInput(counterpart_id=alice.id, amount=Decimal("100.00"))]
    )
    await session.commit()

    links = await REGISTRY["get_transaction_reimbursements"].handler(
        session=session, ctx=ctx, transaction_id=str(dinner.id)
    )
    assert [c["counterpart_id"] for c in links["counterparts"]] == [str(alice.id)]
    assert float(links["net_amount"]) == 300.0

    back = await REGISTRY["get_transaction_reimbursements"].handler(
        session=session, ctx=ctx, transaction_id=str(alice.id)
    )
    assert [a["anchor_id"] for a in back["anchors"]] == [str(dinner.id)]

    bad = await REGISTRY["find_reimbursement_candidates"].handler(
        session=session, ctx=ctx, transaction_id=str(dinner.id), looking_for="x"
    )
    assert "error" in bad


async def test_list_accounts_shows_reserved_balances(session, ctx, test_workspace, checking):
    session.add(AccountReservedBalance(
        id=uuid.uuid4(), workspace_id=test_workspace.id, account_id=checking.id,
        external_id="cofrinho", name="Cofrinho", currency="BRL", amount=Decimal("2000"),
    ))
    await session.commit()
    result = await REGISTRY["list_accounts"].handler(session=session, ctx=ctx)
    item = next(a for a in result["items"] if a["id"] == str(checking.id))
    assert item["reserved_total"] == 2000.0
    (reserve,) = item["reserved_balances"]
    assert reserve.pop("id")
    assert reserve == {
        "name": "Cofrinho", "currency": "BRL", "amount": 2000.0, "counts_in_net_worth": False,
    }


async def _loan(session, user, workspace, **extra) -> Account:
    loan = await account_service.create_account(
        session, workspace.id, user.id,
        AccountCreate(name="Financiamento", type="loan", balance=Decimal("90000.00"), currency="BRL", **extra),
    )
    await session.commit()
    return loan


async def test_loan_schedule_summary_and_installment_pages(session, ctx, test_user, test_workspace):
    loan = await _loan(session, test_user, test_workspace)
    handler = REGISTRY["get_loan_schedule"].handler

    plain = await handler(session=session, ctx=ctx, account_id=str(loan.id))
    assert plain["configured"] is False and plain["missing"]
    assert plain["current_debt"] == 90000.0

    loan.loan_original_amount = Decimal("120000.00")
    loan.loan_interest_rate = Decimal("9.5")
    loan.loan_rate_period = "yearly_effective"
    loan.loan_term_months = 120
    loan.loan_first_payment_date = date(2026, 1, 10)
    loan.loan_amortization = "price"
    await session.commit()

    summary = await handler(session=session, ctx=ctx, account_id=str(loan.id))
    assert summary["configured"] is True
    assert "installments" not in summary
    assert summary["monthly_payment"] > 0

    page = await handler(
        session=session, ctx=ctx, account_id=str(loan.id),
        include_installments=True, from_number=11, limit=5,
    )
    assert [r["number"] for r in page["installments"]] == [11, 12, 13, 14, 15]
    assert page["installments_total"] == 120


async def test_mortgage_payment_breakdown(session, ctx, test_user, test_workspace, checking):
    loan = await _loan(session, test_user, test_workspace)
    payment = _tx(test_user, test_workspace, checking, "1000.00", "debit", "Parcela", 5)
    session.add(payment)
    await session.flush()
    session.add(MortgagePaymentAllocation(
        id=uuid.uuid4(), workspace_id=test_workspace.id, payment_transaction_id=payment.id,
        loan_account_id=loan.id, principal_amount=Decimal("700.00"), interest_amount=Decimal("300.00"),
    ))
    await session.commit()

    result = await REGISTRY["get_mortgage_payment_breakdown"].handler(
        session=session, ctx=ctx, payment_transaction_id=str(payment.id)
    )
    assert result["principal_total"] == 700.0
    assert result["interest_total"] == 300.0
    assert result["allocations"][0]["loan_account_id"] == str(loan.id)
