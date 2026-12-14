"""Import the B3 movement statement through the assistant (ADR 0167).

Does what the Import screen does with that file (`POST /api/assets/import/preview`
and `/import`): the same reader, the same ledger checks and the same import log
the person can undo. Like every `propose_*` tool it only previews, unless an
external client confirms with `apply=true`. The preview is the importer's own dry
run, so what it counts is what `apply=true` writes.
"""
from __future__ import annotations

import base64
import binascii
from collections import Counter
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.providers.market_price import MarketPriceRateLimitedError
from app.services import asset_import_service, b3_statement
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import num, parse_uuid, resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_MAX_BYTES = 1_500_000
_SAMPLE = 10


@tool(
    name="propose_import_b3_statement",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for importing the B3 investor's movement statement (Extrato > "
        "Movimentação, an .xlsx) as buy and sell orders on the portfolio's holdings, the way "
        "the Import screen does. Send the file as `content_base64`. Settled trades, bonus "
        "shares, fraction auctions, splits and reverse splits become orders (earlier trades "
        "are restated in today's units); payouts, position snapshots, transfers between "
        "brokers and fixed income are left out (payouts already come from the accounts). "
        "A movement that changes units and cannot be read safely is listed in `unsupported` "
        "by row, for the user to record by hand. The orders land on the holding of each "
        "ticker in the chosen wallet (`group_id`, from the asset groups; none means the "
        "holdings with no wallet), including a stock a bank connection syncs, which keeps its "
        "units. Set `only_held` to leave out tickers already sold in full. The preview runs "
        "the import up to its end without saving: `would_import` orders land, `skipped` are "
        "already in the ledger or refused (see `errors`). The file can be large: send one "
        "year at a time if it passes 1.5 MB. An applied import can be undone from the import "
        "history (`import_log_id`). Always show the user the counts, the `errors` and the "
        "`unsupported` list before applying."
    ),
    parameters={
        "type": "object",
        "properties": {
            "filename": {"type": "string", "description": "e.g. 'movimentacao.xlsx'."},
            "content_base64": {"type": "string", "description": "The .xlsx file's bytes in base64."},
            "group_id": {"type": "string", "format": "uuid", "description": "The wallet (asset group) the holdings are in."},
            "only_held": {"type": "boolean", "default": False},
            "apply": _APPLY_FIELD,
        },
        "required": ["filename", "content_base64"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "import", "assets"],
)
async def propose_import_b3_statement(
    *,
    session: AsyncSession,
    ctx: CallContext,
    filename: str,
    content_base64: str,
    group_id: str | None = None,
    only_held: bool = False,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    try:
        raw = base64.b64decode(content_base64 or "", validate=False)
    except (binascii.Error, ValueError):
        return {"error": "content_base64 is not valid base64"}
    if not raw:
        return {"error": "the file is empty"}
    if len(raw) > _MAX_BYTES:
        return {"error": f"the file is larger than {_MAX_BYTES // 1000} KB; send one year at a time or use the Import screen"}
    if not b3_statement.is_xlsx(raw):
        return {"error": "this is not an .xlsx file; export the B3 movement statement as a spreadsheet"}
    wallet = None
    if group_id:
        try:
            wallet = parse_uuid(group_id)
        except (ValueError, AttributeError, TypeError):
            wallet = None
        if wallet is None:
            return {"error": "invalid group_id"}
    try:
        orders, row_errors, _ = b3_statement.parse_b3_movements(raw, only_held=only_held)
    except ValueError as exc:
        return {"error": f"could not read the file: {exc}"}
    if not orders:
        return {"error": "the file has no orders to import", "unsupported": [_err(e) for e in row_errors[:_SAMPLE]]}

    try:
        summary = await asset_import_service.import_orders(
            session, ws_id, ctx.user_id, orders, group_id=wallet, filename=filename,
            dry_run=not _can_apply(ctx, apply),
        )
    except MarketPriceRateLimitedError:
        return {"error": "the market data provider is rate-limiting; try again in a minute"}
    except Exception as exc:  # a wallet outside the workspace, a ledger the importer refuses
        await session.rollback()
        return {"error": str(getattr(exc, "detail", None) or exc)}

    applied = _can_apply(ctx, apply)
    all_errors = row_errors + summary["errors"]
    out: dict[str, Any] = {
        "kind": "import_b3_statement",
        "filename": filename,
        "apply_endpoint": "POST /api/assets/import",
        "parsed_count": len(orders),
        "period": {"from": min(o.date for o in orders).isoformat(), "to": max(o.date for o in orders).isoformat()},
        "holdings_created": summary["holdings_created"],
        "holdings_matched": summary["holdings_matched"],
        "skipped": summary["skipped"],
        "errors_by_reason": dict(Counter(e.reason for e in all_errors)),
        "errors": [_err(e) for e in summary["errors"][:_SAMPLE]],
        "unsupported": [_err(e) for e in row_errors[:_SAMPLE]],
        "warnings": [{"ticker": w.ticker, "reason": w.reason, "wallet": w.wallet} for w in summary["warnings"][:_SAMPLE]],
        "sample": [
            {"date": o["date"].isoformat() if hasattr(o["date"], "isoformat") else str(o["date"]),
             "ticker": o["ticker"], "kind": o["kind"], "quantity": num(o["quantity"]), "price": num(o["price"])}
            for o in (_as_dict(x) for x in summary["orders"][:_SAMPLE])
        ],
    }
    if applied:
        out["applied"] = True
        out["imported"] = summary["imported"]
        out["import_log_id"] = summary.get("import_log_id")
        out["undo"] = "The import can be undone from the import history (Import screen)."
    else:
        out["would_import"] = summary["imported"]
    return out


def _err(e: Any) -> dict[str, Any]:
    return {"row": e.row, "ticker": e.ticker, "reason": e.reason, "detail": e.detail}


def _as_dict(order: Any) -> dict[str, Any]:
    return order if isinstance(order, dict) else order.model_dump()
