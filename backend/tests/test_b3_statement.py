"""The B3 investor's statement read into orders, and landing on a bank-synced holding (ADR 0167)."""
import io
import uuid
import zipfile
from datetime import date
from decimal import Decimal
from xml.sax.saxutils import escape

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import Asset
from app.models.asset_transaction import AssetTransaction
from app.services import asset_import_service, b3_statement

HEAD = ['Entrada/Saída', 'Data', 'Movimentação', 'Produto', 'Instituição', 'Quantidade', 'Preço unitário', 'Valor da Operação']
BROKER = 'XP INVESTIMENTOS CCTVM S/A'


def _xlsx(*rows: tuple) -> bytes:
    """A one-sheet workbook with inline strings, as small as a reader needs."""
    def cell(ref: str, value) -> str:
        return f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(value))}</t></is></c>'

    body = ''
    for r, row in enumerate([HEAD, *rows], start=1):
        body += f'<row r="{r}">' + ''.join(cell(f'{chr(65 + c)}{r}', v) for c, v in enumerate(row)) + '</row>'
    sheet = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        + body + '</sheetData></worksheet>'
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('xl/worksheets/sheet1.xml', sheet)
    return out.getvalue()


def _row(side, day, movement, product, qty, price='-'):
    return (side, day, movement, product, BROKER, qty, price, '-')


def test_trades_bonus_fraction_and_split_become_orders():
    content = _xlsx(
        _row('Credito', '10/01/2024', 'Transferência - Liquidação', 'BBAS3 - BANCO DO BRASIL S/A', 13, 25.5),
        _row('Credito', '17/04/2024', 'Desdobro', 'BBAS3 - BANCO DO BRASIL S/A', 13),
        _row('Debito', '20/05/2024', 'Transferência - Liquidação', 'BBAS3 - BANCO DO BRASIL S/A', 6, 27),
        _row('Credito', '22/04/2025', 'Bonificação em Ativos', 'ALUP11 - ALUPAR INVESTIMENTO S/A', 2),
        _row('Credito', '10/03/2026', 'Leilão de Fração', 'ITUB4 - ITAU UNIBANCO HOLDING S.A', 0.01, 48.13),
    )
    orders, errors, _ = b3_statement.parse_b3_movements(content)
    assert errors == []
    by_row = {o.row: o for o in orders}
    assert by_row[2].kind == 'buy'
    # 13 held, 13 more arrive: a 2-for-1 split, so the buy before it is restated
    # in today's units (26 at half the price) and no split order is written.
    assert (by_row[2].quantity, by_row[2].price) == (Decimal('26'), Decimal('12.75'))
    assert 3 not in by_row
    assert (by_row[4].kind, by_row[4].quantity) == ('sell', Decimal('6'))  # after the split: not restated
    assert (by_row[5].kind, by_row[5].price) == ('buy', Decimal('0'))
    assert (by_row[6].kind, by_row[6].quantity) == ('sell', Decimal('0.01'))
    assert all(o.external_id for o in orders)


def test_payouts_snapshots_transfers_and_fixed_income_are_not_orders():
    content = _xlsx(
        _row('Credito', '01/12/2026', 'Juros Sobre Capital Próprio', 'ITUB4 - ITAU UNIBANCO HOLDING S.A', 69, 0.018),
        _row('Credito', '02/09/2026', 'Atualização', 'BBAS3 - BANCO DO BRASIL S/A', 56),
        _row('Credito', '10/09/2026', 'Transferência', 'ALUP11 - ALUPAR INVESTIMENTOS S/A', 52),
        _row('Credito', '28/09/2026', 'Compra', 'Tesouro Selic 2031', 1.73, 19901.38),
    )
    assert b3_statement.parse_b3_movements(content)[:2] == ([], [])


def test_a_reverse_split_ratio_is_deduced_from_the_units_and_the_fraction():
    content = _xlsx(
        _row('Credito', '01/02/2025', 'Transferência - Liquidação', 'TIMS3 - TIM S.A.', 88, 14),
        _row('Credito', '04/07/2025', 'Grupamento', 'TIMS3 - TIM S.A.', 0.88),
        _row('Debito', '04/07/2025', 'Fração em Ativos', 'TIMS3 - TIM S.A.', 0.88),
        _row('Credito', '23/07/2025', 'Leilão de Fração', 'TIMS3 - TIM S.A.', 0.88, 2065.719),
    )
    orders, errors, _ = b3_statement.parse_b3_movements(content)
    assert errors == []
    # 88 units at 14 become 0.88 at 1400 (100 to 1); the auction then sells it all.
    assert [(o.kind, o.quantity, o.price) for o in orders] == [
        ('buy', Decimal('0.88'), Decimal('1400')), ('sell', Decimal('0.88'), Decimal('2065.719')),
    ]


def test_a_ratio_that_fits_no_usual_one_is_reported():
    content = _xlsx(
        _row('Credito', '01/02/2025', 'Transferência - Liquidação', 'TIMS3 - TIM S.A.', 88, 14),
        _row('Credito', '04/07/2025', 'Grupamento', 'TIMS3 - TIM S.A.', 0.5),
    )
    orders, errors, _ = b3_statement.parse_b3_movements(content)
    assert [(e.reason, e.ticker) for e in errors] == [('unsupported_movement', 'TIMS3.SA')]
    assert len(orders) == 1


def test_a_renamed_code_lands_on_the_one_in_use_today():
    content = _xlsx(
        _row('Credito', '01/02/2021', 'Transferência - Liquidação', 'VVAR3 - VIA VAREJO S.A.', 380, 10),
        _row('Debito', '21/02/2022', 'Transferência - Liquidação', 'VIIA3 - GRUPO CASAS BAHIA', 380, 4),
    )
    orders, errors, _ = b3_statement.parse_b3_movements(content)
    assert errors == [] and {o.ticker for o in orders} == {'BHIA3.SA'}


def test_subscription_rights_that_were_not_exercised_move_no_units():
    content = _xlsx(
        _row('Credito', '05/07/2025', 'Direito de Subscrição', 'OIBR1 - OI S.A', 2),
        _row('Debito', '20/07/2025', 'Direitos de Subscrição - Não Exercido', 'OIBR1 - OI S.A', 2),
        _row('Credito', '03/12/2025', 'Cessão de Direitos', 'VULC1 - VULCABRAS S.A.', 7),
        _row('Debito', '21/03/2022', 'Transferência - Liquidação', 'OIBR1 - OI S.A', 2, 0.65),
    )
    assert b3_statement.parse_b3_movements(content)[:2] == ([], [])


def test_an_exercised_right_changes_units_and_is_reported_by_its_row():
    content = _xlsx(
        _row('Debito', '20/07/2025', 'Direitos de Subscrição - Exercido', 'OIBR1 - OI S.A', 2),
    )
    orders, errors, _ = b3_statement.parse_b3_movements(content)
    assert orders == []
    assert [(e.row, e.reason, e.ticker) for e in errors] == [(2, 'unsupported_movement', 'OIBR1.SA')]


def test_shares_back_from_a_loan_take_the_price_of_the_same_days_sale():
    content = _xlsx(
        _row('Credito', '01/01/2020', 'Transferência - Liquidação', 'PETR4 - PETROBRAS', 100, 20),
        _row('Credito', '19/08/2020', 'Transferência - Liquidação', 'PETR4 - PETROBRAS', 100),
        _row('Debito', '19/08/2020', 'Transferência - Liquidação', 'PETR4 - PETROBRAS', 100, 22.55),
    )
    orders, errors, _ = b3_statement.parse_b3_movements(content)
    assert errors == []
    assert [(o.kind, o.price) for o in orders if o.date == date(2020, 8, 19)] == [
        ('buy', Decimal('22.55')), ('sell', Decimal('22.55')),
    ]


def test_a_file_that_is_not_the_statement_is_refused():
    with pytest.raises(ValueError):
        b3_statement.parse_b3_movements(b'PK\x03\x04 not really')
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('xl/worksheets/sheet1.xml', '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData/></worksheet>')
    with pytest.raises(ValueError):
        b3_statement.parse_b3_movements(out.getvalue())


@pytest.mark.asyncio
async def test_the_orders_land_on_a_stock_the_bank_synced_and_keep_its_units(
    session: AsyncSession, test_user, test_workspace, test_connection
):
    synced = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name='Petrobras PN',
        type='stock', currency='BRL', valuation_method='manual', ticker='PETR4.SA', units=Decimal('40'),
        connection_id=test_connection.id, source='pluggy',
    )
    session.add(synced)
    await session.commit()
    content = _xlsx(
        _row('Credito', '01/06/2024', 'Transferência - Liquidação', 'PETR4 - PETROBRAS', 40, 38),
    )
    orders, _, _ = b3_statement.parse_b3_movements(content)

    summary = await asset_import_service.import_orders(session, test_workspace.id, test_user.id, orders)

    assert (summary['imported'], summary['holdings_matched'], summary['holdings_created']) == (1, 1, 0)
    await session.refresh(synced)
    assert synced.units == Decimal('40')  # the bank's count stays
    ledger = (await session.execute(select(AssetTransaction).where(AssetTransaction.asset_id == synced.id))).scalars().all()
    assert len(ledger) == 1

    again = await asset_import_service.import_orders(session, test_workspace.id, test_user.id, orders)
    assert again['imported'] == 0  # the same file twice adds nothing
