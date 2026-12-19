from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.workspace_context import WorkspaceContext, current_workspace
from app.schemas.number_history import NumberHistoryResponse
from app.services import number_history_service

router = APIRouter(prefix="/api/number-history", tags=["number-history"])


@router.get("", response_model=NumberHistoryResponse)
async def get_number_history(
    view: str = Query(..., description="The screen's read, e.g. get_card_recurring or get_installments."),
    question_key: Optional[str] = Query(None, max_length=16, description="One question of the screen (a scope, say)."),
    before: Optional[datetime] = Query(None, description="Records older than this moment (the previous page's next_before)."),
    limit: int = Query(number_history_service.DEFAULT_LIMIT, ge=1, le=number_history_service.MAX_LIMIT),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
):
    """When and by how much the top figures of a screen moved (ADR 0198). Reads
    only the kept records: it never works the screen out again."""
    views = number_history_service.screen_names()
    if view not in views:
        raise HTTPException(status_code=422, detail=f"Unknown screen '{view}'. Known: {sorted(views)}")
    return await number_history_service.read_history(
        session, ctx.id, views[view], question_key_filter=question_key, before=before, limit=limit
    )
