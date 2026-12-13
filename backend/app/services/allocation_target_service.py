"""The share of the portfolio a person means to keep in each asset class, and
how far today's portfolio is from it (ADR 0135).

Arithmetic on the person's own plan: the app says which classes are off and
by how much, never what to buy.
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Optional

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.allocation_target import AllocationTarget
from app.schemas.portfolio_analysis import (
    AllocationDeviation,
    AllocationTargetItem,
    AllocationTargetsRead,
    PortfolioAllocationRead,
)
from app.services import portfolio_analysis_service
from app.services.asset_classification import ASSET_CLASSES

#: A class further than this from its target, in percentage points, is out of plan.
TOLERANCE_PP = 5.0
#: The classes a target can name: the portfolio's (ADR 0133), not property,
#: vehicles or what is still being paid off.
TARGET_CLASSES: tuple[str, ...] = tuple(
    c for c in ASSET_CLASSES if c not in portfolio_analysis_service.NOT_PORTFOLIO
)
_CENT = Decimal("0.01")
_HUNDRED = Decimal("100")


class TargetError(ValueError):
    pass


async def get_targets(session: AsyncSession, workspace_id: uuid.UUID) -> list[AllocationTargetItem]:
    rows = (
        await session.execute(
            select(AllocationTarget)
            .where(AllocationTarget.workspace_id == workspace_id)
            .order_by(AllocationTarget.target_pct.desc(), AllocationTarget.asset_class)
        )
    ).scalars()
    return [AllocationTargetItem(asset_class=r.asset_class, target_pct=Decimal(r.target_pct)) for r in rows]


def validate(targets: list[AllocationTargetItem]) -> list[AllocationTargetItem]:
    """Every class once, each a known portfolio class, adding up to 100."""
    if not targets:
        return []
    seen: set[str] = set()
    for item in targets:
        if item.asset_class not in TARGET_CLASSES:
            raise TargetError(f"unknown asset class {item.asset_class!r}")
        if item.asset_class in seen:
            raise TargetError(f"{item.asset_class} appears twice")
        seen.add(item.asset_class)
        if item.target_pct <= 0 or item.target_pct > _HUNDRED:
            raise TargetError("each target must be above 0 and at most 100")
    total = sum((Decimal(i.target_pct) for i in targets), Decimal("0"))
    if total.quantize(_CENT) != _HUNDRED:
        raise TargetError(f"targets must add up to 100, not {total.normalize()}")
    return targets


async def set_targets(
    session: AsyncSession, workspace_id: uuid.UUID, targets: list[AllocationTargetItem]
) -> None:
    """Replace the workspace's targets; an empty list drops them. Commits."""
    validate(targets)
    await session.execute(delete(AllocationTarget).where(AllocationTarget.workspace_id == workspace_id))
    for item in targets:
        session.add(
            AllocationTarget(
                workspace_id=workspace_id,
                asset_class=item.asset_class,
                target_pct=Decimal(item.target_pct).quantize(_CENT),
            )
        )
    await session.commit()


def deviation(
    allocation: PortfolioAllocationRead, targets: list[AllocationTargetItem]
) -> AllocationTargetsRead:
    """Each class with a target or a holding: today's share against the target."""
    view = allocation.portfolio
    total = Decimal(view.total)
    current = {piece.key: Decimal(piece.value) for piece in view.by_class}
    wanted = {item.asset_class: Decimal(item.target_pct) for item in targets}
    rows: list[AllocationDeviation] = []
    if wanted:
        for asset_class in sorted(set(current) | set(wanted)):
            value = current.get(asset_class, Decimal("0"))
            target: Optional[Decimal] = wanted.get(asset_class)
            current_pct = float(value / total * _HUNDRED) if total > 0 else 0.0
            target_pct = float(target or 0)
            gap = round(current_pct - target_pct, 2)
            rows.append(
                AllocationDeviation(
                    asset_class=asset_class,
                    value=value.quantize(_CENT),
                    current_pct=round(current_pct, 2),
                    target_pct=target,
                    deviation_pp=gap,
                    deviation_value=(value - total * (target or 0) / _HUNDRED).quantize(_CENT),
                    out_of_plan=total > 0 and abs(gap) > TOLERANCE_PP,
                )
            )
        rows.sort(key=lambda r: (-abs(r.deviation_pp), r.asset_class))
    return AllocationTargetsRead(
        currency=allocation.currency,
        total=total.quantize(_CENT),
        tolerance_pp=TOLERANCE_PP,
        targets=targets,
        rows=rows,
        out_of_plan_count=sum(1 for r in rows if r.out_of_plan),
    )


async def build_targets(
    session: AsyncSession, workspace_id: uuid.UUID, primary_currency: str
) -> AllocationTargetsRead:
    targets = await get_targets(session, workspace_id)
    allocation = await portfolio_analysis_service.build_allocation(session, workspace_id, primary_currency)
    return deviation(allocation, targets)
