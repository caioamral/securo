"""A provider's reserves the person marks as theirs count in net worth (ADR 0146).

Off by default and by the sync. On, a reserve is in net worth for today and
later; it never reaches an account balance, the cash balance or the available
balance, and an earlier date has no stored amount to carry.
"""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.account_reserved_balance import AccountReservedBalance
from app.models.transaction import Transaction
from app.services import reserved_balance_service
from app.services.dashboard_service import get_summary
from app.services.report_service import _net_worth_at


async def _account(session, test_user, test_workspace, balance="2404.66"):
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Mercado Pago", type="checking", balance=Decimal(balance), currency="BRL",
    )
    session.add(account)
    session.add(Transaction(
        id=uuid.uuid4(), user_id=test_user.id, account_id=account.id,
        description="Opening balance", amount=Decimal(balance),
        date=app_today() - timedelta(days=60), type="credit",
        source="opening_balance", currency="BRL", status="posted",
    ))
    await session.commit()
    return account


async def _reserve(session, workspace_id, account_id, external_id, name, amount, counts=False):
    row = AccountReservedBalance(
        id=uuid.uuid4(), workspace_id=workspace_id, account_id=account_id,
        external_id=external_id, name=name, currency="BRL", amount=Decimal(amount),
        counts_in_net_worth=counts,
    )
    session.add(row)
    await session.commit()
    return row


@pytest.mark.asyncio
async def test_a_reserve_is_off_by_default(session, test_user, test_workspace):
    account = await _account(session, test_user, test_workspace)
    row = await _reserve(session, test_workspace.id, account.id, "casamento", "Casamento", "63159.61")
    fresh = (await session.execute(select(AccountReservedBalance))).scalar_one()
    assert fresh.id == row.id and fresh.counts_in_net_worth is False
    assert await reserved_balance_service.counted_by_currency(session, test_workspace.id) == {}


@pytest.mark.asyncio
async def test_counted_sums_only_the_marked_reserves_per_currency(session, test_user, test_workspace):
    account = await _account(session, test_user, test_workspace)
    await _reserve(session, test_workspace.id, account.id, "a", "Casamento", "63159.61", counts=True)
    await _reserve(session, test_workspace.id, account.id, "b", "Macbook", "6640.72", counts=True)
    await _reserve(session, test_workspace.id, account.id, "c", "Bloqueio", "900.00", counts=False)
    totals = await reserved_balance_service.counted_by_currency(session, test_workspace.id)
    assert totals == {"BRL": pytest.approx(69800.33)}
    # Under a collection only its accounts' reserves are counted.
    assert await reserved_balance_service.counted_by_currency(session, test_workspace.id, []) == {}


@pytest.mark.asyncio
async def test_a_closed_account_keeps_its_reserves_out(session, test_user, test_workspace):
    account = await _account(session, test_user, test_workspace)
    await _reserve(session, test_workspace.id, account.id, "a", "Casamento", "100.00", counts=True)
    account.is_closed = True
    await session.commit()
    assert await reserved_balance_service.counted_by_currency(session, test_workspace.id) == {}


@pytest.mark.asyncio
async def test_dashboard_net_worth_counts_a_marked_reserve_but_not_cash(
    session, test_user, test_workspace,
):
    account = await _account(session, test_user, test_workspace, balance="2404.66")
    await _reserve(session, test_workspace.id, account.id, "a", "Casamento", "63159.61", counts=True)
    await _reserve(session, test_workspace.id, account.id, "b", "Bloqueio", "900.00", counts=False)

    summary = await get_summary(session, test_workspace.id, test_user.id)

    assert summary.total_balance_primary == pytest.approx(2404.66 + 63159.61)
    assert summary.reserved_counted_primary == pytest.approx(63159.61)
    # Money in the accounts is what it was: the reserve is not cash.
    assert summary.cash_balance_primary == pytest.approx(2404.66)


@pytest.mark.asyncio
async def test_dashboard_net_worth_is_unchanged_with_no_reserve_marked(
    session, test_user, test_workspace,
):
    account = await _account(session, test_user, test_workspace, balance="2404.66")
    await _reserve(session, test_workspace.id, account.id, "a", "Casamento", "63159.61")

    summary = await get_summary(session, test_workspace.id, test_user.id)

    assert summary.total_balance_primary == pytest.approx(2404.66)
    assert summary.reserved_counted_primary == 0


@pytest.mark.asyncio
async def test_a_past_month_does_not_carry_the_reserve(session, test_user, test_workspace):
    account = await _account(session, test_user, test_workspace, balance="2404.66")
    await _reserve(session, test_workspace.id, account.id, "a", "Casamento", "63159.61", counts=True)
    past = (app_today().replace(day=1) - timedelta(days=40)).replace(day=1)

    summary = await get_summary(session, test_workspace.id, test_user.id, month=past)

    assert summary.reserved_counted_primary == 0
    assert summary.total_balance_primary == pytest.approx(2404.66)


@pytest.mark.asyncio
async def test_net_worth_report_lists_the_reserve_with_the_accounts(
    session, test_user, test_workspace,
):
    account = await _account(session, test_user, test_workspace, balance="1000.00")
    await _reserve(session, test_workspace.id, account.id, "a", "Casamento", "5000.00", counts=True)
    today = app_today()

    point = await _net_worth_at(session, test_workspace.id, today, "BRL")
    before = await _net_worth_at(session, test_workspace.id, today - timedelta(days=30), "BRL")

    assert point.value == pytest.approx(6000.00)
    assert point.breakdowns["accounts"] == pytest.approx(6000.00)
    item = next(c for c in point.composition if c.key != str(account.id))
    assert item.group == "accounts" and item.value == pytest.approx(5000.00)
    assert "Casamento" in item.label
    assert before.value == pytest.approx(1000.00)


@pytest.mark.asyncio
async def test_the_switch_route_marks_and_unmarks_a_reserve(
    client, auth_headers, session, test_user, test_workspace,
):
    account = await _account(session, test_user, test_workspace)
    row = await _reserve(session, test_workspace.id, account.id, "a", "Casamento", "100.00")
    url = f"/api/accounts/{account.id}/reserved-balances/{row.id}"

    on = await client.patch(url, headers=auth_headers, json={"counts_in_net_worth": True})
    assert on.status_code == 200 and on.json()["counts_in_net_worth"] is True
    listed = await client.get("/api/accounts", headers=auth_headers)
    reserve = next(a for a in listed.json() if a["id"] == str(account.id))["reserved_balances"][0]
    assert reserve["counts_in_net_worth"] is True

    off = await client.patch(url, headers=auth_headers, json={"counts_in_net_worth": False})
    assert off.json()["counts_in_net_worth"] is False


@pytest.mark.asyncio
async def test_the_switch_route_needs_write_access_and_the_right_account(
    client, auth_headers, viewer_auth_headers, session, test_user, test_workspace,
):
    account = await _account(session, test_user, test_workspace)
    other = await _account(session, test_user, test_workspace)
    row = await _reserve(session, test_workspace.id, account.id, "a", "Casamento", "100.00")
    body = {"counts_in_net_worth": True}

    viewer = await client.patch(
        f"/api/accounts/{account.id}/reserved-balances/{row.id}", headers=viewer_auth_headers, json=body
    )
    assert viewer.status_code == 403
    # The reserve belongs to another account: not found, not changed.
    wrong = await client.patch(
        f"/api/accounts/{other.id}/reserved-balances/{row.id}", headers=auth_headers, json=body
    )
    assert wrong.status_code == 404
    missing = await client.patch(
        f"/api/accounts/{account.id}/reserved-balances/{uuid.uuid4()}", headers=auth_headers, json=body
    )
    assert missing.status_code == 404
    assert (await session.get(AccountReservedBalance, row.id)).counts_in_net_worth is False
