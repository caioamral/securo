"""A bank row names a bill the person's keywords describe, even when the bank
writes it nothing like the bill's name (the financing installment of the
Itaú account: "ITAU UNIBANCO S.A." at the bank vs "Parcela 039 de 235 Crédito
Imobiliário" on the statement). Reproduces the duplicate of 22/12."""
import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import recurring_match_service as rms
from app.services.recurring_transaction_service import create_recurring_transaction
from app.schemas.recurring_transaction import RecurringTransactionCreate

pytestmark = pytest.mark.asyncio

BANK_TEXT = "Parcela 039 de 235 Crédito Imobiliário"


@pytest_asyncio.fixture
async def account(session: AsyncSession, test_user, test_workspace) -> Account:
    acc = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="itau", type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(acc)
    await session.commit()
    await session.refresh(acc)
    return acc


async def _bill(session, test_user, test_workspace, account, keywords):
    return await create_recurring_transaction(
        session, test_workspace.id, test_user.id,
        RecurringTransactionCreate(
            description="ITAU UNIBANCO S.A.", amount=Decimal("4855.16"), currency="BRL",
            type="debit", frequency="monthly", day_of_month=22,
            start_date=date(2026, 12, 22), account_id=account.id,
            match_keywords=keywords,
        ),
    )


async def _placeholder(session, test_user, test_workspace, account, bill):
    tx = Transaction(
        user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
        description="ITAU UNIBANCO S.A.", amount=Decimal("4855.16"), currency="BRL",
        date=date(2026, 12, 22), type="debit", source="recurring", status="pending",
        external_id=None, recurring_transaction_id=bill.id,
    )
    session.add(tx)
    await session.commit()
    await session.refresh(tx)
    return tx


async def test_without_keywords_the_bank_row_is_not_the_placeholder(
    session, test_user, test_workspace, account
):
    bill = await _bill(session, test_user, test_workspace, account, None)
    await _placeholder(session, test_user, test_workspace, account, bill)
    found = await rms.find_placeholder_for_incoming(
        session, account.id, Decimal("4855.16"), "BRL", "debit",
        date(2026, 12, 22), BANK_TEXT,
    )
    assert found is None  # reproduces the duplicate


async def test_a_keyword_the_person_set_links_the_bank_row_to_the_placeholder(
    session, test_user, test_workspace, account
):
    bill = await _bill(session, test_user, test_workspace, account, "Crédito Imobiliário")
    placeholder = await _placeholder(session, test_user, test_workspace, account, bill)
    found = await rms.find_placeholder_for_incoming(
        session, account.id, Decimal("4855.16"), "BRL", "debit",
        date(2026, 12, 22), BANK_TEXT,
    )
    assert found is not None and found.id == placeholder.id
