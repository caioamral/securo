"""The MCP switch for counting a provider reserve in net worth (ADR 0146)."""
import uuid
from decimal import Decimal

import pytest

import mcp_server.tools  # noqa: F401
from app.models.account import Account
from app.models.account_reserved_balance import AccountReservedBalance
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

pytestmark = pytest.mark.asyncio

_TOOL = "propose_set_reserved_balance_net_worth"


def _ctx(user, workspace, *, external=False) -> CallContext:
    return CallContext(
        user_id=user.id, workspace_id=workspace.id, conversation_id=uuid.uuid4(),
        external=external, role="owner",
    )


async def _setup(session, user, workspace):
    account = Account(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id,
        name="Mercado Pago", type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(account)
    reserve = AccountReservedBalance(
        id=uuid.uuid4(), workspace_id=workspace.id, account_id=account.id,
        external_id="casamento", name="Casamento", currency="BRL", amount=Decimal("63159.61"),
    )
    session.add(reserve)
    await session.commit()
    return account, reserve


async def _call(session, user, workspace, reserves, *, apply=False):
    return await REGISTRY[_TOOL].handler(
        session=session, ctx=_ctx(user, workspace, external=apply),
        reserves=reserves, apply=apply,
    )


async def test_preview_leaves_them_off_then_apply_switches_several_on(
    session, test_user, test_workspace
):
    account, reserve = await _setup(session, test_user, test_workspace)
    other = AccountReservedBalance(
        id=uuid.uuid4(), workspace_id=test_workspace.id, account_id=account.id,
        external_id="macbook", name="Macbook", currency="BRL", amount=Decimal("6640.72"),
    )
    session.add(other)
    await session.commit()
    assert REGISTRY[_TOOL].is_proposal
    asks = [
        {"reserved_id": str(reserve.id), "counts_in_net_worth": True},
        {"reserved_id": str(other.id), "counts_in_net_worth": True},
    ]

    preview = await _call(session, test_user, test_workspace, asks)
    assert preview["kind"] == "set_reserved_balance_net_worth"
    assert [r["previous_counts_in_net_worth"] for r in preview["reserves"]] == [False, False]
    assert "applied" not in preview
    await session.refresh(reserve)
    assert reserve.counts_in_net_worth is False

    applied = await _call(session, test_user, test_workspace, asks, apply=True)
    assert applied["applied"] is True
    await session.refresh(reserve)
    await session.refresh(other)
    assert reserve.counts_in_net_worth is True and other.counts_in_net_worth is True

    listed = await REGISTRY["list_accounts"].handler(
        session=session, ctx=_ctx(test_user, test_workspace)
    )
    item = next(a for a in listed["items"] if a["id"] == str(account.id))
    ids = {b["id"] for b in item["reserved_balances"]}
    assert ids == {str(reserve.id), str(other.id)}
    assert all(b["counts_in_net_worth"] for b in item["reserved_balances"])


async def test_unknown_reserve_is_refused(session, test_user, test_workspace):
    await _setup(session, test_user, test_workspace)
    result = await _call(
        session, test_user, test_workspace,
        [{"reserved_id": str(uuid.uuid4()), "counts_in_net_worth": True}],
    )
    assert "error" in result
