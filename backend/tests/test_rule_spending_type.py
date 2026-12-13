"""A rule action that gives an outflow a spending type of its own (ADR 0129)."""
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import mcp_server.tools  # noqa: F401
from app.models.account import Account
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services.rule_engine import apply_rule_actions
from app.services.rule_service import (
    apply_all_rules,
    apply_rules_to_transaction,
    apply_single_rule,
    preview_rule,
    validate_rule_definition,
)
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

pytestmark = pytest.mark.asyncio

ACTION = [{"op": "set_spending_type", "value": "reducible"}]
CONDITION = [{"field": "description", "op": "contains", "value": "CONSERTO"}]


def _row(**kw) -> Transaction:
    base = dict(description="CONSERTO", amount=Decimal("300.00"), type="debit", transfer_pair_id=None,
                spending_type_override=None)
    base.update(kw)
    return Transaction(**base)


def test_the_engine_sets_the_type_only_where_none_is_set():
    tx = _row()
    apply_rule_actions(ACTION, tx, False)
    assert tx.spending_type_override == "reducible"

    chosen = _row(spending_type_override="fixed")
    apply_rule_actions(ACTION, chosen, False)
    assert chosen.spending_type_override == "fixed"


def test_the_engine_skips_money_in_transfers_and_unknown_types():
    credit = _row(type="credit")
    apply_rule_actions(ACTION, credit, False)
    assert credit.spending_type_override is None

    leg = _row(transfer_pair_id=uuid.uuid4())
    apply_rule_actions(ACTION, leg, False)
    assert leg.spending_type_override is None

    odd = _row()
    apply_rule_actions([{"op": "set_spending_type", "value": "luxury"}], odd, False)
    assert odd.spending_type_override is None


async def test_validation_refuses_an_unknown_type(session: AsyncSession, test_workspace):
    await validate_rule_definition(session, test_workspace.id, CONDITION, ACTION)
    with pytest.raises(ValueError, match="set_spending_type"):
        await validate_rule_definition(
            session, test_workspace.id, CONDITION, [{"op": "set_spending_type", "value": ""}]
        )


async def _world(session, test_user, test_workspace):
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Conta",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(account)
    await session.flush()

    def tx(description, override=None, kind="debit"):
        return Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
            description=description, amount=Decimal("300.00"), currency="BRL", date=date(2026, 11, 10),
            type=kind, source="manual", status="posted", spending_type_override=override,
            created_at=datetime.now(timezone.utc),
        )

    plain, chosen, refund = tx("CONSERTO PIA"), tx("CONSERTO PORTAO", "fixed"), tx("CONSERTO ESTORNO", kind="credit")
    session.add_all([plain, chosen, refund])
    rule = Rule(
        user_id=test_user.id, workspace_id=test_workspace.id, name="Consertos",
        conditions_op="and", conditions=CONDITION, actions=ACTION, priority=0, is_active=True,
    )
    session.add(rule)
    await session.commit()
    return account, rule, (plain.id, chosen.id, refund.id)


async def _types(session, ids):
    rows = dict((await session.execute(
        select(Transaction.id, Transaction.spending_type_override).where(Transaction.id.in_(ids))
    )).all())
    return [rows[i] for i in ids]


async def test_preview_counts_and_saving_applies_to_history(session, test_user, test_workspace):
    _, rule, ids = await _world(session, test_user, test_workspace)

    preview = await preview_rule(session, test_workspace.id, "and", CONDITION, ACTION)
    assert preview.matched == 3
    assert preview.will_change == 1  # the plain outflow; the chosen type and the refund stay

    changed = await apply_single_rule(session, test_workspace.id, rule)
    assert changed == 1
    assert await _types(session, list(ids)) == ["reducible", "fixed", None]


async def test_reapplying_every_rule_keeps_a_type_chosen_by_hand(session, test_user, test_workspace):
    _, _, ids = await _world(session, test_user, test_workspace)
    await apply_all_rules(session, test_workspace.id)
    assert await _types(session, list(ids)) == ["reducible", "fixed", None]
    await apply_all_rules(session, test_workspace.id)
    assert await _types(session, list(ids)) == ["reducible", "fixed", None]


async def test_a_new_row_takes_the_type_when_rules_run(session, test_user, test_workspace):
    account, _, _ = await _world(session, test_user, test_workspace)
    new = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
        description="CONSERTO GELADEIRA", amount=Decimal("150.00"), currency="BRL", date=date(2026, 12, 1),
        type="debit", source="sync", status="posted",
    )
    await apply_rules_to_transaction(session, test_user.id, new)
    assert new.spending_type_override == "reducible"


async def test_the_assistant_proposes_a_rule_that_sets_the_type(session, test_user, test_workspace):
    _, _, ids = await _world(session, test_user, test_workspace)
    assert "set_spending_type" in REGISTRY["propose_create_rule"].description
    ext = CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)

    with pytest.raises(ValueError, match="set_spending_type"):
        await REGISTRY["propose_create_rule"].handler(
            session=session, ctx=ext, name="Errado", conditions=CONDITION,
            actions=[{"op": "set_spending_type", "value": "luxury"}], apply=True,
        )

    result = await REGISTRY["propose_create_rule"].handler(
        session=session, ctx=ext, name="Consertos pelo assistente", conditions=CONDITION,
        actions=ACTION, apply=True,
    )
    assert result["applied"] is True
    assert await _types(session, list(ids)) == ["reducible", "fixed", None]


async def test_the_api_saves_the_action_and_a_viewer_cannot(client, auth_headers, viewer_auth_headers):
    body = {"name": "Consertos API", "conditions_op": "and", "conditions": CONDITION, "actions": ACTION}
    created = await client.post("/api/rules", json=body, headers=auth_headers)
    assert created.status_code in (200, 201), created.text
    assert created.json()["actions"] == ACTION

    bad = await client.post(
        "/api/rules", json={**body, "name": "Ruim", "actions": [{"op": "set_spending_type", "value": "x"}]},
        headers=auth_headers,
    )
    assert bad.status_code in (400, 422)

    viewer = await client.post("/api/rules", json={**body, "name": "Viewer"}, headers=viewer_auth_headers)
    assert viewer.status_code == 403
