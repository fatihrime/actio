"""API keys below the API, against a real Postgres: making one, an account's keys,
revoking one, an account's revoked keys, recognizing one, and what one has spent. No key
is written in this file: each is made when the test runs."""

import asyncio
import hashlib
import itertools
import re
import secrets
import string
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from actio.core.database import create_engine, create_session_factory
from actio.core.ids import new_id
from actio.identity import keys
from actio.identity.models import ApiKey, User

pytestmark = pytest.mark.anyio

NOON = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
NOWHERE_DATABASE = "postgresql://actio:unused@127.0.0.1:1/actio"  # nothing listens on port 1
PATIENCE_S = 5.0
"""How long a test waits for the database to get somewhere. It takes milliseconds; this
only keeps a broken rule from hanging the test run."""

FORM = re.compile(r"act_[0-9A-Za-z]{8}_[0-9A-Za-z]{43}")
"""A key's form, as ADR 0033 states it: written here apart from the module's own."""


async def an_account(db: AsyncSession, email: str = "deniz@example.com") -> uuid.UUID:
    user = User(id=new_id(), is_guest=False, created_at=NOON, email=email, password_hash="a hash")
    db.add(user)
    await db.flush()
    return user.id


async def made(
    db: AsyncSession, user_id: uuid.UUID, name: str = "Script", *, at_most: int = 10
) -> tuple[str, ApiKey]:
    return await keys.make(
        db, user_id=user_id, name=name, at_most=at_most, key_id=new_id(), now=NOON
    )


def never_made() -> str:
    """A text of a key's form that no key has: drawn now, as a key is."""
    drawn = string.ascii_letters + string.digits

    def run(length: int) -> str:
        return "".join(secrets.choice(drawn) for _ in range(length))

    return f"act_{run(8)}_{run(43)}"


async def count(db: AsyncSession) -> int:
    return await db.scalar(select(func.count()).select_from(ApiKey)) or 0


async def test_two_keys_made_at_once_are_counted_one_after_the_other(
    db: AsyncSession, migrated: str
) -> None:
    """The second waits for the account's row, and finds the first's key once it has it:
    by the rule here, whatever its caller holds."""
    user_id = await an_account(db)
    await db.commit()
    engine = create_engine(migrated)
    try:
        async with create_session_factory(engine)() as other:
            await made(db, user_id, at_most=1)
            second = asyncio.create_task(made(other, user_id, at_most=1))
            await asyncio.sleep(0.1)
            assert not second.done()
            await db.commit()
            with pytest.raises(keys.TooManyKeysError):
                async with asyncio.timeout(PATIENCE_S):
                    await second
    finally:
        await engine.dispose()


async def test_a_key_has_its_form_and_two_keys_differ(db: AsyncSession) -> None:
    user_id = await an_account(db)

    first, _ = await made(db, user_id)
    second, _ = await made(db, user_id)

    assert FORM.fullmatch(first), first[:12]
    assert FORM.fullmatch(second), second[:12]
    assert len(first) == 56
    assert first != second
    assert first[:12] != second[:12]  # 62 ** 8 prefixes: two alike would be a fault


async def test_the_key_itself_is_never_stored(db: AsyncSession) -> None:
    """A copy of the database must not be enough to use a key: its row holds the key's
    SHA-256 and its first twelve characters, and no column holds the rest."""
    user_id = await an_account(db)
    key, row = await made(db, user_id)
    await db.commit()

    stored = (await db.execute(text("SELECT key_hash, prefix FROM api_keys"))).one()
    everything = (await db.execute(text("SELECT api_keys::text FROM api_keys"))).scalar_one()

    assert bytes(stored.key_hash) == hashlib.sha256(key.encode()).digest()
    assert stored.prefix == row.prefix == key[:12]
    assert key not in everything
    assert key[13:] not in everything  # the 43 after the prefix's `_`
    assert key[12:] not in everything


async def test_a_key_is_recognized_with_its_account(db: AsyncSession) -> None:
    user_id = await an_account(db)
    key, row = await made(db, user_id, "Nightly export")
    await db.commit()

    holder = await keys.recognize(db, key, now=NOON + timedelta(hours=1))

    assert holder == keys.KeyHolder(
        key_id=row.id,
        name="Nightly export",
        prefix=key[:12],
        created_at=NOON,
        last_used_at=NOON + timedelta(hours=1),
        spent_credits=0,
        spent_requests=0,
        user_id=user_id,
        email="deniz@example.com",
        own_plan=None,
    )


async def test_a_key_on_a_guests_row_is_nobodys(db: AsyncSession) -> None:
    """No route gives a guest a key. One that its row was given by hand, as here, is
    recognized as nobody, and isn't marked as used."""
    guest = User(id=new_id(), is_guest=True, created_at=NOON, expires_at=NOON + timedelta(days=1))
    db.add(guest)
    await db.flush()
    key, row = await made(db, guest.id)
    await db.commit()

    holder = await keys.recognize(db, key, now=NOON + timedelta(hours=1))
    await db.commit()
    await db.refresh(row)

    assert holder is None
    assert row.last_used_at is None


async def test_a_key_carries_its_accounts_own_plan(db: AsyncSession) -> None:
    user_id = await an_account(db)
    key, _ = await made(db, user_id)
    await db.execute(text("UPDATE users SET plan = 'dev' WHERE id = :id"), {"id": user_id})
    await db.commit()

    holder = await keys.recognize(db, key, now=NOON)

    assert holder is not None
    assert holder.own_plan == "dev"


async def test_a_key_that_no_row_has_is_nobody(db: AsyncSession) -> None:
    user_id = await an_account(db)
    await made(db, user_id)

    assert await keys.recognize(db, never_made(), now=NOON) is None


def not_of_a_keys_form() -> list[str]:
    """Texts that aren't a key's form, made from one that is."""
    key = never_made()
    return [
        "",
        "act_",
        key[:-1],  # a character short
        key + "x",  # one too many
        key.upper().replace("ACT_", "Act_"),
        key[:20] + "-" + key[21:],  # a sign a key never has
        key[:20] + "é" + key[21:],  # a letter that isn't ASCII
        key[:12] + "-" + key[13:],  # another sign where the `_` goes
        " " + key,  # spaces are the caller's to take off
        key + "\n",
        "Bearer " + key,
    ]


async def test_a_text_that_isnt_a_keys_form_is_nobody_without_asking_the_database() -> None:
    """The session below has no database behind it: a query would fail."""
    engine = create_engine(NOWHERE_DATABASE)
    try:
        async with create_session_factory(engine)() as nowhere:
            for sent in not_of_a_keys_form():
                assert await keys.recognize(nowhere, sent, now=NOON) is None, repr(sent[:12])
    finally:
        await engine.dispose()
    assert all(not keys.has_a_keys_form(sent) for sent in not_of_a_keys_form())
    assert keys.has_a_keys_form(never_made())


async def test_last_used_is_written_at_most_once_a_minute(db: AsyncSession) -> None:
    """Otherwise every request that carries a key would also write a row."""
    user_id = await an_account(db)
    key, row = await made(db, user_id)
    await db.commit()

    async def last_used(at: datetime) -> datetime | None:
        await keys.recognize(db, key, now=at)
        await db.commit()
        await db.refresh(row)
        return row.last_used_at

    assert row.last_used_at is None
    assert await last_used(NOON) == NOON
    assert await last_used(NOON + timedelta(seconds=59)) == NOON
    assert await last_used(NOON + timedelta(seconds=60)) == NOON + timedelta(seconds=60)
    assert await last_used(NOON + timedelta(seconds=90)) == NOON + timedelta(seconds=60)


async def test_an_account_has_at_most_as_many_keys_as_it_is_told(db: AsyncSession) -> None:
    user_id = await an_account(db)
    await made(db, user_id, at_most=2)
    await made(db, user_id, at_most=2)

    with pytest.raises(keys.TooManyKeysError) as refused:
        await made(db, user_id, at_most=2)
    with pytest.raises(keys.TooManyKeysError) as fewer:
        await made(db, user_id, at_most=1)  # as after its plan was changed

    assert (refused.value.held, refused.value.at_most) == (2, 2)
    assert (fewer.value.held, fewer.value.at_most) == (2, 1)
    assert await count(db) == 2


async def test_another_accounts_keys_dont_count_against_an_account(db: AsyncSession) -> None:
    deniz = await an_account(db)
    ece = await an_account(db, "ece@example.com")
    await made(db, ece, at_most=2)
    await made(db, ece, at_most=2)

    await made(db, deniz, at_most=1)

    assert [
        len((await keys.listed(db, who, revoked_at_most=10)).not_revoked) for who in (deniz, ece)
    ] == [1, 2]


async def test_an_accounts_keys_are_its_own_and_oldest_first(db: AsyncSession) -> None:
    """Oldest by when each was made: here the newer one is written first, and has the
    smaller id, which the test gives it: two ids made within a millisecond are in either
    order."""
    deniz = await an_account(db)
    ece = await an_account(db, "ece@example.com")
    _, newer = await keys.make(
        db,
        user_id=deniz,
        name="Script",
        at_most=10,
        key_id=new_id(at_ms=1),
        now=NOON + timedelta(days=1),
    )
    await made(db, ece, "Ece's")
    _, older = await keys.make(
        db, user_id=deniz, name="Script", at_most=10, key_id=new_id(at_ms=2), now=NOON
    )

    listed = (await keys.listed(db, deniz, revoked_at_most=10)).not_revoked

    assert newer.id < older.id
    assert [key.id for key in listed] == [older.id, newer.id]
    assert [key.name for key in listed] == ["Script", "Script"]  # two may share a name


async def made_with_id(
    db: AsyncSession, user_id: uuid.UUID, name: str, *, at_ms: int, now: datetime = NOON
) -> ApiKey:
    """A key whose id holds the time `at_ms`: an id's time is to the millisecond, and
    what follows it random, so that two ids made within one millisecond are in either
    order."""
    _, row = await keys.make(
        db, user_id=user_id, name=name, at_most=10, key_id=new_id(at_ms=at_ms), now=now
    )
    return row


async def as_stored(db: AsyncSession, key_id: uuid.UUID) -> ApiKey | None:
    """The key's row as the database has it now, never as the session's object held it."""
    found = await db.scalar(
        select(ApiKey).where(ApiKey.id == key_id).execution_options(populate_existing=True)
    )
    await db.commit()  # the next look starts from what the database has then
    return found


def kept(row: ApiKey) -> tuple[object, ...]:
    """What revoking leaves as it was: all of a row but its id, its hash and when it was
    revoked."""
    return (
        row.user_id,
        row.name,
        row.prefix,
        row.created_at,
        row.last_used_at,
        row.spent_credits,
        row.spent_requests,
    )


async def test_revoking_keeps_the_row_dated_and_without_its_hash_and_only_the_accounts_own(
    db: AsyncSession,
) -> None:
    """Whatever the key was: here it was used, and has spent something. Another account
    revokes nothing by its id, and a second revoking finds nothing to revoke, and leaves
    the time of the first."""
    deniz = await an_account(db)
    ece = await an_account(db, "ece@example.com")
    key, row = await made(db, deniz, "Nightly export")
    others, other_row = await made(db, ece)
    await db.commit()
    await keys.recognize(db, key, now=NOON + timedelta(minutes=10))
    await keys.spent(db, key_id=row.id, credits=40)
    await db.commit()
    before = await as_stored(db, row.id)
    assert before is not None
    as_it_was = kept(before)

    by_another = await keys.revoke(db, key_id=row.id, user_id=ece, now=NOON + timedelta(hours=1))
    revoked = await keys.revoke(db, key_id=row.id, user_id=deniz, now=NOON + timedelta(hours=2))
    again = await keys.revoke(db, key_id=row.id, user_id=deniz, now=NOON + timedelta(hours=3))
    await db.commit()
    after = await as_stored(db, row.id)

    assert (by_another, revoked, again) == (False, True, False)
    assert after is not None
    assert after.revoked_at == NOON + timedelta(hours=2)
    assert after.key_hash is None
    assert kept(after) == as_it_was
    assert as_it_was[1:] == (
        "Nightly export",
        key[:12],
        NOON,
        NOON + timedelta(minutes=10),
        40,
        1,
    )
    others_row = await as_stored(db, other_row.id)
    assert others_row is not None
    assert (others_row.revoked_at, others_row.key_hash) == (None, keys.hash_key(others))


async def test_a_revoked_key_is_nobodys_with_its_row_there(db: AsyncSession) -> None:
    """Found by its hash alone, which its row no longer has: the account's other key is
    recognized as ever."""
    user_id = await an_account(db)
    key, row = await made(db, user_id)
    other, _ = await made(db, user_id)
    await db.commit()
    assert await keys.revoke(db, key_id=row.id, user_id=user_id, now=NOON)
    await db.commit()

    revoked = await keys.recognize(db, key, now=NOON + timedelta(minutes=1))
    working = await keys.recognize(db, other, now=NOON + timedelta(minutes=1))

    assert revoked is None
    assert working is not None
    assert await as_stored(db, row.id) is not None
    assert await count(db) == 2


async def test_of_two_revokings_at_once_the_second_finds_the_key_revoked(
    db: AsyncSession, migrated: str
) -> None:
    """The first has revoked the key and not yet committed, and holds its row; the
    second, of the same key at a later time, waits for it, and once the first is
    committed finds the key revoked: it revokes nothing, and the row keeps the first
    one's time. A row read and written back would have the second find the key not
    revoked yet, and write its own time over the first's."""
    user_id = await an_account(db)
    _, row = await made(db, user_id)
    await db.commit()
    engine = create_engine(migrated)
    try:
        open_session = create_session_factory(engine)
        async with open_session() as first, open_session() as second:
            assert await keys.revoke(
                first, key_id=row.id, user_id=user_id, now=NOON + timedelta(hours=1)
            )
            revoking = asyncio.create_task(
                keys.revoke(second, key_id=row.id, user_id=user_id, now=NOON + timedelta(hours=2))
            )
            try:
                await until_one_waits_for_a_lock(db)
                waited = not revoking.done()
                await first.commit()
                async with asyncio.timeout(PATIENCE_S):
                    again = await revoking
                await second.commit()
            finally:
                revoking.cancel()  # whatever happened: nothing is left waiting
                await first.rollback()
                await second.rollback()
    finally:
        await engine.dispose()
    stored = await as_stored(db, row.id)

    assert waited
    assert again is False
    assert stored is not None
    assert stored.revoked_at == NOON + timedelta(hours=1)


async def test_only_the_keys_not_revoked_count_against_an_account(db: AsyncSession) -> None:
    """An account at its number revokes one and makes another; with more revoked keys than
    its number, it still makes as many as the number; and a refusal counts the keys that
    aren't revoked."""
    user_id = await an_account(db)
    _, first = await made(db, user_id, at_most=2)
    _, second = await made(db, user_id, at_most=2)
    assert await keys.revoke(db, key_id=first.id, user_id=user_id, now=NOON)
    _, third = await made(db, user_id, at_most=2)
    for row in (second, third):
        assert await keys.revoke(db, key_id=row.id, user_id=user_id, now=NOON)
    await made(db, user_id, at_most=2)
    await made(db, user_id, at_most=2)

    with pytest.raises(keys.TooManyKeysError) as refused:
        await made(db, user_id, at_most=2)

    assert (refused.value.held, refused.value.at_most) == (2, 2)
    assert await count(db) == 5  # three revoked, two that count


async def test_the_keys_that_count_and_the_revoked_are_listed_apart_each_accounts_own(
    db: AsyncSession,
) -> None:
    """Made at one moment, the keys that count are in the order of their ids, which the
    test gives them, and writes them in another order than: the list's order is no order
    of arrival."""
    deniz = await an_account(db)
    ece = await an_account(db, "ece@example.com")
    rows = {
        name: await made_with_id(db, deniz, name, at_ms=ms)
        for name, ms in (("C", 3), ("A", 1), ("D", 4), ("B", 2))
    }
    ece_rows = {
        name: await made_with_id(db, ece, name, at_ms=ms)
        for ms, name in enumerate(("E", "F"), start=5)
    }
    for name, hours in (("B", 1), ("D", 2)):
        assert await keys.revoke(
            db, key_id=rows[name].id, user_id=deniz, now=NOON + timedelta(hours=hours)
        )
    assert await keys.revoke(db, key_id=ece_rows["F"].id, user_id=ece, now=NOON)
    await db.commit()

    found = {who: await keys.listed(db, who, revoked_at_most=10) for who in (deniz, ece)}

    assert [key.name for key in found[deniz].not_revoked] == ["A", "C"]
    assert [key.name for key in found[ece].not_revoked] == ["E"]
    assert [key.name for key in found[deniz].revoked] == ["D", "B"]
    assert [key.name for key in found[ece].revoked] == ["F"]
    assert [each.more_revoked for each in found.values()] == [False, False]


async def test_a_key_revoked_since_the_sessions_last_read_is_listed_as_the_database_has_it(
    db: AsyncSession, migrated: str
) -> None:
    """The session holds the key's object from the list it read before, and another
    session revokes the key and commits: the next read lists it among the revoked, with
    its time, as its row is now, and not among the others, as the session held it."""
    user_id = await an_account(db)
    _, row = await made(db, user_id)
    await db.commit()
    before = await keys.listed(db, user_id, revoked_at_most=10)
    engine = create_engine(migrated)
    try:
        async with create_session_factory(engine)() as other:
            revoked = await keys.revoke(
                other, key_id=row.id, user_id=user_id, now=NOON + timedelta(hours=1)
            )
            await other.commit()
    finally:
        await engine.dispose()

    after = await keys.listed(db, user_id, revoked_at_most=10)

    assert revoked
    assert [key.id for key in before.not_revoked] == [row.id]
    assert after.not_revoked == []
    assert [(key.id, key.revoked_at, key.key_hash) for key in after.revoked] == [
        (row.id, NOON + timedelta(hours=1), None)
    ]


async def test_the_revoked_are_listed_the_one_revoked_last_first_whenever_each_was_made(
    db: AsyncSession,
) -> None:
    """Revoked in another order than they were made: by when each was made, newest or
    oldest first, the order would be another."""
    user_id = await an_account(db)
    rows = {}
    for name, days in (("First", 0), ("Second", 1), ("Third", 2)):
        _, rows[name] = await keys.make(
            db,
            user_id=user_id,
            name=name,
            at_most=10,
            key_id=new_id(),
            now=NOON + timedelta(days=days),
        )
    for name, days in (("Third", 3), ("First", 4), ("Second", 5)):
        assert await keys.revoke(
            db, key_id=rows[name].id, user_id=user_id, now=NOON + timedelta(days=days)
        )
    await db.commit()

    found = await keys.listed(db, user_id, revoked_at_most=10)

    assert [key.name for key in found.revoked] == ["Second", "First", "Third"]
    assert found.more_revoked is False


async def test_keys_revoked_at_one_moment_are_in_the_order_of_their_ids_at_every_read(
    db: AsyncSession,
) -> None:
    """The larger id first. The test gives the ids, writes the keys in an order that is
    neither that of the ids nor its reverse, and makes them at times of which the same
    holds: as they were written, by when each was made, oldest or newest first, or by id
    the smaller first, the order would be another."""
    user_id = await an_account(db)
    rows = [
        await made_with_id(db, user_id, name, at_ms=ms, now=NOON + timedelta(days=days))
        for ms, name, days in ((2, "Y", 0), (1, "X", 2), (3, "Z", 1))
    ]
    for row in rows:
        assert await keys.revoke(db, key_id=row.id, user_id=user_id, now=NOON + timedelta(days=3))
    await db.commit()

    reads = [(await keys.listed(db, user_id, revoked_at_most=10)).revoked for _ in range(3)]

    assert [[key.name for key in read] for read in reads] == [["Z", "Y", "X"]] * 3


async def test_so_many_revoked_are_listed_at_the_most_and_whether_there_are_more(
    db: AsyncSession,
) -> None:
    """One more than asked for: the one revoked first is left out, and there are more.
    Exactly as many: all of them, and no more."""
    user_id = await an_account(db)
    for hours, name in enumerate(("Oldest", "Middle", "Newest")):
        _, row = await made(db, user_id, name)
        assert await keys.revoke(
            db, key_id=row.id, user_id=user_id, now=NOON + timedelta(hours=hours)
        )
    await db.commit()

    fewer = await keys.listed(db, user_id, revoked_at_most=2)
    exactly = await keys.listed(db, user_id, revoked_at_most=3)

    assert ([key.name for key in fewer.revoked], fewer.more_revoked) == (
        ["Newest", "Middle"],
        True,
    )
    assert ([key.name for key in exactly.revoked], exactly.more_revoked) == (
        ["Newest", "Middle", "Oldest"],
        False,
    )


async def test_of_more_revoked_keys_than_are_listed_the_ones_revoked_last_are(
    db: AsyncSession,
) -> None:
    """Two more revoked than are asked for: the statement leaves one out before the list
    is put in its order, so which are listed is the statement's to decide. The keys are
    written, and given their ids, in another order than they are revoked in: as they
    were written, or by their ids, the two listed would be others."""
    user_id = await an_account(db)
    for ms, (name, hours) in enumerate(
        (("Last", 3), ("First", 0), ("Second", 1), ("Third", 2)), start=1
    ):
        row = await made_with_id(db, user_id, name, at_ms=ms)
        assert await keys.revoke(
            db, key_id=row.id, user_id=user_id, now=NOON + timedelta(hours=hours)
        )
    await db.commit()

    found = await keys.listed(db, user_id, revoked_at_most=2)

    assert ([key.name for key in found.revoked], found.more_revoked) == (["Last", "Third"], True)


async def test_of_keys_revoked_at_one_moment_the_one_listed_has_the_largest_id(
    db: AsyncSession,
) -> None:
    """Three revoked at one moment, and one listed: the statement leaves keys out by
    their ids too, as the list orders them, so the one listed has the largest id,
    wherever its row stands among the others. Six accounts make theirs in one order,
    the test's own ids, and revoke them in the six orders there are, each writing the
    rows anew in its order: leaving out by the moment alone, or by nothing, the
    statement would choose among the three by itself, as the rows come."""
    ids = {"Smallest": 1, "Middle": 2, "Largest": 3}
    listed = {}
    for account, revoked in enumerate(itertools.permutations(ids)):
        user_id = await an_account(db, f"account{account}@example.com")
        rows = {
            name: await made_with_id(db, user_id, name, at_ms=10 * (account + 1) + at)
            for name, at in ids.items()
        }
        for name in revoked:
            assert await keys.revoke(
                db, key_id=rows[name].id, user_id=user_id, now=NOON + timedelta(hours=1)
            )
        await db.commit()
        found = await keys.listed(db, user_id, revoked_at_most=1)
        listed[revoked] = ([key.name for key in found.revoked], found.more_revoked)

    assert len(listed) == 6
    assert listed == dict.fromkeys(listed, (["Largest"], True))


def a_key(name: str, key_id: int, *, made: int, revoked: int | None = None) -> ApiKey:
    """A key's row as the list's statement reads one, not stored: its id the number
    given, made `made` hours after noon, and revoked `revoked` hours after it."""
    return ApiKey(
        id=uuid.UUID(int=key_id),
        user_id=uuid.UUID(int=0),
        name=name,
        prefix="act_00000000",
        key_hash=None if revoked is not None else bytes(32),
        created_at=NOON + timedelta(hours=made),
        last_used_at=None,
        spent_credits=0,
        spent_requests=0,
        revoked_at=None if revoked is None else NOON + timedelta(hours=revoked),
    )


def test_the_list_is_put_in_its_order_from_its_rows_alone_in_whichever_order_they_come() -> None:
    """No order is promised for a union's rows: every order of the same rows gives the
    same list. Two made at one moment, the smaller id first; two revoked at one moment,
    the larger id first; and of the revoked, so many, the one revoked last first, and
    whether there were more. Each row's id is out of the order it is listed in."""
    rows = [
        a_key("Made first", 5, made=0),
        a_key("Made at one moment, smaller", 2, made=1),
        a_key("Made at one moment, larger", 4, made=1),
        a_key("Revoked first", 9, made=0, revoked=2),
        a_key("Revoked at one moment, smaller", 1, made=0, revoked=3),
        a_key("Revoked at one moment, larger", 3, made=0, revoked=3),
    ]

    each = {
        order: keys.in_order(order, revoked_at_most=2) for order in itertools.permutations(rows)
    }

    first = next(iter(each.values()))
    assert [key.name for key in first.not_revoked] == [
        "Made first",
        "Made at one moment, smaller",
        "Made at one moment, larger",
    ]
    assert [key.name for key in first.revoked] == [
        "Revoked at one moment, larger",
        "Revoked at one moment, smaller",
    ]
    assert first.more_revoked is True
    assert len(each) == 720
    assert list(each.values()) == [first] * 720


async def test_the_database_refuses_two_keys_with_one_hash(db: AsyncSession) -> None:
    user_id = await an_account(db)
    key, _ = await made(db, user_id)
    await db.commit()

    db.add(
        ApiKey(
            id=new_id(),
            user_id=user_id,
            name="Copy",
            prefix=key[:12],
            key_hash=keys.hash_key(key),
            created_at=NOON,
        )
    )
    with pytest.raises(IntegrityError, match="uq_api_keys_key_hash"):
        await db.flush()


async def test_the_database_holds_a_hash_and_its_revoking_together(db: AsyncSession) -> None:
    """On the migrated database, by its check constraint, whatever code writes the row:
    a key revoked with its hash kept is refused, and so is a hash emptied while the key
    isn't revoked. Any number of revoked keys, each without a hash, are taken: no two of
    their empty hashes are held against each other."""
    user_id = await an_account(db)
    _, row = await made(db, user_id)
    key_id = row.id  # a rollback leaves the row's object to be read again
    await db.commit()

    for changed in (
        "UPDATE api_keys SET revoked_at = :now WHERE id = :id",
        "UPDATE api_keys SET key_hash = NULL WHERE id = :id",
    ):
        with pytest.raises(IntegrityError, match="ck_api_keys_hash_until_revoked"):
            await db.execute(text(changed), {"now": NOON, "id": key_id})
        await db.rollback()
    revoked = [key_id]
    for _ in range(3):
        _, another = await made(db, user_id)
        revoked.append(another.id)
    for each in revoked:
        assert await keys.revoke(db, key_id=each, user_id=user_id, now=NOON)
    await db.commit()

    stored = await db.execute(select(ApiKey.key_hash, ApiKey.revoked_at))
    assert [tuple(found) for found in stored] == [(None, NOON)] * 4


async def test_deleting_an_account_deletes_its_keys(db: AsyncSession) -> None:
    """The database enforces it, so no code path can leave a key without an account: a
    revoked one's row goes with it too."""
    user_id = await an_account(db)
    key, _ = await made(db, user_id)
    _, revoked = await made(db, user_id)
    await db.commit()
    assert await keys.revoke(db, key_id=revoked.id, user_id=user_id, now=NOON)
    await db.commit()
    assert await count(db) == 2

    await db.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
    await db.commit()

    assert await keys.recognize(db, key, now=NOON) is None
    assert await count(db) == 0


# --- What a key has spent ---------------------------------------------------------------


async def sums(db: AsyncSession) -> dict[uuid.UUID, tuple[int, int]]:
    """What each key has spent, in credits and in requests, as the database has it now:
    read from the table, never from the session's objects."""
    rows = await db.execute(select(ApiKey.id, ApiKey.spent_credits, ApiKey.spent_requests))
    found = {key_id: (credits, requests) for key_id, credits, requests in rows}
    await db.commit()  # the next look starts from what the database has then
    return found


async def test_what_a_request_cost_is_added_to_its_key_alone(db: AsyncSession) -> None:
    """Credits and one request each time, to the key named: never to another key of the
    account, nor to another account's."""
    deniz = await an_account(db)
    ece = await an_account(db, "ece@example.com")
    _, first = await made(db, deniz)
    _, second = await made(db, deniz)
    _, others = await made(db, ece)
    await db.commit()

    await keys.spent(db, key_id=first.id, credits=40)
    await keys.spent(db, key_id=first.id, credits=3)
    await keys.spent(db, key_id=first.id, credits=0)  # a model that answered for nothing
    await db.commit()

    assert await sums(db) == {first.id: (43, 3), second.id: (0, 0), others.id: (0, 0)}


async def test_what_a_key_spent_is_kept_by_its_callers_transaction(db: AsyncSession) -> None:
    """It commits nothing itself: rolled back with the ledger's row, it was never added."""
    user_id = await an_account(db)
    _, row = await made(db, user_id)
    key_id = row.id  # the rollback leaves the row's object to be read again
    await db.commit()

    await keys.spent(db, key_id=key_id, credits=40)
    await db.rollback()

    assert await sums(db) == {key_id: (0, 0)}


async def test_a_revoked_keys_row_takes_what_its_request_cost(db: AsyncSession) -> None:
    """Revoked while its request was under way: its row is there, and the request is
    added to it when it ends."""
    user_id = await an_account(db)
    _, row = await made(db, user_id)
    await db.commit()
    assert await keys.revoke(db, key_id=row.id, user_id=user_id, now=NOON)
    await db.commit()

    await keys.spent(db, key_id=row.id, credits=40)
    await db.commit()

    assert await sums(db) == {row.id: (40, 1)}


async def test_an_id_no_row_has_has_nothing_added_and_nothing_is_raised(
    db: AsyncSession,
) -> None:
    """As a key revoked before migration 0018 left, whose rows of the ledger name it
    still: no row is changed, and none is made."""
    user_id = await an_account(db)
    _, row = await made(db, user_id)
    await db.commit()

    await keys.spent(db, key_id=new_id(), credits=40)
    await db.commit()

    assert await sums(db) == {row.id: (0, 0)}


async def until_one_waits_for_a_lock(db: AsyncSession) -> None:
    """Until a transaction on this test's database waits for a lock another holds, as
    Postgres says. With a time limit: the test fails if none ever does."""
    async with asyncio.timeout(PATIENCE_S):
        while True:
            waiting = await db.scalar(
                text(
                    "SELECT count(DISTINCT pid) FROM pg_locks WHERE NOT granted AND pid IN"
                    " (SELECT pid FROM pg_stat_activity WHERE datname = current_database())"
                )
            )
            await db.commit()  # the next look starts from what the database has then
            if waiting == 1:
                return
            await asyncio.sleep(0.01)


async def test_two_requests_of_a_key_recorded_at_once_each_add_theirs(
    db: AsyncSession, migrated: str
) -> None:
    """The first has added and not yet committed, and holds the key's row; the second's
    add waits for it, and once the first is committed adds to what it left. A sum read
    here and written back would have the second write over the first."""
    user_id = await an_account(db)
    _, row = await made(db, user_id)
    await db.commit()
    engine = create_engine(migrated)
    try:
        open_session = create_session_factory(engine)
        async with open_session() as first, open_session() as second:
            await keys.spent(first, key_id=row.id, credits=40)
            adding = asyncio.create_task(keys.spent(second, key_id=row.id, credits=2))
            try:
                await until_one_waits_for_a_lock(db)
                waited = not adding.done()
                await first.commit()
                async with asyncio.timeout(PATIENCE_S):
                    await adding
                await second.commit()
            finally:
                adding.cancel()  # whatever happened: nothing is left waiting
                await first.rollback()
                await second.rollback()
    finally:
        await engine.dispose()

    assert waited
    assert await sums(db) == {row.id: (42, 2)}


async def test_a_key_is_recognized_with_what_it_has_spent(db: AsyncSession) -> None:
    """As its row has the sums, read in the statement that finds the key."""
    user_id = await an_account(db)
    key, row = await made(db, user_id)
    await db.commit()
    await keys.spent(db, key_id=row.id, credits=40)
    await keys.spent(db, key_id=row.id, credits=7)
    await db.commit()
    db.expunge_all()  # so that the key is read from its row, and not from this session

    holder = await keys.recognize(db, key, now=NOON)

    assert holder is not None
    assert (holder.spent_credits, holder.spent_requests) == (47, 2)
