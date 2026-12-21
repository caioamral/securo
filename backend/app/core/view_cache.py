"""The heavy read views, kept until the data changes (ADR 0098).

Reports, the recurring page (subscriptions, habits, installments, card bills),
the cash plan and the dashboard work their answer out from the transactions on
every request, which is slow on a small host. With ``VIEW_CACHE_ENABLED`` a
route marked ``@cached_view`` keeps its answer in Redis, under a key made of
everything the answer depends on: the view, the person, the workspace, their
role, whether an access token asked, the query parameters, the day and the
timezone, the *code version* and the *data version*.

The code version is a hash of the backend's source and the data files it
reads (``.py``, ``.toml``, ``.json`` under ``app/``), taken once per process.
A deploy that changes the code changes it, so an answer kept by the previous
code, which may lack a field the new screens read, is never served by the new
one. Every process running the same code gets the same hash, so the API and
the worker still share their answers.

The data version is one token for the whole instance. Every commit that
changes a row replaces it (``after_commit`` on every SQLAlchemy session, in the
API and in the worker alike), so an answer kept before the change is never
served after it: the key it was kept under is not asked for again and expires.
One token rather than one per workspace, because a view also reads what other
workspaces share with its reader.

A token that goes missing (Redis restarted or evicted it) is replaced by a new
random one, never by an earlier value, so a lost token can only cost a
recalculation, never bring back an old answer.

The browser's recent views are also remembered, without any credential, so
that after the data changes the API works them out again in the background
(``warm_loop``): after the worker's window the next visit finds them ready.
"""

from __future__ import annotations

import asyncio
import pickle
import functools
import hashlib
import inspect
import json
import logging
import os
import sys
import time
import uuid
import zlib
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from pathlib import Path
from typing import Any, TypeVar, get_type_hints, overload

from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, TypeAdapter

from app.core import request_timing
from app.core.config import get_settings

logger = logging.getLogger(__name__)

PREFIX = "securo:view-cache"
VERSION_KEY = f"{PREFIX}:version"
# Replaced when only a transaction's "new" marker changed (ADR 0195): read by the
# views that show the marker, so opening a row does not drop every kept answer.
READ_VERSION_KEY = f"{PREFIX}:read-version"
RECENT_KEY = f"{PREFIX}:recent"
# An answer is kept this long at most, changed data or not.
ANSWER_TTL_SECONDS = 12 * 3600
# Answers bigger than this, compressed, are not kept: Redis is small and
# holds the worker's queue too.
MAX_ANSWER_BYTES = 512 * 1024
# A view not opened for this long is no longer worked out in the background.
RECENT_FOR_SECONDS = 7 * 24 * 3600
# How often the background loop looks for a new data version, and how many
# views it works out each time.
WARM_EVERY_SECONDS = 60
WARM_AT_MOST = 8
# The first pass after the process starts (a deploy changes ``code_version``, so
# no answer kept before it is read) comes soon, so the first visit after a deploy
# finds the screens ready, and goes through more views than later passes
# (ADR 0171). Where the single container runs its worker in windows, the
# worker's first window is the memory peak: the first pass then keeps to the
# usual few views and a second one, of ``WARM_AFTER_START_AT_MOST``, waits for
# the window to close.
WARM_AFTER_START_AT_MOST = 24
DASHBOARD_WARM_AT_MOST = 30
WARM_AFTER_START_DELAY_SECONDS = 20
WORKER_WINDOW_MARGIN_SECONDS = 60
# The background pass waits while requests are being answered (see ``busy``).
WARM_BUSY_WAIT_SECONDS = 2

# Tables whose rows no view reads: writing them does not change the data
# version. Anything not listed counts, a new table included.
IGNORED_TABLES = frozenset(
    {
        "notifications",
        "notification_deliveries",
        "access_tokens",
        "admin_access_log",
        "admin_access_log_viewer",
        "agent_conversations",
        "agent_messages",
        "agent_memories",
        "agent_llm_usage",
        "agent_routine_runs",
        "number_history",
    }
)

# Route parameters that are dependencies, not part of the question.
_DEPENDENCY_PARAMETERS = frozenset({"ctx", "session"})

_views: dict[str, Callable[..., Awaitable[Any]]] = {}
# Views whose questions the background pass does not remember (see ``cached_view``).
_not_remembered: set[str] = set()
_inflight: dict[str, asyncio.Future] = {}
_async_redis = None
_sync_redis = None
_SESSION_KEY = "view_cache_changed"
# The tables a session changed before its commit, named in the log line that
# says what replaced the data version.
_TABLES_KEY = "view_cache_tables"
_READ_KEY = "view_cache_read_changed"
# Views whose answer carries a transaction's "new" marker (``is_read``).
_shows_read_state: set[str] = set()
# Views a person is waiting for right now; the background pass lets them finish.
_waited_on = 0
# The last data version this process read or wrote: a different one, read later,
# was replaced by another process (the worker, say), and the log says so.
_seen_version: str | None = None
# What the background pass used for each view it worked out, so that a request
# that misses the same question can say which part of its key differs.
_warmed_parts: OrderedDict[str, dict[str, str]] = OrderedDict()
_WARMED_PARTS_MAX = 64
_REPORTED_MISSES_MAX = 256
_reported_misses: set[str] = set()
# Whether the answer the last call of `_answer` gave was already kept.
_answer_was_kept: ContextVar[bool] = ContextVar("view_cache_answer_was_kept", default=False)


# The files whose change can change an answer: the code and the data it reads.
CODE_SUFFIXES = frozenset({".py", ".toml", ".json"})
_code_version: str | None = None


def code_version() -> str:
    """A hash of the backend's source (every ``.py``, ``.toml`` and ``.json``
    under ``app/``: the code and the data files it reads, such as the fiscal
    jurisdictions), worked out once per process. It changes with any deploy
    that changes them."""
    global _code_version
    if _code_version is None:
        root = Path(__file__).resolve().parent.parent
        digest = hashlib.sha256()
        paths = (p for p in root.rglob("*") if p.suffix in CODE_SUFFIXES and p.is_file())
        for path in sorted(paths):
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(b"\0")
            digest.update(path.read_bytes())
        _code_version = digest.hexdigest()[:16]
    return _code_version


def enabled() -> bool:
    return get_settings().view_cache_enabled


# ---------------------------------------------------------------- Redis


def _redis():
    global _async_redis
    if _async_redis is None:
        import redis.asyncio as aioredis

        _async_redis = aioredis.from_url(get_settings().redis_url, socket_timeout=2)
    return _async_redis


def _redis_sync():
    global _sync_redis
    if _sync_redis is None:
        import redis

        _sync_redis = redis.Redis.from_url(get_settings().redis_url, socket_timeout=2)
    return _sync_redis


async def data_version() -> str:
    """The current data version; a new random one if there is none."""
    client = _redis()
    current = await client.get(VERSION_KEY)
    if current is None:
        await client.set(VERSION_KEY, uuid.uuid4().hex, nx=True)
        current = await client.get(VERSION_KEY)
    current = current.decode() if isinstance(current, bytes) else str(current)
    global _seen_version
    if _seen_version is not None and current != _seen_version:
        _say("view cache: the data version was replaced by another process (%s)", _process_name())
    _seen_version = current
    return current


def bump_version() -> None:
    """Replace the data version, so every kept answer stops being served."""
    global _seen_version
    try:
        new = uuid.uuid4().hex
        _redis_sync().set(VERSION_KEY, new)
        _seen_version = new
    except Exception:
        # The kept answers still expire on their own (ANSWER_TTL_SECONDS).
        logger.warning("view cache: could not replace the data version", exc_info=True)


def _process_name() -> str:
    """Which process a log line comes from: the worker or the API."""
    return "worker" if "celery" in os.path.basename(sys.argv[0] if sys.argv else "").lower() else "api"


def _say(message: str, *args: Any) -> None:
    """One INFO line through uvicorn's logger: the app sets no level of its
    own, so an INFO line from `logger` never reaches the output."""
    logging.getLogger("uvicorn.error").info(message, *args)


# ---------------------------------------------------------------- changes


def _note_change(session, table: str | None) -> None:
    session.info[_SESSION_KEY] = True
    session.info.setdefault(_TABLES_KEY, set()).add(table or "?")


def _only_the_read_marker_changed(obj) -> bool:
    """A transaction whose one changed column is ``is_read``: opening a row
    clears its "new" marker, which no report or total reads (ADR 0195)."""
    from sqlalchemy import inspect

    if getattr(getattr(obj, "__table__", None), "name", None) != "transactions":
        return False
    changed = {attr.key for attr in inspect(obj).attrs if attr.history.has_changes()}
    return changed == {"is_read"}


def _changes_data(session, flush_context, instances) -> None:
    for obj in (*session.new, *session.deleted, *session.dirty):
        table = getattr(getattr(obj, "__table__", None), "name", None)
        if table in IGNORED_TABLES:
            continue
        if obj in session.dirty and not session.is_modified(obj, include_collections=False):
            continue
        if obj in session.dirty and _only_the_read_marker_changed(obj):
            session.info[_READ_KEY] = True
            continue
        _note_change(session, table)
        return


def _statement_changes_data(orm_execute_state) -> None:
    if orm_execute_state.is_select:
        return
    statement = orm_execute_state.statement
    if orm_execute_state.is_insert or orm_execute_state.is_update or orm_execute_state.is_delete:
        table = getattr(getattr(statement, "table", None), "name", None)
        if table in IGNORED_TABLES:
            return
        _note_change(orm_execute_state.session, table)
        return
    text = str(getattr(statement, "text", "")).lstrip().upper()
    if text.startswith(("INSERT", "UPDATE", "DELETE", "TRUNCATE")):
        _note_change(orm_execute_state.session, "(raw sql)")


def _bump_read_version() -> None:
    try:
        _redis_sync().set(READ_VERSION_KEY, uuid.uuid4().hex)
    except Exception:
        logger.warning("view cache: could not replace the read version", exc_info=True)


async def _read_version() -> str:
    value = await _redis().get(READ_VERSION_KEY)
    if value is None:
        return "0"
    return value.decode() if isinstance(value, bytes) else str(value)


def _committed(session) -> None:
    tables = session.info.pop(_TABLES_KEY, None)
    if session.info.pop(_READ_KEY, False):
        _bump_read_version()
    if session.info.pop(_SESSION_KEY, False):
        bump_version()
        # One line per commit that replaced the version, so the host's logs
        # say what made the kept answers stop being served.
        _say(
            "view cache: data version replaced by a change to %s (by the %s)",
            ", ".join(sorted(tables or {"?"})),
            _process_name(),
        )


def _rolled_back(session) -> None:
    session.info.pop(_SESSION_KEY, None)
    session.info.pop(_READ_KEY, None)
    session.info.pop(_TABLES_KEY, None)


_installed = False


def install() -> None:
    """Watch every session for commits that change data. Called once per
    process, and only with the cache on."""
    global _installed
    if _installed:
        return
    from sqlalchemy import event
    from sqlalchemy.orm import Session

    event.listen(Session, "before_flush", _changes_data)
    event.listen(Session, "do_orm_execute", _statement_changes_data)
    event.listen(Session, "after_commit", _committed)
    event.listen(Session, "after_rollback", _rolled_back)
    _installed = True
    # One line at start-up, so the host's logs say whether the cache is on. It goes
    # through uvicorn's logger: the app sets no level of its own, so an INFO line
    # from `logger` never reaches the output.
    _say("view cache: on (answers kept until a commit changes the data)")


# ---------------------------------------------------------------- views


def _view_id(func: Callable) -> str:
    return f"{func.__module__}.{getattr(func, '__qualname__', repr(func))}"


def _question(func: Callable, kwargs: dict[str, Any]) -> dict[str, Any] | None:
    """The view's parameters as JSON, or None when one cannot be told apart."""
    params = {k: v for k, v in kwargs.items() if k not in _DEPENDENCY_PARAMETERS}
    try:
        encoded = jsonable_encoder(params)
        json.dumps(encoded, sort_keys=True)
    except Exception:
        return None
    return encoded


def _answer_key(version: str, view: str, user_id, workspace_id, role, bound, question, today, timezone) -> str:
    spec = json.dumps(
        [view, str(user_id), str(workspace_id), role, str(bound), question, str(today), str(timezone)],
        sort_keys=True,
        default=str,
    )
    return f"{PREFIX}:answer:{code_version()}:{version}:{hashlib.sha256(spec.encode()).hexdigest()}"


def _key_parts(version: str, view: str, ctx, bound, question: dict) -> dict[str, str]:
    """What an answer's key is made of, readable, to compare a request's with
    the background pass's when one misses what the other worked out."""
    from app.core.app_clock import app_timezone, app_today

    return {
        "data version": version[:8],
        "code": code_version()[:8],
        "user": str(ctx.user_id)[:8],
        "workspace": str(ctx.id)[:8],
        "role": str(ctx.role),
        "bound workspace": str(bound)[:8],
        "day": str(app_today()),
        "timezone": str(app_timezone()),
    }


def _miss_key(view: str, question: dict, parts: dict[str, str]) -> str:
    """A question as one person's workspace asks it: the same view and filters
    asked by two people are two questions."""
    return f"{parts.get('user')}/{parts.get('workspace')} {_describe(view, question)}"


def _note_warmed(view: str, question: dict, parts: dict[str, str]) -> None:
    key = _miss_key(view, question, parts)
    _warmed_parts[key] = parts
    _warmed_parts.move_to_end(key)
    while len(_warmed_parts) > _WARMED_PARTS_MAX:
        _warmed_parts.popitem(last=False)


def _report_miss(view: str, question: dict, parts: dict[str, str]) -> None:
    """A request found nothing kept. For a question the background pass worked
    out in this process, say which parts of the key differ; for a dashboard
    question it did not work out, say why. Once per question and data version."""
    from app.core.app_clock import app_today

    key = _miss_key(view, question, parts)
    warmed = _warmed_parts.get(key)
    dashboard = view.startswith(DASHBOARD_PREFIX)
    if warmed is None and not dashboard:
        return
    marker = f"{parts.get('data version')}:{key}"
    if marker in _reported_misses:
        return
    if len(_reported_misses) >= _REPORTED_MISSES_MAX:
        _reported_misses.clear()
    _reported_misses.add(marker)
    if warmed is None:
        reason = (
            "not the current month, so not worked out ahead of time"
            if not _worth_warming(view, question, app_today())
            else "not among the views worked out ahead of time"
        )
        _say("view cache: a dashboard request missed %s: %s", _describe(view, question), reason)
        return
    differ = [f"{name}: {warmed.get(name)} -> {parts.get(name)}" for name in parts if warmed.get(name) != parts.get(name)]
    _say(
        "view cache: a request missed %s, worked out ahead of time; %s",
        _describe(view, question),
        "the key differs in " + "; ".join(differ) if differ else "the key is the same, so the answer was replaced or expired",
    )


def _keepable(result: Any) -> bool:
    return isinstance(result, (BaseModel, dict, list))


_View = TypeVar("_View", bound=Callable[..., Awaitable[Any]])


@overload
def cached_view(func: _View, /) -> _View: ...


@overload
def cached_view(
    func: None = None,
    *,
    skip: Callable[[dict[str, Any]], bool] | None = None,
    remember: bool = True,
    shows_read_state: bool = False,
    toplines: Callable[[Any], dict[str, Any] | None] | None = None,
) -> Callable[[_View], _View]: ...


def cached_view(
    func: Callable[..., Awaitable[Any]] | None = None,
    *,
    skip: Callable[[dict[str, Any]], bool] | None = None,
    remember: bool = True,
    shows_read_state: bool = False,
    toplines: Callable[[Any], dict[str, Any] | None] | None = None,
) -> Any:
    """Keep the route's answer until the data changes. The route takes its
    workspace as ``ctx`` and its session as ``session``; every other
    parameter is part of the question.

    A list a person filters at will (the transactions, ADR 0191) says what is
    not kept: ``skip`` gets the question and returns True for one that is not
    (free text, which has no end of variations), and ``remember=False`` keeps
    its questions out of the background pass, which works out only the usual
    few.

    ``shows_read_state`` marks a view that carries a transaction's "new" marker:
    its answer is also kept per read version, which opening a row replaces
    (ADR 0195) while every other view stays kept.

    ``toplines`` reads the screen's top figures off its answer (no query); with
    ``NUMBER_HISTORY_ENABLED`` they are kept whenever they differ from the last
    ones, each time the answer is worked out (ADR 0198)."""
    if func is None:
        return lambda f: cached_view(
            f, skip=skip, remember=remember, shows_read_state=shows_read_state, toplines=toplines
        )
    view = _view_id(func)
    _views[view] = func
    if toplines is not None:
        from app.services import number_history_service

        number_history_service.register(view, toplines)
    if not remember:
        _not_remembered.add(view)
    if shows_read_state:
        _shows_read_state.add(view)

    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        if args or not enabled():
            return await func(*args, **kwargs)
        ctx = kwargs.get("ctx")
        question = _question(func, kwargs)
        if ctx is None or question is None or (skip is not None and skip(question)):
            return await func(**kwargs)
        try:
            return await _answer(view, func, ctx, question, kwargs)
        except _RedisUnavailable:
            return await func(**kwargs)

    return wrapper


class _RedisUnavailable(Exception):
    pass


async def _answer(view: str, func: Callable, ctx, question: dict, kwargs: dict, remember: bool = True) -> Any:
    from app.core.app_clock import app_timezone, app_today
    from app.core.shared_scope import bound_workspace_id

    bound = bound_workspace_id()
    try:
        version = await data_version()
        key_version = f"{version}.{await _read_version()}" if view in _shows_read_state else version
        key = _answer_key(
            key_version, view, ctx.user_id, ctx.id, ctx.role, bound, question, app_today(), app_timezone()
        )
        kept = await _redis().get(key)
    except Exception:
        logger.warning("view cache: Redis unavailable, working the view out", exc_info=True)
        raise _RedisUnavailable from None

    if bound is None and remember and view not in _not_remembered:
        await _remember(view, ctx, question)
    _answer_was_kept.set(kept is not None)
    if kept is not None:
        return json.loads(zlib.decompress(kept))
    # Only a miss, or the background pass, looks at what the key is made of.
    parts = _key_parts(version, view, ctx, bound, question)
    if remember:
        _report_miss(view, question, parts)
    else:
        _note_warmed(view, question, parts)

    # One calculation per key at a time in this process: a second request
    # for the same view waits for the first.
    running = _inflight.get(key)
    if running is not None:
        return await asyncio.shield(running)
    future = asyncio.get_running_loop().create_future()
    _inflight[key] = future
    global _waited_on
    if remember:
        _waited_on += 1
    try:
        result = await func(**kwargs)
        future.set_result(result)
    except BaseException as error:
        future.set_exception(error)
        future.exception()  # read, so an unawaited future does not warn
        raise
    finally:
        _inflight.pop(key, None)
        if remember:
            _waited_on -= 1
    if _keepable(result):
        await _keep(key, result)
    # A visitor's throwaway workspace of the public demo keeps no history (ADR 0198);
    # the instance running a demo still keeps its own people's.
    if bound is None and not getattr(getattr(ctx, "workspace", None), "is_demo", False):
        from app.services import number_history_service

        number_history_service.note(view, ctx.id, question, result, version, code_version())
    return result


# ---------------------------------------------------------------- shared steps

# A step many views repeat (every card's bills, the report of seven months) is
# kept in this process under the same sort of key as a view's answer, so that
# opening another card, bill or category finds it ready (ADR 0169).
SHARED_TTL_SECONDS = 900
SHARED_MAX_ENTRIES = 48
_shared: OrderedDict[str, tuple[float, bytes]] = OrderedDict()
_shared_inflight: dict[str, asyncio.Future] = {}


def clear_shared() -> None:
    _shared.clear()


async def shared_result(
    name: str,
    workspace_id: uuid.UUID,
    args: dict[str, Any],
    producer: Callable[[], Awaitable[Any]],
) -> Any:
    """The result of ``producer``, kept until the data changes.

    For a step that depends only on the workspace, the day and ``args`` (never
    on who reads it): the key holds the code version, the data version, the
    workspace, the shared-workspace binding, the day and the timezone, so it
    follows the same invalidation rules as a view's answer. What it returns is
    a copy, so a caller may change it. With the cache off, or Redis down, it
    simply calls ``producer``."""
    if not enabled():
        return await producer()
    from app.core.app_clock import app_timezone, app_today
    from app.core.shared_scope import bound_workspace_id

    try:
        version = await data_version()
        spec = json.dumps(
            [name, str(workspace_id), str(bound_workspace_id()), jsonable_encoder(args), str(app_today()), str(app_timezone())],
            sort_keys=True,
            default=str,
        )
    except Exception:
        return await producer()
    key = f"{code_version()}:{version}:{hashlib.sha256(spec.encode()).hexdigest()}"
    now = time.monotonic()
    hit = _shared.get(key)
    if hit is not None and now - hit[0] < SHARED_TTL_SECONDS:
        _shared.move_to_end(key)
        return pickle.loads(hit[1])
    running = _shared_inflight.get(key)
    if running is not None:
        return pickle.loads(pickle.dumps(await asyncio.shield(running), pickle.HIGHEST_PROTOCOL))
    future = asyncio.get_running_loop().create_future()
    _shared_inflight[key] = future
    try:
        result = await producer()
        future.set_result(result)
    except BaseException as error:
        future.set_exception(error)
        future.exception()
        raise
    finally:
        _shared_inflight.pop(key, None)
    _shared[key] = (time.monotonic(), pickle.dumps(result, pickle.HIGHEST_PROTOCOL))
    while len(_shared) > SHARED_MAX_ENTRIES:
        _shared.popitem(last=False)
    return result


async def _keep(key: str, result: Any) -> None:
    try:
        payload = zlib.compress(json.dumps(jsonable_encoder(result)).encode())
        if len(payload) > MAX_ANSWER_BYTES:
            return
        await _redis().set(key, payload, ex=ANSWER_TTL_SECONDS)
    except Exception:
        logger.warning("view cache: could not keep an answer", exc_info=True)


async def _remember(view: str, ctx, question: dict) -> None:
    entry = json.dumps(
        {"view": view, "user": str(ctx.user_id), "workspace": str(ctx.id), "question": question},
        sort_keys=True,
    )
    try:
        await _redis().hset(RECENT_KEY, entry, int(time.time()))
    except Exception:
        logger.debug("view cache: could not remember a view", exc_info=True)


# ---------------------------------------------------------------- warming


def _arguments(func: Callable, question: dict) -> dict[str, Any]:
    """Turn a remembered question back into the route's argument types."""
    parameters = inspect.signature(func).parameters
    hints = get_type_hints(func)
    arguments = {}
    for name, value in question.items():
        if name not in parameters:
            raise ValueError(f"the view no longer takes {name}")
        annotation = hints.get(name)
        arguments[name] = value if annotation is None else TypeAdapter(annotation).validate_python(value)
    return arguments


DASHBOARD_PREFIX = "app.api.dashboard."
# The other reads the dashboard page asks for on every open (the cash plan and
# free to spend cards, installments and card subscriptions, the budget
# comparison, net worth and the accounts list, ADR 0190).
# Worked out after a start, with the dashboard's own, so a first visit finds
# them kept.
DASHBOARD_PAGE_VIEWS = frozenset(
    {
        "app.api.forecast.get_cash_plan",
        "app.api.forecast.get_free_to_spend",
        "app.api.forecast.get_installments",
        "app.api.forecast.get_card_recurring",
        "app.api.budgets.budget_comparison",
        "app.api.reports.get_net_worth",
        "app.api.accounts.list_accounts",
    }
)
_MONTH_PARAMETERS = ("month", "primary_month")
_END_PARAMETERS = ("end_date", "to_date")


def _describe(view: str, question: dict) -> str:
    """A view and its question in a few words, for the log."""
    name = ".".join(view.split(".")[-2:])
    filters = json.dumps(question, sort_keys=True, separators=(",", ":"), default=str)
    return f"{name} {filters[:120]}"


def _is_current(question: dict, today) -> bool:
    """Whether a remembered question is about the current month or no month at
    all: a month it names is the current one, and a period it names does not
    end before this month began."""
    this_month = f"{today.year:04d}-{today.month:02d}"
    for name in _MONTH_PARAMETERS:
        value = question.get(name)
        if value and str(value)[:7] != this_month:
            return False
    for name in _END_PARAMETERS:
        value = question.get(name)
        if value and str(value)[:7] < this_month:
            return False
    return True


def _previous_month(today) -> str:
    year, month = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
    return f"{year:04d}-{month:02d}"


def _worth_warming(view: str, question: dict, today) -> bool:
    """The current month, or no month, for every view; for the dashboard also
    the month before, which its cards read to compare (the summary and the
    spending by category ask for it on every open)."""
    if _is_current(question, today):
        return True
    if not view.startswith(DASHBOARD_PREFIX):
        return False
    previous = _previous_month(today)
    months = [str(question[name])[:7] for name in _MONTH_PARAMETERS if question.get(name)]
    return bool(months) and all(month == previous for month in months) and not any(
        question.get(name) and str(question[name])[:7] < previous for name in _END_PARAMETERS
    )


async def warm_once(session_maker=None, at_most: int = WARM_AT_MOST, with_page_views: bool = False) -> int:
    """Work out again the recent views that have no answer for the current
    data version, the ``at_most`` most recent ones. Returns how many views it
    went through."""
    from app.core.app_clock import use_resolved_timezone, use_timezone, workspace_timezone
    from app.core.row_security import bind_workspace
    from app.core.workspace_context import resolve_workspace
    from app.models.user import User

    if session_maker is None:
        from app.core.database import async_session_maker as session_maker

    from app.core.app_clock import app_today

    client = _redis()
    recent = await client.hgetall(RECENT_KEY)
    now = time.time()
    today = app_today()
    entries = []
    skipped = {name.strip() for name in get_settings().view_cache_warm_skip.split(",") if name.strip()}
    for raw, seen in recent.items():
        if now - float(seen) > RECENT_FOR_SECONDS:
            await client.hdel(RECENT_KEY, raw)
            continue
        try:
            entry = json.loads(raw)
        except ValueError:
            await client.hdel(RECENT_KEY, raw)
            continue
        # Only the current month is worked out ahead of time: an older month
        # opened once would take a place from the screens opened every day.
        # It stays remembered, and is answered when someone asks.
        if not _worth_warming(str(entry.get("view", "")), entry.get("question") or {}, today):
            continue
        # The dashboard is the first screen after signing in: it goes first,
        # then, in the passes after a start, what its page also asks for.
        view = str(entry.get("view", ""))
        # A view left to whoever opens it (`VIEW_CACHE_WARM_SKIP`, ADR 0208).
        if view.rsplit(".", 1)[-1] in skipped:
            continue
        rank = 2 if view.startswith(DASHBOARD_PREFIX) else 1 if with_page_views and view in DASHBOARD_PAGE_VIEWS else 0
        entries.append((rank, float(seen), raw))
    entries.sort(reverse=True)
    # The dashboard asks a couple of dozen questions on one open (this month's
    # and the last's, one per account), and its page a handful of other reads:
    # the dashboard's own are worked out up to DASHBOARD_WARM_AT_MOST, past
    # ``at_most``, and the page's reads get their places on top of those, not
    # out of them (ADR 0193). The rest fills ``at_most``.
    dashboard = [item for item in entries if item[0] == 2][:DASHBOARD_WARM_AT_MOST]
    page = [item for item in entries if item[0] == 1]
    rest = [item for item in entries if item[0] == 0]
    chosen = dashboard + page
    chosen += rest[: max(at_most - len(chosen), 0)]

    worked = 0
    warmed: list[str] = []
    for _first, _seen, raw in chosen:
        # A person waiting on a view comes first: work in the background
        # only while nobody is.
        for _ in range(15):
            if not _waited_on:
                break
            await asyncio.sleep(WARM_BUSY_WAIT_SECONDS)
        try:
            entry = json.loads(raw)
            func = _views.get(entry["view"])
            if func is None:
                await client.hdel(RECENT_KEY, raw)
                continue
            async with session_maker() as session:
                user = await session.get(User, uuid.UUID(entry["user"]))
                if user is None or not user.is_active:
                    await client.hdel(RECENT_KEY, raw)
                    continue
                ctx = await resolve_workspace(entry["workspace"], user, session)
                await bind_workspace(session, ctx.id, user.id)
                # The timezone a request has: the application's saved one first
                # (what `get_async_session` captures), then the workspace's own
                # on top. Without the first, the pass files its answers under
                # the server's timezone and no request ever finds them.
                async with use_timezone(session):
                    with use_resolved_timezone(workspace_timezone(ctx.workspace.timezone)):
                        arguments = _arguments(func, entry["question"])
                        view_began = time.monotonic()
                        with request_timing.measure() as read:
                            await _answer(
                                entry["view"], func, ctx, entry["question"],
                                {**arguments, "ctx": ctx, "session": session}, remember=False,
                            )
                        worked += 1
                        # How long each took, whether it was already kept, and
                        # how much it read from the database (ADR 0197).
                        took = f"{time.monotonic() - view_began:.1f}s" + (", kept" if _answer_was_kept.get() else "")
                        if request_timing.counting():
                            took += f", {read}"
                        warmed.append(f"{_describe(entry['view'], entry['question'])} ({took})")
        except Exception:
            # A view that can no longer be worked out (workspace gone, access
            # lost, a parameter renamed) is forgotten.
            logger.info("view cache: dropped a remembered view", exc_info=True)
            await client.hdel(RECENT_KEY, raw)
        # Let the requests in between.
        await asyncio.sleep(0)
    if warmed:
        _say("view cache: warmed %s", " | ".join(warmed))
    return worked


def worker_window_closes_after() -> float | None:
    """Seconds after the start at which the single container's first worker
    window has closed, or None where the worker does not run in windows. Read
    from the entrypoint's own settings (``deploy/single/entrypoint.sh``)."""
    every = os.environ.get("SINGLE_WORKER_EVERY_HOURS", "")
    if not every.isdigit() or int(every) <= 0:
        return None

    def number(name: str, default: int) -> int:
        value = os.environ.get(name, "")
        return int(value) if value.isdigit() else default

    delay = number("SINGLE_WORKER_START_DELAY_SECONDS", 300)
    window = number("SINGLE_WORKER_WINDOW_MINUTES", 15) * 60
    return float(delay + window + WORKER_WINDOW_MARGIN_SECONDS)


async def warm_loop() -> None:
    """If the data version changed, work out the recent views again, one at a
    time. The first pass, a little after the process starts, goes through more
    views than the later ones: a deploy changes the code version, so the first
    visit would otherwise find nothing kept. Where the worker runs in windows, it
    works out the usual few views at first and the rest once its window has
    closed, so the two do not peak together."""
    started = time.monotonic()
    after_window = worker_window_closes_after()
    first_limit = WARM_AT_MOST if after_window is not None else WARM_AFTER_START_AT_MOST
    last = None
    first = True
    second_pending = after_window is not None
    while True:
        await asyncio.sleep(WARM_AFTER_START_DELAY_SECONDS if first else WARM_EVERY_SECONDS)
        try:
            version = await data_version()
            if second_pending and not first and time.monotonic() - started >= (after_window or 0):
                second_pending = False
                limit, reason = WARM_AFTER_START_AT_MOST, "after the worker window"
            elif first:
                limit, reason = first_limit, "after start"
            elif version == last:
                continue
            else:
                limit, reason = WARM_AT_MOST, "data changed"
            began = time.monotonic()
            worked = await warm_once(at_most=limit, with_page_views=reason != "data changed")
            _say("view cache: worked out %d recent views in %.1fs (%s)", worked, time.monotonic() - began, reason)
            last = version
            first = False
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("view cache: background pass failed", exc_info=True)
