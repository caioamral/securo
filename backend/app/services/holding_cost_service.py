"""The cost of a synced holding the bank reports without one (ADR 0145).

A bank connection reports some holdings, stocks moved from another broker
above all, with their units and value but no purchase price or date: the
holding then has no gain. The person knows the average price from their
broker or the B3 statement. Here they give the holding's total cost and the
date it refers to, which is what the asset form already saves for any
holding (`asset_service.update_asset`); the assistant reaches it through
`propose_set_holding_cost`.

Only where nothing else owns the cost: a holding priced by the market or with
trades in its ledger takes its cost from the trades, and a holding whose
connection reports a cost (the sync's purchase-date value is there) would
have it replaced on the next sync. A cost the provider starts reporting later
replaces this one, as it does for every synced field.
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.money import bounded_money
from app.models.asset import Asset
from app.models.asset_transaction import AssetTransaction
from app.models.asset_value import AssetValue
from app.schemas.asset import AssetRead, AssetUpdate
from app.services import asset_service


async def refusal(session: AsyncSession, asset: Asset) -> Optional[str]:
    """Why this holding's cost cannot be set here, or None when it can."""
    if asset.connection_id is None:
        return "only for holdings a bank connection syncs; edit a manual asset's purchase price instead"
    if asset.valuation_method == "market_price":
        return "a market-priced holding takes its cost from its trades"
    trades = await session.scalar(
        select(func.count())
        .select_from(AssetTransaction)
        .where(AssetTransaction.asset_id == asset.id)
    ) or 0
    if asset.average_price is not None or trades > 0:
        return "this holding has trades, which set its cost"
    if asset.purchase_date is not None and asset.purchase_price is not None:
        reported = await session.scalar(
            select(func.count())
            .select_from(AssetValue)
            .where(
                AssetValue.asset_id == asset.id,
                AssetValue.date == asset.purchase_date,
                AssetValue.source == "sync",
            )
        )
        if reported:
            return "the bank reports this holding's cost; the next sync would replace it"
    return None


def check(purchase_price: Decimal, purchase_date: date, asset: Asset) -> None:
    """The cost and date are a holding's: positive, not ahead of today."""
    if not purchase_price.is_finite() or purchase_price <= 0:
        raise ValueError("purchase_price must be a positive total cost")
    bounded_money(purchase_price, "purchase_price")
    if purchase_date > app_today():
        raise ValueError("purchase_date cannot be in the future")
    if asset.sell_date is not None and purchase_date > asset.sell_date:
        raise ValueError("purchase_date cannot be after sell_date")


async def set_cost(
    session: AsyncSession,
    asset_id: uuid.UUID,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    purchase_price: Decimal,
    purchase_date: date,
) -> AssetRead:
    asset = (
        await session.execute(
            select(Asset).where(Asset.id == asset_id, Asset.workspace_id == workspace_id)
        )
    ).scalar_one_or_none()
    if asset is None:
        raise LookupError("asset not found")
    reason = await refusal(session, asset)
    if reason:
        raise ValueError(reason)
    check(purchase_price, purchase_date, asset)
    read = await asset_service.update_asset(
        session,
        asset_id,
        workspace_id,
        user_id,
        AssetUpdate(purchase_price=purchase_price, purchase_date=purchase_date),
    )
    if read is None:
        raise LookupError("asset not found")
    return read
