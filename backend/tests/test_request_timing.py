"""ADR 0170: the request timing header and log line, and nothing when it is off."""
import asyncio
import logging

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core import request_timing
from tests.conftest import TestSessionLocal, engine


@pytest.fixture
def timed_app():
    request_timing.install(engine.sync_engine)
    app = FastAPI()
    app.add_middleware(request_timing.RequestTimingMiddleware)

    @app.get("/api/slow")
    async def slow():
        async with TestSessionLocal() as session:
            await session.execute(text("select 1"))
            await session.execute(text("select 2"))
        return {"ok": True}

    @app.get("/api/health")
    async def health():
        return {"ok": True}

    @app.get("/other")
    async def other():
        return {"ok": True}

    return app


async def get(app, path):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(path)


async def test_an_api_answer_carries_the_timing_and_one_log_line(timed_app, caplog):
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        response = await get(timed_app, "/api/slow")
    header = response.headers["server-timing"]
    assert header.startswith("total;dur=") and 'queries;desc="2"' in header
    [line] = [r.getMessage() for r in caplog.records if r.getMessage().startswith("timing ")]
    assert "GET /api/slow 200" in line and "queries=2" in line


@pytest.mark.parametrize("path", ["/api/health", "/other"])
async def test_health_and_non_api_paths_are_left_alone(timed_app, caplog, path):
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        response = await get(timed_app, path)
    assert "server-timing" not in response.headers
    assert not [r for r in caplog.records if r.getMessage().startswith("timing ")]


def test_it_is_off_by_default():
    from app.core.config import Settings

    assert Settings.model_fields["request_timing_enabled"].default is False


async def test_the_round_trip_is_measured_once_and_logged(caplog):
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        line = await request_timing.measure_round_trip(TestSessionLocal, samples=4)
    assert line is not None and line.startswith("timing database round trip: first=")
    assert "median=" in line and "samples=4" in line
    assert [r.getMessage() for r in caplog.records if "round trip" in r.getMessage()] == [line]


async def test_a_database_that_cannot_be_reached_is_reported_not_raised(caplog):
    def broken():
        raise ConnectionError("no database")

    with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
        assert await request_timing.measure_round_trip(broken) is None
    assert any("could not be measured" in r.getMessage() for r in caplog.records)


async def test_the_line_and_header_say_how_long_the_connection_took(timed_app, caplog):
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        response = await get(timed_app, "/api/slow")
    assert "pool;dur=" in response.headers["server-timing"]
    [line] = [r.getMessage() for r in caplog.records if r.getMessage().startswith("timing GET")]
    assert " pool=" in line and "checkouts=1" in line and "in_use=" in line


async def test_a_request_that_waits_for_a_free_connection_shows_the_wait(caplog):
    import asyncio

    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import AsyncAdaptedQueuePool

    pooled = create_async_engine("sqlite+aiosqlite://", poolclass=AsyncAdaptedQueuePool, pool_size=1, max_overflow=0)
    request_timing._installed = False
    try:
        request_timing.install(pooled.sync_engine)
        app = FastAPI()
        app.add_middleware(request_timing.RequestTimingMiddleware)

        @app.get("/api/hold")
        async def hold():
            async with pooled.connect() as connection:
                await connection.execute(text("select 1"))
                await asyncio.sleep(0.3)
            return {"ok": True}

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            with caplog.at_level(logging.INFO, logger="uvicorn.error"):
                await asyncio.gather(client.get("/api/hold"), client.get("/api/hold"))
    finally:
        request_timing._installed = False
        request_timing.install(engine.sync_engine)
        await pooled.dispose()
    waits = sorted(
        float(r.getMessage().split(" pool=")[1].split("ms")[0])
        for r in caplog.records
        if r.getMessage().startswith("timing GET /api/hold")
    )
    assert waits[0] < 100 and waits[1] >= 200


def test_the_pool_line_says_what_the_pool_allows():
    from sqlalchemy.pool import QueuePool
    from sqlalchemy import create_engine

    sync = create_engine("sqlite://", poolclass=QueuePool, pool_size=3, max_overflow=2)
    assert request_timing.pool_line(sync) == "timing database pool: size=3 overflow=2 timeout=30.0s"


async def _run_many_statements(statements: bool, caplog):
    from sqlalchemy.ext.asyncio import create_async_engine

    fresh = create_async_engine("sqlite+aiosqlite://")
    request_timing._installed = False
    try:
        request_timing.install(fresh.sync_engine, statements=statements)
        app = FastAPI()
        app.add_middleware(request_timing.RequestTimingMiddleware)

        @app.get("/api/many")
        async def many():
            async with fresh.connect() as connection:
                for _ in range(22):
                    await connection.execute(text("select 1 from (select 'secret-name' as v) where v = :v"), {"v": "secret-name"})
                for i in range(4):
                    await connection.execute(text("select 1 from (select 1 as v) where v in (:a, :b)"), {"a": i, "b": i + 1})
            return {"ok": True}

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            with caplog.at_level(logging.INFO, logger="uvicorn.error"):
                await client.get("/api/many")
    finally:
        request_timing._installed = False
        request_timing._record_statements = False
        request_timing.install(engine.sync_engine)
        await fresh.dispose()
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("timing statements")]


async def test_the_statements_a_request_repeated_are_listed_without_their_values(caplog):
    lines = await _run_many_statements(True, caplog)
    assert any(line.startswith("timing statements GET /api/many x22 same=22 ") for line in lines)
    # Four statements with four different parameters: counted together, none the same.
    assert any(" x4 same=1 " in line and "IN (...)" in line for line in lines)
    assert not any("secret-name" in line for line in lines)


async def test_no_statements_are_listed_unless_the_switch_is_on(caplog):
    assert await _run_many_statements(False, caplog) == []
    from app.core.config import Settings

    assert Settings.model_fields["request_timing_statements"].default is False


async def test_the_slowest_statements_are_listed_by_shape_and_never_by_value(caplog, monkeypatch):
    monkeypatch.setattr(request_timing, "SLOW_STATEMENT_SECONDS", 0.0)
    await _run_many_statements(True, caplog)
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("timing slowest")]
    assert 1 <= len(lines) <= request_timing.SLOWEST_LISTED
    assert all(line.startswith("timing slowest GET /api/many ") and "ms " in line for line in lines)
    assert not any("secret-name" in line for line in lines)


async def test_no_slowest_statements_are_listed_unless_the_switch_is_on(caplog, monkeypatch):
    monkeypatch.setattr(request_timing, "SLOW_STATEMENT_SECONDS", 0.0)
    await _run_many_statements(False, caplog)
    assert not [r for r in caplog.records if r.getMessage().startswith("timing slowest")]


def test_a_plan_is_written_without_its_values():
    plan = request_timing.plan_shape([
        "Seq Scan on transactions  (cost=0.00..10.00 rows=1 width=4)",
        "  Filter: ((workspace_id = '5b0c0000-aaaa'::uuid) AND (date >= '2026-12-01'::date))",
    ])
    assert "Seq Scan on transactions" in plan
    assert "5b0c" not in plan and "2026" not in plan and "?" in plan


async def test_the_planner_is_not_asked_on_another_database():
    assert await request_timing.explain_plan(engine.sync_engine, "select 1", ()) is None


async def test_a_slow_statement_is_explained_once_per_shape(monkeypatch):
    monkeypatch.setattr(request_timing, "_record_statements", True)
    monkeypatch.setattr(request_timing, "EXPLAIN_SLOWER_THAN", 0.0)
    monkeypatch.setattr(request_timing, "_explained", set())
    asked: list[str] = []

    async def fake(method, path, taken, shape, statement, parameters):
        asked.append(shape)

    monkeypatch.setattr(request_timing, "_log_plan", fake)
    app = FastAPI()
    app.add_middleware(request_timing.RequestTimingMiddleware)

    @app.get("/api/twice")
    async def twice():
        async with TestSessionLocal() as session:
            await session.execute(text("select 1 from accounts where id = :i"), {"i": "a"})
            await session.execute(text("select 1 from accounts where id = :i"), {"i": "b"})
        return {"ok": True}

    request_timing.install(engine.sync_engine, statements=True)
    await get(app, "/api/twice")
    await get(app, "/api/twice")
    await asyncio.sleep(0.05)
    assert len(asked) == 1 and "accounts" in asked[0]


async def test_the_rows_and_kb_read_are_in_the_header_and_the_log_line(caplog):
    """ADR 0197: what the database sent back, summed as the rows are read."""
    request_timing.install(engine.sync_engine)
    app = FastAPI()
    app.add_middleware(request_timing.RequestTimingMiddleware)

    @app.get("/api/rows")
    async def rows():
        async with TestSessionLocal() as session:
            result = await session.execute(text("select 1 as a union select 2 union select 3"))
            result.all()
        return {"ok": True}

    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        response = await get(app, "/api/rows")
    assert 'rows;desc="3"' in response.headers["server-timing"]
    [line] = [r.getMessage() for r in caplog.records if r.getMessage().startswith("timing ")]
    assert " rows=3 kb=" in line


async def test_mcp_is_measured_too(caplog):
    request_timing.install(engine.sync_engine)
    app = FastAPI()
    app.add_middleware(request_timing.RequestTimingMiddleware)

    @app.post("/mcp")
    async def mcp():
        return {"ok": True}

    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/mcp")
    assert any(r.getMessage().startswith("timing POST /mcp 200") for r in caplog.records)


async def test_measure_counts_what_a_block_reads_and_nothing_outside():
    request_timing.install(engine.sync_engine)
    async with TestSessionLocal() as session:
        with request_timing.measure() as inside:
            (await session.execute(text("select 'abcd' as a union select 'efgh'"))).all()
        before = (inside.rows, inside.kb)
        (await session.execute(text("select 1"))).all()
    assert inside.rows == 2 and (inside.rows, inside.kb) == before
    assert inside.kb * 1024 == 2 * (4 + 4)  # two rows of one four-byte text and its header


def test_row_size_is_the_text_and_a_header_per_column():
    assert request_timing.row_size(("abc", None, 7)) == 3 * 4 + 3 + 8
