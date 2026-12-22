"""group_members.charges_by_card_bill: a person owes what is on the closed card bills

Revision ID: 199
Revises: 198
"""

import sqlalchemy as sa

from alembic import op

revision = "199"
down_revision = "198"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "group_members",
        sa.Column("charges_by_card_bill", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("group_members", "charges_by_card_bill")
