"""The assistant reads what people owe you in the cash plan (ADR 0175)."""

import mcp_server.tools  # noqa: F401
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.test_person_receivables import TODAY, _owing
from tests.test_rule_people_actions import _world


async def test_the_tools_read_the_day_and_the_receivables(session, test_user, test_workspace, monkeypatch):
    account, _, _, shay = await _world(session, test_user, test_workspace)
    shay.pays_on_day = 5
    await _owing(session, test_user, test_workspace, account, shay, ["700.00"])
    await session.commit()
    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)

    groups = await REGISTRY["list_groups"].handler(session=session, ctx=ctx)
    assert {m["name"]: m["pays_on_day"] for m in groups["items"][0]["members"]}["Shay"] == 5
    assert "pays_on_day" in REGISTRY["list_groups"].description
    assert "receivables_without_date" in REGISTRY["get_cash_plan"].description
    assert "awaiting" in REGISTRY["get_free_to_spend"].description

    monkeypatch.setattr("app.services.cash_plan_service.app_today", lambda: TODAY)
    plan = await REGISTRY["get_cash_plan"].handler(session=session, ctx=ctx, months=2)
    december = next(m for m in plan["months"] if m["month"] == "2026-12-01")
    assert any(line["name"] == "Shay" for line in december["sheet"])
    assert plan["receivables_without_date"] == []
