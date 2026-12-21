"""The cost of a synced holding the bank reports without one (ADR 0145)."""
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.models.asset import Asset
from app.models.asset_transaction import AssetTransaction
from app.models.asset_value import AssetValue
from app.models.bank_connection import BankConnection
from app.providers.base import HoldingData
from app.services import connection_service, portfolio_performance_service
from app.services.module_service import ModuleId
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from mcp_server.tool_modules import TOOL_MODULES

pytestmark = pytest.mark.asyncio

_TOOL = "propose_set_holding_cost"


def _ctx(user, workspace, *, external=False) -> CallContext:
    return CallContext(
        user_id=user.id, workspace_id=workspace.id, conversation_id=uuid.uuid4(),
        external=external, role="owner",
    )


@pytest_asyncio.fixture
async def connection(session: AsyncSession, test_user, test_workspace) -> BankConnection:
    conn = BankConnection(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        provider="pluggy", external_id=f"item-{uuid.uuid4().hex[:8]}",
        institution_name="BTG", credentials={"token": "fake"}, status="active",
        settings={}, created_at=datetime.now(timezone.utc),
    )
    session.add(conn)
    await session.commit()
    return conn


def _asset(user, workspace, **fields) -> Asset:
    defaults = dict(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, currency="BRL",
        type="stock", valuation_method="manual", position=0,
    )
    return Asset(**{**defaults, **fields})


@pytest_asyncio.fixture
async def stock(session: AsyncSession, test_user, test_workspace, connection) -> Asset:
    """A stock moved from another broker: units and today's value, no cost."""
    asset = _asset(
        test_user, test_workspace, name="ALUP11", ticker="ALUP11", source="pluggy",
        connection_id=connection.id, external_id="inv-alup", units=Decimal("52"),
    )
    session.add(asset)
    await session.flush()
    session.add(AssetValue(
        asset_id=asset.id, workspace_id=test_workspace.id, amount=Decimal("1690.52"),
        date=app_today() - timedelta(days=7), source="sync",
    ))
    await session.commit()
    return asset


async def _call(session, user, workspace, holdings, *, apply=False):
    handler = REGISTRY[_TOOL].handler
    return await handler(
        session=session, ctx=_ctx(user, workspace, external=apply),
        holdings=holdings, apply=apply,
    )


async def test_registered_as_an_assets_proposal():
    assert TOOL_MODULES[_TOOL] == ModuleId.ASSETS
    assert REGISTRY[_TOOL].is_proposal


async def test_preview_then_apply_gives_the_holding_its_cost_and_gain(
    session, test_user, test_workspace, stock
):
    holdings = [{"asset_id": str(stock.id), "purchase_price": 1398.5, "purchase_date": "2024-12-31"}]
    preview = await _call(session, test_user, test_workspace, holdings)
    assert preview["kind"] == "set_holding_cost"
    item = preview["holdings"][0]
    assert item["purchase_price"] == 1398.5
    assert item["purchase_date"] == "2024-12-31"
    assert item["average_price"] == 26.89  # 1398.50 over 52 units
    assert item["gain"] == pytest.approx(292.02)
    assert "applied" not in preview
    await session.refresh(stock)
    assert stock.purchase_price is None

    applied = await _call(session, test_user, test_workspace, holdings, apply=True)
    assert applied["applied"] is True
    await session.refresh(stock)
    assert stock.purchase_price == Decimal("1398.50")
    assert stock.purchase_date == date(2024, 12, 31)

    listed = await REGISTRY["list_assets"].handler(
        session=session, ctx=_ctx(test_user, test_workspace)
    )
    row = next(a for a in listed["items"] if a["id"] == str(stock.id))
    assert row["gain_loss"] == pytest.approx(292.02)


async def test_the_next_sync_keeps_the_cost_and_writes_no_value_at_its_date(
    session, test_user, test_workspace, connection, stock
):
    holdings = [{"asset_id": str(stock.id), "purchase_price": 1398.5, "purchase_date": "2024-12-31"}]
    await _call(session, test_user, test_workspace, holdings, apply=True)

    await connection_service._upsert_asset_from_holding(
        session, stock,
        HoldingData(
            external_id="inv-alup", name="ALUP11", currency="BRL",
            current_value=Decimal("1700"), quantity=Decimal("52"),
        ),
        test_user.id, connection.id, "pluggy", test_workspace.id,
    )
    await session.commit()
    await session.refresh(stock)
    assert stock.purchase_price == Decimal("1398.50")
    assert stock.purchase_date == date(2024, 12, 31)

    # The monthly return still starts at the first value the bank reported.
    starts = await portfolio_performance_service._asset_observation_starts(
        session, [stock], app_today(), []
    )
    assert starts[str(stock.id)] == app_today() - timedelta(days=7)


async def test_refused_where_something_else_owns_the_cost(
    session, test_user, test_workspace, connection, stock
):
    manual = _asset(test_user, test_workspace, name="Apartamento", type="real_estate", source="manual")
    traded = _asset(
        test_user, test_workspace, name="PETR4", source="pluggy", connection_id=connection.id,
        external_id="inv-petr", units=Decimal("40"),
    )
    reported = _asset(
        test_user, test_workspace, name="CDB", type="investment", source="pluggy",
        connection_id=connection.id, external_id="inv-cdb",
        purchase_price=Decimal("7000"), purchase_date=date(2026, 10, 20),
    )
    session.add_all([manual, traded, reported])
    await session.flush()
    session.add(AssetTransaction(
        asset_id=traded.id, workspace_id=test_workspace.id, kind="buy", quantity=Decimal("40"),
        price=Decimal("38"), date=date(2024, 1, 2), source="pluggy",
    ))
    session.add(AssetValue(
        asset_id=reported.id, workspace_id=test_workspace.id, amount=Decimal("7000"),
        date=date(2026, 10, 20), source="sync",
    ))
    await session.commit()

    def one(asset):
        return [{"asset_id": str(asset.id), "purchase_price": 100, "purchase_date": "2024-12-31"}]

    assert "bank connection syncs" in (await _call(session, test_user, test_workspace, one(manual)))["error"]
    assert "trades" in (await _call(session, test_user, test_workspace, one(traded)))["error"]
    assert "bank reports" in (await _call(session, test_user, test_workspace, one(reported)))["error"]


async def test_refuses_a_future_date_a_duplicate_and_another_workspace(
    session, test_user, test_workspace, stock, other_workspace_for_user
):
    tomorrow = (app_today() + timedelta(days=1)).isoformat()
    future = await _call(session, test_user, test_workspace, [
        {"asset_id": str(stock.id), "purchase_price": 10, "purchase_date": tomorrow}
    ])
    assert "future" in future["error"]
    twice = await _call(session, test_user, test_workspace, [
        {"asset_id": str(stock.id), "purchase_price": 10, "purchase_date": "2024-12-31"},
        {"asset_id": str(stock.id), "purchase_price": 11, "purchase_date": "2024-12-31"},
    ])
    assert "twice" in twice["error"]
    elsewhere = await _call(session, test_user, other_workspace_for_user, [
        {"asset_id": str(stock.id), "purchase_price": 10, "purchase_date": "2024-12-31"}
    ])
    assert "not found" in elsewhere["error"]


@pytest_asyncio.fixture
async def other_workspace_for_user(session: AsyncSession, test_user):
    from app.models.workspace import Workspace, WorkspaceMember

    ws = Workspace(
        id=uuid.uuid4(), name="Outro", kind="personal", created_by_user_id=test_user.id,
        default_currency="BRL", locale="pt-BR",
    )
    session.add(ws)
    await session.flush()
    session.add(WorkspaceMember(id=uuid.uuid4(), workspace_id=ws.id, user_id=test_user.id, role="owner"))
    await session.commit()
    return ws
