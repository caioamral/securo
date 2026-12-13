"""Migration 176 on real PostgreSQL: the default Investments category counts
as saved; nothing else is touched (ADR 0119)."""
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
    Path(__file__).resolve().parent.parent / "alembic" / "versions" / "176_category_counts_as_saved.py"
)
_SPEC = importlib.util.spec_from_file_location("category_counts_as_saved_migration", _MIGRATION_PATH)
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


async def test_backfill_marks_the_default_investments_only(session, test_user, test_workspace):
    def cat(name, **kw):
        return Category(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
            name=name, icon="circle-help", color="#6B7280", **kw,
        )

    session.add_all([
        cat("Investimentos", is_system=True, source_key="investments", treat_as_transfer=True),
        cat("Transferências", is_system=True, source_key="transfers", treat_as_transfer=True),
        # Investments turned into a spending category by the person: left alone.
        cat("Investments (old)", is_system=True, source_key="investments", treat_as_transfer=False),
        cat("Caixinha", treat_as_transfer=True),
    ])
    await session.flush()

    schema = session.bind.get_execution_options()["schema_translate_map"][None]
    conn = await session.connection()

    def run(sync_conn) -> None:
        sync_conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
        with Operations.context(MigrationContext.configure(sync_conn)):
            migration.backfill()

    await conn.run_sync(run)
    session.expire_all()
    stored = dict((await session.execute(select(Category.name, Category.counts_as_saved))).all())
    assert stored == {
        "Investimentos": True,
        "Transferências": False,
        "Investments (old)": False,
        "Caixinha": False,
    }
