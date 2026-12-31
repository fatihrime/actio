"""An answer keeps its feedback.

`feedback`: what was said of an answer, that it was good or bad (ADR 0100), one row an
answer, by the answer, named with its conversation, which a foreign key of both columns
holds to a message of that conversation, the rating, which a check holds to the two words,
and when it was last given. Its primary key is the answer, which serves the read of a
branch and the cascade: no index beside it. Deleting a message, and so a conversation,
deletes its feedback. No account is named: the conversation says whose it is.

Nothing was said of any answer before: the table starts empty, and no other is written.
Going back drops it, and with it everything that was said, which nothing else keeps.

Revision: 0035
Follows: 0034
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "feedback",
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=False),
        sa.Column("rating", sa.String(), nullable=False),
        sa.Column("given_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("rating IN ('good', 'bad')", name=op.f("ck_feedback_rating_is_known")),
        sa.ForeignKeyConstraint(
            ["conversation_id", "message_id"],
            ["messages.conversation_id", "messages.id"],
            name=op.f("fk_feedback_conversation_id_message_id_messages"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("message_id", name=op.f("pk_feedback")),
    )


def downgrade() -> None:
    op.drop_table("feedback")
