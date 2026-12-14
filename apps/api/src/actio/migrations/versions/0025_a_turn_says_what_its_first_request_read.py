"""A turn says what its first request read.

`turns` gains `first_input_tokens`: what a turn's first request read, by its model's
server's count, for a turn that asked its model again after a call of a tool, whose
other counts are its last request's (ADR 0068, revision of 2026-12-14). What the
conversation takes of the model's window after such a turn is reckoned from it: the last
request read the calls and what they gave, which don't go back with the next question.
It is written with the turn's outcome, for a completed turn whose first request's count
can be right. A turn of one request has none, and neither has one that was given up on:
its process said nothing of it.

The turns that exist get none: nothing had kept the count. Their figure stays the one of
their last request. Going back drops the column, and keeps the turns.

Revision: 0025
Follows: 0024
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("turns", sa.Column("first_input_tokens", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("turns", "first_input_tokens")
