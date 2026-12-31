"""An account keeps its style.

`users` gains `style`: the ready-made way of answering the account's owner chose, by its
name, which each turn of the page tells its model (ADR 0099). A check constraint keeps it
from ever being the empty text: an account without a style has null, and nothing else says
so. Alembic doesn't compare check constraints, so this one is written here by hand, as
0033's is. No constraint lists the names: which styles there are is the code's to say, and
a name it no longer knows is read as none, so that taking one out needs no migration.

The accounts there are have none: the column is null on each, and Postgres adds such a
column without writing the table anew. Going back drops it, and with it every account's
style, which nothing else keeps.

Revision: 0034
Follows: 0033
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEVER_EMPTY = "style <> ''"


def upgrade() -> None:
    op.add_column("users", sa.Column("style", sa.String(), nullable=True))
    op.create_check_constraint(op.f("ck_users_style_is_never_empty"), "users", NEVER_EMPTY)


def downgrade() -> None:
    op.drop_constraint(op.f("ck_users_style_is_never_empty"), "users", type_="check")
    op.drop_column("users", "style")
