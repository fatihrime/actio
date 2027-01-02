"""A turn says why its model didn't answer.

`turns` gains `passed_over`: why the model a turn asked didn't write its answer, where
another one, asked in its place, did (ADR 0028). It is a short code: what kept the model
from being asked first, `unreachable`, `missing`, `room`, `limit` or `failing`, or, where
it was asked and failed before its first word, the code of that failure, as `error` has
them for a failed turn. It is written with the turn's outcome, beside `answered_by`, and
is there exactly when that names another model than `model`. The database holds no list of
the codes, as it holds none of `error`'s.

The turns that exist get none: why another model answered them, only the log said.

Revision: 0036
Follows: 0035
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("turns", sa.Column("passed_over", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("turns", "passed_over")
