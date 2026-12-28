"""The return of each illiquid asset over the time it was held (ADR 0143).

A property, a property bought off-plan, a consortium quota or a fund paid in
by capital calls has no market price: month by month it reads as 0% and then
jumps when it is sold, so the monthly comparison leaves it out (ADR 0142).
What fits it is the return of the money: everything put in (the price paid
before any linked payment, then each payment linked to it), everything that
came back (a linked credit, a payout, the sale) and what it is worth today
or was sold for, solved for one rate a year (the money-weighted return).

The benchmark is held with the same money: every amount put into the asset
buys the CDI (or the IPCA) on the same day, every amount that came back is
taken out of it on the same day. What that would be worth at the end is what
the asset is compared with, so a long stretch of installments counts for the
time each one was invested and no longer.

Facts, never advice: the card says what the asset returned and what the same
money would have returned in each index, nothing about selling or keeping it.
"""
from __future__ import annotations

import logging
import uuid
from bisect import bisect_right
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Awaitable, Callable, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.models.asset import Asset
from app.models.asset_income import AssetIncome
from app.services.asset_income_service import KIND_DISTRIBUTION
from app.models.asset_value import AssetValue
from app.providers.benchmark import (
    DI_B3_SYMBOL,
    BenchmarkHistoryRouter,
    BenchmarkProviderError,
    get_benchmark_provider,
    ipca_monthly,
)
from app.schemas.asset import AssetRead
from app.schemas.illiquid_returns import IlliquidReturn, IlliquidReturnsRead, IlliquidStatus, IndexComparison
from app.services import asset_contribution_service, asset_service
from app.services.asset_contribution_service import CONTRIBUTION_VALUE_SOURCE
from app.services.money_weighted_return import money_weighted_return

logger = logging.getLogger(__name__)

#: Classes read here: a property and what is being paid off. A vehicle is
#: illiquid too but it is spent, not invested; a pension plan has a market
#: quota and is in the monthly comparison.
CLASSES = frozenset({"real_estate", "in_payment"})
LEFT_OUT_CLASSES = frozenset({"vehicle", "pension"})
CDI_PROVIDER = "b3"
_CENT = Decimal("0.01")
_DAYS_IN_YEAR = 365.25

Flow = tuple[date, float]  # signed: positive put in, negative came back


def in_scope(read: AssetRead) -> bool:
    """Whether the asset gets a card: a property, something being paid off, or
    a holding valued at what was paid into it (a fund paid by capital calls)."""
    if read.classification is None:
        return False
    asset_class = read.classification.asset_class
    if asset_class in LEFT_OUT_CLASSES:
        return False
    return asset_class in CLASSES or read.valuation_method == "contributions"


def annualized(total_pct: Optional[float], days: int) -> Optional[float]:
    """A cumulative return over `days` as a rate a year."""
    if total_pct is None or days <= 0 or total_pct <= -100.0:
        return None
    return ((1.0 + total_pct / 100.0) ** (_DAYS_IN_YEAR / days) - 1.0) * 100.0


def _rate(flows: list[Flow], end: date, end_value: float) -> tuple[Optional[float], Optional[float]]:
    """(cumulative %, % a year) at which `flows` grow into `end_value`."""
    if not flows:
        return None, None
    first = min(day for day, _ in flows)
    total = money_weighted_return(first, 0.0, flows, end, end_value)
    return total, annualized(total, (end - first).days)


# --- the indices ---------------------------------------------------------------


class CdiIndex:
    """The CDI's accumulated index, read on or before a day."""

    def __init__(self, points: list[tuple[date, float]]) -> None:
        self.days = [day for day, _ in points]
        self.values = [value for _, value in points]

    def __bool__(self) -> bool:
        return len(self.days) >= 2

    def _at(self, day: date) -> float:
        index = bisect_right(self.days, day) - 1
        return self.values[max(index, 0)]

    def growth(self, start: date, end: date) -> float:
        return self._at(end) / self._at(start) if self else 1.0


class IpcaIndex:
    """The IPCA month by month, a month's change spread evenly over its days;
    a month the IBGE has not published yet does not move it."""

    def __init__(self, monthly: dict[date, Decimal]) -> None:
        self.monthly = {month: float(rate) for month, rate in monthly.items()}

    def __bool__(self) -> bool:
        return bool(self.monthly)

    def growth(self, start: date, end: date) -> float:
        if not self or end <= start:
            return 1.0
        factor = 1.0
        month = date(start.year, start.month, 1)
        while month <= end:
            following = date(month.year + (month.month == 12), month.month % 12 + 1, 1)
            days = (following - month).days
            covered = (min(following, end) - max(month, start)).days
            if covered > 0 and month in self.monthly:
                factor *= (1.0 + self.monthly[month] / 100.0) ** (covered / days)
            month = following
        return factor


async def cdi_history(provider: BenchmarkHistoryRouter, start: date, end: date) -> CdiIndex:
    points = await provider.history(CDI_PROVIDER, DI_B3_SYMBOL, start, end)
    return CdiIndex(sorted((point.date, float(point.value)) for point in points if point.value))


def shadow_value(flows: list[Flow], end: date, growth: Callable[[date, date], float]) -> float:
    """What the index would be worth at `end` bought with every amount put in
    and sold for every amount that came back, each on its own day."""
    return sum(amount * growth(day, end) for day, amount in flows)


def compare(flows: list[Flow], end: date, index) -> Optional[IndexComparison]:
    if not index or not flows:
        return None
    value = shadow_value(flows, end, index.growth)
    total, per_year = _rate(flows, end, value)
    return IndexComparison(
        value=Decimal(str(value)).quantize(_CENT),
        return_total=None if total is None else round(total, 2),
        return_annual=None if per_year is None else round(per_year, 2),
    )


# --- the money of one asset ------------------------------------------------------


async def _flows(session: AsyncSession, asset: Asset, end: date) -> tuple[list[Flow], int, int]:
    """(every amount put in and taken out before the end, the number of
    payouts, how many of them are distributions the person marked, ADR 0162).
    A sale is not one of them: it is the end value."""
    by_day: dict[date, float] = defaultdict(float)
    items = await asset_contribution_service.contributions(session, asset)
    opening_day = asset.purchase_date or (items[0].transaction.date if items else None)
    if asset.purchase_price and opening_day is not None:
        by_day[opening_day] += float(asset.purchase_price)
    for item in items:
        by_day[item.transaction.date] += float(item.amount)
    payouts = (
        await session.execute(
            select(AssetIncome.date, AssetIncome.amount, AssetIncome.currency, AssetIncome.kind).where(
                AssetIncome.asset_id == asset.id,
                AssetIncome.workspace_id == asset.workspace_id,
            )
        )
    ).all()
    count = 0
    distributions = 0
    for day, amount, currency, kind in payouts:
        if (currency or "").upper() != asset.currency.upper() or day > end:
            continue
        by_day[day] -= float(amount)
        count += 1 if amount > 0 else 0
        distributions += 1 if kind == KIND_DISTRIBUTION and amount > 0 else 0
    # A payment dated after the end (an installment scheduled ahead) is not in
    # the value yet, so it is not in the money either.
    flows = sorted((day, amount) for day, amount in by_day.items() if abs(amount) > 1e-9 and day <= end)
    return flows, count, distributions


async def _last_valuation(session: AsyncSession, asset: Asset) -> Optional[date]:
    """The last value typed for the asset (an appraisal), not the running total
    of payments."""
    return await session.scalar(
        select(AssetValue.date)
        .where(AssetValue.asset_id == asset.id, AssetValue.source != CONTRIBUTION_VALUE_SOURCE)
        .order_by(AssetValue.date.desc())
        .limit(1)
    )


def _status(sold: bool, flows: list[Flow]) -> IlliquidStatus:
    if sold:
        return "realized"
    if any(amount < 0 for _, amount in flows):
        return "partial"
    return "unrealized"


async def build_illiquid_returns(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    currency: str,
    *,
    today: Optional[date] = None,
    provider: Optional[BenchmarkHistoryRouter] = None,
    ipca: Optional[Callable[[date, date], Awaitable[dict[date, Decimal]]]] = None,
) -> IlliquidReturnsRead:
    """Each illiquid asset's return over the time it was held, against the
    CDI and the IPCA bought with the same money (ADR 0143)."""
    today = today or app_today()
    reads = [read for read in await asset_service.get_assets(session, workspace_id, include_archived=True)
             if in_scope(read)]
    if not reads:
        return IlliquidReturnsRead(currency=currency)
    models = {
        asset.id: asset
        for asset in (
            await session.execute(select(Asset).where(Asset.id.in_([read.id for read in reads])))
        ).scalars()
    }
    prepared: list[tuple[AssetRead, Asset, list[Flow], int]] = []
    for read in reads:
        asset = models[read.id]
        if read.is_archived and not asset_service.is_sold(asset, today):
            continue
        sold = asset_service.is_sold(asset, today)
        end = asset.sell_date if sold and asset.sell_date else today
        flows, payouts, distributions = await _flows(session, asset, end)
        prepared.append((read, asset, flows, payouts))

    cdi = CdiIndex([])
    inflation = IpcaIndex({})
    starts = [day for _, _, flows, _ in prepared for day, _ in flows[:1]]
    if starts and get_settings().performance_benchmarks_enabled:
        first = min(starts)
        try:
            cdi = await cdi_history(provider or get_benchmark_provider(), first, today)
        except (BenchmarkProviderError, httpx.HTTPError, ValueError) as exc:
            logger.info("illiquid returns: CDI unavailable (%s)", exc)
        try:
            inflation = IpcaIndex(await (ipca or ipca_monthly)(first, today))
        except (BenchmarkProviderError, httpx.HTTPError, ValueError) as exc:
            logger.info("illiquid returns: IPCA unavailable (%s)", exc)

    items: list[IlliquidReturn] = []
    for read, asset, flows, payouts in prepared:
        sold = asset_service.is_sold(asset, today)
        end = asset.sell_date if sold and asset.sell_date else today
        # The end value: what it was sold for, or what it is worth today.
        value = Decimal(str(asset.sell_price or 0)) if sold else Decimal(str(read.current_value or 0))
        paid_in = Decimal(str(sum((amount for _, amount in flows if amount > 0), 0.0))).quantize(_CENT)
        received = Decimal(str(0.0 - sum((amount for _, amount in flows if amount < 0), 0.0))).quantize(_CENT)
        total, per_year = _rate(flows, end, float(value))
        in_reais = read.currency.upper() == "BRL"
        items.append(
            IlliquidReturn(
                asset_id=read.id,
                name=read.display_name or read.name,
                asset_class=read.classification.asset_class if read.classification else "other",
                valuation_method=read.valuation_method,
                currency=read.currency,
                status=_status(sold, flows),
                start_date=flows[0][0] if flows else None,
                end_date=end,
                paid_in=paid_in,
                received=received,
                value=value.quantize(_CENT),
                result=(value + received - paid_in).quantize(_CENT),
                return_total=None if total is None else round(total, 2),
                return_annual=None if per_year is None else round(per_year, 2),
                valued_on=(
                    None if sold or read.valuation_method == "contributions"
                    else await _last_valuation(session, asset)
                ),
                committed_amount=asset.committed_amount,
                payouts=payouts,
                distributions=distributions,
                group_quotas=asset.group_quotas,
                held_quotas=asset.held_quotas,
                cdi=compare(flows, end, cdi) if in_reais else None,
                ipca=compare(flows, end, inflation) if in_reais else None,
            )
        )
    items.sort(key=lambda item: (item.status != "realized", -item.paid_in, item.name))
    return IlliquidReturnsRead(
        currency=currency,
        cdi_available=bool(cdi),
        ipca_available=bool(inflation),
        items=items,
    )
