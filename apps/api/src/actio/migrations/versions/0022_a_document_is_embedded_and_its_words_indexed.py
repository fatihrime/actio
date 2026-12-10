"""A document's passages are embedded, and their words indexed.

pgvector's extension, `vector`, created unless it is there: it is not trusted, so
creating it takes a superuser, which the stack's role and the tests' role are. A role
that is none passes this once a superuser has created it, and can't drop it: so going
back never drops it (ADR 0057).

`passages` gains `embedding`, its vector of 1,024 numbers, null until the passage is
embedded, and no index on it; and `words`, its heading's words and its text's, a
generated column Postgres writes, never null, with a GIN index. Both are written out
here as plain SQL, and nothing of the application's is imported: its type and its
expression may change later, and this migration builds these. Alembic compares no
generated expression: a test holds the database's to the code's.

`documents.state` gains a fourth value, `embedding`: read and cut, its passages being
embedded. Its check is replaced.

The documents there are that are `ready` were read and cut, and have no vectors: they
are made `embedding`, their tries back to 0, and this migration defers the job that
embeds each, oldest first, by SQL of its own, through Procrastinate 3.11.0's own
function, `procrastinate_defer_jobs_v1`, as migration 0021 defers the job that reads a
document, and never through `actio.core.jobs`. The queue's name and the job's arguments
are those `jobs.defer` writes for the same job. `waiting` and `failed` ones are left as
they are.

Going back deletes the jobs of that name that haven't run, makes `embedding` documents
`ready` again, what `ready` meant at 0021, drops the index and the two columns, and puts
the old check back. The extension stays.

Revision: 0022
Follows: 0021
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMBED = "embed-document"
"""The job that embeds a document's passages, as `actio.knowledge.embedding.EMBED` named
it when this was written: written out, so that this migration defers the same job
whatever the code says later."""

STATES = "state IN ('waiting', 'embedding', 'ready', 'failed')"
"""The states a document may have from this migration on."""

STATES_BEFORE = "state IN ('waiting', 'ready', 'failed')"
"""The states a document might have at migration 0021."""

WORDS = "to_tsvector('simple', translate(coalesce(heading, '') || ' ' || text, 'İIı', 'iii'))"
"""A passage's words, as `actio.knowledge.models.WORDS` said them when this was
written."""

DEFER_EVERY_DOCUMENT_EMBEDDING = """
    SELECT procrastinate_defer_jobs_v1(ARRAY(
        SELECT ROW(
            'default', CAST(:name AS varchar), 0, NULL, NULL,
            jsonb_build_object('document_id', id::text), NULL
        )::procrastinate_job_to_defer_v1
        FROM documents
        WHERE state = 'embedding'
        ORDER BY uploaded_at, id
    ))
"""
"""One job for each document that is `embedding`, named `:name`, in the queue `default`,
at priority 0, with no lock and no time: as `jobs.defer` writes one, the document's id
its one argument, as text."""


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("ALTER TABLE passages ADD COLUMN embedding vector(1024)")
    op.execute(
        f"ALTER TABLE passages ADD COLUMN words tsvector NOT NULL"
        f" GENERATED ALWAYS AS ({WORDS}) STORED"
    )
    op.execute("CREATE INDEX ix_passages_words ON passages USING gin (words)")
    op.drop_constraint(op.f("ck_documents_state_is_known"), "documents", type_="check")
    op.create_check_constraint(op.f("ck_documents_state_is_known"), "documents", STATES)
    op.execute("UPDATE documents SET state = 'embedding', tries = 0 WHERE state = 'ready'")
    op.execute(sa.text(DEFER_EVERY_DOCUMENT_EMBEDDING).bindparams(name=EMBED))


def downgrade() -> None:
    op.execute(
        sa.text(
            "DELETE FROM procrastinate_jobs WHERE task_name = :name AND status = 'todo'"
        ).bindparams(name=EMBED)
    )
    op.execute("UPDATE documents SET state = 'ready' WHERE state = 'embedding'")
    op.drop_constraint(op.f("ck_documents_state_is_known"), "documents", type_="check")
    op.create_check_constraint(op.f("ck_documents_state_is_known"), "documents", STATES_BEFORE)
    op.execute("DROP INDEX ix_passages_words")
    op.execute("ALTER TABLE passages DROP COLUMN words")
    op.execute("ALTER TABLE passages DROP COLUMN embedding")
