"""MCP tools for what a bank connection reports about the holdings it syncs.

`get_asset_provider_details` shows the provider's own description of each
synced holding (its type and subtype, ticker, contracted rate and indexer,
issuer), which Securo stores on `Asset.external_metadata` without promoting
it to columns. `get_holding_trade_import_status` and
`propose_enable_holding_trade_import` read and switch on the import of the
trades behind those holdings (the same as the Import trades button on the
assets screen, `POST /api/assets/performance/trade-import`), which gives
them an average price and a realized gain.
"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import PROVIDER_VALUE_DATE_METADATA_KEY, Asset
from app.models.bank_connection import BankConnection
from app.services import connection_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import parse_uuid, resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_MAX_ASSETS = 100

# The provider fields worth reading, copied as they come. Everything else the
# provider sent is listed by name only (`other_keys`): the blob can carry the
# holder's name and account numbers, which an assistant has no use for.
_PROVIDER_FIELDS = (
    "type",
    "subtype",
    "code",
    "rate",
    "rateType",
    "fixedAnnualRate",
    "annualRate",
    "lastMonthRate",
    "lastTwelveMonthsRate",
    "issuer",
    "issueDate",
    "status",
    "amount",
    "amountProfit",
    "amountWithdrawal",
    "taxes",
    "taxes2",
)


def _scalar(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def _provider_fields(metadata: dict[str, Any] | None) -> tuple[dict[str, Any], list[str]]:
    metadata = metadata or {}
    fields = {
        key: metadata[key]
        for key in _PROVIDER_FIELDS
        if key in metadata and _scalar(metadata[key])
    }
    institution = metadata.get("institution")
    if isinstance(institution, dict) and _scalar(institution.get("name")):
        fields["institution_name"] = institution.get("name")
    other = sorted(
        key
        for key in metadata
        if key not in fields and key not in ("institution", PROVIDER_VALUE_DATE_METADATA_KEY)
    )
    return fields, other


@tool(
    name="get_asset_provider_details",
    description=(
        "What the bank connection reports about each holding it syncs, as the provider "
        "sent it: `type` and `subtype` (e.g. FIXED_INCOME/CDB, EQUITY/STOCK, "
        "EQUITY/REAL_ESTATE_FUND, ETF, MUTUAL_FUND), `code` (the ticker), the contracted "
        "rate (`rate` is the % of the indexer, or the fixed rate when `rateType` is null; "
        "`rateType` is CDI, SELIC, IPCA, IGPM, DOLAR or EURO; `fixedAnnualRate` is the "
        "spread, so 'IPCA + 6%' is rate 100, rateType IPCA, fixedAnnualRate 6), `issuer`, "
        "`issueDate`, `status` and the gross figures. `other_keys` names the other fields "
        "the provider sent, without their values. Also returns the holding's `source`, "
        "`isin`, `maturity_date` and `provider_value_date` (the date the reported value "
        "refers to). Holdings entered by hand have no provider details and are left out. "
        "Optional `asset_ids` (from list_assets) narrows the list."
    ),
    parameters={
        "type": "object",
        "properties": {
            "asset_ids": {
                "type": "array",
                "items": {"type": "string", "format": "uuid"},
                "maxItems": _MAX_ASSETS,
            },
            "include_archived": {"type": "boolean", "default": False},
        },
        "additionalProperties": False,
    },
    tags=["read", "assets"],
)
async def get_asset_provider_details(
    *,
    session: AsyncSession,
    ctx: CallContext,
    asset_ids: list[str] | None = None,
    include_archived: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    query = (
        select(Asset)
        .where(Asset.workspace_id == ws_id, Asset.source != "manual")
        .order_by(Asset.position, Asset.name, Asset.id)
    )
    if asset_ids:
        ids: list[uuid.UUID] = []
        for raw in asset_ids[:_MAX_ASSETS]:
            try:
                parsed = parse_uuid(raw)
            except ValueError:
                parsed = None
            if parsed is None:
                return {"error": f"invalid asset id: {raw}"}
            ids.append(parsed)
        query = query.where(Asset.id.in_(ids))
    if not include_archived:
        query = query.where(Asset.is_archived.is_(False))
    items: list[dict[str, Any]] = []
    for asset in (await session.execute(query)).scalars():
        fields, other = _provider_fields(asset.external_metadata)
        items.append(
            {
                "id": str(asset.id),
                "name": asset.name,
                "type": asset.type,
                "ticker": asset.ticker,
                "source": asset.source,
                "connection_id": str(asset.connection_id) if asset.connection_id else None,
                "isin": asset.isin,
                "maturity_date": asset.maturity_date.isoformat() if asset.maturity_date else None,
                "provider_value_date": (asset.external_metadata or {}).get(
                    PROVIDER_VALUE_DATE_METADATA_KEY
                ),
                "provider": fields,
                "other_keys": other,
            }
        )
    return {"items": items, "total": len(items)}


async def _trade_import_state(session: AsyncSession, ws_id: uuid.UUID) -> dict[str, Any]:
    has_holdings, enabled, issues = await connection_service.holding_trade_import_status(
        session, ws_id
    )
    return {
        "has_synced_holdings": has_holdings,
        "enabled": enabled,
        "issues": [
            {
                "asset_id": str(issue.asset_id),
                "name": issue.name,
                "ticker": issue.ticker,
                "status": issue.status,
            }
            for issue in issues
        ],
    }


@tool(
    name="get_holding_trade_import_status",
    description=(
        "Whether the trades behind the holdings a bank connection syncs are imported "
        "(`enabled`), the same switch as Import trades on the assets screen. Imported "
        "trades give a synced stock or ETF its buy and sell ledger, so list_assets shows "
        "its average price, cost basis and realized gain. `issues` lists holdings whose "
        "provider history did not add up to the reported quantity (`incomplete`) or came "
        "with no history (`no_history`); their ledger is left as it was. "
        "`has_synced_holdings` is false when no connection syncs holdings."
    ),
    parameters={"type": "object", "properties": {}, "additionalProperties": False},
    tags=["read", "assets"],
)
async def get_holding_trade_import_status(
    *, session: AsyncSession, ctx: CallContext
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    return await _trade_import_state(session, ws_id)


@tool(
    name="propose_enable_holding_trade_import",
    description=_PROPOSAL_PREFACE
    + (
        "Switch on the import of the trades behind the holdings the workspace's bank "
        "connections sync (the Import trades button on the assets screen). From the next "
        "sync on (connections sync every hour), each stock and ETF a connection reports "
        "gets its buys and sells, so its average price, cost basis and realized gain show "
        "up. It costs extra provider requests on every sync, so only the workspace owner "
        "can switch it on, and it cannot be switched off here. Trades entered by hand or "
        "imported from a file are never touched. Check get_holding_trade_import_status "
        "first: when `enabled` is already true there is nothing to do."
    ),
    parameters={
        "type": "object",
        "properties": {"apply": _APPLY_FIELD},
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "assets"],
)
async def propose_enable_holding_trade_import(
    *, session: AsyncSession, ctx: CallContext, apply: bool = False
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    state = await _trade_import_state(session, ws_id)
    if not state["has_synced_holdings"]:
        return {"error": "no bank connection syncs holdings in this workspace; nothing to import"}
    if state["enabled"]:
        return {"error": "trade import is already on; nothing to change", **state}
    connections = (
        await session.execute(
            select(BankConnection)
            .where(
                BankConnection.workspace_id == ws_id,
                exists().where(Asset.connection_id == BankConnection.id),
            )
            .order_by(BankConnection.institution_name, BankConnection.id)
        )
    ).scalars().all()
    preview: dict[str, Any] = {
        "kind": "enable_holding_trade_import",
        "connections": [
            {"id": str(c.id), "institution_name": c.institution_name}
            for c in connections
            if not connection_service.imports_holding_trades(c)
        ],
        "apply_endpoint": "POST /api/assets/performance/trade-import",
    }
    if ctx.role not in ("owner", "manager"):
        return {**preview, "error": "only the workspace owner can switch on the trade import"}
    if _can_apply(ctx, apply):
        await connection_service.enable_holding_trades(session, ws_id)
        return {**preview, "applied": True, **await _trade_import_state(session, ws_id)}
    return preview
