"""A chat is taken over, and a line says who wrote it.

`channel_chats` gains two columns, for a person of the installation who takes a chat over
and answers in it (ADR 0087):

- `taken_at`: when the chat was taken over, and null while nobody has it.
- `taken_by`: the account that took it over. Null once that account is deleted, and the
  chat stays taken. A check allows it only where `taken_at` is set.

`channel_lines` gains two:

- `by`: who wrote the line, `person`, who writes to the installation, or `staff`, one of
  its own people. A check allows these two alone.
- `written_by`: of a line of the staff's, the account that wrote it. Null once that
  account is deleted. A check allows it on no other line.

An index on each of the two keys that point at `users`, of the rows that have one alone,
finds an account that is deleted: the guests' sweep deletes many at once.

The chats there are were taken over by nobody, and each line there is was the person's:
the default that fills `by` for them is dropped again, since the code always says who.
Going back drops the four columns, and with them who has a chat, which the bot then
answers again; and the staff's lines are deleted, since a line that doesn't say who wrote
it is read as the person's.

Revision: 0031
Follows: 0030
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("channel_chats", sa.Column("taken_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("channel_chats", sa.Column("taken_by", sa.Uuid(), nullable=True))
    op.create_check_constraint(
        op.f("ck_channel_chats_taken_by_when_taken"),
        "channel_chats",
        "taken_by IS NULL OR taken_at IS NOT NULL",
    )
    op.create_foreign_key(
        op.f("fk_channel_chats_taken_by_users"),
        "channel_chats",
        "users",
        ["taken_by"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_channel_chats_taken_by"),
        "channel_chats",
        ["taken_by"],
        unique=False,
        postgresql_where=sa.text("taken_by IS NOT NULL"),
    )
    op.add_column(
        "channel_lines", sa.Column("by", sa.String(), nullable=False, server_default="person")
    )
    op.alter_column("channel_lines", "by", server_default=None)
    op.add_column("channel_lines", sa.Column("written_by", sa.Uuid(), nullable=True))
    op.create_check_constraint(
        op.f("ck_channel_lines_by_is_known"), "channel_lines", "by IN ('person', 'staff')"
    )
    op.create_check_constraint(
        op.f("ck_channel_lines_written_by_of_the_staff"),
        "channel_lines",
        "written_by IS NULL OR by = 'staff'",
    )
    op.create_foreign_key(
        op.f("fk_channel_lines_written_by_users"),
        "channel_lines",
        "users",
        ["written_by"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_channel_lines_written_by"),
        "channel_lines",
        ["written_by"],
        unique=False,
        postgresql_where=sa.text("written_by IS NOT NULL"),
    )


def downgrade() -> None:
    op.execute("DELETE FROM channel_lines WHERE by = 'staff'")
    op.drop_index(op.f("ix_channel_lines_written_by"), table_name="channel_lines")
    op.drop_constraint(
        op.f("fk_channel_lines_written_by_users"), "channel_lines", type_="foreignkey"
    )
    op.drop_constraint(
        op.f("ck_channel_lines_written_by_of_the_staff"), "channel_lines", type_="check"
    )
    op.drop_constraint(op.f("ck_channel_lines_by_is_known"), "channel_lines", type_="check")
    op.drop_column("channel_lines", "written_by")
    op.drop_column("channel_lines", "by")
    op.drop_index(op.f("ix_channel_chats_taken_by"), table_name="channel_chats")
    op.drop_constraint(op.f("fk_channel_chats_taken_by_users"), "channel_chats", type_="foreignkey")
    op.drop_constraint(op.f("ck_channel_chats_taken_by_when_taken"), "channel_chats", type_="check")
    op.drop_column("channel_chats", "taken_by")
    op.drop_column("channel_chats", "taken_at")
