"""MCP proposals that split loan payments into principal and interest.

They go through `mortgage_service.replace_allocations`, the same code as the
transaction form's loan breakdown (`/api/mortgage-payments`).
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
from app.models.mortgage_payment_allocation import MortgagePaymentAllocation
from app.models.transaction import Transaction
from mcp_server.auth import CallContext
from mcp_server.protocol import tool_annotations
from mcp_server.registry import REGISTRY

pytestmark = pytest.mark.asyncio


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
        name="Itaú", type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(account)
    await session.commit()
    return account


FIRST = app_today().replace(day=1) - relativedelta(months=5)
BALANCE_DATE = app_today() - timedelta(days=45)


async def _loan(session, ext, *, terms: bool = True) -> str:
    extra = (
        dict(
            loan_kind="mortgage", loan_original_amount=24000, loan_interest_rate=12,
            loan_rate_period="yearly_effective", loan_term_months=24,
            loan_first_payment_date=FIRST.isoformat(), loan_amortization="sac",
        )
        if terms
        else {}
    )
    result = await _h("propose_create_loan_account")(
        session=session, ctx=ext, name="Financiamento", currency="BRL",
        outstanding_balance=20000, outstanding_balance_date=BALANCE_DATE.isoformat(),
        apply=True, **extra,
    )
    assert result.get("applied") is True, result
    return result["id"]


async def _payment(session, test_user, test_workspace, account, amount, when) -> Transaction:
    tx = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        account_id=account.id, description="FINANC IMOBILIARIO", amount=Decimal(amount),
        currency="BRL", date=when, effective_date=when, type="debit", source="manual",
        status="posted",
    )
    session.add(tx)
    await session.commit()
    return tx


async def _debt(session, ctx, loan) -> float:
    schedule = await _h("get_loan_schedule")(session=session, ctx=ctx, account_id=loan)
    return schedule["current_debt"]


async def _two_payments(session, test_user, test_workspace, checking):
    """One installment before the balance date (history) and the latest one after it."""
    old_due = FIRST + relativedelta(months=2)
    new_due = FIRST + relativedelta(months=5)
    assert old_due <= BALANCE_DATE < new_due <= app_today()
    old = await _payment(session, test_user, test_workspace, checking, "1250.00", old_due + timedelta(days=1))
    new = await _payment(session, test_user, test_workspace, checking, "1230.00", new_due)
    # Ids as text: applying a breakdown rolls the session back and expires the rows.
    return str(old.id), str(new.id)


async def test_schedule_gives_the_principal_and_only_later_payments_reduce_the_debt(
    session, ctx, ext, checking, test_user, test_workspace
):
    loan = await _loan(session, ext)
    old, new = await _two_payments(session, test_user, test_workspace, checking)
    tool = _h("propose_split_loan_payments")

    preview = await tool(
        session=session, ctx=ctx, loan_account_id=loan,
        transaction_ids=[old, new], apply=True,
    )
    assert "applied" not in preview  # the in-app assistant only previews
    by_id = {p["transaction_id"]: p for p in preview["payments"]}
    assert by_id[old]["installment_number"] == 3
    assert by_id[new]["installment_number"] == 6
    # SAC: 24 000 over 24 months is 1 000 of principal each month.
    assert by_id[old]["principal_amount"] == 1000.0
    assert by_id[old]["interest_amount"] == 250.0
    assert by_id[old]["reduces_debt_now"] is False
    assert by_id[new]["reduces_debt_now"] is True
    assert preview["debt_reduction"] == 1000.0
    assert (await session.execute(select(MortgagePaymentAllocation))).first() is None

    done = await tool(
        session=session, ctx=ext, loan_account_id=loan,
        transaction_ids=[old, new], apply=True,
    )
    assert done["applied"] is True and done["applied_count"] == 2, done
    assert done["current_debt_after"] == 19000.0
    assert await _debt(session, ctx, loan) == 19000.0

    breakdown = await _h("get_mortgage_payment_breakdown")(
        session=session, ctx=ctx, payment_transaction_id=new
    )
    assert breakdown["principal_total"] == 1000.0
    assert breakdown["interest_total"] == 230.0
    old_part = await _h("get_mortgage_payment_breakdown")(
        session=session, ctx=ctx, payment_transaction_id=old
    )
    assert old_part["allocations"][0]["historical"] is True


async def test_splitting_again_replaces_and_clearing_gives_the_debt_back(
    session, ctx, ext, checking, test_user, test_workspace
):
    loan = await _loan(session, ext)
    _, new = await _two_payments(session, test_user, test_workspace, checking)
    tool = _h("propose_split_loan_payments")
    await tool(session=session, ctx=ext, loan_account_id=loan,
               transaction_ids=[new], apply=True)

    again = await tool(
        session=session, ctx=ext, loan_account_id=loan,
        transaction_ids=[new], principal_amounts={new: 1100}, apply=True,
    )
    assert again["payments"][0]["replaces"][0]["principal_amount"] == 1000.0
    assert again["payments"][0]["principal_source"] == "given"
    assert again["current_debt_after"] == 18900.0
    rows = (await session.execute(select(MortgagePaymentAllocation))).scalars().all()
    assert len(rows) == 1

    clear = _h("propose_clear_loan_payment_splits")
    preview = await clear(session=session, ctx=ctx, transaction_ids=[new], apply=True)
    assert preview["clear_count"] == 1 and "applied" not in preview
    done = await clear(session=session, ctx=ext, transaction_ids=[new], apply=True)
    assert done["applied"] is True
    assert await _debt(session, ctx, loan) == 20000.0
    nothing = await clear(session=session, ctx=ext, transaction_ids=[new], apply=True)
    assert "error" in nothing


async def test_any_payment_in_error_applies_nothing(
    session, ctx, ext, checking, test_user, test_workspace
):
    loan = await _loan(session, ext)
    old, new = await _two_payments(session, test_user, test_workspace, checking)
    far = await _payment(
        session, test_user, test_workspace, checking, "1200.00",
        FIRST - relativedelta(months=2),
    )
    far_id = str(far.id)
    tool = _h("propose_split_loan_payments")

    result = await tool(
        session=session, ctx=ext, loan_account_id=loan,
        transaction_ids=[old, new, far_id],
        principal_amounts={new: 5000}, apply=True,
    )
    assert result["error_count"] == 2
    by_id = {p["transaction_id"]: p for p in result["payments"]}
    assert "more than the payment" in by_id[new]["error"]
    assert "no installment due" in by_id[far_id]["error"]
    assert "applied" not in result
    assert (await session.execute(select(MortgagePaymentAllocation))).first() is None


async def test_without_contract_terms_the_principal_must_be_given(
    session, ctx, ext, checking, test_user, test_workspace
):
    loan = await _loan(session, ext, terms=False)
    _, new = await _two_payments(session, test_user, test_workspace, checking)
    tool = _h("propose_split_loan_payments")

    missing = await tool(session=session, ctx=ext, loan_account_id=loan,
                         transaction_ids=[new])
    assert "contract terms are not set" in missing["payments"][0]["error"]

    given = await tool(
        session=session, ctx=ext, loan_account_id=loan,
        transaction_ids=[new], principal_amounts={new: 700}, apply=True,
    )
    assert given["applied"] is True, given
    assert await _debt(session, ctx, loan) == 19300.0


async def test_refuses_what_the_form_refuses(
    session, ctx, ext, checking, test_user, test_workspace
):
    loan = await _loan(session, ext)
    checking_id = str(checking.id)
    _, new = await _two_payments(session, test_user, test_workspace, checking)
    credit = await _payment(session, test_user, test_workspace, checking, "50.00", app_today())
    credit.type = "credit"
    await session.commit()
    credit_id = str(credit.id)
    tool = _h("propose_split_loan_payments")

    result = await tool(session=session, ctx=ext, loan_account_id=loan,
                        transaction_ids=[credit_id], principal_amounts={credit_id: 10})
    assert "debit from a non-loan account" in result["payments"][0]["error"]
    assert (await tool(session=session, ctx=ext, loan_account_id=checking_id,
                       transaction_ids=[new]))["error"] == "loan account not found"
    stray = await tool(session=session, ctx=ext, loan_account_id=loan,
                       transaction_ids=[new], principal_amounts={str(uuid.uuid4()): 1})
    assert "not in transaction_ids" in stray["error"]


async def test_registered_as_proposals():
    for name in ("propose_split_loan_payments", "propose_clear_loan_payment_splits"):
        spec = REGISTRY[name]
        assert spec.is_proposal
        assert tool_annotations(name, is_proposal=True)["readOnlyHint"] is False
