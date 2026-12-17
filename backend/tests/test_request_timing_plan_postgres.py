"""The plan of a slow statement, asked of a real PostgreSQL and logged without values."""
import uuid

import pytest
from sqlalchemy import select

from app.models.account import Account

from app.core import request_timing

pytestmark = pytest.mark.asyncio


async def test_the_planner_answers_with_a_plan_that_holds_no_value(postgres_sessions):
    async with postgres_sessions() as session:
        engine = (await session.connection()).engine
        seen: dict = {}

        from sqlalchemy import event

        @event.listens_for(engine.sync_engine, "before_cursor_execute")
        def _grab(_c, _cur, statement, parameters, *_r):
            if "FROM " in statement and "accounts" in statement:
                seen["call"] = (statement, parameters)

        wanted = uuid.uuid4()
        await session.execute(select(Account.id).where(Account.id == wanted))
        statement, parameters = seen["call"]
        plan = await request_timing.explain_plan(engine.sync_engine, statement, parameters)
    assert plan and "accounts" in plan
    assert str(wanted) not in plan
