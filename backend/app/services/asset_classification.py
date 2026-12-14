"""What each holding is: its asset class, indexer, contracted rate and liquidity.

Pure functions over an `Asset`. The class a person picked (`asset_class`,
`indexer`, `indexer_pct`, `fixed_rate`) wins; otherwise it is read from what
the bank connection reported (`external_metadata`, Pluggy's `type`,
`subtype`, `rate`, `rateType`, `fixedAnnualRate`), then from the holding's
own `type`, then from its name ("Tesouro IPCA+", "LTN", "CDB", a B3 ticker).
`classification` also says which of these decided, so a screen can tell a
guess from a fact. See ADR 0132.

Pluggy's rate convention (docs.pluggy.ai, Investments): `rate` is the % of
the indexer named in `rateType` (CDI, SELIC, IPCA, IGPM, DOLAR, EURO), or the
fixed yearly rate when `rateType` is null; `fixedAnnualRate` is the spread.
"100% CDI + 5%" is rate 100, CDI, fixedAnnualRate 5; "IPCA + 10%" is rate
100, IPCA, fixedAnnualRate 10; "pré 16,76%" is rate 16.76 alone.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, Optional, Protocol


class Asset(Protocol):
    """What classification reads of a holding: an `app.models.asset.Asset`,
    or anything that answers the same attributes (a preview of new values)."""

    name: str
    type: str
    currency: str
    ticker: Optional[str]
    valuation_method: str
    maturity_date: Optional[date]
    external_metadata: Optional[dict[str, Any]]
    asset_class: Optional[str]
    indexer: Optional[str]
    indexer_pct: Optional[Decimal]
    fixed_rate: Optional[Decimal]
    purchase_price: Optional[Decimal]
    contributed_amount: Optional[Decimal]
    committed_amount: Optional[Decimal]

AssetClass = Literal[
    "rf_pos",  # fixed income tracking a floating rate (CDI, Selic)
    "rf_pre",  # fixed income at a fixed rate
    "rf_inflation",  # fixed income tracking inflation (IPCA, IGP-M)
    "stocks_br",  # Brazilian stocks, units and ETFs
    "reits_br",  # real estate funds (FII)
    "stocks_intl",  # stocks, BDRs and ETFs abroad
    "funds",  # investment funds
    "pension",  # private pension (PGBL, VGBL)
    "crypto",
    "real_estate",
    "in_payment",  # bought in parts: under construction, consortium
    "vehicle",
    "other",
]
ASSET_CLASSES: tuple[str, ...] = AssetClass.__args__  # type: ignore[attr-defined]

Indexer = Literal["cdi", "selic", "ipca", "igpm", "pre"]
INDEXERS: tuple[str, ...] = Indexer.__args__  # type: ignore[attr-defined]

Liquidity = Literal["liquid", "until_maturity", "illiquid"]
LIQUIDITIES: tuple[str, ...] = Liquidity.__args__  # type: ignore[attr-defined]

# Where a classification came from, strongest first.
ClassSource = Literal["manual", "provider", "type", "name", "default"]

# Classes that are investments in the financial sense: what a portfolio's
# allocation and return are about. A home, a car or a property still being
# paid for are wealth, not a portfolio.
FINANCIAL_CLASSES = frozenset(
    {
        "rf_pos",
        "rf_pre",
        "rf_inflation",
        "stocks_br",
        "reits_br",
        "stocks_intl",
        "funds",
        "pension",
        "crypto",
    }
)
FIXED_INCOME_CLASSES = frozenset({"rf_pos", "rf_pre", "rf_inflation"})
# A fixed income a year or more from its date is held to it, whatever it is (ADR 0150).
HELD_TO_MATURITY_DAYS = 365

_INDEXER_CLASS = {"cdi": "rf_pos", "selic": "rf_pos", "ipca": "rf_inflation", "igpm": "rf_inflation", "pre": "rf_pre"}
_RATE_TYPES = {"CDI": "cdi", "SELIC": "selic", "IPCA": "ipca", "IGPM": "igpm", "IGP-M": "igpm"}

_FIXED_INCOME_TYPES = {"FIXED_INCOME", "FIXEDINCOME", "COE"}
_PENSION_MARKERS = ("PENSION", "PGBL", "VGBL", "PREVIDENCIA")
_B3_TICKER = re.compile(r"\b([A-Z]{4})(\d{1,2})(F)?\b")

_TYPE_CLASS = {
    "real_estate": "real_estate",
    "vehicle": "vehicle",
    "pre_construction": "in_payment",
    "consortium": "in_payment",
    "crypto": "crypto",
}


@dataclass(frozen=True)
class Classification:
    asset_class: str
    source: str
    indexer: Optional[str]
    indexer_pct: Optional[Decimal]
    fixed_rate: Optional[Decimal]
    liquidity: Liquidity


def _fold(text: Optional[str]) -> str:
    """Upper case, accents removed, so 'Tesouro Prefixado' and 'PRÉ' match."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in decomposed if not unicodedata.combining(c)).upper()


def _metadata(asset: Asset) -> dict:
    return asset.external_metadata if isinstance(asset.external_metadata, dict) else {}


def _upper(value: object) -> str:
    return str(value).strip().upper().replace(" ", "_") if isinstance(value, str) else ""


def _decimal(value: object) -> Optional[Decimal]:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


# --- indexer and rates ----------------------------------------------------


def _name_indexer(name: str) -> Optional[str]:
    if "IPCA" in name or "NTN-B" in name or "NTNB" in name:
        return "ipca"
    if "IGP-M" in name or "IGPM" in name:
        return "igpm"
    if "SELIC" in name or re.search(r"\bLFT\b", name):
        return "selic"
    if "PREFIXADO" in name or re.search(r"\b(LTN|NTN-F|NTNF)\b", name):
        return "pre"
    if re.search(r"\bCDI\b", name):
        return "cdi"
    return None


def _provider_indexer(metadata: dict) -> Optional[str]:
    rate_type = _upper(metadata.get("rateType"))
    if rate_type in _RATE_TYPES:
        return _RATE_TYPES[rate_type]
    if rate_type:
        return None  # DOLAR, EURO: not one of ours
    if _upper(metadata.get("type")) in _FIXED_INCOME_TYPES and _decimal(metadata.get("rate")):
        return "pre"  # a rate with no index is a fixed rate
    return None


def indexer_of(asset: Asset) -> Optional[str]:
    if asset.indexer:
        return asset.indexer
    return _provider_indexer(_metadata(asset)) or (
        _name_indexer(_fold(asset.name)) if _looks_fixed_income(asset) else None
    )


def rates_of(asset: Asset, indexer: Optional[str]) -> tuple[Optional[Decimal], Optional[Decimal]]:
    """(% of the indexer, fixed rate or spread), both in percent a year."""
    if asset.indexer_pct is not None or asset.fixed_rate is not None or asset.indexer:
        return asset.indexer_pct, asset.fixed_rate
    metadata = _metadata(asset)
    rate = _decimal(metadata.get("rate"))
    spread = _decimal(metadata.get("fixedAnnualRate"))
    if indexer == "pre":
        return None, rate if rate is not None else spread
    if indexer is None:
        return None, None
    return rate, spread


# --- class ------------------------------------------------------------------


def _looks_fixed_income(asset: Asset) -> bool:
    if _upper(_metadata(asset).get("type")) in _FIXED_INCOME_TYPES:
        return True
    name = _fold(asset.name)
    return bool(
        re.search(r"\b(TESOURO|CDB|RDB|LCI|LCA|LC|LF|LIG|LCD|CRI|CRA|CDCA|DEBENTURES?|NTN-?[BF]|LTN|LFT)\b", name)
    )


def _is_pension(*texts: str) -> bool:
    return any(marker in text for text in texts for marker in _PENSION_MARKERS)


def _equity_class(asset: Asset, subtype: str) -> str:
    if "REAL_ESTATE" in subtype or subtype == "FII":
        return "reits_br"
    if "BDR" in subtype or (asset.currency or "BRL").upper() != "BRL":
        return "stocks_intl"
    return "stocks_br"


def _provider_class(asset: Asset) -> Optional[str]:
    metadata = _metadata(asset)
    kind = _upper(metadata.get("type"))
    subtype = _upper(metadata.get("subtype"))
    if not kind:
        return None
    if _is_pension(kind, subtype):
        return "pension"
    if kind in _FIXED_INCOME_TYPES:
        indexer = indexer_of(asset)
        if indexer:
            return _INDEXER_CLASS[indexer]
        # Fixed income with no rate reported: most of it in Brazil follows
        # the CDI, the name may say otherwise.
        return _name_fixed_income_class(asset) or "rf_pos"
    if kind in {"EQUITY", "ETF"}:
        return _equity_class(asset, subtype)
    if kind == "MUTUAL_FUND":
        return "funds"
    return None


def _name_fixed_income_class(asset: Asset) -> Optional[str]:
    indexer = _name_indexer(_fold(asset.name))
    return _INDEXER_CLASS[indexer] if indexer else None


def contract_paid_off(asset: Asset) -> bool:
    """A contract whose total is paid: what was put in (the purchase price plus
    the linked payments, less what came back) reaches the contract total. Read
    from the asset's own fields, so it needs no query (ADR 0149)."""
    # getattr: a preview of new values may not carry the contract fields.
    committed = getattr(asset, "committed_amount", None)
    if committed is None or committed <= 0:
        return False
    paid = (getattr(asset, "purchase_price", None) or 0) + (getattr(asset, "contributed_amount", None) or 0)
    return paid >= committed


def _type_class(asset: Asset) -> Optional[str]:
    kind = (asset.type or "").lower()
    # A property off-plan is the property once its contract is paid off.
    if kind == "pre_construction" and contract_paid_off(asset):
        return "real_estate"
    if kind in _TYPE_CLASS:
        return _TYPE_CLASS[kind]
    if kind in {"stock", "etf"}:
        return _equity_class(asset, "")
    if kind == "fund":
        return "pension" if _is_pension(_fold(asset.name)) else "funds"
    return None


def _name_class(asset: Asset) -> Optional[str]:
    name = _fold(asset.name)
    if _is_pension(name):
        return "pension"
    if _looks_fixed_income(asset):
        return _name_fixed_income_class(asset)
    match = _B3_TICKER.search(name) or _B3_TICKER.search(_fold(asset.ticker))
    if match:
        return "stocks_intl" if match.group(2) in {"32", "33", "34", "35"} else "stocks_br"
    return None


def class_of(asset: Asset) -> tuple[str, str]:
    """(asset class, where it came from)."""
    if asset.asset_class:
        return asset.asset_class, "manual"
    if asset.indexer:
        return _INDEXER_CLASS[asset.indexer], "manual"
    for source, finder in (("provider", _provider_class), ("type", _type_class), ("name", _name_class)):
        found = finder(asset)
        if found:
            return found, source
    return "other", "default"


# --- liquidity ----------------------------------------------------------------


def liquidity_of(asset: Asset, asset_class: str, today: date) -> Liquidity:
    """How soon the holding turns into money: `liquid` (days), `until_maturity`
    (a fixed income held to its date: a fixed-rate one, one a year or more away,
    a Treasury bond or a debenture), `illiquid` (a property, a car, a contract being paid, a
    fund paid in by capital calls, a pension plan)."""
    if asset_class in {"real_estate", "vehicle", "in_payment", "pension"}:
        return "illiquid"
    if asset.valuation_method == "contributions":
        return "illiquid"
    if asset_class in FIXED_INCOME_CLASSES and asset.maturity_date is not None and asset.maturity_date > today:
        # A Treasury bond with a date, a fixed-rate one, one a year or more
        # away or a debenture is held to its date (ADR 0150). Only a short
        # post-fixed CDB, redeemable any day, stays liquid.
        name = _fold(asset.name)
        subtype = _upper(_metadata(asset).get("subtype"))
        held = "TESOURO" in name or subtype == "TREASURY" or "DEBENTURE" in name or subtype == "DEBENTURE"
        if (
            held
            or asset_class == "rf_pre"
            or asset.maturity_date - today >= timedelta(days=HELD_TO_MATURITY_DAYS)
        ):
            return "until_maturity"
    return "liquid"


def classify(asset: Asset, today: date) -> Classification:
    asset_class, source = class_of(asset)
    indexer = indexer_of(asset) if asset_class in FIXED_INCOME_CLASSES else asset.indexer
    indexer_pct, fixed_rate = rates_of(asset, indexer)
    return Classification(
        asset_class=asset_class,
        source=source,
        indexer=indexer,
        indexer_pct=indexer_pct,
        fixed_rate=fixed_rate,
        liquidity=liquidity_of(asset, asset_class, today),
    )
