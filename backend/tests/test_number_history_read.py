"""Reading the kept top figures: the service, the route and the MCP tool (ADR 0198)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

import mcp_server.tools  # noqa: F401
from app.core.access_token_scopes import grants, required_scope
from app.core.demo_guard import allows
from app.core.config import get_settings
from app.models.number_history import NumberHistory
from app.services import number_history_service
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY, ToolInputError

VIEW = "app.api.forecast.get_card_recurring"
NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)


def _row(workspace_id, minutes, values, *, code="c1", key="k1", view=VIEW, question=None):
    return NumberHistory(
        workspace_id=workspace_id, view=view, question=question or {"scope": "all"}, question_key=key,
        values=values, code_version=code, data_version=f"d{minutes}", recorded_at=NOW + timedelta(minutes=minutes),
    )


@pytest.fixture(autouse=True)
def _screens():
    # The reads register their extractors when their routers are imported.
    import app.api.forecast  # noqa: F401

    assert number_history_service.screen_names()["get_card_recurring"] == VIEW


@pytest.mark.asyncio
async def test_records_come_newest_first_with_what_changed(client, auth_headers, session, test_workspace):
    session.add_all(
        [
            _row(test_workspace.id, 0, {"habits_active": "3", "habits_monthly_active": "100.00"}),
            _row(test_workspace.id, 10, {"habits_active": "3", "habits_monthly_active": "120.50"}),
            _row(test_workspace.id, 20, {"habits_active": "4", "habits_monthly_active": "120.50"}, code="c2"),
        ]
    )
    await session.commit()

    response = await client.get("/api/number-history?view=get_card_recurring", headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["variation_percent"] == get_settings().number_history_variation_percent
    records = response.json()["records"]
    assert [r["data_version"] for r in records] == ["d20", "d10", "d0"]
    assert records[0]["changes"] == [{"name": "habits_active", "before": "3", "after": "4"}]
    assert records[0]["code_changed"] is True  # a deploy happened in between
    assert records[1]["changes"] == [{"name": "habits_monthly_active", "before": "100.00", "after": "120.50"}]
    assert records[1]["code_changed"] is False  # same code: the data moved it
    assert records[2]["changes"] is None and records[2]["code_changed"] is None
    assert records[0]["view"] == "get_card_recurring"


@pytest.mark.asyncio
async def test_a_series_is_compared_only_with_itself(client, auth_headers, session, test_workspace):
    session.add_all(
        [
            _row(test_workspace.id, 0, {"n": "1"}, key="all"),
            _row(test_workspace.id, 5, {"n": "9"}, key="mine", question={"scope": "mine"}),
            _row(test_workspace.id, 10, {"n": "2"}, key="all"),
        ]
    )
    await session.commit()

    records = (await client.get("/api/number-history?view=get_card_recurring", headers=auth_headers)).json()["records"]

    assert records[0]["changes"] == [{"name": "n", "before": "1", "after": "2"}]
    assert records[1]["changes"] is None  # the only one of its series
    only = (
        await client.get("/api/number-history?view=get_card_recurring&question_key=mine", headers=auth_headers)
    ).json()["records"]
    assert [r["question"] for r in only] == [{"scope": "mine"}]


@pytest.mark.asyncio
async def test_pages_follow_next_before(client, auth_headers, session, test_workspace):
    session.add_all([_row(test_workspace.id, m, {"n": str(m)}) for m in range(5)])
    await session.commit()

    first = (await client.get("/api/number-history?view=get_card_recurring&limit=2", headers=auth_headers)).json()
    assert [r["values"]["n"] for r in first["records"]] == ["4", "3"]
    assert first["next_before"] is not None
    second = (
        await client.get(
            "/api/number-history", params={"view": "get_card_recurring", "limit": 2, "before": first["next_before"]},
            headers=auth_headers,
        )
    ).json()
    assert [r["values"]["n"] for r in second["records"]] == ["2", "1"]
    last = (
        await client.get(
            "/api/number-history", params={"view": "get_card_recurring", "limit": 2, "before": second["next_before"]},
            headers=auth_headers,
        )
    ).json()
    assert [r["values"]["n"] for r in last["records"]] == ["0"] and last["next_before"] is None


@pytest.mark.asyncio
async def test_another_workspaces_records_are_never_read(client, auth_headers, session, test_workspace):
    session.add(_row(test_workspace.id, 0, {"n": "mine"}))
    await session.commit()
    # A workspace id that is not this one: the foreign key is not enforced by the test database.
    session.add(_row(uuid.uuid4(), 5, {"n": "someone else's"}))
    await session.commit()

    records = (await client.get("/api/number-history?view=get_card_recurring", headers=auth_headers)).json()["records"]

    assert [r["values"]["n"] for r in records] == ["mine"]


@pytest.mark.asyncio
async def test_an_unknown_screen_is_refused_and_a_viewer_may_read(client, auth_headers, viewer_auth_headers):
    refused = await client.get("/api/number-history?view=nope", headers=auth_headers)
    assert refused.status_code == 422 and "get_card_recurring" in refused.json()["detail"]
    assert (await client.get("/api/number-history?view=get_installments", headers=viewer_auth_headers)).status_code == 200
    assert (await client.get("/api/number-history?view=get_installments")).status_code in (401, 403)


def test_the_route_is_read_only_for_a_token_and_open_to_the_demo():
    assert required_scope("GET", "/api/number-history") == "reports:read"
    assert required_scope("POST", "/api/number-history") is None  # reports is read-only: no write scope opens it
    assert grants(["reports:read"], "reports:read")
    assert not grants(["budgets:read"], "reports:read")
    assert allows("GET", "/api/number-history")


@pytest.mark.asyncio
async def test_reading_asks_the_database_once_and_never_touches_transactions(
    client, auth_headers, session, test_workspace
):
    from sqlalchemy import event

    from tests.conftest import engine

    session.add_all([_row(test_workspace.id, m, {"n": str(m)}) for m in range(30)])
    await session.commit()
    seen: list[str] = []

    def record(conn, cursor, statement, *args):
        seen.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", record)
    try:
        response = await client.get("/api/number-history?view=get_card_recurring&limit=30", headers=auth_headers)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", record)

    assert response.status_code == 200 and len(response.json()["records"]) == 30
    history_reads = [q for q in seen if "FROM number_history" in q]
    assert len(history_reads) == 1
    assert not [q for q in seen if "FROM transactions" in q]


@pytest.mark.asyncio
async def test_the_tool_answers_what_the_route_does(session, test_user, test_workspace):
    assert "get_number_history" not in __import__("mcp_server.tool_modules", fromlist=["TOOL_MODULES"]).TOOL_MODULES
    assert not REGISTRY["get_number_history"].is_proposal
    session.add_all(
        [
            _row(test_workspace.id, 0, {"habits_active": "3"}),
            _row(test_workspace.id, 10, {"habits_active": "4"}),
        ]
    )
    await session.commit()
    ctx = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4())

    result = await REGISTRY["get_number_history"].handler(session=session, ctx=ctx, view="get_card_recurring")

    assert [r["values"]["habits_active"] for r in result["records"]] == ["4", "3"]
    assert result["records"][0]["changes"] == [{"name": "habits_active", "before": "3", "after": "4"}]

    older = await REGISTRY["get_number_history"].handler(
        session=session, ctx=ctx, view="get_card_recurring", before=result["records"][0]["recorded_at"]
    )
    assert [r["values"]["habits_active"] for r in older["records"]] == ["3"]

    with pytest.raises(ToolInputError):
        await REGISTRY["get_number_history"].handler(session=session, ctx=ctx, view="nope")
    with pytest.raises(ToolInputError):
        await REGISTRY["get_number_history"].handler(session=session, ctx=ctx, view="get_installments", before="x")
