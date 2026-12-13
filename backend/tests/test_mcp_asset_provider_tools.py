"""MCP tools for what a connection reports about synced holdings, and the
switch that imports their trades."""
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

import mcp_server.tools  # noqa: F401
from app.models.asset import PROVIDER_VALUE_DATE_METADATA_KEY, Asset
from app.models.bank_connection import BankConnection
from app.models.workspace import Workspace, WorkspaceMember
from app.services import connection_service
from app.services.module_service import ModuleId
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from mcp_server.tool_modules import TOOL_MODULES

pytestmark = pytest.mark.asyncio

_TOOLS = (
    "get_asset_provider_details",
    "get_holding_trade_import_status",
    "propose_enable_holding_trade_import",
)


def _ctx(test_user, test_workspace, *, external=False, role="owner") -> CallContext:
    return CallContext(
        user_id=test_user.id,
        workspace_id=test_workspace.id,
        conversation_id=uuid.uuid4(),
        external=external,
        role=role,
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


@pytest_asyncio.fixture
async def other_workspace(session: AsyncSession, test_user) -> Workspace:
    ws = Workspace(
        id=uuid.uuid4(), name="Outro", kind="personal", created_by_user_id=test_user.id,
        default_currency="BRL", locale="pt-BR",
    )
    session.add(ws)
    await session.flush()
    session.add(WorkspaceMember(id=uuid.uuid4(), workspace_id=ws.id, user_id=test_user.id, role="owner"))
    await session.commit()
    return ws


def _asset(test_user, test_workspace, **fields) -> Asset:
    defaults = dict(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        currency="BRL", type="investment", valuation_method="manual", position=0,
    )
    return Asset(**{**defaults, **fields})


@pytest_asyncio.fixture
async def synced(session: AsyncSession, test_user, test_workspace, connection) -> tuple[Asset, Asset]:
    cdb = _asset(
        test_user, test_workspace, name="CDB BANCO X", source="pluggy",
        connection_id=connection.id, external_id="inv-cdb",
        external_metadata={
            "type": "FIXED_INCOME", "subtype": "CDB", "rate": 110, "rateType": "CDI",
            "fixedAnnualRate": None, "issuer": "BANCO X", "issueDate": "2025-01-02",
            "owner": "Fulano de Tal", "number": "123-4",
            "institution": {"name": "BTG", "id": "x"},
            PROVIDER_VALUE_DATE_METADATA_KEY: "2026-12-10",
        },
    )
    stock = _asset(
        test_user, test_workspace, name="PETR4", source="pluggy",
        connection_id=connection.id, external_id="inv-petr",
        units=Decimal("40"),
        external_metadata={"type": "EQUITY", "subtype": "STOCK", "code": "PETR4"},
    )
    manual = _asset(test_user, test_workspace, name="Apartamento", type="real_estate", source="manual")
    session.add_all([cdb, stock, manual])
    await session.commit()
    return cdb, stock


async def test_tools_registered_and_gated_by_the_assets_module():
    for name in _TOOLS:
        assert TOOL_MODULES[name] == ModuleId.ASSETS
    assert REGISTRY["propose_enable_holding_trade_import"].is_proposal
    assert not REGISTRY["get_asset_provider_details"].is_proposal
    assert not REGISTRY["get_holding_trade_import_status"].is_proposal


async def test_provider_details_show_rate_indexer_and_ticker_but_not_personal_fields(
    session, test_user, test_workspace, synced
):
    cdb, stock = synced
    handler = REGISTRY["get_asset_provider_details"].handler
    result = await handler(session=session, ctx=_ctx(test_user, test_workspace))
    by_name = {item["name"]: item for item in result["items"]}
    assert set(by_name) == {"CDB BANCO X", "PETR4"}  # the hand-kept one is left out
    details = by_name["CDB BANCO X"]
    assert details["provider"] == {
        "type": "FIXED_INCOME", "subtype": "CDB", "rate": 110, "rateType": "CDI",
        "fixedAnnualRate": None, "issuer": "BANCO X", "issueDate": "2025-01-02",
        "institution_name": "BTG",
    }
    assert details["other_keys"] == ["number", "owner"]
    assert "Fulano" not in str(result)
    assert details["provider_value_date"] == "2026-12-10"
    assert by_name["PETR4"]["provider"]["code"] == "PETR4"

    narrowed = await handler(
        session=session, ctx=_ctx(test_user, test_workspace), asset_ids=[str(stock.id)]
    )
    assert [item["name"] for item in narrowed["items"]] == ["PETR4"]
    bad = await handler(session=session, ctx=_ctx(test_user, test_workspace), asset_ids=["x"])
    assert "error" in bad


async def test_provider_details_stay_in_the_workspace(
    session, test_user, test_workspace, synced, other_workspace
):
    handler = REGISTRY["get_asset_provider_details"].handler
    ctx = CallContext(user_id=test_user.id, workspace_id=other_workspace.id, conversation_id=uuid.uuid4())
    result = await handler(session=session, ctx=ctx)
    assert result["items"] == []


async def test_status_then_preview_then_apply(session, test_user, test_workspace, connection, synced):
    status = REGISTRY["get_holding_trade_import_status"].handler
    propose = REGISTRY["propose_enable_holding_trade_import"].handler

    before = await status(session=session, ctx=_ctx(test_user, test_workspace))
    assert before == {"has_synced_holdings": True, "enabled": False, "issues": []}

    preview = await propose(session=session, ctx=_ctx(test_user, test_workspace))
    assert preview["kind"] == "enable_holding_trade_import"
    assert preview["connections"] == [{"id": str(connection.id), "institution_name": "BTG"}]
    assert "applied" not in preview
    await session.refresh(connection)
    assert not connection_service.imports_holding_trades(connection)

    applied = await propose(
        session=session, ctx=_ctx(test_user, test_workspace, external=True), apply=True
    )
    assert applied["applied"] is True and applied["enabled"] is True
    await session.refresh(connection)
    assert connection_service.imports_holding_trades(connection)

    again = await propose(session=session, ctx=_ctx(test_user, test_workspace, external=True), apply=True)
    assert "already on" in again["error"]


async def test_only_the_owner_switches_it_on(session, test_user, test_workspace, connection, synced):
    propose = REGISTRY["propose_enable_holding_trade_import"].handler
    result = await propose(
        session=session, ctx=_ctx(test_user, test_workspace, external=True, role="editor"), apply=True
    )
    assert "only the workspace owner" in result["error"]
    await session.refresh(connection)
    assert not connection_service.imports_holding_trades(connection)


async def test_nothing_to_switch_on_without_synced_holdings(session, test_user, test_workspace):
    propose = REGISTRY["propose_enable_holding_trade_import"].handler
    result = await propose(session=session, ctx=_ctx(test_user, test_workspace))
    assert "no bank connection syncs holdings" in result["error"]
