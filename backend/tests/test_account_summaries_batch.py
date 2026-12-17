"""Several windows of one account's summary in one request (ADR 0195)."""

import json
import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.models.transaction import Transaction


async def _spend(session, user, account, day: date, amount: str) -> None:
    session.add(
        Transaction(
            id=uuid.uuid4(), user_id=user.id, workspace_id=account.workspace_id, account_id=account.id,
            description="Shop", amount=Decimal(amount), currency=account.currency, date=day,
            type="debit", source="manual",
        )
    )
    await session.commit()


@pytest.mark.asyncio
async def test_the_batch_gives_what_each_summary_gives(
    client, auth_headers, session, test_user, test_account
):
    await _spend(session, test_user, test_account, date(2026, 11, 3), "40.00")
    await _spend(session, test_user, test_account, date(2026, 12, 2), "25.50")
    cycles = [
        {"from": "2026-11-01", "to": "2026-11-30"},
        {"from": "2026-12-01", "to": "2026-12-31", "unbilled_only": True},
        {},
    ]

    batch = await client.get(
        f"/api/accounts/{test_account.id}/summaries",
        params={"cycles": json.dumps(cycles)}, headers=auth_headers,
    )
    assert batch.status_code == 200
    singles = []
    for cycle in cycles:
        params = {k: v for k, v in {"from": cycle.get("from"), "to": cycle.get("to")}.items() if v}
        if cycle.get("unbilled_only"):
            params["unbilled_only"] = "true"
        single = await client.get(f"/api/accounts/{test_account.id}/summary", params=params, headers=auth_headers)
        assert single.status_code == 200
        singles.append(single.json())
    assert batch.json() == singles
    assert singles[0]["monthly_expenses"] != singles[1]["monthly_expenses"]


@pytest.mark.asyncio
async def test_the_batch_refuses_a_bad_list_and_an_unknown_account(client, auth_headers, test_account):
    url = f"/api/accounts/{test_account.id}/summaries"
    assert (await client.get(url, params={"cycles": "not json"}, headers=auth_headers)).status_code == 422
    too_many = json.dumps([{}] * 13)
    assert (await client.get(url, params={"cycles": too_many}, headers=auth_headers)).status_code == 422
    other = f"/api/accounts/{uuid.uuid4()}/summaries"
    assert (await client.get(other, params={"cycles": "[{}]"}, headers=auth_headers)).status_code == 404
