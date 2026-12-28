"""Past values of a holding, filled in from its market history (ADR 0211).

`get_price_history_gaps` is what the Performance tab offers to fill;
`propose_fill_price_history` is its "Fill in from market history" button and
`propose_remove_price_history` the button that takes those values away. The
preview calls nothing outside: the market source is asked only when the person
applies, as with the click on the screen (ADR 0016).
"""
from __future__ import annotations

import uuid
from typing import Any

import requests
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import Asset
from app.models.asset_value import AssetValue
from app.providers.market_price import MarketPriceRateLimitedError, get_market_price_provider
from app.services import price_history_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import parse_uuid, resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_FAILURES = {
    "no_gap": "there is nothing left to fill for this holding",
    "no_data": "the price source has no prices to fill these days with",
    "mismatch": "nothing was filled: these prices do not match the holding's own values; check the symbol",
    "trades_disagree": "nothing was filled: these prices do not match the holding's trades",
}


async def _asset_of(session: AsyncSession, workspace_id: uuid.UUID, asset_id: str) -> Asset | None:
    try:
        aid = parse_uuid(asset_id)
    except ValueError:
        return None
    query = select(Asset).where(Asset.id == aid, Asset.workspace_id == workspace_id)
    return (await session.execute(query)).scalar_one_or_none()


@tool(
    name="get_price_history_gaps",
    description=(
        "Holdings with days before their first value that can be filled in from market history "
        "(the reason past months are missing from the portfolio's return), and holdings that already "
        "have filled-in values. For each gap: `from`/`to`, `symbol` (the holding's own; when null, "
        "propose_fill_price_history needs one, searched by `query`) and `official` (a Treasury bond, "
        "priced by the Treasury's own file)."
    ),
    parameters={"type": "object", "properties": {}, "additionalProperties": False},
    tags=["assets"],
)
async def get_price_history_gaps(*, session: AsyncSession, ctx: CallContext) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    gaps = await price_history_service.list_gaps(session, ws_id, get_market_price_provider())
    filled = await price_history_service.filled_asset_ids(session, ws_id)
    return {
        "gaps": [
            {
                "asset_id": str(g.asset_id),
                "name": g.name,
                "currency": g.currency,
                "from": g.start.isoformat(),
                "to": g.end.isoformat(),
                "symbol": g.symbol,
                "query": g.query,
                "official": g.official,
                "has_filled_values": g.has_filled_values,
            }
            for g in gaps
        ],
        "filled_asset_ids": [str(i) for i in filled],
    }


@tool(
    name="propose_fill_price_history",
    description=_PROPOSAL_PREFACE
    + (
        "Fill in one holding's missing past values from the daily closes of its market symbol: the "
        "\"Fill in from market history\" button. Take `asset_id` from get_price_history_gaps. A holding "
        "with its own symbol is always filled from it; send `symbol` only when the gap's is null. The "
        "prices are checked against the holding's own values when applied, and nothing is stored if "
        "they do not match. Undo with propose_remove_price_history."
    ),
    parameters={
        "type": "object",
        "properties": {
            "asset_id": {"type": "string", "format": "uuid"},
            "symbol": {"type": "string", "maxLength": 40, "description": "e.g. 'PETR4.SA'."},
            "apply": _APPLY_FIELD,
        },
        "required": ["asset_id"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "assets"],
)
async def propose_fill_price_history(
    *,
    session: AsyncSession,
    ctx: CallContext,
    asset_id: str,
    symbol: str | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    asset = await _asset_of(session, ws_id, asset_id)
    if asset is None:
        return {"error": "asset not found"}
    provider = get_market_price_provider()
    gaps = await price_history_service.list_gaps(session, ws_id, provider)
    gap = next((g for g in gaps if g.asset_id == asset.id), None)
    if gap is None:
        return {"error": _FAILURES["no_gap"]}
    used = gap.symbol or (symbol or "").strip()
    if not used:
        return {"error": f"this holding has no symbol of its own: send `symbol` (search for {gap.query!r})"}
    preview = {
        "kind": "fill_price_history",
        "asset": {"id": str(asset.id), "name": asset.display_label, "currency": asset.currency},
        "symbol": used,
        "official": gap.official,
        "from": gap.start.isoformat(),
        "to": gap.end.isoformat(),
    }
    if not _can_apply(ctx, apply):
        return preview
    try:
        result = await price_history_service.fill_from_symbol(session, ws_id, asset.id, used, provider)
    except MarketPriceRateLimitedError:
        return {**preview, "error": "the price source is rate-limiting; try again in a minute"}
    except requests.RequestException:
        return {**preview, "error": "the price source did not answer; try again in a minute"}
    if result is None:
        return {**preview, "error": "asset not found"}
    if not result.filled:
        return {**preview, "status": result.status, "error": _FAILURES.get(result.status, "nothing was filled")}
    done = {**preview, "applied": True, "status": result.status, "filled_days": result.filled}
    if result.checked_from is not None:
        done["checked_from"] = result.checked_from.isoformat()
    return done


@tool(
    name="propose_remove_price_history",
    description=_PROPOSAL_PREFACE
    + (
        "Delete the values of one holding that were filled in from market history (its \"Remove filled "
        "values\" button). Values the bank sent or the person typed are kept."
    ),
    parameters={
        "type": "object",
        "properties": {"asset_id": {"type": "string", "format": "uuid"}, "apply": _APPLY_FIELD},
        "required": ["asset_id"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "assets"],
)
async def propose_remove_price_history(
    *, session: AsyncSession, ctx: CallContext, asset_id: str, apply: bool = False
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    asset = await _asset_of(session, ws_id, asset_id)
    if asset is None:
        return {"error": "asset not found"}
    count = await session.scalar(
        select(func.count())
        .select_from(AssetValue)
        .where(AssetValue.asset_id == asset.id, AssetValue.source == price_history_service.HISTORY_SOURCE)
    )
    if not count:
        return {"error": "this holding has no filled-in values"}
    preview = {
        "kind": "remove_price_history",
        "asset": {"id": str(asset.id), "name": asset.display_label, "currency": asset.currency},
        "count": count,
    }
    if not _can_apply(ctx, apply):
        return preview
    removed = await price_history_service.remove_filled(session, ws_id, asset.id)
    if removed is None:
        return {**preview, "error": "asset not found"}
    return {**preview, "applied": True, "removed": removed}
