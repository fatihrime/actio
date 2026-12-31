"""Lasting accounts below the API, against a real Postgres."""

import asyncio
from datetime import UTC, datetime, timedelta

import argon2.profiles
import pytest
from apps.api.tests.test_keys_api import PATIENCE_S, until_waiting_for_a_lock
from argon2 import PasswordHasher
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from actio.core.database import create_engine, create_session_factory
from actio.core.ids import new_id
from actio.identity import accounts, sessions
from actio.identity.accounts import (
    EmailTakenError,
    Instructions,
    NoSuchAccountError,
    NotAGuestError,
    WrongPasswordError,
)
from actio.identity.models import BrowserSession, User
from actio.identity.passwords import Passwords, TooManyWaitingError
from actio.identity.sessions import ACCOUNT_IDLE_LIFETIME

pytestmark = pytest.mark.anyio

NOON = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
EMAIL = "deniz@example.com"
PASSWORD = "correct horse battery staple"


async def sign_up(
    db: AsyncSession,
    passwords: Passwords,
    email: str = EMAIL,
    current: sessions.Principal | None = None,
) -> tuple[str, sessions.Principal]:
    return await accounts.sign_up(
        db, passwords, email=email, password=PASSWORD, current=current, now=NOON
    )


async def test_signing_up_creates_an_account_and_logs_in(
    db: AsyncSession, passwords: Passwords
) -> None:
    token, principal = await sign_up(db, passwords)
    await db.commit()

    assert (principal.is_guest, principal.email) == (False, EMAIL)
    assert principal.session_expires_at == NOON + ACCOUNT_IDLE_LIFETIME
    assert await sessions.authenticate(db, token, now=NOON) == principal
    user = await db.get(User, principal.user_id)
    assert user is not None
    assert user.expires_at is None  # a lasting account doesn't expire
    assert user.password_hash is not None
    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.password_hash


async def test_a_guest_who_signs_up_stays_the_same_account(
    db: AsyncSession, passwords: Passwords
) -> None:
    """The same row, so whatever the guest owns stays theirs."""
    guest_token, guest = await sessions.start_guest_session(db, now=NOON)

    token, principal = await sign_up(db, passwords, current=guest)
    await db.commit()

    assert principal.user_id == guest.user_id
    assert (principal.is_guest, principal.email) == (False, EMAIL)
    assert (guest.own_plan, principal.own_plan) == (None, None)  # the accounts' plan
    assert principal.session_id != guest.session_id
    # The guest's token is dead: what its holder may do has changed, so the session is new.
    assert await sessions.authenticate(db, guest_token, now=NOON) is None
    assert await sessions.authenticate(db, token, now=NOON) == principal
    assert await db.scalar(select(func.count()).select_from(User)) == 1


async def test_one_email_is_one_account_however_it_is_typed(
    db: AsyncSession, passwords: Passwords
) -> None:
    await sign_up(db, passwords, email="Deniz@Example.com")

    with pytest.raises(EmailTakenError):
        await sign_up(db, passwords, email="  deniz@EXAMPLE.com ")

    assert await db.scalar(select(func.count()).select_from(User)) == 1
    assert await db.scalar(select(User.email)) == "deniz@example.com"


async def test_a_guest_refused_for_a_taken_email_is_still_a_guest(
    db: AsyncSession, passwords: Passwords
) -> None:
    await sign_up(db, passwords)
    guest_token, guest = await sessions.start_guest_session(db, now=NOON)
    await db.commit()

    with pytest.raises(EmailTakenError):
        await sign_up(db, passwords, current=guest)
    await db.commit()

    assert await sessions.authenticate(db, guest_token, now=NOON) == guest
    refreshed = await db.get(User, guest.user_id, populate_existing=True)
    assert refreshed is not None
    assert (refreshed.is_guest, refreshed.email, refreshed.password_hash) == (True, None, None)


async def test_an_account_cannot_sign_up_again(db: AsyncSession, passwords: Passwords) -> None:
    _, principal = await sign_up(db, passwords)

    with pytest.raises(NotAGuestError):
        await sign_up(db, passwords, email="other@example.com", current=principal)


async def test_logging_in_starts_a_new_session(db: AsyncSession, passwords: Passwords) -> None:
    first_token, first = await sign_up(db, passwords)

    started = await accounts.log_in(
        db, passwords, email="DENIZ@example.com", password=PASSWORD, now=NOON
    )

    assert started is not None
    token, principal = started
    assert principal.user_id == first.user_id
    assert (token, principal.session_id) != (first_token, first.session_id)
    # Two browsers, both logged in.
    assert await sessions.authenticate(db, first_token, now=NOON) == first
    assert await sessions.authenticate(db, token, now=NOON) == principal


@pytest.mark.parametrize(
    ("email", "password"),
    [
        (EMAIL, "wrong horse battery staple"),
        (EMAIL, ""),
        ("nobody@example.com", PASSWORD),
        ("not an address", PASSWORD),
    ],
)
async def test_a_wrong_password_and_an_unknown_email_look_the_same(
    db: AsyncSession, passwords: Passwords, email: str, password: str
) -> None:
    await sign_up(db, passwords)

    assert await accounts.log_in(db, passwords, email=email, password=password, now=NOON) is None
    assert await db.scalar(select(func.count()).select_from(BrowserSession)) == 1


async def test_a_guest_cannot_be_logged_in_to(db: AsyncSession, passwords: Passwords) -> None:
    """A guest has no email and no password, so no credentials can match it."""
    await sessions.start_guest_session(db, now=NOON)

    assert await accounts.log_in(db, passwords, email="", password="", now=NOON) is None


async def test_logging_in_upgrades_a_hash_made_with_old_parameters(
    db: AsyncSession, passwords: Passwords
) -> None:
    _, principal = await sign_up(db, passwords)
    user = await db.get(User, principal.user_id)
    assert user is not None
    old_hash = user.password_hash
    stronger = Passwords(PasswordHasher(time_cost=2, memory_cost=16, parallelism=1))

    assert await accounts.log_in(db, stronger, email=EMAIL, password=PASSWORD, now=NOON)

    assert user.password_hash != old_hash
    assert not stronger.needs_rehash(user.password_hash or "")
    assert await stronger.verify(user.password_hash, PASSWORD)


async def test_a_new_hash_nobody_has_a_place_for_waits_for_the_next_login_and_a_new_password_doesnt(
    db: AsyncSession, passwords: Passwords
) -> None:
    """A right password logs in with the hash it has. A new password has no other hash:
    the change is refused, and the old one stays."""

    class NoPlaceToHash(Passwords):
        async def hash(self, password: str) -> str:  # noqa: ARG002 - its signature
            raise TooManyWaitingError

    _, principal = await sign_up(db, passwords)
    await db.commit()
    user = await db.get(User, principal.user_id)
    assert user is not None
    old_hash = user.password_hash
    full = NoPlaceToHash(PasswordHasher(time_cost=2, memory_cost=16, parallelism=1))

    assert await accounts.log_in(db, full, email=EMAIL, password=PASSWORD, now=NOON)
    with pytest.raises(TooManyWaitingError):
        await accounts.change_password(
            db,
            full,
            user_id=principal.user_id,
            current_password=PASSWORD,
            new_password="another long password",
            now=NOON,
        )

    assert user.password_hash == old_hash


async def test_changing_the_password_logs_every_other_browser_out(
    db: AsyncSession, passwords: Passwords
) -> None:
    here_token, here = await sign_up(db, passwords)
    elsewhere = await accounts.log_in(db, passwords, email=EMAIL, password=PASSWORD, now=NOON)
    assert elsewhere is not None

    new_token, principal = await accounts.change_password(
        db,
        passwords,
        user_id=here.user_id,
        current_password=PASSWORD,
        new_password="a brand new long password",
        now=NOON,
    )

    assert await sessions.authenticate(db, here_token, now=NOON) is None
    assert await sessions.authenticate(db, elsewhere[0], now=NOON) is None
    assert await sessions.authenticate(db, new_token, now=NOON) == principal
    assert await accounts.log_in(db, passwords, email=EMAIL, password=PASSWORD, now=NOON) is None
    assert await accounts.log_in(
        db, passwords, email=EMAIL, password="a brand new long password", now=NOON
    )


async def test_a_change_of_the_password_waits_for_a_login_and_ends_its_session(
    db: AsyncSession, passwords: Passwords, migrated: str
) -> None:
    """Whichever is second sees the other: a login whose password was right a moment ago
    and that isn't committed yet has its session ended with the others."""
    _, principal = await sign_up(db, passwords)
    await db.commit()
    engine = create_engine(migrated)
    open_session = create_session_factory(engine)
    try:
        async with open_session() as theirs, open_session() as watching:
            logged_in = await accounts.log_in(
                db, passwords, email=EMAIL, password=PASSWORD, now=NOON
            )
            changing = asyncio.create_task(
                accounts.change_password(
                    theirs,
                    passwords,
                    user_id=principal.user_id,
                    current_password=PASSWORD,
                    new_password="a brand new long password",
                    now=NOON,
                )
            )
            try:
                await until_waiting_for_a_lock(watching, 1)
                # What only points at the account, as a new conversation does, doesn't wait.
                async with asyncio.timeout(PATIENCE_S):
                    await watching.execute(
                        select(User.id).with_for_update(read=True, key_share=True)
                    )
                await watching.rollback()
            finally:
                await db.commit()  # whatever happened: the row is let go
            new_token, changed = await asyncio.wait_for(changing, PATIENCE_S)
            await theirs.commit()
    finally:
        await engine.dispose()

    assert logged_in is not None
    assert await sessions.authenticate(db, logged_in[0], now=NOON) is None
    assert await sessions.authenticate(db, new_token, now=NOON) == changed
    assert await db.scalar(select(func.count()).select_from(BrowserSession)) == 1


async def test_the_password_changes_only_for_who_knows_the_current_one(
    db: AsyncSession, passwords: Passwords
) -> None:
    token, principal = await sign_up(db, passwords)

    with pytest.raises(WrongPasswordError):
        await accounts.change_password(
            db,
            passwords,
            user_id=principal.user_id,
            current_password="a guess",
            new_password="a brand new long password",
            now=NOON,
        )

    assert await sessions.authenticate(db, token, now=NOON) == principal
    assert await accounts.log_in(db, passwords, email=EMAIL, password=PASSWORD, now=NOON)


class Checks(Passwords):
    """The tests' cheap hasher, noting each password it was asked to check: whether it
    had a hash to check it against."""

    def __init__(self) -> None:
        super().__init__(PasswordHasher.from_parameters(argon2.profiles.CHEAPEST))
        self.against: list[bool] = []

    async def verify(self, password_hash: str | None, password: str) -> bool:
        self.against.append(password_hash is not None)
        return await super().verify(password_hash, password)


async def test_a_password_is_an_accounts_only_when_it_is_and_one_that_is_gone_has_none(
    db: AsyncSession, passwords: Passwords
) -> None:
    """The right one yes, a wrong one no, and for an account that is gone no after the
    same work: one check, against the hasher's decoy. Nothing is written."""
    _, principal = await sign_up(db, passwords)
    await db.commit()
    user = await db.get(User, principal.user_id)
    assert user is not None
    hashed = user.password_hash
    checks = Checks()

    right = await accounts.has_password(db, checks, user_id=principal.user_id, password=PASSWORD)
    wrong = await accounts.has_password(
        db, checks, user_id=principal.user_id, password="wrong horse battery staple"
    )
    gone = await accounts.has_password(db, checks, user_id=new_id(), password=PASSWORD)

    assert (right, wrong, gone) == (True, False, False)
    assert checks.against == [True, True, False]
    assert not db.dirty
    assert user.password_hash == hashed


async def test_whether_a_password_is_an_accounts_upgrades_no_hash(
    db: AsyncSession, passwords: Passwords
) -> None:
    """A login replaces a hash made with weaker parameters; asking whether a password is
    the account's doesn't."""
    _, principal = await sign_up(db, passwords)
    user = await db.get(User, principal.user_id)
    assert user is not None
    old_hash = user.password_hash
    stronger = Passwords(PasswordHasher(time_cost=2, memory_cost=16, parallelism=1))

    assert await accounts.has_password(db, stronger, user_id=principal.user_id, password=PASSWORD)

    assert user.password_hash == old_hash
    assert stronger.needs_rehash(old_hash or "")


async def test_an_accounts_session_lives_while_it_is_used(
    db: AsyncSession, passwords: Passwords
) -> None:
    """30 days without a request ends it; each use starts the 30 days again."""
    token, _ = await sign_up(db, passwords)

    day_20 = NOON + timedelta(days=20)
    seen = await sessions.authenticate(db, token, now=day_20)
    assert seen is not None
    assert seen.session_expires_at == day_20 + ACCOUNT_IDLE_LIFETIME

    day_45 = NOON + timedelta(days=45)  # 25 days after the last use: still alive
    assert await sessions.authenticate(db, token, now=day_45) is not None
    day_76 = day_45 + timedelta(days=30, seconds=1)  # more than 30 days idle
    assert await sessions.authenticate(db, token, now=day_76) is None


async def test_a_guests_session_is_not_renewed_by_use(db: AsyncSession) -> None:
    token, guest = await sessions.start_guest_session(db, now=NOON)

    seen = await sessions.authenticate(db, token, now=NOON + timedelta(hours=23))

    assert seen is not None
    assert seen.session_expires_at == guest.session_expires_at == NOON + timedelta(hours=24)


async def test_logging_out_everywhere_ends_every_session_and_keeps_the_account(
    db: AsyncSession, passwords: Passwords
) -> None:
    token, principal = await sign_up(db, passwords)
    other = await accounts.log_in(db, passwords, email=EMAIL, password=PASSWORD, now=NOON)
    assert other is not None

    await sessions.end_all_sessions(db, principal.user_id)

    assert await sessions.authenticate(db, token, now=NOON) is None
    assert await sessions.authenticate(db, other[0], now=NOON) is None
    assert await db.get(User, principal.user_id) is not None
    assert await accounts.log_in(db, passwords, email=EMAIL, password=PASSWORD, now=NOON)


@pytest.mark.parametrize(
    "broken_row",
    [
        # A guest with an email address.
        "INSERT INTO users (id, is_guest, created_at, expires_at, email)"
        " VALUES (gen_random_uuid(), true, now(), now(), 'a@example.com')",
        # A guest that never expires.
        "INSERT INTO users (id, is_guest, created_at) VALUES (gen_random_uuid(), true, now())",
        # An account without a password.
        "INSERT INTO users (id, is_guest, created_at, email)"
        " VALUES (gen_random_uuid(), false, now(), 'a@example.com')",
        # An account that expires.
        "INSERT INTO users (id, is_guest, created_at, expires_at, email, password_hash)"
        " VALUES (gen_random_uuid(), false, now(), now(), 'a@example.com', 'x')",
    ],
)
async def test_the_database_refuses_a_row_that_is_half_guest_half_account(
    db: AsyncSession, broken_row: str
) -> None:
    """Whatever code writes the table, a row is wholly one kind or the other."""
    with pytest.raises(IntegrityError, match="ck_users_guest_or_account"):
        await db.execute(text(broken_row))


# --- A plan of its own ----------------------------------------------------------------


async def test_an_account_is_put_on_a_plan_of_its_own_by_its_address_and_taken_off_it(
    db: AsyncSession, passwords: Passwords
) -> None:
    """Whether the plans file has the plan is the plans' to say, not the account's: any
    name is kept. The session reads it with the account's row."""
    token, principal = await sign_up(db, passwords)
    await db.commit()

    was = await accounts.put_on_plan(db, email="  Deniz@EXAMPLE.com ", plan="dev")
    await db.commit()
    db.expunge_all()  # as the account's next request: its row read anew
    seen = await sessions.authenticate(db, token, now=NOON)
    on_dev = await accounts.own_plan(db, email=EMAIL)
    was_then = await accounts.put_on_plan(db, email=EMAIL, plan=None)
    await db.commit()

    assert (principal.own_plan, was) == (None, None)
    assert seen is not None
    assert (seen.own_plan, on_dev, was_then) == ("dev", "dev", "dev")
    assert await accounts.own_plan(db, email=EMAIL) is None


async def test_putting_an_account_on_a_plan_commits_nothing(
    db: AsyncSession, passwords: Passwords
) -> None:
    """The caller decides when it is done, as everywhere here."""
    await sign_up(db, passwords)
    await db.commit()

    await accounts.put_on_plan(db, email=EMAIL, plan="dev")
    await db.rollback()

    assert await accounts.own_plan(db, email=EMAIL) is None


async def test_an_accounts_instructions_are_kept_for_it_alone_and_nothing_is_committed(
    db: AsyncSession, passwords: Passwords
) -> None:
    """What was kept, the text and the style, is what is given back, and what is read then.
    The caller decides when it is done."""
    _, guest = await sessions.start_guest_session(db, now=NOON)
    _, deniz = await sign_up(db, passwords)
    await db.commit()

    kept = await accounts.keep_instructions(db, deniz.user_id, " Answer in Turkish.\n", "formal")
    each = [await accounts.instructions_of(db, who.user_id) for who in (deniz, guest)]
    await db.rollback()

    assert kept == Instructions("Answer in Turkish.", "formal")
    assert each == [kept, Instructions(None, None)]
    assert await accounts.instructions_of(db, deniz.user_id) == Instructions(None, None)


async def test_a_text_and_a_style_are_kept_each_whatever_the_other_is(db: AsyncSession) -> None:
    """Both are written at every keeping, so what isn't given is taken away: an empty text
    takes no style with it, and no style no text."""
    _, guest = await sessions.start_guest_session(db, now=NOON)
    given: list[tuple[str, accounts.Style | None]] = [
        ("Answer in Turkish.", None),
        ("", "concise"),
        ("Answer in Turkish.", "explanatory"),
        (" \n", None),
    ]

    kept = [await accounts.keep_instructions(db, guest.user_id, *each) for each in given]

    assert kept == [
        Instructions("Answer in Turkish.", None),
        Instructions(None, "concise"),
        Instructions("Answer in Turkish.", "explanatory"),
        Instructions(None, None),
    ]


async def test_a_style_the_code_no_longer_knows_is_read_as_none_beside_the_text(
    db: AsyncSession,
) -> None:
    """The database holds no list of the styles, so that taking one out of the code breaks
    no row (ADR 0099)."""
    _, guest = await sessions.start_guest_session(db, now=NOON)
    await accounts.keep_instructions(db, guest.user_id, "Answer in Turkish.", "formal")

    await db.execute(text("UPDATE users SET style = 'pirate'"))

    assert "pirate" not in accounts.STYLES
    assert await accounts.instructions_of(db, guest.user_id) == Instructions("Answer in Turkish.")


async def test_an_account_that_is_read_whole_is_read_without_its_instructions_and_its_style(
    db: AsyncSession,
) -> None:
    """A session's read takes its account's row at every request: neither column is loaded
    with it."""
    _, guest = await sessions.start_guest_session(db, now=NOON)
    await accounts.keep_instructions(db, guest.user_id, "Answer in Turkish.", "formal")
    db.expunge_all()

    user = await db.scalar(select(User).where(User.id == guest.user_id))

    assert inspect(user).unloaded == {"instructions", "style"}


async def test_an_account_that_is_gone_keeps_no_instructions_and_has_none(
    db: AsyncSession,
) -> None:
    """Between a session's read and what it asked for, an account can go: nothing is kept,
    which the keeping says by its own error, never as "none kept", a text taken away; and
    the read says none."""
    gone = new_id()

    with pytest.raises(accounts.AccountGoneError):
        await accounts.keep_instructions(db, gone, "Answer in Turkish.")
    with pytest.raises(accounts.AccountGoneError):
        await accounts.keep_instructions(db, gone, "", "concise")
    assert await accounts.instructions_of(db, gone) == Instructions(None, None)


async def test_no_account_is_found_at_an_address_nobody_has_and_no_guest_at_any(
    db: AsyncSession, passwords: Passwords
) -> None:
    await sessions.start_guest_session(db, now=NOON)
    await sign_up(db, passwords)

    for email in ("nobody@example.com", ""):
        with pytest.raises(NoSuchAccountError):
            await accounts.own_plan(db, email=email)
        with pytest.raises(NoSuchAccountError):
            await accounts.put_on_plan(db, email=email, plan="dev")
    assert await db.scalar(select(func.count()).where(User.plan.is_not(None))) == 0


async def test_the_database_refuses_a_plan_of_its_own_for_a_guest(
    db: AsyncSession, passwords: Passwords
) -> None:
    """Only a lasting account is put on a plan: a guest has the guests'. Alembic doesn't
    compare check constraints, so this one is written by hand into its migration, and
    this database was built by the migrations."""
    _, guest = await sessions.start_guest_session(db, now=NOON)
    await sign_up(db, passwords)
    await db.commit()

    await db.execute(text("UPDATE users SET plan = 'dev' WHERE NOT is_guest"))
    await db.commit()
    with pytest.raises(IntegrityError, match="ck_users_only_an_account_has_a_plan"):
        await db.execute(
            text("UPDATE users SET plan = 'dev' WHERE id = :id"), {"id": guest.user_id}
        )
    await db.rollback()
    with pytest.raises(IntegrityError, match="ck_users_only_an_account_has_a_plan"):
        await db.execute(
            text(
                "INSERT INTO users (id, is_guest, created_at, expires_at, plan)"
                " VALUES (gen_random_uuid(), true, now(), now(), 'dev')"
            )
        )
