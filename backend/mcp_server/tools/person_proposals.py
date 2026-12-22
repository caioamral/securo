"""MCP proposal that sets the day a person pays you back (ADR 0176).

`propose_set_person_schedule` sets, for a person of the people group, the day of
the month they pay (`pays_on_day`) and the day their bill closes
(`charges_until_day`), the two fields the cash plan projects what they owe you
from. It is the same as the two selects of the People page and writes through
`group_service.update_member`, so the member keeps every other field.
"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import GroupMember
from app.schemas.group import GroupMemberUpdate
from app.services import group_service, rule_people_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_UNSET: Any = object()

_DAY_FIELD = {
    "type": ["integer", "null"],
    "minimum": 1,
    "maximum": 31,
}


def _day(value: Any, name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 31:
        raise ValueError(f"{name} must be a day of the month from 1 to 31, or null to clear it")
    return value


@tool(
    name="propose_set_person_schedule",
    description=_PROPOSAL_PREFACE
    + (
        "Set when a person you split with pays you back, for the cash plan: `pays_on_day`, the day of the "
        "month they pay (1 to 31; a short month pays on its last day), and `charges_until_day`, the day their "
        "bill closes, so they owe on a pay day only what was dated up to the last such day before it (a "
        "purchase after it waits for the next month), or `charges_by_card_bill`, to owe each card purchase "
        "once its bill closed, on its own card and following a purchase moved to the next bill (other "
        "rows by their date); the two exclude each other. Send only what changes; null clears a day. A person "
        "with no `pays_on_day` is listed apart as awaiting a date and never projected. `person` is a "
        "member's id or name from list_groups (the group with `is_people_group`). The same as the two "
        "selects on the People page. Do not use it for someone who pays on no fixed day: leave them without one."
    ),
    parameters={
        "type": "object",
        "properties": {
            "person": {"type": "string", "description": "The person's member id or name."},
            "pays_on_day": {**_DAY_FIELD, "description": "The day of the month they pay, or null to clear."},
            "charges_until_day": {**_DAY_FIELD, "description": "The day their bill closes, or null to clear."},
            "charges_by_card_bill": {
                "type": "boolean",
                "description": "Owe each card purchase when its bill closes, instead of a fixed closing day.",
            },
            "apply": _APPLY_FIELD,
        },
        "required": ["person"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "groups"],
)
async def propose_set_person_schedule(
    *,
    session: AsyncSession,
    ctx: CallContext,
    person: str,
    pays_on_day: Any = _UNSET,
    charges_until_day: Any = _UNSET,
    charges_by_card_bill: bool | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    if pays_on_day is _UNSET and charges_until_day is _UNSET and charges_by_card_bill is None:
        return {"error": "send pays_on_day, charges_until_day or charges_by_card_bill"}
    try:
        proposed: dict[str, int | bool | None] = {}
        if pays_on_day is not _UNSET:
            proposed["pays_on_day"] = _day(pays_on_day, "pays_on_day")
        if charges_until_day is not _UNSET:
            proposed["charges_until_day"] = _day(charges_until_day, "charges_until_day")
    except ValueError as exc:
        return {"error": str(exc)}
    if charges_by_card_bill and proposed.get("charges_until_day") is not None:
        return {"error": "send charges_until_day or charges_by_card_bill, not both"}

    group = await rule_people_service.people_group(session, ws_id)
    if group is None:
        return {"error": "this workspace has no people group yet; split a transaction with a person first"}
    members = list(
        (
            await session.execute(
                select(GroupMember).where(GroupMember.group_id == group.id).order_by(GroupMember.created_at)
            )
        ).scalars()
    )
    wanted = str(person).strip()
    member = next((m for m in members if str(m.id) == wanted), None)
    if member is None:
        named = [m for m in members if m.name.strip().lower() == wanted.lower()]
        if len(named) > 1:
            return {"error": f"more than one person is named {wanted}; send the member id"}
        member = named[0] if named else None
    if member is None or member.is_self:
        return {"error": "person not found among the people of the group (list_groups, is_people_group)"}

    current = {
        "pays_on_day": member.pays_on_day,
        "charges_until_day": member.charges_until_day,
        "charges_by_card_bill": bool(member.charges_by_card_bill),
    }
    if charges_by_card_bill is not None:
        proposed["charges_by_card_bill"] = bool(charges_by_card_bill)
    # One cutoff at a time: choosing one clears the other.
    if proposed.get("charges_by_card_bill") and current["charges_until_day"] is not None:
        proposed["charges_until_day"] = None
    elif proposed.get("charges_until_day") is not None and current["charges_by_card_bill"]:
        proposed["charges_by_card_bill"] = False
    after = {**current, **proposed}
    if (after["charges_until_day"] is not None or after["charges_by_card_bill"]) and after["pays_on_day"] is None:
        return {"error": "a closing day only matters with a pay day; set pays_on_day too"}
    changes = {k: {"from": current[k], "to": v} for k, v in proposed.items() if current[k] != v}
    preview: dict[str, Any] = {
        "kind": "set_person_schedule",
        "person": {"id": str(member.id), "name": member.name},
        "current": current,
        "proposed": after,
        "changes": changes,
        "apply_endpoint": "PATCH /api/groups/{group_id}/members/{member_id}",
    }
    if not changes:
        return {**preview, "error": "nothing to change: the person already has these days"}
    if _can_apply(ctx, apply):
        updated = await group_service.update_member(
            session, group.id, uuid.UUID(str(member.id)), ws_id, GroupMemberUpdate.model_validate(proposed)
        )
        if updated is None:
            return {**preview, "error": "person not found"}
        return {
            **preview,
            "applied": True,
            "current": {
                "pays_on_day": updated.pays_on_day,
                "charges_until_day": updated.charges_until_day,
                "charges_by_card_bill": bool(updated.charges_by_card_bill),
            },
        }
    return preview
