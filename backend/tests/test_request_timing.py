"""ADR 0170: the request timing header and log line, and nothing when it is off."""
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
