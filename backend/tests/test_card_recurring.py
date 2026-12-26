import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.models.account import Account
from app.models.transaction import Transaction
from app.models.workspace import Workspace
from app.schemas.forecast import CardRecurringKindEnum, CardRecurringMaturityEnum
from app.services.card_recurring_service import amount_bands, brand_key, detect_card_recurring


def test_brand_key_drops_acquirer_prefixes_domains_and_installments():
    assert brand_key("NETFLIX.COM") == brand_key("NETFLIX ENTRETENIMENTO") == "netflix"
    assert brand_key("EBN*SPOTIFY") == brand_key("EBN         *SPOTIFY") == "spotify"
    assert brand_key("DL     *UBER*RIDES") == brand_key("DL*UberRides") == "uber"
    assert brand_key("MP*MELIMAIS") == "melimais"
    # Two shops behind one payment code are two brands.
    assert brand_key("WEQ*AGROVET SAO FRANCI") == "agrovet"
    assert brand_key("WEQ*UBATUBA PAES E DOC") == "ubatuba"
    assert brand_key("PG *TRADEMAP      08/12") == "trademap"
    assert brand_key("Apple.Com/Bill") == brand_key("Apple.Com/Bill.") == "apple"
    assert brand_key("Applecombill") == "apple"
    # A kind of shop is not a shop: the next word tells them apart.
    assert brand_key("CONVENIENCIA DO LUIZ") != brand_key("CONVENIENCIA MAIOLIN")
    assert brand_key("CASA DE CARNES DO ALEM") != brand_key("CASA DE CARNES SAO JUD")
    assert brand_key("MERCADO E ACOUGUE NELO") != brand_key("MERCADO*MERCADOLIVRE")
    assert (
        brand_key("IFD*JJL HAMBURGUERIA LT")
        == brand_key("IFD*BR")
        == brand_key("IFD*iFood")
        == "ifood"
    )
    assert brand_key("MERCADO*MERCADOLIVRE") == brand_key("MERCADOLIVRE*AJAMIX") == "mercadolivre"
    assert (
        brand_key("TIM*TIM 119960589") == brand_key("TIM*Tim") == "tim"
    )  # same line with the punctuation gone


def test_amount_bands_split_two_plans_and_keep_a_price_increase():
    amounts = [Decimal(a) for a in ("19.90", "59.90", "19.90", "64.90", "19.90", "59.90")]
    bands = amount_bands(amounts)
    assert sorted(sorted(b) for b in bands) == [
        [Decimal("19.90")] * 3,
        [Decimal("59.90"), Decimal("59.90"), Decimal("64.90")],
    ]


async def _card_workspace(session):
    user_id = uuid.uuid4()
    ws = Workspace(id=uuid.uuid4(), name="Card WS", default_currency="BRL")
    card = Account(
        id=uuid.uuid4(),
        user_id=user_id,
        workspace_id=ws.id,
        name="Card",
        type="credit_card",
        balance=Decimal("0"),
        currency="BRL",
    )
    checking = Account(
        id=uuid.uuid4(),
        user_id=user_id,
        workspace_id=ws.id,
        name="Checking",
        type="checking",
        balance=Decimal("0"),
        currency="BRL",
    )
    session.add_all([ws, card, checking])
    await session.flush()
    return user_id, ws, card, checking


def _tx(user_id, ws, account, description, amount, tx_date, **kwargs):
    return Transaction(
        id=uuid.uuid4(),
        user_id=user_id,
        workspace_id=ws.id,
        account_id=account.id,
        description=description,
        amount=Decimal(amount),
        amount_primary=Decimal(amount),
        currency="BRL",
        date=tx_date,
        effective_date=tx_date,
        type=kwargs.pop("type", "debit"),
        source="sync",
        status="posted",
        **kwargs,
    )


def ride(month, day):
    return f"{12 + month * 1.3 + day * 0.7:.2f}"


@pytest.mark.asyncio
async def test_detects_subscriptions_habits_and_leaves_out_installments_and_pix(session):
    user_id, ws, card, checking = await _card_workspace(session)
    for m in range(1, 7):
        d = date(2026, m, 17)
        # One service under two names, and two plans under one name.
        session.add(
            _tx(user_id, ws, card, "NETFLIX.COM" if m % 3 else "NETFLIX ENTRETENIMENTO", "44.90", d)
        )
        session.add(_tx(user_id, ws, card, "Apple.Com/Bill", "19.90", date(2026, m, 5)))
        session.add(_tx(user_id, ws, card, "Apple.Com/Bill", "59.90", date(2026, m, 27)))
        # A habit: several rides a month, every one a different amount.
        for day in (3, 9, 15, 22):
            session.add(_tx(user_id, ws, card, "DL*UberRides", ride(m, day), date(2026, m, day)))
        # Pix to the same person every month is not a card charge.
        session.add(_tx(user_id, ws, checking, "PIX ENVIADO Fulano", "100.00", d))
    # An installment plan is left out, however regular.
    for n in range(1, 7):
        session.add(
            _tx(
                user_id,
                ws,
                card,
                f"LOJA X {n:02d}/06",
                "50.00",
                date(2026, n, 9),
                installment_number=n,
                total_installments=6,
            )
        )
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 7, 1))

    subs = {
        (i.brand, i.last_amount)
        for i in result.items
        if i.kind == CardRecurringKindEnum.SUBSCRIPTION
    }
    assert subs == {
        ("netflix", Decimal("44.90")),
        ("apple", Decimal("19.90")),
        ("apple", Decimal("59.90")),
    }
    netflix = next(i for i in result.items if i.brand == "netflix")
    assert netflix.occurrence_count == 6
    assert sorted(netflix.merchant_names) == ["NETFLIX ENTRETENIMENTO", "NETFLIX.COM"]
    assert netflix.is_active

    habits = [i for i in result.items if i.kind == CardRecurringKindEnum.HABIT]
    assert [h.brand for h in habits] == ["uber"]
    assert habits[0].occurrence_count == 24
    assert habits[0].annual_cost == sum(
        Decimal(ride(m, day)) for m in range(1, 7) for day in (3, 9, 15, 22)
    )

    assert result.installment_rows_left_out == 6
    assert not any(i.brand in ("pix", "loja") for i in result.items)
    assert result.active_subscriptions_monthly == Decimal("124.70")


@pytest.mark.asyncio
async def test_a_subscription_that_stopped_is_not_active(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for m in range(1, 5):
        session.add(_tx(user_id, ws, card, "Gym Club", "99.00", date(2026, m, 10)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 9, 1))

    [item] = result.items
    assert item.kind == CardRecurringKindEnum.SUBSCRIPTION
    assert not item.is_active
    assert result.active_subscriptions_monthly == Decimal("0")


@pytest.mark.asyncio
async def test_three_plans_of_one_brand_at_nearby_prices_are_three_subscriptions(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for m in (9, 10, 11):
        # Three pets: 45.85 and 39.60 are within one amount band of each other.
        for day, amount in ((10, "45.85"), (11, "31.92"), (21, "39.60")):
            session.add(_tx(user_id, ws, card, "PETLOVE SAUD*PETLOVE S", amount, date(2026, m, day)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 8))

    subs = [i for i in result.items if i.kind == CardRecurringKindEnum.SUBSCRIPTION]
    assert sorted(i.monthly_cost for i in subs) == [Decimal("31.92"), Decimal("39.60"), Decimal("45.85")]
    assert len({i.key for i in subs}) == 3


@pytest.mark.asyncio
async def test_marketplace_sellers_and_a_regular_store_are_habits_not_subscriptions(session):
    user_id, ws, card, _ = await _card_workspace(session)
    sellers = ["5PRODUTOS", "AJAMIX", "MK4DOLMAS", "LOJAZ", "CASAB", "OUTRA"]
    for m in range(1, 7):
        # Different sellers of one marketplace, now and then at the same price.
        session.add(
            _tx(user_id, ws, card, f"MERCADOLIVRE*{sellers[m - 1]}", "116.65", date(2026, m, 12))
        )
        # A pet shop: the same bag of food every month, other buys in between.
        session.add(_tx(user_id, ws, card, "COBASI", "88.99", date(2026, m, 4)))
        for day, amount in (
            (19, ("37.50", "212.00", "64.90", "18.00", "149.90", "95.30")[m - 1]),
            (25, ("230.00", "41.20", "120.00", "301.70", "55.00", "176.40")[m - 1]),
        ):
            session.add(_tx(user_id, ws, card, "COBASI", amount, date(2026, m, day)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 7, 1))

    assert {(i.brand, i.kind) for i in result.items} == {
        ("mercadolivre", CardRecurringKindEnum.HABIT),
        ("cobasi", CardRecurringKindEnum.HABIT),
    }
    assert result.active_subscriptions_monthly == Decimal("0")


@pytest.mark.asyncio
async def test_stopped_items_come_after_the_active_ones(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for m in range(1, 7):
        session.add(
            _tx(user_id, ws, card, "Gym Club", "199.00", date(2026, m, 10))
        )  # stopped, costlier
    for m in range(4, 12):
        session.add(_tx(user_id, ws, card, "Streamy", "9.90", date(2026, m, 10)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 11, 20))

    assert [(i.brand, i.is_active) for i in result.items] == [("streamy", True), ("gym", False)]


@pytest.mark.asyncio
async def test_one_merchant_printed_two_ways_after_an_acquirer_code_is_one_seller(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for m in range(1, 7):
        name = "EBN*NETFLIX.COM" if m % 2 else "EBN*NETFLIX ENTRETENIMENTO"
        session.add(_tx(user_id, ws, card, name, "44.90", date(2026, m, 17)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 7, 1))

    assert [(i.brand, i.kind) for i in result.items] == [
        ("netflix", CardRecurringKindEnum.SUBSCRIPTION)
    ]


@pytest.mark.asyncio
async def test_an_installment_marked_only_on_the_bank_line_is_left_out(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for n in range(1, 7):
        session.add(
            _tx(user_id, ws, card, f"STORE {n:02d}/06", "50.00", date(2026, n, 9), payee="Store")
        )
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 7, 1))

    assert result.items == []
    assert result.installment_rows_left_out == 6


@pytest.mark.asyncio
async def test_marketplace_sellers_sharing_a_first_word_stay_apart(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for m in range(1, 7):
        seller = "ACME TOOLS" if m % 2 else "ACME BOOKS"
        session.add(_tx(user_id, ws, card, f"MERCADOLIVRE*{seller}", "116.65", date(2026, m, 12)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 7, 1))

    assert [(i.brand, i.kind) for i in result.items] == [
        ("mercadolivre", CardRecurringKindEnum.HABIT)
    ]


@pytest.mark.asyncio
async def test_a_date_on_the_line_is_not_an_installment(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for m in range(1, 7):
        session.add(
            _tx(
                user_id,
                ws,
                card,
                f"NETFLIX 28/{m:02d}",
                "50.00",
                date(2026, m, 28),
                payee="Netflix",
            )
        )
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 7, 1))

    assert result.installment_rows_left_out == 0
    assert [(i.brand, i.kind) for i in result.items] == [
        ("netflix", CardRecurringKindEnum.SUBSCRIPTION)
    ]


@pytest.mark.asyncio
async def test_the_charge_date_printed_on_the_line_is_not_an_installment(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for m in range(1, 7):
        session.add(
            _tx(
                user_id, ws, card, f"SPOTIFY 05/{m:02d}", "21.90", date(2026, m, 5), payee="Spotify"
            )
        )
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 7, 1))

    assert result.installment_rows_left_out == 0
    assert [(i.brand, i.kind) for i in result.items] == [
        ("spotify", CardRecurringKindEnum.SUBSCRIPTION)
    ]


@pytest.mark.asyncio
async def test_a_foreign_charge_uses_the_amount_the_bank_billed(session):
    user_id, ws, card, _ = await _card_workspace(session)
    billed = {9: ("19.59", "104.82"), 10: ("19.95", "104.15"), 11: ("17.68", "103.40")}
    for m, (usd, brl) in billed.items():
        tx = _tx(user_id, ws, card, "Openai *Chatgpt Subscr", usd, date(2026, m, 14))
        tx.currency = "USD"
        tx.amount_account = Decimal(brl)
        tx.amount_account_source = "bank"
        session.add(tx)
    await session.commit()

    # No FX rate is stored: the bank's own BRL amounts are enough.
    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 11, 20))

    assert result.unconverted_currencies == []
    [item] = result.items
    assert (item.brand, item.kind) == ("openai", CardRecurringKindEnum.SUBSCRIPTION)
    assert item.monthly_cost == Decimal("103.40")
    assert item.currency == "BRL"


@pytest.mark.asyncio
async def test_a_seller_printed_with_and_without_its_legal_suffix_is_one_seller(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for m in range(1, 7):
        seller = "ACME TOOLS" if m % 2 else "ACME TOOLS LTDA"
        session.add(_tx(user_id, ws, card, f"MERCADOLIVRE*{seller}", "29.90", date(2026, m, 12)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 7, 1))

    assert [(i.brand, i.kind) for i in result.items] == [
        ("mercadolivre", CardRecurringKindEnum.SUBSCRIPTION)
    ]


@pytest.mark.asyncio
async def test_a_labelled_installment_on_its_own_date_is_left_out(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for m in range(1, 7):
        # Charged on the 1st of month m, labelled installment 01/m by chance.
        session.add(_tx(user_id, ws, card, f"STORE PARCELA 01/{m:02d}", "50.00", date(2026, m, 1)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 7, 1))

    assert result.items == []
    assert result.installment_rows_left_out == 5  # 01/01 is no installment of 1


# A supplier billed on the 9th of every month, each bill a different amount.
_SUPPLIER_BILLS = (
    "757.50 1383.52 990.17 1259.99 1050.00 1100.00 980.00 1210.00 870.00 1020.00 1088.19 843.76"
).split()


@pytest.mark.asyncio
async def test_a_supplier_billed_monthly_at_varying_amounts_is_one_active_subscription(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for n, amount in enumerate(_SUPPLIER_BILLS):
        billed_on = date(2025 + (11 + n) // 12, (11 + n) % 12 + 1, 9)  # Dec 2025 to Nov 2026
        session.add(_tx(user_id, ws, card, "EMBALAGENS PAULISTA", amount, billed_on))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 4))

    # Its amounts fall in several bands; it used to be two stopped "plans".
    [item] = result.items
    assert (item.brand, item.kind, item.is_active) == (
        "embalagens",
        CardRecurringKindEnum.SUBSCRIPTION,
        True,
    )
    assert item.occurrence_count == 12
    assert item.annual_cost == sum(Decimal(a) for a in _SUPPLIER_BILLS) == Decimal("12553.13")
    assert item.monthly_cost == Decimal("1046.09")
    assert item.key == "embalagens:monthly"  # stays the same as the amounts change
    assert item.amount_varies  # the screen labels 1046.09 as an average


@pytest.mark.asyncio
async def test_a_store_visited_now_and_then_is_not_a_subscription(session):
    user_id, ws, card, _ = await _card_workspace(session)
    # Six buys near one price: gaps of 14, 0, 31, 81 and 82 days, median 31.
    for d in ("02-15", "03-01", "03-01", "04-01", "06-21", "09-11"):
        session.add(
            _tx(user_id, ws, card, "CARREFOUR PINHEIROS", "614.39", date.fromisoformat(f"2026-{d}"))
        )
    for d, amount in (("02-06", "120.00"), ("03-08", "85.00")):
        session.add(
            _tx(user_id, ws, card, "CARREFOUR PINHEIROS", amount, date.fromisoformat(f"2026-{d}"))
        )
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 10, 5))

    # Not a subscription; its five months of purchases make it a confirmed habit.
    assert [i for i in result.items if i.kind == CardRecurringKindEnum.SUBSCRIPTION] == []
    assert [(i.brand, i.kind, i.maturity) for i in result.items] == [
        ("carrefour", CardRecurringKindEnum.HABIT, CardRecurringMaturityEnum.CONFIRMED)
    ]


@pytest.mark.asyncio
async def test_fixed_subscriptions_and_a_fee_that_skipped_a_month_keep_their_price(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for m in range(1, 9):
        session.add(_tx(user_id, ws, card, "NETFLIX.COM", "44.90", date(2026, m, 17)))
        session.add(_tx(user_id, ws, card, "EBN*SPOTIFY", "21.90", date(2026, m, 2)))
        session.add(_tx(user_id, ws, card, "SMART FIT", "119.90", date(2026, m, 5)))
    # A school fee with no charge in April: one gap of 61 days among monthly ones.
    for m in (1, 2, 3, 5, 6, 7, 8):
        session.add(_tx(user_id, ws, card, "ESCOLA ABC", "850.00", date(2026, m, 10)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 8, 20))

    subs = {
        i.key: (i.monthly_cost, i.is_active)
        for i in result.items
        if i.kind == CardRecurringKindEnum.SUBSCRIPTION
    }
    assert subs == {
        "netflix:monthly": (Decimal("44.90"), True),
        "spotify:monthly": (Decimal("21.90"), True),
        "smart:monthly": (Decimal("119.90"), True),
        "escola:monthly": (Decimal("850.00"), True),
    }


@pytest.mark.asyncio
async def test_a_bill_keeps_its_key_when_an_old_amount_leaves_the_window(session):
    user_id, ws, card, _ = await _card_workspace(session)
    # One bill of 150, then 100 every month: two bands while the 150 is seen.
    session.add(_tx(user_id, ws, card, "EMBALAGENS PAULISTA", "150.00", date(2025, 12, 9)))
    for m in range(1, 12):
        session.add(_tx(user_id, ws, card, "EMBALAGENS PAULISTA", "100.00", date(2026, m, 9)))
    await session.commit()

    before = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 4))
    after = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 10))

    # A row hidden by its key must stay hidden once the 150 is out of the year.
    assert [(i.key, i.monthly_cost) for i in before.items] == [
        ("embalagens:monthly", Decimal("100.00"))
    ]
    assert [(i.key, i.monthly_cost) for i in after.items] == [
        ("embalagens:monthly", Decimal("100.00"))
    ]


@pytest.mark.asyncio
async def test_a_price_change_past_one_band_shows_the_current_price(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for m in range(1, 9):
        # Up 40% in June; up 59% in August, one charge ago; down 50% in May.
        session.add(
            _tx(user_id, ws, card, "NETFLIX.COM", "39.90" if m < 6 else "55.90", date(2026, m, 17))
        )
        session.add(
            _tx(user_id, ws, card, "EBN*SPOTIFY", "21.90" if m < 8 else "34.90", date(2026, m, 2))
        )
        session.add(
            _tx(user_id, ws, card, "SMART FIT", "149.90" if m < 5 else "74.90", date(2026, m, 5))
        )
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 8, 20))

    assert {
        i.key: (i.kind, i.monthly_cost, i.annual_cost, i.is_active, i.occurrence_count)
        for i in result.items
    } == {
        "netflix:monthly": (
            CardRecurringKindEnum.SUBSCRIPTION,
            Decimal("55.90"),
            Decimal("670.80"),
            True,
            8,
        ),
        "spotify:monthly": (
            CardRecurringKindEnum.SUBSCRIPTION,
            Decimal("34.90"),
            Decimal("418.80"),
            True,
            8,
        ),
        "smart:monthly": (
            CardRecurringKindEnum.SUBSCRIPTION,
            Decimal("74.90"),
            Decimal("898.80"),
            True,
            8,
        ),
    }


@pytest.mark.asyncio
async def test_a_discount_that_ended_shows_the_regular_price_not_an_average(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for m in range(1, 13):
        # Half price from May to July, then back to 55.90.
        session.add(
            _tx(
                user_id,
                ws,
                card,
                "NETFLIX.COM",
                "27.95" if 5 <= m <= 7 else "55.90",
                date(2026, m, 17),
            )
        )
        # One month at half price in March.
        session.add(
            _tx(user_id, ws, card, "SMART FIT", "59.95" if m == 3 else "119.90", date(2026, m, 5))
        )
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 20))

    assert {
        i.key: (i.kind, i.monthly_cost, i.annual_cost, i.is_active, i.occurrence_count)
        for i in result.items
    } == {
        # The averages would be 48.91 and 114.90.
        "netflix:monthly": (
            CardRecurringKindEnum.SUBSCRIPTION,
            Decimal("55.90"),
            Decimal("670.80"),
            True,
            12,
        ),
        "smart:monthly": (
            CardRecurringKindEnum.SUBSCRIPTION,
            Decimal("119.90"),
            Decimal("1438.80"),
            True,
            12,
        ),
    }


@pytest.mark.asyncio
async def test_a_varying_bill_seen_all_year_costs_what_was_billed(session):
    user_id, ws, card, _ = await _card_workspace(session)
    # Dec 2025 to Nov 2026 with no bill in May: 11 bills over the year.
    bills = [a for n, a in enumerate(_SUPPLIER_BILLS) if n != 5]
    months = [(2025, 12)] + [(2026, m) for m in (1, 2, 3, 4, 6, 7, 8, 9, 10, 11)]
    for (year, month), amount in zip(months, bills):
        session.add(_tx(user_id, ws, card, "EMBALAGENS PAULISTA", amount, date(year, month, 9)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 4))

    [item] = result.items
    assert item.annual_cost == sum(Decimal(a) for a in bills) == Decimal("11453.13")
    assert item.monthly_cost == Decimal("1041.19")  # average bill; x12 would be 12494.32


@pytest.mark.asyncio
async def test_a_varying_bill_on_the_window_start_day_counts_twelve_bills_a_year(session):
    user_id, ws, card, _ = await _card_workspace(session)
    # Billed on the 4th from Dec 2025 to Dec 2026, looked at on Dec 4 2026:
    # the window holds both Dec 4ths, 13 bills, but a year holds 12.
    bills = [*_SUPPLIER_BILLS, "1100.00"]
    months = [(2025, 12)] + [(2026, m) for m in range(1, 13)]
    for (year, month), amount in zip(months, bills):
        session.add(_tx(user_id, ws, card, "EMBALAGENS PAULISTA", amount, date(year, month, 4)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 4))

    [item] = result.items
    assert item.annual_cost == sum(Decimal(a) for a in bills[1:]) == Decimal("12895.63")


@pytest.mark.asyncio
async def test_a_varying_bill_seen_for_part_of_the_year_costs_its_average_times_twelve(session):
    user_id, ws, card, _ = await _card_workspace(session)
    bills = _SUPPLIER_BILLS[:7]
    for m, amount in zip(range(5, 12), bills):  # May to Nov 2026
        session.add(_tx(user_id, ws, card, "EMBALAGENS PAULISTA", amount, date(2026, m, 9)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 4))

    [item] = result.items
    assert sum(Decimal(a) for a in bills) == Decimal("7521.18")
    assert item.monthly_cost == Decimal("1074.45")
    assert item.annual_cost == Decimal("12893.45")  # 7521.18 / 7 x 12


@pytest.mark.asyncio
async def test_two_plans_of_one_brand_keep_a_key_each(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for m in range(1, 9):
        session.add(_tx(user_id, ws, card, "SPOTIFY INDIVIDUAL", "21.90", date(2026, m, 3)))
        session.add(_tx(user_id, ws, card, "SPOTIFY FAMILIA", "34.90", date(2026, m, 20)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 8, 25))

    assert sorted(i.key for i in result.items) == ["spotify:21.90", "spotify:34.90"]


@pytest.mark.asyncio
async def test_a_one_off_purchase_after_the_last_bill_is_not_the_new_price(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for m in range(1, 12):
        session.add(_tx(user_id, ws, card, "APPLE.COM/BILL", "14.90", date(2026, m, 9)))
    # 21 days after the last bill, before the next one is due.
    session.add(_tx(user_id, ws, card, "APPLE.COM/BILL", "49.90", date(2026, 11, 30)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 2))

    [item] = result.items
    assert (item.key, item.last_amount, item.monthly_cost, item.annual_cost) == (
        "apple:monthly",
        Decimal("14.90"),
        Decimal("14.90"),
        Decimal("178.80"),
    )
    assert result.active_subscriptions_monthly == Decimal("14.90")
    assert result.active_subscriptions_annual == Decimal("178.80")
    assert not item.amount_varies


@pytest.mark.asyncio
async def test_a_one_off_purchase_does_not_change_a_subscriptions_key(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for m in range(1, 12):
        session.add(_tx(user_id, ws, card, "APPLE.COM/BILL", "14.90", date(2026, m, 9)))
    await session.commit()

    async def subscription_ids(reference_date):
        result = await detect_card_recurring(session, ws.id, reference_date=reference_date)
        return [i.key for i in result.items if i.kind == CardRecurringKindEnum.SUBSCRIPTION]

    assert await subscription_ids(date(2026, 11, 12)) == ["apple:monthly"]
    # One purchase two days after a bill, then the plan goes on into 2027.
    session.add(_tx(user_id, ws, card, "APPLE.COM/BILL", "49.90", date(2026, 11, 11)))
    session.add(_tx(user_id, ws, card, "APPLE.COM/BILL", "14.90", date(2026, 12, 9)))
    for m in range(1, 4):
        session.add(_tx(user_id, ws, card, "APPLE.COM/BILL", "14.90", date(2027, m, 9)))
    await session.commit()

    assert await subscription_ids(date(2026, 11, 12)) == ["apple:monthly"]
    assert await subscription_ids(date(2027, 3, 12)) == ["apple:monthly"]


@pytest.mark.asyncio
async def test_a_one_off_purchase_after_a_price_change_is_not_the_new_price(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for m in range(1, 6):
        session.add(_tx(user_id, ws, card, "APPLE.COM/BILL", "14.90", date(2026, m, 9)))
    for m in range(6, 12):
        session.add(_tx(user_id, ws, card, "APPLE.COM/BILL", "29.90", date(2026, m, 9)))
    session.add(_tx(user_id, ws, card, "APPLE.COM/BILL", "49.90", date(2026, 11, 30)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 2))

    [item] = result.items
    assert (item.key, item.monthly_cost, item.annual_cost) == (
        "apple:monthly",
        Decimal("29.90"),
        Decimal("358.80"),
    )
    assert not item.amount_varies  # a price change shows the current price, not an average


@pytest.mark.asyncio
async def test_a_one_off_purchase_beside_a_varying_bill_keeps_it_a_subscription(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for m in range(1, 12):
        amount = "100.00" if m % 2 else "200.00"
        session.add(_tx(user_id, ws, card, "EMBALAGENS PAULISTA", amount, date(2026, m, 9)))
    session.add(_tx(user_id, ws, card, "EMBALAGENS PAULISTA", "500.00", date(2026, 11, 11)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 11, 20))

    [item] = result.items
    assert item.kind == CardRecurringKindEnum.SUBSCRIPTION
    assert (item.key, item.monthly_cost) == ("embalagens:monthly", Decimal("145.45"))
    assert result.active_subscriptions_monthly == Decimal("145.45")


@pytest.mark.asyncio
async def test_a_plan_keeps_its_key_when_the_brands_other_plan_stops_qualifying(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for n in range(13):
        session.add(
            _tx(user_id, ws, card, "APPLE.COM/BILL", "19.90", date(2026 + n // 12, n % 12 + 1, 5))
        )
    for m in range(1, 4):
        session.add(_tx(user_id, ws, card, "APPLE.COM/BILL", "59.90", date(2026, m, 27)))
    await session.commit()

    async def plan_key(reference_date):
        result = await detect_card_recurring(session, ws.id, reference_date=reference_date)
        [key] = [i.key for i in result.items if i.last_amount == Decimal("19.90")]
        return key

    # The 59.90 plan still has three charges in the window, then only two.
    assert await plan_key(date(2027, 1, 20)) == await plan_key(date(2027, 2, 1)) == "apple:monthly"


def test_brand_key_tells_google_products_apart():
    assert brand_key("GOOGLE YOUTUBEPREMIUM") == "google youtubepremium"
    assert brand_key("GOOGLE GOOGLE *YOUTUBE") == "google youtube"
    assert brand_key("GOOGLE MINIMALIST PHO") == "google minimalist"
    # Google One sometimes prints a plan code instead of its name.
    assert brand_key("GOOGLE ONE") == "google one"
    assert brand_key("GOOGLE G1SK003M") == "google one"
    assert brand_key("GOOGLE GOOGLE*ONE 14M") == "google one"


@pytest.mark.asyncio
async def test_several_google_subscriptions_on_one_card_are_each_listed(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for month in (9, 10, 11):
        session.add(_tx(user_id, ws, card, "GOOGLE YOUTUBEPREMIUM", "53.90", date(2026, month, 28)))
        session.add(_tx(user_id, ws, card, "GOOGLE ONE" if month != 10 else "GOOGLE G1SK003M", "49.99", date(2026, month, 1)))
        session.add(_tx(user_id, ws, card, "GOOGLE MINIMALIST PHO", "5.49", date(2026, month, 2)))
        session.add(_tx(user_id, ws, card, "GOOGLE GOOGLE *YOUTUBE", "3.99", date(2026, month, 3)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 7))

    subscriptions = {i.brand: i.last_amount for i in result.items if i.kind == CardRecurringKindEnum.SUBSCRIPTION}
    assert subscriptions == {
        "google youtubepremium": Decimal("53.90"),
        "google one": Decimal("49.99"),
        "google minimalist": Decimal("5.49"),
        "google youtube": Decimal("3.99"),
    }


def test_brand_key_keeps_the_ifood_club_fee_apart_from_orders():
    assert brand_key("IFD*IFOOD CLUB") == "ifood club"
    assert brand_key("IFD*AQUELE PAO DE ALHO") == "ifood"


@pytest.mark.asyncio
async def test_a_price_that_stepped_once_is_a_subscription_after_three_months(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for month, price in ((9, "29.00"), (10, "65.00"), (11, "65.00")):
        session.add(_tx(user_id, ws, card, "EFI*CAIO CESAR OLIVEIR", price, date(2026, month, 9)))
        session.add(_tx(user_id, ws, card, "IFD*IFOOD CLUB", "5.95", date(2026, month, 8)))
        # Delivery orders: different days and prices every month, never a subscription.
        for n, day in enumerate((3 + month % 5, 14 + month % 7, 26 - month % 6)):
            session.add(_tx(user_id, ws, card, f"IFD*LANCHE {n}", str(10 + (day * month) % 90), date(2026, month, day)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 7))

    by_brand = {i.brand: i for i in result.items if i.kind == CardRecurringKindEnum.SUBSCRIPTION}
    assert sorted(by_brand) == ["efi", "ifood club"]
    assert (by_brand["efi"].last_amount, by_brand["efi"].previous_amount) == (Decimal("65.00"), Decimal("29.00"))
    assert by_brand["ifood club"].monthly_cost == Decimal("5.95")


@pytest.mark.asyncio
async def test_a_store_bought_three_months_at_rising_amounts_is_not_a_subscription(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for month, price in ((9, "100.00"), (10, "150.00"), (11, "230.00")):
        session.add(_tx(user_id, ws, card, "LOJA DO BAIRRO", price, date(2026, month, 9)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 7))

    assert [i for i in result.items if i.kind == CardRecurringKindEnum.SUBSCRIPTION] == []
    [habit] = result.items
    assert (habit.kind, habit.maturity) == (CardRecurringKindEnum.HABIT, CardRecurringMaturityEnum.CONFIRMED)


@pytest.mark.asyncio
async def test_two_months_in_a_row_at_the_same_price_are_already_a_subscription(session):
    user_id, ws, card, _ = await _card_workspace(session)
    session.add(_tx(user_id, ws, card, "NETFLIX.COM", "44.90", date(2026, 10, 12)))
    session.add(_tx(user_id, ws, card, "NETFLIX.COM", "44.90", date(2026, 11, 12)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 7))

    [item] = result.items
    assert (item.kind, item.brand, item.monthly_cost, item.is_active) == (
        CardRecurringKindEnum.SUBSCRIPTION, "netflix", Decimal("44.90"), True,
    )


@pytest.mark.asyncio
async def test_two_charges_that_do_not_look_like_a_plan_are_not_subscriptions(session):
    user_id, ws, card, _ = await _card_workspace(session)
    # Different prices, two months apart, and a store with other amounts besides.
    session.add(_tx(user_id, ws, card, "SPOTIFY", "21.90", date(2026, 10, 12)))
    session.add(_tx(user_id, ws, card, "SPOTIFY", "34.90", date(2026, 11, 12)))
    session.add(_tx(user_id, ws, card, "PADARIA CENTRAL", "22.00", date(2026, 10, 3)))
    session.add(_tx(user_id, ws, card, "PADARIA CENTRAL", "22.00", date(2026, 11, 3)))
    session.add(_tx(user_id, ws, card, "PADARIA CENTRAL", "61.40", date(2026, 11, 20)))
    session.add(_tx(user_id, ws, card, "HBO MAX", "29.90", date(2026, 8, 12)))
    session.add(_tx(user_id, ws, card, "HBO MAX", "29.90", date(2026, 10, 12)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 7))

    assert [i for i in result.items if i.kind == CardRecurringKindEnum.SUBSCRIPTION] == []
    # Two months with purchases is enough to show as an emerging habit.
    assert {i.maturity for i in result.items} == {CardRecurringMaturityEnum.EMERGING}
    assert "padaria central" in {i.brand for i in result.items}


TODAY = date(2026, 12, 9)


async def _filler(session, user_id, ws, card, months, per_month=12):
    """Ordinary spending: the card's usual activity in each of these months."""
    for year, month in months:
        for n in range(per_month):
            session.add(_tx(user_id, ws, card, f"LOJA {n} CENTRO", f"{20 + n}.00", date(year, month, 1 + n)))


@pytest.mark.asyncio
async def test_charges_a_sync_left_pending_still_count_as_a_subscription(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for month in (8, 9, 10, 11):
        tx = _tx(user_id, ws, card, "CLUBE LIVELO BARUERI", "44.90", date(2026, month, 6))
        tx.status = "pending"
        session.add(tx)
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=TODAY)

    [livelo] = [i for i in result.items if i.brand == "clube"]
    assert livelo.kind == CardRecurringKindEnum.SUBSCRIPTION and livelo.is_active
    assert livelo.occurrence_count == 4


@pytest.mark.asyncio
async def test_a_month_the_bank_sent_nothing_for_does_not_break_a_subscription(session):
    user_id, ws, card, _ = await _card_workspace(session)
    # The card shows its usual spending every month but September, which holds one line.
    await _filler(session, user_id, ws, card, [(2026, m) for m in (6, 7, 8, 10, 11)])
    session.add(_tx(user_id, ws, card, "LOJA SETEMBRO", "10.00", date(2026, 9, 29)))
    for month in (8, 10, 11):
        session.add(_tx(user_id, ws, card, "PRODUCTGURUS SAO PAULO", "15.00", date(2026, month, 3)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=TODAY)

    [item] = [i for i in result.items if i.brand == "productgurus"]
    assert item.kind == CardRecurringKindEnum.SUBSCRIPTION and item.is_active


@pytest.mark.asyncio
async def test_a_skipped_month_on_a_card_that_was_busy_still_breaks_it(session):
    user_id, ws, card, _ = await _card_workspace(session)
    # Same charges, but September looks like every other month: it was really skipped.
    await _filler(session, user_id, ws, card, [(2026, m) for m in (6, 7, 8, 9, 10, 11)])
    for month in (8, 10, 11):
        session.add(_tx(user_id, ws, card, "PRODUCTGURUS SAO PAULO", "15.00", date(2026, month, 3)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=TODAY)

    assert not [
        i for i in result.items if i.brand == "productgurus" and i.kind == CardRecurringKindEnum.SUBSCRIPTION
    ]


def _plan(session, user_id, ws, card, description, rows):
    for (year, month, day), amount in rows:
        session.add(_tx(user_id, ws, card, description, amount, date(year, month, day)))


@pytest.mark.asyncio
async def test_a_plan_whose_price_rose_is_one_subscription_and_plans_are_told_apart_by_billing_day(session):
    user_id, ws, card, _ = await _card_workspace(session)
    name = "PETLOVE SAUD*PETLOVE S SAO PAULO"
    # A year of it: day 10 rose from 43.82 to 45.85 in August, day 21 from 37.82 to 39.60 in July; day 11 never moved.
    _plan(session, user_id, ws, card, name,
          [((2026, m, 10), "43.82" if m < 8 else "45.85") for m in range(1, 12)])
    _plan(session, user_id, ws, card, name, [((2026, m, 11), "31.92") for m in range(1, 12)])
    _plan(session, user_id, ws, card, name,
          [((2026, m, 21), "37.82" if m < 7 else "39.60") for m in range(1, 12)])
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=TODAY)

    petlove = [i for i in result.items if i.brand == "petlove"]
    assert sorted(i.monthly_cost for i in petlove) == [Decimal("31.92"), Decimal("39.60"), Decimal("45.85")]
    assert all(i.kind == CardRecurringKindEnum.SUBSCRIPTION and i.is_active for i in petlove)
    assert len({i.key for i in petlove}) == 3


def _band(user_id, ws, card, day, amount, months):
    return [
        (_tx(user_id, ws, card, "PLAN", amount, date(2026, m, day)), Decimal(amount)) for m in months
    ]


@pytest.mark.asyncio
async def test_bands_merge_only_when_one_follows_the_other_on_the_same_billing_day(session):
    from app.services.card_recurring_service import _merge_price_changes

    user_id, ws, card, _ = await _card_workspace(session)
    old = _band(user_id, ws, card, 10, "43.82", (1, 2, 3, 4))
    # The new price starts the month after, on the same day: one plan.
    assert len(_merge_price_changes([old, _band(user_id, ws, card, 11, "45.85", (5, 6, 7))])) == 1
    # Another day of the month: another plan.
    assert len(_merge_price_changes([old, _band(user_id, ws, card, 25, "45.85", (5, 6, 7))])) == 2
    # A very different price is another product, not a raise.
    assert len(_merge_price_changes([old, _band(user_id, ws, card, 10, "120.00", (5, 6, 7))])) == 2
    # Billing at the same time: two plans, even on nearby days.
    assert len(_merge_price_changes([old, _band(user_id, ws, card, 11, "45.85", (2, 3, 4, 5))])) == 2
    # Months apart: a plan that came back is not this one.
    assert len(_merge_price_changes([old, _band(user_id, ws, card, 10, "45.85", (10, 11))])) == 2


@pytest.mark.asyncio
async def test_a_payee_that_is_only_the_legal_name_does_not_merge_a_companys_products(session):
    user_id, ws, card, _ = await _card_workspace(session)
    legal = "GOOGLE BRASIL INTERNET LTDA."
    for month in (8, 9, 10, 11):
        session.add(_tx(user_id, ws, card, "GOOGLE YOUTUBEPREMIUM  SAO PAULO     BRA", "53.90", date(2026, month, 28), payee=legal))
        session.add(_tx(user_id, ws, card, "GOOGLE MINIMALIST PHO", "5.49", date(2026, month, 2), payee=legal))
        session.add(_tx(user_id, ws, card, "GOOGLE ONE", "49.99", date(2026, month, 1), payee=legal))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 10))

    assert {i.brand for i in result.items if i.kind == CardRecurringKindEnum.SUBSCRIPTION} == {
        "google youtubepremium",
        "google minimalist",
        "google one",
    }


@pytest.mark.asyncio
async def test_a_payee_someone_renamed_still_groups_the_charges(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for month, line in ((8, "SMARTFIT 08"), (9, "SMARTFIT MATRIZ"), (10, "PG *SMARTFIT"), (11, "SMARTFIT")):
        session.add(_tx(user_id, ws, card, line, "119.90", date(2026, month, 5), payee="Academia"))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 10))

    assert [i.brand for i in result.items] == ["academia"]


@pytest.mark.asyncio
async def test_one_insurer_printed_under_three_processor_codes_is_one_subscription(session):
    user_id, ws, card, _ = await _card_workspace(session)
    lines = [
        (date(2026, 1, 23), "227.71", "ASAASIP*SUICA SEGURAD  ORLEANS       BRA"),
        (date(2026, 2, 23), "227.71", "ASAASIP*SUICA SEGURAD  ORLEANS       BRA"),
        (date(2026, 3, 23), "227.71", "ASAAS*SUICA SEGURADORA ORLEANS       BRA"),
        (date(2026, 4, 23), "227.71", "ASAAS*SUICA SEGURADORA ORLEANS       BRA"),
        (date(2026, 5, 23), "227.71", "ASA*SUICA SEGURADORA S ORLEANS       BRA"),
        (date(2026, 6, 19), "245.26", "ASA*SUICA SEGURADORA S ORLEANS       BRA"),
        (date(2026, 7, 19), "245.27", "ASA*SUICA SEGURADORA S ORLEANS       BRA"),
        (date(2026, 8, 19), "245.27", "ASA*SUICA SEGURADORA S ORLEANS       BRA"),
    ]
    for day, amount, text in lines:
        session.add(_tx(user_id, ws, card, text, amount, day))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 9, 5))

    [item] = result.items
    assert item.brand == "suica"
    assert item.is_active and item.last_amount == Decimal("245.27")
    assert len(item.merchant_names) == 3


@pytest.mark.asyncio
async def test_a_fee_billed_and_reversed_every_month_is_no_subscription(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for month in range(6, 12):
        session.add(_tx(user_id, ws, card, "Tarifa Anuidade Diferenciada", "98.00", date(2026, month, 24)))
        session.add(_tx(user_id, ws, card, "Estorno Tarifa Anuidade Diferenciada", "98.00", date(2026, month, 24), type="credit"))
    # A month the reversal never came is a real charge, but one alone is no pattern.
    session.add(_tx(user_id, ws, card, "Tarifa Anuidade Diferenciada", "98.00", date(2026, 12, 2)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 10))

    assert result.items == []


@pytest.mark.asyncio
async def test_a_brand_bought_in_two_months_is_an_emerging_habit_and_in_one_it_is_not(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for d in ("2026-10-03", "2026-10-17", "2026-11-05", "2026-11-21"):
        session.add(_tx(user_id, ws, card, "CAFETERIA GRAO", "20.00", date.fromisoformat(d)))
    session.add(_tx(user_id, ws, card, "LIVRARIA DO CENTRO", "80.00", date(2026, 11, 8)))
    session.add(_tx(user_id, ws, card, "LIVRARIA DO CENTRO", "45.00", date(2026, 11, 20)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 9))

    [habit] = result.items
    assert (habit.brand, habit.kind, habit.maturity) == (
        "cafeteria", CardRecurringKindEnum.HABIT, CardRecurringMaturityEnum.EMERGING,
    )
    assert habit.months_with_charges == 2


@pytest.mark.asyncio
async def test_a_young_habit_shows_its_monthly_average_and_what_was_spent_so_far(session):
    user_id, ws, card, _ = await _card_workspace(session)
    # First purchase in October: three calendar months up to December, R$ 240 in all.
    for d, amount in (("2026-10-03", "50.00"), ("2026-10-20", "40.00"), ("2026-11-09", "70.00"), ("2026-12-02", "80.00")):
        session.add(_tx(user_id, ws, card, "CAFETERIA GRAO", amount, date.fromisoformat(d)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 9))

    [habit] = result.items
    assert habit.maturity == CardRecurringMaturityEnum.CONFIRMED  # three months with purchases
    assert habit.monthly_cost == Decimal("80.00")  # 240 / 3 months, not 240 / 12
    assert habit.annual_cost == Decimal("240.00")  # spent so far: no projection of a year
    assert habit.young


@pytest.mark.asyncio
async def test_a_habit_keeps_what_each_purchase_took_by_category_and_marks_platforms(session):
    user_id, ws, card, _ = await _card_workspace(session)
    tech, home = uuid.uuid4(), uuid.uuid4()
    rows = (
        ("2026-09-04", "120.00", tech), ("2026-09-20", "60.00", home),
        ("2026-10-11", "30.00", home), ("2026-11-02", "90.00", tech), ("2026-11-15", "10.00", None),
    )
    for d, amount, category in rows:
        session.add(
            _tx(user_id, ws, card, "MERCADO*MERCADOLIVRE OSASCO BRA", amount, date.fromisoformat(d),
                category_id=category)
        )
    for month in (9, 10, 11):
        session.add(_tx(user_id, ws, card, "PADARIA CENTRAL", "15.00", date(2026, month, 5)))
        session.add(_tx(user_id, ws, card, "PADARIA CENTRAL", "17.00", date(2026, month, 19)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 9))

    platform = next(i for i in result.items if i.brand == "mercadolivre")
    assert platform.is_platform
    assert [(c.category_id, c.amount) for c in platform.category_totals] == [
        (tech, Decimal("210.00")), (home, Decimal("90.00")), (None, Decimal("10.00")),
    ]
    bakery = next(i for i in result.items if i.brand == "padaria central")
    assert not bakery.is_platform


def test_a_maquininha_prefix_is_not_the_brand_but_a_platform_is():
    # The card machine's code goes; the seller after it is the brand.
    assert brand_key("JIM.COM*PADARIA DO ZE") == "padaria"
    assert brand_key("JIM*SALAO DA ANA") == "salao"
    assert brand_key("CAPPTA*RESTAURANTE SOL") == "restaurante sol"
    assert brand_key("ZIG*BAR DO MAR") == "bar mar"
    assert brand_key("S2P*LOJA AZUL") == "azul"
    # A platform's own code is the platform.
    assert brand_key("MERCADO*MERCADOLIVRE OSASCO BRA") == "mercadolivre"
    assert brand_key("MERCADO*DISTRIBRASIL RIO DE JANEIR BRA") == "mercadolivre"
    assert brand_key("HTM*CURSO DE EXCEL") == "hotmart"
    assert brand_key("NUV*LOJA DA MARIA") == "nuvemshop"
    # A market with no "*" stays a market.
    assert brand_key("MERCADO GUANABARA") == "mercado guanabara"
    assert brand_key("MERCADO GUANABARA*FILIAL 2") == "mercado guanabara"


@pytest.mark.asyncio
async def test_card_machine_sellers_are_not_one_habit_and_a_platform_is_one_with_its_name(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for month in (9, 10, 11):
        session.add(_tx(user_id, ws, card, "JIM.COM*PADARIA DO ZE", f"{14 + (month * 37 + 3 * 11) % 29}.{(month * 13 + 3) % 90 + 10}", date(2026, month, 3)))
        session.add(_tx(user_id, ws, card, "JIM.COM*PADARIA DO ZE", f"{18 + (month * 37 + 17 * 11) % 29}.{(month * 13 + 17) % 90 + 10}", date(2026, month, 17)))
        session.add(_tx(user_id, ws, card, "JIM.COM*SALAO DA ANA", f"{60 + (month * 37 + 8 * 11) % 29}.{(month * 13 + 8) % 90 + 10}", date(2026, month, 8)))
        session.add(_tx(user_id, ws, card, "JIM.COM*SALAO DA ANA", f"{75 + (month * 37 + 22 * 11) % 29}.{(month * 13 + 22) % 90 + 10}", date(2026, month, 22)))
    for (month, day), amount in zip(
        ((9, 5), (9, 20), (10, 5), (10, 20), (11, 5), (11, 20)),
        ("49.90", "132.10", "87.40", "23.00", "211.50", "64.80"),
    ):
        session.add(_tx(user_id, ws, card, "MERCADO*MERCADOLIVRE OSASCO BRA", amount, date(2026, month, day)))
    session.add(_tx(user_id, ws, card, "MERCADO*DISTRIBRASIL RIO BRA", "33.00", date(2026, 11, 9)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 9))

    brands = {i.brand for i in result.items}
    assert "jim" not in brands
    assert {"padaria", "salao"} <= brands
    platform = next(i for i in result.items if i.brand == "mercadolivre")
    assert platform.platform_name == "Mercado Livre"
    assert platform.occurrence_count == 7  # the seller's line joins the platform
    assert platform.merchant_names[0] == "MERCADO*MERCADOLIVRE OSASCO BRA"  # the most frequent first


@pytest.mark.asyncio
async def test_a_brand_written_two_ways_is_one_habit_under_the_bigger_key_but_other_brands_stay_apart(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for month in (9, 10, 11):
        session.add(_tx(user_id, ws, card, "PADARIA CENTRAL", f"{15 + (month * 37 + 5 * 11) % 29}.{(month * 13 + 5) % 90 + 10}", date(2026, month, 5)))
        session.add(_tx(user_id, ws, card, "PADARIA CENTRAL", f"{17 + (month * 37 + 19 * 11) % 29}.{(month * 13 + 19) % 90 + 10}", date(2026, month, 19)))
        session.add(_tx(user_id, ws, card, "PADARIA CENTRL", f"{9 + (month * 37 + 12 * 11) % 29}.{(month * 13 + 12) % 90 + 10}", date(2026, month, 12)))
        session.add(_tx(user_id, ws, card, "POSTO IPIRANGA", f"{100 + (month * 37 + 6 * 11) % 29}.{(month * 13 + 6) % 90 + 10}", date(2026, month, 6)))
        session.add(_tx(user_id, ws, card, "POSTO IPIRANGA", f"{120 + (month * 37 + 21 * 11) % 29}.{(month * 13 + 21) % 90 + 10}", date(2026, month, 21)))
        session.add(_tx(user_id, ws, card, "POSTO SHELL", f"{90 + (month * 37 + 13 * 11) % 29}.{(month * 13 + 13) % 90 + 10}", date(2026, month, 13)))
        session.add(_tx(user_id, ws, card, "POSTO SHELL", f"{80 + (month * 37 + 27 * 11) % 29}.{(month * 13 + 27) % 90 + 10}", date(2026, month, 27)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 9))

    by_key = {i.key: i for i in result.items}
    bakery = by_key["padaria central:habit"]
    assert bakery.occurrence_count == 9
    assert bakery.merchant_names == ["PADARIA CENTRAL", "PADARIA CENTRL"]
    assert "padaria centrl:habit" not in by_key
    assert {"posto ipiranga:habit", "posto shell:habit"} <= set(by_key)


@pytest.mark.asyncio
async def test_a_habit_has_twelve_months_of_series_and_a_trend_over_complete_months(session):
    user_id, ws, card, _ = await _card_workspace(session)
    # Jun-Aug: R$ 100 a month; Sep-Nov: R$ 130 a month; Dec (in progress): R$ 20.
    plan = {
        6: ("37.00", "63.00"), 7: ("45.00", "55.00"), 8: ("21.00", "79.00"),
        9: ("52.00", "78.00"), 10: ("61.00", "69.00"), 11: ("33.00", "97.00"),
        12: ("20.00",),
    }
    for month, amounts in plan.items():
        for i, amount in enumerate(amounts):
            session.add(_tx(user_id, ws, card, "CAFETERIA GRAO", amount, date(2026, month, 3 + i * 10)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 9))

    [habit] = result.items
    assert [p.month for p in habit.monthly_series][0] == "2026-01"
    assert [p.month for p in habit.monthly_series][-1] == "2026-12"
    assert len(habit.monthly_series) == 12
    by_month = {p.month: p for p in habit.monthly_series}
    assert by_month["2026-02"].total == Decimal("0.00") and by_month["2026-02"].count == 0
    assert by_month["2026-10"].total == Decimal("130.00") and by_month["2026-10"].count == 2
    assert habit.trend_pct == Decimal("30.0")  # 390 against 300; December is left out


@pytest.mark.asyncio
async def test_a_young_habit_has_no_trend(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for d, amount in (("2026-11-03", "50.00"), ("2026-11-20", "40.00"), ("2026-12-02", "80.00")):
        session.add(_tx(user_id, ws, card, "CAFETERIA GRAO", amount, date.fromisoformat(d)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 9))

    [habit] = result.items
    assert habit.trend_pct is None
    assert len(habit.monthly_series) == 12


@pytest.mark.asyncio
async def test_a_plan_cancelled_after_two_months_stays_a_stopped_subscription(session):
    user_id, ws, card, _ = await _card_workspace(session)
    # Two charges at the same price, a month apart, then nothing for months.
    for month in (3, 4):
        session.add(_tx(user_id, ws, card, "WELLHUB SHAYANA AUGUST SAO PAULO BRA", "44.90", date(2026, month, 10)))
    # Another name for the same kind of charge ("EC *MP*" and "MP *" both mean Mercado Pago).
    session.add(_tx(user_id, ws, card, "MP *APPLETVMLB", "15.33", date(2026, 9, 16)))
    session.add(_tx(user_id, ws, card, "EC *MP*APPLETVMLB OSASCO BRA", "15.33", date(2026, 10, 16)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 20))

    assert {(i.kind, i.is_active) for i in result.items} == {(CardRecurringKindEnum.SUBSCRIPTION, False)}
    assert len(result.items) == 2
    assert result.active_subscriptions_monthly == Decimal("0")


@pytest.mark.asyncio
async def test_two_plans_of_one_brand_billed_on_different_days_at_the_same_price_are_two_subscriptions(session):
    user_id, ws, card, _ = await _card_workspace(session)
    # Two people on one plan: the 2nd and the 10th, a cent apart, two months.
    for month in (1, 2):
        session.add(_tx(user_id, ws, card, "WELLHUB GYMPASS BR WEL SAO PAULO BRA", "44.89", date(2026, month, 2)))
        session.add(_tx(user_id, ws, card, "WELLHUB GYMPASS BR WEL SAO PAULO BRA", "44.90", date(2026, month, 10)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 20))

    assert [(i.kind, i.occurrence_count) for i in result.items] == [(CardRecurringKindEnum.SUBSCRIPTION, 2)] * 2

async def test_a_habit_stops_after_60_days_without_a_purchase_but_a_subscription_after_45(session):
    user_id, ws, card, _ = await _card_workspace(session)
    today = date(2026, 12, 20)
    # A habit (two purchases a month) last bought 55 days ago, and one 61 days ago.
    for brand, last in (("Quitanda Verde", today - timedelta(days=55)), ("Sebo Norte", today - timedelta(days=61))):
        for back in (0, 1, 2):
            month = last.replace(day=1) - timedelta(days=30 * back)
            for day in (3, 17):
                session.add(_tx(user_id, ws, card, brand, f"{20 + day}.00", month.replace(day=day) if back else last))
    # A monthly subscription whose last charge was 50 days ago.
    for charged in (date(2026, 6, 30), date(2026, 7, 31), date(2026, 8, 31), date(2026, 9, 30), date(2026, 10, 31)):
        session.add(_tx(user_id, ws, card, "Streamy", "9.90", charged))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=today)

    by_brand = {i.brand: i for i in result.items}
    assert by_brand["quitanda"].kind == CardRecurringKindEnum.HABIT and by_brand["quitanda"].is_active
    assert by_brand["sebo"].kind == CardRecurringKindEnum.HABIT and not by_brand["sebo"].is_active
    assert by_brand["streamy"].kind == CardRecurringKindEnum.SUBSCRIPTION and not by_brand["streamy"].is_active


@pytest.mark.asyncio
async def test_a_plan_cancelled_after_two_months_beside_another_running_plan_of_the_brand(session):
    user_id, ws, card, _ = await _card_workspace(session)
    # One brand, two people: one plan still running, the other cancelled after two charges.
    for month in range(3, 13):
        session.add(_tx(user_id, ws, card, "WELLHUB CAIO HENRIQUE SAO PAULO BRA", "54.90", date(2026, month, 2)))
    for month in (3, 4):
        session.add(_tx(user_id, ws, card, "WELLHUB SHAYANA AUGUST SAO PAULO BRA", "44.90", date(2026, month, 10)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 20))

    assert {i.kind for i in result.items} == {CardRecurringKindEnum.SUBSCRIPTION}
    assert sorted((i.last_amount, i.is_active) for i in result.items) == [
        (Decimal("44.90"), False), (Decimal("54.90"), True),
    ]


@pytest.mark.asyncio
async def test_a_store_with_loose_purchases_beside_a_two_month_pair_stays_a_habit(session):
    user_id, ws, card, _ = await _card_workspace(session)
    for month in (3, 4):
        session.add(_tx(user_id, ws, card, "MERCADINHO CENTRAL", "44.90", date(2026, month, 10)))
    session.add(_tx(user_id, ws, card, "MERCADINHO CENTRAL", "133.20", date(2026, 3, 22)))
    session.add(_tx(user_id, ws, card, "MERCADINHO CENTRAL", "71.05", date(2026, 4, 25)))
    await session.commit()

    result = await detect_card_recurring(session, ws.id, reference_date=date(2026, 12, 20))

    assert {i.kind for i in result.items} == {CardRecurringKindEnum.HABIT}
