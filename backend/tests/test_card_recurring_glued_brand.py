"""A seller one bank prints as one word ("PETFOODSFS SAO FRANCISCO BRA") and
another line prints in words ("CAPPTA *PET FOOD SFS", "PetFoodSfs") is one
brand, on whichever card it is billed. The 85% similarity of brand keys never
saw it: the second one's key is "pet"."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.models.account import Account
from app.services.card_recurring_service import _glued_names, brand_key, detect_card_recurring
from app.models.transaction import Transaction
from tests.test_card_recurring import _card_workspace, _tx

TODAY = date(2026, 12, 15)


def test_the_words_of_a_line_written_as_one_name():
    rows = [(Transaction(description="CAPPTA *PET FOOD SFS", payee="PetFoodSfs"), Decimal("1"))]
    assert {"petfood", "petfoodsfs"} <= _glued_names(rows)
    assert brand_key("PETFOODSFS             SAO FRANCISCO BRA") == "petfoodsfs"
    assert brand_key("CAPPTA *PET FOOD SFS") == "pet"


@pytest.mark.asyncio
async def test_the_same_seller_on_another_card_and_spelling_is_one_brand(session):
    user_id, ws, card, _ = await _card_workspace(session)
    other = Account(
        id=uuid.uuid4(), user_id=user_id, workspace_id=ws.id, name="Other card",
        type="credit_card", balance=Decimal("0"), currency="BRL",
    )
    session.add(other)
    await session.flush()
    for month in range(4, 11):
        session.add(_tx(user_id, ws, card, "PETFOODSFS             SAO FRANCISCO BRA", "312.00", date(2026, month, 4)))
    session.add(_tx(user_id, ws, other, "CAPPTA *PET FOOD SFS", "290.00", date(2026, 12, 3), payee="PetFoodSfs"))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=TODAY)

    pet = [i for i in result.items if i.brand in {"pet", "petfoodsfs"}]
    assert [i.brand for i in pet] == ["petfoodsfs"]
    assert pet[0].is_active
    assert pet[0].last_seen_date == date(2026, 12, 3)
    assert pet[0].occurrence_count == 8


@pytest.mark.asyncio
async def test_two_different_sellers_sharing_a_first_word_stay_apart(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for month in range(1, 8):
        session.add(_tx(user_id, ws, card, "PET LOVE", "50.00", date(2026, month, 5)))
        session.add(_tx(user_id, ws, card, "PETSHOP BELLA", "80.00", date(2026, month, 9)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=TODAY)

    assert {i.brand for i in result.items} >= {"pet", "petshop"}


def test_a_city_named_like_a_saint_is_not_the_seller():
    # The fuel station is "KA", the bakery "SAO FRANCISCO PADARIA"; both lines end in the city.
    assert brand_key("KA BRASIL II SAO FRANCISCO BRA") == "ka"
    assert brand_key("SAO FRANCISCO PADARIA SAO FRANCISCO BRA") == "sao francisco"
    rows = [(Transaction(description="KA BRASIL II SAO FRANCISCO BRA"), Decimal("1"))]
    assert "saofrancisco" not in _glued_names(rows, "ka")


@pytest.mark.asyncio
async def test_a_fuel_station_and_a_bakery_in_the_same_city_stay_apart(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for month in range(1, 8):
        session.add(_tx(user_id, ws, card, "KA BRASIL II SAO FRANCISCO BRA", "100.00", date(2026, month, 10)))
        session.add(_tx(user_id, ws, card, "SAO FRANCISCO PADARIA SAO FRANCISCO BRA", "40.00", date(2026, month, 17)))
        session.add(_tx(user_id, ws, card, "SAOFRANCISCO SAO FRANCISCO BRA", "30.00", date(2026, month, 20)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=TODAY)

    # The bakery's two spellings are one seller; the fuel station is another.
    assert {i.brand for i in result.items} == {"ka", "saofrancisco"}
    ka = next(i for i in result.items if i.brand == "ka")
    assert ka.occurrence_count == 7


@pytest.mark.asyncio
async def test_purchases_spread_over_the_year_are_no_habit(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for when in (date(2026, 1, 18), date(2026, 3, 13), date(2026, 11, 4)):
        session.add(_tx(user_id, ws, card, "GRUPO MADERO SAO PAULO BRA", "100.00", when))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=TODAY)

    assert not [i for i in result.items if i.brand.startswith("grupo")]


def test_two_groups_are_two_sellers():
    assert brand_key("GRUPO MADERO SAO PAULO BRA") == "grupo madero"
    assert brand_key("GRUPO QMAIS - CWB CAMPO LARGO BRA") == "grupo qmais"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "months, maturity",
    [
        ((7, 9, 11), "confirmed"),  # every other month for half a year
        ((6, 8, 9, 11), "confirmed"),  # skipped months here and there
        ((7, 8), "emerging"),  # two back-to-back months
        ((1, 3, 11), None),  # spread over the year
    ],
)
async def test_how_close_the_months_must_be_for_a_habit(session, months, maturity):
    user_id, ws, card, _ = await _card_workspace(session)
    for month in range(1, 13):  # a card with purchases every month: no month is missing from the statements
        for n in range(4):
            session.add(_tx(user_id, ws, card, f"LOJA {n} CENTRO", f"{15 + n * 11 + month}.00", date(2026, month, 3 + n)))
    for month in months:
        session.add(_tx(user_id, ws, card, "PADARIA ESQUINA", f"{20 + month * 7}.00", date(2026, month, 6)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=TODAY)

    found = [i for i in result.items if i.brand == "padaria esquina"]
    assert (found[0].maturity.value if found and found[0].maturity else None) == maturity


@pytest.mark.asyncio
async def test_a_plan_that_changes_price_must_bill_every_month(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for month in range(1, 13):
        for n in range(4):
            session.add(_tx(user_id, ws, card, f"LOJA {n} CENTRO", f"{15 + n * 11 + month}.00", date(2026, month, 3 + n)))
    for month, price in ((1, "29.90"), (2, "29.90"), (3, "49.90"), (4, "49.90"), (5, "39.90"), (6, "39.90"), (7, "39.90"), (8, "39.90")):
        session.add(_tx(user_id, ws, card, "STREAMPLUS", price, date(2026, month, 9)))
    for month, price in ((1, "20.00"), (3, "35.00"), (5, "60.00"), (7, "42.00")):
        session.add(_tx(user_id, ws, card, "OFICINA DUDU", price, date(2026, month, 9)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=TODAY)

    subs = {i.brand for i in result.items if i.kind.value == "subscription"}
    assert "streamplus" in subs  # cheaper and dearer, but every month
    assert "oficina" not in subs and "oficina dudu" not in subs  # every other month
