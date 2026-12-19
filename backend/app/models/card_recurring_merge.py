"""A card habit the person asked to count together with another one (ADR 0203)."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base


class CardRecurringMerge(Base):
    """The same seller can come in under two names (two card machines) or two
    company numbers; the detection cannot tell, so the person says so. ``brand``
    is the brand the detection gives the habit that is folded into ``into_brand``."""

    __tablename__ = "card_recurring_merges"
    __table_args__ = (
        UniqueConstraint("workspace_id", "brand", name="uq_card_recurring_merges_brand"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    brand: Mapped[str] = mapped_column(String(255))
    into_brand: Mapped[str] = mapped_column(String(255))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
