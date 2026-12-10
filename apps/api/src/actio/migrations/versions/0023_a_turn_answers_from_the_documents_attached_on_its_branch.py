"""A turn answers from the documents attached on its branch.

`attachments`: a document a question brought (ADR 0058), by the question, named with
its conversation, which a foreign key of both columns holds to a message of that
conversation, the document, and where it stands among those the question brought, from
0, which a check holds. Its primary key is the question and the document. An index on
the document finds a document's attachments, and one on the conversation tells whether a
conversation has any. Deleting a message, and so a conversation, or a document, deletes
its attachments.

Nothing was attached before: the table starts empty. Going back drops it, and with it
every attachment; the documents and the conversations stay.

Revision: 0023
Follows: 0022
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "attachments",
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.CheckConstraint("position >= 0", name=op.f("ck_attachments_position_from_0")),
        sa.ForeignKeyConstraint(
            ["conversation_id", "message_id"],
            ["messages.conversation_id", "messages.id"],
            name=op.f("fk_attachments_conversation_id_message_id_messages"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_attachments_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("message_id", "document_id", name=op.f("pk_attachments")),
    )
    op.create_index(
        op.f("ix_attachments_conversation_id"), "attachments", ["conversation_id"], unique=False
    )
    op.create_index(
        op.f("ix_attachments_document_id"), "attachments", ["document_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_attachments_document_id"), table_name="attachments")
    op.drop_index(op.f("ix_attachments_conversation_id"), table_name="attachments")
    op.drop_table("attachments")
