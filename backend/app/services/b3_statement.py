"""Read the B3 investor's statement (Extrato > Movimentação, an .xlsx) into the
orders the asset importer already understands (ADR 0167).

Only what moves units of a listed ticker becomes an order: the settled trades
("Transferência - Liquidação": credit is a buy, debit is a sell), the shares a
bonus issue adds (a buy at no cost), the auction of a fraction (a sell) and a
stock split, whose ratio is worked out from the units held the day before.
Payouts are left alone, they already come from the account credits (ADR 0139);
so are the position snapshots ("Atualização"), transfers between brokers and
fixed income. A reverse split's ratio is deduced from the units held and the
fraction the statement credits, and accepted only when one usual ratio fits.
Splits and reverse splits are not written as split orders (a holding a bank
syncs refuses them): the trades before them are restated in today's units,
which gives the same position and the same average price. A movement that
changes units and cannot be read safely (an exercised subscription right, a
ratio that fits no usual one) is reported by its row instead of
guessed.

No spreadsheet library: an .xlsx is a zip of XML, and this one sheet is plain.
"""
from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from fractions import Fraction
from typing import Optional
from xml.etree import ElementTree

from app.schemas.asset_import import AssetImportRowError, AssetOrderImport

_NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
_HEADERS = ['Entrada/Saída', 'Data', 'Movimentação', 'Produto', 'Instituição', 'Quantidade', 'Preço unitário', 'Valor da Operação']
# A listed ticker: four letters and one or two digits, then " - name".
_TICKER = re.compile(r'^([A-Z]{4}\d{1,2})\s*-\s*')

#: Movements that change units and cannot be read safely from the file alone.
_UNSUPPORTED: set[str] = set()

#: A subscription right (OIBR1, VULC1: four letters and a 1 or 2) is an
#: instrument of its own, not a holding: granted, left to expire, assigned or
#: sold, it moves no units of the share. Only an exercised right would, and that
#: one is reported.
_RIGHT = re.compile(r'^[A-Z]{4}[12]$')


#: Codes the exchange renamed or converted one for one, to the one in use today,
#: so a position's history sits on the holding that has it now.
ALIASES = {'VVAR3': 'BHIA3', 'VIIA3': 'BHIA3', 'CPLE6': 'CPLE3'}

#: Ratios a reverse split is tried against.
_GROUP_RATIOS = (2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50, 100, 200, 250, 500, 1000)


def _rescale(orders: list[AssetOrderImport], ticker: str, ratio: Fraction) -> list[AssetOrderImport]:
    """The ticker's orders so far, restated after units became `ratio` times as many."""
    new, old = Decimal(ratio.numerator), Decimal(ratio.denominator)
    return [
        o.model_copy(update={'quantity': o.quantity * new / old, 'price': o.price * old / new})
        if o.ticker == ticker else o
        for o in orders
    ]


def is_xlsx(content: bytes) -> bool:
    return content[:4] == b'PK\x03\x04'


def _norm(value: str) -> str:
    import unicodedata
    plain = unicodedata.normalize('NFKD', value or '').encode('ascii', 'ignore').decode()
    return plain.strip().lower()


def _read_rows(content: bytes) -> list[list[Optional[str]]]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile as exc:
        raise ValueError('not a spreadsheet') from exc
    shared: list[str] = []
    if 'xl/sharedStrings.xml' in archive.namelist():
        root = ElementTree.fromstring(archive.read('xl/sharedStrings.xml'))
        shared = [''.join(t.text or '' for t in si.iter(f"{{{_NS['m']}}}t")) for si in root.findall('m:si', _NS)]
    sheet = next((n for n in sorted(archive.namelist()) if n.startswith('xl/worksheets/sheet')), None)
    if sheet is None:
        raise ValueError('no sheet in the file')
    rows: list[list[Optional[str]]] = []
    for row in ElementTree.fromstring(archive.read(sheet)).iter(f"{{{_NS['m']}}}row"):
        cells: dict[int, Optional[str]] = {}
        for cell in row.findall('m:c', _NS):
            ref = cell.get('r') or ''
            letters = re.match(r'[A-Z]+', ref)
            if not letters:
                continue
            column = 0
            for ch in letters.group():
                column = column * 26 + ord(ch) - 64
            value = cell.find('m:v', _NS)
            inline = cell.find('m:is', _NS)
            if cell.get('t') == 's' and value is not None:
                cells[column - 1] = shared[int(value.text or '')]
            elif inline is not None:
                cells[column - 1] = ''.join(t.text or '' for t in inline.iter(f"{{{_NS['m']}}}t"))
            else:
                cells[column - 1] = value.text if value is not None else None
        width = max(cells, default=-1) + 1
        rows.append([cells.get(i) for i in range(width)])
    return rows


def _number(raw: Optional[str]) -> Optional[Decimal]:
    if raw is None or raw.strip() in ('', '-'):
        return None
    try:
        return Decimal(raw.strip())
    except InvalidOperation:
        return None


def _date(raw: Optional[str]):
    text = (raw or '').strip()
    try:
        return datetime.strptime(text, '%d/%m/%Y').date()
    except ValueError:
        return None


def parse_b3_movements(content: bytes, only_held: bool = False) -> tuple[list[AssetOrderImport], list[AssetImportRowError], list[str]]:
    """The same triple `parse_orders_csv` returns: orders, row errors, the headers.

    `only_held` keeps only the tickers still held after the whole file, leaving
    out the ones already sold in full (and so their realised gain).
    """
    rows = _read_rows(content)
    if not rows or [(_norm(h or '')) for h in rows[0][:8]] != [_norm(h) for h in _HEADERS]:
        raise ValueError('not a B3 movement statement')

    # Oldest first, so a split sees the units held before it.
    parsed = []
    for index, row in enumerate(rows[1:], start=2):
        row = row + [None] * (8 - len(row))
        parsed.append((index, row))
    # Within a day the file lists the later movement first.
    parsed.sort(key=lambda item: (_date(item[1][1]) or datetime.max.date(), -item[0]))

    orders: list[AssetOrderImport] = []
    errors: list[AssetImportRowError] = []
    held: dict[str, Decimal] = {}
    seen: dict[tuple, int] = {}
    for index, row in parsed:
        side, raw_date, movement, product, _broker, raw_qty, raw_price, _value = row[:8]
        found = _TICKER.match((product or '').strip())
        if not found:
            continue  # fixed income, options, funds without a ticker: not read here
        ticker = ALIASES.get(found.group(1), found.group(1))
        kind_word = _norm(movement or '')
        when = _date(raw_date)
        credit = _norm(side or '') == 'credito'
        quantity = _number(raw_qty)
        price = _number(raw_price)
        name = (product or '').split('-', 1)[1].strip() if '-' in (product or '') else None

        if _RIGHT.match(ticker):
            if kind_word == 'direitos de subscricao - exercido':
                errors.append(AssetImportRowError(row=index, reason='unsupported_movement', ticker=ticker, detail=(movement or '').strip()))
            continue
        if kind_word in _UNSUPPORTED:
            errors.append(AssetImportRowError(row=index, reason='unsupported_movement', ticker=ticker, detail=(movement or '').strip()))
            continue
        if kind_word not in ('transferencia - liquidacao', 'leilao de fracao', 'bonificacao em ativos', 'desdobro', 'grupamento'):
            continue  # Anything else (payouts, snapshots, transfers, fraction debits) is not an order.
        if when is None:
            errors.append(AssetImportRowError(row=index, reason='invalid_date', ticker=ticker))
            continue
        if quantity is None or quantity <= 0:
            errors.append(AssetImportRowError(row=index, reason='invalid_quantity', ticker=ticker))
            continue

        if kind_word == 'transferencia - liquidacao':
            if price is None and credit:
                # Shares back from a stock loan settle with no price. They are
                # priced at the same day's sale of the same quantity when there
                # is one, which leaves the cost where it was.
                price = next(
                    (o.price for o in orders if o.ticker == ticker and o.date == when and o.kind == 'sell' and o.quantity == quantity),
                    None,
                )
                if price is None:
                    price = next(
                        (_number(r[6]) for _, r in parsed
                         if (r[3] or '').startswith(ticker) and _date(r[1]) == when and _norm(r[0] or '') == 'debito'
                         and _norm(r[2] or '') == 'transferencia - liquidacao' and _number(r[5]) == quantity and _number(r[6]) is not None),
                        None,
                    )
            if price is None or price < 0:
                errors.append(AssetImportRowError(
                    row=index, reason='unsupported_movement', ticker=ticker, detail=(movement or '').strip(),
                ))
                continue
            kind = 'buy' if credit else 'sell'
            key = (ticker, when, kind, quantity, price)
            seen[key] = seen.get(key, 0) + 1
            orders.append(AssetOrderImport(
                row=index, ticker=ticker, date=when, kind=kind, quantity=quantity, price=price, name=name,
                notes='B3',
                external_id=f'b3:{when.isoformat()}:{ticker}:{kind}:{quantity}:{price}:{seen[key]}',
            ))
            held[ticker] = held.get(ticker, Decimal(0)) + (quantity if credit else -quantity)
        elif kind_word == 'leilao de fracao' and credit:
            if price is None or price < 0:
                errors.append(AssetImportRowError(row=index, reason='invalid_price', ticker=ticker))
                continue
            # A fraction rounded to cents by the exchange can exceed the exact one.
            here = held.get(ticker, Decimal(0))
            if here > 0 and 0 < quantity - here <= Decimal('0.01'):
                quantity = here
            key = (ticker, when, 'sell', quantity, price)
            seen[key] = seen.get(key, 0) + 1
            orders.append(AssetOrderImport(
                row=index, ticker=ticker, date=when, kind='sell', quantity=quantity, price=price, name=name,
                notes='B3 · leilão de fração',
                external_id=f'b3:{when.isoformat()}:{ticker}:fraction:{quantity}:{price}:{seen[key]}',
            ))
            held[ticker] = held.get(ticker, Decimal(0)) - quantity
        elif kind_word == 'bonificacao em ativos' and credit:
            orders.append(AssetOrderImport(
                row=index, ticker=ticker, date=when, kind='buy', quantity=quantity, price=Decimal(0), name=name,
                notes='B3 · bonificação',
                external_id=f'b3:{when.isoformat()}:{ticker}:bonus:{quantity}',
            ))
            held[ticker] = held.get(ticker, Decimal(0)) + quantity
        elif kind_word == 'desdobro' and credit:
            before = held.get(ticker, Decimal(0))
            if before <= 0:
                errors.append(AssetImportRowError(row=index, reason='unsupported_movement', ticker=ticker, detail=(movement or '').strip()))
                continue
            ratio = Fraction(before + quantity) / Fraction(before)
            orders = _rescale(orders, ticker, ratio)
            held[ticker] = before + quantity
        elif kind_word == 'grupamento' and credit:
            before = held.get(ticker, Decimal(0))
            fits = [
                r for r in _GROUP_RATIOS
                if before > 0 and (before / r).quantize(Decimal('0.01'), ROUND_HALF_UP) == quantity
            ]
            if len(fits) != 1:
                errors.append(AssetImportRowError(row=index, reason='unsupported_movement', ticker=ticker, detail=(movement or '').strip()))
                continue
            orders = _rescale(orders, ticker, Fraction(1, fits[0]))
            held[ticker] = before / fits[0]
    if only_held:
        still = {t for t, units in held.items() if units > 0}
        orders = [o for o in orders if o.ticker in still]
        errors = [e for e in errors if e.ticker in still]
    # The price provider and the holdings a bank sync creates carry the B3
    # suffix (PETR4.SA); without it nothing matches and every row is refused.
    orders = [o.model_copy(update={'ticker': f'{o.ticker}.SA'}) for o in orders]
    errors = [e.model_copy(update={'ticker': f'{e.ticker}.SA'}) if e.ticker else e for e in errors]
    return sorted(orders, key=lambda o: o.row), errors, list(_HEADERS)
