"""A turn says the passages its model was shown.

`turns` gains `passages`: where each passage of a document the turn's model was shown
came from, in the order shown, as a JSON list (ADR 0059): the number it was shown
under, its document's id, name and kind, its position, its page and its heading, never
its text. It is written when the turn begins, and only for a turn shown passages, and
no ending touches it. A record of what was shown: no key points at a document from it,
and a document deleted leaves it as it is.

The turns that exist get none: nothing had kept what they were shown. Going back drops
the column, and keeps the turns.

Revision: 0024
Follows: 0023
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "turns",
        sa.Column(
            "passages", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
    )


def downgrade() -> None:
    op.drop_column("turns", "passages")
