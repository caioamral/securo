"""MCP: split an existing transaction across categories, change or undo the split."""
import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import mcp_server.tools  # noqa: F401
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.models.transaction_category_line import TransactionCategoryLine
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def external(test_user, test_workspace) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True, role="owner")


@pytest_asyncio.fixture
async def internal(test_user, test_workspace) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, conversation_id=uuid.uuid4())


@pytest_asyncio.fixture
async def setup(session: AsyncSession, test_user, test_workspace):
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Conta", type="checking", balance=Decimal("0"), currency="BRL",
    )
    cats = [
        Category(id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name=n)
        for n in ("Mercado", "Casa")
    ]
    tx = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        account_id=account.id, description="Compra", amount=Decimal("200"),
        amount_primary=Decimal("200"), currency="BRL", date=date(2026, 12, 1),
        type="debit", source="manual", status="posted",
    )
    session.add_all([account, *cats, tx])
    await session.commit()
    return tx, cats


def _lines(cats, a="120", b="80"):
    return {
        "share_type": "exact",
        "lines": [
            {"category_id": str(cats[0].id), "amount": float(a)},
            {"category_id": str(cats[1].id), "amount": float(b)},
        ],
    }


async def _call(ctx, session, **kw):
    return await REGISTRY["propose_update_transaction"].handler(session=session, ctx=ctx, **kw)


async def test_preview_does_not_write(session, internal, setup):
    tx, cats = setup
    out = await _call(internal, session, transaction_id=str(tx.id), category_lines=_lines(cats))
    assert out["changes"]["category_lines"]["lines"][0]["category_name"] == "Mercado"
    assert "applied" not in out
    assert (await session.execute(select(TransactionCategoryLine))).first() is None


async def test_apply_splits_then_undoes(session, external, setup):
    tx, cats = setup
    out = await _call(external, session, transaction_id=str(tx.id), category_lines=_lines(cats), apply=True)
    assert out["applied"] is True
    assert out["transaction"]["is_category_split"] is True
    assert [p["amount"] for p in out["transaction"]["category_lines"]] == [120.0, 80.0]

    out = await _call(
        external, session, transaction_id=str(tx.id),
        category_lines={"share_type": "exact", "lines": []}, apply=True,
    )
    assert out["applied"] is True
    assert out["transaction"]["is_category_split"] is False
    assert out["transaction"]["category_id"] == str(cats[0].id)  # largest part


async def test_rejects_bad_sums_and_conflicts(session, external, setup):
    tx, cats = setup
    out = await _call(external, session, transaction_id=str(tx.id), category_lines=_lines(cats, "100", "50"))
    assert "error" in out
    out = await _call(
        external, session, transaction_id=str(tx.id),
        category_lines=_lines(cats), category_id=str(cats[0].id),
    )
    assert "error" in out
    out = await _call(
        external, session, transaction_id=str(tx.id),
        category_lines={"share_type": "exact", "lines": []},
    )
    assert "not split" in out["error"]


async def test_new_amount_validates_against_new_total(session, external, setup):
    tx, cats = setup
    out = await _call(
        external, session, transaction_id=str(tx.id), amount=150,
        category_lines=_lines(cats, "100", "50"), apply=True,
    )
    assert out["applied"] is True
    assert out["transaction"]["amount"] == 150.0


async def test_accepts_json_text_from_clients_with_an_old_schema(session, external, setup):
    import json

    tx, cats = setup
    out = await _call(
        external, session, transaction_id=str(tx.id),
        category_lines=json.dumps(_lines(cats)), apply=True,
    )
    assert out["applied"] is True
    assert out["transaction"]["is_category_split"] is True


async def test_rejects_non_object_category_lines_without_crashing(session, external, setup):
    tx, cats = setup
    for bad in ("not json", "[1, 2]", 5):
        out = await _call(external, session, transaction_id=str(tx.id), category_lines=bad)
        assert out["error"].startswith("invalid category_lines")
