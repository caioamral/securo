"""Each illiquid asset's return over the time it was held, against the CDI and
the IPCA bought with the same money (ADR 0143)."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.asset import Asset
from app.models.asset_income import AssetIncome
from app.models.asset_value import AssetValue
from app.models.transaction import Transaction
from app.providers.benchmark import BenchmarkHistoryPoint
from app.services import asset_contribution_service
from app.services.illiquid_return_service import (
    CdiIndex,
    IpcaIndex,
    annualized,
    build_illiquid_returns,
    shadow_value,
)

pytestmark = pytest.mark.asyncio

TODAY = date(2026, 1, 1)


class FakeCdi:
    def __init__(self, points: list[tuple[date, float]]) -> None:
        self.points = [BenchmarkHistoryPoint(day, value, "BRL") for day, value in points]
        self.asked: list[tuple[date, date]] = []

    async def history(self, provider_name, symbol, start_date, end_date):
        self.asked.append((start_date, end_date))
        return self.points


def _no_ipca():
    async def ipca(_start, _end):
        return {}

    return ipca


def _asset(test_user, test_workspace, name: str, type: str, **fields) -> Asset:
    values = fields.pop("values", [])
    asset = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name=name, type=type,
        currency="BRL", valuation_method=fields.pop("valuation_method", "manual"), position=0, **fields,
    )
    asset.values = [
        AssetValue(asset_id=asset.id, workspace_id=test_workspace.id, amount=Decimal(amount), date=day, source="manual")
        for day, amount in values
    ]
    return asset


async def _read(session, test_workspace, *, cdi=None, ipca=None):
    return await build_illiquid_returns(
        session, test_workspace.id, "BRL", today=TODAY, provider=cdi or FakeCdi([]), ipca=ipca or _no_ipca()
    )


async def test_annualized_and_the_indices():
    assert annualized(21.0, 730) == pytest.approx(10.0, abs=0.02)
    assert annualized(None, 100) is None
    assert annualized(5.0, 0) is None
    cdi = CdiIndex([(date(2025, 1, 1), 100.0), (date(2025, 7, 1), 105.0), (date(2026, 1, 1), 110.0)])
    # Read on or before a day; a day before the first point reads the first.
    assert cdi.growth(date(2025, 1, 1), date(2026, 1, 1)) == pytest.approx(1.10)
    assert cdi.growth(date(2025, 8, 15), date(2026, 1, 1)) == pytest.approx(110 / 105)
    assert cdi.growth(date(2024, 6, 1), date(2025, 7, 1)) == pytest.approx(1.05)
    ipca = IpcaIndex({date(2025, 1, 1): Decimal("1.0"), date(2025, 2, 1): Decimal("2.0")})
    assert ipca.growth(date(2025, 1, 1), date(2025, 3, 1)) == pytest.approx(1.01 * 1.02)
    # Half of January (16 of 31 days), and February not published: flat.
    assert ipca.growth(date(2025, 1, 16), date(2025, 2, 1)) == pytest.approx(1.01 ** (16 / 31))
    assert ipca.growth(date(2025, 3, 1), date(2025, 6, 1)) == 1.0
    # Every amount in buys the index on its day, every amount back sells it.
    flows = [(date(2025, 1, 1), 1000.0), (date(2025, 7, 1), 500.0), (date(2025, 8, 15), -210.0)]
    assert shadow_value(flows, date(2026, 1, 1), cdi.growth) == pytest.approx(1100 + 500 * 110 / 105 - 210 * 110 / 105)


async def test_a_property_against_the_same_money_in_the_cdi_and_the_ipca(session: AsyncSession, test_user, test_workspace):
    session.add(_asset(
        test_user, test_workspace, "Geminado", "real_estate",
        purchase_date=date(2024, 1, 1), purchase_price=Decimal("100000"),
        values=[(date(2024, 1, 1), "100000"), (date(2025, 6, 1), "121000")],
    ))
    await session.commit()
    cdi = FakeCdi([(date(2024, 1, 1), 1.0), (date(2026, 1, 1), 1.2)])

    async def ipca(start, end):
        assert start == date(2024, 1, 1)
        return {date(2024, 1, 1): Decimal("1.0")}

    result = await _read(session, test_workspace, cdi=cdi, ipca=ipca)
    assert result.cdi_available and result.ipca_available
    (item,) = result.items
    assert item.status == "unrealized"
    assert item.start_date == date(2024, 1, 1) and item.end_date == TODAY
    assert item.paid_in == Decimal("100000.00") and item.received == Decimal("0.00")
    assert item.value == Decimal("121000.00") and item.result == Decimal("21000.00")
    assert item.valued_on == date(2025, 6, 1)
    assert item.return_total == pytest.approx(21.0)
    assert item.return_annual == pytest.approx(annualized(21.0, 731), abs=0.01)
    assert item.cdi.value == Decimal("120000.00")
    assert item.cdi.return_total == pytest.approx(20.0)
    assert item.ipca.value == Decimal("101000.00")
    assert cdi.asked == [(date(2024, 1, 1), TODAY)]


async def test_an_asset_valued_at_what_was_paid_returns_zero_until_money_comes_back(
    session: AsyncSession, test_user, test_workspace
):
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Conta",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    asset = _asset(
        test_user, test_workspace, "Consórcio Cota 1", "consortium", valuation_method="contributions",
        purchase_date=date(2025, 1, 1), purchase_price=Decimal("1000"), committed_amount=Decimal("10000"),
    )
    session.add_all([account, asset])
    await session.flush()
    session.add(Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
        description="PARCELA", amount=Decimal("500"), currency="BRL", date=date(2025, 7, 1),
        effective_date=date(2025, 7, 1), type="debit", source="manual", status="posted", asset_id=asset.id,
    ))
    # An installment dated ahead is in neither the value nor the money yet.
    session.add(Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
        description="PARCELA", amount=Decimal("500"), currency="BRL", date=date(2099, 2, 1),
        effective_date=date(2099, 2, 1), type="debit", source="manual", status="pending", asset_id=asset.id,
    ))
    await session.flush()
    await asset_contribution_service.refresh(session, asset)
    await session.commit()
    cdi = FakeCdi([(date(2025, 1, 1), 100.0), (date(2025, 7, 1), 105.0), (date(2026, 1, 1), 110.0)])

    (item,) = (await _read(session, test_workspace, cdi=cdi)).items
    assert item.status == "unrealized"
    assert item.paid_in == Decimal("1500.00") and item.value == Decimal("1500.00")
    assert item.result == Decimal("0.00")
    assert item.return_total == pytest.approx(0.0, abs=1e-6)
    assert item.valued_on is None
    assert item.committed_amount == Decimal("10000")
    assert float(item.cdi.value) == pytest.approx(1100 + 500 * 110 / 105, abs=0.01)
    assert item.cdi.return_annual > 0
    # The IPCA could not be read: no comparison, the CDI's stands.
    assert item.ipca is None


async def test_a_payout_makes_it_partial_and_a_sale_realized(session: AsyncSession, test_user, test_workspace):
    fund = _asset(
        test_user, test_workspace, "Fundo de startups", "fund", valuation_method="contributions",
        purchase_date=date(2025, 1, 1), purchase_price=Decimal("1000"),
    )
    sold = _asset(
        test_user, test_workspace, "Lote vendido", "real_estate", is_archived=True,
        purchase_date=date(2024, 7, 1), purchase_price=Decimal("100000"),
        sell_date=date(2025, 7, 1), sell_price=Decimal("130000"),
        values=[(date(2024, 7, 1), "100000")],
    )
    archived = _asset(
        test_user, test_workspace, "Arquivado sem venda", "real_estate", is_archived=True,
        purchase_date=date(2024, 7, 1), purchase_price=Decimal("1"), values=[(date(2024, 7, 1), "1")],
    )
    session.add_all([fund, sold, archived])
    await session.flush()
    await asset_contribution_service.refresh(session, fund)
    session.add(AssetIncome(
        workspace_id=test_workspace.id, asset_id=fund.id, kind="income", amount=Decimal("300"),
        currency="BRL", date=date(2025, 7, 1), source="manual",
    ))
    await session.commit()

    result = await _read(session, test_workspace)
    assert not result.cdi_available
    by_name = {item.name: item for item in result.items}
    assert set(by_name) == {"Fundo de startups", "Lote vendido"}
    # The sold one comes first.
    assert result.items[0].name == "Lote vendido"

    partial = by_name["Fundo de startups"]
    assert partial.status == "partial"
    assert partial.received == Decimal("300.00") and partial.payouts == 1
    assert partial.result == Decimal("300.00")
    assert partial.return_total > 0
    assert partial.cdi is None

    realized = by_name["Lote vendido"]
    assert realized.status == "realized"
    assert realized.end_date == date(2025, 7, 1)
    assert realized.value == Decimal("130000.00") and realized.result == Decimal("30000.00")
    assert realized.return_annual == pytest.approx(30.0, abs=0.1)
    assert realized.valued_on is None


async def test_vehicles_pensions_and_priced_holdings_are_not_read(session: AsyncSession, test_user, test_workspace):
    session.add_all([
        _asset(test_user, test_workspace, "Carro", "vehicle", purchase_date=date(2024, 1, 1),
               purchase_price=Decimal("50000"), values=[(date(2024, 1, 1), "45000")]),
        _asset(test_user, test_workspace, "PGBL", "investment", asset_class="pension",
               values=[(date(2024, 1, 1), "1000")]),
        _asset(test_user, test_workspace, "BBAS3", "stock", values=[(date(2024, 1, 1), "1000")]),
    ])
    await session.commit()
    assert (await _read(session, test_workspace)).items == []


async def test_the_route(client: AsyncClient, auth_headers, session: AsyncSession, test_user, test_workspace):
    session.add(_asset(
        test_user, test_workspace, "Apartamento", "real_estate", purchase_date=date(2024, 1, 1),
        purchase_price=Decimal("100000"), values=[(date(2024, 1, 1), "110000")],
    ))
    await session.commit()
    response = await client.get("/api/assets/analysis/illiquid-returns", headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["currency"] == test_workspace.default_currency
    (item,) = body["items"]
    assert item["name"] == "Apartamento"
    assert item["status"] == "unrealized"
    assert item["cdi"] is None and item["ipca"] is None
