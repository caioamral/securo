"""Fill in a holding's values for the days before it was added (ADR 0211).

A holding often enters Securo after it was bought: a backdated buy entered
by hand, or a connection whose trades go back further than its daily values.
Until the first stored value, the chart only knows the trade prices, so the
line stays flat and the whole gain lands on the day the holding was added.

On a user's click, those days are filled from a market symbol's daily
closes. **A filled-in value is a price observation**, stored as an
``AssetValue`` with its own source (``MARKET_HISTORY_SOURCE``): its
``price`` is the day's close as quoted, and its ``amount`` is shares held
× that close on the day it was filled in. Wherever a holding is valued from
its ledger, the readers take the price and multiply it by the shares their
own replay holds that day, so later ledger changes flow through with
nothing to rewrite. Where a holding is not valued from its ledger (or no
longer is), every reader ignores filled-in values: the rows stay, to be
removed, but the stored amount is never a fallback. A filled-in
value never changes how the holding's other values are read, and nothing
here edits or deletes a value it did not write.

The rules, the same for a holding added by hand and for one a connection
syncs:

* **The gap** runs from the first purchase to the day before the holding's
  first value of its own (the sync's purchase-date placeholder is not one
  while the holding has trades, as for the readers). Days that already have
  a value, filled in or not, are never written, so an earlier purchase
  entered later opens a new gap in front of the filled-in values.
* **A fill needs a ledger the holding is valued from**: a market-priced
  holding with trades, or a connected one whose trades add up to what its
  provider reports. The shares each day are that ledger's, the same ones the
  readers replay. Without such a ledger Securo does not know how many shares
  were held before the first value, and a fill would only be a guess.
* **Everything the holding knows must agree with the symbol** before
  anything is stored: its currency; within ``TOLERANCE``, its first value's
  price and, where the chart shows that value's amount, its value; the
  trades' prices, together; the prices filled in earlier, day by day; and
  the splits (the source's while shares were held must be in the ledger,
  and the ledger's in the source).
* **A fill applies to the holding as it was when the history was fetched.**
  The market source is asked outside any lock; under the lock, a changed
  gap, ticker or workspace status means the answer no longer fits.
"""

from __future__ import annotations

import bisect
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_FLOOR, Decimal, InvalidOperation
from functools import cache
from typing import Literal, Optional

from fastapi import HTTPException, status
from sqlalchemy import Numeric, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import MoneyOutOfRange, bounded_asset_value
from app.models.asset import ASSET_PRICE_DECIMALS, Asset
from app.models.asset_transaction import AssetTransaction
from app.models.asset_value import AssetValue
from app.providers.market_price import DailyCloses, MarketPriceProvider
from app.providers.tesouro_direto import is_tesouro_symbol
from app.services.asset_service import (
    MARKET_HISTORY_SOURCE,
    SplitRecord,
    reported_values,
    TxRecord,
    _provider_units,
    filled_prices_count,
    _replays_provider_ledger,
    is_historical_seed,
    split_units,
)
from app.services.treasury_bond import net_of_income_tax, treasury_symbol
from app.services.workspace_status_service import SUSPENDED_DETAIL, hold_active

HISTORY_SOURCE = MARKET_HISTORY_SOURCE

# How far the symbol may stray from what the holding already knows.
TOLERANCE = Decimal("0.15")
# A gap this short is a weekend, a holiday or settlement: the trade's own
# price already covers it, and a market has no close to fill it with.
MIN_GAP = timedelta(days=7)
# A close stands for a day up to this long after it (weekends, holidays).
MAX_CLOSE_LAG = timedelta(days=7)
# Two answers about the same instrument agree this closely; two different
# instruments (two share classes of one company) rarely do.
SAME_INSTRUMENT_TOLERANCE = Decimal("0.01")
# A Treasury bond without trades is taken as one purchase, so its official
# price must match closely what was paid per unit (a bond is bought through the
# day, at a price a little off the morning's) and what the bank first reported.
LOT_PRICE_TOLERANCE = Decimal("0.03")
LOT_VALUE_TOLERANCE = Decimal("0.02")
# A bonus issue's shares are credited with their fraction, to the cent.
GRANT_ROUNDING = Decimal("0.01")
# How often a fill fetches again when the holding changed during a fetch.
_FETCH_ATTEMPTS = 2

# Connections report fixed income as balances; it has no market symbol.
_FIXED_INCOME_TYPES = {"COE", "FIXEDINCOME", "FIXED_INCOME", "RENDA_FIXA"}
# Holdings that trade on no market, whatever their quantity says.
_OFF_MARKET_TYPES = {"real_estate", "vehicle", "valuable"}

# Stored like the column keeps it, so the stored amount is the planned one.
_AMOUNT_QUANT = Decimal(1).scaleb(-6)
_PRICE_QUANT = Decimal(1).scaleb(-ASSET_PRICE_DECIMALS)

FillStatus = Literal[
    "filled", "no_gap", "no_data", "currency_mismatch", "mismatch", "split_missing", "adjusted_units",
    "trades_disagree",
]


# --------------------------------------------------------------------------
# Pure part: the gap, the shares, the checks and the values to store
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class StoredPoint:
    """A stored value of the holding."""

    date: date
    amount: Decimal
    price: Optional[Decimal]
    source: str
    # Before the taxes and fees the provider takes off, when it says so.
    gross: Optional[Decimal] = None


class Shares:
    """Shares held at the end of each day, replayed from trades and splits.

    Same replay as the value series (``build_market_value_series``): a
    split lands before that day's trades.
    """

    def __init__(self, trades: Sequence[TxRecord], splits: Sequence[SplitRecord]) -> None:
        splits_on: dict[date, list[tuple[int, int, bool]]] = {}
        for d, old_units, new_units, legacy in splits:
            splits_on.setdefault(d, []).append((old_units, new_units, legacy))
        traded_on: dict[date, Decimal] = {}
        # Shares received at no cost, by day: how a B3 statement's bonus
        # issue is recorded. A buy with no known price is not one.
        self.granted: dict[date, Decimal] = {}
        for d, kind, quantity, price in trades:
            traded_on[d] = traded_on.get(d, Decimal(0)) + (quantity if kind == "buy" else -quantity)
            if kind == "buy" and price is not None and price == 0:
                self.granted[d] = self.granted.get(d, Decimal(0)) + quantity
        self.splits = [(d, Decimal(new) / Decimal(old)) for d, old, new, _ in splits if old]
        self._days: list[date] = []
        self._held: list[Decimal] = []
        held = Decimal(0)
        for d in sorted(set(splits_on) | set(traded_on)):
            for old_units, new_units, legacy in splits_on.get(d, ()):
                held = split_units(held, old_units, new_units, legacy_precision=legacy)
            held += traded_on.get(d, Decimal(0))
            self._days.append(d)
            self._held.append(held)

    @property
    def first_buy(self) -> Optional[date]:
        for d, held in zip(self._days, self._held):
            if held > 0:
                return d
        return None

    def on(self, day: date) -> Decimal:
        index = bisect.bisect_right(self._days, day) - 1
        if index < 0:
            return Decimal(0)
        return max(self._held[index], Decimal(0))


@dataclass(frozen=True)
class Gap:
    """The days to fill, and the first value of the holding's own they lead into."""

    start: date
    end: date  # inclusive: the day before the reference
    reference: StoredPoint
    # The last day of the leading stretch nothing is known about: the day
    # before the first filled-in value from ``start`` on, or ``end``.
    open_until: date


def find_gap(
    *,
    points: Sequence[StoredPoint],
    shares: Shares,
    replayed: bool,
    is_seed: Callable[[StoredPoint, int, int], bool],
) -> Optional[Gap]:
    """The holding's days without a value before its first own value, or None.

    ``points`` are ascending by date. ``replayed`` says the holding is valued
    from its ledger, without which there is nothing to fill. ``is_seed(point,
    index, count)`` says whether the holding's own value at ``index`` of
    ``count`` is the sync's purchase-date placeholder: a cost on the day of
    purchase, never the value a gap leads into.
    """
    if not replayed:
        return None
    own = [p for p in points if p.source != HISTORY_SOURCE]
    if own and is_seed(own[0], 0, len(own)):
        own = own[1:]
    if not own:
        return None
    reference = own[0]
    start = shares.first_buy
    if start is None:
        return None
    # The gap offered is the leading stretch nothing is known about. A hole
    # between filled-in days is often one the source has no closes for (a
    # market closed for a week, a halt), which no fill could ever close; a
    # fill writes every missing day it does have a close for, so filling the
    # leading stretch, or removing and filling again, repairs the others.
    filled = [p.date for p in points if p.source == HISTORY_SOURCE and start <= p.date < reference.date]
    covered_from = min(filled) if filled else reference.date
    if covered_from - start < MIN_GAP:
        return None
    return Gap(
        start=start,
        end=reference.date - timedelta(days=1),
        reference=reference,
        open_until=covered_from - timedelta(days=1),
    )


class _Closes:
    """A history's closes indexed by day: the close that stands for a day is
    its own, or the last one before it within ``MAX_CLOSE_LAG`` with no split
    in between, since a close is quoted in the units of its own day."""

    def __init__(self, history: DailyCloses) -> None:
        self._days = [d for d, _ in history.closes]
        self._prices = [p for _, p in history.closes]
        self._split_days = sorted(d for d, _ in history.splits)

    def on(self, day: date) -> Optional[Decimal]:
        index = bisect.bisect_right(self._days, day) - 1
        if index < 0 or day - self._days[index] > MAX_CLOSE_LAG:
            return None
        quoted = self._days[index]
        if bisect.bisect_right(self._split_days, day) > bisect.bisect_right(self._split_days, quoted):
            return None
        return self._prices[index]


def _agrees(observed: Decimal, expected: Decimal) -> bool:
    return expected > 0 and abs(observed - expected) <= TOLERANCE * expected


class _SplitsDisagree(Exception):
    """The ledger and the source do not know the same splits over the gap."""

    def __init__(self, ledger_lacks: bool, missing: Sequence[tuple[date, Decimal]] = ()) -> None:
        # True when the source reports a split the ledger does not record,
        # which the person can fix by recording it; ``missing`` are those.
        self.ledger_lacks = ledger_lacks
        self.missing = list(missing)


def _grant_for(split_day: date, ratio: Decimal, shares: Shares, granted: Sequence[date]) -> Optional[date]:
    """The day of ``granted`` whose free shares are this split, or None.

    A bonus issue is a split to the market source and shares received at no
    cost to a broker. They are the same event when they are at most
    ``MAX_CLOSE_LAG`` apart and the shares received are what the ratio gives
    on those held before it, less at most the fraction a broker leaves out.
    """
    if ratio <= 1:
        return None
    for day in sorted(granted, key=lambda d: (abs(d - split_day), d)):
        if abs(day - split_day) > MAX_CLOSE_LAG:
            break
        due = shares.on(min(day, split_day) - timedelta(days=1)) * (ratio - 1)
        whole = due.to_integral_value(rounding=ROUND_FLOOR)
        if due > 0 and whole - GRANT_ROUNDING <= shares.granted[day] <= due + GRANT_ROUNDING:
            return day
    return None


def _split_disagreements(gap: Gap, shares: Shares, history: DailyCloses) -> set[date]:
    """The days the ledger and the source split differently.

    A split matches the nearest one of the same ratio on the other side
    within ``MAX_CLOSE_LAG``, each used once: a broker often records it on
    another day than the market's ex-date. Between the two dates the ledger's share
    count and the source's price are in different units, so those days get
    no value. A source split counts only on a day shares were held before
    it: someone who held nothing then had nothing to record, though a ledger
    may still record it. A split no recorded one matches may be recorded as
    the free shares of a bonus issue instead (``_grant_for``). Raises
    ``_SplitsDisagree`` when a split in the range has no match; its match may
    fall just outside the range.
    """
    def same_ratio(a: Decimal, b: Decimal) -> bool:
        # Relative, so a 1-for-25,000 reverse split is still a ratio, and
        # the ratios used in arithmetic stay the source's own.
        return abs(a - b) <= Decimal("0.0001") * max(a, b)

    def within(day: date) -> bool:
        return gap.start < day <= gap.reference.date

    pool = [(d, r) for d, r in history.splits if r > 0]
    required = {
        (d, r) for d, r in pool if within(d) and shares.on(d - timedelta(days=1)) > 0
    }
    required_days = {d for d, _ in required}
    disagreeing: set[date] = set()

    def dispute(one: date, other: date) -> None:
        first, last = sorted((one, other))
        while first < last:
            disagreeing.add(first)
            first += timedelta(days=1)

    for day, r in sorted((d, r) for d, r in shares.splits if r > 0):
        candidates = [s for s in pool if same_ratio(s[1], r) and abs(s[0] - day) <= MAX_CLOSE_LAG]
        match = min(candidates, key=lambda s: (abs(s[0] - day), s[0] not in required_days), default=None)
        if match is None:
            if not within(day):
                continue
            # The ledger splits where the source does not: another instrument.
            raise _SplitsDisagree(ledger_lacks=False)
        pool.remove(match)
        required.discard(match)
        dispute(day, match[0])
    granted = list(shares.granted)
    for source_day, r in sorted(required):
        grant = _grant_for(source_day, r, shares, granted)
        if grant is not None:
            granted.remove(grant)
            required.discard((source_day, r))
            dispute(source_day, grant)
    if required:
        raise _SplitsDisagree(ledger_lacks=True, missing=sorted(required))
    return disagreeing


def _median(values: list[Decimal]) -> Decimal:
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2


@dataclass(frozen=True)
class FillPlan:
    status: FillStatus
    rows: list[tuple[date, Decimal, Decimal]]  # (date, amount, price)
    # With ``trades_disagree``: the day the closes are checked from, before
    # which nothing is filled.
    checked_from: Optional[date] = None


def _first_trusted_trade(ratios: Sequence[Decimal]) -> int:
    """Of trade prices' close ratios in date order, the index of the earliest
    trade the closes can be trusted from, or ``len(ratios)`` when none.

    A source can lower every close before an event it does not report as a
    split (a rights issue sold at a discount), so its closes can be right
    after that day and wrong before it, with nothing in the series to say
    where. The trades show it: a run of them disagreeing, then agreeing.
    From the trusted one on, the trades agree together (their median, since
    a lot bought at a discount is no market price), and it agrees itself,
    since a disagreeing trade with agreeing ones only after it may stand
    before such an event, which falls somewhere between the two.
    """
    for index, ratio in enumerate(ratios):
        if abs(ratio - 1) <= TOLERANCE and abs(_median(list(ratios[index:])) - 1) <= TOLERANCE:
            return index
    return len(ratios)


def _in_ledger_units(
    history: DailyCloses, missing: Sequence[tuple[date, Decimal]], paid: Sequence[tuple[date, Decimal]]
) -> Literal["as_quoted", "unproven"] | DailyCloses:
    """``history`` in the units of a ledger that lacks the splits ``missing``.

    A ledger can be kept in today's units: every trade before a split entered
    with the shares and the price it has since. A B3 statement's import writes
    it so, and the closes divided by those splits are then the price of one of
    its shares. The prices paid tell it: they agree with the divided closes
    and, for each split, those paid before it do not agree without it. A ratio
    too small to tell the two apart proves nothing (``unproven``), nor does a
    split no priced trade precedes. ``as_quoted`` when they do not agree with
    the divided closes: the ledger just lacks the split.
    """
    closes = _Closes(history)

    def agree(before: date, splits: Sequence[tuple[date, Decimal]]) -> Optional[bool]:
        ratios: list[Decimal] = []
        for day, price in paid:
            if day >= before:
                continue
            close = closes.on(day)
            if close is None:
                return None
            ratios.append(close / _later_split_factor(splits, day) / price)
        return abs(_median(ratios) - 1) <= TOLERANCE if ratios else None

    if not agree(max(d for d, _ in missing), missing):
        return "as_quoted"
    for split in missing:
        others = [s for s in missing if s != split]
        if agree(split[0], missing) is not True or agree(split[0], others) is not False:
            return "unproven"
    return DailyCloses(
        history.currency,
        [(d, close / _later_split_factor(missing, d)) for d, close in history.closes],
        [s for s in history.splits if s not in missing],
    )


def plan_fill(
    gap: Gap,
    history: Optional[DailyCloses],
    currency: str,
    shares: Shares,
    trades: Sequence[TxRecord],
    occupied: set[date],
    *,
    reference_value_is_read: bool,
    filled: Sequence[tuple[date, Decimal]] = (),
) -> FillPlan:
    """The values to store for ``gap`` from ``history``, or why there are none.

    ``history`` must reach from ``MAX_CLOSE_LAG`` before the gap to the
    reference date. Every report the holding has about the range is checked
    against it: the splits, the reference (its price, and shares × close
    against its amount where ``reference_value_is_read``: a connected holding,
    whose chart shows the provider's amount), the trades' prices, and the
    prices ``filled`` in earlier. Trade prices speak for the instrument
    together, in date order (``_first_trusted_trade``, ADR 0214): when only the later
    ones agree, the closes are trusted from the first of those, and the
    answer is ``trades_disagree`` with that day, whatever was stored before
    it. Earlier fills are the same instrument's
    data, so they must agree day by day. Evidence the source cannot check
    makes the answer ``no_data``. Days whose units are in dispute (between a
    split's two dates) are neither written nor used as evidence. A ledger
    kept in today's units is checked and filled with the closes in its own
    units (``_in_ledger_units``). A day in ``occupied`` is left as it is.
    """
    if history is None or not history.closes:
        return FillPlan("no_data", [])
    if history.currency.upper() != (currency or "").upper():
        return FillPlan("currency_mismatch", [])
    closes = _Closes(history)
    held = shares.on

    def ratios(observed: Sequence[tuple[date, Decimal]]) -> Optional[list[Decimal]]:
        """Close ÷ observed price per day, or None when a day has no close."""
        out: list[Decimal] = []
        for day, price in observed:
            close = closes.on(day)
            if close is None:
                return None
            out.append(close / price)
        return out

    # What was paid per share on the days in the range. A price is evidence
    # only when it is one (a grant at 0 is not).
    paid = [
        (day, price) for day, _, _, price in trades
        if price is not None and price > 0 and gap.start <= day <= gap.end
    ]

    # Splits first: a disagreement there throws every other check off, and
    # it is what the person can fix, so it gets the answer that says how.
    try:
        disputed = _split_disagreements(gap, shares, history)
    except _SplitsDisagree as disagreement:
        if not disagreement.ledger_lacks:
            return FillPlan("mismatch", [])
        restated = _in_ledger_units(history, disagreement.missing, paid)
        if restated == "as_quoted":
            return FillPlan("split_missing", [])
        if not isinstance(restated, DailyCloses):
            return FillPlan("adjusted_units", [])
        history = restated
        closes = _Closes(history)
        disputed = _split_disagreements(gap, shares, history)
    paid = [(day, price) for day, price in paid if day not in disputed]

    reference = gap.reference
    reference_close = closes.on(reference.date)
    if reference_close is None or reference.date in disputed:
        # The reference's units are in dispute when it falls between a
        # split's two dates: it can confirm nothing.
        return FillPlan("no_data", [])
    if reference.price is not None and not _agrees(reference_close, reference.price):
        return FillPlan("mismatch", [])
    if (reference_value_is_read or reference.price is None) and not _agrees(
        held(reference.date) * reference_close, reference.amount
    ):
        return FillPlan("mismatch", [])

    paid.sort(key=lambda trade: trade[0])
    paid_ratios = ratios(paid)
    if paid_ratios is None:
        # The source cannot confirm what was paid: nothing it says is checked.
        return FillPlan("no_data", [])
    first_trusted = _first_trusted_trade(paid_ratios)
    # None: the closes are trusted over the whole gap. Otherwise the day of
    # the first trade they are trusted from, or the reference's when no trade
    # before it agrees, and nothing is filled before it.
    checked_from: Optional[date] = None
    if first_trusted:
        checked_from = paid[first_trusted][0] if first_trusted < len(paid) else reference.date

    # Earlier fills are the same instrument's data: every one in the range
    # must have its close here, and agree with it.
    earlier = [
        (day, price) for day, price in filled
        if price > 0 and gap.start - MAX_CLOSE_LAG <= day < reference.date and day not in disputed
    ]
    earlier_ratios = ratios(earlier)
    if earlier_ratios is None:
        return FillPlan("no_data", [])
    if any(abs(r - 1) > SAME_INSTRUMENT_TOLERANCE for r in earlier_ratios):
        return FillPlan("mismatch", [])

    rows: list[tuple[date, Decimal, Decimal]] = []
    for day, close in history.closes:
        if day < (checked_from or gap.start) or day > gap.end or day in occupied or day in disputed:
            continue
        shares_held = held(day)
        if shares_held <= 0:
            continue
        row = _column_row(shares_held, close)
        if row is not None:
            rows.append((day, *row))
    if checked_from is not None:
        return FillPlan("trades_disagree", rows, checked_from)
    if not rows:
        return FillPlan("no_data", [])
    return FillPlan("filled", rows)


def _later_split_factor(splits: Sequence[tuple[date, Decimal]], day: date) -> Decimal:
    """How a price quoted on ``day`` is divided by ``splits`` after it."""
    factor = Decimal(1)
    for split_day, ratio in splits:
        if split_day > day:
            factor *= ratio
    return factor


# --------------------------------------------------------------------------
# Database part
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class HoldingGap:
    asset_id: uuid.UUID
    name: str
    currency: str
    start: date
    end: date
    # The symbol to search for: the holding's own ticker, else what the
    # provider calls it (a code, an ISIN), else its name.
    query: str
    # The holding's own market symbol, when it has one.
    symbol: Optional[str]
    has_filled_values: bool
    # The symbol is a Treasury bond, priced by the Treasury's own file.
    official: bool = False


@dataclass(frozen=True)
class FillResult:
    status: FillStatus
    filled: int
    # With ``trades_disagree``: nothing before this day is filled.
    checked_from: Optional[date] = None


def _is_fixed_income(asset: Asset) -> bool:
    metadata = asset.external_metadata or {}
    raw_type = metadata.get("type") or metadata.get("investment_type") or ""
    return str(raw_type).strip().upper().replace("-", "_").replace(" ", "_") in _FIXED_INCOME_TYPES


def _may_have_history(asset: Asset, provider: MarketPriceProvider) -> bool:
    """Whether a market symbol could price this holding at all.

    A holding with nothing to count shares by (a house) has no gap anyway.
    """
    if asset.is_archived or asset.type in _OFF_MARKET_TYPES:
        return False
    symbol = treasury_symbol(asset)
    if symbol is not None:
        return provider.has_daily_closes(symbol)
    if asset.source != "manual" and _is_fixed_income(asset):
        return False
    if asset.valuation_method == "market_price":
        # Its own ticker is its price source; one with no history has
        # nothing to fill from.
        return bool(asset.ticker) and provider.has_daily_closes(asset.ticker or "")
    # A connected holding: whether its trades value it is decided with them.
    return _replays_provider_ledger(asset)


def _own_symbol(asset: Asset) -> Optional[str]:
    """The symbol the holding is filled from whatever the person picks: its
    ticker while that prices it, or the Treasury's for a synced bond."""
    if asset.valuation_method == "market_price":
        return asset.ticker or None
    return treasury_symbol(asset)


def _single_purchase(asset: Asset, ledger: Ledger) -> Optional[TxRecord]:
    """The one purchase a Treasury bond sent without trades is taken as.

    The bank gives the units, the date and the total paid. Whether they are
    one purchase is checked against the official price (``_lot_agrees``)."""
    if ledger[0] or ledger[1] or treasury_symbol(asset) is None:
        return None
    if not asset.units or not asset.purchase_date or not asset.purchase_price:
        return None
    units, paid = Decimal(str(asset.units)), Decimal(str(asset.purchase_price))
    if units <= 0 or paid <= 0:
        return None
    return asset.purchase_date, "buy", units, paid / units


def _lot_agrees(lot: TxRecord, reference: StoredPoint, history: Optional[DailyCloses]) -> Optional[bool]:
    """Whether the official prices confirm the purchase and the bank's first
    value. None when the file has no price near one of the two days."""
    if history is None:
        return None
    day, _, units, paid = lot
    closes = _Closes(history)
    bought_at, reported_at = closes.on(day), closes.on(reference.date)
    if paid is None or bought_at is None or reported_at is None:
        return None
    value = reference.gross if reference.gross is not None else reference.amount
    return (
        abs(paid - bought_at) <= LOT_PRICE_TOLERANCE * bought_at
        and abs(value - units * reported_at) <= LOT_VALUE_TOLERANCE * units * reported_at
    )


def _search_query(asset: Asset) -> str:
    metadata = asset.external_metadata or {}
    for candidate in (asset.ticker, metadata.get("code"), asset.isin, asset.name):
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return asset.name


Ledger = tuple[list[TxRecord], list[SplitRecord]]
# Every trade as (kind, quantity, source): what tells whether a connected
# holding's provider trades add up to what it reports.
ProviderRows = list[tuple[str, object, Optional[str]]]


async def _load(
    session: AsyncSession, assets: list[Asset], *, gaps_only: bool = False
) -> tuple[dict[uuid.UUID, list[StoredPoint]], dict[uuid.UUID, Ledger], dict[uuid.UUID, ProviderRows]]:
    """The holdings' values and the trades they are replayed from.

    ``gaps_only`` loads what finding the gap needs and no more: the first two
    reported values of each holding (enough to tell the sync's placeholder)
    and the days of its filled-in ones, instead of years of daily values.
    """
    ids = [a.id for a in assets]
    points: dict[uuid.UUID, list[StoredPoint]] = {i: [] for i in ids}
    ledgers: dict[uuid.UUID, Ledger] = {i: ([], []) for i in ids}
    provider_rows: dict[uuid.UUID, ProviderRows] = {i: [] for i in ids}
    if not ids:
        return points, ledgers, provider_rows
    if gaps_only:
        ranked = (
            select(
                AssetValue.asset_id, AssetValue.date, AssetValue.amount, AssetValue.price, AssetValue.source,
                func.row_number()
                .over(partition_by=AssetValue.asset_id, order_by=(AssetValue.date, AssetValue.id))
                .label("rank"),
            )
            .where(AssetValue.asset_id.in_(ids), reported_values())
            .subquery()
        )
        reported = await session.execute(
            select(ranked.c.asset_id, ranked.c.date, ranked.c.amount, ranked.c.price, ranked.c.source)
            .where(ranked.c.rank <= 2)
        )
        filled = await session.execute(
            select(AssetValue.asset_id, AssetValue.date).where(
                AssetValue.asset_id.in_(ids), AssetValue.source == HISTORY_SOURCE
            )
        )
        value_rows = [*reported.all(), *[(aid, d, Decimal(0), None, HISTORY_SOURCE) for aid, d in filled.all()]]
        value_rows.sort(key=lambda row: (row[1]))
    else:
        value_rows = (
            await session.execute(
                select(
                    AssetValue.asset_id, AssetValue.date, AssetValue.amount, AssetValue.price, AssetValue.source,
                    AssetValue.gross_amount,
                )
                .where(AssetValue.asset_id.in_(ids))
                .order_by(AssetValue.asset_id, AssetValue.date, AssetValue.id)
            )
        ).all()
    for aid, d, amount, price, source, *rest in value_rows:
        gross = rest[0] if rest else None
        points[aid].append(
            StoredPoint(
                d, Decimal(str(amount)), Decimal(str(price)) if price is not None else None, source,
                Decimal(str(gross)) if gross is not None else None,
            )
        )
    by_id = {a.id: a for a in assets}
    trade_rows = await session.execute(
        select(
            AssetTransaction.asset_id, AssetTransaction.date, AssetTransaction.kind,
            AssetTransaction.quantity, AssetTransaction.price, AssetTransaction.old_units,
            AssetTransaction.new_units, AssetTransaction.legacy_quantity_precision, AssetTransaction.source,
        )
        .where(AssetTransaction.asset_id.in_(ids))
        .order_by(AssetTransaction.date, AssetTransaction.created_at, AssetTransaction.id)
    )
    for aid, d, kind, qty, price, old_units, new_units, legacy, source in trade_rows.all():
        owner = by_id[aid]
        provider_rows[aid].append((kind, qty, source))
        # The same trades the holding's value is replayed from: a synced
        # holding's own provider's, every one for the rest.
        if _replays_provider_ledger(owner) and source != owner.source:
            continue
        trades, splits = ledgers[aid]
        if kind == "split":
            splits.append((d, old_units, new_units, bool(legacy)))
        elif kind in ("buy", "sell"):
            trades.append((d, kind, Decimal(str(qty)), Decimal(str(price)) if price is not None else None))
    return points, ledgers, provider_rows


def _gap_for(
    asset: Asset, points: list[StoredPoint], ledger: Ledger, rows: ProviderRows
) -> tuple[Optional[Gap], Shares]:
    trades, splits = ledger
    lot = _single_purchase(asset, ledger)
    shares = Shares([lot] if lot else trades, splits)

    def is_seed(point: StoredPoint, index: int, count: int) -> bool:
        return is_historical_seed(asset, point.date, index == 0, index < count - 1)

    # Valued from its ledger now: the one rule every reader asks too.
    replayed = filled_prices_count(
        asset,
        _provider_units(asset, rows),
        [*((d, kind, qty, None, None, False) for d, kind, qty, _ in trades),
         *((d, "split", None, old, new, legacy) for d, old, new, legacy in splits)],
    )
    gap = find_gap(points=points, shares=shares, replayed=replayed, is_seed=is_seed)
    return gap, shares


async def list_gaps(
    session: AsyncSession, workspace_id: uuid.UUID, provider: MarketPriceProvider
) -> list[HoldingGap]:
    """Every holding of the workspace with days to fill, oldest gap first."""
    assets = list(
        (
            await session.execute(
                select(Asset).where(Asset.workspace_id == workspace_id, Asset.is_archived.is_(False))
            )
        ).scalars()
    )
    assets = [a for a in assets if _may_have_history(a, provider)]
    points, ledgers, rows = await _load(session, assets, gaps_only=True)
    out: list[HoldingGap] = []
    for asset in assets:
        gap, _ = _gap_for(asset, points[asset.id], ledgers[asset.id], rows[asset.id])
        if gap is None:
            continue
        out.append(
            HoldingGap(
                asset_id=asset.id,
                name=asset.display_label,
                currency=asset.currency,
                start=gap.start,
                end=gap.open_until,
                query=_search_query(asset),
                symbol=(symbol := _own_symbol(asset)),
                official=is_tesouro_symbol(symbol),
                has_filled_values=any(p.source == HISTORY_SOURCE for p in points[asset.id]),
            )
        )
    out.sort(key=lambda g: (g.start, g.name))
    return out


async def filled_asset_ids(session: AsyncSession, workspace_id: uuid.UUID) -> list[uuid.UUID]:
    """Holdings of the workspace that have filled-in values."""
    rows = await session.execute(
        select(AssetValue.asset_id)
        .join(Asset, Asset.id == AssetValue.asset_id)
        .where(Asset.workspace_id == workspace_id, AssetValue.source == HISTORY_SOURCE)
        .distinct()
    )
    return list(rows.scalars())


async def _get_asset(session: AsyncSession, workspace_id: uuid.UUID, asset_id: uuid.UUID) -> Optional[Asset]:
    query = select(Asset).where(Asset.id == asset_id, Asset.workspace_id == workspace_id)
    return (await session.execute(query)).scalar_one_or_none()


async def _lock_for_write(session: AsyncSession, workspace_id: uuid.UUID, asset_id: uuid.UUID) -> Optional[Asset]:
    """The holding, locked, in a workspace held active until the commit.

    Every write here goes through this: the workspace may have been
    suspended while the request waited (ADR 0052). Raises 403 then.
    """
    if workspace_id not in await hold_active(session, [workspace_id]):
        await session.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=SUSPENDED_DETAIL)
    query = (
        select(Asset)
        .where(Asset.id == asset_id, Asset.workspace_id == workspace_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    asset = (await session.execute(query)).scalar_one_or_none()
    if asset is None:
        await session.commit()
    return asset


def _fingerprint(asset: Asset, gap: Gap, provider: MarketPriceProvider) -> tuple:
    """Everything the fetched history and its checks depend on: the gap, the
    price source and whether the holding can be filled at all."""
    return (
        gap.start, gap.reference.date, asset.valuation_method, _own_symbol(asset) or asset.ticker, asset.currency,
        _may_have_history(asset, provider),
    )


async def fill_from_symbol(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    asset_id: uuid.UUID,
    symbol: str,
    provider: MarketPriceProvider,
) -> Optional[FillResult]:
    """Store ``symbol``'s closes for the holding's gap. None for an unknown holding.

    A market-priced holding is filled from its own ticker, whatever
    ``symbol`` says: the ticker is its price source. A synced Treasury bond is
    filled from its official price the same way. The market source is
    asked outside any lock, so a slow or throttled answer never holds up a
    sync. Under the lock the holding is read again: if what the history was
    asked for changed meanwhile, it is fetched again.
    Raises ``MarketPriceRateLimitedError`` when the source refuses, and 403
    when the workspace was suspended during the fetch (ADR 0052).
    """
    for _ in range(_FETCH_ATTEMPTS):
        asset = await _get_asset(session, workspace_id, asset_id)
        if asset is None:
            return None
        if not _may_have_history(asset, provider):
            return FillResult("no_gap", 0)
        points, ledgers, rows = await _load(session, [asset])
        gap, _ = _gap_for(asset, points[asset.id], ledgers[asset.id], rows[asset.id])
        if gap is None:
            return FillResult("no_gap", 0)
        asked = _fingerprint(asset, gap, provider)
        # End the read (nothing is pending) so no transaction stays open
        # across the call; a commit, unlike a rollback, leaves loaded objects usable.
        await session.commit()
        source_symbol = _own_symbol(asset) or symbol
        # From a little before the gap, so a purchase on a weekend or a holiday
        # has the close before it to be checked against.
        history = await provider.get_daily_closes(source_symbol, gap.start - MAX_CLOSE_LAG, gap.reference.date)

        asset = await _lock_for_write(session, workspace_id, asset_id)
        if asset is None:
            return None
        points, ledgers, rows = await _load(session, [asset])
        gap, shares = _gap_for(asset, points[asset.id], ledgers[asset.id], rows[asset.id])
        if gap is None:
            await session.commit()
            return FillResult("no_gap", 0)
        if _fingerprint(asset, gap, provider) == asked:
            return await _store(session, asset, gap, shares, ledgers[asset.id], points[asset.id], history)
        await session.commit()  # releases the lock before fetching again
    return FillResult("no_data", 0)


def _column_row(shares: Decimal, close: Decimal) -> Optional[tuple[Decimal, Decimal]]:
    """A day's (amount, price) as ``asset_values`` holds them, or None when
    its columns cannot: a close that is not finite, too large for the price
    column or so small it would round to nothing, or a value past the amount
    column. Closes come from outside, so any of these can arrive, and only
    that day is left out."""
    if not close.is_finite():
        return None
    try:
        price = close.quantize(_PRICE_QUANT)
        if not 0 < price <= _price_ceiling():
            return None
        return bounded_asset_value(shares * price).quantize(_AMOUNT_QUANT), price
    except (InvalidOperation, MoneyOutOfRange):
        return None


@cache
def _price_ceiling() -> Decimal:
    """The largest close ``asset_values.price`` holds, read from its column."""
    column = AssetValue.__table__.c.price.type
    if not isinstance(column, Numeric) or column.precision is None or column.scale is None:
        raise TypeError("asset_values.price must be Numeric with a fixed precision and scale")
    return Decimal(10) ** (column.precision - column.scale) - Decimal(1).scaleb(-column.scale)


async def _store(
    session: AsyncSession,
    asset: Asset,
    gap: Gap,
    shares: Shares,
    ledger: Ledger,
    points: list[StoredPoint],
    history: Optional[DailyCloses],
) -> FillResult:
    occupied = {p.date for p in points}
    trades = ledger[0]
    lot = _single_purchase(asset, ledger)
    taxed = gap.reference.gross is not None and gap.reference.gross > gap.reference.amount
    if lot is not None:
        agrees = _lot_agrees(lot, gap.reference, history)
        if not agrees:
            await session.commit()
            return FillResult("no_data" if agrees is None else "mismatch", 0)
        trades = [lot]
        if gap.reference.gross is not None:
            # The official price is before taxes: it is set against the same.
            gap = replace(gap, reference=replace(gap.reference, amount=gap.reference.gross))
    plan = plan_fill(
        gap, history, asset.currency, shares, trades, occupied,
        filled=[(p.date, p.price) for p in points if p.source == HISTORY_SOURCE and p.price is not None],
        # A connected holding's chart shows its provider's amount on that day.
        reference_value_is_read=asset.valuation_method != "market_price",
    )
    stored = 0
    # Every row of the plan fits its columns (_column_row).
    for day, amount, price in plan.rows if plan.status in ("filled", "trades_disagree") else []:
        # A market value is before any tax or fee: it is its own gross value.
        gross = amount
        if lot is not None and taxed:
            # The bank reports this bond net of income tax, so its earlier
            # days are too: else the first reported day would show a drop.
            amount = net_of_income_tax(gross, lot[2] * (lot[3] or Decimal(0)), lot[0], day).quantize(_AMOUNT_QUANT)
        session.add(
            AssetValue(
                asset_id=asset.id,
                workspace_id=asset.workspace_id,
                amount=amount,
                gross_amount=gross,
                price=price,
                date=day,
                source=HISTORY_SOURCE,
            )
        )
        stored += 1
    await session.commit()
    if plan.status == "trades_disagree":
        return FillResult(plan.status, stored, plan.checked_from)
    if plan.status != "filled":
        return FillResult(plan.status, 0)
    return FillResult("filled", stored) if stored else FillResult("no_data", 0)


async def remove_filled(session: AsyncSession, workspace_id: uuid.UUID, asset_id: uuid.UUID) -> Optional[int]:
    """Delete the holding's filled-in values. None for an unknown holding.
    Raises 403 when the workspace was suspended meanwhile (ADR 0052)."""
    asset = await _lock_for_write(session, workspace_id, asset_id)
    if asset is None:
        return None
    result = await session.execute(
        delete(AssetValue).where(AssetValue.asset_id == asset.id, AssetValue.source == HISTORY_SOURCE)
    )
    await session.commit()
    return int(getattr(result, "rowcount", 0) or 0)
