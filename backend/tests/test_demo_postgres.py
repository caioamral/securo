"""An expired demo leaves nothing behind (ADR 0101), on real PostgreSQL.

The workspace's rows go with it through the foreign keys' cascades, which the
SQLite suite does not enforce, so only here is the account itself deleted
rather than kept as an author's shell.
"""
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.models.transaction import Transaction
from app.models.user import User
from app.models.workspace import Workspace
from app.services import demo_service

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def session(postgres_sessions):
    async with postgres_sessions() as session:
        yield session
        await session.rollback()


@pytest.fixture
def clean_db(postgres_sessions):
    """Each test starts in a fresh per-test PostgreSQL schema."""


async def test_expired_demo_is_deleted_with_everything_in_it(session):
    session.add(
        User(
            id=uuid.uuid4(),
            email="owner@example.com",
            hashed_password=bcrypt.hashpw(b"somepass123", bcrypt.gensalt()).decode(),
            is_active=True,
            is_superuser=True,
            is_verified=True,
        )
    )
    await session.commit()
    demo = await demo_service.start(session, "pt-BR")
    user_id, workspace_id = demo.user.id, demo.workspace.id
    demo.user.demo_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    await session.commit()

    assert await demo_service.purge_expired(session) == 1

    assert await session.scalar(select(func.count(User.id)).where(User.id == user_id)) == 0
    assert await session.scalar(select(func.count(Workspace.id)).where(Workspace.id == workspace_id)) == 0
    assert await session.scalar(
        select(func.count(Transaction.id)).where(Transaction.workspace_id == workspace_id)
    ) == 0


async def test_the_trail_reads_a_demo_on_postgres(session):
    """The guided trail's steps run on the demo's data in PostgreSQL.

    The budget step grouped by a comparison PostgreSQL did not match to the
    selected one and answered 500, which the SQLite suite let through. An
    opening balance is not something to file, so it is not offered either.
    """
    from app.services import onboarding_trail_service as trail

    session.add(
        User(
            id=uuid.uuid4(),
            email="owner@example.com",
            hashed_password=bcrypt.hashpw(b"somepass123", bcrypt.gensalt()).decode(),
            is_active=True,
            is_superuser=True,
            is_verified=True,
        )
    )
    await session.commit()
    demo = await demo_service.start(session, "pt-BR")

    proposal = await trail.budget_proposal(session, demo.workspace.id, demo.user.id)
    overview = await trail.uncategorized_overview(session, demo.workspace.id)

    assert proposal.month
    assert overview.total > 150
    assert sum(g.count for g in overview.groups) == 5
    assert not any("SALDO" in g.label.upper() or "OPENING" in g.label.upper() for g in overview.groups)
