"""Names people give detected installment purchases and card subscriptions."""
import uuid
from typing import Optional

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.display_name import DisplayName

INSTALLMENT = "installment"
CARD_RECURRING = "card_recurring"
SCOPES = (INSTALLMENT, CARD_RECURRING)


async def names_for(session: AsyncSession, workspace_id: uuid.UUID, scope: str) -> dict[str, str]:
    rows = await session.execute(
        select(DisplayName.key, DisplayName.name).where(
            DisplayName.workspace_id == workspace_id, DisplayName.scope == scope
        )
    )
    return {key: name for key, name in rows.all()}


async def set_name(
    session: AsyncSession, workspace_id: uuid.UUID, scope: str, key: str, name: Optional[str]
) -> Optional[str]:
    """Name an item, or give it back its own name when ``name`` is blank."""
    name = " ".join((name or "").split())
    where = (
        DisplayName.workspace_id == workspace_id,
        DisplayName.scope == scope,
        DisplayName.key == key,
    )
    if not name:
        await session.execute(delete(DisplayName).where(*where))
        await session.commit()
        return None
    row = (await session.execute(select(DisplayName).where(*where))).scalar_one_or_none()
    if row is None:
        session.add(DisplayName(workspace_id=workspace_id, scope=scope, key=key, name=name))
    else:
        row.name = name
    await session.commit()
    return name
