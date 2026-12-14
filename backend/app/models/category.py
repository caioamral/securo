import uuid
from typing import TYPE_CHECKING, Optional

from sqlalchemy import Boolean, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.plugin_origin import PluginOrigin

if TYPE_CHECKING:
    from app.models.category_group import CategoryGroup
    from app.models.user import User


class Category(Base, PluginOrigin):
    __tablename__ = "categories"
    __table_args__ = (Index("ix_categories_workspace_source", "workspace_id", "source"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    group_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("category_groups.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(100))
    icon: Mapped[str] = mapped_column(String(50), default="circle-help")
    color: Mapped[str] = mapped_column(String(7), default="#6B7280")
    is_system: Mapped[bool] = mapped_column(Boolean, default=False)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    # Flag for "money that moves rather than money earned or spent".
    # Transactions in these categories are excluded from income/expense
    # aggregations in dashboards and reports — same treatment as paired
    # transfers (transfer_pair_id IS NOT NULL), but category-based so we
    # can catch one-sided movements like an investment application where
    # the counterpart lives in Assets, not Accounts.
    treat_as_transfer: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    # Flag to exclude transactions in this category from reports and dashboard aggregations.
    # When set to True, transactions with this category are treated as if they don't exist
    # for income/expense calculations.
    is_ignored: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    # Money comes in and goes out in this category and both are shown apart,
    # never one taken off the other: someone's purchases on the user's card
    # and the transfers that pay them back (ADR 0107). Its budgets say which
    # side they plan (`Budget.direction`).
    separate_directions: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    # How flexible the spending under this category is, from the most rigid
    # to the freest: fixed, essential_variable, reducible, cuttable (ADR 0119).
    # Null: not classified. Only read for money going out in a category that
    # counts as consumption; transfer-like, ignored and income categories may
    # keep a value but no analysis reads it.
    spending_type: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)

    # Money moved out under this transfer-like category counts as set aside
    # (invested, saved), net of what came back: the "saved" line of Income ×
    # Consumption. Only read with `treat_as_transfer` on.
    counts_as_saved: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    # Money moved under this category is someone else's, advanced and paid back
    # (a partner's or a company's expenses on the person's account or card). Its
    # rows stay everywhere a row shows; the planning views leave them out of
    # consumption and income and keep them in a block of their own (ADR 0163).
    # Not read as a spending type, and meaningless on a transfer-like or
    # ignored category.
    third_party: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    user: Mapped["User"] = relationship(back_populates="categories")
    group: Mapped[Optional["CategoryGroup"]] = relationship(back_populates="categories")
