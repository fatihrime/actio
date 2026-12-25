"""What every request's body is, `Body`, and how many the API takes in at once,
`BodiesAtOnce`.

A body is JSON that anyone can send, and JSON can spell two kinds of character that
can't be stored: U+0000, and half of a surrogate pair (`actio.core.text`). Left in,
either fails later and somewhere else: in the database, in the hashing of a password,
or in the very response that refuses the request and names what it refuses.

So a body is looked through before anything reads it, and each such character becomes
U+FFFD: in every string, at any member, the members' names included. A route's body is
a `Body`, or a test fails.

The framework reads a body whole and parses it before it asks who sent it, and parsed it
can be thirty times its size. So the app holds only so many bytes of large bodies at
once, and parses only so many bodies at once, whoever sent them (ADR 0023, revision of
2026-12-24).

And a body holds only so many values, counted before anything else is done with them:
each is looked through on the one thread that serves everybody, and each could be a
mistake of its own for the framework to list (the same revision).
"""

import asyncio
from collections.abc import Callable, Collection
from contextvars import ContextVar
from typing import Any, ClassVar, Self

from pydantic import model_validator
from pydantic_core import PydanticCustomError
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from actio.api.described import Described
from actio.core.text import storable

LOOKED_THROUGH = 16
"""How deep a body is looked through, in objects and lists inside each other. No request
of this API goes deeper than five in what a route reads: a chat completion of the
gateway's, its messages, one of them, its content, and a part of that
(`actio.api.openai_format`). Below this nothing is looked at, only counted
(`Body.values_at_most`), and no route reads anything there. What is down there is refused
for its form, or passed over where a body may hold more than it needs, or, where a route
passes JSON on as it came, made storable at every level, up to a bound of its own, by the
model that takes it: a tool's schema, and the arguments of an earlier call of it
(`actio.api.openai_format`). The refusal of a body says where it is wrong and never
repeats what was sent (`actio.api.problems`), so what wasn't looked at isn't written
into a response."""

VALUES_AT_MOST = 1_000
"""How many values a body may hold, unless its class says another bound: more than ten
times what the largest question holds, with its 16 parts and 10 documents."""


SMALL = 32_000
"""The longest body that counts as a small one, in bytes: as much as the proxy lets
through where no route takes a long one (`deploy/caddy/Caddyfile`)."""

LARGE_BYTES_AT_ONCE = 24_000_000
"""How many bytes of large bodies the process holds at once, read and not yet taken
in: twelve of the longest the proxy lets through."""

LARGE_PARSED_AT_ONCE = 2
"""How many large bodies are parsed at once, of up to some 60 MB each once they are."""

SMALL_PARSED_AT_ONCE = 64
"""How many small ones are, of up to some 0.8 MB each."""

TOO_MUCH_AT_ONCE = "The server is taking in too much at once. Try again in a moment."
"""Why a large body is refused for now, a 503: `LARGE_BYTES_AT_ONCE` are held already."""


def _nothing() -> None:
    """Nothing to give back: a model is looked through outside a request too."""


_GIVE_BACK: ContextVar[Callable[[], None]] = ContextVar("actio_give_back", default=_nothing)
"""What gives back what the request in hand holds of the app's room for bodies. Never set
back: giving back twice changes nothing."""


def taken_in() -> None:
    """The body of the request in hand is what its route takes, so what the request holds
    of the app's room for bodies is given back. `Body` says so itself; a route that parses
    a body of another kind says so as it does. From here to the route's first wait nothing
    else runs."""
    _GIVE_BACK.get()()


class BodiesAtOnce:
    """ASGI middleware: the app holds `LARGE_BYTES_AT_ONCE` bytes of large bodies at the
    most, and hands on the last piece of a body, after which the framework parses it, to
    `LARGE_PARSED_AT_ONCE` large ones and `SMALL_PARSED_AT_ONCE` others at once, in the
    order they came. One large body more is refused for now.

    What a request holds is given back at the first of three: its body was taken in
    (`taken_in`), which comes after its session or its key was looked at; its response
    starts, as a refusal's does; or its call ends, however it ends. So it isn't held for
    as long as an answer is written, which takes minutes.

    It gathers nothing of a body: each piece is handed on as it comes, but the last one
    may wait. A request at the path `but`, a document's upload, isn't counted: its route
    reads it piece by piece, and parses nothing (ADR 0055)."""

    def __init__(self, app: ASGIApp, *, but: str) -> None:
        self._app = app
        self._but = but
        self._large_bytes = 0
        self._large = asyncio.Semaphore(LARGE_PARSED_AT_ONCE)
        self._small = asyncio.Semaphore(SMALL_PARSED_AT_ONCE)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] == self._but:
            await self._app(scope, receive, send)
            return
        length = 0
        counted = 0  # how many of its bytes are in the total: all, or none
        place: asyncio.Semaphore | None = None
        over = False

        def give_back() -> None:
            nonlocal counted, place, over
            over = True
            self._large_bytes -= counted
            counted = 0
            if place is not None:
                place.release()
                place = None

        def take(free: asyncio.Semaphore) -> None:
            nonlocal place
            place = free
            if over:
                # Its response began while it waited, as a stream's does that nobody
                # read the body of, listening for its reader to leave.
                give_back()

        async def receive_in_turn() -> Message:
            nonlocal length, counted
            message = await receive()
            if message["type"] != "http.request" or over or place is not None:
                return message
            length += len(message.get("body", b""))
            if length > SMALL:
                if self._large_bytes - counted + length > LARGE_BYTES_AT_ONCE:
                    # The framework lets this one through as it reads a body, and it is
                    # answered as any error is (`actio.api.problems`).
                    raise HTTPException(503, TOO_MUCH_AT_ONCE, headers={"Retry-After": "1"})
                self._large_bytes += length - counted
                counted = length
            if length and not message.get("more_body", False):
                places = self._large if length > SMALL else self._small
                await places.acquire()
                take(places)
            return message

        async def send_giving_back(message: Message) -> None:
            if message["type"] == "http.response.start":
                give_back()
            await send(message)

        _GIVE_BACK.set(give_back)
        try:
            await self._app(scope, receive_in_turn, send_giving_back)
        finally:
            give_back()


class Body(Described):
    """The body of a request. Every string in it can be stored."""

    values_at_most: ClassVar[int] = VALUES_AT_MOST
    """How many values it may hold: each object, list, string, number, boolean and `null`
    is one, itself among them, and a member's name none."""

    @model_validator(mode="before")
    @classmethod
    def _made_storable(cls, sent: Any) -> Any:
        # Before anything is copied, and before the members are looked at: past the bound
        # the body is one mistake, whatever is wrong in it.
        if _holds_more(sent, cls.values_at_most):
            raise PydanticCustomError(
                "too_many_values",
                "Input holds too many values: {most} at the most, its objects and lists counted",
                {"most": f"{cls.values_at_most:,}"},
            )
        return _looked_through(sent, LOOKED_THROUGH)

    @model_validator(mode="after")
    def _of_the_expected_form(self) -> Self:
        # Not before: a body that is refused is kept until its refusal is sent.
        taken_in()
        return self


def _holds_more(sent: Any, at_most: int) -> bool:
    """Whether `sent` holds more than `at_most` values, itself among them, at whatever
    level. An object or a list is counted by its length before anything in it is looked
    at, so the count ends at the first that goes past the bound; and none calls this
    again, so a body can be nested as deep as Python reads one."""
    count = 1
    found = [sent]
    while found:
        holder = found.pop()
        inside: Collection[Any]
        if isinstance(holder, dict):
            inside = holder.values()
        elif isinstance(holder, list):
            inside = holder
        else:
            continue
        count += len(inside)
        if count > at_most:
            return True
        found.extend(inside)
    return False


def _looked_through(sent: Any, deeper: int) -> Any:
    """`sent`, with every string in it made storable, down `deeper` more levels."""
    if isinstance(sent, str):
        return storable(sent)
    if deeper == 0:
        return sent
    if isinstance(sent, dict):
        return {
            (storable(name) if isinstance(name, str) else name): _looked_through(value, deeper - 1)
            for name, value in sent.items()
        }
    if isinstance(sent, list):
        return [_looked_through(value, deeper - 1) for value in sent]
    return sent
