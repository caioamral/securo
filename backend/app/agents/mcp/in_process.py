"""Serve the built-in MCP server from the API process (ADR 0090).

The MCP surface is a router (`mcp_server.main.router`) so that another
FastAPI process can include it. This is the one place the API does: behind
`AGENTS_MCP_IN_PROCESS`, on top of `AGENTS_ENABLED`, so an install that does
not ask for it imports, mounts and exposes nothing (ADR 0004).

The signing key needs no check of its own here: `app.main.lifespan` already
refuses to start with agents on and an unsafe key (issue #1174), and the
router's handler answers a 500 if it is ever reached without that check.
"""
from __future__ import annotations

import logging

from fastapi import FastAPI

from app.agents.config import get_agent_settings

logger = logging.getLogger(__name__)


def mount_builtin_mcp(application: FastAPI) -> bool:
    """Include the MCP router in `application` when the switch is on.

    Returns whether it was mounted. Paths stay absolute (`POST /mcp`): that
    is the contract clients and the Helm ingress are wired to.
    """
    settings = get_agent_settings()
    if not (settings.enabled and settings.mcp_in_process):
        return False

    from mcp_server.main import router as mcp_router

    application.include_router(mcp_router)
    logger.info("Built-in MCP server mounted in the API process at /mcp")
    return True
