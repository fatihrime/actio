"""The providers' budgets' counters, against a real Valkey server.

The examples pin down what a bucket means, with the figures of the free plans the
example models file states (ADR 0030), and some far larger. The property test then plays
random sequences of looks and adds, stamped in order and out of it, to the Lua script and
to buckets written the plain way, counted exactly, and holds the script's answers to
within its rounding to the microsecond.
"""

import asyncio
import math
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from fractions import Fraction

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from valkey.asyncio import Valkey

from actio.core.budget import (
    LATE_AT_MOST,
    Bucket,
    Budgets,
    BudgetsUnavailableError,
    Counts,
    Period,
)
from actio.core.resources import open_resources
from actio.core.settings import Settings

pytestmark = pytest.mark.anyio

NOON = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
NOTHING = timedelta(0)
MINUTE_MS = 60_000
DAY_MS = 86_400_000
MINUTE_US = 60_000_000
DAY_US = 86_400_000_000


def us(amount: int) -> timedelta:
    return timedelta(microseconds=amount)


def in_us(moment: datetime) -> int:
    """A moment as the script counts it: whole microseconds since 1970."""
    return (moment - EPOCH) // us(1)


def held_as(full_again: datetime, written_at: datetime) -> bytes:
    """What Valkey holds for a bucket: the moment it will be full again, and the moment
    it was last written at, in microseconds."""
    return f"{in_us(full_again)} {in_us(written_at)}".encode()


def bucket(
    size: int,
    period: Period = "minute",
    counts: Counts = "tokens",
    *,
    provider: str = "groq",
    model: str = "openai/gpt-oss-20b",
) -> Bucket:
    return Bucket(counts, period, provider, model, size)


@pytest.fixture
async def valkey(valkey_url: str) -> AsyncIterator[Valkey]:
    async with Valkey.from_url(valkey_url) as client:
        yield client


@pytest.fixture
def budgets(valkey: Valkey) -> Budgets:
    """Budgets whose keys no other test shares."""
    return Budgets(valkey, prefix=f"test-{uuid.uuid4().hex}")


# --- A bucket ---------------------------------------------------------------------------


def test_a_bucket_says_its_limit_in_words_and_in_its_key() -> None:
    tokens = bucket(7_200)
    requests = bucket(900, "day", "requests")

    assert (str(tokens), tokens.limit, tokens.period_ms) == (
        "tokens a minute",
        "tokens-a-minute",
        MINUTE_MS,
    )
    assert (str(requests), requests.limit, requests.period_ms) == (
        "requests a day",
        "requests-a-day",
        DAY_MS,
    )


@pytest.mark.parametrize(
    ("size", "provider", "model", "fault"),
    [
        (0, "groq", "m", "1 at the least"),
        (-5, "groq", "m", "1 at the least"),
        (5, "gr:oq", "m", "a provider's name"),
        (5, "", "m", "a provider's name"),
        (5, "groq", "", "of a model"),
    ],
)
def test_a_bucket_that_cant_be_counted_is_refused(
    size: int, provider: str, model: str, fault: str
) -> None:
    with pytest.raises(ValueError, match=fault):
        Bucket("tokens", "minute", provider, model, size)


async def test_a_key_names_the_limit_the_provider_and_the_model_last(valkey: Valkey) -> None:
    """Readable: they are names from the models file. A model's name may hold anything,
    a ':' too, and is last."""
    budgets = Budgets(valkey, prefix="actio:b")

    assert budgets.key(bucket(7_200)) == "actio:b:tokens-a-minute:groq:openai/gpt-oss-20b"
    assert (
        budgets.key(bucket(900, "day", "requests", provider="ollama", model="qwen3.5:4b"))
        == "actio:b:requests-a-day:ollama:qwen3.5:4b"
    )


async def test_the_api_and_the_worker_count_under_the_same_keys(
    settings: Settings, valkey: Valkey
) -> None:
    """Both build their budgets in `open_resources`, under the settings' prefix: what
    one process takes, another one finds taken."""
    rpm = bucket(27, counts="requests")

    async with open_resources(settings) as api, open_resources(settings) as worker:
        await api.budgets.add((rpm, 27), now=NOON)
        found = await worker.budgets.look((rpm, 1), now=NOON)

    key = f"{settings.valkey_prefix}:b:requests-a-minute:groq:openai/gpt-oss-20b"
    assert await valkey.exists(key) == 1
    assert found == [us(2_222_222)]
    await valkey.delete(key)


# --- What a bucket means ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("size", "then_one_waits_us"),
    [(27, 2_222_216), (13, 4_615_376)],
    ids=["27 of 30 a minute", "13 of 15 a minute"],
)
async def test_a_full_bucket_gives_its_whole_size_one_at_a_time_and_nothing_more(
    size: int, then_one_waits_us: int, budgets: Budgets
) -> None:
    """Each one moves the moment it is full again by its time to come back, rounded
    down: rounded up, the last one of a burst wouldn't fit. Of 27 a minute one is
    2,222,222.2 us, rounded down 27 times: the next waits 6 us less than one."""
    requests = bucket(size, counts="requests")
    for _ in range(size):
        assert await budgets.look((requests, 1), now=NOON) == [NOTHING]
        await budgets.add((requests, 1), now=NOON)

    assert await budgets.look((requests, 1), now=NOON) == [us(then_one_waits_us)]


@pytest.mark.parametrize(("size", "one_waits_us"), [(27, 2_222_222), (13, 4_615_384)])
async def test_a_full_bucket_gives_its_whole_size_at_once_and_nothing_more(
    size: int, one_waits_us: int, budgets: Budgets
) -> None:
    requests = bucket(size, counts="requests")

    assert await budgets.look((requests, size), now=NOON) == [NOTHING]
    await budgets.add((requests, size), now=NOON)

    assert await budgets.look((requests, 1), now=NOON) == [us(one_waits_us)]


async def test_what_is_left_fits_and_one_more_waits_for_what_it_lacks(budgets: Budgets) -> None:
    """5,000 of 7,200 taken: 2,200 are left. 3,000 lack 800, which take 6,666,666 us to
    come back at 120 a second."""
    tpm = bucket(7_200)
    await budgets.add((tpm, 5_000), now=NOON)

    assert await budgets.look((tpm, 2_200), now=NOON) == [NOTHING]
    [one_more] = await budgets.look((tpm, 2_201), now=NOON)
    assert NOTHING < one_more < us(10_000)
    assert await budgets.look((tpm, 3_000), now=NOON) == [us(800 * MINUTE_US // 7_200)]


async def test_more_than_a_bucket_holds_fits_it_only_when_full_and_waits_until_it_is(
    budgets: Budgets,
) -> None:
    tpm = bucket(7_200)

    assert await budgets.look((tpm, 7_500), now=NOON) == [NOTHING]
    await budgets.add((tpm, 5_000), now=NOON)

    assert await budgets.look((tpm, 7_500), now=NOON) == [us(41_666_666)]
    assert await budgets.look((tpm, 7_500), now=NOON + us(41_666_666)) == [NOTHING]


async def test_half_a_period_gives_half_a_bucket_back_and_a_bucket_holds_its_size_at_most(
    budgets: Budgets,
) -> None:
    tpm = bucket(7_200)
    await budgets.add((tpm, 7_200), now=NOON)
    half_a_minute = NOON + timedelta(seconds=30)

    assert await budgets.look((tpm, 3_600), now=half_a_minute) == [NOTHING]
    assert await budgets.look((tpm, 3_601), now=half_a_minute) > [NOTHING]

    a_week_later = NOON + timedelta(days=7)
    await budgets.add((tpm, 7_200), now=a_week_later)
    assert await budgets.look((tpm, 1), now=a_week_later) == [us(8_333)]


async def test_an_add_never_leaves_less_than_nothing(budgets: Budgets) -> None:
    """An answer longer than what was left is counted only as far as empty: half a
    minute later, half of the bucket is there again."""
    tpm = bucket(7_200)
    await budgets.add((tpm, 7_200), now=NOON)
    await budgets.add((tpm, 7_200), now=NOON)

    assert await budgets.look((tpm, 7_200), now=NOON) == [us(MINUTE_US)]
    assert await budgets.look((tpm, 3_600), now=NOON + timedelta(seconds=30)) == [NOTHING]


async def test_what_is_given_back_comes_back_and_no_more_than_was_taken(
    budgets: Budgets, valkey: Valkey
) -> None:
    """A request taken and given back leaves the bucket as it was. Giving back more
    than was taken leaves it full: no key."""
    tpm = bucket(7_200)
    await budgets.add((tpm, 5_000), now=NOON)
    before = await valkey.get(budgets.key(tpm))
    await budgets.add((tpm, 1_234), now=NOON)
    await budgets.add((tpm, -1_234), now=NOON)

    assert await valkey.get(budgets.key(tpm)) == before
    await budgets.add((tpm, -9_000), now=NOON)
    assert await valkey.exists(budgets.key(tpm)) == 0
    assert await budgets.look((tpm, 7_200), now=NOON) == [NOTHING]


async def test_a_look_writes_nothing(budgets: Budgets, valkey: Valkey) -> None:
    """No key appears for a bucket that is full, and a key's moments and time to live
    stay as they were, also when the look is judged at the moment the bucket was last
    written at, and when it takes the bucket for empty. A value of one number, as the
    script before this one wrote it, stays one."""
    full, taken = bucket(7_200), bucket(27, counts="requests")
    too_far = bucket(13, model="openai/gpt-oss-120b")
    await budgets.add((taken, 10), now=NOON)
    moment, alive_for = await valkey.get(budgets.key(taken)), await valkey.pttl(budgets.key(taken))
    far_away = str(int(NOON.timestamp() * 1000) + 10 * MINUTE_MS)
    await valkey.set(budgets.key(too_far), far_away)

    for now in (
        NOON,
        NOON - timedelta(seconds=30),
        NOON + timedelta(seconds=10),
        NOON + timedelta(days=1),
    ):
        await budgets.look((full, 1), (taken, 27), (too_far, 13), now=now)

    assert await valkey.exists(budgets.key(full)) == 0
    assert await valkey.get(budgets.key(taken)) == moment
    assert alive_for - 1_000 < await valkey.pttl(budgets.key(taken)) <= alive_for
    assert await valkey.get(budgets.key(too_far)) == far_away.encode()
    assert await valkey.pttl(budgets.key(too_far)) == -1  # still no time to live


async def test_several_buckets_in_one_look_each_wait_their_own(budgets: Budgets) -> None:
    """As a model's budget is looked at: a request from each bucket of requests, and the
    prompt's tokens from each bucket of tokens."""
    rpm, rpd = bucket(27, counts="requests"), bucket(900, "day", "requests")
    tpm, tpd = bucket(7_200), bucket(180_000, "day")
    await budgets.add((rpm, 27), (tpm, 5_000), now=NOON)

    waits = await budgets.look((rpm, 1), (rpd, 1), (tpm, 3_000), (tpd, 3_000), now=NOON)

    assert waits == [us(2_222_222), NOTHING, us(6_666_666), NOTHING]


async def test_a_bucket_of_225000_tokens_a_minute_counts(budgets: Budgets, valkey: Valkey) -> None:
    """3,750 tokens a second: more than one a millisecond, which the rate limiter's
    buckets can't hold. A take of 12,828 is full again 3,420,800 us later, and leaves
    212,172."""
    large = bucket(225_000, model="gemini-3.5-flash-lite", provider="gemini")
    await budgets.add((large, 12_828), now=NOON)

    assert await valkey.pttl(budgets.key(large)) <= 3_421
    assert await budgets.look((large, 212_172), now=NOON) == [NOTHING]
    assert await budgets.look((large, 225_000), now=NOON) == [us(3_420_800)]

    await budgets.add((large, 225_000), now=NOON)
    assert await budgets.look((large, 3_750), now=NOON) == [us(1_000_000)]
    assert await budgets.look((large, 3_750), now=NOON + us(1_000_000)) == [NOTHING]


FURTHER_THAN_EMPTY = {
    "two numbers, written beyond the bound": held_as(
        NOON + timedelta(minutes=11), NOON + timedelta(minutes=10)
    ),
    "one number, in milliseconds": str(in_us(NOON + timedelta(minutes=10)) // 1_000).encode(),
}


@pytest.mark.parametrize("stored", list(FURTHER_THAN_EMPTY.values()), ids=list(FURTHER_THAN_EMPTY))
async def test_a_stored_moment_further_away_than_an_empty_buckets_is_taken_for_empty(
    budgets: Budgets, valkey: Valkey, stored: bytes
) -> None:
    """A clock that ran ahead by ten minutes, and emptied the bucket then, closes it for
    a period at most, not until that moment: the moment it was written at is beyond the
    bound, so a call is judged at its own, where the bucket is taken for empty. So is
    one number, as the script before this one wrote it, which says no moment it was
    written at. An add stores it as empty, with its own moment."""
    tpm = bucket(7_200)
    await valkey.set(budgets.key(tpm), stored)

    assert await budgets.look((tpm, 1), (tpm, 7_200), now=NOON) == [us(8_333), us(MINUTE_US)]
    await budgets.add((tpm, 0), now=NOON)
    assert await valkey.get(budgets.key(tpm)) == held_as(NOON + timedelta(minutes=1), NOON)


async def test_adds_arriving_together_all_count(budgets: Budgets) -> None:
    """120 tokens of 7,200 a minute are a second's: no rounding between them."""
    tpm = bucket(7_200)

    await asyncio.gather(*(budgets.add((tpm, 120), now=NOON) for _ in range(40)))

    assert await budgets.look((tpm, 2_400), now=NOON) == [NOTHING]
    assert await budgets.look((tpm, 2_401), now=NOON) > [NOTHING]


# --- Large figures ----------------------------------------------------------------------


async def test_a_bucket_of_3600_requests_a_minute_gives_3600_and_nothing_more(
    budgets: Budgets,
) -> None:
    """A stated 4,000 a minute keeps 3,600: a request is 16,666.7 us of a minute, and
    moves the moment by 16,666 us, rounded down. 600 are taken at once first, 10 s to the
    microsecond, so that the key lives 10 s from the start: after one request alone it
    would live 17 ms, and a pause that long before the next would find the bucket full
    again. Then 3,000 one at a time: all fit, and the next waits for one less the 2,000
    us that 3,000 roundings down left, 14,666 us. In whole milliseconds a request moved
    the moment by 16 ms, and 125 more fit."""
    requests = bucket(3_600, counts="requests")
    await budgets.add((requests, 600), now=NOON)
    for _ in range(2_999):
        await budgets.add((requests, 1), now=NOON)

    last = await budgets.look((requests, 1), now=NOON)
    await budgets.add((requests, 1), now=NOON)

    assert last == [NOTHING]
    assert await budgets.look((requests, 1), now=NOON) == [us(14_666)]


@pytest.mark.parametrize(
    ("large", "half", "amount", "moved_us"),
    [
        (bucket(60_002, counts="requests"), 30_001, 1, 999),
        (bucket(27_000_000, provider="gemini", model="large"), 13_500_000, 300, 666),
    ],
    ids=["a request of 60,002 a minute", "300 tokens of 27,000,000 a minute"],
)
async def test_a_small_amount_of_a_large_bucket_is_counted(
    budgets: Budgets, large: Bucket, half: int, amount: int, moved_us: int
) -> None:
    """A stated 66,669 requests a minute keeps 60,002, of which one is 999.97 us; and of
    30,000,000 tokens a minute, 27,000,000 are kept, of which 300 are 666.7 us. In whole
    milliseconds neither moved the moment, and neither was counted. Half the bucket is
    taken first, so that its key lives half a minute, and how long until it is full
    again is read before the small amount and after it."""
    await budgets.add((large, half), now=NOON)
    [before] = await budgets.look((large, large.size), now=NOON)
    await budgets.add((large, amount), now=NOON)
    [after] = await budgets.look((large, large.size), now=NOON)

    assert (before, after - before) == (timedelta(seconds=30), us(moved_us))


async def test_an_amount_moves_the_moment_exactly_where_its_product_with_the_period_is_large(
    budgets: Budgets,
) -> None:
    """899,999 tokens a day, and a take of 787,471: 787,471 * 86,400,000,000 / 899,999 is
    just under 75,597,299,997 us, by 3/899,999 of one, and the moment moves by
    75,597,299,996, rounded down. The product is past 2^53, where Lua's numbers, doubles,
    are no longer whole to the unit: multiplied and divided in doubles, it comes out
    75,597,299,997."""
    tokens = bucket(899_999, "day")
    exact = 787_471 * DAY_US // 899_999
    assert 787_471 * DAY_US > 2**53
    assert math.floor(787_471 * float(DAY_US) / 899_999) == exact + 1

    await budgets.add((tokens, 787_471), now=NOON)

    assert await budgets.look((tokens, tokens.size), now=NOON) == [us(exact)]
    assert exact == 75_597_299_996


# --- Calls stamped before the moment their bucket was last written at ------------------


async def test_a_look_stamped_before_the_adds_served_sees_what_they_left(
    budgets: Budgets,
) -> None:
    """26 of 27 requests taken at noon, then a look for one more stamped 30 ms before
    noon, as a look's request arrived before requests whose adds reach the script first:
    judged at noon, where one is left, it fits. Judged at its own stamp, it would be told
    to wait 30 ms less the roundings for a request that is free."""
    requests = bucket(27, counts="requests")
    for _ in range(26):
        await budgets.add((requests, 1), now=NOON)

    assert await budgets.look((requests, 1), now=NOON - timedelta(milliseconds=30)) == [NOTHING]


@pytest.mark.parametrize(
    "early",
    [timedelta(milliseconds=30), timedelta(seconds=3), timedelta(seconds=30)],
    ids=["30 ms", "3 s", "30 s"],
)
async def test_a_look_stamped_before_an_empty_buckets_moment_is_told_the_wait_from_it(
    budgets: Budgets, early: timedelta
) -> None:
    """All 27 taken at noon, then a look for one more stamped before noon: told the wait
    from noon, as a look stamped at noon is, a request's 2,222,222 us less the 6 that 27
    roundings down left. Judged at its own stamp, the bucket would be taken for empty
    there, and the wait be a whole request's."""
    requests = bucket(27, counts="requests")
    for _ in range(27):
        await budgets.add((requests, 1), now=NOON)

    assert await budgets.look((requests, 1), now=NOON - early) == [us(2_222_216)]
    assert await budgets.look((requests, 1), now=NOON) == [us(2_222_216)]


@pytest.mark.parametrize(
    "early", [timedelta(milliseconds=30), timedelta(seconds=30)], ids=["30 ms", "30 s"]
)
async def test_an_add_stamped_before_its_buckets_moment_is_counted_at_that_moment(
    budgets: Budgets, valkey: Valkey, early: timedelta
) -> None:
    """26 of 27 requests taken at noon, then the 27th, stamped before noon, as what a
    request takes may reach the script after another one's: counted at noon, so nothing
    comes back with it, and the bucket keeps noon as the moment it was last written at.
    Judged at its own stamp, the bucket would be taken for empty there, and what comes
    back from there to noon would be free: 30 ms of a request, or half the bucket."""
    requests = bucket(27, counts="requests")
    for _ in range(26):
        await budgets.add((requests, 1), now=NOON)

    await budgets.add((requests, 1), now=NOON - early)

    assert await valkey.get(budgets.key(requests)) == held_as(NOON + us(59_999_994), NOON)
    assert await budgets.look((requests, 1), now=NOON) == [us(2_222_216)]


async def test_an_add_of_nothing_stamped_before_an_empty_buckets_moment_moves_nothing(
    budgets: Budgets, valkey: Valkey
) -> None:
    """All 27 taken at noon, then an add of nothing stamped 3 s before noon: the bucket
    is as it was. Judged at its own stamp, it moved the moment back by 3 s, less the
    roundings, and a request came back 3 s before its time."""
    requests = bucket(27, counts="requests")
    for _ in range(27):
        await budgets.add((requests, 1), now=NOON)
    held = await valkey.get(budgets.key(requests))

    await budgets.add((requests, 0), now=NOON - timedelta(seconds=3))

    assert held == held_as(NOON + us(59_999_994), NOON)
    assert await valkey.get(budgets.key(requests)) == held


async def test_what_is_given_back_by_an_add_stamped_before_its_buckets_moment_leaves_it_full(
    budgets: Budgets, valkey: Valkey
) -> None:
    """9 of 27 requests taken at noon, then given back by an add stamped 30 ms before
    noon, as a request that never reached its server is given back: judged at noon, it
    leaves the bucket full there, which takes no key. Asked whether it is full by the
    add's own stamp, the bucket would be taken for 30 ms short of it, and be written with
    a life of nothing, counted from noon, which the server refuses."""
    requests = bucket(27, counts="requests")
    await budgets.add((requests, 9), now=NOON)

    await budgets.add((requests, -9), now=NOON - timedelta(milliseconds=30))

    assert await valkey.exists(budgets.key(requests)) == 0
    assert await budgets.look((requests, 27), now=NOON) == [NOTHING]


@pytest.mark.parametrize(
    ("early", "wait"),
    [(LATE_AT_MOST, NOTHING), (LATE_AT_MOST + us(1), LATE_AT_MOST + us(1))],
    ids=["by the bound", "by a microsecond more"],
)
async def test_a_look_is_judged_at_a_buckets_moment_only_up_to_the_bound(
    budgets: Budgets, early: timedelta, wait: timedelta
) -> None:
    """450 of 900 requests a day taken at noon: the other 450 fit at noon. A look for
    them stamped as much as `LATE_AT_MOST` before noon is judged at noon, and they fit.
    Stamped earlier still, noon can't be this clock's, and the look is judged at its own
    stamp, where they come back only by noon."""
    rpd = bucket(900, "day", "requests")
    await budgets.add((rpd, 450), now=NOON)

    assert await budgets.look((rpd, 450), now=NOON - early) == [wait]


@pytest.mark.parametrize(
    ("early", "judged_at", "then_one_waits"),
    [
        (LATE_AT_MOST, NOON, timedelta(seconds=96)),
        (
            LATE_AT_MOST + us(1),
            NOON - LATE_AT_MOST - us(1),
            timedelta(seconds=96) - LATE_AT_MOST - us(1),
        ),
    ],
    ids=["by the bound", "by a microsecond more"],
)
async def test_an_add_is_judged_at_a_buckets_moment_only_up_to_the_bound(
    budgets: Budgets,
    valkey: Valkey,
    early: timedelta,
    judged_at: datetime,
    then_one_waits: timedelta,
) -> None:
    """450 of 900 requests a day taken at noon, then the other 450, stamped before noon.
    As much as `LATE_AT_MOST` before: judged at noon, they empty the bucket at noon, and
    a request more waits its 96 s from noon. Earlier still: judged at the add's own
    stamp, they empty it there, and a request comes back that much sooner."""
    rpd = bucket(900, "day", "requests")
    await budgets.add((rpd, 450), now=NOON)

    await budgets.add((rpd, 450), now=NOON - early)

    assert await valkey.get(budgets.key(rpd)) == held_as(judged_at + timedelta(days=1), judged_at)
    assert await budgets.look((rpd, 1), now=NOON) == [then_one_waits]


async def test_each_bucket_of_a_call_judges_it_at_its_own_moment(
    budgets: Budgets, valkey: Valkey
) -> None:
    """26 of 27 requests a minute taken at noon, and nothing of 7,200 tokens a minute,
    then an add of a request and 1,200 tokens stamped 30 ms before noon: the bucket of
    requests, last written at noon, judges it at noon, and the bucket of tokens, never
    written, at its own stamp."""
    rpm, tpm = bucket(27, counts="requests"), bucket(7_200)
    for _ in range(26):
        await budgets.add((rpm, 1), now=NOON)
    early = NOON - timedelta(milliseconds=30)

    await budgets.add((rpm, 1), (tpm, 1_200), now=early)

    assert [await valkey.get(budgets.key(b)) for b in (rpm, tpm)] == [
        held_as(NOON + us(59_999_994), NOON),
        held_as(early + timedelta(seconds=10), early),
    ]


async def test_a_bucket_written_as_one_number_is_read_as_its_moment_in_milliseconds(
    budgets: Budgets, valkey: Valkey
) -> None:
    """As the script before this one wrote a bucket: 2,400 of 7,200 tokens a minute taken
    at noon, full again 20 s later, as one number in milliseconds. It says no moment it
    was written at, so a call is judged at its own stamp, here 30 ms before noon: a look
    for the 4,800 left waits those 30 ms, and an add of 1,200 is counted from that
    moment, and writes the bucket with both, in microseconds."""
    tpm = bucket(7_200)
    in_ms = in_us(NOON + timedelta(seconds=20)) // 1_000
    await valkey.set(budgets.key(tpm), str(in_ms), px=20_000)
    early = NOON - timedelta(milliseconds=30)

    waits = await budgets.look((tpm, 4_800), now=early)
    await budgets.add((tpm, 1_200), now=early)

    assert waits == [us(30_000)]
    assert await valkey.get(budgets.key(tpm)) == held_as(NOON + timedelta(seconds=30), early)


# --- What Valkey holds ----------------------------------------------------------------


async def test_a_full_bucket_takes_no_key_and_a_key_expires_when_its_bucket_is_full(
    budgets: Budgets, valkey: Valkey
) -> None:
    """A key lives in whole milliseconds, rounded up: a take of 3 of 225,000 tokens a
    minute is 800 us, and its key lives 1 ms, where 0 is an error of the server's. It
    may be gone a millisecond later: whether it is there is not asserted."""
    tpm, large = bucket(7_200), bucket(225_000, provider="gemini", model="lite")

    await budgets.add((tpm, 3_600), now=NOON)
    half = await valkey.pttl(budgets.key(tpm))
    await budgets.add((tpm, 3_600), now=NOON)
    whole = await valkey.pttl(budgets.key(tpm))
    await budgets.add((tpm, -7_200), now=NOON)
    await budgets.add((large, 3), now=NOON)  # less than a millisecond's worth

    assert 29_000 < half <= 30_000
    assert 59_000 < whole <= 60_000
    assert await valkey.exists(budgets.key(tpm)) == 0
    assert await valkey.pttl(budgets.key(large)) <= 1  # -2 once it is gone


async def test_a_bucket_holds_two_moments_and_expires_at_the_first_counted_from_the_second(
    budgets: Budgets, valkey: Valkey
) -> None:
    """26 of 27 requests a minute taken at noon, then the 27th, stamped 30 s before noon
    and judged at noon: the bucket is full again a minute after noon, and its key expires
    then, counted from noon and not from the add's own stamp, from which it would be a
    minute and a half."""
    requests = bucket(27, counts="requests")
    for _ in range(26):
        await budgets.add((requests, 1), now=NOON)

    await budgets.add((requests, 1), now=NOON - timedelta(seconds=30))

    assert await valkey.get(budgets.key(requests)) == held_as(NOON + us(59_999_994), NOON)
    assert 59_000 < await valkey.pttl(budgets.key(requests)) <= 60_000


async def test_the_script_is_sent_again_after_valkey_forgets_it(
    budgets: Budgets, valkey: Valkey
) -> None:
    tpm = bucket(7_200)
    await budgets.add((tpm, 7_200), now=NOON)
    await valkey.script_flush()  # what a restart does

    assert await budgets.look((tpm, 1), now=NOON) == [us(8_333)]


async def test_an_unreachable_valkey_is_said_not_guessed_around() -> None:
    async with Valkey.from_url("valkey://127.0.0.1:1/0") as nowhere:  # nothing listens there
        budgets = Budgets(nowhere)

        with pytest.raises(BudgetsUnavailableError):
            await budgets.look((bucket(7_200), 1), now=NOON)
        with pytest.raises(BudgetsUnavailableError):
            await budgets.add((bucket(7_200), 1), now=NOON)
        # Nothing to count asks Valkey nothing.
        assert await budgets.look(now=NOON) == []
        await budgets.add(now=NOON)


async def test_a_look_is_for_an_amount_of_nothing_or_more(budgets: Budgets) -> None:
    with pytest.raises(ValueError, match="0 or more"):
        await budgets.look((bucket(7_200), -1), now=NOON)


# --- The script against the plain definition ------------------------------------------


LATE_US = LATE_AT_MOST // us(1)


def period_us(bucket: Bucket) -> int:
    return bucket.period_ms * 1_000


class PlainBuckets:
    """Token buckets as they are usually described, to test the script against.

    Each holds a level, from nothing to its size, which grows steadily, by its size over
    its period, as of the moment it was last written at. An amount is taken from the
    level, or given back to it, no further than empty and no further than full. It fits
    when the level holds it, or, when it is larger than the size, when the bucket is
    full. All of it in fractions, exactly, and every moment in microseconds.

    A bucket whose last add left it short of full, at a moment later than a call's stamp
    by no more than `LATE_AT_MOST`, judges the call at that moment; otherwise at the
    stamp. A bucket that an add left full says no moment it was written at, as the
    script's has no key, and is full at whatever moment it is asked from then on. From a
    stamp further back than the bound the level can come out below nothing: it is empty
    then.

    The script keeps a bucket as the moment it is full again, in whole microseconds, and
    rounds each amount it adds to a microsecond: by less than one each time, either way.
    So it may be off from this by less than a microsecond for each add since the bucket
    was surely full, and less than one more for a look's own rounding (`slack`). The
    count starts over only at an add judged at a moment where this bucket is over full by
    at least the count, in microseconds: the script's is full then too, and the add writes
    it anew. Never at a look, which writes nothing: a call stamped behind the look finds
    the script's bucket as rounded as it was."""

    def __init__(self) -> None:
        self._held: dict[Bucket, tuple[Fraction, int]] = {}  # level, as of when written
        self._full_since: dict[Bucket, int] = {}  # the moment an add left it full at
        self._rounded: dict[Bucket, int] = {}  # adds since it was surely full

    def written_at(self, bucket: Bucket) -> int | None:
        """The moment the bucket was last written at, unless that add left it full."""
        held = self._held.get(bucket)
        return None if held is None else held[1]

    def look(self, amounts: list[tuple[Bucket, int]], now_us: int) -> list[Fraction]:
        """For each bucket, the microseconds until its amount fits it, 0 when it does,
        from the moment it judges the look at."""
        waits = []
        for bucket, amount in amounts:
            short = min(amount, bucket.size) - self._level(bucket, self._judged(bucket, now_us))
            waits.append(max(Fraction(0), short * period_us(bucket) / bucket.size))
        return waits

    def add(self, amounts: list[tuple[Bucket, int]], now_us: int) -> list[tuple[int, Fraction]]:
        """Take each amount from its bucket, or give it back. For each bucket, the moment
        it judged the add at, and the microseconds from then until it is full."""
        written = []
        for bucket, amount in amounts:
            judged = self._judged(bucket, now_us)
            size, period = Fraction(bucket.size), period_us(bucket)
            # Full for as long as the script's moment may be off: the script's bucket is
            # full too, and the add writes it anew. The two are the same again.
            if self._full_for(bucket, judged) >= self._rounded.get(bucket, 0):
                self._rounded[bucket] = 0
            level = min(size, max(Fraction(0), self._level(bucket, judged) - amount))
            if level == size:
                # Left full: no moment it was written at is kept, as the script keeps no key.
                self._held.pop(bucket, None)
                self._full_since[bucket] = judged
            else:
                self._held[bucket] = (level, judged)
            self._rounded[bucket] = self._rounded.get(bucket, 0) + 1
            written.append((judged, (size - level) * period / size))
        return written

    def slack(self, bucket: Bucket) -> int:
        """How many microseconds the script's wait may be off from this one's: less than
        this."""
        return self._rounded.get(bucket, 0) + 1

    def _judged(self, bucket: Bucket, now_us: int) -> int:
        written = self.written_at(bucket)
        if written is not None and 0 < written - now_us <= LATE_US:
            return written
        return now_us

    def _full_for(self, bucket: Bucket, at_us: int) -> Fraction:
        """For how many microseconds the bucket has been full at a moment: less than
        nothing while it isn't yet, or at a moment before the add that left it full, and
        nothing for one never written."""
        held = self._held.get(bucket)
        if held is None:
            return Fraction(at_us - self._full_since.get(bucket, at_us))
        level, as_of = held
        return at_us - as_of - (bucket.size - level) * period_us(bucket) / bucket.size

    def _level(self, bucket: Bucket, at_us: int) -> Fraction:
        """The level at a moment: grown, or shrunk back, from the last write that left
        the bucket short of full, no further than full and no further than empty."""
        held = self._held.get(bucket)
        if held is None:
            return Fraction(bucket.size)
        level, as_of = held
        grown = level + Fraction((at_us - as_of) * bucket.size, period_us(bucket))
        return min(Fraction(bucket.size), max(Fraction(0), grown))


BUCKETS = (
    bucket(27, counts="requests"),
    bucket(13, counts="requests", provider="gemini", model="gemini-3.5-flash-lite"),
    bucket(7_200),
    bucket(225_000, provider="gemini", model="gemini-3.5-flash-lite"),
    bucket(900, "day", "requests"),
    bucket(180_000, "day"),
    bucket(3_600, counts="requests", provider="large", model="many"),
    bucket(27_000_000, provider="large", model="many"),
)
"""Every period is a minute or longer, as the providers' are. The last two are figures
far larger than a free plan's, which whole milliseconds counted wrong: a request of the
first as 16 ms where it is 16.7, and a token of the second as nothing."""

NEAR_FULL_US = 10_001_000
"""How near to full an add may leave a bucket, 10 s and a millisecond, and stamps still go
back behind it.

A key expires in real time, while the test's clock is moved by hand. An add that leaves a
bucket this near to full, or full, sets a floor a millisecond after that, from the moment
it was judged at, and no later stamp of the example goes before the floor, nor the
clock: by then that bucket is full in the script, whether its key is there or not, and
over full in the plain buckets by more than the script may be off. Before it, a key that
lives milliseconds may be gone, or not, when a call stamped behind its bucket's full
moment comes, so that the script's answer would depend on real time; and the two could
disagree, by their roundings, on whether the bucket is exactly full, and so on whether it
says the moment it was written at, and judge a call stamped behind that moment up to the
bound apart. An add that leaves a bucket further from full writes a key that lives this
long or longer, and an example takes far less in real time: so a stamp may go back behind
it, on both sides of the bound, until a later add, of any bucket of the example, sets a
floor past it."""

ADVANCES_US = st.one_of(
    st.just(0),
    st.integers(0, 1_000_000),
    st.sampled_from(
        [1, 8_333, 2_222_222, 4_615_384, 30_000_000, 59_999_999, 60_000_000, 60_000_001, DAY_US]
    ),
    st.integers(0, 2 * DAY_US),
)
# How much earlier than the clock a call is stamped, nothing at some of the steps: as the
# calls of a burst reach the script in another order than they were stamped in, and as a
# caller's clock behind the others' stamps them, on both sides of the bound.
EARLIER_US = st.one_of(
    st.just(0),
    st.integers(1, 1_000_000),
    st.sampled_from([LATE_US - 1, LATE_US, LATE_US + 1, 3_600_000_000, 30 * DAY_US]),
    st.integers(1, 2 * LATE_US),
)
# Or how much earlier than the moment one of its buckets was last written at, which a
# stamp drawn from the clock alone reaches too seldom.
BEHIND_US = st.sampled_from(
    [1, 30, 2_000, 30_000, 3_000_000, LATE_US - 1, LATE_US, LATE_US + 1, 2 * LATE_US]
)


def _amounts(
    operation: str, chosen: tuple[Bucket, ...]
) -> st.SearchStrategy[list[tuple[Bucket, int]]]:
    """Up to three of the chosen buckets, each with an amount: up to twice its size, and,
    for an add, as much given back; or up to a quarter of it, taken or given back, which
    leaves a bucket neither full nor nearly so more often, so that calls can be stamped
    behind its write."""

    def amount(b: Bucket) -> st.SearchStrategy[int]:
        part = max(1, b.size // 4)
        if operation == "look":
            return st.one_of(
                st.integers(0, 2 * b.size), st.integers(0, part), st.sampled_from([0, 1, b.size])
            )
        return st.one_of(
            st.integers(-2 * b.size, 2 * b.size),
            st.integers(1, part),
            st.integers(-part, -1),
            st.sampled_from([0, 1, -1, b.size, -b.size]),
        )

    def each(asked: list[Bucket]) -> st.SearchStrategy[list[tuple[Bucket, int]]]:
        return st.tuples(*(st.tuples(st.just(b), amount(b)) for b in asked)).map(list)

    return st.lists(st.sampled_from(chosen), min_size=1, max_size=3, unique=True).flatmap(each)


type Step = tuple[int, int, int | None, str, list[tuple[Bucket, int]]]
"""How far the clock moves on, how much earlier than it the call is stamped, or how much
earlier than the moment one of its buckets was last written at, the operation, and the
amounts."""


def _steps(chosen: list[Bucket]) -> st.SearchStrategy[list[Step]]:
    return st.lists(
        st.sampled_from(["look", "add"]).flatmap(
            lambda operation: st.tuples(
                ADVANCES_US,
                EARLIER_US,
                st.none() | BEHIND_US,
                st.just(operation),
                _amounts(operation, tuple(chosen)),
            )
        ),
        min_size=20,
        max_size=60,
    )


# An example draws its buckets first, one to three, and asks them in 20 steps or more.
# With each step's buckets drawn from all eight, and fewer steps, a step was seldom of a
# bucket written before and left short of full, and the rule was seldom reached (ADR
# 0030, revision of 2026-12-03, "Measured").
STEPS = st.lists(st.sampled_from(BUCKETS), min_size=1, max_size=3, unique=True).flatmap(_steps)


@settings(deadline=None)  # an example is up to 61 round trips to a server: no fixed time
@given(steps=STEPS)
def test_the_script_agrees_with_plain_token_buckets(valkey_url: str, steps: list[Step]) -> None:
    async def play() -> None:
        async with Valkey.from_url(valkey_url) as client:
            budgets = Budgets(client, prefix=f"test-{uuid.uuid4().hex}")
            plain = PlainBuckets()
            clock_us = floor_us = 0  # from noon; the clock is never behind the floor

            async def agree(amounts: list[tuple[Bucket, int]], at_us: int) -> None:
                answers = await budgets.look(*amounts, now=NOON + us(at_us))
                expected = plain.look(amounts, at_us)
                for (bucket, _), answer, wait in zip(amounts, answers, expected, strict=True):
                    assert abs(answer // us(1) - wait) < plain.slack(bucket), (bucket, wait)

            try:
                for advance_us, earlier_us, behind_us, operation, amounts in steps:
                    clock_us += advance_us
                    stamp_us = clock_us - earlier_us
                    written = [w for b, _ in amounts if (w := plain.written_at(b)) is not None]
                    if behind_us is not None and written:
                        stamp_us = written[0] - behind_us
                    stamp_us = max(stamp_us, floor_us)
                    if operation == "add":
                        await budgets.add(*amounts, now=NOON + us(stamp_us))
                        for judged_us, to_full_us in plain.add(amounts, stamp_us):
                            if to_full_us < NEAR_FULL_US:
                                floor_us = max(floor_us, judged_us + NEAR_FULL_US + 1_000)
                        clock_us = max(clock_us, floor_us)
                    else:
                        await agree(amounts, stamp_us)
                # How far from full each bucket ended, which says what the last adds did.
                await agree([(b, b.size) for b in BUCKETS], clock_us)
            finally:
                await client.delete(*(budgets.key(b) for b in BUCKETS))

    started = time.monotonic()
    asyncio.run(play())
    # What `NEAR_FULL_US` rests on: an example takes far less than that in real time.
    assert time.monotonic() - started < NEAR_FULL_US // 1_000_000
