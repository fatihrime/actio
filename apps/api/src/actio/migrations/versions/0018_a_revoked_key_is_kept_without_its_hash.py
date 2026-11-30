"""A revoked key is kept without its hash.

- `api_keys` gains `revoked_at`: when the account revoked the key. Revoking no longer
  deletes the row: it dates it and empties its hash, so that nothing can recognize the
  key, and the row goes on saying what the key spent (ADR 0042). Every key there is
  gets none: a key revoked before this migration left no row.
- `api_keys.key_hash` may be empty, for a revoked key alone. A check constraint holds
  the two together: a row has its hash and no `revoked_at`, or `revoked_at` and no hash.
  Alembic doesn't compare check constraints, so this one is written here by hand, as
  0015's is. The unique constraint on the hash holds no two empty ones against each
  other, so an account may have revoked any number of keys.

Going back deletes every revoked key's row first, which is what revoking was before,
and with it what each had spent; then the check is dropped, the hash required again and
the column dropped.

Revision: 0018
Follows: 0017
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

HASH_UNTIL_REVOKED = "(revoked_at IS NULL) = (key_hash IS NOT NULL)"


def upgrade() -> None:
    op.add_column("api_keys", sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True))
    op.alter_column("api_keys", "key_hash", existing_type=sa.LargeBinary(length=32), nullable=True)
    op.create_check_constraint(
        op.f("ck_api_keys_hash_until_revoked"), "api_keys", HASH_UNTIL_REVOKED
    )


def downgrade() -> None:
    op.execute("DELETE FROM api_keys WHERE revoked_at IS NOT NULL")
    op.drop_constraint(op.f("ck_api_keys_hash_until_revoked"), "api_keys", type_="check")
    op.alter_column("api_keys", "key_hash", existing_type=sa.LargeBinary(length=32), nullable=False)
    op.drop_column("api_keys", "revoked_at")
