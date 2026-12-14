"""Assets still being paid off under a contract are debt (ADR 0140)."""
from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.asset import Asset
from app.models.asset_value import AssetValue
from app.models.recurring_transaction import RecurringTransaction
from app.models.user import User
from app.services.debt_overview_service import build_debt_overview
from app.services.loan_schedule import add_months

pytestmark = pytest.mark.asyncio

TODAY = app_today()
# Every bill's next payment, inside the next 30 days.
NEXT = TODAY + timedelta(days=10)


def _after(months: int) -> date:
    return add_months(NEXT, months)


def _month(offset: int) -> date:
    return add_months(TODAY.replace(day=10), offset)


def _asset(user: User, workspace, name: str, *, type: str, **fields) -> Asset:
    asset = Asset(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name=name, type=type,
        currency="BRL", valuation_method="manual", position=0, **fields,
    )
    asset.values = [
        AssetValue(asset_id=asset.id, workspace_id=workspace.id, amount=Decimal("1000"),
                   date=_month(-6), source="manual")
    ]
    return asset


def _bill(user: User, workspace, account: Account, asset: Asset, amount: str, *, end: date | None,
          active: bool = True, frequency: str = "monthly") -> RecurringTransaction:
    return RecurringTransaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=account.id,
        description=f"PARCELA {asset.name}", amount=Decimal(amount), currency="BRL", type="debit",
        frequency=frequency, day_of_month=NEXT.day, start_date=add_months(NEXT, -6), end_date=end,
        next_occurrence=NEXT, is_active=active, auto_generate=False, asset_id=asset.id,
    )


async def _world(session: AsyncSession, user: User, workspace) -> None:
    account = Account(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name="Conta",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    # 12 installments of 1 500 left, and 7 000 of the contract no bill schedules.
    lote = _asset(user, workspace, "Lote na planta", type="pre_construction",
                  purchase_price=Decimal("5000"), committed_amount=Decimal("30000"))
    # No end date and a letter of 50 000: what the contract says is left.
    carta = _asset(user, workspace, "Consórcio com carta", type="consortium",
                   purchase_price=Decimal("2000"), committed_amount=Decimal("50000"))
    # No end date and no contract total: on the list, balance unknown.
    aberto = _asset(user, workspace, "Consórcio aberto", type="consortium")
    # A fund with committed capital: 10 000 paid, three calls of 5 000 left.
    fundo = _asset(user, workspace, "Fundo de startups", type="investment",
                   purchase_price=Decimal("10000"), committed_amount=Decimal("25000"))
    # Not debt: a bill into an investment with no contract, an ended bill, a sold property.
    poupanca = _asset(user, workspace, "Aporte mensal", type="investment")
    quitado = _asset(user, workspace, "Consórcio quitado", type="consortium")
    vendido = _asset(user, workspace, "Planta vendida", type="pre_construction", sell_date=_month(-1))
    session.add_all(
        [
            account, lote, carta, aberto, fundo, poupanca, quitado, vendido,
            _bill(user, workspace, account, poupanca, "300", end=None),
            _bill(user, workspace, account, lote, "1500", end=_after(11)),
            _bill(user, workspace, account, carta, "800", end=None),
            _bill(user, workspace, account, aberto, "600", end=None),
            _bill(user, workspace, account, fundo, "5000", end=_after(2)),
            _bill(user, workspace, account, quitado, "700", end=None, active=False),
            _bill(user, workspace, account, vendido, "900", end=_after(11)),
        ]
    )
    await session.commit()


async def test_contracts_being_paid_off_are_debt(session: AsyncSession, test_user: User, test_workspace):
    await _world(session, test_user, test_workspace)
    result = await build_debt_overview(session, test_workspace.id)

    by_name = {item.name: item for item in result.contracts}
    assert set(by_name) == {"Lote na planta", "Consórcio com carta", "Consórcio aberto", "Fundo de startups"}
    assert all(item.kind == "contract" for item in result.contracts)

    lote = by_name["Lote na planta"]
    assert lote.balance == Decimal("18000.00") + Decimal("7000.00")
    assert lote.unscheduled == Decimal("7000.00")
    assert lote.monthly_payment == Decimal("1500.00")
    assert lote.next_payment == Decimal("1500.00")
    assert lote.next_payment_date == NEXT
    assert lote.due_next_30_days == Decimal("1500.00")
    assert lote.payoff_date == _after(11)
    assert lote.progress == Decimal("0.1667")  # 5 000 of 30 000
    assert not lote.open_ended

    carta = by_name["Consórcio com carta"]
    assert carta.open_ended and not carta.balance_unknown
    assert carta.balance == Decimal("48000.00")
    assert carta.unscheduled is None
    assert carta.payoff_date is None

    aberto = by_name["Consórcio aberto"]
    assert aberto.balance_unknown
    assert aberto.balance == Decimal("0.00")
    assert aberto.monthly_payment == Decimal("600.00")

    fundo = by_name["Fundo de startups"]
    assert fundo.balance == Decimal("15000.00")
    assert fundo.unscheduled is None
    assert fundo.progress == Decimal("0.4000")

    summary = result.summary
    assert summary.total_contracts == Decimal("88000.00")
    assert summary.total_debt == Decimal("88000.00")  # nothing with interest here
    assert summary.grand_total == summary.total_debt + summary.total_commitments
    # The next installment of each: 1 500 + 800 + 600 + 5 000.
    assert summary.monthly_cost == Decimal("7900.00")
    parts = {p.name: p.amount for p in result.monthly_cost_parts if p.group == "contracts"}
    assert parts == {
        "Lote na planta": Decimal("1500.00"), "Consórcio com carta": Decimal("800.00"),
        "Consórcio aberto": Decimal("600.00"), "Fundo de startups": Decimal("5000.00"),
    }
    assert sum((p.amount for p in result.monthly_cost_parts), Decimal("0")) == summary.monthly_cost
    assert summary.debt_free_on_partial  # two have no end date


async def test_a_paid_off_contract_is_not_listed(session: AsyncSession, test_user: User, test_workspace):
    paid = _asset(test_user, test_workspace, "Planta quitada", type="pre_construction",
                  purchase_price=Decimal("30000"), committed_amount=Decimal("30000"))
    session.add(paid)
    await session.commit()

    result = await build_debt_overview(session, test_workspace.id)
    assert result.contracts == []
    assert result.summary.total_contracts == Decimal("0")


async def test_the_debts_route_returns_contracts(
    client: AsyncClient, session: AsyncSession, test_user: User, test_workspace, auth_headers
):
    await _world(session, test_user, test_workspace)
    response = await client.get("/api/forecast/debts", headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert {item["name"] for item in body["contracts"]} == {
        "Lote na planta", "Consórcio com carta", "Consórcio aberto", "Fundo de startups"
    }
    assert Decimal(body["summary"]["total_contracts"]) == Decimal("88000.00")


async def test_a_yearly_call_is_not_a_month_s_cost(session: AsyncSession, test_user: User, test_workspace):
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Conta",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    fundo = _asset(test_user, test_workspace, "Fundo", type="investment",
                   purchase_price=Decimal("60000"), committed_amount=Decimal("80000"))
    call = _bill(test_user, test_workspace, account, fundo, "20000", end=None, frequency="yearly")
    call.next_occurrence = TODAY + timedelta(days=90)
    call.start_date = call.end_date = call.next_occurrence
    session.add_all([account, fundo, call])
    await session.commit()

    [item] = (await build_debt_overview(session, test_workspace.id)).contracts
    assert item.balance == Decimal("20000.00")
    assert item.monthly_payment is None
    assert item.next_payment == Decimal("20000.00")
    assert item.next_payment_date == TODAY + timedelta(days=90)
    assert item.due_next_30_days == Decimal("0.00")
    assert (await build_debt_overview(session, test_workspace.id)).summary.monthly_cost == Decimal("0.00")


async def test_bills_corrected_past_the_contract_owe_what_they_pay(
    session: AsyncSession, test_user: User, test_workspace
):
    """Installments corrected by an index pay more than the original contract:
    what is owed is what they still pay, nothing is "unscheduled", and the share
    paid is over what was paid plus what is left, not over the old total."""
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Conta",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    # 10 000 paid, 12 × 2 000 = 24 000 left: 34 000 against a contract of 30 000.
    planta = _asset(test_user, test_workspace, "Planta corrigida", type="pre_construction",
                    purchase_price=Decimal("10000"), committed_amount=Decimal("30000"))
    session.add_all([account, planta, _bill(test_user, test_workspace, account, planta, "2000", end=_after(11))])
    await session.commit()

    (item,) = (await build_debt_overview(session, test_workspace.id)).contracts
    assert item.balance == Decimal("24000.00")
    assert item.unscheduled is None
    assert item.progress == Decimal("0.2941")  # 10 000 of 34 000, not of 30 000
