"""Apply a proposal the chat showed as a card, by running its tool again with `apply=true`.

POST /api/agents/proposals/apply   {tool, arguments} -> {data}

A proposal tool only previews inside Securo; the person applies it from the
card. Most kinds map to one REST call the card makes itself. The kinds in
`APPLIED_BY_THE_TOOL` write through several services (closing a month, splitting
loan payments, linking a bill to an asset, importing a file), so their card sends
the same tool and arguments the assistant used and this route runs the tool as an
external client would with `apply=true`. The card and the MCP therefore apply
exactly the same thing (ADR 0161).

The route is gated like any write: `current_writable_workspace`, and the tool's
module and the role are checked again by `call_tool`.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, status
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.workspace_context import WorkspaceContext, current_writable_workspace

router = APIRouter(prefix="/api/agents/proposals", tags=["agents"])

#: The proposal tools whose card applies by running the tool (see the module doc).
APPLIED_BY_THE_TOOL = frozenset(
    {
        "propose_accept_category_suggestions",
        "propose_add_person",
        "propose_classify_assets",
        "propose_clear_loan_payment_splits",
        "propose_close_month",
        "propose_delete_category",
        "propose_create_loan_account",
        "propose_enable_holding_trade_import",
        "propose_fill_price_history",
        "propose_import_b3_statement",
        "propose_import_transactions",
        "propose_link_asset_recurring",
        "propose_link_asset_transactions",
        "propose_link_recurring_transaction",
        "propose_mark_asset_received",
        "propose_merge_card_habits",
        "propose_merge_card_subscriptions",
        "propose_merge_categories",
        "propose_move_to_next_bill",
        "propose_receive_from_person",
        "propose_remove_price_history",
        "propose_set_allocation_targets",
        "propose_set_holding_cost",
        "propose_set_person_schedule",
        "propose_settle_with_person",
        "propose_split_loan_payments",
        "propose_split_with_person",
        "propose_unlink_asset_recurring",
        "propose_unlink_asset_transactions",
        "propose_unlink_recurring_transaction",
        "propose_update_category",
        "propose_update_category_group",
        "propose_update_loan_account",
        "propose_update_reconciliation_rule",
    }
)


class ApplyRequest(BaseModel):
    tool: str = Field(min_length=1, max_length=100)
    arguments: dict[str, Any] = Field(default_factory=dict)


class ApplyResponse(BaseModel):
    data: dict[str, Any]


@router.post("/apply", response_model=ApplyResponse)
async def apply_proposal(
    body: ApplyRequest = Body(...),
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> ApplyResponse:
    if body.tool not in APPLIED_BY_THE_TOOL:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="this proposal is not applied here")

    from mcp_server import tools as _tools  # noqa: F401  registers the tools
    from mcp_server.auth import CallContext, ToolAccessDenied
    from mcp_server.registry import ToolInputError, call_tool

    call = CallContext(user_id=ctx.user_id, workspace_id=ctx.id, external=True)
    try:
        result = await call_tool(session, call, body.tool, {**body.arguments, "apply": True})
    except ToolAccessDenied as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (ToolInputError, TypeError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
    if not isinstance(result, dict):
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail="the tool answered with something unexpected")
    return ApplyResponse(data=jsonable_encoder(result))
