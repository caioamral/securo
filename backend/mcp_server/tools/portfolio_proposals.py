"""MCP proposal to set the portfolio's target allocation (ADR 0135): the share
of the financial holdings meant for each asset class. A proposal, never a
direct write; `get_portfolio_allocation` reads the deviation from it."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.models.workspace import Workspace
from app.schemas.portfolio_analysis import AllocationTargetItem
from app.services import allocation_target_service, portfolio_analysis_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply


@tool(
    name="propose_set_allocation_targets",
    description=_PROPOSAL_PREFACE
    + (
        "Set the person's target allocation of the portfolio (the financial holdings, Assets > Analysis): "
        "the percent meant for each asset class, replacing any targets already set. Classes: "
        + ", ".join(allocation_target_service.TARGET_CLASSES)
        + ". The targets add up to exactly 100; an empty `targets` drops them. A class held with no target "
        "reads as target 0. The preview shows each class's share today against the new target and which "
        "would be more than the tolerance (5 percentage points) away. Use only the split the person asked "
        "for: do not suggest one."
    ),
    parameters={
        "type": "object",
        "properties": {
            "targets": {
                "type": "array",
                "maxItems": 20,
                "items": {
                    "type": "object",
                    "properties": {
                        "asset_class": {"type": "string", "enum": list(allocation_target_service.TARGET_CLASSES)},
                        "target_pct": {"type": "number", "exclusiveMinimum": 0, "maximum": 100},
                    },
                    "required": ["asset_class", "target_pct"],
                    "additionalProperties": False,
                },
            },
            "apply": _APPLY_FIELD,
        },
        "required": ["targets"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "assets"],
)
async def propose_set_allocation_targets(
    *,
    session: AsyncSession,
    ctx: CallContext,
    targets: list[dict[str, Any]],
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    items: list[AllocationTargetItem] = []
    for position, raw in enumerate(targets or []):
        try:
            pct = Decimal(str(raw.get("target_pct"))).quantize(Decimal("0.01"))
            items.append(AllocationTargetItem(asset_class=str(raw.get("asset_class")), target_pct=pct))
        except (InvalidOperation, ValueError, TypeError):
            return {"error": f"targets[{position}]: target_pct must be a number above 0 and at most 100"}
    try:
        allocation_target_service.validate(items)
    except allocation_target_service.TargetError as exc:
        return {"error": str(exc)}

    before = await allocation_target_service.get_targets(session, ws_id)
    user = await session.get(User, ctx.user_id)
    workspace = await session.get(Workspace, ws_id)
    currency = (user.primary_currency if user else None) or (workspace.default_currency if workspace else "BRL")
    allocation = await portfolio_analysis_service.build_allocation(session, ws_id, currency)
    plan = allocation_target_service.deviation(allocation, items)
    preview: dict[str, Any] = {
        "kind": "set_allocation_targets",
        "before": jsonable_encoder(before),
        "after": jsonable_encoder(items),
        "deviation": jsonable_encoder(plan.rows),
        "out_of_plan_count": plan.out_of_plan_count,
        "apply_endpoint": "PUT /api/assets/analysis/targets",
    }
    if _can_apply(ctx, apply):
        await allocation_target_service.set_targets(session, ws_id, items)
        return {**preview, "applied": True}
    return preview
