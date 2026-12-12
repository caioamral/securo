"""Delete the public demo's expired visitors (ADR 0101).

Scheduled hourly only with DEMO_ENABLED on. A new demo also deletes a few
expired ones before it starts, so an instance whose worker runs in windows
(ADR 0097) still keeps the count down.
"""
import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.row_security import bound_to, workspace_makers
from app.worker import celery_app

logger = logging.getLogger(__name__)


async def _purge() -> int:
    from app.services import demo_service

    engine = create_async_engine(get_settings().database_url)
    try:
        maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        removed = 0
        # With row security on each workspace is its own session, so a demo is
        # removed from the one it lives in; off, there is a single session.
        for scoped in await workspace_makers(maker):
            async with scoped() as session:
                removed += await demo_service.purge_expired(
                    session, workspace_id=bound_to(session)
                )
        return removed
    finally:
        await engine.dispose()


@celery_app.task(name="app.tasks.demo_tasks.purge_expired_demos")
def purge_expired_demos() -> int:
    removed = asyncio.run(_purge())
    if removed:
        logger.info("Deleted %d expired demo sessions", removed)
    return removed
