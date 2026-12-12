"""Closing a month (ADR 0086): how the month went against its budget, what
the decisions of earlier closings saved, what changed in it (subscriptions
that got dearer or cheaper, installment purchases that ended), and the next
month's budget, decided in one pass.

Closing writes the next month's budget the way copying a month does: month
overrides only, so the recurring defaults and the months after stay as they
were; a category that already resolves to what was chosen is left alone.
"""
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.models.account import Account
from app.models.budget import Budget
from app.models.category import Category
from app.models.category_group import CategoryGroup
from app.models.month_close import MonthClose
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.workspace import Workspace
from app.schemas.forecast import FlowDirectionEnum
from app.schemas.month_close import (
    MonthCloseAchievement,
    MonthCloseBudgetItem,
    MonthCloseBudgetRow,
    MonthCloseDecisions,
    MonthCloseDeviation,
    MonthCloseEndedInstallment,
    MonthClosePending,
    MonthClosePriceChange,
    MonthCloseRequest,
    MonthCloseResponse,
    MonthCloseSavings,
    MonthCloseSummary,
)
from app.services import budget_service, display_name_service
from app.services.budget_report_service import build_budget_report
from app.services.fx_rate_service import convert_or_none
from app.services.income_consumption_service import build_income_consumption
from app.services.installment_overview_service import (
    _clean_description,
    _due,
    _first_charge,
    _installment,
    _purchase_groups,
)
from app.services.card_recurring_service import (
    PRICE_RISE_MIN_SHARE,
    brand_key,
    subscription_charges,
    subscription_name,
)
from app.services.loan_schedule import add_months
from app.services.recurring_detector_service import amount_in_currency
from app.services.recurring_price_change_service import get_price_changes_between

ZERO = Decimal("0")
CENT = Decimal("0.01")
OVER_SHOWN = 3
UNDER_SHOWN = 2
# A category whose name says it is savings, to send freed money to.


class MonthNotClosable(ValueError):
    pass


def _last_day(first: date) -> date:
    return add_months(first, 1) - timedelta(days=1)


async def pending_month(
    session: AsyncSession, workspace_id: uuid.UUID, reference_date: Optional[date] = None
) -> MonthClosePending:
    """The month just over, when it had a budget and was not closed yet."""
    last = add_months((reference_date or app_today()).replace(day=1), -1)
    closed = await session.scalar(
        select(MonthClose.id).where(MonthClose.workspace_id == workspace_id, MonthClose.month == last)
    )
    if closed is not None:
        return MonthClosePending()
    budgets = await budget_service.resolved_budgets_by_side(session, workspace_id, last)
    if not any(b.amount > 0 for b in budgets.values()):
        return MonthClosePending()
    return MonthClosePending(month=last)


async def _price_changes(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    month: date,
    currency: str,
    unconverted: set[str],
    today: date,
) -> list[MonthClosePriceChange]:
    """The recurring outflows whose price changed in the month: the
    registered recurring transactions, and the subscriptions found on the
    cards that are not registered, so the person need not register one to
    see it got dearer."""
    changes = await _registered_price_changes(session, workspace_id, month, currency, unconverted)
    changes += await _card_price_changes(session, workspace_id, month, today)
    changes.sort(key=lambda c: (c.direction != "up", -(c.monthly_amount or ZERO)))
    return changes


async def _card_price_changes(
    session: AsyncSession, workspace_id: uuid.UUID, month: date, today: date
) -> list[MonthClosePriceChange]:
    """A card subscription whose last charge in the month costs other than
    the last one before it. The amounts are already in the workspace's
    currency."""
    end = _last_day(month)
    changes: list[MonthClosePriceChange] = []
    for item, charges in await subscription_charges(session, workspace_id, min(end, today)):
        if item.amount_varies:
            continue  # a bill that changes every month has no price to change
        before = [amount for tx, amount in charges if tx.date < month]
        during = [amount for tx, amount in charges if month <= tx.date <= end]
        if not before or not during:
            continue
        previous, current = before[-1], during[-1]
        if abs(current - previous) <= current * PRICE_RISE_MIN_SHARE:
            continue
        down = current < previous
        changes.append(
            MonthClosePriceChange(
                key=item.key,
                description=subscription_name(item),
                category_id=item.category_id,
                on_card=True,
                currency=item.currency,
                direction="down" if down else "up",
                previous_amount=previous.quantize(CENT),
                current_amount=current.quantize(CENT),
                monthly_amount=current.quantize(CENT),
                monthly_saving=(previous - current).quantize(CENT) if down else None,
            )
        )
    return changes


async def _registered_price_changes(
    session: AsyncSession, workspace_id: uuid.UUID, month: date, currency: str, unconverted: set[str]
) -> list[MonthClosePriceChange]:
    events = [
        e
        for e in await get_price_changes_between(session, workspace_id, month, _last_day(month))
        if e.current_amount != e.previous_amount
    ]
    if not events:
        return []
    series = {
        r.id: (r, kind)
        for r, kind in (
            await session.execute(
                select(RecurringTransaction, Account.type)
                .outerjoin(Account, Account.id == RecurringTransaction.account_id)
                .where(
                    RecurringTransaction.workspace_id == workspace_id,
                    RecurringTransaction.id.in_([e.recurring_id for e in events]),
                )
            )
        ).all()
    }
    changes: list[MonthClosePriceChange] = []
    for e in events:
        found = series.get(e.recurring_id)
        if found is None:
            continue
        recurring, account_type = found
        if recurring.type != "debit":
            continue  # a raise in income is not something to cut
        converted, _ = await convert_or_none(session, e.current_amount, e.currency, currency, e.current_date)
        drop = None
        if e.current_amount < e.previous_amount:
            drop, _ = await convert_or_none(
                session, e.previous_amount - e.current_amount, e.currency, currency, e.current_date
            )
        if converted is None:
            unconverted.add(e.currency)
        changes.append(
            MonthClosePriceChange(
                recurring_id=recurring.id,
                description=recurring.description,
                category_id=recurring.category_id,
                on_card=account_type == "credit_card",
                currency=e.currency,
                direction="down" if e.current_amount < e.previous_amount else "up",
                previous_amount=e.previous_amount,
                current_amount=e.current_amount,
                monthly_amount=converted.quantize(CENT) if converted is not None else None,
                monthly_saving=drop.quantize(CENT) if drop is not None else None,
            )
        )
    changes.sort(key=lambda c: (c.direction != "up", -(c.monthly_amount or ZERO)))
    return changes


async def _ended_installments(
    session: AsyncSession, workspace_id: uuid.UUID, month: date, currency: str, unconverted: set[str]
) -> list[MonthCloseEndedInstallment]:
    """Purchases whose last installment is paid in the month (by the due date
    of the bill it lands in, as the installments overview counts them)."""
    end = _last_day(month)
    groups = await _purchase_groups(session, workspace_id, max(end, app_today()))
    card_ids = set(
        (
            await session.execute(
                select(Account.id).where(Account.workspace_id == workspace_id, Account.type == "credit_card")
            )
        ).scalars()
    )
    ended: list[MonthCloseEndedInstallment] = []
    for group in groups:
        by_number = {(_installment(tx) or (0, 0))[0]: tx for tx in sorted(group, key=_due)}
        total = max((_installment(tx) or (0, 0))[1] for tx in group)
        last = by_number.get(total)
        if last is None or not (month <= _due(last) <= end):
            continue
        monthly = await amount_in_currency(session, last, currency)
        if monthly is None:
            unconverted.add(last.currency)
        ended.append(
            MonthCloseEndedInstallment(
                key=f"{last.account_id}:{brand_key(last.description or '')}:{total}:{last.installment_series_id or _first_charge(last)}",
                description=_clean_description(last.description or ""),
                category_id=last.category_id,
                on_card=last.account_id in card_ids,
                total_installments=total,
                ended_on=_due(last),
                monthly_amount=monthly.quantize(CENT) if monthly is not None else None,
            )
        )
    seen: dict[str, int] = defaultdict(int)
    for item in ended:
        seen[item.key] += 1
        if seen[item.key] > 1:
            item.key = f"{item.key}#{seen[item.key]}"
    names = await display_name_service.names_for(session, workspace_id, display_name_service.INSTALLMENT)
    for item in ended:
        item.display_name = names.get(item.key)
    ended.sort(key=lambda i: -(i.monthly_amount or ZERO))
    return ended


def _months_between(earlier: date, later: date) -> int:
    return (later.year - earlier.year) * 12 + later.month - earlier.month


async def _savings(
    session: AsyncSession, workspace_id: uuid.UUID, month: date, today: Optional[date] = None
) -> MonthCloseSavings:
    """What the decisions of the months closed before ``month`` saved up to it.

    A decision taken when closing month M counts from M + 1 to ``month``. A
    cancelled subscription counts only the months it did not charge, and is
    flagged when it still charged in ``month``; a cheaper subscription and an
    installment kept out of the budget count every month.
    """
    records = (
        await session.execute(
            select(MonthClose)
            .where(MonthClose.workspace_id == workspace_id, MonthClose.month < month)
            .order_by(MonthClose.month)
        )
    ).scalars().all()
    end = _last_day(month)
    items: list[MonthCloseAchievement] = []
    since: Optional[date] = None
    # A cancelled card subscription is looked for among the cards' subscriptions, read once.
    card_charges: Optional[dict[str, list[date]]] = None
    for record in records:
        if not record.decisions:
            continue
        decisions = MonthCloseDecisions.model_validate(record.decisions)
        months = _months_between(record.month, month)
        start = add_months(record.month, 1)
        found: list[MonthCloseAchievement] = []
        for sub in decisions.subscriptions:
            if not sub.monthly_amount:
                continue
            if sub.kind == "cheaper":
                found.append(MonthCloseAchievement(
                    kind="cheaper", description=sub.description or "", decided_in=record.month,
                    monthly_amount=sub.monthly_amount, accumulated=(sub.monthly_amount * months).quantize(CENT),
                ))
            elif sub.action == "cancel" and sub.recurring_id is None:
                if card_charges is None:
                    card_charges = {
                        item.key: [tx.date for tx, _ in rows]
                        for item, rows in await subscription_charges(session, workspace_id, min(end, today or app_today()))
                    }
                charges = [d for d in card_charges.get(sub.key or "", []) if start <= d <= end]
                charged = {d.replace(day=1) for d in charges}
                found.append(MonthCloseAchievement(
                    kind="cancelled", description=sub.description or "", decided_in=record.month,
                    monthly_amount=sub.monthly_amount,
                    accumulated=(sub.monthly_amount * (months - len(charged))).quantize(CENT),
                    held=month not in charged,
                    last_charge=max(charges) if charges else None,
                ))
            elif sub.action == "cancel":
                charges = (
                    await session.execute(
                        select(Transaction.date).where(
                            Transaction.workspace_id == workspace_id,
                            Transaction.recurring_transaction_id == sub.recurring_id,
                            Transaction.type == "debit",
                            Transaction.is_ignored.is_(False),
                            Transaction.date >= start,
                            Transaction.date <= end,
                        )
                    )
                ).scalars().all()
                charged = {d.replace(day=1) for d in charges}
                found.append(MonthCloseAchievement(
                    kind="cancelled", description=sub.description or "", decided_in=record.month,
                    monthly_amount=sub.monthly_amount,
                    accumulated=(sub.monthly_amount * (months - len(charged))).quantize(CENT),
                    held=month not in charged,
                    last_charge=max(charges) if charges else None,
                ))
        for inst in decisions.installments:
            if inst.action == "save" and inst.monthly_amount:
                found.append(MonthCloseAchievement(
                    kind="saved", description=inst.description or "", decided_in=record.month,
                    monthly_amount=inst.monthly_amount, accumulated=(inst.monthly_amount * months).quantize(CENT),
                ))
        if found and since is None:
            since = record.month
        items.extend(found)
    return MonthCloseSavings(
        since=since,
        monthly=sum((i.monthly_amount for i in items if i.held), ZERO),
        accumulated=sum((i.accumulated for i in items), ZERO),
        items=items,
    )


async def build_month_close(
    session: AsyncSession, workspace_id: uuid.UUID, month: date, reference_date: Optional[date] = None
) -> MonthCloseResponse:
    today = reference_date or app_today()
    month = month.replace(day=1)
    next_month = add_months(month, 1)
    workspace = await session.get(Workspace, workspace_id)
    currency = workspace.default_currency if workspace else get_settings().default_currency
    unconverted: set[str] = set()

    report = await build_budget_report(session, workspace_id, month=month, reference_date=today)
    shown = report.months[-1]
    outflow = [line for line in shown.lines if line.direction == FlowDirectionEnum.OUTFLOW]

    income = await build_income_consumption(session, workspace_id, month=month, reference_date=today)
    this_month = next((m for m in income.months if m.month == month), None)
    summary = MonthCloseSummary(
        planned_outflow=shown.planned_outflow.quantize(CENT),
        actual_outflow=shown.actual_outflow.quantize(CENT),
        unbudgeted_outflow=shown.unbudgeted_outflow.quantize(CENT),
        income=this_month.income if this_month else None,
        savings_rate=this_month.savings_rate if this_month else None,
        savings_average_6=income.savings.average_6,
    )

    deviations = [
        MonthCloseDeviation(
            category_id=line.category_id,
            category_name=line.category_name,
            group_name=line.group_name,
            planned=planned,
            actual=line.actual,
            difference=(line.actual - planned).quantize(CENT),
        )
        for line in outflow
        if (planned := line.planned) is not None and line.actual != planned
    ]
    over = sorted((d for d in deviations if d.difference > 0), key=lambda d: -d.difference)
    under = sorted((d for d in deviations if d.difference < 0), key=lambda d: d.difference)

    # The next month's budget: every category budgeted in either month, a
    # row per side for a category with separate directions (ADR 0107).
    last_budgets = await budget_service.resolved_budgets_by_side(session, workspace_id, month)
    next_budgets = await budget_service.resolved_budgets_by_side(session, workspace_id, next_month)
    sides_budgeted = set(last_budgets) | set(next_budgets)
    ids = {uuid.UUID(category_id) for category_id, _ in sides_budgeted}
    actual_by_side: dict[tuple[uuid.UUID, str], Decimal] = {}
    for line in shown.lines:
        if line.separate_directions:
            side = "inflow" if line.direction == FlowDirectionEnum.INFLOW else "outflow"
        elif line.direction == FlowDirectionEnum.OUTFLOW:
            side = "auto"
        else:
            continue
        actual_by_side[(line.category_id, side)] = line.actual
    income_lines = {
        line.category_id
        for line in shown.lines
        if line.direction == FlowDirectionEnum.INFLOW and not line.separate_directions
    }
    rows: list[MonthCloseBudgetRow] = []
    if ids:
        categories = (
            await session.execute(
                select(Category, CategoryGroup.name)
                .outerjoin(CategoryGroup, Category.group_id == CategoryGroup.id)
                .where(Category.workspace_id == workspace_id, Category.id.in_(ids))
            )
        ).all()
        for category, group_name in categories:
            if category.separate_directions:
                sides: tuple[str, ...] = ("outflow", "inflow")
            elif category.id in income_lines:
                continue
            else:
                sides = ("auto",)
            for side in sides:
                key = (str(category.id), side)
                if key not in sides_budgeted:
                    continue  # a side never budgeted, or one left from before the switch
                nxt = next_budgets.get(key)
                last = last_budgets.get(key)
                rows.append(
                    MonthCloseBudgetRow(
                        category_id=category.id,
                        category_name=category.name,
                        category_icon=category.icon,
                        category_color=category.color,
                        group_name=group_name,
                        direction=side,
                        amount=nxt.amount if nxt else ZERO,
                        card_amount=nxt.card_amount if nxt else ZERO,
                        last_amount=last.amount if last else None,
                        last_card_amount=last.card_amount if last else ZERO,
                        last_actual=actual_by_side.get((category.id, side), ZERO),
                    )
                )
    # A category's rows stay together, its spending side first.
    category_amount: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for r in rows:
        category_amount[r.category_id] = max(category_amount[r.category_id], r.amount)
    rows.sort(
        key=lambda r: (
            r.group_name or "￿", -category_amount[r.category_id], r.category_name, r.direction == "inflow"
        )
    )

    record = await session.scalar(
        select(MonthClose).where(MonthClose.workspace_id == workspace_id, MonthClose.month == month)
    )
    decisions = None
    if record is not None and record.decisions:
        decisions = MonthCloseDecisions.model_validate(record.decisions)

    return MonthCloseResponse(
        workspace_id=workspace_id,
        currency=currency,
        today=today,
        month=month,
        next_month=next_month,
        closable=month < today.replace(day=1),
        closed_at=record.closed_at if record else None,
        decisions=decisions,
        summary=summary,
        over=over[:OVER_SHOWN],
        under=under[:UNDER_SHOWN],
        price_changes=await _price_changes(session, workspace_id, month, currency, unconverted, today),
        ended_installments=await _ended_installments(session, workspace_id, month, currency, unconverted),
        budgets=rows,
        savings=await _savings(session, workspace_id, month, today),
        unconverted_currencies=sorted(unconverted | set(income.unconverted_currencies)),
    )


async def close_month(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    month: date,
    data: MonthCloseRequest,
    reference_date: Optional[date] = None,
) -> MonthClose:
    """Write the next month's budget and record the month as closed.

    Closing a month again (to change the decisions) updates both."""
    month = month.replace(day=1)
    if month >= (reference_date or app_today()).replace(day=1):
        raise MonthNotClosable("Only a month that is over can be closed")
    next_month = add_months(month, 1)

    wanted: dict[tuple[uuid.UUID, str], MonthCloseBudgetItem] = {}
    for item in data.budgets:
        key = (item.category_id, item.direction)
        if key in wanted:
            raise ValueError("Each category and side can be budgeted only once")
        wanted[key] = item
    if wanted:
        found = await session.execute(
            select(Category.id, Category.separate_directions).where(
                Category.workspace_id == workspace_id,
                Category.id.in_({category_id for category_id, _ in wanted}),
            )
        )
        separate: dict[uuid.UUID, bool] = {category_id: two_sided for category_id, two_sided in found.all()}
        if set(separate) != {category_id for category_id, _ in wanted}:
            raise ValueError("Category not found")
        for category_id, direction in wanted:
            budget_service.check_direction(separate[category_id], direction)

    resolved = await budget_service.resolved_budgets_by_side(session, workspace_id, next_month)
    overrides: dict[tuple[uuid.UUID, str], list[Budget]] = defaultdict(list)
    for b in (
        await session.execute(
            select(Budget).where(
                Budget.workspace_id == workspace_id,
                Budget.is_recurring.is_(False),
                Budget.month == next_month,
            )
        )
    ).scalars():
        overrides[(b.category_id, b.direction or "auto")].append(b)

    currency = await budget_service._primary_currency(session, user_id)
    for (category_id, direction), item in wanted.items():
        amount = item.amount.quantize(CENT)
        card = item.card_amount.quantize(CENT)
        current = resolved.get((str(category_id), direction))
        if current is not None and (current.amount, current.card_amount) == (amount, card):
            continue
        if current is None and amount == 0:
            continue
        if overrides.get((category_id, direction)):
            for override in overrides[(category_id, direction)]:
                override.amount = amount
                override.card_amount = card
        else:
            session.add(
                Budget(
                    workspace_id=workspace_id,
                    user_id=user_id,
                    category_id=category_id,
                    amount=amount,
                    card_amount=card,
                    currency=current.currency if current is not None and current.currency else currency,
                    month=next_month,
                    is_recurring=False,
                    direction=direction,
                )
            )

    record = await session.scalar(
        select(MonthClose).where(MonthClose.workspace_id == workspace_id, MonthClose.month == month)
    )
    decisions = data.decisions.model_dump(mode="json")
    if record is None:
        record = MonthClose(workspace_id=workspace_id, month=month, closed_by=user_id, decisions=decisions)
        session.add(record)
    else:
        record.decisions = decisions
        record.closed_by = user_id
        record.closed_at = datetime.now(timezone.utc)
    await session.commit()
    await session.refresh(record)
    return record
