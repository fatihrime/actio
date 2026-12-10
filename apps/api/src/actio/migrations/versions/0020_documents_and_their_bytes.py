"""Documents, and their bytes.

`documents`: a file an account uploaded, to be answered from (ADR 0055). Its name, its
kind, told by its bytes and held to `pdf`, `docx` and `text` by a check constraint, how
many bytes it has, more than none by another, and when it was uploaded. An index finds
an account's documents, newest first. Deleting an account deletes its documents.

`document_contents`: a document's bytes, exactly as they came, as `bytea`, which
Postgres keeps as it makes such a column: compressed where that saves room, and apart
from the row when it is long. A table of its own, so that reading or listing documents
never carries a file. Deleting a document deletes its bytes.

Going back drops both tables, and with them every document: none is kept anywhere else.

Revision: 0020
Follows: 0019
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("byte_count", sa.Integer(), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('pdf', 'docx', 'text')", name=op.f("ck_documents_kind_is_known")
        ),
        sa.CheckConstraint("byte_count > 0", name=op.f("ck_documents_has_bytes")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_documents_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_documents")),
    )
    op.create_index(
        op.f("ix_documents_user_id_uploaded_at_id"),
        "documents",
        ["user_id", "uploaded_at", "id"],
        unique=False,
    )
    op.create_table(
        "document_contents",
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_document_contents_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("document_id", name=op.f("pk_document_contents")),
    )


def downgrade() -> None:
    op.drop_table("document_contents")
    op.drop_index(op.f("ix_documents_user_id_uploaded_at_id"), table_name="documents")
    op.drop_table("documents")
