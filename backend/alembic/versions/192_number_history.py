"""number_history: the top figures of each screen over time (ADR 0198)

Revision ID: 192
Revises: 191
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "192"
down_revision: Union[str, None] = "191"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "number_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("view", sa.String(120), nullable=False),
        sa.Column("question", sa.JSON(), nullable=False),
        sa.Column("question_key", sa.String(16), nullable=False),
        sa.Column("values", sa.JSON(), nullable=False),
        sa.Column("code_version", sa.String(16), nullable=False),
        sa.Column("data_version", sa.String(64), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_number_history_lookup", "number_history", ["workspace_id", "view", "question_key", "recorded_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_number_history_lookup", table_name="number_history")
    op.drop_table("number_history")
