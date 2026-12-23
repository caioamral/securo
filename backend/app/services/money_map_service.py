"""The Money Map: where the money came from and where it went (ADR 0221).

What was earned and spent is what Income × Consumption reads
(``income_consumption_service._items``): a card purchase on the day it was
made, each installment in its own month, only the person's own part, card
bill payments and moves between own accounts left out. The map adds two
things that report leaves out: what has no category yet, so it can be seen
and filed, and the money that moves without being earned or spent (invested,
taken back, lent, advanced for a company), each apart from the result.

It shows only what is done; nothing here is forecast.
"""
import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.core.view_cache import shared_result
from app.models.account import Account, account_shown_name
from app.models.category import Category
from app.models.transaction import Transaction
from app.models.workspace import Workspace
from app.schemas.money_map import (
    MoneyMapGroup,
    MoneyMapNode,
    MoneyMapResponse,
    MoneyMapTransaction,
    MoneyMapTransactionsResponse,
)
from app.services import account_service, recurring_detector_service
from app.services._query_filters import counts_as_done, without_payload
from app.services.budget_report_service import _period, _period_col, done_parts
from app.services.cash_plan_service import _payee_names, _shown_name
from app.services.cashflow_forecast_service import _LIQUID_ACCOUNT_TYPES
from app.services.income_consumption_service import SEASON_YEARS_FROM, _income_rule, _items
from app.services.loan_schedule import add_months

ZERO = Decimal("0")
CENT = Decimal("0.01")
UNCATEGORIZED = "uncategorized"
# The groups where money comes in; in the others it goes out.
_INFLOW: frozenset[MoneyMapGroup] = frozenset({"income", "withdrawals", "moved_in"})
_GROUPS: tuple[MoneyMapGroup, ...] = (
    "income", "expenses", "contributions", "withdrawals", "moved_in", "moved_out",
)


@dataclass
class _Part:
    """A transaction, or its part in one category, on one side of the map."""

    transaction_id: uuid.UUID
    account_id: uuid.UUID
    group: MoneyMapGroup
    category_id: Optional[uuid.UUID]
    on: date
    amount: Decimal  # in the group's direction, in the workspace's currency

    @property
    def key(self) -> str:
        return str(self.category_id) if self.category_id else UNCATEGORIZED


@dataclass
class _Map:
    parts: list[_Part]
    round_trips: list[_Part]  # the money out of each pair, once
    unconverted: list[str]


async def _parts(
    session: AsyncSession, workspace_id: uuid.UUID, currency: str, start: date, end: date, today: date
) -> _Map:
    """Every part of the map, kept per data version (ADR 0169): the map and
    each node opened from it read the same ones."""
    return await shared_result(
        "money_map_parts", workspace_id, {"currency": currency, "start": start, "end": end, "today": today},
        lambda: _read_parts(session, workspace_id, currency, start, end, today),
    )


async def _read_parts(
    session: AsyncSession, workspace_id: uuid.UUID, currency: str, start: date, end: date, today: date
) -> _Map:
    unconverted: set[str] = set()
    # Only which accounts, not their balances, which cost several queries each.
    in_scope = await account_service._account_ids_in_scope(session, workspace_id, include_closed=False)
    kinds = (await session.execute(select(Account.id, Account.type).where(Account.id.in_(in_scope)))).all()
    liquid_ids = {account_id for account_id, kind in kinds if kind in _LIQUID_ACCOUNT_TYPES}
    card_ids = {account_id for account_id, kind in kinds if kind == "credit_card"}

    # The same window Income × Consumption reads for the end's month: whether a
    # category is income depends on it, so both screens file it the same way.
    last_closed = add_months(today.replace(day=1), -1)
    read_from = add_months(min(end.replace(day=1), last_closed), -(SEASON_YEARS_FROM - 1))
    items, _ = await _items(
        session, workspace_id, currency, min(read_from, start.replace(day=1)), today, unconverted
    )
    _, _, is_income = await _income_rule(session, workspace_id, items)

    parts: list[_Part] = []

    def add(
        transaction_id: uuid.UUID, account_id: uuid.UUID, group: MoneyMapGroup,
        category_id: Optional[uuid.UUID], on: date, signed: Decimal,
    ) -> None:
        amount = signed if group in _INFLOW else -signed
        parts.append(_Part(transaction_id, account_id, group, category_id, on, amount))

    for item in items:
        if start <= item.on <= end and item.transaction_id and item.account_id:
            group: MoneyMapGroup = "income" if is_income(item) else "expenses"
            add(item.transaction_id, item.account_id, group, item.category_id, item.on, item.signed)
    # Nothing says what an uncategorized row is, so money in and out are never netted.
    for tx, signed, _, _ in await done_parts(
        session, workspace_id, currency, liquid_ids, card_ids, start, end, unconverted, as_of=today,
        uncategorized=True,
    ):
        add(tx.id, tx.account_id, "income" if signed > 0 else "expenses", None, _period(tx), signed)

    moved = await _moved(session, workspace_id, currency, liquid_ids | card_ids, start, end, today, unconverted)
    kept, round_trips = _without_round_trips(moved)
    return _Map(parts + kept, round_trips, sorted(unconverted))


async def _moved(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    currency: str,
    account_ids: set[uuid.UUID],
    start: date,
    end: date,
    today: date,
    unconverted: set[str],
) -> list[_Part]:
    """The money that moves, read from the accounts and cards the person
    spends from, so the other leg of a move is not counted.

    Invested and taken back: a transfer-like category that counts as saved,
    or a payment into an asset (ADR 0090) whose category does not already say
    it is a move between own accounts. Any other transfer-like category with
    separate directions (ADR 0107), such as money lent, moves under its own
    name. The transfer-like categories left are moves between own accounts."""
    if not account_ids:
        return []
    line = recurring_detector_service.category_parts(workspace_id, pnl=False)
    # An outer join leaves these null for a part with no category.
    saved = Category.treat_as_transfer.is_(True) & Category.counts_as_saved.is_(True)
    into_asset = Transaction.asset_id.isnot(None) & or_(
        Category.id.is_(None), Category.treat_as_transfer.is_(False)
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
        out.append(_Part(tx.id, tx.account_id, group, category_id, _period(tx), value))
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


async def _currency(session: AsyncSession, workspace_id: uuid.UUID) -> str:
    workspace = await session.get(Workspace, workspace_id)
    return workspace.default_currency if workspace else get_settings().default_currency


def _in_accounts(parts: list[_Part], account_ids: Optional[Iterable[uuid.UUID]]) -> list[_Part]:
    if account_ids is None:
        return parts
    wanted = set(account_ids)
    return [part for part in parts if part.account_id in wanted]


async def build_money_map(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    start: date,
    end: date,
    account_ids: Optional[Iterable[uuid.UUID]] = None,
    reference_date: Optional[date] = None,
) -> MoneyMapResponse:
    """The map from ``start`` to ``end``, never past today; ``account_ids``
    keeps only the rows of those accounts."""
    today = reference_date or app_today()
    end = min(end, today)
    currency = await _currency(session, workspace_id)
    found = await _parts(session, workspace_id, currency, start, end, today)
    if account_ids is not None:
        account_ids = set(account_ids)
    parts = _in_accounts(found.parts, account_ids)
    round_trips = _in_accounts(found.round_trips, account_ids)

    totals: dict[MoneyMapGroup, Decimal] = defaultdict(Decimal)
    amounts: dict[tuple[MoneyMapGroup, Optional[uuid.UUID]], Decimal] = defaultdict(Decimal)
    rows: dict[tuple[MoneyMapGroup, Optional[uuid.UUID]], set[uuid.UUID]] = defaultdict(set)
    for part in parts:
        totals[part.group] += part.amount
        amounts[(part.group, part.category_id)] += part.amount
        rows[(part.group, part.category_id)].add(part.transaction_id)

    ids = {category_id for _, category_id in amounts if category_id}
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
    nodes = []
    for (group, category_id), amount in amounts.items():
        name, icon, color = categories.get(category_id, (None, None, None)) if category_id else (None, None, None)
        nodes.append(
            MoneyMapNode(
                group=group, key=str(category_id) if category_id else UNCATEGORIZED, category_id=category_id,
                name=name, icon=icon, color=color, amount=amount.quantize(CENT),
                count=len(rows[(group, category_id)]),
            )
        )
    nodes.sort(key=lambda n: (_GROUPS.index(n.group), -n.amount, n.name or "", n.key))

    result = totals["income"] - totals["expenses"]
    surplus = (
        result + totals["withdrawals"] + totals["moved_in"] - totals["contributions"] - totals["moved_out"]
    )
    return MoneyMapResponse(
        start=start,
        end=end,
        currency=currency,
        result=result.quantize(CENT),
        surplus=surplus.quantize(CENT),
        round_trips=sum((part.amount for part in round_trips), ZERO).quantize(CENT),
        round_trip_count=len(round_trips),
        nodes=nodes,
        unconverted_currencies=found.unconverted,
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
) -> MoneyMapTransactionsResponse:
    """The rows of one node, newest first, or of a whole group without
    ``key``. They add up to what the map shows for it."""
    today = reference_date or app_today()
    end = min(end, today)
    currency = await _currency(session, workspace_id)
    found = await _parts(session, workspace_id, currency, start, end, today)
    parts = [
        part for part in _in_accounts(found.parts, account_ids)
        if part.group == group and (key is None or part.key == key)
    ]
    transactions = {
        tx.id: (tx, account_name)
        for tx, account_name in (
            await session.execute(
                select(Transaction, account_shown_name())
                .options(without_payload())
                .join(Account, Account.id == Transaction.account_id)
                .where(
                    Transaction.workspace_id == workspace_id,
                    Transaction.id.in_({part.transaction_id for part in parts}),
                )
            )
        ).all()
    } if parts else {}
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
    payee_names = await _payee_names(session, workspace_id) if parts else {}

    out: list[MoneyMapTransaction] = []
    for part in sorted(parts, key=lambda p: (p.on, abs(p.amount)), reverse=True):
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
        total=sum((part.amount for part in parts), ZERO).quantize(CENT),
        transactions=out,
    )
