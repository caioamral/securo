"""What the people you split with still owe you, for the cash plan (ADR 0175).

Each person in the people group (ADR 0174) has a balance: what they owe you
after the splits and the payments registered (the same number as "Saldo de X"
in the "Received from a person" dialog). A person with a ``pays_on_day`` is
expected to pay all of it on the next such day, so the cash plan counts it as
a dated income, for what was dated up to their cutoff (a card that closes on the
30th, paid on the 5th: what was bought up to the 30th; an installment of a later
month is not owed yet). A person with no day is listed apart as "to receive, no date"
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


def cutoff_before(pay_date: date, closing_day: int) -> date:
    """The last date strictly before ``pay_date`` that falls on ``closing_day``
    of a month (a short month closes on its last day)."""
    year, month = pay_date.year, pay_date.month
    while True:
        candidate = date(year, month, min(closing_day, calendar.monthrange(year, month)[1]))
        if candidate < pay_date:
            return candidate
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)


def owed_until(pay_date: date, charges_until_day: Optional[int]) -> date:
    """What a person pays on ``pay_date`` is what was dated up to this date:
    the last closing of their bill before it, or the day they pay itself when
    they have no closing day."""
    return cutoff_before(pay_date, charges_until_day) if charges_until_day else pay_date


async def receivables(
    session: AsyncSession, workspace_id: uuid.UUID, currency: str, today: date
) -> tuple[list[PersonReceivable], list[str]]:
    """Who owes you something, in ``currency``, and the currencies left out for
    want of a rate. A person with a day owes what was dated up to their cutoff
    for that day (later installments are not owed yet); one with none owes all
    of it, listed apart. Nothing is read beyond the group lookup when the
    workspace has no people group."""
    group = await rule_people_service.people_group(session, workspace_id)
    if group is None:
        return [], []
    members = list(
        (
            await session.execute(
                select(GroupMember).where(GroupMember.group_id == group.id, GroupMember.is_self.is_(False))
            )
        ).scalars()
    )
    if not members:
        return [], []
    pay_dates = {m.id: next_pay_day(m.pays_on_day, today) for m in members if m.pays_on_day}
    cutoffs = {
        m.id: owed_until(pay_dates[m.id], m.charges_until_day) for m in members if m.id in pay_dates
    }
    balances = await balance_service.compute_balances(
        session, group.id, workspace_id, group.user_id, split_cutoffs=cutoffs
    )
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

    by_id = {m.id: m for m in members}
    out = [
        PersonReceivable(member_id=m_id, name=by_id[m_id].name, amount=a.quantize(CENT), date=pay_dates.get(m_id))
        for m_id, a in owed.items()
        if m_id in by_id and a.quantize(CENT) > 0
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
