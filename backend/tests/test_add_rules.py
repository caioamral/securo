"""scripts/add_rules.py adds rules from a file and never replaces the workspace's own."""
import importlib.util
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models.category import Category
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.schemas.rule import RuleExportPayload

BACKEND = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("add_rules", BACKEND / "scripts" / "add_rules.py")
assert _spec is not None and _spec.loader is not None
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
add_rules = _module.add_rules


def _payload(*rules):
    return RuleExportPayload.model_validate({
        "format": "securo-categorization-rules",
        "version": 1,
        "rules": [
            {
                "name": name,
                "conditions": [{"field": "description", "op": "contains", "value": match}],
                "actions": [{"op": "set_category", "value": category}],
            }
            for name, match, category in rules
        ],
    })


async def _category(session, test_user, test_workspace, name):
    cat = Category(user_id=test_user.id, workspace_id=test_workspace.id, name=name)
    session.add(cat)
    await session.commit()
    return cat


@pytest.mark.asyncio
async def test_adds_rules_and_keeps_existing_ones(session, test_user, test_workspace):
    market = await _category(session, test_user, test_workspace, "Supermercado e hortifruti")
    session.add(Rule(
        user_id=test_user.id, workspace_id=test_workspace.id, name="ifood",
        conditions_op="and", conditions=[], actions=[], priority=0, is_active=True,
    ))
    await session.commit()

    report = await add_rules(session, test_workspace.id, test_user.id, _payload(
        ("koch", "koch", "supermercado e HORTIFRUTI"),  # category by name, any case
        ("IFOOD", "ifood", "Supermercado e hortifruti"),  # same name as an existing rule
        ("uber", "uber", "Táxi e transporte por app"),  # category missing
    ))
    await session.commit()

    assert report.created == ["koch"]
    assert report.existing == ["IFOOD"]
    assert report.missing_category == [("uber", "Táxi e transporte por app")]
    rules = (await session.execute(
        select(Rule).where(Rule.workspace_id == test_workspace.id)
    )).scalars().all()
    assert sorted(r.name for r in rules) == ["ifood", "koch"]
    koch = next(r for r in rules if r.name == "koch")
    assert koch.actions == [{"op": "set_category", "value": str(market.id)}]


@pytest.mark.asyncio
async def test_applies_only_to_uncategorized_transactions(session, test_user, test_workspace, test_account):
    market = await _category(session, test_user, test_workspace, "Supermercado")
    other = await _category(session, test_user, test_workspace, "Outros")
    common = dict(
        user_id=test_user.id, workspace_id=test_workspace.id, account_id=test_account.id,
        amount=Decimal("10.00"), currency="BRL", type="debit", source="manual", date=date(2026, 1, 5),
    )
    bare = Transaction(description="SUPERMERCADO KOCH 12", **common)
    chosen = Transaction(description="KOCH HIPERMERCADOS", category_id=other.id, **common)
    session.add_all([bare, chosen])
    await session.commit()

    report = await add_rules(
        session, test_workspace.id, test_user.id,
        _payload(("koch", "koch", "Supermercado")), apply_existing=True,
    )
    await session.commit()
    await session.refresh(bare)
    await session.refresh(chosen)

    assert report.categorized == 1
    assert bare.category_id == market.id
    assert chosen.category_id == other.id
