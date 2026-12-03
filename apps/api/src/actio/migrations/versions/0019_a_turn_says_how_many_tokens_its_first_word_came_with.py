"""A turn says how many tokens its first word came with.

`turns` gains `first_word_tokens`: how many of `output_tokens` the model's server had
counted when the first piece of the answer came, that piece's included, for a server
that counts as it writes. A server that reasons before it sends anything, as the Gemini
API does, has counted its thoughts by then. It is written with the turn's outcome, for a
completed turn whose count is kept, and only when it can be right. A turn whose server
said no count with its first piece has none, and neither has one that was given up on:
its process said nothing of it.

The turns that exist get none: nothing had kept the count.

Revision: 0019
Follows: 0018
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("turns", sa.Column("first_word_tokens", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("turns", "first_word_tokens")
