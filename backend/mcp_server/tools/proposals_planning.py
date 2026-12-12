"""Proposals for the planning screens: link a bill to the transaction that paid it,
send card purchases to the next bill, close the month.

Like every `propose_*` tool they only preview, unless an external client
confirms with `apply=true` (see `proposals.py`).
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.month_close import MonthCloseBudgetItem, MonthCloseRequest
from app.services import (
    card_bill_report_service,
    month_close_service,
    recurring_transaction_service,
    transaction_service,
)
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import num, parse_date, parse_uuid, resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply


@tool(
    name="propose_link_recurring_transaction",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for linking a transaction that already exists to the recurring bill it paid "
        "(e.g. 'that charge was my gym fee'). The link is what the match at sync would have done: the "
        "bill counts the transaction as its payment. With `occurrence_date` (the due date it paid), a "
        "bill whose next occurrence is that date or earlier moves past it. Ids come from "
        "list_recurring_transactions and list_transactions (`recurring_transaction_id` shows what a "
        "transaction is already linked to). To undo a link, use propose_unlink_recurring_transaction."
    ),
    parameters={
        "type": "object",
        "properties": {
            "recurring_id": {"type": "string", "format": "uuid"},
            "transaction_id": {"type": "string", "format": "uuid"},
            "occurrence_date": {"type": "string", "format": "date"},
            "apply": _APPLY_FIELD,
        },
        "required": ["recurring_id", "transaction_id"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "recurring"],
)
async def propose_link_recurring_transaction(
    *,
    session: AsyncSession,
    ctx: CallContext,
    recurring_id: str,
    transaction_id: str,
    occurrence_date: str | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    rid, tid = parse_uuid(recurring_id), parse_uuid(transaction_id)
    recurring = (
        await recurring_transaction_service.get_recurring_transaction(session, rid, ws_id) if rid else None
    )
    if recurring is None:
        return {"error": "recurring transaction not found"}
    tx = await transaction_service.get_transaction(session, tid, ws_id) if tid else None
    if tx is None:
        return {"error": "transaction not found"}
    if tx.recurring_transaction_id not in (None, recurring.id):
        return {"error": "the transaction is already linked to another recurring bill"}
    if tx.recurring_transaction_id == recurring.id:
        return {"error": "the transaction is already linked to this recurring bill; nothing to change"}
    occurrence = parse_date(occurrence_date)

    preview = {
        "kind": "link_recurring_transaction",
        "recurring": {
            "id": str(recurring.id),
            "description": recurring.description,
            "amount": num(recurring.amount),
            "currency": recurring.currency,
            "next_occurrence": recurring.next_occurrence.isoformat() if recurring.next_occurrence else None,
        },
        "transaction": {
            "id": str(tx.id),
            "date": tx.date.isoformat(),
            "description": tx.description,
            "amount": num(tx.amount),
            "currency": tx.currency,
        },
        "occurrence_date": occurrence.isoformat() if occurrence else None,
        "apply_endpoint": f"POST /api/recurring-transactions/{recurring.id}/link",
    }
    if _can_apply(ctx, apply):
        try:
            linked = await recurring_transaction_service.link_transaction(
                session, recurring.id, ws_id, tx.id, occurrence
            )
        except recurring_transaction_service.TransactionAlreadyLinked:
            return {**preview, "error": "the transaction is already linked to another recurring bill"}
        if linked is None:
            return {**preview, "error": "recurring transaction or transaction not found"}
        return {**preview, "applied": True}
    return preview


@tool(
    name="propose_unlink_recurring_transaction",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for clearing a transaction's link to a recurring bill (a wrong auto-match). "
        "Only the link is cleared; the transaction and the bill stay as they are."
    ),
    parameters={
        "type": "object",
        "properties": {"transaction_id": {"type": "string", "format": "uuid"}, "apply": _APPLY_FIELD},
        "required": ["transaction_id"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "recurring"],
)
async def propose_unlink_recurring_transaction(
    *, session: AsyncSession, ctx: CallContext, transaction_id: str, apply: bool = False
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    tid = parse_uuid(transaction_id)
    tx = await transaction_service.get_transaction(session, tid, ws_id) if tid else None
    if tx is None:
        return {"error": "transaction not found"}
    if tx.recurring_transaction_id is None:
        return {"error": "the transaction is not linked to a recurring bill; nothing to change"}
    preview = {
        "kind": "unlink_recurring_transaction",
        "transaction": {
            "id": str(tx.id),
            "date": tx.date.isoformat(),
            "description": tx.description,
            "amount": num(tx.amount),
            "currency": tx.currency,
            "recurring_transaction_id": str(tx.recurring_transaction_id),
        },
        "apply_endpoint": f"PATCH /api/transactions/{tx.id}/unlink-recurring",
    }
    if _can_apply(ctx, apply):
        done = await transaction_service.unlink_recurring_transaction(session, tx.id, ws_id)
        if done is None:
            return {**preview, "error": "transaction not found or not linked"}
        return {**preview, "applied": True}
    return preview


@tool(
    name="propose_move_to_next_bill",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for 'from this purchase on, it goes to the next card bill' (the card bills "
        "screen). The bank does not say which bill a recent purchase falls on; the purchase named, and "
        "the later ones of the same card and bill that the bank has not linked to a bill, take the "
        "next bill's due date. The preview says how many purchases move and to which due date. "
        "Get the transaction id from list_transactions on a credit card account."
    ),
    parameters={
        "type": "object",
        "properties": {"transaction_id": {"type": "string", "format": "uuid"}, "apply": _APPLY_FIELD},
        "required": ["transaction_id"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "accounts"],
)
async def propose_move_to_next_bill(
    *, session: AsyncSession, ctx: CallContext, transaction_id: str, apply: bool = False
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    tid = parse_uuid(transaction_id)
    if tid is None:
        return {"error": "card purchase not found"}
    try:
        count, due = await card_bill_report_service.move_to_next_bill(session, ws_id, tid, dry_run=True)
    except card_bill_report_service.NotACardPurchase:
        return {"error": "card purchase not found"}
    preview = {
        "kind": "move_to_next_bill",
        "transaction_id": str(tid),
        "purchases_moved": count,
        "to_bill_due_date": due.isoformat(),
        "apply_endpoint": "POST /api/forecast/card-bills/move-to-next",
    }
    if _can_apply(ctx, apply):
        try:
            count, due = await card_bill_report_service.move_to_next_bill(session, ws_id, tid)
        except card_bill_report_service.NotACardPurchase:
            return {**preview, "error": "card purchase not found"}
        return {**preview, "applied": True, "purchases_moved": count, "to_bill_due_date": due.isoformat()}
    return preview


@tool(
    name="propose_close_month",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for closing a month that is over (the Month close screen): it writes the next "
        "month's budget and records the month as closed. `budgets` lists the categories whose next-month "
        "limit should change (`amount`, and `card_amount` for the part paid on the card); a category with "
        "separate directions (get_month_close shows a row per side) takes one item per side, with `direction` "
        "`inflow` (to receive) or `outflow` (to pay); any other category takes `auto` (the default). Left out, the "
        "next month's budget stays as get_month_close shows it and the month is only marked closed. The "
        "preview lists each change with the current and the new limit. Subscription and installment "
        "decisions (cancel, keep) are not made here: use propose_cancel_recurring_transaction for those. "
        "Closing an already closed month again just updates it."
    ),
    parameters={
        "type": "object",
        "properties": {
            "month": {"type": "string", "format": "date", "description": "Any date in the month to close"},
            "budgets": {
                "type": "array",
                "maxItems": 500,
                "items": {
                    "type": "object",
                    "properties": {
                        "category_id": {"type": "string", "format": "uuid"},
                        "direction": {"type": "string", "enum": ["auto", "inflow", "outflow"], "default": "auto"},
                        "amount": {"type": "number", "minimum": 0},
                        "card_amount": {"type": "number", "minimum": 0, "default": 0},
                    },
                    "required": ["category_id", "amount"],
                    "additionalProperties": False,
                },
            },
            "apply": _APPLY_FIELD,
        },
        "required": ["month"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "budgets"],
)
async def propose_close_month(
    *,
    session: AsyncSession,
    ctx: CallContext,
    month: str,
    budgets: list[dict[str, Any]] | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    target = parse_date(month)
    if target is None:
        return {"error": "month must be a date (YYYY-MM-DD)"}
    target = target.replace(day=1)
    try:
        items = [
            MonthCloseBudgetItem(
                category_id=uuid.UUID(str(b["category_id"])),
                direction=b.get("direction") or "auto",
                amount=Decimal(str(b["amount"])),
                card_amount=Decimal(str(b.get("card_amount") or 0)),
            )
            for b in (budgets or [])
        ]
    except (ValueError, KeyError, ArithmeticError) as exc:
        return {"error": f"invalid budgets: {exc}"}

    current = await month_close_service.build_month_close(session, ws_id, target)
    if not current.closable:
        return {"error": "only a month that is over can be closed"}
    rows = {(row.category_id, row.direction): row for row in current.budgets}
    changes = []
    for item in items:
        row = rows.get((item.category_id, item.direction))
        before = (row.amount, row.card_amount) if row else (Decimal("0"), Decimal("0"))
        if before == (item.amount, item.card_amount):
            continue
        changes.append(
            {
                "category_id": str(item.category_id),
                "category_name": row.category_name if row else None,
                "direction": item.direction,
                "current_amount": num(before[0]),
                "current_card_amount": num(before[1]),
                "new_amount": num(item.amount),
                "new_card_amount": num(item.card_amount),
            }
        )

    preview = {
        "kind": "close_month",
        "month": target.isoformat(),
        "next_month": current.next_month.isoformat(),
        "already_closed": current.closed_at is not None,
        "currency": current.currency,
        "budget_changes": changes,
        "apply_endpoint": f"POST /api/budgets/close/{target.isoformat()}",
    }
    if _can_apply(ctx, apply):
        try:
            await month_close_service.close_month(
                session, ws_id, ctx.user_id, target, MonthCloseRequest(budgets=items)
            )
        except month_close_service.MonthNotClosable as exc:
            return {**preview, "error": str(exc)}
        except ValueError as exc:
            return {**preview, "error": str(exc)}
        return {**preview, "applied": True}
    return preview
