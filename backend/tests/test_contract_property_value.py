"""A property being paid off to its builder: class, value and what is owed (ADR 0149)."""
from __future__ import annotations

import uuid
from datetime import timedelta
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
from app.services import dashboard_service
from app.services.asset_classification import classify, contract_paid_off
from app.services.asset_service import get_asset_values_at
from app.services.debt_overview_service import build_debt_overview
from app.services.loan_schedule import add_months

pytestmark = pytest.mark.asyncio

TODAY = app_today()
NEXT = TODAY + timedelta(days=10)


def _asset(user: User, workspace, name: str, *, type: str, value: str, method: str, **fields) -> Asset:
    asset = Asset(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name=name, type=type,
        currency="BRL", valuation_method=method, position=0, **fields,
    )
    asset.values = [
        AssetValue(asset_id=asset.id, workspace_id=workspace.id, amount=Decimal(value),
                   date=add_months(TODAY, -3), source="manual")
    ]
    return asset


def _bill(user: User, workspace, account: Account, asset: Asset, amount: str, months: int) -> RecurringTransaction:
    return RecurringTransaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=account.id,
        description=f"PARCELA {asset.name}", amount=Decimal(amount), currency="BRL", type="debit",
        frequency="monthly", day_of_month=NEXT.day, start_date=add_months(NEXT, -6),
        end_date=add_months(NEXT, months - 1), next_occurrence=NEXT, is_active=True,
        auto_generate=False, asset_id=asset.id,
    )


async def _world(session: AsyncSession, user: User, workspace) -> dict[str, Asset]:
    account = Account(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name="Conta",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    # Worth what was paid (10 000): 20 000 of the contract left, in 10 bills of 2 000.
    paid = _asset(user, workspace, "Planta a custo", type="pre_construction", value="10000",
                  method="contributions", purchase_price=Decimal("10000"), committed_amount=Decimal("30000"))
    # The same contract entered at a typed market value of 40 000.
    market = _asset(user, workspace, "Planta a mercado", type="pre_construction", value="40000",
                    method="manual", purchase_price=Decimal("10000"), committed_amount=Decimal("30000"))
    session.add_all([account, paid, market,
                     _bill(user, workspace, account, paid, "2000", 10),
                     _bill(user, workspace, account, market, "2000", 10)])
    await session.commit()
    return {"paid": paid, "market": market}


def _asset_plain(**fields) -> Asset:
    return Asset(id=uuid.uuid4(), name="Lote", currency="BRL", valuation_method="contributions", **fields)


def test_a_property_off_plan_is_real_estate_once_its_contract_is_paid():
    open_contract = _asset_plain(type="pre_construction", purchase_price=Decimal("10000"),
                                 contributed_amount=Decimal("5000"), committed_amount=Decimal("30000"))
    assert not contract_paid_off(open_contract)
    assert classify(open_contract, TODAY).asset_class == "in_payment"

    paid = _asset_plain(type="pre_construction", purchase_price=Decimal("10000"),
                        contributed_amount=Decimal("20000"), committed_amount=Decimal("30000"))
    assert contract_paid_off(paid)
    assert classify(paid, TODAY).asset_class == "real_estate"
    assert classify(paid, TODAY).liquidity == "illiquid"


def test_the_class_does_not_move_without_a_contract_total_or_for_other_types():
    no_total = _asset_plain(type="pre_construction", purchase_price=Decimal("10000"))
    assert classify(no_total, TODAY).asset_class == "in_payment"
    quota = _asset_plain(type="consortium", purchase_price=Decimal("30000"), committed_amount=Decimal("30000"))
    assert classify(quota, TODAY).asset_class == "in_payment"


def test_a_class_set_by_hand_wins_over_the_paid_off_rule():
    paid = _asset_plain(type="pre_construction", purchase_price=Decimal("30000"),
                        committed_amount=Decimal("30000"), asset_class="in_payment")
    assert classify(paid, TODAY).asset_class == "in_payment"


async def test_a_value_entered_by_hand_counts_as_typed_and_is_not_cut(
    session: AsyncSession, test_user: User, test_workspace
):
    """It may be the cost or the full price: net worth cannot tell, so it takes
    the value as typed and the contract's balance stays in Debts alone (ADR 0149)."""
    await _world(session, test_user, test_workspace)
    totals, primary = await get_asset_values_at(
        session, test_workspace.id, primary_currency="BRL", by_workspace=True
    )
    assert totals == {"BRL": pytest.approx(10000 + 40000)}
    assert primary == pytest.approx(50000)


async def test_the_dashboard_shows_the_contracts_owed_beside_net_worth(
    session: AsyncSession, test_user: User, test_workspace
):
    await _world(session, test_user, test_workspace)
    summary = await dashboard_service.get_summary(session, test_workspace.id, test_user.id)
    debts = await build_debt_overview(session, test_workspace.id)
    # Debts lists both contracts, 20 000 each; the dashboard shows only the one
    # worth what was paid, the other being worth a value typed by hand.
    assert debts.summary.total_contracts == Decimal("40000.00")
    assert summary.contracts_owed_primary == pytest.approx(20000)
    # That asset in full less its debt is what net worth already holds.
    assert summary.assets_value_primary == pytest.approx(10000 + 40000)


async def test_the_contributions_read_carries_the_owed_balance(
    client: AsyncClient, auth_headers: dict, session: AsyncSession, test_user: User, test_workspace
):
    assets = await _world(session, test_user, test_workspace)
    paid = (await client.get(f"/api/assets/{assets['paid'].id}/contributions", headers=auth_headers)).json()
    assert paid["contract_owed"] == pytest.approx(20000)
    assert paid["valued_by_payments"] is True
    market = (await client.get(f"/api/assets/{assets['market'].id}/contributions", headers=auth_headers)).json()
    assert market["contract_owed"] == pytest.approx(20000)
    assert market["valued_by_payments"] is False
