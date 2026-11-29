"""What one subject has under way at once (ADR 0040), against a real Valkey server.

The examples pin down each line of the rule: the leases, their renewal and their end, a
holder told again, a refusal, a place given back, a number made smaller, and what Valkey
holds. The property test then plays random sequences of takes, renewals and give-backs,
of several holders and two subjects, to the Lua script and to places kept the plain way,
and requires the same answer, and the same sets, at every step.
"""

import asyncio
import hashlib
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from valkey.asyncio import Valkey

from actio.core.at_once import AtOnce, AtOnceUnavailableError, Place
from actio.core.resources import open_resources
from actio.core.settings import Settings

pytestmark = pytest.mark.anyio

NOON = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
NOON_MS = int(NOON.timestamp()) * 1000
MINUTE = timedelta(minutes=1)
LIMIT = "completions-key"


def ms(amount: int) -> timedelta:
    return timedelta(milliseconds=amount)


def place(holder: str, subject: str = "key-1", name: str = LIMIT) -> Place:
    return Place(name, subject, holder)


@pytest.fixture
async def valkey(valkey_url: str) -> AsyncIterator[Valkey]:
    async with Valkey.from_url(valkey_url) as client:
        yield client


@pytest.fixture
def at_once(valkey: Valkey) -> AtOnce:
    """Places whose keys no other test shares."""
    return AtOnce(valkey, prefix=f"test-{uuid.uuid4().hex}")


async def held(
    valkey: Valkey, at_once: AtOnce, subject: str = "key-1", name: str = LIMIT
) -> dict[str, int]:
    """The holders that have a place, each with the moment its lease runs out, in
    milliseconds, as Valkey holds them."""
    found = await valkey.zrange(at_once.key(place("", subject, name)), 0, -1, withscores=True)
    return {member.decode(): int(score) for member, score in found}


async def taken(at_once: AtOnce, *holders: str, at_most: int, now: datetime = NOON) -> list[bool]:
    """Whether each of `holders` was given its place, one after the other, for a minute."""
    return [
        await at_once.take(place(holder), at_most=at_most, held_for=MINUTE, now=now)
        for holder in holders
    ]


# --- The rule -------------------------------------------------------------------------


async def test_a_place_is_given_while_fewer_than_the_number_are_held_and_a_refusal_keeps_nothing(
    at_once: AtOnce, valkey: Valkey
) -> None:
    assert await taken(at_once, "a", "b", "c", "d", "e", at_most=3) == [True] * 3 + [False] * 2

    assert await held(valkey, at_once) == dict.fromkeys("abc", NOON_MS + 60_000)


async def test_a_lease_holds_until_its_last_millisecond_and_is_free_at_its_end(
    at_once: AtOnce, valkey: Valkey
) -> None:
    """Nobody renewed it, as a process that died leaves it: it is dropped by the next
    take at its end or after."""
    assert await taken(at_once, "a", at_most=1) == [True]

    before = await taken(at_once, "b", at_most=1, now=NOON + MINUTE - ms(1))
    at_its_end = await taken(at_once, "b", at_most=1, now=NOON + MINUTE)

    assert (before, at_its_end) == ([False], [True])
    assert await held(valkey, at_once) == {"b": NOON_MS + 120_000}


async def test_a_renewal_holds_a_lease_for_its_length_from_then(at_once: AtOnce) -> None:
    """Renewed at 45 s, a minute's lease is held until 105 s."""
    assert await taken(at_once, "a", at_most=1) == [True]

    await at_once.keep(place("a"), held_for=MINUTE, now=NOON + timedelta(seconds=45))

    assert await taken(at_once, "b", at_most=1, now=NOON + MINUTE) == [False]
    assert await taken(at_once, "b", at_most=1, now=NOON + timedelta(seconds=105) - ms(1)) == [
        False
    ]
    assert await taken(at_once, "b", at_most=1, now=NOON + timedelta(seconds=105)) == [True]


async def test_a_holder_told_again_takes_no_second_place_and_its_lease_is_renewed(
    at_once: AtOnce, valkey: Valkey
) -> None:
    assert await taken(at_once, "a", at_most=2) == [True]

    again = await taken(at_once, "a", at_most=2, now=NOON + timedelta(seconds=10))
    others = await taken(at_once, "b", "c", at_most=2, now=NOON + timedelta(seconds=10))

    assert (again, others) == ([True], [True, False])
    assert await held(valkey, at_once) == {"a": NOON_MS + 70_000, "b": NOON_MS + 70_000}


async def test_a_holder_with_its_place_is_told_so_also_when_the_number_is_reached(
    at_once: AtOnce,
) -> None:
    assert await taken(at_once, "a", "b", at_most=2) == [True, True]

    assert await taken(at_once, "a", "c", at_most=2) == [True, False]


async def test_a_renewal_adds_a_lease_that_is_missing_whatever_is_held(
    at_once: AtOnce, valkey: Valkey
) -> None:
    """As after a Valkey that lost everything: the next take knows nothing of the three
    under way, and after their next renewal the set holds all four, and a fifth is
    refused."""
    assert await taken(at_once, "a", "b", "c", at_most=3) == [True] * 3
    await valkey.delete(at_once.key(place("a")))
    later = NOON + timedelta(seconds=15)

    after_the_loss = await taken(at_once, "d", at_most=3, now=later)
    for holder in "abc":
        await at_once.keep(place(holder), held_for=MINUTE, now=later)

    assert after_the_loss == [True]
    assert await held(valkey, at_once) == dict.fromkeys("abcd", NOON_MS + 75_000)
    assert await taken(at_once, "e", at_most=3, now=later) == [False]


async def test_a_place_given_back_lets_one_more_in_and_given_back_again_changes_nothing(
    at_once: AtOnce, valkey: Valkey
) -> None:
    assert await taken(at_once, "a", "b", at_most=1) == [True, False]

    await at_once.give_back(place("a"))
    let_in = await taken(at_once, "b", at_most=1)
    await at_once.give_back(place("a"))

    assert let_in == [True]
    assert await held(valkey, at_once) == {"b": NOON_MS + 60_000}


async def test_a_smaller_number_keeps_what_is_under_way_and_lets_nothing_in_until_below_it(
    at_once: AtOnce, valkey: Valkey
) -> None:
    assert await taken(at_once, "a", "b", "c", at_most=3) == [True] * 3

    refused = await taken(at_once, "d", at_most=1)
    await at_once.give_back(place("a"))
    await at_once.give_back(place("b"))
    still_refused = await taken(at_once, "d", at_most=1)
    await at_once.give_back(place("c"))
    let_in = await taken(at_once, "d", at_most=1)

    assert (refused, still_refused, let_in) == ([False], [False], [True])
    assert await held(valkey, at_once) == {"d": NOON_MS + 60_000}


async def test_two_subjects_and_two_limits_names_are_counted_apart(
    at_once: AtOnce, valkey: Valkey
) -> None:
    assert await taken(at_once, "a", at_most=1) == [True]

    another_subject = await at_once.take(
        place("b", subject="key-2"), at_most=1, held_for=MINUTE, now=NOON
    )
    another_limit = await at_once.take(
        place("c", name="other-limit"), at_most=1, held_for=MINUTE, now=NOON
    )

    assert (another_subject, another_limit) == (True, True)
    assert await taken(at_once, "d", at_most=1) == [False]
    assert await held(valkey, at_once) == {"a": NOON_MS + 60_000}
    assert await held(valkey, at_once, subject="key-2") == {"b": NOON_MS + 60_000}
    assert await held(valkey, at_once, name="other-limit") == {"c": NOON_MS + 60_000}


async def test_places_taken_at_one_moment_are_no_more_than_the_number(
    at_once: AtOnce, valkey: Valkey
) -> None:
    """Fifty gathered at seven allowed: seven have a place, and nobody else."""
    holders = [f"request-{n}" for n in range(50)]

    answers = await asyncio.gather(
        *(at_once.take(place(h), at_most=7, held_for=MINUTE, now=NOON) for h in holders)
    )

    assert sum(answers) == 7
    assert sorted(await held(valkey, at_once)) == sorted(
        h for h, answer in zip(holders, answers, strict=True) if answer
    )


# --- What Valkey holds ----------------------------------------------------------------


async def test_a_set_is_named_by_its_limit_and_a_hash_of_its_subject_alone(
    valkey: Valkey,
) -> None:
    """What is counted is readable; for whom is not."""
    at_once = AtOnce(valkey, prefix="actio:ao")
    subject = "0190e3c2-1d4b-7a6e-8f00-3c5d2a1b4e6f"

    key = at_once.key(Place(LIMIT, subject, "a request"))

    assert key == f"actio:ao:{LIMIT}:{hashlib.sha256(subject.encode()).hexdigest()[:32]}"
    assert subject not in key
    assert subject.replace("-", "") not in key
    assert "a request" not in key


async def test_a_set_expires_a_leases_length_after_its_last_lease_and_is_no_key_once_empty(
    at_once: AtOnce, valkey: Valkey
) -> None:
    key = at_once.key(place("a"))
    assert await taken(at_once, "a", at_most=2) == [True]
    after_the_take = await valkey.pttl(key)

    await at_once.keep(place("a"), held_for=2 * MINUTE, now=NOON)
    after_the_renewal = await valkey.pttl(key)
    await at_once.give_back(place("a"))

    assert 59_000 < after_the_take <= 60_000
    assert 119_000 < after_the_renewal <= 120_000
    assert await valkey.exists(key) == 0


async def test_a_place_given_back_where_nothing_is_held_leaves_no_key(
    at_once: AtOnce, valkey: Valkey
) -> None:
    await at_once.give_back(place("a"))

    assert await valkey.exists(at_once.key(place("a"))) == 0


async def test_the_script_is_sent_again_after_valkey_forgets_it(
    at_once: AtOnce, valkey: Valkey
) -> None:
    assert await taken(at_once, "a", at_most=1) == [True]
    await valkey.script_flush()  # what a restart does

    assert await taken(at_once, "b", at_most=1) == [False]


async def test_the_apis_processes_count_under_one_prefix(
    settings: Settings, valkey: Valkey
) -> None:
    """Built once in `open_resources`, under the settings' prefix: what one process takes,
    another one finds taken."""
    first = Place(LIMIT, "key-1", "a request")

    async with open_resources(settings) as one, open_resources(settings) as another:
        assert await one.at_once.take(first, at_most=1, held_for=MINUTE, now=NOON)
        refused = await another.at_once.take(
            Place(LIMIT, "key-1", "another request"), at_most=1, held_for=MINUTE, now=NOON
        )
        key = one.at_once.key(first)

    hashed = hashlib.sha256(b"key-1").hexdigest()[:32]
    assert key == f"{settings.valkey_prefix}:ao:{LIMIT}:{hashed}"
    assert refused is False
    assert await valkey.exists(key) == 1
    await valkey.delete(key)


async def test_an_unreachable_valkey_is_said_from_each_call() -> None:
    async with Valkey.from_url("valkey://127.0.0.1:1/0") as nowhere:  # nothing listens there
        at_once = AtOnce(nowhere)

        with pytest.raises(AtOnceUnavailableError):
            await at_once.take(place("a"), at_most=1, held_for=MINUTE, now=NOON)
        with pytest.raises(AtOnceUnavailableError):
            await at_once.keep(place("a"), held_for=MINUTE, now=NOON)
        with pytest.raises(AtOnceUnavailableError):
            await at_once.give_back(place("a"))


@pytest.mark.parametrize("name", ["", "Completions", "completions:key", "a" * 33])
def test_a_limits_name_is_lower_case_letters_digits_and_dashes(name: str) -> None:
    """It is part of a key's name in Valkey, which is split at ':'."""
    with pytest.raises(ValueError, match="a limit's name"):
        Place(name, "key-1", "a request")


# --- The script against the plain definition ------------------------------------------


class PlainPlaces:
    """Places under way as they are usually described, to test the script against: for
    each limit and subject, its holders, each with the moment its lease runs out, in
    whole milliseconds. Every number is whole, so the two must agree exactly.

    A take drops the leases that ran out at its moment or before, then gives the holder
    its place: the one it has, renewed, or one more while fewer than the number are
    held. A renewal writes the holder's lease, whatever is held; giving back removes
    it."""

    def __init__(self) -> None:
        self._held: dict[tuple[str, str], dict[str, int]] = {}

    def take(self, place: Place, at_most: int, held_for_ms: int, now_ms: int) -> bool:
        leases = self.of(place)
        for holder in [holder for holder, ends in leases.items() if ends <= now_ms]:
            del leases[holder]
        if place.holder not in leases and len(leases) >= at_most:
            return False
        leases[place.holder] = now_ms + held_for_ms
        return True

    def keep(self, place: Place, held_for_ms: int, now_ms: int) -> None:
        self.of(place)[place.holder] = now_ms + held_for_ms

    def give_back(self, place: Place) -> None:
        self.of(place).pop(place.holder, None)

    def of(self, place: Place) -> dict[str, int]:
        """The leases of `place`'s limit and subject."""
        return self._held.setdefault((place.name, place.subject), {})


SUBJECTS = ("key-1", "key-2")

# A lease is a minute or longer: a set's key expires in real time, a lease's length after
# its last lease, and must not while an example that takes milliseconds is still playing.
HELD_FOR_MS = st.sampled_from([60_000, 90_000])
ADVANCES_MS = st.one_of(
    st.just(0),
    st.integers(0, 1_000),
    st.sampled_from([59_999, 60_000, 60_001, 89_999, 90_000]),
    st.integers(0, 200_000),
)
STEPS = st.lists(
    st.tuples(
        ADVANCES_MS,
        st.sampled_from(["take", "keep", "give_back"]),
        st.sampled_from(SUBJECTS),
        st.sampled_from(["r1", "r2", "r3", "r4", "r5"]),
        st.integers(1, 3),  # the number, for a take
        HELD_FOR_MS,
    ),
    min_size=1,
    max_size=60,
)

type Step = tuple[int, str, str, str, int, int]


@settings(deadline=None)  # an example is up to 180 round trips to a server: no fixed time
@given(steps=STEPS)
def test_the_script_agrees_with_places_kept_the_plain_way(
    valkey_url: str, steps: list[Step]
) -> None:
    async def play() -> None:
        async with Valkey.from_url(valkey_url) as client:
            at_once = AtOnce(client, prefix=f"test-{uuid.uuid4().hex}")
            plain = PlainPlaces()
            elapsed_ms = 0
            try:
                for advance_ms, operation, subject, holder, at_most, held_for_ms in steps:
                    elapsed_ms += advance_ms
                    now = NOON + ms(elapsed_ms)
                    asked = Place(LIMIT, subject, holder)
                    match operation:
                        case "take":
                            answer = await at_once.take(
                                asked, at_most=at_most, held_for=ms(held_for_ms), now=now
                            )
                            expected = plain.take(asked, at_most, held_for_ms, NOON_MS + elapsed_ms)
                            assert answer == expected
                        case "keep":
                            await at_once.keep(asked, held_for=ms(held_for_ms), now=now)
                            plain.keep(asked, held_for_ms, NOON_MS + elapsed_ms)
                        case _:
                            await at_once.give_back(asked)
                            plain.give_back(asked)
                    for each in SUBJECTS:
                        found = await held(client, at_once, subject=each)
                        assert found == plain.of(Place(LIMIT, each, "")), each
            finally:
                await client.delete(*(at_once.key(Place(LIMIT, s, "")) for s in SUBJECTS))

    started = time.monotonic()
    asyncio.run(play())
    # What the leases' length rests on: an example takes far less than that in real time.
    assert time.monotonic() - started < 60
