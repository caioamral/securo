from __future__ import annotations

from datetime import date
from decimal import Decimal

import asyncio

import pytest
import requests

from app.providers import tesouro_direto
from app.providers.tesouro_direto import TesouroDiretoProvider, parse_brl_decimal, tesouro_symbol_for


CSV = """Tipo Titulo;Data Vencimento;Data Base;Taxa Compra Manha;Taxa Venda Manha;PU Compra Manha;PU Venda Manha;PU Base Manha
Tesouro Selic;01/03/2029;17/06/2026;0,01;0,02;15120,00;15129,00;15.123,45
Tesouro Selic;01/03/2029;18/06/2026;0,01;0,02;15125,00;15135,00;15.130,10
Tesouro IPCA+;15/05/2035;18/06/2026;6,10;6,20;4320,00;4322,00;4.321,99
"""


def test_parse_brl_decimal_accepts_brazilian_and_plain_formats():
    assert parse_brl_decimal("15.130,10") == Decimal("15130.10")
    assert parse_brl_decimal("15130,10") == Decimal("15130.10")
    assert parse_brl_decimal("15130.10") == Decimal("15130.10")


def test_find_price_matches_title_type_and_maturity_with_latest_price_date():
    provider = TesouroDiretoProvider(csv_text=CSV)

    quote = provider.find_price(" tesouro selic ", date(2029, 3, 1))

    assert quote is not None
    assert quote.title_type == "Tesouro Selic"
    assert quote.maturity_date == date(2029, 3, 1)
    assert quote.price_date == date(2026, 6, 18)
    assert quote.pu_base == Decimal("15130.10")


def test_find_price_returns_none_for_missing_bond():
    provider = TesouroDiretoProvider(csv_text=CSV)

    assert provider.find_price("Tesouro Prefixado", date(2031, 1, 1)) is None


def test_list_latest_quotes_deduplicates_by_title_and_maturity():
    provider = TesouroDiretoProvider(csv_text=CSV)

    quotes = provider.list_latest_quotes()

    assert [(q.title_type, q.maturity_date, q.price_date, q.pu_base) for q in quotes] == [
        ("Tesouro IPCA+", date(2035, 5, 15), date(2026, 6, 18), Decimal("4321.99")),
        ("Tesouro Selic", date(2029, 3, 1), date(2026, 6, 18), Decimal("15130.10")),
    ]


def test_find_price_by_symbol_resolves_compact_market_price_symbol():
    provider = TesouroDiretoProvider(csv_text=CSV)
    symbol = tesouro_symbol_for("Tesouro Selic", date(2029, 3, 1))

    quote = provider.find_price_by_symbol(symbol)

    assert symbol.startswith("TD:")
    assert len(symbol) <= 32
    assert quote is not None
    assert quote.title_type == "Tesouro Selic"
    assert quote.pu_base == Decimal("15130.10")


def test_history_lists_one_bonds_official_prices_oldest_first():
    history = asyncio.run(
        TesouroDiretoProvider(csv_text=CSV).get_history(tesouro_symbol_for("Tesouro Selic", date(2029, 3, 1)))
    )
    assert history == [(date(2026, 6, 17), Decimal("15123.45")), (date(2026, 6, 18), Decimal("15130.10"))]
    # Another title due the same day is another bond.
    other = tesouro_symbol_for("Tesouro Prefixado", date(2029, 3, 1))
    assert asyncio.run(TesouroDiretoProvider(csv_text=CSV).get_history(other)) == []


class _Answer:
    encoding = "latin1"

    def __init__(self, body: bytes) -> None:
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def raise_for_status(self) -> None:
        pass

    def iter_content(self, size: int):
        for start in range(0, len(self.body), 50):
            yield self.body[start:start + 50]


@pytest.fixture
def no_file(monkeypatch):
    cache = {"ts": 0.0, "file": None, "encoding": "latin1"}
    monkeypatch.setattr(tesouro_direto, "_file_cache", cache)
    monkeypatch.setattr(tesouro_direto, "_latest_cache", {"ts": 0.0, "quotes": None})
    yield
    if cache["file"] is not None:
        cache["file"].close()


def test_the_file_is_streamed_once_for_every_bond(monkeypatch, no_file):
    calls = []

    def get(url, **kwargs):
        calls.append(kwargs["stream"])
        return _Answer(CSV.encode("latin1"))

    monkeypatch.setattr(requests, "get", get)

    async def read():
        provider = TesouroDiretoProvider()
        selic = await provider.get_history(tesouro_symbol_for("Tesouro Selic", date(2029, 3, 1)))
        ipca = await provider.get_history(tesouro_symbol_for("Tesouro IPCA+", date(2035, 5, 15)))
        return len(selic), len(ipca), len(await provider._latest_quotes())

    assert asyncio.run(read()) == (2, 1, 2)
    assert calls == [True]


def test_a_failed_download_is_not_kept(monkeypatch, no_file):
    def fail(url, **kwargs):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(requests, "get", fail)
    symbol = tesouro_symbol_for("Tesouro Selic", date(2029, 3, 1))
    with pytest.raises(requests.RequestException):
        asyncio.run(TesouroDiretoProvider().get_history(symbol))
    monkeypatch.setattr(requests, "get", lambda url, **kwargs: _Answer(CSV.encode("latin1")))
    assert len(asyncio.run(TesouroDiretoProvider().get_history(symbol))) == 2
