"""Recurring transactions that pay into an asset, and what is left (ADR 0091)."""

import uuid
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
import pytest_asyncio
from dateutil.relativedelta import relativedelta
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.asset import Asset
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.user import User
from app.models.workspace import Workspace
from app.services import recurring_transaction_service


@pytest_asyncio.fixture
async def checking(session: AsyncSession, test_user: User, test_workspace: Workspace) -> Account:
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Conta", type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(account)
    await session.commit()
    return account


async def _asset(
    session: AsyncSession, user: User, workspace: Workspace, *,
    method: str = "contributions", committed: Decimal | None = None, name: str = "Consórcio",
) -> Asset:
    asset = Asset(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name=name,
        type="consortium", currency="BRL", valuation_method=method,
        purchase_price=Decimal("10000.00"), purchase_date=app_today() - timedelta(days=400),
        committed_amount=committed, position=0,
    )
    session.add(asset)
    await session.commit()
    return asset


def _month(offset: int) -> date:
    """The 10th of the month `offset` months from this one."""
    return app_today().replace(day=10) + relativedelta(months=offset)


async def _bill(
    session: AsyncSession, user: User, workspace: Workspace, account: Account, *,
    amount: str = "1500.00", start: int = -3, end: int | None = 2, next_: int = 1,
    type_: str = "debit", description: str = "PARCELA CONSORCIO",
) -> RecurringTransaction:
    bill = RecurringTransaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=account.id,
        description=description, amount=Decimal(amount), currency="BRL", type=type_,
        frequency="monthly", day_of_month=10, start_date=_month(start),
        end_date=_month(end) if end is not None else None, next_occurrence=_month(next_),
        is_active=True, auto_generate=True,
    )
    session.add(bill)
    await session.commit()
    return bill


async def _payment(
    session: AsyncSession, user: User, workspace: Workspace, account: Account,
    bill: RecurringTransaction | None, when: date, amount: str = "1500.00",
) -> Transaction:
    tx = Transaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=account.id,
        description="PARCELA CONSORCIO", amount=Decimal(amount), currency="BRL", date=when,
        type="debit", source="manual",
        recurring_transaction_id=bill.id if bill is not None else None,
    )
    session.add(tx)
    await session.commit()
    return tx


async def _link(client: AsyncClient, headers: dict, asset: Asset, *bills: RecurringTransaction):
    return await client.post(
        f"/api/assets/{asset.id}/recurring",
        json={"recurring_ids": [str(bill.id) for bill in bills]},
        headers=headers,
    )


@pytest.mark.asyncio
async def test_linking_a_bill_brings_what_it_paid_and_tells_what_is_left(
    client: AsyncClient, auth_headers: dict, session: AsyncSession,
    test_user: User, test_workspace: Workspace, checking: Account,
):
    asset = await _asset(session, test_user, test_workspace)
    bill = await _bill(session, test_user, test_workspace, checking)
    paid = [
        await _payment(session, test_user, test_workspace, checking, bill, _month(offset))
        for offset in (-3, -2, -1, 0)
    ]

    response = await _link(client, auth_headers, asset, bill)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["paid_in"] == 6000.0
    assert body["total"] == 16000.0
    # Next month and the one after, up to the end date.
    assert body["remaining"] == 3000.0
    assert body["open_ended"] is False
    assert body["next_date"] == _month(1).isoformat()
    assert body["next_amount"] == 1500.0
    assert body["last_date"] == _month(2).isoformat()
    [item] = body["recurring"]
    assert item["recurring_id"] == str(bill.id)
    assert item["remaining_count"] == 2
    assert item["remaining"] == 3000.0

    for tx in paid:
        await session.refresh(tx)
        assert tx.asset_id == asset.id
    await session.refresh(bill)
    assert bill.asset_id == asset.id

    listed = (await client.get("/api/recurring-transactions", headers=auth_headers)).json()
    assert [row["asset_id"] for row in listed] == [str(asset.id)]


@pytest.mark.asyncio
async def test_a_payment_the_bill_generates_is_linked_to_the_asset(
    client: AsyncClient, auth_headers: dict, session: AsyncSession,
    test_user: User, test_workspace: Workspace, checking: Account,
):
    asset = await _asset(session, test_user, test_workspace)
    bill = await _bill(session, test_user, test_workspace, checking, next_=0)
    assert (await _link(client, auth_headers, asset, bill)).status_code == 200

    with patch("app.tasks.asset_tasks.refresh_asset_contributions.delay") as delay:
        generated = await recurring_transaction_service.generate_pending(
            session, test_user.id, up_to=_month(0), workspace_id=test_workspace.id
        )
    assert generated == 1
    tx = await session.scalar(
        select(Transaction).where(Transaction.recurring_transaction_id == bill.id)
    )
    assert tx is not None and tx.asset_id == asset.id
    # The asset is recounted once the generation commits.
    delay.assert_called_once_with(str(test_workspace.id), [str(asset.id)])


@pytest.mark.asyncio
async def test_a_payment_matched_to_the_bill_by_hand_is_linked_to_the_asset(
    client: AsyncClient, auth_headers: dict, session: AsyncSession,
    test_user: User, test_workspace: Workspace, checking: Account,
):
    asset = await _asset(session, test_user, test_workspace)
    bill = await _bill(session, test_user, test_workspace, checking)
    assert (await _link(client, auth_headers, asset, bill)).status_code == 200
    tx = await _payment(session, test_user, test_workspace, checking, None, _month(1))

    with patch("app.tasks.asset_tasks.refresh_asset_contributions.delay"):
        response = await client.post(
            f"/api/recurring-transactions/{bill.id}/link",
            json={"transaction_id": str(tx.id), "occurrence_date": _month(1).isoformat()},
            headers=auth_headers,
        )
    assert response.status_code == 200, response.text
    await session.refresh(tx)
    assert tx.asset_id == asset.id


@pytest.mark.asyncio
async def test_a_bill_with_no_end_date_leaves_what_is_left_unknown(
    client: AsyncClient, auth_headers: dict, session: AsyncSession,
    test_user: User, test_workspace: Workspace, checking: Account,
):
    asset = await _asset(session, test_user, test_workspace, committed=Decimal("80000.00"))
    open_bill = await _bill(session, test_user, test_workspace, checking, end=None)
    body = (await _link(client, auth_headers, asset, open_bill)).json()
    assert body["open_ended"] is True
    assert body["remaining"] == 0.0
    assert body["last_date"] is None
    assert body["next_date"] == _month(1).isoformat()
    assert body["uncovered"] is None
    assert body["recurring"][0]["remaining"] is None


@pytest.mark.asyncio
async def test_the_committed_amount_against_what_was_paid_and_what_is_left(
    client: AsyncClient, auth_headers: dict, session: AsyncSession,
    test_user: User, test_workspace: Workspace, checking: Account,
):
    # A fund: 60k committed, 40k paid before, 20k paid, one call of 20k to come.
    asset = await _asset(session, test_user, test_workspace, committed=Decimal("80000.00"))
    bill = await _bill(
        session, test_user, test_workspace, checking,
        amount="20000.00", start=-6, end=4, next_=4, description="CHAMADA FUNDO",
    )
    await _payment(session, test_user, test_workspace, checking, bill, _month(-6), "20000.00")
    body = (await _link(client, auth_headers, asset, bill)).json()
    assert body["committed_amount"] == 80000.0
    assert body["total"] == 30000.0
    assert body["remaining"] == 20000.0
    assert body["last_date"] == _month(4).isoformat()
    assert body["uncovered"] == 30000.0

    response = await client.patch(
        f"/api/assets/{asset.id}", json={"committed_amount": "50000.00"}, headers=auth_headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["committed_amount"] == 50000.0
    body = (await client.get(f"/api/assets/{asset.id}/contributions", headers=auth_headers)).json()
    assert body["uncovered"] == 0.0


@pytest.mark.asyncio
async def test_unlinking_a_bill_takes_back_only_the_payments_it_brought(
    client: AsyncClient, auth_headers: dict, session: AsyncSession,
    test_user: User, test_workspace: Workspace, checking: Account,
):
    asset = await _asset(session, test_user, test_workspace)
    other = await _asset(session, test_user, test_workspace, name="Planta")
    bill = await _bill(session, test_user, test_workspace, checking)
    brought = await _payment(session, test_user, test_workspace, checking, bill, _month(-1))
    elsewhere = await _payment(session, test_user, test_workspace, checking, bill, _month(0))
    elsewhere.asset_id = other.id
    await session.commit()

    body = (await _link(client, auth_headers, asset, bill)).json()
    # A payment linked by hand to another asset keeps that link.
    assert body["paid_in"] == 1500.0

    response = await client.delete(
        f"/api/assets/{asset.id}/recurring/{bill.id}", headers=auth_headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["paid_in"] == 0.0
    assert body["recurring"] == []
    assert body["remaining"] is None
    for tx in (brought, elsewhere):
        await session.refresh(tx)
    assert brought.asset_id is None
    assert elsewhere.asset_id == other.id


@pytest.mark.asyncio
async def test_a_bill_moves_from_one_asset_to_another_with_its_payments(
    client: AsyncClient, auth_headers: dict, session: AsyncSession,
    test_user: User, test_workspace: Workspace, checking: Account,
):
    first = await _asset(session, test_user, test_workspace)
    second = await _asset(session, test_user, test_workspace, name="Planta")
    bill = await _bill(session, test_user, test_workspace, checking)
    await _payment(session, test_user, test_workspace, checking, bill, _month(-1))
    await _link(client, auth_headers, first, bill)

    body = (await _link(client, auth_headers, second, bill)).json()
    assert body["paid_in"] == 1500.0
    first_body = (
        await client.get(f"/api/assets/{first.id}/contributions", headers=auth_headers)
    ).json()
    assert first_body["paid_in"] == 0.0
    assert first_body["recurring"] == []
    await session.refresh(first)
    assert first.contributed_amount is None


@pytest.mark.asyncio
async def test_refused_bill_links(
    client: AsyncClient, auth_headers: dict, viewer_auth_headers: dict, session: AsyncSession,
    test_user: User, test_workspace: Workspace, checking: Account,
):
    asset = await _asset(session, test_user, test_workspace)
    bill = await _bill(session, test_user, test_workspace, checking)

    assert (await _link(client, viewer_auth_headers, asset, bill)).status_code == 403
    response = await client.post(
        f"/api/assets/{asset.id}/recurring",
        json={"recurring_ids": [str(uuid.uuid4())]},
        headers=auth_headers,
    )
    assert response.status_code == 404

    market = await _asset(session, test_user, test_workspace, method="market_price", name="PETR4")
    assert (await _link(client, auth_headers, market, bill)).status_code == 422

    response = await client.delete(
        f"/api/assets/{asset.id}/recurring/{bill.id}", headers=auth_headers
    )
    assert response.status_code == 404
