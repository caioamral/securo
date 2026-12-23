"""MCP read tools of the portfolio's Analysis tab (ADR 0133, ADR 0134)."""
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.models.asset import Asset
from app.models.asset_value import AssetValue
from app.services.module_service import ModuleId
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from mcp_server.tool_modules import TOOL_MODULES

pytestmark = pytest.mark.asyncio


def _ctx(test_user, test_workspace) -> CallContext:
    return CallContext(
        user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4(),
        external=False, role="owner",
    )


async def test_registered_as_assets_reads():
    for name in (
        "get_portfolio_allocation", "get_portfolio_monthly_returns", "get_investment_commitments", "get_illiquid_returns",
    ):
        assert not REGISTRY[name].is_proposal
        assert TOOL_MODULES[name] == ModuleId.ASSETS


async def test_allocation_matches_the_service(session, test_user, test_workspace):
    asset = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Tesouro Selic 2029",
        type="investment", currency=test_workspace.default_currency, valuation_method="manual", position=0,
    )
    asset.values = [
        AssetValue(asset_id=asset.id, workspace_id=test_workspace.id, amount=Decimal("1200"),
                   date=date(2026, 1, 1), source="manual")
    ]
    session.add(asset)
    await session.commit()
    result = await REGISTRY["get_portfolio_allocation"].handler(session=session, ctx=_ctx(test_user, test_workspace))
    (slice_,) = result["portfolio"]["by_class"]
    assert slice_["key"] == "rf_pos"
    assert float(slice_["value"]) == 1200.0
    assert slice_["share"] == 100.0


async def test_allocation_has_the_exposure_view(session, test_user, test_workspace):
    """An asset being paid off counts in full in `exposure`: paid plus owed (ADR 0141)."""
    asset = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Planta",
        type="pre_construction", currency=test_workspace.default_currency, valuation_method="manual",
        position=0, purchase_price=Decimal("1000"), committed_amount=Decimal("5000"),
    )
    asset.values = [
        AssetValue(asset_id=asset.id, workspace_id=test_workspace.id, amount=Decimal("1000"),
                   date=date(2026, 1, 1), source="manual")
    ]
    session.add(asset)
    await session.commit()
    result = await REGISTRY["get_portfolio_allocation"].handler(session=session, ctx=_ctx(test_user, test_workspace))
    assert float(result["contracts_owed"]) == 4000.0
    assert float(result["exposure"]["total"]) == float(result["wealth"]["total"]) + 4000.0


async def test_monthly_returns_takes_the_periods_holdings_and_method(session, test_user, test_workspace):
    handler = REGISTRY["get_portfolio_monthly_returns"].handler
    result = await handler(session=session, ctx=_ctx(test_user, test_workspace), months=24)
    assert result["months"] == 24 and result["items"] == []
    refused = await handler(session=session, ctx=_ctx(test_user, test_workspace), months=7)
    assert "months must be one of" in refused["error"]
    short = await handler(session=session, ctx=_ctx(test_user, test_workspace), months=3, method="mwr")
    assert short["months"] == 3
    bad = await handler(session=session, ctx=_ctx(test_user, test_workspace), method="xirr")
    assert "twr or mwr" in bad["error"]
    stranger = await handler(
        session=session, ctx=_ctx(test_user, test_workspace), asset_ids=["00000000-0000-0000-0000-000000000001"]
    )
    assert stranger["items"] == []


async def test_the_returns_say_how_much_of_the_portfolio_they_read(session, test_user, test_workspace):
    """A holding first valued today is out of the return until then, by name (ADR 0222)."""
    today = app_today()
    for name, dates in (("Fundo", (200, 100, 0)), ("Debenture", (0,))):
        asset = Asset(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name=name, type="fund",
            currency=test_workspace.default_currency, valuation_method="manual", position=0,
            purchase_date=today - timedelta(days=200), purchase_price=Decimal("1000"),
        )
        asset.values = [
            AssetValue(asset_id=asset.id, workspace_id=test_workspace.id, amount=Decimal("1000") + 200 - ago,
                       date=today - timedelta(days=ago), source="manual")
            for ago in dates
        ]
        session.add(asset)
    await session.commit()
    ctx = _ctx(test_user, test_workspace)
    monthly = await REGISTRY["get_portfolio_monthly_returns"].handler(session=session, ctx=ctx, months=3)
    first = monthly["items"][0]
    assert 45 < first["coverage_percent"] < 60
    assert [(row["name"], row["first_value_on"]) for row in first["left_out"]] == [("Debenture", today.isoformat())]
    assert monthly["coverage_percent"] <= first["coverage_percent"]
    whole = await REGISTRY["get_portfolio_performance"].handler(session=session, ctx=ctx, period="1y")
    assert whole["portfolio_return"] == pytest.approx(20.0, abs=0.01)
    assert whole["coverage_percent"] < 60 and whole["coverage"][0]["left_out"][0]["name"] == "Debenture"


async def test_monthly_returns_takes_the_scope(session, test_user, test_workspace):
    handler = REGISTRY["get_portfolio_monthly_returns"].handler
    house = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Casa",
        type="real_estate", currency=test_workspace.default_currency, valuation_method="manual", position=0,
    )
    house.values = [
        AssetValue(asset_id=house.id, workspace_id=test_workspace.id, amount=Decimal("400000"),
                   date=date(2026, 1, 1), source="manual")
    ]
    session.add(house)
    await session.commit()
    ctx = _ctx(test_user, test_workspace)
    assert (await handler(session=session, ctx=ctx, scope="liquid"))["holdings_count"] == 0
    assert (await handler(session=session, ctx=ctx, scope="illiquid"))["holdings_count"] == 1
    assert (await handler(session=session, ctx=ctx, scope="all"))["holdings_count"] == 1
    assert "scope must be one of" in (await handler(session=session, ctx=ctx, scope="rich"))["error"]


async def test_commitments_lists_only_months_with_a_payment(session, test_user, test_workspace):
    from app.models.account import Account
    from app.models.recurring_transaction import RecurringTransaction
    from app.core.app_clock import app_today

    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Conta",
        type="checking", balance=Decimal("0"), currency=test_workspace.default_currency,
    )
    asset = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Consórcio",
        type="consortium", currency=test_workspace.default_currency, valuation_method="manual", position=0,
    )
    first = app_today().replace(day=1)
    next_month = date(first.year + (first.month == 12), first.month % 12 + 1, 10)
    session.add_all([
        account, asset,
        RecurringTransaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
            description="PARCELA", amount=Decimal("800"), currency=test_workspace.default_currency,
            type="debit", frequency="monthly", day_of_month=10, start_date=next_month,
            end_date=next_month, next_occurrence=next_month, is_active=True, auto_generate=False,
            asset_id=asset.id,
        ),
    ])
    await session.commit()
    handler = REGISTRY["get_investment_commitments"].handler
    result = await handler(session=session, ctx=_ctx(test_user, test_workspace), months=12)
    assert [(item["month"], float(item["amount"])) for item in result["items"]] == [
        (next_month.replace(day=1).isoformat(), 800.0)
    ]
    assert result["assets"][0]["name"] == "Consórcio"
    assert float(result["total_in_horizon"]) == 800.0
    refused = await handler(session=session, ctx=_ctx(test_user, test_workspace), months=7)
    assert "error" in refused


async def test_illiquid_returns_match_the_service(session, test_user, test_workspace):
    """Each illiquid asset's own return (ADR 0143), the indices left out offline."""
    asset = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Geminado",
        type="real_estate", currency=test_workspace.default_currency, valuation_method="manual", position=0,
        purchase_date=date(2024, 1, 1), purchase_price=Decimal("100000"),
    )
    asset.values = [
        AssetValue(asset_id=asset.id, workspace_id=test_workspace.id, amount=Decimal("121000"),
                   date=date(2025, 6, 1), source="manual")
    ]
    session.add(asset)
    await session.commit()
    result = await REGISTRY["get_illiquid_returns"].handler(session=session, ctx=_ctx(test_user, test_workspace))
    (item,) = result["items"]
    assert item["name"] == "Geminado"
    assert item["status"] == "unrealized"
    assert float(item["paid_in"]) == 100000.0 and float(item["value"]) == 121000.0
    assert item["valued_on"] == "2025-06-01"
    assert item["return_annual"] > 0
