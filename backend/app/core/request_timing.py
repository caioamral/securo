"""How long each API request takes, and how much of it the database (ADR 0170).

With ``REQUEST_TIMING_ENABLED`` every ``/api`` answer carries a ``Server-Timing``
header (``total``, ``db`` and the number of statements, which the browser's
network panel shows) and one line in the app's own log. Nothing leaves the
instance (ADR 0016): the line goes where the app's other log lines go.
"""

from __future__ import annotations

import asyncio
import logging
import statistics
import time
from contextvars import ContextVar

from sqlalchemy import event, text
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# The log line goes through uvicorn's logger: the app sets no level of its own,
# so an INFO line from this module's logger would never reach the output.
log = logging.getLogger("uvicorn.error")

SKIPPED_PATHS = ("/api/health",)

# Seconds the statements of the request in progress took, and how many ran.
_db_seconds: ContextVar[list[float] | None] = ContextVar("request_timing_db", default=None)
# What the request in progress got from the pool: the seconds each checkout
# took, and the most connections in use at once when it got one.
_pool_use: ContextVar[dict | None] = ContextVar("request_timing_pool", default=None)
_installed = False


def install(sync_engine) -> None:
    """Time every statement on the engine. Called once, and only with the switch on."""
    global _installed
    if _installed:
        return
    started: ContextVar[float] = ContextVar("request_timing_statement", default=0.0)

    @event.listens_for(sync_engine, "before_cursor_execute")
    def _before(*_args):
        started.set(time.perf_counter())

    @event.listens_for(sync_engine, "after_cursor_execute")
    def _after(*_args):
        taken = _db_seconds.get()
        if taken is not None:
            taken.append(time.perf_counter() - started.get())

    pool = sync_engine.pool
    connect = pool.connect

    def timed_connect(*args, **kwargs):
        use = _pool_use.get()
        if use is None:
            return connect(*args, **kwargs)
        began = time.perf_counter()
        try:
            return connect(*args, **kwargs)
        finally:
            use["waits"].append(time.perf_counter() - began)
            checked_out = getattr(pool, "checkedout", None)
            if callable(checked_out):
                use["peak"] = max(use["peak"], checked_out())

    pool.connect = timed_connect
    _installed = True


def pool_line(sync_engine) -> str:
    """What the engine's pool allows, for the log at start-up: a request that
    needs a connection when all are in use waits for one."""
    pool = sync_engine.pool
    size = pool.size() if hasattr(pool, "size") else None
    overflow = getattr(pool, "_max_overflow", None)
    timeout = pool.timeout() if hasattr(pool, "timeout") else None
    return f"timing database pool: size={size} overflow={overflow} timeout={timeout}s"


class RequestTimingMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith("/api/") or path in SKIPPED_PATHS:
            await self.app(scope, receive, send)
            return

        statements: list[float] = []
        token = _db_seconds.set(statements)
        pool_use = {"waits": [], "peak": 0}
        pool_token = _pool_use.set(pool_use)
        start = time.perf_counter()
        status = {"code": 500}

        async def timed_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                total = (time.perf_counter() - start) * 1000
                db = sum(statements) * 1000
                headers = list(message.get("headers", []))
                headers.append(
                    (
                        b"server-timing",
                        (
                            f'total;dur={total:.0f}, db;dur={db:.0f}, queries;desc="{len(statements)}", '
                            f"pool;dur={sum(pool_use['waits']) * 1000:.0f}"
                        ).encode(),
                    )
                )
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, timed_send)
        finally:
            _db_seconds.reset(token)
            _pool_use.reset(pool_token)
            log.info(
                "timing %s %s %s %.0fms db=%.0fms queries=%d pool=%.0fms checkouts=%d in_use=%d",
                scope.get("method", ""), path, status["code"],
                (time.perf_counter() - start) * 1000, sum(statements) * 1000, len(statements),
                sum(pool_use["waits"]) * 1000, len(pool_use["waits"]), pool_use["peak"],
            )


async def measure_round_trip(session_maker, samples: int = 8) -> str | None:
    """Time ``SELECT 1`` on one connection and log what the database costs.

    The first statement is timed on its own (it may open the connection); the
    ones after it are the cost of a statement on a connection already open,
    which is what every query of a request pays at least. Logged once at
    start-up, through the same logger as the request lines, so the host's logs
    show whether the database is far from the app (ADR 0170). Returns the line,
    or ``None`` when the database could not be reached."""
    try:
        async with session_maker() as session:
            taken: list[float] = []
            for _ in range(samples + 1):
                start = time.perf_counter()
                await session.execute(text("select 1"))
                taken.append((time.perf_counter() - start) * 1000)
                await asyncio.sleep(0)
    except Exception:
        log.warning("timing database round trip: could not be measured", exc_info=True)
        return None
    first, rest = taken[0], taken[1:]
    line = (
        f"timing database round trip: first={first:.0f}ms "
        f"min={min(rest):.0f}ms median={statistics.median(rest):.0f}ms max={max(rest):.0f}ms "
        f"samples={len(rest)}"
    )
    log.info(line)
    return line
