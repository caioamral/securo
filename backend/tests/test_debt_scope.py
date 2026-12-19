"""Whose part Debts reads: all, mine or others (ADR 0180)."""
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import event

from app.services.debt_overview_service import build_debt_overview
from tests.test_card_bills import TODAY
from tests.test_recurring_scope import _world


def _magazine(report):
    return next((i for i in report.without_interest if i.kind == "installments"), None)


@pytest.mark.asyncio
async def test_debts_read_each_part_of_a_split_installment_purchase(session):
    ws, _ = await _world(session)
    whole = await build_debt_overview(session, ws.id, reference_date=TODAY)
    mine = await build_debt_overview(session, ws.id, reference_date=TODAY, scope="mine")
    others = await build_debt_overview(session, ws.id, reference_date=TODAY, scope="others")
    assert (whole.scope, mine.scope, others.scope) == ("all", "mine", "others")

    w, m, o = _magazine(whole), _magazine(mine), _magazine(others)
    assert w and m and o
    assert w.balance == Decimal("1200.00")
    assert m.balance == o.balance == Decimal("600.00")
    # Both parts and who the others are, whatever the scope.
    for item in (w, m, o):
        assert item.mine_balance == item.others_balance == Decimal("600.00")
        assert item.others == ["Shay"]
    # The top totals follow the scope, and the parts add up to the whole.
    assert mine.summary.total_commitments + others.summary.total_commitments == whole.summary.total_commitments
    assert mine.summary.monthly_cost + others.summary.monthly_cost == whole.summary.monthly_cost
    assert [p.amount for p in mine.monthly_cost_parts] == [p.amount for p in others.monthly_cost_parts] == [
        Decimal("150.00")
    ]


@pytest.mark.asyncio
async def test_debts_of_others_hold_only_what_is_split(session):
    """Loans, cards, overdrafts and contracts are the person's own."""
    ws, _ = await _world(session)
    others = await build_debt_overview(session, ws.id, reference_date=TODAY, scope="others")
    assert others.with_interest == [] and others.contracts == []
    assert all(i.kind == "installments" for i in others.without_interest)


@pytest.mark.asyncio
async def test_the_scope_costs_a_flat_number_of_queries(session):
    ws, _ = await _world(session)
    engine = session.bind.sync_engine

    async def count(scope) -> int:
        seen: list[str] = []
        listener = lambda conn, cursor, statement, *args: seen.append(statement)  # noqa: E731
        event.listen(engine, "before_cursor_execute", listener)
        try:
            await build_debt_overview(session, ws.id, reference_date=TODAY, scope=scope)
        finally:
            event.remove(engine, "before_cursor_execute", listener)
        return len(seen)

    for s in ("all", "mine", "others"):
        await count(s)  # warm what the session keeps
    whole = await count("all")
    # The owners cost the same for every scope: the rows asked about are the split ones.
    assert await count("mine") == whole
    assert await count("others") <= whole


@pytest.mark.asyncio
async def test_the_route_and_the_assistant_take_a_scope(client, auth_headers, session, test_user, test_workspace):
    for scope in ("all", "mine", "others"):
        ok = await client.get("/api/forecast/debts", params={"scope": scope}, headers=auth_headers)
        assert ok.status_code == 200, ok.text
        assert ok.json()["scope"] == scope
    assert (await client.get("/api/forecast/debts", params={"scope": "x"}, headers=auth_headers)).status_code == 422

    import mcp_server.tools  # noqa: F401
    from mcp_server.auth import CallContext
    from mcp_server.registry import REGISTRY, ToolInputError

    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4())
    tool = REGISTRY["get_debt_overview"]
    assert tool.parameters["properties"]["scope"]["enum"] == ["all", "mine", "others"]
    assert (await tool.handler(session=session, ctx=ctx, scope="others"))["scope"] == "others"
    with pytest.raises(ToolInputError):
        await tool.handler(session=session, ctx=ctx, scope="x")
