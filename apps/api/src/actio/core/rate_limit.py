"""Rate limits: how often something may happen, counted in Valkey.

A limit is a token bucket. "30/hour" is a bucket of 30 tokens that gets one back every
two minutes: 30 at once are fine, and so are 30 an hour for as long as you like. Each
attempt takes a token; with none left, the attempt is refused, and told how long to
wait.

One Lua script does the counting (`rate_limit.lua`), so it is atomic across every
process that shares the Valkey server: two requests arriving together can't both take
the last token. Several limits can be charged in one call, all or nothing.

A call also says what it left of each bucket (`charge`): how many whole tokens, and
when the bucket is full again, as its attempt's own take left it, or as it stands when
nothing was taken. That is what a caller can say of a limit before an attempt is
refused.

An attempt comes with the moment it arrived, which the caller stamps it with. Attempts
that arrive together can reach the script in another order than they arrived in, so a
bucket judges an attempt at its own moment, or at the moment the bucket was last written
at when that is later by no more than `LATE_AT_MOST`: an attempt that much behind, or
less, takes no token at an earlier moment than the one before it. A moment later still
is taken for another clock's: a caller's clock ran ahead, or the attempt was that long on
its way, and the attempt is judged at its own moment.

This is for attempts, such as logins from one address. What a model's answer costs is
counted by the usage-limits engine in `packages/quota`, which reserves and settles.
"""

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from importlib.resources import files
from typing import Self

from valkey.asyncio import Valkey
from valkey.exceptions import ValkeyError

_UNITS_MS = {"second": 1_000, "minute": 60_000, "hour": 3_600_000, "day": 86_400_000}
_FORM = re.compile(r"([1-9][0-9]{0,8})/(second|minute|hour|day)")
_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MILLISECOND = timedelta(milliseconds=1)

LATE_AT_MOST = timedelta(minutes=1)
"""How much earlier than the moment a bucket was last written at an attempt may be
stamped, and still be judged at that moment (ADR 0011, revision of 2026-12-02). How far
out of order attempts come is made of how long they take to reach the limiter, not of
any limit's pace: 2.1 s at the most was seen with 600 at once from one API key, and a
request may wait 30 s for a database connection on its way there."""


GUESTS_ADDRESS = "guests-address"
"""The buckets of new guests: the page's, by the network address they come from, and a
channel's new chats, under the channel's name (`actio.channels.arrivals`), at a rate of
their own."""

TURNS_USER = "turns-user"
"""The limit of the questions one account puts to a model, a guest's included: the
page's, and a channel's chat's, by the account's id, in the one bucket."""


class LimiterUnavailableError(Exception):
    """Valkey didn't answer, so nothing could be counted."""


@dataclass(frozen=True, slots=True)
class Rate:
    """`count` per period: `count` at once, then one more every `interval_ms`."""

    count: int
    period_ms: int

    def __post_init__(self) -> None:
        if self.count < 1 or self.period_ms < self.count:
            raise ValueError("a rate is at least one per period, and at most one per millisecond")

    @classmethod
    def parse(cls, text: str) -> Self:
        """Read a rate written as `30/hour`: a count, then second, minute, hour or day."""
        match = _FORM.fullmatch(text.strip())
        if match is None:
            raise ValueError("must look like 30/hour: a count, then second, minute, hour or day")
        return cls(int(match[1]), _UNITS_MS[match[2]])

    @property
    def interval_ms(self) -> int:
        """How long one token takes to come back."""
        return self.period_ms // self.count

    def __str__(self) -> str:
        unit = next((name for name, ms in _UNITS_MS.items() if ms == self.period_ms), None)
        return f"{self.count}/{unit}" if unit else f"{self.count} per {self.period_ms} ms"


@dataclass(frozen=True, slots=True)
class Take:
    """One token from the bucket that the limit `name` keeps for `subject`.

    `name` says what is being counted, such as `logins-address`. `subject` says for
    whom: an address, an email address, an account id.
    """

    name: str
    subject: str
    rate: Rate

    def __post_init__(self) -> None:
        if _NAME.fullmatch(self.name) is None:
            raise ValueError("a limit's name is lower-case letters, digits, '-' and '_'")


@dataclass(frozen=True, slots=True)
class Left:
    """What a call left of one bucket: after its token was taken, or, when the call took
    nothing, as the bucket stands. Counted from the moment the bucket judged the attempt
    at, which is the attempt's own, or the moment the bucket was last written at."""

    size: int
    """How many tokens the bucket holds when it is full: its rate's count."""
    tokens: int
    """How many whole tokens it has left: 0 when it is the bucket that refused the
    attempt, or when only part of its next token has come back."""
    full_at: datetime
    """When it is full again, if nothing more is taken."""
    until_full: timedelta
    """How long from the moment it judged the attempt at until then."""


@dataclass(frozen=True, slots=True)
class Charged:
    """What one call did: the wait, nothing for a call that took a token of each bucket,
    and what it left of each, in the order the buckets were named."""

    wait: timedelta
    left: tuple[Left, ...]


class RateLimiter:
    """Token buckets for any number of limits and subjects, in one Valkey database."""

    def __init__(self, client: Valkey, *, prefix: str = "rl") -> None:
        self._prefix = prefix
        script = (files("actio.core") / "rate_limit.lua").read_text()
        # Sent once, then called by its hash. If Valkey restarts and forgets it, the
        # client sends it again.
        self._spend = client.register_script(script)

    def key(self, take: Take) -> str:
        """Where a bucket is kept. The subject is hashed: Valkey never holds the email
        addresses people type, or their network addresses."""
        subject = hashlib.sha256(take.subject.encode()).hexdigest()[:32]
        return f"{self._prefix}:{take.name}:{subject}"

    async def spend(self, *takes: Take, now: datetime) -> timedelta:
        """Take one token from each bucket, if every one of them has a token.

        `now` is the moment the attempt arrived. Each bucket judges the attempt at it, or
        at the moment that bucket was last written at, when that is later than `now` by
        no more than `LATE_AT_MOST`.

        Returns no time at all, `timedelta(0)`, when the tokens were taken. Otherwise it
        returns how long until every bucket has one, each counted from the moment it
        judged the attempt at, and nothing was taken: a refused attempt costs nothing.
        """
        return (await self.charge(*takes, now=now)).wait

    async def charge(self, *takes: Take, now: datetime) -> Charged:
        """Take one token from each bucket, if every one of them has a token, as `spend`
        does, and say what the call left of each: its wait, and for each bucket, in the
        order of `takes`, its tokens left and when it is full again, after its token was
        taken, or as it stands when nothing was."""
        # Whole milliseconds, without a float between.
        args = [(now - _EPOCH) // _MILLISECOND, LATE_AT_MOST // _MILLISECOND]
        for take in takes:
            args += [take.rate.count, take.rate.interval_ms]
        try:
            said = await self._spend(keys=[self.key(take) for take in takes], args=args)
        except (ValkeyError, OSError) as error:
            raise LimiterUnavailableError from error
        wait_ms, *moments = (int(number) for number in said)
        return Charged(
            wait=timedelta(milliseconds=wait_ms),
            left=tuple(
                _left(take.rate, judged_ms=moments[2 * at], full_ms=moments[2 * at + 1])
                for at, take in enumerate(takes)
            ),
        )


def _left(rate: Rate, *, judged_ms: int, full_ms: int) -> Left:
    """What a bucket of `rate` holds, from the two moments the script said of it: it is
    empty when it is full again `count` intervals after the moment it judged the attempt
    at, and has one token more for each whole interval nearer than that."""
    until_ms = full_ms - judged_ms
    return Left(
        size=rate.count,
        tokens=(rate.count * rate.interval_ms - until_ms) // rate.interval_ms,
        full_at=_EPOCH + timedelta(milliseconds=full_ms),
        until_full=timedelta(milliseconds=until_ms),
    )
