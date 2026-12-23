"""What went into each bank reserve, from the rows that name it (ADR 0202)."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import delete, event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.models.account import Account
from app.models.asset import Asset
from app.models.asset_value import AssetValue
from app.models.transaction import Transaction
from app.providers.base import AccountData, ConnectionData, ReservedBalanceData
from app.providers.benchmark import BenchmarkHistoryPoint
from app.services import asset_contribution_service, reserve_contribution_service
from app.services.account_service import sync_opening_balance_for_connected_account
from app.services.asset_service import _asset_to_read
from app.services.connection_service import handle_oauth_callback, sync_connection
from app.services.dashboard_service import _account_balance_at
from app.services.portfolio_performance_service import get_portfolio_performance
from app.services.reserve_contribution_service import (
    MEASURED_KEY,
    measured,
    pattern_for,
    reserve_name_in,
)


def _account(reserves: list[tuple[str, str, str]], name: str = "Mercado Pago") -> AccountData:
    return AccountData(
        external_id="mp-acc-1",
        name=name,
        type="checking",
        balance=Decimal("1000.00"),
        currency="BRL",
        reserved_balances=[
            ReservedBalanceData(external_id=ext, name=name, currency="BRL", amount=Decimal(amount))
            for ext, name, amount in reserves
        ],
    )


RESERVES = [("wedding", "Casamento", "1000.00"), ("laptop", "Macbook", "500.00")]


def _patches(provider):
    return (
        patch("app.services.connection_service.get_provider", return_value=provider),
        patch("app.services.connection_service.detect_transfer_pairs", new_callable=AsyncMock),
        patch("app.services.connection_service.stamp_primary_amount", new_callable=AsyncMock),
        patch("app.services.connection_service.apply_rules_to_transaction", new_callable=AsyncMock),
    )


async def _connect(
    session, user, workspace, institution="Mercado Pago", reserves=RESERVES, account_name="Mercado Pago"
):
    """Import the bank, then sync once so each reserve becomes an asset."""
    importer = AsyncMock()
    importer.handle_oauth_callback = AsyncMock(
        return_value=ConnectionData(
            external_id=f"ext-{uuid.uuid4().hex[:8]}",
            institution_name=institution,
            credentials={"token": "abc"},
            accounts=[_account(reserves, account_name)],
        )
    )
    importer.get_transactions = AsyncMock(return_value=[])
    a, b, c, d = _patches(importer)
    with a, b, c, d:
        conn = await handle_oauth_callback(session, workspace.id, user.id, "code", "pluggy")
    await _sync(session, conn, user, workspace, reserves, account_name)
    account = (
        await session.execute(select(Account).where(Account.connection_id == conn.id))
    ).scalar_one()
    return conn, account


async def _sync(session, conn, user, workspace, reserves=RESERVES, account_name="Mercado Pago"):
    provider = AsyncMock()
    provider.refresh_credentials = AsyncMock(return_value={"token": "refreshed"})
    provider.get_accounts = AsyncMock(return_value=[_account(reserves, account_name)])
    provider.get_transactions = AsyncMock(return_value=[])
    provider.get_holdings = AsyncMock(return_value=[])
    a, b, c, d = _patches(provider)
    with a, b, c, d:
        await sync_connection(session, conn.id, workspace.id, user.id)


async def _row(session, account, description, amount, type_, days_ago) -> Transaction:
    tx = Transaction(
        id=uuid.uuid4(),
        user_id=account.user_id,
        workspace_id=account.workspace_id,
        account_id=account.id,
        description=description,
        amount=Decimal(amount),
        currency="BRL",
        date=app_today() - timedelta(days=days_ago),
        type=type_,
        source="sync",
    )
    session.add(tx)
    await session.commit()
    return tx


async def _pair(session, account, name, amount, deposit, days_ago):
    """A move as Mercado Pago writes it: the named row and its mirror."""
    if deposit:
        named = await _row(session, account, f"Dinheiro reservado {name}", amount, "debit", days_ago)
        await _row(session, account, "Dinheiro reservado", amount, "credit", days_ago)
    else:
        named = await _row(session, account, f"Dinheiro retirado {name}", amount, "credit", days_ago)
        await _row(session, account, "Dinheiro retirado", amount, "debit", days_ago)
    return named


async def _reserves(session, workspace_id) -> dict[str, Asset]:
    rows = (
        await session.execute(
            select(Asset).where(
                Asset.workspace_id == workspace_id, Asset.external_id.like("reserve:%")
            )
        )
    ).scalars()
    return {asset.name: asset for asset in rows}


async def _linked(session, asset_id) -> list[str]:
    return list(
        (
            await session.execute(
                select(Transaction.description)
                .where(Transaction.asset_id == asset_id)
                .order_by(Transaction.date)
            )
        ).scalars()
    )


# --- the statement's wording -------------------------------------------------


def test_only_mercado_pago_has_a_pattern():
    assert pattern_for("Mercado Pago") is not None
    assert pattern_for("  MERCADO   pago ") is not None
    assert pattern_for("Nubank") is None
    assert pattern_for(None) is None


def test_a_row_names_its_reserve_only_on_the_side_of_the_move():
    pattern = pattern_for("Mercado Pago")
    assert pattern is not None
    assert reserve_name_in("Dinheiro reservado Casamento", "debit", pattern) == "casamento"
    assert reserve_name_in("Dinheiro retirado Cofrinho da Virada", "credit", pattern) == (
        "cofrinho da virada"
    )
    # The mirror, with or without the name, is not the move.
    assert reserve_name_in("Dinheiro reservado Casamento", "credit", pattern) is None
    assert reserve_name_in("Dinheiro retirado Casamento", "debit", pattern) is None
    assert reserve_name_in("Dinheiro reservado", "debit", pattern) is None
    assert reserve_name_in("Pix enviado Casamento", "debit", pattern) is None


def test_a_gain_is_believable_only_within_what_a_reserve_earns():
    today = date(2026, 12, 19)
    two_months_ago = today - timedelta(days=61)
    assert measured(Decimal("1000"), Decimal("1010"), two_months_ago, today)
    assert measured(Decimal("1000"), Decimal("998"), two_months_ago, today)
    # Over 2% a month: a deposit before the history began.
    assert not measured(Decimal("1000"), Decimal("1100"), two_months_ago, today)
    # A loss past 0.5%: a withdrawal nobody linked.
    assert not measured(Decimal("1000"), Decimal("990"), two_months_ago, today)
    # More taken out than put in: the start is missing.
    assert not measured(Decimal("-50"), Decimal("1000"), two_months_ago, today)
    assert not measured(None, Decimal("1000"), two_months_ago, today)


# --- linking -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_only_the_named_rows_are_linked(
    session: AsyncSession, test_user, test_workspace
):
    conn, account = await _connect(session, test_user, test_workspace)
    await _pair(session, account, "Casamento", "1200.00", True, 60)
    await _pair(session, account, "Casamento", "210.00", False, 30)
    # The mirror of a later move carries the name on the wrong side.
    await _row(session, account, "Dinheiro reservado Casamento", "50.00", "credit", 10)
    await _row(session, account, "Dinheiro retirado Casamento", "50.00", "debit", 10)
    # Another name, and a reserve that only starts with the same words.
    await _row(session, account, "Dinheiro reservado Casamento 2", "70.00", "debit", 5)

    await _sync(session, conn, test_user, test_workspace)

    reserves = await _reserves(session, test_workspace.id)
    wedding = reserves["Casamento"]
    assert await _linked(session, wedding.id) == [
        "Dinheiro reservado Casamento",
        "Dinheiro retirado Casamento",
    ]
    assert wedding.contributed_amount == Decimal("990.00")
    assert (wedding.external_metadata or {})[MEASURED_KEY] is True
    # Nothing named the laptop pocket: no links, no verdict.
    laptop = reserves["Macbook"]
    assert laptop.contributed_amount is None
    assert MEASURED_KEY not in (laptop.external_metadata or {})
    # The value still comes from the bank.
    assert wedding.valuation_method == "manual"

    read = _asset_to_read(wedding, AssetValue(amount=Decimal("1000.00"), date=app_today()), 1)
    assert read.total_invested == pytest.approx(990.0)
    assert read.gain_loss == pytest.approx(10.0)
    assert read.return_unmeasured is False


@pytest.mark.asyncio
async def test_syncing_again_links_nothing_new(session: AsyncSession, test_user, test_workspace):
    conn, account = await _connect(session, test_user, test_workspace)
    await _pair(session, account, "Macbook", "495.00", True, 20)
    await _sync(session, conn, test_user, test_workspace)
    assert await reserve_contribution_service.match(session, conn) == 0
    laptop = (await _reserves(session, test_workspace.id))["Macbook"]
    assert laptop.contributed_amount == Decimal("495.00")


@pytest.mark.asyncio
async def test_another_bank_links_nothing(session: AsyncSession, test_user, test_workspace):
    conn, account = await _connect(session, test_user, test_workspace, institution="Nubank", account_name="Nubank")
    await _pair(session, account, "Casamento", "990.00", True, 20)
    assert await reserve_contribution_service.match(session, conn) == 0
    assert (await _reserves(session, test_workspace.id))["Casamento"].contributed_amount is None


@pytest.mark.asyncio
async def test_an_aggregator_links_by_the_accounts_own_bank(session: AsyncSession, test_user, test_workspace):
    """Through MeuPluggy the institution is the aggregator; the account's name says Mercado Pago."""
    conn, account = await _connect(session, test_user, test_workspace, institution="MeuPluggy")
    await _pair(session, account, "Casamento", "990.00", True, 20)
    await _pair(session, account, "Casamento", "100.00", False, 5)
    assert await reserve_contribution_service.match(session, conn) == 2
    wedding = (await _reserves(session, test_workspace.id))["Casamento"]
    assert wedding.contributed_amount == Decimal("890.00")
    assert await _linked(session, wedding.id) == ["Dinheiro reservado Casamento", "Dinheiro retirado Casamento"]


@pytest.mark.asyncio
async def test_an_aggregator_account_of_another_bank_links_nothing(
    session: AsyncSession, test_user, test_workspace
):
    conn, account = await _connect(session, test_user, test_workspace, institution="MeuPluggy", account_name="Nubank")
    await _pair(session, account, "Casamento", "990.00", True, 20)
    assert await reserve_contribution_service.match(session, conn) == 0
    assert (await _reserves(session, test_workspace.id))["Casamento"].contributed_amount is None


@pytest.mark.asyncio
async def test_a_history_that_misses_the_start_shows_no_gain(
    session: AsyncSession, test_user, test_workspace
):
    conn, account = await _connect(session, test_user, test_workspace)
    # 1000 in the reserve, only 300 of it in the account's history.
    await _pair(session, account, "Casamento", "300.00", True, 20)
    await _sync(session, conn, test_user, test_workspace)

    wedding = (await _reserves(session, test_workspace.id))["Casamento"]
    assert wedding.contributed_amount == Decimal("300.00")
    assert (wedding.external_metadata or {})[MEASURED_KEY] is False
    read = _asset_to_read(wedding, AssetValue(amount=Decimal("1000.00"), date=app_today()), 1)
    assert read.return_unmeasured is True
    assert read.gain_loss is None
    assert read.total_invested is None
    assert read.contributed_amount == pytest.approx(300.0)


@pytest.mark.asyncio
async def test_the_verdict_survives_the_sync_rewriting_the_metadata(
    session: AsyncSession, test_user, test_workspace
):
    conn, account = await _connect(session, test_user, test_workspace)
    await _pair(session, account, "Casamento", "995.00", True, 20)
    await _sync(session, conn, test_user, test_workspace)
    await _sync(session, conn, test_user, test_workspace)
    wedding = (await _reserves(session, test_workspace.id))["Casamento"]
    assert (wedding.external_metadata or {})["subtype"] == "RESERVE"
    assert (wedding.external_metadata or {})[MEASURED_KEY] is True


@pytest.mark.asyncio
async def test_a_reserve_takes_a_row_linked_by_hand(
    session: AsyncSession, test_user, test_workspace
):
    """A renamed reserve's old rows can still be linked by the person."""
    _conn, account = await _connect(session, test_user, test_workspace)
    tx = await _row(session, account, "Dinheiro reservado Salário Nov", "400.00", "debit", 3)
    laptop = (await _reserves(session, test_workspace.id))["Macbook"]
    await asset_contribution_service.link(session, test_workspace.id, laptop, [tx.id])
    assert laptop.contributed_amount == Decimal("400.00")


@pytest.mark.asyncio
async def test_matching_costs_the_same_queries_for_more_reserves_and_rows(
    session: AsyncSession, test_user, test_workspace
):
    async def count(reserves, moves):
        conn, account = await _connect(session, test_user, test_workspace, reserves=reserves)
        for name, amount in moves:
            await _pair(session, account, name, amount, True, 15)
        statements: list[str] = []

        def on_execute(conn_, cursor, statement, *args):
            statements.append(statement)

        engine = session.bind.sync_engine  # type: ignore[union-attr]
        event.listen(engine, "before_cursor_execute", on_execute)
        try:
            await reserve_contribution_service.match(session, conn)
        finally:
            event.remove(engine, "before_cursor_execute", on_execute)
        return len([s for s in statements if s.lstrip().upper().startswith("SELECT")])

    few = await count([("a", "Alpha", "100.00")], [("Alpha", "100.00")])
    many = await count(
        [(f"r{i}", f"Pocket {i}", "100.00") for i in range(6)],
        [(f"Pocket {i}", "100.00") for i in range(6)] * 2,
    )
    # Refreshing each linked reserve reads its links: one more per reserve,
    # never one per row.
    assert many - few <= 2 * (6 - 1)


# --- the mirrors -----------------------------------------------------------------


async def _ignored(session, account) -> list[tuple[str, str, Decimal]]:
    rows = (
        await session.execute(
            select(Transaction).where(Transaction.account_id == account.id, Transaction.is_ignored.is_(True))
        )
    ).scalars()
    return sorted((row.description, row.type, row.amount) for row in rows)


async def _balance_on(session, account, days_ago) -> float:
    day = app_today() - timedelta(days=days_ago)
    return await _account_balance_at(session, account, day)


@pytest.mark.asyncio
async def test_the_mirrors_leave_the_past_balances_right(session: AsyncSession, test_user, test_workspace):
    conn, account = await _connect(session, test_user, test_workspace)
    await _pair(session, account, "Casamento", "1200.00", True, 60)
    await _pair(session, account, "Casamento", "210.00", False, 30)
    # The opening balance as a sync computes it, the mirrors still counted:
    # the account would have held today's 1000 all along.
    await sync_opening_balance_for_connected_account(session, account)
    assert await _balance_on(session, account, 61) == pytest.approx(1000.0)

    await _sync(session, conn, test_user, test_workspace)

    assert await _ignored(session, account) == [
        ("Dinheiro reservado", "credit", Decimal("1200.00")),
        ("Dinheiro retirado", "debit", Decimal("210.00")),
    ]
    assert await _balance_on(session, account, 61) == pytest.approx(1990.0)
    assert await _balance_on(session, account, 45) == pytest.approx(790.0)
    assert await _balance_on(session, account, 0) == pytest.approx(1000.0)
    # The opening balance was rewritten, so the rows still add up to the bank's.
    rows = (
        await session.execute(
            select(Transaction).where(Transaction.account_id == account.id, Transaction.is_ignored.is_(False))
        )
    ).scalars()
    assert sum(r.amount if r.type == "credit" else -r.amount for r in rows) == Decimal("1000.00")


@pytest.mark.asyncio
async def test_a_mirror_brought_back_stays(session: AsyncSession, test_user, test_workspace):
    conn, account = await _connect(session, test_user, test_workspace)
    await _pair(session, account, "Casamento", "995.00", True, 20)
    # An unrelated row the bank words the same way, the same day and amount.
    spare = await _row(session, account, "Dinheiro reservado", "995.00", "credit", 20)
    await _sync(session, conn, test_user, test_workspace)
    assert len(await _ignored(session, account)) == 1

    mirror = (
        await session.execute(select(Transaction).where(Transaction.is_ignored.is_(True)))
    ).scalar_one()
    mirror.is_ignored = False
    await session.commit()
    await _sync(session, conn, test_user, test_workspace)

    # Neither taken again nor replaced by the spare row.
    assert await _ignored(session, account) == []
    await session.refresh(spare)
    assert spare.is_ignored is False


@pytest.mark.asyncio
async def test_each_move_takes_its_own_mirror(session: AsyncSession, test_user, test_workspace):
    conn, account = await _connect(session, test_user, test_workspace)
    # Two equal deposits the same day, one mirror with the name and one without.
    await _row(session, account, "Dinheiro reservado Casamento", "50.00", "debit", 9)
    await _row(session, account, "Dinheiro reservado Macbook", "50.00", "debit", 9)
    await _row(session, account, "Dinheiro reservado Casamento", "50.00", "credit", 9)
    await _row(session, account, "Dinheiro reservado", "50.00", "credit", 9)
    # A pocket that is not a reserve any more (renamed at the bank).
    await _pair(session, account, "Salário Nov", "70.00", True, 8)
    # Money out of one reserve into another: the withdrawal came with no mirror.
    await _row(session, account, "Dinheiro retirado Cofrinho Mercado Livre", "80.00", "credit", 7)
    await _pair(session, account, "Casamento", "80.00", True, 7)
    # Words of a mirror with no named row beside them.
    await _row(session, account, "Dinheiro reservado", "33.00", "credit", 6)

    await _sync(session, conn, test_user, test_workspace)

    assert await _ignored(session, account) == [
        ("Dinheiro reservado", "credit", Decimal("50.00")),
        ("Dinheiro reservado", "credit", Decimal("70.00")),
        ("Dinheiro reservado", "credit", Decimal("80.00")),
        ("Dinheiro reservado Casamento", "credit", Decimal("50.00")),
    ]


@pytest.mark.asyncio
async def test_another_bank_keeps_its_rows(session: AsyncSession, test_user, test_workspace):
    conn, account = await _connect(session, test_user, test_workspace, institution="Nubank", account_name="Nubank")
    await _pair(session, account, "Casamento", "990.00", True, 20)
    await reserve_contribution_service.match(session, conn)
    assert await _ignored(session, account) == []


# --- the analysis ----------------------------------------------------------------


class _FlatHistory:
    async def history(self, provider_name, symbol, start_date, end_date):
        return [BenchmarkHistoryPoint(start_date, 100.0), BenchmarkHistoryPoint(end_date, 100.0)]


@pytest.mark.asyncio
async def test_the_analysis_takes_the_linked_deposit_as_money_in_once(
    session: AsyncSession, test_user, test_workspace
):
    end = app_today()
    first = end - timedelta(days=30)
    deposit_day = end - timedelta(days=20)
    account = Account(
        id=uuid.uuid4(),
        user_id=test_user.id,
        workspace_id=test_workspace.id,
        name="Mercado Pago",
        type="checking",
        balance=Decimal("0"),
        currency="BRL",
    )
    asset = Asset(
        id=uuid.uuid4(),
        user_id=test_user.id,
        workspace_id=test_workspace.id,
        name="Casamento",
        type="investment",
        currency="BRL",
        valuation_method="manual",
        source="pluggy",
        external_id="reserve:mp-acc-1:wedding:BRL",
        external_metadata={"type": "FIXED_INCOME", "subtype": "RESERVE"},
    )
    session.add_all([account, asset])
    await session.flush()
    for day, amount in (
        (first, "1000.00"),
        (deposit_day - timedelta(days=1), "1001.00"),
        (deposit_day, "1501.50"),
        (end, "1503.00"),
    ):
        session.add(
            AssetValue(
                asset_id=asset.id,
                workspace_id=test_workspace.id,
                amount=Decimal(amount),
                date=day,
                source="pluggy",
            )
        )
    # A deposit before the first valuation is already in it.
    for day, amount in ((first - timedelta(days=5), "1000.00"), (deposit_day, "500.00")):
        session.add(
            Transaction(
                id=uuid.uuid4(),
                user_id=test_user.id,
                workspace_id=test_workspace.id,
                account_id=account.id,
                description="Dinheiro reservado Casamento",
                amount=Decimal(amount),
                currency="BRL",
                date=day,
                type="debit",
                source="sync",
                asset_id=asset.id,
            )
        )
    await session.commit()
    await asset_contribution_service.refresh(session, asset)
    await session.commit()

    result = await get_portfolio_performance(
        session,
        test_workspace.id,
        test_user.id,
        "BRL",
        "yahoo",
        "^FLAT",
        "3m",
        end_date=end,
        provider=_FlatHistory(),  # type: ignore[arg-type]
    )
    # About 0.25% earned (in percent): not a 500 deposit read twice (a large
    # loss) nor read as yield (a large gain).
    assert result.portfolio_return == pytest.approx(0.25005, abs=1e-4)


@pytest.mark.asyncio
@pytest.mark.parametrize("first_balance", ["60000.00", "50000.00"])
async def test_a_withdrawal_on_the_day_of_the_first_balance_is_not_a_loss(
    session: AsyncSession, test_user, test_workspace, first_balance
):
    """The bank's first balance may be read before or after that day's moves (ADR 0221)."""
    _conn, account = await _connect(session, test_user, test_workspace)
    wedding = (await _reserves(session, test_workspace.id))["Casamento"]
    end = app_today()
    first = end - timedelta(days=5)
    await session.execute(delete(AssetValue).where(AssetValue.asset_id == wedding.id))
    for day, amount in (
        (first, first_balance),
        (first + timedelta(days=1), "50020.00"),
        (end, "50100.00"),
    ):
        session.add(AssetValue(
            asset_id=wedding.id, workspace_id=test_workspace.id, amount=Decimal(amount), date=day, source="pluggy",
        ))
    await session.commit()
    rows = [
        await _row(session, account, "Dinheiro reservado Casamento", "59000.00", "debit", 40),
        await _row(session, account, "Dinheiro retirado Casamento", "1000.00", "credit", 5),
        await _row(session, account, "Dinheiro retirado Casamento", "9000.00", "credit", 5),
    ]
    await asset_contribution_service.link(session, test_workspace.id, wedding, [row.id for row in rows])
    await session.commit()

    result = await get_portfolio_performance(
        session, test_workspace.id, test_user.id, "BRL", "yahoo", "^FLAT", "3m",
        end_date=end, asset_ids=[wedding.id], provider=_FlatHistory(),  # type: ignore[arg-type]
    )
    # 100 earned on 50,000 or, over the day of the withdrawal, on 60,000.
    assert result.portfolio_return == pytest.approx(0.2, abs=0.02)
