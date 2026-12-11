"""demo sessions: throwaway accounts and workspaces for the public demo (ADR 0101)

Revision ID: 170
Revises: 169
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "170"
down_revision: Union[str, None] = "169"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("demo_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_users_demo_expires_at", "users", ["demo_expires_at"])
    op.add_column(
        "workspaces",
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default="false"),
    )


def downgrade() -> None:
    op.drop_column("workspaces", "is_demo")
    op.drop_index("ix_users_demo_expires_at", table_name="users")
    op.drop_column("users", "demo_expires_at")
