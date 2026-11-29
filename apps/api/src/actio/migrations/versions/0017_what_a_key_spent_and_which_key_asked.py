"""What a key spent, and which key asked.

- `api_keys` gains `spent_credits` and `spent_requests`: what the requests asked with
  the key have cost, in credits, and how many of them are in the usage ledger, added up
  as each request's row is written, in the same transaction (ADR 0041). The keys there
  are get 0 of each, by the columns' defaults: a key made before this migration counts
  from now on.
- `usage_ledger` gains `key_id`: the API key that asked, for a request of the developer
  gateway's, by its id alone. Not a foreign key, as `user_id` isn't one: revoking a key
  deletes its row, and the ledger's rows stay. The rows there are name no key, and
  nothing fills them in: the ledger refuses a changed row (0007). Adding a column is
  no UPDATE, which its trigger would refuse.

Going back drops the three columns, and with them which key asked each request, and
what every key has spent.

Revision: 0017
Follows: 0016
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "api_keys",
        sa.Column("spent_credits", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "api_keys",
        sa.Column("spent_requests", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column("usage_ledger", sa.Column("key_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    op.drop_column("usage_ledger", "key_id")
    op.drop_column("api_keys", "spent_requests")
    op.drop_column("api_keys", "spent_credits")
