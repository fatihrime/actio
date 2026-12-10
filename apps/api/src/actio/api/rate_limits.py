"""Limits on what anyone can ask for: new guests, new accounts, password attempts, what
one account asks of the models, the documents one account uploads, and how often one API
key asks the developer gateway for a chat completion, a message or a response, which take
from one bucket.

A route counts an attempt before doing its work, in one line: `await limits.log_in(...)`.
With no room left, that raises a 429 problem with a `Retry-After` header, and the work
never starts: a refused login costs one question to Valkey, and no password hashing. A
key's pace says more: what its request's take left of the key's bucket, which the
gateway says in the headers of its answers, and on its refusal the wait in milliseconds
too (`TooFast`).

Attempts are counted per client address. Password attempts are also counted per email
address, wherever they come from, so that guessing one account's password from many
addresses is limited too: a login, a change of the password and the making of an API
key, which each ask for it. The rates are settings: see `Settings.limit_*`. A key's pace
is the one rate that isn't: the plan of the key's account says it
(`Plan.key_requests_a_minute`).

When Valkey doesn't answer, these routes answer 503 instead of going uncounted.
"""

import ipaddress
import logging
import math
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import Depends, Request

from actio.api.dependencies import AppResources, AppSettings, KeyUse, Now
from actio.api.problems import Limit, Problem
from actio.core.rate_limit import (
    Charged,
    Left,
    LimiterUnavailableError,
    Rate,
    RateLimiter,
    Take,
)
from actio.core.settings import Settings
from actio.identity.accounts import normalize_email

logger = logging.getLogger(__name__)

_MINUTE_MS = 60_000
_MILLISECOND = timedelta(milliseconds=1)

AWAY = "This can't be done right now. Try again in a moment."
"""For the 503 when Valkey doesn't answer, where a limit can't be counted: here, and at
the count of what an API key has under way at once (`actio.api.gateway`)."""


@dataclass(frozen=True, slots=True)
class Noun:
    """What one request of the developer gateway's is called in a refusal, and several:
    the form it was asked in says which. Only the words differ: a key's chat completions,
    its messages and its responses are counted together."""

    one: str
    many: str

    def of(self, count: int) -> str:
        """`count` of them, in words: `1 message`, `60 messages`."""
        return f"1 {self.one}" if count == 1 else f"{count} {self.many}"


CHAT_COMPLETIONS = Noun("chat completion", "chat completions")
"""What `POST /v1/chat/completions` asks for, in OpenAI's form."""

MESSAGES = Noun("message", "messages")
"""What `POST /v1/messages` asks for, in Anthropic's form."""

RESPONSES = Noun("response", "responses")
"""What `POST /v1/responses` asks for, in the form of OpenAI's Responses API."""


class TooFast(Problem):
    """The 429 of a request past its API key's pace: `Retry-After` in whole seconds,
    rounded up, as every limit's refusal says it, and beside it `retry-after-ms`, the wait
    in whole milliseconds as the limiter said it, which the SDKs of OpenAI and Anthropic
    read first, so that a wait under a second is waited out as it is (ADR 0048). No other
    refusal says it. `left` is the key's bucket as it stands, nothing taken, none of it
    left: the gateway says it in the headers of the request's form."""

    def __init__(self, what: str, wait: timedelta, left: Left) -> None:
        seconds = math.ceil(wait.total_seconds())
        super().__init__(
            429,
            _try_again(what, seconds),
            headers={"Retry-After": str(seconds), "retry-after-ms": str(wait // _MILLISECOND)},
            limit="key_pace",
            retry_after=seconds,
        )
        self.left = left


def client_address(request: Request) -> str:
    """What a client's attempts are counted under: its network address.

    - An IPv4 address counts as itself.
    - An IPv6 address counts as its /64 network: one home or one machine is usually
      given a whole /64, and could otherwise use a new address for every attempt.
    - Anything that isn't an address shares one bucket, `unknown`.

    Behind the reverse proxy, the server takes the address from `X-Forwarded-For`, from
    the proxies named in `ACTIO_FORWARDED_ALLOW_IPS`.
    """
    host = request.client.host if request.client else ""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "unknown"
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:  # an IPv4 client, written the IPv6 way
            return str(address.ipv4_mapped)
        network = ipaddress.IPv6Address(int(address) >> 64 << 64)
        return f"{network}/64"
    return str(address)


class RateLimits:
    """The limits, for one request: its client address and its time are filled in."""

    def __init__(
        self, limiter: RateLimiter, settings: Settings, *, address: str, now: datetime
    ) -> None:
        self._limiter = limiter
        self._settings = settings
        self._address = address
        self._now = now

    async def new_guest(self) -> None:
        """Count a new guest account against the client's address."""
        await self._spend(
            "Too many new guests from your network.",
            Take("guests-address", self._address, self._settings.limit_guests_per_address),
            limit="guests",
        )

    async def sign_up(self) -> None:
        """Count a sign-up attempt against the client's address."""
        await self._spend(
            "Too many sign-up attempts from your network.",
            Take("signups-address", self._address, self._settings.limit_signups_per_address),
            limit="sign_ups",
        )

    async def log_in(self, email: str) -> None:
        """Count a login attempt against the client's address and the email it names.

        The email counts whether or not an account has it, so the answer doesn't tell.
        """
        await self._spend(
            "Too many login attempts.",
            Take("logins-address", self._address, self._settings.limit_logins_per_address),
            self._password_attempt(email),
            limit="logins",
        )

    async def change_password(self, email: str) -> None:
        """Count an attempt at an account's current password. It shares the bucket of
        logins to that account: both are guesses at the same password."""
        await self._spend(
            "Too many password attempts.",
            self._password_attempt(email),
            limit="password_attempts",
        )

    async def make_key(self, email: str) -> None:
        """Count an attempt at an account's password made to make an API key, in the same
        bucket and words as a change of the password: all of them are guesses at the same
        password. So making keys has no bucket of its own: it is paced as password
        attempts are (ADR 0033, revision of 2026-12-03)."""
        await self._spend(
            "Too many password attempts.",
            self._password_attempt(email),
            limit="password_attempts",
        )

    async def turn(self, user_id: uuid.UUID) -> None:
        """Count a question put to a model against the account that asks.

        Per account, not per address: a guest is an account too, and new guests are
        limited per address. What an answer may cost is for the usage limits to say;
        this only keeps one account from asking faster than anyone could read.
        """
        await self._spend(
            "Too many messages in a short time.",
            Take("turns-user", str(user_id), self._settings.limit_turns_per_user),
            limit="turn_pace",
        )

    async def warm_up(self, user_id: uuid.UUID) -> None:
        """Count a request to load a model ahead against the account that makes it.

        Per account, as messages are. A load costs no credits, and a model that is
        loaded already answers in milliseconds: this only keeps one account from
        keeping a server busy loading models."""
        await self._spend(
            "Too many requests to load a model.",
            Take("warm-ups-user", str(user_id), self._settings.limit_warm_ups_per_user),
            limit="warm_ups",
        )

    async def upload(self, user_id: uuid.UUID) -> None:
        """Count an upload of a document against the account that sends it, whether it
        is kept or refused afterwards.

        Per account, as messages are: a guest is an account too, and new guests are
        limited per address. How many documents an account may keep is its plan's to
        say; this only keeps one account from sending files faster than anyone could
        choose them."""
        await self._spend(
            "Too many uploads in a short time.",
            Take("uploads-user", str(user_id), self._settings.limit_uploads_per_user),
            limit="uploads",
        )

    async def chat_completion(self, key: KeyUse, *, called: Noun = CHAT_COMPLETIONS) -> Left | None:
        """Count a chat completion of the developer gateway's, a message or a response,
        against the API key that asks for it, at the pace the plan of its account says: N
        a minute, N at once and then one more every 60/N seconds. A key's chat
        completions, its messages and its responses take from the one bucket, so that a
        key has its plan's pace once, whichever form it speaks: `called` is only what the
        refusal calls them.

        Per key, by its id, never by its account, its name or its prefix: each key of an
        account has the whole pace, and a key is what its owner revokes when its program
        misbehaves. A plan that says no pace asks nothing of Valkey, and is told nothing:
        `None`. The plan is the one `CurrentKey` asked for this request, so a change of
        plan holds from the next.

        Returns what the request's take left of the key's bucket: the plan's number, the
        tokens left, and when it is full again. Refused, it raises `TooFast`, which says
        the same of the bucket as it stands."""
        pace = key.plan.key_requests_a_minute
        if pace is None:
            return None
        charged = await self._charged(
            Take("completions-key", str(key.holder.key_id), Rate(pace, _MINUTE_MS))
        )
        [left] = charged.left
        if charged.wait:
            raise TooFast(
                f'This key asks faster than the plan of its account, "{key.plan.title}",'
                f" allows: {called.of(pace)} a minute.",
                charged.wait,
                left,
            )
        return left

    def _password_attempt(self, email: str) -> Take:
        return Take("logins-email", normalize_email(email), self._settings.limit_logins_per_email)

    async def _spend(self, what: str, *takes: Take, limit: Limit) -> None:
        charged = await self._charged(*takes)
        if charged.wait:
            seconds = math.ceil(charged.wait.total_seconds())
            raise Problem(
                429,
                _try_again(what, seconds),
                headers={"Retry-After": str(seconds)},
                limit=limit,
                retry_after=seconds,
            )

    async def _charged(self, *takes: Take) -> Charged:
        """A token of each of `takes`, if each has one, and what the call left of each;
        or, Valkey away, the 503, with a warning that names the error's kind alone."""
        try:
            return await self._limiter.charge(*takes, now=self._now)
        except LimiterUnavailableError as error:
            logger.warning(
                "rate limits: Valkey is unreachable (%s)", type(error.__cause__).__name__
            )
            raise Problem(503, AWAY) from None


def _try_again(what: str, seconds: int) -> str:
    """A refusal's words: why, then how long to wait, in words (`in_words`)."""
    return f"{what} Try again in {in_words(seconds)}."


def in_words(seconds: int) -> str:
    """How long a wait is, for a person: in the largest unit that still says enough,
    rounded up, so that nobody tries again too early."""
    if seconds == 1:
        return "1 second"
    if seconds < 120:
        return f"{seconds} seconds"
    minutes = math.ceil(seconds / 60)
    if minutes < 120:
        return f"{minutes} minutes"
    hours = math.ceil(minutes / 60)
    if hours < 48:
        return f"{hours} hours"
    return f"{math.ceil(hours / 24)} days"


def get_rate_limits(
    request: Request, resources: AppResources, settings: AppSettings, now: Now
) -> RateLimits:
    return RateLimits(resources.limiter, settings, address=client_address(request), now=now)


Limits = Annotated[RateLimits, Depends(get_rate_limits)]
