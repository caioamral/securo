"""What each holding is: class, indexer, rate and liquidity (ADR 0132)."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.models.asset import Asset
from app.services.asset_classification import classify

TODAY = date(2026, 12, 13)


def _asset(name: str, type: str = "investment", **fields) -> Asset:
    defaults = dict(
        id=uuid.uuid4(), name=name, type=type, currency="BRL", valuation_method="manual",
        source="pluggy", external_metadata=None,
    )
    return Asset(**{**defaults, **fields})


# The holdings of a real portfolio as a connection first brings them: the
# generic "investment" type and nothing but the name.
@pytest.mark.parametrize(
    ("name", "expected_class", "expected_indexer"),
    [
        ("Tesouro IPCA+ 2029 (NTNB Princ)", "rf_inflation", "ipca"),
        ("Tesouro Prefixado 2027 (LTN)", "rf_pre", "pre"),
        ("Tesouro Selic 2029", "rf_pos", "selic"),
        ("BBAS3", "stocks_br", None),
        ("ALUP11", "stocks_br", None),
        ("AAPL34", "stocks_intl", None),
        ("Previdência VGBL Itaú", "pension", None),
    ],
)
def test_the_name_classifies_what_the_bank_sent_bare(name, expected_class, expected_indexer):
    found = classify(_asset(name), TODAY)
    assert (found.asset_class, found.indexer, found.source) == (expected_class, expected_indexer, "name")


def test_a_cdb_with_no_rate_reported_is_left_for_the_person():
    found = classify(_asset("CDB - MERCADO CREDITO SOCIEDADE DE CREDITO"), TODAY)
    assert found.asset_class == "other" and found.source == "default"


def test_the_provider_report_gives_class_indexer_and_rates():
    cdb = _asset(
        "CDB BANCO X",
        external_metadata={"type": "FIXED_INCOME", "subtype": "CDB", "rate": 110, "rateType": "CDI"},
        maturity_date=date(2028, 1, 1),
    )
    found = classify(cdb, TODAY)
    assert found.asset_class == "rf_pos" and found.source == "provider"
    assert (found.indexer, found.indexer_pct, found.fixed_rate) == ("cdi", Decimal("110"), None)
    assert found.liquidity == "until_maturity"

    ipca = _asset(
        "DEBENTURES - BANCO BTG",
        external_metadata={"type": "FIXED_INCOME", "subtype": "DEBENTURES", "rate": 100,
                           "rateType": "IPCA", "fixedAnnualRate": 6.5},
    )
    found = classify(ipca, TODAY)
    assert (found.asset_class, found.indexer, found.indexer_pct, found.fixed_rate) == (
        "rf_inflation", "ipca", Decimal("100"), Decimal("6.5"),
    )
    assert found.liquidity == "liquid"  # no maturity date known

    pre = _asset("LCA X", external_metadata={"type": "FIXED_INCOME", "subtype": "LCA", "rate": 12.4})
    found = classify(pre, TODAY)
    assert (found.asset_class, found.indexer, found.indexer_pct, found.fixed_rate) == (
        "rf_pre", "pre", None, Decimal("12.4"),
    )


def test_fixed_income_with_no_rate_follows_the_cdi_unless_the_name_says_otherwise():
    bare = _asset("CDB BANCO Y", external_metadata={"type": "FIXED_INCOME", "subtype": "CDB"})
    assert classify(bare, TODAY).asset_class == "rf_pos"
    named = _asset("Tesouro IPCA+ 2035", external_metadata={"type": "FIXED_INCOME", "subtype": "TREASURY"})
    found = classify(named, TODAY)
    assert (found.asset_class, found.indexer) == ("rf_inflation", "ipca")


@pytest.mark.parametrize(
    ("metadata", "currency", "expected"),
    [
        ({"type": "EQUITY", "subtype": "STOCK"}, "BRL", "stocks_br"),
        ({"type": "EQUITY", "subtype": "REAL_ESTATE_FUND"}, "BRL", "reits_br"),
        ({"type": "EQUITY", "subtype": "BDR"}, "BRL", "stocks_intl"),
        ({"type": "ETF"}, "USD", "stocks_intl"),
        ({"type": "MUTUAL_FUND", "subtype": "INVESTMENT_FUND"}, "BRL", "funds"),
        ({"type": "MUTUAL_FUND", "subtype": "PENSION_FUND"}, "BRL", "pension"),
    ],
)
def test_the_provider_type_and_subtype(metadata, currency, expected):
    assert classify(_asset("X", external_metadata=metadata, currency=currency), TODAY).asset_class == expected


@pytest.mark.parametrize(
    ("type", "method", "expected_class", "expected_liquidity"),
    [
        ("real_estate", "manual", "real_estate", "illiquid"),
        ("vehicle", "manual", "vehicle", "illiquid"),
        ("pre_construction", "contributions", "in_payment", "illiquid"),
        ("consortium", "contributions", "in_payment", "illiquid"),
        ("crypto", "market_price", "crypto", "liquid"),
        ("stock", "market_price", "stocks_br", "liquid"),
        ("fund", "contributions", "funds", "illiquid"),
    ],
)
def test_the_holding_type(type, method, expected_class, expected_liquidity):
    found = classify(_asset("Algo", type=type, valuation_method=method, source="manual"), TODAY)
    assert (found.asset_class, found.source, found.liquidity) == (expected_class, "type", expected_liquidity)


def test_what_the_person_set_wins_and_keeps_their_rates():
    asset = _asset(
        "CDB - MERCADO CREDITO",
        external_metadata={"type": "FIXED_INCOME", "rate": 110, "rateType": "CDI"},
        asset_class="rf_inflation", indexer="ipca", indexer_pct=Decimal("100"), fixed_rate=Decimal("7"),
    )
    found = classify(asset, TODAY)
    assert (found.asset_class, found.source, found.indexer, found.indexer_pct, found.fixed_rate) == (
        "rf_inflation", "manual", "ipca", Decimal("100"), Decimal("7"),
    )


def test_an_indexer_alone_sets_the_fixed_income_class():
    found = classify(_asset("CDB - MERCADO CREDITO", indexer="cdi", indexer_pct=Decimal("105")), TODAY)
    assert (found.asset_class, found.source, found.indexer_pct) == ("rf_pos", "manual", Decimal("105"))


def test_a_fixed_income_with_a_date_is_held_to_it_however_near_it_is():
    cdb = classify(_asset("CDB X", indexer="cdi", maturity_date=date(2029, 5, 15)), TODAY)
    assert cdb.liquidity == "until_maturity"
    # The Mercado Pago CDB at 120% of the CDI, a month from its date (ADR 0152).
    short = classify(_asset("CDB X", indexer="cdi", maturity_date=date(2027, 1, 18)), TODAY)
    assert short.liquidity == "until_maturity"
    # No date, or a date already past: nothing to hold it to.
    assert classify(_asset("CDB X", indexer="cdi"), TODAY).liquidity == "liquid"


def test_a_debenture_is_held_to_its_date_however_near_it_is():
    near = classify(_asset("DEBENTURES - BANCO X", indexer="cdi", maturity_date=date(2027, 3, 1)), TODAY)
    assert near.liquidity == "until_maturity"
    matured = classify(_asset("CDB X", indexer="cdi", maturity_date=date(2026, 1, 1)), TODAY)
    assert matured.liquidity == "liquid"


def test_a_fixed_rate_treasury_is_held_to_its_date_however_near_it_is():
    near = classify(_asset("Tesouro Prefixado 2027 (LTN)", maturity_date=date(2027, 1, 1)), TODAY)
    assert near.asset_class == "rf_pre"
    assert near.liquidity == "until_maturity"


def test_a_treasury_a_year_or_more_from_its_date_is_held_to_it():
    # Exactly a year ahead counts: 365 days from 2026-12-13.
    year = classify(_asset("Tesouro IPCA+ 2027", maturity_date=date(2027, 12, 13)), TODAY)
    assert year.liquidity == "until_maturity"
    far = classify(_asset("Tesouro IPCA+ 2029", maturity_date=date(2029, 5, 15)), TODAY)
    assert far.liquidity == "until_maturity"
    selic = classify(_asset("Tesouro Selic 2031", maturity_date=date(2031, 3, 1)), TODAY)
    assert selic.liquidity == "until_maturity"


def test_a_treasury_with_a_date_is_held_to_it_even_under_a_year():
    day_before = classify(_asset("Tesouro IPCA+ 2027", maturity_date=date(2027, 12, 12)), TODAY)
    assert day_before.liquidity == "until_maturity"
    selic = classify(_asset("Tesouro Selic 2027", maturity_date=date(2027, 3, 1)), TODAY)
    assert selic.asset_class == "rf_pos"
    assert selic.liquidity == "until_maturity"
    # No date: nothing to hold it to.
    assert classify(_asset("Tesouro IPCA+ sem data"), TODAY).liquidity == "liquid"
