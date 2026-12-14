"""Proposals that edit a category or a category group.

`propose_create_category` and `propose_create_category_group` live in
`proposals.py`. These two change what exists, through the same services the
screens use (`category_service.update_category`,
`category_group_service.update_group`), so the same rules refuse the same
edits: a category used in a split cannot be ignored or hidden, a switch of
`separate_directions` carries the budgets over, only system rows can be hidden.

Like every `propose_*` tool they only preview, unless an external client
confirms with `apply=true` (see `proposals.py`).
"""
from __future__ import annotations

from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.schemas.category import SPENDING_TYPE_HELP, SPENDING_TYPES, CategoryUpdate
from app.schemas.category_group import CategoryGroupUpdate
from app.services import category_group_service, category_service
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import like_literal, parse_uuid, resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply


_CATEGORY_FIELDS = (
    "name",
    "icon",
    "color",
    "group_id",
    "treat_as_transfer",
    "is_ignored",
    "is_hidden",
    "separate_directions",
    "spending_type",
    "counts_as_saved",
    "third_party",
)
_GROUP_FIELDS = ("name", "icon", "color", "position", "is_hidden")


def _first_error(exc: ValidationError) -> str:
    err = exc.errors()[0]
    where = ".".join(str(p) for p in err["loc"])
    return f"{where}: {err['msg']}" if where else err["msg"]


def _category_view(c: Category) -> dict[str, Any]:
    return {
        "id": str(c.id),
        "name": c.name,
        "icon": c.icon,
        "color": c.color,
        "group_id": str(c.group_id) if c.group_id else None,
        "is_system": bool(c.is_system),
        "treat_as_transfer": bool(c.treat_as_transfer),
        "is_ignored": bool(c.is_ignored),
        "is_hidden": bool(c.is_hidden),
        "separate_directions": bool(c.separate_directions),
        "spending_type": c.spending_type,
        "counts_as_saved": bool(c.counts_as_saved),
        "third_party": bool(c.third_party),
    }


@tool(
    name="propose_update_category",
    description=_PROPOSAL_PREFACE
    + (
        "Preview a change to a category's settings: name, icon, color, group "
        "(`group_id` null takes it out of its group), and the switches "
        "`treat_as_transfer` (money under it is neither income nor expense: "
        "loans lent and repaid, moves between own accounts), `is_ignored` "
        "(its rows leave reports and balances), `is_hidden` (system "
        "categories only) and `separate_directions` (money in and out kept "
        "apart), and `spending_type` (how flexible its spending is; null "
        "clears it) and `counts_as_saved` (on a transfer-like category, money moved "
        "out under it counts as set aside in Income × Consumption) and `third_party` (the money under it is someone "
        "else's, advanced and paid back; not allowed with `treat_as_transfer` or `is_ignored`). Only the fields you pass change. Returns the current values "
        "and the proposed ones. When turning `separate_directions` on for a "
        "category that has budgets, say which side they plan with "
        "`existing_budgets_direction`. `deactivate_rules` turns off the rules "
        "that assign a category being hidden."
    ),
    parameters={
        "type": "object",
        "properties": {
            "category_id": {"type": "string", "format": "uuid"},
            "name": {"type": "string", "minLength": 1, "maxLength": 100},
            "icon": {"type": "string", "maxLength": 50},
            "color": {"type": "string", "pattern": "^#[0-9a-fA-F]{3}([0-9a-fA-F]{3})?$"},
            "group_id": {"type": ["string", "null"], "format": "uuid"},
            "treat_as_transfer": {"type": "boolean"},
            "is_ignored": {"type": "boolean"},
            "is_hidden": {"type": "boolean"},
            "separate_directions": {"type": "boolean"},
            "spending_type": {
                "type": ["string", "null"],
                "enum": [*SPENDING_TYPES, None],
                "description": SPENDING_TYPE_HELP,
            },
            "counts_as_saved": {"type": "boolean"},
            "third_party": {"type": "boolean"},
            "existing_budgets_direction": {"type": "string", "enum": ["inflow", "outflow"]},
            "deactivate_rules": {"type": "boolean", "default": False},
            "apply": _APPLY_FIELD,
        },
        "required": ["category_id"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "categories"],
)
async def propose_update_category(
    *,
    session: AsyncSession,
    ctx: CallContext,
    category_id: str,
    deactivate_rules: bool = False,
    apply: bool = False,
    **fields: Any,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    cid = parse_uuid(category_id)
    category = await category_service.get_category(session, cid, ws_id) if cid else None
    if category is None:
        return {"kind": "update_category", "error": "category not found"}

    allowed = set(_CATEGORY_FIELDS) | {"existing_budgets_direction"}
    unknown = set(fields) - allowed
    if unknown:
        return {"kind": "update_category", "error": f"unknown fields: {sorted(unknown)}"}
    try:
        data = CategoryUpdate(**fields)
    except ValidationError as exc:
        return {"kind": "update_category", "error": _first_error(exc)}

    changes = data.model_dump(exclude_unset=True, mode="json")
    changes.pop("existing_budgets_direction", None)
    current = _category_view(category)
    changed = {k: v for k, v in changes.items() if current.get(k) != v}

    preview: dict[str, Any] = {
        "kind": "update_category",
        "target": current,
        "changes": changed,
        "apply_endpoint": f"PATCH /api/categories/{category.id}",
    }
    if "name" in changed:
        clash = (
            await session.execute(
                select(Category.id, Category.name).where(
                    Category.workspace_id == ws_id,
                    Category.id != category.id,
                    Category.name.ilike(like_literal(str(changed["name"]).strip()), escape="\\"),
                )
            )
        ).first()
        preview["name_collision"] = {"id": str(clash.id), "name": clash.name} if clash else None
    if not changed:
        preview["note"] = "nothing would change"

    if _can_apply(ctx, apply) and changed:
        collision = preview.get("name_collision")
        if collision:
            return {**preview, "error": f"category named {collision['name']!r} already exists"}
        try:
            updated = await category_service.update_category(
                session, category.id, ws_id, data, deactivate_rules=deactivate_rules
            )
        except (
            category_service.CategoryVisibilityError,
            category_service.CategoryGroupNotFoundError,
        ) as exc:
            await session.rollback()
            return {**preview, "error": str(exc)}
        if updated is None:
            return {**preview, "error": "category not found"}
        return {**preview, "applied": True, "id": str(updated.id), "result": _category_view(updated)}
    return preview


@tool(
    name="propose_update_category_group",
    description=_PROPOSAL_PREFACE
    + (
        "Preview a change to a category group: name, icon, color, position or "
        "`is_hidden` (system groups only). Only the fields you pass change."
    ),
    parameters={
        "type": "object",
        "properties": {
            "group_id": {"type": "string", "format": "uuid"},
            "name": {"type": "string", "minLength": 1, "maxLength": 100},
            "icon": {"type": "string", "maxLength": 50},
            "color": {"type": "string", "pattern": "^#[0-9a-fA-F]{3}([0-9a-fA-F]{3})?$"},
            "position": {"type": "integer"},
            "is_hidden": {"type": "boolean"},
            "apply": _APPLY_FIELD,
        },
        "required": ["group_id"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "categories"],
)
async def propose_update_category_group(
    *,
    session: AsyncSession,
    ctx: CallContext,
    group_id: str,
    apply: bool = False,
    **fields: Any,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    gid = parse_uuid(group_id)
    group = await category_group_service.get_group(session, gid, ws_id) if gid else None
    if group is None:
        return {"kind": "update_category_group", "error": "category group not found"}
    unknown = set(fields) - set(_GROUP_FIELDS)
    if unknown:
        return {"kind": "update_category_group", "error": f"unknown fields: {sorted(unknown)}"}
    try:
        data = CategoryGroupUpdate(**fields)
    except ValidationError as exc:
        return {"kind": "update_category_group", "error": _first_error(exc)}

    current = {
        "id": str(group.id),
        "name": group.name,
        "icon": group.icon,
        "color": group.color,
        "position": group.position,
        "is_system": bool(group.is_system),
        "is_hidden": bool(group.is_hidden),
    }
    changes = data.model_dump(exclude_unset=True, mode="json")
    changed = {k: v for k, v in changes.items() if current.get(k) != v}
    preview: dict[str, Any] = {
        "kind": "update_category_group",
        "target": current,
        "changes": changed,
        "apply_endpoint": f"PATCH /api/category-groups/{group.id}",
    }
    if not changed:
        preview["note"] = "nothing would change"
    if _can_apply(ctx, apply) and changed:
        try:
            updated = await category_group_service.update_group(session, group.id, ws_id, data)
        except category_group_service.CategoryGroupVisibilityError as exc:
            await session.rollback()
            return {**preview, "error": str(exc)}
        if updated is None:
            return {**preview, "error": "category group not found"}
        return {**preview, "applied": True, "id": str(updated.id)}
    return preview
