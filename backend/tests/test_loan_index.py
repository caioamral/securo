"""A loan's correction index (ADR 0127): declared on the contract, never
computed, it explains a balance above the schedule instead of calling it late."""
import uuid

import pytest
import pytest_asyncio
from httpx import AsyncClient

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.models.account import Account
from app.services.loan_schedule import add_months
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY

TERMS = {
    "loan_kind": "mortgage",
    "loan_original_amount": 10000,
    "loan_interest_rate": 1,
    "loan_rate_period": "monthly",
    "loan_term_months": 12,
    "loan_amortization": "sac",
}


def _next_month() -> str:
    # The first payment still ahead: the contract expects the whole amount owed.
    return add_months(app_today().replace(day=1), 1).replace(day=10).isoformat()


async def _loan(client: AsyncClient, headers: dict, balance: float = 10200, **overrides) -> dict:
    body = {
        "name": "Financiamento",
        "type": "loan",
        "balance": balance,
        "currency": "BRL",
        "loan_first_payment_date": _next_month(),
        **TERMS,
        **overrides,
    }
    response = await client.post("/api/accounts", headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _h(name: str):
    return REGISTRY[name].handler


@pytest_asyncio.fixture
async def ext(test_user, test_workspace) -> CallContext:
    return CallContext(user_id=test_user.id, workspace_id=test_workspace.id, external=True)


@pytest.mark.asyncio
async def test_the_index_is_kept_and_cleared(client: AsyncClient, auth_headers):
    loan = await _loan(client, auth_headers, loan_index="tr")
    assert loan["loan_index"] == "tr"

    cleared = await client.patch(f"/api/accounts/{loan['id']}", headers=auth_headers, json={"loan_index": None})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["loan_index"] is None


@pytest.mark.asyncio
async def test_an_unknown_index_or_one_off_a_loan_is_refused(client: AsyncClient, auth_headers):
    bad = await client.post(
        "/api/accounts", headers=auth_headers,
        json={"name": "F", "type": "loan", "balance": 100, "loan_index": "selic"},
    )
    assert bad.status_code == 422

    checking = await client.post(
        "/api/accounts", headers=auth_headers, json={"name": "C", "type": "checking", "balance": 0},
    )
    # A manual account that is not a loan keeps no contract terms.
    patched = await client.patch(
        f"/api/accounts/{checking.json()['id']}", headers=auth_headers, json={"loan_index": "tr"},
    )
    assert patched.status_code == 200
    assert patched.json()["loan_index"] is None


@pytest.mark.asyncio
async def test_a_balance_above_the_schedule_is_the_correction_on_an_indexed_contract(
    client: AsyncClient, auth_headers
):
    indexed = await _loan(client, auth_headers, loan_index="tr")
    plain = await _loan(client, auth_headers)

    corrected = (await client.get(f"/api/accounts/{indexed['id']}/loan-schedule", headers=auth_headers)).json()
    late = (await client.get(f"/api/accounts/{plain['id']}/loan-schedule", headers=auth_headers)).json()

    # The schedule itself does not move: the index only explains the gap.
    assert corrected["ahead_by"] == late["ahead_by"] == -200
    assert corrected["index"] == "tr" and corrected["index_correction"] == 200
    assert late["index"] is None and late["index_correction"] is None


@pytest.mark.asyncio
async def test_a_balance_below_the_schedule_has_no_correction(client: AsyncClient, auth_headers):
    loan = await _loan(client, auth_headers, balance=9800, loan_index="ipca")

    body = (await client.get(f"/api/accounts/{loan['id']}/loan-schedule", headers=auth_headers)).json()

    assert body["ahead_by"] == 200
    assert body["index_correction"] == 0


@pytest.mark.asyncio
async def test_the_debts_screen_names_the_index(client: AsyncClient, auth_headers):
    await _loan(client, auth_headers, loan_index="tr")

    overview = (await client.get("/api/forecast/debts", headers=auth_headers)).json()

    [item] = overview["with_interest"]
    assert item["index"] == "tr"


@pytest.mark.asyncio
async def test_the_mcp_sets_the_index_and_reads_the_correction(
    client: AsyncClient, auth_headers, session, ext
):
    loan = await _loan(client, auth_headers)

    refused = await _h("propose_update_loan_account")(
        session=session, ctx=ext, account_id=loan["id"], loan_index="selic", apply=True,
    )
    assert "loan_index" in refused["error"]

    applied = await _h("propose_update_loan_account")(
        session=session, ctx=ext, account_id=loan["id"], loan_index="tr", apply=True,
    )
    assert applied["applied"] is True
    account = await session.get(Account, uuid.UUID(loan["id"]))
    await session.refresh(account)
    assert account.loan_index == "tr"

    schedule = await _h("get_loan_schedule")(session=session, ctx=ext, account_id=loan["id"])
    assert schedule["index"] == "tr" and schedule["index_correction"] == 200
