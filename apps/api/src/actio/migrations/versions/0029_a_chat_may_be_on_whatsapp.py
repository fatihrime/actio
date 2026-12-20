"""A chat may be on WhatsApp.

The check `channel_is_known` of `channel_chats` names `whatsapp` beside `telegram`: a
chat with the installation's WhatsApp number, whose messages Meta delivers to the
webhook (ADR 0083), is a chat as a Telegram one is, on the same tables. Nothing else
changes: no column, no index.

The chats there are are all Telegram's, which the new check takes as the old one did.
Going back puts the old check back, which fails while a WhatsApp chat is in the table:
delete those chats first, `DELETE FROM channel_chats WHERE channel = 'whatsapp'`, with
their messages by the cascade, and the guests' sweep takes their guests in time.

Revision: 0029
Follows: 0028
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECK = "ck_channel_chats_channel_is_known"


def upgrade() -> None:
    op.drop_constraint(op.f(CHECK), "channel_chats", type_="check")
    op.create_check_constraint(op.f(CHECK), "channel_chats", "channel IN ('telegram', 'whatsapp')")


def downgrade() -> None:
    op.drop_constraint(op.f(CHECK), "channel_chats", type_="check")
    op.create_check_constraint(op.f(CHECK), "channel_chats", "channel IN ('telegram')")
