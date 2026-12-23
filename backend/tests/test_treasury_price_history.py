"""Filling a synced Treasury bond from the Treasury's official prices (ADR 0225)."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
import requests

from app.models.asset import Asset
from app.models.asset_transaction import AssetTransaction
from app.models.asset_value import AssetValue
from app.providers.market_price import set_market_price_provider
from app.providers.tesouro_direto import tesouro_symbol_for
from app.services.asset_service import _load_asset_native_values, get_asset_value_trend
from app.services.portfolio_analysis_service import build_monthly_returns
from app.services.treasury_bond import income_tax_rate, treasury_symbol
from tests.test_portfolio_analysis import FakeCdi
from tests.test_price_history_backfill import FakeHistory, _connection_id, _values, rising

D = Decimal
BOUGHT = date(2026, 1, 5)
SYNCED = date(2026, 6, 1)
DUE = date(2029, 5, 15)
SYMBOL = tesouro_symbol_for("Tesouro IPCA+", DUE)
# 3,000 on the first day of 2026, 1 more each business day.
PRICES = rising(date(2026, 1, 1), SYNCED, D("3000"), D("1"))
ON = dict(PRICES)


@pytest.fixture
def provider():
    fake = FakeHistory({SYMBOL: ("BRL", PRICES)})
    set_market_price_provider(fake)
    yield fake
    set_market_price_provider(None)


async def _bond(session, user, workspace, *, units=D("2"), paid=None, gross=None, name="Tesouro IPCA+ 2029 (NTNB Princ)"):
    """Two units, as a bank sends them: no trades, the cost on the purchase day, values net of tax since the sync."""
    cost = paid if paid is not None else D("6010")
    gross = gross if gross is not None else ON[SYNCED] * 2
    asset = Asset(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name=name, type="investment",
        currency="BRL", valuation_method="manual", source="pluggy", external_id=f"b-{uuid.uuid4()}",
        connection_id=await _connection_id(session, user, workspace), units=units, maturity_date=DUE,
        purchase_date=BOUGHT, purchase_price=cost, external_metadata={"type": "FIXED_INCOME", "subtype": "TREASURY"},
    )
    session.add(asset)
    await session.flush()
    net = gross - (gross - cost) * D("0.225")
    session.add_all([
        AssetValue(asset_id=asset.id, workspace_id=workspace.id, amount=cost, date=BOUGHT, source="sync"),
        AssetValue(asset_id=asset.id, workspace_id=workspace.id, amount=net, gross_amount=gross, date=SYNCED, source="sync"),
    ])
    await session.commit()
    return asset


async def _fill(client, auth_headers, asset):
    return await client.post(
        f"/api/price-history/assets/{asset.id}/fill", json={"symbol": SYMBOL}, headers=auth_headers
    )


@pytest.mark.parametrize("name,title", [
    ("Tesouro IPCA+ 2029 (NTNB Princ)", "Tesouro IPCA+"),
    ("NTN-B PRINC 2029", "Tesouro IPCA+"),
    ("Tesouro Prefixado 2027 (LTN)", "Tesouro Prefixado"),
    ("LFT", "Tesouro Selic"),
    ("TESOURO SELIC 2029", "Tesouro Selic"),
    # They pay interest along the way, which a price history would read as losses.
    ("Tesouro IPCA+ com Juros Semestrais 2035 (NTNB)", None),
    ("NTN-B 2035", None),
    ("Tesouro Prefixado 2031 (NTNF)", None),
    ("Tesouro IGPM+ com Juros Semestrais", None),
    ("Tesouro RendA+ Aposentadoria Extra 2050", None),
    ("Título público", None),
])
def test_the_banks_name_finds_the_official_title(name, title):
    asset = Asset(
        name=name, source="pluggy", connection_id=uuid.uuid4(), valuation_method="manual", currency="BRL",
        maturity_date=DUE, external_metadata={"subtype": "TREASURY"},
    )
    assert treasury_symbol(asset) == (tesouro_symbol_for(title, DUE) if title else None)
    asset.external_metadata = {"subtype": "CDB"}
    assert treasury_symbol(asset) is None


@pytest.mark.parametrize("days,rate", [(180, "0.225"), (181, "0.20"), (361, "0.175"), (721, "0.15")])
def test_the_tax_falls_with_the_time_held(days, rate):
    assert income_tax_rate(BOUGHT, BOUGHT + timedelta(days=days)) == D(rate)


@pytest.mark.asyncio
async def test_a_bond_without_trades_is_filled_and_read_everywhere(
    client, auth_headers, session, test_user, test_workspace, provider
):
    asset = await _bond(session, test_user, test_workspace)
    (gap,) = (await client.get("/api/price-history/gaps", headers=auth_headers)).json()["gaps"]
    assert (gap["start"], gap["end"], gap["symbol"], gap["official"]) == ("2026-01-05", "2026-05-31", SYMBOL, True)
    assert (await _fill(client, auth_headers, asset)).json()["status"] == "filled"

    filled = {v.date: v for v in await _values(session, asset, "history")}
    assert min(filled) == date(2026, 1, 6) and max(filled) < SYNCED
    day = date(2026, 3, 2)
    gross = ON[day] * 2
    assert (filled[day].price, filled[day].gross_amount) == (ON[day], gross)
    # Net of the 22.5% due on the gain, as the bank reports the days after.
    assert filled[day].amount == gross - (gross - 6010) * D("0.225")

    net = dict((await _load_asset_native_values(session, [asset]))[str(asset.id)])
    before_tax = dict((await _load_asset_native_values(session, [asset], use_gross=True))[str(asset.id)])
    assert net[day] == float(filled[day].amount) and before_tax[day] == float(gross)
    assert net[BOUGHT] == 6010.0
    chart = await get_asset_value_trend(session, asset.id, test_workspace.id) or []
    trend = {p["date"]: p["amount"] for p in chart}
    assert trend[day.isoformat()] == net[day]
    listed = (await client.get(f"/api/assets/{asset.id}/values", headers=auth_headers)).json()
    assert float(next(v["amount"] for v in listed if v["date"] == day.isoformat())) == net[day]

    # The months before the sync are measured, at the official price's pace.
    returns = await build_monthly_returns(
        session, test_workspace.id, test_user.id, "BRL", 12, today=SYNCED, provider=FakeCdi([]), asset_ids=[asset.id],
    )
    march = next(m for m in returns.items if m.month == date(2026, 3, 1))
    assert march.coverage_percent == 100
    assert march.portfolio == pytest.approx(float(ON[date(2026, 3, 31)] / ON[date(2026, 2, 27)] - 1) * 100, abs=0.001)

    # Removing them leaves what the bank sent.
    removed = await client.delete(f"/api/price-history/assets/{asset.id}", headers=auth_headers)
    assert removed.json()["removed"] == len(filled)
    assert len(await _values(session, asset)) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("case", [
    {"paid": D("5500")},  # bought in parts: the average paid is no price of that day
    {"gross": D("9000")},  # more units at the first value than now
])
async def test_what_the_official_price_does_not_confirm_is_not_filled(
    client, auth_headers, session, test_user, test_workspace, provider, case
):
    asset = await _bond(session, test_user, test_workspace, **case)
    assert (await _fill(client, auth_headers, asset)).json() == {"status": "mismatch", "filled": 0, "checked_from": None}
    assert await _values(session, asset, "history") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["units", "purchase_price", "maturity_date"])
async def test_a_bond_the_bank_says_too_little_about_is_not_offered(
    client, auth_headers, session, test_user, test_workspace, provider, missing
):
    asset = await _bond(session, test_user, test_workspace)
    setattr(asset, missing, None)
    await session.commit()
    assert (await client.get("/api/price-history/gaps", headers=auth_headers)).json()["gaps"] == []


@pytest.mark.asyncio
async def test_filled_days_stay_when_the_bond_is_redeemed_and_follow_trades_when_they_come(
    client, auth_headers, session, test_user, test_workspace, provider
):
    asset = await _bond(session, test_user, test_workspace)
    await _fill(client, auth_headers, asset)
    day = date(2026, 3, 2)
    asset.units = D("1")
    await session.commit()
    stored = dict((await _load_asset_native_values(session, [asset], use_gross=True))[str(asset.id)])
    assert stored[day] == float(ON[day] * 2)

    # The bank's trades, when it sends them, say what was held each day.
    asset.units = D("2")
    session.add_all([
        AssetTransaction(asset_id=asset.id, workspace_id=test_workspace.id, kind="buy", quantity=D("1"),
                         price=ON[on], date=on, source="pluggy", external_id=f"t{on}")
        for on in (BOUGHT, date(2026, 4, 1))
    ])
    await session.commit()
    replayed = dict((await _load_asset_native_values(session, [asset], use_gross=True))[str(asset.id)])
    assert replayed[day] == float(ON[day])


@pytest.mark.asyncio
async def test_not_offered_with_the_treasury_switch_off(client, auth_headers, session, test_user, test_workspace, monkeypatch):
    from app.core.config import get_settings
    from app.providers.market_price import CompositeMarketPriceProvider

    set_market_price_provider(CompositeMarketPriceProvider(FakeHistory({})))
    try:
        await _bond(session, test_user, test_workspace)
        gaps = (await client.get("/api/price-history/gaps", headers=auth_headers)).json()["gaps"]
        assert [g["symbol"] for g in gaps] == [SYMBOL]
        monkeypatch.setattr(get_settings(), "tesouro_direto_enabled", False)
        assert (await client.get("/api/price-history/gaps", headers=auth_headers)).json()["gaps"] == []
    finally:
        set_market_price_provider(None)


@pytest.mark.asyncio
async def test_a_source_that_does_not_answer_says_so(client, auth_headers, session, test_user, test_workspace, provider):
    async def down(_):
        raise requests.ConnectionError("down")

    provider.on_fetch = down
    asset = await _bond(session, test_user, test_workspace)
    assert (await _fill(client, auth_headers, asset)).status_code == 503
    assert await _values(session, asset, "history") == []
