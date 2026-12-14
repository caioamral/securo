"""MCP proposal that says what holdings are, and the classification in list_assets."""
import uuid
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

import mcp_server.tools  # noqa: F401
from app.models.asset import Asset
from app.models.workspace import Workspace, WorkspaceMember
from app.services.module_service import ModuleId
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from mcp_server.tool_modules import TOOL_MODULES

pytestmark = pytest.mark.asyncio


def _ctx(test_user, test_workspace, *, external=False) -> CallContext:
    return CallContext(
        user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4(),
        external=external, role="owner",
    )


def _asset(test_user, workspace_id, **fields) -> Asset:
    defaults = dict(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=workspace_id, currency="BRL",
        type="investment", valuation_method="manual", position=0, source="pluggy",
    )
    return Asset(**{**defaults, **fields})


@pytest_asyncio.fixture
async def holdings(session: AsyncSession, test_user, test_workspace) -> tuple[Asset, Asset]:
    cdb = _asset(test_user, test_workspace.id, name="CDB - MERCADO CREDITO")
    ltn = _asset(test_user, test_workspace.id, name="Tesouro Prefixado 2027 (LTN)")
    session.add_all([cdb, ltn])
    await session.commit()
    return cdb, ltn


async def _call(session, ctx, **kwargs):
    return await REGISTRY["propose_classify_assets"].handler(session=session, ctx=ctx, **kwargs)


async def test_registered_as_an_assets_proposal():
    assert REGISTRY["propose_classify_assets"].is_proposal
    assert TOOL_MODULES["propose_classify_assets"] == ModuleId.ASSETS


async def test_list_assets_tells_the_class_and_where_it_came_from(session, test_user, test_workspace, holdings):
    result = await REGISTRY["list_assets"].handler(session=session, ctx=_ctx(test_user, test_workspace))
    by_name = {item["name"]: item for item in result["items"]}
    ltn = by_name["Tesouro Prefixado 2027 (LTN)"]
    assert ltn["classification"]["asset_class"] == "rf_pre"
    assert ltn["classification"]["source"] == "name"
    assert ltn["source"] == "pluggy"
    assert by_name["CDB - MERCADO CREDITO"]["classification"]["asset_class"] == "other"


async def test_preview_changes_nothing_and_apply_sets_the_fields(session, test_user, test_workspace, holdings):
    cdb, _ = holdings
    item = {"asset_id": str(cdb.id), "indexer": "cdi", "indexer_pct": 105}
    preview = await _call(session, _ctx(test_user, test_workspace), items=[item])
    assert "applied" not in preview
    (change,) = preview["changes"]
    assert change["before"]["asset_class"] == "other"
    assert change["after"]["asset_class"] == "rf_pos"
    assert change["after"]["indexer_pct"] == 105.0
    await session.refresh(cdb)
    assert cdb.indexer is None and cdb.asset_class is None

    applied = await _call(session, _ctx(test_user, test_workspace, external=True), items=[item], apply=True)
    assert applied["applied"] is True
    await session.refresh(cdb)
    assert (cdb.indexer, cdb.indexer_pct) == ("cdi", Decimal("105.0000"))

    again = await _call(session, _ctx(test_user, test_workspace, external=True), items=[item], apply=True)
    assert "nothing to change" in again["error"]

    cleared = await _call(
        session, _ctx(test_user, test_workspace, external=True),
        items=[{"asset_id": str(cdb.id), "clear": True}], apply=True,
    )
    assert cleared["changes"][0]["after"]["asset_class"] == "other"
    await session.refresh(cdb)
    assert cdb.indexer is None and cdb.indexer_pct is None


@pytest.mark.parametrize(
    ("item", "message"),
    [
        ({"asset_class": "gold"}, "unknown asset_class"),
        ({"indexer": "libor"}, "unknown indexer"),
        ({"indexer_pct": 5000}, "between"),
        ({"fixed_rate": "x"}, "must be a number"),
        ({"clear": True, "indexer": "cdi"}, "clear cannot"),
        ({}, "nothing to set"),
    ],
)
async def test_invalid_items_are_refused(session, test_user, test_workspace, holdings, item, message):
    result = await _call(
        session, _ctx(test_user, test_workspace), items=[{"asset_id": str(holdings[0].id), **item}],
    )
    assert message in result["error"]


async def test_a_holding_of_another_workspace_is_not_found(session: AsyncSession, test_user, test_workspace):
    other = Workspace(
        id=uuid.uuid4(), name="Outro", kind="personal", created_by_user_id=test_user.id,
        default_currency="BRL", locale="pt-BR",
    )
    session.add(other)
    await session.flush()
    session.add(WorkspaceMember(id=uuid.uuid4(), workspace_id=other.id, user_id=test_user.id, role="owner"))
    foreign = _asset(test_user, other.id, name="Alheio")
    session.add(foreign)
    await session.commit()
    result = await _call(
        session, _ctx(test_user, test_workspace, external=True),
        items=[{"asset_id": str(foreign.id), "asset_class": "funds"}], apply=True,
    )
    assert result["error"] == "asset not found"
    await session.refresh(foreign)
    assert foreign.asset_class is None


async def test_list_assets_holds_any_fixed_income_with_a_date_to_it(session, test_user, test_workspace):
    """Any fixed income with a date ahead is `until_maturity`, a CDB a few months
    from its date included; one with no date stays `liquid` (ADR 0152), and the
    tool says so."""
    from datetime import timedelta

    from app.core.app_clock import app_today

    today = app_today()
    session.add_all([
        _asset(test_user, test_workspace.id, name="Tesouro Prefixado 2027 (LTN)", maturity_date=today + timedelta(days=60)),
        _asset(test_user, test_workspace.id, name="Tesouro IPCA+ 2035", maturity_date=today + timedelta(days=900)),
        _asset(test_user, test_workspace.id, name="Tesouro Selic 2027", maturity_date=today + timedelta(days=120)),
        _asset(test_user, test_workspace.id, name="CDB X", indexer="cdi", maturity_date=today + timedelta(days=120)),
        _asset(test_user, test_workspace.id, name="CDB sem data", indexer="cdi"),
    ])
    await session.commit()
    result = await REGISTRY["list_assets"].handler(session=session, ctx=_ctx(test_user, test_workspace))
    liquidity = {item["name"]: item["classification"]["liquidity"] for item in result["items"]}
    assert liquidity == {
        "Tesouro Prefixado 2027 (LTN)": "until_maturity",
        "Tesouro IPCA+ 2035": "until_maturity",
        "Tesouro Selic 2027": "until_maturity",
        "CDB X": "until_maturity",
        "CDB sem data": "liquid",
    }
    assert "ADR 0152" in REGISTRY["list_assets"].description
    assert "ADR 0152" in REGISTRY["get_portfolio_allocation"].description
