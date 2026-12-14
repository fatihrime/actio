"""Searching the web, through the installation's own SearXNG (ADR 0070).

SearXNG is a metasearch engine: asked a query, it asks a few search engines and answers
what they found, as JSON. It runs beside Actio as a program of its own, in a container of
its own (`searxng` in `compose.yaml`), pulled as its project publishes it, and is spoken
to over its HTTP API alone: none of its code is Actio's. `Searcher.search` is the one way
Actio asks it.

Its address is the installation's own, from the settings (`ACTIO_SEARXNG_URL`), on a
network of the stack's own, as a model's server's is: so it is asked directly, and never
through `actio.core.fetching`, which connects to public addresses alone and would refuse
it. What a model writes here is the query, never an address. The addresses a search
finds are only told: a model that reads one asks the tool that reads a page, which reads
it through the fetcher.

A search is one `GET` of `/search`, the query one parameter's value whatever it holds,
asked through a transport alone, never through `httpx2.AsyncClient`, as the fetcher asks
a hop: no redirect is followed, no cookie kept, no proxy of the environment used, and no
line written in the log, where the client writes each request's address, and so the
query, at the `info` level. Each search has a transport and a connection of its own, kept
for nothing after it: a search takes seconds, and a kept connection that the server
closed meanwhile would fail the next one. So a `Searcher` holds nothing to close.

Whatever SearXNG, or anything in its place, answers ends in a tuple of results, maybe
empty, or in a `NotSearchedError` of a kind (`Why`): every error of a search is one, those
the libraries are known to raise for what came without a word, and any other with one
line in the log, which names the error's kind and the line that raised it. Nothing else
is written: not the query, an address or anything SearXNG answered. `NotSearchedError`'s
text is its kind alone, with nothing chained to it.
"""

import asyncio
import json
import logging
import ssl
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit

import httpx2

from actio.core.text import storable

logger = logging.getLogger(__name__)

WITHIN_S = 8.0
"""How long one search may take, whole: connecting, SearXNG's asking its engines, and
reading its answer (`Why.AWAY`). SearXNG gives each engine 3 s of its own, and the tool's
loop gives a tool 20 s."""

CONNECTED_WITHIN_S = 2.0
"""How long the connection to SearXNG is given to be taken: it is on the installation's
own network, and answers at once when it is there."""

BYTES_AT_MOST = 1_000_000
"""The largest answer taken, in bytes, as unpacked of its `Content-Encoding`: 20 to 24
results were 23 to 28 kB. An answer whose `Content-Length` says more is refused before any
of it is read; otherwise its pieces are counted as they come, and the piece that takes the
count past this ends the search (`Why.NOT_A_SEARCH`)."""

RESULTS_AT_MOST = 5
"""How many results are kept: the first of those that can be, in SearXNG's order, which
is its score's."""

TITLE_AT_MOST = 150
"""The longest title kept, in characters: of 220 real results the longest was 71."""

EXCERPT_AT_MOST = 300
"""The longest excerpt kept, in characters: of 220 real results the longest was 293."""

ADDRESS_AT_MOST = 500
"""The longest address taken, in characters: a result whose address is longer is passed
over, never cut. Of 220 real results the longest was 153."""

_PARAMETERS = {"format": "json", "categories": "general", "safesearch": "1", "pageno": "1"}
"""What a search asks for beside its query: JSON, of the general web, with SafeSearch's
moderate setting, the first page."""

_HEADERS = {"Accept": "application/json"}
"""A search's headers but its `Host`: no others, with no client to add its own."""

_TIMEOUTS = httpx2.Timeout(None, connect=CONNECTED_WITHIN_S)
"""The transport's own time limits, which a request carries as its extension: on the
connection alone. What holds the rest is `Searcher.within`."""

_SCHEMES = frozenset({"http", "https"})
"""The schemes of a result's address that is kept."""

_AWAY = (httpx2.TransportError, ssl.SSLError)
"""The errors the libraries are known to raise when the service can't be reached, or its
connection breaks off: the transport's, and what TLS raises once its handshake is over."""

_OF_AN_ANSWER = (httpx2.DecodingError,)
"""The errors the libraries are known to raise for what came: a body that can't be
unpacked, which is none of the transport's."""


class Why(StrEnum):
    """Why a search gave no results."""

    AWAY = "away"
    """The service couldn't be reached, its connection broke off, or it didn't answer
    within `Searcher.within`."""
    NOT_A_SEARCH = "not_a_search"
    """It answered something that isn't a search's answer: a status other than 200, the
    redirect of a query SearXNG sends to another site and the refusal of a SearXNG that
    answers no JSON among them, a body over `BYTES_AT_MOST`, one that isn't JSON, or an
    object without a list `results`; and every error nobody expected."""
    NO_ENGINE = "no_engine"
    """No result was kept, and the answer named engines that didn't answer: SearXNG asked
    its search engines, and none gave anything."""


class NotSearchedError(Exception):
    """A search that gave no results, and why (`why`). Its text is the kind alone, never
    the query, and nothing is chained to it."""

    def __init__(self, why: Why) -> None:
        super().__init__(why)
        self.why = why


@dataclass(frozen=True, slots=True)
class Result:
    """One result of a search, each of its three made storable."""

    url: str
    """Its address, as SearXNG gave it: `http` or `https`, with a host, at most
    `ADDRESS_AT_MOST` characters."""
    title: str
    """Its title, its white space run together, at most `TITLE_AT_MOST` characters, and
    never empty: the address's host for a result without one."""
    excerpt: str
    """What the engine quoted of its page, its white space run together, at most
    `EXCERPT_AT_MOST` characters: `""` for none."""


type Transport = Callable[[], httpx2.AsyncBaseTransport]
"""What makes one search's transport."""


@cache
def trusted() -> ssl.SSLContext:
    """The TLS context of the authorities this machine trusts, never those an
    environment's variable names (`SSL_CERT_FILE`, `SSL_CERT_DIR`), for a SearXNG asked
    over `https`. Made once in a process, at its first search: left to each search's
    transport, reading the authorities took 4.4 ms of the loop's time at every search in
    the API's image, for a server asked over plain `http` too (0.2 ms on macOS)."""
    return httpx2.create_ssl_context(trust_env=False)


def direct() -> httpx2.AsyncBaseTransport:
    """One search's transport: to the address its request names, over HTTP/1.1, through
    no proxy, since a transport reads none from the environment and no client stands
    before it, connecting once and keeping no connection after its answer."""
    return httpx2.AsyncHTTPTransport(
        verify=trusted(),
        http1=True,
        http2=False,
        retries=0,
        limits=httpx2.Limits(max_connections=1, max_keepalive_connections=0),
    )


@dataclass(frozen=True, slots=True)
class Searcher:
    """Asks the installation's SearXNG at `url`, a server's address without a path, such
    as `http://searxng:8080`: see the module.

    Built once, with the address the settings name, and asked as often as one likes: each
    search is apart from the others. `transport` is where a test reaches a server of its
    own, and `within` its shorter time."""

    url: str
    """Where SearXNG is: its scheme, its host and its port."""
    transport: Transport = direct
    """What makes each search's transport."""
    within: float = WITHIN_S
    """How long a search may take, whole, in seconds."""

    async def search(self, query: str) -> tuple[Result, ...]:
        """The first results of `query`, as it is given, at most `RESULTS_AT_MOST`, in
        SearXNG's order: maybe none.

        Raises `NotSearchedError`, with its kind, when it gives none for a reason: and no
        other error, but a cancellation, which is let out as it came. Whatever ends the
        search, its connection is closed on the way out."""
        try:
            async with asyncio.timeout(self.within):
                return await self._searched(query)
        except NotSearchedError as error:
            why = error.why
        except TimeoutError:
            why = Why.AWAY
        except _AWAY:
            why = Why.AWAY
        except _OF_AN_ANSWER:
            why = Why.NOT_A_SEARCH
        # Every other error too: no answer may end a search in anything but a kind. The
        # log is told its kind and where it was raised, never its text, which may quote
        # the query or what came: so a mistake of this module's own still shows.
        except Exception as error:  # noqa: BLE001 - the reason is the comment above
            logger.warning("A search failed on an error nobody expected: %s", _raised(error))
            why = Why.NOT_A_SEARCH
        # Raised here, past the handlers, so that nothing is chained to it.
        raise NotSearchedError(why)

    async def _searched(self, query: str) -> tuple[Result, ...]:
        request = httpx2.Request(
            "GET",
            f"{self.url.rstrip('/')}/search",
            params={"q": query, **_PARAMETERS},
            headers=_HEADERS,
            extensions={"timeout": _TIMEOUTS.as_dict()},
        )
        async with self.transport() as transport:
            response = await transport.handle_async_request(request)
            try:
                # A redirect is no search's answer, and isn't followed.
                if response.status_code != 200:
                    raise NotSearchedError(Why.NOT_A_SEARCH)
                body = await _body(response)
            finally:
                await response.aclose()
        try:
            answer = json.loads(body)
        # Bytes that aren't JSON, or text that isn't, and JSON nested deeper than Python
        # reads.
        except (ValueError, RecursionError):
            raise NotSearchedError(Why.NOT_A_SEARCH) from None
        return _results(answer)


async def _body(response: httpx2.Response) -> bytes:
    """What `response` holds, read and unpacked within `BYTES_AT_MOST`."""
    said = response.headers.get("content-length", "")
    if said.isascii() and said.isdigit() and int(said) > BYTES_AT_MOST:
        raise NotSearchedError(Why.NOT_A_SEARCH)
    body = bytearray()
    async for piece in response.aiter_bytes():
        if len(body) + len(piece) > BYTES_AT_MOST:
            raise NotSearchedError(Why.NOT_A_SEARCH)
        body += piece
    return bytes(body)


def _results(answer: object) -> tuple[Result, ...]:
    """The results kept of SearXNG's `answer`: the first `RESULTS_AT_MOST` that can be, in
    its order, an address twice kept once. None kept where the answer names engines that
    didn't answer is `Why.NO_ENGINE`; none kept where it names none is no error."""
    if not isinstance(answer, dict):
        raise NotSearchedError(Why.NOT_A_SEARCH)
    found = answer.get("results")
    if not isinstance(found, list):
        raise NotSearchedError(Why.NOT_A_SEARCH)
    kept: dict[str, Result] = {}
    for each in found:
        if len(kept) == RESULTS_AT_MOST:
            break
        result = _result(each)
        if result is not None and result.url not in kept:
            kept[result.url] = result
    unanswered = answer.get("unresponsive_engines")
    if not kept and isinstance(unanswered, list) and unanswered:
        raise NotSearchedError(Why.NO_ENGINE)
    return tuple(kept.values())


def _result(found: object) -> Result | None:
    """`found` as a result, or `None` when it can't be one: no object, or one whose `url`
    is no string that reads as an address of the web (`_host`). A `title` or a `content`
    that is no string is none."""
    if not isinstance(found, dict):
        return None
    url = found.get("url")
    if not isinstance(url, str):
        return None
    # Made storable before it is judged: what is kept is what was read as an address.
    url = storable(url)
    host = _host(url)
    if host is None:
        return None
    return Result(
        url=url,
        title=_line(found.get("title"), TITLE_AT_MOST) or _line(host, TITLE_AT_MOST),
        excerpt=_line(found.get("content"), EXCERPT_AT_MOST),
    )


def _host(url: str) -> str | None:
    """The host of `url`, when it reads as an `http` or `https` address with one: at most
    `ADDRESS_AT_MOST` characters, without white space, which would break the line it is
    told on, or any other character that isn't printed, a control character among them,
    which `urllib.parse` takes off an address's start before it reads it, and one
    `urllib.parse` reads. `None` otherwise, as for an address of one of Brave's results,
    `http:///go/…`, which names no host."""
    if len(url) > ADDRESS_AT_MOST or not all(
        character.isprintable() and not character.isspace() for character in url
    ):
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
    # For a bracketed host it won't take, or one that isn't one after NFKC.
    except ValueError:
        return None
    if parts.scheme not in _SCHEMES or not host:
        return None
    return host


def _line(value: object, at_most: int) -> str:
    """`value`, when it is a string, made storable, its white space run together into
    single spaces and cut at `at_most` characters; `""` otherwise."""
    if not isinstance(value, str):
        return ""
    return " ".join(storable(value).split())[:at_most].rstrip()


def _raised(error: BaseException) -> str:
    """The kind of `error` and the line that raised it, as `KeyError at searching.py:200`:
    what the code says of it, and nothing of its text."""
    kind, trace = type(error).__qualname__, error.__traceback__
    if trace is None:
        return kind
    while trace.tb_next is not None:
        trace = trace.tb_next
    return f"{kind} at {Path(trace.tb_frame.f_code.co_filename).name}:{trace.tb_lineno}"
