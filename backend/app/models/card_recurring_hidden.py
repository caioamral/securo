"""A detected card habit or subscription the person marked "not this" (ADR 0210)."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base


class CardRecurringHidden(Base):
    """The detection reads a pattern that is not a habit or a subscription (a
    one-off run of purchases); the person says so and it leaves the totals. The
    row stays listed, apart, so the decision can be read and undone. ``key`` is
    the one the detection gives the item."""

    __tablename__ = "card_recurring_hidden"
    __table_args__ = (
        UniqueConstraint("workspace_id", "key", name="uq_card_recurring_hidden_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    key: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
