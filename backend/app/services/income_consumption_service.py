"""Income against consumption: am I living within what I earn, and is that
getting better or worse? (ADR 0082)

The cash plan looks ahead at the money in the accounts, a card purchase
weighing when its bill is due. This report looks back at consumption: a card
purchase counts on the day it was made, and a purchase in installments counts
whole on that day; the installments still to come are what the bridge to the
cash plan shows. Transactions are read as in the budget report
(``budget_report_service._done``): posted, categorized, on their reporting
period, without card bill payments or moves between accounts.
"""
import statistics
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.models.workspace import Workspace
from app.schemas.income_consumption import (
    AverageComparison,
    BridgeBill,
    ConsumptionBridge,
    ConsumptionDriver,
    DriverTransaction,
    IncomeConsumptionMonth,
    IncomeConsumptionResponse,
    NetTrend,
    SavedSummary,
    SavingsSummary,
    SeasonalMonth,
    Seasonality,
    SeasonalityState,
    SpendingBreakdown,
    SpendingTypeSummary,
    TrendDirection,
)
from app.services import account_service
from app.services._query_filters import without_payload
from app.services import recurring_detector_service
from app.services.budget_report_service import _done, _period, _period_col
from app.services.cash_plan_service import _payee_names, _shown_name, build_cash_plan
from app.services.cashflow_forecast_service import _LIQUID_ACCOUNT_TYPES, liquid_and_card_balances
from app.services.installment_overview_service import (
    _clean_description,
    _first_charge,
    _group_purchases,
    _installment,
)
from app.services.loan_schedule import add_months

ZERO = Decimal("0")
CENT = Decimal("0.01")
RATE = Decimal("0.0001")
CHART_MONTHS = 12
BASELINE_MONTHS = 6
TREND_MONTHS = 3
# A year of closed months shows the months that weigh; two say what they usually do.
SEASON_REQUIRED = 12
SEASON_YEARS_FROM = 24
DRIVERS_SHOWN = 6
SEASON_CATEGORIES = 3
# How far ahead the bridge reads the cards' bills: installments rarely run longer.
BRIDGE_MONTHS = 12


@dataclass
class _Item:
    """One thing consumed or earned: a transaction, or an installment purchase whole."""

    on: date
    category_id: uuid.UUID
    signed: Decimal  # in minus out, in the workspace's currency
    name: str
    on_card: bool
    installments: Optional[int] = None
    # The transaction's own spending type over its category's (ADR 0124).
    spending_type: Optional[str] = None


def _ratio(part: Decimal, whole: Decimal) -> Optional[Decimal]:
    return (part / whole).quantize(RATE) if whole else None


def _is_installment(tx: Transaction, on_card: bool) -> bool:
    """A purchase in installments: the bank's metadata, or on a card the mark
    its line prints ("LOJA 03/10"), as the installments overview reads them."""
    if tx.type != "debit":
        return False
    if tx.installment_number is not None and (tx.total_installments or 0) > 1:
        return True
    return on_card and _installment(tx) is not None


async def _items(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    currency: str,
    start: date,
    today: date,
    unconverted: set[str],
) -> list[_Item]:
    accounts = await account_service.get_accounts(session, workspace_id)
    liquid_ids = {a["id"] for a in accounts if a["type"] in _LIQUID_ACCOUNT_TYPES}
    card_ids = {a["id"] for a in accounts if a["type"] == "credit_card"}
    payee_names = await _payee_names(session, workspace_id)

    items: list[_Item] = []
    installment_rows: list[Transaction] = []
    signed_of: dict[uuid.UUID, tuple[Decimal, bool]] = {}
    category_of: dict[uuid.UUID, uuid.UUID] = {}
    for tx, signed, on_card, category_id in await _done(
        session, workspace_id, currency, liquid_ids, card_ids, start, today, unconverted
    ):
        if _is_installment(tx, on_card):
            if tx.id not in signed_of:
                installment_rows.append(tx)
                category_of[tx.id] = category_id
            # A purchase split across categories counts whole, in its first one.
            previous, _ = signed_of.get(tx.id, (Decimal("0"), on_card))
            signed_of[tx.id] = (previous + signed, on_card)
            continue
        items.append(
            _Item(
                _period(tx),
                category_id,
                signed,
                _shown_name(tx, payee_names),
                on_card,
                spending_type=tx.spending_type_override,
            )
        )

    # An installment purchase counts once, whole, on the day it was made.
    for group in _group_purchases(installment_rows):
        first = min(group, key=lambda t: (t.date, t.created_at))
        total = max((_installment(t) or (1, 1))[1] for t in group)
        made_on = min(
            (t.installment_purchase_date for t in group if t.installment_purchase_date),
            default=_first_charge(first),
        )
        if made_on < start or made_on > today:
            continue
        signed, on_card = signed_of[first.id]
        name = _clean_description(_shown_name(first, payee_names))
        # Counted whole, it takes the first installment's own type, if any.
        items.append(
            _Item(
                made_on,
                category_of[first.id],
                signed * total,
                name,
                on_card,
                total,
                spending_type=first.spending_type_override,
            )
        )
    return items


# Where spending money sits: what leaves these to a savings account, to a
# category that counts as saved or into an asset was set aside (ADR 0119).
_SPENDING_ACCOUNT_TYPES = ("checking", "wallet", "credit_card")
_TYPES = ("fixed", "essential_variable", "reducible", "cuttable")


async def _saved(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    currency: str,
    start: date,
    today: date,
    unconverted: set[str],
) -> tuple[dict[date, Decimal], dict[date, Decimal]]:
    """Money set aside per month, and the part of it paid into assets.

    A movement counts on the spending account it left (or came back to): a
    transfer to a savings account, a part in a transfer-like category that
    counts as saved, or a payment into an asset (ADR 0090). Out is positive,
    what came back negative. A movement that is more than one of these counts
    once; moves between other accounts (to the broker, between savings) are
    not read, so nothing counts twice."""
    spending_ids = set(
        (
            await session.execute(
                select(Account.id).where(
                    Account.workspace_id == workspace_id, Account.type.in_(_SPENDING_ACCOUNT_TYPES)
                )
            )
        ).scalars()
    )
    if not spending_ids:
        return {}, {}
    base = (
        Transaction.workspace_id == workspace_id,
        Transaction.account_id.in_(spending_ids),
        Transaction.source != "opening_balance",
        Transaction.status == "posted",
        Transaction.is_ignored.is_(False),
        _period_col() >= start,
        _period_col() <= today,
    )
    other = aliased(Transaction)
    savings_account = aliased(Account)
    to_savings = (
        select(Transaction).options(without_payload())
        .join(
            other,
            (other.transfer_pair_id == Transaction.transfer_pair_id) & (other.id != Transaction.id),
        )
        .join(savings_account, savings_account.id == other.account_id)
        .where(*base, Transaction.transfer_pair_id.isnot(None), savings_account.type == "savings")
    )
    into_asset = select(Transaction).options(without_payload()).where(*base, Transaction.asset_id.isnot(None))
    parts = recurring_detector_service.category_parts(workspace_id, pnl=False)
    saved_categories = (
        select(Transaction, parts.c.amount).options(without_payload())
        .join(parts, parts.c.transaction_id == Transaction.id)
        .join(Category, Category.id == parts.c.category_id)
        .where(
            *base,
            Category.counts_as_saved.is_(True),
            Category.treat_as_transfer.is_(True),
            Category.is_ignored.is_(False),
        )
    )

    saved: dict[date, Decimal] = defaultdict(Decimal)
    into_assets: dict[date, Decimal] = defaultdict(Decimal)
    seen: set[uuid.UUID] = set()

    async def add(tx: Transaction, amount: Optional[Decimal], asset: bool) -> None:
        value = await recurring_detector_service.amount_in_currency(session, tx, currency, amount)
        if value is None:
            unconverted.add(tx.currency)
            return
        signed = value if tx.type == "debit" else -value
        m = _period(tx).replace(day=1)
        saved[m] += signed
        if asset:
            into_assets[m] += signed

    for tx in (await session.execute(into_asset)).scalars().unique():
        seen.add(tx.id)
        await add(tx, None, True)
    for tx in (await session.execute(to_savings)).scalars().unique():
        if tx.id not in seen:
            seen.add(tx.id)
            await add(tx, None, False)
    for tx, amount in (await session.execute(saved_categories)).all():
        # A split row gives one part per category; the parts outside a
        # saved category are not read.
        if tx.id not in seen:
            await add(tx, Decimal(str(amount)), False)
    return saved, into_assets


def _month_range(first: date, last: date) -> list[date]:
    months: list[date] = []
    m = first
    while m <= last:
        months.append(m)
        m = add_months(m, 1)
    return months


async def build_income_consumption(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    month: Optional[date] = None,
    reference_date: Optional[date] = None,
) -> IncomeConsumptionResponse:
    today = reference_date or app_today()
    current = today.replace(day=1)
    last_closed = add_months(current, -1)
    shown = min((month or last_closed).replace(day=1), current)
    workspace = await session.get(Workspace, workspace_id)
    currency = workspace.default_currency if workspace else get_settings().default_currency
    unconverted: set[str] = set()

    start = add_months(min(shown, last_closed), -(SEASON_YEARS_FROM - 1))
    items = await _items(session, workspace_id, currency, start, today, unconverted)

    # Income is a category that brought in more than went out over the months read.
    net_by_category: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
    for item in items:
        net_by_category[item.category_id] += item.signed
    income_categories = {c for c, v in net_by_category.items() if v > 0}

    type_of = {
        c.id: c.spending_type
        for c in (
            await session.execute(
                select(Category).where(Category.id.in_(set(net_by_category) or {uuid.uuid4()}))
            )
        ).scalars()
    }
    income: dict[date, Decimal] = defaultdict(Decimal)
    consumed: dict[date, Decimal] = defaultdict(Decimal)
    by_type: dict[tuple[date, str], Decimal] = defaultdict(Decimal)
    by_category: dict[tuple[date, uuid.UUID], Decimal] = defaultdict(Decimal)
    counts: dict[tuple[date, uuid.UUID], int] = defaultdict(int)
    shown_items: dict[uuid.UUID, list[_Item]] = defaultdict(list)
    for item in items:
        m = item.on.replace(day=1)
        if item.category_id in income_categories:
            income[m] += item.signed
            continue
        consumed[m] += -item.signed
        kind = item.spending_type or type_of.get(item.category_id)
        by_type[(m, kind if kind in _TYPES else "untyped")] += -item.signed
        by_category[(m, item.category_id)] += -item.signed
        if item.signed < 0:
            counts[(m, item.category_id)] += 1
        if m == shown:
            shown_items[item.category_id].append(item)

    saved, into_assets = await _saved(session, workspace_id, currency, start, today, unconverted)

    first_month = min((item.on.replace(day=1) for item in items), default=None)

    def breakdown(m: date) -> SpendingBreakdown:
        return SpendingBreakdown(
            **{k: by_type.get((m, k), ZERO).quantize(CENT) for k in (*_TYPES, "untyped")}
        )

    def in_history(m: date) -> bool:
        return first_month is not None and first_month <= m <= current

    def net(m: date) -> Decimal:
        return income.get(m, ZERO) - consumed.get(m, ZERO)

    # 1. The months on the charts, up to the one shown.
    chart_keys = [add_months(shown, -n) for n in range(CHART_MONTHS - 1, -1, -1)]
    months_out: list[IncomeConsumptionMonth] = []
    for m in chart_keys:
        trend_keys = [add_months(m, -n) for n in range(TREND_MONTHS)]
        trend = (
            (sum((net(k) for k in trend_keys), ZERO) / TREND_MONTHS).quantize(CENT)
            if all(in_history(k) for k in trend_keys)
            else None
        )
        months_out.append(
            IncomeConsumptionMonth(
                month=m,
                income=income.get(m, ZERO).quantize(CENT),
                consumption=consumed.get(m, ZERO).quantize(CENT),
                net=net(m).quantize(CENT),
                savings_rate=_ratio(net(m), income.get(m, ZERO)) if in_history(m) else None,
                net_trend=trend,
                before_history=not in_history(m),
                partial=m == current,
                by_spending_type=breakdown(m),
                saved=saved.get(m, ZERO).quantize(CENT),
            )
        )

    # 2. The savings rate beside the last 6 and 12 months.
    def rate_over(n: int) -> tuple[Optional[Decimal], int]:
        keys = [k for k in (add_months(shown, -i) for i in range(n)) if in_history(k)]
        total_in = sum((income.get(k, ZERO) for k in keys), ZERO)
        total_net = sum((net(k) for k in keys), ZERO)
        return _ratio(total_net, total_in), len(keys)

    avg6, n6 = rate_over(BASELINE_MONTHS)
    avg12, n12 = rate_over(CHART_MONTHS)
    savings = SavingsSummary(
        rate=_ratio(net(shown), income.get(shown, ZERO)) if in_history(shown) else None,
        average_6=avg6,
        months_6=n6,
        average_12=avg12,
        months_12=n12,
    )

    # 3. This month against the average of the months before it.
    comparison: Optional[AverageComparison] = None
    baseline = [k for k in (add_months(shown, -i) for i in range(1, BASELINE_MONTHS + 1)) if in_history(k)]
    if baseline and in_history(shown):
        n = Decimal(len(baseline))
        actual = consumed.get(shown, ZERO)
        average = sum((consumed.get(k, ZERO) for k in baseline), ZERO) / n
        categories = {c for (m, c) in by_category if m == shown or m in baseline}
        names = {
            c.id: c.name
            for c in (
                await session.execute(select(Category).where(Category.id.in_(categories or {uuid.uuid4()})))
            ).scalars()
        }
        drivers: list[ConsumptionDriver] = []
        for c in categories:
            now = by_category.get((shown, c), ZERO)
            usual = sum((by_category.get((k, c), ZERO) for k in baseline), ZERO) / n
            if now.quantize(CENT) == usual.quantize(CENT):
                continue
            spent = [i for i in shown_items.get(c, []) if i.signed < 0]
            top = max(spent, key=lambda i: -i.signed, default=None)
            drivers.append(
                ConsumptionDriver(
                    category_id=c,
                    category_name=names.get(c, ""),
                    actual=now.quantize(CENT),
                    average=usual.quantize(CENT),
                    difference=(now - usual).quantize(CENT),
                    count=counts.get((shown, c), 0),
                    average_count=(
                        Decimal(sum(counts.get((k, c), 0) for k in baseline)) / n
                    ).quantize(Decimal("0.1")),
                    top=DriverTransaction(
                        name=top.name,
                        amount=(-top.signed).quantize(CENT),
                        date=top.on,
                        installments=top.installments,
                        on_card=top.on_card,
                    )
                    if top
                    else None,
                )
            )
        drivers.sort(key=lambda d: (-abs(d.difference), d.category_name))
        listed, rest = drivers[:DRIVERS_SHOWN], drivers[DRIVERS_SHOWN:]
        if rest:
            listed.append(
                ConsumptionDriver(
                    category_name="",
                    actual=sum((d.actual for d in rest), ZERO),
                    average=sum((d.average for d in rest), ZERO),
                    difference=sum((d.difference for d in rest), ZERO),
                )
            )
        comparison = AverageComparison(
            months=len(baseline),
            average=average.quantize(CENT),
            actual=actual.quantize(CENT),
            difference=(actual - average).quantize(CENT),
            share=_ratio(actual - average, average),
            drivers=listed,
        )

    # 3b. Essential living and what could be cut, and what was set aside (ADR 0119).
    spending_types, saved_summary = await _spending_and_saved(
        session, workspace_id, currency, today, shown, baseline, consumed, by_type, net,
        saved, into_assets, in_history(shown), unconverted,
    )

    # 4. Where the net has been going.
    trend: Optional[NetTrend] = None
    if in_history(shown) and in_history(add_months(shown, -1)):
        falls = rises = 0
        m = shown
        while in_history(add_months(m, -1)):
            before = net(add_months(m, -1))
            if net(m) < before and not rises:
                falls += 1
            elif net(m) > before and not falls:
                rises += 1
            else:
                break
            m = add_months(m, -1)
        streak = max(falls, rises)
        direction = (
            TrendDirection.FALLING if falls >= 2 else TrendDirection.RISING if rises >= 2 else TrendDirection.STEADY
        )
        last3 = [add_months(shown, -i) for i in range(TREND_MONTHS)]
        prev3 = [add_months(shown, -i) for i in range(TREND_MONTHS, 2 * TREND_MONTHS)]
        whole = all(in_history(k) for k in last3 + prev3)

        def avg(keys: list[date], of: dict[date, Decimal]) -> Decimal:
            return sum((of.get(k, ZERO) for k in keys), ZERO) / len(keys)

        trend = NetTrend(
            direction=direction,
            streak=streak if direction != TrendDirection.STEADY else 0,
            streak_start=m if direction != TrendDirection.STEADY else None,
            streak_from=net(m).quantize(CENT) if direction != TrendDirection.STEADY else None,
            net_now=net(shown).quantize(CENT),
            consumption_3=avg(last3, consumed).quantize(CENT) if whole else None,
            consumption_prev_3=avg(prev3, consumed).quantize(CENT) if whole else None,
            consumption_change=_ratio(avg(last3, consumed) - avg(prev3, consumed), avg(prev3, consumed))
            if whole
            else None,
            income_change=_ratio(avg(last3, income) - avg(prev3, income), avg(prev3, income)) if whole else None,
        )

    # 5. The months that weigh, from the closed months.
    seasonality = await _seasonality(
        session, first_month, last_closed, income, consumed, by_category
    )

    # 6. What was consumed on the cards and has not left the accounts yet.
    bridge = await _bridge(session, workspace_id, today)

    return IncomeConsumptionResponse(
        workspace_id=workspace_id,
        currency=currency,
        today=today,
        month=shown,
        first_month=first_month,
        months=months_out,
        savings=savings,
        comparison=comparison,
        trend=trend,
        seasonality=seasonality,
        bridge=bridge,
        spending_types=spending_types,
        saved=saved_summary,
        unconverted_currencies=sorted(unconverted),
    )


async def _spending_and_saved(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    currency: str,
    today: date,
    shown: date,
    baseline: list[date],
    consumed: dict[date, Decimal],
    by_type: dict[tuple[date, str], Decimal],
    net,
    saved: dict[date, Decimal],
    into_assets: dict[date, Decimal],
    shown_in_history: bool,
    unconverted: set[str],
) -> tuple[Optional[SpendingTypeSummary], Optional[SavedSummary]]:
    if not shown_in_history:
        return None, None

    def kinds(m: date, *names: str) -> Decimal:
        return sum((by_type.get((m, k), ZERO) for k in names), ZERO)

    def average(of) -> Optional[Decimal]:
        if not baseline:
            return None
        return sum((of(k) for k in baseline), ZERO) / len(baseline)

    essential = ("fixed", "essential_variable")
    cut = ("reducible", "cuttable")
    essential_avg = average(lambda k: kinds(k, *essential))
    cut_avg = average(lambda k: kinds(k, *cut))
    # The shares read the baseline when there is one, so one odd month does
    # not swing them; the month alone otherwise.
    window = baseline or [shown]
    window_consumed = sum((consumed.get(k, ZERO) for k in window), ZERO)
    untyped_window = sum((kinds(k, "untyped") for k in window), ZERO)

    liquid: Optional[Decimal] = None
    months_covered: Optional[Decimal] = None
    accounts = await account_service.get_accounts(session, workspace_id)
    if any(a["type"] in _LIQUID_ACCOUNT_TYPES for a in accounts):
        balance, _, missing = await liquid_and_card_balances(session, accounts, currency, today)
        unconverted |= missing
        liquid = balance.quantize(CENT)
        if essential_avg and essential_avg > 0:
            months_covered = (max(balance, ZERO) / essential_avg).quantize(Decimal("0.1"))

    types = SpendingTypeSummary(
        essential=kinds(shown, *essential).quantize(CENT),
        essential_average=essential_avg.quantize(CENT) if essential_avg is not None else None,
        essential_share=_ratio(sum((kinds(k, *essential) for k in window), ZERO), window_consumed),
        cut_potential=kinds(shown, *cut).quantize(CENT),
        cut_potential_average=cut_avg.quantize(CENT) if cut_avg is not None else None,
        cut_potential_share=_ratio(sum((kinds(k, *cut) for k in window), ZERO), window_consumed),
        untyped=kinds(shown, "untyped").quantize(CENT),
        untyped_share=_ratio(untyped_window, window_consumed),
        months=len(baseline),
        liquid_balance=liquid,
        emergency_months=months_covered,
    )
    saved_avg = average(lambda k: saved.get(k, ZERO))
    left = net(shown)
    saved_summary = SavedSummary(
        amount=saved.get(shown, ZERO).quantize(CENT),
        average=saved_avg.quantize(CENT) if saved_avg is not None else None,
        months=len(baseline),
        into_assets=into_assets.get(shown, ZERO).quantize(CENT),
        share_of_net=_ratio(saved.get(shown, ZERO), left) if left > 0 else None,
    )
    return types, saved_summary


async def _seasonality(
    session: AsyncSession,
    first_month: Optional[date],
    last_closed: date,
    income: dict[date, Decimal],
    consumed: dict[date, Decimal],
    by_category: dict[tuple[date, uuid.UUID], Decimal],
) -> Seasonality:
    closed = _month_range(first_month, last_closed) if first_month and first_month <= last_closed else []
    history = len(closed)
    if history < SEASON_REQUIRED:
        recorded = {m.month for m in closed}
        return Seasonality(
            state=SeasonalityState.WAITING,
            history_months=history,
            required_months=SEASON_REQUIRED,
            shown_from=add_months(first_month, SEASON_REQUIRED) if first_month else None,
            months=[SeasonalMonth(month=n, recorded=n in recorded) for n in range(1, 13)],
        )

    years = SEASON_YEARS_FROM if history >= SEASON_YEARS_FROM else SEASON_REQUIRED
    window = closed[-years:]
    typical = Decimal(str(statistics.median(consumed.get(m, ZERO) for m in window)))
    typical_in = Decimal(str(statistics.median(income.get(m, ZERO) for m in window)))
    category_ids = {c for (m, c) in by_category if m in window}
    category_mean = {
        c: sum((by_category.get((m, c), ZERO) for m in window), ZERO) / len(window) for c in category_ids
    }
    names = {
        c.id: c.name
        for c in (
            await session.execute(select(Category).where(Category.id.in_(category_ids or {uuid.uuid4()})))
        ).scalars()
    }

    out: list[SeasonalMonth] = []
    for n in range(1, 13):
        keys = [m for m in window if m.month == n]
        spent = sum((consumed.get(m, ZERO) for m in keys), ZERO) / len(keys)
        came_in = sum((income.get(m, ZERO) for m in keys), ZERO) / len(keys)
        above = sorted(
            (
                (sum((by_category.get((m, c), ZERO) for m in keys), ZERO) / len(keys) - category_mean[c], c)
                for c in category_ids
            ),
            key=lambda pair: (-pair[0], names.get(pair[1], "")),
        )
        out.append(
            SeasonalMonth(
                month=n,
                recorded=True,
                consumption=spent.quantize(CENT),
                share=_ratio(spent - typical, typical),
                extra=(spent - typical).quantize(CENT),
                income_share=_ratio(came_in - typical_in, typical_in),
                years=len(keys),
                categories=[names.get(c, "") for v, c in above[:SEASON_CATEGORIES] if v > 0],
            )
        )
    return Seasonality(
        state=SeasonalityState.YEARS if years == SEASON_YEARS_FROM else SeasonalityState.ONE_YEAR,
        history_months=history,
        required_months=SEASON_REQUIRED,
        typical=typical.quantize(CENT),
        months=out,
    )


async def _bridge(session: AsyncSession, workspace_id: uuid.UUID, today: date) -> Optional[ConsumptionBridge]:
    """The cards' bills as the cash plan reads them: of each, what was already
    bought (the whole bill once it closed; before that, what the card holds
    and the installments already bought that fall on it)."""
    plan = await build_cash_plan(session, workspace_id, months=BRIDGE_MONTHS, reference_date=today)
    if not plan.bills:
        return None
    next_bill: dict[uuid.UUID, BridgeBill] = {}
    later = ZERO
    later_until: Optional[date] = None
    for bill in sorted(plan.bills, key=lambda b: b.due_date):
        bought = bill.posted + bill.installments if bill.estimated else bill.amount
        if bill.account_id not in next_bill:
            next_bill[bill.account_id] = BridgeBill(
                account_id=bill.account_id,
                account_name=bill.account_name,
                due_date=bill.due_date,
                bought=bought.quantize(CENT),
                amount=bill.amount,
                estimated=bill.estimated,
            )
        elif bill.installments > 0:
            later += bill.installments
            later_until = bill.due_date
    bills = [b for b in next_bill.values() if b.bought > 0]
    total = sum((b.bought for b in bills), ZERO) + later
    if total <= 0:
        return None
    return ConsumptionBridge(
        total=total.quantize(CENT),
        bills=sorted(bills, key=lambda b: b.due_date),
        later_installments=later.quantize(CENT),
        later_until=later_until,
    )
