"""A month a workspace closed: the decisions taken and when (ADR 0086)."""
import uuid
from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy import JSON, Date, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base


class MonthClose(Base):
    """Closing a month writes the next month's budget and records it here, so
    the reminder to close it stops showing. ``decisions`` keeps what was
    decided on the way (subscriptions to cancel, installments that ended and
    where their money went), for the record."""

    __tablename__ = "month_closes"
    __table_args__ = (UniqueConstraint("workspace_id", "month", name="uq_month_closes_month"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    month: Mapped[date] = mapped_column(Date)  # first day of the month closed
    closed_by: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    closed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    decisions: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)
