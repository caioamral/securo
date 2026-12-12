"""A bank provider's credentials that one workspace brought (ADR 0109)."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base


class WorkspaceProviderCredential(Base):
    """One field of a provider's credentials (`pluggy_client_id`, ...), kept
    encrypted like the instance's in `app_settings`. The workspace's
    connections to that provider run on them instead of the instance's."""

    __tablename__ = "workspace_provider_credentials"
    __table_args__ = (
        UniqueConstraint("workspace_id", "key", name="uq_workspace_provider_credentials_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    key: Mapped[str] = mapped_column(String(64))
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
