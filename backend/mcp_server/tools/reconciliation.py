"""The rules that match money to what was expected: a recurring bill, a
transfer's other leg, an invoice (the Rules → Reconciliation page).

A read of the rules this workspace runs, and a proposal that changes one of
them through `reconciliation_rule_service`, the same as the page's PATCH.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.api.reconciliation import _find_custom
from app.models.workspace import Workspace
from app.services import reconciliation_rule_service as rules
from app.services.module_service import resolve_modules
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply

_NODES_TEXT = (
    "Sets (`node`): `reconciliation.match_recurring` (a charge or deposit "
    "against a recurring transaction, which then counts as paid), "
    "`reconciliation.match_transfer` (the two legs of a move between own "
    "accounts), `reconciliation.match_invoice` (a payment against an issued "
    "invoice, invoicing module only)."
)


def _compact(strategy: dict[str, Any], position: int) -> dict[str, Any]:
    return {
        "id": strategy["id"],
        "name": strategy.get("name"),
        "origin": strategy.get("origin", "default"),
        "customised": bool(strategy.get("customised")),
        "enabled": bool(strategy.get("enabled", True)),
        "outcome": strategy.get("outcome", "suggest"),
        "position": position,
        "when": strategy.get("when", {}),
    }


async def _nodes(session: AsyncSession, workspace_id) -> tuple[str, ...]:
    workspace = await session.get(Workspace, workspace_id)
    if workspace is None:
        return ()
    return rules.nodes_for(resolve_modules(workspace))


@tool(
    name="list_reconciliation_rules",
    description=(
        "List the reconciliation rules this workspace runs, in the order they "
        "are tried: how a synced transaction is matched to a recurring "
        "transaction, to the other leg of a transfer or to an invoice. Each "
        "rule has its conditions (`when`: same account, amount exact or "
        "within a `percent` tolerance, date window in days before and after, "
        "description similarity from 0 to 1, a single candidate required) and "
        "whether it links on its own or only suggests. " + _NODES_TEXT
    ),
    parameters={"type": "object", "properties": {}, "additionalProperties": False},
    tags=["read", "reconciliation"],
)
async def list_reconciliation_rules(
    *, session: AsyncSession, ctx: CallContext
) -> dict[str, Any]:
    workspace_id = await resolve_workspace_id(session, ctx)
    out = []
    for node in await _nodes(session, workspace_id):
        policy = await rules.resolve(session, workspace_id, node)
        out.append(
            {
                "node": node,
                "rules": [_compact(s, i) for i, s in enumerate(policy["strategies"])],
            }
        )
    return {"nodes": out}


@tool(
    name="propose_update_reconciliation_rule",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for changing one reconciliation rule (see "
        "list_reconciliation_rules for `node` and `rule_id`). Pass only what "
        "changes: `amount_tolerance_percent` (0 = the exact amount; 5 lets a "
        "recurring bill of 100 match a charge from 95 to 105), the date "
        "window, the minimum description similarity, whether a single "
        "candidate is required, whether it links or suggests, and whether "
        "it runs. A rule that links on an approximate amount must require a "
        "single candidate: when a tolerance is set on a linking rule and "
        "`unique_candidate` is not given, the proposal turns it on, so two "
        "possible bills become a suggestion instead of a guess. Returns the "
        "rule now next to the rule as it would be. " + _NODES_TEXT
    ),
    parameters={
        "type": "object",
        "properties": {
            "node": {"type": "string"},
            "rule_id": {"type": "string"},
            "enabled": {"type": "boolean"},
            "outcome": {"type": "string", "enum": ["link", "suggest"]},
            "amount_tolerance_percent": {
                "type": "number",
                "minimum": 0,
                "maximum": 100,
                "description": "0 for the exact amount",
            },
            "before_days": {"type": "integer", "minimum": 0, "maximum": 365},
            "after_days": {"type": "integer", "minimum": 0, "maximum": 365},
            "description_similarity": {
                "type": "number",
                "minimum": 0,
                "maximum": 1,
                "description": "0 ignores the description; 1 needs the same words",
            },
            "unique_candidate": {"type": "boolean"},
            "apply": _APPLY_FIELD,
        },
        "required": ["node", "rule_id"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "reconciliation"],
)
async def propose_update_reconciliation_rule(
    *,
    session: AsyncSession,
    ctx: CallContext,
    node: str,
    rule_id: str,
    enabled: bool | None = None,
    outcome: str | None = None,
    amount_tolerance_percent: float | None = None,
    before_days: int | None = None,
    after_days: int | None = None,
    description_similarity: float | None = None,
    unique_candidate: bool | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    workspace_id = await resolve_workspace_id(session, ctx)
    if node not in await _nodes(session, workspace_id):
        return {"error": "unknown node"}
    policy = await rules.resolve(session, workspace_id, node)
    found = [
        (i, s) for i, s in enumerate(policy["strategies"]) if s["id"] == rule_id
    ]
    if not found:
        return {"error": "rule not found"}
    position, current = found[0]
    current_when = current.get("when", {})

    patch: dict[str, Any] = {}
    when: dict[str, Any] = {}
    notes: list[str] = []
    if enabled is not None:
        patch["enabled"] = bool(enabled)
    if outcome is not None:
        patch["outcome"] = outcome
    if amount_tolerance_percent is not None:
        try:
            percent = Decimal(str(amount_tolerance_percent))
        except InvalidOperation:
            return {"error": "invalid amount_tolerance_percent"}
        amount = {
            key: value
            for key, value in (current_when.get("amount") or {}).items()
            if key in ("min", "max")
        }
        if percent == 0:
            amount["match"] = "exact"
        else:
            amount.update(match="tolerance", percent=str(percent.normalize()))
        when["amount"] = amount
    if before_days is not None or after_days is not None:
        window = current_when.get("date") or {}
        when["date"] = {
            "before_days": window.get("before_days", 0) if before_days is None else before_days,
            "after_days": window.get("after_days", 0) if after_days is None else after_days,
        }
    if description_similarity is not None:
        when["description_similarity"] = {"min": str(description_similarity)}
    if unique_candidate is not None:
        when["unique_candidate"] = bool(unique_candidate)

    approximate = (when.get("amount") or current_when.get("amount") or {}).get(
        "match", "exact"
    ) in ("tolerance", "partial")
    links = (patch.get("outcome") or current.get("outcome")) == "link"
    if (
        approximate
        and links
        and unique_candidate is None
        and not current_when.get("unique_candidate")
    ):
        when["unique_candidate"] = True
        notes.append(
            "single candidate turned on: a rule that links on an approximate "
            "amount must require one, so two possible matches become a suggestion"
        )
    if when:
        patch["when"] = when
    if not patch:
        return {"error": "no changes provided"}

    try:
        clean = rules.validate_config(patch, whole=False)
    except rules.RuleError as exc:
        return {"error": exc.message, "code": exc.code}
    proposed = rules._merge(current, clean)
    preview: dict[str, Any] = {
        "kind": "update_reconciliation_rule",
        "node": node,
        "current": _compact(current, position),
        "proposed": _compact(proposed, position),
        "changes": clean,
        "apply_endpoint": f"PATCH /api/reconciliation/rules/{node}/{rule_id}",
    }
    if notes:
        preview["notes"] = notes

    if not _can_apply(ctx, apply):
        return preview

    try:
        custom = await _find_custom(session, workspace_id, node, rule_id)
        if custom is not None:
            await rules.update_custom(
                session, custom, config=rules._merge(custom.config, clean)
            )
        else:
            await rules.upsert_override(
                session, workspace_id, ctx.user_id, node, rule_id, clean
            )
    except rules.RuleError as exc:
        return {**preview, "applied": False, "error": exc.message, "code": exc.code}
    await session.commit()
    fresh = await rules.resolve(session, workspace_id, node)
    rule = next((s for s in fresh["strategies"] if s["id"] == rule_id), proposed)
    return {**preview, "applied": True, "rule": _compact(rule, position)}
