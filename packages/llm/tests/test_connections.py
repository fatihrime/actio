"""A connection to a model's server, kept between requests, on real sockets.

Only the HTTP client's own transport has connections: the in-process ones that the other
tests use have none, and say nothing of them. So each test here runs a small HTTP/1.1
server of its own, on the machine, which answers each request, in the order they come
and over whichever connection, as the test scripts it, and counts the connections it was
given and the requests it had.

- An answer read to its last event is read on to its body's end before its end is handed
  on, so that its connection is kept; whatever comes after the last event, or doesn't,
  changes nothing of the answer (`wire.read_to_end`).
- A request that a kept connection lost before any of its answer came is sent once more,
  at once, and nothing else is (`wire._sent`).

The last test alone has no server: a transport of its own says to a request's trace what
the HTTP client's own would, step by step, and loses the request. It holds what no
server here can be made to show, a connection made through a proxy among it, and that a
transport that says nothing has nothing sent again.

Every test has a time limit of its own, and each time it asserts slack of several times
over: the times it gives the client are tenths of a second.
"""

import asyncio
import contextlib
import json
import socket
import struct
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import aclosing
from dataclasses import dataclass
from typing import Any, Literal

import httpx2
import pytest

from actio_llm import (
    ChatProvider,
    ChatRequest,
    Finish,
    FinishReason,
    Ollama,
    OpenAICompatible,
    ProviderUnavailableError,
    StreamEvent,
    StreamInterruptedError,
    TextDelta,
    Timeouts,
    Timings,
    Usage,
    User,
)

pytestmark = pytest.mark.anyio

PATIENCE_S = 5.0
"""How long a test waits for the whole of what it does: far longer than any time it gives
the client, so that a client that waits for ever fails the test instead of hanging the
run."""

LONG_S = 2 * PATIENCE_S
"""A time the client is given that the test never waits out: one that ended what it does
would fail the test at its `PATIENCE_S`."""

ENDS_AFTER_S = 0.01
"""How long after an answer's last event the server here ends its body. The servers
measured ended theirs 0.4 to 7.3 ms after it."""

REQUEST = ChatRequest(model="a-model", messages=[User("hi")])


async def collect(stream: AsyncGenerator[StreamEvent]) -> list[StreamEvent]:
    async with aclosing(stream) as events:
        return [event async for event in events]


# --- The server -----------------------------------------------------------------------


@dataclass
class Peer:
    """One connection, as the server sees it while it answers a request on it."""

    server: "Server"
    reader: asyncio.StreamReader
    writer: asyncio.StreamWriter

    async def send(self, data: bytes) -> None:
        self.writer.write(data)
        await self.writer.drain()

    async def until_hung_up(self) -> None:
        """Wait, reading whatever comes, until the client closes the connection."""
        with contextlib.suppress(ConnectionError):
            await self.reader.read()
        self.server.note_hang_up()

    def reset(self) -> None:
        """End the connection with a reset: told to linger for no time, a socket is reset
        as it is closed, where a plain close, or an abort, ends it as a close."""
        sock = self.writer.get_extra_info("socket")
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        self.writer.transport.abort()


type Act = Callable[[Peer], Awaitable[bool]]
"""How the server answers one request: it writes what it writes, and says whether the
connection is kept for the next request."""


class Server:
    """Answers each request by the next of `acts`, and with none left closes the
    connection without answering."""

    def __init__(self, *acts: Act) -> None:
        self._acts = acts
        self.connections = 0
        """How many connections the client made."""
        self.requests = 0
        """How many requests came, over all of them."""
        self.hang_ups: list[float] = []
        """When the server saw the client close a connection it was answering on, by the
        event loop's clock."""
        self.hung_up = asyncio.Event()
        self.handlers: set[asyncio.Task[None]] = set()

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if (handler := asyncio.current_task()) is not None:
            self.handlers.add(handler)
        self.connections += 1
        peer = Peer(self, reader, writer)
        try:
            while await self._answer(peer):
                pass
        except ConnectionError:
            pass  # reset by the client
        finally:
            writer.close()
            with contextlib.suppress(ConnectionError):
                await writer.wait_closed()

    async def _answer(self, peer: Peer) -> bool:
        """Read the connection's next request, and answer it by the next act. False: the
        connection is over."""
        try:
            head = await peer.reader.readuntil(b"\r\n\r\n")
        except asyncio.IncompleteReadError:
            return False  # the client closed the connection between two requests
        fields = head.decode().lower().split("\r\n")
        length = sum(int(f.split(":")[1]) for f in fields if f.startswith("content-length:"))
        await peer.reader.readexactly(length)
        self.requests += 1
        act = self._acts[self.requests - 1] if self.requests <= len(self._acts) else unanswered()
        return await act(peer)

    def note_hang_up(self) -> None:
        self.hang_ups.append(asyncio.get_running_loop().time())
        self.hung_up.set()


@contextlib.asynccontextmanager
async def serving(*acts: Act) -> AsyncIterator[tuple[Server, httpx2.AsyncClient]]:
    """A server that answers by `acts`, and an HTTP client for it with the client's own
    transport, and so its own pool of connections, as the catalog's clients have."""
    server = Server(*acts)
    listening = await asyncio.start_server(server.serve, "127.0.0.1", 0)
    port = listening.sockets[0].getsockname()[1]
    try:
        async with httpx2.AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:
            yield server, client
    finally:
        listening.close()
        listening.close_clients()
        await listening.wait_closed()
        await asyncio.gather(*server.handlers)


HEAD = b"HTTP/1.1 200 OK\r\ncontent-type: text/plain\r\ntransfer-encoding: chunked\r\n\r\n"
END = b"0\r\n\r\n"
"""The end of a chunked body."""


def chunked(*parts: bytes) -> bytes:
    """Each part as a chunk of its own."""
    return b"".join(b"%x\r\n%b\r\n" % (len(part), part) for part in parts)


def answered(*parts: bytes) -> Act:
    """The response's head and `parts`, and the body's end a moment later. The connection
    is kept."""

    async def act(peer: Peer) -> bool:
        await peer.send(HEAD + chunked(*parts))
        await asyncio.sleep(ENDS_AFTER_S)
        await peer.send(END)
        return True

    return act


def held_open(*parts: bytes, then: bytes | None = None) -> Act:
    """The response's head and `parts`, and no end: nothing more, or `then` a hundred
    times a second, until the client closes the connection."""

    async def act(peer: Peer) -> bool:
        await peer.send(HEAD + chunked(*parts))
        if then is None:
            await peer.until_hung_up()
            return False
        with contextlib.suppress(ConnectionError):
            while not peer.reader.at_eof():
                await peer.send(chunked(then))
                await asyncio.sleep(0.01)
        peer.server.note_hang_up()
        return False

    return act


def broken_off(*parts: bytes) -> Act:
    """The response's head and `parts`, and the connection closed without the body's
    end."""

    async def act(peer: Peer) -> bool:
        await peer.send(HEAD + chunked(*parts))
        return False

    return act


def unanswered(*, reset: bool = False) -> Act:
    """Nothing: the connection closed as the request came, or reset."""

    async def act(peer: Peer) -> bool:
        if reset:
            peer.reset()
        return False

    return act


def silent() -> Act:
    """Nothing, until the client closes the connection."""

    async def act(peer: Peer) -> bool:
        await peer.until_hung_up()
        return False

    return act


# --- The two kinds of server ----------------------------------------------------------


@dataclass(frozen=True)
class Kind:
    """One adapter, and an answer in its server's format."""

    name: str
    made: Callable[[httpx2.AsyncClient, Timeouts], ChatProvider]
    answer: tuple[bytes, ...]
    """A whole answer's lines, its last event last."""
    events: tuple[StreamEvent, ...]
    """What the adapter makes of it."""
    after: tuple[bytes, ...]
    """What a server may write after the last event: a line that is no JSON, an error,
    and the last event again."""
    again: bytes
    """A line a server may write after the last event for ever."""

    def __str__(self) -> str:
        return self.name


def event(data: dict[str, Any] | str) -> bytes:
    """One server-sent event, as a server that speaks OpenAI's API writes it."""
    return f"data: {data if isinstance(data, str) else json.dumps(data)}\n\n".encode()


def delta(text: str) -> dict[str, Any]:
    return {"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]}


STOP = {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}

OPENAI = Kind(
    "openai-compatible",
    lambda client, timeouts: OpenAICompatible(client, provider="Example", timeouts=timeouts),
    answer=(event(delta("Hel")), event(delta("lo")), event(STOP), event("[DONE]")),
    events=(TextDelta("Hel"), TextDelta("lo"), Finish(FinishReason.STOP, None)),
    after=(event("no JSON"), event({"error": {"message": "too late"}}), event("[DONE]")),
    again=b": keep-alive\n\n",
)


def line(chunk: dict[str, Any]) -> bytes:
    """One line of Ollama's answer."""
    return json.dumps(chunk).encode() + b"\n"


def said(text: str) -> dict[str, Any]:
    return {"message": {"role": "assistant", "content": text}, "done": False}


FINAL = {"done": True, "done_reason": "stop", "prompt_eval_count": 10, "eval_count": 3}

OLLAMA = Kind(
    "ollama",
    lambda client, timeouts: Ollama(client, timeouts=timeouts, check_version=False),
    answer=(line(said("Hel")), line(said("lo")), line(FINAL)),
    events=(
        TextDelta("Hel"),
        TextDelta("lo"),
        Finish(FinishReason.STOP, Usage(10, 3), Timings(0, 0, 0, 0)),
    ),
    after=(b"no JSON\n", line({"error": "too late"}), line(FINAL)),
    again=line(said("more")),
)

KINDS = pytest.mark.parametrize("kind", [OPENAI, OLLAMA], ids=str)


# --- An answer read to its last event is read on to its body's end ---------------------


@KINDS
async def test_two_answers_in_a_row_come_over_one_connection(kind: Kind) -> None:
    """Left at its last event, an answer's body wasn't read to its end, and the HTTP
    client closed its connection: the next answer made a new one, and at a cloud
    provider each new one is a TCP and a TLS handshake."""
    async with (
        asyncio.timeout(PATIENCE_S),
        serving(answered(*kind.answer), answered(*kind.answer)) as (server, client),
    ):
        adapter = kind.made(client, Timeouts())
        first = await collect(adapter.stream(REQUEST))
        second = await collect(adapter.stream(REQUEST))

    assert first == second == list(kind.events)
    assert (server.connections, server.requests) == (1, 2)


async def test_a_model_loaded_ahead_and_the_question_after_come_over_one_connection() -> None:
    loaded = {"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "load"}
    async with (
        asyncio.timeout(PATIENCE_S),
        serving(answered(line(loaded)), answered(*OLLAMA.answer)) as (server, client),
    ):
        ollama = Ollama(client, check_version=False)
        await ollama.load("a-model", context_window=4096)
        events = await collect(ollama.stream(REQUEST))

    assert events == list(OLLAMA.events)
    assert (server.connections, server.requests) == (1, 2)


@KINDS
async def test_a_caller_that_leaves_at_the_finish_keeps_the_connection_all_the_same(
    kind: Kind,
) -> None:
    """The body is read to its end before the `Finish` is handed on. Read after it, the
    connection of a caller that closes the stream at the `Finish` was closed with it."""
    async with (
        asyncio.timeout(PATIENCE_S),
        serving(answered(*kind.answer), answered(*kind.answer)) as (server, client),
    ):
        adapter = kind.made(client, Timeouts())
        async with aclosing(adapter.stream(REQUEST)) as events:
            async for each in events:
                if isinstance(each, Finish):
                    break
        await collect(adapter.stream(REQUEST))

    assert (server.connections, server.requests) == (1, 2)


@pytest.mark.parametrize("writing", [False, True], ids=["silent", "writing on"])
@KINDS
async def test_a_body_held_open_after_the_last_event_is_read_on_only_so_long(
    kind: Kind, writing: bool
) -> None:
    """Silent, or writing on for ever: the answer is whole, and ends once the time for the
    reading on is over, and its connection is closed, not kept. The next answer comes
    over a new one."""
    limit = 0.1
    held = held_open(*kind.answer, then=kind.again if writing else None)
    loop = asyncio.get_running_loop()
    async with (
        asyncio.timeout(PATIENCE_S),
        serving(held, answered(*kind.answer)) as (server, client),
    ):
        adapter = kind.made(client, Timeouts(after_last_s=limit))
        began = loop.time()
        first = await collect(adapter.stream(REQUEST))
        took = loop.time() - began
        await server.hung_up.wait()
        second = await collect(adapter.stream(REQUEST))

    assert first == second == list(kind.events)
    assert limit <= took < limit + 1.0
    assert len(server.hang_ups) == 1
    assert (server.connections, server.requests) == (2, 2)


@KINDS
async def test_what_a_server_writes_after_the_last_event_is_neither_handed_on_nor_raised(
    kind: Kind,
) -> None:
    """A line that is no JSON, an error and the last event again, then the body's end: the
    answer is as it was, and the connection is kept."""
    async with (
        asyncio.timeout(PATIENCE_S),
        serving(answered(*kind.answer, *kind.after), answered(*kind.answer)) as (server, client),
    ):
        adapter = kind.made(client, Timeouts())
        first = await collect(adapter.stream(REQUEST))
        second = await collect(adapter.stream(REQUEST))

    assert first == second == list(kind.events)
    assert (server.connections, server.requests) == (1, 2)


@KINDS
async def test_a_connection_dropped_after_the_last_event_leaves_the_answer_whole(
    kind: Kind,
) -> None:
    """Closed without the body's end: the reading on ends there, with no error, long
    before its own time."""
    async with (
        asyncio.timeout(PATIENCE_S),
        serving(broken_off(*kind.answer)) as (_, client),
    ):
        events = await collect(kind.made(client, Timeouts(after_last_s=LONG_S)).stream(REQUEST))

    assert events == list(kind.events)


@KINDS
async def test_the_answers_time_running_out_while_its_body_is_read_on_ends_it_whole(
    kind: Kind,
) -> None:
    """No `TookTooLongError`: the whole answer had come, and been handed on, in its time.
    The reading on ends when the answer's time does, long before its own."""
    answer_s = 0.3
    loop = asyncio.get_running_loop()
    async with (
        asyncio.timeout(PATIENCE_S),
        serving(held_open(*kind.answer)) as (server, client),
    ):
        adapter = kind.made(client, Timeouts(answer_s=answer_s, after_last_s=LONG_S))
        began = loop.time()
        events = await collect(adapter.stream(REQUEST))
        took = loop.time() - began
        await server.hung_up.wait()

    assert events == list(kind.events)
    assert answer_s <= took < answer_s + 1.0


@KINDS
async def test_a_cancellation_while_the_body_is_read_on_is_let_out_as_it_came(
    kind: Kind,
) -> None:
    """The caller's own time limit, here: taken in, the stream would end with its
    `Finish`, and the time limit would raise nothing."""
    async with (
        asyncio.timeout(PATIENCE_S),
        serving(held_open(*kind.answer)) as (server, client),
    ):
        adapter = kind.made(client, Timeouts(after_last_s=LONG_S))
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.2):
                await collect(adapter.stream(REQUEST))
        await server.hung_up.wait()


@KINDS
async def test_a_stream_closed_before_its_last_event_closes_its_connection_at_once(
    kind: Kind,
) -> None:
    """That is how a stop reaches the model's server: nothing is read on, however long the
    reading on would be given."""
    loop = asyncio.get_running_loop()
    async with (
        asyncio.timeout(PATIENCE_S),
        serving(held_open(kind.answer[0])) as (server, client),
    ):
        stream = kind.made(client, Timeouts(after_last_s=LONG_S)).stream(REQUEST)
        assert await anext(stream) == kind.events[0]
        closed = loop.time()
        await stream.aclose()
        await server.hung_up.wait()

    [hung_up] = server.hang_ups
    assert hung_up - closed < 1.0


# --- A request a kept connection lost before its answer is sent once more ---------------

type Call = Literal["an answer", "a small call"]
CALLS = pytest.mark.parametrize("call", ["an answer", "a small call"])

LISTED = json.dumps({"object": "list", "data": [{"id": "a-model"}]}).encode()
"""A whole answer to the small call asked here, the list of models."""


def whole(call: Call) -> tuple[bytes, ...]:
    return OPENAI.answer if call == "an answer" else (LISTED,)


async def asked(adapter: OpenAICompatible, call: Call) -> object:
    if call == "an answer":
        return await collect(adapter.stream(REQUEST))
    return await adapter.models()


def answer_to(call: Call) -> object:
    return list(OPENAI.events) if call == "an answer" else ["a-model"]


@pytest.mark.parametrize("reset", [False, True], ids=["closed", "reset"])
@CALLS
async def test_a_request_a_kept_connection_lost_before_its_answer_is_sent_once_more(
    call: Call, reset: bool
) -> None:
    """Its server closed the connection as the request came, as a server does once it has
    kept a connection as long as it keeps one: the request goes again, at once, on a new
    connection, and is answered."""
    acts = answered(*whole(call)), unanswered(reset=reset), answered(*whole(call))
    async with asyncio.timeout(PATIENCE_S), serving(*acts) as (server, client):
        adapter = OpenAICompatible(client, provider="Example")
        await asked(adapter, call)
        answer = await asked(adapter, call)

    assert answer == answer_to(call)
    assert (server.connections, server.requests) == (2, 3)


@CALLS
async def test_a_request_sent_once_more_that_fails_so_again_is_not_sent_a_third_time(
    call: Call,
) -> None:
    """The new connection was lost the same way: its error is raised, the one the request
    would have had without a second send."""
    acts = answered(*whole(call)), unanswered(), unanswered()
    async with asyncio.timeout(PATIENCE_S), serving(*acts) as (server, client):
        adapter = OpenAICompatible(client, provider="Example")
        await asked(adapter, call)
        with pytest.raises(ProviderUnavailableError, match="can't reach Example") as caught:
            await asked(adapter, call)

    assert type(caught.value) is ProviderUnavailableError
    assert (server.connections, server.requests) == (2, 3)


async def test_a_request_is_sent_once_more_and_no_more_even_on_another_kept_connection() -> None:
    """Two connections kept, by two answers at once, and the next request loses each in
    turn: the second send's error is raised, and nothing is sent on a third."""
    acts = answered(*OPENAI.answer), answered(*OPENAI.answer), unanswered(), unanswered()
    async with asyncio.timeout(PATIENCE_S), serving(*acts) as (server, client):
        adapter = OpenAICompatible(client, provider="Example")
        await asyncio.gather(collect(adapter.stream(REQUEST)), collect(adapter.stream(REQUEST)))
        assert server.connections == 2
        with pytest.raises(ProviderUnavailableError, match="can't reach Example"):
            await collect(adapter.stream(REQUEST))

    assert (server.connections, server.requests) == (2, 4)


@CALLS
async def test_a_request_lost_on_a_connection_made_for_it_is_not_sent_again(call: Call) -> None:
    """Its server may have read it: as before, the error is raised."""
    async with asyncio.timeout(PATIENCE_S), serving(unanswered()) as (server, client):
        with pytest.raises(ProviderUnavailableError, match="can't reach Example") as caught:
            await asked(OpenAICompatible(client, provider="Example"), call)

    assert type(caught.value) is ProviderUnavailableError
    assert (server.connections, server.requests) == (1, 1)


@pytest.mark.parametrize(
    ("parts", "received"),
    [((), []), (OPENAI.answer[:1], [TextDelta("Hel")])],
    ids=["after its head", "after its first line"],
)
async def test_an_answer_a_kept_connection_lost_once_it_began_is_not_sent_again(
    parts: tuple[bytes, ...], received: list[StreamEvent]
) -> None:
    """Something of the answer came: the answer broke off, as before."""
    acts = answered(*OPENAI.answer), broken_off(*parts)
    got: list[StreamEvent] = []

    async def read(adapter: OpenAICompatible) -> None:
        async with aclosing(adapter.stream(REQUEST)) as events:
            async for each in events:
                got.append(each)  # noqa: PERF401 - the list must outlive the exception

    async with asyncio.timeout(PATIENCE_S), serving(*acts) as (server, client):
        adapter = OpenAICompatible(client, provider="Example")
        await collect(adapter.stream(REQUEST))
        with pytest.raises(StreamInterruptedError, match="the connection to Example broke"):
            await read(adapter)

    assert got == received
    assert (server.connections, server.requests) == (1, 2)


async def test_a_small_call_a_kept_connection_lost_once_its_answer_began_is_not_sent_again() -> (
    None
):
    acts = answered(LISTED), broken_off()
    async with asyncio.timeout(PATIENCE_S), serving(*acts) as (server, client):
        adapter = OpenAICompatible(client, provider="Example")
        await adapter.models()
        with pytest.raises(ProviderUnavailableError, match="can't reach Example") as caught:
            await adapter.models()

    assert type(caught.value) is ProviderUnavailableError
    assert (server.connections, server.requests) == (1, 2)


@CALLS
async def test_no_time_limit_is_a_reason_to_send_a_request_again(call: Call) -> None:
    """On a kept connection, the server took the request and said nothing: the request
    ends when its time is over, as before, and isn't sent again. Only that request is
    given a short time: the two adapters share the client, and its kept connection."""
    message = "didn't start answering within 0.2 s" if call == "an answer" else "can't reach"
    acts = answered(*whole(call)), silent()
    async with asyncio.timeout(PATIENCE_S), serving(*acts) as (server, client):
        await asked(OpenAICompatible(client, provider="Example"), call)
        timeouts = Timeouts(first_event_s=0.2, request_s=0.2)
        hurried = OpenAICompatible(client, provider="Example", timeouts=timeouts)
        with pytest.raises(ProviderUnavailableError, match=message) as caught:
            await asked(hurried, call)

    assert type(caught.value) is ProviderUnavailableError
    assert (server.connections, server.requests) == (1, 2)


# --- What the HTTP client says of a request decides it ---------------------------------


class Saying(httpx2.AsyncBaseTransport):
    """A transport of the test's own, with no connections: of every request it says
    `steps` to the request's trace, as the HTTP client's own transport says its steps,
    and then loses the request."""

    def __init__(self, *steps: str) -> None:
        self._steps = steps
        self.requests = 0

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        self.requests += 1
        trace = request.extensions.get("trace")
        if trace is not None:
            for step in self._steps:
                await trace(step, {})
        raise httpx2.ReadError("lost")


SENT = "http11.send_request_headers.started"


@pytest.mark.parametrize(
    ("steps", "sends"),
    [
        ((SENT, "http11.receive_response_headers.failed"), 2),
        ((), 1),
        (("connection.connect_tcp.started", SENT), 1),
        (("socks.connect_tcp.started", "socks.setup_socks5_connection.started", SENT), 1),
        (("http2.send_request_headers.started",), 1),
        ((SENT, "http11.receive_response_headers.complete"), 1),
    ],
    ids=[
        "the exchange alone",
        "nothing",
        "a connection made",
        "a connection made through a proxy",
        "another protocol",
        "the head came",
    ],
)
@CALLS
async def test_only_a_request_said_to_have_gone_out_on_a_kept_connection_is_sent_again(
    call: Call, steps: tuple[str, ...], sends: int
) -> None:
    """A request is taken to have gone out on a kept connection only when the HTTP client
    named steps of the HTTP/1.1 exchange and nothing else. A transport that says nothing,
    as the in-process ones of the other tests, has nothing sent again; neither has a
    connection made for the request, by whatever part of the client, nor another
    protocol's exchange, nor a request whose response's head came. The first case shows
    that what this transport says is heard: its request is sent once more."""
    transport = Saying(*steps)
    async with (
        asyncio.timeout(PATIENCE_S),
        httpx2.AsyncClient(base_url="http://provider.test", transport=transport) as client,
    ):
        with pytest.raises(ProviderUnavailableError, match="can't reach Example"):
            await asked(OpenAICompatible(client, provider="Example"), call)

    assert transport.requests == sends
