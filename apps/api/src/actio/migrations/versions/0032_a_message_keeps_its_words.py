"""A message keeps its words.

`messages` gains `words`, a generated column Postgres writes, never null: the words of
the message's `text` parts, without their positions, which the search of an account's
conversations reads (ADR 0097). No index on it. It is written out here as plain SQL, and
nothing of the application's is imported: its expression may change later, and this
migration builds this one. Alembic compares no generated expression: a test holds the
database's to the code's.

The messages there are get their words here: Postgres writes the whole table anew, and
holds it meanwhile, so that nothing reads or writes a message until it is done. On the
development machine that took 19 s for 121,000 messages.

Going back drops the column, and loses nothing but the words, which are made again from
the messages by going forward.

Revision: 0032
Follows: 0031
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORDS = (
    "strip(jsonb_to_tsvector('simple', translate(jsonb_path_query_array(parts,"
    """ '$[*] ? (@.type == "text").text')::text, 'İIı-_/@<&.+~', 'iii         ')"""
    """::jsonb, '["string"]'))"""
)
"""A message's words, as `actio.chat.models.WORDS` said them when this was written."""


def upgrade() -> None:
    op.execute(
        f"ALTER TABLE messages ADD COLUMN words tsvector NOT NULL"
        f" GENERATED ALWAYS AS ({WORDS}) STORED"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE messages DROP COLUMN words")
