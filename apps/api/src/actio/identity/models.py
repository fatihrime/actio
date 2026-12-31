"""The tables behind accounts, sessions and API keys."""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, LargeBinary, text
from sqlalchemy.orm import Mapped, mapped_column

from actio.core.database import Base


class User(Base):
    """An account: a guest, or a lasting one with an email address and a password.

    A guest is an account nobody can log in to again. It lasts as long as the one
    session it was created with, unless its owner signs up: then the same row becomes a
    lasting account, and keeps everything it owns.
    """

    __tablename__ = "users"
    __table_args__ = (
        # A row is wholly one kind or the other, whatever code writes it.
        CheckConstraint(
            "(is_guest AND email IS NULL AND password_hash IS NULL AND expires_at IS NOT NULL)"
            " OR (NOT is_guest AND email IS NOT NULL AND password_hash IS NOT NULL"
            " AND expires_at IS NULL)",
            name="guest_or_account",
        ),
        # Only a lasting account is put on a plan of its own: a guest has the guests'.
        CheckConstraint("plan IS NULL OR NOT is_guest", name="only_an_account_has_a_plan"),
        # An account without instructions has none, written in one way alone.
        CheckConstraint("instructions <> ''", name="instructions_are_never_empty"),
        # So has one without a style. Which styles there are is the code's to say.
        CheckConstraint("style <> ''", name="style_is_never_empty"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    is_guest: Mapped[bool]
    created_at: Mapped[datetime]
    expires_at: Mapped[datetime | None] = mapped_column(index=True)
    """For a guest: when the account, and everything it owns, may be deleted. Indexed
    for the sweep that deletes them, oldest first."""
    email: Mapped[str | None] = mapped_column(unique=True)
    """In lower case, so that one address is one account however it was typed."""
    password_hash: Mapped[str | None]
    """An Argon2id hash, which names its own parameters and salt."""
    plan: Mapped[str | None]
    """The plan the account is on of its own, by its name in the plans file. Empty: the
    plan the file names for accounts. Whether the file has it is the plans' to say
    (`actio.usage.plans`), when a request is counted: nothing here reads the file."""
    instructions: Mapped[str | None] = mapped_column(deferred=True)
    """What its owner wrote for every answer in its conversations to go by, told to the
    model of each turn of the page (ADR 0098), a guest's too. Null: none, and never the
    empty text. Kept and read through `accounts.keep_instructions` and
    `accounts.instructions_of` alone, never through a loaded row: a session's read takes
    the whole row at every request, and this isn't loaded with it."""
    style: Mapped[str | None] = mapped_column(deferred=True)
    """The ready-made way of answering its owner chose (ADR 0099), by its name in
    `accounts.STYLES`, a guest's too. Null: none, and never the empty text. The database
    holds no list of the names: one the code no longer knows is read as none. Kept, read
    and left out of a loaded row as the instructions are, by the same two functions."""


class BrowserSession(Base):
    """One browser, logged in as one account, until it expires or is ended."""

    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[bytes] = mapped_column(LargeBinary(32), unique=True)
    """SHA-256 of the session token. The token itself is only in the browser's cookie,
    so a copy of this table can't be used to log in."""
    created_at: Mapped[datetime]
    last_seen_at: Mapped[datetime]
    expires_at: Mapped[datetime] = mapped_column(index=True)


class ApiKey(Base):
    """A key that an account made, by which a request says it is that account, until
    the account revokes it. Revoking keeps the row, dated and without its hash
    (ADR 0042): nothing can recognize the key by it any more, and the row goes on saying
    what the key spent. The row goes with its account alone."""

    __tablename__ = "api_keys"
    __table_args__ = (
        # A row is a key that can be recognized, or a revoked one that can't, whatever
        # code writes it.
        CheckConstraint("(revoked_at IS NULL) = (key_hash IS NOT NULL)", name="hash_until_revoked"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str]
    """What its account calls it. Two keys may have the same name."""
    prefix: Mapped[str]
    """The key's first twelve characters, `act_` and eight more: what a list shows, so
    that whoever holds the key can tell which row it is. No secret, and not unique."""
    key_hash: Mapped[bytes | None] = mapped_column(LargeBinary(32), unique=True)
    """SHA-256 of the whole key. The key itself was shown once, when it was made, so a
    copy of this table can't be used as anyone. Emptied when the key is revoked: a key
    is found by its hash alone, so a revoked one is never found, and nothing is kept
    that it could be recognized by."""
    created_at: Mapped[datetime]
    last_used_at: Mapped[datetime | None]
    """When a request last carried it, written at most once a minute, so that using a
    key isn't a write each time. Empty until a request has."""
    spent_credits: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    """What the requests asked with the key have cost, in credits: the credits of the
    rows of the usage ledger that name it, added up as each is written, in the same
    transaction (`keys.spent`). A key made before migration 0017 counts from then on."""
    spent_requests: Mapped[int] = mapped_column(server_default=text("0"))
    """How many requests asked with the key are in the usage ledger: those its model
    answered for nothing among them, and those that failed in one of the three ways that
    are counted all the same (`actio.chat.relay`); none that was refused, or whose model
    failed in another way, which cost nothing and have no row."""
    revoked_at: Mapped[datetime | None]
    """When the account revoked the key, which has had no hash since. Empty until then. A
    key revoked before migration 0018 left no row."""
