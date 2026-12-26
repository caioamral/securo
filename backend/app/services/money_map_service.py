"""The Money Map: where the money came from and where it went (ADR 0223).

What was earned and spent is what Income × Consumption reads
(``income_consumption_service._items``): a card purchase on the day it was
made, each installment in its own month, only the person's own part, card
bill payments and moves between own accounts left out. The map adds two
things that report leaves out: what has no category yet, so it can be seen
and filed, and the money that moves without being earned or spent (invested,
taken back, lent, advanced for a company), each apart from the result.

The spending can be grouped by spending type or by nature (what kind of
commitment it is) instead of by category (ADR 0226): the same rows, so the
totals never change.

It shows what is done and, when asked for the month under way, what is
still to come (ADR 0228, ``money_map_forecast_service``).

With the scope ``all`` it adds, one node a person, what was paid for others
and what they paid back (ADR 0230). The person's own spending stays as it is.
"""
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.core.view_cache import shared_result
from app.models.account import Account, account_shown_name
from app.models.category import Category
from app.models.mortgage_payment_allocation import MortgagePaymentAllocation
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.workspace import Workspace
from app.schemas.forecast import CardRecurringKindEnum
from app.schemas.money_map import (
    MoneyMapCategory,
    MoneyMapForecast,
    MoneyMapForecastKind,
    MoneyMapForecastRow,
    MoneyMapGroup,
    MoneyMapGroupBy,
    MoneyMapNature,
    MoneyMapNode,
    MoneyMapResponse,
    MoneyMapScope,
    MoneyMapTransaction,
    MoneyMapTransactionsResponse,
)
from app.services import account_service, card_recurring_service, own_share_service, recurring_detector_service
from app.services._query_filters import counts_as_done, without_payload
from app.services.budget_report_service import _period, _period_col, done_parts
from app.services.cash_plan_service import _month_end, _payee_names, _shown_name
from app.services.cashflow_forecast_service import _LIQUID_ACCOUNT_TYPES
from app.services.income_consumption_service import (
    SEASON_YEARS_FROM,
    _SPENDING_ACCOUNT_TYPES,
    _income_rule,
    _is_installment,
    _items,
)
from app.services.loan_schedule import add_months

ZERO = Decimal("0")
CENT = Decimal("0.01")
UNCATEGORIZED = "uncategorized"
UNTYPED = "untyped"
REIMBURSED = "reimbursed"
# The groups where money comes in; in the others it goes out.
_INFLOW: frozenset[MoneyMapGroup] = frozenset({"income", "withdrawals", "moved_in", "paid_back"})
_GROUPS: tuple[MoneyMapGroup, ...] = (
    "income", "expenses", "contributions", "withdrawals", "moved_in", "moved_out", "paid_back", "advanced",
)
# Whose nodes are people, not categories (ADR 0230).
PEOPLE: frozenset[MoneyMapGroup] = frozenset({"paid_back", "advanced"})


@dataclass
class _Part:
    """A transaction, or its part in one category, on one side of the map."""

    transaction_id: Optional[uuid.UUID]
    account_id: Optional[uuid.UUID]
    group: MoneyMapGroup
    category_id: Optional[uuid.UUID]
    on: date
    amount: Decimal  # in the group's direction, in the workspace's currency
    # Spending only: the transaction's own type, else its category's (ADR 0124).
    spending_type: Optional[str] = None
    installment: bool = False
    on_card: bool = False
    # Only what is still to come (ADR 0228): what it is read from, its name
    # when it has one, and its nature. Without a day it is spread over the
    # days left, and ``on`` is the last one.
    ahead: Optional[MoneyMapForecastKind] = None
    name: Optional[str] = None
    nature: MoneyMapNature = "one_off"
    undated: bool = False
    # In the people's groups only: whose it is, None for a reimbursement.
    person: Optional[uuid.UUID] = None

    @property
    def key(self) -> str:
        if self.group in PEOPLE:
            return str(self.person) if self.person else REIMBURSED
        return str(self.category_id) if self.category_id else UNCATEGORIZED

    @property
    def signed(self) -> Decimal:
        return self.amount if self.group in _INFLOW else -self.amount


@dataclass
class _Rules:
    """How the period's rows were filed, so what is to come is filed the same."""

    two_sided: set[uuid.UUID]
    income: set[uuid.UUID]
    seen: set[uuid.UUID]
    spending_type: dict[Optional[uuid.UUID], str]


@dataclass
class _Map:
    parts: list[_Part]
    round_trips: list[_Part]  # the money out of each pair, once
    unconverted: list[str]
    rules: _Rules


async def _parts(
    session: AsyncSession, workspace_id: uuid.UUID, currency: str, start: date, end: date, today: date
) -> _Map:
    """Every part of the map, kept per data version (ADR 0169): the map and
    each node opened from it read the same ones."""
    return await shared_result(
        "money_map_parts", workspace_id, {"currency": currency, "start": start, "end": end, "today": today},
        lambda: _read_parts(session, workspace_id, currency, start, end, today),
    )


async def _with_people(
    session: AsyncSession, workspace_id: uuid.UUID, currency: str, found: _Map, start: date, end: date, today: date
) -> _Map:
    """The map with the others' parts in it (ADR 0230), kept per data version."""

    async def read() -> _Map:
        unconverted: set[str] = set()
        liquid_ids, card_ids = await _account_ids(session, workspace_id)
        parts = await people_parts(
            session, workspace_id, currency, liquid_ids, card_ids, _read_from(start, end, today), start, end, today,
            unconverted,
        )
        return _Map(
            found.parts + parts, found.round_trips, sorted({*found.unconverted, *unconverted}), found.rules
        )

    return await shared_result(
        "money_map_people", workspace_id, {"currency": currency, "start": start, "end": end, "today": today}, read
    )


async def people_parts(
    session: AsyncSession, workspace_id: uuid.UUID, currency: str, liquid_ids: set[uuid.UUID],
    card_ids: set[uuid.UUID], read_from: date, start: date, end: date, as_of: date, unconverted: set[str],
) -> list[_Part]:
    """What of each row done from ``start`` to ``end`` is someone else's, by
    person: the very part the own reading leaves out. A split is what was
    paid for them (less what of it was refunded); a settlement or a
    reimbursement is money given back. ``read_from`` is where the own reading
    starts, so a purchase refunded on the card is left out of both."""
    touched = await own_share_service.rows_with_others_share(session, workspace_id)
    if not touched:
        return []
    rows = []
    for uncategorized in (False, True):
        rows += [
            row for row in await done_parts(
                session, workspace_id, currency, liquid_ids, card_ids, start if uncategorized else read_from, end,
                unconverted, as_of=as_of, scope="others", uncategorized=uncategorized, only=touched,
            )
            if start <= _period(row[0]) <= end
        ]
    shares = await own_share_service.others_shares(session, workspace_id, {tx.id for tx, *_ in rows})
    out: list[_Part] = []
    for tx, signed, on_card, category_id in rows:
        for share, value in shared_out(signed, shares.get(tx.id, [])):
            group: MoneyMapGroup = "paid_back" if share.settles and signed > 0 else "advanced"
            out.append(
                _Part(
                    tx.id, tx.account_id, group, category_id, _period(tx), value if group in _INFLOW else -value,
                    on_card=on_card, person=share.person,
                )
            )
    return out


def shared_out(
    signed: Decimal, shares: list[own_share_service.OthersShare]
) -> list[tuple[own_share_service.OthersShare, Decimal]]:
    """An amount by whose it is, in whole cents but for the last, which takes
    what is left, so they add up to it."""
    out, left = [], signed
    for index, share in enumerate(shares, start=1):
        value = left if index == len(shares) else (signed * share.weight).quantize(CENT)
        left -= value
        out.append((share, value))
    return out


def _read_from(start: date, end: date, today: date) -> date:
    """Where the own reading starts: the window Income × Consumption reads for
    the end's month. Whether a category is income depends on it, so both
    screens file it the same way."""
    last_closed = add_months(today.replace(day=1), -1)
    return min(add_months(min(end.replace(day=1), last_closed), -(SEASON_YEARS_FROM - 1)), start.replace(day=1))


async def _account_ids(session: AsyncSession, workspace_id: uuid.UUID) -> tuple[set[uuid.UUID], set[uuid.UUID]]:
    """The accounts the person spends from, and the cards."""
    # Only which accounts, not their balances, which cost several queries each.
    in_scope = await account_service._account_ids_in_scope(session, workspace_id, include_closed=False)
    kinds = (await session.execute(select(Account.id, Account.type).where(Account.id.in_(in_scope)))).all()
    liquid_ids = {account_id for account_id, kind in kinds if kind in _LIQUID_ACCOUNT_TYPES}
    card_ids = {account_id for account_id, kind in kinds if kind == "credit_card"}
    return liquid_ids, card_ids


async def _read_parts(
    session: AsyncSession, workspace_id: uuid.UUID, currency: str, start: date, end: date, today: date
) -> _Map:
    unconverted: set[str] = set()
    liquid_ids, card_ids = await _account_ids(session, workspace_id)

    items, _ = await _items(session, workspace_id, currency, _read_from(start, end, today), today, unconverted)
    two_sided, income_categories, is_income = await _income_rule(session, workspace_id, items)

    type_of: dict[Optional[uuid.UUID], str] = {
        category_id: spending_type
        for category_id, spending_type in (
            await session.execute(
                select(Category.id, Category.spending_type).where(
                    Category.workspace_id == workspace_id, Category.spending_type.isnot(None)
                )
            )
        ).all()
    }

    parts: list[_Part] = []

    def add(
        transaction_id: uuid.UUID, account_id: uuid.UUID, group: MoneyMapGroup, category_id: Optional[uuid.UUID],
        on: date, signed: Decimal, own_type: Optional[str], installment: bool,
    ) -> None:
        amount = signed if group in _INFLOW else -signed
        parts.append(
            _Part(
                transaction_id, account_id, group, category_id, on, amount,
                own_type or type_of.get(category_id), installment, account_id in card_ids,
            )
        )

    for item in items:
        if start <= item.on <= end and item.transaction_id and item.account_id:
            group: MoneyMapGroup = "income" if is_income(item) else "expenses"
            add(
                item.transaction_id, item.account_id, group, item.category_id, item.on, item.signed,
                item.spending_type, item.installments is not None,
            )
    # Nothing says what an uncategorized row is, so money in and out are never netted.
    for tx, signed, on_card, _ in await done_parts(
        session, workspace_id, currency, liquid_ids, card_ids, start, end, unconverted, as_of=today,
        uncategorized=True,
    ):
        add(
            tx.id, tx.account_id, "income" if signed > 0 else "expenses", None, _period(tx), signed,
            tx.spending_type_override, _is_installment(tx, on_card),
        )

    moved = await _moved(session, workspace_id, currency, liquid_ids, card_ids, start, end, today, unconverted)
    kept, round_trips = _without_round_trips(moved)
    rules = _Rules(two_sided, income_categories, {item.category_id for item in items}, type_of)
    return _Map(parts + kept, round_trips, sorted(unconverted), rules)


async def _moved(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    currency: str,
    liquid_ids: set[uuid.UUID],
    card_ids: set[uuid.UUID],
    start: date,
    end: date,
    today: date,
    unconverted: set[str],
) -> list[_Part]:
    """The money that moves, read from the accounts and cards the person
    spends from, so the other leg of a move is not counted.

    Invested and taken back: a transfer-like category that counts as saved,
    or a row linked to an asset (ADR 0090) whatever its category, as Income ×
    Consumption counts what was set aside (ADR 0233). On a savings account a
    transfer-like category still wins: that screen does not read the row, and
    the two legs of a move would cancel each other. Any other transfer-like
    category with separate directions (ADR 0107), such as money lent, moves
    under its own name. The transfer-like categories left are moves between
    own accounts."""
    account_ids = liquid_ids | card_ids
    if not account_ids:
        return []
    line = recurring_detector_service.category_parts(workspace_id, pnl=False)
    # An outer join leaves these null for a part with no category.
    saved = Category.treat_as_transfer.is_(True) & Category.counts_as_saved.is_(True)
    spending_accounts = select(Account.id).where(
        Account.workspace_id == workspace_id, Account.type.in_(_SPENDING_ACCOUNT_TYPES)
    )
    into_asset = Transaction.asset_id.isnot(None) & or_(
        Category.id.is_(None),
        Category.treat_as_transfer.is_(False),
        Transaction.account_id.in_(spending_accounts),
    )
    rows = (
        await session.execute(
            select(Transaction, line.c.amount, line.c.category_id, func.coalesce(or_(saved, into_asset), False))
            .options(without_payload())
            .join(line, line.c.transaction_id == Transaction.id)
            .outerjoin(Category, Category.id == line.c.category_id)
            .where(
                Transaction.workspace_id == workspace_id,
                Transaction.account_id.in_(account_ids),
                Transaction.is_ignored.is_(False),
                Transaction.source != "opening_balance",
                counts_as_done(today),
                _period_col() >= start,
                _period_col() <= end,
                or_(Category.id.is_(None), Category.is_ignored.is_(False)),
                or_(
                    saved,
                    into_asset,
                    Category.treat_as_transfer.is_(True) & Category.separate_directions.is_(True),
                ),
            )
            .order_by(_period_col(), Transaction.date, Transaction.created_at)
        )
    ).all()
    out: list[_Part] = []
    for tx, amount, category_id, invested in rows:
        value = await recurring_detector_service.amount_in_currency(session, tx, currency, Decimal(str(amount)))
        if value is None:
            unconverted.add(tx.currency)
            continue
        group: MoneyMapGroup
        if tx.type == "credit":
            group = "withdrawals" if invested else "moved_in"
        else:
            group = "contributions" if invested else "moved_out"
        out.append(_Part(tx.id, tx.account_id, group, category_id, _period(tx), value, on_card=tx.account_id in card_ids))
    return out


def _without_round_trips(moved: list[_Part]) -> tuple[list[_Part], list[_Part]]:
    """The moves, less the pairs that went into an investment and came back on
    the same day in the same amount, and those pairs (the money out of each).

    One side at least is an investment: a loan repaid in the same amount as
    another one made that day is two real moves."""
    waiting: dict[tuple[date, Decimal], list[int]] = defaultdict(list)
    for index, part in enumerate(moved):
        if part.group in _INFLOW:
            waiting[(part.on, part.amount)].append(index)
    dropped: set[int] = set()
    trips: list[_Part] = []
    # Money that says it was invested pairs first, so a plain move of the same
    # amount does not take its match.
    outgoing = sorted(
        (i for i, part in enumerate(moved) if part.group not in _INFLOW),
        key=lambda i: moved[i].group != "contributions",
    )
    for index in outgoing:
        part = moved[index]
        back = next(
            (
                i for i in waiting[(part.on, part.amount)]
                if part.group == "contributions" or moved[i].group == "withdrawals"
            ),
            None,
        )
        if back is None:
            continue
        waiting[(part.on, part.amount)].remove(back)
        dropped.update((index, back))
        trips.append(part)
    return [part for i, part in enumerate(moved) if i not in dropped], trips


async def _natures(
    session: AsyncSession, workspace_id: uuid.UUID, parts: list[_Part], start: date, end: date, today: date
) -> dict[uuid.UUID, MoneyMapNature]:
    """The nature of each expense, kept per data version (ADR 0169). What is
    not here is a one-off."""
    return await shared_result(
        "money_map_natures", workspace_id, {"start": start, "end": end, "today": today},
        lambda: _read_natures(session, workspace_id, parts, start, end, today),
    )


async def _read_natures(
    session: AsyncSession, workspace_id: uuid.UUID, parts: list[_Part], start: date, end: date, today: date
) -> dict[uuid.UUID, MoneyMapNature]:
    spent = [part for part in parts if part.group == "expenses"]
    if not spent:
        return {}
    natures: dict[uuid.UUID, MoneyMapNature] = {}
    # From the weakest claim to the strongest: the last one written stays.
    charged = await _card_natures(session, workspace_id, min(part.on for part in spent), end, today)
    natures.update({tx_id: nature for tx_id, nature in charged.items() if nature == "habit"})
    linked = (
        await session.execute(
            select(Transaction.id, RecurringTransaction.loan_account_id)
            .join(RecurringTransaction, RecurringTransaction.id == Transaction.recurring_transaction_id)
            .where(
                Transaction.workspace_id == workspace_id, _period_col() >= start, _period_col() <= end,
            )
        )
    ).all()
    natures.update({tx_id: "recurring" for tx_id, _ in linked})
    natures.update({tx_id: nature for tx_id, nature in charged.items() if nature == "subscription"})
    natures.update({part.transaction_id: "installment" for part in spent if part.installment and part.transaction_id})
    natures.update({tx_id: "debt" for tx_id, loan_id in linked if loan_id})
    # A payment split into principal and interest pays a loan (ADR 0115).
    natures.update(
        dict.fromkeys(
            (
                await session.execute(
                    select(MortgagePaymentAllocation.payment_transaction_id).where(
                        MortgagePaymentAllocation.workspace_id == workspace_id
                    )
                )
            ).scalars(),
            "debt",
        )
    )
    return natures


async def _card_natures(
    session: AsyncSession, workspace_id: uuid.UUID, first: date, end: date, today: date
) -> dict[uuid.UUID, MoneyMapNature]:
    """The card charges that are a subscription or a habit. The detection
    looks a year back, so an older period is read as it was a year (or more)
    ago. What the person said is not one is left out (ADR 0210)."""
    out: dict[uuid.UUID, MoneyMapNature] = {}
    as_of = today
    while True:
        window_start = as_of - timedelta(days=card_recurring_service.LOOKBACK_DAYS)
        if window_start <= end:
            found = await card_recurring_service.detect_card_recurring(session, workspace_id, reference_date=as_of)
            for item in found.items:
                if item.hidden:
                    continue
                nature: MoneyMapNature = (
                    "subscription" if item.kind == CardRecurringKindEnum.SUBSCRIPTION else "habit"
                )
                for tx_id in item.transaction_ids:
                    out.setdefault(tx_id, nature)
        if window_start <= first:
            return out
        as_of = window_start


async def _grouping(
    session: AsyncSession, workspace_id: uuid.UUID, found: _Map, start: date, end: date, today: date,
    group_by: MoneyMapGroupBy,
) -> Callable[[_Part], Optional[str]]:
    """Says which spending type or nature a part is in; None for what stays
    by category: every group but the spending, and the spending by default."""
    if group_by == "spending_type":
        return lambda part: (part.spending_type or UNTYPED) if part.group == "expenses" else None
    if group_by == "nature":
        natures = await _natures(session, workspace_id, found.parts, start, end, today)

        def nature_of(part: _Part) -> Optional[str]:
            if part.group != "expenses":
                return None
            if part.ahead or part.transaction_id is None:
                return part.nature
            return natures.get(part.transaction_id, "one_off")

        return nature_of
    return lambda part: None


async def _currency(session: AsyncSession, workspace_id: uuid.UUID) -> str:
    workspace = await session.get(Workspace, workspace_id)
    return workspace.default_currency if workspace else get_settings().default_currency


def _in_accounts(parts: list[_Part], account_ids: Optional[Iterable[uuid.UUID]]) -> list[_Part]:
    if account_ids is None:
        return parts
    wanted = set(account_ids)
    return [part for part in parts if part.account_id in wanted]


def _total(parts: Iterable[_Part]) -> Decimal:
    return sum((part.amount for part in parts), ZERO).quantize(CENT)


def can_forecast(start: date, end: date, today: date, account_ids: Optional[Iterable[uuid.UUID]]) -> bool:
    """Only the month under way, whole, and with every account: a budget and
    the cash plan are of the month and of no account in particular."""
    return start == today.replace(day=1) and today <= end <= _month_end(today) and account_ids is None


async def _ahead(
    session: AsyncSession, workspace_id: uuid.UUID, currency: str, found: _Map, today: date, scope: MoneyMapScope
):
    """What the month still expects, kept per data version (ADR 0169): the
    map and each node opened from it read the same."""
    from app.services import money_map_forecast_service

    return await shared_result(
        "money_map_ahead", workspace_id, {"currency": currency, "today": today, "scope": scope},
        lambda: money_map_forecast_service.read_ahead(
            session, workspace_id, currency, found, today, people=scope == "all"
        ),
    )


async def build_money_map(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    start: date,
    end: date,
    account_ids: Optional[Iterable[uuid.UUID]] = None,
    reference_date: Optional[date] = None,
    group_by: MoneyMapGroupBy = "category",
    forecast: bool = False,
    scope: MoneyMapScope = "mine",
) -> MoneyMapResponse:
    """The map from ``start`` to ``end``, never past today; ``account_ids``
    keeps only the rows of those accounts, ``group_by`` says what the
    spending's nodes are. ``forecast`` adds what the month under way still
    expects, and is ignored where :func:`can_forecast` says no (ADR 0228).
    ``scope`` ``all`` adds the people's nodes (ADR 0230)."""
    today = reference_date or app_today()
    forecast = forecast and can_forecast(start, end, today, account_ids)
    end = min(end, today)
    currency = await _currency(session, workspace_id)
    found = await _parts(session, workspace_id, currency, start, end, today)
    if scope == "all":
        found = await _with_people(session, workspace_id, currency, found, start, end, today)
    if account_ids is not None:
        account_ids = set(account_ids)
    parts = _in_accounts(found.parts, account_ids)
    round_trips = _in_accounts(found.round_trips, account_ids)
    ahead = await _ahead(session, workspace_id, currency, found, today, scope) if forecast else None
    if ahead is not None:
        parts = parts + ahead.parts

    totals: dict[MoneyMapGroup, Decimal] = defaultdict(Decimal)
    inside = await _grouping(session, workspace_id, found, start, end, today, group_by)
    by_node: dict[tuple[MoneyMapGroup, str, bool], list[_Part]] = defaultdict(list)
    for part in parts:
        totals[part.group] += part.amount
        tag = inside(part)
        by_node[(part.group, tag or part.key, tag is not None)].append(part)

    ids = {part.category_id for part in parts if part.category_id}
    categories = {
        category_id: (name, icon, color)
        for category_id, name, icon, color in (
            await session.execute(
                select(Category.id, Category.name, Category.icon, Category.color).where(
                    Category.workspace_id == workspace_id, Category.id.in_(ids)
                )
            )
        ).all()
    } if ids else {}
    names = (
        (await own_share_service.people(session, workspace_id))[1] if any(part.person for part in parts) else {}
    )

    def category_of(own: list[_Part]) -> MoneyMapCategory:
        if own[0].group in PEOPLE:
            person = own[0].person
            return MoneyMapCategory(key=own[0].key, name=names.get(person) if person else None, **figures(own))
        category_id = own[0].category_id
        name, icon, color = categories.get(category_id, (None, None, None)) if category_id else (None, None, None)
        return MoneyMapCategory(
            key=own[0].key, category_id=category_id, name=name, icon=icon, color=color,
            **figures(own),
        )

    def figures(own: list[_Part]) -> dict:
        return {
            "amount": _total(own),
            "forecast": _total(part for part in own if part.ahead),
            "count": len({part.transaction_id for part in own if not part.ahead}),
        }

    nodes = []
    for (group, key, grouped), own in by_node.items():
        if not grouped:
            nodes.append(MoneyMapNode(group=group, **category_of(own).model_dump()))
            continue
        by_category: dict[str, list[_Part]] = defaultdict(list)
        for part in own:
            by_category[part.key].append(part)
        nodes.append(
            MoneyMapNode(
                group=group, key=key, **figures(own),
                categories=sorted(
                    map(category_of, by_category.values()), key=lambda c: (-c.amount, c.name or "", c.key)
                ),
            )
        )
    nodes.sort(key=lambda n: (_GROUPS.index(n.group), -n.amount, n.name or "", n.key))

    result = totals["income"] + totals["paid_back"] - totals["expenses"] - totals["advanced"]
    surplus = (
        result + totals["withdrawals"] + totals["moved_in"] - totals["contributions"] - totals["moved_out"]
    )
    outlook = None
    if ahead is not None:
        still = {group: _total(p for p in ahead.parts if p.group == group) for group in _GROUPS}
        outlook = MoneyMapForecast(
            today=today,
            result_today=(
                result - still["income"] - still["paid_back"] + still["expenses"] + still["advanced"]
            ).quantize(CENT),
            cash_result=ahead.cash_result,
            bridge=ahead.bridge(result.quantize(CENT)),
            **still,
        )
    return MoneyMapResponse(
        start=start,
        end=_month_end(today) if ahead is not None else end,
        forecast=outlook,
        currency=currency,
        scope=scope,
        result=result.quantize(CENT),
        surplus=surplus.quantize(CENT),
        round_trips=sum((part.amount for part in round_trips), ZERO).quantize(CENT),
        round_trip_count=len(round_trips),
        nodes=nodes,
        unconverted_currencies=sorted({*found.unconverted, *(ahead.unconverted if ahead else ())}),
        **{group: totals[group].quantize(CENT) for group in _GROUPS},
    )


async def node_transactions(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    start: date,
    end: date,
    group: MoneyMapGroup,
    key: Optional[str] = None,
    account_ids: Optional[Iterable[uuid.UUID]] = None,
    reference_date: Optional[date] = None,
    group_by: MoneyMapGroupBy = "category",
    category: Optional[str] = None,
    forecast: bool = False,
    scope: MoneyMapScope = "mine",
) -> MoneyMapTransactionsResponse:
    """The rows of one node, newest first, or of a whole group without
    ``key``. They add up to what the map shows for it. ``group_by`` is the
    one the node was read with, and so are ``forecast`` and ``scope``; ``category`` keeps
    one category of it."""
    today = reference_date or app_today()
    forecast = forecast and can_forecast(start, end, today, account_ids)
    end = min(end, today)
    currency = await _currency(session, workspace_id)
    found = await _parts(session, workspace_id, currency, start, end, today)
    if scope == "all":
        found = await _with_people(session, workspace_id, currency, found, start, end, today)
    inside = await _grouping(session, workspace_id, found, start, end, today, group_by)
    rows = _in_accounts(found.parts, account_ids)
    if forecast:
        rows = rows + (await _ahead(session, workspace_id, currency, found, today, scope)).parts
    parts = [
        part for part in rows
        if part.group == group
        and (key is None or (inside(part) or part.key) == key)
        and (category is None or part.key == category)
    ]
    done = [part for part in parts if not part.ahead]
    transactions = {
        tx.id: (tx, account_name)
        for tx, account_name in (
            await session.execute(
                select(Transaction, account_shown_name())
                .options(without_payload())
                .join(Account, Account.id == Transaction.account_id)
                .where(
                    Transaction.workspace_id == workspace_id,
                    Transaction.id.in_({part.transaction_id for part in done}),
                )
            )
        ).all()
    } if done else {}
    category_ids = {part.category_id for part in parts if part.category_id}
    names = {
        category_id: name
        for category_id, name in (
            await session.execute(
                select(Category.id, Category.name).where(
                    Category.workspace_id == workspace_id, Category.id.in_(category_ids)
                )
            )
        ).all()
    } if category_ids else {}
    payee_names = await _payee_names(session, workspace_id) if done else {}

    out: list[MoneyMapTransaction] = []
    for part in sorted(done, key=lambda p: (p.on, abs(p.amount)), reverse=True):
        if part.transaction_id is None:
            continue
        tx, account_name = transactions[part.transaction_id]
        amount = part.amount.quantize(CENT)
        partial = tx.currency != currency or abs(tx.amount) != abs(amount)
        out.append(
            MoneyMapTransaction(
                transaction_id=tx.id,
                date=part.on,
                name=_shown_name(tx, payee_names),
                account_name=account_name,
                category_name=names.get(part.category_id) if part.category_id else None,
                amount=amount,
                whole=abs(tx.amount) if partial else None,
                whole_currency=tx.currency if partial else None,
            )
        )
    return MoneyMapTransactionsResponse(
        currency=currency,
        total=_total(parts),
        transactions=out,
        forecast=[
            MoneyMapForecastRow(
                kind=part.ahead, name=part.name, date=None if part.undated else part.on, on_card=part.on_card,
                category_name=names.get(part.category_id) if part.category_id else None,
                amount=part.amount.quantize(CENT),
            )
            # By day, then what has none, the largest first.
            for part in sorted(parts, key=lambda p: (p.undated, p.on, -abs(p.amount)))
            if part.ahead
        ],
    )
