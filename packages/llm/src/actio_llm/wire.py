"""Talking HTTP to a provider under deadlines. Shared by the adapters.

The part worth sharing is `stream_lines`: reading a streamed answer so that a silent
provider is noticed, a slow caller is not mistaken for one, an answer is given only so
long as a whole, and closing the stream closes the connection. The time for the whole
is the one deadline that counts the caller's own time too: it is a bound, which a server
that sends faster than it is read would otherwise stretch for ever.

A connection is kept for the next request, by the HTTP client, only when its response
was read to the end. So an adapter that has read an answer's last event reads the rest
of its body before it hands the answer's end on (`read_to_end`). And a request that a
kept connection lost before any of its answer came, as when the server closed the
connection while the request was on its way, is sent once more, at once (`_sent`).
"""

import asyncio
import contextlib
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

import httpx2

from actio_llm.errors import (
    ConnectionFailedError,
    LLMError,
    ProviderError,
    ProviderUnavailableError,
    StreamInterruptedError,
    TookTooLongError,
)


@dataclass(frozen=True, slots=True)
class Timeouts:
    """How long to wait, in seconds, at each stage of a call."""

    connect_s: float = 3.0
    first_event_s: float = 90.0
    """From sending a chat request to the first line of its answer. Generous: for a
    local model it covers a cold load, and waiting in the queue behind another request;
    Ollama's adapter gives a request that offers tools `answer_s` instead."""
    idle_s: float = 20.0
    """Between two lines of an answer; Ollama's adapter gives a request that offers tools
    `answer_s` instead."""
    answer_s: float = 300.0
    """From sending a chat request to the end of its answer, by the clock: the caller's
    own time between two lines counts too. A full answer of 4,096 tokens in 300 seconds
    is 13.7 tokens a second. The first line has to come within it as well."""
    after_last_s: float = 0.25
    """From an answer's last event to the end of its body, which is read so that the
    connection is kept for the next request: past it, the connection is closed, and the
    answer ends all the same. Measured, the body ended within 0.4 to 7.3 ms of the last
    event, at Groq and at the Gemini API."""
    request_s: float = 10.0
    """For the small calls, such as listing models."""


type Rejection = Callable[[httpx2.Response, str], LLMError]
"""Builds the error for a response that isn't 200, from the response and its body."""


def _unpacked_badly(provider: str, error: httpx2.DecodingError) -> ProviderError:
    """A body that says it is compressed, and can't be unpacked. The HTTP client's error
    for it is none of its errors of the connection (`TransportError`), so it is caught
    by its own name wherever a body is read."""
    return ProviderError(f"{provider} sent an answer that can't be unpacked: {error!r}")


class _Trace:
    """What the HTTP client says, through its `trace` extension, of one send of a
    request: the name of each step it took, the part of the client that took it first.
    On a kept connection it names the steps of the HTTP/1.1 exchange alone, `http11.`.
    Anything else it names is no such send: a connection made for the request
    (`connection.`), one made through a proxy (`socks.`, `proxy.`), or another protocol
    (`http2.`). A transport that has no connections, as the tests' in-process ones,
    says nothing."""

    def __init__(self) -> None:
        self._went_out = False
        self._only_the_exchange = True
        self._head = False

    async def __call__(self, name: str, _info: Mapping[str, Any]) -> None:
        if not name.startswith("http11."):
            self._only_the_exchange = False
            return
        self._went_out = True
        if name == "http11.receive_response_headers.complete":
            self._head = True

    @property
    def lost_on_a_kept_connection(self) -> bool:
        """Whether the request went out on a connection kept from an earlier one, and
        nothing of its response's head came."""
        return self._went_out and self._only_the_exchange and not self._head


async def _sent[T](send: Callable[[_Trace], Awaitable[T]]) -> T:
    """What `send` returns, given a trace of its own. A request that went out on a
    connection kept from an earlier one, and lost it before anything of its response's
    head came, is sent once more, at once, on whatever connection the HTTP client then
    gives it: its server may have closed the connection as the request came. Only for a
    connection lost, never for a time limit, and only once: the second send's error is
    raised as it comes."""
    trace = _Trace()
    try:
        return await send(trace)
    except (httpx2.NetworkError, httpx2.RemoteProtocolError):
        if not trace.lost_on_a_kept_connection:
            raise
    return await send(_Trace())


async def stream_lines(
    client: httpx2.AsyncClient,
    path: str,
    body: dict[str, Any],
    *,
    provider: str,
    timeouts: Timeouts,
    rejection: Rejection,
) -> AsyncGenerator[str]:
    """POST `body` as JSON and yield the answer's non-empty lines as they arrive.

    - No connection, known at once: `ConnectionFailedError`. Nothing was sent, but for
      a request that a kept connection had lost first (below).
    - Nothing within `first_event_s`, or within `answer_s` when that is shorter, or the
      connection failed otherwise before the answer began: `ProviderUnavailableError`.
      Nothing was generated.
    - A gap longer than `idle_s`, or a dropped connection, after the first line:
      `StreamInterruptedError`.
    - The answer not over `answer_s` after the request was sent, after the first line:
      `TookTooLongError`, whatever the server is doing, and however much of its answer
      has arrived already. No line is handed on once that time is over. A silence that
      both times would end is the one that is over first.
    - A status other than 200: whatever `rejection` returns.

    A request that a kept connection lost before any of its answer came is sent once
    more first (`_sent`), within the same times, which count from the first send.

    Closing the generator closes the connection, and so does each of these errors. A
    stream read to its end leaves its connection to the HTTP client, which keeps it.
    """
    loop = asyncio.get_running_loop()
    sent = loop.time()
    # Before the first line, whichever of the two times is over first ends the wait.
    begins_within_s = min(timeouts.first_event_s, timeouts.answer_s)
    first_deadline = sent + begins_within_s
    answer_deadline = sent + timeouts.answer_s
    too_slow = ProviderUnavailableError(
        f"{provider} didn't start answering within {begins_within_s:g} s"
    )
    too_long = TookTooLongError(
        f"{provider} was still answering after {timeouts.answer_s:g} s, the most an answer is given"
    )
    # No read timeout from the HTTP client: a timeout that spans a `yield` would also
    # count the consumer's time. Each read gets its own deadline below instead.
    http_timeout = httpx2.Timeout(
        connect=timeouts.connect_s, read=None, write=timeouts.request_s, pool=timeouts.connect_s
    )
    async with contextlib.AsyncExitStack() as stack:

        async def send(trace: _Trace) -> httpx2.Response:
            return await stack.enter_async_context(
                client.stream(
                    "POST", path, json=body, timeout=http_timeout, extensions={"trace": trace}
                )
            )

        try:
            async with asyncio.timeout_at(first_deadline):
                response = await _sent(send)
                if response.status_code != 200:
                    text = (await response.aread()).decode(errors="replace")
                    raise rejection(response, text)
        except TimeoutError as error:
            raise too_slow from error
        except httpx2.ConnectError as error:
            raise ConnectionFailedError(f"can't reach {provider}: {error!r}") from error
        except httpx2.TransportError as error:
            raise ProviderUnavailableError(f"can't reach {provider}: {error!r}") from error
        except httpx2.DecodingError as error:
            raise _unpacked_badly(provider, error) from error

        lines = response.aiter_lines()
        started = False
        while True:
            idle_deadline = loop.time() + timeouts.idle_s
            deadline = min(idle_deadline, answer_deadline) if started else first_deadline
            try:
                async with asyncio.timeout_at(deadline):
                    line = await anext(lines, None)
            except TimeoutError as error:
                if not started:
                    raise too_slow from error
                if answer_deadline <= idle_deadline:
                    raise too_long from error
                raise StreamInterruptedError(
                    f"{provider} sent nothing for {timeouts.idle_s:g} s in the middle of an answer"
                ) from error
            except httpx2.TransportError as error:
                raise StreamInterruptedError(
                    f"the connection to {provider} broke: {error!r}"
                ) from error
            except httpx2.DecodingError as error:
                if not started:
                    raise _unpacked_badly(provider, error) from error
                raise StreamInterruptedError(
                    f"{provider}'s answer couldn't be unpacked half-way: {error!r}"
                ) from error
            if line is None:
                return
            # A line received already is read without waiting, however late it is read:
            # a deadline around the read alone would hand on every line a slow caller has
            # fallen behind by. So the clock is asked before anything is handed on.
            if loop.time() >= answer_deadline:
                raise too_long if started else too_slow
            if line.strip():
                started = True
                yield line


async def read_to_end(lines: AsyncGenerator[str], *, timeouts: Timeouts) -> None:
    """Once an answer's last event was read from `lines`, a stream of `stream_lines`:
    read the rest of its body, for `timeouts.after_last_s` at the most. An adapter calls
    it before it hands the answer's end on, so that the connection is back with the HTTP
    client, kept for the next request, whatever its caller does after.

    Nothing that happens on the connection changes the answer by then. What comes after
    the last event is neither parsed nor handed on, and a silence or a body longer than
    the limit, a connection that breaks, a body that can't be unpacked, and the answer's
    own time running out each end the reading on, with no error: the connection is
    closed, and isn't kept. A cancellation is let out as it came, and so is anything
    that is no `LLMError`, a mistake of Actio's own.

    The stream is over when this returns, and its response closed, however the reading
    on ended: by the body's end, or by what was raised inside `lines`, the time limit's
    cancellation among it, which ends a generator as its end does."""
    with contextlib.suppress(TimeoutError, LLMError):
        async with asyncio.timeout(timeouts.after_last_s):
            async for _ in lines:
                pass


async def request_json(
    client: httpx2.AsyncClient,
    method: str,
    path: str,
    *,
    provider: str,
    timeouts: Timeouts,
    rejection: Rejection,
    body: dict[str, Any] | None = None,
    within_s: float | None = None,
) -> dict[str, Any]:
    """One of the small calls: send a request and return the JSON object it answers with.
    No connection, known at once, is a `ConnectionFailedError`, as for `stream_lines`. A
    request that a kept connection lost before any of its answer came is sent once more
    first (`_sent`), with the small call's time again.

    `within_s`, for a call that takes longer than a small one, such as texts embedded:
    the whole call is given that long, by the clock, from the moment it is sent to its
    answer read whole, a second send included, in the place of the small call's time for
    each read (`timeouts.request_s`). Over, it is a `ProviderUnavailableError`."""
    if within_s is None:
        timeout = httpx2.Timeout(timeouts.request_s, connect=timeouts.connect_s)
    else:
        # As `stream_lines` has it: no read timeout from the HTTP client, whose time
        # would start again at each read. The time limit around the call bounds it.
        timeout = httpx2.Timeout(
            connect=timeouts.connect_s, read=None, write=timeouts.request_s, pool=timeouts.connect_s
        )

    async def send(trace: _Trace) -> httpx2.Response:
        return await client.request(
            method, path, json=body, timeout=timeout, extensions={"trace": trace}
        )

    try:
        async with asyncio.timeout(within_s):
            response = await _sent(send)
    except TimeoutError as error:
        if within_s is None:
            raise
        raise ProviderUnavailableError(
            f"{provider} didn't answer {path} within {within_s:g} s"
        ) from error
    except httpx2.ConnectError as error:
        raise ConnectionFailedError(f"can't reach {provider}: {error!r}") from error
    except httpx2.TransportError as error:
        raise ProviderUnavailableError(f"can't reach {provider}: {error!r}") from error
    except httpx2.DecodingError as error:
        raise ProviderError(
            f"{provider} answered {path} with something that can't be unpacked: {error!r}"
        ) from error
    if response.status_code != 200:
        raise rejection(response, response.text)
    try:
        data = response.json()
    except (ValueError, RecursionError) as error:
        raise ProviderError(f"{provider} answered {path} with something that isn't JSON") from error
    if not isinstance(data, dict):
        raise ProviderError(f"{provider} answered {path} with JSON that isn't an object")
    return data
