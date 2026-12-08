"""Naming installment purchases and card subscriptions."""
import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_a_name_is_set_replaced_and_cleared(client: AsyncClient, auth_headers):
    body = {"scope": "installment", "key": "card:macbook:10:2026-08-03", "name": "Macbook"}
    r = await client.put("/api/forecast/display-names", json=body, headers=auth_headers)
    assert r.status_code == 200 and r.json()["name"] == "Macbook"

    r = await client.put("/api/forecast/display-names", json={**body, "name": "Notebook"}, headers=auth_headers)
    assert r.json()["name"] == "Notebook"

    r = await client.put("/api/forecast/display-names", json={**body, "name": ""}, headers=auth_headers)
    assert r.status_code == 200 and r.json()["name"] is None


@pytest.mark.asyncio
async def test_a_viewer_cannot_name_and_the_scope_is_checked(
    client: AsyncClient, auth_headers, viewer_auth_headers
):
    body = {"scope": "installment", "key": "k", "name": "x"}
    assert (await client.put("/api/forecast/display-names", json=body, headers=viewer_auth_headers)).status_code == 403
    bad = await client.put("/api/forecast/display-names", json={**body, "scope": "other"}, headers=auth_headers)
    assert bad.status_code == 422
