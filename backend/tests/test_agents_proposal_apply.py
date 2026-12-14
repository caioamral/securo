"""The card of a proposal that is applied by running its tool (ADR 0161).

`POST /api/agents/proposals/apply` runs the proposal tool again with
`apply=true`, as an external MCP client would. These tests pin that the card and
the MCP write the same thing, that a reader cannot apply and that only the
listed tools go through.
"""
import re
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

import mcp_server.tools  # noqa: F401
from app.agents.api.proposals import APPLIED_BY_THE_TOOL
from app.models.category import Category
from mcp_server.registry import REGISTRY

URL = "/api/agents/proposals/apply"


async def _category(session, test_user, test_workspace, name="Mercado"):
    cat = Category(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name=name, icon="circle-help", color="#6B7280",
    )
    session.add(cat)
    await session.commit()
    return cat.id


def test_every_listed_tool_is_a_registered_proposal():
    for name in APPLIED_BY_THE_TOOL:
        assert name in REGISTRY, name
        assert REGISTRY[name].is_proposal, name
        assert "apply" in REGISTRY[name].parameters["properties"], name


def test_the_list_is_the_kinds_the_frontend_has_no_rest_card_for():
    kinds = {name.removeprefix("propose_") for name in APPLIED_BY_THE_TOOL}
    source = (
        Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "agent-proposals.ts"
    )
    if not source.exists():
        pytest.skip("needs the frontend sources")
    known = set(re.findall(r"'(\w+)'", source.read_text()))
    assert kinds <= known, f"no card for {sorted(kinds - known)}"


async def test_the_card_applies_what_the_mcp_would(client, auth_headers, session, test_user, test_workspace):
    cat_id = await _category(session, test_user, test_workspace)
    res = await client.post(
        URL,
        json={"tool": "propose_update_category", "arguments": {"category_id": str(cat_id), "name": "Supermercado"}},
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text
    assert res.json()["data"]["applied"] is True
    session.expire_all()
    row = (await session.execute(select(Category).where(Category.id == cat_id))).scalar_one()
    assert row.name == "Supermercado"


async def test_a_reader_cannot_apply(client, viewer_auth_headers, session, test_user, test_workspace):
    cat_id = await _category(session, test_user, test_workspace)
    res = await client.post(
        URL,
        json={"tool": "propose_update_category", "arguments": {"category_id": str(cat_id), "name": "X"}},
        headers=viewer_auth_headers,
    )
    assert res.status_code == 403
    session.expire_all()
    row = (await session.execute(select(Category).where(Category.id == cat_id))).scalar_one()
    assert row.name == "Mercado"


async def test_a_tool_off_the_list_is_refused(client, auth_headers):
    res = await client.post(URL, json={"tool": "propose_create_category", "arguments": {"name": "A"}}, headers=auth_headers)
    assert res.status_code == 422
    res = await client.post(URL, json={"tool": "list_accounts", "arguments": {}}, headers=auth_headers)
    assert res.status_code == 422


async def test_bad_arguments_are_a_422_not_a_crash(client, auth_headers):
    res = await client.post(
        URL, json={"tool": "propose_update_category", "arguments": {"nonsense": 1}}, headers=auth_headers
    )
    assert res.status_code == 422


async def test_the_tool_error_comes_back_for_the_card_to_show(client, auth_headers):
    res = await client.post(
        URL,
        json={"tool": "propose_update_category", "arguments": {"category_id": str(uuid.uuid4()), "name": "A"}},
        headers=auth_headers,
    )
    assert res.status_code == 200
    assert res.json()["data"]["error"] == "category not found"
