"""The guided trail after the first-run conversation (ADR 0101)."""

import time
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import event, select

from app.models.account import Account
from app.models.asset import Asset
from app.models.category import Category
from app.models.category_suggestion import CategorySuggestion
from app.models.transaction import Transaction
from app.services import onboarding_trail_service
from app.services.onboarding_trail_service import group_key

URL = "/api/onboarding/trail/uncategorized"


async def _account(session, user, workspace) -> Account:
    account = Account(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name="Conta",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    session.add(account)
    await session.flush()
    return account


def _tx(user, workspace, account, description, amount="10.00", type_="debit", category_id=None, days=0, **extra) -> Transaction:
    return Transaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, account_id=account.id,
        description=description, amount=Decimal(amount), currency="BRL", date=date(2026, 11, 1) + timedelta(days=days),
        effective_date=date(2026, 11, 1) + timedelta(days=days), type=type_, status="posted",
        category_id=category_id, source="manual", **extra,
    )


async def _category(session, workspace, name="Mercado") -> Category:
    category = (
        await session.execute(select(Category).where(Category.workspace_id == workspace.id, Category.name == name))
    ).scalars().first()
    if category is None:
        category = Category(id=uuid.uuid4(), user_id=workspace.created_by_user_id, workspace_id=workspace.id, name=name)
        session.add(category)
        await session.flush()
    return category


def test_group_key_drops_words_with_digits():
    assert group_key("LOJAS CEM 03/06") == ("LOJAS CEM", "^LOJAS.*CEM")
    assert group_key("ESTAPAR 123 JOINVILLE") == ("ESTAPAR JOINVILLE", "^ESTAPAR.*JOINVILLE")
    assert group_key("PAG*SACOLAO") == ("PAG*SACOLAO", r"^PAG\*SACOLAO")
    assert group_key("12345 678") == ("", "")


@pytest.mark.asyncio
async def test_coverage_and_groups(client, session, test_user, test_workspace, auth_headers):
    account = await _account(session, test_user, test_workspace)
    mercado = await _category(session, test_workspace)
    session.add_all(
        [_tx(test_user, test_workspace, account, "SUPERMERCADO KOCH", category_id=mercado.id, days=i) for i in range(3)]
        + [_tx(test_user, test_workspace, account, f"LOJAS CEM {i:02d}/06", days=i) for i in range(1, 5)]
        + [_tx(test_user, test_workspace, account, "ESTAPAR CENTRO", amount="8.00")]
        + [_tx(test_user, test_workspace, account, "IGNORADA", is_ignored=True)]
    )
    await session.commit()

    body = (await client.get(URL, headers=auth_headers)).json()

    assert body["total"] == 8
    assert body["categorized"] == 3
    assert body["top_categories"][0]["name"] == "Mercado"
    assert body["top_categories"][0]["count"] == 3
    first = body["groups"][0]
    assert first["label"] == "LOJAS CEM"
    assert first["count"] == 4
    assert Decimal(first["total"]) == Decimal("-40.00")
    assert first["pattern"] == "^LOJAS.*CEM"
    assert [g["label"] for g in body["groups"]] == ["LOJAS CEM", "ESTAPAR CENTRO"]


@pytest.mark.asyncio
async def test_a_group_carries_the_assistants_suggestion(client, session, test_user, test_workspace, auth_headers):
    account = await _account(session, test_user, test_workspace)
    mercado = await _category(session, test_workspace)
    txs = [_tx(test_user, test_workspace, account, "SACOLAO BOM PRECO", days=i) for i in range(2)]
    session.add_all(txs)
    await session.flush()
    session.add(CategorySuggestion(workspace_id=test_workspace.id, transaction_id=txs[0].id, category_id=mercado.id))
    await session.commit()

    group = (await client.get(URL, headers=auth_headers)).json()["groups"][0]
    assert group["suggested_category_id"] == str(mercado.id)


@pytest.mark.asyncio
async def test_marks_are_kept_once_and_reach_the_first_steps(client, session, test_workspace, auth_headers):
    first = (await client.post("/api/onboarding/trail/rules", headers=auth_headers)).json()["marks"]["rules"]
    again = (await client.post("/api/onboarding/trail/rules", headers=auth_headers)).json()["marks"]["rules"]
    assert first == again
    await client.post("/api/onboarding/trail/insight", headers=auth_headers)

    progress = (await client.get("/api/dashboard/getting-started", headers=auth_headers)).json()
    assert progress["rules_reviewed"] is True
    assert progress["insight_seen"] is True
    assert progress["trail_dismissed"] is False

    assert (await client.post("/api/onboarding/trail/nothing", headers=auth_headers)).status_code == 422


@pytest.mark.asyncio
async def test_marks_keep_the_conversations_answers(session, test_workspace):
    test_workspace.onboarding = {"audience": "personal", "intents": ["spending"]}
    await session.commit()
    await onboarding_trail_service.mark(session, test_workspace, "dismissed")
    await session.refresh(test_workspace)
    assert test_workspace.onboarding["intents"] == ["spending"]
    assert "dismissed" in test_workspace.onboarding["trail"]


@pytest.mark.asyncio
async def test_a_viewer_cannot_mark(client, viewer_auth_headers):
    response = await client.post("/api/onboarding/trail/rules", headers=viewer_auth_headers)
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_an_asset_ticks_its_step(client, session, test_user, test_workspace, auth_headers):
    session.add(
        Asset(user_id=test_user.id, workspace_id=test_workspace.id, name="Apartamento", type="real_estate", currency="BRL")
    )
    await session.commit()
    assert (await client.get("/api/dashboard/getting-started", headers=auth_headers)).json()["assets"] is True


@pytest.mark.asyncio
async def test_the_rules_step_reads_few_queries_on_a_large_history(session, test_user, test_workspace):
    """Five thousand transactions: a fixed handful of aggregate queries, not
    one per row or per group, well under a second here."""
    account = await _account(session, test_user, test_workspace)
    mercado = await _category(session, test_workspace)
    session.add_all(
        _tx(
            test_user, test_workspace, account, f"LOJA {i % 400} CIDADE {i}",
            category_id=mercado.id if i % 3 == 0 else None, days=i % 180,
        )
        for i in range(5000)
    )
    await session.commit()

    statements: list[str] = []
    engine = session.bind.sync_engine if hasattr(session.bind, "sync_engine") else session.get_bind().sync_engine

    def count(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", count)
    try:
        started = time.perf_counter()
        overview = await onboarding_trail_service.uncategorized_overview(session, test_workspace.id)
        elapsed = time.perf_counter() - started
    finally:
        event.remove(engine, "before_cursor_execute", count)

    assert overview.total == 5000
    assert len(statements) <= 5
    assert elapsed < 1.0


@pytest.mark.asyncio
async def test_the_budget_step_splits_accounts_and_card(client, session, test_user, test_workspace, auth_headers):
    from app.core.app_clock import app_today

    checking = await _account(session, test_user, test_workspace)
    card = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Cartão",
        type="credit_card", balance=Decimal("0"), currency="BRL",
    )
    session.add(card)
    mercado = await _category(session, test_workspace, "Mercado")
    moradia = await _category(session, test_workspace, "Moradia")
    last_month = (app_today().replace(day=1) - timedelta(days=1)).replace(day=10)

    def on(account, description, amount, category, type_="debit"):
        tx = _tx(test_user, test_workspace, account, description, amount=amount, type_=type_, category_id=category)
        tx.date = tx.effective_date = last_month
        return tx

    session.add_all([
        on(card, "SUPERMERCADO", "300.00", mercado.id),
        on(checking, "SUPERMERCADO", "100.00", mercado.id),
        on(checking, "ALUGUEL", "1500.00", moradia.id),
        on(checking, "SALARIO", "3000.00", None, type_="credit"),
    ])
    await session.commit()

    body = (await client.get("/api/onboarding/trail/budget", headers=auth_headers)).json()

    lines = {line["name"]: line for line in body["lines"]}
    grocery = lines["Mercado"]
    assert grocery["flexible"] is True
    assert Decimal(grocery["card_share"]) == Decimal("0.75")
    assert Decimal(grocery["accounts_amount"]) + Decimal(grocery["card_amount"]) == Decimal(grocery["suggested"])
    assert lines["Moradia"]["flexible"] is False
    # Flexible lines first.
    assert body["lines"][0]["name"] == "Mercado"
    assert Decimal(body["average_income"]) * body["months_analyzed"] == pytest.approx(Decimal("3000"), abs=Decimal("2"))
