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
from typing import Collection, NamedTuple, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import raiseload

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.core.view_cache import shared_result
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
    BudgetTypeSubtotal,
    FlowDirectionEnum,
)
from app.schemas.category import SPENDING_TYPES
from app.services._query_filters import (
    counts_as_done,
    counts_as_done_value,
    is_pending_card_purchase,
    without_payload,
)
from app.services import (
    account_service,
    budget_service,
    category_line_service,
    own_share_service,
    person_settlement_service,
    recurring_detector_service,
)
from app.services.recurring_transaction_service import get_occurrences_in_range
from app.services.text_similarity import token_overlap
from app.services.cash_plan_service import (
    _is_bill_payment,
    budget_by_month,
    investment_categories,
    moved as moved_rows,
    budget_history,
)
from app.services.card_recurring_service import refund_pairs, subscription_charges, subscription_name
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
# Closed months before the one shown that make a category's usual amount.
AVERAGE_MONTHS = 3
REFUND_PAD_DAYS = 15  # a refund can fall in the next month, or its charge in the last


def _period(tx: Transaction) -> date:
    """The date a transaction counts on in the report: the one the user set
    for its reporting period, else its own date (the purchase date on a card,
    not the bill)."""
    return tx.reporting_date_override or tx.date


def _period_col():
    return func.coalesce(Transaction.reporting_date_override, Transaction.date)


class _RefundCandidate(NamedTuple):
    """What ``refund_pairs`` reads of a transaction."""

    id: uuid.UUID
    account_id: uuid.UUID
    amount: Decimal
    type: str
    date: date
    description: str


async def _refunded_on_cards(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    card_ids: set[uuid.UUID],
    start: date,
    end: date,
    as_of: date,
) -> set[uuid.UUID]:
    """Card charges and the credits that undid them, as ids.

    A fee billed and reversed ("Tarifa Anuidade" and "Estorno Tarifa
    Anuidade") sits in two categories, the fee's and the refund's, so the
    fee would read as spent and the refund as a credit nobody budgeted. Both
    leave the report, whatever the credit's category.
    """
    if not card_ids:
        return set()
    pad = timedelta(days=REFUND_PAD_DAYS)
    # Matching a refund reads six columns of each row, so it reads only those
    # instead of loading the whole transaction (ADR 0169).
    rows = [
        _RefundCandidate(*row)
        for row in (
            await session.execute(
                select(
                    Transaction.id,
                    Transaction.account_id,
                    Transaction.amount,
                    Transaction.type,
                    Transaction.date,
                    Transaction.description,
                ).where(
                    Transaction.workspace_id == workspace_id,
                    Transaction.account_id.in_(card_ids),
                    Transaction.is_ignored.is_(False),
                    Transaction.source != "opening_balance",
                    counts_as_done(as_of),
                    _period_col() >= start - pad,
                    _period_col() <= end + pad,
                )
            )
        ).all()
    ]
    pairs = refund_pairs(rows)
    return set(pairs) | set(pairs.values())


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
    as_of: Optional[date] = None,
    scope: own_share_service.Scope = "mine",
) -> list[tuple[Transaction, Decimal, bool, uuid.UUID]]:
    """What was done in a category between ``start`` and ``end``: the parts of
    :func:`done_parts` that have one."""
    parts = await done_parts(
        session, workspace_id, currency, liquid_ids, card_ids, start, end, unconverted,
        category_id=category_id, as_of=as_of, scope=scope,
    )
    return [(tx, signed, on_card, part) for tx, signed, on_card, part in parts if part is not None]


async def done_parts(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    currency: str,
    liquid_ids: set[uuid.UUID],
    card_ids: set[uuid.UUID],
    start: date,
    end: date,
    unconverted: set[str],
    category_id: Optional[uuid.UUID] = None,
    as_of: Optional[date] = None,
    scope: own_share_service.Scope = "mine",
    uncategorized: bool = False,
    only: Optional[Collection[uuid.UUID]] = None,
) -> list[tuple[Transaction, Decimal, bool, Optional[uuid.UUID]]]:
    """What was done between ``start`` and ``end``: each part of a
    transaction that counts, signed (in minus out) in ``currency``, whether
    it was on a card, and its category. A row split across categories gives
    one entry per category, the same transaction each time. Card bill
    payments are left out, and so is what has no rate. A transaction counts
    on its reporting period (see :func:`_period`). It counts what
    :func:`counts_as_done` counts on ``as_of`` (today by default): posted
    rows, and card purchases already made that are still pending (ADR 0131).
    ``scope`` says whose part is read (ADR 0178): the person's own (the default),
    the others', or the whole row. ``uncategorized`` reads instead only the
    parts with no category, which the Money Map shows (ADR 0223), and
    ``only`` keeps to those transactions."""
    if not (liquid_ids or card_ids) or start > end or (only is not None and not only):
        return []
    as_of = as_of or app_today()
    reportable = recurring_detector_service.category_parts(workspace_id)
    query = (
        select(Transaction, reportable.c.amount, reportable.c.category_id)
        .options(without_payload(), raiseload(Transaction.category_lines))
        .join(reportable, reportable.c.transaction_id == Transaction.id)
        .where(
            Transaction.workspace_id == workspace_id,
            Transaction.account_id.in_(liquid_ids | card_ids),
            Transaction.source != "opening_balance",
            counts_as_done(as_of),
            reportable.c.category_id.is_(None) if uncategorized else reportable.c.category_id.isnot(None),
            _period_col() >= start,
            _period_col() <= end,
        )
        .order_by(_period_col(), Transaction.date, Transaction.created_at)
    )
    if category_id is not None:
        query = query.where(reportable.c.category_id == category_id)
    if only is not None:
        query = query.where(Transaction.id.in_(only))
    out: list[tuple[Transaction, Decimal, bool, Optional[uuid.UUID]]] = []
    undone = await _refunded_on_cards(session, workspace_id, card_ids, start, end, as_of)
    found = (await session.execute(query)).all()
    # Only the person's own part is consumed or earned (ADR 0173).
    mine = await own_share_service.my_share_fractions(
        session, {tx.id: tx for tx, _, _ in found}.values(), workspace_id
    )
    for tx, amount, part_category in found:
        if tx.id in undone:
            continue
        if _is_bill_payment(tx.payee or tx.description):
            continue
        share = own_share_service.scoped(Decimal(str(amount)), mine.get(tx.id, Decimal("1")), scope)
        if share == 0:
            continue  # nothing of it in this scope
        value = await recurring_detector_service.amount_in_currency(session, tx, currency, share)
        if value is None:
            unconverted.add(tx.currency)
            continue
        out.append((tx, value if tx.type == "credit" else -value, tx.account_id in card_ids, part_category))
    return out


async def separate_direction_categories(session: AsyncSession, workspace_id: uuid.UUID) -> set[uuid.UUID]:
    """The workspace's categories that show what came in and what went out
    apart (ADR 0107)."""
    return set(await budget_service.separate_direction_ids(session, workspace_id))


def _month_last(first: date) -> date:
    return add_months(first, 1) - timedelta(days=1)


async def build_budget_report(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    month: Optional[date] = None,
    months: int = 1,
    reference_date: Optional[date] = None,
) -> BudgetReportResponse:
    """The report, kept per data version (ADR 0169): the screen, each category
    opened from it and the assistant read the same one."""
    today = reference_date or app_today()
    first = (month or today).replace(day=1)
    return await shared_result(
        "budget_report",
        workspace_id,
        {"month": first, "months": months, "today": today},
        lambda: _build_budget_report(session, workspace_id, first, months, today),
    )


async def _build_budget_report(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    month: date,
    months: int,
    reference_date: date,
) -> BudgetReportResponse:
    today = reference_date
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
    groups: dict[uuid.UUID, Optional[str]] = {}
    spending_types: dict[uuid.UUID, Optional[str]] = {}
    for c_id, g_name, s_type in (
        await session.execute(
            select(Category.id, CategoryGroup.name, Category.spending_type)
            .outerjoin(CategoryGroup, Category.group_id == CategoryGroup.id)
            .where(Category.workspace_id == workspace_id)
        )
    ).all():
        groups[c_id] = g_name
        spending_types[c_id] = s_type

    # Categories that show what came in and what went out apart (ADR 0107).
    separate = await separate_direction_categories(session, workspace_id)

    # Signed (in minus out) per month, category and side.
    done: dict[tuple[date, uuid.UUID, bool], Decimal] = defaultdict(Decimal)
    # Whole, by direction, for the categories with separate directions:
    # (month, category, "inflow" or "outflow", on a card).
    done_sides: dict[tuple[date, uuid.UUID, str, bool], Decimal] = defaultdict(Decimal)
    mix: dict[tuple[uuid.UUID, bool], Decimal] = defaultdict(Decimal)
    mix_from = today - timedelta(days=MIX_WINDOW_DAYS)
    start = min(add_months(month_keys[0], -AVERAGE_MONTHS), mix_from)
    # Spending with a type of its own (ADR 0124): the subtotals by type read
    # the category's, as the budget does; the screen says how many differ.
    own_type: dict[date, set[uuid.UUID]] = defaultdict(set)
    for tx, signed, on_card, category_id in await _done(
        session, workspace_id, currency, liquid_ids, card_ids, start, today, unconverted, as_of=today
    ):
        m = _period(tx).replace(day=1)
        if (
            signed < 0
            and tx.spending_type_override
            and tx.spending_type_override != spending_types.get(category_id)
            and (category_id in separate or category_id not in income_cats)
        ):
            own_type[m].add(tx.id)
        if category_id in separate:
            done_sides[(m, category_id, "inflow" if signed > 0 else "outflow", on_card)] += abs(signed)
            if mix_from < _period(tx) and signed < 0:
                mix[(category_id, on_card)] += signed
            continue
        done[(m, category_id, on_card)] += signed
        if mix_from < _period(tx):
            mix[(category_id, on_card)] += signed
    # Money invested and back from investments counts toward no P&L, so
    # `_done` leaves it out; it is read on its own (ADR 0107).
    investments = await investment_categories(session, workspace_id)
    for tx, signed, part_category in await moved_rows(
        session, workspace_id, currency, liquid_ids | card_ids, start, today, unconverted, as_of=today
    ):
        m = _period(tx).replace(day=1)
        on_card = tx.account_id in card_ids
        done_sides[(m, part_category, "inflow" if signed > 0 else "outflow", on_card)] += abs(signed)

    month_list: list[BudgetReportMonth] = []
    for m in month_keys:
        budget = planned.get(m, {})
        card_part = planned_card.get(m, {})
        moved = {c for (mm, c, _) in done if mm == m}
        lines: list[BudgetReportLine] = []
        auto_budgeted = {c for c, side in budget if side == "auto" and c not in separate}
        for category_id in auto_budgeted | moved:
            income = category_id in income_cats
            sign = 1 if income else -1
            accounts_done = done.get((m, category_id, False), ZERO) * sign
            card_done = done.get((m, category_id, True), ZERO) * sign
            has_budget = (category_id, "auto") in budget
            if not has_budget and accounts_done + card_done <= 0:
                continue  # a refund with no budget, or nothing at all
            lines.append(
                BudgetReportLine(
                    category_id=category_id,
                    category_name=names.get(category_id, ""),
                    group_name=groups.get(category_id),
                    direction=FlowDirectionEnum.INFLOW if income else FlowDirectionEnum.OUTFLOW,
                    planned=budget[(category_id, "auto")].quantize(CENT) if has_budget else None,
                    card_planned=(card_part.get((category_id, "auto"), ZERO) if not income else ZERO).quantize(CENT),
                    actual_accounts=accounts_done.quantize(CENT),
                    actual_card=card_done.quantize(CENT),
                    actual=(accounts_done + card_done).quantize(CENT),
                )
            )
        # A category with separate directions: a line per side, each whole.
        for category_id in separate:
            for side in ("inflow", "outflow"):
                accounts_done = done_sides.get((m, category_id, side, False), ZERO)
                card_done = done_sides.get((m, category_id, side, True), ZERO)
                planned_side = budget.get((category_id, side))
                if planned_side is None and accounts_done + card_done <= 0:
                    continue
                lines.append(
                    BudgetReportLine(
                        category_id=category_id,
                        category_name=names.get(category_id, ""),
                        group_name=groups.get(category_id),
                        direction=FlowDirectionEnum.INFLOW if side == "inflow" else FlowDirectionEnum.OUTFLOW,
                        planned=planned_side.quantize(CENT) if planned_side is not None else None,
                        card_planned=card_part.get((category_id, side), ZERO).quantize(CENT),
                        actual_accounts=accounts_done.quantize(CENT),
                        actual_card=card_done.quantize(CENT),
                        actual=(accounts_done + card_done).quantize(CENT),
                        separate_directions=True,
                        investment=category_id in investments,
                    )
                )
        partial = m == today.replace(day=1)
        # What the category usually comes to: the closed months right before.
        usual = [w for w in (add_months(m, -n) for n in range(1, AVERAGE_MONTHS + 1)) if add_months(w, 1) <= today]
        if usual:
            for line in lines:
                sign = 1 if line.direction == FlowDirectionEnum.INFLOW else -1
                if line.category_id in separate:
                    side = "inflow" if sign > 0 else "outflow"
                    total = sum(
                        (done_sides.get((w, line.category_id, side, card), ZERO) for w in usual for card in (False, True)),
                        ZERO,
                    )
                else:
                    total = sum(
                        (done.get((w, line.category_id, card), ZERO) * sign for w in usual for card in (False, True)),
                        ZERO,
                    )
                if total > 0:
                    line.average = (total / len(usual)).quantize(CENT)
        lines.sort(key=lambda line: (line.planned is None, -(line.planned or line.actual), line.category_name))
        # Investments are a section of their own, out of the month's income and spending.
        inflow = [line for line in lines if line.direction == FlowDirectionEnum.INFLOW and not line.investment]
        outflow = [line for line in lines if line.direction == FlowDirectionEnum.OUTFLOW and not line.investment]
        # Spending by how flexible it is (ADR 0119): a line of money in takes no type.
        subtotals = {t: BudgetTypeSubtotal(spending_type=t) for t in (*SPENDING_TYPES, "untyped")}
        for line in outflow:
            line.spending_type = spending_types.get(line.category_id)
            sub = subtotals[line.spending_type or "untyped"]
            if line.planned is None:
                sub.unbudgeted += line.actual
            else:
                sub.planned += line.planned
                sub.actual += line.actual
        month_list.append(
            BudgetReportMonth(
                month=m,
                partial=partial,
                planned_inflow=sum((line.planned or ZERO for line in inflow), ZERO),
                planned_outflow=sum((line.planned or ZERO for line in outflow), ZERO),
                actual_inflow=sum((line.actual for line in inflow if line.planned is not None), ZERO),
                actual_outflow=sum((line.actual for line in outflow if line.planned is not None), ZERO),
                unbudgeted_outflow=sum((line.actual for line in outflow if line.planned is None), ZERO),
                lines=lines,
                by_spending_type=[
                    sub for sub in subtotals.values() if sub.planned or sub.actual or sub.unbudgeted
                ],
                own_spending_types=len(own_type.get(m, ())),
            )
        )

    payment_mix: list[BudgetPaymentMix] = []
    for category_id in {c for c, _ in mix}:
        if category_id in income_cats and category_id not in separate:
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

    settlements, _ = await person_settlement_service.build_settlements(
        session, workspace_id, currency, month_keys, today
    )
    return BudgetReportResponse(
        workspace_id=workspace_id,
        currency=currency,
        today=today,
        months=month_list,
        payment_mix=payment_mix,
        settlements=settlements,
    )


class CategoryNotFound(LookupError):
    pass


async def build_category_detail(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    category_id: uuid.UUID,
    month: Optional[date] = None,
    reference_date: Optional[date] = None,
    direction: Optional[FlowDirectionEnum] = None,
) -> BudgetReportCategoryDetail:
    """One category in one month of the report, opened to explain the gap
    between budget and actual: where the budget came from, the recurring
    transactions it expected and whether they came, every transaction that
    made up what was done, and the same category in the months before.

    A category with separate directions opens one side, ``direction``
    (what went out when none is given): its budget, and only the
    transactions in that direction (ADR 0107)."""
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
    accounts = await account_service.get_accounts(session, workspace_id)
    two_sided = category.separate_directions
    if two_sided and direction is None:
        direction = FlowDirectionEnum.OUTFLOW

    def _matches(line: BudgetReportLine) -> bool:
        return line.category_id == category_id and (not two_sided or line.direction == direction)

    by_month = {m.month: next((line for line in m.lines if _matches(line)), None) for m in report.months}
    line = by_month[first]
    known = line or next((x for x in by_month.values() if x is not None), None)
    if two_sided:
        income = direction == FlowDirectionEnum.INFLOW
    elif known is not None:
        income = known.direction == FlowDirectionEnum.INFLOW
    else:
        ids = {a["id"] for a in accounts if a["type"] in _LIQUID_ACCOUNT_TYPES or a["type"] == "credit_card"}
        _, income_cats, _ = await budget_history(
            session, workspace_id, currency, today, today.replace(day=1), ids, ids, set()
        )
        income = category_id in income_cats
    sign = Decimal(1) if income else Decimal(-1)

    budget_side = ("inflow" if income else "outflow") if two_sided else "auto"
    budget_row = (await budget_service.resolved_budgets_by_side(session, workspace_id, first)).get(
        (str(category_id), budget_side)
    )
    budget_kind = None
    budget_since = None
    if line is not None and line.planned is not None and budget_row is not None:
        budget_kind = "recurring" if budget_row.is_recurring else "month"
        budget_since = budget_row.month if budget_row.is_recurring else None

    names = {a["id"]: a["name"] for a in accounts}
    liquid_ids = {a["id"] for a in accounts if a["type"] in _LIQUID_ACCOUNT_TYPES}
    card_ids = {a["id"] for a in accounts if a["type"] == "credit_card"}
    end = min(following - timedelta(days=1), today)
    if category.treat_as_transfer and two_sided:
        done = [
            (tx, signed, tx.account_id in card_ids, part_category)
            for tx, signed, part_category in await moved_rows(
                session, workspace_id, currency, liquid_ids | card_ids, first, end, set(), {category_id},
                as_of=today,
            )
        ]
    else:
        done = await _done(
            session, workspace_id, currency, liquid_ids, card_ids, first, end, set(), category_id, as_of=today
        )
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
        for tx, signed, on_card, _ in done
        if not two_sided or signed * sign > 0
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
        session, workspace_id, currency, liquid_ids | card_ids, category_id, first, following, names, sign, today
    )
    if two_sided:
        pending = [item for item in pending if item.amount > 0]
    _guess(expected, transactions, pending)
    if not two_sided or sign < 0:
        expected += await _card_subscriptions_expected(session, workspace_id, category_id, first, following, today)
        expected.sort(key=lambda item: (item.date, item.description))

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
        average=line.average if line is not None else None,
        expected=expected,
        transactions=transactions,
        history=history,
    )


async def _card_subscriptions_expected(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    category_id: uuid.UUID,
    first: date,
    following: date,
    today: date,
) -> list[BudgetDetailExpected]:
    """The subscriptions found on the cards in the category, expected on the
    day they are usually charged: ``done`` when a charge came in the month,
    else ``late`` or ``upcoming``. Neither guessed nor linked: their charges
    are found by the subscription itself, with no recurring transaction to
    link them to. Registered ones are left out (`subscription_charges`).

    A charge split across categories (ADR 0017) is expected part by part, as
    its actual counts: each category expects its share, taken from the
    month's charges or, before one comes, from the last charge."""
    out: list[BudgetDetailExpected] = []
    found = await subscription_charges(session, workspace_id, today)
    shares = await category_line_service.category_shares(
        session, {tx.id for _, charges in found for tx, _ in charges}
    )

    def share_of(tx: Transaction, fallback: Optional[uuid.UUID]) -> Decimal:
        parts = shares.get(tx.id) or [(tx.category_id or fallback, Decimal("1"))]
        return sum((share for category, share in parts if category == category_id), ZERO)

    for item, charges in found:
        in_month = [(tx, amount) for tx, amount in charges if first <= tx.date < following]
        # Done as the actual counts it (ADR 0131): a posted charge, or one
        # already made that the card still reports as pending. Anything else
        # waiting (dated after today) is upcoming on its own date, never late.
        posted = [(tx, amount) for tx, amount in in_month if counts_as_done_value(tx, "credit_card", today)]
        waiting = [(tx, amount) for tx, amount in in_month if not counts_as_done_value(tx, "credit_card", today)]
        if not in_month:
            started = charges[0][0].date.replace(day=1)
            if not item.is_active or first < started or first > today.replace(day=1):
                continue
        basis = posted or waiting or [charges[-1]]
        amount = sum((a * share_of(tx, item.category_id) for tx, a in basis), ZERO)
        if not amount:
            continue
        last_day = (following - timedelta(days=1)).day
        if posted or waiting:
            due = basis[0][0].date
        else:
            due = first.replace(day=min(charges[-1][0].date.day, last_day))
        if posted:
            status = "done"
        elif waiting:
            status = "upcoming"
        else:
            status = "late" if due < today else "upcoming"
        out.append(
            BudgetDetailExpected(
                key=item.key,
                description=subscription_name(item),
                date=due,
                amount=abs(amount).quantize(CENT),
                on_card=True,
                status=status,
                transaction_ids=[tx.id for tx, _ in posted],
            )
        )
    return out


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
    today: date,
) -> list[BudgetDetailGuess]:
    """The category's pending transactions that month, not yet linked to a
    recurring one: a bill already scheduled at the bank, which a guess can
    point to without counting it as done. A card purchase already made is
    left out: it counts as done (ADR 0131) and is among the month's
    transactions already."""
    if not account_ids:
        return []
    rows = (
        await session.execute(
            select(Transaction).options(without_payload()).where(
                Transaction.workspace_id == workspace_id,
                Transaction.account_id.in_(account_ids),
                Transaction.category_id == category_id,
                Transaction.status == "pending",
                ~is_pending_card_purchase(today),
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
