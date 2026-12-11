"""The agent that suggests categories for what no rule matched (ADR 0076, 0083).

Reads the waiting list of the rules page, with the agent's confidence, and
proposes accepting suggestions. Part of the agents module: when it is off,
the tools answer `available: false`.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import category_fallback_service as fallback
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import num, parse_uuid_list, resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply


def _row(s: Any) -> dict[str, Any]:
    return {
        "transaction_id": str(s.transaction_id),
        "date": s.date.isoformat(),
        "description": s.description,
        "payee": s.payee,
        "amount": num(s.amount),
        "currency": s.currency,
        "category_id": str(s.category_id),
        "category_name": s.category_name,
        "confidence": s.confidence,
    }


@tool(
    name="list_category_suggestions",
    description=(
        "The category agent's waiting list (Rules page): transactions no rule categorized, with the "
        "category the agent suggests and its `confidence` (0 to 100, null when it gave none), newest "
        "first. `min_confidence` keeps only the surer ones. `settings` says how the agent runs: "
        "`mode` 'suggest' (a person accepts) or 'apply' (it files the answer itself), the "
        "`min_confidence` it needs in apply mode, the `unknown_category_id` it files unsure ones "
        "under, `waiting` (uncategorized rows it has not read yet) and `pending` (suggestions "
        "waiting). `available` is false when the agents module is off, and `agent_set` is false "
        "until an agent is picked in the app. To accept, use propose_accept_category_suggestions."
    ),
    parameters={
        "type": "object",
        "properties": {
            "min_confidence": {"type": "integer", "minimum": 0, "maximum": 100, "default": 0},
            "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 100},
        },
        "additionalProperties": False,
    },
    tags=["read", "rules", "categories"],
)
async def list_category_suggestions(
    *, session: AsyncSession, ctx: CallContext, min_confidence: int = 0, limit: int = 100
) -> dict[str, Any]:
    if not fallback.available():
        return {"available": False, "items": [], "total": 0}
    ws_id = await resolve_workspace_id(session, ctx)
    settings = await fallback.get_settings_row(session, ws_id)
    rows = await fallback.pending_suggestions(session, ws_id)
    floor = max(0, min(int(min_confidence), 100))
    kept = [r for r in rows if floor == 0 or (r.confidence is not None and r.confidence >= floor)]
    cap = max(1, min(int(limit), 500))
    return {
        "available": True,
        "agent_set": bool(settings and settings.agent_id),
        "settings": {
            "mode": "apply" if settings and settings.mode == "apply" else "suggest",
            "min_confidence": settings.min_confidence if settings else 0,
            "unknown_category_id": (
                str(settings.unknown_category_id) if settings and settings.unknown_category_id else None
            ),
            "waiting": await fallback.count_waiting(session, ws_id),
            "pending": await fallback.count_pending(session, ws_id),
            "last_run_at": settings.last_run_at.isoformat() if settings and settings.last_run_at else None,
        },
        "items": [_row(r) for r in kept[:cap]],
        "total": len(kept),
        "has_more": len(kept) > cap,
    }


@tool(
    name="propose_accept_category_suggestions",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for accepting the category agent's suggestions: each listed transaction gets "
        "the category the agent suggested (never replacing a category set meanwhile). Pass "
        "`transaction_ids` from list_category_suggestions, or `min_confidence` to take every waiting "
        "suggestion at or above that confidence. The preview lists what would be filed, with the "
        "confidence of each; ids with no waiting suggestion are listed in `skipped_ids`. "
        "To pick a different category for a transaction use propose_categorize instead."
    ),
    parameters={
        "type": "object",
        "properties": {
            "transaction_ids": {"type": "array", "items": {"type": "string", "format": "uuid"}, "maxItems": 500},
            "min_confidence": {"type": "integer", "minimum": 0, "maximum": 100},
            "apply": _APPLY_FIELD,
        },
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "rules", "categories"],
)
async def propose_accept_category_suggestions(
    *,
    session: AsyncSession,
    ctx: CallContext,
    transaction_ids: list[str] | None = None,
    min_confidence: int | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    if not fallback.available():
        return {"error": "the category agent is not enabled here"}
    if not transaction_ids and min_confidence is None:
        return {"error": "pass transaction_ids or min_confidence"}
    ws_id = await resolve_workspace_id(session, ctx)
    waiting = await fallback.pending_suggestions(session, ws_id)
    wanted = set(parse_uuid_list(transaction_ids) or []) if transaction_ids else None
    picked = [
        r
        for r in waiting
        if (wanted is None or r.transaction_id in wanted)
        and (min_confidence is None or (r.confidence is not None and r.confidence >= int(min_confidence)))
    ]
    if not picked:
        return {"error": "no waiting suggestion matches; nothing to accept"}
    found = {r.transaction_id for r in picked}
    preview: dict[str, Any] = {
        "kind": "accept_category_suggestions",
        "affected_count": len(picked),
        "affected": [_row(r) for r in picked],
        "skipped_ids": sorted(str(i) for i in (wanted or set()) - found),
        "apply_endpoint": "POST /api/category-fallback/suggestions/accept",
    }
    if _can_apply(ctx, apply):
        try:
            changed, hints = await fallback.accept(session, ws_id, [r.transaction_id for r in picked])
        except ValueError as exc:
            return {**preview, "error": str(exc)}
        return {
            **preview,
            "applied": True,
            "changed": changed,
            "rule_hints": [
                {"label": h.label, "category_name": h.category_name, "count": h.count} for h in hints
            ],
        }
    return preview
