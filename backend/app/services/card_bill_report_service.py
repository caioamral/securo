"""Each credit card bill, opened: what went into it, by kind and by category.

A bill is told apart by its due date, the way the cash plan does it
(ADR 0079): a card row belongs to the bill of its stored ``effective_date``
when the card has close and due days (a bank bill or a manual override
included), else to the bill of an assumed cycle.

Every line of a bill is one of four kinds:

- an installment of a purchase: a row with installment metadata or a
  "LOJA 03/10" mark, as the installments overview reads them;
- a subscription's charge: a row of a brand that the card recurring
  analysis calls a subscription on that card, at the subscription's price
  (a one-off buy from the same brand stays one-off);
- a one-off: any other purchase;
- a credit: a refund or chargeback; a payment of the bill is not a line.

A bill whose cycle has not ended also gets what is expected before it
closes: the installments still to come that land on it, and the next
charge of each active subscription. Amounts are in the workspace currency.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.core.view_cache import shared_result
from app.models.account import Account, account_shown_name
from app.models.credit_card_bill import CreditCardBill
from app.models.transaction import Transaction
from app.models.workspace import Workspace
from app.schemas.card_bills import (
    CardBillCard,
    CardBillCategory,
    CardBillDetail,
    CardBillKinds,
    CardBillLine,
    CardBillsResponse,
    CardBillStatus,
    CardBillSummary,
)
from app.schemas.forecast import CardRecurringItem, CardRecurringKindEnum
from app.services._query_filters import without_payload
from app.services.card_recurring_service import (
    _amount_billed,
    brand_key,
    detect_card_recurring,
    refund_pairs,
)
from app.services.cash_plan_service import (
    _Card,
    _is_bill_payment,
    _payee_names,
    _shown_name,
    projected_card_installments,
)
from app.services.installment_overview_service import (
    _clean_description,
    _installment,
)
from app.services import own_share_service, recurring_scope_service
from app.services.own_share_service import Scope
from app.services.credit_card_service import apply_effective_date
from app.services.loan_schedule import add_months
from app.services.recurring_detector_service import pnl_transaction_amounts

HISTORY_MONTHS = 12  # closed bills shown, by due date
FUTURE_BILLS = 2  # bills shown after the open one, when something is expected on them
# A charge of a subscription's brand within this share of its price is the
# subscription; further off, it is a purchase from the same brand.
SUBSCRIPTION_PRICE_SHARE = Decimal("0.15")
CENT = Decimal("0.01")
ZERO = Decimal("0")


class CardNotFound(Exception):
    pass


class NotACardPurchase(Exception):
    """The transaction is not on a credit card of this workspace."""


async def move_to_next_bill(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    transaction_id: uuid.UUID,
    *,
    dry_run: bool = False,
) -> tuple[int, date]:
    """Send a card purchase and every later one of its bill to the next bill.

    The bank does not say which bill a recent purchase falls on, and the
    person knows where the cut was. The purchase named, and the ones of the
    same card made on or after its date that are on the same bill and that
    the bank has not linked to any bill or the person has not moved, take
    the next bill's due date as a manual cycle override (``effective_bill_date``),
    which the sync leaves alone and which can be cleared on each transaction.
    Returns how many rows moved and the due date of the bill they went to.
    With ``dry_run`` nothing is written: the same rows are counted, for a preview.
    """
    from app.services.transaction_service import _resync_bill_link_from_override  # same package

    tx = (
        await session.execute(
            select(Transaction).where(Transaction.id == transaction_id, Transaction.workspace_id == workspace_id)
        )
    ).scalar_one_or_none()
    account = await session.get(Account, tx.account_id) if tx else None
    if tx is None or account is None or account.type != "credit_card":
        raise NotACardPurchase
    card = _Card(account)
    due = card.bill_of(tx)
    next_due = card.due_for(card.close_of(due))

    later = (
        await session.execute(
            select(Transaction).where(
                Transaction.account_id == account.id,
                Transaction.workspace_id == workspace_id,
                Transaction.date >= tx.date,
                Transaction.is_ignored.is_(False),
                Transaction.source != "opening_balance",
            )
        )
    ).scalars().all()
    moved = 0
    for row in later:
        if row.id != tx.id:
            if row.bill_id is not None or row.effective_bill_date is not None or card.bill_of(row) != due:
                continue
            if row.type == "credit" and _is_bill_payment(row.payee or row.description or ""):
                continue
        moved += 1
        if dry_run:
            continue
        row.effective_bill_date = next_due
        await _resync_bill_link_from_override(session, row, account)
        apply_effective_date(row, account)
    if not dry_run:
        await session.commit()
    return moved, next_due


def _matching_subscription(
    name: str, amount: Decimal, subscriptions: list[CardRecurringItem]
) -> Optional[CardRecurringItem]:
    brand = brand_key(name)
    for item in subscriptions:
        if item.brand != brand:
            continue
        if item.amount_varies:
            return item
        for price in (item.last_amount, item.previous_amount):
            if price and abs(amount - price) <= price * SUBSCRIPTION_PRICE_SHARE:
                return item
    return None


def _status(today: date, period_start: date, close: date) -> CardBillStatus:
    if close <= today:
        return "closed"
    return "open" if period_start <= today else "future"


def _kinds(lines: list[CardBillLine]) -> CardBillKinds:
    k = CardBillKinds()
    for line in lines:
        if line.kind == "installment":
            field = "installments_charged" if line.status == "charged" else "installments_upcoming"
        elif line.kind == "subscription":
            field = "subscriptions_charged" if line.status == "charged" else "subscriptions_upcoming"
        elif line.kind == "credit":
            field = "credits"
        else:
            field = "one_off"
        setattr(k, field, getattr(k, field) + line.amount)
        k.total += line.amount
    for field in CardBillKinds.model_fields:
        setattr(k, field, getattr(k, field).quantize(CENT))
    return k


def _summary(
    due: date, card: _Card, today: date, lines: list[CardBillLine], bank_total: Optional[Decimal]
) -> CardBillSummary:
    close = card.close_of(due)
    charged = sum((ln.amount for ln in lines if ln.status == "charged"), ZERO)
    upcoming = sum((ln.amount for ln in lines if ln.status == "upcoming"), ZERO)
    return CardBillSummary(
        due_date=due,
        close_date=close,
        status=_status(today, _period_start(card, due), close),
        charged_total=charged.quantize(CENT),
        upcoming_total=upcoming.quantize(CENT),
        projected_total=(charged + upcoming).quantize(CENT),
        bank_total=bank_total,
    )


def _period_start(card: _Card, due: date) -> date:
    """The previous bill's close: the first purchase day of this one."""
    return card.close_of(add_months(due, -1))


@dataclass
class _Parts:
    """What the bills are assembled from, kept to assemble them again for a scope."""

    cards: dict[uuid.UUID, _Card]
    lines: dict[tuple[uuid.UUID, date], list[CardBillLine]]
    bank_totals: dict[tuple[uuid.UUID, date], Decimal]
    bill_dues: dict[uuid.UUID, list[date]]


@dataclass
class _Everything:
    """Every card's bills and each bill opened, worked out once for the day
    and the data (ADR 0169): opening another card or bill only picks one."""

    currency: str
    cards: list[CardBillCard]
    details: dict[tuple[uuid.UUID, date], CardBillDetail]
    open_due: dict[uuid.UUID, date]
    unconverted: list[str]
    parts: Optional[_Parts] = None


def _detail(card: _Card, due: date, today: date, bill_lines: list[CardBillLine], bank_total) -> CardBillDetail:
    bill_lines = sorted(bill_lines, key=lambda ln: (ln.status != "charged", ln.date, ln.description))
    by_category: dict[Optional[uuid.UUID], list[CardBillLine]] = defaultdict(list)
    for ln in bill_lines:
        by_category[ln.category_id].append(ln)
    categories = sorted(
        (CardBillCategory(category_id=cat, **_kinds(cat_lines).model_dump()) for cat, cat_lines in by_category.items()),
        key=lambda c: -c.total,
    )
    summary = _summary(due, card, today, bill_lines, bank_total)
    return CardBillDetail(
        **summary.model_dump(),
        period_start=_period_start(card, due),
        period_end=summary.close_date - timedelta(days=1),
        totals=_kinds(bill_lines),
        categories=categories,
        lines=bill_lines,
    )


async def _everything(session: AsyncSession, workspace_id: uuid.UUID, today: date) -> _Everything:
    workspace = await session.get(Workspace, workspace_id)
    currency = workspace.default_currency if workspace else get_settings().default_currency

    accounts = (
        await session.execute(
            select(Account)
            .where(
                Account.workspace_id == workspace_id,
                Account.type == "credit_card",
                Account.is_closed.is_(False),
            )
            .order_by(account_shown_name())
        )
    ).scalars().all()
    cards = {a.id: _Card(a) for a in accounts}
    if not cards:
        return _Everything(currency=currency, cards=[], details={}, open_due={}, unconverted=[])

    # Bills shown per card: the closed ones of the last year, the open one,
    # and the next ones while something is already expected on them.
    oldest_due = add_months(today, -HISTORY_MONTHS)
    open_due = {cid: card.due_for(today) for cid, card in cards.items()}
    ahead: dict[uuid.UUID, list[date]] = {}
    for cid, card in cards.items():
        dues = [open_due[cid]]
        for _ in range(FUTURE_BILLS):
            dues.append(card.due_for(card.close_of(dues[-1])))
        ahead[cid] = dues
    horizon = max(cards[cid].close_of(dues[-1]) for cid, dues in ahead.items())

    lines: dict[tuple[uuid.UUID, date], list[CardBillLine]] = defaultdict(list)
    unconverted: set[str] = set()

    recurring = await detect_card_recurring(session, workspace_id, reference_date=today)
    subscriptions: dict[uuid.UUID, list[CardRecurringItem]] = defaultdict(list)
    for item in recurring.items:
        if item.kind == CardRecurringKindEnum.SUBSCRIPTION and item.account_id in cards:
            subscriptions[item.account_id].append(item)

    payee_names = await _payee_names(session, workspace_id)
    reportable = pnl_transaction_amounts(workspace_id)
    rows = (
        await session.execute(
            select(Transaction, reportable.c.amount, Account.currency).options(without_payload())
            .outerjoin(reportable, reportable.c.transaction_id == Transaction.id)
            .join(Account, Account.id == Transaction.account_id)
            .where(
                Transaction.workspace_id == workspace_id,
                Transaction.account_id.in_(list(cards)),
                Transaction.source != "opening_balance",
                Transaction.is_ignored.is_(False),
                Transaction.date >= oldest_due - timedelta(days=62),
                Transaction.date <= horizon,
            )
        )
    ).all()
    # Subscriptions already charged on a bill, so their next charge is not
    # expected on it again.
    charged_subscriptions: set[tuple[uuid.UUID, date, str]] = set()
    # A credit that undoes a charge of the same amount is a refund, whatever
    # its category: without it the fee stays on the bill and its reversal
    # does not, and the bill adds up to more than the bank's.
    refunds = set(refund_pairs([row[0] for row in rows]).values())
    for tx, reportable_amount, card_currency in rows:
        card = cards[tx.account_id]
        due = card.bill_of(tx)
        if due < oldest_due:
            continue
        name = tx.payee or tx.description or ""
        if tx.type == "credit" and (
            (reportable_amount is None and tx.id not in refunds) or _is_bill_payment(name)
        ):
            continue  # a payment of the bill, or a transfer: not on it
        value = await _amount_billed(session, tx, card_currency, currency, abs(Decimal(str(tx.amount))))
        if value is None:
            unconverted.add(tx.currency)
            continue
        status = "charged" if tx.date <= today else "upcoming"
        shown = _shown_name(tx, payee_names)
        line = CardBillLine(
            kind="one_off",
            status=status,
            date=tx.date,
            description=shown,
            category_id=tx.category_id,
            amount=value.quantize(CENT),
            transaction_id=tx.id,
            basis_ids=[tx.id],
        )
        if tx.type == "credit":
            line.kind = "credit"
            line.amount = -line.amount
        elif installment := _installment(tx):
            line.kind = "installment"
            line.description = _clean_description(shown)
            line.installment_number, line.total_installments = installment
        elif sub := _matching_subscription(name, value, subscriptions[tx.account_id]):
            line.kind = "subscription"
            line.display_name = sub.display_name
            charged_subscriptions.add((tx.account_id, due, sub.key))
        lines[(tx.account_id, due)].append(line)

    for item in await projected_card_installments(session, workspace_id, cards, today):
        cid, latest, charged_on = item.account_id, item.row, item.charged_on
        if charged_on > horizon:
            continue
        value = await _amount_billed(
            session, latest, cards[cid].account.currency, currency, abs(Decimal(str(latest.amount)))
        )
        if value is None:
            unconverted.add(latest.currency)
            continue
        lines[(cid, item.bill_due)].append(
            CardBillLine(
                kind="installment",
                status="upcoming",
                date=charged_on,
                description=_clean_description(_shown_name(latest, payee_names)),
                category_id=latest.category_id,
                amount=value.quantize(CENT),
                installment_number=item.number,
                total_installments=item.total,
                basis_ids=[latest.id],
            )
        )

    for cid, items in subscriptions.items():
        card = cards[cid]
        for item in items:
            if not item.is_active:
                continue
            k = 1
            while (charged_on := add_months(item.last_seen_date, k)) <= horizon:
                k += 1
                due = card.due_for(charged_on)
                if charged_on <= today or (cid, due, item.key) in charged_subscriptions:
                    continue
                lines[(cid, due)].append(
                    CardBillLine(
                        kind="subscription",
                        status="upcoming",
                        date=charged_on,
                        description=item.merchant_names[-1] if item.merchant_names else item.brand,
                        display_name=item.display_name,
                        category_id=item.category_id,
                        amount=item.monthly_cost.quantize(CENT),
                        basis_ids=item.transaction_ids,
                        basis_amounts=item.purchase_amounts,
                    )
                )

    bank_totals = {
        (bill.account_id, bill.due_date): Decimal(str(bill.total_amount)).quantize(CENT)
        for bill in (
            await session.execute(
                select(CreditCardBill).where(
                    CreditCardBill.account_id.in_(list(cards)),
                    CreditCardBill.due_date >= oldest_due,
                )
            )
        ).scalars()
    }

    bill_dues: dict[uuid.UUID, list[date]] = {}
    for cid in cards:
        dues = {due for (c, due) in lines if c == cid and due <= ahead[cid][0]}
        dues.add(ahead[cid][0])
        dues.update(due for due in ahead[cid][1:] if lines.get((cid, due)))
        bill_dues[cid] = sorted(dues, reverse=True)

    card_out, details = _assemble(cards, lines, bank_totals, bill_dues, today)
    return _Everything(
        currency=currency, cards=card_out, details=details, open_due=open_due, unconverted=sorted(unconverted),
        parts=_Parts(cards, lines, bank_totals, bill_dues),
    )


def _assemble(
    cards: dict[uuid.UUID, _Card],
    lines: dict[tuple[uuid.UUID, date], list[CardBillLine]],
    bank_totals: dict[tuple[uuid.UUID, date], Decimal],
    bill_dues: dict[uuid.UUID, list[date]],
    today: date,
) -> tuple[list[CardBillCard], dict[tuple[uuid.UUID, date], CardBillDetail]]:
    card_out: list[CardBillCard] = []
    for cid, card in cards.items():
        card_out.append(
            CardBillCard(
                account_id=cid,
                name=card.name,
                currency=card.account.currency,
                assumed_cycle=card.assumed,
                bills=[
                    _summary(due, card, today, lines.get((cid, due), []), bank_totals.get((cid, due)))
                    for due in bill_dues[cid]
                ],
            )
        )

    details: dict[tuple[uuid.UUID, date], CardBillDetail] = {}
    for out in card_out:
        for bill in out.bills:
            details[(out.account_id, bill.due_date)] = _detail(
                cards[out.account_id], bill.due_date, today,
                lines.get((out.account_id, bill.due_date), []), bank_totals.get((out.account_id, bill.due_date)),
            )
    return card_out, details


async def _scoped(
    session: AsyncSession, workspace_id: uuid.UUID, everything: "_Everything", today: date, scope: Scope
) -> "_Everything":
    """The same bills read for a scope (ADR 0179): every line by its own
    part, the totals worked out again from the lines. The bank's own total is
    the whole bill, so it is left out. No query beyond the rows that are split."""
    parts = everything.parts
    if parts is None:
        return everything
    fractions = await own_share_service.fractions_for_ids(
        session, workspace_id, (i for group in parts.lines.values() for ln in group for i in ln.basis_ids)
    )
    scoped_lines: dict[tuple[uuid.UUID, date], list[CardBillLine]] = {}
    for key, group in parts.lines.items():
        kept: list[CardBillLine] = []
        for ln in group:
            own = own_share_service.weighted_fraction(ln.basis_ids, fractions, ln.basis_amounts)
            k = recurring_scope_service.share_of(own, scope)
            if k == 0:
                continue
            kept.append(ln if k == 1 else ln.model_copy(update={"amount": (ln.amount * k).quantize(CENT)}))
        scoped_lines[key] = kept
    card_out, details = _assemble(parts.cards, scoped_lines, {}, parts.bill_dues, today)
    return replace(everything, cards=card_out, details=details)


async def build_card_bills(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    account_id: Optional[uuid.UUID] = None,
    due_date: Optional[date] = None,
    reference_date: Optional[date] = None,
    scope: Scope = "all",
) -> CardBillsResponse:
    """Every card's bills, and one bill opened.

    Without ``account_id`` the first card is opened; without ``due_date``, that
    card's open bill. Raises ``CardNotFound`` for an id that is not a card of
    this workspace. The work is done for every card at once and kept (ADR
    0169), so opening another card or bill only picks one.
    """
    today = reference_date or app_today()
    everything = await shared_result(
        "card_bills", workspace_id, {"today": today}, lambda: _everything(session, workspace_id, today)
    )
    if scope != "all" and everything.cards:
        everything = await _scoped(session, workspace_id, everything, today, scope)
    if not everything.cards:
        if account_id is not None:
            raise CardNotFound
        return CardBillsResponse(workspace_id=workspace_id, currency=everything.currency, cards=[], unconverted_currencies=[])
    if account_id is not None and account_id not in everything.open_due:
        raise CardNotFound
    selected = account_id or everything.cards[0].account_id
    due = due_date or everything.open_due[selected]
    bill = everything.details.get((selected, due))
    if bill is None:
        # A bill with nothing on it (a date the person picked): an empty one.
        account = await session.get(Account, selected)
        if account is None:
            raise CardNotFound
        bill = _detail(_Card(account), due, today, [], None)
    return CardBillsResponse(
        workspace_id=workspace_id,
        currency=everything.currency,
        cards=everything.cards,
        account_id=selected,
        bill=bill,
        unconverted_currencies=everything.unconverted,
    )
