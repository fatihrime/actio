"""How many of something one subject has under way at once, counted in Valkey (ADR 0040).

A subject, such as an API key, may have only so many of something under way at the same
time, such as the chat completions it asked for. Each one under way holds a place: a
lease that runs out, kept as a member of the subject's sorted set, named by its holder,
such as the request's id, and scored by the moment its lease runs out, in milliseconds.
Its holder renews the lease while it runs, and gives the place back once it is over: a
process that dies stops renewing, and its places come back when their leases run out.

One Lua script does the counting (`at_once.lua`), told the time, so that what processes
do at the same time adds up: two requests that come together can't both take the last
place.

- `AtOnce.take` drops the leases that ran out, then gives the holder its place: the one
  it has already, renewed, or a new one while fewer than the number are held. Otherwise
  it is refused, and nothing is kept;
- `AtOnce.keep` renews the holder's lease, and adds it when it is missing: a Valkey that
  lost the set hears of what is under way again at each holder's next renewal;
- `AtOnce.give_back` removes it.

The set's key expires a lease's length after the last lease written to it, in Valkey's
own time, so nothing is left of a subject that asks no more, and a set left empty is no
key.

The rate limiter beside this (`rate_limit.py`) counts attempts in time, and knows
nothing of what has ended.
"""

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from importlib.resources import files

from valkey.asyncio import Valkey
from valkey.exceptions import ValkeyError

_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MILLISECOND = timedelta(milliseconds=1)


class AtOnceUnavailableError(Exception):
    """Valkey didn't answer: no place could be taken, renewed or given back."""


@dataclass(frozen=True, slots=True)
class Place:
    """The place `holder` takes among what the limit `name` counts as under way for
    `subject`.

    `name` says what is counted, such as `completions-key`. `subject` says for whom, such
    as a key's id, and `holder` which one, such as a request's id.
    """

    name: str
    subject: str
    holder: str

    def __post_init__(self) -> None:
        if _NAME.fullmatch(self.name) is None:
            raise ValueError("a limit's name is lower-case letters, digits, '-' and '_'")


class AtOnce:
    """The places under way of any number of limits and subjects, in one Valkey
    database."""

    def __init__(self, client: Valkey, *, prefix: str = "ao") -> None:
        self._prefix = prefix
        script = (files("actio.core") / "at_once.lua").read_text()
        # Sent once, then called by its hash. If Valkey restarts and forgets it, the
        # client sends it again.
        self._run = client.register_script(script)

    def key(self, place: Place) -> str:
        """Where a subject's places are kept. The subject is hashed, as the rate
        limiter's is: Valkey never holds a key's id."""
        subject = hashlib.sha256(place.subject.encode()).hexdigest()[:32]
        return f"{self._prefix}:{place.name}:{subject}"

    async def take(self, place: Place, *, at_most: int, held_for: timedelta, now: datetime) -> bool:
        """Give `place`'s holder its place, for `held_for` from `now`, if it has one
        already or fewer than `at_most` are held: whether it has. First every lease that
        ran out at `now` or before is dropped. A holder refused keeps nothing.

        Raises `AtOnceUnavailableError` when Valkey doesn't answer."""
        taken = await self._call(place, "take", _ms(now), held_for // _MILLISECOND, at_most)
        return taken == 1

    async def keep(self, place: Place, *, held_for: timedelta, now: datetime) -> None:
        """Renew the holder's lease, for `held_for` from `now`, and add it when it is
        missing, whatever is held.

        Raises `AtOnceUnavailableError` when Valkey doesn't answer."""
        await self._call(place, "keep", _ms(now), held_for // _MILLISECOND)

    async def give_back(self, place: Place) -> None:
        """Take the holder's lease away. Given back again, nothing changes.

        Raises `AtOnceUnavailableError` when Valkey doesn't answer."""
        await self._call(place, "give_back")

    async def _call(self, place: Place, operation: str, *more: int) -> int:
        args: list[str | int] = [operation, place.holder, *more]
        try:
            answered = await self._run(keys=[self.key(place)], args=args)
        except (ValkeyError, OSError) as error:
            raise AtOnceUnavailableError from error
        return int(answered)


def _ms(now: datetime) -> int:
    """Whole milliseconds since the epoch, without a float between."""
    return (now - _EPOCH) // _MILLISECOND
