"""MCP proposals that put money with the people you split with (ADR 0181).

Three tools, the same writes the app makes from its People page and the
transaction dialog, so nothing has to be done by hand:

- `propose_add_person` adds someone to the people group, creating the group (with
  you in it) the first time, as `usePeople().addPerson` does.
- `propose_split_with_person` gives a person a part of an expense, a percent or an
  amount, the rest staying yours. The rule action `split_with_person` can only give
  the whole row.
- `propose_receive_from_person` registers a credit, or only a part of it, as a
  person paying back. The rule action `receive_from_person` takes the whole credit;
  a Pix that also holds a salary needs the part.

Each takes the rows in one call and is all or nothing: a row that cannot take the
change is reported and nothing is written. A row that already carries a split, a
payback or a reimbursement is never overwritten.
"""
from __future__ import annotations

import uuid
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import GroupMember
from app.models.group_settlement import GroupSettlement
from app.models.reimbursement_allocation import ReimbursementAllocation
from app.models.transaction import Transaction
from app.models.transaction_split import TransactionSplit
from app.models.user import User
from app.schemas.group import GroupCreate, GroupMemberCreate
from app.schemas.transaction import TransactionPaybackInput, TransactionPaybackPayer
from app.schemas.transaction_split import TransactionSplitInput, TransactionSplitsInput
from app.services import group_service, own_share_service, rule_people_service, settlement_service, split_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_CENT = Decimal("0.01")
_MAX_ITEMS = 100
_MAX_SHARES = 20
_DAY = {"type": ["integer", "null"], "minimum": 1, "maximum": 31}


def _money(value: Any, name: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{name} must be a number") from None
    if not number.is_finite():
        raise ValueError(f"{name} must be a number")
    return number.quantize(_CENT, rounding=ROUND_HALF_UP)


async def _people(session: AsyncSession, ws_id: uuid.UUID):
    """The people group and its members, or (None, [])."""
    group = await rule_people_service.people_group(session, ws_id)
    if group is None:
        return None, []
    members = list(
        (
            await session.execute(
                select(GroupMember).where(GroupMember.group_id == group.id).order_by(GroupMember.created_at)
            )
        ).scalars()
    )
    return group, members


def _find_person(members: list[GroupMember], person: str) -> GroupMember:
    wanted = str(person).strip()
    found = next((m for m in members if str(m.id) == wanted and not m.is_self), None)
    if found is None:
        named = [m for m in members if not m.is_self and m.name.strip().lower() == wanted.lower()]
        if len(named) > 1:
            raise ValueError(f"more than one person is named {wanted}; send the member id")
        found = named[0] if named else None
    if found is None:
        raise ValueError("person not found among the people of the group (list_groups, is_people_group)")
    return found


async def _rows(session: AsyncSession, ws_id: uuid.UUID, ids: list[uuid.UUID]) -> dict[uuid.UUID, Transaction]:
    found = (
        await session.execute(select(Transaction).where(Transaction.workspace_id == ws_id, Transaction.id.in_(ids)))
    ).scalars()
    return {t.id: t for t in found}


def _item_ids(items: Any) -> list[uuid.UUID]:
    if not isinstance(items, list) or not items:
        raise ValueError("send `items`: at least one transaction")
    if len(items) > _MAX_ITEMS:
        raise ValueError(f"send at most {_MAX_ITEMS} transactions per call")
    ids: list[uuid.UUID] = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("each item is an object with a transaction_id")
        try:
            ids.append(uuid.UUID(str(item.get("transaction_id"))))
        except ValueError:
            raise ValueError("each item needs a transaction_id (a uuid)") from None
    if len(set(ids)) != len(ids):
        raise ValueError("a transaction appears more than once")
    return ids


async def _tied_up(session: AsyncSession, ws_id: uuid.UUID, ids: list[uuid.UUID]) -> frozenset[uuid.UUID]:
    """Of these rows, the ones with a payback or a reimbursement: what `replace` never overwrites."""
    settled = select(GroupSettlement.receiver_transaction_id).where(
        GroupSettlement.workspace_id == ws_id, GroupSettlement.receiver_transaction_id.in_(ids)
    )
    anchors = select(ReimbursementAllocation.anchor_id).where(
        ReimbursementAllocation.workspace_id == ws_id, ReimbursementAllocation.anchor_id.in_(ids)
    )
    counterparts = select(ReimbursementAllocation.counterpart_id).where(
        ReimbursementAllocation.workspace_id == ws_id, ReimbursementAllocation.counterpart_id.in_(ids)
    )
    found = union_all(settled, anchors, counterparts).subquery()
    return frozenset((await session.execute(select(found.c[0]).distinct())).scalars().all())


async def _already_split(session: AsyncSession, ws_id: uuid.UUID, ids: list[uuid.UUID]) -> frozenset[uuid.UUID]:
    rows = select(TransactionSplit.transaction_id).where(
        TransactionSplit.workspace_id == ws_id, TransactionSplit.transaction_id.in_(ids)
    )
    return frozenset((await session.execute(rows.distinct())).scalars().all())


def _why_not(tx: Transaction | None, want: str, taken: frozenset[uuid.UUID], replace: bool = False) -> str | None:
    if tx is None:
        return "transaction not found"
    if tx.transfer_pair_id is not None or tx.has_category_lines or tx.source == "settlement":
        return "a transfer, a settlement or a row split across categories cannot be put with a person"
    if tx.type != want:
        return "only an expense can be split with a person" if want == "debit" else "only a credit can be a payback"
    if tx.id in taken:
        if replace:
            return "it has a payback or a reimbursement, which `replace` never overwrites; clear that first"
        return "it already has a split, a payback or a reimbursement; clear that first"
    return None


def _share_of(total: Decimal, part: dict[str, Any]) -> Decimal:
    """What one person takes: `percent` or `amount` of the row, or the whole row when neither is sent."""
    if part.get("amount") is not None and part.get("percent") is not None:
        raise ValueError("send percent or amount, not both")
    if part.get("amount") is not None:
        return _money(part["amount"], "amount")
    if part.get("percent") is not None:
        pct = Decimal(str(part["percent"]))
        if not Decimal("0") < pct <= Decimal("100"):
            raise ValueError("percent must be above 0 and at most 100")
        return (total * pct / Decimal("100")).quantize(_CENT, rounding=ROUND_HALF_UP)
    return total


def _parts_of(
    item: dict[str, Any], total: Decimal, members: list[GroupMember], person: GroupMember | None
) -> list[tuple[GroupMember, Decimal]]:
    """The people's parts of one row: `shares` (several people, the rest yours) or the top-level `person`."""
    if item.get("shares") is not None:
        if item.get("amount") is not None or item.get("percent") is not None:
            raise ValueError("send shares, or percent or amount for one person, not both")
        shares = item["shares"]
        if not isinstance(shares, list) or not 1 <= len(shares) <= _MAX_SHARES:
            raise ValueError(f"shares: between 1 and {_MAX_SHARES} people")
        parts: list[tuple[GroupMember, Decimal]] = []
        for share in shares:
            if not isinstance(share, dict) or share.get("person") is None:
                raise ValueError("each share is an object with a person and a percent or amount")
            if share.get("percent") is None and share.get("amount") is None:
                raise ValueError(f"{share['person']}: send a percent or an amount")
            who = _find_person(members, str(share["person"]))
            if any(who.id == seen.id for seen, _ in parts):
                raise ValueError(f"{who.name} appears twice on the same transaction")
            parts.append((who, _share_of(total, share)))
        if sum((theirs for _, theirs in parts), Decimal("0")) >= total:
            raise ValueError(f"the people's parts must leave something for you (below {total})")
    else:
        if person is None:
            raise ValueError("send `person`, or `shares` on each item")
        parts = [(person, _share_of(total, item))]
    for _, theirs in parts:
        if not Decimal("0") < theirs <= total:
            raise ValueError(f"the person's part must be above 0 and at most the amount ({total})")
    return parts


# --------------------------------------------------------------------- add person


@tool(
    name="propose_add_person",
    description=_PROPOSAL_PREFACE
    + (
        "Add a person to the people you split with (the group `list_groups` marks `is_people_group`), creating "
        "that group, with you in it, the first time. Optionally `pays_on_day` and `charges_until_day` (1 to 31) "
        "or `charges_by_card_bill`, for the cash plan, as in propose_set_person_schedule. The same as adding someone on the People page. "
        "A person already there with that name is an error."
    ),
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string", "minLength": 1, "maxLength": 100},
            "pays_on_day": {**_DAY, "description": "The day of the month they pay you back."},
            "charges_until_day": {**_DAY, "description": "The day their bill closes."},
            "charges_by_card_bill": {
                "type": "boolean",
                "description": "Owe each card purchase when its bill closes, instead of a fixed closing day.",
            },
            "apply": _APPLY_FIELD,
        },
        "required": ["name"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "groups"],
)
async def propose_add_person(
    *,
    session: AsyncSession,
    ctx: CallContext,
    name: str,
    pays_on_day: int | None = None,
    charges_until_day: int | None = None,
    charges_by_card_bill: bool = False,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    name = str(name).strip()
    if not name:
        return {"error": "name is required"}
    for label, day in (("pays_on_day", pays_on_day), ("charges_until_day", charges_until_day)):
        if day is not None and (isinstance(day, bool) or not isinstance(day, int) or not 1 <= day <= 31):
            return {"error": f"{label} must be a day of the month from 1 to 31"}
    if charges_until_day is not None and charges_by_card_bill:
        return {"error": "send charges_until_day or charges_by_card_bill, not both"}
    if (charges_until_day is not None or charges_by_card_bill) and pays_on_day is None:
        return {"error": "a closing day only matters with a pay day; set pays_on_day too"}
    group, members = await _people(session, ws_id)
    if any(m.name.strip().lower() == name.lower() for m in members):
        return {"error": f"{name} is already among the people"}
    preview: dict[str, Any] = {
        "kind": "add_person",
        "person": {
            "name": name,
            "pays_on_day": pays_on_day,
            "charges_until_day": charges_until_day,
            "charges_by_card_bill": bool(charges_by_card_bill),
        },
        "creates_group": group is None,
        "apply_endpoint": "POST /api/groups/{group_id}/members",
    }
    if not _can_apply(ctx, apply):
        return preview

    if group is None:
        user = await session.get(User, ctx.user_id)
        currency = ((user.preferences or {}) if user else {}).get("currency_display") or "USD"
        group = await group_service.create_group(
            session,
            ws_id,
            ctx.user_id,
            GroupCreate(
                name="People", kind="social", default_currency=currency, icon="users",
                notes=rule_people_service.PEOPLE_GROUP_NOTE,
            ),
        )
        await group_service.create_member(session, group.id, ws_id, GroupMemberCreate(name="Me", is_self=True))
    created = await group_service.create_member(
        session,
        group.id,
        ws_id,
        GroupMemberCreate(
            name=name,
            pays_on_day=pays_on_day,
            charges_until_day=charges_until_day,
            charges_by_card_bill=bool(charges_by_card_bill),
        ),
    )
    if created is None:
        return {**preview, "error": "the people group was not found"}
    return {**preview, "applied": True, "person": {**preview["person"], "id": str(created.id)}}


# ------------------------------------------------------------------ split a part


@tool(
    name="propose_split_with_person",
    description=_PROPOSAL_PREFACE
    + (
        "Give a person a part of some expenses, the rest staying yours (a trip a company pays back except the "
        "tips: `percent` 79.46). Per item, send the `transaction_id` and either `percent` (0 to 100) or `amount` "
        "(what is the person's, in the row's own currency), nothing meaning the whole row, as the rule action "
        "`split_with_person` does. `person` is a member id or name from list_groups (`is_people_group`). To split "
        "one row among several people (a 5-way dinner: 20% each, you keep the rest), give that item `shares`: a "
        "list of `{person, percent}` or `{person, amount}`, one per person, and leave the top-level `person` out; "
        "what is left after them is yours and must stay above zero. Only "
        "an expense with no split, payback or reimbursement yet; a transfer, a settlement or a row split across "
        "categories is refused. Send `replace: true` to change a split among people a row already has (say "
        "79.46% to 100%): the old split is swapped for the new one, shown as `replaces_split` in the preview; a "
        "row with a payback or a reimbursement is still refused. All or nothing: if any item cannot be written, "
        "none is and each problem is listed. Up to 100 items. The planning screens then count only your part "
        "(`scope` mine)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "person": {
                "type": "string",
                "description": "The person's member id or name, for items that give one person a part (not `shares`).",
            },
            "items": {
                "type": "array",
                "minItems": 1,
                "maxItems": _MAX_ITEMS,
                "items": {
                    "type": "object",
                    "properties": {
                        "transaction_id": {"type": "string", "format": "uuid"},
                        "percent": {"type": "number", "exclusiveMinimum": 0, "maximum": 100},
                        "amount": {"type": "number", "exclusiveMinimum": 0},
                        "shares": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": _MAX_SHARES,
                            "description": "Several people on this row, each with a percent or an amount.",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "person": {"type": "string", "description": "Member id or name."},
                                    "percent": {"type": "number", "exclusiveMinimum": 0, "maximum": 100},
                                    "amount": {"type": "number", "exclusiveMinimum": 0},
                                },
                                "required": ["person"],
                                "additionalProperties": False,
                            },
                        },
                    },
                    "required": ["transaction_id"],
                    "additionalProperties": False,
                },
            },
            "replace": {
                "type": "boolean",
                "default": False,
                "description": "Swap a split among people the row already has for this one.",
            },
            "apply": _APPLY_FIELD,
        },
        "required": ["items"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "groups"],
)
async def propose_split_with_person(
    *,
    session: AsyncSession,
    ctx: CallContext,
    items: list[dict[str, Any]],
    person: str | None = None,
    replace: bool = False,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    group, members = await _people(session, ws_id)
    if group is None:
        return {"error": "this workspace has no people group yet; add the person first (propose_add_person)"}
    try:
        member = _find_person(members, person) if person is not None else None
        ids = _item_ids(items)
    except ValueError as exc:
        return {"error": str(exc)}
    me = next((m for m in members if m.is_self), None)
    if me is None:
        return {"error": "the people group has no member for you"}
    rows = await _rows(session, ws_id, ids)
    if replace:
        taken = await _tied_up(session, ws_id, ids)
        had_split = await _already_split(session, ws_id, ids)
    else:
        taken = await own_share_service.rows_with_others_share(session, ws_id)
        had_split = frozenset()

    plan: list[tuple[Transaction, TransactionSplitsInput, list[tuple[GroupMember, Decimal]]]] = []
    problems: list[dict[str, str]] = []
    for item, tx_id in zip(items, ids):
        tx = rows.get(tx_id)
        reason = _why_not(tx, "debit", taken, replace)
        parts: list[tuple[GroupMember, Decimal]] = []
        total = Decimal("0")
        if reason is None and tx is not None:
            total = Decimal(str(tx.amount)).copy_abs()
            try:
                parts = _parts_of(item, total, members, member)
            except (ValueError, InvalidOperation) as exc:
                reason = str(exc)
        if reason is not None or tx is None:
            problems.append({"transaction_id": str(tx_id), "problem": reason or "transaction not found"})
            continue
        others = sum((theirs for _, theirs in parts), Decimal("0"))
        if len(parts) == 1 and parts[0][1] == total:
            payload = TransactionSplitsInput(
                share_type="percent",
                splits=[TransactionSplitInput(group_member_id=parts[0][0].id, share_pct=Decimal("100"))],
            )
        else:
            payload = TransactionSplitsInput(
                share_type="exact",
                splits=[
                    *(TransactionSplitInput(group_member_id=who.id, share_amount=theirs) for who, theirs in parts),
                    TransactionSplitInput(group_member_id=me.id, share_amount=total - others),
                ],
            )
        plan.append((tx, payload, parts))

    lines = []
    names: list[str] = []
    for tx, _, parts in plan:
        total = Decimal(str(tx.amount)).copy_abs()
        others = sum((theirs for _, theirs in parts), Decimal("0"))
        names.extend(who.name for who, _ in parts if who.name not in names)
        lines.append(
            {
                "transaction_id": str(tx.id),
                "description": tx.description,
                "date": tx.date.isoformat(),
                "currency": tx.currency,
                "amount": str(total),
                "person_part": str(others),
                "your_part": str(total - others),
                "shares": [{"person": who.name, "amount": str(theirs)} for who, theirs in parts],
                **({"replaces_split": True} if tx.id in had_split else {}),
            }
        )
    # One person keeps the card's name and id; several people show their names together.
    if member is not None and names == [member.name]:
        person_preview = {"id": str(member.id), "name": member.name}
    else:
        person_preview = {"id": str(member.id) if member is not None else None, "name": ", ".join(names)}
    preview: dict[str, Any] = {
        "kind": "split_with_person",
        "person": person_preview,
        "count": len(lines),
        "transactions": lines,
        "apply_endpoint": "PUT /api/transactions/{id} (splits)",
    }
    if problems:
        return {**preview, "error": "nothing was written: some transactions cannot be split", "problems": problems}
    if not _can_apply(ctx, apply):
        return preview
    for tx, payload, _ in plan:
        await split_service.replace_splits(session, tx, payload, tx.user_id)
    await session.commit()
    return {**preview, "applied": True}


# ------------------------------------------------------------- receive a part


@tool(
    name="propose_receive_from_person",
    description=_PROPOSAL_PREFACE
    + (
        "Register credits as a person paying you back, so they stop counting as income and settle what the "
        "person owes. Per item, the `transaction_id` and optionally the `amount` of it that is the payback, in "
        "the credit's own currency: nothing means all of it, as the rule action `receive_from_person` does; a "
        "part leaves the rest as income (a Pix that holds a reimbursement and a salary). `person` is a member id "
        "or name from list_groups (`is_people_group`). Only a credit with no split, payback or reimbursement "
        "yet; a transfer or a settlement's own credit is refused. All or nothing, up to 100 items."
    ),
    parameters={
        "type": "object",
        "properties": {
            "person": {"type": "string", "description": "The person's member id or name."},
            "items": {
                "type": "array",
                "minItems": 1,
                "maxItems": _MAX_ITEMS,
                "items": {
                    "type": "object",
                    "properties": {
                        "transaction_id": {"type": "string", "format": "uuid"},
                        "amount": {"type": "number", "exclusiveMinimum": 0},
                    },
                    "required": ["transaction_id"],
                    "additionalProperties": False,
                },
            },
            "apply": _APPLY_FIELD,
        },
        "required": ["person", "items"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "groups"],
)
async def propose_receive_from_person(
    *, session: AsyncSession, ctx: CallContext, person: str, items: list[dict[str, Any]], apply: bool = False
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    group, members = await _people(session, ws_id)
    if group is None:
        return {"error": "this workspace has no people group yet; add the person first (propose_add_person)"}
    try:
        member = _find_person(members, person)
        ids = _item_ids(items)
    except ValueError as exc:
        return {"error": str(exc)}
    me = next((m for m in members if m.is_self), None)
    if me is None:
        return {"error": "the people group has no member for you"}
    rows = await _rows(session, ws_id, ids)
    taken = await own_share_service.rows_with_others_share(session, ws_id)

    plan: list[tuple[Transaction, Decimal]] = []
    problems: list[dict[str, str]] = []
    for item, tx_id in zip(items, ids):
        tx = rows.get(tx_id)
        reason = _why_not(tx, "credit", taken)
        paid = Decimal("0")
        if reason is None and tx is not None:
            total = Decimal(str(tx.amount)).copy_abs()
            try:
                paid = _money(item["amount"], "amount") if item.get("amount") is not None else total
                if not Decimal("0") < paid <= total:
                    raise ValueError(f"the payback must be above 0 and at most the credit ({total})")
            except ValueError as exc:
                reason = str(exc)
        if reason is not None or tx is None:
            problems.append({"transaction_id": str(tx_id), "problem": reason or "transaction not found"})
            continue
        plan.append((tx, paid))

    lines = [
        {
            "transaction_id": str(tx.id),
            "description": tx.description,
            "date": tx.date.isoformat(),
            "currency": tx.currency,
            "amount": str(Decimal(str(tx.amount)).copy_abs()),
            "payback": str(paid),
            "stays_income": str(Decimal(str(tx.amount)).copy_abs() - paid),
        }
        for tx, paid in plan
    ]
    preview: dict[str, Any] = {
        "kind": "receive_from_person",
        "person": {"id": str(member.id), "name": member.name},
        "count": len(lines),
        "transactions": lines,
        "apply_endpoint": "PUT /api/transactions/{id} (payback)",
    }
    if problems:
        return {**preview, "error": "nothing was written: some transactions cannot be a payback", "problems": problems}
    if not _can_apply(ctx, apply):
        return preview
    for tx, paid in plan:
        await settlement_service.replace_receiver_settlements(
            session,
            tx,
            TransactionPaybackInput(
                group_id=group.id,
                to_member_id=me.id,
                payers=[TransactionPaybackPayer(member_id=member.id, amount=paid)],
            ),
            ws_id,
            tx.user_id,
        )
    await session.commit()
    return {**preview, "applied": True}
