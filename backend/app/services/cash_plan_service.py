"""The cash plan: the money in the accounts, day by day and month by month.

It answers "how much will I have to pay the bills?", so it starts from the
liquid accounts (checking, savings, wallet) and leaves card debt out of the
balance. A card reaches the accounts the way it does in real life: as its
bill, on the bill's due date. Each bill still to come is estimated from what
is already known about the card (ADR 0079):

- what the card already holds for that bill;
- the installments still to come that land on it;
- the card's active subscriptions charged before it closes;
- the card's typical spending outside installments and subscriptions, for
  the days of the cycle still ahead.

Around the bills come the dated flows of the accounts themselves (manual
recurring records and detected patterns, the paycheck included even when its
day moves) and the accounts' own typical income and spending, spread over the
days. A category with a budget for a month is planned by that budget instead
of its average, what already has a date in it counting toward it (ADR 0080).
"""

import calendar
from dataclasses import dataclass
import re
import uuid
from collections.abc import Callable
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.view_cache import shared_result
from app.core.config import get_settings
from app.models.account import Account
from app.models.asset import Asset
from app.models.category import Category
from app.models.payee import Payee
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.workspace import Workspace
from app.schemas.forecast import (
    CashPlanCategoryAmount,
    CashPlanDoneLine,
    CashPlanSheetItem,
    CashPlanSheetLine,
    CardRecurringKindEnum,
    CashPlanBill,
    CashPlanBudgetLine,
    CashPlanDaily,
    CashPlanDay,
    CashPlanEvent,
    CashPlanEventKind,
    CashPlanMonth,
    CashPlanReceivable,
    CashPlanResponse,
    DetectedRecurringItem,
    FlowDirectionEnum,
    SubscriptionStatusEnum,
)
from app.services._query_filters import counts_as_done, without_payload
from app.services import account_service, budget_service, person_receivable_service, recurring_detector_service
from app.services.card_recurring_service import brand_key, detect_card_recurring
from app.services.cashflow_forecast_service import (
    _FREQUENCY_TO_CADENCE,
    _LIQUID_ACCOUNT_TYPES,
    _date_matches_cadence,
    _matches_manual_rule,
    _sample_categories,
    _semimonthly_payroll_duplicates,
    liquid_and_card_balances,
)
from app.services.credit_card_service import close_date_for_bill, compute_effective_date
from app.services.fx_rate_service import convert_or_none
from app.services.installment_overview_service import _installment, pending_installments
from app.services.loan_schedule import add_months
from app.services.recurring_transaction_service import get_occurrences_in_range
from app.services.reserve_contribution_service import RESERVE_EXTERNAL_PREFIX

TYPICAL_WINDOW_DAYS = 90
DETECTION_LOOKBACK_DAYS = 180
# How far back a category's own history says whether it is income or spending.
DIRECTION_LOOKBACK_DAYS = 180
# A card with no close and due days is read as closing at the turn of the
# month and due on this day of the next one, and flagged as assumed.
ASSUMED_CLOSE_DAY = 1
ASSUMED_DUE_DAY = 10
# Paying a card bill from an account, or the payment arriving on the card:
# money moving between two of the person's own accounts, not spending.
_BILL_PAYMENT = re.compile(
    r"fatura|pagamento\s+(de\s+)?cart|pagto\s+cart|pagamento\s+recebido|inclus[aã]o\s+de\s+pagamento"
    r"|credit\s*card\s+payment|card\s+payment|payment\s+(thank|received)",
    re.IGNORECASE,
)
CENT = Decimal("0.01")
ZERO = Decimal("0")


def _is_bill_payment(name: Optional[str]) -> bool:
    return bool(name and _BILL_PAYMENT.search(name))


async def _payee_names(session: AsyncSession, workspace_id: uuid.UUID) -> dict[uuid.UUID, str]:
    """The workspace's payees by id: the name the person gave each one, which
    the bank's text on the transaction (a CPF, a raw descriptor) does not
    follow when a payee is renamed."""
    return {
        payee_id: name
        for payee_id, name in (
            await session.execute(select(Payee.id, Payee.name).where(Payee.workspace_id == workspace_id))
        ).all()
    }


def _shown_name(tx: Transaction, payee_names: dict[uuid.UUID, str]) -> str:
    return (payee_names.get(tx.payee_id) if tx.payee_id else None) or tx.payee or tx.description or ""


# Words a card's name shares with any bank's bill and tell nothing apart.
_GENERIC_CARD_WORDS = frozenset(
    {"banco", "bank", "sa", "s", "a", "de", "do", "da", "cartao", "cartão", "credito", "crédito", "credit",
     "card", "fatura", "pagamento", "pagto", "visa", "mastercard", "master", "elo", "the", "of"}
)


def _name_words(name: Optional[str]) -> set[str]:
    return {w for w in re.findall(r"\w+", (name or "").lower()) if w not in _GENERIC_CARD_WORDS}


def _month_end(d: date) -> date:
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def _clamp(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


class _Card:
    def __init__(self, account: Account):
        self.account = account
        self.assumed = not (account.statement_close_day and account.payment_due_day)
        self.close_day: int = ASSUMED_CLOSE_DAY if self.assumed else (account.statement_close_day or ASSUMED_CLOSE_DAY)
        self.due_day: int = ASSUMED_DUE_DAY if self.assumed else (account.payment_due_day or ASSUMED_DUE_DAY)

    @property
    def name(self) -> str:
        return self.account.display_name or self.account.name

    def due_for(self, charged_on: date) -> date:
        return compute_effective_date(charged_on, self.close_day, self.due_day)

    def bill_of(self, tx: Transaction) -> date:
        """The due date of the bill a card row belongs to: the stored one when
        the card has cycle days (it honours bank bills and manual overrides),
        else the assumed cycle."""
        if not self.assumed and tx.effective_date:
            return tx.effective_date
        return self.due_for(tx.date)

    def close_of(self, due: date) -> date:
        return close_date_for_bill(due, self.close_day)


@dataclass(frozen=True)
class ProjectedInstallment:
    """An installment still to come and the bill it lands on."""

    account_id: uuid.UUID
    bill_due: date  # the due date of that bill, on the card's own calendar
    charged_on: date  # a day inside that bill's cycle
    number: int
    total: int
    row: Transaction  # the latest row seen: its amount and currency repeat
    late: bool  # its expected bill is already closed and it did not come


async def projected_card_installments(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    cards: dict[uuid.UUID, "_Card"],
    today: date,
) -> list[ProjectedInstallment]:
    """Where each installment still to come lands, one per bill.

    The first one lands on the bill after the bill the latest row sits on,
    whatever the closing day says about its purchase date; each next one on
    the bill after that, so a purchase never charges twice on one bill. An
    installment whose bill already closed without it is late, not gone: it
    waits on the first bill still open, and the ones after it follow.
    """
    projected: list[ProjectedInstallment] = []
    chain: dict[tuple[uuid.UUID, uuid.UUID], date] = {}  # (card, latest row) -> bill of the previous installment
    for item in await pending_installments(session, workspace_id, today):
        card = cards.get(item.account_id)
        if card is None:
            continue
        key = (item.account_id, item.latest.id)
        previous = chain.get(key) or card.bill_of(item.latest)
        bill = card.due_for(card.close_of(previous))
        open_bill = card.due_for(today)
        late = bill < open_bill
        if late:
            bill = open_bill
        chain[key] = bill
        inside = card.close_of(bill) - timedelta(days=1)
        charged_on = item.expected_on if item.expected_on > today and card.due_for(item.expected_on) == bill else inside
        projected.append(
            ProjectedInstallment(
                account_id=item.account_id,
                bill_due=bill,
                charged_on=charged_on,
                number=item.number,
                total=item.total,
                row=item.latest,
                late=late,
            )
        )
    return projected


async def budget_by_month(
    session: AsyncSession, workspace_id: uuid.UUID, currency: str, month_keys: list[date]
) -> tuple[dict[date, dict[tuple[uuid.UUID, str], Decimal]], dict[date, dict[tuple[uuid.UUID, str], Decimal]]]:
    """The budget of each month, by (category, direction), in ``currency``,
    and the part of each that the person said is paid on a card.

    The direction is `auto` for a budget that follows its category's side,
    `inflow` or `outflow` for a category with separate directions (ADR 0107).
    A limit for that month alone wins over the recurring one, as on the
    budgets page, and a budget on a side its category does not keep is left
    out, as there. Categories that move money rather than earn or spend it
    (transfers, ignored) have no place in the plan, unless such a category
    shows money in and out apart: its budget plans what is invested and what
    comes back from investments (ADR 0107).
    """
    excluded = set(
        (
            await session.execute(
                select(Category.id).where(
                    Category.workspace_id == workspace_id,
                    (
                        (Category.treat_as_transfer.is_(True)) & (Category.separate_directions.is_(False))
                    ) | (Category.is_ignored.is_(True)),
                )
            )
        ).scalars()
    )
    out: dict[date, dict[tuple[uuid.UUID, str], Decimal]] = {}
    on_card: dict[date, dict[tuple[uuid.UUID, str], Decimal]] = {}
    for m in month_keys:
        planned: dict[tuple[uuid.UUID, str], Decimal] = {}
        card_part: dict[tuple[uuid.UUID, str], Decimal] = {}
        for (key, direction), row in (await budget_service.budgets_in_effect(session, workspace_id, m)).items():
            category_id = uuid.UUID(key)
            amount = row.amount
            if category_id in excluded or amount is None or amount <= 0:
                continue
            side = (category_id, direction)
            planned[side] = await budget_service.amount_in_currency(
                session, Decimal(str(amount)), row.currency, currency, m
            )
            card = Decimal(str(row.card_amount or 0))
            if card > 0 and direction != "inflow":
                card_part[side] = planned[side] * min(card / Decimal(str(amount)), Decimal(1))
        out[m] = planned
        on_card[m] = card_part
    return out, on_card


async def investment_categories(session: AsyncSession, workspace_id: uuid.UUID) -> set[uuid.UUID]:
    """Categories that move money rather than earn or spend it, planned in
    the budget all the same: a transfer-like category with separate
    directions, such as money invested and money back from investments
    (ADR 0107)."""
    return set(
        (
            await session.execute(
                select(Category.id).where(
                    Category.workspace_id == workspace_id,
                    Category.treat_as_transfer.is_(True),
                    Category.separate_directions.is_(True),
                    Category.is_ignored.is_(False),
                )
            )
        ).scalars()
    )


async def moved(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    currency: str,
    account_ids: set[uuid.UUID],
    start: date,
    end: date,
    unconverted: set[str],
    category_ids: Optional[set[uuid.UUID]] = None,
    as_of: Optional[date] = None,
) -> list[tuple[Transaction, Decimal, uuid.UUID]]:
    """The parts in the investment categories (`investment_categories`) of
    the transactions in ``account_ids`` between ``start`` and ``end`` on
    their reporting period, each signed (in minus out) in ``currency``, with
    its category. A row split across categories counts part by part.

    They count toward no P&L, so the reports' readers leave them out; read
    here only from the accounts and cards, the money the person spends from,
    so the other leg of a move into an investment account is not counted.
    What counts is what :func:`counts_as_done` counts on ``as_of`` (today by
    default), card purchases still pending included (ADR 0131).
    """
    from app.services.budget_report_service import _period_col

    ids = await investment_categories(session, workspace_id) if category_ids is None else category_ids
    ids = ids & await investment_categories(session, workspace_id)
    if not ids or not account_ids or start > end:
        return []
    parts = recurring_detector_service.category_parts(workspace_id, pnl=False)
    rows = (
        await session.execute(
            select(Transaction, parts.c.amount, parts.c.category_id).options(without_payload())
            .join(parts, parts.c.transaction_id == Transaction.id)
            .where(
                Transaction.workspace_id == workspace_id,
                Transaction.account_id.in_(account_ids),
                parts.c.category_id.in_(ids),
                Transaction.is_ignored.is_(False),
                Transaction.source != "opening_balance",
                counts_as_done(as_of or app_today()),
                _period_col() >= start,
                _period_col() <= end,
            )
            .order_by(_period_col(), Transaction.date, Transaction.created_at)
        )
    ).all()
    out: list[tuple[Transaction, Decimal, uuid.UUID]] = []
    for tx, amount, part_category in rows:
        value = await recurring_detector_service.amount_in_currency(session, tx, currency, Decimal(str(amount)))
        if value is None:
            unconverted.add(tx.currency)
            continue
        out.append((tx, value if tx.type == "credit" else -value, part_category))
    return out


async def moved_by_side(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    currency: str,
    account_ids: set[uuid.UUID],
    start: date,
    end: date,
    unconverted: set[str],
) -> dict[tuple[uuid.UUID, str], Decimal]:
    """`moved`, whole by (category, `inflow` or `outflow`)."""
    out: dict[tuple[uuid.UUID, str], Decimal] = defaultdict(Decimal)
    for _, signed, category_id in await moved(session, workspace_id, currency, account_ids, start, end, unconverted):
        out[(category_id, "inflow" if signed > 0 else "outflow")] += abs(signed)
    return out


async def zeroed_by_month(
    session: AsyncSession, workspace_id: uuid.UUID, month_keys: list[date]
) -> dict[date, set[uuid.UUID]]:
    """The categories each month whose budget was set to zero: taken out of
    the budget on purpose, so the plan expects nothing there that month
    rather than the category's average.

    A category with separate directions is zeroed when every side it has a
    budget on is zero; a budget on a side the category does not keep is
    left out, as the budgets page leaves it out (ADR 0107)."""
    out: dict[date, set[uuid.UUID]] = {}
    for m in month_keys:
        amounts: dict[str, list[Decimal]] = defaultdict(list)
        for (key, _), row in (await budget_service.budgets_in_effect(session, workspace_id, m)).items():
            if row.amount is not None:
                amounts[key].append(Decimal(str(row.amount)))
        out[m] = {uuid.UUID(key) for key, values in amounts.items() if all(v <= 0 for v in values)}
    return out


async def budget_history(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    currency: str,
    today: date,
    month_start: date,
    account_ids: set[uuid.UUID],
    paid_from: set[uuid.UUID],
    unconverted: set[str],
    month_sides: Optional[dict[tuple[uuid.UUID, str], Decimal]] = None,
) -> tuple[dict[uuid.UUID, str], set[uuid.UUID], dict[uuid.UUID, Decimal]]:
    """What the categories' own history says, for planning by budget.

    Returns their names; which are income (more comes in than goes out over
    the last months, or, with no history, most of their group's categories
    do); and the net of each this month so far (in minus out) in the
    ``paid_from`` accounts: a card purchase reaches them with next month's
    bill, not in this month's budget. ``month_sides``, when given, takes the
    same month whole by side, (category, `inflow` or `outflow`): what came in
    and what went out, for a category with separate directions (ADR 0107).
    """
    categories = list(
        (await session.execute(select(Category).where(Category.workspace_id == workspace_id))).scalars()
    )
    names = {c.id: c.name for c in categories}
    reportable = recurring_detector_service.category_parts(workspace_id)
    rows = (
        await session.execute(
            select(Transaction, reportable.c.amount, reportable.c.category_id).options(without_payload())
            .join(reportable, reportable.c.transaction_id == Transaction.id)
            .where(
                Transaction.workspace_id == workspace_id,
                Transaction.source != "opening_balance",
                counts_as_done(today),
                reportable.c.category_id.isnot(None),
                Transaction.date >= today - timedelta(days=DIRECTION_LOOKBACK_DAYS),
                Transaction.date <= today,
                Transaction.account_id.in_(account_ids or {uuid.uuid4()}),
            )
        )
    ).all()
    net: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
    month_actual: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
    for tx, amount, part_category in rows:
        if _is_bill_payment(tx.payee or tx.description):
            continue
        value = await recurring_detector_service.amount_in_currency(session, tx, currency, Decimal(str(amount)))
        if value is None:
            unconverted.add(tx.currency)
            continue
        signed = value if tx.type == "credit" else -value
        net[part_category] += signed
        if tx.date >= month_start and tx.account_id in paid_from:
            month_actual[part_category] += signed
            if month_sides is not None:
                month_sides[(part_category, "inflow" if tx.type == "credit" else "outflow")] += value
    group_votes: dict[Optional[uuid.UUID], int] = defaultdict(int)
    for c in categories:
        if net.get(c.id, ZERO) != 0 and c.group_id is not None:
            group_votes[c.group_id] += 1 if net[c.id] > 0 else -1
    income: set[uuid.UUID] = set()
    for c in categories:
        value = net.get(c.id, ZERO)
        if value > 0 or (value == 0 and c.group_id is not None and group_votes.get(c.group_id, 0) > 0):
            income.add(c.id)
    return names, income, month_actual


# A category that moved at least this much this month lists its transactions.
ITEMIZE_FROM = Decimal("1000")
HABIT_BLOCKS = 3
# A one-off leaves the averages only from this share of the window's habitual
# spending (about 1.5% of a month's): a R$ 1,700 car service in a household
# that spends R$ 30,000 a month leaves, a R$ 30 gift stays.
ONE_OFF_SHARE = Decimal("0.005")
# A category whose one largest purchase is at least this share of what it spent
# in the window is a one-off even when something small came in another month
# (a car service and a bulb a month later).
ONE_PURCHASE_SHARE = Decimal("0.75")


def _habitual(spent_on: list[tuple[date, Decimal]], today: date) -> bool:
    """Whether spending on these days is a habit: some in at least two of the
    three 30-day blocks of the averaging window, counted back from today, and
    not most of it in one purchase."""
    block = TYPICAL_WINDOW_DAYS // HABIT_BLOCKS
    blocks = {min(((today - d).days - 1) // block, HABIT_BLOCKS - 1) for d, _ in spent_on}
    total = sum((v for _, v in spent_on), ZERO)
    largest = max((v for _, v in spent_on), default=ZERO)
    return len(blocks) >= 2 and largest < total * ONE_PURCHASE_SHARE


BILL_MATCH_DAYS = 5


async def _card_credits(
    session: AsyncSession, workspace_id: uuid.UUID, card_ids: set[uuid.UUID], month_start: date, today: date
) -> list[tuple[uuid.UUID, date, Decimal]]:
    """Credits on the cards around this month: the other side of a bill paid
    from an account and never linked to it."""
    if not card_ids:
        return []
    return [
        (account_id, on, abs(amount))
        for account_id, on, amount in (
            await session.execute(
                select(Transaction.account_id, Transaction.date, Transaction.amount).where(
                    Transaction.workspace_id == workspace_id,
                    Transaction.account_id.in_(card_ids),
                    Transaction.type == "credit",
                    Transaction.date >= month_start - timedelta(days=BILL_MATCH_DAYS),
                    Transaction.date <= today + timedelta(days=BILL_MATCH_DAYS),
                )
            )
        ).all()
    ]


def _card_paid_by(tx: Transaction, card_credits: list[tuple[uuid.UUID, date, Decimal]]) -> Optional[uuid.UUID]:
    """The card that got this payment: a credit of the same amount, closest in time."""
    amount = abs(tx.amount)
    near = [
        (abs((on - tx.date).days), account_id)
        for account_id, on, credit in card_credits
        if credit == amount and abs((on - tx.date).days) <= BILL_MATCH_DAYS
    ]
    return min(near)[1] if near else None


@dataclass
class MonthInputs:
    """What ``_month_so_far`` reads for a span of days, loaded once so a run
    of months (the history) does not read it again for each."""

    rows: list[Transaction]
    other_side: dict[uuid.UUID, set[uuid.UUID]]
    transfer_categories: set[uuid.UUID]
    card_credits: list[tuple[uuid.UUID, date, Decimal]]


async def month_inputs(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    liquid_ids: set[uuid.UUID],
    card_ids: set[uuid.UUID],
    start: date,
    end: date,
) -> MonthInputs:
    if not liquid_ids:
        return MonthInputs([], {}, set(), [])
    rows = list(
        (
            await session.execute(
                select(Transaction).options(without_payload()).where(
                    Transaction.workspace_id == workspace_id,
                    Transaction.account_id.in_(liquid_ids),
                    Transaction.source != "opening_balance",
                    Transaction.status == "posted",
                    Transaction.is_ignored.is_(False),
                    Transaction.date >= start,
                    Transaction.date <= end,
                )
            )
        )
        .scalars()
        .all()
    )
    pair_ids = {t.transfer_pair_id for t in rows if t.transfer_pair_id is not None}
    other_side: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    if pair_ids:
        for pair_id, account_id in (
            await session.execute(
                select(Transaction.transfer_pair_id, Transaction.account_id).where(
                    Transaction.workspace_id == workspace_id, Transaction.transfer_pair_id.in_(pair_ids)
                )
            )
        ).all():
            if pair_id is not None:
                other_side[pair_id].add(account_id)
    transfer_categories = set(
        (
            await session.execute(
                select(Category.id).where(Category.workspace_id == workspace_id, Category.treat_as_transfer.is_(True))
            )
        ).scalars().all()
    )
    return MonthInputs(rows, other_side, transfer_categories, await _card_credits(session, workspace_id, card_ids, start, end))


async def _reserve_asset_ids(session: AsyncSession, asset_ids: set[uuid.UUID]) -> set[uuid.UUID]:
    """Which of `asset_ids` are bank reserves (ADR 0151); no query when none."""
    if not asset_ids:
        return set()
    return set(
        (
            await session.execute(
                select(Asset.id).where(
                    Asset.id.in_(asset_ids), Asset.external_id.like(f"{RESERVE_EXTERNAL_PREFIX}%")
                )
            )
        ).scalars()
    )


async def _month_so_far(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    currency: str,
    month_start: date,
    today: date,
    liquid_ids: set[uuid.UUID],
    cards: dict[uuid.UUID, "_Card"],
    category_names: dict[uuid.UUID, str],
    unconverted: set[str],
    bill_held: Callable[[uuid.UUID, date], list[CashPlanCategoryAmount]],
    payee_names: Optional[dict[uuid.UUID, str]] = None,
    bill_of_amount: Optional[Callable[[Decimal, date], Optional[uuid.UUID]]] = None,
    inputs: Optional["MonthInputs"] = None,
) -> tuple[Decimal, Decimal, list[CashPlanDoneLine], Decimal, Decimal]:
    """What already came into and went out of the accounts this month, up to
    today: the money itself, so a card's spending shows when its bill is paid.

    Besides the totals and the lines, it tells apart what of the money out was
    spending (bills paid and the categories that spend) and what was committed
    to an asset (a row linked to the asset it pays into, ADR 0090: a consortium,
    a property's installments). Money moved to investments or between one's own
    accounts is neither.

    A move between two of the accounts is neither. A bill paid to a known card
    is named after the card, with what the bill held by category
    (``bill_held``). A payment that is not linked to the card is still a bill
    when its name or its category says so, and its card is the one that got a
    credit of the same amount within ``BILL_MATCH_DAYS``; with none, the card
    whose bill due near that day adds up to the amount (``bill_of_amount``),
    else the one card whose name shares a word with the payment's (a payment
    to "BANCO C6 S.A." and a card named "C6 Carbon"). A category treated
    as a transfer nets what came in against what went out, so one's own money
    moved between accounts and never linked leaves nothing. The rest is
    grouped by category, and a category that moved at least ``ITEMIZE_FROM``
    lists its transactions.
    """
    if not liquid_ids:
        return ZERO, ZERO, [], ZERO, ZERO
    payee_names = payee_names or {}
    if inputs is None:
        inputs = await month_inputs(session, workspace_id, liquid_ids, set(cards), month_start, today)
    rows = [t for t in inputs.rows if month_start <= t.date <= today]
    other_side = inputs.other_side
    transfer_categories = inputs.transfer_categories
    card_credits = [
        c
        for c in inputs.card_credits
        if month_start - timedelta(days=BILL_MATCH_DAYS) <= c[1] <= today + timedelta(days=BILL_MATCH_DAYS)
    ]
    # (kind, card name, category, direction)
    totals: dict[tuple[str, Optional[str], Optional[uuid.UUID], FlowDirectionEnum], Decimal] = defaultdict(Decimal)
    paid_bills: dict[str, list[tuple[uuid.UUID, date]]] = defaultdict(list)
    items: dict[tuple[Optional[uuid.UUID], FlowDirectionEnum], list[CashPlanSheetItem]] = defaultdict(list)
    moved: dict[Optional[uuid.UUID], Decimal] = defaultdict(Decimal)  # transfer category: in minus out
    spending = ZERO
    committed = ZERO
    # A bank reserve is money put away, not committed (ADR 0202): what goes
    # into one is moved, like money moved to investments.
    reserve_ids = await _reserve_asset_ids(session, {t.asset_id for t in rows if t.asset_id is not None})
    for tx in rows:
        accounts_in_pair = other_side.get(tx.transfer_pair_id, set()) if tx.transfer_pair_id else set()
        if accounts_in_pair and accounts_in_pair <= liquid_ids:
            continue  # from one account to another: no money came or went
        value = await recurring_detector_service.amount_in_currency(session, tx, currency)
        if value is None:
            unconverted.add(tx.currency)
            continue
        direction = FlowDirectionEnum.INFLOW if tx.type == "credit" else FlowDirectionEnum.OUTFLOW
        paid_card = next((a for a in accounts_in_pair if a in cards), None)
        named_bill = direction == FlowDirectionEnum.OUTFLOW and (
            _is_bill_payment(tx.payee or tx.description)
            or _is_bill_payment(category_names.get(tx.category_id) if tx.category_id else None)
        )
        if paid_card is None and named_bill and not accounts_in_pair:
            paid_card = _card_paid_by(tx, card_credits)
            if paid_card is None and bill_of_amount is not None:
                paid_card = bill_of_amount(value, tx.date)
            if paid_card is None:
                words = _name_words(tx.payee) | _name_words(tx.description) | _name_words(payee_names.get(tx.payee_id) if tx.payee_id else None)
                named = [card_id for card_id, card in cards.items() if words & (_name_words(card.name) | _name_words(card.account.name))]
                if len(named) == 1:
                    paid_card = named[0]
        out = direction == FlowDirectionEnum.OUTFLOW
        if paid_card is not None:
            key = ("bill", cards[paid_card].name, None, direction)
            paid_bills[cards[paid_card].name].append((paid_card, tx.date))
            spending += value if out else ZERO
        elif named_bill:
            key = ("bill", _shown_name(tx, payee_names) or None, None, direction)
            spending += value if out else ZERO
        elif tx.category_id in transfer_categories or tx.asset_id in reserve_ids:
            moved[tx.category_id] += value if direction == FlowDirectionEnum.INFLOW else -value
            committed += value if out and tx.asset_id is not None and tx.asset_id not in reserve_ids else ZERO
            continue
        else:
            if out and tx.asset_id is not None:
                committed += value
            elif out:
                spending += value
            key = ("category", None, tx.category_id, direction)
            items[(tx.category_id, direction)].append(
                CashPlanSheetItem(date=tx.date, name=_shown_name(tx, payee_names), amount=value.quantize(CENT))
            )
        totals[key] += value
    for category_id, net in moved.items():
        if net.quantize(CENT) != 0:
            direction = FlowDirectionEnum.INFLOW if net > 0 else FlowDirectionEnum.OUTFLOW
            totals[("transfer", None, category_id, direction)] += abs(net)
    came = sum((v for (_, _, _, d), v in totals.items() if d == FlowDirectionEnum.INFLOW), ZERO)
    went = sum((v for (_, _, _, d), v in totals.items() if d == FlowDirectionEnum.OUTFLOW), ZERO)
    lines = [
        CashPlanDoneLine(
            kind=kind,
            name=(category_names.get(category_id) if category_id else None) if kind != "bill" else card,
            category_id=category_id,
            direction=direction,
            amount=v.quantize(CENT),
            lines=_bill_lines(paid_bills.get(card or "", []), bill_held) if kind == "bill" else [],
            items=sorted(items[(category_id, direction)], key=lambda i: (i.date, i.name))
            if kind == "category" and v >= ITEMIZE_FROM
            else [],
        )
        for (kind, card, category_id, direction), v in sorted(
            totals.items(), key=lambda kv: (kv[0][3] != FlowDirectionEnum.OUTFLOW, kv[0][0] != "bill", -kv[1])
        )
        if v.quantize(CENT) > 0
    ]
    return came.quantize(CENT), went.quantize(CENT), lines, spending.quantize(CENT), committed.quantize(CENT)


def _bill_lines(
    paid: list[tuple[uuid.UUID, date]], bill_held: Callable[[uuid.UUID, date], list[CashPlanCategoryAmount]]
) -> list[CashPlanCategoryAmount]:
    """What the bills paid on these days held, by category, added up."""
    total: dict[Optional[uuid.UUID], CashPlanCategoryAmount] = {}
    for card_id, paid_on in dict.fromkeys(paid):
        for line in bill_held(card_id, paid_on):
            if line.category_id in total:
                total[line.category_id].amount += line.amount
            else:
                total[line.category_id] = line.model_copy()
    return sorted(total.values(), key=lambda line: -line.amount)


async def _in(session: AsyncSession, amount: Decimal, from_currency: str, currency: str, on: date) -> Optional[Decimal]:
    value, _ = await convert_or_none(session, amount, from_currency, currency, on, allow_fetch=False)
    return value


def moved_in_lines(lines: list[CashPlanDoneLine]) -> Decimal:
    """What a month's done lines brought back from (positive) or sent to
    (negative) investments and other categories treated as transfers."""
    return sum(
        (line.amount if line.direction == FlowDirectionEnum.INFLOW else -line.amount
         for line in lines if line.kind == "transfer"),
        ZERO,
    )


async def build_cash_plan(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    months: int = 6,
    reference_date: Optional[date] = None,
    with_daily: bool = False,
) -> CashPlanResponse:
    """Kept per data version (ADR 0169): the plan, free to spend, Income ×
    Consumption's bridge and the cash flow report read the same one."""
    today = reference_date or app_today()
    return await shared_result(
        "cash_plan", workspace_id, {"months": months, "today": today, "daily": with_daily},
        lambda: _build_cash_plan(session, workspace_id, months, today, with_daily),
    )


async def _build_cash_plan(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    months: int,
    reference_date: date,
    with_daily: bool,
) -> CashPlanResponse:
    today = reference_date
    month_start = today.replace(day=1)
    horizon_end = _month_end(add_months(month_start, months - 1))
    workspace = await session.get(Workspace, workspace_id)
    currency = workspace.default_currency if workspace else get_settings().default_currency

    accounts = await account_service.get_accounts(session, workspace_id)
    available, card_debt, unconverted = await liquid_and_card_balances(session, accounts, currency, today)
    liquid_ids = {a["id"] for a in accounts if a["type"] in _LIQUID_ACCOUNT_TYPES}
    card_ids = {a["id"] for a in accounts if a["type"] == "credit_card"}
    card_balances = {a["id"]: Decimal(str(a["current_balance"])) for a in accounts if a["id"] in card_ids}
    cards: dict[uuid.UUID, _Card] = {}
    if card_ids:
        for account in (await session.execute(select(Account).where(Account.id.in_(card_ids)))).scalars():
            cards[account.id] = _Card(account)

    events: list[CashPlanEvent] = []
    # Charges still to come on each card, by kind: (charged on, amount).
    card_charges: dict[uuid.UUID, dict[str, list[tuple[date, Decimal]]]] = defaultdict(
        lambda: {"installments": [], "subscriptions": []}
    )
    # Charges with a date that land on a category, by month: what a budget
    # for that category already covers.
    dated: dict[tuple[date, uuid.UUID], Decimal] = defaultdict(Decimal)

    # Charges with a date on a card, by month and category: what a budget's
    # card part already covers.
    card_dated: dict[tuple[date, uuid.UUID], Decimal] = defaultdict(Decimal)

    def _card_dated(day: date, category_id: Optional[uuid.UUID], value: Decimal) -> None:
        if category_id is not None and day > today:
            card_dated[(day.replace(day=1), category_id)] += value

    # The same, by direction, for the categories with separate directions,
    # whose budget plans each side on its own (ADR 0107).
    dated_sides: dict[tuple[date, uuid.UUID, str], Decimal] = defaultdict(Decimal)

    def _dated(
        day: date, category_id: Optional[uuid.UUID], value: Decimal, direction: Optional[FlowDirectionEnum] = None
    ) -> None:
        if category_id is not None and day > today:
            dated[(day.replace(day=1), category_id)] += value
            if direction is not None:
                dated_sides[(day.replace(day=1), category_id, direction.value)] += value

    # 1. Manual recurring records. One on a card is part of that card's bill.
    rules = list(
        (
            await session.execute(
                select(RecurringTransaction).where(
                    RecurringTransaction.workspace_id == workspace_id,
                    RecurringTransaction.is_active.is_(True),
                )
            )
        ).scalars()
    )
    manual_rules: list[dict] = []
    # Categories a recurring income is filed under: income, whatever else they hold.
    income_rule_categories: set[uuid.UUID] = {
        r.category_id for r in rules if r.type == "credit" and r.category_id is not None
    }
    monthly_income_days: dict[tuple[uuid.UUID, str], list[tuple[int, Decimal]]] = {}
    # A recurring income whose row was generated but is still pending has not
    # reached the accounts: it is income still to come, not income done.
    pending_income_days: dict[uuid.UUID, set[date]] = defaultdict(set)
    if rules:
        for rid, tx_date in (
            await session.execute(
                select(Transaction.recurring_transaction_id, Transaction.date).where(
                    Transaction.workspace_id == workspace_id,
                    Transaction.recurring_transaction_id.in_([r.id for r in rules]),
                    Transaction.status == "pending",
                    Transaction.type == "credit",
                    Transaction.is_ignored.is_(False),
                    Transaction.date >= month_start,
                    Transaction.date <= today,
                )
            )
        ).all():
            pending_income_days[rid].add(tx_date)
    for rule in rules:
        direction = FlowDirectionEnum.INFLOW if rule.type == "credit" else FlowDirectionEnum.OUTFLOW
        amount = await _in(session, Decimal(str(rule.amount)), rule.currency, currency, today)
        name_key = (
            recurring_detector_service.normalize_merchant_name(rule.description).lower()
            if rule.description else ""
        )
        manual_rules.append(
            {
                "name_key": name_key,
                "merchant_key": (
                    recurring_detector_service.merchant_key(rule.description) if rule.description else ""
                ),
                "direction": direction,
                "amount": amount,
                "cadence": _FREQUENCY_TO_CADENCE.get(rule.frequency),
                "account_id": rule.account_id,
                "category_id": rule.category_id,
            }
        )
        if amount is None:
            unconverted.add(rule.currency)
            continue
        intended_day = rule.day_of_month or rule.start_date.day
        if (
            direction == FlowDirectionEnum.INFLOW
            and rule.account_id is not None
            and name_key
            and rule.frequency == "monthly"
            and (rule.end_date is None or rule.end_date > today)
        ):
            monthly_income_days.setdefault((rule.account_id, name_key), []).append((intended_day, amount))
        card_id = rule.account_id if rule.account_id in cards else None
        future = get_occurrences_in_range(
            start=rule.next_occurrence,
            frequency=rule.frequency,
            end_date=rule.end_date,
            range_start=today + timedelta(days=1),
            range_end=horizon_end + timedelta(days=1),
            intended_day=intended_day,
            weekend_adjustment=rule.weekend_adjustment,
        )
        for day in future:
            if card_id is not None:
                card_charges[card_id]["subscriptions"].append((day, amount))
                _card_dated(day, rule.category_id, amount)
            else:
                _dated(day, rule.category_id, amount, direction)
                events.append(
                    CashPlanEvent(
                        date=day,
                        name=rule.description or "",
                        kind=CashPlanEventKind.INCOME if direction == FlowDirectionEnum.INFLOW else CashPlanEventKind.RECURRING,
                        direction=direction,
                        amount=amount,
                        category_id=rule.category_id,
                        recurring_id=rule.id,
                        asset_id=rule.asset_id,
                    )
                )
        if card_id is None:
            # What already ran this month, for the agenda.
            for day in get_occurrences_in_range(
                start=rule.start_date,
                frequency=rule.frequency,
                end_date=rule.end_date,
                range_start=month_start,
                range_end=min(today, rule.next_occurrence - timedelta(days=1)) + timedelta(days=1),
                intended_day=intended_day,
                weekend_adjustment=rule.weekend_adjustment,
            ):
                if direction == FlowDirectionEnum.INFLOW and day in pending_income_days.get(rule.id, ()):
                    # Still pending: expected from tomorrow, on the day's own category.
                    coming = today + timedelta(days=1)
                    _dated(coming, rule.category_id, amount, direction)
                    events.append(
                        CashPlanEvent(
                            date=coming,
                            name=rule.description or "",
                            kind=CashPlanEventKind.INCOME,
                            direction=direction,
                            amount=amount,
                            category_id=rule.category_id,
                            recurring_id=rule.id,
                            asset_id=rule.asset_id,
                        )
                    )
                    continue
                events.append(
                    CashPlanEvent(
                        date=day,
                        name=rule.description or "",
                        kind=CashPlanEventKind.INCOME if direction == FlowDirectionEnum.INFLOW else CashPlanEventKind.RECURRING,
                        direction=direction,
                        amount=amount,
                        done=True,
                    )
                )

    # 1b. Rows already registered with a day ahead (a debit the person
    #     scheduled, a transfer booked for later), read from their own day, or
    #     from the competence date when one was set. A row a recurring
    #     transaction generated is left out: the record above counts it. A
    #     posted row whose bank date has passed is money already in the
    #     balance: a competence date ahead makes it count toward that month's
    #     budget, never move again.
    ahead_of_month: dict[tuple[date, Optional[uuid.UUID]], Decimal] = defaultdict(Decimal)  # income
    from app.services.budget_report_service import _period_col

    registered = (
        await session.execute(
            select(Transaction)
            .options(without_payload())
            .where(
                Transaction.workspace_id == workspace_id,
                Transaction.account_id.in_(liquid_ids or {uuid.uuid4()}),
                Transaction.is_ignored.is_(False),
                Transaction.source != "opening_balance",
                Transaction.recurring_transaction_id.is_(None),
                _period_col() > today,
                _period_col() <= horizon_end,
            )
        )
    ).scalars().all()
    for tx in registered:
        value = await recurring_detector_service.amount_in_currency(session, tx, currency, abs(Decimal(str(tx.amount))))
        if value is None:
            unconverted.add(tx.currency)
            continue
        day = tx.reporting_date_override or tx.date
        direction = FlowDirectionEnum.INFLOW if tx.type == "credit" else FlowDirectionEnum.OUTFLOW
        _dated(day, tx.category_id, value, direction)
        if tx.status == "posted" and tx.date <= today:
            if direction == FlowDirectionEnum.INFLOW:
                ahead_of_month[(day.replace(day=1), tx.category_id)] += value
            continue
        events.append(
            CashPlanEvent(
                date=day,
                name=tx.description or "",
                kind=CashPlanEventKind.INCOME if direction == FlowDirectionEnum.INFLOW else CashPlanEventKind.RECURRING,
                direction=direction,
                amount=value,
                category_id=tx.category_id,
                recurring_id=tx.recurring_transaction_id,
                asset_id=tx.asset_id,
            )
        )

    # 2. Patterns detected on the accounts. Cards are left to their bills.
    manual_ids = {r.id for r in rules}
    detected = await recurring_detector_service.detect_recurring_patterns(
        session,
        workspace_id,
        min_occurrences=2,
        lookback_days=DETECTION_LOOKBACK_DAYS,
        reference_date=today,
        exclude_recurring_ids=manual_ids,
        account_ids=liquid_ids,
        regular_gaps=True,
    )
    unconverted.update(detected.unconverted_currencies)
    payee_names = await _payee_names(session, workspace_id)
    # A detected pattern is shown under the payee's own name, as renamed.
    sample_payee: dict[uuid.UUID, Optional[uuid.UUID]] = {}
    sample_ids = [i.sample_transaction_ids[-1] for i in detected.items if i.sample_transaction_ids]
    if sample_ids:
        sample_payee = {
            tx_id: payee_id
            for tx_id, payee_id in (
                await session.execute(select(Transaction.id, Transaction.payee_id).where(Transaction.id.in_(sample_ids)))
            ).all()
        }

    def _item_name(item: DetectedRecurringItem) -> str:
        payee_id = sample_payee.get(item.sample_transaction_ids[-1]) if item.sample_transaction_ids else None
        return (payee_names.get(payee_id) if payee_id else None) or item.merchant_name

    # Money that goes both ways with one counterparty (a friend who pays
    # back, splitting a bill) is not a bill or an income with a day: neither
    # direction is planned on a date, and both stay in the averages.
    both_ways = {
        recurring_detector_service.merchant_key(i.merchant_name)
        for i in detected.items
        if i.direction == FlowDirectionEnum.INFLOW
    } & {
        recurring_detector_service.merchant_key(i.merchant_name)
        for i in detected.items
        if i.direction == FlowDirectionEnum.OUTFLOW
    }
    duplicates = await _semimonthly_payroll_duplicates(session, workspace_id, detected.items, monthly_income_days)
    detected_outflow_keys: set[str] = set()
    detected_events: set[int] = set()  # id() of the events guessed from a pattern
    detected_inflow_keys: set[str] = set()
    sample_categories = await _sample_categories(session, workspace_id, detected.items)
    for item in detected.items:
        if item.direction == FlowDirectionEnum.INFLOW and item.normalized_key in duplicates:
            continue
        category_ids = {item.category_id} if item.category_id else {
            category_id
            for tx_id in item.sample_transaction_ids
            for category_id in sample_categories.get(tx_id, ())
        }
        if any(_matches_manual_rule(item, rule, category_ids) for rule in manual_rules):
            continue
        if _is_bill_payment(item.merchant_name):
            # Paying a card: the bill below stands for it.
            continue
        if item.status not in (SubscriptionStatusEnum.ACTIVE, SubscriptionStatusEnum.PENDING):
            continue
        key = recurring_detector_service.merchant_key(item.merchant_name)
        if key in both_ways:
            continue
        name = _item_name(item)
        if item.direction == FlowDirectionEnum.OUTFLOW:
            detected_outflow_keys.add(key)
        else:
            detected_inflow_keys.add(key)
        kind = CashPlanEventKind.INCOME if item.direction == FlowDirectionEnum.INFLOW else CashPlanEventKind.RECURRING
        # A late one (its day moves, or it has not come yet) is expected tomorrow.
        late = item.next_expected_date <= today
        if late:
            _dated(today + timedelta(days=1), item.category_id, item.average_amount, item.direction)
            events.append(
                CashPlanEvent(
                    date=today + timedelta(days=1), name=name, kind=kind,
                    direction=item.direction, amount=item.average_amount, estimated=True,
                    category_id=item.category_id,
                )
            )
            detected_events.add(id(events[-1]))
        estimated = item.status == SubscriptionStatusEnum.PENDING or late
        day = today + timedelta(days=2 if late else 1)
        while day <= horizon_end:
            if day >= item.next_expected_date and _date_matches_cadence(day, item.next_expected_date, item.cadence):
                _dated(day, item.category_id, item.average_amount, item.direction)
                events.append(
                    CashPlanEvent(
                        date=day, name=name, kind=kind,
                        direction=item.direction, amount=item.average_amount, estimated=estimated,
                        category_id=item.category_id,
                    )
                )
                detected_events.add(id(events[-1]))
            day += timedelta(days=1)
        if month_start <= item.last_seen_date <= today:
            events.append(
                CashPlanEvent(
                    date=item.last_seen_date, name=name, kind=kind,
                    direction=item.direction, amount=item.average_amount, done=True,
                )
            )

    # 3. The accounts' typical spending outside what has a date.
    reportable = recurring_detector_service.pnl_transaction_amounts(workspace_id)
    window_start = today - timedelta(days=TYPICAL_WINDOW_DAYS)
    history = (
        await session.execute(
            select(Transaction, reportable.c.amount).options(without_payload())
            .join(reportable, reportable.c.transaction_id == Transaction.id)
            .where(
                and_(
                    Transaction.workspace_id == workspace_id,
                    Transaction.source != "opening_balance",
                    Transaction.date >= window_start,
                    Transaction.date < today,
                    Transaction.type == "debit",
                    Transaction.status == "posted",
                    Transaction.account_id.in_(liquid_ids or {uuid.uuid4()}),
                )
            )
        )
    ).all()
    spent = ZERO
    spent_by_cat: dict[Optional[uuid.UUID], Decimal] = defaultdict(Decimal)
    # The days each category was spent on, accounts and cards together, to
    # tell a habit from a one-off (see _habitual).
    spent_on: dict[Optional[uuid.UUID], list[tuple[date, Decimal]]] = defaultdict(list)
    for tx, amount in history:
        name = tx.payee or tx.description
        if tx.recurring_transaction_id in manual_ids or _is_bill_payment(name):
            continue
        if recurring_detector_service.merchant_key(name) in detected_outflow_keys:
            continue
        value = await recurring_detector_service.amount_in_currency(session, tx, currency, Decimal(str(amount)))
        if value is None:
            unconverted.add(tx.currency)
            continue
        spent += value
        spent_by_cat[tx.category_id] += value
        spent_on[tx.category_id].append((tx.date, value))

    # What came in without a regular day (profit shares, freelance, rent that
    # moves): its daily average over the same window, so income that does not
    # repeat on a clean cadence is not left out while the spending is not.
    earned_rows = (
        await session.execute(
            select(Transaction, reportable.c.amount).options(without_payload())
            .join(reportable, reportable.c.transaction_id == Transaction.id)
            .where(
                and_(
                    Transaction.workspace_id == workspace_id,
                    Transaction.source != "opening_balance",
                    Transaction.date >= window_start,
                    Transaction.date < today,
                    Transaction.type == "credit",
                    Transaction.status == "posted",
                    Transaction.account_id.in_(liquid_ids or {uuid.uuid4()}),
                )
            )
        )
    ).all()
    earned = ZERO
    earned_by_cat: dict[Optional[uuid.UUID], Decimal] = defaultdict(Decimal)
    # Paid back by a person with a day: projected on its own below (ADR 0175).
    paid_back = await person_receivable_service.paid_back_by_dated_people(session, workspace_id, window_start)
    for tx, amount in earned_rows:
        name = tx.payee or tx.description
        if tx.recurring_transaction_id in manual_ids:
            continue
        settled = paid_back.get(tx.id)
        if settled is not None and tx.amount:
            amount = Decimal(str(amount)) * max(Decimal(str(tx.amount)) - settled, ZERO) / Decimal(str(tx.amount))
        if recurring_detector_service.merchant_key(name) in detected_inflow_keys:
            continue
        value = await recurring_detector_service.amount_in_currency(session, tx, currency, Decimal(str(amount)))
        if value is None:
            unconverted.add(tx.currency)
            continue
        earned += value
        earned_by_cat[tx.category_id] += value
    daily_income = (earned / TYPICAL_WINDOW_DAYS).quantize(CENT)

    # 4. The card bills: what is known about each card.
    bills: list[CashPlanBill] = []
    posted: dict[tuple[uuid.UUID, date], Decimal] = defaultdict(Decimal)
    posted_by_cat: dict[tuple[uuid.UUID, date], dict[Optional[uuid.UUID], Decimal]] = defaultdict(
        lambda: defaultdict(Decimal)
    )
    # The installments among them.
    posted_installments: dict[tuple[uuid.UUID, date], dict[Optional[uuid.UUID], Decimal]] = defaultdict(
        lambda: defaultdict(Decimal)
    )
    typical_spent: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
    typical_by_cat: dict[uuid.UUID, dict[Optional[uuid.UUID], Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    # What was bought on the cards this month, by category.
    card_month_spent: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
    # The installments to come that have no row yet, for what people owe on them.
    projected_rows: list[tuple[date, Optional[date], Transaction]] = []
    if cards:
        for item in await projected_card_installments(session, workspace_id, cards, today):
            row, charged_on = item.row, item.charged_on
            card = cards[item.account_id]
            projected_rows.append((charged_on, None if card.assumed else card.close_of(item.bill_due), row))
            if charged_on <= horizon_end + timedelta(days=45):
                value = await recurring_detector_service.amount_in_currency(session, row, currency)
                if value is None:
                    unconverted.add(row.currency)
                    continue
                card_charges[item.account_id]["installments"].append((charged_on, value))
                _card_dated(charged_on, row.category_id, value)

        subscription_brands: dict[uuid.UUID, set[str]] = defaultdict(set)
        recurring_on_cards = await detect_card_recurring(session, workspace_id, reference_date=today)
        for sub in recurring_on_cards.items:
            if sub.kind != CardRecurringKindEnum.SUBSCRIPTION or sub.account_id not in cards:
                continue
            subscription_brands[sub.account_id].add(sub.brand)
            if not sub.is_active:
                continue
            k = 1
            while (charged_on := add_months(sub.last_seen_date, k)) <= horizon_end + timedelta(days=45):
                if charged_on > today:
                    card_charges[sub.account_id]["subscriptions"].append((charged_on, sub.monthly_cost))
                    _card_dated(charged_on, sub.category_id, sub.monthly_cost)
                k += 1

        card_rows = (
            await session.execute(
                select(Transaction, reportable.c.amount).options(without_payload())
                .outerjoin(reportable, reportable.c.transaction_id == Transaction.id)
                .where(
                    Transaction.workspace_id == workspace_id,
                    Transaction.account_id.in_(list(cards)),
                    Transaction.source != "opening_balance",
                    Transaction.is_ignored.is_(False),
                    Transaction.date >= min(window_start, add_months(month_start, -2)),
                )
            )
        ).all()
        for tx, amount in card_rows:
            name = tx.payee or tx.description
            if tx.type == "credit" and (amount is None or _is_bill_payment(name)):
                continue  # a payment to the card, or a transfer: not on the bill
            value = await recurring_detector_service.amount_in_currency(session, tx, currency)
            if value is None:
                unconverted.add(tx.currency)
                continue
            signed = value if tx.type == "debit" else -value
            card = cards[tx.account_id]
            posted[(tx.account_id, card.bill_of(tx))] += signed
            posted_by_cat[(tx.account_id, card.bill_of(tx))][tx.category_id] += signed
            if tx.total_installments or _installment(tx):
                posted_installments[(tx.account_id, card.bill_of(tx))][tx.category_id] += signed
            if amount is not None and month_start <= tx.date <= today and tx.category_id is not None:
                card_month_spent[tx.category_id] += signed
            if (
                tx.type == "debit"
                and amount is not None
                and tx.status == "posted"
                and window_start <= tx.date < today
                and not (tx.total_installments or _installment(tx))
                and brand_key(name or "") not in subscription_brands[tx.account_id]
            ):
                typical_spent[tx.account_id] += value
                typical_by_cat[tx.account_id][tx.category_id] += value
                spent_on[tx.category_id].append((tx.date, value))

    # Large spending that did not repeat (a loan paid off, a car repair, or
    # most of it in one purchase) is not a habit: it leaves the averages instead of coming back every month.
    # Small ones stay: each alone is a one-off, together they are the "there
    # is always something" of every month.
    window_total: dict[Optional[uuid.UUID], Decimal] = defaultdict(Decimal, spent_by_cat)
    for by_cat in typical_by_cat.values():
        for c, v in by_cat.items():
            window_total[c] += v
    # "Large" is measured against the habitual spending alone: a loan paid
    # off must not raise the bar that tells a car repair from a habit.
    not_habit = {c for c, on in spent_on.items() if c is not None and not _habitual(on, today)}
    big = sum((v for c, v in window_total.items() if c not in not_habit), ZERO) * ONE_OFF_SHARE
    one_offs = {c for c in not_habit if window_total[c] >= big}
    one_off_amounts: dict[Optional[uuid.UUID], Decimal] = {c: window_total[c] for c in one_offs}
    for category_id in one_offs:
        spent -= spent_by_cat.pop(category_id, ZERO)
        for account_id in typical_by_cat:
            typical_spent[account_id] -= typical_by_cat[account_id].pop(category_id, ZERO)
    daily_typical = (spent / TYPICAL_WINDOW_DAYS).quantize(CENT)
    category_names: dict[uuid.UUID, str] = {
        c_id: name
        for c_id, name in (
            await session.execute(select(Category.id, Category.name).where(Category.workspace_id == workspace_id))
        ).all()
    }
    one_off_names = sorted(category_names.get(c, "") for c in one_offs)

    # 5. The budget. A category with a budget for a month is planned by it
    # instead of by its average (ADR 0080): what has a date in it stays on
    # its day and counts toward the budget, and the rest is spread over the
    # month (from tomorrow in this one, after what already came in or out).
    month_keys = [add_months(month_start, n) for n in range(months)]
    budget, budget_card = await budget_by_month(session, workspace_id, currency, month_keys)
    # A category whose budget was set to zero that month expects nothing:
    # it leaves the averages, on the accounts and on the cards, and what was
    # only guessed for it (a detected pattern) has no date in it.
    zeroed = await zeroed_by_month(session, workspace_id, month_keys)
    budget_cats: dict[date, set[uuid.UUID]] = {m: {c for c, _ in b} for m, b in budget.items()}
    budgeted_in: dict[date, set[uuid.UUID]] = {m: budget_cats[m] | zeroed[m] for m in budget}
    # Categories whose budget has a card part leave the cards' typical
    # spending in that month: the part stands for it (no double count).
    card_budgeted_in: dict[date, set[uuid.UUID]] = {m: {c for c, _ in b} | zeroed[m] for m, b in budget_card.items()}
    events = [
        e
        for e in events
        if not (id(e) in detected_events and e.category_id in zeroed.get(e.date.replace(day=1), set()))
    ]
    # A budget's card part on each card: (day, amount, category).
    card_budget: dict[uuid.UUID, list[tuple[date, Decimal, uuid.UUID]]] = defaultdict(list)
    # Per month and category: the card part, what was already bought on a
    # card, and what still goes on one (dated charges and the rest spread).
    card_sheet: dict[tuple[date, uuid.UUID, FlowDirectionEnum], tuple[Decimal, Decimal, Decimal, Decimal]] = {}
    budget_daily_income: dict[date, Decimal] = defaultdict(Decimal)
    budget_daily_spending: dict[date, Decimal] = defaultdict(Decimal)
    budget_lines: dict[date, list[CashPlanBudgetLine]] = defaultdict(list)
    # What each budgeted category spreads over a month from the accounts
    # (its card share reaches them with the bill): its line on the sheet.
    budget_from_accounts: dict[tuple[date, uuid.UUID, FlowDirectionEnum], Decimal] = defaultdict(Decimal)
    # Categories with separate directions plan each side on its own line.
    two_sided: set[uuid.UUID] = set()
    # Income the budget plans for each month, whole: it stands for income
    # whatever category the deposits land in, so it takes the place of the
    # average of what came in outside budgeted categories.
    planned_income: dict[date, Decimal] = defaultdict(Decimal)
    # Income the person dated themselves (a recurring record, a row booked for
    # later) in a category the budget does not list: it stays on its day, and
    # comes off what the budget still spreads, so the month's income is the
    # budget's, not more. Only a guess from a pattern gives way to the budget.
    dated_outside: dict[date, Decimal] = defaultdict(Decimal)
    for e in events:
        key = e.date.replace(day=1)
        if (
            e.direction == FlowDirectionEnum.INFLOW
            and not e.done
            and not e.estimated
            and id(e) not in detected_events
            and e.date > today
            and e.category_id not in budget_cats.get(key, set())
        ):
            dated_outside[key] += e.amount
    # Income already received for a month ahead comes off it the same way.
    for (key, category_id), value in ahead_of_month.items():
        if category_id not in budget_cats.get(key, set()):
            dated_outside[key] += value
    if any(budget.values()):
        month_sides: dict[tuple[uuid.UUID, str], Decimal] = defaultdict(Decimal)
        names, income_cats, month_actual = await budget_history(
            session, workspace_id, currency, today, month_start, liquid_ids | set(cards), liquid_ids, unconverted,
            month_sides,
        )
        income_cats |= income_rule_categories
        for (category_id, side), value in (
            await moved_by_side(session, workspace_id, currency, liquid_ids, month_start, today, unconverted)
        ).items():
            month_sides[(category_id, side)] += value
        for m in month_keys:
            month_end = _month_end(m)
            first = today + timedelta(days=1) if m == month_start else m
            days = [first + timedelta(days=i) for i in range((month_end - first).days + 1)]
            for (category_id, side), planned in sorted(
                budget[m].items(), key=lambda kv: (names.get(kv[0][0], ""), kv[0][1])
            ):
                income = side == "inflow" or (side == "auto" and category_id in income_cats)
                direction = FlowDirectionEnum.INFLOW if income else FlowDirectionEnum.OUTFLOW
                if side != "auto":
                    two_sided.add(category_id)
                if income and side == "auto":
                    # Money someone pays back or an investment returns is not
                    # income: it does not stand in for the income average.
                    planned_income[m] += planned
                card_part = ZERO if income or not cards else budget_card[m].get((category_id, side), ZERO)
                if card_part > 0:
                    # The card part goes to the bills: what was already bought
                    # and what has a date on a card count in it, and the rest
                    # is spread over the days, on the card it is usually paid with.
                    bought = max(card_month_spent.get(category_id, ZERO), ZERO) if m == month_start else ZERO
                    on_card_dated = card_dated.get((m, category_id), ZERO)
                    rest = max(card_part - bought - on_card_dated, ZERO) if days else ZERO
                    card_sheet[(m, category_id, direction)] = (card_part, bought, on_card_dated + rest, rest)
                    if rest > 0:
                        shares = {a: by_cat.get(category_id, ZERO) for a, by_cat in typical_by_cat.items() if a in cards}
                        total_share = sum(shares.values(), ZERO)
                        if total_share <= 0:
                            usual = max(cards, key=lambda a: typical_spent.get(a, ZERO))
                            shares, total_share = {usual: Decimal(1)}, Decimal(1)
                        for card_id, share in shares.items():
                            if share > 0:
                                for d in days:
                                    card_budget[card_id].append((d, rest / len(days) * share / total_share, category_id))
                # A side counts only what has a date in its own direction (ADR 0107).
                covered = (
                    dated.get((m, category_id), ZERO)
                    if side == "auto"
                    else dated_sides.get((m, category_id, side), ZERO)
                )
                already = ZERO
                if m == month_start:
                    if side == "auto":
                        net = month_actual.get(category_id, ZERO)
                        already = max(net if income else -net, ZERO)
                    else:
                        already = month_sides.get((category_id, side), ZERO)
                remaining = max(planned - card_part - covered - already, ZERO) if days else ZERO
                if income and side == "auto" and remaining > 0 and dated_outside[m] > 0:
                    taken = min(remaining, dated_outside[m])
                    remaining -= taken
                    dated_outside[m] -= taken
                budget_lines[m].append(
                    CashPlanBudgetLine(
                        category_id=category_id,
                        category_name=names.get(category_id, ""),
                        direction=direction,
                        planned=planned.quantize(CENT),
                        dated=covered.quantize(CENT),
                        actual=already.quantize(CENT),
                        remaining=remaining.quantize(CENT),
                    )
                )
                if remaining <= 0:
                    continue
                # What the accounts pay within the month; the card part was
                # sent to the bills above.
                per_day = remaining / len(days)
                daily = budget_daily_income if income else budget_daily_spending
                for d in days:
                    daily[d] += per_day
                budget_from_accounts[(m, category_id, direction)] += remaining

    def _without_budgeted(total: Decimal, by_cat: dict, month: date) -> Decimal:
        return (total - sum((by_cat.get(c, ZERO) for c in budgeted_in.get(month, ())), ZERO)) / TYPICAL_WINDOW_DAYS

    def _lines(by_cat: dict, month: Optional[date], days: int) -> list[CashPlanCategoryAmount]:
        # What makes up an average over ``days`` days, category by category,
        # largest first: so the screen can say where a typical figure comes
        # from. With a month, its budgeted categories are left out.
        skip = budgeted_in.get(month, set()) if month else set()
        return _named(
            {c: v * days / TYPICAL_WINDOW_DAYS for c, v in by_cat.items() if c not in skip and v > 0}
        )

    def _named(amounts: dict[Optional[uuid.UUID], Decimal]) -> list[CashPlanCategoryAmount]:
        return [
            CashPlanCategoryAmount(
                category_id=c, category_name=category_names.get(c) if c else None, amount=v.quantize(CENT)
            )
            for c, v in sorted(amounts.items(), key=lambda kv: -kv[1])
            if v.quantize(CENT) > 0
        ]

    def _unplanned_income(month: date) -> Decimal:
        # A month with income in the budget takes its income from the budget
        # alone: the person has said what they expect to receive.
        if planned_income[month] > 0:
            return ZERO
        return _without_budgeted(earned, earned_by_cat, month)

    # Nor does dated income outside the budget add to it in such a month.
    events = [
        e
        for e in events
        if e.done
        or e.direction != FlowDirectionEnum.INFLOW
        or planned_income[e.date.replace(day=1)] <= 0
        or e.category_id in budget_cats.get(e.date.replace(day=1), set())
        or (id(e) not in detected_events and not e.estimated)
    ]

    # 6. The bills themselves.
    if cards:
        for account_id, card in cards.items():
            debt = -card_balances.get(account_id, ZERO)
            debt_left = await _in(session, debt, card.account.currency, currency, today) if debt > 0 else ZERO
            due = _clamp(month_start.year, month_start.month, card.due_day)
            last_due = card.due_for(horizon_end)
            while due <= last_due:
                close = card.close_of(due)
                first_day = card.close_of(add_months(due, -1))
                held = posted.get((account_id, due), ZERO)
                installments_held = posted_installments.get((account_id, due), {})
                done = due <= today
                if done or close <= today:
                    # Closed: what the card holds, as far as the debt still owed.
                    amount = held
                    if not done and debt_left is not None:
                        amount = min(held, max(debt_left, ZERO))
                        debt_left -= amount
                    parts = (ZERO, ZERO, ZERO, ZERO)
                    typical_lines: list[CashPlanCategoryAmount] = []
                    budgeted_lines: list[CashPlanCategoryAmount] = []
                else:
                    # A card's typical spending counts every category but those
                    # whose budget has a card part that month: the part stands
                    # for them, and reaches the bill on its own line.
                    days_left = max((close - max(today + timedelta(days=1), first_day)).days, 0)
                    skip = card_budgeted_in.get(close.replace(day=1), set())
                    by_cat = {c: v for c, v in typical_by_cat[account_id].items() if c not in skip}
                    daily_card = sum(by_cat.values(), ZERO) / TYPICAL_WINDOW_DAYS
                    from_budget: dict[Optional[uuid.UUID], Decimal] = defaultdict(Decimal)
                    for d, v, c in card_budget[account_id]:
                        if card.due_for(d) == due:
                            from_budget[c] += v
                    parts = (
                        sum((v for d, v in card_charges[account_id]["installments"] if card.due_for(d) == due), ZERO),
                        sum((v for d, v in card_charges[account_id]["subscriptions"] if card.due_for(d) == due), ZERO),
                        max(daily_card * days_left, ZERO),
                        sum(from_budget.values(), ZERO),
                    )
                    amount = held + sum(parts, ZERO)
                    typical_lines = _lines(by_cat, None, days_left)
                    budgeted_lines = _named(from_budget)
                bill = CashPlanBill(
                    account_id=account_id,
                    account_name=card.name,
                    due_date=due,
                    amount=amount.quantize(CENT),
                    posted=held.quantize(CENT),
                    posted_installments=sum(installments_held.values(), ZERO).quantize(CENT),
                    posted_lines=_named(
                        {c: v - installments_held.get(c, ZERO) for c, v in posted_by_cat.get((account_id, due), {}).items()}
                    ),
                    posted_installment_lines=_named(installments_held),
                    installments=parts[0].quantize(CENT),
                    subscriptions=parts[1].quantize(CENT),
                    typical=parts[2].quantize(CENT),
                    typical_lines=typical_lines,
                    budgeted=parts[3].quantize(CENT),
                    budgeted_lines=budgeted_lines,
                    estimated=not done and close > today,
                    cycle_assumed=card.assumed,
                )
                if bill.amount > 0 and due >= month_start:
                    bills.append(bill)
                    events.append(
                        CashPlanEvent(
                            date=due, name=card.name, kind=CashPlanEventKind.BILL,
                            direction=FlowDirectionEnum.OUTFLOW, amount=bill.amount,
                            estimated=bill.estimated, done=done, bill=bill,
                        )
                    )
                nxt = add_months(due, 1)
                due = _clamp(nxt.year, nxt.month, card.due_day)

    # 6b. What the people you split with owe you (ADR 0175, ADR 0176): on each
    # day they pay up to the horizon, what was dated up to their cutoff, income
    # with a date; those with no day are listed apart and stay out.
    owed_by_people, people_unconverted = await person_receivable_service.receivables(
        session, workspace_id, currency, today, horizon_end, projected_rows=projected_rows
    )
    unconverted.update(people_unconverted)
    receivables_without_date: list[CashPlanReceivable] = []
    for owed in owed_by_people:
        if owed.date is None:
            receivables_without_date.append(CashPlanReceivable(name=owed.name, amount=owed.amount))
        elif owed.date <= horizon_end:
            events.append(
                CashPlanEvent(
                    date=owed.date,
                    name=owed.name,
                    kind=CashPlanEventKind.INCOME,
                    direction=FlowDirectionEnum.INFLOW,
                    amount=owed.amount,
                    from_person=True,
                    person_id=owed.member_id,
                )
            )

    # 7. Day by day from tomorrow, from the money there today.
    future = [e for e in events if not e.done and today < e.date <= horizon_end]
    by_day: dict[date, list[CashPlanEvent]] = defaultdict(list)
    for e in future:
        by_day[e.date].append(e)
    balance = available
    lowest, lowest_date = available, today
    first_negative: Optional[date] = None if available >= 0 else today
    month_rows: dict[date, dict[str, Decimal]] = {}
    projected: dict[date, Decimal] = {}
    day_flows: dict[date, tuple[Decimal, Decimal]] = {}
    # Each month's flows by the line of the sheet they belong to (ADR 0080):
    # a budgeted category, a card bill, a dated flow outside the budget, or
    # the averages outside the budget.
    sheet_due: dict[date, dict[tuple, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    sheet_dated: dict[date, dict[tuple, list[CashPlanSheetItem]]] = defaultdict(lambda: defaultdict(list))
    sheet_bills: dict[tuple[date, uuid.UUID], CashPlanBill] = {}
    day = today + timedelta(days=1)
    while day <= horizon_end:
        row = month_rows.setdefault(day.replace(day=1), defaultdict(Decimal))
        for e in by_day.get(day, []):
            m = day.replace(day=1)
            if e.kind == CashPlanEventKind.BILL and e.bill is not None:
                key: tuple = ("bill", e.bill.account_id, e.direction)
                sheet_bills[(m, e.bill.account_id)] = e.bill
            elif e.from_person:
                # What a person owes you on the day they pay: a line per person (ADR 0176).
                key = ("person", e.name, e.direction)
                sheet_dated[m][key].append(
                    CashPlanSheetItem(date=e.date, name=e.name, amount=e.amount.quantize(CENT), category_id=e.category_id)
                )
            elif e.category_id is not None and e.category_id in budget_cats.get(m, set()):
                key = ("budget", e.category_id, e.direction)
                sheet_dated[m][key].append(
                    CashPlanSheetItem(date=e.date, name=e.name, amount=e.amount.quantize(CENT), category_id=e.category_id)
                )
            else:
                key = ("dated", e.name, e.direction)
                sheet_dated[m][key].append(
                    CashPlanSheetItem(date=e.date, name=e.name, amount=e.amount.quantize(CENT), category_id=e.category_id)
                )
            sheet_due[m][key] += e.amount
            if e.direction == FlowDirectionEnum.INFLOW:
                balance += e.amount
                row["inflow"] += e.amount
                if e.from_person:
                    row["people"] += e.amount
            else:
                balance -= e.amount
                row["outflow"] += e.amount
                if e.kind == CashPlanEventKind.BILL:
                    row["bills"] += e.amount
        m = day.replace(day=1)
        income_today = _unplanned_income(m) + budget_daily_income[day]
        spending_today = _without_budgeted(spent, spent_by_cat, m) + budget_daily_spending[day]
        balance += income_today - spending_today
        row["inflow"] += income_today
        row["typical_income"] += income_today - budget_daily_income[day]
        row["budget_income"] += budget_daily_income[day]
        row["outflow"] += spending_today
        row["typical"] += spending_today - budget_daily_spending[day]
        row["days"] += 1
        row["budget_spending"] += budget_daily_spending[day]
        sheet_due[m][("outside", None, FlowDirectionEnum.INFLOW)] += income_today - budget_daily_income[day]
        sheet_due[m][("outside", None, FlowDirectionEnum.OUTFLOW)] += spending_today - budget_daily_spending[day]
        projected[day] = balance
        if with_daily:
            day_flows[day] = (
                sum((e.amount for e in by_day.get(day, []) if e.direction == FlowDirectionEnum.INFLOW), ZERO)
                + income_today,
                sum((e.amount for e in by_day.get(day, []) if e.direction != FlowDirectionEnum.INFLOW), ZERO)
                + spending_today,
            )
        if balance < lowest:
            lowest, lowest_date = balance, day
        if balance < 0 and first_negative is None:
            first_negative = day
        day += timedelta(days=1)

    def _bill_held(card_id: uuid.UUID, paid_on: date) -> list[CashPlanCategoryAmount]:
        # The bill a payment settles: the card's bill due closest to the day
        # it was paid.
        dues = [due for (a, due), v in posted.items() if a == card_id and v > 0]
        if not dues:
            return []
        due = min(dues, key=lambda d: abs((d - paid_on).days))
        return _named(posted_by_cat.get((card_id, due), {}))

    def _bill_of_amount(amount: Decimal, paid_on: date) -> Optional[uuid.UUID]:
        # The one card whose bill due near the day it was paid adds up to it.
        found = {
            a
            for (a, due), v in posted.items()
            if abs((due - paid_on).days) <= BILL_MATCH_DAYS * 2 and abs(v - amount) <= max(Decimal("1"), amount * Decimal("0.01"))
        }
        return found.pop() if len(found) == 1 else None

    # Read here so the categories treated as transfers are at hand for the
    # months ahead too.
    inputs = (
        await month_inputs(session, workspace_id, liquid_ids, set(cards), month_start, today)
        if liquid_ids else None
    )
    done_in, done_out, done_lines, done_spending, done_committed = await _month_so_far(
        session, workspace_id, currency, month_start, today, liquid_ids, cards, category_names, unconverted,
        _bill_held, payee_names, _bill_of_amount, inputs,
    )
    # What each month ahead still moves to or from those categories, by what
    # has a date and by what the budget spreads.
    transfer_categories = inputs.transfer_categories if inputs else set()
    moved_ahead: dict[date, Decimal] = defaultdict(Decimal)
    for e in future:
        if e.category_id in transfer_categories:
            moved_ahead[e.date.replace(day=1)] += e.amount if e.direction == FlowDirectionEnum.INFLOW else -e.amount
    for (m, category_id, direction), value in budget_from_accounts.items():
        if category_id in transfer_categories:
            moved_ahead[m] += value if direction == FlowDirectionEnum.INFLOW else -value
    for (m, category_id, direction), value in budget_from_accounts.items():
        sheet_due[m][("budget", category_id, direction)] += value

    def _sheet(m: date) -> list[CashPlanSheetLine]:
        out: list[CashPlanSheetLine] = []
        due = sheet_due.get(m, {})
        for line in budget_lines.get(m, []):
            key = ("budget", line.category_id, line.direction)
            from_accounts = Decimal(due.get(key, ZERO))
            card_planned, card_done, card_due, card_undated = card_sheet.get(
                (m, line.category_id, line.direction), (ZERO, ZERO, ZERO, ZERO)
            )
            side_key = f":{line.direction.value}" if line.category_id in two_sided else ""
            out.append(
                CashPlanSheetLine(
                    key=f"budget:{line.category_id}{side_key}",
                    kind="budget",
                    name=line.category_name,
                    direction=line.direction,
                    planned=line.planned,
                    done=line.actual,
                    due=from_accounts.quantize(CENT),
                    dated=sheet_dated[m].get(key, []),
                    undated=max(
                        from_accounts - sum((i.amount for i in sheet_dated[m].get(key, [])), ZERO), ZERO
                    ).quantize(CENT),
                    card_planned=card_planned.quantize(CENT),
                    card_done=card_done.quantize(CENT),
                    card_due=card_due.quantize(CENT),
                    card_undated=card_undated.quantize(CENT),
                )
            )
        for (kind, ident, direction), value in due.items():
            if kind == "budget" or Decimal(value).quantize(CENT) <= 0:
                continue
            if kind == "bill":
                bill = sheet_bills[(m, ident)]
                out.append(
                    CashPlanSheetLine(
                        key=f"bill:{ident}", kind="bill", name=bill.account_name, direction=direction,
                        due=Decimal(value).quantize(CENT), bill=bill,
                    )
                )
            elif kind == "person":
                out.append(
                    CashPlanSheetLine(
                        key=f"person:{ident}", kind="person", name=ident, direction=direction,
                        due=Decimal(value).quantize(CENT), dated=sheet_dated[m].get((kind, ident, direction), []),
                    )
                )
            elif kind == "dated":
                out.append(
                    CashPlanSheetLine(
                        key=f"dated:{ident}", kind="dated", name=ident, direction=direction,
                        due=Decimal(value).quantize(CENT), dated=sheet_dated[m].get((kind, ident, direction), []),
                    )
                )
            else:
                out.append(
                    CashPlanSheetLine(
                        key=f"outside:{direction.value}", kind="outside", direction=direction,
                        due=Decimal(value).quantize(CENT), undated=Decimal(value).quantize(CENT),
                    )
                )
        if m == month_start:
            # What already came in or went out this month in a category with
            # no budget: planned nothing, done this much (a transaction that
            # landed in another category shows here).
            planned_here = {line.category_id for line in budget_lines.get(m, [])}
            for done_line in done_lines:
                if done_line.kind == "category" and done_line.category_id not in planned_here:
                    out.append(
                        CashPlanSheetLine(
                            key=f"unplanned:{done_line.category_id}:{done_line.direction.value}",
                            kind="unplanned", name=done_line.name, direction=done_line.direction,
                            planned=ZERO, done=done_line.amount, due=ZERO,
                        )
                    )
        order = {"bill": 0, "budget": 1, "dated": 2, "person": 3, "outside": 4, "unplanned": 5}
        return sorted(out, key=lambda line: (order[line.kind], -line.due, line.name or ""))

    month_list: list[CashPlanMonth] = []
    previous_balance = available
    for n in range(months):
        m = add_months(month_start, n)
        row = month_rows.get(m, {})
        balance = projected.get(_month_end(m), available).quantize(CENT)
        start = previous_balance.quantize(CENT)
        # Read off the balances, so it closes to the cent with them; the month
        # under way counts what already happened too.
        done = (done_in - done_out) if n == 0 else ZERO
        moved_so_far = moved_in_lines(done_lines) if n == 0 else ZERO
        month_list.append(
            CashPlanMonth(
                month=m,
                inflow=Decimal(row.get("inflow", ZERO)).quantize(CENT),
                outflow=Decimal(row.get("outflow", ZERO)).quantize(CENT),
                result=(balance - start + done).quantize(CENT),
                moved=(moved_so_far + moved_ahead.get(m, ZERO)).quantize(CENT),
                bills=Decimal(row.get("bills", ZERO)).quantize(CENT),
                typical_spending=Decimal(row.get("typical", ZERO)).quantize(CENT),
                typical_income=Decimal(row.get("typical_income", ZERO)).quantize(CENT),
                from_people=Decimal(row.get("people", ZERO)).quantize(CENT),
                typical_lines=_lines(spent_by_cat, m, int(row.get("days", 0))),
                typical_income_lines=(
                    _lines(earned_by_cat, m, int(row.get("days", 0))) if planned_income[m] <= 0 else []
                ),
                budget_income=Decimal(row.get("budget_income", ZERO)).quantize(CENT),
                budget_spending=Decimal(row.get("budget_spending", ZERO)).quantize(CENT),
                budget_lines=budget_lines.get(m, []),
                balance=balance,
                partial=n == 0,
                done_inflow=done_in if n == 0 else ZERO,
                done_outflow=done_out if n == 0 else ZERO,
                done_spending=done_spending if n == 0 else ZERO,
                done_committed=done_committed if n == 0 else ZERO,
                done_lines=done_lines if n == 0 else [],
                start=start,
                sheet=_sheet(m),
            )
        )
        previous_balance = month_list[-1].balance

    # The month so far, from the accounts' own history, ending on today's balance.
    actual: dict[date, Decimal] = defaultdict(Decimal)
    loaded = await account_service.get_accounts_by_id(session, list(liquid_ids), workspace_id)
    for account_id in liquid_ids:
        acc = next(a for a in accounts if a["id"] == account_id)
        series = await account_service.get_account_balance_history(
            session, account_id, workspace_id, date_from=month_start, date_to=today,
            account=loaded.get(account_id),
        ) or []
        for point in series:
            value = await _in(session, Decimal(str(point["balance"])), acc["currency"], currency, today)
            if value is not None:
                actual[date.fromisoformat(point["date"])] += value
    offset = available - actual.get(today, available)
    days = [
        CashPlanDay(date=d, balance=(actual.get(d, ZERO) + offset).quantize(CENT), actual=True)
        for d in (month_start + timedelta(days=i) for i in range((today - month_start).days + 1))
    ] + [
        CashPlanDay(date=d, balance=v.quantize(CENT), actual=False)
        for d, v in sorted(projected.items())
        if d <= _month_end(today)
    ]

    daily = [
        CashPlanDaily(date=d, balance=projected[d].quantize(CENT), inflow=i.quantize(CENT), outflow=o.quantize(CENT))
        for d, (i, o) in sorted(day_flows.items())
    ]

    agenda = sorted(
        (e for e in events if month_start <= e.date <= _month_end(today)),
        key=lambda e: (e.date, e.kind != CashPlanEventKind.INCOME, e.name),
    )
    return CashPlanResponse(
        workspace_id=workspace_id,
        currency=currency,
        today=today,
        available_now=available,
        card_debt=card_debt,
        end_of_month=projected.get(_month_end(today), available).quantize(CENT),
        lowest_balance=lowest.quantize(CENT),
        lowest_date=lowest_date,
        first_negative_date=first_negative,
        daily_typical_spending=daily_typical,
        daily_typical_income=daily_income,
        days=days,
        daily=daily,
        balances_ahead=[v.quantize(CENT) for d, v in sorted(projected.items()) if d > _month_end(today)],
        months=month_list,
        agenda=agenda,
        bills=sorted((b for b in bills if b.due_date > today), key=lambda b: b.due_date),
        one_off_categories=one_off_names,
        one_off_lines=_named(one_off_amounts),
        cards_without_cycle=sorted(c.name for c in cards.values() if c.assumed),
        unconverted_currencies=sorted(unconverted),
        receivables_without_date=receivables_without_date,
    )
