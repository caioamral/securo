"""Loan payments split into principal and interest (ADR 0115).

Every hour, the posted payments of bills that pay a loan get the breakdown of
the contract installment they stand for: a debit the bank sent ahead is split
once it posts. Idempotent: a payment with a breakdown is never touched again.
"""
import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.app_clock import get_timezone, use_resolved_timezone
from app.core.config import get_settings
from app.core.row_security import bound_to, workspace_makers
from app.services import mortgage_service
from app.worker import celery_app

logger = logging.getLogger(__name__)


def _make_session_maker():
    """A fresh engine and sessions for the Celery worker's event loop."""
    engine = create_async_engine(get_settings().database_url)
    return engine, async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _split_all() -> int:
    """One pass per workspace with row security on, one over all with it off."""
    engine, session_maker = _make_session_maker()
    total = 0
    try:
        async with session_maker() as session:
            operation_timezone = await get_timezone(session, fresh=True)
        makers = await workspace_makers(session_maker)
        with use_resolved_timezone(operation_timezone):
            for maker in makers:
                async with maker() as session:
                    try:
                        total += await mortgage_service.split_linked_payments(
                            session, workspace_id=bound_to(session)
                        )
                    except Exception:
                        await session.rollback()
                        logger.exception("Failed to split loan payments")
    finally:
        await engine.dispose()
    return total


@celery_app.task(name="app.tasks.loan_tasks.split_loan_payments")
def split_loan_payments() -> int:
    """Celery task: split the new payments of bills that pay a loan (ADR 0115)."""
    count = asyncio.run(_split_all())
    if count:
        logger.info("Split %d loan payments into principal and interest", count)
    return count
