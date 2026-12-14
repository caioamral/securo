"""The assistant marks credits as money back from an asset, and sets its group size (ADR 0146)."""
import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

import mcp_server.tools  # noqa: F401
from app.models.account import Account
from app.models.asset import Asset
from app.models.asset_income import AssetIncome
from app.models.transaction import Transaction
from app.services.module_service import ModuleId
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from mcp_server.tool_modules import TOOL_MODULES

pytestmark = pytest.mark.asyncio


def _ctx(user, workspace, *, external=False) -> CallContext:
    return CallContext(
        user_id=user.id, workspace_id=workspace.id, conversation_id=uuid.uuid4(),
        external=external, role="owner",
    )


async def _world(session, user, workspace):
    account = Account(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name="Conta",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    asset = Asset(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name="Isoalavanca",
        type="consortium", currency="BRL", valuation_method="contributions",
        purchase_date=date(2026, 10, 19), purchase_price=Decimal("0"), position=0, group_quotas=24,
    )
    session.add_all([account, asset])
    await session.flush()

    def tx(description, amount, kind, **fields):
        row = Transaction(
            id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=account.id,
            description=description, amount=Decimal(amount), currency="BRL", date=date(2026, 11, 20),
            effective_date=date(2026, 11, 20), type=kind, source="manual", status="posted", **fields,
        )
        session.add(row)
        return row

    drawn = tx("PIX RECEBIDO GRUPO ISOALAVANCA", "4000", "credit")
    spend = tx("MERCADO", "200", "debit")
    await session.commit()
    return asset, drawn, spend


async def test_registered_under_the_assets_module():
    assert TOOL_MODULES["get_asset_received"] == ModuleId.ASSETS
    assert TOOL_MODULES["propose_mark_asset_received"] == ModuleId.ASSETS
    assert REGISTRY["propose_mark_asset_received"].is_proposal
    assert not REGISTRY["get_asset_received"].is_proposal


async def test_search_preview_apply_and_unmark(session, test_user, test_workspace):
    asset, drawn, spend = await _world(session, test_user, test_workspace)
    read = REGISTRY["get_asset_received"].handler
    propose = REGISTRY["propose_mark_asset_received"].handler
    ctx = _ctx(test_user, test_workspace)
    ext = _ctx(test_user, test_workspace, external=True)
    asset_id, drawn_id, spend_id = str(asset.id), str(drawn.id), str(spend.id)

    found = await read(session=session, ctx=ctx, asset_id=asset_id, search="grupo")
    assert found["group_quotas"] == 24 and found["items"] == []
    assert [c["transaction_id"] for c in found["candidates"]] == [drawn_id]

    preview = await propose(session=session, ctx=ctx, asset_id=asset_id, transaction_ids=[drawn_id])
    assert preview["kind"] == "mark_asset_received"
    assert float(preview["received_after"]["total"]) == 4000
    assert "applied" not in preview
    assert (await session.execute(select(AssetIncome))).first() is None  # the dry run wrote nothing

    applied = await propose(
        session=session, ctx=ext,
        asset_id=asset_id, transaction_ids=[drawn_id], apply=True,
    )
    assert applied["applied"] is True
    row = (await session.execute(select(AssetIncome))).scalar_one()
    assert (row.kind, row.source) == ("distribution", "manual")

    shown = await read(session=session, ctx=ctx, asset_id=asset_id)
    assert [i["transaction_id"] for i in shown["items"]] == [drawn_id]

    refused = await propose(session=session, ctx=ctx, asset_id=asset_id, transaction_ids=[spend_id])
    assert "came in" in refused["error"]

    gone = await propose(
        session=session, ctx=ext,
        asset_id=asset_id, transaction_ids=[drawn_id], unmark=True, apply=True,
    )
    assert gone["applied"] is True
    assert (await session.execute(select(AssetIncome))).first() is None
    again = await propose(session=session, ctx=ctx, asset_id=asset_id, transaction_ids=[drawn_id], unmark=True)
    assert "not marked" in again["error"]


async def test_group_quotas_through_the_asset_proposals(session, test_user, test_workspace):
    asset, _, _ = await _world(session, test_user, test_workspace)
    ctx = _ctx(test_user, test_workspace, external=True)
    update = REGISTRY["propose_update_asset"].handler
    result = await update(session=session, ctx=ctx, asset_id=str(asset.id), group_quotas=30, apply=True)
    assert result["applied"] is True
    await session.refresh(asset)
    assert asset.group_quotas == 30
    half = await update(session=session, ctx=ctx, asset_id=str(asset.id), held_quotas=0.5, apply=True)
    assert half["applied"] is True and half["changes"]["held_quotas"] == 0.5
    await session.refresh(asset)
    assert asset.held_quotas == Decimal("0.50")
    cleared = await update(session=session, ctx=ctx, asset_id=str(asset.id), group_quotas=0, apply=True)
    assert cleared["applied"] is True
    await session.refresh(asset)
    assert asset.group_quotas is None

    created = await REGISTRY["propose_create_asset"].handler(
        session=session, ctx=ctx, name="Outro grupo", type="consortium",
        valuation_method="contributions", purchase_price=0, group_quotas=12, apply=True,
    )
    assert created["applied"] is True and created["proposed"]["group_quotas"] == 12
    listed = await REGISTRY["list_assets"].handler(session=session, ctx=ctx)
    assert {a["name"]: a["group_quotas"] for a in listed["items"]}["Outro grupo"] == 12
    bad = await REGISTRY["propose_create_asset"].handler(
        session=session, ctx=ctx, name="Ruim", type="consortium", group_quotas=0,
    )
    assert "group_quotas" in bad["error"]
