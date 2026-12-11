"""Read tools for reimbursements: which expenses were paid back, and what could be.

Each calls the service behind `/api/transactions/{id}/reimbursements` and
`/reimbursement-candidates`, so the assistant sees what the transaction
dialog shows.
"""
from __future__ import annotations

from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import reimbursement_service, transaction_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import parse_date, parse_uuid, resolve_workspace_id


async def _transaction(session: AsyncSession, ctx: CallContext, transaction_id: str):
    ws_id = await resolve_workspace_id(session, ctx)
    tid = parse_uuid(transaction_id)
    return await transaction_service.get_transaction(session, tid, ws_id) if tid else None


@tool(
    name="get_transaction_reimbursements",
    description=(
        "A transaction's reimbursement links, from its own side. An expense that was paid back "
        "(by a friend, a company, a refund) lists its `counterparts`: the incoming rows allocated "
        "to it, each with the amount taken and what is left of that row, and `net_amount` (what "
        "the expense really cost after being paid back). An incoming row lists the expenses it "
        "pays back in `anchors`. `unallocated` is what is left to allocate, and `over_allocated` "
        "is true when an incoming row was allocated for more than it brought in. "
        "Use it for 'was this paid back?' or 'what did this really cost me?'."
    ),
    parameters={
        "type": "object",
        "properties": {"transaction_id": {"type": "string", "format": "uuid"}},
        "required": ["transaction_id"],
        "additionalProperties": False,
    },
    tags=["read", "transactions"],
)
async def get_transaction_reimbursements(
    *, session: AsyncSession, ctx: CallContext, transaction_id: str
) -> dict[str, Any]:
    tx = await _transaction(session, ctx, transaction_id)
    if tx is None:
        return {"error": "transaction not found"}
    return jsonable_encoder(await reimbursement_service.get_reimbursements(session, tx))


@tool(
    name="find_reimbursement_candidates",
    description=(
        "Rows that could be linked as a reimbursement to a transaction, nearest in date first. "
        "With `looking_for` 'counterparts' (default) they are incoming rows that could pay the "
        "transaction back; with 'anchors' they are expenses the transaction could pay back. "
        "Each carries `unallocated`, what is still free on it. Linking is done in the app."
    ),
    parameters={
        "type": "object",
        "properties": {
            "transaction_id": {"type": "string", "format": "uuid"},
            "looking_for": {"type": "string", "enum": ["counterparts", "anchors"], "default": "counterparts"},
            "q": {"type": "string", "maxLength": 200, "description": "Text to look for in the description"},
            "from_date": {"type": "string", "format": "date"},
            "to_date": {"type": "string", "format": "date"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
        },
        "required": ["transaction_id"],
        "additionalProperties": False,
    },
    tags=["read", "transactions"],
)
async def find_reimbursement_candidates(
    *,
    session: AsyncSession,
    ctx: CallContext,
    transaction_id: str,
    looking_for: str = "counterparts",
    q: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    if looking_for not in ("counterparts", "anchors"):
        return {"error": "looking_for must be counterparts or anchors"}
    tx = await _transaction(session, ctx, transaction_id)
    if tx is None:
        return {"error": "transaction not found"}
    rows = await reimbursement_service.find_candidates(
        session,
        tx,
        looking_for=looking_for,  # type: ignore[arg-type]
        search=q or None,
        from_date=parse_date(from_date),
        to_date=parse_date(to_date),
        limit=max(1, min(int(limit), 100)),
    )
    return {"items": jsonable_encoder(rows), "total": len(rows)}
