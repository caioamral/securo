"""MCP read tools of the portfolio's Analysis tab (ADR 0133, ADR 0134)."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

import mcp_server.tools  # noqa: F401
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


async def test_monthly_returns_takes_12_or_24(session, test_user, test_workspace):
    handler = REGISTRY["get_portfolio_monthly_returns"].handler
    result = await handler(session=session, ctx=_ctx(test_user, test_workspace), months=24)
    assert result["months"] == 24 and result["items"] == []
    refused = await handler(session=session, ctx=_ctx(test_user, test_workspace), months=3)
    assert "12 or 24" in refused["error"]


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


async def test_allocation_counts_the_reserves_the_person_marked(session, test_user, test_workspace):
    from tests.test_reserved_balance_net_worth import _account, _reserve

    account = await _account(session, test_user, test_workspace)
    row = await _reserve(session, test_workspace.id, account.id, "casamento", "Casamento", "5000.00", counts=True)
    await _reserve(session, test_workspace.id, account.id, "outro", "Outro", "900.00")

    result = await REGISTRY["get_portfolio_allocation"].handler(session=session, ctx=_ctx(test_user, test_workspace))

    assert row.counts_in_net_worth
    assert float(result["reserved_counted"]) == 5000.0
    rf = next(s for s in result["portfolio"]["by_class"] if s["key"] == "rf_pos")
    assert float(rf["value"]) == 5000.0
