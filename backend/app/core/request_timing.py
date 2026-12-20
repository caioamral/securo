"""How long each API request takes, and how much of it the database (ADR 0170).

With ``REQUEST_TIMING_ENABLED`` every ``/api`` answer carries a ``Server-Timing``
header (``total``, ``db`` and the number of statements, which the browser's
network panel shows) and one line in the app's own log. Nothing leaves the
instance (ADR 0016): the line goes where the app's other log lines go.
"""

from __future__ import annotations

import asyncio
import logging
import re
import statistics
import time
from collections import Counter
from contextlib import contextmanager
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
# With ``REQUEST_TIMING_STATEMENTS``: how many times each statement ran in the
# request in progress, keyed by its shape and a hash of its parameters.
_shapes: ContextVar[Counter | None] = ContextVar("request_timing_shapes", default=None)
# With ``REQUEST_TIMING_STATEMENTS``: the slowest statements of the request in
# progress, as (seconds, shape).
_slowest: ContextVar[list | None] = ContextVar("request_timing_slowest", default=None)
# With ``REQUEST_TIMING_STATEMENTS``: the statements of the request in progress
# that took long enough to ask the planner about, as (shape, statement, parameters).
_to_explain: ContextVar[list | None] = ContextVar("request_timing_to_explain", default=None)
# What the request (or the task, or the view) in progress got back from the
# database: ``[rows, bytes]``, summed as the result rows are read (ADR 0197).
_fetched: ContextVar[list | None] = ContextVar("request_timing_fetched", default=None)
_counting_fetches = False
_record_statements = False
_installed = False
_sync_engine = None
# Shapes already explained by this process, so a slow statement that comes back
# on every request is explained once. Bounded: it never grows past EXPLAINED_AT_MOST.
_explained: set[str] = set()
_pending_plans: set = set()

#: A request that ran fewer statements than this is not worth listing.
STATEMENTS_LISTED_FROM = 20
#: Statements that ran at least this many times are listed.
REPEATED_AT_LEAST = 3
LISTED_AT_MOST = 12
#: A statement that took at least this many seconds is a candidate for the
#: "slowest" lines, and at most this many are listed per request.
SLOW_STATEMENT_SECONDS = 0.25
SLOWEST_LISTED = 3
SHAPE_LENGTH = 150
#: A statement that took at least this many seconds gets its plan logged, once
#: per shape, at most this many per request and this many shapes per process.
EXPLAIN_SLOWER_THAN = 1.0
EXPLAIN_PER_REQUEST = 2
EXPLAINED_AT_MOST = 40
PLAN_LENGTH = 2500

_IN_LIST = re.compile(r"\bIN \(([^()]*)\)", re.IGNORECASE)
_QUOTED = re.compile(r"'(?:[^']|'')*'")


def row_size(row) -> int:
    """About how many bytes a result row takes on the wire: its text and bytes
    at their length, a number or a date at a fixed few, a null at none, and a
    small header for each column. An estimate, meant to tell a read of a
    thousand wide rows from a read of ten narrow ones, not to match the
    protocol to the byte."""
    size = 4 * len(row)
    for value in row:
        if value is None:
            continue
        if isinstance(value, (str, bytes, bytearray)):
            size += len(value)
        elif isinstance(value, (dict, list)):
            size += len(str(value))
        else:
            size += 8
    return size


def _count_rows(rows) -> None:
    seen = _fetched.get()
    if seen is None:
        return
    for row in rows:
        seen[0] += 1
        seen[1] += row_size(row)


def count_fetches() -> None:
    """Count the rows and bytes every statement's result hands the application
    (ADR 0197), by wrapping how SQLAlchemy reads a result. Done once per process.
    Costs a pass over each row read, so it is only ever called with the timing
    switch on, and a read outside a :func:`measure` or a request adds nothing."""
    global _counting_fetches
    if _counting_fetches:
        return
    from sqlalchemy.engine import cursor as sa_cursor

    for strategy in (
        sa_cursor.CursorFetchStrategy,
        sa_cursor.BufferedRowCursorFetchStrategy,
        sa_cursor.FullyBufferedCursorFetchStrategy,
    ):
        fetchone, fetchmany, fetchall = strategy.fetchone, strategy.fetchmany, strategy.fetchall

        def one(self, result, dbapi_cursor, *args, _original=fetchone, **kwargs):
            row = _original(self, result, dbapi_cursor, *args, **kwargs)
            if row is not None:
                _count_rows((row,))
            return row

        def many(self, result, dbapi_cursor, *args, _original=fetchmany, **kwargs):
            rows = _original(self, result, dbapi_cursor, *args, **kwargs)
            _count_rows(rows)
            return rows

        def every(self, result, dbapi_cursor, *args, _original=fetchall, **kwargs):
            rows = _original(self, result, dbapi_cursor, *args, **kwargs)
            _count_rows(rows)
            return rows

        strategy.fetchone, strategy.fetchmany, strategy.fetchall = one, many, every
    _counting_fetches = True


class Fetched:
    """The rows and bytes read from the database inside a :func:`measure`."""

    def __init__(self) -> None:
        self._counts = [0, 0]

    @property
    def rows(self) -> int:
        return self._counts[0]

    @property
    def kb(self) -> float:
        return self._counts[1] / 1024

    def __str__(self) -> str:
        return f"rows={self.rows} kb={self.kb:.1f}"


@contextmanager
def measure():
    """What the code inside reads from the database, as rows and KB, for the
    origins that are not a request: a view the background pass works out, a
    Celery task, an MCP tool. Without ``count_fetches`` it reads zero."""
    fetched = Fetched()
    outer = _fetched.get()
    token = _fetched.set(fetched._counts)
    try:
        yield fetched
    finally:
        _fetched.reset(token)
        # What a block read is part of what the request around it read.
        if outer is not None:
            outer[0] += fetched._counts[0]
            outer[1] += fetched._counts[1]


def counting() -> bool:
    """Whether reads are being counted in this process (the timing switch is on)."""
    return _counting_fetches


def statement_shape(statement: str) -> str:
    """A statement without its values: the table it reads and its conditions,
    with the lists of an ``IN (...)`` folded to one mark. The text of a
    statement holds only placeholders, never what a person stored."""
    flat = re.sub(r"\s+", " ", statement).strip()
    # A value written into the text (a literal) is a value too: drop it.
    flat = _QUOTED.sub("?", flat)
    flat = _IN_LIST.sub("IN (...)", flat)
    table = re.search(r"\bFROM (\w+)", flat)
    if not table:
        return flat[:SHAPE_LENGTH]
    where = flat.split(" WHERE ", 1)[1] if " WHERE " in flat else ""
    return f"{table.group(1)} | {where}"[:SHAPE_LENGTH]


def plan_shape(lines: list[str]) -> str:
    """The planner's plan for a statement, without its values: how each table is
    read (an index or the whole table), the joins and the conditions, on one
    line. A value the planner wrote into a condition is dropped, as in
    :func:`statement_shape`."""
    flat = " ; ".join(re.sub(r"\s+", " ", line).strip() for line in lines)
    return _QUOTED.sub("?", flat)[:PLAN_LENGTH]


async def explain_plan(sync_engine, statement: str, parameters) -> str | None:
    """Ask PostgreSQL how it would run ``statement`` (``EXPLAIN``, which does
    not run it again) and return the plan without its values. ``None`` on any
    other database or when the planner could not be asked."""
    if sync_engine is None or sync_engine.dialect.name != "postgresql":
        return None
    from sqlalchemy.ext.asyncio import AsyncEngine

    try:
        async with AsyncEngine(sync_engine).connect() as conn:
            result = await conn.exec_driver_sql("EXPLAIN " + statement, parameters)
            return plan_shape([row[0] for row in result])
    except Exception:
        log.warning("timing plan: could not be asked", exc_info=True)
        return None


async def _log_plan(method: str, path: str, taken: float, shape: str, statement: str, parameters) -> None:
    plan = await explain_plan(_sync_engine, statement, parameters)
    if plan:
        log.info("timing plan %s %s %.0fms %s :: %s", method, path, taken * 1000, shape, plan)


def repeated_statements(counts: Counter) -> list[str]:
    """The statements a request ran again and again: ``xN`` times in all, and
    ``same`` of them with the very same parameters (the ones a memo would
    answer). Parameters are compared by hash and never written anywhere."""
    by_shape: dict[str, list[int]] = {}
    for (shape, _params), n in counts.items():
        total_and_same = by_shape.setdefault(shape, [0, 0])
        total_and_same[0] += n
        total_and_same[1] = max(total_and_same[1], n)
    rows = [(total, same, shape) for shape, (total, same) in by_shape.items() if total >= REPEATED_AT_LEAST]
    rows.sort(reverse=True)
    return [f"x{total} same={same} {shape}" for total, same, shape in rows[:LISTED_AT_MOST]]


def install(sync_engine, statements: bool = False) -> None:
    """Time every statement on the engine. Called once, and only with the switch on."""
    global _installed, _record_statements, _sync_engine
    if _installed:
        return
    count_fetches()
    _record_statements = statements
    _sync_engine = sync_engine
    started: ContextVar[float] = ContextVar("request_timing_statement", default=0.0)
    last_shape: ContextVar[str] = ContextVar("request_timing_last_shape", default="")
    last_call: ContextVar[tuple | None] = ContextVar("request_timing_last_call", default=None)

    @event.listens_for(sync_engine, "before_cursor_execute")
    def _before(_conn, _cursor, statement, parameters, *_rest):
        started.set(time.perf_counter())
        shapes = _shapes.get()
        if shapes is not None:
            shape = statement_shape(statement)
            shapes[(shape, hash(repr(parameters)))] += 1
            last_shape.set(shape)
            last_call.set((statement, parameters))

    @event.listens_for(sync_engine, "after_cursor_execute")
    def _after(*_args):
        taken = _db_seconds.get()
        if taken is not None:
            elapsed = time.perf_counter() - started.get()
            taken.append(elapsed)
            slowest = _slowest.get()
            if slowest is not None and elapsed >= SLOW_STATEMENT_SECONDS:
                slowest.append((elapsed, last_shape.get()))
            to_explain = _to_explain.get()
            call = last_call.get()
            shape = last_shape.get()
            if (
                to_explain is not None and call is not None and elapsed >= EXPLAIN_SLOWER_THAN
                and len(to_explain) < EXPLAIN_PER_REQUEST and shape not in _explained
                and len(_explained) < EXPLAINED_AT_MOST
            ):
                _explained.add(shape)
                to_explain.append((elapsed, shape, *call))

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
        if scope["type"] != "http" or not (path.startswith("/api/") or path == "/mcp") or path in SKIPPED_PATHS:
            await self.app(scope, receive, send)
            return

        statements: list[float] = []
        token = _db_seconds.set(statements)
        pool_use: dict = {"waits": [], "peak": 0}
        pool_token = _pool_use.set(pool_use)
        fetched = Fetched()
        fetched_token = _fetched.set(fetched._counts)
        shapes: Counter | None = Counter() if _record_statements else None
        shapes_token = _shapes.set(shapes)
        slowest: list | None = [] if _record_statements else None
        slowest_token = _slowest.set(slowest)
        to_explain: list | None = [] if _record_statements else None
        explain_token = _to_explain.set(to_explain)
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
                            f"pool;dur={sum(pool_use['waits']) * 1000:.0f}, "
                            f'rows;desc="{fetched.rows}", kb;desc="{fetched.kb:.1f}"'
                        ).encode(),
                    )
                )
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, timed_send)
        finally:
            _db_seconds.reset(token)
            _fetched.reset(fetched_token)
            _pool_use.reset(pool_token)
            _shapes.reset(shapes_token)
            _slowest.reset(slowest_token)
            _to_explain.reset(explain_token)
            log.info(
                "timing %s %s %s %.0fms db=%.0fms queries=%d pool=%.0fms checkouts=%d in_use=%d rows=%d kb=%.1f",
                scope.get("method", ""), path, status["code"],
                (time.perf_counter() - start) * 1000, sum(statements) * 1000, len(statements),
                sum(pool_use["waits"]) * 1000, len(pool_use["waits"]), pool_use["peak"],
                fetched.rows, fetched.kb,
            )
            if shapes is not None and len(statements) >= STATEMENTS_LISTED_FROM:
                for line in repeated_statements(shapes):
                    log.info("timing statements %s %s %s", scope.get("method", ""), path, line)
            for elapsed, shape in sorted(slowest or [], reverse=True)[:SLOWEST_LISTED]:
                log.info("timing slowest %s %s %.0fms %s", scope.get("method", ""), path, elapsed * 1000, shape)
            # The plan is asked for after the answer went out, on its own connection.
            for taken, shape, statement, parameters in to_explain or []:
                task = asyncio.create_task(
                    _log_plan(scope.get("method", ""), path, taken, shape, statement, parameters)
                )
                _pending_plans.add(task)
                task.add_done_callback(_pending_plans.discard)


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
