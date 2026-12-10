"""A document is read, and cut into passages.

`passages`: a part of a document's text, as its reading cut it (ADR 0056), numbered by
`position` from 0 in the document's order, the first page it is on for a PDF, from 1,
the headings above it, and its text, never empty. Check constraints hold the three
bounds. Deleting a document deletes its passages.

`documents` gains its `state`, `waiting`, `ready` or `failed`, why it `failed`, set
exactly when it did, of six reasons, and how many times a reading of it began, `tries`,
0 at first and never below. Alembic compares no check constraint: these are written here
as the models declare them, and tests hold them to the code's words.

The documents there are, kept before anything read them, are `waiting`, and this
migration defers the job that reads each, oldest first: by SQL of its own, through
Procrastinate 3.11.0's own function, `procrastinate_defer_jobs_v1`, as migration 0009
built the queue, and never through `actio.core.jobs`, whose code may change with a later
version of the queue while this migration always runs on that one. The queue's name and
the job's arguments are those `jobs.defer` writes for the same job.

Going back deletes the jobs of that name that haven't run, then drops the columns, with
their checks, and the table, with every passage.

Revision: 0021
Follows: 0020
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

READ = "read-document"
"""The job that reads a document, as `actio.knowledge.documents.READ` named it when this
was written: written out, so that this migration defers the same job whatever the code
says later."""

CHECKS = {
    "state_is_known": "state IN ('waiting', 'ready', 'failed')",
    "failed_for_is_known": (
        "failed_for IN ('locked', 'unreadable', 'no_text', 'too_long', 'too_slow', 'error')"
    ),
    "failed_for_a_reason": "(state = 'failed') = (failed_for IS NOT NULL)",
    "tries_from_0": "tries >= 0",
}
"""The checks `documents` gains, by their names."""

DEFER_EVERY_DOCUMENT = """
    SELECT procrastinate_defer_jobs_v1(ARRAY(
        SELECT ROW(
            'default', CAST(:name AS varchar), 0, NULL, NULL,
            jsonb_build_object('document_id', id::text), NULL
        )::procrastinate_job_to_defer_v1
        FROM documents
        ORDER BY uploaded_at, id
    ))
"""
"""One job for each document, named `:name`, in the queue `default`, at priority 0, with
no lock and no time: as `jobs.defer` writes one, the document's id its one argument, as
text."""


def upgrade() -> None:
    op.create_table(
        "passages",
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("heading", sa.String(), nullable=True),
        sa.Column("text", sa.String(), nullable=False),
        sa.CheckConstraint("position >= 0", name=op.f("ck_passages_position_from_0")),
        sa.CheckConstraint("page >= 1", name=op.f("ck_passages_page_from_1")),
        sa.CheckConstraint("text <> ''", name=op.f("ck_passages_has_text")),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_passages_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("document_id", "position", name=op.f("pk_passages")),
    )
    op.add_column(
        "documents", sa.Column("state", sa.String(), nullable=False, server_default="waiting")
    )
    op.alter_column("documents", "state", server_default=None)
    op.add_column("documents", sa.Column("failed_for", sa.String(), nullable=True))
    op.add_column(
        "documents",
        sa.Column("tries", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    for name, check in CHECKS.items():
        op.create_check_constraint(op.f(f"ck_documents_{name}"), "documents", check)
    op.execute(sa.text(DEFER_EVERY_DOCUMENT).bindparams(name=READ))


def downgrade() -> None:
    op.execute(
        sa.text(
            "DELETE FROM procrastinate_jobs WHERE task_name = :name AND status = 'todo'"
        ).bindparams(name=READ)
    )
    for name in reversed(CHECKS):
        op.drop_constraint(op.f(f"ck_documents_{name}"), "documents", type_="check")
    op.drop_column("documents", "tries")
    op.drop_column("documents", "failed_for")
    op.drop_column("documents", "state")
    op.drop_table("passages")
