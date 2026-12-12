"""How the card screens read a row split across categories (ADR 0017):
subscriptions and habits (Assinaturas, Hábitos) and installments."""
from datetime import date
from decimal import Decimal

import pytest

from app.models.category import Category
from app.schemas.forecast import CardRecurringKindEnum
from app.schemas.transaction_category_line import (
    TransactionCategoryLineInput as Line,
    TransactionCategoryLinesInput as Lines,
)
from app.services import category_line_service
from app.services.card_recurring_service import detect_card_recurring
from tests.test_card_recurring import _card_workspace, _tx
import uuid


def _cat(user_id, ws, name):
    return Category(id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name=name)


async def _split(session, tx, *parts):
    await category_line_service.replace_lines(
        session, tx,
        Lines(share_type="exact", lines=[Line(category_id=c.id, amount=Decimal(a)) for c, a in parts]),
    )


@pytest.mark.asyncio
async def test_a_subscription_billed_as_a_split_row_keeps_its_main_category(session):
    user_id, ws, card, _ = await _card_workspace(session)
    leisure = _cat(user_id, ws, "Leisure")
    work = _cat(user_id, ws, "Work")
    session.add_all([leisure, work])
    rows = [_tx(user_id, ws, card, "NETFLIX.COM", "44.90", date(2026, m, 17)) for m in range(1, 7)]
    session.add_all(rows)
    await session.flush()
    for row in rows:
        await _split(session, row, (leisure, "34.90"), (work, "10.00"))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 7, 1))

    [netflix] = [i for i in result.items if i.kind == CardRecurringKindEnum.SUBSCRIPTION]
    assert netflix.category_id == leisure.id


@pytest.mark.asyncio
async def test_a_habit_adds_its_split_rows_by_part(session):
    user_id, ws, card, _ = await _card_workspace(session)
    transport = _cat(user_id, ws, "Transport")
    work = _cat(user_id, ws, "Work")
    session.add_all([transport, work])
    rows = []
    for m in range(1, 7):
        for day in (3, 9, 15, 22):
            rows.append(
                _tx(user_id, ws, card, "DL*UberRides", f"{20 + day + m}.00", date(2026, m, day),
                    category_id=transport.id)
            )
    session.add_all(rows)
    await session.flush()
    for row in rows[:4]:
        half = Decimal(row.amount) / 2
        await _split(session, row, (transport, str(half)), (work, str(half)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 7, 1))

    [uber] = [i for i in result.items if i.kind == CardRecurringKindEnum.HABIT]
    totals = {t.category_id: t.amount for t in uber.category_totals}
    assert None not in totals
    assert abs(sum(totals.values()) - uber.annual_cost) <= Decimal("0.02")
    # Four charges were half work: the rest stayed in transport.
    assert totals[work.id] == sum((Decimal(r.amount) / 2 for r in rows[:4]), Decimal("0")).quantize(Decimal("0.01"))


@pytest.mark.asyncio
async def test_an_installment_purchase_split_across_categories_is_shared_in_the_budget(
    session, test_user, test_workspace, test_categories
):
    from tests.test_budget_suggestions_installments import TARGET, _account, _row
    from app.services.installment_overview_service import budget_installments, installment_overview
    from datetime import timedelta

    card = await _account(session, test_user, "Card", "credit_card")
    home, health = test_categories[0], test_categories[1]
    rows = [
        _row(test_user, card, home, "100.00", TARGET - timedelta(days=30 * (3 - n)), "SOFA LOJA", n, 6)
        for n in (1, 2, 3)
    ]
    for r in rows:
        r.workspace_id = test_workspace.id
    session.add_all(rows)
    await session.flush()
    latest = rows[-1]
    await category_line_service.replace_lines(
        session, latest,
        Lines(share_type="exact", lines=[Line(category_id=home.id, amount=Decimal("75.00")), Line(category_id=health.id, amount=Decimal("25.00"))]),
    )
    await session.commit()

    got = await budget_installments(session, test_workspace.id, TARGET, "BRL", TARGET)

    assert got.month[home.id].amount == Decimal("75.00")
    assert got.month[health.id].amount == Decimal("25.00")
    overview = await installment_overview(session, test_workspace.id, TARGET)
    assert [p.category_id for p in overview.purchases] == [home.id]
