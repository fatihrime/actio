"""The fetcher that reads an address from the web, and connects only to public addresses
(`actio.core.fetching`): what it refuses, and how a hop is asked.

No test here resolves a real name or leaves the machine. Every name goes through a
resolver of the test's own (`Names`), and every connection through a network of the
test's own (`Network`): each transport the fetcher makes is the product's own,
`fetching.direct`, and the request is sent to a small HTTP/1.1 server the test started
on 127.0.0.1, in the place of the address the fetcher vetted, the request otherwise as
the fetcher made it. So the test sees the URL with the address, the `Host` and the TLS
name, and the product's own transport connects, speaks TLS and reads. Over TLS the
server's certificate is made by an authority the test makes (`trustme`), for the names
the test asks by, and nothing of it is written to the repository.

What the answer may do, redirects, bounds and time limits among it, is tested in
`test_fetching_answers.py`, with the helpers here.

Every test has a time limit, `PATIENCE_S`, so that a fetcher that waits for ever fails
its test instead of hanging the run.
"""

import asyncio
import contextlib
import logging
import socket
import ssl
import traceback
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from http import HTTPStatus
from ipaddress import ip_address
from pathlib import Path

import httpx2
import pytest
import trustme
from hypothesis import example, given, settings
from hypothesis import strategies as st

import actio
from actio.core import fetching
from actio.core.fetching import (
    CONNECTED_WITHIN_S,
    REDIRECTS_AT_MOST,
    Fetched,
    Fetcher,
    NotFetchedError,
    Why,
)

pytestmark = pytest.mark.anyio

PATIENCE_S = 5.0
"""How long a test waits for the whole of what it does: far longer than any fetch here
needs, so that a fetcher that waits for ever fails the test instead of hanging the run."""

SHORT_S = 0.3
"""The time a test gives a fetch that it means to see run out."""


# --- The server -------------------------------------------------------------------------


@dataclass
class Asked:
    """A request as the server read it: its target, and its headers in their order, each
    name in lower case."""

    target: str
    headers: list[tuple[str, str]]

    def header(self, name: str) -> list[str]:
        """The values of the header `name`, in their order."""
        return [value for each, value in self.headers if each == name]


@dataclass
class Connection:
    """One connection the server was given, and the requests it read on it."""

    reader: asyncio.StreamReader
    writer: asyncio.StreamWriter
    asked: list[Asked] = field(default_factory=list)
    closed: asyncio.Event = field(default_factory=asyncio.Event)
    """Set when the server saw the client close the connection."""

    async def send(self, data: bytes) -> None:
        self.writer.write(data)
        await self.writer.drain()

    async def until_closed(self) -> None:
        """Wait, reading whatever comes, until the client closes the connection."""
        with contextlib.suppress(ConnectionError, ssl.SSLError):
            await self.reader.read()
        self.closed.set()


type Act = Callable[[Connection], Awaitable[bool]]
"""How the server answers one request: it writes what it writes, and says whether it reads
another request on the same connection."""


class Server:
    """Answers the requests it is sent, over whichever connection they come, by `acts` in
    their order, and with none left holds the connection without a word."""

    def __init__(self, acts: Sequence[Act]) -> None:
        self._acts = list(acts)
        self.port = 0
        self.connections: list[Connection] = []
        self.names: list[str | None] = []
        """The name each TLS connection asked for (SNI), in the order they came."""
        self.requested = asyncio.Event()
        """Set when a request was read."""
        self._handlers: set[asyncio.Task[None]] = set()

    @property
    def asked(self) -> list[Asked]:
        """Every request read, in their order, over all connections."""
        return [asked for connection in self.connections for asked in connection.asked]

    def note_name(self, _: ssl.SSLObject, name: str | None, __: ssl.SSLContext) -> None:
        self.names.append(name)

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if (handler := asyncio.current_task()) is not None:
            self._handlers.add(handler)
        connection = Connection(reader, writer)
        self.connections.append(connection)
        try:
            while await self._answer(connection):
                pass
        except (ConnectionError, ssl.SSLError):
            connection.closed.set()  # the client went away while it was answered
        finally:
            writer.close()
            with contextlib.suppress(ConnectionError, ssl.SSLError):
                await writer.wait_closed()

    async def _answer(self, connection: Connection) -> bool:
        """Read the connection's next request and answer it by the next act. False: the
        connection is over."""
        try:
            head = await connection.reader.readuntil(b"\r\n\r\n")
        except asyncio.IncompleteReadError:
            connection.closed.set()  # the client closed the connection between two requests
            return False
        line, *fields = head.decode("latin-1").removesuffix("\r\n\r\n").split("\r\n")
        headers = [(name.strip().lower(), value.strip()) for name, _, value in _split(fields)]
        connection.asked.append(Asked(target=line.split(" ")[1], headers=headers))
        self.requested.set()
        number = len(self.asked)
        act = self._acts[number - 1] if number <= len(self._acts) else held
        return await act(connection)

    async def stop(self) -> None:
        for handler in self._handlers:
            handler.cancel()
        await asyncio.gather(*self._handlers, return_exceptions=True)


def _split(fields: list[str]) -> list[tuple[str, str, str]]:
    return [each.partition(":") for each in fields]


@contextlib.asynccontextmanager
async def serving(*acts: Act, tls: ssl.SSLContext | None = None) -> AsyncIterator[Server]:
    """A server on 127.0.0.1 that answers by `acts`, over TLS when it is given `tls`."""
    server = Server(acts)
    if tls is not None:
        tls.sni_callback = server.note_name
    listening = await asyncio.start_server(server.serve, "127.0.0.1", 0, ssl=tls)
    server.port = listening.sockets[0].getsockname()[1]
    try:
        yield server
    finally:
        listening.close()
        listening.close_clients()
        await server.stop()
        await listening.wait_closed()


def head(status: int = 200, *headers: tuple[str, str]) -> bytes:
    """An answer's head: its status line, and its headers in their order."""
    lines = [f"HTTP/1.1 {status} {HTTPStatus(status).phrase}", *(f"{n}: {v}" for n, v in headers)]
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")


def answer(status: int = 200, *headers: tuple[str, str], body: bytes = b"") -> Act:
    """An answer whole, its length said, on a connection kept for another request."""

    async def act(connection: Connection) -> bool:
        await connection.send(head(status, *headers, ("Content-Length", str(len(body)))) + body)
        return True

    return act


def chunks(*parts: bytes) -> bytes:
    """Each part as a chunk of a body sent in chunks, and the body's end."""
    return b"".join(b"%x\r\n%b\r\n" % (len(part), part) for part in parts) + b"0\r\n\r\n"


async def held(connection: Connection) -> bool:
    """No answer: the connection is held, without a word, until the client closes it."""
    await connection.until_closed()
    return False


# --- The resolver and the network -------------------------------------------------------


class Names:
    """A resolver of the test's own: each name to the addresses the test gives it, and
    each ask noted. A name it wasn't given raises as the system's resolver does for a
    name nobody knows, in words that quote it."""

    def __init__(self, table: Mapping[str, Sequence[str]] | None = None) -> None:
        self._table = dict(table or {})
        self.asked: list[tuple[str, int]] = []

    async def __call__(self, host: str, port: int) -> Sequence[str]:
        self.asked.append((host, port))
        if host not in self._table:
            raise socket.gaierror(socket.EAI_NONAME, f"{host} is known to nobody")
        return self._table[host]


async def unresolved(host: str, port: int) -> Sequence[str]:
    """A resolver that fails the test when it is asked."""
    pytest.fail(f"{host}:{port} was resolved")


def no_way_out(_: ssl.SSLContext) -> httpx2.AsyncBaseTransport:
    """A network that fails the test when a transport is made for a hop."""
    pytest.fail("a hop was asked")


@dataclass(frozen=True)
class Sent:
    """A request as the fetcher made it, before the test's network sent it on."""

    url: httpx2.URL
    headers: list[tuple[str, str]]
    """In their order, each name in lower case."""
    extensions: dict[str, object]

    @property
    def host(self) -> str:
        """The host its URL names, as it was sent: `URL.host` would decode a name's IDNA,
        and raise for one it can't."""
        return self.url.raw_host.decode("ascii")


class Network:
    """The fetcher's way out in a test, as its `transport`: each transport it makes is
    the product's own, `fetching.direct`, made with the fetcher's TLS context, which is
    sent each request to `server` in the place of the address the request names, once
    the request is noted. An address of `unreachable` raises the error given for it
    instead, as an address that can't be connected to does."""

    def __init__(
        self,
        server: Server | None = None,
        *,
        unreachable: Mapping[str, type[httpx2.TransportError]] | None = None,
        port: int | None = None,
    ) -> None:
        self._server = server
        self._port = port
        self._unreachable = dict(unreachable or {})
        self.sent: list[Sent] = []
        self.made = 0
        """How many transports the fetcher made."""

    def __call__(self, context: ssl.SSLContext) -> httpx2.AsyncBaseTransport:
        self.made += 1
        return _Rerouted(self, fetching.direct(context))

    def to(self, request: httpx2.Request) -> httpx2.Request:
        """`request` noted, and sent on to the server; or the error of an address that
        can't be connected to."""
        sent = Sent(request.url, request.headers.multi_items(), dict(request.extensions))
        self.sent.append(sent)
        unreachable = self._unreachable.get(sent.host)
        if unreachable is not None:
            raise unreachable("the test's network can't reach it")
        port = self._server.port if self._server is not None else self._port
        if port is None:
            pytest.fail("a request had nowhere to go")
        request.url = request.url.copy_with(host="127.0.0.1", port=port)
        return request


class _Rerouted(httpx2.AsyncBaseTransport):
    def __init__(self, network: Network, direct: httpx2.AsyncBaseTransport) -> None:
        self._network = network
        self._direct = direct

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        return await self._direct.handle_async_request(self._network.to(request))

    async def aclose(self) -> None:
        await self._direct.aclose()


# --- Certificates -----------------------------------------------------------------------


@pytest.fixture(scope="module")
def authority() -> trustme.CA:
    """A certificate authority of the test's own, made in memory."""
    return trustme.CA()


def certified(authority: trustme.CA, *names: str) -> ssl.SSLContext:
    """A server's TLS context, with a certificate of `authority` for `names`."""
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    authority.issue_cert(*names).configure_cert(context)
    return context


def trusting(authority: trustme.CA) -> ssl.SSLContext:
    """A client's TLS context that trusts `authority`, verifying as Python 3.13's
    default context does."""
    context = ssl.create_default_context()
    authority.configure_trust(context)
    return context


# --- Fetching ---------------------------------------------------------------------------


async def fetched(fetcher: Fetcher, url: str) -> Fetched:
    async with asyncio.timeout(PATIENCE_S):
        return await fetcher.fetch(url)


async def refused(fetcher: Fetcher, url: str) -> NotFetchedError:
    async with asyncio.timeout(PATIENCE_S):
        with pytest.raises(NotFetchedError) as raised:
            await fetcher.fetch(url)
    return raised.value


async def closed(connection: Connection) -> None:
    """Wait until the server saw the client close `connection`."""
    async with asyncio.timeout(PATIENCE_S):
        await connection.closed.wait()


# --- Which addresses are public ---------------------------------------------------------


@pytest.mark.parametrize(
    ("address", "verdict"),
    [
        pytest.param("127.0.0.1", False, id="loopback"),
        pytest.param("127.255.255.254", False, id="loopback, its far end"),
        pytest.param("10.0.0.5", False, id="private, 10/8"),
        pytest.param("172.16.0.1", False, id="private, 172.16/12"),
        pytest.param("172.31.255.254", False, id="private, 172.16/12, its far end"),
        pytest.param("192.168.1.1", False, id="private, 192.168/16"),
        pytest.param("169.254.169.254", False, id="link-local, a cloud's metadata"),
        pytest.param("100.64.0.1", False, id="carrier-grade NAT"),
        pytest.param("100.100.100.200", False, id="carrier-grade NAT, Alibaba's metadata"),
        pytest.param("192.0.0.192", False, id="IETF protocol assignments, Oracle's metadata"),
        pytest.param("168.63.129.16", False, id="Azure's metadata and wire server"),
        pytest.param("0.0.0.0", False, id="this host"),  # noqa: S104 - an address judged, never bound
        pytest.param("255.255.255.255", False, id="broadcast"),
        pytest.param("224.0.0.1", False, id="multicast"),
        pytest.param("239.255.255.250", False, id="multicast, SSDP"),
        pytest.param("192.0.2.1", False, id="documentation, TEST-NET-1"),
        pytest.param("198.51.100.1", False, id="documentation, TEST-NET-2"),
        pytest.param("203.0.113.1", False, id="documentation, TEST-NET-3"),
        pytest.param("198.18.0.1", False, id="benchmarking"),
        pytest.param("240.0.0.1", False, id="reserved, 240/4"),
        pytest.param("8.8.8.8", True, id="public"),
        pytest.param("1.1.1.1", True, id="public, another"),
        pytest.param("168.63.129.17", True, id="public, beside Azure's server"),
        pytest.param("::1", False, id="IPv6 loopback"),
        pytest.param("::", False, id="IPv6 unspecified"),
        pytest.param("fe80::1", False, id="IPv6 link-local"),
        pytest.param("fe80::1%eth0", False, id="IPv6 link-local, with a zone"),
        pytest.param("fec0::1", False, id="IPv6 site-local"),
        pytest.param("fc00::1", False, id="IPv6 unique local"),
        pytest.param("fd00:ec2::254", False, id="IPv6 unique local, AWS's metadata"),
        pytest.param("ff02::1", False, id="IPv6 multicast, link"),
        pytest.param("ff0e::1", False, id="IPv6 multicast, global"),
        pytest.param("::ffff:127.0.0.1", False, id="IPv4-mapped loopback"),
        pytest.param("::ffff:169.254.169.254", False, id="IPv4-mapped metadata"),
        pytest.param("::ffff:168.63.129.16", False, id="IPv4-mapped Azure's server"),
        pytest.param("::ffff:8.8.8.8", True, id="IPv4-mapped public"),
        pytest.param("::127.0.0.1", False, id="IPv4-compatible loopback"),
        pytest.param("::8.8.8.8", False, id="IPv4-compatible public, reserved whole"),
        pytest.param("64:ff9b::7f00:1", False, id="NAT64 of loopback"),
        pytest.param("64:ff9b::a9fe:a9fe", False, id="NAT64 of the metadata"),
        pytest.param("64:ff9b::a83f:8110", False, id="NAT64 of Azure's server"),
        pytest.param("64:ff9b::808:808", True, id="NAT64 of a public address"),
        pytest.param("64:ff9b:1::808:808", False, id="NAT64 for local use"),
        pytest.param("2002:7f00:1::", False, id="6to4 of loopback"),
        pytest.param("2002:808:808::", False, id="6to4 of a public address, refused whole"),
        pytest.param("2001::1", False, id="Teredo"),
        pytest.param("2001:db8::1", False, id="IPv6 documentation"),
        pytest.param("100::1", False, id="IPv6 discard"),
        pytest.param("2606:4700:4700::1111", True, id="IPv6 public"),
        pytest.param("2001:4860:4860::8888", True, id="IPv6 public, another"),
    ],
)
def test_an_address_is_public_by_the_registry_less_what_reaches_inside(
    address: str, verdict: bool
) -> None:
    assert fetching.public(ip_address(address)) is verdict


# --- The address as written -------------------------------------------------------------


LONGEST_NAME = ".".join(["a" * 63, "b" * 63, "c" * 63, "d" * 61])
"""A name of 253 characters, the most a name may have, in labels of 63 at the most."""

WIDE_127 = "".join(chr(0xFF10 + int(digit)) for digit in "127")
"""127 in the digits of full width, U+FF11, U+FF12 and U+FF17, which IDNA would make
plain digits."""


@pytest.mark.parametrize(
    ("url", "why"),
    [
        pytest.param("ftp://example.com/", Why.UNSUPPORTED, id="ftp"),
        pytest.param("file:///etc/passwd", Why.UNSUPPORTED, id="file"),
        pytest.param("gopher://example.com/", Why.UNSUPPORTED, id="gopher"),
        pytest.param("data:text/plain,hello", Why.UNSUPPORTED, id="data"),
        pytest.param("javascript:alert(1)", Why.UNSUPPORTED, id="javascript"),
        pytest.param("ws://example.com/", Why.UNSUPPORTED, id="ws"),
        pytest.param("//example.com/", Why.UNSUPPORTED, id="no scheme, a host"),
        pytest.param("example.com", Why.UNSUPPORTED, id="no scheme"),
        pytest.param("http://user:pw@example.com/", Why.UNSUPPORTED, id="a user and password"),
        pytest.param("http://user@example.com/", Why.UNSUPPORTED, id="a user"),
        pytest.param("http://example.com@127.0.0.1/", Why.UNSUPPORTED, id="a name as the user"),
        pytest.param(
            "http://example.com\\@127.0.0.1/", Why.UNSUPPORTED, id="a name and a backslash"
        ),
        pytest.param("http://example.com:8080/", Why.UNSUPPORTED, id="port 8080"),
        pytest.param("http://example.com:22/", Why.UNSUPPORTED, id="port 22"),
        pytest.param("https://example.com:8443/", Why.UNSUPPORTED, id="port 8443"),
        pytest.param("http://example.com:99999/", Why.UNSUPPORTED, id="port 99999"),
        pytest.param("http://example.com:0/", Why.UNSUPPORTED, id="port 0"),
        pytest.param("http://127.0.0.1:8000/metrics", Why.UNSUPPORTED, id="the API's port"),
        pytest.param("http://2130706433/", Why.UNSUPPORTED, id="decimal"),
        pytest.param("http://017700000001/", Why.UNSUPPORTED, id="octal, whole"),
        pytest.param("http://0177.0.0.1/", Why.UNSUPPORTED, id="octal, dotted"),
        pytest.param("http://0x7f000001/", Why.UNSUPPORTED, id="hex"),
        pytest.param("http://0X7F000001/", Why.UNSUPPORTED, id="hex, in capitals"),
        pytest.param("http://0x7f.0.0.1/", Why.UNSUPPORTED, id="hex, dotted"),
        pytest.param("http://127.1/", Why.UNSUPPORTED, id="short"),
        pytest.param("http://1.1.1.1.1/", Why.UNSUPPORTED, id="five parts"),
        pytest.param("http://0/", Why.UNSUPPORTED, id="0"),
        pytest.param("http://127.0.0.1./", Why.UNSUPPORTED, id="an address with a dot after"),
        pytest.param("http://pages.0x/", Why.UNSUPPORTED, id="a last label of 0x"),
        pytest.param("http://%31%32%37.0.0.1/", Why.UNSUPPORTED, id="percent-encoded"),
        pytest.param("http://ex%41mple.com/", Why.UNSUPPORTED, id="percent-encoded, a letter"),
        pytest.param("http://exa mple.com/", Why.UNSUPPORTED, id="a space"),
        pytest.param("http://*.example/", Why.UNSUPPORTED, id="a star"),
        pytest.param("http://pages..example/", Why.UNSUPPORTED, id="an empty label"),
        pytest.param("http://pages.example../", Why.UNSUPPORTED, id="two dots after"),
        pytest.param("http:///path", Why.UNSUPPORTED, id="no host"),
        pytest.param("http://:80/", Why.UNSUPPORTED, id="no host, a port"),
        pytest.param("http://[fe80::1%25lo0]/", Why.UNSUPPORTED, id="a zone"),
        pytest.param("http://[2606:4700:4700::1111%25eth0]/", Why.UNSUPPORTED, id="a zone, public"),
        pytest.param("http://[fe80::1%25é]/", Why.UNSUPPORTED, id="a zone that isn't ASCII"),
        pytest.param("http://[::1%25a]b]/", Why.UNSUPPORTED, id="a zone with a bracket in it"),
        pytest.param("http://[1.2.3.4]/", Why.UNSUPPORTED, id="IPv4 in brackets"),
        pytest.param(f"http://{WIDE_127}.0.0.1/", Why.UNSUPPORTED, id="digits of full width"),
        pytest.param("http://example.com/\r\nX-Header: y", Why.UNSUPPORTED, id="a line break"),
        pytest.param("http://exa\tmple.com/", Why.UNSUPPORTED, id="a tab"),
        pytest.param("http://pages.example/" + "a" * 2_028, Why.UNSUPPORTED, id="2,049 characters"),
        pytest.param(f"http://{LONGEST_NAME}a/", Why.UNSUPPORTED, id="a name of 254 characters"),
        pytest.param(f"http://{'a' * 64}.example/", Why.UNSUPPORTED, id="a label of 64 characters"),
        pytest.param("http://127.0.0.1/", Why.PRIVATE, id="loopback"),
        pytest.param("http://127。0。0。1/", Why.PRIVATE, id="loopback, ideographic full stops"),
        pytest.param("http://169.254.169.254/latest/meta-data/", Why.PRIVATE, id="metadata"),
        pytest.param("http://10.0.0.5/", Why.PRIVATE, id="private"),
        pytest.param("http://0.0.0.0/", Why.PRIVATE, id="this host"),
        pytest.param("https://168.63.129.16/", Why.PRIVATE, id="Azure's server"),
        pytest.param("http://[::1]/", Why.PRIVATE, id="IPv6 loopback"),
        pytest.param("http://[fd00:ec2::254]/", Why.PRIVATE, id="IPv6 metadata"),
        pytest.param("http://[::ffff:127.0.0.1]/", Why.PRIVATE, id="IPv4-mapped loopback"),
        pytest.param("http://[::ffff:a9fe:a9fe]/", Why.PRIVATE, id="IPv4-mapped metadata, hex"),
        pytest.param("http://[64:ff9b::7f00:1]/", Why.PRIVATE, id="NAT64 of loopback"),
    ],
)
async def test_an_address_as_written_is_refused_before_anything_is_asked(
    url: str, why: Why
) -> None:
    fetcher = Fetcher(resolve=unresolved, transport=no_way_out)
    assert (await refused(fetcher, url)).why == why


@pytest.mark.parametrize(
    ("url", "name", "port"),
    [
        pytest.param("http://pages.example/", "pages.example", 80, id="http"),
        pytest.param("https://pages.example/", "pages.example", 443, id="https"),
        pytest.param("http://pages.example:80/", "pages.example", 80, id="http, port 80"),
        pytest.param("http://pages.example:443/", "pages.example", 443, id="http, port 443"),
        pytest.param("https://pages.example:80/", "pages.example", 80, id="https, port 80"),
        pytest.param("HTTPS://PAGES.EXAMPLE/", "pages.example", 443, id="in capitals"),
        pytest.param("http://pages.example./", "pages.example", 80, id="a dot after"),
        pytest.param("http://a_b-c.example/", "a_b-c.example", 80, id="_ and -"),
        pytest.param("http://123.example/", "123.example", 80, id="a first label of digits"),
        pytest.param("http://pages.123x/", "pages.123x", 80, id="a last label of digits and more"),
        pytest.param("http://0x.example/", "0x.example", 80, id="a first label of 0x"),
        pytest.param("http://intranet/", "intranet", 80, id="one label"),
        pytest.param("http://bücher.example/", "xn--bcher-kva.example", 80, id="IDNA"),
        pytest.param(
            "http://pages.example/" + "a" * 2_027, "pages.example", 80, id="2,048 characters"
        ),
        pytest.param(f"http://{LONGEST_NAME}/", LONGEST_NAME, 80, id="a name of 253 characters"),
        pytest.param(
            f"http://{'a' * 63}.example/", f"{'a' * 63}.example", 80, id="a label of 63 characters"
        ),
        # Labels in IDNA's ASCII form that IDNA can't decode: a name all the same, never
        # decoded on its way.
        pytest.param("http://a_b.xn--p1ai/", "a_b.xn--p1ai", 80, id="_ before an ACE label"),
        pytest.param("http://-a.xn--p1ai/", "-a.xn--p1ai", 80, id="- first, before an ACE label"),
    ],
)
async def test_an_address_as_written_that_is_taken_has_its_name_resolved(
    url: str, name: str, port: int
) -> None:
    names = Names({name: ["10.0.0.5"]})
    fetcher = Fetcher(resolve=names, transport=no_way_out)
    assert (await refused(fetcher, url)).why == Why.PRIVATE
    assert names.asked == [(name, port)]


# --- Where a name leads -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("addresses", "why"),
    [
        pytest.param(["10.0.0.5"], Why.PRIVATE, id="private"),
        pytest.param(["172.18.0.3"], Why.PRIVATE, id="a container's, as postgres's"),
        pytest.param(["127.0.0.1", "::1"], Why.PRIVATE, id="loopback, as localhost's"),
        pytest.param(["8.8.8.8", "10.0.0.5"], Why.PRIVATE, id="public, then private"),
        pytest.param(["10.0.0.5", "8.8.8.8"], Why.PRIVATE, id="private, then public"),
        pytest.param(["2606:4700:4700::1111", "fd00::1"], Why.PRIVATE, id="IPv6, both"),
        pytest.param(["fe80::1%eth0"], Why.PRIVATE, id="link-local with a zone"),
        pytest.param(["::ffff:10.0.0.5"], Why.PRIVATE, id="IPv4-mapped private"),
        pytest.param(["not an address"], Why.PRIVATE, id="no address"),
        pytest.param([], Why.UNRESOLVED, id="none"),
    ],
)
async def test_a_name_is_refused_unless_every_address_it_gives_is_public(
    addresses: list[str], why: Why
) -> None:
    names = Names({"pages.example": addresses})
    fetcher = Fetcher(resolve=names, transport=no_way_out)
    assert (await refused(fetcher, "http://pages.example/")).why == why
    assert names.asked == [("pages.example", 80)]


async def test_a_name_whose_resolver_fails_is_unresolved() -> None:
    fetcher = Fetcher(resolve=Names(), transport=no_way_out)
    assert (await refused(fetcher, "https://nowhere.example/")).why == Why.UNRESOLVED


async def test_a_name_whose_resolver_cant_encode_it_is_unresolved() -> None:
    async def encoding(host: str, port: int) -> list[str]:
        # As the system's resolver says a label too long: an error of the codec, with
        # the name in it.
        raise UnicodeError(f"label too long: {host}:{port}")

    fetcher = Fetcher(resolve=encoding, transport=no_way_out)
    unchained(await refused(fetcher, f"http://{MARK}.example/"), Why.UNRESOLVED)


async def test_the_systems_resolver_gives_an_address_back_as_it_is() -> None:
    assert await fetching.addresses_of("127.0.0.1", 80) == ["127.0.0.1"]


async def test_a_name_with_a_dot_after_is_asked_without_it() -> None:
    names = Names({"pages.example": ["8.8.8.8"]})
    async with serving(answer(200)) as server:
        fetcher = Fetcher(resolve=names, transport=Network(server))
        got = await fetched(fetcher, "http://pages.example./a")
    assert names.asked == [("pages.example", 80)]
    assert server.asked[0].header("host") == ["pages.example"]
    assert got.url == "http://pages.example/a"


async def test_an_internationalized_name_is_asked_by_its_ascii_form() -> None:
    names = Names({"xn--bcher-kva.example": ["8.8.8.8"]})
    async with serving(answer(200)) as server:
        fetcher = Fetcher(resolve=names, transport=Network(server))
        got = await fetched(fetcher, "http://bücher.example/")
    assert names.asked == [("xn--bcher-kva.example", 80)]
    assert server.asked[0].header("host") == ["xn--bcher-kva.example"]
    assert got.url == "http://xn--bcher-kva.example/"


# --- How a hop is asked -----------------------------------------------------------------


def exactly(host: str) -> list[tuple[str, str]]:
    """The headers of a hop's request, in their order, with `host` as its one `Host`:
    no others, and no `Connection`."""
    return [
        ("host", host),
        ("user-agent", f"actio/{actio.__version__}"),
        ("accept", "*/*"),
        # The two the response always unpacks, a mebibyte at a time at the most.
        ("accept-encoding", "gzip, deflate"),
    ]


async def test_a_hop_over_http_is_asked_by_its_address_with_its_name_as_host() -> None:
    names = Names({"pages.example": ["8.8.8.8"]})
    async with serving(answer(200, ("Content-Type", "text/plain"), body=b"hello")) as server:
        network = Network(server)
        fetcher = Fetcher(resolve=names, transport=network)
        got = await fetched(fetcher, "http://pages.example/a/b?q=1&r=2#part")
        await closed(server.connections[0])
    assert names.asked == [("pages.example", 80)]
    [sent] = network.sent
    assert str(sent.url) == "http://8.8.8.8/a/b?q=1&r=2"
    assert sent.headers == exactly("pages.example")
    assert "sni_hostname" not in sent.extensions
    assert sent.extensions["timeout"] == {
        "connect": CONNECTED_WITHIN_S,
        "read": None,
        "write": None,
        "pool": None,
    }
    [asked] = server.asked
    assert asked.target == "/a/b?q=1&r=2"
    assert asked.headers == exactly("pages.example")
    assert len(server.connections) == 1
    assert network.made == 1
    assert got == Fetched(
        url="http://pages.example/a/b?q=1&r=2",
        status=200,
        media_type="text/plain",
        charset=None,
        body=b"hello",
    )


@pytest.mark.parametrize(
    ("url", "to", "host"),
    [
        pytest.param("https://pages.example/a?b", "https://8.8.8.8/a?b", "pages.example", id="443"),
        pytest.param(
            "https://pages.example:80/", "https://8.8.8.8:80/", "pages.example:80", id="port 80"
        ),
    ],
)
async def test_a_hop_over_https_is_asked_by_its_address_with_its_name_as_host_and_sni(
    authority: trustme.CA, url: str, to: str, host: str
) -> None:
    names = Names({"pages.example": ["8.8.8.8"]})
    tls = certified(authority, "pages.example")
    async with serving(answer(200, body=b"hello"), tls=tls) as server:
        network = Network(server)
        fetcher = Fetcher(resolve=names, transport=network, context=trusting(authority))
        got = await fetched(fetcher, url)
        await closed(server.connections[0])
    [sent] = network.sent
    assert str(sent.url) == to
    assert sent.headers == exactly(host)
    assert sent.extensions["sni_hostname"] == "pages.example"
    assert server.names == ["pages.example"]
    assert server.asked[0].headers == exactly(host)
    assert got.body == b"hello"
    assert names.asked == [("pages.example", 80 if host.endswith(":80") else 443)]


async def test_a_hop_on_port_443_over_http_names_its_port_in_its_host() -> None:
    names = Names({"pages.example": ["8.8.8.8"]})
    async with serving(answer(200)) as server:
        network = Network(server)
        await fetched(Fetcher(resolve=names, transport=network), "http://pages.example:443/")
    assert str(network.sent[0].url) == "http://8.8.8.8:443/"
    assert server.asked[0].header("host") == ["pages.example:443"]


async def test_a_hop_to_an_ipv6_address_has_it_in_brackets() -> None:
    names = Names({"pages.example": ["2606:4700:4700::1111"]})
    async with serving(answer(200)) as server:
        network = Network(server)
        await fetched(Fetcher(resolve=names, transport=network), "http://pages.example/x")
    assert str(network.sent[0].url) == "http://[2606:4700:4700::1111]/x"
    assert server.asked[0].header("host") == ["pages.example"]


async def test_a_public_address_a_resolver_gave_with_a_zone_is_asked_without_it() -> None:
    names = Names({"pages.example": ["2606:4700:4700::1111%eth0"]})
    async with serving(answer(200)) as server:
        network = Network(server)
        await fetched(Fetcher(resolve=names, transport=network), "http://pages.example/x")
    assert str(network.sent[0].url) == "http://[2606:4700:4700::1111]/x"


@pytest.mark.parametrize(
    ("url", "to", "host"),
    [
        pytest.param("http://8.8.8.8/x#y", "http://8.8.8.8/x", "8.8.8.8", id="IPv4"),
        pytest.param("http://8.8.8.8:443/", "http://8.8.8.8:443/", "8.8.8.8:443", id="its port"),
        pytest.param(
            "http://[2606:4700:4700::1111]/x",
            "http://[2606:4700:4700::1111]/x",
            "[2606:4700:4700::1111]",
            id="IPv6",
        ),
    ],
)
async def test_a_hop_to_an_ip_address_is_asked_as_written_without_sni(
    url: str, to: str, host: str
) -> None:
    async with serving(answer(200)) as server:
        network = Network(server)
        await fetched(Fetcher(resolve=unresolved, transport=network), url)
    [sent] = network.sent
    assert str(sent.url) == to
    assert sent.headers == exactly(host)
    assert "sni_hostname" not in sent.extensions
    assert server.asked[0].headers == exactly(host)


async def test_a_hop_to_an_ip_address_over_https_is_asked_as_written_without_sni() -> None:
    network = Network(unreachable={"8.8.8.8": httpx2.ConnectError})
    fetcher = Fetcher(resolve=unresolved, transport=network)
    assert (await refused(fetcher, "https://8.8.8.8/x")).why == Why.FAILED
    [sent] = network.sent
    assert str(sent.url) == "https://8.8.8.8/x"
    assert sent.headers == exactly("8.8.8.8")
    assert "sni_hostname" not in sent.extensions


# --- TLS --------------------------------------------------------------------------------


async def test_a_certificate_for_another_name_fails(authority: trustme.CA) -> None:
    names = Names({"pages.example": ["8.8.8.8"]})
    tls = certified(authority, "other.example")
    async with serving(answer(200), tls=tls) as server:
        fetcher = Fetcher(resolve=names, transport=Network(server), context=trusting(authority))
        assert (await refused(fetcher, "https://pages.example/")).why == Why.FAILED
    assert server.names == ["pages.example"]
    assert server.asked == []


async def test_an_authority_this_machine_doesnt_trust_fails(authority: trustme.CA) -> None:
    names = Names({"pages.example": ["8.8.8.8"]})
    async with serving(answer(200), tls=certified(authority, "pages.example")) as server:
        fetcher = Fetcher(resolve=names, transport=Network(server))
        assert (await refused(fetcher, "https://pages.example/")).why == Why.FAILED
    assert server.asked == []


async def test_the_authorities_an_environments_variable_names_are_not_trusted(
    authority: trustme.CA, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    authority.cert_pem.write_to_path(str(tmp_path / "authority.pem"))
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "authority.pem"))
    monkeypatch.setenv("SSL_CERT_DIR", str(tmp_path))
    names = Names({"pages.example": ["8.8.8.8"]})
    async with serving(answer(200), tls=certified(authority, "pages.example")) as server:
        fetcher = Fetcher(resolve=names, transport=Network(server))
        assert (await refused(fetcher, "https://pages.example/")).why == Why.FAILED
    assert server.asked == []


def test_the_fetcher_actio_builds_resolves_by_the_system_and_verifies_names() -> None:
    fetcher = Fetcher()
    assert fetcher.resolve is fetching.addresses_of
    assert fetcher.transport is fetching.direct
    assert fetcher.within == fetching.WITHIN_S
    assert fetcher.context.verify_mode == ssl.CERT_REQUIRED
    assert fetcher.context.check_hostname


# --- The next address -------------------------------------------------------------------


@pytest.mark.parametrize("error", [httpx2.ConnectError, httpx2.ConnectTimeout])
async def test_an_address_that_cant_be_connected_to_has_the_next_tried(
    error: type[httpx2.TransportError],
) -> None:
    names = Names({"pages.example": ["9.9.9.9", "8.8.8.8"]})
    async with serving(answer(200, body=b"hello")) as server:
        network = Network(server, unreachable={"9.9.9.9": error})
        got = await fetched(Fetcher(resolve=names, transport=network), "http://pages.example/")
    assert [sent.host for sent in network.sent] == ["9.9.9.9", "8.8.8.8"]
    assert network.made == 2
    assert names.asked == [("pages.example", 80)]
    assert got.body == b"hello"


async def test_each_address_is_tried_once_and_none_left_fails() -> None:
    names = Names({"pages.example": ["9.9.9.9", "8.8.8.8", "9.9.9.9"]})
    network = Network(unreachable={"9.9.9.9": httpx2.ConnectError, "8.8.8.8": httpx2.ConnectError})
    fetcher = Fetcher(resolve=names, transport=network)
    assert (await refused(fetcher, "http://pages.example/")).why == Why.FAILED
    assert [sent.host for sent in network.sent] == ["9.9.9.9", "8.8.8.8"]


async def test_a_certificate_for_another_name_has_the_next_address_tried(
    authority: trustme.CA,
) -> None:
    names = Names({"pages.example": ["9.9.9.9", "8.8.8.8"]})
    async with serving(tls=certified(authority, "other.example")) as server:
        network = Network(server)
        fetcher = Fetcher(resolve=names, transport=network, context=trusting(authority))
        assert (await refused(fetcher, "https://pages.example/")).why == Why.FAILED
    assert [sent.host for sent in network.sent] == ["9.9.9.9", "8.8.8.8"]
    assert server.names == ["pages.example", "pages.example"]


async def test_nothing_listening_fails() -> None:
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        port = taken.getsockname()[1]
    names = Names({"pages.example": ["8.8.8.8"]})
    fetcher = Fetcher(resolve=names, transport=Network(port=port))
    assert (await refused(fetcher, "http://pages.example/")).why == Why.FAILED


async def test_an_address_that_answers_badly_has_no_next_tried() -> None:
    async def hung_up(connection: Connection) -> bool:
        connection.writer.close()
        return False

    names = Names({"pages.example": ["9.9.9.9", "8.8.8.8"]})
    async with serving(hung_up) as server:
        network = Network(server)
        fetcher = Fetcher(resolve=names, transport=network)
        assert (await refused(fetcher, "http://pages.example/")).why == Why.FAILED
    assert [sent.host for sent in network.sent] == ["9.9.9.9"]


# --- The environment --------------------------------------------------------------------


async def test_a_proxy_the_environment_names_is_never_used(
    authority: trustme.CA, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What it guards against is code to come: a hop is asked through its transport alone,
    and a transport made without a proxy reads none from the environment. No flag of
    today's would bring one in."""
    proxied: list[int] = []

    async def proxy(_: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        proxied.append(1)
        writer.close()

    listening = await asyncio.start_server(proxy, "127.0.0.1", 0)
    there = f"http://127.0.0.1:{listening.sockets[0].getsockname()[1]}"
    try:
        for variable in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            monkeypatch.setenv(variable, there)
            monkeypatch.setenv(variable.lower(), there)
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)
        names = Names({"pages.example": ["8.8.8.8"]})
        async with serving(answer(200, body=b"plain")) as server:
            fetcher = Fetcher(resolve=names, transport=Network(server))
            assert (await fetched(fetcher, "http://pages.example/")).body == b"plain"
        tls = certified(authority, "pages.example")
        async with serving(answer(200, body=b"secure"), tls=tls) as server:
            context = trusting(authority)
            fetcher = Fetcher(resolve=names, transport=Network(server), context=context)
            assert (await fetched(fetcher, "https://pages.example/")).body == b"secure"
    finally:
        listening.close()
        await listening.wait_closed()
    assert proxied == []


# --- What the error says ----------------------------------------------------------------


MARK = "secretmarker"
"""What the address of each test below holds: never a word of what its error says."""


def said(error: BaseException) -> str:
    """Everything an error says: its text, its representation and its trace as a log
    would print it, and the same of each error chained to it."""
    texts = [str(error), repr(error), "".join(traceback.format_exception(error))]
    texts += [said(each) for each in (error.__cause__, error.__context__) if each is not None]
    return "\n".join(texts)


def unchained(error: NotFetchedError, why: Why) -> None:
    assert error.why == why
    assert str(error) == why.value
    assert error.__cause__ is None
    assert error.__context__ is None
    assert MARK not in said(error)


@pytest.mark.parametrize(
    ("url", "why"),
    [
        pytest.param(f"http://user:{MARK}@pages.example/", Why.UNSUPPORTED, id="credentials"),
        pytest.param(f"http://ⓛ{MARK}.example/", Why.UNSUPPORTED, id="what the client can't read"),
        pytest.param(f"http://{MARK}.example:8080/", Why.UNSUPPORTED, id="a port"),
        pytest.param(f"http://{MARK}.example/", Why.UNRESOLVED, id="a resolver that quotes it"),
        pytest.param(f"http://{MARK}.private/", Why.PRIVATE, id="a private address"),
    ],
)
async def test_what_isnt_fetched_never_says_the_address(url: str, why: Why) -> None:
    fetcher = Fetcher(resolve=Names({f"{MARK}.private": ["10.0.0.5"]}), transport=no_way_out)
    unchained(await refused(fetcher, url), why)


async def test_a_failed_tls_never_says_the_name(authority: trustme.CA) -> None:
    url = f"https://{MARK}.example/"
    names = Names({f"{MARK}.example": ["8.8.8.8"]})
    async with serving(tls=certified(authority, "other.example")) as server:
        fetcher = Fetcher(resolve=names, transport=Network(server), context=trusting(authority))
        unchained(await refused(fetcher, url), Why.FAILED)


async def test_a_refused_redirect_never_says_where_it_led() -> None:
    names = Names({"pages.example": ["8.8.8.8"]})
    redirect = answer(302, ("Location", f"http://127.0.0.1/{MARK}"))
    async with serving(redirect) as server:
        fetcher = Fetcher(resolve=names, transport=Network(server))
        unchained(await refused(fetcher, "http://pages.example/"), Why.PRIVATE)


async def test_a_fetch_given_up_on_says_its_kind_alone() -> None:
    async def never(host: str, port: int) -> list[str]:
        await asyncio.Event().wait()
        pytest.fail(f"{host}:{port} was resolved")

    fetcher = Fetcher(resolve=never, transport=no_way_out, within=SHORT_S)
    unchained(await refused(fetcher, f"http://{MARK}.example/"), Why.TOO_SLOW)


async def test_a_fetch_logs_nothing_of_what_it_asks(caplog: pytest.LogCaptureFixture) -> None:
    """At the `info` level, which the processes write, no record says a word of a fetch,
    fetched or refused: this module writes none of one, nor does the HTTP client's transport,
    and the client itself, which writes each request's address there, isn't used.
    `httpcore2`'s trace, at the `debug` level, names the host and the address connected
    to: the processes' logging keeps it off (ADR 0067)."""
    for logger in (None, "httpx2", "httpcore2", "actio"):
        caplog.set_level(logging.INFO, logger=logger)
    names = Names({f"{MARK}.example": ["8.8.8.8"]})
    redirect = answer(302, ("Location", f"/{MARK}/next?{MARK}=1"))
    async with serving(redirect, answer(200, body=b"hello")) as server:
        fetcher = Fetcher(resolve=names, transport=Network(server))
        await fetched(fetcher, f"http://{MARK}.example/{MARK}?q={MARK}")
        await refused(fetcher, f"http://{MARK}.unknown/{MARK}?q={MARK}")
    assert len(server.asked) == 2
    assert [record for record in caplog.records if MARK in record.getMessage()] == []


# --- Whatever comes ---------------------------------------------------------------------


IDEOGRAPHIC_FULL_STOP = "。"

SCHEMES = [
    "http", "https", "HTTP", "hTTps", "ftp", "file", "ws", "", "http:", "javascript", "data",
    "gopher", "mailto",
]  # fmt: skip
SEPARATORS = ["://", "://", "://", ":/", ":", ":///", ":\\\\", "//", ""]
USERINFOS = ["", "", "", "user@", "user:pw@", "@", ":@", "example.com@", "a%40b@", "\\@", "a\\@"]
HOSTS = [
    "pages.example", "EXAMPLE.com.", "example.com..", "a.b.c", "localhost", "localhost.",
    "127.0.0.1", "127.1", "2130706433", "0x7f000001", "0x7f.0.0.1", "0177.0.0.1",
    "017700000001", "0", "0.0.0.0", "1.1.1.1.1", "8.8.8.8", "8.8.8.8.", "[::1]",  # noqa: S104 - an address asked for, never bound
    "[::ffff:127.0.0.1]", "[::ffff:8.8.8.8]", "[64:ff9b::7f00:1]", "[64:ff9b::808:808]",
    "[2606:4700:4700::1111]", "[fe80::1%25lo0]", "[fe80::1%lo0]", "[::]", "[::127.0.0.1]",
    "[1.2.3.4]", "[::1", "::1", "169.254.169.254", "metadata.google.internal", "10.0.0.1",
    "192.168.1.1", "100.64.0.1", "168.63.129.16", "bücher.example", "xn--bcher-kva.example",
    "127。0。0。1", f"{WIDE_127}.0.0.1", "ⓛocalhost", "exa mple.com", "%31%32%37.0.0.1",
    "%6c%6f%63%61%6c%68%6f%73%74", "a_b.example", "-a.example", "a-.example",
    "x" * 63 + ".example", "x" * 64 + ".example", "a." * 130 + "b", "", ".", "..", "*",
    "example.com%00", "example.com\t", "example.com\n", "example.com#", "example.com?",
    "example.com\\", "example.com/", "1e3", "1.2.3", "0x", "0X7F.1", "0x7g",
    "999.999.999.999", "256.256.256.256", "00000000127.0.0.1", "127.0.0.01", "0127.0.0.1",
    "example.com:80:80", "user@example.com", f"ex{chr(0x200B)}ample.com",
    f"example.com{chr(0xFEFF)}", f"{chr(0x2488)}example.com", "example。com",
    f"exam{chr(0xAD)}ple.com", "xn--", "xn--a", "a.xn--0", f"{MARK}_x.xn--p1ai",
    f"-{MARK}.xn--p1ai",
]  # fmt: skip
"""The fuzz's hosts: names, numbers, addresses and what lies between, a zero-width space,
a byte-order mark, a digit with a full stop of its own and a soft hyphen among them."""
PORTS = [
    "", "", "", ":80", ":443", ":8080", ":0", ":22", ":99999", ":", ":80a", ":-1", ":0x50",
    f":{chr(0x668)}{chr(0x660)}", ":080", ":+80",
]  # fmt: skip
PATHS = [
    "", "/", "/a/b?x=1#frag", "/../../etc/passwd", "/%2e%2e/", "//double", "/\\back", "?q",
    "#f", "/a b", "/é", "/\x00",
]  # fmt: skip
LOCATIONS = [
    "/next", "next", "../up", "//other.example/x", "http://other.example/",
    "https://other.example:8443/", "http://127.0.0.1/", "http://[::1]/", "http://2130706433/",
    "ftp://example.com/", "http://user:pw@example.com/", "http://[1.2.3.4]/", "", " ",
    "\\\\evil", "http:evil.example", "http:/evil.example", "http:///evil.example",
    "//127.0.0.1", "/\\127.0.0.1", "?x=1", "#only", "http://example.com" + "/a" * 2_000,
    "javascript:alert(1)", "mailto:someone@example.com", "data:text/plain,hi", "https:next",
    f"http://{MARK}_x.xn--p1ai/", f"http://-{MARK}.xn--p1ai/", "http://exa mple.com/",
    "http://example.com:99999/", "http://0x7f.1/", "http://internal./", "http://ok.example./",
    "http://[::1%25a]b]/", f"http://[fe80::1%25{chr(0xFF0F)}]/", "http://[fe80::1%25é]/",
]  # fmt: skip
CONTENT_TYPES = [
    "text/html; charset=UTF-8", "text/html; charset*=idna''x", "text/html; charset*=undefined''x",
    "text/plain; charset*=utf-8''a%00b", "text/plain; charset*=unicode_escape''%5Cud800",
    "text/plain; charset*=utf-8''%FF%FE", "application/json; charset*=x-unknown'en'abc",
    "text/html; charset=", 'text/html; charset="Shift_JIS"', 'text/html; charset="unclosed',
    "TEXT/HTML ; CHARSET = utf-8", ";;;", "", "text/html; charset=utf-8; charset=latin-1",
]  # fmt: skip
CODINGS = ["", "", "gzip", "deflate", "br", "identity", "gzip, deflate, gzip"]
PUBLIC = ["8.8.8.8", "2606:4700:4700::1111", "::ffff:8.8.8.8", "64:ff9b::808:808"]
"""The public addresses of the test below: what its resolver gives for one, and, among
`HOSTS` and `NEARLY`'s, the hosts written as an address that are one."""
PRIVATE = ["10.0.0.5", "127.0.0.1", "::1", "169.254.169.254", "fe80::1%eth0", "not one", ""]
KNOWN_PUBLIC = frozenset(ip_address(each) for each in PUBLIC)

ERRORS: list[Exception] = [
    httpx2.ConnectError("can't be connected to"),
    httpx2.ConnectTimeout("took too long to connect"),
    httpx2.ReadError("broke off"),
    httpx2.RemoteProtocolError("isn't HTTP"),
    ssl.SSLError(1, "record layer failure"),
    ValueError("of a kind nobody expected"),
    KeyError("of a kind nobody expected"),
    ConnectionResetError("hung up"),
]
"""What a hop's transport may raise in the place of an answer: the first two have the
next address tried, and the last three are of no kind the fetcher knows."""

type Reply = tuple[int, tuple[tuple[str, str], ...]] | Exception
"""An answer of the network below: its status, and its headers; or the error it raises in
an answer's place."""


def leading(status: int, location: str) -> Reply:
    return status, (("Location", location),)


def answering(status: int, content_type: str, coding: str) -> Reply:
    coded = (("Content-Encoding", coding),) if coding else ()
    return status, (("Content-Type", content_type), *coded)


def either[T](first: st.SearchStrategy[T], second: st.SearchStrategy[T]) -> st.SearchStrategy[T]:
    """`first` or `second`, half the time each. `st.one_of` draws its branches unevenly,
    and takes in those of a branch that is itself a `one_of`: of three branches of
    well-formed addresses beside the four below, a fifth of what it drew was one."""
    return st.booleans().flatmap(lambda one: first if one else second)


PIECES = (SCHEMES, SEPARATORS, USERINFOS, HOSTS, PORTS, PATHS)
ADDRESSES = st.one_of(
    st.tuples(*(st.sampled_from(each) for each in PIECES)).map("".join),
    st.text(alphabet=f"htps:/[]@.%0x1279a\\ #?{IDEOGRAPHIC_FULL_STOP}", max_size=40),
    st.text(max_size=40),
)
"""Addresses of the fuzz's pieces, else of its odd letters, or free text. Few of them pass
the address as written."""

STARTS = st.sampled_from(
    [
        "http://pages.example/",
        "https://pages.example/a/b?c=d",
        "http://8.8.8.8/",
        "https://[2606:4700:4700::1111]/x",
    ]
)
"""Addresses that pass the address as written: a fetch that begins with one meets what its
redirects and its answers say."""

INSIDE = [
    "127.0.0.1", "10.0.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1", "[::1]",
    "[fe80::1]", "[fd00:ec2::254]", "[::ffff:10.0.0.5]",
]  # fmt: skip
"""Hosts written as an address that leads inside: none of them is in `PUBLIC`."""

NEARLY = st.tuples(
    st.sampled_from(["http://", "https://"]),
    either(st.just(""), st.sampled_from(["user@", "user:pw@", "pages.example@"])),
    either(
        st.sampled_from(["pages.example", "other.example", "8.8.8.8", "[2606:4700:4700::1111]"]),
        st.sampled_from(INSIDE),
    ),
    either(st.sampled_from(["", ":80", ":443"]), st.sampled_from([":8080", ":8000", ":22", ":0"])),
    st.sampled_from(["", "/", "/a/b?x=1#frag"]),
).map("".join)
"""Addresses a careless fetcher would take: well formed, and half the time each with
credentials, with a host that leads inside, and with another port. One of eight has none
of the three."""

RESOLVED: st.SearchStrategy[list[str] | type[Exception]] = either(
    st.lists(st.sampled_from(PUBLIC), min_size=1, max_size=2),
    either(
        st.lists(st.sampled_from(PUBLIC + PRIVATE), min_size=2, max_size=3),
        st.one_of(
            st.lists(st.sampled_from(PRIVATE), max_size=1),
            st.sampled_from([OSError, UnicodeError]),
        ),
    ),
)
"""What a resolver gives for a name: public addresses, half the time, else a mix, or
else a private one, nothing or an error."""

REPLIES: st.SearchStrategy[Reply] = either(
    st.builds(
        leading,
        st.sampled_from([301, 302, 303, 307, 308]),
        either(st.sampled_from(LOCATIONS), either(NEARLY, ADDRESSES)),
    ),
    either(
        st.builds(
            answering,
            st.sampled_from([200, 302, 404]),
            st.sampled_from(CONTENT_TYPES),
            st.sampled_from(CODINGS),
        ),
        st.sampled_from(ERRORS),
    ),
)
"""What a hop is answered with: a redirect, half the time, to the fuzz's `Location`s or
an address made as the first is; else an answer of an odd `Content-Type` and coding, or
an error in an answer's place."""

ANY_CONTEXT = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
"""The one TLS context of the test below, whose network makes no connection: nothing uses
it, and one of the system's authorities made for each example costs more than the
example."""


class InPieces(httpx2.AsyncByteStream):
    """A body that comes in pieces, as a server's does: read, and unpacked, by whoever
    reads the response, not as the response is made."""

    def __init__(self, *pieces: bytes) -> None:
        self._pieces = pieces

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for piece in self._pieces:
            yield piece


class Scripted(httpx2.AsyncBaseTransport):
    """A network of the test's own that makes no connection: each request noted, and
    answered by the next of `replies`, round, with a body of a few bytes in two pieces,
    or with the error that stands in the answer's place."""

    def __init__(self, replies: Sequence[Reply], asked: list[httpx2.Request]) -> None:
        self._replies = replies
        self._asked = asked

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        self._asked.append(request)
        reply = self._replies[(len(self._asked) - 1) % len(self._replies)]
        if isinstance(reply, Exception):
            raise reply
        status, headers = reply
        return httpx2.Response(
            status,
            headers=[(n.encode(), v.encode("utf-8", "surrogatepass")) for n, v in headers],
            stream=InPieces(b"a ", b"body"),
        )


def leading_to(location: str) -> example:
    """An example: a page whose name gives a public address, which redirects to
    `location`, each hop."""
    return example(
        url="http://pages.example/", resolved=[["8.8.8.8"]] * 4, replies=[leading(302, location)]
    )


def said_to_be(content_type: str) -> example:
    """An example: a page whose name gives a public address, of `content_type`."""
    return example(
        url="http://pages.example/",
        resolved=[["8.8.8.8"]] * 4,
        replies=[answering(200, content_type, "")],
    )


@settings(deadline=None)  # each example runs an event loop of its own
@given(
    url=either(NEARLY, either(STARTS, ADDRESSES)),
    resolved=st.lists(RESOLVED, min_size=1, max_size=4),
    replies=st.lists(REPLIES, min_size=1, max_size=4),
)
@leading_to("http://[::1%25a]b]/")
@leading_to(f"http://[fe80::1%25{chr(0xFF0F)}]/")
@example(url="https://pages.example/", resolved=[["8.8.8.8"]], replies=[ERRORS[4]])
@example(url="https://pages.example/", resolved=[["8.8.8.8"]], replies=[ERRORS[5]])
@leading_to("javascript:alert(1)")
@leading_to("mailto:someone@example.com")
@leading_to("data:text/plain,hi")
@leading_to("http:evil.example")
@leading_to("https:next")
@leading_to(f"http://{MARK}_x.xn--p1ai/")
@leading_to(f"http://-{MARK}.xn--p1ai/")
@leading_to("http://[1.2.3.4]/")
@said_to_be("text/html; charset*=idna''x")
@said_to_be("text/html; charset*=undefined''x")
@example(
    url=f"http://{'a' * 64}.{MARK}.example/",
    resolved=[["8.8.8.8"]],
    replies=[answering(200, "text/html", "")],
)
@example(url="http://pages.example/", resolved=[UnicodeError], replies=[answering(200, "", "")])
def test_whatever_comes_a_fetch_ends_in_a_body_or_a_kind_and_asks_public_addresses_alone(
    url: str, resolved: list[list[str] | type[Exception]], replies: list[Reply]
) -> None:
    """Whatever address is asked, whatever its names resolve to, and whatever its hops
    answer, a redirect, an answer's head and a few bytes, or an error in their place,
    `fetch` ends in a `Fetched` or in a `NotFetchedError` with nothing chained to it, and
    never in another error; and every request it hands its transport names, as its URL's
    host, an address this test knows to be public (`PUBLIC`), by `http` or `https`, on
    port 80 or 443, without credentials. Not by `fetching.public`: the test has its own
    word for which of its addresses are public. Free text can spell an address of its
    own, and of such a one the registry's word is taken.

    A hundred examples find a careless fetcher more often than not, never surely: each
    rule has its table, above and in `test_fetching_answers.py`, and this is for what no
    table thought of."""
    asked: list[httpx2.Request] = []
    # A name is resolved once a hop, and a fetch has no more hops than this.
    resolving = iter(resolved * (REDIRECTS_AT_MOST + 1))

    async def resolve(host: str, port: int) -> list[str]:
        answer = next(resolving)
        if isinstance(answer, list):
            return answer
        raise answer(f"{host}:{port} is known to nobody")

    async def play() -> NotFetchedError | None:
        """The fetch's refusal, or `None` for what it fetched. Any other error is let
        out, and fails the test."""
        fetcher = Fetcher(
            resolve=resolve, transport=lambda _: Scripted(replies, asked), context=ANY_CONTEXT
        )
        try:
            await fetcher.fetch(url)
        except NotFetchedError as error:
            return error
        return None

    refusal = asyncio.run(asyncio.wait_for(play(), PATIENCE_S))
    if refusal is not None:
        assert refusal.__cause__ is None
        assert refusal.__context__ is None
    for request in asked:
        assert request.url.scheme in ("http", "https")
        assert request.url.port in (None, 80, 443)
        assert request.url.userinfo == b""
        address = ip_address(request.url.raw_host.decode("ascii"))
        assert address in KNOWN_PUBLIC or (address.is_global and not address.is_multicast)
