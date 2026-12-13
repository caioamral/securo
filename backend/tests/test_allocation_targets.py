"""The portfolio's target allocation and how far it is from it (ADR 0135)."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.asset import Asset
from app.models.asset_value import AssetValue
from app.models.user import User
from app.schemas.portfolio_analysis import AllocationTargetItem
from app.services import allocation_target_service
from app.services.allocation_target_service import TargetError, deviation, validate
from app.services.portfolio_analysis_service import build_allocation

pytestmark = pytest.mark.asyncio


def _asset(user: User, workspace, name: str, value: str, *, type: str = "investment", **fields) -> Asset:
    asset = Asset(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, name=name, type=type,
        currency="BRL", valuation_method="manual", position=0, **fields,
    )
    asset.values = [
        AssetValue(asset_id=asset.id, workspace_id=workspace.id, amount=Decimal(value), date=date(2026, 1, 1), source="manual")
    ]
    return asset


async def _world(session: AsyncSession, user: User, workspace) -> None:
    session.add_all(
        [
            _asset(user, workspace, "Tesouro Selic 2029", "6000"),  # rf_pos
            _asset(user, workspace, "Tesouro IPCA+ 2035", "3000"),  # rf_inflation
            _asset(user, workspace, "BBAS3", "1000"),  # stocks_br
            _asset(user, workspace, "Apartamento", "500000", type="real_estate"),  # not in the portfolio
        ]
    )
    await session.commit()


def _t(**pcts: str) -> list[AllocationTargetItem]:
    return [AllocationTargetItem(asset_class=k, target_pct=Decimal(v)) for k, v in pcts.items()]


async def test_deviation_from_the_plan(session: AsyncSession, test_user: User, test_workspace):
    await _world(session, test_user, test_workspace)
    await allocation_target_service.set_targets(
        session, test_workspace.id, _t(rf_pos="40", rf_inflation="30", stocks_br="20", reits_br="10")
    )
    result = await allocation_target_service.build_targets(session, test_workspace.id, "BRL")

    assert result.total == Decimal("10000.00")
    assert result.tolerance_pp == 5.0
    rows = {r.asset_class: r for r in result.rows}
    # 60% held against 40%: 20 p.p. and 2 000 above.
    assert rows["rf_pos"].current_pct == 60.0
    assert rows["rf_pos"].deviation_pp == 20.0
    assert rows["rf_pos"].deviation_value == Decimal("2000.00")
    assert rows["rf_pos"].out_of_plan
    # 30% against 30%: on plan.
    assert rows["rf_inflation"].deviation_pp == 0.0 and not rows["rf_inflation"].out_of_plan
    # 10% against 20%: 1 000 below.
    assert rows["stocks_br"].deviation_value == Decimal("-1000.00")
    assert rows["stocks_br"].out_of_plan
    # A target with nothing held.
    assert rows["reits_br"].value == Decimal("0.00") and rows["reits_br"].deviation_pp == -10.0
    assert "real_estate" not in rows
    assert result.out_of_plan_count == 3
    assert result.rows[0].asset_class == "rf_pos"  # furthest first


async def test_a_class_held_without_a_target_reads_as_zero(session: AsyncSession, test_user: User, test_workspace):
    await _world(session, test_user, test_workspace)
    allocation = await build_allocation(session, test_workspace.id, "BRL")
    result = deviation(allocation, _t(rf_pos="70", rf_inflation="30"))
    stocks = next(r for r in result.rows if r.asset_class == "stocks_br")
    assert stocks.target_pct is None
    assert stocks.deviation_pp == 10.0
    assert stocks.out_of_plan


async def test_no_targets_no_rows(session: AsyncSession, test_user: User, test_workspace):
    await _world(session, test_user, test_workspace)
    result = await allocation_target_service.build_targets(session, test_workspace.id, "BRL")
    assert result.targets == [] and result.rows == [] and result.out_of_plan_count == 0


@pytest.mark.parametrize(
    "targets, message",
    [
        (_t(rf_pos="60", stocks_br="30"), "add up to 100"),
        (_t(real_estate="100"), "unknown asset class"),
        ([AllocationTargetItem(asset_class="rf_pos", target_pct=Decimal("50"))] * 2, "twice"),
    ],
)
async def test_refused_targets(targets, message):
    with pytest.raises(TargetError, match=message):
        validate(targets)


async def test_routes(client: AsyncClient, auth_headers: dict, viewer_auth_headers: dict):
    empty = await client.get("/api/assets/analysis/targets", headers=auth_headers)
    assert empty.status_code == 200 and empty.json()["targets"] == []

    body = {"targets": [{"asset_class": "rf_pos", "target_pct": 70}, {"asset_class": "stocks_br", "target_pct": 30}]}
    saved = await client.put("/api/assets/analysis/targets", headers=auth_headers, json=body)
    assert saved.status_code == 200
    assert [(t["asset_class"], float(t["target_pct"])) for t in saved.json()["targets"]] == [
        ("rf_pos", 70.0), ("stocks_br", 30.0)
    ]

    bad = await client.put(
        "/api/assets/analysis/targets", headers=auth_headers,
        json={"targets": [{"asset_class": "rf_pos", "target_pct": 90}]},
    )
    assert bad.status_code == 422 and "100" in bad.json()["detail"]

    refused = await client.put("/api/assets/analysis/targets", headers=viewer_auth_headers, json=body)
    assert refused.status_code == 403

    cleared = await client.put("/api/assets/analysis/targets", headers=auth_headers, json={"targets": []})
    assert cleared.status_code == 200 and cleared.json()["targets"] == []
