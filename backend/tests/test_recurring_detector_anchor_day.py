"""A detected monthly record anchors on the day its charges fall on now, not
on the day of the first one seen (a rent that drifted from the 12th to the
15th used to start at the 12th and skip the month it was found in)."""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.models.account import Account
from app.models.transaction import Transaction
from app.models.workspace import Workspace
from app.services import recurring_detection_service
from app.services.recurring_detector_service import detect_recurring_patterns

# Aug 12 .. Nov 17: the first charge is on the 12th, the usual day is the 15th.
DAYS = [date(2026, 6, 16), date(2026, 7, 13), date(2026, 8, 12), date(2026, 9, 14), date(2026, 10, 15), date(2026, 11, 17)]


async def _seed(session, days):
    user_id = uuid.uuid4()
    ws = Workspace(id=uuid.uuid4(), name="Anchor", default_currency="BRL")
    session.add(ws)
    await session.flush()
    acc = Account(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Conta", type="checking",
        balance=Decimal("0"), currency="BRL",
    )
    session.add(acc)
    await session.flush()
    for d in days:
        session.add(
            Transaction(
                id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, account_id=acc.id,
                description="Pix recebido ALUGUEL IMOVEIS", payee="ALUGUEL IMOVEIS",
                amount=Decimal("3720.00"), amount_primary=Decimal("3720.00"), currency="BRL",
                date=d, effective_date=d, type="credit", source="sync", status="posted",
            )
        )
    await session.commit()
    return ws


@pytest.mark.asyncio
async def test_anchor_day_is_the_usual_day_of_the_latest_charges(session):
    ws = await _seed(session, DAYS)
    result = await detect_recurring_patterns(session, ws.id, min_occurrences=3, reference_date=date(2026, 12, 14))
    (item,) = [i for i in result.items if "ALUGUEL" in i.merchant_name.upper()]
    assert item.anchor_day == 15
    # Still ahead of today, in the month the record is found in.
    assert item.next_expected_date == date(2026, 12, 15)


@pytest.mark.asyncio
async def test_a_detected_record_keeps_the_anchor_day_and_its_start_month(session):
    ws = await _seed(session, DAYS)
    result = await detect_recurring_patterns(session, ws.id, min_occurrences=3, reference_date=date(2026, 12, 14))
    item = next(i for i in result.items if "ALUGUEL" in i.merchant_name.upper())
    user_id = (await session.get(Workspace, ws.id)) and uuid.uuid4()
    record = await recurring_detection_service._insert(
        session, ws.id, item, "k", "credit", "monthly", Decimal("3720.00"), "BRL", user_id, None,
    )
    assert record is not None
    assert record.day_of_month == 15
    assert record.start_date == record.next_occurrence == date(2026, 12, 15)
