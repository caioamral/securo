"""The heavy views made faster give the same answers as before.

Each faster piece is checked against the way it was written before (kept
here) on many random inputs, and the reads kept for a session
(``app.core.session_memo``) are checked to be forgotten when something is
written.
"""

from __future__ import annotations

import random
import statistics
import uuid
from datetime import date, timedelta
from decimal import Decimal
from difflib import SequenceMatcher
from types import SimpleNamespace
from typing import Any, cast

import pytest

from sqlalchemy import and_, func, select

from app.core import session_memo
from app.core.app_clock import app_today
from app.models.budget import Budget
from app.models.fx_rate import FxRate
from app.services import budget_service, fx_rate_service
from app.services.card_recurring_service import (
    PLATFORM_BRANDS,
    SIMILAR_BRANDS_MIN_LENGTH,
    SIMILAR_BRANDS_RATIO,
    _merge_similar_brands,
    refund_pairs,
)
from app.services.credit_card_service import compute_effective_date
from app.services.recurring_detector_service import BAND_TOLERANCE, amount_bands
from app.services.viewer_currency import viewer_currency

# ---------------------------------------------------------------- before


def _old_can_merge(a: str, b: str) -> bool:
    if min(len(a), len(b)) < SIMILAR_BRANDS_MIN_LENGTH:
        return False
    if a in PLATFORM_BRANDS or b in PLATFORM_BRANDS or a.startswith("google") or b.startswith("google"):
        return False
    return SequenceMatcher(None, a, b).ratio() >= SIMILAR_BRANDS_RATIO


def _old_merge_similar_brands(by_brand):
    merged = {}
    for brand, rows in sorted(by_brand.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        target = next((kept for kept in merged if _old_can_merge(kept, brand)), None)
        merged.setdefault(target or brand, []).extend(rows)
    return merged


def _old_refund_pairs(txs):
    credits = [t for t in txs if t.type == "credit"]
    pairs = {}
    for tx in sorted((t for t in txs if t.type == "debit"), key=lambda t: t.date):
        undone = next(
            (
                c
                for c in credits
                if c.account_id == tx.account_id and c.amount == tx.amount and -3 <= (c.date - tx.date).days <= 10
            ),
            None,
        )
        if undone is not None:
            credits.remove(undone)
            pairs[tx.id] = undone.id
    return pairs


def _old_amount_bands(items, amount=lambda x: x):
    bands = []
    for item in sorted(items, key=amount):
        value = amount(item)
        for band in bands:
            median = statistics.median([amount(x) for x in band])
            if abs(value - median) <= median * BAND_TOLERANCE:
                band.append(item)
                break
        else:
            bands.append([item])
    return bands


async def _old_resolved_budgets(session, workspace_id, month_start):
    budget_map = {}
    max_month = (
        select(Budget.category_id, func.max(Budget.month).label("max_month"))
        .where(Budget.workspace_id == workspace_id, Budget.is_recurring == True, Budget.month <= month_start)  # noqa: E712
        .group_by(Budget.category_id)
        .subquery()
    )
    recurring = await session.execute(
        select(Budget)
        .join(max_month, and_(Budget.category_id == max_month.c.category_id, Budget.month == max_month.c.max_month))
        .where(Budget.workspace_id == workspace_id, Budget.is_recurring == True)  # noqa: E712
    )
    for b in recurring.scalars().all():
        budget_map[str(b.category_id)] = b
    overrides = await session.execute(
        select(Budget).where(
            Budget.workspace_id == workspace_id, Budget.is_recurring == False, Budget.month == month_start  # noqa: E712
        )
    )
    for b in overrides.scalars().all():
        budget_map[str(b.category_id)] = b
    return budget_map


# ---------------------------------------------------------------- pure pieces

WORDS = ["padaria", "central", "centrl", "mercado", "posto", "shell", "farmacia", "drogasil", "uber",
         "netflix", "spotify", "google", "amazon", "ifood", "rappi", "academia", "smart", "fit", "cafe"]


def _brand(rng: random.Random) -> str:
    name = " ".join(rng.choice(WORDS) for _ in range(rng.randint(1, 3)))
    if rng.random() < 0.3 and len(name) > 3:
        i = rng.randrange(len(name))
        name = name[:i] + name[i + 1:]  # a typo
    return name


def test_merging_brands_gives_the_same_brands_as_before():
    rng = random.Random(7)
    for _ in range(300):
        by_brand: Any = {_brand(rng): [object()] * rng.randint(1, 6) for _ in range(rng.randint(1, 40))}
        new = _merge_similar_brands(by_brand)
        old = _old_merge_similar_brands(by_brand)
        assert list(new) == list(old)
        assert all(new[k] == old[k] for k in old)


def test_pairing_refunds_that_name_nobody_gives_the_same_pairs_as_before():
    rng = random.Random(11)
    cards = [uuid.uuid4() for _ in range(3)]
    for _ in range(300):
        txs = [
            SimpleNamespace(
                id=uuid.uuid4(),
                type=rng.choice(["debit", "debit", "credit"]),
                account_id=rng.choice(cards),
                amount=Decimal(rng.choice([10, 20, 98, 150])),
                date=date(2026, 1, 1) + timedelta(days=rng.randint(0, 60)),
                description=rng.choice(["Refund", ""]),
            )
            for _ in range(rng.randint(0, 40))
        ]
        assert refund_pairs(cast(Any, txs)) == _old_refund_pairs(txs)


def test_amount_bands_give_the_same_bands_as_before():
    rng = random.Random(13)
    for _ in range(500):
        values = [Decimal(rng.randint(100, 20000)) / 100 for _ in range(rng.randint(0, 30))]
        assert amount_bands(values) == _old_amount_bands(values)


def test_a_bill_date_kept_is_the_one_worked_out():
    for close in (1, 5, 28, 31):
        for due in (1, 10, 31):
            for d in range(0, 400, 3):
                day = date(2025, 12, 1) + timedelta(days=d)
                first = compute_effective_date(day, close, due)
                assert compute_effective_date.__wrapped__(day, close, due) == first == compute_effective_date(day, close, due)


# ---------------------------------------------------------------- kept reads


@pytest.mark.asyncio
async def test_resolved_budgets_are_the_same_as_before(session, test_user, test_workspace, test_categories):
    rng = random.Random(17)
    months = [date(2026, m, 1) for m in range(1, 13)]
    for category in test_categories:
        for month in rng.sample(months, 4):
            session.add(Budget(user_id=test_user.id, workspace_id=test_workspace.id, category_id=category.id,
                               amount=Decimal(rng.randint(1, 900)), month=month, is_recurring=True))
        for month in rng.sample(months, 2):
            session.add(Budget(user_id=test_user.id, workspace_id=test_workspace.id, category_id=category.id,
                               amount=Decimal(rng.randint(1, 900)), month=month, is_recurring=False))
    await session.commit()

    for month in [date(2025, 12, 1), *months, date(2027, 1, 1)]:
        new = await budget_service.resolved_budgets(session, test_workspace.id, month)
        old = await _old_resolved_budgets(session, test_workspace.id, month)
        assert {k: b.id for k, b in new.items()} == {k: b.id for k, b in old.items()}


@pytest.mark.asyncio
async def test_a_budget_added_in_the_session_is_seen_at_once(session, test_user, test_workspace, test_categories):
    month = date(2026, 3, 1)
    assert await budget_service.resolved_budgets(session, test_workspace.id, month) == {}

    session.add(Budget(user_id=test_user.id, workspace_id=test_workspace.id, category_id=test_categories[0].id,
                       amount=Decimal("50"), month=month, is_recurring=False))

    found = await budget_service.resolved_budgets(session, test_workspace.id, month)
    assert list(found) == [str(test_categories[0].id)]


@pytest.mark.asyncio
async def test_fx_rates_read_once_give_the_same_rates_as_each_query(session):
    rng = random.Random(19)
    start = date(2026, 1, 1)
    for d in sorted(rng.sample(range(0, 200), 40)):
        session.add(FxRate(base_currency="USD", quote_currency="BRL", date=start + timedelta(days=d),
                           rate=Decimal(rng.randint(480, 620)) / 100, source="test"))
    await session.commit()

    stand_in: Any = SimpleNamespace(scalar=session.scalar)  # no memo: one query each, as before
    for d in range(-10, 220, 3):
        day = start + timedelta(days=d)
        for read in (fx_rate_service._get_exact_date_rate, fx_rate_service._get_closest_rate):
            assert await read(session, "BRL", day) == await read(stand_in, "BRL", day)
        # A currency with no rate at all, from memory and from the database.
        assert await fx_rate_service._get_closest_rate(session, "EUR", day) is None


@pytest.mark.asyncio
async def test_a_rate_stored_after_a_read_is_seen(session):
    day = date(2026, 5, 4)
    assert await fx_rate_service._get_exact_date_rate(session, "BRL", day) is None

    session.add(FxRate(base_currency="USD", quote_currency="BRL", date=day, rate=Decimal("5.1"), source="test"))
    await session.commit()

    assert await fx_rate_service._get_exact_date_rate(session, "BRL", day) == Decimal("5.1")


@pytest.mark.asyncio
async def test_the_viewer_currency_question_is_asked_again_after_a_change(session, test_user):
    assert (await viewer_currency(session, "XYZ")).has_foreign_owners is True
    assert (await viewer_currency(session, "XYZ")).has_foreign_owners is True  # from the memo

    test_user.preferences = {**(test_user.preferences or {}), "currency_display": "XYZ"}
    await session.commit()

    assert (await viewer_currency(session, "XYZ")).has_foreign_owners is False


@pytest.mark.asyncio
async def test_a_session_memo_is_forgotten_on_flush_and_skipped_with_pending_changes(session, test_user):
    memo = session_memo.memo(session, "test")
    assert memo is not None
    memo["x"] = 1
    assert session_memo.memo(session, "test") == {"x": 1}

    test_user.pending_email = "changed@example.com"
    assert session_memo.memo(session, "test") is None  # a change not yet flushed

    await session.flush()
    assert session_memo.memo(session, "test") == {}
    assert session_memo.memo(SimpleNamespace(), "test") is None  # a stand-in session


# ---------------------------------------------------------------- one read per request (ADR 0194)


def _count_statements(session):
    seen: list[str] = []
    from sqlalchemy import event

    def before(conn, cursor, statement, *_args):
        seen.append(statement)

    event.listen(session.bind.sync_engine, "before_cursor_execute", before)
    return seen, lambda: event.remove(session.bind.sync_engine, "before_cursor_execute", before)


@pytest.mark.asyncio
async def test_the_accounts_currency_is_read_once_for_many_rows(session, test_account):
    from app.services.recurring_detector_service import _account_currency

    session.expunge_all()
    seen, stop = _count_statements(session)
    try:
        for _ in range(30):
            assert await _account_currency(session, test_account.id) == "BRL"
            session.expunge_all()  # the identity map lets go of the account between asks
    finally:
        stop()
    assert len([s for s in seen if "FROM accounts" in s]) == 1


@pytest.mark.asyncio
async def test_a_changed_account_currency_is_seen_after_a_write(session, test_account):
    from app.services.recurring_detector_service import _account_currency

    assert await _account_currency(session, test_account.id) == "BRL"
    test_account.currency = "USD"
    await session.commit()
    assert await _account_currency(session, test_account.id) == "USD"


@pytest.mark.asyncio
async def test_the_separate_direction_categories_are_read_once_and_follow_a_write(
    session, test_workspace, test_categories
):
    seen, stop = _count_statements(session)
    try:
        for _ in range(10):
            assert await budget_service.separate_direction_ids(session, test_workspace.id) == frozenset()
    finally:
        stop()
    assert len([s for s in seen if "FROM categories" in s]) == 1

    test_categories[0].separate_directions = True
    await session.commit()
    assert await budget_service.separate_direction_ids(session, test_workspace.id) == frozenset({test_categories[0].id})


# ---------------------------------------------------------------- the dashboard's "what is coming" card


@pytest.mark.asyncio
async def test_the_upcoming_card_adds_one_query_to_the_plan_and_stays_flat_as_flows_grow(session):
    """The card reads the cash plan and names the categories of the few lines
    it shows in one query: its statements are the plan's plus one, whether the
    month holds two flows or fifteen."""
    from app.models.category import Category
    from app.models.recurring_transaction import RecurringTransaction
    from app.services import cash_plan_service, upcoming_service
    from tests.test_cash_plan import _workspace

    today = date(2026, 11, 5)
    user_id, ws, checking, _, _ = await _workspace(session)
    category = Category(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Casa", icon="home", color="#000000")
    session.add(category)

    def flow(n: int) -> RecurringTransaction:
        return RecurringTransaction(
            id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=checking.id,
            description=f"Conta {n}", amount=Decimal("10.00") + n, currency="BRL", type="debit",
            frequency="monthly", day_of_month=10 + n % 15, start_date=date(2026, 1, 1),
            next_occurrence=date(2026, 11, 10 + n % 15), is_active=True, category_id=category.id,
        )

    async def statements(fn) -> int:
        session.expunge_all()
        seen, stop = _count_statements(session)
        try:
            await fn()
        finally:
            stop()
        return len(seen)

    async def plan():
        await cash_plan_service._build_cash_plan(session, ws.id, 2, today, False)

    async def card():
        await upcoming_service.get_upcoming(session, ws.id, today=today)

    session.add_all([flow(1), flow(2)])
    await session.commit()
    few_plan, few_card = await statements(plan), await statements(card)
    session.add_all([flow(n) for n in range(3, 16)])
    await session.commit()
    many_plan, many_card = await statements(plan), await statements(card)

    assert few_card == few_plan + 1
    assert many_card == many_plan + 1
    assert many_plan == few_plan


@pytest.mark.asyncio
async def test_the_month_comparison_is_lighter_than_two_summaries_and_flat_as_rows_grow(session, test_user, test_workspace):
    """The "up to day N" card runs only the income/expense sums of two periods:
    fewer statements than the two month summaries it replaces, and the same
    number whether the month holds three rows or sixty."""
    from app.services.dashboard_service import get_month_compare, get_summary
    from tests.test_dashboard_service import _add_txn, _make_account

    account = await _make_account(session, test_user.id, "Compare")
    today = app_today()
    previous = (today.replace(day=1) - timedelta(days=1)).replace(day=1)

    async def statements(fn) -> int:
        session.expunge_all()
        seen, stop = _count_statements(session)
        try:
            await fn()
        finally:
            stop()
        return len(seen)

    async def compare():
        await get_month_compare(session, test_workspace.id, test_user.id)

    async def summaries():
        await get_summary(session, test_workspace.id, test_user.id, today.replace(day=1))
        await get_summary(session, test_workspace.id, test_user.id, previous)

    for n in range(3):
        await _add_txn(session, test_user.id, account.id, 10 + n, "debit", today.replace(day=1))
    few = await statements(compare)
    for n in range(60):
        await _add_txn(session, test_user.id, account.id, 5 + n, "debit" if n % 2 else "credit", previous)
    many = await statements(compare)

    assert many == few
    assert many < await statements(summaries)


@pytest.mark.asyncio
async def test_the_category_averages_stay_flat_as_months_and_rows_grow(session, test_user, test_workspace):
    """Six closed months of spending are summed in SQL: the statements are the
    same for three rows in one month as for sixty across all of them."""
    from app.services.budget_service import get_category_averages
    from tests.test_dashboard_service import _add_txn, _make_account, _make_category

    account = await _make_account(session, test_user.id, "Average")
    category = await _make_category(session, test_user.id, "Mercado")
    month = app_today().replace(day=1)

    async def statements() -> int:
        session.expunge_all()
        seen, stop = _count_statements(session)
        try:
            await get_category_averages(session, test_workspace.id, test_user.id)
        finally:
            stop()
        return len(seen)

    last = month - timedelta(days=1)
    for n in range(3):
        await _add_txn(session, test_user.id, account.id, 10 + n, "debit", last, category_id=category.id)
    few = await statements()
    for n in range(60):
        await _add_txn(
            session, test_user.id, account.id, 5 + n, "debit",
            month - timedelta(days=1 + n * 3), category_id=category.id,
        )
    assert await statements() == few


@pytest.mark.asyncio
async def test_the_money_map_and_a_node_opened_stay_flat_as_rows_grow(session):
    """ADR 0223: the map reads its month in the same number of statements
    whatever its rows and categories, and so does a node opened from it."""
    from app.models.group import Group, GroupMember
    from app.models.transaction_split import TransactionSplit
    from app.services.money_map_service import build_money_map, node_transactions
    from tests.test_card_recurring import _tx
    from tests.test_cash_plan import _category, _workspace

    user_id, ws, checking, _, card = await _workspace(session)
    today = date(2026, 11, 20)
    group = Group(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="People")
    session.add(group)
    await session.flush()
    ana = GroupMember(id=uuid.uuid4(), group_id=group.id, workspace_id=ws.id, name="Ana")
    session.add(ana)
    await session.flush()

    async def add(rows: int) -> None:
        for n in range(rows):
            spent, invested = _category(user_id, ws, f"Spent {rows}-{n}"), _category(user_id, ws, f"In {rows}-{n}")
            invested.treat_as_transfer = invested.counts_as_saved = True
            session.add_all([spent, invested])
            for account, category in ((checking, spent), (card, spent), (checking, None), (checking, invested)):
                row = _tx(
                    user_id, ws, account, f"ROW {n}", str(10 + n), date(2026, 11, 1 + n % 19),
                    category_id=category.id if category else None,
                )
                session.add(row)
                if category is spent:
                    await session.flush()
                    session.add(TransactionSplit(
                        id=uuid.uuid4(), transaction_id=row.id, workspace_id=ws.id, group_member_id=ana.id,
                        share_amount=Decimal("5.00"),
                    ))
        await session.commit()

    workspace_id = ws.id

    async def statements() -> int:
        session.expunge_all()
        seen, stop = _count_statements(session)
        try:
            start = date(2026, 11, 1)
            report = await build_money_map(session, workspace_id, start, today, reference_date=today)
            await node_transactions(session, workspace_id, start, today, "expenses", reference_date=today)
            await build_money_map(session, workspace_id, start, today, reference_date=today, group_by="nature")
            # To the end of the month, with the cash plan behind it (ADR 0228).
            await build_money_map(session, workspace_id, start, today, reference_date=today, forecast=True)
            # And with the people in it (ADR 0230).
            people = await build_money_map(
                session, workspace_id, start, today, reference_date=today, forecast=True, scope="all"
            )
            await node_transactions(session, workspace_id, start, today, "advanced", reference_date=today, scope="all")
        finally:
            stop()
        assert report.nodes and people.advanced > 0
        return len(seen)

    await add(19)  # every day of the month so far, so both reads see the same bills
    few = await statements()
    await add(60)
    assert await statements() == few
