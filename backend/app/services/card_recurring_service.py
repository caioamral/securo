"""Recurring charges on credit cards: subscriptions and habits.

A card statement names a company on every line, but the same company is
printed many ways ("NETFLIX.COM", "NETFLIX ENTRETENIMENTO", "EBN*SPOTIFY")
and one name can carry two plans ("Apple.Com/Bill" at 19.90 and at 59.90).
So card charges are grouped by brand (the first significant word once the
card network's noise is gone), then split by amount band:

- a band billed about once a month at a stable amount is a subscription;
- a brand billed once a month whose amount left one band is one
  subscription: at its current price when the price moved, at its average
  when the amount varies bill to bill (a supplier's bill);
- what is left of a brand, seen in at least ``HABIT_MIN_MONTHS`` of the
  window, is a habit (rides, fuel, coffee), summed per brand.

Installments end on their own and are left out. Checking accounts are not
read: there most debits are one-off Pix and bills already repeat one exact
name, which ``recurring_detector_service`` handles.
"""

import re
from difflib import SequenceMatcher
import statistics
import uuid
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
from collections.abc import Sequence
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.view_cache import shared_result
from app.core.config import get_settings
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.workspace import Workspace
from app.schemas.forecast import (
    CardRecurringCategoryTotal,
    CardRecurringItem,
    CardRecurringMerged,
    CardRecurringKindEnum,
    CardRecurringMaturityEnum,
    CardRecurringMonth,
    CardRecurringPurchase,
    CardRecurringResponse,
)
from app.services._query_filters import without_payload
from app.services import (
    card_recurring_hidden_service,
    card_recurring_merge_service,
    category_line_service,
    display_name_service,
)
from app.services.recurring_detector_service import amount_bands, amount_in_currency, pnl_transaction_amounts

LOOKBACK_DAYS = 365
SUBSCRIPTION_MIN_CHARGES = 3
SUBSCRIPTION_GAP_DAYS = (25, 35)  # days between two monthly charges
SUBSCRIPTION_MONTHLY_GAP_SHARE = 2 / 3  # of the gaps; the rest may be a skipped month
SUBSCRIPTION_MIN_GAP_DAYS = 20  # two charges closer than this are not one a month
SUBSCRIPTION_MAX_PER_MONTH = 1.2
SUBSCRIPTION_MAX_AMOUNT_CV = 0.15  # coefficient of variation of the amounts
HABIT_ONLY_ABOVE_PER_MONTH = 3.0  # a brand charged this often is a habit, whatever the bands
HABIT_MIN_MONTHS = 6  # months to tell a habit from the shape of a brand's plans
STEPPED_PLAN_MIN_MONTHS = 4  # a monthly brand whose price only stepped (29, 65, 38) is a plan from here
HABIT_EMERGING_MONTHS = 2  # a brand bought in this many months already shows, as an emerging habit
HABIT_CONFIRMED_MONTHS = 3  # from here the habit is confirmed
HABIT_CONFIRMED_WITHIN = 6  # ...when that many months fall inside a stretch of this many calendar months
HABIT_YOUNG_DAYS = 183  # a habit first seen less than this ago shows its monthly average, not a year
# Platforms sell for many sellers: the platform is the brand, and each purchase keeps its own category.
PLATFORM_NAMES = {
    "mercadolivre": "Mercado Livre",
    "shopee": "Shopee",
    "ifood": "iFood",
    "hotmart": "Hotmart",
    "hubla": "Hubla",
    "nuvemshop": "Nuvemshop",
}
PLATFORM_BRANDS = set(PLATFORM_NAMES)
SIMILAR_BRANDS_RATIO = 0.85  # two brands this alike are one written two ways
SIMILAR_BRANDS_MIN_LENGTH = 5
ACTIVE_WITHIN_DAYS = 45  # a subscription charged monthly stopped when nothing came in this long
HABIT_ACTIVE_WITHIN_DAYS = 60  # a habit comes back less often, so it waits longer to count as stopped
PRICE_RISE_WITHIN_DAYS = 90  # a rise older than this is no longer news
PRICE_RISE_MIN_SHARE = Decimal("0.01")  # cents of rounding are not a new price

# Card networks and payment facilitators print their own code before the
# merchant: "EBN*SPOTIFY", "DL *UBER", "MP*MELIMAIS", "PG *TRADEMAP".
_ACQUIRER_PREFIX = re.compile(
    r"^\s*(ebn|dl|mp|pg|pag|pp|paypal|ec|weq|sumup|stone|cielo|pagseguro|mercpago|iz|ton|hna|gpay|asaasip|asaas|asa|jim(?:\.com(?:\.br)?)?|cappta|zig|s2p|picpay|paygo|infpay)\s*\*+\s*",
    re.IGNORECASE,
)
# A platform's own code before the "*": HTM*COURSE is Hotmart, NUV*SHOP is
# Nuvemshop, and a bare MERCADO*SELLER is Mercado Livre (MERCADO GUANABARA, with
# no "*", is a market).
_PLATFORM_ALIAS = re.compile(r"^\s*(htm|nuv|mercado)\s*\*", re.IGNORECASE)
_PLATFORM_ALIAS_BRANDS = {"htm": "hotmart", "nuv": "nuvemshop", "mercado": "mercadolivre"}
# Delivery apps print their code before each restaurant: every "IFD*" order is iFood.
_DELIVERY_PREFIX = re.compile(r"^\s*ifd\s*\*", re.IGNORECASE)
_IFOOD_CLUB = re.compile(r"^\s*ifd\s*\*\s*ifood\s*club", re.IGNORECASE)
_INSTALLMENT_MARK = re.compile(r"\b(parc(?:ela)?\.?\s*)?(\d{1,2})/(\d{1,2})\b", re.IGNORECASE)


def installment_from_text(text: str, charged_on: date) -> Optional[tuple[int, int]]:
    """(number, total) of the first installment mark in a card line, or None.

    "03/06" is installment 3 of 6. "28/01" (no installment 28 of 1) and the
    charge's own day/month are dates, unless labelled: "PARCELA 01/03".

    ponytail: any other date on the line (05/12 on a charge of 07/12) still
    reads as an installment; bank installment metadata is checked first.
    """
    own_date = (charged_on.day, charged_on.month)
    for label, n, total in _INSTALLMENT_MARK.findall(text):
        if 1 <= int(n) <= int(total) and int(total) >= 2 and (label or (int(n), int(total)) != own_date):
            return int(n), int(total)
    return None


def _has_installment_mark(text: str, charged_on: date) -> bool:
    return installment_from_text(text, charged_on) is not None


_NOISE = re.compile(
    r"(\b\d{1,2}/\d{1,2}\b|\b\d{4,}\b|\.?com(\.?br)?/?bill\b|\.com(\.br)?\b|/bill\b|\bltda\b|\bs\.?a\.?(?=\s|$)|\bbr\b|\bbrasil\b)",
    re.IGNORECASE,
)
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")
_STOP_WORDS = {"de", "da", "do", "dos", "das", "e", "the", "loja", "com", "comercio", "casa"}
# Kinds of shop, not shops: "CONVENIENCIA DO LUIZ" and "CONVENIENCIA MAIOLIN"
# are two places, so the next word goes with it.
# A saint's name opens many shop names and city names ("SAO FRANCISCO PADARIA",
# "... SAO FRANCISCO BRA"): alone it is not a seller, so the next word goes with it.
_PLACE_WORDS = {"sao", "santa", "santo", "san"}
_GENERIC_WORDS = {
    "acougue",
    "bar",
    "carnes",
    "conveniencia",
    "drogaria",
    "farmacia",
    "grupo",
    "lanchonete",
    "mercado",
    "padaria",
    "panificadora",
    "posto",
    "restaurante",
    "supermercado",
}

def _line_words(description: str) -> tuple[list[str], list[str]]:
    """The words of a card line, and the significant ones among them."""
    text = _ACQUIRER_PREFIX.sub("", description.strip())
    # A seller code repeated after the "*" adds nothing: MERCADO*MERCADOLIVRE.
    before, star, after = text.partition("*")
    if star and before.split() and after.strip().lower().startswith(before.split()[0].lower()):
        text = after
    text = _CAMEL.sub(" ", text)  # "UberRides" -> "Uber Rides"
    text = _NOISE.sub(" ", text).lower()
    words = [w for w in re.split(r"[\W_]+", text) if w]
    return words, [w for w in words if len(w) >= 3 and w not in _STOP_WORDS]


def brand_key(description: str) -> str:
    """The first significant word of a card line, lowercased."""
    if _DELIVERY_PREFIX.match(description):
        # The club's fee is a subscription among the orders, not another order.
        return "ifood club" if _IFOOD_CLUB.match(description) else "ifood"
    alias = _PLATFORM_ALIAS.match(description)
    if alias:
        return _PLATFORM_ALIAS_BRANDS[alias.group(1).lower()]
    words, significant = _line_words(description)
    if significant:
        if significant[0] == "google":
            # Google bills many separate products under one name (YouTube Premium,
            # Google One, Minimalist Phone): one brand would add them up as one habit.
            product = next((w for w in significant[1:] if w != "google"), None)
            if product:
                # Google One prints a plan code instead of its name on some bills.
                return "google one" if product == "one" or product.startswith("g1sk") else f"google {product}"
        if significant[0] in _PLACE_WORDS and words[0] != significant[0] and len(words[0]) >= 2:
            # "KA BRASIL II SAO FRANCISCO BRA": the seller is the short word
            # before the city, not the city.
            return words[0]
        if (significant[0] in _GENERIC_WORDS or significant[0] in _PLACE_WORDS) and len(significant) > 1:
            return f"{significant[0]} {significant[1]}"
        return significant[0]
    return words[0] if words else description.strip().lower()


def _brand_of(tx: Transaction) -> str:
    """The brand a card line belongs to.

    The payee names who was paid, and wins when someone renamed it ("Academia"
    for SMARTFIT). A payee that is only the company's legal name ("GOOGLE
    BRASIL INTERNET LTDA.", on every Google product) starts with the same word
    as the bank's line, which carries the product: the line wins, or YouTube
    Premium, Google One and the rest would all be one brand.
    """
    line = tx.description or ""
    if tx.payee and line:
        from_payee, from_line = brand_key(tx.payee), brand_key(line)
        if from_payee.split()[0] == from_line.split()[0]:
            return from_line
        return from_payee
    return brand_key(tx.payee or line)


def _months(rows: list[tuple[Transaction, Decimal]]) -> int:
    return len({(tx.date.year, tx.date.month) for tx, _ in rows})


def _most_months_within(rows: list[tuple[Transaction, Decimal]], span: int) -> int:
    """The most distinct months with a purchase inside any ``span`` consecutive
    calendar months. Three purchases spread over a year (Jan, Mar, Nov) are
    shopping, not a habit: a habit comes back close together."""
    indexes = sorted({tx.date.year * 12 + tx.date.month for tx, _ in rows})
    return max(
        (sum(1 for m in indexes if start <= m < start + span) for start in indexes), default=0
    )


def _habit_maturity(rows: list[tuple[Transaction, Decimal]]) -> Optional[CardRecurringMaturityEnum]:
    """None when the brand is no habit: it needs two back-to-back months to
    emerge, and HABIT_CONFIRMED_MONTHS inside HABIT_CONFIRMED_WITHIN to be confirmed."""
    if _most_months_within(rows, HABIT_CONFIRMED_WITHIN) >= HABIT_CONFIRMED_MONTHS:
        return CardRecurringMaturityEnum.CONFIRMED
    if _most_months_within(rows, 2) >= HABIT_EMERGING_MONTHS:
        return CardRecurringMaturityEnum.EMERGING
    return None


def _sellers(rows: list[tuple[Transaction, Decimal]]) -> set[str]:
    """Who sold, after the "*" of marketplace lines: MERCADOLIVRE*ACME TOOLS -> acme tools.

    An acquirer code before the "*" (EBN*NETFLIX.COM) names no marketplace,
    so those lines carry no seller. Legal suffixes are dropped: ACME TOOLS LTDA
    is ACME TOOLS. A line a statement file prints cut short ("AZOS SEGU") is
    the seller the bank's sync prints in full ("AZOS SEGU RECIFE BRA"): a name
    that is the start of another, word by word, is that seller.
    """
    names = {
        " ".join(re.split(r"[\W_]+", _NOISE.sub(" ", name.split("*", 1)[1]).lower())).strip()
        for tx, _ in rows
        if "*" in (name := tx.payee or tx.description or "") and not _ACQUIRER_PREFIX.match(name)
    } - {""}
    return {
        name
        for name in names
        if not any(other != name and other.startswith(name + " ") for other in names)
    }


# A month in which a card shows under a quarter of its usual charges is a hole
# in what the bank sent, not a month nothing was billed.
THIN_MONTH_SHARE = 0.25


def thin_months(counts: dict[tuple[uuid.UUID, int, int], int]) -> frozenset:
    """The (account, year, month) holes in a card's history.

    Only months between a card's first and last month count, and the month
    in progress never does: a young card or a month just begun is not a hole.
    """
    by_account: dict[uuid.UUID, dict[tuple[int, int], int]] = defaultdict(dict)
    for (account_id, year, month), n in counts.items():
        by_account[account_id][(year, month)] = n
    thin: set[tuple[uuid.UUID, int, int]] = set()
    for account_id, months in by_account.items():
        ordered = sorted(months)
        if len(ordered) < 4:
            continue
        usual = statistics.median(months[m] for m in ordered[1:-1])
        for year, month in ordered[1:-1]:
            if months[(year, month)] < usual * THIN_MONTH_SHARE:
                thin.add((account_id, year, month))
        # A month with no charge at all never reaches `months`: it is thin too.
        y, m = ordered[0]
        while (y, m) < ordered[-1]:
            if (y, m) not in months and (y, m) != ordered[0]:
                thin.add((account_id, y, m))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return frozenset(thin)


def _gap_days(a: Transaction, b: Transaction, thin: frozenset) -> int:
    """Days between two charges, a hole in the history between them taken out.

    Charges in August and October with nothing from September on the card are
    one month apart each, not two months apart: the bank sent no September.
    """
    days = (b.date - a.date).days
    y, m = a.date.year, a.date.month
    holes = 0
    while True:
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        if (y, m) >= (b.date.year, b.date.month):
            break
        if (a.account_id, y, m) in thin:
            holes += 1
        else:
            return days  # a real month between them: the gap stands
    return days - 30 * holes if holes else days


def _no_month_missing(rows: list[tuple[Transaction, Decimal]], thin: frozenset) -> bool:
    """Every calendar month from the first to the last charge has one, or the
    card has nothing at all that month (the statement is missing, not the brand)."""
    accounts = {tx.account_id for tx, _ in rows}
    held = {(tx.account_id, tx.date.year, tx.date.month) for tx, _ in rows}
    ordered = sorted(rows, key=lambda r: r[0].date)
    y, m = ordered[0][0].date.year, ordered[0][0].date.month
    while (y, m) < (ordered[-1][0].date.year, ordered[-1][0].date.month):
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        if not any((acc, y, m) in held or (acc, y, m) in thin for acc in accounts):
            return False
    return True


def _billed_monthly(
    rows: list[tuple[Transaction, Decimal]], thin: frozenset = frozenset(), every_month: bool = False
) -> bool:
    """Charged about once a month, by one seller.

    Most gaps fall in SUBSCRIPTION_GAP_DAYS (a skipped month may be left)
    and none is shorter than SUBSCRIPTION_MIN_GAP_DAYS: a median alone let
    two buys on one day and gaps of 80 days pass as monthly.
    """
    if len(rows) < SUBSCRIPTION_MIN_CHARGES:
        return False
    # The same price from different sellers of a marketplace is shopping.
    if len(_sellers(rows)) > 1:
        return False
    rows = sorted(rows, key=lambda r: r[0].date)
    if every_month and not _no_month_missing(rows, thin):
        return False
    gaps = [_gap_days(rows[i - 1][0], rows[i][0], thin) for i in range(1, len(rows))]
    low, high = SUBSCRIPTION_GAP_DAYS
    if min(gaps) < SUBSCRIPTION_MIN_GAP_DAYS:
        return False
    if sum(low <= g <= high for g in gaps) < SUBSCRIPTION_MONTHLY_GAP_SHARE * len(gaps):
        return False
    return len(rows) / _months(rows) <= SUBSCRIPTION_MAX_PER_MONTH


def _price_moved(
    rows: list[tuple[Transaction, Decimal]], bands: list[list[tuple[Transaction, Decimal]]]
) -> bool:
    """The price stepped from one level to another instead of going up and down.

    In date order each band is one stretch, except at most one band that
    comes back once. 39.90 until May and 55.90 since is a price that moved,
    even one charge after the change; 55.90, a three-month discount at 27.95,
    then 55.90 again is a promo that ended. 990, 1260, 1050, 1383 is a bill
    that varies, its bands taking turns again and again.
    """
    band_of = {id(row): n for n, band in enumerate(bands) for row in band}
    ordered = [band_of[id(row)] for row in sorted(rows, key=lambda r: r[0].date)]
    stretches = 1 + sum(a != b for a, b in zip(ordered, ordered[1:]))
    return stretches - len(bands) <= 1


def _months_to_tell_a_plan(
    rows: list[tuple[Transaction, Decimal]], bands: list[list[tuple[Transaction, Decimal]]]
) -> int:
    """Months of a monthly brand that already tell a plan from shopping.

    One price step is clear after three. More steps need half a year, because
    a bill that varies looks the same, unless the prices only stepped and never
    came back to an earlier one (29, 65, 38): four months are enough.
    """
    if len(bands) == 2:
        return SUBSCRIPTION_MIN_CHARGES
    return STEPPED_PLAN_MIN_MONTHS if _price_moved(rows, bands) else HABIT_MIN_MONTHS


def _one_off_purchase(
    rows: list[tuple[Transaction, Decimal]], bands: list[list[tuple[Transaction, Decimal]]]
) -> Optional[tuple[Transaction, Decimal]]:
    """The one charge alone at its amount that came before the next bill was
    due: a purchase from the plan's brand, not its new price, so it is left
    out of the bill's cadence and price.

    A plan at 14.90 on the 9th and one 49.90 buy on the 30th stays a plan at
    14.90, however many price steps came before. A new price arrives on the
    billing day, so a single charge at a new amount a month after the last
    bill still reads as a price change. Only one is set aside: a brand with
    several such buys is shopping.
    """
    ordered = sorted(rows, key=lambda r: r[0].date)
    alone = {id(band[0]) for band in bands if len(band) == 1}
    off_cycle = [
        row
        for previous, row in zip(ordered, ordered[1:])
        if id(row) in alone and (row[0].date - previous[0].date).days < SUBSCRIPTION_GAP_DAYS[0]
    ]
    return off_cycle[0] if len(off_cycle) == 1 else None


def _billing(
    rows: list[tuple[Transaction, Decimal]], today: date, within: int = ACTIVE_WITHIN_DAYS
) -> bool:
    """Charged recently enough to still be running."""
    return (today - max(tx.date for tx, _ in rows)).days <= within


def _is_subscription(rows: list[tuple[Transaction, Decimal]], thin: frozenset = frozenset()) -> bool:
    if not _billed_monthly(rows, thin):
        return False
    amounts = [float(a) for _, a in rows]
    mean = statistics.mean(amounts)
    return mean > 0 and statistics.pstdev(amounts) / mean < SUBSCRIPTION_MAX_AMOUNT_CV


def _two_month_plan(rows: list[tuple[Transaction, Decimal]], alone: bool) -> bool:
    """Two charges at the same price in two consecutive months.

    Three charges are needed to call a pattern; two in a row at the exact same
    price from one seller are already a subscription at the start, and stay one
    (stopped) when it was cancelled after those two. Only when the brand has no
    other charges that are not themselves a subscription (``alone``): a store
    that is shopped at has others, a brand billing another plan does not.
    """
    if len(rows) != 2 or not alone or len(_sellers(rows)) > 1:
        return False
    (first, a), (second, b) = sorted(rows, key=lambda r: r[0].date)
    low, high = SUBSCRIPTION_GAP_DAYS
    months_apart = (second.date.year - first.date.year) * 12 + second.date.month - first.date.month
    return months_apart == 1 and low <= (second.date - first.date).days <= high and abs(a - b) <= a * PRICE_RISE_MIN_SHARE


def _price_rise(
    rows: list[tuple[Transaction, Decimal]], today: date
) -> tuple[Optional[Decimal], Optional[date]]:
    """The price before the current one, when the current one is higher and
    was first charged within ``PRICE_RISE_WITHIN_DAYS``. ``rows`` in date order."""
    current = rows[-1][1]
    for n in range(len(rows) - 2, -1, -1):
        amount = rows[n][1]
        if abs(amount - current) > current * PRICE_RISE_MIN_SHARE:
            since = rows[n + 1][0].date
            if amount < current and (today - since).days <= PRICE_RISE_WITHIN_DAYS:
                return amount.quantize(Decimal("0.01")), since
            return None, None
    return None, None


def _concurrent_plans(
    band: list[tuple[Transaction, Decimal]],
    thin: frozenset = frozenset(),
    alone: bool = False,
) -> tuple[list[list[tuple[Transaction, Decimal]]], list[tuple[Transaction, Decimal]]]:
    """Plans of one brand billed on different days at nearby prices (45.85 on
    the 10th, 39.60 on the 21st), which one amount band holds together and so
    reads as a brand charged twice a month.

    The band is split at the cents and by billing day: each exact price on its
    own day of the month that is itself a monthly subscription (or two months
    in a row, when the brand has no other charges that are not a plan: ``alone``) is a plan. Only when
    two or more are, so a price that moved stays one band; the charges left
    over are returned as the rest.
    """
    if len(band) / _months(band) <= SUBSCRIPTION_MAX_PER_MONTH:
        return [], band
    groups: list[list[tuple[Transaction, Decimal]]] = []
    for row in sorted(band, key=lambda r: r[1]):
        for group in groups:
            median = statistics.median([a for _, a in group])
            if (
                abs(row[1] - median) <= median * PRICE_RISE_MIN_SHARE
                and _day_apart(_billing_day(group), row[0].date.day) <= SAME_PLAN_DAY_DRIFT
            ):
                group.append(row)
                break
        else:
            groups.append([row])
    plans = [g for g in groups if _is_subscription(g, thin) or _two_month_plan(g, alone)]
    if len(plans) < 2:
        return [], band
    rest = [row for g in groups if g not in plans for row in g]
    return plans, rest


SAME_PLAN_DAY_DRIFT = 3  # days the billing day of one plan may move (weekends, month ends)
SAME_PLAN_MAX_GAP_DAYS = 70  # the old price ends, the new one starts within about two months
SAME_PLAN_PRICE_RANGE = (0.7, 1.4)  # a raise or cut, not another product


def _billing_day(band: list[tuple[Transaction, Decimal]]) -> float:
    return statistics.median(tx.date.day for tx, _ in band)


def _day_apart(a: float, b: float) -> float:
    gap = abs(a - b)
    return min(gap, 30 - gap)


def _merge_price_changes(
    bands: list[list[tuple[Transaction, Decimal]]],
) -> list[list[tuple[Transaction, Decimal]]]:
    """One plan whose price moved is one subscription, not an old one and a new one.

    A brand billing three plans (the 10th, the 11th and the 21st) shows each
    plan's old price as a stopped subscription once it is raised. Two bands are
    one plan when the second starts after the first ends, shortly after, on
    the same day of the month and at a nearby price. Plans billing at the same
    time never merge: they overlap.
    """
    plans: list[list[tuple[Transaction, Decimal]]] = []
    for band in sorted(bands, key=lambda b: min(tx.date for tx, _ in b)):
        start = min(tx.date for tx, _ in band)
        price = statistics.median(a for _, a in band)
        for plan in plans:
            end = max(tx.date for tx, _ in plan)
            last_price = statistics.median(a for _, a in plan)
            low, high = SAME_PLAN_PRICE_RANGE
            if (
                end < start
                and (start - end).days <= SAME_PLAN_MAX_GAP_DAYS
                and _day_apart(_billing_day(plan), _billing_day(band)) <= SAME_PLAN_DAY_DRIFT
                and low <= float(price / last_price) <= high
            ):
                plan.extend(band)
                break
        else:
            plans.append(list(band))
    return plans


def _month_start(year: int, month: int, back: int) -> tuple[int, int]:
    """The (year, month) ``back`` months before the given one."""
    index = year * 12 + (month - 1) - back
    return index // 12, index % 12 + 1


def _monthly_series(
    rows: list[tuple[Transaction, Decimal]], today: date
) -> tuple[list[CardRecurringMonth], Optional[Decimal]]:
    """A habit's last twelve calendar months, and its trend.

    The trend compares the last three complete months with the three before
    them; the month in progress is out of it, as it would always look low. It
    is None when the earlier three months hold no spending (a young habit).
    """
    totals: dict[tuple[int, int], tuple[Decimal, int]] = {}
    for tx, amount in rows:
        key = (tx.date.year, tx.date.month)
        spent, count = totals.get(key, (Decimal("0"), 0))
        totals[key] = (spent + amount, count + 1)
    months = [_month_start(today.year, today.month, back) for back in range(11, -1, -1)]
    series = [
        CardRecurringMonth(
            month=f"{y:04d}-{m:02d}",
            total=totals.get((y, m), (Decimal("0"), 0))[0].quantize(Decimal("0.01")),
            count=totals.get((y, m), (Decimal("0"), 0))[1],
        )
        for y, m in months
    ]
    return series, series_trend(series)


def series_trend(series: list[CardRecurringMonth]) -> Optional[Decimal]:
    """The last three complete months against the three before them, in percent."""
    last = sum((p.total for p in series[8:11]), Decimal("0"))  # the three complete months
    before = sum((p.total for p in series[5:8]), Decimal("0"))
    return ((last - before) / before * 100).quantize(Decimal("0.1")) if before > 0 else None


def _names_by_frequency(rows: list[tuple[Transaction, Decimal]]) -> list[str]:
    """The lines the bank printed, the most frequent first (the name shown)."""
    counts = Counter(tx.description for tx, _ in rows if tx.description)
    return sorted(counts, key=lambda name: (-counts[name], name))


def _mergeable(brand: str) -> bool:
    """Whether a brand can join or take in another at all."""
    # Platforms, Google products and delivery are told apart on purpose.
    return (
        len(brand) >= SIMILAR_BRANDS_MIN_LENGTH
        and brand not in PLATFORM_BRANDS
        and not brand.startswith("google")
    )


def _alike(matcher: SequenceMatcher) -> bool:
    """The matcher's two strings are alike. The two cheap upper bounds of the
    ratio come first: most pairs fail them, and the full ratio is the slow
    part of finding the brands (it compared every pair)."""
    return (
        matcher.real_quick_ratio() >= SIMILAR_BRANDS_RATIO
        and matcher.quick_ratio() >= SIMILAR_BRANDS_RATIO
        and matcher.ratio() >= SIMILAR_BRANDS_RATIO
    )


def _can_merge(a: str, b: str) -> bool:
    """Brands that are one written two ways ("padaria central", "padaria centrl")."""
    return _mergeable(a) and _mergeable(b) and _alike(SequenceMatcher(None, a, b))


def _glued_names(rows: list[tuple[Transaction, Decimal]], brand: str | None = None) -> set[str]:
    """The first two and three words of each line written as one word:
    "CAPPTA *PET FOOD SFS" and "PetFoodSfs" -> petfood, petfoodsfs."""
    names: set[str] = set()
    for tx, _ in rows:
        for text in (tx.payee, tx.description):
            if not text or _DELIVERY_PREFIX.match(text) or _PLATFORM_ALIAS.match(text):
                continue
            _, words = _line_words(text)
            if brand is not None:
                # Only the seller's own words: the city after it ("SAO FRANCISCO")
                # is no name for another brand.
                first = brand.split()[0]
                if first not in words:
                    continue
                words = words[words.index(first):]
            names.update("".join(words[:k]) for k in (2, 3) if len(words) >= k)
    return names


def _join_glued_brands(
    by_brand: dict[str, list[tuple[Transaction, Decimal]]],
) -> dict[str, list[tuple[Transaction, Decimal]]]:
    """A seller whose name one line prints in words and another in one word is
    one brand, whichever card it was billed on: "PET FOOD SFS" (first word
    "pet") and "PETFOODSFS SAO FRANCISCO" (first word "petfoodsfs"). The
    similarity of the brand keys alone never sees it: "pet" is 3 letters.
    The bigger brand keeps its key, so a row hidden or renamed by it stays so."""
    for brand in sorted(by_brand, key=lambda b: (len(by_brand[b]), b)):
        rows = by_brand.get(brand)
        if rows is None:
            continue
        targets = [
            other
            for other in _glued_names(rows, brand)
            if other != brand and other in by_brand and _mergeable(other)
        ]
        if not targets:
            continue
        target = max(targets, key=lambda b: (len(by_brand[b]), b))
        by_brand[target].extend(by_brand.pop(brand))
    return by_brand


def _merge_similar_brands(
    by_brand: dict[str, list[tuple[Transaction, Decimal]]],
) -> dict[str, list[tuple[Transaction, Decimal]]]:
    """One brand per spelling: a brand joins the biggest one it is alike.

    The biggest keeps its key, so a row hidden or renamed by it stays so.
    Same answer as ``_can_merge`` on every pair; the brand's matcher is built
    once, as the second string, which is the side ``SequenceMatcher`` indexes.
    """
    merged: dict[str, list[tuple[Transaction, Decimal]]] = {}
    # The kept brands that can take in another, with their lengths, in the
    # order they were kept: the first alike one is the one chosen.
    candidates: list[tuple[str, int]] = []
    for brand, rows in sorted(by_brand.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        target = None
        if _mergeable(brand):
            size = len(brand)
            matcher = SequenceMatcher(None, "", brand)
            for kept, kept_size in candidates:
                # real_quick_ratio, inline: two lengths this far apart can
                # never reach the ratio, so the matcher is not even asked.
                if 2 * min(size, kept_size) < SIMILAR_BRANDS_RATIO * (size + kept_size):
                    continue
                matcher.set_seq1(kept)
                if _alike(matcher):
                    target = kept
                    break
        if target is None:
            if brand not in merged and _mergeable(brand):
                candidates.append((brand, len(brand)))
            merged.setdefault(brand, []).extend(rows)
        else:
            merged[target].extend(rows)
    return merged


def _months_between(first: date, today: date) -> int:
    """Calendar months from the first purchase's month to today's, both included."""
    return max(1, (today.year - first.year) * 12 + today.month - first.month + 1)


def _category_totals(rows: list[tuple[Transaction, Decimal]]) -> list[CardRecurringCategoryTotal]:
    totals: dict[Optional[uuid.UUID], Decimal] = {}
    for tx, amount in rows:
        totals[tx.category_id] = totals.get(tx.category_id, Decimal("0")) + amount
    ordered = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    return [
        CardRecurringCategoryTotal(category_id=cid, amount=amount.quantize(Decimal("0.01")))
        for cid, amount in ordered
    ]


def _by_parts(
    items: list[CardRecurringItem],
    amounts: dict[uuid.UUID, tuple[Transaction, Decimal]],
    parts: dict[uuid.UUID, list[tuple[uuid.UUID, Decimal]]],
) -> None:
    """Read a split row by its parts: a subscription takes the category of
    its last charge's largest part (a row split across categories has none
    of its own), and a habit adds each charge to the categories it was split
    into."""
    for item in items:
        for tx_id, purchase in zip(item.transaction_ids, item.purchases, strict=True):
            if tx_id in parts:
                purchase.categories = [*parts[tx_id]]
        last = max((amounts[t][0] for t in item.transaction_ids if t in amounts), key=lambda t: t.date, default=None)
        if last is not None and last.id in parts:
            item.category_id = parts[last.id][0][0]
        if not item.category_totals:
            continue
        totals: dict[Optional[uuid.UUID], Decimal] = {}
        for tx_id in item.transaction_ids:
            if tx_id not in amounts:
                continue
            tx, amount = amounts[tx_id]
            for category_id, share in parts.get(tx_id, [(tx.category_id, Decimal("1"))]):
                totals[category_id] = totals.get(category_id, Decimal("0")) + amount * share
        item.category_totals = [
            CardRecurringCategoryTotal(category_id=cid, amount=amount.quantize(Decimal("0.01")))
            for cid, amount in sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
        ]


def _item(
    brand: str,
    kind: CardRecurringKindEnum,
    rows: list[tuple[Transaction, Decimal]],
    currency: str,
    today: date,
    window_days: int,
    variable: bool = False,
    whole_brand: bool = False,
) -> CardRecurringItem:
    rows = sorted(rows, key=lambda r: r[0].date)
    last_tx, last_amount = rows[-1]
    young = False
    if kind == CardRecurringKindEnum.SUBSCRIPTION:
        total = sum((a for _, a in rows), Decimal("0"))
        if variable:
            # A bill that changes every month costs its average, not its last amount.
            monthly = total / len(rows)
            # Over a whole year it cost what was billed (a skipped month
            # included); seen for less, its average stands for the months unseen.
            covers_year = (today - rows[0][0].date).days >= window_days - SUBSCRIPTION_GAP_DAYS[1]
            # The window holds both ends, so a bill on the same day of the
            # month can be seen 13 times; a year is the last window_days.
            year_total = sum(
                (a for tx, a in rows if (today - tx.date).days < window_days), Decimal("0")
            )
            annual = year_total if covers_year else monthly * 12
        else:
            monthly = last_amount  # the current price, not an average over old ones
            annual = monthly * 12
        # A brand that is one subscription keeps one key whether its amounts
        # fall in one band or several: a hidden row stays hidden when an old
        # amount leaves the window, or when a one-off purchase from the same
        # brand comes and goes. Only a brand with several plans keys them by
        # price.
        if variable or whole_brand:
            key = f"{brand}:monthly"
        else:
            key = f"{brand}:{statistics.median([a for _, a in rows]):.2f}"
    else:
        total = sum((a for _, a in rows), Decimal("0"))
        young = (today - rows[0][0].date).days < HABIT_YOUNG_DAYS
        if young:
            # Seen for a few months only: the monthly average of the months
            # since the first purchase, and what was spent so far. No
            # projection of a year that has not happened.
            spanned = _months_between(rows[0][0].date, today)
            monthly = total / spanned
            annual = total
        else:
            annual = total * 365 / window_days
            monthly = annual / 12
        key = f"{brand}:habit"
    previous_amount, price_changed_on = (
        _price_rise(rows, today)
        if kind == CardRecurringKindEnum.SUBSCRIPTION and not variable
        else (None, None)
    )
    series, trend = (
        _monthly_series(rows, today) if kind == CardRecurringKindEnum.HABIT else ([], None)
    )
    return CardRecurringItem(
        key=key,
        brand=brand,
        kind=kind,
        merchant_names=_names_by_frequency(rows),
        platform_name=PLATFORM_NAMES.get(brand) if kind == CardRecurringKindEnum.HABIT else None,
        account_id=last_tx.account_id,
        occurrence_count=len(rows),
        months_with_charges=_months(rows),
        first_seen_date=rows[0][0].date,
        last_seen_date=last_tx.date,
        last_amount=last_amount.quantize(Decimal("0.01")),
        monthly_cost=monthly.quantize(Decimal("0.01")),
        annual_cost=annual.quantize(Decimal("0.01")),
        amount_varies=kind == CardRecurringKindEnum.SUBSCRIPTION and variable,
        currency=currency,
        is_active=_billing(
            rows,
            today,
            HABIT_ACTIVE_WITHIN_DAYS if kind == CardRecurringKindEnum.HABIT else ACTIVE_WITHIN_DAYS,
        ),
        category_id=last_tx.category_id,
        previous_amount=previous_amount,
        price_changed_on=price_changed_on,
        maturity=(
            None
            if kind == CardRecurringKindEnum.SUBSCRIPTION
            else (
                _habit_maturity(rows) or CardRecurringMaturityEnum.EMERGING
            )
        ),
        is_platform=kind == CardRecurringKindEnum.HABIT and brand in PLATFORM_BRANDS,
        young=young,
        monthly_series=series,
        trend_pct=trend,
        category_totals=_category_totals(rows) if kind == CardRecurringKindEnum.HABIT else [],
        transaction_ids=[tx.id for tx, _ in rows],
        purchases=[
            CardRecurringPurchase(date=tx.date, amount=amount, categories=[(tx.category_id, Decimal("1"))])
            for tx, amount in rows
        ],
    )


def _count_habits_together(
    items: list[CardRecurringItem],
    habit_rows_of: dict[str, list[tuple[Transaction, Decimal]]],
    merges: dict[str, str],
    currency: str,
    today: date,
) -> list[CardRecurringItem]:
    """Habits the person folded into another become one habit with every purchase
    of the group (ADR 0203). Subscriptions are left as they were detected."""
    into_of = {brand: into for brand, into in merges.items() if brand in habit_rows_of}
    if not into_of:
        return items
    folded: dict[str, list[str]] = defaultdict(list)
    for brand, into in into_of.items():
        folded[into].append(brand)
    touched = set(into_of) | set(folded)
    kept = [i for i in items if not (i.kind == CardRecurringKindEnum.HABIT and i.brand in touched)]
    for into, brands in folded.items():
        rows = [*habit_rows_of.get(into, []), *(r for b in brands for r in habit_rows_of[b])]
        merged_item = _item(into, CardRecurringKindEnum.HABIT, rows, currency, today, LOOKBACK_DAYS)
        merged_item.merged = [
            CardRecurringMerged(brand=b, name=(_names_by_frequency(habit_rows_of[b]) or [b])[0])
            for b in sorted(brands)
        ]
        kept.append(merged_item)
    return kept


def _fold_subscription_brands(
    brands: dict[str, list[tuple[Transaction, Decimal]]], merges: dict[str, str]
) -> tuple[dict[str, list[tuple[Transaction, Decimal]]], dict[str, list[CardRecurringMerged]]]:
    """A subscription that changed its name is read as one: the charges of every
    brand the person folded into another are moved under it before the detection
    (ADR 0205), so a plan keeps its months and does not look stopped while a new
    one starts. Returns the brands and, by target, what was folded into it."""
    folded: dict[str, list[CardRecurringMerged]] = defaultdict(list)
    out = {brand: list(rows) for brand, rows in brands.items()}
    for brand, into in merges.items():
        rows = out.pop(brand, None)
        if rows is None:
            continue
        out.setdefault(into, []).extend(rows)
        folded[into].append(CardRecurringMerged(brand=brand, name=(_names_by_frequency(rows) or [brand])[0]))
    return out, folded


async def _amount_billed(
    session: AsyncSession, tx: Transaction, card_currency: str, currency: str, amount: Decimal
) -> Optional[Decimal]:
    """The charge in ``currency``, preferring what the card was billed.

    A foreign purchase (ChatGPT in USD) carries the bank's own amount in the
    card's currency; when that is the workspace's, it is the real cost, with
    the bank's rate, and needs no stored FX rate.
    """
    if tx.currency != currency and card_currency == currency and tx.amount_account and tx.amount:
        return abs(amount * Decimal(str(tx.amount_account)) / Decimal(str(tx.amount)))
    return await amount_in_currency(session, tx, currency, amount)


REFUND_WITHIN_DAYS = (-3, 10)  # a refund comes the same day or shortly after the charge


# What a bank writes before, or instead of, the name on a credit.
_REFUND_WORDS = re.compile(r"\b(?:estorno|reembolso|devolucao|devolução|refund|reversal)\b", re.IGNORECASE)


def _refund_name(description: Optional[str]) -> str:
    """Who a charge or its refund names, the same on both: "Estorno Tarifa
    Anuidade" and "Tarifa Anuidade". Empty when it names nobody ("Refund")."""
    name = _REFUND_WORDS.sub(" ", description or "").strip()
    return brand_key(name) if name else ""


def refund_pairs(txs: Sequence[Any]) -> dict[uuid.UUID, uuid.UUID]:
    """Debit id -> the id of the credit that undid it, on one card.

    Each credit undoes at most one debit: the same card, the same amount, on
    the same day or shortly after the charge. A credit goes first to a charge
    of its own name; only one that finds none goes to the oldest charge of its
    amount, whatever the name (ADR 0224). It reads only ``id``, ``account_id``,
    ``amount``, ``type``, ``date`` and ``description`` of each row, so a
    transaction or a light row of those columns both do.
    """
    # The credits that could undo a debit, by card and amount, in their order:
    # the first one in the window is the one the whole list would give.
    credits: dict[tuple, list[Transaction]] = defaultdict(list)
    for t in txs:
        if t.type == "credit":
            credits[(t.account_id, t.amount)].append(t)
    pairs: dict[uuid.UUID, uuid.UUID] = {}
    low, high = REFUND_WITHIN_DAYS
    debits = sorted(
        (t for t in txs if t.type == "debit" and (t.account_id, t.amount) in credits), key=lambda t: t.date
    )
    for by_name in (True, False):
        for tx in debits:
            candidates = credits[(tx.account_id, tx.amount)]
            if tx.id in pairs or not candidates:
                continue
            name = _refund_name(tx.description) if by_name else ""
            if by_name and not name:
                continue
            undone = next(
                (
                    c
                    for c in candidates
                    if low <= (c.date - tx.date).days <= high
                    and (not by_name or _refund_name(c.description) == name)
                ),
                None,
            )
            if undone is not None:
                candidates.remove(undone)
                pairs[tx.id] = undone.id
    return pairs


def _without_refunded(found: list) -> list:
    """The card's debits, less the ones a credit of the same amount undid.

    A fee billed and reversed every month ("Tarifa Anuidade" and "Estorno
    Tarifa Anuidade", R$ 98 each) costs nothing, so it is no subscription.
    Credits are not charges and are dropped.
    """
    undone = refund_pairs([row[0] for row in found])
    return [row for row in found if row[0].type == "debit" and row[0].id not in undone]


async def detect_card_recurring(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    reference_date: Optional[date] = None,
) -> CardRecurringResponse:
    """Kept per data version (ADR 0169): the bills, the cash plan, the budget
    suggestions and the month's closing read the same detection."""
    today = reference_date or app_today()
    return await shared_result(
        "card_recurring", workspace_id, {"today": today},
        lambda: _detect_card_recurring(session, workspace_id, today),
    )


async def _detect_card_recurring(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    today: date,
) -> CardRecurringResponse:
    start = today - timedelta(days=LOOKBACK_DAYS)
    workspace = await session.get(Workspace, workspace_id)
    currency = workspace.default_currency if workspace else get_settings().default_currency

    # Same exclusions the reports use (transfers, ignored rows, settlement
    # debits), on card accounts only.
    reportable = pnl_transaction_amounts(workspace_id)
    result = await session.execute(
        select(Transaction, reportable.c.amount, Account.currency).options(without_payload())
        .outerjoin(reportable, reportable.c.transaction_id == Transaction.id)
        .join(Account, Account.id == Transaction.account_id)
        .where(
            Transaction.workspace_id == workspace_id,
            Transaction.is_ignored.is_(False),
            Account.type == "credit_card",
            Transaction.type.in_(("debit", "credit")),
            # A card's charges not yet billed are charges: a sync can leave
            # months of history as pending, and a subscription seen for two
            # months out of five would never be found.
            Transaction.status.in_(("posted", "pending")),
            Transaction.source != "opening_balance",
            Transaction.date >= start,
            Transaction.date <= today,
        )
    )

    # A refund can sit in a category the reports leave out (they would drop
    # the fee's credit but keep the fee), so credits are read whatever their
    # category; a debit still has to count as spending.
    found = _without_refunded(
        [r for r in result.all() if r[0].type == "credit" or r[1] is not None]
    )
    installments_left_out = 0
    unconverted: set[str] = set()
    by_brand: dict[str, list[tuple[Transaction, Decimal]]] = defaultdict(list)
    thin = thin_months(
        Counter((tx.account_id, tx.date.year, tx.date.month) for tx, _, _ in found)
    )
    for tx, reportable_amount, card_currency in found:
        description = tx.payee or tx.description or ""
        # The mark can be on the bank's line when the payee was renamed.
        if tx.total_installments or any(
            _has_installment_mark(text, tx.date) for text in (description, tx.description or "")
        ):
            installments_left_out += 1
            continue
        if not description.strip():
            continue
        amount = await _amount_billed(
            session, tx, card_currency, currency, Decimal(str(reportable_amount))
        )
        if amount is None:
            unconverted.add(tx.currency)
            continue
        by_brand[_brand_of(tx)].append((tx, amount))

    items: list[CardRecurringItem] = []
    habit_rows_of: dict[str, list[tuple[Transaction, Decimal]]] = {}
    grouped, folded_subscriptions = _fold_subscription_brands(
        _merge_similar_brands(_join_glued_brands(by_brand)),
        await card_recurring_merge_service.merges_for(session, workspace_id, "subscription"),
    )
    for brand, rows in grouped.items():
        habit_rows = rows
        if len(rows) / _months(rows) <= HABIT_ONLY_ABOVE_PER_MONTH:
            bands = amount_bands(rows, amount=lambda r: r[1])
            one_off = _one_off_purchase(rows, bands)
            bill_rows = [r for r in rows if r is not one_off]
            bill_bands = [b for b in bands if b != [one_off]]
            # A brand billed every month whose amount left one band is one
            # subscription, not several stopped plans: at its current price
            # when the price moved, at its average when every bill differs.
            # One step (29, then 65) is clear after three months; more
            # changes need half a year to tell a bill from shopping.
            if (
                len(bill_bands) > 1
                and _months(bill_rows) >= _months_to_tell_a_plan(bill_rows, bill_bands)
                and _billed_monthly(bill_rows, thin, every_month=True)
            ):
                items.append(
                    _item(
                        brand,
                        CardRecurringKindEnum.SUBSCRIPTION,
                        bill_rows,
                        currency,
                        today,
                        LOOKBACK_DAYS,
                        variable=not _price_moved(bill_rows, bill_bands),
                        whole_brand=True,
                    )
                )
                continue
            habit_rows, subscription_bands = [], []
            running = {id(band) for band in bands if _is_subscription(band, thin)}
            for band in bands:
                # Charges of the brand outside this band that are no monthly
                # plan make it a store; another plan of the brand (two people
                # on one gym) does not.
                alone = all(id(other) in running for other in bands if other is not band)
                if _is_subscription(band, thin) or _two_month_plan(band, alone=alone):
                    subscription_bands.append(band)
                else:
                    plans, rest = _concurrent_plans(band, thin, alone=alone)
                    subscription_bands.extend(plans)
                    habit_rows.extend(rest)
            # A store bought from regularly hits the same price now and then:
            # when the other purchases outnumber the "subscription", it is one habit.
            if (
                habit_rows
                and _months(habit_rows) >= HABIT_MIN_MONTHS
                and len(habit_rows) > sum(map(len, subscription_bands))
            ):
                habit_rows = rows
                subscription_bands = []
            # The plan still billing keeps the brand's key, with or without
            # one-off purchases beside it and while a stopped plan of the same
            # brand drops out of the window; two plans billing key by price.
            subscription_bands = _merge_price_changes(subscription_bands)
            billing = [b for b in subscription_bands if _billing(b, today)]
            for band in subscription_bands:
                items.append(
                    _item(
                        brand,
                        CardRecurringKindEnum.SUBSCRIPTION,
                        band,
                        currency,
                        today,
                        LOOKBACK_DAYS,
                        whole_brand=len(subscription_bands) == 1
                        or (len(billing) == 1 and billing[0] is band),
                    )
                )
        if habit_rows and _habit_maturity(habit_rows) is not None:
            habit_rows_of[brand] = habit_rows
            items.append(
                _item(
                    brand, CardRecurringKindEnum.HABIT, habit_rows, currency, today, LOOKBACK_DAYS
                )
            )

    for item in items:
        if item.kind == CardRecurringKindEnum.SUBSCRIPTION and item.brand in folded_subscriptions:
            item.merged = sorted(folded_subscriptions[item.brand], key=lambda m: m.brand)
            # The name the plan is charged under now leads; the folded ones follow it.
            old = {m.name for m in item.merged}
            item.merchant_names = [n for n in item.merchant_names if n not in old] + [
                n for n in item.merchant_names if n in old
            ]
    items = _count_habits_together(
        items, habit_rows_of, await card_recurring_merge_service.merges_for(session, workspace_id), currency, today
    )

    amounts = {tx.id: (tx, amount) for rows in by_brand.values() for tx, amount in rows}
    split = {tx_id for tx_id, (tx, _) in amounts.items() if tx.has_category_lines}
    if split:
        _by_parts(items, amounts, await category_line_service.category_shares(session, split))

    names = await display_name_service.names_for(session, workspace_id, display_name_service.CARD_RECURRING)
    hidden = await card_recurring_hidden_service.hidden_keys(session, workspace_id)
    for item in items:
        item.display_name = names.get(item.key)
        item.hidden = item.key in hidden

    # Subscriptions first, the stopped ones at the end of each kind.
    items.sort(
        key=lambda i: (
            i.kind != CardRecurringKindEnum.SUBSCRIPTION,
            not i.is_active,
            -i.annual_cost,
        )
    )
    active_subs = [i for i in items if i.kind == CardRecurringKindEnum.SUBSCRIPTION and i.is_active]
    return CardRecurringResponse(
        workspace_id=workspace_id,
        currency=currency,
        items=items,
        active_subscriptions_monthly=sum((i.monthly_cost for i in active_subs), Decimal("0")),
        active_subscriptions_annual=sum((i.annual_cost for i in active_subs), Decimal("0")),
        habits_annual=sum(
            (i.annual_cost for i in items if i.kind == CardRecurringKindEnum.HABIT), Decimal("0")
        ),
        installment_rows_left_out=installments_left_out,
        unconverted_currencies=sorted(unconverted),
        not_this=sorted(hidden),
    )


async def subscription_charges(
    session: AsyncSession, workspace_id: uuid.UUID, reference_date: date
) -> list[tuple[CardRecurringItem, list[tuple[Transaction, Decimal]]]]:
    """The subscriptions found on the cards as of ``reference_date``, each
    with its charges in date order and their amounts in the workspace's
    currency.

    Left out: the ones whose charges are linked to a registered recurring
    transaction, which the screens already read from the recurring
    transaction itself, so a subscription is never counted twice."""
    found = await detect_card_recurring(session, workspace_id, reference_date=reference_date)
    items = [i for i in found.items if i.kind == CardRecurringKindEnum.SUBSCRIPTION and i.transaction_ids]
    ids = {tx_id for i in items for tx_id in i.transaction_ids}
    if not ids:
        return []
    rows = {
        tx.id: tx
        for tx in (
            await session.execute(select(Transaction).options(without_payload()).where(Transaction.id.in_(ids)))
        ).scalars()
    }
    out: list[tuple[CardRecurringItem, list[tuple[Transaction, Decimal]]]] = []
    for item in items:
        charges = [rows[t] for t in item.transaction_ids if t in rows]
        if any(tx.recurring_transaction_id for tx in charges):
            continue
        priced: list[tuple[Transaction, Decimal]] = []
        for tx in sorted(charges, key=lambda t: (t.date, t.created_at)):
            if tx.type != "debit":
                continue
            value = await amount_in_currency(session, tx, found.currency)
            if value is not None:
                priced.append((tx, value))
        if priced:
            out.append((item, priced))
    return out


async def item_charges(
    session: AsyncSession, workspace_id: uuid.UUID, key: str
) -> tuple[str, list[tuple[Transaction, Decimal]]] | None:
    """The purchases one detected item (a habit or a subscription) was read
    from, newest first, with their amounts in the workspace currency; None
    when no item has that key. Read only when the person opens the item."""
    found = await detect_card_recurring(session, workspace_id)
    item = next((i for i in found.items if i.key == key), None)
    if item is None:
        return None
    if not item.transaction_ids:
        return found.currency, []
    rows = (
        await session.execute(
            select(Transaction).options(without_payload()).where(Transaction.id.in_(item.transaction_ids))
        )
    ).scalars()
    out: list[tuple[Transaction, Decimal]] = []
    for tx in sorted(rows, key=lambda t: (t.date, t.created_at), reverse=True):
        value = await amount_in_currency(session, tx, found.currency)
        if value is not None:
            out.append((tx, value if tx.type == "debit" else -value))
    return found.currency, out


def subscription_name(item: CardRecurringItem) -> str:
    """The name a subscription shows: the one the person gave it, else the
    merchant it is charged under most."""
    return item.display_name or (item.merchant_names[0] if item.merchant_names else item.brand)

