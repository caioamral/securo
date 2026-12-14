"""MCP proposals that edit a category or a category group, and the switches
`propose_create_category` now takes. Same pattern as
test_mcp_notes_and_category_group_tools.py: handlers called directly, preview
without a write, apply only on the external transport."""
import uuid

import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import mcp_server.tools  # noqa: F401
from app.models.category import Category
from app.models.category_group import CategoryGroup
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


async def _mk_category(session, test_user, test_workspace, name="Empréstimo a alguém", **kw):
    cat = Category(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        **{"name": name, "icon": "circle-help", "color": "#6B7280", **kw},
    )
    session.add(cat)
    await session.commit()
    return cat


async def _fresh(session, model, pk):
    session.expire_all()
    return (await session.execute(select(model).where(model.id == pk))).scalar_one()


def test_tools_are_registered_as_proposals():
    for name in ("propose_update_category", "propose_update_category_group"):
        assert REGISTRY[name].is_proposal is True
        assert "apply" in REGISTRY[name].parameters["properties"]


async def test_update_preview_changes_nothing(session: AsyncSession, ctx, test_user, test_workspace):
    cat = await _mk_category(session, test_user, test_workspace)
    result = await _call("propose_update_category")(
        session=session, ctx=ctx, category_id=str(cat.id), treat_as_transfer=True
    )
    assert result["kind"] == "update_category"
    assert result["changes"] == {"treat_as_transfer": True}
    assert "applied" not in result
    assert (await _fresh(session, Category, cat.id)).treat_as_transfer is False


async def test_internal_context_cannot_apply(session: AsyncSession, ctx, test_user, test_workspace):
    cat = await _mk_category(session, test_user, test_workspace)
    result = await _call("propose_update_category")(
        session=session, ctx=ctx, category_id=str(cat.id), treat_as_transfer=True, apply=True
    )
    assert "applied" not in result
    assert (await _fresh(session, Category, cat.id)).treat_as_transfer is False


async def test_external_apply_marks_category_as_transfer(
    session: AsyncSession, ext_ctx, test_user, test_workspace
):
    cat = await _mk_category(session, test_user, test_workspace)
    result = await _call("propose_update_category")(
        session=session, ctx=ext_ctx, category_id=str(cat.id),
        treat_as_transfer=True, name="Empréstimos", apply=True,
    )
    assert result["applied"] is True
    assert result["result"]["treat_as_transfer"] is True
    row = await _fresh(session, Category, cat.id)
    assert row.treat_as_transfer is True and row.name == "Empréstimos"


async def test_only_passed_fields_change(session: AsyncSession, ext_ctx, test_user, test_workspace):
    cat = await _mk_category(session, test_user, test_workspace, is_ignored=False, color="#112233")
    await _call("propose_update_category")(
        session=session, ctx=ext_ctx, category_id=str(cat.id), icon="wallet", apply=True
    )
    row = await _fresh(session, Category, cat.id)
    assert (row.icon, row.color, row.treat_as_transfer, row.is_ignored) == ("wallet", "#112233", False, False)


async def test_name_collision_blocks_apply(session: AsyncSession, ext_ctx, test_user, test_workspace):
    await _mk_category(session, test_user, test_workspace, name="Mercado")
    cat = await _mk_category(session, test_user, test_workspace, name="Feira")
    result = await _call("propose_update_category")(
        session=session, ctx=ext_ctx, category_id=str(cat.id), name="mercado", apply=True
    )
    assert result["name_collision"]["name"] == "Mercado"
    assert "error" in result and "applied" not in result
    assert (await _fresh(session, Category, cat.id)).name == "Feira"


async def test_service_refusal_is_reported(session: AsyncSession, ext_ctx, test_user, test_workspace):
    cat = await _mk_category(session, test_user, test_workspace, is_system=False)
    cat_id = cat.id
    result = await _call("propose_update_category")(
        session=session, ctx=ext_ctx, category_id=str(cat_id), is_hidden=True, apply=True
    )
    assert "Only system categories" in result["error"]
    assert (await _fresh(session, Category, cat_id)).is_hidden is False


async def test_invalid_color_and_unknown_category(session: AsyncSession, ext_ctx, test_user, test_workspace):
    cat = await _mk_category(session, test_user, test_workspace)
    bad = await _call("propose_update_category")(
        session=session, ctx=ext_ctx, category_id=str(cat.id), color="red", apply=True
    )
    assert "color" in bad["error"]
    missing = await _call("propose_update_category")(
        session=session, ctx=ext_ctx, category_id=str(uuid.uuid4())
    )
    assert missing["error"] == "category not found"


async def test_group_can_be_cleared_with_null(session: AsyncSession, ext_ctx, test_user, test_workspace):
    group = CategoryGroup(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="G",
    )
    session.add(group)
    await session.commit()
    cat = await _mk_category(session, test_user, test_workspace, group_id=group.id)
    result = await _call("propose_update_category")(
        session=session, ctx=ext_ctx, category_id=str(cat.id), group_id=None, apply=True
    )
    assert result["applied"] is True
    assert (await _fresh(session, Category, cat.id)).group_id is None


async def test_create_category_takes_the_switches(session: AsyncSession, ext_ctx, test_workspace):
    result = await _call("propose_create_category")(
        session=session, ctx=ext_ctx, name="Empréstimo", treat_as_transfer=True, apply=True
    )
    assert result["applied"] is True
    assert (await _fresh(session, Category, uuid.UUID(result["id"]))).treat_as_transfer is True


async def test_group_update_preview_and_apply(session: AsyncSession, ctx, ext_ctx, test_user, test_workspace):
    group = CategoryGroup(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Casa",
    )
    session.add(group)
    await session.commit()
    preview = await _call("propose_update_category_group")(
        session=session, ctx=ctx, group_id=str(group.id), name="Moradia", apply=True
    )
    assert preview["changes"] == {"name": "Moradia"} and "applied" not in preview
    done = await _call("propose_update_category_group")(
        session=session, ctx=ext_ctx, group_id=str(group.id), name="Moradia", apply=True
    )
    assert done["applied"] is True
    assert (await _fresh(session, CategoryGroup, group.id)).name == "Moradia"


# Spending type (ADR 0119): read by list_categories, set and cleared by proposal.


async def test_list_categories_returns_the_spending_type(session: AsyncSession, ctx, test_user, test_workspace):
    cat = await _mk_category(session, test_user, test_workspace, name="Aluguel", spending_type="fixed")
    result = await _call("list_categories")(session=session, ctx=ctx)
    by_id = {c["id"]: c for c in result["items"]}
    assert by_id[str(cat.id)]["spending_type"] == "fixed"


async def test_update_proposes_sets_and_clears_the_spending_type(
    session: AsyncSession, ctx, ext_ctx, test_user, test_workspace
):
    cat = await _mk_category(session, test_user, test_workspace, name="Streaming")
    preview = await _call("propose_update_category")(
        session=session, ctx=ctx, category_id=str(cat.id), spending_type="cuttable"
    )
    assert preview["target"]["spending_type"] is None
    assert preview["changes"] == {"spending_type": "cuttable"}
    assert (await _fresh(session, Category, cat.id)).spending_type is None

    done = await _call("propose_update_category")(
        session=session, ctx=ext_ctx, category_id=str(cat.id), spending_type="cuttable", apply=True
    )
    assert done["applied"] is True and done["result"]["spending_type"] == "cuttable"

    cleared = await _call("propose_update_category")(
        session=session, ctx=ext_ctx, category_id=str(cat.id), spending_type=None, apply=True
    )
    assert cleared["changes"] == {"spending_type": None}
    assert (await _fresh(session, Category, cat.id)).spending_type is None


async def test_a_spending_type_outside_the_scale_is_refused(
    session: AsyncSession, ext_ctx, test_user, test_workspace
):
    cat = await _mk_category(session, test_user, test_workspace, name="Previdência")
    result = await _call("propose_update_category")(
        session=session, ctx=ext_ctx, category_id=str(cat.id), spending_type="investment", apply=True
    )
    assert "error" in result and "spending_type" in result["error"]
    created = await _call("propose_create_category")(
        session=session, ctx=ext_ctx, name="Previdência privada", spending_type="investment", apply=True
    )
    assert "error" in created and "applied" not in created


async def test_create_category_takes_the_spending_type(session: AsyncSession, ext_ctx, test_workspace):
    result = await _call("propose_create_category")(
        session=session, ctx=ext_ctx, name="Financiamento", spending_type="fixed", apply=True
    )
    assert result["proposed"]["spending_type"] == "fixed"
    assert (await _fresh(session, Category, uuid.UUID(result["id"]))).spending_type == "fixed"


async def test_counts_as_saved_is_read_and_proposed(session: AsyncSession, ctx, ext_ctx, test_user, test_workspace):
    cat = await _mk_category(session, test_user, test_workspace, name="Caixinha", treat_as_transfer=True)
    listed = await _call("list_categories")(session=session, ctx=ctx)
    assert next(c for c in listed["items"] if c["id"] == str(cat.id))["counts_as_saved"] is False

    done = await _call("propose_update_category")(
        session=session, ctx=ext_ctx, category_id=str(cat.id), counts_as_saved=True, apply=True
    )
    assert done["changes"] == {"counts_as_saved": True} and done["applied"] is True
    assert (await _fresh(session, Category, cat.id)).counts_as_saved is True

    created = await _call("propose_create_category")(
        session=session, ctx=ext_ctx, name="Previdência", treat_as_transfer=True, counts_as_saved=True, apply=True
    )
    assert (await _fresh(session, Category, uuid.UUID(created["id"]))).counts_as_saved is True


async def test_third_party_is_read_and_proposed(session: AsyncSession, ctx, ext_ctx, test_user, test_workspace):
    cat = await _mk_category(session, test_user, test_workspace, name="Shay")
    listed = await _call("list_categories")(session=session, ctx=ctx)
    assert next(c for c in listed["items"] if c["id"] == str(cat.id))["third_party"] is False

    done = await _call("propose_update_category")(
        session=session, ctx=ext_ctx, category_id=str(cat.id), third_party=True, apply=True
    )
    assert done["changes"] == {"third_party": True} and done["applied"] is True
    assert (await _fresh(session, Category, cat.id)).third_party is True

    created = await _call("propose_create_category")(
        session=session, ctx=ext_ctx, name="Avaaz", third_party=True, apply=True
    )
    assert (await _fresh(session, Category, uuid.UUID(created["id"]))).third_party is True


async def test_third_party_refuses_transfer_and_ignored(session: AsyncSession, ext_ctx, test_user, test_workspace):
    cat = await _mk_category(session, test_user, test_workspace, name="Caixinha", treat_as_transfer=True)
    cat_id = cat.id
    refused = await _call("propose_update_category")(
        session=session, ctx=ext_ctx, category_id=str(cat_id), third_party=True, apply=True
    )
    assert "error" in refused
    assert (await _fresh(session, Category, cat_id)).third_party is False

    refused = await _call("propose_create_category")(
        session=session, ctx=ext_ctx, name="Mix", third_party=True, is_ignored=True, apply=True
    )
    assert "error" in refused
