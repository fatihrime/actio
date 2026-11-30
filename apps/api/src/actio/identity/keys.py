"""API keys: making one, an account's keys and its revoked ones, revoking one,
recognizing one, and what one has spent.

A key is `act_`, eight characters, `_`, and 43 more, 56 in all: digits and ASCII
letters, drawn with `secrets`. The 43 are a little over 256 bits. With no other sign in
it, a double-click selects the whole key. It is shown once, when it is made, and the
database keeps only its SHA-256, by which it is found: as a session's token, a fast hash
is enough, since a random key leaves nothing to guess faster (ADR 0033). Its first
twelve characters, `act_` and the eight, are its prefix, which a list shows so that
whoever holds the key can tell which row it is: no secret, and not unique.

Revoking a key keeps its row, dated and without its hash (ADR 0042): a key is found by
its hash alone, so from the next request that reads it a revoked key is answered as a
key that never was, and nothing at a use asks whether a key is revoked. The row goes on
saying what the key spent, and the account's list says it apart from the keys that
count. Nothing here deletes a row. How many keys an account may have is its plan's to
say, which the caller asks: nothing here reads the plans. The keys that count against it
are those not revoked.

A key's row says what the requests asked with it have cost, and how many there were:
the sums of its rows of the usage ledger, each added in the transaction that writes the
row (`spent`, ADR 0041).

Like `sessions`, these functions change rows but never commit, and take the time as
`now`.
"""

import hashlib
import re
import secrets
import string
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select, union_all, update
from sqlalchemy.ext.asyncio import AsyncSession

from actio.identity.models import ApiKey, User

BEGINS = "act_"
"""What every key begins with, so that it can be told for one of Actio's."""

ALPHABET = string.ascii_letters + string.digits
"""What a key's two runs are drawn from: 62 characters."""

NAMED_BY = 8
"""How many characters follow `act_` and, with it, make the key's prefix."""

SECRET = 43
"""How many characters make the rest, after the second `_`."""

PREFIX_LENGTH = len(BEGINS) + NAMED_BY
"""The key's first twelve characters: what a list shows of it."""

_FORM = re.compile(f"{BEGINS}[0-9A-Za-z]{{{NAMED_BY}}}_[0-9A-Za-z]{{{SECRET}}}")

USED_RESOLUTION = timedelta(minutes=1)
"""A key's row is written at most this often, so that using a key isn't a write each
time: as a session's `last_seen_at` is."""


class TooManyKeysError(Exception):
    """The account has as many keys as it may have, or more."""

    def __init__(self, held: int, at_most: int) -> None:
        super().__init__(f"{held} keys, and {at_most} at most")
        self.held = held
        """How many keys the account has."""
        self.at_most = at_most
        """How many it may have."""


@dataclass(frozen=True, slots=True)
class KeyHolder:
    """Who is asking, as established from an API key: the key, and its account."""

    key_id: uuid.UUID
    name: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None
    """As it is after this use: written at most once every `USED_RESOLUTION`."""
    spent_credits: int
    """What the key's requests have cost, in credits, as its row said when it was read
    with this use: what this request costs comes after."""
    spent_requests: int
    """How many of the key's requests are in the usage ledger, as its row said then."""
    user_id: uuid.UUID
    email: str
    """The account's address. An account has one: a guest has none, and holds no key."""
    own_plan: str | None
    """The plan the account is on of its own, by its name in the plans file, or `None`
    for the one the file names for its kind: read with the key, from the account's row,
    so a change holds from its next request."""


def hash_key(text: str) -> bytes:
    return hashlib.sha256(text.encode()).digest()


def has_a_keys_form(text: str) -> bool:
    """Whether `text` has a key's form. One that hasn't is no key, without asking the
    database."""
    return _FORM.fullmatch(text) is not None


async def make(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    name: str,
    at_most: int,
    key_id: uuid.UUID,
    now: datetime,
) -> tuple[str, ApiKey]:
    """Make a key called `name` for the account `user_id`, which may have `at_most`
    keys. Returns the key, shown this once, and its row. Raises `TooManyKeysError` when
    the account has `at_most` keys already, or more: its keys that aren't revoked, since
    a revoked key counts for nothing.

    The account's row is held until the transaction ends, before its keys are counted:
    two keys made at once are counted one after the other, and the second sees the
    first."""
    await db.execute(select(User.id).where(User.id == user_id).with_for_update())
    held = await db.scalar(
        select(func.count())
        .select_from(ApiKey)
        .where(ApiKey.user_id == user_id, ApiKey.revoked_at.is_(None))
    )
    if (held or 0) >= at_most:
        raise TooManyKeysError(held or 0, at_most)
    text = f"{BEGINS}{_drawn(NAMED_BY)}_{_drawn(SECRET)}"
    key = ApiKey(
        id=key_id,
        user_id=user_id,
        name=name,
        prefix=text[:PREFIX_LENGTH],
        key_hash=hash_key(text),
        created_at=now,
        last_used_at=None,
    )
    db.add(key)
    await db.flush()
    return text, key


@dataclass(frozen=True, slots=True)
class Listed:
    """An account's keys, as one statement read them, at one moment."""

    not_revoked: list[ApiKey]
    """Its keys that aren't revoked, oldest first: those that count against what its
    plan allows."""
    revoked: list[ApiKey]
    """Its revoked keys, the one revoked last first, as many as were asked for at the
    most."""
    more_revoked: bool
    """Whether it has revoked more keys than `revoked` holds."""


async def listed(db: AsyncSession, user_id: uuid.UUID, *, revoked_at_most: int) -> Listed:
    """The account's keys: those that aren't revoked, oldest first, and apart from them
    its revoked ones, the one revoked last first, `revoked_at_most` of them, and whether
    it has revoked more. Two made at one moment are in the order of their ids, the
    smaller first, and two revoked at one moment the larger first, so that every read
    has them in the same order.

    One statement, the union of the two parts, so that both are of one moment: read in
    two, a key revoked between them was read again by the second, which the session
    answered with the object it held from the first, as it was (ADR 0042). It carries
    `populate_existing`, so that each row is as the database has it whatever the session
    held from an earlier read, and a key is in one part by its row's `revoked_at`, never
    in both and never in neither. The revoked part asks for one row more than it lists:
    never a count of them, which would grow with every key the account ever revoked."""
    not_revoked = select(ApiKey).where(ApiKey.user_id == user_id, ApiKey.revoked_at.is_(None))
    revoked = (
        select(ApiKey)
        .where(ApiKey.user_id == user_id, ApiKey.revoked_at.is_not(None))
        .order_by(ApiKey.revoked_at.desc(), ApiKey.id.desc())
        .limit(revoked_at_most + 1)
    )
    both = (
        select(ApiKey)
        .from_statement(union_all(not_revoked, revoked))
        .execution_options(populate_existing=True)
    )
    return in_order((await db.scalars(both)).all(), revoked_at_most=revoked_at_most)


def in_order(rows: Iterable[ApiKey], *, revoked_at_most: int) -> Listed:
    """An account's keys as `listed` gives them, from the rows its statement read, in
    whichever order they came: no order is promised for a union's rows. Each part is put
    in its own here, by the rows alone: those not revoked by when they were made, the
    smaller id first of two made at one moment, and the revoked by the columns the
    statement cut them by, the one revoked last first, and the larger id first of two
    revoked at one moment; then `revoked_at_most` of these, and whether there were
    more."""
    kept = list(rows)
    gone = sorted(
        (row for row in kept if row.revoked_at is not None),
        key=lambda row: (row.revoked_at, row.id),
        reverse=True,
    )
    return Listed(
        not_revoked=sorted(
            (row for row in kept if row.revoked_at is None),
            key=lambda row: (row.created_at, row.id),
        ),
        revoked=gone[:revoked_at_most],
        more_revoked=len(gone) > revoked_at_most,
    )


async def revoke(db: AsyncSession, *, key_id: uuid.UUID, user_id: uuid.UUID, now: datetime) -> bool:
    """Revoke the account's key `key_id` at `now`: its row is kept, dated, and its hash
    emptied, so that from the next request that reads it the key is found by nobody.
    Whether the account had such a key, not revoked yet: another account's is left
    alone, as one that isn't there, and a key revoked already keeps the time it was
    revoked at.

    One statement, by the key's id, the account's id and the key not being revoked yet,
    never a row read and written back. A request that read the key a moment before
    still writes when it was last used, and what it cost, to the row, which is there."""
    revoked = await db.scalar(
        update(ApiKey)
        .where(ApiKey.id == key_id, ApiKey.user_id == user_id, ApiKey.revoked_at.is_(None))
        .values(revoked_at=now, key_hash=None)
        .returning(ApiKey.id)
    )
    return revoked is not None


async def recognize(db: AsyncSession, text: str, *, now: datetime) -> KeyHolder | None:
    """Who holds the key `text`, or `None`: for a text that hasn't a key's form, without
    a query, and for one that no row has. The key is read with its account's row, in
    one statement.

    A key is an account's. No route gives a guest one, and a key that a guest's row was
    given by hand is nobody's here: a guest is the row without an address."""
    if not has_a_keys_form(text):
        return None
    found = (
        await db.execute(
            select(ApiKey, User)
            .join(User, User.id == ApiKey.user_id)
            .where(ApiKey.key_hash == hash_key(text))
        )
    ).one_or_none()
    if found is None:
        return None
    key, user = found
    if user.email is None:
        return None
    if key.last_used_at is None or now - key.last_used_at >= USED_RESOLUTION:
        key.last_used_at = now
        await db.flush()
    return KeyHolder(
        key_id=key.id,
        name=key.name,
        prefix=key.prefix,
        created_at=key.created_at,
        last_used_at=key.last_used_at,
        spent_credits=key.spent_credits,
        spent_requests=key.spent_requests,
        user_id=user.id,
        email=user.email,
        own_plan=user.plan,
    )


async def spent(db: AsyncSession, *, key_id: uuid.UUID, credits: int) -> None:
    """Add what one request asked with the key `key_id` cost, `credits`, to what the key
    has spent, and the request to those counted: in the transaction that writes the
    request's row of the usage ledger, so that the two are committed together or not at
    all. Nothing else adds to them.

    Added in the database, by one statement that adds to the columns themselves, never
    by a row read here and written back: two requests of the key recorded at once each
    add theirs, the second once the first is committed, to what it left. A key revoked
    while its request was under way has its row still, which takes what the request
    cost. An id that no row has, as a key revoked before migration 0018 left, changes
    nothing, and nothing is raised: its request's row of the ledger names it all the
    same."""
    await db.execute(
        update(ApiKey)
        .where(ApiKey.id == key_id)
        .values(
            spent_credits=ApiKey.spent_credits + credits,
            spent_requests=ApiKey.spent_requests + 1,
        )
    )


def _drawn(length: int) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(length))
