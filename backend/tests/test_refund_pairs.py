"""Which charge a card refund undoes (ADR 0222)."""

import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from app.services.card_recurring_service import refund_pairs

CARD = uuid.uuid4()


def _row(type_: str, day: int, description: str | None, amount: str = "50.00") -> Any:
    return SimpleNamespace(
        id=uuid.uuid4(), account_id=CARD, type=type_, date=date(2026, 4, day),
        amount=Decimal(amount), description=description,
    )


def test_a_refund_goes_to_the_charge_of_its_name():
    fuel, app, back = _row("debit", 7, "CORNER GAS"), _row("debit", 12, "BOOK APP"), _row("credit", 12, "BOOK APP")
    assert refund_pairs([fuel, app, back]) == {app.id: back.id}


def test_the_word_refund_on_the_credit_is_no_part_of_the_name():
    fuel, fee = _row("debit", 7, "CORNER GAS"), _row("debit", 12, "Tarifa Anuidade")
    back = _row("credit", 13, "Estorno Tarifa Anuidade")
    assert refund_pairs([fuel, fee, back]) == {fee.id: back.id}


def test_a_refund_that_names_nobody_goes_to_the_oldest_charge_of_its_amount():
    for line in ("Refund", None):
        fuel, app, back = _row("debit", 7, "CORNER GAS"), _row("debit", 12, "BOOK APP"), _row("credit", 12, line)
        assert refund_pairs([fuel, app, back]) == {fuel.id: back.id}


def test_a_name_does_not_stretch_the_days_a_refund_may_take():
    old, back = _row("debit", 1, "BOOK APP"), _row("credit", 20, "BOOK APP")
    assert refund_pairs([old, back]) == {}


def test_each_refund_undoes_one_charge():
    fuel, app = _row("debit", 7, "CORNER GAS"), _row("debit", 8, "BOOK APP")
    named, unnamed = _row("credit", 9, "BOOK APP"), _row("credit", 9, "Refund")
    assert refund_pairs([fuel, app, unnamed, named]) == {app.id: named.id, fuel.id: unnamed.id}
