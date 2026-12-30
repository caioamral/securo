"""Money an asset paid back that no ticker names (ADR 0162).

A consortium group pays its members when one of its quotas is drawn: a credit
on the account the bank describes in its own words. The person marks it as
money back from the asset, which the illiquid asset's return counts as a
payout, the transaction left as income. These tools do what the illiquid
asset's card does (`/api/assets/{id}/received`), through the same service.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.services import asset_income_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import num, resolve_workspace_id
from mcp_server.tools.asset_link_proposals import _MAX_TRANSACTIONS, _asset, _ids
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_MAX_RECEIVED = 100


@tool(
    name="get_asset_received",
    description=(
        "The credits marked as money an asset paid back (a consortium group's distribution "
        "when one of its quotas is drawn): `items` with date, description and amount, their "
        "`total` in the asset's currency and `group_quotas`, how many quotas the group has "
        "in all, and `held_quotas`, how much of one quota the person answers for, when given (so 'drawn: 3 of 24, your share 0.5'). With `search`, also `candidates`: credits "
        "of the last two years whose description holds the text and that are not linked to "
        "an asset nor counted as a payout yet, to mark with propose_mark_asset_received. "
        "Asset ids come from list_assets."
    ),
    parameters={
        "type": "object",
        "properties": {
            "asset_id": {"type": "string", "format": "uuid"},
            "search": {"type": "string", "maxLength": 100},
        },
        "required": ["asset_id"],
        "additionalProperties": False,
    },
    tags=["assets"],
)
async def get_asset_received(
    *, session: AsyncSession, ctx: CallContext, asset_id: str, search: str | None = None
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    asset = await _asset(session, ws_id, asset_id)
    if asset is None:
        return {"error": "asset not found"}
    result: dict[str, Any] = jsonable_encoder(await asset_income_service.received_read(session, asset))
    if search:
        since = app_today() - timedelta(days=730)
        rows = await asset_income_service.candidates(
            session, ws_id, since=max(since, asset.purchase_date or since), search=search, limit=20
        )
        result["candidates"] = [
            {
                "transaction_id": str(tx.id),
                "date": tx.date.isoformat(),
                "description": tx.description,
                "amount": num(abs(tx.amount)),
                "currency": tx.currency,
            }
            for tx in rows
        ]
    return result


@tool(
    name="propose_mark_asset_received",
    description=_PROPOSAL_PREFACE
    + (
        "Mark credits as money an asset paid back, or with `unmark` true take the mark off. "
        "Meant for what no ticker names, above all a consortium group's distribution when "
        "one of its quotas is drawn. A marked credit counts as a payout in the illiquid "
        "asset's return (get_illiquid_returns, `distributions`), and the transaction stays "
        "income. Refused: a debit, a transfer between accounts, a payment linked into an "
        "asset (it would count twice) and a credit already counted as another holding's "
        "payout. Find the credits with get_asset_received and `search`."
    ),
    parameters={
        "type": "object",
        "properties": {
            "asset_id": {"type": "string", "format": "uuid"},
            "transaction_ids": {
                "type": "array",
                "items": {"type": "string", "format": "uuid"},
                "minItems": 1,
                "maxItems": _MAX_RECEIVED,
            },
            "unmark": {"type": "boolean", "default": False},
            "apply": _APPLY_FIELD,
        },
        "required": ["asset_id", "transaction_ids"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "assets"],
)
async def propose_mark_asset_received(
    *,
    session: AsyncSession,
    ctx: CallContext,
    asset_id: str,
    transaction_ids: list[str],
    unmark: bool = False,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    asset = await _asset(session, ws_id, asset_id)
    if asset is None:
        return {"error": "asset not found"}
    ids = _ids(transaction_ids, min(_MAX_RECEIVED, _MAX_TRANSACTIONS), "transaction_ids")
    if isinstance(ids, str):
        return {"error": ids}
    before = await asset_income_service.received_read(session, asset)
    marked = {item.transaction_id for item in before.items}
    preview: dict[str, Any] = {
        "kind": "unmark_asset_received" if unmark else "mark_asset_received",
        "asset": {"id": str(asset.id), "name": asset.display_label, "currency": asset.currency},
        "received_before": jsonable_encoder(before),
        "apply_endpoint": (
            f"DELETE /api/assets/{asset.id}/received/{{transaction_id}}"
            if unmark
            else f"POST /api/assets/{asset.id}/received"
        ),
    }
    if unmark:
        missing = [str(i) for i in ids if i not in marked]
        if missing:
            return {**preview, "error": "not marked as received from this asset", "missing_ids": missing}
    else:
        # A dry run through the service tells every refusal before anything is
        # kept; a savepoint takes it back without touching the rest of the session.
        savepoint = await session.begin_nested()
        try:
            await asset_income_service.mark_received(session, ws_id, asset, ids)
            preview["received_after"] = jsonable_encoder(
                await asset_income_service.received_read(session, asset)
            )
        except (asset_income_service.IncomeError, LookupError) as exc:
            await savepoint.rollback()
            return {**preview, "error": str(exc)}
        await savepoint.rollback()
    if not _can_apply(ctx, apply):
        return preview
    try:
        if unmark:
            for tx_id in ids:
                await asset_income_service.unmark_received(session, ws_id, asset, tx_id)
        else:
            await asset_income_service.mark_received(session, ws_id, asset, ids)
    except (asset_income_service.IncomeError, LookupError) as exc:
        await session.rollback()
        return {**preview, "error": str(exc)}
    after = await asset_income_service.received_read(session, asset)
    await session.commit()
    return {**preview, "applied": True, "received_after": jsonable_encoder(after)}
