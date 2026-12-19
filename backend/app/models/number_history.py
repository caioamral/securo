import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class NumberHistory(Base):
    """The top figures of a screen, each time they were worked out and differed
    from the last one kept (ADR 0198).

    Only the toplines, never the items: the row says when and by how much a
    total moved, and ``code_version`` and ``data_version`` say whether a deploy
    or the data moved it. ``values`` maps a figure's name to a string (amounts
    as exact decimals, counts as integers), never a float.
    """

    __tablename__ = "number_history"
    __table_args__ = (
        Index("ix_number_history_lookup", "workspace_id", "view", "question_key", "recorded_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE")
    )
    view: Mapped[str] = mapped_column(String(120))
    question: Mapped[dict] = mapped_column(JSON, default=dict)
    question_key: Mapped[str] = mapped_column(String(16))
    values: Mapped[dict] = mapped_column(JSON, default=dict)
    code_version: Mapped[str] = mapped_column(String(16))
    data_version: Mapped[str] = mapped_column(String(64))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
