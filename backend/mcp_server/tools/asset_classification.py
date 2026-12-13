"""MCP proposal to say what holdings are: class, indexer and contracted rate (ADR 0132).

Works on any holding, a synced one included: the sync never writes these
fields, so what the person says stays. `list_assets` shows what each holding
resolves to (`classification`) and whether it was set or derived.
"""
from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.asset import Asset
from app.services import asset_classification
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import parse_uuid, resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_MAX_ITEMS = 100
_FIELDS = ("asset_class", "indexer", "indexer_pct", "fixed_rate")


def _resolved(asset: Any) -> dict[str, Any]:
    found = asset_classification.classify(asset, app_today())
    return {
        "asset_class": found.asset_class,
        "source": found.source,
        "indexer": found.indexer,
        "indexer_pct": float(found.indexer_pct) if found.indexer_pct is not None else None,
        "fixed_rate": float(found.fixed_rate) if found.fixed_rate is not None else None,
        "liquidity": found.liquidity,
    }


def _rate(value: Any, field: str, low: int, high: int) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a number")
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field} must be a number") from exc
    if not parsed.is_finite() or parsed < low or parsed > high:
        raise ValueError(f"{field} must be between {low} and {high}")
    return parsed.quantize(Decimal("0.0001"))


@tool(
    name="propose_classify_assets",
    description=_PROPOSAL_PREFACE
    + (
        "Say what holdings are, for the portfolio's allocation by class: the asset class "
        "(rf_pos fixed income on CDI or Selic, rf_pre fixed rate, rf_inflation on IPCA or "
        "IGP-M, stocks_br Brazilian stocks/units/ETFs, reits_br real estate funds (FII), "
        "stocks_intl stocks/BDRs/ETFs abroad, funds, pension (PGBL/VGBL), crypto, "
        "real_estate, in_payment (bought in parts), vehicle, other), the indexer (cdi, "
        "selic, ipca, igpm, pre) and the contracted rate: indexer_pct is the % of the "
        "indexer ('110% do CDI' is 110) and fixed_rate the fixed rate or spread a year "
        "('IPCA + 6%' is indexer ipca, indexer_pct 100, fixed_rate 6; 'pré 12%' is "
        "indexer pre, fixed_rate 12). Works on any holding, synced ones included; the "
        "sync never overwrites it. A field left out is kept; `clear: true` drops what was "
        "set on that holding, so it is derived again from the bank's report, its type "
        "and its name. list_assets shows each holding's `classification` and its "
        "`source` (manual, provider, type, name, default); ids come from there."
    ),
    parameters={
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "minItems": 1,
                "maxItems": _MAX_ITEMS,
                "items": {
                    "type": "object",
                    "properties": {
                        "asset_id": {"type": "string", "format": "uuid"},
                        "asset_class": {"type": "string", "enum": list(asset_classification.ASSET_CLASSES)},
                        "indexer": {"type": "string", "enum": list(asset_classification.INDEXERS)},
                        "indexer_pct": {"type": "number", "minimum": 0, "maximum": 1000},
                        "fixed_rate": {"type": "number", "minimum": -100, "maximum": 1000},
                        "clear": {"type": "boolean", "default": False},
                    },
                    "required": ["asset_id"],
                    "additionalProperties": False,
                },
            },
            "apply": _APPLY_FIELD,
        },
        "required": ["items"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "assets"],
)
async def propose_classify_assets(
    *,
    session: AsyncSession,
    ctx: CallContext,
    items: list[dict[str, Any]],
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    if not items:
        return {"error": "items must not be empty"}
    plans: list[tuple[uuid.UUID, dict[str, Any]]] = []
    for position, item in enumerate(items[:_MAX_ITEMS]):
        try:
            aid = parse_uuid(item.get("asset_id"))
        except ValueError:
            aid = None
        if aid is None:
            return {"error": f"items[{position}]: invalid asset_id"}
        asset_class = item.get("asset_class")
        indexer = item.get("indexer")
        if asset_class is not None and asset_class not in asset_classification.ASSET_CLASSES:
            return {"error": f"items[{position}]: unknown asset_class {asset_class!r}"}
        if indexer is not None and indexer not in asset_classification.INDEXERS:
            return {"error": f"items[{position}]: unknown indexer {indexer!r}"}
        try:
            values: dict[str, Any] = {
                "asset_class": asset_class,
                "indexer": indexer,
                "indexer_pct": _rate(item.get("indexer_pct"), "indexer_pct", 0, 1000),
                "fixed_rate": _rate(item.get("fixed_rate"), "fixed_rate", -100, 1000),
            }
        except ValueError as exc:
            return {"error": f"items[{position}]: {exc}"}
        if item.get("clear"):
            if any(v is not None for v in values.values()):
                return {"error": f"items[{position}]: clear cannot be combined with values"}
            values = {field: None for field in _FIELDS}
        else:
            values = {k: v for k, v in values.items() if v is not None}
            if not values:
                return {"error": f"items[{position}]: nothing to set; pass a field or clear"}
        plans.append((aid, values))

    ids = [aid for aid, _ in plans]
    rows = {
        asset.id: asset
        for asset in (
            await session.execute(select(Asset).where(Asset.id.in_(ids), Asset.workspace_id == ws_id))
        ).scalars()
    }
    missing = [str(aid) for aid in ids if aid not in rows]
    if missing:
        return {"error": "asset not found", "missing_ids": missing}

    changes: list[dict[str, Any]] = []
    for aid, values in plans:
        asset = rows[aid]
        before = _resolved(asset)
        changed = {
            field: (float(value) if isinstance(value, Decimal) else value)
            for field, value in values.items()
            if getattr(asset, field) != value
        }
        if not changed:
            continue
        changes.append(
            {"asset_id": str(aid), "name": asset.name, "set": changed, "before": before}
        )
    if not changes:
        return {"error": "every holding already reads that way; nothing to change"}

    preview: dict[str, Any] = {
        "kind": "classify_assets",
        "changes": changes,
        "apply_endpoint": "PATCH /api/assets/{asset_id}",
    }
    by_id = dict(plans)
    if _can_apply(ctx, apply):
        for change in changes:
            asset = rows[uuid.UUID(change["asset_id"])]
            for field, value in by_id[asset.id].items():
                setattr(asset, field, value)
            change["after"] = _resolved(asset)
        await session.commit()
        return {**preview, "applied": True}
    for change in changes:
        asset = rows[uuid.UUID(change["asset_id"])]
        change["after"] = _resolved(_Overlay(asset, by_id[asset.id]))
    return preview


class _Overlay:
    """The holding as it would read with `values` set, without touching it."""

    def __init__(self, asset: Asset, values: dict[str, Any]) -> None:
        self._asset = asset
        self._values = values

    def __getattr__(self, name: str) -> Any:
        if name in self._values:
            return self._values[name]
        return getattr(self._asset, name)
