"""Purchases paid in installments, and what they already commit in the months ahead.

Two kinds of rows carry installments:

- a manual series (``installment_series_id``) has one row per installment,
  future ones included;
- a bank sync stores each installment as it is charged, tagged with its
  number, the total and the purchase date, so the ones still to come are
  projected a month apart from the latest one seen.

Rows of one purchase are grouped by series, or else by card, purchase date,
installment count, total and brand. A purchase whose installments are all
charged is left out. Loans come from their contract schedule.
"""

import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.workspace import Workspace
from app.schemas.installments import (
    CommittedMonth,
    InstallmentOverviewResponse,
    InstallmentPurchase,
    LoanOverview,
)
from app.services.card_recurring_service import _INSTALLMENT_MARK, brand_key
from app.services.loan_schedule import add_months
from app.services.recurring_detector_service import amount_in_currency

LOOKBACK_DAYS = 3 * 365  # card installments rarely run longer than this
COMMITTED_MONTHS = 6


def _month(d: date) -> date:
    return d.replace(day=1)


def _purchase_key(tx: Transaction) -> str:
    if tx.installment_series_id:
        return f"series:{tx.installment_series_id}"
    total = tx.installment_total_amount if tx.installment_total_amount is not None else ""
    return ":".join(
        str(part)
        for part in (
            tx.account_id,
            tx.installment_purchase_date or "",
            tx.total_installments,
            total,
            brand_key(tx.description or ""),
        )
    )


def _clean_description(text: str) -> str:
    """The purchase's name without the "08/10" its rows print."""
    return " ".join(_INSTALLMENT_MARK.sub("", text).split()) or text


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


async def installment_overview(
    session: AsyncSession, workspace_id: uuid.UUID, reference_date: Optional[date] = None
) -> InstallmentOverviewResponse:
    today = reference_date or app_today()
    workspace = await session.get(Workspace, workspace_id)
    currency = workspace.default_currency if workspace else "BRL"

    rows = (
        await session.execute(
            select(Transaction).where(
                Transaction.workspace_id == workspace_id,
                Transaction.total_installments > 1,
                Transaction.installment_number.is_not(None),
                Transaction.type == "debit",
                Transaction.is_ignored.is_(False),
                Transaction.date >= today - timedelta(days=LOOKBACK_DAYS),
            )
        )
    ).scalars().all()

    groups: dict[str, list[Transaction]] = defaultdict(list)
    for tx in rows:
        groups[_purchase_key(tx)].append(tx)

    purchases: list[InstallmentPurchase] = []
    committed: dict[date, Decimal] = defaultdict(Decimal)
    unconverted: set[str] = set()
    first_month = add_months(_month(today), 1)
    window = {add_months(first_month, n) for n in range(COMMITTED_MONTHS)}

    for key, group in groups.items():
        # The query keeps only rows that carry both numbers.
        by_number: dict[int, Transaction] = {
            int(tx.installment_number or 0): tx for tx in sorted(group, key=lambda t: t.date)
        }
        total = max(int(tx.total_installments or 0) for tx in group)
        latest_number = max(by_number)
        latest = by_number[latest_number]
        paid = max((n for n, tx in by_number.items() if tx.date <= today), default=0)
        if paid >= total:
            continue

        # Each installment still to come: its own row when there is one,
        # else a month after the previous one, at the latest amount.
        remaining = Decimal("0")
        converted_all = True
        ends_on = latest.date
        for number in range(paid + 1, total + 1):
            tx = by_number.get(number)
            due = tx.date if tx else add_months(latest.date, number - latest_number)
            ends_on = max(ends_on, due)
            value = await amount_in_currency(session, tx or latest, currency)
            if value is None:
                converted_all = False
                unconverted.add((tx or latest).currency)
                continue
            remaining += value
            if _month(due) in window:
                committed[_month(due)] += value

        monthly = await amount_in_currency(session, latest, currency)
        purchases.append(
            InstallmentPurchase(
                key=key,
                description=_clean_description(latest.description or ""),
                account_id=latest.account_id,
                category_id=latest.category_id,
                currency=latest.currency,
                installment_amount=abs(Decimal(str(latest.amount))).quantize(Decimal("0.01")),
                paid_installments=paid,
                total_installments=total,
                ends_on=ends_on,
                remaining_amount=remaining.quantize(Decimal("0.01")) if converted_all else None,
                monthly_amount=monthly.quantize(Decimal("0.01")) if monthly is not None else None,
            )
        )

    purchases.sort(key=lambda p: (-(p.monthly_amount or 0), p.ends_on))
    return InstallmentOverviewResponse(
        workspace_id=workspace_id,
        currency=currency,
        purchases=purchases,
        committed_by_month=[
            CommittedMonth(month=m, amount=committed.get(m, Decimal("0")).quantize(Decimal("0.01")))
            for m in sorted(window)
        ],
        remaining_total=sum((p.remaining_amount or Decimal("0") for p in purchases), Decimal("0")),
        last_ends_on=max((p.ends_on for p in purchases), default=None),
        loans=await _loans(session, workspace_id),
        unconverted_currencies=sorted(unconverted),
    )
