"""What the people you split with still owe you, for the cash plan (ADR 0175).

Each person in the people group (ADR 0174) has a balance: what they owe you
after the splits and the payments registered (the same number as "Saldo de X"
in the "Received from a person" dialog). A person with a ``pays_on_day`` is
expected to pay all of it on the next such day, so the cash plan counts it as
a dated income. A person with no day is listed apart as "to receive, no date"
and never projected: the plan does not guess when they will pay.

Only a person who owes you counts. A negative balance (you owe them) is not an
income, and the cash plan's outflows already hold what you pay.
"""

import calendar
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import GroupMember
from app.models.group_settlement import GroupSettlement
from app.services import balance_service, rule_people_service
from app.services.fx_rate_service import convert_or_none

CENT = Decimal("0.01")


@dataclass
class PersonReceivable:
    member_id: uuid.UUID
    name: str
    amount: Decimal
    # The next day they pay; None when they have no fixed day.
    date: Optional[date]


def next_pay_day(pays_on_day: int, today: date) -> date:
    """The first date after ``today`` that falls on that day of a month; a
    short month pays on its last day (the 31st becomes the 30th, or 28th)."""
    year, month = today.year, today.month
    while True:
        day = min(pays_on_day, calendar.monthrange(year, month)[1])
        candidate = date(year, month, day)
        if candidate > today:
            return candidate
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


async def receivables(
    session: AsyncSession, workspace_id: uuid.UUID, currency: str, today: date
) -> tuple[list[PersonReceivable], list[str]]:
    """Who owes you something, in ``currency``, and the currencies left out for
    want of a rate. Nothing is read beyond the group lookup when the workspace
    has no people group."""
    group = await rule_people_service.people_group(session, workspace_id)
    if group is None:
        return [], []
    balances = await balance_service.compute_balances(session, group.id, workspace_id, group.user_id)
    if not balances or not balances["lines"]:
        return [], []

    owed: dict[uuid.UUID, Decimal] = {}
    unconverted: set[str] = set()
    for line in balances["lines"]:
        amount = line["amount"]
        if line["currency"] != currency:
            converted, _ = await convert_or_none(
                session, amount, line["currency"], currency, today, allow_fetch=False
            )
            if converted is None:
                unconverted.add(line["currency"])
                continue
            amount = converted
        owed[line["member_id"]] = owed.get(line["member_id"], Decimal("0")) + amount

    owed = {m: a for m, a in owed.items() if a.quantize(CENT) > 0}
    if not owed:
        return [], sorted(unconverted)
    members = (
        await session.execute(select(GroupMember).where(GroupMember.id.in_(owed), GroupMember.is_self.is_(False)))
    ).scalars().all()
    out = [
        PersonReceivable(
            member_id=m.id,
            name=m.name,
            amount=owed[m.id].quantize(CENT),
            date=next_pay_day(m.pays_on_day, today) if m.pays_on_day else None,
        )
        for m in members
    ]
    out.sort(key=lambda r: (r.date is None, r.date or today, r.name.lower()))
    return out, sorted(unconverted)


async def paid_back_by_dated_people(
    session: AsyncSession, workspace_id: uuid.UUID, since: date
) -> dict[uuid.UUID, Decimal]:
    """For each credit received from a person who has a day they pay, what of
    it paid that person's debt (from ``since`` on). The plan projects such a
    person's next payment on its own, so the typical income taken from the
    past leaves these amounts out instead of counting them twice."""
    rows = await session.execute(
        select(GroupSettlement.receiver_transaction_id, GroupSettlement.amount)
        .join(GroupMember, GroupSettlement.from_member_id == GroupMember.id)
        .where(
            GroupSettlement.workspace_id == workspace_id,
            GroupSettlement.receiver_transaction_id.is_not(None),
            GroupSettlement.date >= since,
            GroupMember.pays_on_day.is_not(None),
        )
    )
    out: dict[uuid.UUID, Decimal] = {}
    for tx_id, amount in rows.all():
        out[tx_id] = out.get(tx_id, Decimal("0")) + Decimal(str(amount))
    return out
