"""What a server's answer may do to a fetch (`actio.core.fetching`): redirects, a
connection for each hop, the bounds on a body and on the time, a cancellation, and
answers that go wrong.

The resolver, the network and the server are those of `test_fetching.py`, which says how
they work: no test resolves a real name or leaves the machine, and every test has a time
limit, so that a fetcher that waits for ever fails its test instead of hanging the run.
"""

import asyncio
import gzip
import logging
import ssl
import zlib

import httpx2
import pytest
import trustme
from apps.api.tests.test_fetching import (
    MARK,
    PATIENCE_S,
    SHORT_S,
    Act,
    Connection,
    Names,
    Network,
    answer,
    certified,
    chunks,
    closed,
    fetched,
    head,
    held,
    no_way_out,
    refused,
    serving,
    trusting,
    unchained,
)

from actio.core.fetching import BYTES_AT_MOST, Fetched, Fetcher, Transport, Why
from actio.core.text import MARK as REPLACED

pytestmark = pytest.mark.anyio


@pytest.fixture(scope="module")
def authority() -> trustme.CA:
    """A certificate authority of the test's own, made in memory."""
    return trustme.CA()


NAMES = {
    "pages.example": ["8.8.8.8"],
    "other.example": ["8.8.4.4"],
    "intranet.example": ["10.0.0.5"],
}
"""The names the tests here ask by, and where each leads."""


# --- Redirects --------------------------------------------------------------------------


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
async def test_a_redirect_is_followed_by_hand(status: int) -> None:
    names = Names(NAMES)
    leading = answer(status, ("Location", "http://other.example/next"), body=b"moved")
    async with serving(leading, answer(200, body=b"there")) as server:
        network = Network(server)
        got = await fetched(Fetcher(resolve=names, transport=network), "http://pages.example/")
    assert got == Fetched(
        url="http://other.example/next", status=200, media_type="", charset=None, body=b"there"
    )
    assert [str(sent.url) for sent in network.sent] == ["http://8.8.8.8/", "http://8.8.4.4/next"]
    assert [asked.header("host") for asked in server.asked] == [
        ["pages.example"],
        ["other.example"],
    ]
    assert names.asked == [("pages.example", 80), ("other.example", 80)]
    assert len(server.connections) == 2
    assert network.made == 2


@pytest.mark.parametrize(
    ("location", "url", "host"),
    [
        pytest.param("/next?x=1", "http://pages.example/next?x=1", "pages.example", id="a path"),
        pytest.param("next", "http://pages.example/a/next", "pages.example", id="relative"),
        pytest.param("?x=2", "http://pages.example/a/b?x=2", "pages.example", id="a query"),
        pytest.param("//other.example/p", "http://other.example/p", "other.example", id="a host"),
    ],
)
async def test_a_relative_location_is_joined_to_the_hop_by_its_name(
    location: str, url: str, host: str
) -> None:
    names = Names(NAMES)
    async with serving(answer(302, ("Location", location)), answer(200)) as server:
        network = Network(server)
        got = await fetched(Fetcher(resolve=names, transport=network), "http://pages.example/a/b")
    assert got.url == url
    assert server.asked[1].header("host") == [host]
    assert str(network.sent[1].url) == url.replace(host, NAMES[host][0])


async def test_three_redirects_are_followed() -> None:
    acts = [answer(302, ("Location", f"/{n}")) for n in range(1, 4)]
    async with serving(*acts, answer(200, body=b"end")) as server:
        fetcher = Fetcher(resolve=Names(NAMES), transport=Network(server))
        got = await fetched(fetcher, "http://pages.example/0")
    assert (got.url, got.body) == ("http://pages.example/3", b"end")
    assert [asked.target for asked in server.asked] == ["/0", "/1", "/2", "/3"]


async def test_a_fourth_redirect_is_refused_wherever_it_leads() -> None:
    acts = [answer(302, ("Location", f"/{n}")) for n in range(1, 4)]
    async with serving(*acts, answer(302, ("Location", "http://127.0.0.1/"))) as server:
        network = Network(server)
        fetcher = Fetcher(resolve=Names(NAMES), transport=network)
        assert (await refused(fetcher, "http://pages.example/0")).why == Why.REDIRECTS
    assert len(server.asked) == 4
    assert len(network.sent) == 4


@pytest.mark.parametrize(
    ("location", "why"),
    [
        pytest.param("http://127.0.0.1/admin", Why.PRIVATE, id="loopback"),
        pytest.param("http://169.254.169.254/latest/meta-data/", Why.PRIVATE, id="metadata"),
        pytest.param("http://[::1]/", Why.PRIVATE, id="IPv6 loopback"),
        pytest.param("http://intranet.example/", Why.PRIVATE, id="a name that leads inside"),
        pytest.param("http://unknown.example/", Why.UNRESOLVED, id="a name nobody knows"),
        pytest.param("file:///etc/passwd", Why.UNSUPPORTED, id="file"),
        pytest.param("gopher://pages.example/", Why.UNSUPPORTED, id="gopher"),
        pytest.param("http://pages.example:8080/", Why.UNSUPPORTED, id="another port"),
        pytest.param("http://user:pw@pages.example/", Why.UNSUPPORTED, id="credentials"),
        pytest.param("http://2130706433/", Why.UNSUPPORTED, id="a number"),
        # Read by the fetcher alone, with no client between: one `httpx2.URL` can't
        # read, joined to the hop, is an address as written that is refused.
        pytest.param("http://[1.2.3.4]/", Why.UNSUPPORTED, id="one httpx2.URL can't read"),
        pytest.param("javascript:alert(1)", Why.UNSUPPORTED, id="javascript"),
        pytest.param("mailto:someone@example.com", Why.UNSUPPORTED, id="mailto"),
        pytest.param("data:text/plain,hi", Why.UNSUPPORTED, id="data"),
        pytest.param("https:next", Why.UNSUPPORTED, id="another scheme, no host"),
        # `httpx2.URL` reads this one, a zone of any letters in its brackets, and the
        # join, which goes through `urllib.parse`, raises a `ValueError` for it.
        pytest.param("http://[::1%25a]b]/", Why.UNSUPPORTED, id="one the join can't read"),
        # Names of letters, digits, - and _ whose ACE label IDNA can't decode: resolved
        # as any name, and never decoded on their way.
        pytest.param("http://a_b.xn--p1ai/", Why.UNRESOLVED, id="_ before an ACE label"),
        pytest.param("http://-a.xn--p1ai/", Why.UNRESOLVED, id="- first, before an ACE label"),
    ],
)
async def test_a_redirect_somewhere_refused_is_refused_by_that_hops_kind(
    location: str, why: Why
) -> None:
    async with serving(answer(302, ("Location", location))) as server:
        network = Network(server)
        fetcher = Fetcher(resolve=Names(NAMES), transport=network)
        assert (await refused(fetcher, "http://pages.example/")).why == why
    assert len(server.asked) == 1
    assert len(network.sent) == 1


async def test_a_location_idna_cant_decode_never_says_itself() -> None:
    async with serving(answer(302, ("Location", f"http://{MARK}_x.xn--p1ai/"))) as server:
        fetcher = Fetcher(resolve=Names(NAMES), transport=Network(server))
        unchained(await refused(fetcher, "http://pages.example/"), Why.UNRESOLVED)


async def test_a_location_of_the_hops_scheme_without_its_slashes_is_a_path_of_its_host() -> None:
    async with serving(answer(302, ("Location", "http:evil.example")), answer(200)) as server:
        network = Network(server)
        got = await fetched(
            Fetcher(resolve=Names(NAMES), transport=network), "http://pages.example/a/b"
        )
    assert got.url == "http://pages.example/a/evil.example"
    assert server.asked[1].header("host") == ["pages.example"]
    assert str(network.sent[1].url) == "http://8.8.8.8/a/evil.example"


@pytest.mark.parametrize(
    ("status", "headers", "body"),
    [
        pytest.param(302, (), b"no location", id="302 without Location"),
        pytest.param(300, (("Location", "/elsewhere"),), b"choose", id="300 with a Location"),
        pytest.param(304, (("Location", "/elsewhere"),), b"", id="304"),
        pytest.param(404, (), b"not here", id="404"),
        pytest.param(500, (), b"broken", id="500"),
    ],
)
async def test_any_other_answer_is_returned_as_it_is(
    status: int, headers: tuple[tuple[str, str], ...], body: bytes
) -> None:
    async with serving(answer(status, *headers, body=body)) as server:
        fetcher = Fetcher(resolve=Names(NAMES), transport=Network(server))
        got = await fetched(fetcher, "http://pages.example/")
    assert (got.status, got.body) == (status, body)
    assert len(server.asked) == 1


async def test_a_redirects_body_is_not_read() -> None:
    async def endless(connection: Connection) -> bool:
        await connection.send(head(302, ("Location", "/there"), ("Transfer-Encoding", "chunked")))
        while True:
            await connection.send(b"400\r\n" + b"x" * 1_024 + b"\r\n")
            await asyncio.sleep(0.01)

    async with serving(endless, answer(200, body=b"there")) as server:
        fetcher = Fetcher(resolve=Names(NAMES), transport=Network(server))
        got = await fetched(fetcher, "http://pages.example/")
        await closed(server.connections[0])
    assert (got.url, got.body) == ("http://pages.example/there", b"there")


# --- A connection for each hop ----------------------------------------------------------


async def test_two_hops_to_one_address_have_a_connection_each_and_share_nothing(
    authority: trustme.CA,
) -> None:
    names = Names({"one.example": ["8.8.8.8"], "two.example": ["8.8.8.8"]})
    tls = certified(authority, "one.example", "two.example")
    leading = answer(
        302,
        ("Location", "https://two.example/next"),
        ("Set-Cookie", "session=s1; Path=/"),
        ("Set-Cookie", "other=s2; Domain=example; Path=/"),
    )
    async with serving(leading, answer(200, body=b"two"), tls=tls) as server:
        network = Network(server)
        fetcher = Fetcher(resolve=names, transport=network, context=trusting(authority))
        got = await fetched(fetcher, "https://one.example/")
    assert got.body == b"two"
    assert [len(connection.asked) for connection in server.connections] == [1, 1]
    assert server.names == ["one.example", "two.example"]
    assert network.made == 2
    assert server.asked[1].header("cookie") == []
    assert "cookie" not in dict(network.sent[1].headers)


# --- The bounds -------------------------------------------------------------------------


async def test_a_length_said_over_the_bound_is_refused_before_the_body_is_read() -> None:
    async def said_too_long(connection: Connection) -> bool:
        await connection.send(head(200, ("Content-Length", str(BYTES_AT_MOST + 1))))
        await connection.until_closed()
        return False

    async with serving(said_too_long) as server:
        fetcher = Fetcher(resolve=Names(NAMES), transport=Network(server))
        assert (await refused(fetcher, "http://pages.example/")).why == Why.TOO_LARGE
        await closed(server.connections[0])


MB = b"x" * 1_000_000
"""A megabyte of a body: `BYTES_AT_MOST` is five of them."""


def in_chunks(*parts: bytes) -> Act:
    """A body sent in chunks, whose length is never said."""

    async def act(connection: Connection) -> bool:
        await connection.send(head(200, ("Transfer-Encoding", "chunked")) + chunks(*parts))
        return True

    return act


def until_closed(body: bytes) -> Act:
    """A body that ends where its connection does, its length never said."""

    async def act(connection: Connection) -> bool:
        await connection.send(head(200, ("Connection", "close")) + body)
        connection.writer.close()
        return False

    return act


@pytest.mark.parametrize(
    "act",
    [
        pytest.param(in_chunks(*[MB] * 5, b"x"), id="in chunks"),
        pytest.param(until_closed(MB * 5 + b"x"), id="ended by its connection"),
    ],
)
async def test_a_body_a_byte_over_the_bound_is_refused(act: Act) -> None:
    async with serving(act) as server:
        fetcher = Fetcher(resolve=Names(NAMES), transport=Network(server))
        assert (await refused(fetcher, "http://pages.example/")).why == Why.TOO_LARGE


@pytest.mark.parametrize(
    "act",
    [
        pytest.param(answer(200, body=MB * 5), id="its length said"),
        pytest.param(in_chunks(*[MB] * 5), id="in chunks"),
        pytest.param(until_closed(MB * 5), id="ended by its connection"),
    ],
)
async def test_a_body_of_the_bound_is_taken(act: Act) -> None:
    async with serving(act) as server:
        fetcher = Fetcher(resolve=Names(NAMES), transport=Network(server))
        got = await fetched(fetcher, "http://pages.example/")
    assert got.body == MB * 5
    assert len(got.body) == BYTES_AT_MOST


UNPACKED_PIECE = 2**20
"""What each piece of the body below unpacks to: a mebibyte of zeros, which gzip packs
into about a kilobyte. The client unpacks a mebibyte at a time at the most."""

PIECES = 1_000
"""How many pieces the server below would send, a gibibyte unpacked, a megabyte on the
wire, if the client took them all."""

PACE_S = 0.02
"""How long the server below waits between two pieces: all of them would take 20 s."""


async def test_a_body_that_unpacks_past_the_bound_is_refused_after_a_small_part() -> None:
    packer = zlib.compressobj(9, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
    # Each piece is flushed whole, which starts the next one afresh: so every piece after
    # the first, which carries gzip's header, is the same bytes.
    first = packer.compress(bytes(UNPACKED_PIECE)) + packer.flush(zlib.Z_FULL_FLUSH)
    piece = packer.compress(bytes(UNPACKED_PIECE)) + packer.flush(zlib.Z_FULL_FLUSH)
    sent = 0

    async def unpacking(connection: Connection) -> bool:
        nonlocal sent
        headers = (("Content-Encoding", "gzip"), ("Transfer-Encoding", "chunked"))
        await connection.send(head(200, *headers))
        for each in [first, *[piece] * (PIECES - 1)]:
            await connection.send(b"%x\r\n%b\r\n" % (len(each), each))
            sent += 1
            await asyncio.sleep(PACE_S)
        return False

    async with serving(unpacking) as server:
        fetcher = Fetcher(resolve=Names(NAMES), transport=Network(server), within=2.0)
        assert (await refused(fetcher, "http://pages.example/")).why == Why.TOO_LARGE
        await closed(server.connections[0])
    # Five pieces take the body past the bound; the server writes a piece or two more
    # before it finds the connection closed. A count of raw bytes would take them all,
    # and a reader that unpacked them all would still be reading.
    assert 5 <= sent < 50


@pytest.mark.parametrize(
    ("content_type", "media_type", "charset"),
    [
        pytest.param("text/html; charset=UTF-8", "text/html", "utf-8", id="a charset"),
        pytest.param(
            'Text/HTML ; Charset="ISO-8859-9"', "text/html", "iso-8859-9", id="quoted, capitals"
        ),
        pytest.param('text/html; charset="Shift_JIS"', "text/html", "shift_jis", id="quoted"),
        pytest.param(
            "text/plain; format=flowed; charset=windows-1254",
            "text/plain",
            "windows-1254",
            id="among others",
        ),
        pytest.param("application/json", "application/json", None, id="no charset"),
        pytest.param("text/html; charset=", "text/html", None, id="an empty charset"),
        pytest.param(None, "", None, id="no Content-Type"),
        # RFC 2231's form names a codec, which the reading runs: a codec of IDNA's, or one
        # that isn't there, leaves the value as it came.
        pytest.param("text/html; charset*=idna''x", "text/html", "x", id="2231, idna"),
        pytest.param("text/html; charset*=undefined''x", "text/html", "x", id="2231, undefined"),
        pytest.param(
            "text/plain; charset*=utf-8''a%00b", "text/plain", f"a{REPLACED}b", id="2231, U+0000"
        ),
        pytest.param(
            "text/plain; charset*=unicode_escape''%5Cud800", "text/plain", None, id="2231, no ASCII"
        ),
    ],
)
async def test_what_the_body_is_is_said_as_its_content_type_says_it(
    content_type: str | None, media_type: str, charset: str | None
) -> None:
    headers = () if content_type is None else (("Content-Type", content_type),)
    async with serving(answer(200, *headers, body=b"body")) as server:
        fetcher = Fetcher(resolve=Names(NAMES), transport=Network(server))
        got = await fetched(fetcher, "http://pages.example/")
    assert (got.media_type, got.charset, got.body) == (media_type, charset, b"body")


async def test_a_packed_body_is_unpacked() -> None:
    packed = answer(200, ("Content-Encoding", "gzip"), body=gzip.compress(b"hello" * 1_000))
    async with serving(packed) as server:
        fetcher = Fetcher(resolve=Names(NAMES), transport=Network(server))
        got = await fetched(fetcher, "http://pages.example/")
    assert got.body == b"hello" * 1_000


# --- The time ---------------------------------------------------------------------------


async def half_a_head(connection: Connection) -> bool:
    """The start of an answer's head, and then nothing more."""
    await connection.send(b"HTTP/1.1 200 OK\r\nContent-Type: te")
    await connection.until_closed()
    return False


async def trickling(connection: Connection) -> bool:
    """A head, and then a byte of the body now and then, for ever."""
    await connection.send(head(200, ("Content-Length", "1000000")))
    while True:
        await connection.send(b"x")
        await asyncio.sleep(SHORT_S / 10)


@pytest.mark.parametrize(
    "act",
    [
        pytest.param(held, id="no answer"),
        pytest.param(half_a_head, id="half a head"),
        pytest.param(trickling, id="a byte now and then"),
    ],
)
async def test_a_server_too_slow_is_given_up_on_within_the_fetchs_time(act: Act) -> None:
    async with serving(act) as server:
        fetcher = Fetcher(resolve=Names(NAMES), transport=Network(server), within=SHORT_S)
        started = asyncio.get_running_loop().time()
        assert (await refused(fetcher, "http://pages.example/")).why == Why.TOO_SLOW
        took = asyncio.get_running_loop().time() - started
        await closed(server.connections[0])
    assert SHORT_S <= took < PATIENCE_S / 2


async def test_a_resolver_too_slow_is_given_up_on_within_the_fetchs_time() -> None:
    async def never(host: str, port: int) -> list[str]:
        await asyncio.Event().wait()
        pytest.fail(f"{host}:{port} was resolved")

    fetcher = Fetcher(resolve=never, transport=no_way_out, within=SHORT_S)
    assert (await refused(fetcher, "http://pages.example/")).why == Why.TOO_SLOW


async def test_a_fetch_cancelled_from_outside_is_let_out_as_it_came_its_connection_closed() -> None:
    async with serving(held) as server:
        fetcher = Fetcher(resolve=Names(NAMES), transport=Network(server))
        task = asyncio.create_task(fetcher.fetch("http://pages.example/"))
        async with asyncio.timeout(PATIENCE_S):
            await server.requested.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            await server.connections[0].closed.wait()


# --- Answers that go wrong --------------------------------------------------------------


async def no_http(connection: Connection) -> bool:
    await connection.send(b"hello, this is no HTTP\r\n\r\n")
    connection.writer.close()
    return False


async def broken_off(connection: Connection) -> bool:
    await connection.send(head(200, ("Content-Length", "100")) + b"only ten..")
    connection.writer.close()
    return False


async def hung_up(connection: Connection) -> bool:
    connection.writer.close()
    return False


@pytest.mark.parametrize(
    "act",
    [
        pytest.param(no_http, id="no HTTP"),
        pytest.param(broken_off, id="broken off in its body"),
        pytest.param(hung_up, id="no answer, the connection closed"),
        pytest.param(
            answer(200, ("Content-Encoding", "gzip"), body=b"never packed"), id="can't be unpacked"
        ),
    ],
)
async def test_an_answer_that_goes_wrong_fails(act: Act) -> None:
    async with serving(act) as server:
        fetcher = Fetcher(resolve=Names(NAMES), transport=Network(server))
        assert (await refused(fetcher, "http://pages.example/")).why == Why.FAILED


def raising(error: Exception) -> Transport:
    """A network whose every transport raises `error` for the request it is handed."""

    class Raising(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, _: httpx2.Request) -> httpx2.Response:
            raise error

    return lambda _: Raising()


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(httpx2.RemoteProtocolError(f"{MARK} said nothing"), id="a transport's"),
        pytest.param(httpx2.DecodingError(f"{MARK} can't be unpacked"), id="unpacking"),
        pytest.param(httpx2.InvalidURL(f"{MARK} can't be read"), id="an address"),
        pytest.param(UnicodeError(f"{MARK} can't be encoded"), id="a codec's"),
        # What TLS raises for a record it can't read, once its handshake is over: nothing
        # between the fetcher and the socket turns it into an error of the client's.
        pytest.param(ssl.SSLError(1, f"{MARK} record layer failure"), id="TLS's"),
    ],
)
async def test_what_the_libraries_raise_for_what_came_fails_and_never_says_it(
    error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    fetcher = Fetcher(resolve=Names(NAMES), transport=raising(error))
    unchained(await refused(fetcher, "http://pages.example/"), Why.FAILED)
    assert caplog.records == []


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(KeyError(f"{MARK} isn't there"), id="a mistake of ours"),
        pytest.param(ValueError(f"{MARK} can't be read"), id="a library's, of a kind not known"),
        pytest.param(ConnectionResetError(f"{MARK} hung up"), id="the system's"),
    ],
)
async def test_an_error_nobody_expected_fails_too_and_the_log_says_its_kind_and_its_line(
    error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    """Which errors the libraries raise for what a page sent is nobody's promise: every
    error of a fetch is a failed fetch. So that a mistake of the fetcher's own still
    shows, the log is told the error's kind and the line that raised it, here the line
    of `raising` in this file, and never its text."""
    fetcher = Fetcher(resolve=Names(NAMES), transport=raising(error))
    unchained(await refused(fetcher, "http://pages.example/"), Why.FAILED)
    [record] = caplog.records
    assert (record.name, record.levelno) == ("actio.core.fetching", logging.WARNING)
    said = record.getMessage()
    assert said.startswith(
        f"A fetch failed on an error nobody expected: {type(error).__name__} at "
    )
    assert said.rpartition(" at ")[2].startswith("test_fetching_answers.py:")
    assert MARK not in said
    assert record.exc_info is None


async def test_a_cancellation_and_what_is_no_error_are_let_out_as_they_came() -> None:
    """What is no `Exception`, a cancellation, or a test's own failure, raised in a
    transport of the test's, is never made a failed fetch."""

    class Stopped(BaseException):
        pass

    class Stopping(httpx2.AsyncBaseTransport):
        async def handle_async_request(self, _: httpx2.Request) -> httpx2.Response:
            raise Stopped

    fetcher = Fetcher(resolve=Names(NAMES), transport=lambda _: Stopping())
    async with asyncio.timeout(PATIENCE_S):
        with pytest.raises(Stopped):
            await fetcher.fetch("http://pages.example/")
