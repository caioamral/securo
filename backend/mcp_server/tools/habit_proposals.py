"""MCP proposals that count two card habits (ADR 0203) or subscriptions (ADR 0205) together.

`propose_merge_card_habits` folds one habit of `get_card_recurring` into another
(or undoes it): the same as "Join with…" on the Habits tab. The purchases of both
become one habit, with the cost, the months and the trend of the group. It writes
through `card_recurring_merge_service`, so the detection itself is unchanged.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.forecast import CardRecurringKindEnum
from app.services import card_recurring_merge_service, card_recurring_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply


def _habit_of(items: list, wanted: str):
    """The habit whose `key` or `brand` is ``wanted``."""
    wanted = wanted.strip().lower()
    habits = [i for i in items if i.kind == CardRecurringKindEnum.HABIT]
    return next((i for i in habits if i.key.lower() == wanted or i.brand.lower() == wanted), None)


@tool(
    name="propose_merge_card_habits",
    description=_PROPOSAL_PREFACE
    + (
        "Count a card habit together with another one: `habit` is folded into `into`, both taken from "
        "get_card_recurring (a `key` such as 'padaria alfa:habit' or its `brand`). Use it when the same seller "
        "comes in under two names (two card machines) or two company numbers, which the detection cannot tell. "
        "The purchases of both become one habit, with the cost, months and trend of the group; the detection is "
        "unchanged and nothing is deleted. Send `into` null to undo the merge of `habit`. Only habits can be "
        "joined, never subscriptions. The same as \"Join with…\" on the Habits tab. Do not join two different "
        "sellers: when unsure, ask."
    ),
    parameters={
        "type": "object",
        "properties": {
            "habit": {"type": "string", "description": "The key or brand of the habit that is folded into the other."},
            "into": {
                "type": ["string", "null"],
                "description": "The key or brand of the habit it is counted with; null undoes the merge.",
            },
            "apply": _APPLY_FIELD,
        },
        "required": ["habit", "into"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "recurring"],
)
async def propose_merge_card_habits(
    *,
    session: AsyncSession,
    ctx: CallContext,
    habit: str,
    into: str | None,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    found = await card_recurring_service.detect_card_recurring(session, ws_id)
    merges = await card_recurring_merge_service.merges_for(session, ws_id)
    source = _habit_of(found.items, str(habit))
    folded_before = {m.brand for i in found.items for m in i.merged}
    if source is None:
        # A habit that is already folded is not an item any more: undoing it needs its brand.
        brand = str(habit).strip().lower().removesuffix(":habit")
        if into is None and (brand in folded_before or brand in merges):
            preview = {"kind": "merge_card_habits", "habit": {"brand": brand}, "into": None, "undo": True}
            if _can_apply(ctx, apply):
                await card_recurring_merge_service.set_merge(session, ws_id, brand, None)
                return {**preview, "applied": True}
            return {**preview, "apply_endpoint": "PUT /api/forecast/card-recurring/merge"}
        return {"error": "habit not found among the habits of get_card_recurring"}

    if into is None:
        preview = {
            "kind": "merge_card_habits",
            "habit": {"brand": source.brand, "key": source.key},
            "into": None,
            "undo": True,
            "apply_endpoint": "PUT /api/forecast/card-recurring/merge",
        }
        if not source.merged:
            return {**preview, "error": "nothing to undo: this habit has nothing counted into it"}
        # Undoing a habit that others were folded into gives each of them back.
        if _can_apply(ctx, apply):
            for m in source.merged:
                await card_recurring_merge_service.set_merge(session, ws_id, m.brand, None)
            return {**preview, "applied": True}
        return {**preview, "gives_back": [m.brand for m in source.merged]}

    target = _habit_of(found.items, str(into))
    if target is None:
        return {"error": "`into` is not a habit of get_card_recurring"}
    if target.brand == source.brand:
        return {"error": "a habit cannot be counted with itself"}
    if merges.get(target.brand) == source.brand:
        return {"error": "that would join the two habits into each other; undo the other merge first"}
    preview = {
        "kind": "merge_card_habits",
        "habit": {"brand": source.brand, "key": source.key, "names": source.merchant_names[:3]},
        "into": {"brand": target.brand, "key": target.key, "names": target.merchant_names[:3]},
        "result": {
            "occurrence_count": source.occurrence_count + target.occurrence_count,
            "annual_cost": str(source.annual_cost + target.annual_cost),
            "monthly_cost": str(source.monthly_cost + target.monthly_cost),
        },
        "apply_endpoint": "PUT /api/forecast/card-recurring/merge",
    }
    if _can_apply(ctx, apply):
        await card_recurring_merge_service.set_merge(session, ws_id, source.brand, target.brand)
        return {**preview, "applied": True}
    return preview


# --- subscriptions that changed their name (ADR 0205) -----------------------------------------


def _subscription_of(items: list, wanted: str):
    """The subscription whose `key` or `brand` is ``wanted`` (a stopped one first when a brand has several)."""
    wanted = wanted.strip().lower()
    subs = [i for i in items if i.kind == CardRecurringKindEnum.SUBSCRIPTION]
    found = [i for i in subs if i.key.lower() == wanted or i.brand.lower() == wanted]
    return sorted(found, key=lambda i: i.is_active)[0] if found else None


@tool(
    name="propose_merge_card_subscriptions",
    description=_PROPOSAL_PREFACE
    + (
        "Count a card subscription together with another one: `subscription` is folded into `into`, both taken "
        "from get_card_recurring (a `key` such as 'videoclub:monthly' or its `brand`). Use it when a plan changed "
        "the name it is charged under, so the old name looks stopped and the new one looks like a new "
        "subscription. The charges of both are then read as one subscription, with its months and its current "
        "price; the detection is unchanged and nothing is deleted. Send `into` null to undo the merge of "
        "`subscription`. Only subscriptions can be joined here (habits have propose_merge_card_habits). "
        "Normally the old name is stopped and the new one is billing; if both are billing now, ask first."
    ),
    parameters={
        "type": "object",
        "properties": {
            "subscription": {
                "type": "string",
                "description": "The key or brand of the subscription that is folded into the other (usually the old name).",
            },
            "into": {
                "type": ["string", "null"],
                "description": "The key or brand of the subscription it is counted with (usually the new name); null undoes the merge.",
            },
            "apply": _APPLY_FIELD,
        },
        "required": ["subscription", "into"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "recurring"],
)
async def propose_merge_card_subscriptions(
    *,
    session: AsyncSession,
    ctx: CallContext,
    subscription: str,
    into: str | None,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    found = await card_recurring_service.detect_card_recurring(session, ws_id)
    merges = await card_recurring_merge_service.merges_for(session, ws_id, "subscription")
    source = _subscription_of(found.items, str(subscription))
    endpoint = "PUT /api/forecast/card-recurring/merge"
    if source is None:
        # A subscription that is already folded is not an item any more: undoing it needs its brand.
        brand = str(subscription).strip().lower().split(":")[0]
        folded_before = {m.brand for i in found.items for m in i.merged}
        if into is None and (brand in folded_before or brand in merges):
            preview = {"kind": "merge_card_subscriptions", "subscription": {"brand": brand}, "into": None, "undo": True}
            if _can_apply(ctx, apply):
                await card_recurring_merge_service.set_merge(session, ws_id, brand, None, "subscription")
                return {**preview, "applied": True}
            return {**preview, "apply_endpoint": endpoint}
        return {"error": "subscription not found among the subscriptions of get_card_recurring"}

    if into is None:
        preview = {
            "kind": "merge_card_subscriptions",
            "subscription": {"brand": source.brand, "key": source.key},
            "into": None,
            "undo": True,
            "apply_endpoint": endpoint,
        }
        if not source.merged:
            return {**preview, "error": "nothing to undo: this subscription has nothing counted into it"}
        if _can_apply(ctx, apply):
            for m in source.merged:
                await card_recurring_merge_service.set_merge(session, ws_id, m.brand, None, "subscription")
            return {**preview, "applied": True}
        return {**preview, "gives_back": [m.brand for m in source.merged]}

    target = _subscription_of(found.items, str(into))
    if target is None:
        return {"error": "`into` is not a subscription of get_card_recurring"}
    if target.brand == source.brand:
        return {"error": "a subscription cannot be counted with itself"}
    if merges.get(target.brand) == source.brand:
        return {"error": "that would join the two subscriptions into each other; undo the other merge first"}
    preview = {
        "kind": "merge_card_subscriptions",
        "subscription": {
            "brand": source.brand, "key": source.key, "names": source.merchant_names[:3], "active": source.is_active,
        },
        "into": {
            "brand": target.brand, "key": target.key, "names": target.merchant_names[:3], "active": target.is_active,
        },
        "result": {
            "occurrence_count": source.occurrence_count + target.occurrence_count,
            "first_seen_date": str(min(source.first_seen_date, target.first_seen_date)),
            "monthly_cost": str(target.monthly_cost),
            "annual_cost": str(target.annual_cost),
        },
        "apply_endpoint": endpoint,
    }
    if source.is_active and target.is_active:
        preview["warning"] = "both are billing now: confirm they are the same plan before applying"
    if _can_apply(ctx, apply):
        await card_recurring_merge_service.set_merge(session, ws_id, source.brand, target.brand, "subscription")
        return {**preview, "applied": True}
    return preview
