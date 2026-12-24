"""The net worth's composition by class, with a financed asset by its own part (ADR 0229)."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.models.account import Account
from app.models.asset import Asset
from app.models.asset_value import AssetValue
from app.models.transaction import Transaction
from app.services.report_service import get_net_worth_report, net_worth_by_kind
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

pytestmark = pytest.mark.asyncio


async def _asset(session, user, workspace, name, kind, values, **extra) -> Asset:
    today = app_today()
    asset = Asset(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name=name, type=kind,
        currency="BRL", valuation_method="manual", position=0, **extra,
    )
    session.add(asset)
    for days_ago, amount in values:
        session.add(AssetValue(
            asset_id=asset.id, workspace_id=workspace.id, amount=Decimal(amount),
            date=today - timedelta(days=days_ago), source="manual",
        ))
    await session.flush()
    return asset


async def _account(session, user, workspace, name, kind, rows, **extra) -> Account:
    account = Account(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name=name, type=kind,
        balance=Decimal("0"), currency="BRL", **extra,
    )
    session.add(account)
    await session.flush()
    for days_ago, amount in rows:
        session.add(Transaction(
            id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=account.id, description=name,
            amount=abs(Decimal(amount)), currency="BRL", date=app_today() - timedelta(days=days_ago),
            type="credit" if Decimal(amount) > 0 else "debit", source="manual", status="posted",
        ))
    await session.commit()
    return account


async def test_a_loan_comes_off_the_asset_it_pays_for_at_every_point(session, test_user, test_workspace):
    house = await _asset(session, test_user, test_workspace, "House", "real_estate", [(300, "600")])
    await _asset(session, test_user, test_workspace, "Tesouro Selic", "investment", [(300, "140")])
    # The debt falls while the house keeps its value: each point has its own part.
    await _account(session, test_user, test_workspace, "Mortgage", "loan", [(300, "-330"), (2, "20")],
                   secured_asset_id=house.id)
    await _account(session, test_user, test_workspace, "Visa", "credit_card", [(300, "-20")])
    await _account(session, test_user, test_workspace, "Checking", "checking", [(300, "30")])

    report = await get_net_worth_report(session, test_workspace.id, test_user.id, months=2, interval="daily")
    parts = {}
    for point in (report.trend[-10], report.trend[-1]):
        items = {item.label: item for item in point.composition}
        assert items["House"].value == 600 and items["House"].offset == items["Mortgage"].offset
        parts[point.date] = items["House"].value - items["House"].offset
        kinds = net_worth_by_kind(point.composition)
        assert sum(k["value"] for k in kinds["owned"]) - sum(k["value"] for k in kinds["debts"]) == point.value
    assert list(parts.values()) == [270, 290]
    assert net_worth_by_kind(report.composition) == {
        "owned": [
            {"kind": "real_estate", "value": 290}, {"kind": "fixed_income", "value": 140}, {"kind": "cash", "value": 30},
        ],
        "debts": [{"kind": "credit_card", "value": 20}],
    }
    # The totals at the top keep both sides whole.
    assert {b.key: b.value for b in report.summary.breakdowns} == {"accounts": 30, "assets": 740, "liabilities": 330}

    tool = await REGISTRY["get_net_worth"].handler(
        session=session, months=2,
        ctx=CallContext(user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4(),
                        external=False, role="owner"),
    )
    assert tool["by_kind"] == net_worth_by_kind(report.composition)


async def test_debt_beyond_the_asset_stays_a_debt(session, test_user, test_workspace):
    car = await _asset(session, test_user, test_workspace, "Car", "vehicle", [(10, "40")])
    await _account(session, test_user, test_workspace, "Loan A", "loan", [(10, "-30")], secured_asset_id=car.id)
    await _account(session, test_user, test_workspace, "Loan B", "loan", [(10, "-25")], secured_asset_id=car.id)
    await _account(session, test_user, test_workspace, "Overdrawn", "checking", [(10, "-5")])
    report = await get_net_worth_report(session, test_workspace.id, test_user.id, months=1)
    assert net_worth_by_kind(report.composition) == {
        "owned": [], "debts": [{"kind": "loan", "value": 15}, {"kind": "other_debt", "value": 5}],
    }


async def test_a_loan_whose_asset_is_not_held_yet_is_a_whole_debt(session, test_user, test_workspace):
    house = await _asset(session, test_user, test_workspace, "House", "real_estate", [(3, "600")])
    await _account(session, test_user, test_workspace, "Mortgage", "loan", [(40, "-330")], secured_asset_id=house.id)
    report = await get_net_worth_report(session, test_workspace.id, test_user.id, months=1, interval="daily")
    before = next(p for p in report.trend if p.date == (app_today() - timedelta(days=10)).isoformat())
    assert net_worth_by_kind(before.composition) == {"owned": [], "debts": [{"kind": "loan", "value": 330}]}
