"""MCP tools for what a bank connection reports about the holdings it syncs.

`get_asset_provider_details` shows the provider's own description of each
synced holding (its type and subtype, ticker, contracted rate and indexer,
issuer), which Securo stores on `Asset.external_metadata` without promoting
it to columns. `get_holding_trade_import_status` and
`propose_enable_holding_trade_import` read and switch on the import of the
trades behind those holdings (the same as the Import trades button on the
assets screen, `POST /api/assets/performance/trade-import`), which gives
them an average price and a realized gain. `propose_set_holding_cost` gives a
holding the bank reports without a cost the one the person knows (ADR 0145).
"""
from __future__ import annotations

import uuid
from datetime import date as _date
from decimal import Decimal
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import PROVIDER_VALUE_DATE_METADATA_KEY, Asset
from app.models.bank_connection import BankConnection
from app.services import asset_service, connection_service, holding_cost_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import num, parse_date, parse_uuid, resolve_workspace_id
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


_MAX_COSTS = 50


@tool(
    name="propose_set_holding_cost",
    description=_PROPOSAL_PREFACE
    + (
        "Give synced holdings the bank reports without a cost (no purchase price or "
        "date, often stocks moved from another broker) their cost, so their gain shows "
        "up: for each, `purchase_price`, the TOTAL paid for the position (units times "
        "the average price, not the price per unit), and `purchase_date`, the day that "
        "cost refers to (e.g. the date of the broker's average price). The same as "
        "editing the purchase price on the asset form. Refused for a manual asset (use "
        "propose_update_asset), a market-priced holding or one with trades (its trades "
        "set the cost) and one whose bank reports a cost. A cost the bank starts "
        "reporting later replaces this one. It sets no value before the first one the "
        "bank reported, so the monthly return still starts there. The preview gives "
        "each holding's average price per unit and gain with the new cost."
    ),
    parameters={
        "type": "object",
        "properties": {
            "holdings": {
                "type": "array",
                "minItems": 1,
                "maxItems": _MAX_COSTS,
                "items": {
                    "type": "object",
                    "properties": {
                        "asset_id": {"type": "string", "format": "uuid"},
                        "purchase_price": {"type": "number", "exclusiveMinimum": 0},
                        "purchase_date": {"type": "string", "format": "date"},
                    },
                    "required": ["asset_id", "purchase_price", "purchase_date"],
                    "additionalProperties": False,
                },
            },
            "apply": _APPLY_FIELD,
        },
        "required": ["holdings"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "assets"],
)
async def propose_set_holding_cost(
    *,
    session: AsyncSession,
    ctx: CallContext,
    holdings: list[dict[str, Any]],
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    if not holdings or len(holdings) > _MAX_COSTS:
        return {"error": f"give between 1 and {_MAX_COSTS} holdings"}
    items: list[dict[str, Any]] = []
    parsed: list[tuple[uuid.UUID, Decimal, _date]] = []
    seen: set[uuid.UUID] = set()
    for entry in holdings:
        raw_id = entry.get("asset_id")
        try:
            aid = parse_uuid(raw_id)
        except ValueError:
            aid = None
        if aid is None:
            return {"error": f"asset not found: {raw_id}"}
        if aid in seen:
            return {"error": f"asset listed twice: {raw_id}"}
        seen.add(aid)
        asset = (
            await session.execute(
                select(Asset).where(Asset.id == aid, Asset.workspace_id == ws_id)
            )
        ).scalar_one_or_none()
        if asset is None:
            return {"error": f"asset not found: {raw_id}"}
        reason = await holding_cost_service.refusal(session, asset)
        if reason:
            return {"error": f"{asset.name}: {reason}"}
        raw_price = entry.get("purchase_price")
        if isinstance(raw_price, bool) or not isinstance(raw_price, (int, float)):
            return {"error": f"{asset.name}: purchase_price must be a number"}
        try:
            price = Decimal(str(raw_price)).quantize(Decimal("0.01"))
            when = parse_date(entry.get("purchase_date"))
            if when is None:
                raise ValueError("purchase_date is required")
            holding_cost_service.check(price, when, asset)
        except (ValueError, ArithmeticError) as exc:
            return {"error": f"{asset.name}: {exc}"}
        read = await asset_service.get_asset(session, asset.id, ws_id)
        current = read.current_value if read else None
        units = asset.units
        items.append(
            {
                "asset_id": str(asset.id),
                "name": asset.name,
                "ticker": asset.ticker,
                "units": num(units),
                "current_value": num(current),
                "purchase_price": float(price),
                "purchase_date": when.isoformat(),
                "average_price": (
                    float((price / units).quantize(Decimal("0.01")))
                    if units else None
                ),
                "gain": float(Decimal(str(current)) - price) if current is not None else None,
                "previous_purchase_price": num(asset.purchase_price),
                "previous_purchase_date": (
                    asset.purchase_date.isoformat() if asset.purchase_date else None
                ),
            }
        )
        parsed.append((asset.id, price, when))
    preview: dict[str, Any] = {
        "kind": "set_holding_cost",
        "holdings": items,
        "apply_endpoint": "PATCH /api/assets/{id}",
    }
    if _can_apply(ctx, apply):
        for aid, price, when in parsed:
            try:
                await holding_cost_service.set_cost(
                    session, aid, ws_id, ctx.user_id,
                    purchase_price=price, purchase_date=when,
                )
            except (ValueError, LookupError) as exc:
                await session.rollback()
                return {**preview, "error": str(exc)}
        return {**preview, "applied": True}
    return preview
