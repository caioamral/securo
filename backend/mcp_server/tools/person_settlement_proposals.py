"""MCP proposal that closes what is past with a person (ADR 0183).

`propose_settle_with_person` records one settlement with a person that moves no
money: the same "Paguei" / "Recebi" button of the People page, with the amount
worked out. A person who sent more than what was put on them, or whose old rows
cannot be linked one by one, is settled up to a date: what is still to come from
`keep_from` on stays owed, everything before is closed.

The balance a person shows already counts what is still due from them, so
settling the whole balance would also close that. `keep_from` leaves it open: the
amount is whatever brings the balance to exactly the person's part of the
expenses that count on or after that date.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.transaction import Transaction
from app.models.transaction_split import TransactionSplit
from app.schemas.group_settlement import GroupSettlementCreate
from app.services import balance_service, settlement_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import resolve_workspace_id
from mcp_server.tools.person_split_proposals import _find_person, _money, _people
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_CENT = Decimal("0.01")


def _day(value: Any, name: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise ValueError(f"{name} must be a date, YYYY-MM-DD") from None


async def _still_due(
    session: AsyncSession, ws_id: uuid.UUID, member_id: uuid.UUID, currency: str, keep_from: date
) -> Decimal:
    """The person's part of the expenses counting on or after `keep_from`, in
    `currency`: what stays owed when the past is closed."""
    total = (
        await session.execute(
            select(func.coalesce(func.sum(TransactionSplit.share_amount), 0))
            .join(Transaction, Transaction.id == TransactionSplit.transaction_id)
            .where(
                TransactionSplit.workspace_id == ws_id,
                TransactionSplit.group_member_id == member_id,
                Transaction.workspace_id == ws_id,
                Transaction.type == "debit",
                Transaction.currency == currency,
                Transaction.effective_date >= keep_from,
            )
        )
    ).scalar_one()
    return Decimal(total).quantize(_CENT)


@tool(
    name="propose_settle_with_person",
    description=_PROPOSAL_PREFACE
    + (
        "Close what is past with a person of the people group by recording one settlement that moves no money "
        "(the People page's Paguei / Recebi, with the amount worked out; no transaction is created). Use it for a "
        "person who sent more than what was put on them, or whose old rows cannot be linked one by one. Send "
        "`keep_from` (YYYY-MM-DD) to leave open what they still owe from that date: the person's part of the "
        "expenses counting on or after it (a card purchase counts on the day its bill is paid) stays on the "
        "balance, everything before is closed, so the next payment they make pays it. Or send `amount` to settle "
        "exactly that. The direction follows the balance: you pay them when you owe them more than what stays "
        "open, they pay you otherwise. One currency per call (`currency`, default the group's). The preview shows "
        "the balance, what stays open and the settlement; nothing is written without `apply`."
    ),
    parameters={
        "type": "object",
        "properties": {
            "person": {"type": "string", "description": "The person's member id or name."},
            "keep_from": {
                "type": "string",
                "description": "Date, YYYY-MM-DD: what counts on or after it stays owed. Not with `amount`.",
            },
            "amount": {
                "type": "number",
                "exclusiveMinimum": 0,
                "description": "Settle exactly this amount (the direction follows the balance). Not with `keep_from`.",
            },
            "currency": {"type": "string", "description": "ISO code; default the group's currency."},
            "date": {"type": "string", "description": "Date of the settlement, YYYY-MM-DD; default today."},
            "notes": {"type": "string", "description": "A note kept on the settlement."},
            "apply": _APPLY_FIELD,
        },
        "required": ["person"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "groups"],
)
async def propose_settle_with_person(
    *,
    session: AsyncSession,
    ctx: CallContext,
    person: str,
    keep_from: str | None = None,
    amount: float | None = None,
    currency: str | None = None,
    date: str | None = None,  # noqa: A002 - the tool's argument name
    notes: str | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    if (keep_from is None) == (amount is None):
        return {"error": "send `keep_from` or `amount`, one of them"}
    group, members = await _people(session, ws_id)
    if group is None:
        return {"error": "this workspace has no people group yet; split a transaction with a person first"}
    try:
        member = _find_person(members, person)
        when = _day(date, "date") if date else app_today()
        cutoff = _day(keep_from, "keep_from") if keep_from else None
        fixed = _money(amount, "amount") if amount is not None else None
    except ValueError as exc:
        return {"error": str(exc)}
    me = next((m for m in members if m.is_self), None)
    if me is None:
        return {"error": "the people group has no member for you"}

    balances = await balance_service.compute_balances(session, group.id, ws_id, ctx.user_id)
    if balances is None:
        return {"error": "group not found or not visible to this user"}
    code = (currency or balances.get("default_currency") or "BRL").upper()
    line = next((ln for ln in balances.get("lines", []) if ln["member_id"] == member.id and ln["currency"] == code), None)
    balance = Decimal(str(line["amount"])).quantize(_CENT) if line else Decimal("0.00")

    open_after = Decimal("0.00")
    if cutoff is not None:
        open_after = await _still_due(session, ws_id, member.id, code, cutoff)
        gap = open_after - balance  # positive: you pay them
    else:
        assert fixed is not None
        gap = fixed if balance <= 0 else -fixed
        open_after = balance + gap
    if abs(gap) < _CENT:
        return {"error": "nothing to settle: the balance already is what should stay open", "balance": str(balance)}

    you_pay = gap > 0
    settlement = {
        "from": "you" if you_pay else member.name,
        "to": member.name if you_pay else "you",
        "amount": str(abs(gap)),
        "currency": code,
        "date": when.isoformat(),
        "creates_transaction": False,
    }
    preview: dict[str, Any] = {
        "kind": "settle_with_person",
        "person": {"id": str(member.id), "name": member.name},
        "balance": {"amount": str(balance), "currency": code, "meaning": "positive: they owe you; negative: you owe them"},
        "stays_open": {"amount": str(open_after), "keep_from": cutoff.isoformat() if cutoff else None},
        "settlement": settlement,
        "apply_endpoint": "POST /api/groups/{group_id}/settlements",
    }
    if _can_apply(ctx, apply):
        created = await settlement_service.create_settlement(
            session,
            group.id,
            ws_id,
            ctx.user_id,
            GroupSettlementCreate(
                from_member_id=me.id if you_pay else member.id,
                to_member_id=member.id if you_pay else me.id,
                amount=abs(gap),
                currency=code,
                date=when,
                notes=notes,
                create_receiver_transaction=False,
            ),
        )
        if created is None:
            return {**preview, "error": "group not found or not visible to this user"}
        return {**preview, "applied": True, "settlement_id": str(created.id)}
    return preview
