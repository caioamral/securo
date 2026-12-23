"""The portfolio's Analysis tab: allocation by class and liquidity, and the
return month by month against the CDI (ADR 0133)."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.asset import Asset
from app.models.asset_transaction import AssetTransaction
from app.models.asset_value import AssetValue
from app.models.transaction import Transaction
from app.models.user import User
from app.providers.benchmark import DI_B3_SYMBOL, BenchmarkHistoryPoint
from app.services import portfolio_analysis_service
from app.services.portfolio_analysis_service import (
    _compound,
    _month_return,
    _month_starts,
    build_allocation,
    ReturnScope,
    build_monthly_returns,
)

pytestmark = pytest.mark.asyncio

TODAY = date(2026, 3, 15)


class FakeCdi:
    def __init__(self, points: list[BenchmarkHistoryPoint]) -> None:
        self.points = points
        self.symbols: list[str] = []

    async def history(self, provider_name, symbol, start_date, end_date):
        self.symbols.append(symbol)
        return self.points


def _asset(user: User, workspace, name: str, value: str, *, type: str = "investment", **fields) -> Asset:
    asset = Asset(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name=name, type=type,
        currency=fields.pop("currency", "BRL"), valuation_method="manual", position=0, **fields,
    )
    asset.values = [
        AssetValue(asset_id=asset.id, workspace_id=workspace.id, amount=Decimal(value), date=date(2026, 1, 1), source="manual")
    ]
    return asset


async def _world(session: AsyncSession, user: User, workspace) -> None:
    account_id = uuid.uuid4()
    session.add_all(
        [
            _asset(user, workspace, "Tesouro IPCA+ 2029 (NTNB Princ)", "3000"),
            _asset(user, workspace, "CDB X", "2000", indexer="cdi", indexer_pct=Decimal("110"),
                   maturity_date=date(2028, 1, 1)),
            _asset(user, workspace, "BBAS3", "1000"),
            _asset(user, workspace, "CDB - MERCADO CREDITO", "500"),
            _asset(user, workspace, "Apartamento", "400000", type="real_estate"),
            _asset(user, workspace, "Lote na planta", "60000", type="pre_construction"),
            _asset(user, workspace, "US fund", "100", currency="XYZ"),
            Account(
                id=account_id, user_id=user.id, workspace_id=workspace.id, name="Conta",
                type="checking", balance=Decimal("0"), currency="BRL",
            ),
            Transaction(
                id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=account_id,
                description="Opening balance", amount=Decimal("3500"), amount_primary=Decimal("3500"),
                currency="BRL", date=date(2026, 1, 2), effective_date=date(2026, 1, 2),
                type="credit", source="manual", status="posted",
            ),
        ]
    )
    await session.commit()


async def test_allocation_by_class_and_liquidity(session: AsyncSession, test_user: User, test_workspace):
    await _world(session, test_user, test_workspace)
    result = await build_allocation(session, test_workspace.id, "BRL", today=TODAY)

    portfolio = {s.key: s for s in result.portfolio.by_class}
    assert result.portfolio.total == Decimal("6500.00")
    assert portfolio["rf_inflation"].value == Decimal("3000.00")
    assert portfolio["rf_inflation"].share == pytest.approx(46.15)
    assert portfolio["rf_pos"].value == Decimal("2000.00")
    assert portfolio["stocks_br"].value == Decimal("1000.00")
    assert portfolio["other"].value == Decimal("500.00")
    assert "real_estate" not in portfolio and "in_payment" not in portfolio
    liquidity = {s.key: s.value for s in result.portfolio.by_liquidity}
    assert liquidity == {"liquid": Decimal("4500.00"), "until_maturity": Decimal("2000.00")}
    assert result.unclassified_count == 1

    wealth = {s.key: s.value for s in result.wealth.by_class}
    assert result.cash == Decimal("3500.00")
    assert wealth["cash"] == Decimal("3500.00")
    assert wealth["real_estate"] == Decimal("400000.00")
    assert wealth["in_payment"] == Decimal("60000.00")
    assert result.wealth.total == Decimal("470000.00")
    wealth_liquidity = {s.key: s.value for s in result.wealth.by_liquidity}
    assert wealth_liquidity["illiquid"] == Decimal("460000.00")
    assert wealth_liquidity["liquid"] == Decimal("8000.00")
    assert sum(s.share for s in result.wealth.by_class) == pytest.approx(100, abs=0.05)

    # A currency with no rate is listed apart, never counted 1:1.
    assert [h.name for h in result.unpriced] == ["US fund"]


async def test_month_helpers():
    assert _month_starts(date(2026, 3, 15), 3) == [date(2026, 1, 1), date(2026, 2, 1), date(2026, 3, 1)]
    assert _month_starts(date(2026, 1, 10), 2) == [date(2025, 12, 1), date(2026, 1, 1)]
    series = [(date(2026, 1, 10), 0.0), (date(2026, 1, 31), 1.0), (date(2026, 2, 28), 3.02)]
    assert _month_return(series, date(2026, 1, 1), date(2026, 1, 31)) == pytest.approx(1.0)
    assert _month_return(series, date(2026, 2, 1), date(2026, 2, 28)) == pytest.approx(2.0)
    assert _month_return(series, date(2025, 12, 1), date(2025, 12, 31)) is None
    assert _compound([1.0, 2.0]) == pytest.approx(3.02)
    assert _compound([]) is None


async def test_monthly_returns_against_the_cdi(session: AsyncSession, test_user: User, test_workspace):
    fund = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Fundo X", type="fund",
        currency="BRL", valuation_method="manual", position=0,
        purchase_date=date(2026, 1, 1), purchase_price=Decimal("1000"),
    )
    house = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Casa", type="real_estate",
        currency="BRL", valuation_method="manual", position=0,
    )
    session.add_all([fund, house])
    await session.flush()
    for when, amount in [(date(2026, 1, 1), "1000"), (date(2026, 1, 31), "1010"), (date(2026, 2, 28), "1030.20")]:
        session.add(AssetValue(asset_id=fund.id, workspace_id=test_workspace.id, amount=Decimal(amount), date=when, source="manual"))
    # The house doubling must not reach the portfolio's return.
    for when, amount in [(date(2026, 1, 1), "100000"), (date(2026, 2, 28), "200000")]:
        session.add(AssetValue(asset_id=house.id, workspace_id=test_workspace.id, amount=Decimal(amount), date=when, source="manual"))
    await session.commit()
    cdi = FakeCdi(
        [
            BenchmarkHistoryPoint(date(2025, 12, 31), 100.0),
            BenchmarkHistoryPoint(date(2026, 1, 31), 100.8),
            BenchmarkHistoryPoint(date(2026, 2, 28), 101.6064),
            BenchmarkHistoryPoint(date(2026, 3, 15), 101.6064),
        ]
    )

    result = await build_monthly_returns(
        session, test_workspace.id, test_user.id, "BRL", 12, today=TODAY, provider=cdi
    )

    assert cdi.symbols and cdi.symbols[0] == DI_B3_SYMBOL
    assert result.holdings_count == 1
    assert len(result.items) == 12
    assert result.items[0].month == date(2025, 4, 1)
    by_month = {item.month: item for item in result.items}
    assert by_month[date(2025, 12, 1)].portfolio is None
    jan, feb, mar = by_month[date(2026, 1, 1)], by_month[date(2026, 2, 1)], by_month[date(2026, 3, 1)]
    assert jan.portfolio == pytest.approx(1.0, abs=0.01)
    assert feb.portfolio == pytest.approx(2.0, abs=0.01)
    assert feb.cdi == pytest.approx(0.8, abs=0.01)
    assert feb.excess == pytest.approx(1.2, abs=0.02)
    assert mar.partial and not feb.partial
    assert result.cdi_available
    assert result.months_above_cdi >= 2
    assert result.portfolio_return == pytest.approx(3.02, abs=0.02)
    assert result.pct_of_cdi is not None and result.pct_of_cdi > 100
    # The stubbed IPCA is empty: nothing to compare with inflation.
    assert not result.ipca_available and all(item.ipca is None for item in result.items)


async def test_monthly_returns_against_the_ipca(session: AsyncSession, test_user: User, test_workspace):
    """The IPCA of each published month, the difference, and the return above
    inflation over the months both were measured (ADR 0142)."""
    fund = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Fundo X", type="fund",
        currency="BRL", valuation_method="manual", position=0,
        purchase_date=date(2026, 1, 1), purchase_price=Decimal("1000"),
    )
    session.add(fund)
    await session.flush()
    for when, value in ((date(2026, 1, 1), "1000"), (date(2026, 1, 31), "1010"), (date(2026, 2, 28), "1030.20")):
        session.add(AssetValue(asset_id=fund.id, workspace_id=test_workspace.id, amount=Decimal(value), date=when, source="manual"))
    await session.commit()
    asked: list[tuple[date, date]] = []

    async def ipca(start: date, end: date) -> dict[date, Decimal]:
        asked.append((start, end))
        # March is not published yet.
        return {date(2026, 1, 1): Decimal("0.5"), date(2026, 2, 1): Decimal("1.0")}

    result = await build_monthly_returns(
        session, test_workspace.id, test_user.id, "BRL", 12, today=TODAY, provider=FakeCdi([]), ipca=ipca
    )
    assert asked == [(date(2025, 4, 1), TODAY)]
    by_month = {item.month: item for item in result.items}
    jan, feb, mar = by_month[date(2026, 1, 1)], by_month[date(2026, 2, 1)], by_month[date(2026, 3, 1)]
    assert jan.ipca == 0.5 and jan.ipca_excess == pytest.approx(0.5, abs=0.01)
    assert feb.ipca == 1.0 and feb.ipca_excess == pytest.approx(1.0, abs=0.01)
    assert mar.ipca is None and mar.ipca_excess is None
    assert result.ipca_available
    assert result.months_compared_ipca == 2 and result.months_above_ipca == 2
    assert result.ipca_return == pytest.approx(1.505, abs=0.001)
    # (1.0302 / 1.01505) − 1
    assert result.real_return == pytest.approx(1.4925, abs=0.01)


async def test_months_before_the_first_reported_value_are_not_measured(
    session: AsyncSession, test_user: User, test_workspace
):
    """A bond bought years ago whose bank connection only started reporting it
    this month: before that the app knows only the purchase price, so those
    months would read 0% and the years of gain would land on the first sync
    (ADR 0144). The months before are not measured; the first is measured from
    that day, against the CDI of the same days and not the month's IPCA."""
    bond = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Tesouro Prefixado 2027 (LTN)", type="investment", currency="BRL",
        valuation_method="manual", position=0, source="pluggy",
        external_metadata={"type": "FIXED_INCOME", "subtype": "TREASURY"},
        purchase_date=date(2024, 11, 28), purchase_price=Decimal("1000"),
    )
    session.add(bond)
    await session.flush()
    for when, value in ((date(2024, 11, 28), "1000"), (date(2026, 3, 5), "1300"), (date(2026, 3, 13), "1306.50")):
        session.add(AssetValue(asset_id=bond.id, workspace_id=test_workspace.id, amount=Decimal(value), date=when, source="sync"))
    await session.commit()
    cdi = FakeCdi(
        [
            BenchmarkHistoryPoint(date(2026, 2, 28), 100.0),
            BenchmarkHistoryPoint(date(2026, 3, 4), 100.2),
            BenchmarkHistoryPoint(date(2026, 3, 13), 100.6008),
        ]
    )

    async def ipca(start: date, end: date) -> dict[date, Decimal]:
        return {date(2026, 2, 1): Decimal("0.5"), date(2026, 3, 1): Decimal("0.4")}

    result = await build_monthly_returns(
        session, test_workspace.id, test_user.id, "BRL", 12, today=TODAY, provider=cdi, ipca=ipca
    )

    assert result.observed_from == date(2026, 3, 5)
    by_month = {item.month: item for item in result.items}
    assert all(item.portfolio is None for month, item in by_month.items() if month < date(2026, 3, 1))
    mar = by_month[date(2026, 3, 1)]
    # 1300 → 1306.50, not 1000 → 1306.50.
    assert mar.portfolio == pytest.approx(0.5, abs=0.01)
    assert mar.measured_from == date(2026, 3, 5) and mar.partial
    # The CDI from the 4th's close (the day before) to the 13th.
    assert mar.cdi == pytest.approx(0.4, abs=0.01)
    assert mar.ipca == 0.4 and mar.ipca_excess is None
    assert result.months_compared_ipca == 0 and result.real_return is None
    assert result.portfolio_return == pytest.approx(0.5, abs=0.01)
    assert result.months_compared == 1


async def _late_bond_world(session: AsyncSession, user: User, workspace) -> dict[str, Asset]:
    """A fund valued since January, a bond bought in 2024 and first valued on
    16 February, and a stock bought and sold that nobody ever valued."""

    def synced(name: str, bought: date, price: str, **fields) -> Asset:
        return Asset(
            id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name=name, type="investment",
            currency="BRL", valuation_method="manual", position=0, source="pluggy",
            external_metadata={"type": "FIXED_INCOME"}, purchase_date=bought, purchase_price=Decimal(price), **fields,
        )

    fund = synced("CDB Alfa", date(2025, 12, 30), "1000")
    bond = synced("Debenture Beta", date(2024, 2, 1), "3000")
    sold = Asset(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name="Gama", type="stock", currency="BRL",
        valuation_method="market_price", ticker="GAMA3", position=0, sell_date=date(2026, 1, 31),
    )
    session.add_all([fund, bond, sold])
    await session.flush()
    for asset, when, value in (
        (fund, date(2025, 12, 31), "1000"), (fund, date(2026, 1, 31), "1010"),
        (fund, date(2026, 2, 15), "1010"), (fund, date(2026, 2, 28), "1020.10"), (fund, date(2026, 3, 13), "1020.10"),
        (bond, date(2024, 2, 1), "3000"), (bond, date(2026, 2, 16), "4000"),
        (bond, date(2026, 2, 28), "4000"), (bond, date(2026, 3, 13), "4080"),
    ):
        session.add(AssetValue(asset_id=asset.id, workspace_id=workspace.id, amount=Decimal(value), date=when, source="sync"))
    for kind, when, price in (("buy", date(2024, 5, 2), "50"), ("sell", date(2026, 1, 31), "90")):
        session.add(AssetTransaction(
            asset_id=sold.id, workspace_id=workspace.id, kind=kind, quantity=Decimal("40"), price=Decimal(price), date=when,
        ))
    await session.commit()
    return {"fund": fund, "bond": bond, "sold": sold}


@pytest.mark.parametrize("method", ["twr", "mwr"])
async def test_each_month_reads_the_holdings_with_a_value_in_it(
    session: AsyncSession, test_user: User, test_workspace, method
):
    """A late holding neither hides the months of the others nor brings years
    of gain into the month it is first valued (ADR 0222)."""
    held = await _late_bond_world(session, test_user, test_workspace)
    result = await build_monthly_returns(
        session, test_workspace.id, test_user.id, "BRL", 12, today=TODAY, provider=FakeCdi([]), method=method
    )
    by_month = {item.month: item for item in result.items}
    jan, feb, mar = by_month[date(2026, 1, 1)], by_month[date(2026, 2, 1)], by_month[date(2026, 3, 1)]
    if method == "twr":
        assert jan.portfolio == pytest.approx(1.0, abs=0.001)
        # The fund's 10.10 on a book of 5010 once the bond joined at 4000, which is not a gain.
        assert feb.portfolio == pytest.approx(10.10 / 5010 * 100, abs=0.001)
        assert mar.portfolio == pytest.approx(80 / 5020.10 * 100, abs=0.001)
        assert result.portfolio_return == pytest.approx(2.816, abs=0.01)
    else:
        # 100.10 earned on about 2,350 invested on average: the 4000 count from
        # the 16th, and the 1000 the bond gained before are nowhere.
        assert result.portfolio_return == pytest.approx(4.13, abs=0.1)

    # January: the fund's 1000 of the 6000 held, the other two at their cost.
    assert jan.coverage_percent == pytest.approx(16.7, abs=0.2)
    assert [(item.asset_id, item.first_value_on) for item in jan.left_out] == [
        (held["bond"].id, date(2026, 2, 16)), (held["sold"].id, None),
    ]
    # February: 15 days without the bond, 13 with it.
    assert feb.coverage_percent is not None and 40 < feb.coverage_percent < 75
    assert [item.name for item in feb.left_out] == ["Debenture Beta"]
    assert mar.coverage_percent == 100.0 and mar.left_out == []
    assert result.coverage_percent == by_month[date(2025, 12, 1)].coverage_percent == pytest.approx(16.7)
    # Before the fund there was the bond, at its price: not measured.
    assert by_month[date(2025, 11, 1)].portfolio is None
    assert result.observed_from == date(2025, 12, 30)


async def test_a_sold_holding_without_values_never_reaches_the_return(
    session: AsyncSession, test_user: User, test_workspace
):
    """On its own, the bond is read from its first value; the stock sold with
    no value ever, only from its trades, and its months are not measured."""
    held = await _late_bond_world(session, test_user, test_workspace)
    bond = await build_monthly_returns(
        session, test_workspace.id, test_user.id, "BRL", 12, today=TODAY, provider=FakeCdi([]),
        asset_ids=[held["bond"].id],
    )
    assert bond.observed_from == date(2026, 2, 16)
    assert bond.portfolio_return == pytest.approx(2.0, abs=0.01)
    sold = await build_monthly_returns(
        session, test_workspace.id, test_user.id, "BRL", 12, today=TODAY, provider=FakeCdi([]),
        asset_ids=[held["sold"].id],
    )
    assert all(item.portfolio is None for item in sold.items) and sold.coverage_percent is None


async def test_a_seed_the_purchase_price_no_longer_matches_is_not_measured(
    session: AsyncSession, test_user: User, test_workspace
):
    """The connection seeded the purchase price it reported then; a later sync
    changed the holding's purchase price and date, and the seed stayed. It is
    still a seed: a lone value followed by months of nothing is not a snapshot
    (ADR 0144)."""
    bond = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="DEBENTURES - BANCO BTG", type="investment", currency="BRL",
        valuation_method="manual", position=0, source="pluggy",
        external_metadata={"type": "FIXED_INCOME", "subtype": "DEBENTURES"},
        purchase_date=date(2021, 10, 18), purchase_price=Decimal("10324.16"),
    )
    session.add(bond)
    await session.flush()
    for when, value in ((date(2021, 10, 15), "10000"), (date(2026, 3, 5), "10820"), (date(2026, 3, 13), "10874.10")):
        session.add(AssetValue(asset_id=bond.id, workspace_id=test_workspace.id, amount=Decimal(value), date=when, source="sync"))
    await session.commit()

    result = await build_monthly_returns(
        session, test_workspace.id, test_user.id, "BRL", 12, today=TODAY, provider=FakeCdi([])
    )

    assert result.observed_from == date(2026, 3, 5)
    by_month = {item.month: item for item in result.items}
    assert by_month[date(2026, 2, 1)].portfolio is None
    assert by_month[date(2026, 3, 1)].portfolio == pytest.approx(0.5, abs=0.01)


async def test_a_holding_valued_at_what_was_paid_is_not_compared(
    session: AsyncSession, test_user: User, test_workspace
):
    """A fund paid in by capital calls is worth what was paid: no market return,
    so it stays out of the comparison with the CDI and the IPCA (ADR 0142)."""
    venture = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Fundo de startups",
        type="fund", currency="BRL", valuation_method="contributions", position=0,
        purchase_date=date(2026, 1, 1), purchase_price=Decimal("40000"),
    )
    session.add(venture)
    await session.commit()
    result = await build_monthly_returns(
        session, test_workspace.id, test_user.id, "BRL", 12, today=TODAY, provider=FakeCdi([])
    )
    assert result.holdings_count == 0 and result.excluded_count == 1
    assert result.items == []


async def test_monthly_returns_without_holdings_or_benchmarks(session: AsyncSession, test_user: User, test_workspace, monkeypatch):
    empty = await build_monthly_returns(session, test_workspace.id, test_user.id, "BRL", 24, today=TODAY)
    assert empty.items == [] and empty.months == 24 and empty.start_date == date(2024, 4, 1)
    with pytest.raises(ValueError):
        await build_monthly_returns(session, test_workspace.id, test_user.id, "BRL", 7, today=TODAY)

    fund = _asset(test_user, test_workspace, "Fundo", "1000", type="fund")
    session.add(fund)
    await session.commit()
    monkeypatch.setattr(
        portfolio_analysis_service, "get_settings",
        lambda: type("S", (), {"performance_benchmarks_enabled": False})(),
    )
    cdi = FakeCdi([])
    result = await build_monthly_returns(session, test_workspace.id, test_user.id, "BRL", 12, today=TODAY, provider=cdi)
    assert not result.cdi_available
    assert all(item.cdi is None for item in result.items)
    assert cdi.symbols == []


async def test_routes(client: AsyncClient, auth_headers: dict):
    allocation = await client.get("/api/assets/analysis/allocation", headers=auth_headers)
    assert allocation.status_code == 200
    assert allocation.json()["portfolio"]["by_class"] == []
    monthly = await client.get("/api/assets/analysis/monthly-returns?months=24", headers=auth_headers)
    assert monthly.status_code == 200
    assert monthly.json()["months"] == 24
    refused = await client.get("/api/assets/analysis/monthly-returns?months=7", headers=auth_headers)
    assert refused.status_code == 422


async def test_monthly_returns_by_period_holdings_and_method(session: AsyncSession, test_user: User, test_workspace):
    one = _asset(test_user, test_workspace, "Fundo A", "1000", type="fund")
    two = _asset(test_user, test_workspace, "Fundo B", "2000", type="fund")
    session.add_all([one, two])
    await session.commit()
    short = await build_monthly_returns(
        session, test_workspace.id, test_user.id, "BRL", 3, today=TODAY, provider=FakeCdi([])
    )
    assert short.months == 3 and len(short.items) == 3 and short.holdings_count == 2
    picked = await build_monthly_returns(
        session, test_workspace.id, test_user.id, "BRL", 12, today=TODAY, provider=FakeCdi([]),
        asset_ids=[one.id],
    )
    assert picked.holdings_count == 1
    stranger = await build_monthly_returns(
        session, test_workspace.id, test_user.id, "BRL", 12, today=TODAY, provider=FakeCdi([]),
        asset_ids=[uuid.uuid4()],
    )
    assert stranger.holdings_count == 0 and stranger.items == []
    money = await build_monthly_returns(
        session, test_workspace.id, test_user.id, "BRL", 12, today=TODAY, provider=FakeCdi([]), method="mwr",
    )
    assert money.holdings_count == 2


async def test_monthly_returns_route_takes_assets_and_method(client: AsyncClient, auth_headers: dict):
    ok = await client.get(
        f"/api/assets/analysis/monthly-returns?months=60&method=mwr&asset_ids={uuid.uuid4()}", headers=auth_headers
    )
    assert ok.status_code == 200 and ok.json()["months"] == 60
    bad = await client.get("/api/assets/analysis/monthly-returns?method=xirr", headers=auth_headers)
    assert bad.status_code == 422


async def test_each_slice_lists_the_holdings_behind_it(session: AsyncSession, test_user: User, test_workspace):
    """Every slice names the holdings it sums (with what decided their class), so a
    holding in the wrong class or liquidity can be found; the cash is listed too."""
    await _world(session, test_user, test_workspace)
    result = await build_allocation(session, test_workspace.id, "BRL", today=TODAY)

    for view in (result.portfolio, result.wealth):
        for piece in (*view.by_class, *view.by_liquidity):
            assert sum((h.value for h in piece.holdings), Decimal("0")) == piece.value
            assert [h.value for h in piece.holdings] == sorted((h.value for h in piece.holdings), reverse=True)
    inflation = next(s for s in result.portfolio.by_class if s.key == "rf_inflation")
    assert inflation.holdings and all(h.asset_class == "rf_inflation" and h.source for h in inflation.holdings)
    assert all(h.asset_id is not None and h.kind == "holding" for h in inflation.holdings)
    cash = next(s for s in result.wealth.by_class if s.key == "cash")
    assert [h.kind for h in cash.holdings] == ["cash"]


async def test_exposure_values_what_is_being_paid_off_in_full(
    session: AsyncSession, test_user: User, test_workspace
):
    """The exposure view adds to each asset being paid off what its contract
    still owes (the Debts balance, ADR 0140), in its own class; the other
    views do not move (ADR 0141)."""
    await _world(session, test_user, test_workspace)
    planta = _asset(test_user, test_workspace, "Planta com contrato", "40000", type="pre_construction",
                    purchase_price=Decimal("40000"), committed_amount=Decimal("240000"))
    session.add(planta)
    await session.commit()

    result = await build_allocation(session, test_workspace.id, "BRL", today=TODAY)
    assert result.exposure is not None
    # The lot with no contract owes nothing known; the other one owes 200 000.
    assert result.contracts_owed == Decimal("200000.00")
    wealth = {s.key: s.value for s in result.wealth.by_class}
    exposure = {s.key: s for s in result.exposure.by_class}
    assert wealth["in_payment"] == Decimal("100000.00")
    assert exposure["in_payment"].value == Decimal("300000.00")
    assert exposure["in_payment"].count == 2  # the holdings are not counted twice
    assert result.exposure.total == result.wealth.total + Decimal("200000")
    assert {s.key: s.value for s in result.exposure.by_liquidity}["illiquid"] == Decimal("700000.00")
    assert result.portfolio.total == Decimal("6500.00")


async def test_performance_route_takes_two_years(client: AsyncClient, auth_headers: dict):
    ok = await client.get("/api/assets/performance?period=2y", headers=auth_headers)
    assert ok.status_code == 200 and ok.json()["period"] == "2y"
    assert (await client.get("/api/assets/performance?period=4y", headers=auth_headers)).status_code == 422


async def test_the_return_scope_reads_the_illiquid_holdings(session: AsyncSession, test_user: User, test_workspace):
    """`liquid` is today's read; `illiquid` reads only a property or a contract
    being paid; `all` reads both; a fund valued at what was paid stays out (ADR 0206)."""
    fund = _asset(test_user, test_workspace, "Fundo", "1000", type="fund")
    house = _asset(test_user, test_workspace, "Casa", "400000", type="real_estate")
    startups = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Fundo de startups",
        type="fund", currency="BRL", valuation_method="contributions", position=0,
        purchase_date=date(2026, 1, 1), purchase_price=Decimal("40000"),
    )
    session.add_all([fund, house, startups])
    await session.commit()

    async def ids(scope: ReturnScope) -> set[uuid.UUID]:
        return set(await portfolio_analysis_service.return_holding_ids(session, test_workspace.id, scope))

    assert await ids("liquid") == {fund.id}
    assert await ids("illiquid") == {house.id}
    assert await ids("all") == {fund.id, house.id}
    assert await portfolio_analysis_service.return_holding_ids(
        session, test_workspace.id, "all", [house.id]
    ) == [house.id]

    only_house = await build_monthly_returns(
        session, test_workspace.id, test_user.id, "BRL", 12, today=TODAY, provider=FakeCdi([]), scope="illiquid"
    )
    assert only_house.holdings_count == 1
    liquid = await build_monthly_returns(
        session, test_workspace.id, test_user.id, "BRL", 12, today=TODAY, provider=FakeCdi([])
    )
    assert liquid.holdings_count == 1


async def test_the_scope_on_the_routes(client: AsyncClient, auth_headers: dict):
    for route in ("/api/assets/analysis/monthly-returns?months=12", "/api/assets/performance?period=1y"):
        for scope in ("liquid", "all", "illiquid"):
            assert (await client.get(f"{route}&scope={scope}", headers=auth_headers)).status_code == 200
        assert (await client.get(f"{route}&scope=nope", headers=auth_headers)).status_code == 422
