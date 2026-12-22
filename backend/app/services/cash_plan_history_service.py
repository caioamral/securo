"""The cash plan looking back (ADR 0138): the months before this one.

The money in the liquid accounts at the end of each month, and what came in
and went out of them, read the way the Cash screen reads the month under way
(``cash_plan_service._month_so_far``): a card's spending shows when its bill
is paid, and a move between one's own accounts is neither in nor out.

It is a read of what already happened, so nothing is stored: the balance of
each day comes from one grouped query per liquid account for the whole window
and each month from one query of its own movements. The view cache keeps the
answer until a row changes (ADR 0098).
"""

import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.models.account import Account
from app.models.category import Category
from app.models.workspace import Workspace
from app.schemas.forecast import CashPlanDaily, CashPlanHistoryMonth, CashPlanHistoryResponse
from app.services import account_service
from app.services.cash_plan_service import (
    CENT,
    ZERO,
    _Card,
    _in,
    _month_end,
    _month_so_far,
    month_inputs,
    _payee_names,
    moved_in_lines,
)
from app.services.cashflow_forecast_service import _LIQUID_ACCOUNT_TYPES, liquid_and_card_balances
from app.services.loan_schedule import add_months

MAX_HISTORY_MONTHS = 36


async def daily_balances(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    date_from: date,
    today: date,
    currency: str,
    accounts: list[dict],
    available: Decimal,
) -> dict[date, Decimal]:
    """The money in the liquid accounts at the end of each day from
    ``date_from`` to today, ending on today's balance (as the month so far
    does on the Cash screen)."""
    actual: dict[date, Decimal] = defaultdict(Decimal)
    liquid = [acc for acc in accounts if acc["type"] in _LIQUID_ACCOUNT_TYPES]
    loaded = await account_service.get_accounts_by_id(session, [acc["id"] for acc in liquid], workspace_id)
    for acc in liquid:
        series = (
            await account_service.get_account_balance_history(
                session, acc["id"], workspace_id, date_from=date_from, date_to=today,
                account=loaded.get(acc["id"]),
            )
            or []
        )
        for point in series:
            value = await _in(session, Decimal(str(point["balance"])), acc["currency"], currency, today)
            if value is not None:
                actual[date.fromisoformat(point["date"])] += value
    offset = available - actual.get(today, available)
    return {d: v + offset for d, v in actual.items()}


async def build_cash_plan_history(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    months: int = 6,
    reference_date: Optional[date] = None,
    with_daily: bool = False,
) -> CashPlanHistoryResponse:
    months = max(1, min(months, MAX_HISTORY_MONTHS))
    today = reference_date or app_today()
    month_start = today.replace(day=1)
    first = add_months(month_start, -months)
    workspace = await session.get(Workspace, workspace_id)
    currency = workspace.default_currency if workspace else get_settings().default_currency

    accounts = await account_service.get_accounts(session, workspace_id)
    available, _, unconverted = await liquid_and_card_balances(session, accounts, currency, today)
    liquid_ids = {a["id"] for a in accounts if a["type"] in _LIQUID_ACCOUNT_TYPES}
    card_ids = {a["id"] for a in accounts if a["type"] == "credit_card"}
    cards: dict[uuid.UUID, _Card] = {}
    if card_ids:
        for account in (await session.execute(select(Account).where(Account.id.in_(card_ids)))).scalars():
            cards[account.id] = _Card(account)

    # One day before the first month, so the first month has its start.
    balance_by_day = await daily_balances(
        session, workspace_id, first - timedelta(days=1), today, currency, accounts, available
    )

    def _balance_on(day: date) -> Decimal:
        # A day with no point (before the oldest movement) holds the closest one after it.
        while day <= today and day not in balance_by_day:
            day += timedelta(days=1)
        return balance_by_day.get(day, available)

    category_names = {
        c_id: name
        for c_id, name in (
            await session.execute(select(Category.id, Category.name).where(Category.workspace_id == workspace_id))
        ).all()
    }
    payee_names = await _payee_names(session, workspace_id)

    # Read once for the whole window, then cut by month: the queries do not
    # grow with the months asked for.
    inputs = await month_inputs(
        session, workspace_id, liquid_ids, set(cards), first, _month_end(add_months(first, months - 1))
    )
    rows: list[CashPlanHistoryMonth] = []
    for n in range(months):
        m = add_months(first, n)
        end = _month_end(m)
        came, went, lines, spending, committed = await _month_so_far(
            session,
            workspace_id,
            currency,
            m,
            end,
            liquid_ids,
            cards,
            category_names,
            unconverted,
            lambda *_: [],
            payee_names,
            inputs=inputs,
        )
        start = _balance_on(m - timedelta(days=1)).quantize(CENT)
        balance = _balance_on(end).quantize(CENT)
        rows.append(
            CashPlanHistoryMonth(
                month=m,
                start=start,
                balance=balance,
                inflow=came,
                outflow=went,
                spending=spending,
                committed=committed,
                lines=lines,
                result=balance - start,
                moved=moved_in_lines(lines).quantize(CENT),
            )
        )

    daily: list[CashPlanDaily] = []
    if with_daily:
        # A day's net: what the balance rose or fell by (the days of the
        # past are not itemized here, the month's lines are).
        for d in sorted(balance_by_day):
            if not first <= d < month_start:
                continue
            net = balance_by_day[d] - balance_by_day.get(d - timedelta(days=1), balance_by_day[d])
            daily.append(
                CashPlanDaily(
                    date=d,
                    balance=balance_by_day[d].quantize(CENT),
                    inflow=max(net, ZERO).quantize(CENT),
                    outflow=max(-net, ZERO).quantize(CENT),
                )
            )
    return CashPlanHistoryResponse(
        workspace_id=workspace_id,
        currency=currency,
        today=today,
        months=rows,
        daily=daily,
        balances=[
            _balance_on(first + timedelta(days=i)).quantize(CENT) for i in range((month_start - first).days)
        ],
        unconverted_currencies=sorted(unconverted),
    )
