"""Which rule or person filed a transaction's category (ADR 0100)."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.rule import Rule
from app.models.transaction import Transaction


async def _create(client: AsyncClient, auth_headers, account: Account, **extra) -> dict:
    response = await client.post(
        "/api/transactions",
        headers=auth_headers,
        json={
            "account_id": str(account.id),
            "description": "UBER TRIP CENTRO",
            "amount": "18.00",
            "date": "2026-02-21",
            "type": "debit",
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.asyncio
async def test_rule_category_keeps_the_rule(
    client: AsyncClient, auth_headers, test_account: Account,
    test_rules: list[Rule], test_categories: list[Category],
):
    data = await _create(client, auth_headers, test_account)

    assert data["category_id"] == str(test_categories[1].id)
    assert data["category_source"] == "rule"
    assert data["category_rule_id"] == str(test_rules[0].id)

    listed = await client.get(
        f"/api/transactions?account_id={test_account.id}", headers=auth_headers
    )
    row = next(item for item in listed.json()["items"] if item["id"] == data["id"])
    assert row["category_source"] == "rule"
    assert row["category_rule_id"] == str(test_rules[0].id)


@pytest.mark.asyncio
async def test_category_given_on_create_is_manual(
    client: AsyncClient, auth_headers, test_account: Account,
    test_rules: list[Rule], test_categories: list[Category],
):
    data = await _create(
        client, auth_headers, test_account, category_id=str(test_categories[0].id)
    )

    assert data["category_source"] == "manual"
    assert data["category_rule_id"] is None


@pytest.mark.asyncio
async def test_changing_the_category_makes_it_manual(
    client: AsyncClient, auth_headers, test_account: Account,
    test_rules: list[Rule], test_categories: list[Category],
):
    data = await _create(client, auth_headers, test_account)

    response = await client.patch(
        f"/api/transactions/{data['id']}",
        headers=auth_headers,
        json={"category_id": str(test_categories[0].id)},
    )
    assert response.status_code == 200, response.text
    assert response.json()["category_source"] == "manual"
    assert response.json()["category_rule_id"] is None


@pytest.mark.asyncio
async def test_saving_the_same_category_keeps_the_rule(
    client: AsyncClient, auth_headers, test_account: Account,
    test_rules: list[Rule], test_categories: list[Category],
):
    data = await _create(client, auth_headers, test_account)

    response = await client.patch(
        f"/api/transactions/{data['id']}",
        headers=auth_headers,
        json={"category_id": data["category_id"], "notes": "ok"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["category_source"] == "rule"
    assert response.json()["category_rule_id"] == str(test_rules[0].id)


@pytest.mark.asyncio
async def test_bulk_category_is_manual(
    client: AsyncClient, auth_headers, test_account: Account,
    test_rules: list[Rule], test_categories: list[Category], session: AsyncSession,
):
    data = await _create(client, auth_headers, test_account)

    response = await client.patch(
        "/api/transactions/bulk-categorize",
        headers=auth_headers,
        json={"transaction_ids": [data["id"]], "category_id": str(test_categories[0].id)},
    )
    assert response.status_code == 200, response.text
    session.expire_all()
    tx = (
        await session.execute(select(Transaction).where(Transaction.id == uuid.UUID(data["id"])))
    ).scalar_one()
    assert tx.category_source == "manual"
    assert tx.category_rule_id is None


@pytest.mark.asyncio
async def test_apply_all_rules_stamps_the_rule(
    client: AsyncClient, auth_headers, test_account: Account,
    test_rules: list[Rule], test_categories: list[Category], session: AsyncSession,
):
    data = await _create(
        client, auth_headers, test_account, category_id=str(test_categories[0].id)
    )

    rule_id, category_id = test_rules[0].id, test_categories[1].id
    response = await client.post("/api/rules/apply-all", headers=auth_headers)
    assert response.status_code == 200, response.text
    session.expire_all()
    tx = (
        await session.execute(select(Transaction).where(Transaction.id == uuid.UUID(data["id"])))
    ).scalar_one()
    assert tx.category_id == category_id
    assert tx.category_source == "rule"
    assert tx.category_rule_id == rule_id


async def _import_uber(client: AsyncClient, auth_headers, account: Account, **row) -> None:
    response = await client.post(
        "/api/transactions/import",
        headers=auth_headers,
        json={
            "account_id": str(account.id),
            "transactions": [
                {
                    "description": "UBER TRIP",
                    "amount": "25.50",
                    "date": "2026-02-11",
                    "type": "debit",
                    **row,
                }
            ],
        },
    )
    assert response.status_code in (200, 201), response.text


@pytest.mark.asyncio
async def test_import_with_the_suggested_category_keeps_the_rule(
    client: AsyncClient, auth_headers, test_account: Account,
    test_rules: list[Rule], test_categories: list[Category], session: AsyncSession,
):
    rule_id, category_id, account_id = test_rules[0].id, test_categories[1].id, test_account.id
    await _import_uber(
        client, auth_headers, test_account, suggested_category_id=str(category_id)
    )

    session.expire_all()
    tx = (
        await session.execute(select(Transaction).where(Transaction.account_id == account_id))
    ).scalar_one()
    assert tx.category_id == category_id
    assert tx.category_source == "rule"
    assert tx.category_rule_id == rule_id


@pytest.mark.asyncio
async def test_import_with_a_picked_category_is_manual(
    client: AsyncClient, auth_headers, test_account: Account,
    test_rules: list[Rule], test_categories: list[Category], session: AsyncSession,
):
    category_id, account_id = test_categories[0].id, test_account.id
    await _import_uber(
        client, auth_headers, test_account,
        category_id=str(category_id),
        suggested_category_id=str(test_categories[1].id),
    )

    session.expire_all()
    tx = (
        await session.execute(select(Transaction).where(Transaction.account_id == account_id))
    ).scalar_one()
    assert tx.category_id == category_id
    assert tx.category_source == "manual"
    assert tx.category_rule_id is None
