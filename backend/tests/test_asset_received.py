"""Credits marked as money back from an asset, a consortium group's
distribution when a quota is drawn, and the group's size (ADR 0162)."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.asset import Asset
from app.models.asset_income import AssetIncome
from app.models.transaction import Transaction
from app.services import asset_contribution_service, asset_income_service
from app.services.illiquid_return_service import build_illiquid_returns

pytestmark = pytest.mark.asyncio

TODAY = date(2026, 12, 13)


class NoCdi:
    async def history(self, provider_name, symbol, start_date, end_date):
        return []


async def _no_ipca(_start, _end):
    return {}


async def _world(session: AsyncSession, test_user, test_workspace):
    account = Account(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, name="Conta",
        type="checking", balance=Decimal("0"), currency="BRL",
    )
    asset = Asset(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id,
        name="Isoalavanca", type="consortium", currency="BRL", valuation_method="contributions",
        purchase_date=date(2026, 10, 19), purchase_price=Decimal("0"), position=0, group_quotas=24,
    )
    session.add_all([account, asset])
    await session.flush()

    def tx(description, amount, day, kind, **fields):
        row = Transaction(
            id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=account.id,
            description=description, amount=Decimal(amount), currency="BRL", date=day, effective_date=day,
            type=kind, source="manual", status="posted", **fields,
        )
        session.add(row)
        return row

    paid = tx("PIX ISOALAVANCA", "1500", date(2026, 10, 19), "debit", asset_id=asset.id)
    drawn = tx("PIX RECEBIDO GRUPO ISOALAVANCA", "4000", date(2026, 11, 20), "credit")
    salary = tx("SALARIO", "9000", date(2026, 12, 5), "credit")
    spend = tx("MERCADO", "200", date(2026, 12, 6), "debit")
    await session.flush()
    await asset_contribution_service.refresh(session, asset)
    await session.commit()
    return account, asset, paid, drawn, salary, spend


async def test_mark_and_unmark_a_distribution(session: AsyncSession, test_user, test_workspace):
    _, asset, paid, drawn, salary, spend = await _world(session, test_user, test_workspace)

    added = await asset_income_service.mark_received(session, test_workspace.id, asset, [drawn.id])
    await session.commit()
    assert added == 1
    read = await asset_income_service.received_read(session, asset)
    assert read.group_quotas == 24
    assert read.total == Decimal("4000")
    assert [(item.description, item.amount) for item in read.items] == [
        ("PIX RECEBIDO GRUPO ISOALAVANCA", Decimal("4000"))
    ]
    row = (await session.execute(select(AssetIncome))).scalar_one()
    assert (row.kind, row.source) == ("distribution", "manual")

    # Marked twice: left as it is.
    assert await asset_income_service.mark_received(session, test_workspace.id, asset, [drawn.id]) == 0

    # A debit, a payment into the asset and a missing id are refused, nothing written.
    with pytest.raises(asset_income_service.IncomeError):
        await asset_income_service.mark_received(session, test_workspace.id, asset, [salary.id, spend.id])
    with pytest.raises(asset_income_service.IncomeError):
        await asset_income_service.mark_received(session, test_workspace.id, asset, [paid.id])
    with pytest.raises(LookupError):
        await asset_income_service.mark_received(session, test_workspace.id, asset, [uuid.uuid4()])
    workspace_id = test_workspace.id
    drawn_id = drawn.id
    asset_id = asset.id
    await session.rollback()
    assert len((await session.execute(select(AssetIncome))).scalars().all()) == 1
    asset = await session.get(Asset, asset_id)
    assert asset is not None

    # Candidates: credits not taken yet, by text.
    found = await asset_income_service.candidates(session, workspace_id, since=date(2026, 1, 1))
    assert [tx.description for tx in found] == ["SALARIO"]
    assert await asset_income_service.candidates(
        session, workspace_id, since=date(2026, 1, 1), search="grupo"
    ) == []

    await asset_income_service.unmark_received(session, workspace_id, asset, drawn_id)
    await session.commit()
    assert (await asset_income_service.received_read(session, asset)).items == []
    with pytest.raises(LookupError):
        await asset_income_service.unmark_received(session, workspace_id, asset, drawn_id)


async def test_match_leaves_a_marked_credit_alone(session: AsyncSession, test_user, test_workspace):
    _, asset, _, drawn, _, _ = await _world(session, test_user, test_workspace)
    drawn.description = "DIVIDENDOS ISOALAVANCA"
    await asset_income_service.mark_received(session, test_workspace.id, asset, [drawn.id])
    await session.commit()
    await asset_income_service.match(session, test_workspace.id)
    await session.commit()
    rows = (await session.execute(select(AssetIncome))).scalars().all()
    assert [(r.kind, r.source) for r in rows] == [("distribution", "manual")]


async def test_the_illiquid_card_counts_the_distributions_and_the_group(
    session: AsyncSession, test_user, test_workspace
):
    _, asset, _, drawn, _, _ = await _world(session, test_user, test_workspace)
    await asset_income_service.mark_received(session, test_workspace.id, asset, [drawn.id])
    await session.commit()
    result = await build_illiquid_returns(
        session, test_workspace.id, "BRL", today=TODAY, provider=NoCdi(), ipca=_no_ipca
    )
    (item,) = result.items
    assert item.payouts == 1 and item.distributions == 1
    assert item.group_quotas == 24
    assert item.received == Decimal("4000.00")
    assert item.status == "partial"


async def test_the_routes(client: AsyncClient, auth_headers, viewer_auth_headers, session, test_user, test_workspace):
    _, asset, _, drawn, _, _ = await _world(session, test_user, test_workspace)
    base = f"/api/assets/{asset.id}/received"

    candidates = await client.get(f"{base}/candidates", params={"search": "grupo"}, headers=auth_headers)
    assert candidates.status_code == 200
    assert [c["transaction_id"] for c in candidates.json()] == [str(drawn.id)]

    denied = await client.post(base, json={"transaction_ids": [str(drawn.id)]}, headers=viewer_auth_headers)
    assert denied.status_code == 403

    marked = await client.post(base, json={"transaction_ids": [str(drawn.id)]}, headers=auth_headers)
    assert marked.status_code == 200
    assert marked.json()["total"] == "4000.00" or float(marked.json()["total"]) == 4000
    assert marked.json()["group_quotas"] == 24

    listed = await client.get(base, headers=auth_headers)
    assert len(listed.json()["items"]) == 1

    removed = await client.delete(f"{base}/{drawn.id}", headers=auth_headers)
    assert removed.status_code == 200 and removed.json()["items"] == []
    again = await client.delete(f"{base}/{drawn.id}", headers=auth_headers)
    assert again.status_code == 404

    missing = await client.get(f"/api/assets/{uuid.uuid4()}/received", headers=auth_headers)
    assert missing.status_code == 404


async def test_group_quotas_on_the_asset(client: AsyncClient, auth_headers):
    created = await client.post(
        "/api/assets",
        json={"name": "Grupo", "type": "consortium", "currency": "BRL", "valuation_method": "contributions",
              "purchase_price": 0, "group_quotas": 24, "held_quotas": 0.5},
        headers=auth_headers,
    )
    assert created.status_code in (200, 201), created.text
    assert created.json()["group_quotas"] == 24
    assert float(created.json()["held_quotas"]) == 0.5
    asset_id = created.json()["id"]
    updated = await client.patch(f"/api/assets/{asset_id}", json={"group_quotas": 30}, headers=auth_headers)
    assert updated.json()["group_quotas"] == 30
    bad = await client.patch(f"/api/assets/{asset_id}", json={"group_quotas": 0}, headers=auth_headers)
    assert bad.status_code == 422
