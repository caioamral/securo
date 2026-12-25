"""The assistant fills a holding's past values (ADR 0211): previewed, then applied with `apply`."""
import pytest

import mcp_server.tools  # noqa: F401
from app.providers.market_price import set_market_price_provider
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from mcp_server.tool_modules import TOOL_MODULES
from app.services.module_service import ModuleId
from tests.test_price_history_backfill import (
    AAPL,
    AAPL_FIRST_VALUE_CLOSE,
    FakeHistory,
    _market_holding,
    _values,
)

gaps = REGISTRY["get_price_history_gaps"].handler
fill = REGISTRY["propose_fill_price_history"].handler
remove = REGISTRY["propose_remove_price_history"].handler


@pytest.fixture
def provider():
    fake = FakeHistory({"AAPL": ("USD", AAPL)}, refuse=True)
    set_market_price_provider(fake)
    yield fake
    set_market_price_provider(None)


def _ctx(user, workspace, **extra):
    return CallContext(user_id=user.id, workspace_id=workspace.id, external=True, **extra)


def test_the_tools_belong_to_the_assets_module():
    for name in ("get_price_history_gaps", "propose_fill_price_history", "propose_remove_price_history"):
        assert TOOL_MODULES[name] == ModuleId.ASSETS
    assert not REGISTRY["get_price_history_gaps"].is_proposal


@pytest.mark.asyncio
async def test_a_gap_is_read_previewed_filled_and_removed(session, test_user, test_workspace, provider):
    asset = await _market_holding(session, test_user, test_workspace, first_price=AAPL_FIRST_VALUE_CLOSE)
    ctx = _ctx(test_user, test_workspace)

    read = await gaps(session=session, ctx=ctx)
    assert [(g["asset_id"], g["from"], g["to"], g["symbol"]) for g in read["gaps"]] == [
        (str(asset.id), "2026-01-05", "2026-05-31", "AAPL")
    ]

    # The preview asks the market source nothing and writes nothing.
    preview = await fill(session=session, ctx=ctx, asset_id=str(asset.id))
    assert preview["kind"] == "fill_price_history" and preview["symbol"] == "AAPL"
    assert "applied" not in preview and await _values(session, asset, "history") == []

    provider.refuse = False
    done = await fill(session=session, ctx=ctx, asset_id=str(asset.id), apply=True)
    stored = await _values(session, asset, "history")
    assert done["applied"] is True and done["filled_days"] == len(stored) > 0
    assert (await gaps(session=session, ctx=ctx))["filled_asset_ids"] == [str(asset.id)]
    assert "error" in await fill(session=session, ctx=ctx, asset_id=str(asset.id), apply=True)

    shown = await remove(session=session, ctx=ctx, asset_id=str(asset.id))
    assert shown["count"] == len(stored) and "applied" not in shown
    gone = await remove(session=session, ctx=ctx, asset_id=str(asset.id), apply=True)
    assert gone["removed"] == len(stored) and await _values(session, asset, "history") == []


@pytest.mark.asyncio
async def test_what_is_refused_stores_nothing(session, test_user, test_workspace, provider):
    provider.refuse = False
    asset = await _market_holding(session, test_user, test_workspace, first_price=AAPL_FIRST_VALUE_CLOSE * 2)
    ctx = _ctx(test_user, test_workspace)

    wrong = await fill(session=session, ctx=ctx, asset_id=str(asset.id), apply=True)
    assert wrong["status"] == "mismatch" and "error" in wrong and "applied" not in wrong
    viewer = _ctx(test_user, test_workspace, role="viewer")
    assert "applied" not in await fill(session=session, ctx=viewer, asset_id=str(asset.id), apply=True)
    assert "error" in await fill(session=session, ctx=ctx, asset_id="nope")
    assert "error" in await remove(session=session, ctx=ctx, asset_id=str(asset.id))
    assert await _values(session, asset, "history") == []
