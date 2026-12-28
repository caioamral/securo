"""A recurring transaction whose amount follows its last payment (ADR 0112, ADR 0114)."""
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
from app.schemas.recurring_transaction import (
    RecurringTransactionCreate,
    RecurringTransactionUpdate,
)
from app.services import asset_contribution_service, recurring_transaction_service
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def account(session: AsyncSession, test_user, test_workspace) -> Account:
    acc = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Conta", type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(acc)
    await session.commit()
    return acc


async def _bill(
    session, test_user, test_workspace, account, *, follows=True,
    description="PARCELA WHITE TOWER", **extra,
) -> RecurringTransaction:
    start = app_today().replace(day=10) - relativedelta(months=3)
    bill = RecurringTransaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
        description=description, amount=Decimal("1750.00"), currency="BRL", type="debit",
        frequency="monthly", day_of_month=10, start_date=start,
        end_date=start + relativedelta(months=60), next_occurrence=app_today() + timedelta(days=20),
        is_active=True, auto_generate=False, follows_last_payment=follows,
        amount_primary=Decimal("1750.00"), fx_rate_used=Decimal("1"), **extra,
    )
    session.add(bill)
    await session.commit()
    return bill


def _payment(test_user, test_workspace, account, bill, amount, days_ago, **extra) -> Transaction:
    return Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
        description="PARCELA WHITE TOWER", amount=Decimal(amount), currency=extra.pop("currency", "BRL"),
        date=app_today() - timedelta(days=days_ago), type=extra.pop("type", "debit"),
        source=extra.pop("source", "sync"), recurring_transaction_id=bill.id, **extra,
    )


async def test_bill_takes_the_amount_of_its_latest_payment(session, test_user, test_workspace, account):
    bill = await _bill(session, test_user, test_workspace, account)
    session.add(_payment(test_user, test_workspace, account, bill, "1771.35", days_ago=5))
    await session.commit()
    await session.refresh(bill)
    assert bill.amount == Decimal("1771.35")
    assert bill.amount_primary == Decimal("1771.35")

    # An older payment imported late leaves the bill on the latest figure.
    session.add(_payment(test_user, test_workspace, account, bill, "1760.00", days_ago=35))
    await session.commit()
    await session.refresh(bill)
    assert bill.amount == Decimal("1771.35")


async def test_correcting_the_latest_payment_moves_the_bill(session, test_user, test_workspace, account):
    bill = await _bill(session, test_user, test_workspace, account)
    tx = _payment(test_user, test_workspace, account, bill, "1771.35", days_ago=5)
    session.add(tx)
    await session.commit()
    tx.amount = Decimal("1780.10")
    await session.commit()
    await session.refresh(bill)
    assert bill.amount == Decimal("1780.10")


async def test_linking_an_existing_transaction_moves_the_bill(session, test_user, test_workspace, account):
    bill = await _bill(session, test_user, test_workspace, account)
    tx = _payment(test_user, test_workspace, account, bill, "1790.00", days_ago=2)
    tx.recurring_transaction_id = None
    session.add(tx)
    await session.commit()
    await session.refresh(bill)
    assert bill.amount == Decimal("1750.00")
    tx.recurring_transaction_id = bill.id
    await session.commit()
    await session.refresh(bill)
    assert bill.amount == Decimal("1790.00")


async def test_what_does_not_move_the_bill(session, test_user, test_workspace, account):
    off = await _bill(session, test_user, test_workspace, account, follows=False)
    session.add(_payment(test_user, test_workspace, account, off, "1800.00", days_ago=1))
    on = await _bill(session, test_user, test_workspace, account, description="OUTRA")
    session.add_all([
        # A future row typed here, or one the bill generated, is only a plan.
        _payment(test_user, test_workspace, account, on, "1900.00", days_ago=-3, source="manual"),
        _payment(test_user, test_workspace, account, on, "1950.00", days_ago=-5, source="recurring"),
        # Another currency, or money back, is not the installment.
        _payment(test_user, test_workspace, account, on, "350.00", days_ago=1, currency="USD"),
        _payment(test_user, test_workspace, account, on, "100.00", days_ago=1, type="credit"),
    ])
    await session.commit()
    await session.refresh(off)
    await session.refresh(on)
    assert off.amount == Decimal("1750.00")
    assert on.amount == Decimal("1750.00")


async def test_a_debit_the_bank_scheduled_counts_before_its_date(
    session, test_user, test_workspace, account
):
    bill = await _bill(session, test_user, test_workspace, account, description="FINANC IMOBILIARIO")
    session.add(_payment(test_user, test_workspace, account, bill, "4966.22", days_ago=18))
    await session.commit()
    # The bank sent next month's debit ahead: it is the real next installment.
    session.add(_payment(test_user, test_workspace, account, bill, "4855.16", days_ago=-10))
    await session.commit()
    await session.refresh(bill)
    assert bill.amount == Decimal("4855.16")

    # Linking an older payment afterwards leaves the scheduled one in charge.
    session.add(_payment(test_user, test_workspace, account, bill, "4872.19", days_ago=50))
    await session.commit()
    await session.refresh(bill)
    assert bill.amount == Decimal("4855.16")

    # A plan typed here for later does not override what the bank scheduled.
    session.add(
        _payment(test_user, test_workspace, account, bill, "5000.00", days_ago=-40, source="manual")
    )
    await session.commit()
    await session.refresh(bill)
    assert bill.amount == Decimal("4855.16")


async def test_a_split_bill_cannot_follow(session, test_user, test_workspace, account, test_categories):
    bill = await _bill(session, test_user, test_workspace, account, follows=False)
    other_cat = test_categories[1] if len(test_categories) > 1 else test_categories[0]
    with pytest.raises(ValueError, match="split across categories"):
        await recurring_transaction_service.create_recurring_transaction(
            session, test_workspace.id, test_user.id,
            RecurringTransactionCreate(
                description="Aluguel + condomínio", amount=Decimal("3000"), currency="BRL",
                type="debit", frequency="monthly", day_of_month=5, start_date=app_today(),
                account_id=account.id, follows_last_payment=True,
                category_lines={
                    "share_type": "exact",
                    "lines": [
                        {"category_id": str(test_categories[0].id), "amount": "2000"},
                        {"category_id": str(other_cat.id), "amount": "1000"},
                    ],
                },
            ),
        )
    updated = await recurring_transaction_service.update_recurring_transaction(
        session, bill.id, test_workspace.id, RecurringTransactionUpdate(follows_last_payment=True)
    )
    assert updated is not None
    assert updated.follows_last_payment is True


async def test_what_is_left_to_pay_follows_the_corrected_installment(
    session, test_user, test_workspace, account
):
    house = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="White Tower",
        type="pre_construction", currency="BRL", valuation_method="contributions",
        purchase_price=Decimal("40000.00"), committed_amount=Decimal("400000.00"), position=0,
    )
    session.add(house)
    bill = await _bill(session, test_user, test_workspace, account)
    await session.commit()
    await asset_contribution_service.link_recurring(session, test_workspace.id, house, [bill.id])
    await session.commit()
    before = await asset_contribution_service.summary(session, house)

    session.add(_payment(test_user, test_workspace, account, bill, "1800.00", days_ago=3))
    await session.commit()
    after = await asset_contribution_service.summary(session, house)
    assert after["next_amount"] == 1800.0
    assert after["remaining"] > before["remaining"]


async def test_mcp_sets_and_lists_the_option(session, test_user, test_workspace, account):
    bill = await _bill(session, test_user, test_workspace, account, follows=False)
    ext = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)
    preview = await REGISTRY["propose_update_recurring_transaction"].handler(
        session=session, ctx=ext, recurring_id=str(bill.id), follows_last_payment=True,
    )
    assert preview["changes"] == {"follows_last_payment": True}
    assert preview["target"]["follows_last_payment"] is False
    applied = await REGISTRY["propose_update_recurring_transaction"].handler(
        session=session, ctx=ext, recurring_id=str(bill.id), follows_last_payment=True, apply=True,
    )
    assert applied["applied"] is True
    listed = await REGISTRY["list_recurring_transactions"].handler(session=session, ctx=ext)
    assert next(i for i in listed["items"] if i["id"] == str(bill.id))["follows_last_payment"] is True

    created = await REGISTRY["propose_create_recurring_transaction"].handler(
        session=session, ctx=ext, description="BALAO RESERVA", amount=21000, type="debit",
        frequency="yearly", account_id=str(account.id), follows_last_payment=True, apply=True,
    )
    assert created["proposed"]["follows_last_payment"] is True
    made = await session.get(RecurringTransaction, uuid.UUID(created["id"]))
    assert made.follows_last_payment is True


async def test_a_held_or_ignored_charge_waits_and_a_scheduled_one_does_not(
    session, test_user, test_workspace, account
):
    """A charge the bank still holds counts when it posts, an ignored one never does,
    and a pending debit scheduled ahead counts at once (ADR 0114)."""
    bill = await _bill(session, test_user, test_workspace, account)
    held = _payment(test_user, test_workspace, account, bill, "1771.35", days_ago=5, status="pending")
    session.add(held)
    session.add(_payment(test_user, test_workspace, account, bill, "9000.00", days_ago=1, is_ignored=True))
    await session.commit()
    await session.refresh(bill)
    assert bill.amount == Decimal("1750.00")

    other = await _bill(session, test_user, test_workspace, account, description="OUTRA")
    held_other = _payment(test_user, test_workspace, account, other, "1780.00", days_ago=5, status="pending")
    session.add(held_other)
    await session.commit()
    held_other.status = "posted"
    await session.commit()
    await session.refresh(other)
    assert other.amount == Decimal("1780.00")

    session.add(_payment(test_user, test_workspace, account, other, "1799.00", days_ago=-6, status="pending"))
    await session.commit()
    await session.refresh(other)
    assert other.amount == Decimal("1799.00")
