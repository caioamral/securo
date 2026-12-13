"""A category's spending type: how flexible its spending is (ADR 0119).

Set, changed and cleared through the category routes; the default categories
come with a suggested type, which the person changes freely.
"""
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.user import User
from app.models.workspace import Workspace
from app.services import category_service, rule_service
from app.services.category_defaults import DEFAULT_CATEGORIES

pytestmark = pytest.mark.asyncio

_SUGGESTED = {
    "housing": "fixed",
    "education": "fixed",
    "taxes": "fixed",
    "groceries": "essential_variable",
    "transport": "essential_variable",
    "health": "essential_variable",
    "food": "reducible",
    "shopping": "reducible",
    "personal_care": "reducible",
    "leisure": "cuttable",
    "subscriptions": "cuttable",
    "donations": "cuttable",
    "other": None,
    "salary": None,
    "transfers": None,
    "investments": None,
}


def test_every_default_category_has_its_suggested_type():
    assert {k: d.get("spending_type") for k, d in DEFAULT_CATEGORIES.items()} == _SUGGESTED


def test_transfer_like_defaults_take_no_type():
    for data in DEFAULT_CATEGORIES.values():
        if data.get("treat_as_transfer") or data["group"] == "income":
            assert data.get("spending_type") is None


async def test_new_workspace_gets_the_suggested_types(
    session: AsyncSession, test_user: User, test_workspace: Workspace
):
    cats = await category_service.create_default_categories(
        session, test_user.id, "pt-BR", workspace_id=test_workspace.id
    )
    assert {c.source_key: c.spending_type for c in cats} == _SUGGESTED


async def test_missing_default_created_by_a_pack_gets_its_type(
    session: AsyncSession, test_user: User, test_workspace: Workspace
):
    created = await rule_service.ensure_default_categories(
        session, test_workspace.id, test_user.id, {"groceries", "leisure"}, "en"
    )
    assert created == 2
    rows = (
        await session.execute(select(Category).where(Category.workspace_id == test_workspace.id))
    ).scalars().all()
    assert {c.source_key: c.spending_type for c in rows} == {
        "groceries": "essential_variable",
        "leisure": "cuttable",
    }


async def test_create_with_a_type(client: AsyncClient, auth_headers):
    response = await client.post(
        "/api/categories",
        headers=auth_headers,
        json={"name": "Streaming", "spending_type": "cuttable"},
    )
    assert response.status_code == 201
    assert response.json()["spending_type"] == "cuttable"


async def test_create_without_a_type_is_unclassified(client: AsyncClient, auth_headers):
    response = await client.post("/api/categories", headers=auth_headers, json={"name": "Pets"})
    assert response.status_code == 201
    assert response.json()["spending_type"] is None


async def test_change_and_clear(client: AsyncClient, auth_headers, test_categories):
    cat_id = str(test_categories[0].id)
    response = await client.patch(
        f"/api/categories/{cat_id}", headers=auth_headers, json={"spending_type": "reducible"}
    )
    assert response.status_code == 200
    assert response.json()["spending_type"] == "reducible"

    # Changing something else keeps the type.
    response = await client.patch(
        f"/api/categories/{cat_id}", headers=auth_headers, json={"color": "#112233"}
    )
    assert response.json()["spending_type"] == "reducible"

    # An explicit null clears it.
    response = await client.patch(
        f"/api/categories/{cat_id}", headers=auth_headers, json={"spending_type": None}
    )
    assert response.status_code == 200
    assert response.json()["spending_type"] is None


async def test_a_value_outside_the_scale_is_refused(client: AsyncClient, auth_headers, test_categories):
    cat_id = str(test_categories[0].id)
    response = await client.patch(
        f"/api/categories/{cat_id}", headers=auth_headers, json={"spending_type": "luxury"}
    )
    assert response.status_code == 422
    response = await client.post(
        "/api/categories", headers=auth_headers, json={"name": "X", "spending_type": "investment"}
    )
    assert response.status_code == 422


async def test_viewer_cannot_change_it(client: AsyncClient, viewer_auth_headers, test_categories):
    response = await client.patch(
        f"/api/categories/{test_categories[0].id}",
        headers=viewer_auth_headers,
        json={"spending_type": "fixed"},
    )
    assert response.status_code == 403


async def test_a_category_of_another_workspace_is_not_reached(
    client: AsyncClient, auth_headers, session: AsyncSession, test_user: User
):
    other = Workspace(
        id=uuid.uuid4(),
        name="Elsewhere",
        kind="personal",
        created_by_user_id=test_user.id,
        default_currency="BRL",
    )
    session.add(other)
    await session.flush()
    foreign = Category(
        id=uuid.uuid4(),
        user_id=test_user.id,
        workspace_id=other.id,
        name="Aluguel",
        icon="house",
        color="#6B7280",
    )
    session.add(foreign)
    await session.commit()
    foreign_id = foreign.id

    response = await client.patch(
        f"/api/categories/{foreign_id}", headers=auth_headers, json={"spending_type": "fixed"}
    )
    assert response.status_code == 404
    session.expire_all()
    stored = (await session.execute(select(Category).where(Category.id == foreign_id))).scalar_one()
    assert stored.spending_type is None


# What counts as saved (ADR 0119): the default Investments category, and a switch per category.


def test_only_investments_counts_as_saved_by_default():
    assert {k for k, d in DEFAULT_CATEGORIES.items() if d.get("counts_as_saved")} == {"investments"}
    assert DEFAULT_CATEGORIES["investments"]["treat_as_transfer"] is True


async def test_new_workspace_investments_counts_as_saved(
    session: AsyncSession, test_user: User, test_workspace: Workspace
):
    cats = await category_service.create_default_categories(
        session, test_user.id, "pt-BR", workspace_id=test_workspace.id
    )
    assert {c.source_key for c in cats if c.counts_as_saved} == {"investments"}


async def test_counts_as_saved_through_the_api(client: AsyncClient, auth_headers, test_categories):
    created = await client.post(
        "/api/categories",
        headers=auth_headers,
        json={"name": "Caixinha", "treat_as_transfer": True, "counts_as_saved": True},
    )
    assert created.status_code == 201 and created.json()["counts_as_saved"] is True
    cat_id = created.json()["id"]
    response = await client.patch(f"/api/categories/{cat_id}", headers=auth_headers, json={"counts_as_saved": False})
    assert response.status_code == 200 and response.json()["counts_as_saved"] is False
