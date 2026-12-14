"""The MCP read of the Debts screen (ADR 0126): the same service the route calls."""
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.models.account import Account
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from mcp_server.tool_modules import TOOL_MODULES
from tests.test_card_recurring import _tx

TODAY = app_today()


def test_the_debt_read_is_open_to_every_workspace():
    # Accounts is a module every workspace keeps: the tool is not gated.
    assert "get_debt_overview" not in TOOL_MODULES
    assert not REGISTRY["get_debt_overview"].is_proposal


@pytest.mark.asyncio
async def test_the_tool_answers_what_the_screen_shows(session, test_user, test_workspace):
    dad = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Pai", type="loan",
        balance=Decimal("0"), currency=test_workspace.default_currency or "BRL",
        loan_kind="other", loan_interest_rate=Decimal("0"),
    )
    session.add(dad)
    await session.flush()
    tx = _tx(test_user.id, test_workspace, dad, "Empréstimo", "2500.00", TODAY - timedelta(days=4))
    tx.currency = dad.currency
    session.add(tx)
    await session.commit()

    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4())
    result = await REGISTRY["get_debt_overview"].handler(session=session, ctx=ctx)

    assert result["with_interest"] == []
    [item] = result["without_interest"]
    assert item["kind"] == "loan" and item["name"] == "Pai"
    assert Decimal(str(item["balance"])) == Decimal("2500.00")
    assert item["open_since"] == (TODAY - timedelta(days=4)).isoformat()
    assert Decimal(str(result["summary"]["total_commitments"])) == Decimal("2500.00")


@pytest.mark.asyncio
async def test_the_tool_lists_contracts_being_paid_off(session, test_user, test_workspace):
    from tests.test_debt_contracts import _world

    await _world(session, test_user, test_workspace)
    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4())
    result = await REGISTRY["get_debt_overview"].handler(session=session, ctx=ctx)

    contracts = {item["name"]: item for item in result["contracts"]}
    assert set(contracts) == {"Lote na planta", "Consórcio com carta", "Consórcio aberto", "Fundo de startups"}
    assert contracts["Lote na planta"]["kind"] == "contract"
    assert Decimal(str(contracts["Lote na planta"]["unscheduled"])) == Decimal("7000.00")
    assert Decimal(str(result["summary"]["total_contracts"])) == Decimal("88000.00")


@pytest.mark.asyncio
async def test_the_tool_lists_the_monthly_cost_item_by_item(session, test_user, test_workspace):
    from tests.test_debt_contracts import _world

    await _world(session, test_user, test_workspace)
    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4())
    result = await REGISTRY["get_debt_overview"].handler(session=session, ctx=ctx)

    parts = result["monthly_cost_parts"]
    assert {p["group"] for p in parts} == {"contracts"}
    assert sum(Decimal(str(p["amount"])) for p in parts) == Decimal(str(result["summary"]["monthly_cost"]))
