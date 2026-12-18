"""A chat on a channel, and the messages it sent.

`channel_chats`: a chat on a channel, today a private chat with the installation's
Telegram bot (ADR 0077), named by its channel, by the installation's account there, the
bot's id, and by its own id there, which a unique key holds to one row; the guest account
it is, whose deletion deletes it; and the conversation its next question goes to, empty
until its first question and after `/new`, and emptied when that conversation is deleted.
A check names the channels there are.

`channel_messages`: each message a chat sent, from when it is taken in until it is
answered: its id, which is its question's message's too; its chat, whose deletion deletes
it; its id on the channel, one in its chat; the order it came in, the database's own
count; its kind, `text` or `unreadable`, which a check holds; its text, which a check
holds empty once it is settled; and when it came and was settled. A partial index finds a
chat's waiting messages in their order.

Nothing was kept of a channel before: both tables start empty. Going back drops them, and
with them every chat and message; the guests they were stay until the guests' sweep.

Revision: 0026
Follows: 0025
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "channel_chats",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(), nullable=False),
        sa.Column("account", sa.String(), nullable=False),
        sa.Column("external_id", sa.String(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "channel IN ('telegram')", name=op.f("ck_channel_chats_channel_is_known")
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_channel_chats_conversation_id_conversations"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_channel_chats_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_channel_chats")),
        sa.UniqueConstraint(
            "channel",
            "account",
            "external_id",
            name=op.f("uq_channel_chats_channel_account_external_id"),
        ),
    )
    op.create_index(
        op.f("ix_channel_chats_conversation_id"),
        "channel_chats",
        ["conversation_id"],
        unique=False,
    )
    op.create_index(op.f("ix_channel_chats_user_id"), "channel_chats", ["user_id"], unique=False)
    op.create_table(
        "channel_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("chat_id", sa.Uuid(), nullable=False),
        sa.Column("external_id", sa.String(), nullable=False),
        sa.Column("arrival", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("text", sa.String(), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "kind IN ('text', 'unreadable')", name=op.f("ck_channel_messages_kind_is_known")
        ),
        sa.CheckConstraint(
            "settled_at IS NULL OR text IS NULL",
            name=op.f("ck_channel_messages_settled_keeps_no_text"),
        ),
        sa.ForeignKeyConstraint(
            ["chat_id"],
            ["channel_chats.id"],
            name=op.f("fk_channel_messages_chat_id_channel_chats"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_channel_messages")),
        sa.UniqueConstraint(
            "chat_id", "external_id", name=op.f("uq_channel_messages_chat_id_external_id")
        ),
    )
    op.create_index(
        op.f("ix_channel_messages_chat_id_arrival"),
        "channel_messages",
        ["chat_id", "arrival"],
        unique=False,
        postgresql_where=sa.text("settled_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_channel_messages_chat_id_arrival"),
        table_name="channel_messages",
        postgresql_where=sa.text("settled_at IS NULL"),
    )
    op.drop_table("channel_messages")
    op.drop_index(op.f("ix_channel_chats_user_id"), table_name="channel_chats")
    op.drop_index(op.f("ix_channel_chats_conversation_id"), table_name="channel_chats")
    op.drop_table("channel_chats")
