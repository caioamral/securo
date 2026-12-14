"""Read the B3 investor's statement (Extrato > Movimentação, an .xlsx) into the
orders the asset importer already understands (ADR 0167).

Only what moves units of a listed ticker becomes an order: the settled trades
("Transferência - Liquidação": credit is a buy, debit is a sell), the shares a
bonus issue adds (a buy at no cost), the auction of a fraction (a sell) and a
stock split, whose ratio is worked out from the units held the day before.
Payouts are left alone, they already come from the account credits (ADR 0139);
so are the position snapshots ("Atualização"), transfers between brokers and
fixed income. A movement that changes units and cannot be read safely (a
reverse split, a conversion, a subscription right) is reported by its row
instead of guessed.

No spreadsheet library: an .xlsx is a zip of XML, and this one sheet is plain.
"""
from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime
from decimal import Decimal, InvalidOperation
from math import gcd
from typing import Optional
from xml.etree import ElementTree

from app.schemas.asset_import import AssetImportRowError, AssetOrderImport

_NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
_HEADERS = ['Entrada/Saída', 'Data', 'Movimentação', 'Produto', 'Instituição', 'Quantidade', 'Preço unitário', 'Valor da Operação']
# A listed ticker: four letters and one or two digits, then " - name".
_TICKER = re.compile(r'^([A-Z]{4}\d{1,2})\s*-\s*')

#: Movements that change units and cannot be read safely from the file alone.
_UNSUPPORTED = {
    'grupamento', 'direito de subscricao', 'direitos de subscricao - nao exercido',
    'direitos de subscricao - exercido', 'cessao de direitos', 'cessao de direitos - solicitada',
}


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
                cells[column - 1] = shared[int(value.text)]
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


def parse_b3_movements(content: bytes) -> tuple[list[AssetOrderImport], list[AssetImportRowError], list[str]]:
    """The same triple `parse_orders_csv` returns: orders, row errors, the headers."""
    rows = _read_rows(content)
    if not rows or [(_norm(h or '')) for h in rows[0][:8]] != [_norm(h) for h in _HEADERS]:
        raise ValueError('not a B3 movement statement')

    # Oldest first, so a split sees the units held before it.
    parsed = []
    for index, row in enumerate(rows[1:], start=2):
        row = row + [None] * (8 - len(row))
        parsed.append((index, row))
    parsed.sort(key=lambda item: (_date(item[1][1]) or datetime.max.date(), item[0]))

    orders: list[AssetOrderImport] = []
    errors: list[AssetImportRowError] = []
    held: dict[str, Decimal] = {}
    seen: dict[tuple, int] = {}
    for index, row in parsed:
        side, raw_date, movement, product, _broker, raw_qty, raw_price, _value = row[:8]
        found = _TICKER.match((product or '').strip())
        if not found:
            continue  # fixed income, options, funds without a ticker: not read here
        ticker = found.group(1)
        kind_word = _norm(movement or '')
        when = _date(raw_date)
        credit = _norm(side or '') == 'credito'
        quantity = _number(raw_qty)
        price = _number(raw_price)
        name = (product or '').split('-', 1)[1].strip() if '-' in (product or '') else None

        if kind_word in _UNSUPPORTED:
            errors.append(AssetImportRowError(row=index, reason='unsupported_movement', ticker=ticker, detail=(movement or '').strip()))
            continue
        if kind_word in ('transferencia - liquidacao', 'leilao de fracao', 'bonificacao em ativos', 'desdobro'):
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
            if before <= 0 or before != before.to_integral_value() or quantity != quantity.to_integral_value():
                errors.append(AssetImportRowError(row=index, reason='unsupported_movement', ticker=ticker, detail=(movement or '').strip()))
                continue
            after = int(before + quantity)
            old = int(before)
            divisor = gcd(after, old)
            orders.append(AssetOrderImport(
                row=index, ticker=ticker, date=when, kind='split', quantity=Decimal(0), price=Decimal(0), name=name,
                notes='B3 · desdobramento', old_units=old // divisor, new_units=after // divisor,
                external_id=f'b3:{when.isoformat()}:{ticker}:split:{after}:{old}',
            ))
            held[ticker] = Decimal(after)
        # Anything else (payouts, snapshots, transfers, fraction debits) is not an order.
    return sorted(orders, key=lambda o: o.row), errors, list(_HEADERS)
