"""Proposals that link the payments of an asset bought in parts to it (ADR 0090, 0091).

A property under construction, a consortium quota or a fund paid in by capital
calls is worth what was paid into it: the transactions linked to it, and the
recurring bills whose payments follow them. These tools do what the asset's
screen does (`POST`/`DELETE /api/assets/{id}/contributions` and `/recurring`),
through the same service, so the same rules refuse the same links.

Like every `propose_*` tool they only preview, unless an external client
confirms with `apply=true` (see `proposals.py`).
"""
from __future__ import annotations

import uuid
from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import Asset
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.services import asset_contribution_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import num, parse_uuid, resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_MAX_TRANSACTIONS = 500
_MAX_RECURRING = 100


def _ids(values: list[str] | None, limit: int, field: str) -> list[uuid.UUID] | str:
    """The ids in order without repeats, or an error message."""
    if not values:
        return f"{field} is required"
    try:
        parsed = [parse_uuid(v) for v in values]
    except (ValueError, AttributeError, TypeError):
        return f"invalid {field}"
    unique = list(dict.fromkeys(u for u in parsed if u is not None))
    if not unique:
        return f"{field} is required"
    if len(unique) > limit:
        return f"at most {limit} {field} at once"
    return unique


async def _asset(session: AsyncSession, ws_id: uuid.UUID, asset_id: str) -> Asset | None:
    try:
        aid = parse_uuid(asset_id)
    except (ValueError, AttributeError, TypeError):
        return None
    if aid is None:
        return None
    return await asset_contribution_service.get_asset(session, ws_id, aid)


def _asset_brief(asset: Asset) -> dict[str, Any]:
    return {
        "id": str(asset.id),
        "name": asset.display_label,
        "type": asset.type,
        "currency": asset.currency,
        "valuation_method": asset.valuation_method,
        "purchase_price": num(asset.purchase_price),
        "contributed_amount": num(asset.contributed_amount),
        "committed_amount": num(asset.committed_amount),
    }


async def _asset_names(
    session: AsyncSession, ws_id: uuid.UUID, ids: set[uuid.UUID]
) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = await session.execute(
        select(Asset.id, Asset.name).where(Asset.id.in_(ids), Asset.workspace_id == ws_id)
    )
    return {aid: name for aid, name in rows.all()}


def _tx_brief(tx: Transaction, names: dict[uuid.UUID, str]) -> dict[str, Any]:
    return {
        "id": str(tx.id),
        "date": tx.date.isoformat(),
        "description": tx.description,
        "amount": num(tx.amount),
        "currency": tx.currency,
        "type": tx.type,
        "account_id": str(tx.account_id) if tx.account_id else None,
        "current_asset_id": str(tx.asset_id) if tx.asset_id else None,
        "current_asset_name": names.get(tx.asset_id) if tx.asset_id else None,
    }


def _recurring_brief(bill: RecurringTransaction, names: dict[uuid.UUID, str]) -> dict[str, Any]:
    return {
        "id": str(bill.id),
        "description": bill.description,
        "amount": num(bill.amount),
        "currency": bill.currency,
        "type": bill.type,
        "frequency": bill.frequency,
        "next_occurrence": bill.next_occurrence.isoformat() if bill.next_occurrence else None,
        "end_date": bill.end_date.isoformat() if bill.end_date else None,
        "is_active": bool(bill.is_active),
        "current_asset_id": str(bill.asset_id) if bill.asset_id else None,
        "current_asset_name": names.get(bill.asset_id) if bill.asset_id else None,
    }


async def _summary(session: AsyncSession, asset: Asset) -> dict[str, Any]:
    data = await asset_contribution_service.summary(session, asset)
    keep = (
        "opening_amount", "paid_in", "paid_back", "contributed_amount", "total",
        "committed_amount", "uncovered", "remaining", "open_ended", "next_date",
        "next_amount", "last_date",
    )
    return jsonable_encoder({k: data.get(k) for k in keep})


@tool(
    name="propose_link_asset_transactions",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for linking transactions that already exist to the asset they paid "
        "into (a property under construction's installments and balloon payments, a "
        "consortium's installments, a fund's capital calls, a down payment) or that brought "
        "money back from it. A linked transaction adds to what the asset's value counts as "
        "paid (valuation_method 'contributions'), and a credit takes from it. A transaction "
        "linked to another asset moves here (`moves_from` lists them). Refused: transfers "
        "between accounts, opening balances, loan payments with a principal/interest "
        "breakdown (they belong to the loan), and assets kept by a quote, a connection or "
        "a buy/sell ledger. For installments that repeat, prefer "
        "propose_link_asset_recurring, which also links the bill's future payments. Ids "
        "come from list_assets and list_transactions (`asset_id` shows a transaction's "
        "current link). To undo, use propose_unlink_asset_transactions."
    ),
    parameters={
        "type": "object",
        "properties": {
            "asset_id": {"type": "string", "format": "uuid"},
            "transaction_ids": {
                "type": "array",
                "items": {"type": "string", "format": "uuid"},
                "minItems": 1,
                "maxItems": _MAX_TRANSACTIONS,
            },
            "apply": _APPLY_FIELD,
        },
        "required": ["asset_id", "transaction_ids"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "assets"],
)
async def propose_link_asset_transactions(
    *,
    session: AsyncSession,
    ctx: CallContext,
    asset_id: str,
    transaction_ids: list[str],
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    asset = await _asset(session, ws_id, asset_id)
    if asset is None:
        return {"error": "asset not found"}
    ids = _ids(transaction_ids, _MAX_TRANSACTIONS, "transaction_ids")
    if isinstance(ids, str):
        return {"error": ids}
    try:
        await asset_contribution_service.check_linkable_asset(session, asset)
    except asset_contribution_service.ContributionError as exc:
        return {"error": str(exc)}

    rows = {
        tx.id: tx
        for tx in (
            await session.execute(
                select(Transaction).where(
                    Transaction.id.in_(ids), Transaction.workspace_id == ws_id
                )
            )
        ).scalars()
    }
    missing = [str(i) for i in ids if i not in rows]
    if missing:
        return {"error": "transaction not found", "missing_ids": missing}
    ordered = [rows[i] for i in ids]
    for tx in ordered:
        try:
            await asset_contribution_service.check_linkable_transaction(session, tx)
        except asset_contribution_service.ContributionError as exc:
            return {"error": f"{tx.description} ({tx.date.isoformat()}): {exc}"}

    to_link = [tx for tx in ordered if tx.asset_id != asset.id]
    if not to_link:
        return {"error": "every transaction is already linked to this asset; nothing to change"}
    names = await _asset_names(session, ws_id, {tx.asset_id for tx in to_link if tx.asset_id})
    preview: dict[str, Any] = {
        "kind": "link_asset_transactions",
        "asset": _asset_brief(asset),
        "transactions": [_tx_brief(tx, names) for tx in to_link],
        "already_linked_count": len(ordered) - len(to_link),
        "moves_from": [
            {"transaction_id": str(tx.id), "asset_id": str(tx.asset_id), "asset_name": names.get(tx.asset_id)}
            for tx in to_link
            if tx.asset_id is not None
        ],
        "apply_endpoint": f"POST /api/assets/{asset.id}/contributions",
    }
    if asset.valuation_method != "contributions":
        preview["warning"] = (
            "this asset's value is not counted from what was paid (valuation_method "
            f"'{asset.valuation_method}'): the links are kept and listed, but its value stays "
            "as it is"
        )

    if _can_apply(ctx, apply):
        try:
            await asset_contribution_service.link(session, ws_id, asset, [tx.id for tx in to_link])
        except asset_contribution_service.ContributionError as exc:
            await session.rollback()
            return {**preview, "error": str(exc)}
        except LookupError as exc:
            await session.rollback()
            return {**preview, "error": str(exc)}
        await session.commit()
        await session.refresh(asset)
        return {
            **preview,
            "applied": True,
            "linked_count": len(to_link),
            "contributions": await _summary(session, asset),
        }
    return preview


@tool(
    name="propose_unlink_asset_transactions",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for unlinking transactions from the asset they were linked to, so "
        "they stop counting as paid into it. Only transactions linked to this asset are "
        "accepted. A payment of a recurring bill linked to the asset is linked again the "
        "next time it is written; unlink the bill with propose_unlink_asset_recurring "
        "instead. Ids come from get_asset_contributions (`items`)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "asset_id": {"type": "string", "format": "uuid"},
            "transaction_ids": {
                "type": "array",
                "items": {"type": "string", "format": "uuid"},
                "minItems": 1,
                "maxItems": _MAX_TRANSACTIONS,
            },
            "apply": _APPLY_FIELD,
        },
        "required": ["asset_id", "transaction_ids"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "assets"],
)
async def propose_unlink_asset_transactions(
    *,
    session: AsyncSession,
    ctx: CallContext,
    asset_id: str,
    transaction_ids: list[str],
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    asset = await _asset(session, ws_id, asset_id)
    if asset is None:
        return {"error": "asset not found"}
    ids = _ids(transaction_ids, _MAX_TRANSACTIONS, "transaction_ids")
    if isinstance(ids, str):
        return {"error": ids}
    rows = {
        tx.id: tx
        for tx in (
            await session.execute(
                select(Transaction).where(
                    Transaction.id.in_(ids),
                    Transaction.workspace_id == ws_id,
                    Transaction.asset_id == asset.id,
                )
            )
        ).scalars()
    }
    not_linked = [str(i) for i in ids if i not in rows]
    if not_linked:
        return {"error": "transaction not linked to this asset", "missing_ids": not_linked}
    ordered = [rows[i] for i in ids]
    preview: dict[str, Any] = {
        "kind": "unlink_asset_transactions",
        "asset": _asset_brief(asset),
        "transactions": [_tx_brief(tx, {}) for tx in ordered],
        "apply_endpoint": f"DELETE /api/assets/{asset.id}/contributions/{{transaction_id}}",
    }
    if _can_apply(ctx, apply):
        for tx in ordered:
            await asset_contribution_service.unlink(session, ws_id, asset, tx.id)
        await session.commit()
        await session.refresh(asset)
        return {
            **preview,
            "applied": True,
            "unlinked_count": len(ordered),
            "contributions": await _summary(session, asset),
        }
    return preview


@tool(
    name="propose_link_asset_recurring",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for linking recurring transactions to the asset they pay into (a "
        "property under construction's monthly installment or yearly balloon payment, a "
        "consortium's installment, a loan's payment that pays for the asset). The bill's "
        "payments already written are linked with it (`payments_to_link`), and every "
        "payment written later is linked as it lands. With an end date, the asset shows "
        "what the bill still has to pay and the next installment (get_asset_contributions). "
        "A bill linked to another asset moves here with its payments. Refused for assets "
        "kept by a quote, a connection or a buy/sell ledger. Ids come from list_assets and "
        "list_recurring_transactions. To undo, use propose_unlink_asset_recurring."
    ),
    parameters={
        "type": "object",
        "properties": {
            "asset_id": {"type": "string", "format": "uuid"},
            "recurring_ids": {
                "type": "array",
                "items": {"type": "string", "format": "uuid"},
                "minItems": 1,
                "maxItems": _MAX_RECURRING,
            },
            "apply": _APPLY_FIELD,
        },
        "required": ["asset_id", "recurring_ids"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "assets"],
)
async def propose_link_asset_recurring(
    *,
    session: AsyncSession,
    ctx: CallContext,
    asset_id: str,
    recurring_ids: list[str],
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    asset = await _asset(session, ws_id, asset_id)
    if asset is None:
        return {"error": "asset not found"}
    ids = _ids(recurring_ids, _MAX_RECURRING, "recurring_ids")
    if isinstance(ids, str):
        return {"error": ids}
    try:
        await asset_contribution_service.check_linkable_asset(session, asset)
    except asset_contribution_service.ContributionError as exc:
        return {"error": str(exc)}
    rows = {
        bill.id: bill
        for bill in (
            await session.execute(
                select(RecurringTransaction).where(
                    RecurringTransaction.id.in_(ids),
                    RecurringTransaction.workspace_id == ws_id,
                )
            )
        ).scalars()
    }
    missing = [str(i) for i in ids if i not in rows]
    if missing:
        return {"error": "recurring transaction not found", "missing_ids": missing}
    to_link = [rows[i] for i in ids if rows[i].asset_id != asset.id]
    if not to_link:
        return {"error": "every recurring transaction is already linked to this asset; nothing to change"}

    names = await _asset_names(session, ws_id, {b.asset_id for b in to_link if b.asset_id})
    payments: list[dict[str, Any]] = []
    for bill in to_link:
        for tx in await asset_contribution_service.bill_payments(session, ws_id, bill.id):
            # What link_recurring takes along: a payment with no link, or one that
            # followed the bill to the asset it leaves.
            if tx.asset_id is None or tx.asset_id == bill.asset_id:
                payments.append(
                    {
                        "transaction_id": str(tx.id),
                        "recurring_id": str(bill.id),
                        "date": tx.date.isoformat(),
                        "description": tx.description,
                        "amount": num(tx.amount),
                        "currency": tx.currency,
                    }
                )
    preview: dict[str, Any] = {
        "kind": "link_asset_recurring",
        "asset": _asset_brief(asset),
        "recurring": [_recurring_brief(b, names) for b in to_link],
        "payments_to_link": payments,
        "payments_to_link_count": len(payments),
        "already_linked_count": len(ids) - len(to_link),
        "apply_endpoint": f"POST /api/assets/{asset.id}/recurring",
    }
    if asset.valuation_method != "contributions":
        preview["warning"] = (
            "this asset's value is not counted from what was paid (valuation_method "
            f"'{asset.valuation_method}'): the links are kept and listed, but its value stays "
            "as it is"
        )
    if _can_apply(ctx, apply):
        try:
            await asset_contribution_service.link_recurring(
                session, ws_id, asset, [b.id for b in to_link]
            )
        except (asset_contribution_service.ContributionError, LookupError) as exc:
            await session.rollback()
            return {**preview, "error": str(exc)}
        await session.commit()
        await session.refresh(asset)
        return {
            **preview,
            "applied": True,
            "linked_count": len(to_link),
            "contributions": await _summary(session, asset),
        }
    return preview


@tool(
    name="propose_unlink_asset_recurring",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for unlinking a recurring transaction from the asset, with the "
        "payments it brought there. Payments linked by hand or by a rule to another asset "
        "are left alone. Ids come from get_asset_contributions (`recurring`)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "asset_id": {"type": "string", "format": "uuid"},
            "recurring_id": {"type": "string", "format": "uuid"},
            "apply": _APPLY_FIELD,
        },
        "required": ["asset_id", "recurring_id"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "assets"],
)
async def propose_unlink_asset_recurring(
    *,
    session: AsyncSession,
    ctx: CallContext,
    asset_id: str,
    recurring_id: str,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    asset = await _asset(session, ws_id, asset_id)
    if asset is None:
        return {"error": "asset not found"}
    try:
        rid = parse_uuid(recurring_id)
    except (ValueError, AttributeError, TypeError):
        rid = None
    bill = (
        await session.scalar(
            select(RecurringTransaction).where(
                RecurringTransaction.id == rid,
                RecurringTransaction.workspace_id == ws_id,
                RecurringTransaction.asset_id == asset.id,
            )
        )
        if rid
        else None
    )
    if bill is None:
        return {"error": "recurring transaction not linked to this asset"}
    payments = list(
        (
            await session.execute(
                select(Transaction).where(
                    Transaction.workspace_id == ws_id,
                    Transaction.recurring_transaction_id == bill.id,
                    Transaction.asset_id == asset.id,
                )
            )
        ).scalars()
    )
    preview: dict[str, Any] = {
        "kind": "unlink_asset_recurring",
        "asset": _asset_brief(asset),
        "recurring": _recurring_brief(bill, {}),
        "payments_to_unlink_count": len(payments),
        "apply_endpoint": f"DELETE /api/assets/{asset.id}/recurring/{bill.id}",
    }
    if _can_apply(ctx, apply):
        await asset_contribution_service.unlink_recurring(session, ws_id, asset, bill.id)
        await session.commit()
        await session.refresh(asset)
        return {**preview, "applied": True, "contributions": await _summary(session, asset)}
    return preview
