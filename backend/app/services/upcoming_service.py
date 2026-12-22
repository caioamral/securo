"""What is coming in and going out, for the dashboard's "what is coming" card.

It reads the cash plan (``build_cash_plan``, kept per data version and shared
with Free to spend, ADR 0169) and slices its dated flows: no new calculation,
so the card and the Cash screen never disagree. A flow with no day (a budget's
remainder, the averages) is not listed; only what has a date is.

The window runs to the end of the month and, in the month's last ten days, to
the 10th of the next one. Each side shows its first flows (``OUTFLOW_LIMIT``
and ``INFLOW_LIMIT``, counting the ones of the current month too) and says what
the rest adds up to. Flows are never grouped: three installments of the same
consortium are three lines.
"""

import calendar
import re
import uuid
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.category import Category
from app.schemas.dashboard import UpcomingItem, UpcomingResponse, UpcomingSide
from app.schemas.forecast import FlowDirectionEnum
from app.services import cash_plan_service

OUTFLOW_LIMIT = 4
INFLOW_LIMIT = 2
# In the last days of the month the window reaches into the next one.
LOOKAHEAD_DAYS = 10
NEXT_MONTH_UNTIL_DAY = 10
ZERO = Decimal("0")

# What the bank puts in front of a name (a bill paid, a Pix) says nothing the
# category does not.
_PREFIXES = re.compile(r"^\s*(pagamento de conta|pagamento com pix|pix\s*-)\s*", re.IGNORECASE)


def window_end(today: date) -> date:
    """The last day the card looks at: the end of the month, or the 10th of the
    next one in the month's last ``LOOKAHEAD_DAYS`` days."""
    last = calendar.monthrange(today.year, today.month)[1]
    if today.day <= last - LOOKAHEAD_DAYS:
        return date(today.year, today.month, last)
    year, month = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
    return date(year, month, NEXT_MONTH_UNTIL_DAY)


def clean_title(name: str) -> str:
    cleaned = _PREFIXES.sub("", name or "").strip()
    return cleaned or (name or "").strip()


def _order(item: UpcomingItem) -> tuple:
    # The earliest first; on the same day the larger amount.
    return (item.date, -item.amount, item.title.lower())


def _side(items: list[UpcomingItem], limit: int) -> UpcomingSide:
    items = sorted(items, key=_order)
    shown, hidden = items[:limit], items[limit:]
    return UpcomingSide(
        total=sum((i.amount for i in items), ZERO),
        items=shown,
        hidden_count=len(hidden),
        hidden_total=sum((i.amount for i in hidden), ZERO),
    )


async def get_upcoming(
    session: AsyncSession, workspace_id: uuid.UUID, today: Optional[date] = None
) -> UpcomingResponse:
    today = today or app_today()
    end = window_end(today)
    # Two months always cover the window; the same question Free to spend
    # asks, so the plan is worked out once for both.
    plan = await cash_plan_service.build_cash_plan(session, workspace_id, months=2, reference_date=today)

    out: list[tuple[UpcomingItem, uuid.UUID | None]] = []
    inn: list[tuple[UpcomingItem, uuid.UUID | None]] = []
    for month in plan.months:
        for line in month.sheet:
            target = inn if line.direction == FlowDirectionEnum.INFLOW else out
            if line.kind == "bill" and line.bill is not None:
                bill = line.bill
                if today < bill.due_date <= end and line.due > 0:
                    item = UpcomingItem(
                        date=bill.due_date, title=(bill.account_name or "").strip(), kind="bill",
                        amount=line.due, estimated=bill.estimated,
                    )
                    target.append((item, None))
            elif line.kind in ("budget", "dated", "person"):
                for dated in line.dated:
                    if not (today < dated.date <= end) or dated.amount <= 0:
                        continue
                    item = UpcomingItem(
                        date=dated.date, title=clean_title(dated.name),
                        kind="person" if line.kind == "person" else "dated", amount=dated.amount,
                    )
                    target.append((item, dated.category_id))

    outflow = _side([i for i, _ in out], OUTFLOW_LIMIT)
    inflow = _side([i for i, _ in inn], INFLOW_LIMIT)

    # Name the category of the few lines shown: one query, whatever the size.
    category_of = {id(i): c for i, c in out + inn}
    shown = outflow.items + inflow.items
    ids = {category_of[id(i)] for i in shown if category_of.get(id(i))}
    if ids:
        rows = await session.execute(select(Category.id, Category.name).where(Category.id.in_(ids)))
        names = {category_id: name for category_id, name in rows.all()}
        for item in shown:
            category_id = category_of.get(id(item))
            if category_id in names:
                item.subtitle = names[category_id]

    return UpcomingResponse(
        currency=plan.currency, today=today, window_end=end, outflow=outflow, inflow=inflow
    )
