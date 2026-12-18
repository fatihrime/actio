"""A document of no account is the installation's.

`documents.user_id` may be null: a document of no account is one of the installation's
knowledge base, which `actio knowledge` loads and a channel's chats are answered from
(ADR 0080). Nothing else changes: no table, no column, no index, since the index on
`user_id`, `uploaded_at` and `id` holds the nulls too, and finds them; an account's
document is kept as before, and goes with its account.

The documents there are keep their accounts. Going back deletes the installation's
documents, with their bytes and passages, which no account could hold, and makes the
column required again.

Revision: 0027
Follows: 0026
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("documents", "user_id", existing_type=sa.Uuid(), nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM documents WHERE user_id IS NULL")
    op.alter_column("documents", "user_id", existing_type=sa.Uuid(), nullable=False)
