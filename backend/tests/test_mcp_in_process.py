"""The built-in MCP server can be served by the API process (ADR 0090).

`AGENTS_MCP_IN_PROCESS` is a second switch on top of `AGENTS_ENABLED`: off,
the API mounts nothing and `/mcp` is the dedicated container's business; on,
the same router the container runs answers `POST /mcp` from the API.
"""
from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

from app.agents.config import AgentSettings
from app.agents.mcp import in_process
from app.agents.mcp.auth import mint_token


def _client(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test")


def _settings(monkeypatch, **values) -> None:
    monkeypatch.setattr(in_process, "get_agent_settings", lambda: AgentSettings(**values))


def test_the_switch_defaults_off():
    assert AgentSettings().mcp_in_process is False


def test_nothing_is_mounted_without_the_switch(monkeypatch):
    _settings(monkeypatch, enabled=True, mcp_in_process=False)
    host = FastAPI()

    assert in_process.mount_builtin_mcp(host) is False
    assert not [route for route in host.routes if getattr(route, "path", "") == "/mcp"]


def test_nothing_is_mounted_with_agents_off(monkeypatch):
    """The switch alone does not turn the module on: AGENTS_ENABLED rules."""
    _settings(monkeypatch, enabled=False, mcp_in_process=True)
    host = FastAPI()

    assert in_process.mount_builtin_mcp(host) is False
    assert not [route for route in host.routes if getattr(route, "path", "") == "/mcp"]


def test_the_api_app_does_not_serve_mcp_by_default():
    """With the suite's defaults the real API app has no /mcp route."""
    from app.main import app as api_app

    assert not [route for route in api_app.routes if getattr(route, "path", "") == "/mcp"]


@pytest.mark.asyncio
async def test_mounted_in_the_api_it_still_demands_a_token(monkeypatch):
    _settings(monkeypatch, enabled=True, mcp_in_process=True)
    host = FastAPI()
    assert in_process.mount_builtin_mcp(host) is True

    async with _client(host) as cli:
        response = await cli.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert response.status_code == 401
        # The path is exactly /mcp, not one level down.
        assert (await cli.post("/mcp/mcp", json={})).status_code == 404
        # The 2026-07-28 transport answers GET with 405.
        assert (await cli.get("/mcp")).status_code == 405


@pytest.mark.asyncio
async def test_mounted_in_the_api_it_lists_and_calls_tools(monkeypatch, test_user, test_workspace):
    from tests.conftest import TestSessionLocal
    import mcp_server.main as mcp_main

    monkeypatch.setattr(mcp_main, "async_session_maker", TestSessionLocal)
    _settings(monkeypatch, enabled=True, mcp_in_process=True)
    host = FastAPI()
    in_process.mount_builtin_mcp(host)
    headers = {"Authorization": f"Bearer {mint_token(user_id=test_user.id, external=True)}"}

    async with _client(host) as cli:
        listed = await cli.post(
            "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=headers
        )
        assert listed.status_code == 200
        names = {tool["name"] for tool in listed.json()["result"]["tools"]}
        assert {"list_accounts", "propose_categorize"} <= names

        called = await cli.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "list_accounts", "arguments": {}},
            },
            headers=headers,
        )
    result = called.json()["result"]
    assert result["isError"] is False
    assert "items" in result["structuredContent"]
