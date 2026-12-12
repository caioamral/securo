import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.category import Category
    from app.models.user import User


class Budget(Base):
    __tablename__ = "budgets"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "category_id", "month", "is_recurring", "direction", name="uq_budget_per_category_month_type"
        ),
        CheckConstraint("direction IN ('auto', 'inflow', 'outflow')", name="ck_budgets_direction"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    category_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("categories.id"))
    amount: Mapped[Decimal] = mapped_column(Numeric(precision=15, scale=2))
    # How much of ``amount`` is paid on a card: the cash plan sends it to the
    # card's bill, and the rest is paid from the accounts (ADR 0080).
    card_amount: Mapped[Decimal] = mapped_column(
        Numeric(precision=15, scale=2), default=Decimal("0"), server_default="0"
    )
    month: Mapped[date] = mapped_column(Date)  # First day of month
    is_recurring: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Which side the budget plans. `auto` follows the category's history, as
    # every budget did before ADR 0107; a category with `separate_directions`
    # keeps one budget per side, `inflow` (to receive) and `outflow` (to pay).
    direction: Mapped[str] = mapped_column(String(8), default="auto", server_default="auto")
    currency: Mapped[Optional[str]] = mapped_column(String(3), server_default="USD", nullable=True)
    amount_primary: Mapped[Optional[Decimal]] = mapped_column(Numeric(precision=15, scale=2), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    user: Mapped["User"] = relationship()
    category: Mapped["Category"] = relationship()
