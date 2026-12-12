"""The public demo's door (ADR 0101): `POST /api/demo/session`, no sign-in.

Mounted only with DEMO_ENABLED on. Each call opens a new throwaway account
with the demo's fictional data and answers its session token; what that
token reaches is decided by `app.core.demo_guard`.
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_jwt_strategy
from app.core.config import get_settings
from app.core.database import get_async_session
from app.core.rate_limit import RateLimiter
from app.services import demo_service

router = APIRouter(prefix="/api/demo", tags=["demo"])


def _sessions_per_hour() -> int:
    return get_settings().demo_sessions_per_ip_per_hour


demo_session_rate_limit = RateLimiter(
    max_requests=_sessions_per_hour,
    window_seconds=3600,
    scope="demo_session",
    unavailable_status=503,
)


class DemoSessionRequest(BaseModel):
    #: The language the visitor's browser shows; picks the data's texts and currency.
    language: Optional[str] = Field(default=None, max_length=10)


class DemoSessionResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: str


@router.post(
    "/session",
    response_model=DemoSessionResponse,
    dependencies=[Depends(demo_session_rate_limit)],
)
async def start_demo_session(
    body: DemoSessionRequest,
    session: AsyncSession = Depends(get_async_session),
) -> DemoSessionResponse:
    try:
        demo = await demo_service.start(session, body.language)
    except demo_service.DemoUnavailable as exc:
        raise HTTPException(status_code=503, detail={"code": exc.code, "message": exc.message}) from exc
    lifetime = get_settings().demo_session_hours * 3600
    token = get_jwt_strategy().write_demo_token(demo.user, lifetime)
    return DemoSessionResponse(access_token=token, expires_at=demo.expires_at.isoformat())
