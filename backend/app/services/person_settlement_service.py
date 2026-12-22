"""The block "Settlements with people" of the budget against actual (ADR 0177).

Per person of the people group (ADR 0174), month by month over the months the
report shows: what was **expected** (what the splits of the person's window add
up to, the same windows and cutoffs the cash plan uses on a pay day, ADR 0176),
what was **received** (what was registered as paid back by them in that month)
how much is **still missing**: the account of the period's last month, what was
expected in it less what they paid in it (ADR 0199).

For a month whose pay day is still ahead the expected amount is what the cash
plan projects for it (the oldest unpaid window first, ADR 0176), and nothing is
received yet. A person with no pay day has no expected amount: only what they
still owe, "to receive, no forecast".

One pass whatever the number of months: the splits are read once with all the
windows at once (``compute_balances(split_windows=...)``), the settlements once.
"""

import calendar
import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import GroupMember
from app.models.group_settlement import GroupSettlement
from app.schemas.forecast import PersonSettlement, PersonSettlementMonth
from app.services import balance_service, rule_people_service
from app.services.fx_rate_service import convert_or_none
from app.services.loan_schedule import add_months
from app.services.person_receivable_service import due_by_window, owed_until

ZERO = Decimal("0")
CENT = Decimal("0.01")


def pay_date_in(month: date, pays_on_day: int) -> date:
    """The day a person pays in ``month``; a short month pays on its last day."""
    return date(month.year, month.month, min(pays_on_day, calendar.monthrange(month.year, month.month)[1]))


def _day(member: GroupMember) -> int:
    """The day a member of those with a pay day pays (1 is never read)."""
    return member.pays_on_day or 1


async def build_settlements(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    currency: str,
    month_keys: list[date],
    today: date,
) -> tuple[list[PersonSettlement], list[str]]:
    """The people's settlements over ``month_keys`` (first days of consecutive
    months), in ``currency``, and the currencies left out for want of a rate."""
    group = await rule_people_service.people_group(session, workspace_id)
    if group is None or not month_keys:
        return [], []
    all_members = list((await session.execute(select(GroupMember).where(GroupMember.group_id == group.id))).scalars())
    self_id = next((m.id for m in all_members if m.is_self), None)
    members = [m for m in all_members if not m.is_self]
    if not members:
        return [], []

    n = len(month_keys)
    dated = [m for m in members if m.pays_on_day]
    pay_dates = {m.id: [pay_date_in(k, _day(m)) for k in month_keys] for m in dated}
    # Window 0 holds what came before the first month; window i, month i.
    cutoffs = {
        m.id: [owed_until(pay_date_in(add_months(month_keys[0], -1), _day(m)), m.charges_until_day)]
        + [owed_until(d, m.charges_until_day) for d in pay_dates[m.id]]
        for m in dated
    }
    balances = await balance_service.compute_balances(
        session, group.id, workspace_id, group.user_id, split_windows=cutoffs,
        by_card_bill={m.id for m in dated if m.charges_by_card_bill},
    )
    if not balances:
        return [], []

    unconverted: set[str] = set()

    async def converted(amount: Decimal, native: str, on: date) -> Decimal:
        if native == currency or amount == 0:
            return amount
        value, _ = await convert_or_none(session, amount, native, currency, on, allow_fetch=False)
        if value is None:
            unconverted.add(native)
            return ZERO
        return value

    # What each person paid back in the months shown (one read, a few rows per
    # person and month).
    period_end = add_months(month_keys[-1], 1)
    received: dict[tuple[uuid.UUID, date], Decimal] = defaultdict(lambda: ZERO)
    paid: dict[tuple[uuid.UUID, date], Decimal] = defaultdict(lambda: ZERO)
    if self_id is not None:
        ids = [m.id for m in members]
        # One read for both directions: what each person paid the user (received) and,
        # the other way, what the user paid them (paid, ADR 0201).
        rows = await session.execute(
            select(
                GroupSettlement.from_member_id,
                GroupSettlement.to_member_id,
                GroupSettlement.currency,
                GroupSettlement.date,
                GroupSettlement.amount,
            ).where(
                GroupSettlement.group_id == group.id,
                or_(
                    and_(GroupSettlement.to_member_id == self_id, GroupSettlement.from_member_id.in_(ids)),
                    and_(GroupSettlement.from_member_id == self_id, GroupSettlement.to_member_id.in_(ids)),
                ),
                GroupSettlement.date >= month_keys[0],
                GroupSettlement.date < period_end,
            )
        )
        for from_id, to_id, native, when, amount in rows.all():
            value = await converted(Decimal(str(amount)), native, when)
            if to_id == self_id:
                received[(from_id, when.replace(day=1))] += value
            else:
                paid[(to_id, when.replace(day=1))] += value

    this_month = today.replace(day=1)
    series_by_member: dict[uuid.UUID, dict[str, dict]] = defaultdict(dict)
    for (member_id, native), series in balances["windows"].items():
        series_by_member[member_id][native] = series
    owing_now: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for line in balances["lines"]:
        owing_now[line["member_id"]] += await converted(line["amount"], line["currency"], today)

    out: list[PersonSettlement] = []
    for m in members:
        amounts: list[Decimal] = [ZERO] * n
        if m.pays_on_day:
            first_ahead = next((i for i, d in enumerate(pay_dates[m.id]) if d > today), None)
            for native, series in series_by_member.get(m.id, {}).items():
                gross: list[Decimal] = series["gross"]  # index 0 is what came before
                per_month: list[Decimal] = list(gross[1:])
                if first_ahead is not None:
                    # What the plan projects on the pay days ahead: everything up to
                    # the first one is a single window, the oldest unpaid first.
                    head = sum(gross[: first_ahead + 2], ZERO)
                    ahead = due_by_window([head] + list(gross[first_ahead + 2 :]), series["settled"])
                    per_month[first_ahead:] = ahead
                for i, value in enumerate(per_month):
                    amounts[i] += await converted(value, native, pay_dates[m.id][i])

        months = [
            PersonSettlementMonth(
                month=key,
                pay_date=pay_dates[m.id][i] if m.pays_on_day else None,
                expected=amounts[i].quantize(CENT) if m.pays_on_day else None,
                received=None if key > this_month else received.get((m.id, key), ZERO).quantize(CENT),
                paid=None if key > this_month else paid.get((m.id, key), ZERO).quantize(CENT),
            )
            for i, key in enumerate(month_keys)
        ]

        # What is still missing: the account of the period's last month, what was
        # expected in it less what they paid in it (ADR 0199). Without a day, what
        # they owe now.
        if m.pays_on_day:
            last = months[-1]
            missing = max((last.expected or ZERO) - (last.received or ZERO), ZERO)
        else:
            missing = max(owing_now.get(m.id, ZERO), ZERO)

        missing = missing.quantize(CENT)
        if missing == 0 and all(not (x.expected or x.received or x.paid) for x in months):
            continue
        out.append(
            PersonSettlement(
                member_id=m.id,
                name=m.name,
                pays_on_day=m.pays_on_day,
                months=months,
                still_missing=missing,
            )
        )
    out.sort(key=lambda p: (p.pays_on_day is None, p.name.lower()))
    return out, sorted(unconverted)
