"""Lasting accounts: signing up, logging in, whether a password is an account's,
changing the password, and the plan an account is on of its own. And of any account, a
guest's too, its instructions: what its owner wrote for every answer to go by (ADR 0098),
and the style they chose beside them, a ready-made way of answering (ADR 0099).

There is no email sending here, so no "confirm your address" and no "forgot my
password" link: whoever knows the password owns the account.

Like `sessions`, these functions never commit, but to end a read that wrote nothing
before a password is checked (`_held_with_password`), and take the time as `now`.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, get_args

from sqlalchemy import ColumnElement, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from actio.core.ids import new_id
from actio.identity import sessions
from actio.identity.models import User
from actio.identity.passwords import Passwords, TooManyWaitingError
from actio.identity.sessions import Principal

_UNIQUE_VIOLATION = "23505"  # Postgres's code for "this value is already taken"

INSTRUCTIONS_AT_MOST = 2_000
"""The most characters an account's instructions may have, as they are sent. They are part
of the prompt of every turn of the page: by Actio's guess about 500 tokens of English
prose, and 2,000 at the very most, a digit, a sign or an emoji each, in a window of 8,192
on the shipped model. And however JSON spells their characters, a request with so many
fits the 32 KB the proxy lets through on a short path: 2,000 pairs of escaped surrogates
are 24,000 bytes. The database holds no bound: the route's body is the gate
(`actio.api.identity`)."""

Style = Literal["concise", "explanatory", "formal"]
"""A ready-made way of answering that an account may choose, by its name (ADR 0099). What a
turn's model is told for each stands in `actio.chat.context.IN_STYLE`: a new one has its
paragraph there, or a test fails."""

STYLES: tuple[Style, ...] = get_args(Style)
"""Every style's name, in the order `Style` writes them."""


@dataclass(frozen=True, slots=True)
class Instructions:
    """What every answer in an account's conversations is to go by, as it is kept."""

    text: str | None = None
    """What its owner wrote, in their own words: `None` for nothing."""
    style: Style | None = None
    """The style its owner chose: `None` for none."""


class EmailTakenError(Exception):
    """Another account already uses this email address."""


class NotAGuestError(Exception):
    """Signing up is for guests and newcomers: this session already has an account."""


class WrongPasswordError(Exception):
    """The current password, given in order to change it, was wrong."""


class NoSuchAccountError(Exception):
    """No account has this email address. A guest has none, so it is never found by one."""


class AccountGoneError(Exception):
    """The account whose instructions were to be kept is gone: a guest logged in to its
    account from another tab, or the sweep deleted it, after its session was read."""


def normalize_email(email: str) -> str:
    """One address is one account, however it was typed."""
    return email.strip().lower()


async def sign_up(
    db: AsyncSession,
    passwords: Passwords,
    *,
    email: str,
    password: str,
    current: Principal | None,
    now: datetime,
) -> tuple[str, Principal]:
    """Create a lasting account and log in to it. Returns the new session's token.

    A guest who signs up becomes the account: the same row, so everything the guest
    owns stays theirs. Either way the session is new, because what its holder may do
    has changed.
    """
    if current is not None and not current.is_guest:
        raise NotAGuestError
    password_hash = await passwords.hash(password)
    try:
        async with db.begin_nested():  # a taken address undoes only this attempt
            user = await db.get(User, current.user_id) if current is not None else None
            if user is None:
                user = User(id=new_id(), created_at=now)
                db.add(user)
            user.is_guest = False
            user.expires_at = None
            user.email = normalize_email(email)
            user.password_hash = password_hash
            await db.flush()
    except IntegrityError as error:
        if getattr(error.orig, "sqlstate", None) == _UNIQUE_VIOLATION:
            raise EmailTakenError from error
        raise
    await sessions.end_all_sessions(db, user.id)  # the guest's old token stops working
    return await sessions.start_session(db, user, now=now)


async def log_in(
    db: AsyncSession, passwords: Passwords, *, email: str, password: str, now: datetime
) -> tuple[str, Principal] | None:
    """Start a session for the account with this email and password, or `None`.

    An unknown address and a wrong password give the same answer, after the same work.
    """
    user = await _held_with_password(
        db,
        passwords,
        User.email == normalize_email(email),
        password,
        # The same password, hashed with today's parameters.
        replaced_by=lambda known_hash: password if passwords.needs_rehash(known_hash) else None,
    )
    if user is None:
        return None
    return await sessions.start_session(db, user, now=now)


async def has_password(
    db: AsyncSession, passwords: Passwords, *, user_id: uuid.UUID, password: str
) -> bool:
    """Whether `password` is the password of the account with this id, as making an API
    key asks (ADR 0033, revision of 2026-12-03).

    An account that is gone, and a guest, which has no password, are told no after the
    same work. Nothing is written: a hash made with weaker parameters is replaced when
    its owner logs in (`log_in`), not here. After a yes the account's row is held until
    the transaction ends, so that the password is still the account's by then."""
    return await _held_with_password(db, passwords, User.id == user_id, password) is not None


async def change_password(
    db: AsyncSession,
    passwords: Passwords,
    *,
    user_id: uuid.UUID,
    current_password: str,
    new_password: str,
    now: datetime,
) -> tuple[str, Principal]:
    """Replace an account's password. Returns a new session's token.

    Every other session ends too: if the old password had leaked, whoever used it is
    logged out by the change, a login that is under way among them.
    """
    user = await _held_with_password(
        db,
        passwords,
        User.id == user_id,
        current_password,
        replaced_by=lambda _: new_password,
    )
    if user is None:
        raise WrongPasswordError
    await db.flush()
    await sessions.end_all_sessions(db, user.id)
    return await sessions.start_session(db, user, now=now)


async def _held_with_password(
    db: AsyncSession,
    passwords: Passwords,
    whose: ColumnElement[bool],
    password: str,
    *,
    replaced_by: Callable[[str], str | None] = lambda _: None,
) -> User | None:
    """The account that `whose` finds, its row held until the transaction ends, if
    `password` is its password, or `None`, after the same work whether there is such an
    account or not. `replaced_by` is given the hash that matched, and says which password
    is kept in its place, if any: that one's hash is the row's then, not flushed yet.

    A password waits for the ones before it and takes long by itself, so none is checked
    or hashed with a database connection held: the read that comes before is ended by a
    commit, and wrote nothing. The account may change meanwhile, so it is read again and
    held, `FOR NO KEY UPDATE`, as a change of its hash holds it: a login, a change of the
    password and the making of a key each see what the one before them did, and nothing
    that only points at the account waits for it. It is the first row the transaction holds, so
    that no two of them wait for each other. A hash that is another one by then is
    checked too, once: a login may have replaced it, for the same password."""
    known_hash = await db.scalar(select(User.password_hash).where(whose))
    for _ in range(2):
        await db.commit()
        if not await passwords.verify(known_hash, password) or known_hash is None:
            return None
        kept = replaced_by(known_hash)
        new_hash = None
        if kept is not None:
            try:
                new_hash = await passwords.hash(kept)
            except TooManyWaitingError:
                if kept != password:
                    raise
                # The same password under another hash: its next login makes it.
        user = await db.scalar(
            select(User)
            .where(whose)
            .with_for_update(key_share=True)
            # Not as the session has it from the request's cookie.
            .execution_options(populate_existing=True)
        )
        if user is None:
            return None
        if user.password_hash == known_hash:
            if new_hash is not None:
                user.password_hash = new_hash
            return user
        known_hash = user.password_hash
    return None


async def own_plan(db: AsyncSession, *, email: str) -> str | None:
    """The plan the account with this address is on of its own, by its name, or `None`
    when it has the plan the plans file names for accounts. Raises `NoSuchAccountError`.

    Whether the file has a plan of that name is the plans' to say: nothing here reads
    the file."""
    return (await _account(db, email)).plan


async def put_on_plan(db: AsyncSession, *, email: str, plan: str | None) -> str | None:
    """Put the account with this address on the plan called `plan`, of its own, or with
    `None` take its own plan away, so that it has the one the plans file names for
    accounts. Returns the plan it was on of its own before, as `own_plan` says it: when
    that is `plan` already, nothing is written. Raises `NoSuchAccountError`.

    The row is held until the transaction ends, so that what is returned is what was
    there. Whether the file has `plan` is the caller's to check: nothing here reads the
    file. The change holds from the account's next request, which reads the row anew
    with its session; what its usage limits have counted stays as it is."""
    user = await _account(db, email, held=True)
    before = user.plan
    if before != plan:
        user.plan = plan
        await db.flush()
    return before


async def keep_instructions(
    db: AsyncSession, user_id: uuid.UUID, text: str, style: Style | None = None
) -> Instructions:
    """Keep `text` and `style` as the instructions of the account with this id, both in the
    place of what it had: `text` without the white space at its ends, one that is empty
    then being none, and no `style` being none, each whatever the other is. Returns what
    was kept, as `instructions_of` says it. Raises `AccountGoneError` for an account that
    is gone, which keeps nothing: an answer that said "none kept" there would read as a
    text taken away. How long `text` may be is the caller's to hold
    (`INSTRUCTIONS_AT_MOST`)."""
    kept = (
        await db.execute(
            update(User)
            .where(User.id == user_id)
            .values(instructions=text.strip() or None, style=style)
            .returning(User.instructions, User.style)
        )
    ).one_or_none()
    if kept is None:
        raise AccountGoneError
    return Instructions(kept.instructions, _known(kept.style))


async def instructions_of(db: AsyncSession, user_id: uuid.UUID) -> Instructions:
    """What the owner of the account with this id, a guest too, wrote for every answer in
    its conversations to go by, and the style they chose, as both were kept: neither for an
    account that is gone. One statement for the two, and one of its own: a session's read
    doesn't load them."""
    kept = (
        await db.execute(select(User.instructions, User.style).where(User.id == user_id))
    ).one_or_none()
    if kept is None:
        return Instructions()
    return Instructions(kept.instructions, _known(kept.style))


def _known(kept: str | None) -> Style | None:
    """The style of the name `kept` on an account's row, where the code has one of that
    name. One it no longer has is none: the database holds no list of them, so that taking
    a style out of the code breaks no row and needs no migration (ADR 0099)."""
    return next((style for style in STYLES if style == kept), None)


async def _account(db: AsyncSession, email: str, *, held: bool = False) -> User:
    """The account with this address, however it was typed, held until the transaction
    ends if `held`."""
    found = select(User).where(User.email == normalize_email(email))
    user = await db.scalar(found.with_for_update() if held else found)
    if user is None:
        raise NoSuchAccountError
    return user
