"""The portfolio read as a whole (ADR 0133): what it is made of, by class and
by liquidity, and how it did month by month against the CDI.

Both reads reuse what already exists: the classification of each holding
(`asset_classification`, ADR 0132), the money in the accounts as the cash
plan counts it, and the time-weighted return of the performance screen.
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Awaitable, Callable, Literal, Optional

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.models.asset import Asset
from app.providers.benchmark import DI_B3_SYMBOL, BenchmarkHistoryRouter, BenchmarkProviderError, ipca_monthly
from app.schemas.asset import AssetRead, PerformanceMethod, PortfolioPerformancePoint
from app.schemas.portfolio_analysis import (
    AllocationHolding,
    AllocationSlice,
    AllocationView,
    MonthlyReturn,
    PortfolioAllocationRead,
    PortfolioMonthlyReturnsRead,
    UnpricedHolding,
)
from app.services import (
    account_service,
    asset_contribution_service,
    asset_income_service,
    asset_service,
    illiquid_return_service,
    portfolio_performance_service,
)
from app.services.cashflow_forecast_service import liquid_and_card_balances
from app.services.fx_rate_service import convert_or_none

#: Classes that are wealth but not a portfolio: what they are worth is not
#: invested money one can reallocate. Everything else counts in the portfolio,
#: `other` included, since a holding the bank did not describe is usually an
#: investment.
NOT_PORTFOLIO = frozenset({"real_estate", "vehicle", "in_payment"})

MONTH_RANGES = (3, 6, 12, 24, 36, 60)
_PERIOD_FOR = {3: "3m", 6: "6m", 12: "1y", 24: "2y", 36: "3y", 60: "5y"}
CDI_PROVIDER = "b3"
CDI_KEY = f"{CDI_PROVIDER}:{DI_B3_SYMBOL}"
_CENT = Decimal("0.01")


def _in_portfolio(read: AssetRead) -> bool:
    asset_class = read.classification.asset_class if read.classification else "other"
    return asset_class not in NOT_PORTFOLIO


#: Which holdings the return reads (ADR 0206): the liquid portfolio as before,
#: that and the illiquid ones together, or only the illiquid ones.
ReturnScope = Literal["liquid", "all", "illiquid"]
RETURN_SCOPES = ("liquid", "all", "illiquid")


def in_return_scope(read: AssetRead, scope: ReturnScope = "liquid") -> bool:
    """Whether a holding is read by the return in this scope. Illiquid means
    what the illiquid card reads (a property, a contract being paid, a holding
    valued at what was paid, ADR 0143); a vehicle is in none of them."""
    if read.classification is None:
        return False
    if scope == "liquid":
        return _in_portfolio(read)
    illiquid = illiquid_return_service.in_scope(read)
    return illiquid if scope == "illiquid" else illiquid or _in_portfolio(read)


async def return_holding_ids(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    scope: ReturnScope,
    asset_ids: Optional[list[uuid.UUID]] = None,
) -> list[uuid.UUID]:
    """The holdings with a market or appraised return in this scope, narrowed
    to the person's pick. One valued at what was paid into it has none (ADR 0142)."""
    wanted = set(asset_ids or [])
    return [
        read.id
        for read in await asset_service.get_assets(session, workspace_id)
        if in_return_scope(read, scope)
        and read.valuation_method != "contributions"
        and (not wanted or read.id in wanted)
    ]


def _share(value: Decimal, total: Decimal) -> float:
    return round(float(value / total * 100), 2) if total > 0 else 0.0


Row = tuple[str, str, Decimal, AllocationHolding]


def _holding_row(read: AssetRead, value: Decimal, kind: str = "holding") -> Row:
    c = read.classification
    assert c is not None, "only classified holdings reach a row"
    detail = AllocationHolding(
        asset_id=read.id,
        name=read.display_name or read.name,
        asset_class=c.asset_class,
        liquidity=c.liquidity,
        source=c.source,
        indexer=c.indexer,
        indexer_pct=c.indexer_pct,
        fixed_rate=c.fixed_rate,
        value=value.quantize(_CENT),
        kind=kind,
    )
    return (c.asset_class, c.liquidity, value, detail)


def _view(
    rows: list[Row],
    extra_liquid: Decimal = Decimal("0"),
    owed: Optional[list[Row]] = None,
) -> AllocationView:
    """rows: (class, liquidity, value, detail) of each holding. `owed`: what
    contracts still owe on a holding, added to its class and liquidity without
    counting the holding twice."""
    by_class: dict[str, Decimal] = defaultdict(Decimal)
    class_count: dict[str, int] = defaultdict(int)
    by_liquidity: dict[str, Decimal] = defaultdict(Decimal)
    liquidity_count: dict[str, int] = defaultdict(int)
    class_items: dict[str, list[AllocationHolding]] = defaultdict(list)
    liquidity_items: dict[str, list[AllocationHolding]] = defaultdict(list)
    for asset_class, liquidity, value, detail in rows:
        by_class[asset_class] += value
        class_count[asset_class] += 1
        by_liquidity[liquidity] += value
        liquidity_count[liquidity] += 1
        class_items[asset_class].append(detail)
        liquidity_items[liquidity].append(detail)
    for asset_class, liquidity, value, detail in owed or []:
        by_class[asset_class] += value
        by_liquidity[liquidity] += value
        class_items[asset_class].append(detail)
        liquidity_items[liquidity].append(detail)
    if extra_liquid:
        cash = AllocationHolding(
            name="", asset_class="cash", liquidity="liquid", value=extra_liquid.quantize(_CENT), kind="cash"
        )
        by_class["cash"] += extra_liquid
        by_liquidity["liquid"] += extra_liquid
        class_items["cash"].append(cash)
        liquidity_items["liquid"].append(cash)
    total = sum(by_class.values(), Decimal("0"))

    def slices(
        values: dict[str, Decimal], counts: dict[str, int], items: dict[str, list[AllocationHolding]]
    ) -> list[AllocationSlice]:
        return [
            AllocationSlice(
                key=key,
                value=value.quantize(_CENT),
                share=_share(value, total),
                count=counts.get(key, 0),
                holdings=sorted(items.get(key, []), key=lambda h: (-h.value, h.name)),
            )
            for key, value in sorted(values.items(), key=lambda item: (-item[1], item[0]))
            if value != 0
        ]

    return AllocationView(
        total=total.quantize(_CENT),
        by_class=slices(by_class, class_count, class_items),
        by_liquidity=slices(by_liquidity, liquidity_count, liquidity_items),
    )


async def build_allocation(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    primary_currency: str,
    *,
    today: Optional[date] = None,
) -> PortfolioAllocationRead:
    """What the holdings are made of today, in the primary currency.

    The allocation screen and the targets screen both read it, so it is
    worked out once per data version and shared (ADR 0169)."""
    from app.core.view_cache import shared_result

    today = today or app_today()
    return await shared_result(
        "portfolio-allocation",
        workspace_id,
        {"currency": primary_currency, "today": today},
        lambda: _compute_allocation(session, workspace_id, primary_currency, today),
    )


async def _compute_allocation(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    primary_currency: str,
    today: date,
) -> PortfolioAllocationRead:
    """The work behind `build_allocation`.

    Sold holdings are out (they are worth nothing now). A holding whose
    currency has no rate is listed apart instead of counted 1:1 (#574).
    """
    today = today or app_today()
    reads = await asset_service.get_assets(session, workspace_id)
    rates: dict = {}
    portfolio_rows: list[Row] = []
    wealth_rows: list[Row] = []
    unpriced: list[UnpricedHolding] = []
    unclassified = 0
    kind_of: dict[uuid.UUID, AssetRead] = {}
    for read in reads:
        if read.is_sold or read.classification is None:
            continue
        # An asset being paid off counts in the exposure view even before
        # anything was paid into it.
        kind_of[read.id] = read
        if read.currency != primary_currency:
            await asset_service.stamp_primary_values(session, read, primary_currency, rates)
        else:
            read.current_value_primary = read.current_value
        if read.current_value_primary is None:
            if read.current_value:
                unpriced.append(UnpricedHolding(asset_id=read.id, name=read.display_name or read.name, currency=read.currency))
            continue
        value = Decimal(str(read.current_value_primary))
        if value <= 0:
            continue
        row = _holding_row(read, value)
        wealth_rows.append(row)
        if _in_portfolio(read):
            portfolio_rows.append(row)
            if read.classification.asset_class == "other":
                unclassified += 1

    accounts = await account_service.get_accounts(session, workspace_id)
    cash, _card_debt, _unconverted = await liquid_and_card_balances(session, accounts, primary_currency, today)
    cash = max(cash, Decimal("0"))
    owed_rows, contracts_owed = await _contracts_owed(session, workspace_id, primary_currency, today, kind_of)
    return PortfolioAllocationRead(
        currency=primary_currency,
        portfolio=_view(portfolio_rows),
        wealth=_view(wealth_rows, extra_liquid=cash),
        exposure=_view(wealth_rows, extra_liquid=cash, owed=owed_rows),
        contracts_owed=contracts_owed.quantize(_CENT),
        cash=cash.quantize(_CENT),
        unpriced=unpriced,
        unclassified_count=unclassified,
    )


async def _contracts_owed(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    primary_currency: str,
    today: date,
    kind_of: dict[uuid.UUID, AssetRead],
) -> tuple[list[Row], Decimal]:
    """What the assets being paid off still owe under their contracts (the
    balance Debts lists, ADR 0140), in the primary currency, as rows of the
    holding's class and liquidity: the exposure view values those assets in
    full, what was paid plus what is left (ADR 0141)."""
    assets = (
        await session.execute(
            select(Asset).where(
                Asset.workspace_id == workspace_id,
                Asset.is_archived.is_(False),
                or_(Asset.sell_date.is_(None), Asset.sell_date > today),
            )
        )
    ).scalars()
    rows: list[Row] = []
    total = Decimal("0")
    for asset in assets:
        if asset.id not in kind_of:
            continue
        contract = await asset_contribution_service.contract_balance(session, asset, today)
        if contract is None or contract.owed <= 0:
            continue
        owed = contract.owed
        if asset.currency.upper() != primary_currency.upper():
            owed, _ = await convert_or_none(session, owed, asset.currency, primary_currency, today, allow_fetch=False)
            if owed is None:
                continue
        rows.append(_holding_row(kind_of[asset.id], owed, kind="contract"))
        total += owed
    return rows, total


# --- month by month ----------------------------------------------------------


def _month_starts(end: date, months: int) -> list[date]:
    first = end.replace(day=1)
    starts = []
    for back in range(months - 1, -1, -1):
        year, month = first.year, first.month - back
        while month <= 0:
            month += 12
            year -= 1
        starts.append(date(year, month, 1))
    return starts


def _next_month(start: date) -> date:
    return date(start.year + (start.month == 12), start.month % 12 + 1, 1)


def _series(points: list[PortfolioPerformancePoint], key: Optional[str]) -> list[tuple[date, float]]:
    if key is None:
        return [(p.date, p.portfolio) for p in points]
    return [(p.date, p.benchmarks[key]) for p in points if key in p.benchmarks]


def _at(series: list[tuple[date, float]], when: date) -> Optional[float]:
    """The cumulative return (percent) on a day: the last value on or before it."""
    found = None
    for point_date, value in series:
        if point_date > when:
            break
        found = value
    return found


def _month_return(series: list[tuple[date, float]], start: date, end: date) -> Optional[float]:
    """Return between the close before ``start`` and ``end``, in percent.

    A series that starts inside the month counts from its start (where it is
    rebased to 0); one that has not started by ``end`` has no return.
    """
    if not series or series[0][0] > end:
        return None
    closing = _at(series, end)
    opening = _at(series, start - timedelta(days=1))
    if closing is None:
        return None
    if opening is None:
        # Counted from where the series starts, whatever it reads there.
        opening = series[0][1]
    base = 1.0 + opening / 100.0
    if base <= 0:
        return None
    return round(((1.0 + closing / 100.0) / base - 1.0) * 100.0, 4)


def _compound(values: list[float]) -> Optional[float]:
    if not values:
        return None
    growth = 1.0
    for value in values:
        growth *= 1.0 + value / 100.0
    return round((growth - 1.0) * 100.0, 4)


async def build_monthly_returns(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    currency: str,
    months: int = 12,
    *,
    today: Optional[date] = None,
    provider: Optional[BenchmarkHistoryRouter] = None,
    ipca: Optional[Callable[[date, date], Awaitable[dict[date, Decimal]]]] = None,
    asset_ids: Optional[list[uuid.UUID]] = None,
    method: PerformanceMethod = "twr",
    scope: ReturnScope = "liquid",
) -> PortfolioMonthlyReturnsRead:
    """The portfolio's return in each of the last ``months`` calendar months,
    the current one up to today, next to the CDI's and the IPCA's (ADR 0142).

    The return is the performance screen's time-weighted one (or the money-weighted
    one with ``method="mwr"``) over the
    portfolio's holdings (no property, vehicle or thing being paid off, and no
    holding valued at what was paid into it), so money put in or taken out
    does not count as gain or loss.
    """
    if months not in MONTH_RANGES:
        raise ValueError(f"months must be one of {MONTH_RANGES}")
    today = today or app_today()
    starts = _month_starts(today, months)
    reads = await asset_service.get_assets(session, workspace_id)
    in_portfolio = [read for read in reads if in_return_scope(read, scope)]
    if asset_ids:
        # The person's own pick of holdings; one that is not in the portfolio is ignored.
        wanted = set(asset_ids)
        in_portfolio = [read for read in in_portfolio if read.id in wanted]
    # A holding valued at what was paid into it has no market return: it
    # would read as 0% every month and pull the comparison down (ADR 0142).
    holding_ids = [read.id for read in in_portfolio if read.valuation_method != "contributions"]
    excluded = len(in_portfolio) - len(holding_ids)
    empty = PortfolioMonthlyReturnsRead(
        months=months, start_date=starts[0], end_date=today, currency=currency, excluded_count=excluded
    )
    if not holding_ids:
        return empty

    with_cdi = get_settings().performance_benchmarks_enabled
    performance = await portfolio_performance_service.get_portfolio_performance_multi(
        session,
        workspace_id,
        user_id,
        currency,
        [(CDI_PROVIDER, DI_B3_SYMBOL)] if with_cdi else [],
        _PERIOD_FOR[months],
        asset_ids=holding_ids,
        end_date=today,
        provider=provider,
        method=method,
    )
    # Each month reads only the holdings that already had a value the bank or
    # the market reported, and says how much of the portfolio they are; one
    # with none has no return (ADR 0222).
    observed_from = performance.observed_from
    coverage = {item.month: item for item in performance.coverage if item.percent}
    portfolio = _series(performance.points, None)
    cdi = _series(performance.points, CDI_KEY) if with_cdi else []
    inflation: Optional[dict[date, Decimal]] = None
    if with_cdi:
        try:
            inflation = await (ipca or ipca_monthly)(starts[0], today)
        except BenchmarkProviderError:
            inflation = None

    items: list[MonthlyReturn] = []
    for start in starts:
        end = min(_next_month(start) - timedelta(days=1), today)
        # The month the measurement starts in is measured from that day, the
        # CDI over the same days; a month's IPCA cannot be cut, so that month
        # is not compared with it.
        cut = observed_from if observed_from is not None and start < observed_from <= end else None
        covered = coverage.get(start)
        mine = _month_return(portfolio, start, end) if covered is not None else None
        index = _month_return(cdi, cut or start, end)
        prices = float(inflation[start]) if inflation and start in inflation else None
        measured = prices if cut is None else None
        items.append(
            MonthlyReturn(
                month=start,
                portfolio=mine,
                cdi=index,
                excess=round(mine - index, 4) if mine is not None and index is not None else None,
                ipca=prices,
                ipca_excess=round(mine - measured, 4) if mine is not None and measured is not None else None,
                partial=(end == today and _next_month(start) - timedelta(days=1) != today) or cut is not None,
                measured_from=cut,
                coverage_percent=covered.percent if covered else None,
                left_out=covered.left_out if covered else [],
            )
        )

    paid = await _incomes_by_month(session, workspace_id, holding_ids, currency, starts[0], today)
    for item in items:
        item.incomes = paid.get(item.month, Decimal("0"))

    compared = [item for item in items if item.portfolio is not None and item.cdi is not None]
    portfolio_return = _compound([item.portfolio for item in items if item.portfolio is not None])
    # The CDI over the same months the portfolio was measured, so the two compare.
    cdi_return = _compound([item.cdi for item in compared if item.cdi is not None]) if compared else None
    portfolio_on_compared = (
        _compound([item.portfolio for item in compared if item.portfolio is not None]) if compared else None
    )
    pct_of_cdi = (
        round(portfolio_on_compared / cdi_return * 100.0, 1)
        if portfolio_on_compared is not None and cdi_return and cdi_return > 0
        else None
    )
    against_ipca = [
        item for item in items
        if item.portfolio is not None and item.ipca is not None and item.measured_from is None
    ]
    ipca_return = _compound([item.ipca for item in against_ipca if item.ipca is not None]) if against_ipca else None
    portfolio_on_ipca = (
        _compound([item.portfolio for item in against_ipca if item.portfolio is not None]) if against_ipca else None
    )
    real_return = (
        round(((1 + portfolio_on_ipca / 100.0) / (1 + ipca_return / 100.0) - 1) * 100.0, 4)
        if portfolio_on_ipca is not None and ipca_return is not None and ipca_return > -100
        else None
    )
    return PortfolioMonthlyReturnsRead(
        months=months,
        start_date=starts[0],
        end_date=today,
        currency=currency,
        cdi_available=bool(cdi),
        ipca_available=bool(inflation),
        ipca_return=ipca_return,
        real_return=real_return,
        months_above_ipca=sum(1 for item in against_ipca if item.ipca_excess is not None and item.ipca_excess > 0),
        months_compared_ipca=len(against_ipca),
        excluded_count=excluded,
        observed_from=observed_from,
        coverage_percent=min(
            (item.coverage_percent for item in items if item.portfolio is not None and item.coverage_percent is not None),
            default=None,
        ),
        items=items,
        portfolio_return=portfolio_return,
        cdi_return=cdi_return,
        pct_of_cdi=pct_of_cdi,
        months_above_cdi=sum(1 for item in compared if item.excess is not None and item.excess > 0),
        months_compared=len(compared),
        holdings_count=len(holding_ids),
        # The payouts of the months measured: the return counts those alone.
        incomes_total=sum((item.incomes for item in items if item.portfolio is not None), Decimal("0")),
    )


async def _incomes_by_month(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    holding_ids: list[uuid.UUID],
    currency: str,
    start: date,
    end: date,
) -> dict[date, Decimal]:
    """What the holdings paid out each month (ADR 0139), in ``currency``; a
    payout in a currency with no rate on its day is left out."""
    totals: dict[date, Decimal] = defaultdict(Decimal)
    for row in await asset_income_service.list_incomes(
        session, workspace_id, asset_ids=holding_ids, start=start, end=end
    ):
        value, _rate = await convert_or_none(
            session, row.amount, row.currency, currency, row.date, allow_fetch=False
        )
        if value is not None:
            totals[row.date.replace(day=1)] += value
    return {month: value.quantize(Decimal("0.01")) for month, value in totals.items()}
