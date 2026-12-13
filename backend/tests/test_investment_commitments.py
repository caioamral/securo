"""What the assets being paid off ask for, month by month, against the liquid
reserve (ADR 0134)."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.asset import Asset
from app.models.asset_value import AssetValue
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.user import User
from app.services import asset_contribution_service
from app.services.investment_commitment_service import build_commitments

pytestmark = pytest.mark.asyncio

TODAY = date(2026, 3, 15)


def _asset(user: User, workspace, name: str, value: str, *, type: str = "investment", **fields) -> Asset:
    asset = Asset(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name=name, type=type,
        currency="BRL", valuation_method="manual", position=0, **fields,
    )
    asset.values = [
        AssetValue(asset_id=asset.id, workspace_id=workspace.id, amount=Decimal(value), date=date(2026, 1, 1), source="manual")
    ]
    return asset


def _bill(user: User, workspace, account: Account, asset: Asset, amount: str, *, start: date,
          next_: date, end: date | None, active: bool = True) -> RecurringTransaction:
    return RecurringTransaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=account.id,
        description=f"PARCELA {asset.name}", amount=Decimal(amount), currency="BRL", type="debit",
        frequency="monthly", day_of_month=start.day, start_date=start, end_date=end,
        next_occurrence=next_, is_active=active, auto_generate=False, asset_id=asset.id,
    )


async def _world(session: AsyncSession, user: User, workspace) -> dict[str, Asset]:
    account = Account(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name="Conta",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    lote = _asset(user, workspace, "Lote na planta", "5000", type="pre_construction",
                  purchase_price=Decimal("5000"), committed_amount=Decimal("30000"))
    consorcio = _asset(user, workspace, "Consórcio", "3000", type="consortium")
    quitado = _asset(user, workspace, "Fundo quitado", "1000", type="consortium")
    vendido = _asset(user, workspace, "Terreno vendido", "1", type="real_estate", sell_date=date(2026, 2, 1))
    session.add_all(
        [
            account, lote, consorcio, quitado, vendido,
            _asset(user, workspace, "BBAS3", "1000"),
            Transaction(
                id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=account.id,
                description="Opening balance", amount=Decimal("10000"), amount_primary=Decimal("10000"),
                currency="BRL", date=date(2026, 1, 2), effective_date=date(2026, 1, 2),
                type="credit", source="manual", status="posted",
            ),
            # 12 payments left, April 2026 to March 2027.
            _bill(user, workspace, account, lote, "1500", start=date(2025, 10, 10),
                  next_=date(2026, 4, 10), end=date(2027, 3, 10)),
            # No end date: every month of the range, from this one.
            _bill(user, workspace, account, consorcio, "1000", start=date(2025, 1, 20),
                  next_=date(2026, 3, 20), end=None),
            _bill(user, workspace, account, quitado, "700", start=date(2025, 1, 5),
                  next_=date(2026, 3, 5), end=None, active=False),
            _bill(user, workspace, account, vendido, "900", start=date(2025, 1, 5),
                  next_=date(2026, 3, 5), end=None),
        ]
    )
    await session.commit()
    return {"lote": lote, "consorcio": consorcio}


async def test_commitments_month_by_month_against_the_reserve(
    session: AsyncSession, test_user: User, test_workspace
):
    assets = await _world(session, test_user, test_workspace)
    result = await build_commitments(session, test_workspace.id, "BRL", 12, today=TODAY)

    assert result.start_date == date(2026, 3, 1)
    assert result.end_date == date(2027, 2, 28)
    amounts = [item.amount for item in result.items]
    assert len(amounts) == 12
    assert amounts[0] == Decimal("1000.00")  # March: the consortium alone
    assert set(amounts[1:]) == {Decimal("2500.00")}
    assert result.total_in_horizon == Decimal("1000") + 11 * Decimal("2500")

    # 10 000 in the account and the stock, liquid; the property is not.
    assert result.reserve.cash == Decimal("10000.00")
    assert result.reserve.liquid_holdings == Decimal("1000.00")
    assert result.reserve.total == Decimal("11000.00")
    # Cumulative: 1000, 3500, 6000, 8500, 11000 (July, not past it), 13500.
    assert result.exceeds_reserve_month == date(2026, 8, 1)

    by_name = {item.name: item for item in result.assets}
    assert set(by_name) == {"Lote na planta", "Consórcio"}  # an ended bill and a sold asset are out
    lote = by_name["Lote na planta"]
    assert lote.asset_id == assets["lote"].id
    assert lote.in_horizon == Decimal("16500.00")
    assert lote.remaining == Decimal("18000.00")
    assert lote.last_date == date(2027, 3, 10)
    assert lote.next_amount == Decimal("1500.00")
    # 30 000 contracted - 5 000 paid - 18 000 the bill still pays.
    assert lote.uncovered == Decimal("7000.00")
    assert lote.asset_class == "in_payment"
    consorcio = by_name["Consórcio"]
    assert consorcio.open_ended is True
    assert consorcio.remaining is None
    assert consorcio.uncovered is None
    assert consorcio.in_horizon == Decimal("12000.00")


async def test_a_reserve_that_covers_the_range(session: AsyncSession, test_user: User, test_workspace):
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Conta",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    fundo = _asset(test_user, test_workspace, "Fundo", "100", type="consortium")
    session.add_all(
        [
            account, fundo,
            Transaction(
                id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
                description="Opening balance", amount=Decimal("50000"), amount_primary=Decimal("50000"),
                currency="BRL", date=date(2026, 1, 2), effective_date=date(2026, 1, 2),
                type="credit", source="manual", status="posted",
            ),
            _bill(test_user, test_workspace, account, fundo, "100", start=date(2026, 1, 10),
                  next_=date(2026, 4, 10), end=date(2026, 6, 10)),
        ]
    )
    await session.commit()
    result = await build_commitments(session, test_workspace.id, "BRL", 24, today=TODAY)
    assert len(result.items) == 24
    assert result.total_in_horizon == Decimal("300.00")
    assert result.exceeds_reserve_month is None


async def test_bill_dates_keeps_what_schedule_reads():
    """Without `until`, an open-ended bill gives its next date only, as before."""
    bill = RecurringTransaction(
        start_date=date(2025, 1, 20), next_occurrence=date(2026, 3, 20), end_date=None,
        frequency="monthly", day_of_month=20, is_active=True, weekend_adjustment="none",
    )
    assert asset_contribution_service.bill_dates(bill) == [date(2026, 3, 20)]
    assert asset_contribution_service.bill_dates(bill, until=date(2026, 5, 31)) == [
        date(2026, 3, 20), date(2026, 4, 20), date(2026, 5, 20)
    ]


async def test_commitments_route(client: AsyncClient, auth_headers: dict):
    response = await client.get("/api/assets/analysis/commitments", headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["months"] == 36
    assert len(body["items"]) == 36
    assert body["assets"] == []
    assert (await client.get("/api/assets/analysis/commitments?months=7", headers=auth_headers)).status_code == 422
