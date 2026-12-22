"""What the people you split with still owe you, for the cash plan (ADR 0175).

Each person in the people group (ADR 0174) has a balance: what they owe you
after the splits and the payments registered (the same number as "Saldo de X"
in the "Received from a person" dialog). A person with a ``pays_on_day`` pays
on that day every month, so the cash plan counts a dated income on each of them
(ADR 0176): on a pay day, what was dated between their previous cutoff and this
one (a card that closes on the 30th, paid on the 5th: what was bought from the
31st of the month before to the 30th; an installment of a later month is owed on
a later day). A person with no day is listed apart as "to receive, no date"
and never projected: the plan does not guess when they will pay.

A person with ``charges_by_card_bill`` has no cutoff day: a card purchase is
owed on the first pay day on or after the close of the bill it sits on, every
other row by its date (ADR 0217).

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
from app.models.transaction import Transaction
from app.models.transaction_split import TransactionSplit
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


def pay_dates(pays_on_day: int, today: date, horizon_end: Optional[date]) -> list[date]:
    """Each date after ``today`` a person pays, up to ``horizon_end`` (the next
    one only when there is no horizon). The first is always returned."""
    first = next_pay_day(pays_on_day, today)
    out = [first]
    if horizon_end is None:
        return out
    year, month = first.year, first.month
    while True:
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        nxt = date(year, month, min(pays_on_day, calendar.monthrange(year, month)[1]))
        if nxt > horizon_end:
            return out
        out.append(nxt)


def due_by_window(gross: list[Decimal], settled: Decimal) -> list[Decimal]:
    """What falls due on each pay day, from what each window's splits add up to.

    What was already paid goes to the oldest window first: the balance after
    window k is its splits so far less every payment, and a window owes what that
    balance grew by (an overpayment carries into the next windows)."""
    out: list[Decimal] = []
    running = Decimal("0")
    previous = Decimal("0")
    for window in gross:
        running += window
        owed = max(running - settled, Decimal("0"))
        out.append(max(owed - previous, Decimal("0")))
        previous = max(previous, owed)
    return out


async def receivables(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    currency: str,
    today: date,
    horizon_end: Optional[date] = None,
    projected_rows: Optional[list[tuple[date, Optional[date], Transaction]]] = None,
) -> tuple[list[PersonReceivable], list[str]]:
    """Who owes you something, in ``currency``, and the currencies left out for
    want of a rate. A person with a day owes, on each day they pay up to
    ``horizon_end`` (the next one only without it), what was dated between their
    previous cutoff and this one (ADR 0176); one with none owes all of it,
    listed apart. Nothing is read beyond the group lookup when the workspace has
    no people group, and the splits are read once whatever the horizon.

    ``projected_rows`` are the installments still to come that have no row yet,
    each as (the day it is charged, the close of the bill it lands on or None
    for a card with no cycle, the latest row of its purchase): they are owed in
    the shares of that row's splits, as a row dated that day, on that bill,
    would be."""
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
    dated = {m.id: pay_dates(m.pays_on_day, today, horizon_end) for m in members if m.pays_on_day}
    cutoffs = {
        m.id: [owed_until(d, m.charges_until_day) for d in dated[m.id]] for m in members if m.id in dated
    }
    by_bill = {m.id for m in members if m.charges_by_card_bill}
    balances = await balance_service.compute_balances(
        session, group.id, workspace_id, group.user_id, split_windows=cutoffs, by_card_bill=by_bill
    )
    if not balances:
        return [], []

    by_id = {m.id: m for m in members}
    if projected_rows and dated:
        await _add_projected(session, balances["windows"], cutoffs, by_bill, projected_rows)
    unconverted: set[str] = set()
    out: list[PersonReceivable] = []

    async def converted(amount: Decimal, native: str, on: date) -> Optional[Decimal]:
        if native == currency:
            return amount
        value, _ = await convert_or_none(session, amount, native, currency, on, allow_fetch=False)
        if value is None:
            unconverted.add(native)
        return value

    # Those with no day owe all of it, listed apart.
    undated: dict[uuid.UUID, Decimal] = {}
    for line in balances["lines"]:
        if line["member_id"] in dated or line["member_id"] not in by_id:
            continue
        value = await converted(line["amount"], line["currency"], today)
        if value is not None:
            undated[line["member_id"]] = undated.get(line["member_id"], Decimal("0")) + value
    for member_id, amount in undated.items():
        if amount.quantize(CENT) > 0:
            out.append(
                PersonReceivable(
                    member_id=member_id, name=by_id[member_id].name, amount=amount.quantize(CENT), date=None
                )
            )

    # Those with a day owe each window's share on the day they pay.
    due: dict[tuple[uuid.UUID, int], Decimal] = {}
    for (member_id, native), series in balances["windows"].items():
        for k, amount in enumerate(due_by_window(series["gross"], series["settled"])):
            if amount <= 0:
                continue
            value = await converted(amount, native, dated[member_id][k])
            if value is not None:
                due[(member_id, k)] = due.get((member_id, k), Decimal("0")) + value
    for (member_id, k), amount in due.items():
        if amount.quantize(CENT) > 0:
            out.append(
                PersonReceivable(
                    member_id=member_id,
                    name=by_id[member_id].name,
                    amount=amount.quantize(CENT),
                    date=dated[member_id][k],
                )
            )
    out.sort(key=lambda r: (r.date is None, r.date or today, r.name.lower()))
    return out, sorted(unconverted)


async def _add_projected(
    session: AsyncSession,
    windows: dict,
    cutoffs: dict[uuid.UUID, list[date]],
    by_bill: set[uuid.UUID],
    projected_rows: list[tuple[date, Optional[date], Transaction]],
) -> None:
    """Add the installments not charged yet to each dated person's windows: an
    installment repeats its purchase's latest row, so it is split the same way.
    One query for every row, whatever how many installments are ahead."""
    by_row: dict[uuid.UUID, list[tuple[date, Optional[date]]]] = {}
    for charged_on, bill_close, row in projected_rows:
        by_row.setdefault(row.id, []).append((charged_on, bill_close))
    splits = await session.execute(
        select(TransactionSplit.transaction_id, TransactionSplit.group_member_id, TransactionSplit.share_amount)
        .where(
            TransactionSplit.transaction_id.in_(list(by_row)),
            TransactionSplit.group_member_id.in_(list(cutoffs)),
        )
    )
    currency_of = {row.id: row.currency for _, _, row in projected_rows}
    for tx_id, member_id, share in splits.all():
        for charged_on, bill_close in by_row[tx_id]:
            owed_on = bill_close if bill_close and member_id in by_bill else charged_on
            idx = next((i for i, end in enumerate(cutoffs[member_id]) if owed_on <= end), None)
            if idx is None:
                continue
            series = windows.setdefault(
                (member_id, currency_of[tx_id]),
                {"gross": [Decimal("0")] * len(cutoffs[member_id]), "settled": Decimal("0")},
            )
            series["gross"][idx] += Decimal(str(share))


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
