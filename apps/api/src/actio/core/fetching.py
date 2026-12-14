"""Reading an address from the web, connecting only to public addresses (ADR 0067).

An address that a person, a model or a page named can lead wherever this server can
connect to: a cloud's metadata at `169.254.169.254`, the stack's own `postgres`, the
API's `/metrics` on `localhost`, `host.docker.internal`, a name that resolves to a
private address, or a public page that redirects to any of those. `Fetcher.fetch` is
the one way Actio reads such an address, and it reads none of them.

Each hop, the address asked for and each redirect's, goes through the same steps, in
this order:

1. **The address as written** (`Why.UNSUPPORTED`): at most `URL_AT_MOST` characters,
   one `httpx2.URL` reads, `http` or `https`, no credentials, port 80 or 443, and a
   host that is an IP address without a zone, or a name of labels of 1 to 63 letters,
   digits, `-` and `_`, after IDNA, whose last label is no number in any spelling: a
   resolver may read `2130706433`, `0x7f.0.0.1` or `127.1` as an address, and which of
   them depends on the platform. Nothing is resolved for an address refused here.
2. **Where it leads** (`Why.UNRESOLVED`, `Why.PRIVATE`): an IP address as it stands; a
   name resolved once, by `Fetcher.resolve`, the system's resolver on a thread of this
   module's own (`addresses_of`), and every address it gave public (`public`), or the
   hop is refused whole.
3. **Asked by its address,** never by its name: the request's URL names the address
   that was vetted, and its `Host` header and its TLS name (SNI) the name. Nothing
   resolves the name a second time: that is what defeats a name that answers a public
   address to the check and a private one to the connection. The addresses are tried
   in the resolver's order, `CONNECTED_WITHIN_S` each. Each hop has a transport and a
   connection of its own, closed when the hop is over, so that a connection made for
   one name never serves another.

A hop is asked through its transport alone, never through `httpx2.AsyncClient`. The
client reads a redirect's `Location` even when it isn't told to follow it, by code that
lets three kinds of error out for a `Location` a page wrote, and writes a line naming
the address at the `info` level; without it, nothing of the client's reads an answer:
no redirect, no cookie, no authentication, no hook and no log line.

A redirect is followed by hand, up to `REDIRECTS_AT_MOST` of them, its `Location` read
by this module alone, joined to the hop's address with its name, and the result goes
through the three steps again. A body is unpacked of its `Content-Encoding`, and taken
up to `BYTES_AT_MOST`; the whole fetch has `Fetcher.within`.

Whatever a page or a person sends ends in a `Fetched` or a `NotFetchedError`. What reads
a hostile answer is the code of several libraries, and none of them promises which
errors it raises: so every error of a fetch is a failed fetch (`Why.FAILED`), those the
libraries are known to raise for what a server sent without a word, and any other with
one line in the log, which names the error's kind and the line that raised it.

`NotFetchedError`'s text is its kind alone, with nothing chained to it, and that line
never holds an error's text: an address is what a person or a model wrote, and the
libraries' own errors quote it.
"""

import asyncio
import ipaddress
import logging
import re
import socket
import ssl
import threading
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from enum import StrEnum
from importlib.metadata import version
from ipaddress import IPv4Address, IPv6Address, IPv6Network
from pathlib import Path

import httpx2

from actio.core.text import storable

logger = logging.getLogger(__name__)

URL_AT_MOST = 2_048
"""The longest address taken, in characters, as it is written: the first one and each
redirect's, once joined. Longer than any page's address needs, and what browsers and
search engines take, by custom."""

REDIRECTS_AT_MOST = 3
"""How many redirects one fetch follows. A hop that answers a fourth is refused
(`Why.REDIRECTS`), whatever it leads to."""

BYTES_AT_MOST = 5_000_000
"""The largest body taken, in bytes, as unpacked of its `Content-Encoding`: 5 MB. An
answer whose `Content-Length` says more is refused before any of its body is read;
otherwise its pieces are counted as they come, and the piece that takes the count past
this ends the fetch. A larger body is refused whole, never cut (`Why.TOO_LARGE`)."""

WITHIN_S = 10.0
"""How long one fetch may take, whole: every hop, its resolving, connecting, TLS and
reading (`Why.TOO_SLOW`). A server that sends a byte now and then never trips a read's
own time limit, so this is the one that holds."""

CONNECTED_WITHIN_S = 3.0
"""How long each address of a hop is given to take the connection, and as long again for
its TLS, before the next address is tried."""

RESOLVING_AT_ONCE = 8
"""How many names are looked up at once at the most, in the whole process, each on a
thread of its own: past them a lookup fails at once (`addresses_of`). A lookup that hangs
keeps its place until the system's resolver gives up, 10 s in the API's image."""

USER_AGENT = f"actio/{version('actio')}"
"""What a fetch says it is, in its `User-Agent`: Actio, by the version of its package."""

ACCEPT_ENCODING = "gzip, deflate"
"""The codings a fetch takes a body in, in its `Accept-Encoding`: the two that
`httpx2.Response` always unpacks, a mebibyte at a time at the most, so that a small body
that unpacks to gigabytes is counted as it grows (`BYTES_AT_MOST`). A body in another
coding is taken as it came."""

_OWN_PORTS = {"http": 80, "https": 443}
"""The schemes a fetch takes, each with the port it stands for when none is written."""

_PORTS = frozenset(_OWN_PORTS.values())
"""The ports a fetch connects to, whichever the scheme."""

_REDIRECTS = frozenset({301, 302, 303, 307, 308})
"""The statuses of an answer that leads elsewhere, by its `Location`."""

_NAME = re.compile(r"[A-Za-z0-9_-]{1,63}(?:\.[A-Za-z0-9_-]{1,63})*")
"""A name: labels of 1 to 63 letters, digits, `-` and `_`, as DNS takes them. The
system's resolver raises `UnicodeError` for a longer label, not an error of the
network."""
_NAME_AT_MOST = 253
_NUMBER = re.compile(r"[0-9]+|0x[0-9a-f]*")
"""A label that a resolver may read as a number: digits alone, or `0x` and hex digits. In
lower case: `httpx2.URL` has a host so, `0X7F000001` too."""

_NAT64 = IPv6Network("64:ff9b::/96")
"""NAT64's well-known prefix: its last 32 bits are an IPv4 address. On a network of IPv6
alone, every IPv4 site resolves to such an address."""

_NEVER_PUBLIC = frozenset({IPv4Address("168.63.129.16")})
"""Public by the registry, and the platform's own servers inside it: Azure's metadata
and wire server, which answers from inside any of its machines."""

_TIMEOUTS = httpx2.Timeout(None, connect=CONNECTED_WITHIN_S)
"""The transport's own time limits, which a request carries as its extension: on the
connection alone. What holds the rest is `Fetcher.within`."""

_OF_AN_ANSWER = (
    httpx2.TransportError,
    httpx2.DecodingError,
    httpx2.InvalidURL,
    UnicodeError,
    ssl.SSLError,
)
"""The errors the libraries are known to raise for what a server sent, each a failed
fetch without a word in the log: a connection that breaks off or an answer that isn't
HTTP; a body that can't be unpacked, which is none of those; a URL, and a name, that
can't be read; and what TLS raises once its handshake is over, a record that can't be
read among it, which nothing between here and the socket turns into an error of the
client's."""

_HEADERS = {"User-Agent": USER_AGENT, "Accept": "*/*", "Accept-Encoding": ACCEPT_ENCODING}
"""A hop's headers but its `Host`: no others, with no client to add its own."""


class Why(StrEnum):
    """Why an address wasn't fetched."""

    UNSUPPORTED = "unsupported"
    """The address as written, or a redirect's `Location` joined to its hop: too long,
    not one `httpx2.URL` reads, another scheme than `http` and `https`, credentials in
    it, another port than 80 and 443, or a host that is neither an IP address nor a
    name, or a name that ends in a number."""
    UNRESOLVED = "unresolved"
    """A name that gave no address, or whose resolver failed."""
    PRIVATE = "private"
    """An address, or an address of the name, that isn't public (`public`)."""
    FAILED = "failed"
    """No address could be connected to, TLS refused it, or the answer broke off, wasn't
    HTTP, couldn't be unpacked, or held what the libraries couldn't read; and every other
    error of a fetch."""
    REDIRECTS = "redirects"
    """More than `REDIRECTS_AT_MOST` redirects."""
    TOO_LARGE = "too_large"
    """A body over `BYTES_AT_MOST`."""
    TOO_SLOW = "too_slow"
    """Not fetched within `Fetcher.within`."""


class NotFetchedError(Exception):
    """An address that wasn't fetched, and why (`why`). Its text is the kind alone, never
    the address, and nothing is chained to it: neither the libraries' own errors nor a
    resolver's, whose text may quote the address."""

    def __init__(self, why: Why) -> None:
        super().__init__(why)
        self.why = why


@dataclass(frozen=True, slots=True)
class Fetched:
    """What an address gave, after its redirects."""

    url: str
    """The address the body came from, by its name, never by the address connected to:
    a name in its ASCII form, without a trailing dot, and no fragment."""
    status: int
    """The answer's status, whatever it is: a 404, a 500 and a redirect without its
    `Location` among them. Whoever asked judges it."""
    media_type: str
    """Of the answer's `Content-Type`, in lower case and without its parameters: `""`
    when the answer names none."""
    charset: str | None
    """The `charset` parameter of the answer's `Content-Type`, as `httpx2.Response`
    reads it, in lower case, or `None`: for none, an empty one, and one that isn't
    ASCII."""
    body: bytes
    """The body, unpacked of its `Content-Encoding`, as it came: at most
    `BYTES_AT_MOST`. Whoever makes text of it makes that text storable
    (`actio.core.text.storable`)."""


type Resolve = Callable[[str, int], Awaitable[Sequence[str]]]
"""What gives the addresses of a name, for TCP to a port, each as text, in the order to
try them. Raises `OSError` when it can't, or `UnicodeError` for a name it can't
encode."""

type Transport = Callable[[ssl.SSLContext], httpx2.AsyncBaseTransport]
"""What makes one hop's transport, with the TLS context to verify by."""


class _Places:
    """The places of the lookups under way: a count under a lock, shared by every loop
    and every `Fetcher` of the process."""

    def __init__(self, places: int) -> None:
        self._lock = threading.Lock()
        self._free = places

    def take(self) -> bool:
        """Take a place, if one is free."""
        with self._lock:
            if self._free == 0:
                return False
            self._free -= 1
            return True

    def give_back(self) -> None:
        with self._lock:
            self._free += 1


_resolving = _Places(RESOLVING_AT_ONCE)


async def addresses_of(host: str, port: int) -> list[str]:
    """The addresses of `host`, for TCP to `port`, in the order the system's resolver
    gives them: `socket.getaddrinfo`, on a thread of this module's own. Raises `OSError`
    when it gives none, and at once when `RESOLVING_AT_ONCE` lookups are under way.

    Never the running loop's `getaddrinfo`, nor its default executor: a name whose server
    never answers holds its thread for as long as the system's resolver waits, past the
    fetch's own time, and the loop's threads are those every connection by a name in the
    process is made through, a model's server's, Postgres's and Valkey's. So each lookup
    has a daemon thread, which never holds up the process's exit, and keeps its place
    until it returns, whether or not its fetch still waits: those that hang can fill the
    places, and then a lookup fails, never the process's other connections."""
    loop = asyncio.get_running_loop()
    if not _resolving.take():
        raise OSError("every place to look a name up is taken")
    found: asyncio.Future[list[str]] = loop.create_future()
    try:
        threading.Thread(
            target=_look_up, args=(host, port, loop, found), name="actio-resolve", daemon=True
        ).start()
    except BaseException:
        _resolving.give_back()
        raise
    return await found


def _look_up(
    host: str, port: int, loop: asyncio.AbstractEventLoop, found: asyncio.Future[list[str]]
) -> None:
    """On a thread of its own: look `host` up, give the place back once the system's
    resolver has returned, and then hand the loop what came. In that order: a fetch that
    is told its addresses finds the place free again, for the name its next hop leads
    to, and for whoever counts the places. Handed over first, the place came back a
    moment after the fetch went on (two tests saw 7 of 8 free on a slower machine).
    Lets nothing out of the thread."""
    outcome: list[str] | Exception
    try:
        given = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        outcome = [str(address[0]) for *_, address in given]
    # Whatever it raised is the fetch's to read: `OSError` and `UnicodeError` for a
    # name, and any other as the fetch reads any other error.
    except Exception as error:  # noqa: BLE001
        outcome = error
    finally:
        _resolving.give_back()
    # A loop that is closed by now has nobody to hand it to.
    with suppress(RuntimeError):
        loop.call_soon_threadsafe(_settle, found, outcome)


def _settle(found: asyncio.Future[list[str]], outcome: list[str] | Exception) -> None:
    """On the loop: what a lookup gave, to the fetch that waits for it, when it still
    does."""
    if found.done():  # a fetch that gave up waiting, or was cancelled
        return
    if isinstance(outcome, Exception):
        found.set_exception(outcome)
    else:
        found.set_result(outcome)


def direct(context: ssl.SSLContext) -> httpx2.AsyncBaseTransport:
    """One hop's transport: to the address its request names, over HTTP/1.1, with
    `context` for TLS, through no proxy, connecting once and keeping no connection
    after its answer."""
    return httpx2.AsyncHTTPTransport(
        verify=context,
        trust_env=False,
        http1=True,
        http2=False,
        retries=0,
        limits=httpx2.Limits(max_connections=1, max_keepalive_connections=0),
    )


def trusted() -> ssl.SSLContext:
    """The TLS context of the authorities this machine trusts, never those an
    environment's variable names (`SSL_CERT_FILE`, `SSL_CERT_DIR`). Made once for a
    `Fetcher`: reading the authorities is the costly part of a transport."""
    return httpx2.create_ssl_context(trust_env=False)


def public(address: IPv4Address | IPv6Address) -> bool:
    """Whether `address` may be connected to: global by the registry, and not multicast,
    reserved, site-local or Azure's metadata server (`168.63.129.16`). An IPv6 address
    that holds an IPv4 address, mapped (`::ffff:a.b.c.d`) or by NAT64's well-known
    prefix (`64:ff9b::/96`), is judged by that address. 6to4 and Teredo are refused
    whole, as the registry has them. A zone (`fe80::1%eth0`) changes nothing."""
    if isinstance(address, IPv6Address):
        inside = address.ipv4_mapped
        if inside is None and address in _NAT64:
            inside = IPv4Address(int(address) & 0xFFFF_FFFF)
        if inside is not None:
            return public(inside)
        if address.is_site_local:
            return False
    return (
        address.is_global
        and not address.is_multicast
        and not address.is_reserved
        and address not in _NEVER_PUBLIC
    )


@dataclass(frozen=True, slots=True)
class _Hop:
    """An address as written that passed the first step, ready to be asked."""

    url: httpx2.URL
    """By its name, without a trailing dot, or by its IP address; without a fragment."""
    host: str | IPv4Address | IPv6Address
    """Its name, in ASCII, or its IP address."""

    @property
    def port(self) -> int:
        return _port(self.url)


def _vetted(text: str) -> _Hop | None:
    """`text` as a hop to ask, or `None` when the address as written is refused."""
    if len(text) > URL_AT_MOST:
        return None
    try:
        url = httpx2.URL(text)
        if url.scheme not in _OWN_PORTS or url.userinfo:
            return None
        if _port(url) not in _PORTS:
            return None
        return _hosted(url.copy_with(fragment=None))
    # A `ValueError` too: `httpx2.URL` takes a zone of any letters in a bracketed host,
    # and raises `UnicodeEncodeError` when the host is asked for as bytes.
    except (httpx2.InvalidURL, ValueError):
        return None


def _port(url: httpx2.URL) -> int:
    """The port `url` connects to: the one written, 0 among them, or its scheme's own."""
    return _OWN_PORTS[url.scheme] if url.port is None else url.port


def _hosted(url: httpx2.URL) -> _Hop | None:
    """`url` as a hop by its host, an IP address without a zone or a name, or `None` when
    its host is neither."""
    host = url.raw_host.decode("ascii", "replace")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if isinstance(address, IPv6Address) and address.scope_id is not None:
            return None
        return _Hop(url, host=address)
    name = host.removesuffix(".")
    if len(name) > _NAME_AT_MOST or _NAME.fullmatch(name) is None:
        return None
    if _NUMBER.fullmatch(name.rpartition(".")[2]) is not None:
        return None
    return _Hop(url.copy_with(host=name), host=name)


def _bare(address: IPv4Address | IPv6Address) -> str:
    """`address` as a URL's host names it: without a zone, which a public address has
    no use for."""
    return str(address).partition("%")[0]


@dataclass(frozen=True, slots=True)
class Fetcher:
    """Reads an address from the web, connecting only to public addresses.

    `Fetcher()`, with no argument, is the one Actio builds, once, and fetches with as
    often as it likes: its TLS context is made once, and each fetch is apart from the
    others. `resolve` and `transport` are where a test reaches a server of its own, and
    `context` whom TLS trusts: none of them widens what is refused, which no argument
    does."""

    resolve: Resolve = addresses_of
    """What gives the addresses of a name: the system's resolver, on threads of this
    module's own (`addresses_of`)."""
    transport: Transport = direct
    """What makes each hop's transport."""
    context: ssl.SSLContext = field(default_factory=trusted)
    """Whom TLS trusts: the authorities this machine trusts."""
    within: float = WITHIN_S
    """How long a fetch may take, whole, in seconds."""

    async def fetch(self, url: str) -> Fetched:
        """What `url` gives, after up to `REDIRECTS_AT_MOST` redirects: see the module.

        Raises `NotFetchedError`, with its kind, when it isn't fetched. A cancellation is
        let out as it came. Whatever ends the fetch, the connection it had open is closed
        on the way out."""
        try:
            async with asyncio.timeout(self.within):
                return await self._fetched(url)
        except NotFetchedError as error:
            why = error.why
        except TimeoutError:
            why = Why.TOO_SLOW
        except _OF_AN_ANSWER:
            why = Why.FAILED
        # Every other error too: which errors the libraries raise for what a page sent is
        # nobody's promise, and a page must not be able to end a fetch in anything but a
        # kind. The log is told its kind and where it was raised, never its text, which
        # may quote the address: so a mistake of this module's own still shows.
        except Exception as error:  # noqa: BLE001 - the reason is the comment above
            logger.warning("A fetch failed on an error nobody expected: %s", _raised(error))
            why = Why.FAILED
        # Raised here, past the handlers, so that nothing is chained to it: the errors
        # handled above may quote the address.
        raise NotFetchedError(why)

    async def _fetched(self, url: str) -> Fetched:
        text, followed = url, 0
        while True:
            hop = _vetted(text)
            if hop is None:
                raise NotFetchedError(Why.UNSUPPORTED)
            addresses = await self._leading_to(hop)
            async with self._answer(hop, addresses) as response:
                location = response.headers.get("location")
                if response.status_code not in _REDIRECTS or location is None:
                    return await _read(hop, response)
            # The redirect's body isn't read: its connection is closed by now.
            if followed == REDIRECTS_AT_MOST:
                raise NotFetchedError(Why.REDIRECTS)
            followed += 1
            # Read here alone: joined to the hop by its name, it is an address as
            # written, which the next round vets from the start.
            # A `ValueError` too: the join goes through `urllib.parse`, which raises one
            # for a bracketed host it won't take.
            try:
                text = str(hop.url.join(location))
            except (httpx2.InvalidURL, ValueError):
                raise NotFetchedError(Why.UNSUPPORTED) from None

    async def _leading_to(self, hop: _Hop) -> list[IPv4Address | IPv6Address]:
        """The addresses `hop` leads to, each once, in their order, all of them public."""
        if not isinstance(hop.host, str):
            given = [hop.host]
        else:
            try:
                resolved = await self.resolve(hop.host, hop.port)
            except (OSError, UnicodeError):
                raise NotFetchedError(Why.UNRESOLVED) from None
            if not resolved:
                raise NotFetchedError(Why.UNRESOLVED)
            given = []
            for text in resolved:
                try:
                    given.append(ipaddress.ip_address(text))
                except ValueError:
                    # What the resolver gave is no address: it can't be judged public.
                    raise NotFetchedError(Why.PRIVATE) from None
        if not all(public(address) for address in given):
            raise NotFetchedError(Why.PRIVATE)
        return list(dict.fromkeys(given))

    @asynccontextmanager
    async def _answer(
        self, hop: _Hop, addresses: Sequence[IPv4Address | IPv6Address]
    ) -> AsyncIterator[httpx2.Response]:
        """The answer's head from the first of `addresses` that takes the connection, its
        body unread, through a transport of its own, which is closed with its connection
        when the block ends, whatever ends it. One that can't be connected to, TLS
        included, has the next tried; none left: `Why.FAILED`."""
        for address in addresses:
            async with self.transport(self.context) as transport:
                try:
                    response = await transport.handle_async_request(_request(hop, address))
                except (httpx2.ConnectError, httpx2.ConnectTimeout):
                    continue
                try:
                    yield response
                finally:
                    await response.aclose()
                return
        raise NotFetchedError(Why.FAILED)


def _raised(error: BaseException) -> str:
    """The kind of `error` and the line that raised it, as `KeyError at parse.py:455`:
    what the code says of it, and nothing of its text."""
    kind, trace = type(error).__qualname__, error.__traceback__
    if trace is None:
        return kind
    while trace.tb_next is not None:
        trace = trace.tb_next
    return f"{kind} at {Path(trace.tb_frame.f_code.co_filename).name}:{trace.tb_lineno}"


def _request(hop: _Hop, address: IPv4Address | IPv6Address) -> httpx2.Request:
    """The `GET` of `hop` at `address`: its URL with the address as its host, and the
    name, when it has one, as its `Host` and, over TLS, its SNI; an IP address as its
    own `Host`, as its URL names it. Nothing but `Host` and `_HEADERS`."""
    name = hop.host
    extensions: dict[str, object] = {"timeout": _TIMEOUTS.as_dict()}
    if not isinstance(name, str):
        url, host = hop.url, hop.url.netloc.decode("ascii")
    else:
        url = hop.url.copy_with(host=_bare(address))
        host = name if hop.url.port is None else f"{name}:{hop.url.port}"
        if hop.url.scheme == "https":
            extensions["sni_hostname"] = name
    return httpx2.Request("GET", url, headers={"Host": host, **_HEADERS}, extensions=extensions)


async def _read(hop: _Hop, response: httpx2.Response) -> Fetched:
    """What `response` gave, its body read and unpacked within `BYTES_AT_MOST`."""
    said = response.headers.get("content-length", "")
    if said.isascii() and said.isdigit() and int(said) > BYTES_AT_MOST:
        raise NotFetchedError(Why.TOO_LARGE)
    body = bytearray()
    async for piece in response.aiter_bytes():
        if len(body) + len(piece) > BYTES_AT_MOST:
            raise NotFetchedError(Why.TOO_LARGE)
        body += piece
    content_type = response.headers.get("content-type", "")
    charset = response.charset_encoding
    return Fetched(
        url=storable(str(hop.url)),
        status=response.status_code,
        media_type=storable(content_type.partition(";")[0].strip().lower()),
        charset=storable(charset) if charset else None,
        body=bytes(body),
    )
