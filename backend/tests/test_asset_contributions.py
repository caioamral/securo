"""Transactions linked to the asset they pay into (ADR 0090)."""

import uuid
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.asset import Asset
from app.models.asset_value import AssetValue
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.models.user import User
from app.models.workspace import Workspace
from app.services import asset_contribution_service, rule_service
from app.services.dashboard_service import get_summary


@pytest_asyncio.fixture
async def checking(session: AsyncSession, test_user: User, test_workspace: Workspace) -> Account:
    account = Account(
        id=uuid.uuid4(),
        user_id=test_user.id,
        workspace_id=test_workspace.id,
        name="Conta",
        type="checking",
        balance=Decimal("0"),
        currency="BRL",
    )
    session.add(account)
    await session.commit()
    return account


async def _asset(
    session: AsyncSession,
    user: User,
    workspace: Workspace,
    *,
    method: str = "contributions",
    purchase_price: Decimal | None = Decimal("10000.00"),
    purchase_date: date | None = None,
    type_: str = "consortium",
) -> Asset:
    asset = Asset(
        id=uuid.uuid4(),
        user_id=user.id,
        workspace_id=workspace.id,
        name="Consórcio",
        type=type_,
        currency="BRL",
        valuation_method=method,
        purchase_price=purchase_price,
        purchase_date=purchase_date or (app_today() - timedelta(days=90)),
        position=0,
    )
    session.add(asset)
    await session.commit()
    return asset


async def _tx(
    session: AsyncSession,
    user: User,
    workspace: Workspace,
    account: Account,
    amount: str,
    *,
    type_: str = "debit",
    days_ago: int = 10,
    description: str = "PARCELA CONSORCIO",
) -> Transaction:
    tx = Transaction(
        id=uuid.uuid4(),
        user_id=user.id,
        workspace_id=workspace.id,
        account_id=account.id,
        description=description,
        amount=Decimal(amount),
        currency="BRL",
        date=app_today() - timedelta(days=days_ago),
        type=type_,
        source="manual",
    )
    session.add(tx)
    await session.commit()
    return tx


@pytest.mark.asyncio
async def test_linking_counts_what_was_paid_in(
    client: AsyncClient, auth_headers: dict, session: AsyncSession,
    test_user: User, test_workspace: Workspace, checking: Account,
):
    asset = await _asset(session, test_user, test_workspace)
    first = await _tx(session, test_user, test_workspace, checking, "1500.00", days_ago=40)
    second = await _tx(session, test_user, test_workspace, checking, "1500.00", days_ago=10)

    response = await client.post(
        f"/api/assets/{asset.id}/contributions",
        json={"transaction_ids": [str(first.id), str(second.id)]},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["paid_in"] == 3000.0
    assert body["contributed_amount"] == 3000.0
    assert body["opening_amount"] == 10000.0
    assert body["total"] == 13000.0
    # Newest first.
    assert [item["transaction_id"] for item in body["items"]] == [str(second.id), str(first.id)]

    read = (await client.get(f"/api/assets/{asset.id}", headers=auth_headers)).json()
    assert read["contributed_amount"] == 3000.0
    assert read["current_value"] == 13000.0
    assert read["total_invested"] == 13000.0
    assert read["gain_loss"] == 0.0

    values = (
        await session.execute(
            select(AssetValue.date, AssetValue.amount)
            .where(AssetValue.asset_id == asset.id)
            .order_by(AssetValue.date)
        )
    ).all()
    assert [amount for _, amount in values] == [
        Decimal("10000.00"), Decimal("11500.00"), Decimal("13000.00")
    ]

    tx = (await client.get(f"/api/transactions/{first.id}", headers=auth_headers)).json()
    assert tx["asset_id"] == str(asset.id)


@pytest.mark.asyncio
async def test_a_linked_payment_is_not_an_expense(
    session: AsyncSession, test_user: User, test_workspace: Workspace, checking: Account,
):
    asset = await _asset(session, test_user, test_workspace)
    today = app_today()
    month = today.replace(day=1)
    paid = await _tx(session, test_user, test_workspace, checking, "800.00", days_ago=0)
    await _tx(
        session, test_user, test_workspace, checking, "50.00",
        days_ago=0, description="MERCADO",
    )

    before = await get_summary(session, test_workspace.id, test_user.id, month=month)
    await asset_contribution_service.link(session, test_workspace.id, asset, [paid.id])
    await session.commit()
    after = await get_summary(session, test_workspace.id, test_user.id, month=month)

    assert before.monthly_expenses - after.monthly_expenses == pytest.approx(800.0)


@pytest.mark.asyncio
async def test_unlinking_and_money_back(
    client: AsyncClient, auth_headers: dict, session: AsyncSession,
    test_user: User, test_workspace: Workspace, checking: Account,
):
    asset = await _asset(session, test_user, test_workspace, method="manual", purchase_price=None)
    paid = await _tx(session, test_user, test_workspace, checking, "60000.00", days_ago=60)
    back = await _tx(
        session, test_user, test_workspace, checking, "5000.00",
        type_="credit", days_ago=5, description="DISTRIBUICAO FUNDO",
    )
    body = (
        await client.post(
            f"/api/assets/{asset.id}/contributions",
            json={"transaction_ids": [str(paid.id), str(back.id)]},
            headers=auth_headers,
        )
    ).json()
    assert body["paid_in"] == 60000.0
    assert body["paid_back"] == 5000.0
    assert body["contributed_amount"] == 55000.0
    assert body["opening_amount"] is None

    response = await client.delete(
        f"/api/assets/{asset.id}/contributions/{back.id}", headers=auth_headers
    )
    assert response.status_code == 200
    assert response.json()["contributed_amount"] == 60000.0
    await session.refresh(back)
    assert back.asset_id is None


@pytest.mark.asyncio
async def test_manual_asset_gain_counts_the_contributions_as_cost(
    client: AsyncClient, auth_headers: dict, session: AsyncSession,
    test_user: User, test_workspace: Workspace, checking: Account,
):
    asset = await _asset(
        session, test_user, test_workspace, method="manual",
        purchase_price=Decimal("20000.00"), type_="investment",
    )
    session.add(
        AssetValue(
            asset_id=asset.id, workspace_id=test_workspace.id,
            amount=Decimal("90000"), date=app_today(), source="manual",
        )
    )
    await session.commit()
    paid = await _tx(session, test_user, test_workspace, checking, "60000.00", days_ago=30)
    await client.post(
        f"/api/assets/{asset.id}/contributions",
        json={"transaction_ids": [str(paid.id)]},
        headers=auth_headers,
    )
    read = (await client.get(f"/api/assets/{asset.id}", headers=auth_headers)).json()
    assert read["current_value"] == 90000.0
    assert read["total_invested"] == 80000.0
    assert read["gain_loss"] == 10000.0


@pytest.mark.asyncio
async def test_a_value_typed_by_hand_rebases_later_payments(
    client: AsyncClient, auth_headers: dict, session: AsyncSession,
    test_user: User, test_workspace: Workspace, checking: Account,
):
    asset = await _asset(session, test_user, test_workspace, purchase_price=Decimal("1000.00"))
    early = await _tx(session, test_user, test_workspace, checking, "100.00", days_ago=50)
    late = await _tx(session, test_user, test_workspace, checking, "100.00", days_ago=5)
    await client.post(
        f"/api/assets/{asset.id}/contributions",
        json={"transaction_ids": [str(early.id), str(late.id)]},
        headers=auth_headers,
    )
    response = await client.post(
        f"/api/assets/{asset.id}/values",
        json={"amount": "2000.00", "date": str(app_today() - timedelta(days=20))},
        headers=auth_headers,
    )
    assert response.status_code == 201, response.text
    read = (await client.get(f"/api/assets/{asset.id}", headers=auth_headers)).json()
    assert read["current_value"] == 2100.0


@pytest.mark.asyncio
async def test_editing_or_deleting_a_linked_row_recounts_the_asset(
    client: AsyncClient, auth_headers: dict, session: AsyncSession,
    test_user: User, test_workspace: Workspace, checking: Account,
):
    asset = await _asset(session, test_user, test_workspace)
    one = await _tx(session, test_user, test_workspace, checking, "500.00")
    two = await _tx(session, test_user, test_workspace, checking, "500.00", days_ago=3)
    await client.post(
        f"/api/assets/{asset.id}/contributions",
        json={"transaction_ids": [str(one.id), str(two.id)]},
        headers=auth_headers,
    )
    response = await client.patch(
        f"/api/transactions/{one.id}", json={"amount": "700.00"}, headers=auth_headers
    )
    assert response.status_code == 200, response.text
    read = (await client.get(f"/api/assets/{asset.id}", headers=auth_headers)).json()
    assert read["contributed_amount"] == 1200.0

    response = await client.delete(f"/api/transactions/{two.id}", headers=auth_headers)
    assert response.status_code == 204
    read = (await client.get(f"/api/assets/{asset.id}", headers=auth_headers)).json()
    assert read["contributed_amount"] == 700.0
    assert read["current_value"] == 10700.0


@pytest.mark.asyncio
async def test_refused_links(
    client: AsyncClient, auth_headers: dict, viewer_auth_headers: dict, session: AsyncSession,
    test_user: User, test_workspace: Workspace, checking: Account,
):
    asset = await _asset(session, test_user, test_workspace)
    tx = await _tx(session, test_user, test_workspace, checking, "100.00")

    response = await client.post(
        f"/api/assets/{asset.id}/contributions",
        json={"transaction_ids": [str(tx.id)]},
        headers=viewer_auth_headers,
    )
    assert response.status_code == 403

    response = await client.post(
        f"/api/assets/{asset.id}/contributions",
        json={"transaction_ids": [str(uuid.uuid4())]},
        headers=auth_headers,
    )
    assert response.status_code == 404

    market = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="PETR4", type="investment", currency="BRL",
        valuation_method="market_price", ticker="PETR4.SA", position=1,
    )
    session.add(market)
    await session.commit()
    response = await client.post(
        f"/api/assets/{market.id}/contributions",
        json={"transaction_ids": [str(tx.id)]},
        headers=auth_headers,
    )
    assert response.status_code == 422

    tx.transfer_pair_id = uuid.uuid4()
    await session.commit()
    response = await client.post(
        f"/api/assets/{asset.id}/contributions",
        json={"transaction_ids": [str(tx.id)]},
        headers=auth_headers,
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_a_rule_links_existing_rows(
    client: AsyncClient, auth_headers: dict, session: AsyncSession,
    test_user: User, test_workspace: Workspace, checking: Account,
):
    asset = await _asset(session, test_user, test_workspace)
    other = await _asset(session, test_user, test_workspace, type_="pre_construction")
    matching = await _tx(session, test_user, test_workspace, checking, "900.00")
    by_hand = await _tx(session, test_user, test_workspace, checking, "900.00", days_ago=3)
    await asset_contribution_service.link(session, test_workspace.id, other, [by_hand.id])
    await session.commit()
    await _tx(session, test_user, test_workspace, checking, "30.00", description="PADARIA")

    response = await client.post(
        "/api/rules",
        json={
            "name": "Consórcio",
            "conditions_op": "and",
            "conditions": [{"field": "description", "op": "contains", "value": "CONSORCIO"}],
            "actions": [{"op": "link_asset", "value": str(asset.id)}],
            "apply_to_existing": True,
        },
        headers=auth_headers,
    )
    assert response.status_code in (200, 201), response.text

    await session.refresh(matching)
    await session.refresh(by_hand)
    assert matching.asset_id == asset.id
    # A link made by hand stays where it was put.
    assert by_hand.asset_id == other.id
    read = (await client.get(f"/api/assets/{asset.id}", headers=auth_headers)).json()
    assert read["contributed_amount"] == 900.0


@pytest.mark.asyncio
async def test_a_rule_cannot_name_a_market_asset_or_another_workspace(
    session: AsyncSession, test_user: User, test_workspace: Workspace,
):
    market = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="VALE3", type="investment", currency="BRL",
        valuation_method="market_price", ticker="VALE3.SA", position=0,
    )
    session.add(market)
    await session.commit()
    for value in (str(market.id), str(uuid.uuid4())):
        with pytest.raises(ValueError):
            await rule_service.validate_rule_definition(
                session, test_workspace.id, [], [{"op": "link_asset", "value": value}]
            )


@pytest.mark.asyncio
async def test_a_row_a_rule_links_while_written_is_recounted_after_commit(
    session: AsyncSession, test_user: User, test_workspace: Workspace, checking: Account,
):
    asset = await _asset(session, test_user, test_workspace)
    session.add(
        Rule(
            user_id=test_user.id,
            workspace_id=test_workspace.id,
            name="Consórcio",
            conditions_op="and",
            conditions=[{"field": "description", "op": "contains", "value": "CONSORCIO"}],
            actions=[{"op": "link_asset", "value": str(asset.id)}],
            priority=1,
            is_active=True,
        )
    )
    await session.commit()

    tx = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        account_id=checking.id, description="BOLETO CONSORCIO 12/80",
        amount=Decimal("1500.00"), currency="BRL", date=app_today(),
        type="debit", source="sync",
    )
    await rule_service.apply_rules_to_transaction(session, test_user.id, tx)
    assert tx.asset_id == asset.id
    session.add(tx)
    with patch("app.tasks.asset_tasks.refresh_asset_contributions.delay") as delay:
        await session.commit()
    delay.assert_called_once_with(str(test_workspace.id), [str(asset.id)])

    # What the task runs.
    await asset_contribution_service.refresh_assets(session, test_workspace.id, {asset.id})
    await session.commit()
    await session.refresh(asset)
    assert asset.contributed_amount == Decimal("1500.00")


@pytest.mark.asyncio
async def test_linked_payments_are_invested_money_not_gain(
    client: AsyncClient, auth_headers: dict, session: AsyncSession,
    test_user: User, test_workspace: Workspace, checking: Account,
):
    """The Assets chart's invested line counts each linked payment on its day."""
    by_payments = await _asset(session, test_user, test_workspace)
    typed = await _asset(
        session, test_user, test_workspace, method="manual", type_="investment",
        purchase_date=app_today() - timedelta(days=60),
    )
    session.add(AssetValue(
        asset_id=typed.id, workspace_id=test_workspace.id, amount=Decimal("10000.00"),
        date=app_today() - timedelta(days=60), source="manual",
    ))
    await session.commit()
    early = await _tx(session, test_user, test_workspace, checking, "500.00", days_ago=80)
    paid = await _tx(session, test_user, test_workspace, checking, "1500.00", days_ago=40)
    later = await _tx(session, test_user, test_workspace, checking, "2000.00", days_ago=20)
    for asset, rows in ((by_payments, [paid]), (typed, [early, later])):
        response = await client.post(
            f"/api/assets/{asset.id}/contributions",
            json={"transaction_ids": [str(tx.id) for tx in rows]},
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text

    points = (await client.get("/api/assets/portfolio-invested", headers=auth_headers)).json()
    by_day = {point["date"]: point["amount"] for point in points}
    day = lambda n: (app_today() - timedelta(days=n)).isoformat()  # noqa: E731
    # 10000 paid before the links; the manual holding's own first value and
    # the payment made before it, both on the day it first shows.
    assert by_day[day(90)] == 10000.0
    assert by_day[day(60)] == 20500.0
    assert by_day[day(40)] == 22000.0
    assert by_day[day(20)] == 24000.0
    assert points[-1]["amount"] == 24000.0
