"""Migration 175 on real PostgreSQL: the default categories get their
suggested spending type, and nothing the person chose is touched (ADR 0119)."""
import importlib.util
import uuid
from pathlib import Path

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select

from app.models.category import Category

pytestmark = pytest.mark.asyncio

_MIGRATION_PATH = (
    Path(__file__).resolve().parent.parent / "alembic" / "versions" / "175_category_spending_type.py"
)
_SPEC = importlib.util.spec_from_file_location("category_spending_type_migration", _MIGRATION_PATH)
assert _SPEC is not None and _SPEC.loader is not None
migration = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(migration)


@pytest_asyncio.fixture
async def session(postgres_sessions):
    async with postgres_sessions() as session:
        yield session
        await session.rollback()


@pytest.fixture
def clean_db(postgres_sessions):
    """The reused user fixture starts in a fresh per-test PostgreSQL schema."""


def _category(test_user, test_workspace, name, **kw) -> Category:
    return Category(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name=name, icon="circle-help", color="#6B7280", **kw,
    )


async def test_backfill_fills_only_empty_default_categories(session, test_user, test_workspace):
    rows = {
        "groceries": _category(test_user, test_workspace, "Mercado", is_system=True, source_key="groceries"),
        # The person already said what housing is for them.
        "housing": _category(
            test_user, test_workspace, "Moradia", is_system=True, source_key="housing",
            spending_type="reducible",
        ),
        "investments": _category(test_user, test_workspace, "Investimentos", is_system=True, source_key="investments"),
        "own": _category(test_user, test_workspace, "Pets"),
        "leisure": _category(test_user, test_workspace, "Lazer", is_system=True, source_key="leisure"),
    }
    session.add_all(rows.values())
    await session.flush()

    schema = session.bind.get_execution_options()["schema_translate_map"][None]
    conn = await session.connection()

    def run(sync_conn) -> None:
        # The migration's raw SQL bypasses schema_translate_map.
        sync_conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
        with Operations.context(MigrationContext.configure(sync_conn)):
            migration.backfill()

    await conn.run_sync(run)
    session.expire_all()

    stored = dict((await session.execute(select(Category.name, Category.spending_type))).all())
    assert stored == {
        "Mercado": "essential_variable",
        "Moradia": "reducible",
        "Investimentos": None,
        "Pets": None,
        "Lazer": "cuttable",
    }


def test_migration_values_match_the_defaults_file():
    from app.services.category_defaults import DEFAULT_CATEGORIES

    from_file = {k: d["spending_type"] for k, d in DEFAULT_CATEGORIES.items() if d.get("spending_type")}
    assert migration._SUGGESTED == from_file
