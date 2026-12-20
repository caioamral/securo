"""card recurring merges: a kind, so subscriptions can be counted together too

Revision ID: 194
Revises: 193
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "194"
down_revision: Union[str, None] = "193"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "card_recurring_merges",
        sa.Column("kind", sa.String(16), nullable=False, server_default="habit"),
    )
    op.drop_constraint("uq_card_recurring_merges_brand", "card_recurring_merges", type_="unique")
    op.create_unique_constraint(
        "uq_card_recurring_merges_kind_brand", "card_recurring_merges", ["workspace_id", "kind", "brand"]
    )


def downgrade() -> None:
    op.execute("DELETE FROM card_recurring_merges WHERE kind <> 'habit'")
    op.drop_constraint("uq_card_recurring_merges_kind_brand", "card_recurring_merges", type_="unique")
    op.create_unique_constraint(
        "uq_card_recurring_merges_brand", "card_recurring_merges", ["workspace_id", "brand"]
    )
    op.drop_column("card_recurring_merges", "kind")
