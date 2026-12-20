"""MCP proposals that merge duplicate categories or delete an unused one.

Same pattern as test_mcp_category_proposals.py: handlers called directly,
preview without a write, apply only on the external transport."""
import uuid
from datetime import date
from decimal import Decimal

import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import mcp_server.tools  # noqa: F401
from app.models.budget import Budget
from app.models.category import Category
from app.models.transaction import Transaction
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY


@pytest_asyncio.fixture
async def ctx(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4())


@pytest_asyncio.fixture
async def ext_ctx(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


def _call(name: str):
    return REGISTRY[name].handler


async def _mk(session, test_user, test_workspace, name, **kw):
    cat = Category(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        **{"name": name, "icon": "circle-help", "color": "#6B7280", **kw},
    )
    session.add(cat)
    await session.commit()
    return cat


async def _mk_tx(session, test_user, test_workspace, account, category, description="x"):
    tx = Transaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        account_id=account.id, category_id=category.id, description=description,
        amount=Decimal("10.00"), date=date(2026, 12, 1), type="debit",
        source="manual", currency="BRL",
    )
    session.add(tx)
    await session.commit()
    return tx


async def _category_of(session: AsyncSession, tx_id: uuid.UUID) -> uuid.UUID | None:
    tx = await session.get(Transaction, tx_id)
    assert tx is not None
    return tx.category_id


async def _exists(session, cid) -> bool:
    session.expire_all()
    found = await session.execute(select(Category.id).where(Category.id == cid))
    return found.scalar_one_or_none() is not None


def test_tools_are_registered_as_proposals():
    for name in ("propose_merge_categories", "propose_delete_category"):
        assert REGISTRY[name].is_proposal is True
        assert "apply" in REGISTRY[name].parameters["properties"]


async def test_merge_preview_changes_nothing(
    session: AsyncSession, ctx, test_user, test_workspace, test_account
):
    keep = await _mk(session, test_user, test_workspace, "Compras")
    dup = await _mk(session, test_user, test_workspace, "Compras (geral)")
    tx = await _mk_tx(session, test_user, test_workspace, test_account, dup)
    dup_id, tx_id = dup.id, tx.id

    result = await _call("propose_merge_categories")(
        session=session, ctx=ctx, source_ids=[str(dup_id)], target_id=str(keep.id)
    )
    assert result["kind"] == "merge_categories"
    assert result["sources"][0]["usage"]["transactions"] == 1
    assert "applied" not in result
    assert await _exists(session, dup_id)
    session.expire_all()
    assert (await _category_of(session, tx_id)) == dup_id


async def test_internal_context_cannot_apply(
    session: AsyncSession, ctx, test_user, test_workspace
):
    keep = await _mk(session, test_user, test_workspace, "Compras")
    dup = await _mk(session, test_user, test_workspace, "Compras (geral)")
    result = await _call("propose_merge_categories")(
        session=session, ctx=ctx, source_ids=[str(dup.id)], target_id=str(keep.id), apply=True
    )
    assert "applied" not in result
    assert await _exists(session, dup.id)


async def test_external_apply_moves_everything_and_deletes_the_source(
    session: AsyncSession, ext_ctx, test_user, test_workspace, test_account
):
    keep = await _mk(session, test_user, test_workspace, "Compras")
    dup = await _mk(session, test_user, test_workspace, "Compras (geral)")
    other = await _mk(session, test_user, test_workspace, "Compras online")
    tx1 = await _mk_tx(session, test_user, test_workspace, test_account, dup)
    tx2 = await _mk_tx(session, test_user, test_workspace, test_account, other)
    session.add(Budget(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        category_id=dup.id, amount=Decimal("300"), month=date(2026, 12, 1),
    ))
    await session.commit()
    keep_id, dup_id, other_id, tx1_id, tx2_id = keep.id, dup.id, other.id, tx1.id, tx2.id

    result = await _call("propose_merge_categories")(
        session=session, ctx=ext_ctx,
        source_ids=[str(dup_id), str(other_id)], target_id=str(keep_id), apply=True,
    )
    assert result["applied"] is True
    assert set(result["merged_ids"]) == {str(dup_id), str(other_id)}
    assert not await _exists(session, dup_id)
    assert not await _exists(session, other_id)
    session.expire_all()
    assert (await _category_of(session, tx1_id)) == keep_id
    assert (await _category_of(session, tx2_id)) == keep_id
    budgets = (await session.execute(select(Budget).where(Budget.category_id == keep_id))).scalars().all()
    assert [b.amount for b in budgets] == [Decimal("300")]


async def test_merge_warns_when_the_transfer_switch_differs(
    session: AsyncSession, ctx, test_user, test_workspace
):
    keep = await _mk(session, test_user, test_workspace, "Compras")
    dup = await _mk(session, test_user, test_workspace, "Transf", treat_as_transfer=True)
    result = await _call("propose_merge_categories")(
        session=session, ctx=ctx, source_ids=[str(dup.id)], target_id=str(keep.id)
    )
    assert any("treat_as_transfer" in w for w in result["warnings"])


async def test_merge_refuses_bad_input(session: AsyncSession, ext_ctx, test_user, test_workspace):
    keep = await _mk(session, test_user, test_workspace, "Compras")
    keep_id = keep.id
    handler = _call("propose_merge_categories")
    same = await handler(session=session, ctx=ext_ctx, source_ids=[str(keep_id)], target_id=str(keep_id), apply=True)
    assert "error" in same and await _exists(session, keep_id)
    missing = await handler(session=session, ctx=ext_ctx, source_ids=[str(uuid.uuid4())], target_id=str(keep_id), apply=True)
    assert "not found" in missing["error"]
    no_target = await handler(session=session, ctx=ext_ctx, source_ids=[str(keep_id)], target_id=str(uuid.uuid4()))
    assert no_target["error"] == "target category not found"


async def test_delete_unused_category(
    session: AsyncSession, ctx, ext_ctx, test_user, test_workspace
):
    cat = await _mk(session, test_user, test_workspace, "Sobrando")
    cat_id = cat.id
    handler = _call("propose_delete_category")
    preview = await handler(session=session, ctx=ctx, category_id=str(cat_id), apply=True)
    assert preview["kind"] == "delete_category" and "applied" not in preview
    assert await _exists(session, cat_id)
    result = await handler(session=session, ctx=ext_ctx, category_id=str(cat_id), apply=True)
    assert result["applied"] is True
    assert not await _exists(session, cat_id)


async def test_delete_refuses_a_category_in_use(
    session: AsyncSession, ext_ctx, test_user, test_workspace, test_account
):
    cat = await _mk(session, test_user, test_workspace, "Em uso")
    await _mk_tx(session, test_user, test_workspace, test_account, cat)
    result = await _call("propose_delete_category")(
        session=session, ctx=ext_ctx, category_id=str(cat.id), apply=True
    )
    assert "propose_merge_categories" in result["error"]
    assert result["usage"]["transactions"] == 1
    assert "applied" not in result
    assert await _exists(session, cat.id)
