"""Purchases paid in installments, and what they already commit in the months ahead.

Two kinds of rows carry installments:

- a manual series (``installment_series_id``) has one row per installment,
  future ones included;
- a bank sync stores each installment as it is charged, tagged with its
  number, the total and the purchase date, so the ones still to come are
  projected, one per bill, after the bill of the latest one seen.

Rows of one purchase are grouped by series, or else by card, brand, installment
count and the date the first installment was charged. A purchase whose installments are all
charged is left out, and so is one that stopped short: a synced purchase whose
next installments did not come for ``SETTLED_AFTER_MONTHS`` while its card kept
charging other things was paid off early or cancelled. Loans come from their
contract schedule.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.view_cache import shared_result
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.workspace import Workspace
from app.schemas.installments import (
    CommittedMonth,
    InstallmentCategory,
    InstallmentOverviewResponse,
    InstallmentPurchase,
    LoanOverview,
)
from app.services._query_filters import without_payload
from app.services import category_line_service, display_name_service
from app.services.card_recurring_service import _INSTALLMENT_MARK, brand_key, installment_from_text
from app.services.loan_schedule import add_months
from app.services.recurring_detector_service import amount_in_currency

LOOKBACK_DAYS = 3 * 365  # card installments rarely run longer than this
COMMITTED_MONTHS = 6
# A synced purchase with no new installment for this many months, while its
# card kept charging other things, was paid off early or cancelled.
SETTLED_AFTER_MONTHS = 2


def _due(tx: Transaction) -> date:
    """The day an installment is paid: the due date of the bill it lands in.

    A card charge dated Dec 7 that closes into the January bill is paid in
    January, so it still counts as owed until then. `effective_date` is that
    day (the row's own date on accounts without a bill).
    """
    return tx.effective_date or tx.date


def _month(d: date) -> date:
    return d.replace(day=1)


# Two purchases of one shop and count on the same day (two pharmacy buys in
# 2x) differ in price; a purchase's own installments differ by cents at most.
ROUNDING_CENTS = Decimal("0.05")
PRICE_TOLERANCE = Decimal("0.01")
CLUSTER_GAP_DAYS = 40  # billing dates drift a few days from one installment to the next
# Rows renamed by the bank mid-purchase are one purchase only when they start on
# (nearly) the same day; the name no longer vouches for them.
RENAMED_GAP_DAYS = 3


def _installment(tx: Transaction) -> Optional[tuple[int, int]]:
    """(number, total) from the bank's metadata, else from the mark its line prints.

    Some card connectors (C6 among them) send no installment metadata, only
    "LOJA 03/10" in the description.
    """
    if tx.installment_number is not None and tx.total_installments and tx.total_installments > 1:
        return int(tx.installment_number), int(tx.total_installments)
    for text in (tx.description, tx.payee):
        if text and (found := installment_from_text(text, tx.date)):
            return found
    return None


def _purchase_key(tx: Transaction) -> str:
    """A manual series is its own purchase; the rest are told apart later (_group_purchases)."""
    if tx.installment_series_id:
        return f"series:{tx.installment_series_id}"
    return f"card:{tx.account_id}:{brand_key(tx.description or '')}:{(_installment(tx) or (0, 0))[1]}"


def _first_charge(tx: Transaction) -> date:
    """When installment 1 of this purchase was charged, going by this row's own number."""
    try:
        return add_months(tx.date, -((_installment(tx) or (1, 1))[0] - 1))
    except (ValueError, OverflowError):
        # A number no real series reaches would date the purchase before
        # year 1: the row's own date stands in for the first charge.
        return tx.date


def _group_purchases(rows: list[Transaction]) -> list[list[Transaction]]:
    """Rows of one purchase, whatever the bank put in their purchase date or total.

    A sync can describe each installment of one purchase differently (the date of
    the purchase, the total, the rounding of the first installment), so those are
    not what ties them together. Rows of one card, brand and count belong to one
    purchase when counting back from each row's number lands on the same first
    charge. Two purchases of the same brand and count that began months apart stay
    two; so do rows that repeat an installment number a month apart.
    """
    by_key: dict[str, list[Transaction]] = defaultdict(list)
    for tx in rows:
        by_key[_purchase_key(tx)].append(tx)

    purchases: list[list[Transaction]] = []
    for key, group in by_key.items():
        if key.startswith("series:"):
            purchases.append(group)
            continue
        clusters: list[tuple[date, Decimal, list[Transaction]]] = []
        for tx in sorted(group, key=_first_charge):
            start = _first_charge(tx)
            amount = abs(Decimal(str(tx.amount)))
            for first, price, members in clusters:
                if abs((start - first).days) <= CLUSTER_GAP_DAYS and abs(amount - price) <= max(
                    ROUNDING_CENTS, price * PRICE_TOLERANCE
                ):
                    members.append(tx)
                    break
            else:
                clusters.append((start, amount, [tx]))
        purchases.extend(members for _, _, members in clusters)
    return _merge_renamed(purchases)


def _merge_renamed(purchases: list[list[Transaction]]) -> list[list[Transaction]]:
    """Join the pieces of one purchase whose bank description changed midway.

    A card can print "LOJA X" on the first installments and the merchant's
    company name on the next, and the brand is what splits them. Pieces of one
    card and count that began on the same day for the same price, and that
    never repeat an installment number, are one purchase.
    """
    merged: list[list[Transaction]] = []
    heads: list[tuple[uuid.UUID, int, date, Decimal, set[int]]] = []
    for group in purchases:
        if any(tx.installment_series_id for tx in group):
            merged.append(group)
            heads.append((uuid.UUID(int=0), 0, date.min, Decimal("0"), set()))  # never matched
            continue
        first = group[0]
        total = (_installment(first) or (0, 0))[1]
        start = _first_charge(first)
        amount = abs(Decimal(str(first.amount)))
        numbers = {(_installment(tx) or (0, 0))[0] for tx in group}
        for i, (account_id, count, began, price, taken) in enumerate(heads):
            if (
                account_id == first.account_id
                and count == total
                and abs((start - began).days) <= RENAMED_GAP_DAYS
                and abs(amount - price) <= ROUNDING_CENTS
                and not (numbers & taken)
            ):
                merged[i].extend(group)
                taken |= numbers
                break
        else:
            merged.append(group)
            heads.append((first.account_id, total, start, amount, numbers))
    return merged


def _clean_description(text: str) -> str:
    """The purchase's name without the "08/10" its rows print."""
    return " ".join(_INSTALLMENT_MARK.sub("", text).split()) or text


def _by_category(purchases: list[InstallmentPurchase]) -> list[InstallmentCategory]:
    totals: dict[Optional[uuid.UUID], list] = defaultdict(lambda: [0, Decimal("0"), Decimal("0")])
    for p in purchases:
        entry = totals[p.category_id]
        entry[0] += 1
        entry[1] += p.monthly_amount or Decimal("0")
        entry[2] += p.remaining_amount or Decimal("0")
    return sorted(
        (
            InstallmentCategory(category_id=cid, purchase_count=n, monthly_amount=monthly, remaining_amount=left)
            for cid, (n, monthly, left) in totals.items()
        ),
        key=lambda c: -c.remaining_amount,
    )


async def _loans(session: AsyncSession, workspace_id: uuid.UUID) -> list[LoanOverview]:
    # Imported here: account_service pulls in much of the app.
    from app.services.account_service import get_loan_schedule

    accounts = (
        await session.execute(
            select(Account).where(
                Account.workspace_id == workspace_id,
                Account.type == "loan",
                Account.is_closed.is_(False),
            )
        )
    ).scalars().all()
    loans = []
    for account in accounts:
        schedule = await get_loan_schedule(session, account.id, workspace_id)
        if not schedule or not schedule.get("configured") or schedule.get("paid_off"):
            continue
        made = schedule.get("payments_due")
        left = schedule.get("remaining_payments")
        loans.append(
            LoanOverview(
                account_id=account.id,
                name=account.name,
                currency=account.currency,
                monthly_payment=schedule.get("monthly_payment"),
                payments_made=made,
                total_payments=(made + left) if made is not None and left is not None else account.loan_term_months,
                payoff_date=schedule.get("projected_payoff_date") or schedule.get("payoff_date"),
            )
        )
    return loans


async def _purchase_groups(
    session: AsyncSession, workspace_id: uuid.UUID, today: date
) -> list[list[Transaction]]:
    """The rows of each installment purchase, one list per purchase."""
    structured = and_(Transaction.total_installments > 1, Transaction.installment_number.is_not(None))
    # A card line can carry only a text mark ("LOJA 03/10"): read those too.
    marked = and_(Account.type == "credit_card", Transaction.description.like("%/%"))
    found = (
        await session.execute(
            select(Transaction).options(without_payload())
            .join(Account, Account.id == Transaction.account_id)
            .where(
                Transaction.workspace_id == workspace_id,
                or_(structured, marked),
                Transaction.type == "debit",
                Transaction.is_ignored.is_(False),
                Transaction.date >= today - timedelta(days=LOOKBACK_DAYS),
            )
        )
    ).scalars().all()
    rows = [tx for tx in found if _installment(tx)]
    groups = _group_purchases(list(rows))
    synced = {tx.account_id for group in groups for tx in group if not tx.installment_series_id}
    last_charge: dict[uuid.UUID, date] = {}
    if synced:
        last_charge = {
            account_id: on
            for account_id, on in (
                await session.execute(
                    select(Transaction.account_id, func.max(Transaction.date))
                    .where(
                        Transaction.workspace_id == workspace_id,
                        Transaction.account_id.in_(synced),
                        Transaction.date <= today,
                    )
                    .group_by(Transaction.account_id)
                )
            ).all()
        }
    return [group for group in groups if not _stopped_short(group, today, last_charge)]


def _stopped_short(group: list[Transaction], today: date, last_charge: dict[uuid.UUID, date]) -> bool:
    """A synced purchase whose installments stopped coming before the last:
    the bank charged the rest at once (paid off early) or cancelled it.

    It counts as stopped only once the card charged something else after the
    installments that did not come were due, so a card that stopped syncing
    keeps its purchases.
    """
    if any(tx.installment_series_id for tx in group):
        return False  # a manual series has a row for every installment
    numbers = [(_installment(tx) or (0, 0)) for tx in group]
    if max(n for n, _ in numbers) >= max(total for _, total in numbers):
        return False
    latest = max(tx.date for tx in group)
    missed_by = add_months(latest, SETTLED_AFTER_MONTHS)
    card_seen = last_charge.get(group[0].account_id)
    return missed_by < today and card_seen is not None and card_seen > missed_by


@dataclass(frozen=True)
class PendingInstallment:
    """One installment of a synced purchase that has no row yet.

    ``latest`` is the newest row seen of the purchase, whose amount and
    currency the installment repeats; ``expected_on`` is the month-for-month
    date from that row's own date, which says nothing about the bill.
    """

    account_id: uuid.UUID
    number: int
    total: int
    latest: Transaction
    expected_on: date


def _refunded(group: list[Transaction], latest: Transaction, credits: list) -> bool:
    """A credit on the card, after the latest installment, that names the
    purchase and is at least one installment: it was refunded or cancelled."""
    name = _clean_description(group[0].description or "").lower()
    if len(name) < 4:
        return False
    price = abs(Decimal(str(latest.amount))) - ROUNDING_CENTS
    for on, amount, currency, text in credits:
        if on >= latest.date and currency == latest.currency and abs(Decimal(str(amount))) >= price and name in text:
            return True
    return False


async def pending_installments(
    session: AsyncSession, workspace_id: uuid.UUID, reference_date: Optional[date] = None
) -> list[PendingInstallment]:
    """Installments still to come that have no row yet, in order per purchase.

    A manual series already has a row for each future installment, so it adds
    nothing here. A synced purchase keeps every installment it has not shown,
    late ones included: one that was due and did not come yet is still owed,
    and where it lands is the card's to say (``projected_card_installments``).
    It leaves only when a credit on the card refunds it, or when the old
    ``_stopped_short`` rule finds it paid off at once.
    """
    today = reference_date or app_today()
    groups = await _purchase_groups(session, workspace_id, today)
    synced = [g for g in groups if not any(tx.installment_series_id for tx in g)]
    credits: dict[uuid.UUID, list] = defaultdict(list)
    if synced:
        since = min(max(tx.date for tx in g) for g in synced)
        for account_id, on, amount, currency, description, payee in (
            await session.execute(
                select(
                    Transaction.account_id, Transaction.date, Transaction.amount, Transaction.currency,
                    Transaction.description, Transaction.payee,
                ).where(
                    Transaction.workspace_id == workspace_id,
                    Transaction.account_id.in_({g[0].account_id for g in synced}),
                    Transaction.type == "credit",
                    Transaction.is_ignored.is_(False),
                    Transaction.date >= since,
                )
            )
        ).all():
            credits[account_id].append((on, amount, currency, f"{description or ''} {payee or ''}".lower()))
    pending: list[PendingInstallment] = []
    for group in groups:
        by_number: dict[int, Transaction] = {
            (_installment(tx) or (0, 0))[0]: tx for tx in sorted(group, key=lambda t: t.date)
        }
        total = max((_installment(tx) or (0, 0))[1] for tx in group)
        latest_number = max(by_number)
        latest = by_number[latest_number]
        if latest_number >= total:
            continue
        if not latest.installment_series_id and _refunded(group, latest, credits.get(latest.account_id, [])):
            continue
        for number in range(latest_number + 1, total + 1):
            pending.append(
                PendingInstallment(
                    account_id=latest.account_id,
                    number=number,
                    total=total,
                    latest=latest,
                    expected_on=add_months(latest.date, number - latest_number),
                )
            )
    return pending


@dataclass
class MonthInstallments:
    """What one category owes in installments in one month."""

    amount: Decimal = Decimal("0")
    card_amount: Decimal = Decimal("0")
    purchases: int = 0


@dataclass
class BudgetInstallments:
    """Installments as a budget reads them (ADR 0102)."""

    # Every row that belongs to an installment purchase, so a history average
    # can leave them out and count them once, from what is scheduled.
    row_ids: set[uuid.UUID] = field(default_factory=set)
    # Per category, the installments that fall due in the month asked for.
    month: dict[uuid.UUID, MonthInstallments] = field(default_factory=dict)


async def budget_installments(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    month: date,
    currency: str,
    reference_date: Optional[date] = None,
) -> BudgetInstallments:
    """The installments a budget for ``month`` can count on, by category.

    An installment counts in the month it is paid (the due date of its bill):
    its own row when there is one (a manual series, or one already charged),
    else the latest amount seen, a month after the previous one, as the overview
    projects it. Purchases on a card are told apart from the rest so the card's
    part of the budget can follow. Purchases with no category are left out.
    """
    today = reference_date or app_today()
    target = _month(month)
    out = BudgetInstallments()
    groups = await _purchase_groups(session, workspace_id, today)
    if not groups:
        return out
    account_ids = {tx.account_id for group in groups for tx in group}
    card_accounts = set(
        (
            await session.execute(
                select(Account.id).where(Account.id.in_(account_ids), Account.type == "credit_card")
            )
        ).scalars()
    )
    parts = await category_line_service.category_shares(
        session, {tx.id for group in groups for tx in group if tx.has_category_lines}
    )
    for group in groups:
        out.row_ids.update(tx.id for tx in group)
        by_number: dict[int, Transaction] = {(_installment(tx) or (0, 0))[0]: tx for tx in sorted(group, key=_due)}
        total = max((_installment(tx) or (0, 0))[1] for tx in group)
        latest_number = max(by_number)
        latest = by_number[latest_number]
        shares = parts.get(latest.id) or ([(latest.category_id, Decimal("1"))] if latest.category_id else [])
        if not shares:
            continue
        counted = False
        for number in range(1, total + 1):
            tx = by_number.get(number)
            if tx is not None:
                due = _due(tx)
            elif number > latest_number:
                due = add_months(_due(latest), number - latest_number)
            else:
                continue  # an installment before the latest that left no row
            if _month(due) != target:
                continue
            value = await amount_in_currency(session, tx or latest, currency)
            if value is None:
                continue
            # A purchase split across categories is shared among them, each
            # part its share of the installment.
            for category_id, share in shares:
                entry = out.month.setdefault(category_id, MonthInstallments())
                entry.amount += value * share
                if latest.account_id in card_accounts:
                    entry.card_amount += value * share
            counted = True
        if counted:
            for category_id, _ in shares:
                out.month[category_id].purchases += 1
    return out


async def installment_overview(
    session: AsyncSession, workspace_id: uuid.UUID, reference_date: Optional[date] = None
) -> InstallmentOverviewResponse:
    """Kept per data version (ADR 0169): Debts, the budget and the screen share it."""
    today = reference_date or app_today()
    return await shared_result(
        "installment_overview", workspace_id, {"today": today},
        lambda: _installment_overview(session, workspace_id, today),
    )


async def _installment_overview(
    session: AsyncSession, workspace_id: uuid.UUID, today: date
) -> InstallmentOverviewResponse:
    workspace = await session.get(Workspace, workspace_id)
    currency = workspace.default_currency if workspace else "BRL"

    groups = await _purchase_groups(session, workspace_id, today)
    # A purchase split across categories shows under its largest part.
    shares = await category_line_service.category_shares(
        session, {tx.id for group in groups for tx in group if tx.has_category_lines}
    )

    purchases: list[InstallmentPurchase] = []
    committed: dict[date, Decimal] = defaultdict(Decimal)
    unconverted: set[str] = set()
    first_month = add_months(_month(today), 1)
    window = {add_months(first_month, n) for n in range(COMMITTED_MONTHS)}

    for group in groups:
        # Only rows with an installment number were kept.
        by_number: dict[int, Transaction] = {
            (_installment(tx) or (0, 0))[0]: tx for tx in sorted(group, key=_due)
        }
        total = max((_installment(tx) or (0, 0))[1] for tx in group)
        latest_number = max(by_number)
        latest = by_number[latest_number]
        paid = max((n for n, tx in by_number.items() if _due(tx) <= today), default=0)
        if paid >= total:
            continue

        # Each installment still to come: its own row when there is one,
        # else a month after the previous one, at the latest amount.
        remaining = Decimal("0")
        uncharged = Decimal("0")
        uncharged_count = 0
        due_next = Decimal("0")
        own_months: dict[date, Decimal] = {}
        converted_all = True
        ends_on = _due(latest)
        for number in range(paid + 1, total + 1):
            tx = by_number.get(number)
            due = _due(tx) if tx else add_months(_due(latest), number - latest_number)
            ends_on = max(ends_on, due)
            value = await amount_in_currency(session, tx or latest, currency)
            if value is None:
                converted_all = False
                unconverted.add((tx or latest).currency)
                continue
            remaining += value
            if tx is None or tx.date > today:
                uncharged += value
                uncharged_count += 1
            if _month(due) in window:
                committed[_month(due)] += value
                own_months[_month(due)] = own_months.get(_month(due), Decimal("0")) + value
            if _month(due) == first_month:
                due_next += value

        monthly = await amount_in_currency(session, latest, currency)
        purchases.append(
            InstallmentPurchase(
                key=f"{latest.account_id}:{brand_key(latest.description or '')}:{total}:{latest.installment_series_id or _first_charge(latest)}",
                description=_clean_description(latest.description or ""),
                account_id=latest.account_id,
                category_id=shares[latest.id][0][0] if latest.id in shares else latest.category_id,
                currency=latest.currency,
                installment_amount=abs(Decimal(str(latest.amount))).quantize(Decimal("0.01")),
                paid_installments=paid,
                total_installments=total,
                ends_on=ends_on,
                remaining_amount=remaining.quantize(Decimal("0.01")) if converted_all else None,
                uncharged_amount=uncharged.quantize(Decimal("0.01")) if converted_all else None,
                uncharged_count=uncharged_count,
                due_next_month=due_next.quantize(Decimal("0.01")),
                monthly_amount=monthly.quantize(Decimal("0.01")) if monthly is not None else None,
                source_id=latest.id,
                committed=own_months,
            )
        )

    # Two purchases of one brand in the same number of installments from the
    # same first charge (three dresses on one day) would share a key, which
    # React reads as one row shown again and again. The first keeps the plain
    # key, so a name already given to it stays; the others get a number.
    seen: dict[str, int] = {}
    for p in purchases:
        seen[p.key] = seen.get(p.key, 0) + 1
        if seen[p.key] > 1:
            p.key = f"{p.key}#{seen[p.key]}"

    names = await display_name_service.names_for(session, workspace_id, display_name_service.INSTALLMENT)
    for p in purchases:
        p.display_name = names.get(p.key)
    purchases.sort(key=lambda p: (-(p.monthly_amount or 0), p.ends_on))
    by_category = _by_category(purchases)
    return InstallmentOverviewResponse(
        workspace_id=workspace_id,
        currency=currency,
        purchases=purchases,
        committed_by_month=[
            CommittedMonth(month=m, amount=committed.get(m, Decimal("0")).quantize(Decimal("0.01")))
            for m in sorted(window)
        ],
        by_category=by_category,
        remaining_total=sum((p.remaining_amount or Decimal("0") for p in purchases), Decimal("0")),
        last_ends_on=max((p.ends_on for p in purchases), default=None),
        loans=await _loans(session, workspace_id),
        unconverted_currencies=sorted(unconverted),
    )
