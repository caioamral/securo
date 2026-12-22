"""Group balance computation.

Each split transaction was paid by one member: the member linked to the
Securo user who recorded it (`Transaction.user_id`), falling back to the
group's stored `is_self` member and then to the member linked to the group
owner. Every other member's split share is a debt from that member to the
payer. Settlements reduce the debt of `from` towards `to`.

That gives one pairwise ledger per group, the same for everyone. The
response projects it onto the caller (`self_member`, the caller's own
member): for each other member M, per currency, a positive amount means M
owes the caller and a negative amount means the caller owes M. Pairs that
don't involve the caller are left out, and so are a member's pairs with
an owner who isn't a member of the group.

Mixed currencies are kept as separate lines (each line also carries its
amount in the group's default currency). That amount is built row by row, each
split share and each settlement converted at the rate of its own date, so a
payment in the default currency lowers what a person owes in every currency and
the lines of one person add up to one balance in the default currency
(ADR 0200).
"""

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.group import GroupMember
from app.models.group_settlement import GroupSettlement
from app.models.transaction import Transaction
from app.models.transaction_split import TransactionSplit
from app.services.credit_card_service import close_date_for_bill
from app.services.fx_rate_service import convert as _fx_convert
from app.services.fx_rate_service import convert_or_none as _fx_convert_or_none

# Stands in for a group owner who isn't one of the group's members.
_GROUP_OWNER = uuid.UUID(int=0)


async def compute_balances(
    session: AsyncSession,
    group_id: uuid.UUID,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    split_windows: Optional[dict[uuid.UUID, list[date]]] = None,
    by_card_bill: Optional[set[uuid.UUID]] = None,
) -> Optional[dict]:
    # Visible to anyone with read access to the group — workspace members
    # plus cross-workspace linked members. They all see the same
    # who-owes-whom view.
    from app.services.group_service import get_group_visible

    group = await get_group_visible(session, group_id, workspace_id, user_id)
    if not group:
        return None

    members_result = await session.execute(
        select(GroupMember).where(GroupMember.group_id == group_id)
    )
    members = list(members_result.scalars().all())

    # get_group_visible projects `is_self` onto the caller in memory, so
    # read the stored flag with a column select (it bypasses the identity
    # map): it marks the owner's own member.
    stored_self_ids = set(
        (
            await session.execute(
                select(GroupMember.id).where(
                    GroupMember.group_id == group_id,
                    GroupMember.is_self.is_(True),
                )
            )
        ).scalars().all()
    )
    member_by_user = {m.linked_user_id: m.id for m in members if m.linked_user_id is not None}
    owner_self = next((m for m in members if m.id in stored_self_ids), None)

    # The caller's own member, by the same rule as group_service's "(you)"
    # tag: the member linked to the caller, else the owner's stored
    # unlinked self member when the caller is the owner.
    self_member = next((m for m in members if m.linked_user_id == user_id), None)
    if self_member is None and user_id == group.user_id and owner_self is not None:
        if owner_self.linked_user_id is None:
            self_member = owner_self

    default_payer = owner_self.id if owner_self is not None else None
    if default_payer is None:
        default_payer = member_by_user.get(group.user_id)
    if default_payer is None:
        # The owner recorded it but isn't a member of the group: the shares
        # are owed to the owner, who sees them as before.
        default_payer = _GROUP_OWNER

    caller = self_member.id if self_member is not None else _GROUP_OWNER

    # Per-person windows (ADR 0176): for a member with sorted cutoff dates, what
    # their splits add up to in each window, window k holding what was dated
    # after the cutoff k-1 up to the cutoff k, and what was settled in all.
    # Splits dated after the last cutoff are left out: not owed yet.
    windows = split_windows or {}
    window_gross: dict[tuple[uuid.UUID, str], list[Decimal]] = {}
    window_settled: dict[tuple[uuid.UUID, str], Decimal] = defaultdict(lambda: Decimal("0"))

    # (debtor, creditor) -> currency -> Decimal
    owed: dict[tuple[uuid.UUID, uuid.UUID], dict[str, Decimal]] = defaultdict(
        lambda: defaultdict(lambda: Decimal("0"))
    )
    # The same ledger with every row converted to the group's default currency
    # at the rate of its own date (ADR 0200).
    default_currency = group.default_currency
    owed_default: dict[tuple[uuid.UUID, uuid.UUID], dict[str, Decimal]] = defaultdict(
        lambda: defaultdict(lambda: Decimal("0"))
    )
    rate_memo: dict[tuple[str, date], Decimal] = {}

    async def in_default(amount: Decimal, currency: str, on: date) -> Decimal:
        if currency == default_currency or amount == 0:
            return amount
        key = (currency, on)
        rate = rate_memo.get(key)
        if rate is None:
            probe, probe_rate = await _fx_convert_or_none(
                session, Decimal("1"), currency, default_currency, on, allow_fetch=False, decimals=8
            )
            if probe is None or probe_rate is None:
                # No stored rate: the same fallback the lines always had.
                value, _ = await _fx_convert(session, amount, currency, default_currency, on)
                return value
            rate = probe_rate
            rate_memo[key] = rate
        return (amount * rate).quantize(Decimal("0.01"))

    # Splits: each member's share of a transaction someone else paid is
    # what they owe the payer.
    splits_result = await session.execute(
        select(
            TransactionSplit,
            Transaction.currency,
            Transaction.user_id,
            Transaction.type,
            Transaction.date,
            Transaction.effective_date,
            Account.type,
            Account.statement_close_day,
            Account.payment_due_day,
        )
        .join(Transaction, TransactionSplit.transaction_id == Transaction.id)
        .join(GroupMember, TransactionSplit.group_member_id == GroupMember.id)
        .outerjoin(Account, Transaction.account_id == Account.id)
        .where(GroupMember.group_id == group_id)
    )
    for split, currency, recorder_id, tx_type, tx_date, bill_due, account_type, close_day, due_day in (
        splits_result.all()
    ):
        recorder = member_by_user.get(recorder_id, default_payer)
        if split.group_member_id == recorder:
            continue
        share = Decimal(str(split.share_amount))
        member_windows = windows.get(split.group_member_id)
        if member_windows:
            # Only the pairs that involve the caller count: an expense the
            # caller paid (the member owes it), or an income the caller received
            # (the caller owes the member its share).
            sign = (-1 if tx_type == "credit" else 1) if recorder == caller else 0
            owed_on = tx_date
            # A card purchase of a person who pays by the bill is owed once its
            # bill closed: the stored bill, so a bank bill or a purchase moved
            # to the next one counts (ADR 0216).
            if (
                split.group_member_id in (by_card_bill or ())
                and account_type == "credit_card"
                and close_day
                and due_day
                and bill_due
            ):
                owed_on = close_date_for_bill(bill_due, close_day)
            idx = next((i for i, end in enumerate(member_windows) if owed_on <= end), None)
            if sign and idx is not None:
                series = window_gross.setdefault(
                    (split.group_member_id, currency), [Decimal("0")] * len(member_windows)
                )
                series[idx] += sign * share
        if tx_type == "credit":
            # Income: the recorder received the money, so they owe each
            # other member that member's share.
            owed[(recorder, split.group_member_id)][currency] += share
            owed_default[(recorder, split.group_member_id)][currency] += await in_default(share, currency, tx_date)
        else:
            owed[(split.group_member_id, recorder)][currency] += share
            owed_default[(split.group_member_id, recorder)][currency] += await in_default(share, currency, tx_date)

    # Settlements: `from` paid `to`, which reduces what `from` owes `to`.
    settlements_result = await session.execute(
        select(GroupSettlement).where(GroupSettlement.group_id == group_id)
    )
    for s in settlements_result.scalars().all():
        owed[(s.from_member_id, s.to_member_id)][s.currency] -= Decimal(str(s.amount))
        owed_default[(s.from_member_id, s.to_member_id)][s.currency] -= await in_default(
            Decimal(str(s.amount)), s.currency, s.date
        )
        if s.to_member_id == caller and s.from_member_id in windows:
            window_settled[(s.from_member_id, s.currency)] += Decimal(str(s.amount))
        elif s.from_member_id == caller and s.to_member_id in windows:
            window_settled[(s.to_member_id, s.currency)] -= Decimal(str(s.amount))

    # Project onto the caller: member_id -> currency -> what they owe the caller.
    totals: dict[uuid.UUID, dict[str, Decimal]] = defaultdict(
        lambda: defaultdict(lambda: Decimal("0"))
    )
    totals_default: dict[uuid.UUID, dict[str, Decimal]] = defaultdict(
        lambda: defaultdict(lambda: Decimal("0"))
    )
    for (debtor, creditor), by_currency in owed.items():
        # A member can't be shown a debt to or from an owner who has no
        # member row: there is no name or GroupMember id to show it under.
        if self_member is not None and _GROUP_OWNER in (debtor, creditor):
            continue
        for currency, amount in by_currency.items():
            in_default_amount = owed_default[(debtor, creditor)][currency]
            if creditor == caller:
                totals[debtor][currency] += amount
                totals_default[debtor][currency] += in_default_amount
            elif debtor == caller:
                totals[creditor][currency] -= amount
                totals_default[creditor][currency] -= in_default_amount

    # Each line carries its amount in the group's default currency, summed from
    # the dated conversions above, so a person's lines add up to one balance.
    lines = []
    for member_id, by_currency in totals.items():
        for currency, amount in by_currency.items():
            if amount == 0:
                continue
            lines.append(
                {
                    "member_id": member_id,
                    "currency": currency,
                    "amount": amount,
                    "amount_in_default_currency": totals_default[member_id][currency],
                }
            )

    return {
        "group_id": group_id,
        "self_member_id": self_member.id if self_member else None,
        "default_currency": default_currency,
        "lines": lines,
        "windows": {
            key: {
                "gross": window_gross.get(key, [Decimal("0")] * len(windows[key[0]])),
                "settled": window_settled.get(key, Decimal("0")),
            }
            for key in {*window_gross, *window_settled}
            if key[0] in windows
        },
    }
