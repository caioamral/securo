"""A recurring transaction that pays a loan (ADR 0115).

Its posted payments are split into principal and interest by the loan's
contract schedule: when the bill is tied to the loan, and every hour after
for the ones that post later. A payment that already has a breakdown is
never touched.
"""
import uuid
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from dateutil.relativedelta import relativedelta
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.models.account import Account
from app.models.mortgage_payment_allocation import MortgagePaymentAllocation
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.services import mortgage_service
from app.tasks import loan_tasks
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

pytestmark = pytest.mark.asyncio

FIRST = app_today().replace(day=1) - relativedelta(months=5)
BALANCE_DATE = app_today() - timedelta(days=45)


_IDS: dict = {}


@pytest_asyncio.fixture(autouse=True)
async def _plain_ids(test_user, test_workspace):
    _IDS[test_user] = test_user.id
    _IDS[test_workspace] = test_workspace.id
    yield
    _IDS.clear()


def _h(name: str):
    return REGISTRY[name].handler


@pytest_asyncio.fixture
async def ctx(test_user, test_workspace) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id)


@pytest_asyncio.fixture
async def ext(test_user, test_workspace) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)


@pytest_asyncio.fixture
async def checking(session: AsyncSession, test_user, test_workspace) -> str:
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Itaú", type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(account)
    await session.commit()
    return str(account.id)


async def _loan(session, ext, *, currency: str = "BRL") -> str:
    result = await _h("propose_create_loan_account")(
        session=session, ctx=ext, name="Financiamento", currency=currency,
        outstanding_balance=20000, outstanding_balance_date=BALANCE_DATE.isoformat(),
        loan_kind="mortgage", loan_original_amount=24000, loan_interest_rate=12,
        loan_rate_period="yearly_effective", loan_term_months=24,
        loan_first_payment_date=FIRST.isoformat(), loan_amortization="sac",
        apply=True,
    )
    assert result.get("applied") is True, result
    return result["id"]


async def _bill(session, ext, checking, **extra) -> str:
    result = await _h("propose_create_recurring_transaction")(
        session=session, ctx=ext, description="Financiamento imobiliário", amount=1250,
        type="debit", frequency="monthly", day_of_month=FIRST.day, account_id=checking,
        start_date=FIRST.isoformat(), apply=True, **extra,
    )
    assert result.get("applied") is True, result
    return result["id"]


async def _payment(session, test_user, test_workspace, checking, recurring_id, amount, when,
                   *, status="posted") -> str:
    # Plain ids: a breakdown applied rolls the session back and expires the rows.
    user_id, workspace_id = _IDS[test_user], _IDS[test_workspace]
    tx = Transaction(
        id=uuid.uuid4(), user_id=user_id, workspace_id=workspace_id,
        account_id=uuid.UUID(checking), description="FINANC IMOBILIARIO",
        amount=Decimal(amount), currency="BRL", date=when, effective_date=when,
        type="debit", source="sync", status=status,
        recurring_transaction_id=uuid.UUID(recurring_id),
    )
    session.add(tx)
    await session.commit()
    return str(tx.id)


async def _parts(session) -> dict[str, tuple[Decimal, Decimal]]:
    rows = (await session.execute(select(MortgagePaymentAllocation))).scalars().all()
    return {str(r.payment_transaction_id): (r.principal_amount, r.interest_amount) for r in rows}


async def test_tying_a_bill_to_its_loan_splits_its_payments_by_the_schedule(
    session, ctx, ext, checking, test_user, test_workspace
):
    loan = await _loan(session, ext)
    bill = await _bill(session, ext, checking)
    third = await _payment(session, test_user, test_workspace, checking, bill, "1250.00",
                           FIRST + relativedelta(months=2))
    sixth = await _payment(session, test_user, test_workspace, checking, bill, "1230.00",
                           FIRST + relativedelta(months=5))
    typed = await _payment(session, test_user, test_workspace, checking, bill, "1240.00",
                           FIRST + relativedelta(months=4))
    pending = await _payment(session, test_user, test_workspace, checking, bill, "1220.00",
                             FIRST + relativedelta(months=6), status="pending")
    # One the person split by hand before: it keeps their figures.
    await _h("propose_split_loan_payments")(
        session=session, ctx=ext, loan_account_id=loan, transaction_ids=[typed],
        principal_amounts={typed: 900}, apply=True,
    )

    tool = _h("propose_update_recurring_transaction")
    preview = await tool(session=session, ctx=ctx, recurring_id=bill, loan_account_id=loan,
                         apply=True)
    assert preview["changes"]["loan_account_id"] == loan
    assert preview["changes"]["loan_account_name"] == "Financiamento"
    assert "applied" not in preview
    assert len(await _parts(session)) == 1

    done = await tool(session=session, ctx=ext, recurring_id=bill, loan_account_id=loan,
                      apply=True)
    assert done["applied"] is True, done
    parts = await _parts(session)
    # SAC: 24 000 over 24 months is 1 000 of principal each month.
    assert parts[third] == (Decimal("1000.00"), Decimal("250.00"))
    assert parts[sixth] == (Decimal("1000.00"), Decimal("230.00"))
    assert parts[typed] == (Decimal("900.00"), Decimal("340.00"))
    assert pending not in parts

    # The bank posts the debit it had scheduled: the hourly pass splits it once.
    row = await session.get(Transaction, uuid.UUID(pending))
    row.status = "posted"
    await session.commit()
    assert await mortgage_service.split_linked_payments(session) == 1
    assert (await _parts(session))[pending] == (Decimal("1000.00"), Decimal("220.00"))
    assert await mortgage_service.split_linked_payments(session) == 0

    listed = await _h("list_recurring_transactions")(session=session, ctx=ctx)
    assert next(r for r in listed["items"] if r["id"] == bill)["loan_account_id"] == loan


async def test_untying_keeps_the_breakdowns_and_stops_new_ones(
    session, ctx, ext, checking, test_user, test_workspace
):
    loan = await _loan(session, ext)
    bill = await _bill(session, ext, checking, loan_account_id=loan)
    first = await _payment(session, test_user, test_workspace, checking, bill, "1250.00",
                           FIRST + relativedelta(months=2))
    assert await mortgage_service.split_linked_payments(session) == 1

    done = await _h("propose_update_recurring_transaction")(
        session=session, ctx=ext, recurring_id=bill, loan_account_id="", apply=True,
    )
    assert done["changes"]["loan_account_id"] is None and done["applied"] is True
    assert (await session.get(RecurringTransaction, uuid.UUID(bill))).loan_account_id is None
    await _payment(session, test_user, test_workspace, checking, bill, "1230.00",
                   FIRST + relativedelta(months=5))
    assert await mortgage_service.split_linked_payments(session) == 0
    assert list(await _parts(session)) == [first]


async def test_a_payment_the_schedule_cannot_explain_is_left_alone(
    session, ext, checking, test_user, test_workspace
):
    loan = await _loan(session, ext)
    bill = await _bill(session, ext, checking, loan_account_id=loan)
    # Months before the first installment, and one smaller than its principal.
    await _payment(session, test_user, test_workspace, checking, bill, "1250.00",
                   FIRST - relativedelta(months=3))
    await _payment(session, test_user, test_workspace, checking, bill, "800.00",
                   FIRST + relativedelta(months=1))
    assert await mortgage_service.split_linked_payments(session) == 0
    assert await _parts(session) == {}


async def test_only_an_open_loan_in_the_bills_currency(
    session, ctx, ext, checking, test_workspace
):
    tool = _h("propose_create_recurring_transaction")
    base = dict(description="Parcela", amount=100, type="debit", frequency="monthly",
                day_of_month=5, account_id=checking)

    not_loan = await tool(session=session, ctx=ctx, loan_account_id=checking, **base)
    assert not_loan["error"] == "The loan must be a loan account in this workspace"

    dollars = await _loan(session, ext, currency="USD")
    other = await tool(session=session, ctx=ctx, loan_account_id=dollars, **base)
    assert other["error"] == "The loan must use the bill's currency"

    loan = await _loan(session, ext)
    account = await session.get(Account, uuid.UUID(loan))
    account.is_closed = True
    await session.commit()
    closed = await tool(session=session, ctx=ctx, loan_account_id=loan, **base)
    assert closed["error"] == "A closed loan cannot be linked"


async def test_the_api_takes_and_returns_the_loan(
    client, auth_headers, session, ext, checking
):
    loan = await _loan(session, ext)
    created = await client.post(
        "/api/recurring-transactions", headers=auth_headers,
        json={
            "description": "Financiamento", "amount": "1250.00", "currency": "BRL",
            "type": "debit", "frequency": "monthly", "day_of_month": 10,
            "start_date": date.today().isoformat(), "account_id": checking,
            "loan_account_id": loan,
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["loan_account_id"] == loan
    rid = created.json()["id"]

    refused = await client.patch(
        f"/api/recurring-transactions/{rid}", headers=auth_headers,
        json={"loan_account_id": checking},
    )
    assert refused.status_code == 400, refused.text

    cleared = await client.patch(
        f"/api/recurring-transactions/{rid}", headers=auth_headers,
        json={"loan_account_id": None},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["loan_account_id"] is None


async def test_the_hourly_job_splits_every_workspace(
    session, ext, checking, test_user, test_workspace
):
    loan = await _loan(session, ext)
    bill = await _bill(session, ext, checking, loan_account_id=loan)
    await _payment(session, test_user, test_workspace, checking, bill, "1250.00",
                   FIRST + relativedelta(months=2))
    maker = async_sessionmaker(session.bind, expire_on_commit=False)
    with patch.object(
        loan_tasks, "_make_session_maker",
        return_value=(SimpleNamespace(dispose=AsyncMock()), maker),
    ):
        assert await loan_tasks._split_all() == 1
        assert await loan_tasks._split_all() == 0
