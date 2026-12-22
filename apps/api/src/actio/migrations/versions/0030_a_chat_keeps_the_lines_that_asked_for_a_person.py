"""A chat keeps the lines that asked for a person.

`channel_lines`: what a chat wrote that is no message of its conversations, kept for
whoever reads the chat in the inbox (ADR 0086), today each message that asked for a person
in the assistant's place: its id, the message's own, so that one kept twice is one row;
its chat, whose deletion deletes it; its text, whole; and when it was taken in. An index
finds a chat's lines by when they were written.

Nothing was kept of a request before but when its chat first asked: the table starts
empty, and a chat that asked before has no line. Going back drops it, and with it what
each request said; the chats stay, and when each first asked.

Revision: 0030
Follows: 0029
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "channel_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("chat_id", sa.Uuid(), nullable=False),
        sa.Column("text", sa.String(), nullable=False),
        sa.Column("written_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["chat_id"],
            ["channel_chats.id"],
            name=op.f("fk_channel_lines_chat_id_channel_chats"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_channel_lines")),
    )
    op.create_index(
        op.f("ix_channel_lines_chat_id_written_at"),
        "channel_lines",
        ["chat_id", "written_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_channel_lines_chat_id_written_at"), table_name="channel_lines")
    op.drop_table("channel_lines")
