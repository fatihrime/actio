"""The rate limiter, against a real Valkey server.

The examples pin down what a limit means, and what a call says it left of each bucket.
The property test then plays random sequences of attempts, stamped in order and out of
it, to the Lua script and to token buckets written the plain way, and requires the same
answer at every step, and the same said of every bucket.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from valkey.asyncio import Valkey

from actio.core.rate_limit import (
    LATE_AT_MOST,
    Charged,
    Left,
    LimiterUnavailableError,
    Rate,
    RateLimiter,
    Take,
)

pytestmark = pytest.mark.anyio

NOON = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
NOTHING = timedelta(0)
THREE_A_MINUTE = Rate.parse("3/minute")  # one token back every 20 seconds
TWENTY_A_MINUTE = Rate.parse("20/minute")  # one token back every 3 seconds
ONE_AN_HOUR = Rate.parse("1/hour")


def seconds(amount: float) -> timedelta:
    return timedelta(seconds=amount)


def logins(subject: str, rate: Rate = THREE_A_MINUTE) -> Take:
    return Take("logins", subject, rate)


def burst(subject: str) -> Take:
    """A bucket of 20, the end-to-end stack's pace for an API key."""
    return Take("burst", subject, TWENTY_A_MINUTE)


def ms(moment: datetime) -> int:
    return (moment - EPOCH) // timedelta(milliseconds=1)


def held_as(full_again: datetime, written_at: datetime) -> bytes:
    """What Valkey holds for a bucket: the moment it will be full again, and the moment
    it was last written at, in milliseconds."""
    return f"{ms(full_again)} {ms(written_at)}".encode()


@pytest.fixture
async def valkey(valkey_url: str) -> AsyncIterator[Valkey]:
    async with Valkey.from_url(valkey_url) as client:
        yield client


@pytest.fixture
def limiter(valkey: Valkey) -> RateLimiter:
    """A limiter whose keys no other test shares."""
    return RateLimiter(valkey, prefix=f"test-{uuid.uuid4().hex}")


# --- Writing a rate -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "count", "interval_ms"),
    [
        ("30/hour", 30, 120_000),
        ("3/day", 3, 28_800_000),
        ("1/second", 1, 1_000),
        ("1000/second", 1000, 1),
        (" 10/minute ", 10, 6_000),
        ("7/hour", 7, 514_285),  # rounded down: never slower than what was written
    ],
)
def test_a_rate_is_written_as_a_count_per_unit(text: str, count: int, interval_ms: int) -> None:
    rate = Rate.parse(text)

    assert rate.count == count
    assert rate.interval_ms == interval_ms
    assert str(rate) == text.strip()


@pytest.mark.parametrize(
    "text",
    ["", "30", "30/", "/hour", "0/hour", "-1/hour", "1.5/hour", "30 / hour", "30/hours", "30/week"],
)
def test_a_rate_written_any_other_way_is_refused(text: str) -> None:
    with pytest.raises(ValueError, match="must look like 30/hour"):
        Rate.parse(text)


def test_a_rate_is_at_most_one_per_millisecond() -> None:
    with pytest.raises(ValueError, match="at most one per millisecond"):
        Rate.parse("1001/second")


def test_a_limits_name_is_plain_because_it_becomes_part_of_a_key() -> None:
    with pytest.raises(ValueError, match="a limit's name"):
        Take("logins:*", "x", THREE_A_MINUTE)


# --- What a limit means ---------------------------------------------------------------


async def test_a_burst_fits_and_the_next_attempt_waits_for_a_token(limiter: RateLimiter) -> None:
    for _ in range(3):
        assert await limiter.spend(logins("a"), now=NOON) == NOTHING

    assert await limiter.spend(logins("a"), now=NOON) == seconds(20)


async def test_one_token_comes_back_every_interval(limiter: RateLimiter) -> None:
    for _ in range(3):
        await limiter.spend(logins("a"), now=NOON)

    assert await limiter.spend(logins("a"), now=NOON + seconds(19.999)) == seconds(0.001)
    assert await limiter.spend(logins("a"), now=NOON + seconds(20)) == NOTHING
    assert await limiter.spend(logins("a"), now=NOON + seconds(20)) == seconds(20)
    # Two more intervals bring two tokens back, and no more.
    for _ in range(2):
        assert await limiter.spend(logins("a"), now=NOON + seconds(60)) == NOTHING
    assert await limiter.spend(logins("a"), now=NOON + seconds(60)) == seconds(20)


async def test_a_bucket_never_holds_more_than_its_size(limiter: RateLimiter) -> None:
    await limiter.spend(logins("a"), now=NOON)
    a_week_later = NOON + timedelta(days=7)

    answers = [await limiter.spend(logins("a"), now=a_week_later) for _ in range(4)]

    assert answers == [NOTHING, NOTHING, NOTHING, seconds(20)]


async def test_a_refused_attempt_costs_nothing(limiter: RateLimiter) -> None:
    for _ in range(3):
        await limiter.spend(logins("a"), now=NOON)

    for _ in range(50):
        assert await limiter.spend(logins("a"), now=NOON) == seconds(20)

    assert await limiter.spend(logins("a"), now=NOON + seconds(20)) == NOTHING


async def test_each_subject_and_each_limit_has_its_own_bucket(limiter: RateLimiter) -> None:
    for _ in range(3):
        await limiter.spend(logins("a"), now=NOON)

    assert await limiter.spend(logins("b"), now=NOON) == NOTHING
    assert await limiter.spend(Take("signups", "a", THREE_A_MINUTE), now=NOON) == NOTHING
    assert await limiter.spend(logins("a"), now=NOON) == seconds(20)


async def test_several_limits_are_charged_together_or_not_at_all(limiter: RateLimiter) -> None:
    by_email = Take("logins-email", "deniz@example.com", ONE_AN_HOUR)
    by_address = Take("logins-address", "203.0.113.7", THREE_A_MINUTE)
    assert await limiter.spend(by_address, by_email, now=NOON) == NOTHING

    # The email's bucket is empty now. Attempts it refuses don't use up the address's.
    for _ in range(10):
        assert await limiter.spend(by_address, by_email, now=NOON) == timedelta(hours=1)

    assert await limiter.spend(by_address, now=NOON) == NOTHING
    assert await limiter.spend(by_address, now=NOON) == NOTHING
    assert await limiter.spend(by_address, now=NOON) == seconds(20)


async def test_the_wait_is_for_the_slowest_limit_in_the_way(limiter: RateLimiter) -> None:
    quick, slow = logins("a"), Take("slow", "a", ONE_AN_HOUR)
    for _ in range(3):
        await limiter.spend(quick, now=NOON)
    await limiter.spend(slow, now=NOON)

    assert await limiter.spend(quick, slow, now=NOON) == timedelta(hours=1)
    assert await limiter.spend(slow, quick, now=NOON) == timedelta(hours=1)


async def test_attempts_arriving_together_cannot_share_the_last_token(
    limiter: RateLimiter,
) -> None:
    five = Take("logins", "a", Rate.parse("5/hour"))

    answers = await asyncio.gather(*(limiter.spend(five, now=NOON) for _ in range(40)))

    assert answers.count(NOTHING) == 5


async def test_a_clock_that_ran_ahead_cannot_close_a_bucket_for_long(limiter: RateLimiter) -> None:
    """Time is an argument, so one process with a wrong clock could write a moment far in
    the future. The others are held up for one refill at most, not until that moment."""
    next_month = NOON + timedelta(days=30)
    for _ in range(3):
        await limiter.spend(logins("a"), now=next_month)

    assert await limiter.spend(logins("a"), now=NOON) == seconds(20)
    assert await limiter.spend(logins("a"), now=NOON + seconds(20)) == NOTHING


async def test_loosening_a_limit_takes_effect_at_once(limiter: RateLimiter) -> None:
    """Someone refused under "1/hour" isn't still held to it after the limit is raised:
    the bucket counts as empty under the new limit, and fills at the new pace."""
    await limiter.spend(logins("a", ONE_AN_HOUR), now=NOON)
    assert await limiter.spend(logins("a", ONE_AN_HOUR), now=NOON) == timedelta(hours=1)

    assert await limiter.spend(logins("a", THREE_A_MINUTE), now=NOON) == seconds(20)
    assert await limiter.spend(logins("a", THREE_A_MINUTE), now=NOON + seconds(20)) == NOTHING


async def test_tightening_a_limit_keeps_what_was_already_spent(limiter: RateLimiter) -> None:
    for _ in range(3):
        await limiter.spend(logins("a", THREE_A_MINUTE), now=NOON)  # full again in a minute

    # Under "1/hour" that is a bucket that needs a minute more, not a full one.
    assert await limiter.spend(logins("a", ONE_AN_HOUR), now=NOON) == seconds(60)
    assert await limiter.spend(logins("a", ONE_AN_HOUR), now=NOON + seconds(60)) == NOTHING


# --- Attempts that reach the script in another order than they arrived in -------------


async def test_a_request_stamped_before_the_ones_served_takes_the_last_token(
    limiter: RateLimiter,
) -> None:
    """19 of 20 served, then one that arrived 30 ms before the first of them, as the
    requests of a burst reach the script: judged at the moment the bucket was last
    written at, it takes the last token, and the request behind it is refused for the
    whole of the 3 seconds a token takes."""
    for _ in range(19):
        assert await limiter.spend(burst("a"), now=NOON) == NOTHING

    early = await limiter.spend(burst("a"), now=NOON - seconds(0.03))
    behind = await limiter.spend(burst("a"), now=NOON)

    assert (early, behind) == (NOTHING, seconds(3))


async def test_with_two_tokens_free_a_request_stamped_more_than_a_token_before_passes(
    limiter: RateLimiter,
) -> None:
    """18 of 20 served, then one that arrived 3.5 s before them, more than the 3 s a
    token takes: it takes a token, the next the last, and the one after that is
    refused."""
    for _ in range(18):
        await limiter.spend(burst("a"), now=NOON)

    answers = [
        await limiter.spend(burst("a"), now=NOON - seconds(3.5)),
        await limiter.spend(burst("a"), now=NOON),
        await limiter.spend(burst("a"), now=NOON),
    ]

    assert answers == [NOTHING, NOTHING, seconds(3)]


@pytest.mark.parametrize(
    "early", [seconds(0.03), seconds(3), seconds(30)], ids=["30 ms", "3 s", "30 s"]
)
async def test_a_request_stamped_before_an_empty_buckets_last_moment_gives_nothing_back(
    limiter: RateLimiter, valkey: Valkey, early: timedelta
) -> None:
    """20 of 20 served, then one that arrived before them: refused, and told the wait
    from the moment the bucket was last written at. Nothing of the bucket moves, also
    for a stamp as old as a token's 3 s or more: the request after it, stamped with the
    twenty, is told the same, and no 21st passes."""
    for _ in range(20):
        await limiter.spend(burst("a"), now=NOON)
    held = await valkey.get(limiter.key(burst("a")))

    refused = await limiter.spend(burst("a"), now=NOON - early)
    behind = await limiter.spend(burst("a"), now=NOON)

    assert (refused, behind) == (seconds(3), seconds(3))
    assert await valkey.get(limiter.key(burst("a"))) == held


@pytest.mark.parametrize(
    ("early", "answer"),
    [(LATE_AT_MOST, NOTHING), (LATE_AT_MOST + timedelta(milliseconds=1), seconds(20))],
    ids=["by the bound", "by a millisecond more"],
)
async def test_a_request_is_judged_at_a_buckets_moment_only_up_to_the_bound(
    limiter: RateLimiter, early: timedelta, answer: timedelta
) -> None:
    """One of three served, two tokens free. Stamped as much as `LATE_AT_MOST` before it,
    a request is judged at the moment the bucket was last written at, and takes a token.
    Stamped earlier still, that moment can't be this clock's, and the request is judged
    at its own, as when a caller's clock ran ahead: the bucket is taken for empty."""
    await limiter.spend(logins("a"), now=NOON)

    assert await limiter.spend(logins("a"), now=NOON - early) == answer


async def test_each_bucket_of_a_call_judges_the_request_at_its_own_moment(
    limiter: RateLimiter, valkey: Valkey
) -> None:
    """One bucket last written after the request arrived, the other never: the first
    judges it at the moment it was written at, the second at the request's own. All or
    nothing as ever: the next request, which the first refuses, takes nothing of the
    second."""
    for _ in range(19):
        await limiter.spend(burst("a"), now=NOON)
    early = NOON - seconds(0.03)

    taken = await limiter.spend(burst("a"), logins("a"), now=early)
    written = [await valkey.get(limiter.key(take)) for take in (burst("a"), logins("a"))]
    refused = await limiter.spend(logins("a"), burst("a"), now=NOON)

    assert taken == NOTHING
    assert written == [held_as(NOON + seconds(60), NOON), held_as(early + seconds(20), early)]
    assert refused == seconds(3)
    assert [await valkey.get(limiter.key(take)) for take in (burst("a"), logins("a"))] == written


async def test_a_bucket_written_as_one_number_is_read_as_it_is(
    limiter: RateLimiter, valkey: Valkey
) -> None:
    """As the script wrote a bucket before it kept the moment it was written at: one of
    three taken at noon, full again 20 s later. It says no moment it was written at, so a
    request is judged at its own, here 30 ms before noon, and the bucket is written with
    both. The two tokens left are taken, and no more."""
    take = logins("a")
    await valkey.set(limiter.key(take), str(ms(NOON + seconds(20))), px=20_000)
    early = NOON - seconds(0.03)

    answers = [await limiter.spend(take, now=early)]
    written = await valkey.get(limiter.key(take))
    answers += [await limiter.spend(take, now=NOON) for _ in range(2)]

    assert answers == [NOTHING, NOTHING, seconds(20)]
    assert written == held_as(NOON + seconds(40), early)


# --- What a call says it left of each bucket ------------------------------------------
#
# Three a minute, a token every 20 s, from a moment 100 ms past noon, and the later
# moments never a whole number of intervals from it either: a count of tokens rounded to
# the nearest, or up, and a moment counted from the wrong one, come out otherwise.

AT = NOON + timedelta(milliseconds=100)


def three(tokens: int, full_at: datetime, until_full: timedelta) -> Left:
    """What a call left of a bucket of three a minute."""
    return Left(size=3, tokens=tokens, full_at=full_at, until_full=until_full)


async def test_a_new_buckets_first_take_leaves_all_but_one_and_one_interval(
    limiter: RateLimiter,
) -> None:
    charged = await limiter.charge(logins("a"), now=AT)

    assert charged == Charged(NOTHING, (three(2, AT + seconds(20), seconds(20)),))


async def test_the_last_token_leaves_none_and_the_whole_refill(limiter: RateLimiter) -> None:
    said = [await limiter.charge(logins("a"), now=AT) for _ in range(3)]

    assert [charged.left for charged in said] == [
        (three(2, AT + seconds(20), seconds(20)),),
        (three(1, AT + seconds(40), seconds(40)),),
        (three(0, AT + seconds(60), seconds(60)),),
    ]


async def test_a_refusal_says_none_left_as_the_bucket_stands_and_takes_nothing(
    limiter: RateLimiter,
) -> None:
    """Asked twice, 7.3 s after the last token went, the same both times: the wait, and
    the bucket as it stands, full again a minute after the three. A token comes back
    when the first refusal said it would."""
    for _ in range(3):
        await limiter.charge(logins("a"), now=AT)

    refused = [await limiter.charge(logins("a"), now=AT + seconds(7.3)) for _ in range(2)]
    taken = await limiter.charge(logins("a"), now=AT + seconds(20))

    assert refused == [Charged(seconds(12.7), (three(0, AT + seconds(60), seconds(52.7)),))] * 2
    assert taken == Charged(NOTHING, (three(0, AT + seconds(80), seconds(60)),))


async def test_a_take_after_part_of_a_token_came_back_counts_whole_tokens_alone(
    limiter: RateLimiter,
) -> None:
    """One taken, then another 12.1 s later: 27.9 s from full, which is 1.6 tokens left
    of the three, and one whole one."""
    await limiter.charge(logins("a"), now=AT)

    charged = await limiter.charge(logins("a"), now=AT + seconds(12.1))

    assert charged == Charged(NOTHING, (three(1, AT + seconds(40), seconds(27.9)),))


async def test_a_bucket_that_judges_at_its_own_later_moment_counts_from_it(
    limiter: RateLimiter,
) -> None:
    """One taken, then one stamped 30 ms before it, judged at the moment the bucket was
    last written at: 40 s from full counted from there, one token left; from the
    request's own stamp it would be 40.03 s, and none."""
    await limiter.charge(logins("a"), now=AT)

    charged = await limiter.charge(logins("a"), now=AT - seconds(0.03))

    assert charged == Charged(NOTHING, (three(1, AT + seconds(40), seconds(40)),))


async def test_a_bucket_taken_for_empty_says_what_it_was_corrected_to(
    limiter: RateLimiter,
) -> None:
    """Three taken by a clock a month ahead: asked at the right time, the bucket is taken
    for empty, full a minute from then, and says so, not the moment that clock wrote."""
    next_month = AT + timedelta(days=30)
    for _ in range(3):
        await limiter.charge(logins("a"), now=next_month)

    refused = await limiter.charge(logins("a"), now=AT)

    assert refused == Charged(seconds(20), (three(0, AT + seconds(60), seconds(60)),))


async def test_a_value_of_one_number_says_what_it_left_from_the_requests_own_moment(
    limiter: RateLimiter, valkey: Valkey
) -> None:
    """As the script wrote a bucket before it kept the moment it was written at, full
    again at 20 s past `AT`: a take 5.1 s past it is judged at its own moment, and leaves
    the bucket 34.9 s from full, one whole token."""
    take = logins("a")
    await valkey.set(limiter.key(take), str(ms(AT + seconds(20))), px=20_000)

    charged = await limiter.charge(take, now=AT + seconds(5.1))

    assert charged == Charged(NOTHING, (three(1, AT + seconds(40), seconds(34.9)),))


async def test_a_call_of_several_buckets_says_each_in_the_order_they_were_named(
    limiter: RateLimiter,
) -> None:
    """A bucket of three a minute and one of one an hour, taken together, then asked
    again 100 ms later: refused by the second, which says none left, while the first says
    what it has as it stands, nothing taken of it."""
    by_address = logins("203.0.113.7")
    by_email = Take("logins-email", "deniz@example.com", ONE_AN_HOUR)
    one = Left(size=1, tokens=0, full_at=AT + timedelta(hours=1), until_full=timedelta(hours=1))

    taken = await limiter.charge(by_address, by_email, now=AT)
    refused = await limiter.charge(by_address, by_email, now=AT + seconds(0.1))

    assert taken == Charged(NOTHING, (three(2, AT + seconds(20), seconds(20)), one))
    assert refused == Charged(
        timedelta(hours=1) - seconds(0.1),
        (
            three(2, AT + seconds(20), seconds(19.9)),
            Left(1, 0, AT + timedelta(hours=1), timedelta(hours=1) - seconds(0.1)),
        ),
    )


# --- What Valkey holds ----------------------------------------------------------------


async def test_a_bucket_holds_two_moments_and_expires_at_the_first_counted_from_the_second(
    limiter: RateLimiter, valkey: Valkey
) -> None:
    """19 of 20 served at noon, then one that arrived 30 s before, judged at noon: the
    bucket is full again a minute after noon, and its key expires then, counted from
    noon and not from the request's own moment, from which it would be a minute and a
    half."""
    for _ in range(19):
        await limiter.spend(burst("a"), now=NOON)

    await limiter.spend(burst("a"), now=NOON - seconds(30))

    assert await valkey.get(limiter.key(burst("a"))) == held_as(NOON + seconds(60), NOON)
    assert 59_000 < await valkey.pttl(limiter.key(burst("a"))) <= 60_000


async def test_a_bucket_taken_for_empty_at_a_refusal_keeps_the_moment_it_was_judged_at(
    limiter: RateLimiter, valkey: Valkey
) -> None:
    """Spent under "1/hour" at noon, then asked under "3/minute" by a request that
    arrived 30 s before: judged at noon, where the bucket counts as empty under the new
    limit. It is refused, and the bucket is written as it was judged: full again a
    minute after noon, written at noon, and expiring then."""
    await limiter.spend(logins("a", ONE_AN_HOUR), now=NOON)

    refused = await limiter.spend(logins("a", THREE_A_MINUTE), now=NOON - seconds(30))

    assert refused == seconds(20)
    assert await valkey.get(limiter.key(logins("a"))) == held_as(NOON + seconds(60), NOON)
    assert 59_000 < await valkey.pttl(limiter.key(logins("a"))) <= 60_000
    assert await limiter.spend(logins("a", THREE_A_MINUTE), now=NOON + seconds(20)) == NOTHING


async def test_a_bucket_is_forgotten_when_it_is_full_again(
    limiter: RateLimiter, valkey: Valkey
) -> None:
    take = logins("a")

    await limiter.spend(take, now=NOON)
    after_one = await valkey.pttl(limiter.key(take))
    await limiter.spend(take, now=NOON)
    await limiter.spend(take, now=NOON)
    when_empty = await valkey.pttl(limiter.key(take))

    assert 19_000 < after_one <= 20_000  # one token short: full again in 20 seconds
    assert 59_000 < when_empty <= 60_000


async def test_a_refusal_writes_nothing(limiter: RateLimiter, valkey: Valkey) -> None:
    empty, untouched = Take("empty", "a", ONE_AN_HOUR), logins("a")
    await limiter.spend(empty, now=NOON)

    await limiter.spend(untouched, empty, now=NOON)

    assert await valkey.exists(limiter.key(untouched)) == 0


async def test_keys_do_not_hold_what_people_typed(limiter: RateLimiter, valkey: Valkey) -> None:
    take = Take("logins-email", "deniz@example.com", THREE_A_MINUTE)

    await limiter.spend(take, now=NOON)

    key = limiter.key(take)
    assert await valkey.exists(key) == 1
    assert ":logins-email:" in key  # what is counted is readable; for whom is not
    assert "deniz" not in key
    assert "example" not in key


async def test_the_script_is_sent_again_after_valkey_forgets_it(
    limiter: RateLimiter, valkey: Valkey
) -> None:
    await limiter.spend(logins("a"), now=NOON)
    await valkey.script_flush()  # what a restart does

    assert await limiter.spend(logins("a"), now=NOON) == NOTHING


async def test_an_unreachable_valkey_is_reported_not_guessed_around() -> None:
    async with Valkey.from_url("valkey://127.0.0.1:1/0") as nowhere:  # nothing listens there
        limiter = RateLimiter(nowhere)

        with pytest.raises(LimiterUnavailableError):
            await limiter.spend(logins("a"), now=NOON)


# --- The script against the plain definition ------------------------------------------


LATE_MS = LATE_AT_MOST // timedelta(milliseconds=1)


class TokenBuckets:
    """Token buckets as they are usually described, to test the script against.

    Each bucket holds up to `count` tokens and gets one back every interval. Tokens are
    counted in milliseconds of refill time, so every number stays whole.

    A bucket judges a request at the moment it was last written at, when the request is
    stamped before that by no more than `LATE_AT_MOST`, and otherwise at the request's
    own moment. From a moment that far before its last one, a bucket may hold less than
    nothing: it is empty then, and is kept so even when the request is refused.

    After each request, each of its buckets says what it holds: its whole tokens, how
    long the refill it lacks takes to come back, and the moment that is, from the moment
    it judged the request at. As the request left it: less the token it took, or, when it
    took nothing, as it is.
    """

    def __init__(self) -> None:
        self._buckets: dict[tuple[str, str], tuple[int, int]] = {}  # refill held, as of when

    def spend(self, takes: list[Take], now_ms: int) -> tuple[int, list[tuple[int, int, int]]]:
        """Milliseconds to wait, or 0 after taking one token from every bucket; and what
        each bucket holds then, in the order of `takes`: its whole tokens, the
        milliseconds until it is full, and the moment it is, in milliseconds."""
        held: dict[tuple[str, str], tuple[int, int]] = {}  # refill held, as of the moment judged at
        emptied: dict[tuple[str, str], tuple[int, int]] = {}
        wait = 0
        for take in takes:
            bucket = (take.name, take.subject)
            interval, full = take.rate.interval_ms, take.rate.count * take.rate.interval_ms
            had, as_of = self._buckets.get(bucket, (full, now_ms))
            at = as_of if 0 < as_of - now_ms <= LATE_MS else now_ms
            has = min(full, had + at - as_of)
            if has < 0:
                has = 0
                emptied[bucket] = (has, at)
            held[bucket] = (has, at)
            wait = max(wait, interval - has)
        if wait > 0:
            self._buckets.update(emptied)
            return wait, [self._holds(take, *held[(take.name, take.subject)]) for take in takes]
        for take in takes:
            bucket = (take.name, take.subject)
            has, at = held[bucket]
            self._buckets[bucket] = (has - take.rate.interval_ms, at)
        return 0, [self._holds(take, *self._buckets[(take.name, take.subject)]) for take in takes]

    @staticmethod
    def _holds(take: Take, has: int, at: int) -> tuple[int, int, int]:
        """What a bucket that holds `has` of refill, as of `at`, says: its whole tokens,
        the refill it lacks, and the moment it has that back."""
        lacks = take.rate.count * take.rate.interval_ms - has
        return has // take.rate.interval_ms, lacks, at + lacks


# Every interval is a minute or longer: a key must not expire, in real time, while an
# example that takes milliseconds is still playing. A stamp that goes back doesn't change
# that: the script writes a key to expire when its bucket is full again, counted from the
# moment it judged the request at, and that is one interval later at the least, when a
# token was taken, or an empty bucket's whole refill, when one was taken for empty. So a
# key lives a minute or longer after its last write, whatever the stamps.
LIMITS = {
    "single": Rate.parse("1/minute"),
    "small": Rate.parse("3/hour"),
    "burst": Rate.parse("30/hour"),
    "uneven": Rate.parse("7/hour"),
    "daily": Rate.parse("5/day"),
}
BUCKETS = st.tuples(st.sampled_from(sorted(LIMITS)), st.sampled_from(["a", "b"]))
ADVANCES_MS = st.one_of(
    st.just(0),
    st.integers(0, 1_000),
    st.sampled_from([59_999, 60_000, 60_001, 119_999, 120_000, 514_285, 3_600_000]),
    st.integers(0, 6 * 3_600_000),
)
# How much earlier than the clock a request is stamped, nothing at some of the steps: as
# the requests of a burst reach the script in another order than they arrived in, by a
# few milliseconds, and as a caller's clock behind the others' stamps them, on both
# sides of the bound.
EARLIER_MS = st.one_of(
    st.just(0),
    st.integers(1, 1_000),
    st.sampled_from([LATE_MS - 1, LATE_MS, LATE_MS + 1, 3_600_000, 30 * 86_400_000]),
    st.integers(1, 2 * LATE_MS),
)
STEPS = st.lists(
    st.tuples(ADVANCES_MS, EARLIER_MS, st.lists(BUCKETS, min_size=1, max_size=3, unique=True)),
    min_size=1,
    max_size=60,
)


@settings(deadline=None)  # an example is up to 60 round trips to a server: no fixed time
@given(steps=STEPS)
def test_the_script_agrees_with_plain_token_buckets(
    valkey_url: str, steps: list[tuple[int, int, list[tuple[str, str]]]]
) -> None:
    async def play() -> None:
        async with Valkey.from_url(valkey_url) as client:
            limiter = RateLimiter(client, prefix=f"test-{uuid.uuid4().hex}")
            model = TokenBuckets()
            elapsed_ms = 0
            used: set[str] = set()
            try:
                for advance_ms, earlier_ms, buckets in steps:
                    elapsed_ms += advance_ms
                    stamped_ms = elapsed_ms - earlier_ms
                    takes = [Take(name, subject, LIMITS[name]) for name, subject in buckets]
                    used.update(limiter.key(take) for take in takes)
                    now = NOON + timedelta(milliseconds=stamped_ms)

                    charged = await limiter.charge(*takes, now=now)

                    wait_ms, holds = model.spend(takes, ms(NOON) + stamped_ms)
                    assert charged.wait == timedelta(milliseconds=wait_ms)
                    assert [
                        (left.size, left.tokens, left.until_full, left.full_at)
                        for left in charged.left
                    ] == [
                        (
                            take.rate.count,
                            tokens,
                            timedelta(milliseconds=lacks_ms),
                            EPOCH + timedelta(milliseconds=full_at_ms),
                        )
                        for take, (tokens, lacks_ms, full_at_ms) in zip(takes, holds, strict=True)
                    ]
            finally:
                await client.delete(*used)

    asyncio.run(play())
