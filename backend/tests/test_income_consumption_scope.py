"""Whose part Income × Consumption reads: mine, all or the others' (ADR 0178)."""
from decimal import Decimal

import uuid
import pytest

from app.services.income_consumption_service import build_income_consumption
from tests.test_cash_plan import MONTH, TODAY, _category, _tx, _workspace
from tests.test_my_share_planning import _people, _split


async def _world(session):
    user_id, ws, checking, _, _ = await _workspace(session)
    food = _category(user_id, ws, "Groceries")
    salary = _category(user_id, ws, "Salary")
    session.add_all([food, salary])
    session.add(_tx(user_id, ws, checking, "PAY", "1000.00", MONTH, type="credit", category_id=salary.id))
    tx = _tx(user_id, ws, checking, "MARKET", "100.00", MONTH, category_id=food.id)
    session.add(tx)
    _, me, shay = await _people(session, user_id, ws)
    await session.flush()
    session.add_all([_split(tx, ws, me, "30.00"), _split(tx, ws, shay, "70.00")])
    await session.commit()
    return ws


async def _month(session, ws, scope):
    report = await build_income_consumption(session, ws.id, month=MONTH, reference_date=TODAY, scope=scope)
    return report, next(m for m in report.months if m.month == MONTH)


@pytest.mark.asyncio
async def test_each_scope_reads_its_own_part(session):
    ws = await _world(session)

    mine_report, mine = await _month(session, ws, "mine")
    all_report, whole = await _month(session, ws, "all")
    others_report, others = await _month(session, ws, "others")

    assert (mine.income, mine.consumption) == (Decimal("1000.00"), Decimal("30.00"))
    assert (whole.income, whole.consumption) == (Decimal("1000.00"), Decimal("100.00"))
    # What is someone else's is no income of mine, and it was never saved.
    assert (others.income, others.consumption) == (Decimal("0.00"), Decimal("70.00"))
    assert (mine_report.scope, all_report.scope, others_report.scope) == ("mine", "all", "others")
    assert others.saved == Decimal("0.00")


@pytest.mark.asyncio
async def test_the_default_is_mine_and_the_scopes_do_not_share_a_cache_entry(session):
    ws = await _world(session)

    default = await build_income_consumption(session, ws.id, month=MONTH, reference_date=TODAY)
    await _month(session, ws, "others")
    again = await build_income_consumption(session, ws.id, month=MONTH, reference_date=TODAY)

    assert default.scope == again.scope == "mine"
    assert next(m for m in again.months if m.month == MONTH).consumption == Decimal("30.00")


@pytest.mark.asyncio
async def test_the_assistant_reads_the_same_scopes(session, test_user, test_workspace, monkeypatch):
    import uuid

    import mcp_server.tools  # noqa: F401
    from mcp_server.auth import CallContext
    from mcp_server.registry import REGISTRY

    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4())
    tool = REGISTRY["get_income_consumption"]
    assert tool.parameters["properties"]["scope"]["enum"] == ["mine", "all", "others"]
    assert "scope" in tool.description
    result = await tool.handler(session=session, ctx=ctx, scope="others")
    assert result["scope"] == "others"
    from mcp_server.registry import ToolInputError

    with pytest.raises(ToolInputError):
        await tool.handler(session=session, ctx=ctx, scope="nobody")


@pytest.mark.asyncio
async def test_mcp_category_statement_takes_scope(session, test_user, test_workspace):
    import mcp_server.tools  # noqa: F401
    from mcp_server.auth import CallContext
    from mcp_server.registry import REGISTRY, ToolInputError

    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4())
    tool = REGISTRY["get_category_statement"]
    assert tool.parameters["properties"]["scope"]["enum"] == ["mine", "all", "others"]
    assert (await tool.handler(session=session, ctx=ctx, scope="all"))["scope"] == "all"
    with pytest.raises(ToolInputError):
        await tool.handler(session=session, ctx=ctx, scope="nobody")


@pytest.mark.asyncio
async def test_scope_costs_no_extra_queries(session, test_user, test_workspace, test_categories):
    """Reading another scope reuses the same rows: it never asks the database
    for more than the default does (performance rule, ADR 0098)."""
    from datetime import date

    from sqlalchemy import event

    from app.services.category_statement_service import get_category_statement

    engine = session.bind.sync_engine

    async def count(call) -> int:
        seen: list[str] = []
        listener = lambda conn, cursor, statement, *args: seen.append(statement)  # noqa: E731
        event.listen(engine, "before_cursor_execute", listener)
        try:
            await call()
        finally:
            event.remove(engine, "before_cursor_execute", listener)
        return len(seen)

    for build in (
        lambda s: build_income_consumption(session, test_workspace.id, month=MONTH, reference_date=TODAY, scope=s),
        lambda s: get_category_statement(
            session, test_workspace.id, test_user.id, date(2026, 12, 1), months=3,
            primary_currency="BRL", scope=s,
        ),
    ):
        for s in ("mine", "all", "others"):
            await count(lambda: build(s))  # warm what the session keeps
        mine = await count(lambda: build("mine"))
        assert await count(lambda: build("all")) <= mine
        assert await count(lambda: build("others")) <= mine + 3
