"""Card habits and subscriptions a person marked "not this" (ADR 0210)."""
import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.card_recurring_hidden import CardRecurringHidden


async def hidden_keys(session: AsyncSession, workspace_id: uuid.UUID) -> set[str]:
    rows = await session.execute(
        select(CardRecurringHidden.key).where(CardRecurringHidden.workspace_id == workspace_id)
    )
    return set(rows.scalars().all())


async def set_hidden(
    session: AsyncSession, workspace_id: uuid.UUID, keys: list[str], hidden: bool
) -> list[str]:
    """Mark ``keys`` "not this", or take the mark off. Keys already in the wanted state are left alone."""
    wanted = list(dict.fromkeys(k for k in keys if k))
    if not wanted:
        return []
    if hidden:
        have = set(
            (
                await session.execute(
                    select(CardRecurringHidden.key).where(
                        CardRecurringHidden.workspace_id == workspace_id,
                        CardRecurringHidden.key.in_(wanted),
                    )
                )
            )
            .scalars()
            .all()
        )
        for key in wanted:
            if key not in have:
                session.add(CardRecurringHidden(workspace_id=workspace_id, key=key))
    else:
        await session.execute(
            delete(CardRecurringHidden).where(
                CardRecurringHidden.workspace_id == workspace_id, CardRecurringHidden.key.in_(wanted)
            )
        )
    await session.commit()
    return wanted
