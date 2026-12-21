"""What counts in each person's balance, and what is still to come (ADR 0207).

The balance with a person is a ledger: every split row and settlement adds
up to one number. This reads it back as a list a person can check:

* **What counts today**: the newest rows split with the person, taking from
  the newest backwards until their parts add up to the balance. Older rows
  were paid or settled; what no row explains (a payment that went to older
  rows, an adjustment) is one "other" line, so the list always adds up to
  the balance.
* **What is still to come**: the installments not charged yet, on the bill
  each should land on (the cash plan's rule, ADR 0185: one per bill, a late
  one on the open bill), in the shares of the row they repeat.
* **How the balance moves** if all of it arrives, bill by bill.

Nothing here is stored or sent anywhere: it is read from the same rows the
balance uses, so it can never disagree with it.
"""

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.group import GroupMember
from app.models.transaction import Transaction
from app.models.transaction_split import TransactionSplit
from app.schemas.people_breakdown import (
    BreakdownBill,
    BreakdownItem,
    BreakdownStep,
    BreakdownUpcoming,
    PeopleBreakdown,
    PersonBreakdown,
)
from app.services import balance_service, rule_people_service
from app.services.cash_plan_service import _Card, projected_card_installments
from app.services.fx_rate_service import convert_or_none
from app.services.installment_overview_service import _clean_description

CENT = Decimal("0.01")
MAX_ITEMS = 25  # rows listed per person; older ones fold into "other"
MAX_BILLS = 4  # bills listed per person; the rest is `later_total`


async def build_people_breakdown(
    session: AsyncSession, workspace_id: uuid.UUID, user_id: uuid.UUID, reference_date: Optional[date] = None
) -> PeopleBreakdown:
    today = reference_date or app_today()
    group = await rule_people_service.people_group(session, workspace_id)
    if group is None:
        return PeopleBreakdown(currency="", today=today, people=[])
    members = list(
        (
            await session.execute(
                select(GroupMember).where(GroupMember.group_id == group.id, GroupMember.is_self.is_(False))
            )
        ).scalars()
    )
    balances = await balance_service.compute_balances(session, group.id, workspace_id, user_id)
    currency = group.default_currency
    if not members or balances is None:
        return PeopleBreakdown(currency=currency, today=today, people=[])

    lines: dict[uuid.UUID, list[dict]] = defaultdict(list)
    for line in balances["lines"]:
        lines[line["member_id"]].append(line)
    unconverted: set[str] = set()

    # One query for every open row of every person: the splits and what they
    # sit on, newest first.
    wanted = [m.id for m in members if lines.get(m.id)]
    rows_by_member: dict[uuid.UUID, list[tuple]] = defaultdict(list)
    if wanted:
        result = await session.execute(
            select(
                TransactionSplit.group_member_id, TransactionSplit.share_amount, TransactionSplit.share_pct,
                Transaction.id, Transaction.description, Transaction.date, Transaction.currency, Transaction.type,
            )
            .join(Transaction, TransactionSplit.transaction_id == Transaction.id)
            .where(TransactionSplit.group_member_id.in_(wanted), TransactionSplit.workspace_id == workspace_id)
            .order_by(Transaction.date.desc(), Transaction.created_at.desc())
        )
        for member_id, *rest in result.all():
            rows_by_member[member_id].append(tuple(rest))

    # Installments still to come, with the shares of the row each repeats.
    card_ids = list(
        (await session.execute(select(Account.id).where(Account.workspace_id == workspace_id, Account.type == "credit_card")))
        .scalars()
    )
    cards: dict[uuid.UUID, _Card] = {}
    if card_ids:
        for account in (await session.execute(select(Account).where(Account.id.in_(card_ids)))).scalars():
            cards[account.id] = _Card(account)
    projected = await projected_card_installments(session, workspace_id, cards, today) if cards else []
    shares: dict[tuple[uuid.UUID, uuid.UUID], tuple[Decimal, Optional[Decimal]]] = {}
    if projected:
        result = await session.execute(
            select(
                TransactionSplit.transaction_id, TransactionSplit.group_member_id,
                TransactionSplit.share_amount, TransactionSplit.share_pct,
            ).where(
                TransactionSplit.transaction_id.in_({p.row.id for p in projected}),
                TransactionSplit.group_member_id.in_([m.id for m in members]),
            )
        )
        for tx_id, member_id, amount, pct in result.all():
            shares[(tx_id, member_id)] = (Decimal(str(amount)), None if pct is None else Decimal(str(pct)))

    async def in_default(amount: Decimal, native: str, on: date) -> Optional[Decimal]:
        if native == currency:
            return amount
        value, _ = await convert_or_none(session, amount, native, currency, on, allow_fetch=False)
        if value is None:
            unconverted.add(native)
        return value

    people: list[PersonBreakdown] = []
    for member in sorted(members, key=lambda m: m.name.lower()):
        member_lines = lines.get(member.id, [])
        balance = sum((Decimal(str(ln["amount_in_default_currency"])) for ln in member_lines), Decimal("0")).quantize(CENT)

        # What counts today, per currency line, newest rows first.
        items: list[BreakdownItem] = []
        older = 0
        for line in member_lines:
            owed = Decimal(str(line["amount"]))
            if owed == 0:
                continue
            ratio = Decimal(str(line["amount_in_default_currency"])) / owed
            positive = owed > 0
            remaining = abs(owed)
            for share_amount, share_pct, tx_id, desc, date_, native, tx_type in rows_by_member.get(member.id, []):
                if remaining <= 0:
                    break
                if native != line["currency"] or (tx_type == "credit") == positive:
                    continue
                share = Decimal(str(share_amount))
                take = min(share, remaining)
                if take <= 0:
                    continue
                remaining -= take
                if len(items) >= MAX_ITEMS:
                    older += 1
                    items.append(BreakdownItem(description="", currency=native, amount=take,
                                               amount_default=(take * ratio * (1 if positive else -1)).quantize(CENT),
                                               other=True))
                    continue
                items.append(
                    BreakdownItem(
                        transaction_id=tx_id, description=_clean_description(desc or ""), date=date_,
                        share_pct=None if share_pct is None else Decimal(str(share_pct)),
                        currency=native, amount=take,
                        amount_default=(take * ratio * (1 if positive else -1)).quantize(CENT),
                        partial=take < share,
                    )
                )
            if remaining > 0:
                items.append(
                    BreakdownItem(
                        description="", currency=line["currency"], amount=remaining.quantize(CENT),
                        amount_default=(remaining * ratio * (1 if positive else -1)).quantize(CENT), other=True,
                    )
                )
        # Fold the rows past the limit and every "other" into one line per currency.
        listed = [i for i in items if not i.other]
        folded: dict[str, list[BreakdownItem]] = defaultdict(list)
        for i in items:
            if i.other:
                folded[i.currency].append(i)
        for native, parts in folded.items():
            listed.append(
                BreakdownItem(
                    description="", currency=native, other=True,
                    amount=sum((p.amount for p in parts), Decimal("0")).quantize(CENT),
                    amount_default=sum((p.amount_default for p in parts), Decimal("0")).quantize(CENT),
                )
            )

        # What is still to come, by bill.
        direction = Decimal(1) if balance >= 0 else Decimal(-1)
        by_bill: dict[tuple[uuid.UUID, date], list[BreakdownUpcoming]] = defaultdict(list)
        first_in_chain: set[tuple[uuid.UUID, uuid.UUID]] = set()
        for p in projected:
            share = shares.get((p.row.id, member.id))
            chain = (p.account_id, p.row.id)
            follows = chain in first_in_chain
            first_in_chain.add(chain)
            if share is None or p.row.type == "credit":
                continue
            value = await in_default(share[0], p.row.currency, today)
            if value is None:
                continue
            by_bill[(p.account_id, p.bill_due)].append(
                BreakdownUpcoming(
                    description=_clean_description(p.row.description or ""), number=p.number, total=p.total,
                    share_pct=share[1], currency=p.row.currency, amount=share[0],
                    amount_default=value.quantize(CENT), late=p.late, follows_previous=follows and not p.late,
                )
            )
        open_due = {cid: card.due_for(today) for cid, card in cards.items()}
        ordered = sorted(by_bill.items(), key=lambda kv: (kv[0][1], str(kv[0][0])))
        bills = [
            BreakdownBill(
                account_id=cid, account_name=cards[cid].name, due_date=due, open=due == open_due.get(cid),
                total_default=sum((i.amount_default for i in its), Decimal("0")).quantize(CENT), items=its,
            )
            for (cid, due), its in ordered[:MAX_BILLS]
        ]
        later = sum((sum((i.amount_default for i in its), Decimal("0")) for _, its in ordered[MAX_BILLS:]), Decimal("0"))
        # The balance moves toward more owed to you when you are owed, and toward
        # less owed to them when you owe: the same sign, the same direction.
        running = balance
        path: list[BreakdownStep] = []
        by_date: dict[date, Decimal] = defaultdict(Decimal)
        for b in bills:
            by_date[b.due_date] += b.total_default
        for due, delta in sorted(by_date.items()):
            running = (running + direction * delta).quantize(CENT)
            path.append(BreakdownStep(due_date=due, delta=(direction * delta).quantize(CENT), balance=running))

        people.append(
            PersonBreakdown(
                member_id=member.id, name=member.name, balance=balance, items=listed, older_count=older,
                bills=bills, later_total=later.quantize(CENT), path=path,
            )
        )
    return PeopleBreakdown(currency=currency, today=today, people=people, unconverted=sorted(unconverted))
