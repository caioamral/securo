"""Budgeted against actual, month by month, split between the accounts and
the cards (ADR 0081).

The budget says how much of each category is paid on a card
(``Budget.card_amount``); what was done is read from the transactions: from
the accounts by their date, and from the cards by the purchase date, so a
card purchase counts in the month it was made, not when its bill is paid.
Card bill payments and moves between accounts are neither.
"""
import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.models.category import Category
from app.models.category_group import CategoryGroup
from app.models.transaction import Transaction
from app.models.workspace import Workspace
from app.models.recurring_transaction import RecurringTransaction
from app.schemas.forecast import (
    BudgetDetailExpected,
    BudgetDetailGuess,
    BudgetDetailMonth,
    BudgetDetailTransaction,
    BudgetPaymentMix,
    BudgetReportCategoryDetail,
    BudgetReportLine,
    BudgetReportMonth,
    BudgetReportResponse,
    FlowDirectionEnum,
    ProjectionKindEnum,
)
from app.services import account_service, budget_service, recurring_detector_service
from app.services.recurring_transaction_service import get_occurrences_in_range
from app.services.text_similarity import token_overlap
from app.services.cash_plan_service import (
    _habitual,
    _is_bill_payment,
    budget_by_month,
    budget_history,
)
from app.services.cashflow_forecast_service import _LIQUID_ACCOUNT_TYPES
from app.services.loan_schedule import add_months

ZERO = Decimal("0")
# Months before the one opened, to tell a usual month from an odd one.
DETAIL_HISTORY_MONTHS = 6
# How far a transaction may be from an expected recurring one and still be
# guessed to have paid it: in amount, as a share of it, and in days.
GUESS_AMOUNT_SHARE = Decimal("0.05")
GUESS_DAYS = 10
CENT = Decimal("0.01")
# How a category is usually paid: the last 90 days, as the cash plan's averages.
MIX_WINDOW_DAYS = 90


def _period(tx: Transaction) -> date:
    """The date a transaction counts on in the report: the one the user set
    for its reporting period, else its own date (the purchase date on a card,
    not the bill)."""
    return tx.reporting_date_override or tx.date


def _period_col():
    return func.coalesce(Transaction.reporting_date_override, Transaction.date)


async def _done(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    currency: str,
    liquid_ids: set[uuid.UUID],
    card_ids: set[uuid.UUID],
    start: date,
    end: date,
    unconverted: set[str],
    category_id: Optional[uuid.UUID] = None,
    statuses: tuple[str, ...] = ("posted",),
) -> list[tuple[Transaction, Decimal, bool]]:
    """What was done between ``start`` and ``end``: each transaction that
    counts, signed (in minus out) in ``currency``, and whether it was on a
    card. Card bill payments are left out, and so is what has no rate. A
    transaction counts on its reporting period (see :func:`_period`).
    ``statuses`` widens it to pending rows, for what is still to come."""
    if not (liquid_ids or card_ids) or start > end:
        return []
    reportable = recurring_detector_service.pnl_transaction_amounts(workspace_id)
    query = (
        select(Transaction, reportable.c.amount)
        .join(reportable, reportable.c.transaction_id == Transaction.id)
        .where(
            Transaction.workspace_id == workspace_id,
            Transaction.account_id.in_(liquid_ids | card_ids),
            Transaction.source != "opening_balance",
            Transaction.status.in_(statuses),
            Transaction.category_id.isnot(None),
            _period_col() >= start,
            _period_col() <= end,
        )
        .order_by(_period_col(), Transaction.date, Transaction.created_at)
    )
    if category_id is not None:
        query = query.where(Transaction.category_id == category_id)
    out: list[tuple[Transaction, Decimal, bool]] = []
    for tx, amount in (await session.execute(query)).all():
        if _is_bill_payment(tx.payee or tx.description):
            continue
        value = await recurring_detector_service.amount_in_currency(session, tx, currency, Decimal(str(amount)))
        if value is None:
            unconverted.add(tx.currency)
            continue
        out.append((tx, value if tx.type == "credit" else -value, tx.account_id in card_ids))
    return out


# The pace of the month under way (ADR 0084): what a spending category is
# likely to close the month at, from its habit over the last 90 days.
PACE_WINDOW_DAYS = 90
# Fewer purchases than this in the window is not a pace to follow: a bill paid
# once a month, or a purchase now and then. Its projection is what is known.
PACE_MIN_PURCHASES = 6


def _month_last(first: date) -> date:
    return add_months(first, 1) - timedelta(days=1)


async def _pace(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    currency: str,
    liquid_ids: set[uuid.UUID],
    card_ids: set[uuid.UUID],
    today: date,
    unconverted: set[str],
) -> tuple[dict[uuid.UUID, Decimal], dict[uuid.UUID, Decimal]]:
    """Two readings of each spending category for the rest of this month.

    The daily habit: what it spent a day over the last ``PACE_WINDOW_DAYS``,
    for a category bought often (``PACE_MIN_PURCHASES``) and on a habit
    (``_habitual``, as the cash plan tells a habit from a one-off). Installments
    and rows of a recurring transaction are left out: what is left to come of
    them is known, not guessed.

    What is known to come: the category's pending rows of the month, its
    posted rows dated after today, and the occurrences of its recurring
    transactions due after today that no row of the month answers yet.
    """
    first = today.replace(day=1)
    last = _month_last(first)

    spent_on: dict[uuid.UUID, list[tuple[date, Decimal]]] = defaultdict(list)
    window = await _done(
        session, workspace_id, currency, liquid_ids, card_ids,
        today - timedelta(days=PACE_WINDOW_DAYS), today - timedelta(days=1), unconverted,
    )
    for tx, signed, _ in window:
        if signed >= 0 or tx.recurring_transaction_id is not None or tx.total_installments or tx.installment_number:
            continue
        assert tx.category_id is not None  # the query reads categorized rows only
        spent_on[tx.category_id].append((_period(tx), -signed))
    daily: dict[uuid.UUID, Decimal] = {}
    for category_id, on in spent_on.items():
        if len(on) >= PACE_MIN_PURCHASES and _habitual(on, today):
            daily[category_id] = (sum((v for _, v in on), ZERO) / PACE_WINDOW_DAYS).quantize(CENT)

    known: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
    linked: dict[uuid.UUID, int] = defaultdict(int)
    month_rows = await _done(
        session, workspace_id, currency, liquid_ids, card_ids, first, last, unconverted,
        statuses=("posted", "pending"),
    )
    for tx, signed, _ in month_rows:
        if tx.recurring_transaction_id is not None:
            linked[tx.recurring_transaction_id] += 1
        if tx.status == "pending" or _period(tx) > today:
            assert tx.category_id is not None
            known[tx.category_id] -= signed

    recurring = (
        await session.execute(
            select(RecurringTransaction).where(
                RecurringTransaction.workspace_id == workspace_id,
                RecurringTransaction.is_active.is_(True),
                RecurringTransaction.category_id.isnot(None),
                RecurringTransaction.type == "debit",
            )
        )
    ).scalars()
    for rec in recurring:
        assert rec.category_id is not None
        dates = get_occurrences_in_range(
            rec.start_date, rec.frequency, rec.end_date, first, add_months(first, 1),
            intended_day=rec.day_of_month, weekend_adjustment=rec.weekend_adjustment or "none",
        )
        dates = [d for d in dates if d <= last]
        unmet = max(len(dates) - linked.get(rec.id, 0), 0)
        ahead = min(unmet, len([d for d in dates if d > today]))
        if not ahead:
            continue
        amount = await budget_service.amount_in_currency(session, Decimal(str(rec.amount)), rec.currency, currency, first)
        known[rec.category_id] += abs(amount) * ahead

    return daily, {c: v.quantize(CENT) for c, v in known.items() if v > 0}


def _project(line: BudgetReportLine, daily: Optional[Decimal], known: Decimal, days_left: int) -> None:
    """Fill the line's projection for the month under way (ADR 0084)."""
    pace = daily * days_left if daily else ZERO
    line.scheduled = known
    line.daily_typical = daily
    line.projected = (line.actual + known + pace).quantize(CENT)
    line.projection_kind = (
        ProjectionKindEnum.PACE if daily else ProjectionKindEnum.SCHEDULED if known > 0 else ProjectionKindEnum.NONE
    )
    if line.planned is not None and daily and days_left > 0:
        room = line.planned - line.actual - known
        line.daily_allowance = max(room / days_left, ZERO).quantize(CENT)


async def build_budget_report(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    month: Optional[date] = None,
    months: int = 1,
    reference_date: Optional[date] = None,
) -> BudgetReportResponse:
    today = reference_date or app_today()
    last = (month or today).replace(day=1)
    month_keys = [add_months(last, -n) for n in range(months - 1, -1, -1)]
    workspace = await session.get(Workspace, workspace_id)
    currency = workspace.default_currency if workspace else get_settings().default_currency

    accounts = await account_service.get_accounts(session, workspace_id)
    liquid_ids = {a["id"] for a in accounts if a["type"] in _LIQUID_ACCOUNT_TYPES}
    card_ids = {a["id"] for a in accounts if a["type"] == "credit_card"}
    unconverted: set[str] = set()

    planned, planned_card = await budget_by_month(session, workspace_id, currency, month_keys)
    names, income_cats, _ = await budget_history(
        session, workspace_id, currency, today, today.replace(day=1), liquid_ids | card_ids, liquid_ids, unconverted
    )
    groups = {
        c_id: g_name
        for c_id, g_name in (
            await session.execute(
                select(Category.id, CategoryGroup.name)
                .outerjoin(CategoryGroup, Category.group_id == CategoryGroup.id)
                .where(Category.workspace_id == workspace_id)
            )
        ).all()
    }

    # Signed (in minus out) per month, category and side.
    done: dict[tuple[date, uuid.UUID, bool], Decimal] = defaultdict(Decimal)
    mix: dict[tuple[uuid.UUID, bool], Decimal] = defaultdict(Decimal)
    mix_from = today - timedelta(days=MIX_WINDOW_DAYS)
    start = min(month_keys[0], mix_from)
    for tx, signed, on_card in await _done(
        session, workspace_id, currency, liquid_ids, card_ids, start, today, unconverted
    ):
        m = _period(tx).replace(day=1)
        category_id = tx.category_id
        assert category_id is not None  # the query reads categorized rows only
        if month_keys[0] <= m <= month_keys[-1]:
            done[(m, category_id, on_card)] += signed
        if mix_from < _period(tx):
            mix[(category_id, on_card)] += signed

    month_list: list[BudgetReportMonth] = []
    for m in month_keys:
        budget = planned.get(m, {})
        card_part = planned_card.get(m, {})
        moved = {c for (mm, c, _) in done if mm == m}
        lines: list[BudgetReportLine] = []
        for category_id in set(budget) | moved:
            income = category_id in income_cats
            sign = 1 if income else -1
            accounts_done = done.get((m, category_id, False), ZERO) * sign
            card_done = done.get((m, category_id, True), ZERO) * sign
            has_budget = category_id in budget
            if not has_budget and accounts_done + card_done <= 0:
                continue  # a refund with no budget, or nothing at all
            lines.append(
                BudgetReportLine(
                    category_id=category_id,
                    category_name=names.get(category_id, ""),
                    group_name=groups.get(category_id),
                    direction=FlowDirectionEnum.INFLOW if income else FlowDirectionEnum.OUTFLOW,
                    planned=budget[category_id].quantize(CENT) if has_budget else None,
                    card_planned=(card_part.get(category_id, ZERO) if not income else ZERO).quantize(CENT),
                    actual_accounts=accounts_done.quantize(CENT),
                    actual_card=card_done.quantize(CENT),
                    actual=(accounts_done + card_done).quantize(CENT),
                )
            )
        partial = m == today.replace(day=1)
        days_left = (_month_last(m) - today).days if partial else None
        if partial:
            assert days_left is not None
            daily, known = await _pace(session, workspace_id, currency, liquid_ids, card_ids, today, unconverted)
            for line in lines:
                if line.direction == FlowDirectionEnum.OUTFLOW:
                    _project(line, daily.get(line.category_id), known.get(line.category_id, ZERO), days_left)
        lines.sort(key=lambda line: (line.planned is None, -(line.planned or line.actual), line.category_name))
        inflow = [line for line in lines if line.direction == FlowDirectionEnum.INFLOW]
        outflow = [line for line in lines if line.direction == FlowDirectionEnum.OUTFLOW]
        month_list.append(
            BudgetReportMonth(
                month=m,
                partial=partial,
                days_left=days_left,
                days_in_month=_month_last(m).day,
                projected_outflow=(
                    sum((line.projected or ZERO for line in outflow if line.planned is not None), ZERO)
                    if partial
                    else None
                ),
                planned_inflow=sum((line.planned or ZERO for line in inflow), ZERO),
                planned_outflow=sum((line.planned or ZERO for line in outflow), ZERO),
                actual_inflow=sum((line.actual for line in inflow if line.planned is not None), ZERO),
                actual_outflow=sum((line.actual for line in outflow if line.planned is not None), ZERO),
                unbudgeted_outflow=sum((line.actual for line in outflow if line.planned is None), ZERO),
                lines=lines,
            )
        )

    payment_mix: list[BudgetPaymentMix] = []
    for category_id in {c for c, _ in mix}:
        if category_id in income_cats:
            continue
        accounts_out = max(-mix.get((category_id, False), ZERO), ZERO)
        card_out = max(-mix.get((category_id, True), ZERO), ZERO)
        total = accounts_out + card_out
        if total <= 0:
            continue
        per_month = Decimal(MIX_WINDOW_DAYS) / Decimal(30)
        payment_mix.append(
            BudgetPaymentMix(
                category_id=category_id,
                card_share=(card_out / total).quantize(CENT),
                accounts_monthly=(accounts_out / per_month).quantize(CENT),
                card_monthly=(card_out / per_month).quantize(CENT),
            )
        )

    return BudgetReportResponse(
        workspace_id=workspace_id, currency=currency, today=today, months=month_list, payment_mix=payment_mix
    )


class CategoryNotFound(LookupError):
    pass


async def build_category_detail(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    category_id: uuid.UUID,
    month: Optional[date] = None,
    reference_date: Optional[date] = None,
) -> BudgetReportCategoryDetail:
    """One category in one month of the report, opened to explain the gap
    between budget and actual: where the budget came from, the recurring
    transactions it expected and whether they came, every transaction that
    made up what was done, and the same category in the months before."""
    category = (
        await session.execute(
            select(Category).where(Category.id == category_id, Category.workspace_id == workspace_id)
        )
    ).scalar_one_or_none()
    if category is None:
        raise CategoryNotFound(category_id)

    today = reference_date or app_today()
    first = (month or today).replace(day=1)
    following = add_months(first, 1)
    report = await build_budget_report(
        session, workspace_id, month=first, months=DETAIL_HISTORY_MONTHS + 1, reference_date=today
    )
    currency = report.currency
    by_month = {
        m.month: next((line for line in m.lines if line.category_id == category_id), None) for m in report.months
    }
    line = by_month[first]
    known = line or next((x for x in by_month.values() if x is not None), None)
    if known is not None:
        income = known.direction == FlowDirectionEnum.INFLOW
    else:
        accounts = await account_service.get_accounts(session, workspace_id)
        ids = {a["id"] for a in accounts if a["type"] in _LIQUID_ACCOUNT_TYPES or a["type"] == "credit_card"}
        _, income_cats, _ = await budget_history(
            session, workspace_id, currency, today, today.replace(day=1), ids, ids, set()
        )
        income = category_id in income_cats
    sign = Decimal(1) if income else Decimal(-1)

    budget_row = (await budget_service.resolved_budgets(session, workspace_id, first)).get(str(category_id))
    budget_kind = None
    budget_since = None
    if line is not None and line.planned is not None and budget_row is not None:
        budget_kind = "recurring" if budget_row.is_recurring else "month"
        budget_since = budget_row.month if budget_row.is_recurring else None

    accounts = await account_service.get_accounts(session, workspace_id)
    names = {a["id"]: a["name"] for a in accounts}
    liquid_ids = {a["id"] for a in accounts if a["type"] in _LIQUID_ACCOUNT_TYPES}
    card_ids = {a["id"] for a in accounts if a["type"] == "credit_card"}
    end = min(following - timedelta(days=1), today)
    done = await _done(session, workspace_id, currency, liquid_ids, card_ids, first, end, set(), category_id)
    transactions = [
        BudgetDetailTransaction(
            id=tx.id,
            date=tx.date,
            description=tx.description,
            payee=tx.payee,
            account_id=tx.account_id,
            account_name=names.get(tx.account_id, ""),
            on_card=on_card,
            amount=(signed * sign).quantize(CENT),
            original_amount=Decimal(str(tx.amount)),
            original_currency=tx.currency,
            recurring_transaction_id=tx.recurring_transaction_id,
            installment_number=tx.installment_number,
            total_installments=tx.total_installments,
            bill_date=(tx.effective_bill_date or tx.effective_date) if on_card else None,
            reporting_date=tx.reporting_date_override,
        )
        for tx, signed, on_card in done
    ]

    linked: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for item in transactions:
        if item.recurring_transaction_id is not None:
            linked[item.recurring_transaction_id].append(item.id)
    expected: list[BudgetDetailExpected] = []
    recurring = (
        await session.execute(
            select(RecurringTransaction).where(
                RecurringTransaction.workspace_id == workspace_id,
                RecurringTransaction.category_id == category_id,
                RecurringTransaction.is_active.is_(True),
            )
        )
    ).scalars()
    for rec in recurring:
        dates = get_occurrences_in_range(
            rec.start_date,
            rec.frequency,
            rec.end_date,
            first,
            following,
            intended_day=rec.day_of_month,
            weekend_adjustment=rec.weekend_adjustment or "none",
        )
        if not dates:
            continue
        amount = await budget_service.amount_in_currency(
            session, Decimal(str(rec.amount)), rec.currency, currency, first
        )
        tx_ids = linked.get(rec.id, [])
        for n, due in enumerate(dates):
            # The n-th occurrence is met by the n-th transaction linked to
            # it; any more linked that month go with the last one.
            met = tx_ids[n:] if n == len(dates) - 1 else tx_ids[n : n + 1]
            if met:
                status = "done"
            elif due < today:
                status = "late"
            else:
                status = "upcoming"
            expected.append(
                BudgetDetailExpected(
                    recurring_id=rec.id,
                    description=rec.description,
                    date=due,
                    amount=abs(amount).quantize(CENT),
                    on_card=rec.account_id in card_ids,
                    status=status,
                    transaction_ids=met,
                )
            )
    expected.sort(key=lambda item: (item.date, item.description))
    pending = await _pending(
        session, workspace_id, currency, liquid_ids | card_ids, category_id, first, following, names, sign
    )
    _guess(expected, transactions, pending)

    history: list[BudgetDetailMonth] = []
    for m in sorted(by_month):
        past = by_month[m]
        if m < first:
            history.append(
                BudgetDetailMonth(month=m, planned=past.planned if past else None, actual=past.actual if past else ZERO)
            )

    return BudgetReportCategoryDetail(
        category_id=category_id,
        category_name=category.name,
        currency=currency,
        today=today,
        month=first,
        partial=first == today.replace(day=1),
        direction=FlowDirectionEnum.INFLOW if income else FlowDirectionEnum.OUTFLOW,
        planned=line.planned if line is not None else None,
        card_planned=line.card_planned if line is not None else ZERO,
        budget_kind=budget_kind,
        budget_since=budget_since,
        actual_accounts=line.actual_accounts if line is not None else ZERO,
        actual_card=line.actual_card if line is not None else ZERO,
        actual=line.actual if line is not None else ZERO,
        projected=line.projected if line is not None else None,
        scheduled=line.scheduled if line is not None else ZERO,
        daily_typical=line.daily_typical if line is not None else None,
        daily_allowance=line.daily_allowance if line is not None else None,
        projection_kind=line.projection_kind if line is not None else None,
        days_left=report.months[-1].days_left,
        expected=expected,
        transactions=transactions,
        history=history,
    )


async def _pending(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    currency: str,
    account_ids: set[uuid.UUID],
    category_id: uuid.UUID,
    first: date,
    following: date,
    names: dict[uuid.UUID, str],
    sign: Decimal,
) -> list[BudgetDetailGuess]:
    """The category's pending transactions that month, not yet linked to a
    recurring one: a bill already scheduled at the bank, which a guess can
    point to without counting it as done."""
    if not account_ids:
        return []
    rows = (
        await session.execute(
            select(Transaction).where(
                Transaction.workspace_id == workspace_id,
                Transaction.account_id.in_(account_ids),
                Transaction.category_id == category_id,
                Transaction.status == "pending",
                Transaction.recurring_transaction_id.is_(None),
                _period_col() >= first,
                _period_col() < following,
            )
        )
    ).scalars()
    out: list[BudgetDetailGuess] = []
    for tx in rows:
        value = await recurring_detector_service.amount_in_currency(session, tx, currency)
        if value is None:
            continue
        signed = value if tx.type == "credit" else -value
        out.append(
            BudgetDetailGuess(
                transaction_id=tx.id,
                date=tx.date,
                description=tx.description,
                account_name=names.get(tx.account_id, ""),
                amount=(signed * sign).quantize(CENT),
                pending=True,
            )
        )
    return out


def _guess(
    expected: list[BudgetDetailExpected],
    transactions: list[BudgetDetailTransaction],
    pending: list[BudgetDetailGuess],
) -> None:
    """Pair each expected occurrence that no transaction is linked to with
    the transaction that most likely paid it, so the gap can be read before
    anyone links them: a free transaction of the month whose amount is
    within GUESS_AMOUNT_SHARE of the expected one and whose date is within
    GUESS_DAYS of it. The closest amount wins, then the closest date, then
    the description most alike; each transaction pays one occurrence at most.
    A pending transaction makes the occurrence ``scheduled``, a posted one
    ``probable``."""
    candidates = [
        BudgetDetailGuess(
            transaction_id=tx.id,
            date=tx.date,
            description=tx.description,
            account_name=tx.account_name,
            amount=tx.amount,
            pending=False,
        )
        for tx in transactions
        if tx.recurring_transaction_id is None and tx.amount > 0
    ] + [p for p in pending if p.amount > 0]
    pairs = []
    for i, item in enumerate(expected):
        if item.status == "done" or item.amount <= 0:
            continue
        for j, candidate in enumerate(candidates):
            share = abs(candidate.amount - item.amount) / item.amount
            days = abs((candidate.date - item.date).days)
            if share > GUESS_AMOUNT_SHARE or days > GUESS_DAYS:
                continue
            alike = token_overlap(item.description, candidate.description)
            pairs.append((share, days, -alike, item.date, i, j))
    pairs.sort()
    taken_items: set[int] = set()
    taken_candidates: set[int] = set()
    for *_, i, j in pairs:
        if i in taken_items or j in taken_candidates:
            continue
        taken_items.add(i)
        taken_candidates.add(j)
        guess = candidates[j]
        expected[i].guess = guess
        expected[i].status = "scheduled" if guess.pending else "probable"
