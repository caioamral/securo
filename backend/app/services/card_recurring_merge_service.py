"""Card habits and subscriptions a person counts together (ADR 0203, 0205)."""
import uuid
from typing import Optional

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.card_recurring_merge import CardRecurringMerge


async def merges_for(session: AsyncSession, workspace_id: uuid.UUID, kind: str = "habit") -> dict[str, str]:
    """``brand`` -> the brand it is folded into, each followed to the end of its chain."""
    rows = await session.execute(
        select(CardRecurringMerge.brand, CardRecurringMerge.into_brand).where(
            CardRecurringMerge.workspace_id == workspace_id, CardRecurringMerge.kind == kind
        )
    )
    direct = {brand: into for brand, into in rows.all()}
    resolved: dict[str, str] = {}
    for brand in direct:
        seen = {brand}
        into = direct[brand]
        # A chain (A into B, B into C) ends at C; a loop stops where it comes back.
        while into in direct and into not in seen:
            seen.add(into)
            into = direct[into]
        if into != brand:
            resolved[brand] = into
    return resolved


async def set_merge(
    session: AsyncSession, workspace_id: uuid.UUID, brand: str, into_brand: Optional[str], kind: str = "habit"
) -> Optional[str]:
    """Fold ``brand`` into ``into_brand``, or undo it when ``into_brand`` is blank."""
    where = (
        CardRecurringMerge.workspace_id == workspace_id,
        CardRecurringMerge.kind == kind,
        CardRecurringMerge.brand == brand,
    )
    if not into_brand or into_brand == brand:
        await session.execute(delete(CardRecurringMerge).where(*where))
        await session.commit()
        return None
    row = (await session.execute(select(CardRecurringMerge).where(*where))).scalar_one_or_none()
    if row is None:
        session.add(CardRecurringMerge(workspace_id=workspace_id, kind=kind, brand=brand, into_brand=into_brand))
    else:
        row.into_brand = into_brand
    await session.commit()
    return into_brand
