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

from app.core.app_clock import app_today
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

# What of a screen's question does not change its head figures (by the read's name):
# the month or bill opened is already told by the figures' period.
_SAME_FIGURES: dict[str, tuple[str, ...]] = {
    "get_card_bills": ("account_id", "due_date"),
    "get_budget_report": ("month", "months"),
    "get_income_consumption": ("month",),
    "get_category_statement": ("month", "months"),
    "get_money_map": ("start_date", "end_date", "group_by"),
    "budget_comparison": ("month",),
}

Topline = Decimal | int
# The figures, plus the period they belong to under PERIOD.
Figures = dict[str, Any]
Extractor = Callable[[Any], "Figures | None"]

_extractors: dict[str, Extractor] = {}
_queue: asyncio.Queue | None = None
_consumer: asyncio.Task | None = None
_last_retention: datetime | None = None


def register(view: str, extractor: Extractor) -> None:
    _extractors[view] = extractor


# The key an extractor uses to say which month (or bill) its figures belong to.
PERIOD = "_period"
# The key an extractor uses to say what the person had set aside when the figures
# were read (ADR 0235): figures that moved because that changed raise no notice.
MARKS = "_marks"

# Figures that only grow while their month is under way: kept, never warned about.
RUNNING_FIGURES = frozenset(
    {"actual_inflow", "actual_outflow", "unbudgeted_outflow", "income", "expenses", "consumption", "net", "surplus", "spent"}
)


def has_extractor(view: str) -> bool:
    return view in _extractors


def enabled() -> bool:
    settings = get_settings()
    return bool(settings.number_history_enabled and settings.view_cache_enabled)


def question_key(question: dict) -> str:
    return hashlib.sha256(json.dumps(question, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _encode(values: dict[str, Topline]) -> dict[str, str]:
    """Exact: an amount keeps its digits, a count is an integer, never a float."""
    return {name: str(value) for name, value in sorted(values.items())}


# ------------------------------------------------------------------ enqueue


def note(view: str, workspace_id: uuid.UUID, question: dict, result: Any, data_version: str, code_version: str) -> None:
    """Called after a screen was worked out. Reads figures off ``result``, costs
    no query, and never raises: the response must not depend on it."""
    if not enabled():
        return
    extractor = _extractors.get(view)
    if extractor is None:
        return
    # A screen narrowed to some accounts is not its headline: nothing to keep.
    if question.get("account_ids"):
        return
    try:
        values = extractor(result)
        if not values:
            return
        # A month's figures are a series of their own: the next month starts
        # another, so the turn of the month is not read as a variation.
        period = values.pop(PERIOD, None)
        marks = values.pop(MARKS, None)
        screen = view.rsplit(".", 1)[-1]
        if screen == "budget_comparison":
            period = str(question.get("month") or app_today())[:7]
        noise = _SAME_FIGURES.get(screen, ())
        question = {name: value for name, value in question.items() if name not in noise}
        if period:
            question["period"] = str(period)
        key = question_key(question)
        # Outside the key: marking a row does not start another series.
        if marks:
            question = {**question, "not_this": marks}
        record = {
            "workspace_id": workspace_id,
            "view": view,
            "question": question,
            "question_key": key,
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
    # (key, record, previous values or None when the screen had none kept,
    # what was set aside then)
    fresh: list[tuple[str, dict, dict[str, str] | None, str]] = []
    unknown: list[tuple[str, dict]] = []
    for key, record in latest.items():
        try:
            kept = await redis.get(key)
        except Exception:
            kept = None
        previous = _decode(kept)
        marks = previous.pop(MARKS, "") if previous else ""
        if previous == record["values"]:
            if marks != _marks(record["question"]):
                await _remember(redis, key, record)
            continue
        if previous is None:
            unknown.append((key, record))
        else:
            fresh.append((key, record, previous, marks))

    async with database.async_session_maker() as session:
        # After a restart Redis may not remember: read the last kept row (one
        # indexed row) instead of writing a duplicate.
        for key, record in unknown:
            last = (
                await session.execute(
                    select(NumberHistory.values, NumberHistory.question)
                    .where(
                        NumberHistory.workspace_id == record["workspace_id"],
                        NumberHistory.view == record["view"],
                        NumberHistory.question_key == record["question_key"],
                    )
                    .order_by(NumberHistory.recorded_at.desc())
                    .limit(1)
                )
            ).one_or_none()
            if last is not None and last.values == record["values"]:
                await _remember(redis, key, record)
                continue
            fresh.append((key, record, last.values, _marks(last.question)) if last else (key, record, None, ""))

        if fresh:
            session.add_all([NumberHistory(**record) for _, record, _, _ in fresh])
            # What moved because a row was marked or unmarked is the person's
            # own doing: kept, with no notice.
            await _warn_of_variations(session, [
                (record, previous if marks == _marks(record["question"]) else None)
                for _, record, previous, marks in fresh
            ])
            await session.commit()
            for key, record, _, _ in fresh:
                await _remember(redis, key, record)
        await _retention(session)


def _decode(kept) -> dict[str, str] | None:
    """The figures last kept, as stored in Redis; None when there are none (or
    they are in a form this version does not know)."""
    if kept is None:
        return None
    try:
        values = json.loads(kept.decode() if isinstance(kept, bytes) else kept)
    except ValueError:
        return None
    return values if isinstance(values, dict) else None


def variations(before: dict[str, str], after: dict[str, str], percent: int) -> list[dict[str, str]]:
    """The figures that moved by at least ``percent`` of what they were, biggest
    first. A figure with no earlier value, or one that was zero, has nothing to
    be a share of, so it is left out."""
    found = []
    for name in sorted(set(before) & set(after)):
        if name in RUNNING_FIGURES:
            continue
        try:
            then, now = Decimal(before[name]), Decimal(after[name])
        except ArithmeticError:
            continue
        if then == 0 or then == now:
            continue
        change = (now - then) / abs(then) * 100
        if abs(change) >= percent:
            found.append({"name": name, "before": before[name], "after": after[name], "percent": str(round(change))})
    return sorted(found, key=lambda v: abs(Decimal(v["percent"])), reverse=True)


async def _warn_of_variations(session, written: list[tuple[dict, dict[str, str] | None]]) -> None:
    """Tell the people of the workspace when a figure moved past the limit.

    Decided right here, on the figures just compared: no query reads the
    screen's data. Off when the limit is 0; never stops the write."""
    percent = get_settings().number_history_variation_percent
    if percent <= 0:
        return
    from app.services import notification_service

    for record, previous in written:
        if previous is None:
            continue
        moved = variations(previous, record["values"], percent)
        if not moved:
            continue
        try:
            async with session.begin_nested():
                await notification_service.number_varied(
                    session,
                    workspace_id=record["workspace_id"],
                    screen=record["view"].rsplit(".", 1)[-1],
                    question_key=record["question_key"],
                    recorded_at=record["recorded_at"],
                    figures=moved,
                )
        except Exception:
            logger.warning("number history: could not warn of a variation", exc_info=True)


def _marks(question: dict) -> str:
    return question.get("not_this", "")


async def _remember(redis, key: str, record: dict) -> None:
    values, marks = record["values"], _marks(record["question"])
    if marks:
        values = {**values, MARKS: marks}
    try:
        await redis.set(key, json.dumps(values, sort_keys=True), ex=LAST_KEY_TTL_SECONDS)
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
# what is already in memory, no query. What the person marked "not this" is left
# out, as the screens leave it out (ADR 0235).


def _sum(values) -> Decimal:
    return sum((Decimal(v) for v in values), Decimal(0))


def card_recurring_toplines(answer) -> Figures:
    """Habits and subscriptions (one answer feeds both tabs)."""
    items = [i for i in answer.items if not i.hidden]
    habits = [i for i in items if i.kind == "habit"]
    active_habits = [i for i in habits if i.is_active]
    subscriptions = [i for i in items if i.kind == "subscription"]
    active_subscriptions = [i for i in subscriptions if i.is_active]
    return {
        MARKS: question_key({"not_this": answer.not_this}) if answer.not_this else "",
        "habits_monthly_active": _sum(i.monthly_cost for i in active_habits),
        "habits_spent_12m": _sum(i.annual_cost for i in habits),
        "habits_active": len(active_habits),
        "habits_emerging": sum(1 for i in active_habits if i.maturity == "emerging"),
        "subscriptions_monthly": _sum(i.monthly_cost for i in active_subscriptions),
        "subscriptions_annual": _sum(i.annual_cost for i in active_subscriptions),
        "subscriptions_active": len(active_subscriptions),
    }


def installments_toplines(answer) -> Figures:
    first_month = answer.committed_by_month[0].amount if answer.committed_by_month else Decimal(0)
    return {
        "remaining_total": Decimal(answer.remaining_total),
        "purchases": len(answer.purchases),
        "next_month_committed": Decimal(first_month),
        "loans": len(answer.loans),
    }


def _field(row, name: str):
    """A field of an answer, whether the service returned a model or a dict."""
    return row[name] if isinstance(row, dict) else getattr(row, name)


def _month(value) -> str:
    return str(value)[:7]


def cash_plan_toplines(answer) -> Figures:
    """The figures at the head of the cash plan, apart for each month."""
    this = _field(answer, "months")[0]
    return {
        PERIOD: _month(_field(answer, "today")),
        "available_now": Decimal(_field(answer, "available_now")),
        "month_inflow": Decimal(_field(this, "inflow")),
        "month_outflow": Decimal(_field(this, "outflow")),
        "lowest_balance": Decimal(_field(answer, "lowest_balance")),
        "end_of_month": Decimal(_field(answer, "end_of_month")),
    }


def budget_report_toplines(answer) -> Figures:
    """The totals of the last month shown."""
    month = _field(answer, "months")[-1]
    names = ("planned_outflow", "actual_outflow", "unbudgeted_outflow", "planned_inflow", "actual_inflow")
    return {PERIOD: _month(_field(month, "month")), **{n: Decimal(_field(month, n)) for n in names}}


def income_consumption_toplines(answer) -> Figures | None:
    shown = _month(_field(answer, "month"))
    for month in _field(answer, "months"):
        if _month(_field(month, "month")) == shown:
            return {PERIOD: shown, **{n: Decimal(_field(month, n)) for n in ("income", "consumption", "net")}}
    return None


def statement_toplines(answer) -> Figures:
    """Income and expenses of the last month of the statement."""
    return {
        PERIOD: _month(_field(answer, "months")[-1]),
        "income": Decimal(str(_field(_field(answer, "income"), "totals")[-1])),
        "expenses": Decimal(str(_field(_field(answer, "expenses"), "totals")[-1])),
    }


def money_map_toplines(answer) -> Figures:
    return {
        PERIOD: f"{_field(answer, 'start')}..{_field(answer, 'end')}",
        **{n: Decimal(_field(answer, n)) for n in ("income", "expenses", "surplus")},
    }


def debt_overview_toplines(answer) -> Figures:
    summary = _field(answer, "summary")
    names = ("total_debt", "total_commitments", "grand_total", "monthly_cost", "interest_next_12m")
    return {n: Decimal(_field(summary, n)) for n in names}


def card_bills_toplines(answer) -> Figures | None:
    """The open bill and the one after it, summed over the cards."""
    current, following, due = Decimal(0), Decimal(0), []
    for card in _field(answer, "cards"):
        bills = sorted(_field(card, "bills"), key=lambda b: str(_field(b, "due_date")))
        for bill in bills:
            if _field(bill, "status") == "open":
                current += Decimal(_field(bill, "projected_total"))
                due.append(str(_field(bill, "due_date")))
                break
        for bill in bills:
            if _field(bill, "status") == "future":
                following += Decimal(_field(bill, "projected_total"))
                break
    if not due:
        return None
    # A bill that closes starts another series: the next one is not "the same
    # figure" moved.
    return {PERIOD: max(due), "current_bills": current, "next_bills": following}


def budget_comparison_toplines(answer) -> Figures:
    """Budgets › this month: what was budgeted and what was spent in those."""
    budgeted = [r for r in answer if _field(r, "budget_amount") is not None]
    return {
        "budgeted": _sum(_field(r, "budget_amount") for r in budgeted),
        "spent": _sum(_field(r, "actual_amount") for r in budgeted),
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
        "variation_percent": get_settings().number_history_variation_percent,
        "records": records,
        "next_before": rows[-1].recorded_at if more and rows else None,
    }
