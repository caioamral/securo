"""A Treasury bond a bank connection reports, and its official price (ADR 0225).

A bank gives a Tesouro Direto bond a name, a maturity date, the units held and
what was paid, and often no trades. That is enough to find the bond in the
official price file, whose bonds are named by title and maturity.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal
from typing import Optional

from app.models.asset import Asset
from app.providers.tesouro_direto import tesouro_symbol_for

# Bonds that pay interest along the way: a price history alone would read each
# payment as a loss, so they are left out.
_PAYS_INTEREST = re.compile(r"JUROS|SEMESTRA|NTN ?F\b|NTN ?C\b|IGP ?M|RENDA\+|EDUCA\+|APOSENTADORIA")
# The bank's names for each title, the official one first. An NTN-B is the
# interest-paying IPCA+ bond unless it says it is the principal alone.
_TITLES = (
    ("Tesouro Prefixado", re.compile(r"PREFIXADO|\bLTN\b")),
    ("Tesouro Selic", re.compile(r"SELIC|\bLFT\b")),
    ("Tesouro IPCA+", re.compile(r"TESOURO IPCA|NTN ?B ?PRINC")),
)


def treasury_symbol(asset: Asset) -> Optional[str]:
    """The official symbol (``TD:...``) of a synced Treasury bond, or None."""
    metadata = asset.external_metadata or {}
    if (
        asset.source == "manual"
        or asset.connection_id is None
        or asset.valuation_method == "market_price"
        or asset.maturity_date is None
        or (asset.currency or "").upper() != "BRL"
        or str(metadata.get("subtype") or "").strip().upper() != "TREASURY"
    ):
        return None
    name = unicodedata.normalize("NFKD", asset.name or "")
    name = "".join(ch for ch in name if not unicodedata.combining(ch)).upper().replace("-", " ")
    if _PAYS_INTEREST.search(name) or (re.search(r"NTN ?B\b", name) and "PRINC" not in name):
        return None
    titles = [title for title, pattern in _TITLES if pattern.search(name)]
    return tesouro_symbol_for(titles[0], asset.maturity_date) if len(titles) == 1 else None


def income_tax_rate(bought: date, day: date) -> Decimal:
    """The income tax on a bond's gain when redeemed on ``day``, by how long it was held."""
    held = (day - bought).days
    if held <= 180:
        return Decimal("0.225")
    if held <= 360:
        return Decimal("0.20")
    if held <= 720:
        return Decimal("0.175")
    return Decimal("0.15")


def net_of_income_tax(gross: Decimal, cost: Decimal, bought: date, day: date) -> Decimal:
    """What ``gross`` would leave after income tax on its gain over ``cost``."""
    return gross - max(gross - cost, Decimal(0)) * income_tax_rate(bought, day)
