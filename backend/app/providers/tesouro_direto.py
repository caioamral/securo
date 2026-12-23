from __future__ import annotations

import asyncio
import csv
import hashlib
import re
import tempfile
import threading
import time
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import IO, Optional

import requests

from app.core.app_clock import app_today

TESOURO_DIRETO_CSV_URL = (
    "https://www.tesourotransparente.gov.br/ckan/dataset/"
    "df56aa42-484a-4a59-8184-7676580c81e3/resource/"
    "796d2059-14e9-44e3-80c9-2d9e30b405c1/download/precotaxatesourodireto.csv"
)

TESOURO_SYMBOL_PREFIX = "TD"

# The official CSV carries years of daily history for every bond, so a fresh
# download + parse takes ~25s. Prices only change once per business day, so we
# cache the latest-per-bond snapshot in-process for several hours — long enough
# that as-you-type search stays warm through a session. Shared across provider
# instances since get_tesouro_direto_provider() returns a fresh one each call.
_CACHE_TTL_SECONDS = 6 * 60 * 60
_latest_cache: dict = {"ts": 0.0, "quotes": None}

# The file itself (about 15 MB), kept on disk for the same time, so filling in
# several bonds downloads it once. It is an unnamed temporary file, read line
# by line and never held in memory. One reader at a time: they share its position.
_file_cache: dict = {"ts": 0.0, "file": None, "encoding": "latin1"}
_file_lock = threading.Lock()
_CHUNK_BYTES = 256 * 1024
# Far above the file's size: a runaway answer stops instead of filling the disk.
_MAX_FILE_BYTES = 200 * 1024 * 1024


def tesouro_symbol_for(title_type: str, maturity_date: date) -> str:
    """Return a compact market-price symbol for a Tesouro Direto bond.

    Asset.ticker is limited to 32 chars, so we cannot store the full bond
    title. The short hash is derived from the normalized title and resolved
    against the official CSV together with maturity date.
    """
    digest = hashlib.sha1(_normalize(title_type).encode("utf-8")).hexdigest()[:8].upper()
    return f"{TESOURO_SYMBOL_PREFIX}:{digest}:{maturity_date.isoformat()}"

def is_tesouro_symbol(symbol: str | None) -> bool:
    return bool(symbol and symbol.upper().startswith(f"{TESOURO_SYMBOL_PREFIX}:"))

def parse_tesouro_symbol(symbol: str) -> tuple[str, date]:
    parts = (symbol or "").strip().upper().split(":", 2)
    if len(parts) != 3 or parts[0] != TESOURO_SYMBOL_PREFIX or not parts[1]:
        raise ValueError(f"invalid Tesouro Direto symbol: {symbol}")
    return parts[1], _parse_date(parts[2])



@dataclass(frozen=True)
class TesouroDiretoQuote:
    title_type: str
    maturity_date: date
    price_date: date
    pu_base: Decimal


def _normalize(value: str) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", text).strip().casefold()


def _header_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", _normalize(value))


def parse_brl_decimal(value: str) -> Decimal:
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("empty decimal")
    # Treasury CSV usually uses pt-BR format (15.130,10). Plain decimal is
    # accepted for tests and future endpoint changes.
    if "," in raw:
        raw = raw.replace(".", "").replace(",", ".")
    try:
        return Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"invalid decimal: {value}") from exc


def _parse_date(value: str) -> date:
    raw = str(value or "").strip()
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"invalid date: {value}")


class TesouroDiretoProvider:
    """Official Tesouro Transparente CSV provider.

    Tesouro Direto bonds do not have stable tickers, so prices are keyed by the
    pair (title type, maturity date). The official CSV includes historical rows;
    we keep the latest Data Base for each key.
    """

    def __init__(self, *, csv_text: str | None = None, url: str = TESOURO_DIRETO_CSV_URL) -> None:
        self._csv_text = csv_text
        self.url = url

    async def get_latest_price(self, title_type: str, maturity_date: date) -> Optional[TesouroDiretoQuote]:
        target = (_normalize(title_type), maturity_date)
        for quote in await self._latest_quotes():
            if (_normalize(quote.title_type), quote.maturity_date) == target:
                return quote
        return None

    async def get_latest_prices(
        self, keys: list[tuple[str, date]]
    ) -> dict[tuple[str, date], Optional[TesouroDiretoQuote]]:
        wanted = {(_normalize(t), m): (t, m) for t, m in keys}
        out: dict[tuple[str, date], Optional[TesouroDiretoQuote]] = {key: None for key in keys}
        for quote in await self._latest_quotes():
            original = wanted.get((_normalize(quote.title_type), quote.maturity_date))
            if original is not None:
                out[original] = quote
        return out

    async def get_available_bonds(self) -> list[TesouroDiretoQuote]:
        # Only bonds still open for investment — the CSV also lists long-matured
        # series that nobody should be adding as a current holding.
        today = app_today()
        bonds = [q for q in await self._latest_quotes() if q.maturity_date >= today]
        return sorted(bonds, key=lambda q: (q.title_type, q.maturity_date))

    async def get_quote_by_symbol(self, symbol: str) -> Optional[TesouroDiretoQuote]:
        try:
            title_hash, maturity_date = parse_tesouro_symbol(symbol)
        except ValueError:
            return None
        for quote in await self._latest_quotes():
            if quote.maturity_date != maturity_date:
                continue
            if tesouro_symbol_for(quote.title_type, quote.maturity_date).split(":")[1] == title_hash:
                return quote
        return None

    async def get_quotes_by_symbol(self, symbols: list[str]) -> dict[str, Optional[TesouroDiretoQuote]]:
        return {symbol.upper(): await self.get_quote_by_symbol(symbol) for symbol in symbols}

    async def _latest_quotes(self) -> list[TesouroDiretoQuote]:
        """Latest (most recent Data Base) quote per (title, maturity).

        Cached in-process for ``_CACHE_TTL_SECONDS`` to avoid re-downloading and
        re-parsing the full historical CSV on every quote/search/refresh.
        """
        if self._csv_text is not None:
            return self._build_latest(self._csv_text)
        now = time.monotonic()
        cached = _latest_cache["quotes"]
        if cached is not None and (now - _latest_cache["ts"]) < _CACHE_TTL_SECONDS:
            return cached
        quotes = await asyncio.to_thread(self._read_file, self._build_latest)
        _latest_cache["quotes"] = quotes
        _latest_cache["ts"] = now
        return quotes

    async def get_history(self, symbol: str) -> list[tuple[date, Decimal]]:
        """The bond's official price on every business day it was quoted, oldest first.

        Empty when the file has no such bond.
        """
        try:
            title_hash, maturity_date = parse_tesouro_symbol(symbol)
        except ValueError:
            return []

        def of_bond(lines: Iterable[str]) -> list[tuple[date, Decimal]]:
            prices: dict[date, Decimal] = {}
            for quote in self._iter_quotes(lines, maturity=maturity_date):
                if tesouro_symbol_for(quote.title_type, quote.maturity_date).split(":")[1] == title_hash:
                    prices[quote.price_date] = quote.pu_base
            return sorted(prices.items())

        if self._csv_text is not None:
            return of_bond(self._csv_text.splitlines())
        return await asyncio.to_thread(self._read_file, of_bond)

    def _build_latest(self, lines: str | Iterable[str]) -> list[TesouroDiretoQuote]:
        latest: dict[tuple[str, date], TesouroDiretoQuote] = {}
        for quote in self._iter_quotes(lines):
            key = (_normalize(quote.title_type), quote.maturity_date)
            if key not in latest or quote.price_date > latest[key].price_date:
                latest[key] = quote
        return list(latest.values())

    def find_price(
        self,
        title_type: str,
        maturity_date: date,
        *,
        csv_text: str | None = None,
    ) -> Optional[TesouroDiretoQuote]:
        target = (_normalize(title_type), maturity_date)
        latest: Optional[TesouroDiretoQuote] = None
        for quote in self._iter_quotes(csv_text or self._csv_text or ""):
            if (_normalize(quote.title_type), quote.maturity_date) != target:
                continue
            if latest is None or quote.price_date > latest.price_date:
                latest = quote
        return latest

    def find_price_by_symbol(
        self,
        symbol: str,
        *,
        csv_text: str | None = None,
    ) -> Optional[TesouroDiretoQuote]:
        try:
            title_hash, maturity_date = parse_tesouro_symbol(symbol)
        except ValueError:
            return None
        latest: Optional[TesouroDiretoQuote] = None
        for quote in self._iter_quotes(csv_text or self._csv_text or ""):
            if quote.maturity_date != maturity_date:
                continue
            if tesouro_symbol_for(quote.title_type, quote.maturity_date).split(":")[1] != title_hash:
                continue
            if latest is None or quote.price_date > latest.price_date:
                latest = quote
        return latest

    def list_latest_quotes(self, *, csv_text: str | None = None) -> list[TesouroDiretoQuote]:
        latest: dict[tuple[str, date], TesouroDiretoQuote] = {}
        for quote in self._iter_quotes(csv_text or self._csv_text or ""):
            key = (_normalize(quote.title_type), quote.maturity_date)
            if key not in latest or quote.price_date > latest[key].price_date:
                latest[key] = quote
        return sorted(latest.values(), key=lambda q: (q.title_type, q.maturity_date))

    def _read_file(self, read):
        """``read`` the official file's lines, downloading it when there is none recent."""
        with _file_lock:
            now = time.monotonic()
            if _file_cache["file"] is None or now - _file_cache["ts"] >= _CACHE_TTL_SECONDS:
                fresh, encoding = self._download()
                if _file_cache["file"] is not None:
                    _file_cache["file"].close()
                _file_cache.update(ts=now, file=fresh, encoding=encoding)
            file, encoding = _file_cache["file"], _file_cache["encoding"]
            file.seek(0)
            return read(line.decode(encoding, errors="replace") for line in file)

    def _download(self) -> tuple[IO[bytes], str]:
        file = tempfile.TemporaryFile()
        try:
            with requests.get(
                self.url,
                headers={"User-Agent": "Securo TesouroDiretoProvider"},
                timeout=30,
                stream=True,
            ) as response:
                response.raise_for_status()
                size = 0
                for chunk in response.iter_content(_CHUNK_BYTES):
                    size += len(chunk)
                    if size > _MAX_FILE_BYTES:
                        raise requests.RequestException("the Tesouro Direto file is larger than expected")
                    file.write(chunk)
                return file, response.encoding or "latin1"
        except BaseException:
            file.close()
            raise

    def _iter_quotes(
        self, text: str | Iterable[str], maturity: Optional[date] = None
    ) -> Iterator[TesouroDiretoQuote]:
        """The rows as quotes; with ``maturity``, only those of bonds due that day."""
        lines = iter(text.splitlines() if isinstance(text, str) else text)
        header = next((line for line in lines if line.strip()), None)
        if header is None:
            return
        dialect = csv.Sniffer().sniff(header, delimiters=";,\t")
        if maturity is not None:
            # Most rows are other bonds': they are dropped before being parsed.
            written = (maturity.strftime("%d/%m/%Y"), maturity.isoformat())
            lines = (line for line in lines if written[0] in line or written[1] in line)
        fieldnames = next(csv.reader([header], dialect=dialect))
        reader = csv.DictReader(lines, fieldnames=fieldnames, dialect=dialect)
        header_map = {_header_key(name): name for name in fieldnames}
        title_col = header_map.get("tipotitulo")
        maturity_col = header_map.get("datavencimento")
        price_date_col = header_map.get("database")
        pu_col = (
            header_map.get("pubasem\u00e3ha")
            or header_map.get("pubasemanh")
            or header_map.get("pubase")
        )
        # _header_key removes accents, so the real key is pubasemanh[a]. Keep a
        # fallback scan to avoid coupling to exact spelling.
        if not pu_col:
            for key, original in header_map.items():
                if key.startswith("pubase"):
                    pu_col = original
                    break
        if not (title_col and maturity_col and price_date_col and pu_col):
            return
        for row in reader:
            try:
                quote = TesouroDiretoQuote(
                    title_type=(row.get(title_col) or "").strip(),
                    maturity_date=_parse_date(row.get(maturity_col) or ""),
                    price_date=_parse_date(row.get(price_date_col) or ""),
                    pu_base=parse_brl_decimal(row.get(pu_col) or ""),
                )
            except ValueError:
                continue
            if maturity is None or quote.maturity_date == maturity:
                yield quote


def get_tesouro_direto_provider() -> TesouroDiretoProvider:
    return TesouroDiretoProvider()
