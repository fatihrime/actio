"""A chat says when a person was asked for.

`channel_chats.person_asked_at`: when the chat first asked for a person in the
assistant's place, as Actio's rules recognise a request (ADR 0082), and null until it
does. Nothing reads it yet: the inbox, where a person takes a chat over, will. Nothing
else changes: no other column, no index.

The chats there are have asked for nobody: the column is null on each. Going back drops
it, and with it when each chat asked.

Revision: 0028
Follows: 0027
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "channel_chats",
        sa.Column("person_asked_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("channel_chats", "person_asked_at")
