"""What the assets still being paid off will ask for, month by month, against
the money that can be used today (ADR 0134).

The installments are the bills linked to an asset (ADR 0091), on the same
dates `asset_contribution_service.schedule` and the cash plan use. The reserve
is the money in the liquid accounts plus the holdings that can be sold any
day; income is not counted, so the month the commitments pass the reserve is
the month they would if nothing else came in. The cash plan is where the
income is.

A loan's installments are not here: they are a debt, on the Debts page and in
the cash plan, not money put into an asset.
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.asset import Asset
from app.models.recurring_transaction import RecurringTransaction
from app.schemas.portfolio_analysis import (
    CommitmentAsset,
    CommitmentMonth,
    InvestmentCommitmentsRead,
    LiquidReserve,
)
from app.services import asset_contribution_service, asset_service, portfolio_analysis_service
from app.services.fx_rate_service import convert_or_none

MONTH_RANGES = (12, 24, 36, 60)
_CENT = Decimal("0.01")


def _month_of(day: date) -> date:
    return day.replace(day=1)


def _add_months(start: date, months: int) -> date:
    index = start.year * 12 + start.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


async def _to(session: AsyncSession, amount: Decimal, currency: str, target: str, today: date) -> Optional[Decimal]:
    value, _rate = await convert_or_none(session, amount, currency, target, today, allow_fetch=False)
    return value


async def build_commitments(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    primary_currency: str,
    months: int = 36,
    *,
    today: Optional[date] = None,
) -> InvestmentCommitmentsRead:
    if months not in MONTH_RANGES:
        raise ValueError(f"months must be one of {MONTH_RANGES}")
    today = today or app_today()
    first_month = _month_of(today)
    month_list = [_add_months(first_month, offset) for offset in range(months)]
    horizon_end = _add_months(first_month, months)
    last_day = date.fromordinal(horizon_end.toordinal() - 1)

    bills = list(
        (
            await session.execute(
                select(RecurringTransaction, Asset)
                .join(Asset, Asset.id == RecurringTransaction.asset_id)
                .where(
                    RecurringTransaction.workspace_id == workspace_id,
                    Asset.workspace_id == workspace_id,
                    Asset.is_archived.is_(False),
                    or_(Asset.sell_date.is_(None), Asset.sell_date > today),
                )
                .order_by(Asset.name, RecurringTransaction.next_occurrence)
            )
        ).all()
    )

    reads = {read.id: read for read in await asset_service.get_assets(session, workspace_id)}
    per_month: dict[date, Decimal] = defaultdict(Decimal)
    per_asset: dict[uuid.UUID, dict] = {}
    unconverted: set[str] = set()
    for bill, asset in bills:
        entry = per_asset.setdefault(
            asset.id,
            {"asset": asset, "in_horizon": Decimal("0"), "upcoming": [], "open_ended": False, "has_bill": False},
        )
        if asset_contribution_service.bill_ended(bill):
            continue
        entry["has_bill"] = True
        amount = abs(Decimal(str(bill.amount)))
        if bill.type != "debit":
            amount = -amount
        converted = await _to(session, amount, bill.currency, primary_currency, today)
        if converted is None:
            unconverted.add(bill.currency)
            continue
        if bill.end_date is None:
            entry["open_ended"] = True
        for day in asset_contribution_service.bill_dates(bill, until=last_day):
            # A payment due before this month and not yet made is due now.
            month = max(_month_of(day), first_month)
            per_month[month] += converted
            entry["in_horizon"] += converted
            entry["upcoming"].append((day, converted))

    assets: list[CommitmentAsset] = []
    for entry in per_asset.values():
        if not entry["has_bill"]:
            continue
        asset: Asset = entry["asset"]
        plan = await asset_contribution_service.plain_summary(session, asset)
        remaining = uncovered = None
        if plan["remaining"] is not None and not plan["open_ended"]:
            remaining = await _to(session, Decimal(str(plan["remaining"])), asset.currency, primary_currency, today)
        if plan["uncovered"] is not None:
            uncovered = await _to(session, Decimal(str(plan["uncovered"])), asset.currency, primary_currency, today)
        upcoming = sorted(entry["upcoming"])
        next_date = upcoming[0][0] if upcoming else None
        next_amount = sum((value for day, value in upcoming if day == next_date), Decimal("0")) if next_date else None
        read = reads.get(asset.id)
        assets.append(
            CommitmentAsset(
                asset_id=asset.id,
                name=asset.display_label,
                asset_class=read.classification.asset_class if read and read.classification else None,
                next_date=next_date,
                next_amount=next_amount.quantize(_CENT) if next_amount is not None else None,
                in_horizon=entry["in_horizon"].quantize(_CENT),
                remaining=remaining.quantize(_CENT) if remaining is not None else None,
                last_date=plan["last_date"],
                open_ended=plan["open_ended"],
                uncovered=uncovered.quantize(_CENT) if uncovered is not None else None,
            )
        )
    assets.sort(key=lambda item: (-item.in_horizon, item.name))

    allocation = await portfolio_analysis_service.build_allocation(
        session, workspace_id, primary_currency, today=today
    )
    liquid_holdings = sum(
        (piece.value for piece in allocation.portfolio.by_liquidity if piece.key == "liquid"), Decimal("0")
    )
    reserve_total = allocation.cash + liquid_holdings

    items: list[CommitmentMonth] = []
    cumulative = Decimal("0")
    exceeds: Optional[date] = None
    for month in month_list:
        amount = per_month.get(month, Decimal("0"))
        cumulative += amount
        if exceeds is None and cumulative > reserve_total:
            exceeds = month
        items.append(CommitmentMonth(month=month, amount=amount.quantize(_CENT), cumulative=cumulative.quantize(_CENT)))

    return InvestmentCommitmentsRead(
        currency=primary_currency,
        months=months,
        start_date=first_month,
        end_date=last_day,
        items=items,
        assets=assets,
        total_in_horizon=cumulative.quantize(_CENT),
        reserve=LiquidReserve(
            cash=allocation.cash,
            liquid_holdings=liquid_holdings.quantize(_CENT),
            total=reserve_total.quantize(_CENT),
        ),
        exceeds_reserve_month=exceeds,
        unconverted_currencies=sorted(unconverted),
    )
