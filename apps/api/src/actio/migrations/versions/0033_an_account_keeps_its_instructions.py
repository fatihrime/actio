"""An account keeps its instructions.

`users` gains `instructions`: what the account's owner wrote for every answer in its
conversations to go by, which each turn of the page tells its model (ADR 0098). A check
constraint keeps it from ever being the empty text: an account without instructions has
null, and nothing else says so. Alembic doesn't compare check constraints, so this one is
written here by hand, as 0015's is.

The accounts there are have none: the column is null on each, and Postgres adds such a
column without writing the table anew. Going back drops it, and with it every account's
instructions, which nothing else keeps.

Revision: 0033
Follows: 0032
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEVER_EMPTY = "instructions <> ''"


def upgrade() -> None:
    op.add_column("users", sa.Column("instructions", sa.String(), nullable=True))
    op.create_check_constraint(op.f("ck_users_instructions_are_never_empty"), "users", NEVER_EMPTY)


def downgrade() -> None:
    op.drop_constraint(op.f("ck_users_instructions_are_never_empty"), "users", type_="check")
    op.drop_column("users", "instructions")
