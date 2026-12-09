"""category fallback: minimum confidence and a "don't know" category (ADR 0083)

Revision ID: 164
Revises: 163
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "164"
down_revision: Union[str, None] = "163"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "category_fallback_settings",
        sa.Column("min_confidence", sa.SmallInteger(), nullable=False, server_default="0"),
    )
    op.add_column(
        "category_fallback_settings",
        sa.Column(
            "unknown_category_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "categories.id",
                ondelete="SET NULL",
                name="category_fallback_settings_unknown_category_id_fkey",
            ),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("category_fallback_settings", "unknown_category_id")
    op.drop_column("category_fallback_settings", "min_confidence")
