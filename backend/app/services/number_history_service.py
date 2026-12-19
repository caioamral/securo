"""The top figures of the cached screens, kept over time (ADR 0198).

A screen's answer is worked out only when the view cache misses. Right then the
screen's *extractor* reads its top figures off the answer already in memory (no
query) and hands them to a bounded queue. One consumer per process writes them
after the response is on its way: it skips a figure set equal to the last kept
one, so a recalculation that changed nothing writes nothing, and it waits while
a person is waiting on a screen so it never competes for a connection.

Nothing here runs unless ``NUMBER_HISTORY_ENABLED`` and ``VIEW_CACHE_ENABLED``
are on, and it never reads or writes ``transactions``.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable

from sqlalchemy import delete, select

from app.core.config import get_settings
from app.models.number_history import NumberHistory

logger = logging.getLogger(__name__)

# How many records wait for the consumer. A full queue drops the new record
# (with a log line) rather than hold memory or make a request wait.
QUEUE_MAX = 200
# Records written in one transaction.
BATCH_MAX = 50
# A pause after the first record of a batch: the response that produced it is
# on its way out and the request still holds its connection (the pool is small),
# and records of the same moment join one transaction.
SETTLE_SECONDS = 0.25
# How long the consumer yields to a screen somebody is waiting on, in total.
BUSY_WAIT_SECONDS = 5.0
BUSY_POLL_SECONDS = 0.25
RETENTION_DAYS = 365
LAST_KEY_PREFIX = "securo:numhist:last"
LAST_KEY_TTL_SECONDS = 30 * 24 * 3600

Topline = Decimal | int
Extractor = Callable[[Any], "dict[str, Topline] | None"]

_extractors: dict[str, Extractor] = {}
_queue: asyncio.Queue | None = None
_consumer: asyncio.Task | None = None
_last_retention: datetime | None = None


def register(view: str, extractor: Extractor) -> None:
    _extractors[view] = extractor


def has_extractor(view: str) -> bool:
    return view in _extractors


def enabled() -> bool:
    settings = get_settings()
    return bool(settings.number_history_enabled and settings.view_cache_enabled and not settings.demo_enabled)


def question_key(question: dict) -> str:
    return hashlib.sha256(json.dumps(question, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _encode(values: dict[str, Topline]) -> dict[str, str]:
    """Exact: an amount keeps its digits, a count is an integer, never a float."""
    return {name: str(value) for name, value in sorted(values.items())}


def _digest(encoded: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(encoded, sort_keys=True).encode()).hexdigest()[:20]


# ------------------------------------------------------------------ enqueue


def note(view: str, workspace_id: uuid.UUID, question: dict, result: Any, data_version: str, code_version: str) -> None:
    """Called after a screen was worked out. Reads figures off ``result``, costs
    no query, and never raises: the response must not depend on it."""
    if not enabled():
        return
    extractor = _extractors.get(view)
    if extractor is None:
        return
    try:
        values = extractor(result)
        if not values:
            return
        record = {
            "workspace_id": workspace_id,
            "view": view,
            "question": question,
            "question_key": question_key(question),
            "values": _encode(values),
            "code_version": code_version,
            "data_version": data_version,
            "recorded_at": datetime.now(timezone.utc),
        }
        queue = _ensure_consumer()
        queue.put_nowait(record)
    except asyncio.QueueFull:
        logger.warning("number history: queue full, dropped a record of %s", view)
    except Exception:
        logger.warning("number history: could not note %s", view, exc_info=True)


def _ensure_consumer() -> asyncio.Queue:
    """The queue of this event loop, with its consumer running."""
    global _queue, _consumer
    loop = asyncio.get_running_loop()
    if _consumer is None or _consumer.done() or _consumer.get_loop() is not loop or _queue is None:
        _queue = asyncio.Queue(maxsize=QUEUE_MAX)
        _consumer = loop.create_task(_consume(_queue))
    return _queue


async def flush() -> None:
    """Wait until everything queued has been handled (tests, shutdown)."""
    if _queue is not None:
        await _queue.join()


def reset() -> None:
    global _queue, _consumer, _last_retention
    if _consumer is not None and not _consumer.done():
        try:
            _consumer.cancel()
        except RuntimeError:
            pass
    _queue = None
    _consumer = None
    _last_retention = None


# ------------------------------------------------------------------ consumer


async def _consume(queue: asyncio.Queue) -> None:
    while True:
        first = await queue.get()
        await asyncio.sleep(SETTLE_SECONDS)
        batch = [first]
        while len(batch) < BATCH_MAX:
            try:
                batch.append(queue.get_nowait())
            except asyncio.QueueEmpty:
                break
        try:
            await _let_screens_finish()
            await _write(batch)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("number history: could not write %d record(s)", len(batch), exc_info=True)
        finally:
            for _ in batch:
                queue.task_done()


async def _let_screens_finish() -> None:
    from app.core import view_cache

    waited = 0.0
    while view_cache._waited_on and waited < BUSY_WAIT_SECONDS:
        await asyncio.sleep(BUSY_POLL_SECONDS)
        waited += BUSY_POLL_SECONDS


def _last_key(record: dict) -> str:
    return f"{LAST_KEY_PREFIX}:{record['workspace_id']}:{record['view']}:{record['question_key']}"


async def _write(batch: list[dict]) -> None:
    from app.core import database, view_cache

    # The newest record of each screen and question is the one that counts.
    latest: dict[str, dict] = {}
    for record in batch:
        latest[_last_key(record)] = record

    redis = view_cache._redis()
    fresh: list[tuple[str, dict, str]] = []
    unknown: list[tuple[str, dict, str]] = []
    for key, record in latest.items():
        digest = _digest(record["values"])
        try:
            kept = await redis.get(key)
        except Exception:
            kept = None
        kept = kept.decode() if isinstance(kept, bytes) else kept
        if kept == digest:
            continue
        (fresh if kept is not None else unknown).append((key, record, digest))

    async with database.async_session_maker() as session:
        # After a restart Redis may not remember: read the last kept row (one
        # indexed row) instead of writing a duplicate.
        for key, record, digest in unknown:
            last = (
                await session.execute(
                    select(NumberHistory.values)
                    .where(
                        NumberHistory.workspace_id == record["workspace_id"],
                        NumberHistory.view == record["view"],
                        NumberHistory.question_key == record["question_key"],
                    )
                    .order_by(NumberHistory.recorded_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if last is not None and _digest(last) == digest:
                await _remember(redis, key, digest)
                continue
            fresh.append((key, record, digest))

        if fresh:
            session.add_all([NumberHistory(**record) for _, record, _ in fresh])
            await session.commit()
            for key, _, digest in fresh:
                await _remember(redis, key, digest)
        await _retention(session)


async def _remember(redis, key: str, digest: str) -> None:
    try:
        await redis.set(key, digest, ex=LAST_KEY_TTL_SECONDS)
    except Exception:
        logger.info("number history: could not remember the last figures", exc_info=True)


async def _retention(session) -> None:
    """Drop what is a year old, at most once a day in this process."""
    global _last_retention
    now = datetime.now(timezone.utc)
    if _last_retention is not None and now - _last_retention < timedelta(days=1):
        return
    _last_retention = now
    await session.execute(delete(NumberHistory).where(NumberHistory.recorded_at < now - timedelta(days=RETENTION_DAYS)))
    await session.commit()


# ---------------------------------------------------------------- extractors
# Each reads the figures at the top of a screen off its answer: plain sums over
# what is already in memory, no query. Hidden rows live in the browser, so the
# figures here count every row.


def _sum(values) -> Decimal:
    return sum((Decimal(v) for v in values), Decimal(0))


def card_recurring_toplines(answer) -> dict[str, Topline]:
    """Habits and subscriptions (one answer feeds both tabs)."""
    items = answer.items
    habits = [i for i in items if i.kind == "habit"]
    active_habits = [i for i in habits if i.is_active]
    subscriptions = [i for i in items if i.kind == "subscription"]
    return {
        "habits_monthly_active": _sum(i.monthly_cost for i in active_habits),
        "habits_spent_12m": _sum(i.annual_cost for i in habits),
        "habits_active": len(active_habits),
        "habits_emerging": sum(1 for i in active_habits if i.maturity == "emerging"),
        "subscriptions_monthly": Decimal(answer.active_subscriptions_monthly),
        "subscriptions_annual": Decimal(answer.active_subscriptions_annual),
        "subscriptions_active": sum(1 for i in subscriptions if i.is_active),
    }


def installments_toplines(answer) -> dict[str, Topline]:
    first_month = answer.committed_by_month[0].amount if answer.committed_by_month else Decimal(0)
    return {
        "remaining_total": Decimal(answer.remaining_total),
        "purchases": len(answer.purchases),
        "next_month_committed": Decimal(first_month),
        "loans": len(answer.loans),
    }


# ---------------------------------------------------------------------- read

DEFAULT_LIMIT = 50
MAX_LIMIT = 200


def screen_names() -> dict[str, str]:
    """Short name (the read's function name, e.g. ``get_card_recurring``) -> view id."""
    return {view.rsplit(".", 1)[-1]: view for view in _extractors}


async def read_history(
    session,
    workspace_id: uuid.UUID,
    view: str,
    *,
    question_key_filter: str | None = None,
    before: datetime | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict:
    """The kept records of one screen, newest first, one indexed query that reads
    only ``number_history`` (the screen is not worked out again, nor is any
    transaction read). Each record is compared with the one before it in its
    series inside the same answer."""
    limit = max(1, min(int(limit), MAX_LIMIT))
    query = select(NumberHistory).where(NumberHistory.workspace_id == workspace_id, NumberHistory.view == view)
    if question_key_filter:
        query = query.where(NumberHistory.question_key == question_key_filter)
    if before is not None:
        query = query.where(NumberHistory.recorded_at < before)
    rows = list(
        (await session.execute(query.order_by(NumberHistory.recorded_at.desc()).limit(limit + 1))).scalars()
    )
    more = len(rows) > limit
    rows = rows[:limit]

    records = []
    for index, row in enumerate(rows):
        previous = next((p for p in rows[index + 1 :] if p.question_key == row.question_key), None)
        changes = None
        code_changed = None
        if previous is not None:
            names = sorted(set(row.values) | set(previous.values))
            changes = [
                {"name": n, "before": previous.values.get(n, ""), "after": row.values.get(n, "")}
                for n in names
                if previous.values.get(n) != row.values.get(n)
            ]
            code_changed = previous.code_version != row.code_version
        records.append(
            {
                "view": row.view.rsplit(".", 1)[-1],
                "question": row.question,
                "question_key": row.question_key,
                "recorded_at": row.recorded_at,
                "code_version": row.code_version,
                "data_version": row.data_version,
                "values": row.values,
                "changes": changes,
                "code_changed": code_changed,
            }
        )
    return {
        "workspace_id": workspace_id,
        "records": records,
        "next_before": rows[-1].recorded_at if more and rows else None,
    }
