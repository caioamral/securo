"""What each holding paid out, read from the credits on the account it paid
into (ADR 0139)."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.asset import Asset
from app.models.asset_income import AssetIncome
from app.models.asset_value import AssetValue
from app.models.transaction import Transaction
from app.models.user import User
from app.providers.benchmark import BenchmarkHistoryPoint
from app.services import asset_income_service
from app.services.asset_income_service import build_incomes, keys_of, kind_of, match
from app.services.portfolio_analysis_service import build_monthly_returns
from app.services.portfolio_performance_service import get_portfolio_performance_multi



def _asset(user: User, workspace, name: str, **fields) -> Asset:
    return Asset(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name=name,
        type=fields.pop("type", "stock"), currency="BRL", valuation_method="manual", position=0, **fields,
    )


def _tx(user: User, workspace, account: Account, description: str, amount: str, when: date, *, type="credit", **fields) -> Transaction:
    return Transaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=account.id,
        description=description, amount=Decimal(amount), amount_primary=Decimal(amount),
        currency="BRL", date=when, effective_date=when, type=type, source="sync", status="posted", **fields,
    )


def _account(user: User, workspace, name: str = "BTG Investimentos") -> Account:
    return Account(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name=name,
        type="checking", balance=Decimal("0"), currency="BRL",
    )


def test_kind_of_reads_the_broker_descriptions():
    assert kind_of("JUROS S/ CAPITAL - À VISTA s/ ITAUUNIBANCOPN      N1 - ITUB4", "credit") == "jcp"
    assert kind_of("DIVIDENDOS - À VISTA s/ ALUPAR      UNT     N2 - ALUP11", "credit") == "dividend"
    assert kind_of("CUPOM - DEB VAMOS LOCAÇÃO - Venc.: 2031-10-15 VAMO34", "credit") == "coupon"
    assert kind_of("RENDIMENTO - XPLG11", "credit") == "income"
    assert kind_of("AMORTIZAÇÃO - DEB VAMOS - VAMO34", "credit") == "amortization"
    assert kind_of("IRRF - DEB VAMOS LOCACAO - Venc.: 2031-10-15 VAMO34", "debit") == "tax"
    # A debit is only ever the tax withheld; a purchase is not a payout.
    assert kind_of("DIVIDENDOS - ITUB4", "debit") is None
    assert kind_of("LIQ BOLSA - VISTA BRUTO - PREGÃO: 12/11/2026", "credit") is None


def test_keys_of_a_holding():
    stock = Asset(name="PETR4", ticker="PETR4.SA")
    assert keys_of(stock) == {"PETR4"}
    debenture = Asset(name="DEBENTURES - BTG", external_metadata={"code": "VAMO34", "type": "FIXED_INCOME"})
    assert keys_of(debenture) == {"VAMO34"}
    # An ISIN is not what a broker writes in a description.
    treasury = Asset(name="Tesouro IPCA+ 2029", external_metadata={"code": "BRSTNCNTB6A3"})
    assert keys_of(treasury) == set()
    # Too short to tell apart from a word.
    assert keys_of(Asset(name="X", ticker="BB")) == set()


async def _world(session: AsyncSession, user: User, workspace):
    btg, wallet = _account(user, workspace), _account(user, workspace, "Mercado Pago")
    itub = _asset(user, workspace, "ITUB4", ticker="ITUB4")
    vamo = _asset(
        user, workspace, "DEBENTURES - BANCO BTG PACTUAL S.A.", type="investment",
        external_metadata={"code": "VAMO34", "type": "FIXED_INCOME", "subtype": "DEBENTURES"},
    )
    rows = {
        "jcp": _tx(user, workspace, btg, "JUROS S/ CAPITAL - À VISTA s/ ITAUUNIBANCOPN      N1 - ITUB4", "1.04", date(2026, 11, 3)),
        "coupon": _tx(user, workspace, btg, "CUPOM - DEB VAMOS LOCAÇÃO - Venc.: 2031-10-15 VAMO34", "482.83", date(2026, 10, 15)),
        "tax": _tx(user, workspace, btg, "IRRF - DEB VAMOS LOCACAO - Venc.: 2031-10-15 VAMO34", "72.42", date(2026, 10, 15), type="debit"),
        # A holding not in the workspace, a payout without a ticker, a trade.
        "unknown": _tx(user, workspace, btg, "DIVIDENDOS - À VISTA s/ ALUPAR UNT N2 - ALUP11", "10.92", date(2026, 10, 2)),
        "yield": _tx(user, workspace, wallet, "Rendimentos", "2.56", date(2026, 12, 9)),
        "trade": _tx(user, workspace, btg, "LIQ BOLSA - VISTA BRUTO - ITUB4", "1922.16", date(2026, 11, 16)),
    }
    session.add_all([btg, wallet, itub, vamo, *rows.values()])
    await session.commit()
    return itub, vamo, rows


async def test_match_links_payouts_to_their_holdings(session: AsyncSession, test_user: User, test_workspace):
    itub, vamo, rows = await _world(session, test_user, test_workspace)

    assert await match(session, test_workspace.id) == 3
    await session.commit()
    links = {
        row.transaction_id: row
        for row in (await session.execute(select(AssetIncome))).scalars()
    }
    assert set(links) == {rows["jcp"].id, rows["coupon"].id, rows["tax"].id}
    assert links[rows["jcp"].id].asset_id == itub.id and links[rows["jcp"].id].kind == "jcp"
    assert links[rows["coupon"].id].asset_id == vamo.id and links[rows["coupon"].id].amount == Decimal("482.83")
    assert links[rows["tax"].id].kind == "tax" and links[rows["tax"].id].amount == Decimal("-72.42")

    # The transactions themselves are left as they were: still income.
    assert rows["coupon"].type == "credit" and rows["coupon"].transfer_pair_id is None

    # Running again adds nothing.
    assert await match(session, test_workspace.id) == 0

    # A row edited so it no longer names a payout loses its link; the holding
    # bought later is found on the next run.
    rows["jcp"].description = "TED RECEBIDA"
    session.add(_asset(test_user, test_workspace, "ALUP11", ticker="ALUP11"))
    await session.commit()
    assert await match(session, test_workspace.id) == 1
    await session.commit()
    linked = {row.transaction_id for row in (await session.execute(select(AssetIncome))).scalars()}
    assert rows["jcp"].id not in linked and rows["unknown"].id in linked


async def test_a_code_held_twice_goes_to_the_one_still_held(session: AsyncSession, test_user: User, test_workspace):
    account = _account(test_user, test_workspace)
    sold = _asset(test_user, test_workspace, "PETR4 (sold)", ticker="PETR4", is_archived=True)
    held = _asset(test_user, test_workspace, "PETR4", ticker="PETR4")
    tx = _tx(test_user, test_workspace, account, "JUROS S/ CAPITAL - PETROBRAS PN N2 - PETR4", "22.25", date(2026, 11, 23))
    session.add_all([account, sold, held, tx])
    await session.commit()

    await match(session, test_workspace.id)
    row = (await session.execute(select(AssetIncome))).scalar_one()
    assert row.asset_id == held.id


async def test_build_incomes_nets_the_tax(session: AsyncSession, test_user: User, test_workspace):
    itub, vamo, _rows = await _world(session, test_user, test_workspace)
    await match(session, test_workspace.id)
    await session.commit()

    result = await build_incomes(
        session, test_workspace.id, "BRL", start=date(2026, 1, 1), end=date(2026, 12, 31)
    )
    totals = {item.asset_id: item for item in result.by_asset}
    assert totals[vamo.id].total == Decimal("410.41")
    assert totals[vamo.id].count == 1  # the tax is not a payout of its own
    assert totals[itub.id].total == Decimal("1.04")
    assert result.total == Decimal("411.45")
    assert result.by_asset[0].asset_id == vamo.id
    assert [item.date for item in result.items] == sorted((item.date for item in result.items), reverse=True)

    only_itub = await build_incomes(
        session, test_workspace.id, "BRL", start=date(2026, 1, 1), end=date(2026, 12, 31), asset_id=itub.id
    )
    assert [item.kind for item in only_itub.items] == ["jcp"]


class FakeCdi:
    async def history(self, provider_name, symbol, start_date, end_date):
        return [BenchmarkHistoryPoint(date(2025, 12, 31), 100.0), BenchmarkHistoryPoint(date(2026, 3, 15), 101.0)]


async def test_the_return_counts_what_was_paid_out(session: AsyncSession, test_user: User, test_workspace):
    """A holding worth the same before and after paying 10 out of 1 000 made 1%."""
    account = _account(test_user, test_workspace)
    fund = _asset(
        test_user, test_workspace, "Fundo XPLG11", type="fund", ticker="XPLG11",
        purchase_date=date(2026, 1, 1), purchase_price=Decimal("1000"),
    )
    session.add_all([account, fund])
    await session.flush()
    for when in (date(2026, 1, 1), date(2026, 1, 31), date(2026, 2, 28)):
        session.add(AssetValue(asset_id=fund.id, workspace_id=test_workspace.id, amount=Decimal("1000"), date=when, source="manual"))
    session.add(_tx(test_user, test_workspace, account, "RENDIMENTO - XPLG11", "10", date(2026, 2, 10)))
    await session.commit()

    before = await build_monthly_returns(
        session, test_workspace.id, test_user.id, "BRL", 12, today=date(2026, 3, 15), provider=FakeCdi()
    )
    feb_before = {item.month: item for item in before.items}[date(2026, 2, 1)]
    assert feb_before.portfolio == pytest.approx(0.0, abs=0.01)
    assert feb_before.incomes == Decimal("0")

    await match(session, test_workspace.id)
    await session.commit()
    after = await build_monthly_returns(
        session, test_workspace.id, test_user.id, "BRL", 12, today=date(2026, 3, 15), provider=FakeCdi()
    )
    feb = {item.month: item for item in after.items}[date(2026, 2, 1)]
    assert feb.portfolio == pytest.approx(1.0, abs=0.01)
    assert feb.incomes == Decimal("10.00")
    assert after.incomes_total == Decimal("10.00")


async def test_each_holdings_return_counts_its_payouts_and_the_parts_add_up(
    session: AsyncSession, test_user: User, test_workspace
):
    """The return by holding (ADR 0236) reads the payouts too (ADR 0139), and one that
    joins on its first reported value brings no gain with it (ADR 0222)."""
    account = _account(test_user, test_workspace)
    start, joined, end = date(2026, 1, 1), date(2026, 2, 1), date(2026, 2, 28)
    fund = _asset(
        test_user, test_workspace, "Fundo XPLG11", type="fund", ticker="XPLG11",
        purchase_date=start, purchase_price=Decimal("1000"),
    )
    late = _asset(
        test_user, test_workspace, "CDB", type="investment",
        purchase_date=date(2026, 1, 5), purchase_price=Decimal("500"),
    )
    session.add_all([account, fund, late])
    await session.flush()
    for asset, when, amount in (
        (fund, start, "1000"), (fund, date(2026, 1, 31), "1000"), (fund, end, "1000"),
        (late, joined, "600"), (late, end, "660"),
    ):
        session.add(AssetValue(
            asset_id=asset.id, workspace_id=test_workspace.id, amount=Decimal(amount), date=when, source="manual",
        ))
    session.add(_tx(test_user, test_workspace, account, "RENDIMENTO - XPLG11", "10", date(2026, 2, 10)))
    await session.commit()
    await match(session, test_workspace.id)
    await session.commit()

    result = await get_portfolio_performance_multi(
        session, test_workspace.id, test_user.id, "BRL", [], "1y", end_date=end, include_holdings=True,
    )

    by_id = {item.asset_id: item for item in result.holdings}
    assert by_id[fund.id].period_return_pct == pytest.approx(1.0, abs=1e-4)
    assert by_id[late.id].start_date == joined
    assert by_id[late.id].period_return_pct == pytest.approx(10.0, abs=1e-4)
    assert result.portfolio_return is not None
    assert result.portfolio_return == pytest.approx((1 + 10 / 1600) * (1 + 60 / 1600) * 100 - 100, abs=0.05)
    parts = [item.contribution_pct for item in result.holdings]
    assert sum(part for part in parts if part is not None) == pytest.approx(result.portfolio_return, abs=1e-3)


async def test_safe_match_never_breaks_a_sync(session: AsyncSession, test_workspace, monkeypatch):
    async def boom(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(asset_income_service, "match", boom)
    await asset_income_service.safe_match(session, test_workspace.id)


async def test_route(client: AsyncClient, auth_headers: dict):
    response = await client.get("/api/assets/incomes", headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["items"] == [] and body["total"] == "0"
    refused = await client.get(
        "/api/assets/incomes?start_date=2026-12-01&end_date=2026-01-01", headers=auth_headers
    )
    assert refused.status_code == 422
