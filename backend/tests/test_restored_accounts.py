"""A bank connected again after a restore takes back the restored accounts (ADR 0096).

A backup leaves bank connections out, so a restore brings each synced account
back connected to nothing. Connecting the same bank must not create the
accounts again nor import their history beside the restored rows.
"""

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.bank_connection import BankConnection
from app.models.transaction import Transaction
from app.providers.base import AccountData, ConnectionData, TransactionData
from app.services.connection_service import handle_oauth_callback

DAY = date.today() - timedelta(days=3)


def _account(user_id, workspace_id, **values) -> Account:
    fields = dict(
        id=uuid.uuid4(), user_id=user_id, workspace_id=workspace_id,
        name="Conta", type="checking", balance=Decimal("0"), currency="BRL",
        external_id=f"old-{uuid.uuid4().hex[:6]}", masked_number="1234",
    )
    fields.update(values)
    return Account(**fields)


def _row(account: Account, external_id: str | None, description: str, amount: str,
         *, day: date = DAY, source: str = "sync", **values) -> Transaction:
    return Transaction(
        id=uuid.uuid4(), user_id=account.user_id, workspace_id=account.workspace_id,
        account_id=account.id, description=description, original_description=description,
        amount=Decimal(amount), date=day, type="debit", source=source,
        currency=account.currency, external_id=external_id,
        created_at=datetime.now(timezone.utc), **values,
    )


def _incoming(external_id: str, description: str, amount: str, *, day: date = DAY) -> TransactionData:
    return TransactionData(
        external_id=external_id, description=description, amount=Decimal(amount),
        date=day, type="debit", currency="BRL",
    )


async def _connect(
    session: AsyncSession, workspace_id, user_id,
    accounts: list[AccountData], transactions: dict[str, list[TransactionData]] | None = None,
) -> BankConnection:
    provider = AsyncMock()
    provider.handle_oauth_callback = AsyncMock(return_value=ConnectionData(
        external_id="new-item", institution_name="Banco", credentials={"item_id": "new-item"},
        accounts=accounts,
    ))
    by_account = transactions or {}

    async def get_transactions(_credentials, account_external_id, _since):
        return by_account.get(account_external_id, [])

    provider.get_transactions = AsyncMock(side_effect=get_transactions)
    provider.get_holdings = AsyncMock(return_value=[])
    with patch("app.services.connection_service.get_provider", return_value=provider), \
         patch("app.services.connection_service.detect_transfer_pairs", new_callable=AsyncMock), \
         patch("app.services.connection_service.stamp_primary_amount", new_callable=AsyncMock), \
         patch("app.services.connection_service.apply_rules_to_transaction", new_callable=AsyncMock):
        return await handle_oauth_callback(session, workspace_id, user_id, "new-item", "pluggy")


async def _rows(session: AsyncSession, account_id) -> list[Transaction]:
    """The account's rows but its opening balance, which every import rewrites."""
    return list((await session.execute(
        select(Transaction).where(
            Transaction.account_id == account_id,
            Transaction.source != "opening_balance",
        ).order_by(Transaction.external_id.is_(None), Transaction.external_id)
    )).scalars())


async def _accounts(session: AsyncSession, workspace_id) -> list[Account]:
    return list((await session.execute(
        select(Account).where(Account.workspace_id == workspace_id).order_by(Account.name, Account.id)
    )).scalars())


@pytest.mark.asyncio
async def test_a_restored_backup_connected_again_has_each_account_and_row_once(
    client, auth_headers, session: AsyncSession, test_user, test_workspace, test_categories,
):
    """The whole path: synced data, backup, restore into a new workspace, connect again."""
    connection = BankConnection(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        provider="pluggy", external_id="old-item", institution_name="Banco",
        credentials={"item_id": "old-item"}, status="active",
        last_sync_at=datetime.now(timezone.utc), created_at=datetime.now(timezone.utc),
    )
    session.add(connection)
    account = _account(
        test_user.id, test_workspace.id, connection_id=connection.id,
        external_id="old-acc", name="Minha conta",
    )
    session.add(account)
    session.add_all([
        _row(account, "old-tx-1", "UBER TRIP", "25.50", category_id=test_categories[1].id,
             notes="viagem"),
        _row(account, "old-tx-2", "PADARIA", "12.00"),
        _row(account, None, "Dinheiro guardado", "50.00", source="manual"),
        _row(account, None, "Saldo inicial", "1000.00", source="opening_balance",
             day=DAY - timedelta(days=30)),
    ])
    await session.commit()

    exported = await client.get("/api/export/backup?content=both", headers=auth_headers)
    assert exported.status_code == 200
    restored = await client.post(
        "/api/backups/restore-upload",
        files={"file": ("backup.zip", exported.content, "application/zip")},
        data={"content": "both", "mode": "new_workspace"},
        headers=auth_headers,
    )
    assert restored.status_code == 200, restored.text
    workspace_id = uuid.UUID(restored.json()["workspace_id"])
    (restored_account,) = await _accounts(session, workspace_id)
    assert restored_account.connection_id is None

    connection = await _connect(
        session, workspace_id, test_user.id,
        [AccountData(
            external_id="new-acc", name="CONTA CORRENTE", type="checking",
            balance=Decimal("900"), currency="BRL", masked_number="1234",
        )],
        {"new-acc": [
            _incoming("new-tx-1", "UBER TRIP", "25.50"),
            _incoming("new-tx-2", "PADARIA", "12.00"),
            _incoming("new-tx-3", "MERCADO", "80.00", day=DAY + timedelta(days=1)),
        ]},
    )

    (account,) = await _accounts(session, workspace_id)
    assert account.id == restored_account.id
    assert account.connection_id == connection.id
    assert account.external_id == "new-acc"
    assert account.name == "Minha conta"
    rows = await _rows(session, account.id)
    assert [(r.external_id, r.description) for r in rows] == [
        ("new-tx-1", "UBER TRIP"),
        ("new-tx-2", "PADARIA"),
        ("new-tx-3", "MERCADO"),
        (None, "Dinheiro guardado"),
    ]
    uber = rows[0]
    assert uber.category_id is not None
    assert uber.notes == "viagem"
    # The restored opening balance is rewritten to the bank's balance, not doubled.
    openings = (await session.execute(
        select(Transaction).where(
            Transaction.account_id == account.id, Transaction.source == "opening_balance",
        )
    )).scalars().all()
    assert len(openings) == 1


@pytest.mark.asyncio
async def test_identical_entries_are_taken_one_for_one(
    session: AsyncSession, test_user, test_workspace,
):
    """Two coffees of the same price on the same day stay two, and a third new one lands."""
    restored = _account(test_user.id, test_workspace.id)
    session.add(restored)
    session.add_all([
        _row(restored, "old-1", "CAFE", "8.00"),
        _row(restored, "old-2", "CAFE", "8.00"),
    ])
    await session.commit()

    await _connect(
        session, test_workspace.id, test_user.id,
        [AccountData(external_id="acc", name="Conta", type="checking", balance=Decimal("0"),
                     currency="BRL", masked_number="1234")],
        {"acc": [_incoming("n-1", "CAFE", "8.00"), _incoming("n-2", "CAFE", "8.00"),
                 _incoming("n-3", "CAFE", "8.00")]},
    )

    rows = await _rows(session, restored.id)
    assert sorted(r.external_id or "" for r in rows) == ["n-1", "n-2", "n-3"]
    assert len(await _accounts(session, test_workspace.id)) == 1


@pytest.mark.asyncio
async def test_an_entry_with_other_text_is_not_taken_for_a_restored_row(
    session: AsyncSession, test_user, test_workspace,
):
    restored = _account(test_user.id, test_workspace.id)
    session.add(restored)
    session.add(_row(restored, "old-1", "FARMACIA", "30.00"))
    await session.commit()

    await _connect(
        session, test_workspace.id, test_user.id,
        [AccountData(external_id="acc", name="Conta", type="checking", balance=Decimal("0"),
                     currency="BRL", masked_number="1234")],
        {"acc": [_incoming("n-1", "POSTO", "30.00")]},
    )

    rows = await _rows(session, restored.id)
    assert sorted(r.external_id or "" for r in rows) == ["n-1", "old-1"]


@pytest.mark.asyncio
async def test_two_restored_accounts_with_the_same_digits_are_left_alone(
    session: AsyncSession, test_user, test_workspace,
):
    """Ambiguous: the new account is created and neither restored one is touched."""
    first = _account(test_user.id, test_workspace.id, name="A")
    second = _account(test_user.id, test_workspace.id, name="B")
    session.add_all([first, second])
    await session.commit()

    await _connect(
        session, test_workspace.id, test_user.id,
        [AccountData(external_id="acc", name="C", type="checking", balance=Decimal("0"),
                     currency="BRL", masked_number="1234")],
    )

    accounts = await _accounts(session, test_workspace.id)
    assert len(accounts) == 3
    await session.refresh(first)
    await session.refresh(second)
    assert first.connection_id is None and second.connection_id is None


@pytest.mark.asyncio
async def test_only_restored_accounts_are_taken(
    session: AsyncSession, test_user, test_workspace,
):
    """Not a manual account, not a closed one, not one another connection holds,
    not one of another type, currency or number."""
    other = BankConnection(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        provider="pluggy", external_id="other-item", institution_name="Outro",
        credentials={"item_id": "other-item"}, status="active",
        created_at=datetime.now(timezone.utc),
    )
    session.add(other)
    candidates = [
        _account(test_user.id, test_workspace.id, external_id=None),
        _account(test_user.id, test_workspace.id, is_closed=True),
        _account(test_user.id, test_workspace.id, connection_id=other.id),
        _account(test_user.id, test_workspace.id, type="savings"),
        _account(test_user.id, test_workspace.id, currency="USD"),
        _account(test_user.id, test_workspace.id, masked_number="9999"),
    ]
    session.add_all(candidates)
    await session.commit()
    before = {a.id: (a.connection_id, a.external_id) for a in candidates}

    await _connect(
        session, test_workspace.id, test_user.id,
        [AccountData(external_id="acc", name="Conta", type="checking", balance=Decimal("0"),
                     currency="BRL", masked_number="1234")],
    )

    for account in candidates:
        await session.refresh(account)
        assert (account.connection_id, account.external_id) == before[account.id]
    count = await session.scalar(
        select(func.count()).select_from(Account).where(Account.workspace_id == test_workspace.id)
    )
    # The incoming account is the one `other` holds too, so it becomes a pending
    # link to it (joint accounts) rather than a new account; nothing is restored.
    assert count == len(candidates)


@pytest.mark.asyncio
async def test_the_name_matches_only_where_neither_side_has_digits(
    session: AsyncSession, test_user, test_workspace,
):
    by_name = _account(test_user.id, test_workspace.id, name="Poupança", masked_number=None)
    with_digits = _account(test_user.id, test_workspace.id, name="Cartão", type="credit_card",
                           masked_number="4321")
    session.add_all([by_name, with_digits])
    await session.commit()

    await _connect(
        session, test_workspace.id, test_user.id,
        [
            AccountData(external_id="a", name=" poupança ", type="checking",
                        balance=Decimal("0"), currency="BRL"),
            AccountData(external_id="b", name="Cartão", type="credit_card",
                        balance=Decimal("0"), currency="BRL"),
        ],
    )

    await session.refresh(by_name)
    await session.refresh(with_digits)
    assert by_name.external_id == "a" and by_name.connection_id is not None
    assert with_digits.connection_id is None
    assert len(await _accounts(session, test_workspace.id)) == 3


@pytest.mark.asyncio
async def test_the_name_breaks_a_tie_between_accounts_with_the_same_digits(
    session: AsyncSession, test_user, test_workspace,
):
    """A bank's checking and investment accounts share digits: each takes its namesake."""
    banking = _account(test_user.id, test_workspace.id, name="BTG Banking", masked_number="6824")
    invest = _account(test_user.id, test_workspace.id, name="BTG Investimentos", masked_number="6824")
    session.add_all([banking, invest])
    await session.commit()

    await _connect(
        session, test_workspace.id, test_user.id,
        [
            AccountData(external_id="n-inv", name="BTG Investimentos", type="checking",
                        balance=Decimal("0"), currency="BRL", masked_number="6824"),
            AccountData(external_id="n-bank", name="btg  banking", type="checking",
                        balance=Decimal("0"), currency="BRL", masked_number="6824"),
        ],
    )

    await session.refresh(banking)
    await session.refresh(invest)
    assert banking.external_id == "n-bank" and banking.connection_id is not None
    assert invest.external_id == "n-inv" and invest.connection_id is not None
    assert len(await _accounts(session, test_workspace.id)) == 2


@pytest.mark.asyncio
async def test_a_sync_that_reads_the_history_after_a_failed_first_import_takes_the_rows_too(
    session: AsyncSession, test_user, test_workspace,
):
    """The first import can fail (a timeout, a restart) and the sync the retry or the
    scheduler starts then reads the whole history: it must pair the rows as the first
    import would, or every restored row is added a second time."""
    from app.services.connection_service import sync_connection

    workspace_id, user_id = test_workspace.id, test_user.id

    account = _account(user_id, workspace_id, name="Itaú", masked_number="1234")
    session.add(account)
    await session.flush()
    session.add_all([
        _row(account, "old-1", "PIX Maria", "10.00"),
        _row(account, "old-2", "PIX João", "20.00"),
    ])
    await session.commit()

    incoming = [AccountData(external_id="acc", name="Itaú", type="checking",
                            balance=Decimal("0"), currency="BRL", masked_number="1234")]
    history = [_incoming("new-1", "PIX Maria", "10.00"), _incoming("new-2", "PIX João", "20.00")]

    failing = AsyncMock()
    failing.handle_oauth_callback = AsyncMock(return_value=ConnectionData(
        external_id="item", institution_name="Banco", credentials={"item_id": "item"},
        accounts=incoming,
    ))
    failing.get_transactions = AsyncMock(side_effect=RuntimeError("timeout"))
    failing.get_holdings = AsyncMock(return_value=[])
    with patch("app.services.connection_service.get_provider", return_value=failing), \
         patch("app.services.connection_service.detect_transfer_pairs", new_callable=AsyncMock):
        connection = await handle_oauth_callback(
            session, workspace_id, user_id, "item", "pluggy",
        )
    await session.refresh(connection)
    assert connection.last_sync_at is None

    provider = AsyncMock()
    provider.get_accounts = AsyncMock(return_value=incoming)
    provider.get_transactions = AsyncMock(return_value=history)
    provider.get_transactions_by_date = AsyncMock(return_value=[])
    provider.get_holdings = AsyncMock(return_value=[])
    provider.refresh_credentials = AsyncMock(return_value={"item_id": "item"})
    with patch("app.services.connection_service.get_provider", return_value=provider), \
         patch("app.services.connection_service.detect_transfer_pairs", new_callable=AsyncMock), \
         patch("app.services.connection_service.stamp_primary_amount", new_callable=AsyncMock), \
         patch("app.services.connection_service.apply_rules_to_transaction", new_callable=AsyncMock):
        await sync_connection(session, connection.id, workspace_id, user_id)

    await session.refresh(account)
    rows = await _rows(session, account.id)
    assert sorted(r.external_id or "" for r in rows) == ["new-1", "new-2"]
    await session.refresh(connection)
    assert "restored_account_ids" not in (connection.settings or {})


@pytest.mark.asyncio
async def test_a_bank_that_keeps_its_ids_does_not_add_the_restored_rows_again(
    session: AsyncSession, test_user, test_workspace,
):
    """Some banks send the same transaction ids on every connection: the restored row
    already has the id, and the first import must take it instead of adding a copy."""
    account = _account(test_user.id, test_workspace.id, name="Itaú", masked_number="1234")
    session.add(account)
    await session.flush()
    session.add_all([
        _row(account, "same-1", "PIX Maria", "10.00"),
        _row(account, "same-2", "PIX João", "20.00", category_id=None),
    ])
    await session.commit()

    await _connect(
        session, test_workspace.id, test_user.id,
        [AccountData(external_id="acc", name="Itaú", type="checking", balance=Decimal("0"),
                     currency="BRL", masked_number="1234")],
        {"acc": [
            _incoming("same-1", "PIX Maria", "10.00"),
            _incoming("same-2", "Texto que o banco mudou", "20.00"),
            _incoming("new-3", "PIX Ana", "30.00"),
        ]},
    )

    rows = await _rows(session, account.id)
    assert sorted(r.external_id or "" for r in rows) == ["new-3", "same-1", "same-2"]
