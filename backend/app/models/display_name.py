"""A name a person chose for a detected installment purchase or card subscription."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base


class DisplayName(Base):
    """What the card statement prints ("MP*MERCADOLIVRE") is rarely what the
    person calls it; the key is the one the detection gives the item."""

    __tablename__ = "display_names"
    __table_args__ = (
        UniqueConstraint("workspace_id", "scope", "key", name="uq_display_names_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    # "installment" or "card_recurring": what the key identifies.
    scope: Mapped[str] = mapped_column(String(20))
    key: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(120))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
