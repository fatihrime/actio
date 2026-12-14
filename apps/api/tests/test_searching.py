"""The client of the installation's web search, SearXNG (`actio.core.searching`): the
request a search sends, which answers end in which kind, which results are kept and how,
and what the log and an error say.

The request, a redirect, a connection for each search and the environment's proxies are
held against a small HTTP/1.1 server of the test's own on 127.0.0.1 (`serving`, from
`test_fetching.py`), asked through the product's own transport. Everything else is
answered by a transport of the test's own (`Answering`), whose answers' bodies come as a
stream, in pieces, as a server's do. No test asks a real SearXNG or leaves the machine:
that is `deploy/tests/test_searxng.py`'s, with SearXNG cut off from the web. Every answer
here is written by hand in SearXNG's form, of fictional sites. Each test that waits has a
time limit."""

import asyncio
import json
import logging
import socket
import ssl
from collections.abc import AsyncIterator, Sequence
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import httpx2
import pytest
from apps.api.tests.test_fetching import (
    MARK,
    PATIENCE_S,
    SHORT_S,
    Connection,
    InPieces,
    answer,
    head,
    held,
    said,
    serving,
)
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from actio.core import searching
from actio.core.searching import (
    ADDRESS_AT_MOST,
    BYTES_AT_MOST,
    CONNECTED_WITHIN_S,
    EXCERPT_AT_MOST,
    RESULTS_AT_MOST,
    TITLE_AT_MOST,
    WITHIN_S,
    NotSearchedError,
    Result,
    Searcher,
    Why,
)
from actio.core.text import MARK as REPLACED
from actio.core.text import storable

pytestmark = pytest.mark.anyio

URL = "http://searxng:8080"
"""Where the searcher of a test that answers through its own transport is told SearXNG
is: no request goes there."""

QUERY = "velora cycles"

VELORA = [
    {
        "url": f"https://velora.example/{n}",
        "title": f"Velora Cycles {n}",
        "content": f"Saddles, chains and bells, page {n}.",
        "engine": "duckduckgo",
        "engines": ["duckduckgo", "yahoo"],
        "score": 2.0 / n,
        "category": "general",
        "positions": [n],
        "parsed_url": ["https", "velora.example", f"/{n}", "", "", ""],
        "publishedDate": None,
        "template": "default.html",
    }
    for n in range(1, 8)
]
"""Seven results in SearXNG's form, each with the members it gives, of a fictional
shop."""


def found(results: Sequence[Any], unresponsive: Any = (), **more: Any) -> dict[str, Any]:
    """SearXNG's answer to a search: its `results`, and the engines that didn't answer,
    each a pair of its name and why."""
    return {
        "query": QUERY,
        "number_of_results": 0,
        "results": list(results),
        "answers": [],
        "corrections": [],
        "infoboxes": [],
        "suggestions": [],
        "unresponsive_engines": [list(each) for each in unresponsive]
        if isinstance(unresponsive, tuple | list)
        else unresponsive,
    } | more


def json_answer(value: Any, status: int = 200, *headers: tuple[str, str]) -> httpx2.Response:
    """An answer of `value` as JSON, its body in two pieces."""
    body = json.dumps(value).encode()
    return bytes_answer(body, status, ("Content-Type", "application/json"), *headers)


def bytes_answer(body: bytes, status: int = 200, *headers: tuple[str, str]) -> httpx2.Response:
    """An answer of `body`, in two pieces, as a stream: whoever reads the response reads
    and unpacks it, as a server's."""
    middle = len(body) // 2
    return httpx2.Response(
        status, headers=list(headers), stream=InPieces(body[:middle], body[middle:])
    )


class Answering(httpx2.AsyncBaseTransport):
    """A transport of the test's own: each request noted, and answered by the next of
    `answers`, or with the error that stands in an answer's place."""

    def __init__(self, *answers: httpx2.Response | BaseException) -> None:
        self._answers = list(answers)
        self.asked: list[httpx2.Request] = []

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        self.asked.append(request)
        given = self._answers.pop(0)
        if isinstance(given, BaseException):
            raise given
        return given


def answering(*answers: httpx2.Response | BaseException, within: float = WITHIN_S) -> Searcher:
    """A searcher whose searches are answered by `answers`, in their order."""
    transport = Answering(*answers)
    return Searcher(URL, transport=lambda: transport, within=within)


async def searched(searcher: Searcher, query: str = QUERY) -> tuple[Result, ...]:
    async with asyncio.timeout(PATIENCE_S):
        return await searcher.search(query)


async def refused(searcher: Searcher, query: str = QUERY) -> NotSearchedError:
    async with asyncio.timeout(PATIENCE_S):
        with pytest.raises(NotSearchedError) as raised:
            await searcher.search(query)
    return raised.value


def unchained(error: NotSearchedError, why: Why) -> None:
    """`error` says `why`, and nothing else: no query, and nothing chained to it."""
    assert error.why == why
    assert str(error) == why.value
    assert error.__cause__ is None
    assert error.__context__ is None
    assert MARK not in said(error)


def free_port() -> int:
    """A port of 127.0.0.1 where nothing listens."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
    return port


def at(port: int) -> str:
    return f"http://127.0.0.1:{port}"


EMPTY = json.dumps(found([])).encode()
"""SearXNG's answer of no results, every engine having answered."""


def a_json_answer(body: bytes = EMPTY, *headers: tuple[str, str]) -> Any:
    """An answer of the test's server: `body`, as JSON."""
    return answer(200, ("Content-Type", "application/json"), *headers, body=body)


# --- The request ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "query",
    [
        QUERY,
        "bells & whistles",
        "#hashtag",
        "a=b&c=d",
        "two\nlines",
        "🚲 bike",
        "!!g velora",
        "%20 + %2B",
        "q=elsewhere&format=html",
        "  sent  as it is given, its spaces too  ",
    ],
)
async def test_a_search_is_one_get_of_search_with_the_query_as_one_value(query: str) -> None:
    """Whatever characters the query holds: its path, each parameter and its value, in
    their order, and exactly its headers, through the product's own transport."""
    async with serving(a_json_answer()) as server:
        assert await searched(Searcher(at(server.port)), query) == ()

    [asked] = server.asked
    target = urlsplit(asked.target)
    assert target.path == "/search"
    assert parse_qsl(target.query, keep_blank_values=True, strict_parsing=True) == [
        ("q", query),
        ("format", "json"),
        ("categories", "general"),
        ("safesearch", "1"),
        ("pageno", "1"),
    ]
    assert asked.headers == [("host", f"127.0.0.1:{server.port}"), ("accept", "application/json")]


async def test_an_address_with_a_slash_after_it_asks_the_same_path() -> None:
    async with serving(a_json_answer()) as server:
        await searched(Searcher(f"{at(server.port)}/"))

    assert urlsplit(server.asked[0].target).path == "/search"


async def test_a_search_carries_its_connections_time_limit() -> None:
    transport = Answering(json_answer(found([])))
    await searched(Searcher(URL, transport=lambda: transport))

    [request] = transport.asked
    assert request.extensions["timeout"] == {
        "connect": CONNECTED_WITHIN_S,
        "read": None,
        "write": None,
        "pool": None,
    }


async def test_a_redirect_is_not_followed() -> None:
    """As SearXNG answers a query that starts with `!!`, to another site: no search's
    answer, and nothing asked after it."""
    elsewhere = a_json_answer(json.dumps(found(VELORA)).encode())
    async with serving(answer(302, ("Location", "/search?q=x&format=json")), elsewhere) as server:
        unchained(await refused(Searcher(at(server.port)), "!!g velora"), Why.NOT_A_SEARCH)

    assert len(server.asked) == 1


async def test_each_search_has_a_connection_of_its_own_and_keeps_no_cookie() -> None:
    """None is kept for the next search, and nothing of one search's answer goes with the
    next one's request."""
    cookie = ("Set-Cookie", f"session={MARK}; Path=/")
    async with serving(a_json_answer(EMPTY, cookie), a_json_answer()) as server:
        searcher = Searcher(at(server.port))
        await searched(searcher)
        await searched(searcher)

    assert len(server.connections) == 2
    assert [asked.header("cookie") for asked in server.asked] == [[], []]


async def test_a_proxy_the_environment_names_is_never_used(monkeypatch: pytest.MonkeyPatch) -> None:
    proxied: list[int] = []

    async def proxy(_: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        proxied.append(1)
        writer.close()

    listening = await asyncio.start_server(proxy, "127.0.0.1", 0)
    there = at(listening.sockets[0].getsockname()[1])
    try:
        for variable in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            monkeypatch.setenv(variable, there)
            monkeypatch.setenv(variable.lower(), there)
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)
        async with serving(a_json_answer(json.dumps(found(VELORA[:1])).encode())) as server:
            [result] = await searched(Searcher(at(server.port)))
    finally:
        listening.close()
        await listening.wait_closed()

    assert result.url == "https://velora.example/1"
    assert proxied == []


def test_the_authorities_are_read_once_for_every_search_and_never_the_environments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A transport made for each search would read them at each, 4.4 ms of the loop's
    time in the API's image (the review's finding): one context, made at the first, with
    no file the environment names."""
    made: list[dict[str, Any]] = []
    make = httpx2.create_ssl_context

    def counted(**how: Any) -> ssl.SSLContext:
        made.append(how)
        return make(**how)

    monkeypatch.setattr(httpx2, "create_ssl_context", counted)
    searching.trusted.cache_clear()
    try:
        for _ in range(3):
            searching.direct()
        assert made == [{"trust_env": False}]
        assert searching.trusted() is searching.trusted()
    finally:
        searching.trusted.cache_clear()


def test_the_bounds_are_the_numbers_that_were_decided() -> None:
    """Each by its number: the tests go by the names, and would pass with any."""
    assert (WITHIN_S, CONNECTED_WITHIN_S, BYTES_AT_MOST) == (8.0, 2.0, 1_000_000)
    assert (RESULTS_AT_MOST, TITLE_AT_MOST, EXCERPT_AT_MOST, ADDRESS_AT_MOST) == (5, 150, 300, 500)
    assert Searcher(URL).within == WITHIN_S
    assert Searcher(URL).transport is searching.direct


# --- Each kind --------------------------------------------------------------------------


async def test_a_service_that_isnt_there_is_away() -> None:
    unchained(await refused(Searcher(at(free_port()))), Why.AWAY)


async def test_an_answer_that_never_comes_is_away_once_its_time_is_over() -> None:
    async with serving(held) as server:
        searcher = Searcher(at(server.port), within=SHORT_S)
        async with asyncio.timeout(PATIENCE_S):
            unchained(await refused(searcher), Why.AWAY)


async def not_http(connection: Connection) -> bool:
    await connection.send(f"NOT HTTP AT ALL {MARK}\r\n\r\n".encode())
    return False


async def broken_off(connection: Connection) -> bool:
    """A head that promises more body than comes, and a closed connection."""
    await connection.send(head(200, ("Content-Length", "1000")) + b'{"results": [')
    return False


@pytest.mark.parametrize("act", [not_http, broken_off], ids=["not HTTP", "broken off"])
async def test_an_answer_that_breaks_off_or_isnt_http_is_away(act: Any) -> None:
    async with serving(act) as server:
        unchained(await refused(Searcher(at(server.port))), Why.AWAY)


@pytest.mark.parametrize("status", [302, 403, 404, 500, 201, 204])
async def test_an_answer_of_another_status_than_200_is_not_a_search(status: int) -> None:
    """A 302 is a query SearXNG sends to another site, and a 403 a SearXNG whose settings
    don't let it answer JSON: neither is read, whatever its body."""
    searcher = answering(json_answer(found(VELORA), status))

    unchained(await refused(searcher), Why.NOT_A_SEARCH)


class Noted(httpx2.AsyncByteStream):
    """A body of a few bytes, which notes whether it was read."""

    def __init__(self) -> None:
        self.read = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        self.read = True
        yield b'{"results": []}'


async def test_a_body_whose_length_says_more_than_the_bound_is_refused_unread() -> None:
    body = Noted()
    too_much = httpx2.Response(
        200, headers=[("Content-Length", str(BYTES_AT_MOST + 1))], stream=body
    )

    unchained(await refused(answering(too_much)), Why.NOT_A_SEARCH)
    assert not body.read


def padded(size: int) -> bytes:
    """SearXNG's answer of no results, padded to `size` bytes."""
    empty = json.dumps(found([], padding="")).encode()
    return json.dumps(found([], padding="x" * (size - len(empty)))).encode()


async def test_a_body_without_a_length_is_refused_at_the_piece_that_passes_the_bound() -> None:
    """Exactly the bound is read; a byte more is refused, its length said nowhere."""
    body = padded(BYTES_AT_MOST)
    assert len(body) == BYTES_AT_MOST
    piece = 64 * 1024
    pieces = [body[at : at + piece] for at in range(0, len(body), piece)]
    whole = httpx2.Response(200, stream=InPieces(*pieces))
    over = httpx2.Response(200, stream=InPieces(*pieces, b" "))

    assert await searched(answering(whole)) == ()
    unchained(await refused(answering(over)), Why.NOT_A_SEARCH)


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(f"<html>{MARK}</html>".encode(), id="HTML"),
        pytest.param(b"\xff\xfe\x00\xd8 not text", id="bytes that are no text"),
        pytest.param(b"", id="nothing"),
        pytest.param(b'{"results": [', id="JSON cut short"),
        pytest.param(b"[" * 100_000, id="deeper than Python reads"),
    ],
)
async def test_a_body_that_isnt_json_is_not_a_search(body: bytes) -> None:
    unchained(await refused(answering(bytes_answer(body))), Why.NOT_A_SEARCH)


async def test_a_body_that_cant_be_unpacked_is_not_a_search() -> None:
    packed = bytes_answer(b"no gzip at all", 200, ("Content-Encoding", "gzip"))

    unchained(await refused(answering(packed)), Why.NOT_A_SEARCH)


@pytest.mark.parametrize(
    "value",
    [
        pytest.param([], id="a list"),
        pytest.param(f"results {MARK}", id="a string"),
        pytest.param(5, id="a number"),
        pytest.param(None, id="null"),
        pytest.param({}, id="an object without results"),
        pytest.param({"results": None}, id="results null"),
        pytest.param({"results": {"url": "https://velora.example/"}}, id="results an object"),
        pytest.param({"results": "https://velora.example/"}, id="results a string"),
    ],
)
async def test_json_that_isnt_a_search_answer_is_not_a_search(value: Any) -> None:
    unchained(await refused(answering(json_answer(value))), Why.NOT_A_SEARCH)


@pytest.mark.parametrize(
    "unresponsive",
    [
        [("duckduckgo", "CAPTCHA"), ("google cse", "timeout"), ("yahoo", "HTTP connection error")],
        [("duckduckgo", "Suspended: timeout")],
    ],
)
@pytest.mark.parametrize(
    "results",
    [[], [{"url": "http:///go/v1/velora", "title": "Velora"}]],
    ids=["no results", "none that can be kept"],
)
async def test_no_result_kept_and_engines_that_didnt_answer_is_no_engine(
    unresponsive: list[tuple[str, str]], results: list[Any]
) -> None:
    unchained(await refused(answering(json_answer(found(results, unresponsive)))), Why.NO_ENGINE)


@pytest.mark.parametrize(
    "unresponsive",
    [
        pytest.param([], id="every engine answered"),
        pytest.param("duckduckgo", id="not a list"),
        pytest.param({}, id="an object"),
    ],
)
async def test_no_result_and_no_engine_said_to_have_failed_is_no_results(unresponsive: Any) -> None:
    assert await searched(answering(json_answer(found([], unresponsive)))) == ()


async def test_no_result_and_no_word_of_the_engines_is_no_results() -> None:
    assert await searched(answering(json_answer({"results": []}))) == ()


async def test_results_beside_engines_that_didnt_answer_are_results() -> None:
    answered = json_answer(found(VELORA[:1], [("duckduckgo", "CAPTCHA")]))

    [result] = await searched(answering(answered))

    assert result.url == "https://velora.example/1"


async def test_a_cancellation_is_let_out_as_it_came_and_its_connection_closed() -> None:
    async with serving(held) as server:
        search = asyncio.create_task(Searcher(at(server.port)).search(QUERY))
        async with asyncio.timeout(PATIENCE_S):
            await server.requested.wait()
        search.cancel()
        async with asyncio.timeout(PATIENCE_S):
            with pytest.raises(asyncio.CancelledError):
                await search
            await server.connections[0].closed.wait()


async def test_what_is_no_exception_is_let_out_as_it_came() -> None:
    with pytest.raises(KeyboardInterrupt):
        await searched(answering(KeyboardInterrupt()))


# --- Which results are kept, and how ----------------------------------------------------


async def test_the_first_five_results_are_kept_in_searxngs_order() -> None:
    results = await searched(answering(json_answer(found(VELORA))))

    assert results == tuple(
        Result(
            url=f"https://velora.example/{n}",
            title=f"Velora Cycles {n}",
            excerpt=f"Saddles, chains and bells, page {n}.",
        )
        for n in range(1, RESULTS_AT_MOST + 1)
    )


LONGEST = "https://velora.example/" + "p" * (ADDRESS_AT_MOST - len("https://velora.example/"))
"""An address of exactly `ADDRESS_AT_MOST` characters."""


@pytest.mark.parametrize(
    "passed_over",
    [
        pytest.param({"url": "http:///go/v1/velora", "title": "Velora"}, id="no host"),
        pytest.param({"url": "https:/velora.example/", "title": "Velora"}, id="one slash"),
        pytest.param({"url": "/velora", "title": "Velora"}, id="a path alone"),
        pytest.param({"url": "ftp://velora.example/", "title": "Velora"}, id="ftp"),
        pytest.param({"url": "javascript:alert(1)", "title": "Velora"}, id="javascript"),
        pytest.param({"url": "data:text/plain,velora", "title": "Velora"}, id="data"),
        pytest.param({"url": "http://[velora/", "title": "Velora"}, id="a bracket unclosed"),
        pytest.param({"url": "https://velora.example/a b", "title": "Velora"}, id="a space"),
        pytest.param({"url": "https://velora.example/a\nb", "title": "Velora"}, id="a new line"),
        # `urlsplit` takes a control character off an address's start before it reads it:
        # judged as it came, each of these read as an address, and was kept with the mark
        # or the character before its scheme (the review's finding).
        pytest.param({"url": "\x00https://velora.example/", "title": "Velora"}, id="U+0000 first"),
        pytest.param({"url": "\x01https://velora.example/", "title": "Velora"}, id="U+0001 first"),
        pytest.param({"url": "https://velora.example/\x7f", "title": "Velora"}, id="a delete"),
        pytest.param({"url": "https://velora.example/\x1b[0m", "title": "Velora"}, id="an escape"),
        pytest.param({"url": LONGEST + "p", "title": "Velora"}, id="too long"),
        pytest.param("https://velora.example/", id="a string"),
        pytest.param(None, id="null"),
        pytest.param([{"url": "https://velora.example/"}], id="a list"),
        pytest.param({"url": 5, "title": "Velora"}, id="a url that is a number"),
        pytest.param({"url": None, "title": "Velora"}, id="a url that is null"),
        pytest.param({"url": ["https://velora.example/"]}, id="a url that is a list"),
        pytest.param({"title": "Velora"}, id="no url"),
    ],
)
async def test_a_result_that_cant_be_kept_is_passed_over_without_an_error(
    passed_over: Any,
) -> None:
    """The results after it are kept, and count toward the five; it doesn't."""
    results = await searched(answering(json_answer(found([passed_over, *VELORA]))))

    assert [result.url for result in results] == [
        f"https://velora.example/{n}" for n in range(1, RESULTS_AT_MOST + 1)
    ]


async def test_an_address_of_the_longest_and_one_of_either_scheme_in_capitals_are_kept() -> None:
    results = await searched(
        answering(
            json_answer(
                found(
                    [
                        {"url": LONGEST, "title": "Longest"},
                        {"url": "HTTP://Velora.Example/Upper", "title": "Upper"},
                    ]
                )
            )
        )
    )

    assert [(result.url, result.title) for result in results] == [
        (LONGEST, "Longest"),
        ("HTTP://Velora.Example/Upper", "Upper"),
    ]


async def test_a_title_and_an_excerpt_have_their_white_space_run_together_and_are_cut() -> None:
    long_title = "Velora " + "w" * 300
    long_excerpt = "Saddles " + "e" * 600
    results = await searched(
        answering(
            json_answer(
                found(
                    [
                        {
                            "url": "https://velora.example/a",
                            "title": f"  Velora \n\t Cycles{chr(0xA0)} shop  ",
                            "content": "\n Saddles,\r\n  chains\tand bells. \n",
                        },
                        {
                            "url": "https://velora.example/b",
                            "title": long_title,
                            "content": long_excerpt,
                        },
                        {
                            "url": "https://velora.example/c",
                            "title": "w" * (TITLE_AT_MOST - 1) + " tail",
                            "content": "e" * (EXCERPT_AT_MOST - 1) + " tail",
                        },
                    ]
                )
            )
        )
    )

    assert [(result.title, result.excerpt) for result in results] == [
        ("Velora Cycles shop", "Saddles, chains and bells."),
        (long_title[:TITLE_AT_MOST], long_excerpt[:EXCERPT_AT_MOST]),
        # Cut where a space falls last: the space isn't kept.
        ("w" * (TITLE_AT_MOST - 1), "e" * (EXCERPT_AT_MOST - 1)),
    ]
    assert len(results[1].title) == 150
    assert len(results[1].excerpt) == 300


@pytest.mark.parametrize(
    "title",
    [
        pytest.param({}, id="missing"),
        pytest.param({"title": ""}, id="empty"),
        pytest.param({"title": " \n\t "}, id="white space"),
        pytest.param({"title": None}, id="null"),
        pytest.param({"title": 5}, id="a number"),
        pytest.param({"title": ["Velora"]}, id="a list"),
    ],
)
async def test_a_result_without_a_title_is_titled_by_its_addresss_host(
    title: dict[str, Any],
) -> None:
    [result] = await searched(
        answering(json_answer(found([{"url": "https://Shop.Velora.example:8443/a?b=c"} | title])))
    )

    assert result.title == "shop.velora.example"


@pytest.mark.parametrize(
    "content",
    [
        pytest.param({}, id="missing"),
        pytest.param({"content": None}, id="null"),
        pytest.param({"content": 5}, id="a number"),
        pytest.param({"content": {"text": "Saddles"}}, id="an object"),
        pytest.param({"content": ""}, id="empty"),
        pytest.param({"content": " \n "}, id="white space"),
    ],
)
async def test_a_result_without_an_excerpt_has_none(content: dict[str, Any]) -> None:
    [result] = await searched(
        answering(
            json_answer(found([{"url": "https://velora.example/a", "title": "Velora"} | content]))
        )
    )

    assert result.excerpt == ""


async def test_what_cant_be_stored_is_made_storable_in_each_of_the_three() -> None:
    """A U+0000, and half of a surrogate pair, as JSON spells them."""
    body = (
        b'{"results": [{"url": "https://velora.example/a\\u0000b\\ud800c",'
        b' "title": "Velora\\u0000 \\udc00Cycles",'
        b' "content": "Saddles\\u0000 \\ud83dand bells"}]}'
    )

    [result] = await searched(answering(bytes_answer(body)))

    assert result == Result(
        url=f"https://velora.example/a{REPLACED}b{REPLACED}c",
        title=f"Velora{REPLACED} {REPLACED}Cycles",
        excerpt=f"Saddles{REPLACED} {REPLACED}and bells",
    )


async def test_an_address_twice_is_kept_once_and_the_first_is_kept() -> None:
    twice = [
        {"url": "https://velora.example/1", "title": "First"},
        {"url": "https://velora.example/1", "title": "Second"},
        *VELORA[1:],
    ]

    results = await searched(answering(json_answer(found(twice))))

    assert [result.title for result in results] == [
        "First",
        *(f"Velora Cycles {n}" for n in range(2, RESULTS_AT_MOST + 1)),
    ]


# --- What the log and an error say ------------------------------------------------------


MARKED_QUERY = f"{MARK} query"
"""A query whose marker no line of the log, and no error's text, may hold."""

MARKED_RESULTS = [
    {
        "url": f"https://{MARK}.example/{MARK}",
        "title": f"{MARK} title",
        "content": f"{MARK} excerpt",
    }
]


def logged(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [record.getMessage() for record in caplog.records]


async def test_a_search_logs_nothing_at_any_level(caplog: pytest.LogCaptureFixture) -> None:
    """At the `debug` level too, which the API's roles never write below `warning` for
    the libraries: no record of this module's, none of the HTTP client's, which writes
    each request's address and so its query when it is asked through its client, and
    none that holds the query or a word of what came, for a search that worked and for
    each that failed in a way that is known."""
    for logger in (None, "httpx2", "httpcore2", "actio"):
        caplog.set_level(logging.DEBUG, logger=logger)
    marked = json.dumps(found(MARKED_RESULTS)).encode()
    async with serving(
        a_json_answer(marked),
        answer(403, body=f"<p>{MARK}</p>".encode()),
        a_json_answer(json.dumps(found([], [(MARK, "CAPTCHA")])).encode()),
        a_json_answer(f"<p>{MARK}</p>".encode()),
    ) as server:
        searcher = Searcher(at(server.port))
        [result] = await searched(searcher, MARKED_QUERY)
        for why in (Why.NOT_A_SEARCH, Why.NO_ENGINE, Why.NOT_A_SEARCH):
            unchained(await refused(searcher, MARKED_QUERY), why)
    unchained(await refused(Searcher(at(free_port())), MARKED_QUERY), Why.AWAY)

    assert result.title == f"{MARK} title"
    assert [line for line in logged(caplog) if MARK in line] == []
    assert [r for r in caplog.records if r.name in ("httpx2", searching.__name__)] == []


class Mistaken(httpx2.AsyncBaseTransport):
    """A transport with a mistake in it, whose error's text quotes the request."""

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        raise RuntimeError(f"couldn't ask {request.url}")


async def test_an_error_nobody_expected_is_not_a_search_with_one_warning_without_the_query(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    unchained(await refused(Searcher(URL, transport=Mistaken), MARKED_QUERY), Why.NOT_A_SEARCH)

    [warning] = [r for r in caplog.records if r.name == searching.__name__]
    assert warning.levelno == logging.WARNING
    assert warning.getMessage().startswith(
        "A search failed on an error nobody expected: RuntimeError at test_searching.py:"
    )
    assert warning.exc_info is None
    assert [line for line in logged(caplog) if MARK in line] == []


# --- Whatever comes ---------------------------------------------------------------------


JSON_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=20),
    lambda inside: (
        st.lists(inside, max_size=4) | st.dictionaries(st.text(max_size=8), inside, max_size=4)
    ),
    max_leaves=20,
)
"""JSON of any shape."""

ADDRESSES = st.one_of(
    st.sampled_from(
        [
            "https://velora.example/a",
            "https://velora.example/a",
            "http://velora.example/b?c=d#e",
            "http:///go/v1/x",
            "ftp://velora.example/",
            "https://[::1]/",
            "http://[velora/",
            "https://velora.example/a b",
            "https://velora.example/\x00\ud800",
            "\x00https://velora.example/a",
            "\x01https://velora.example/a",
            LONGEST,
            LONGEST + "p",
            "",
        ]
    ),
    st.text(max_size=40).map(lambda tail: f"https://velora.example/{tail}"),
    # What `urlsplit` takes off an address's start before it reads it, among it.
    st.text(max_size=3).map(lambda head: f"{head}https://velora.example/a"),
    st.text(max_size=40),
)
"""Addresses of results: well formed, nearly, and anything."""

RESULTS = st.lists(
    st.one_of(
        st.fixed_dictionaries(
            {"url": ADDRESSES},
            optional={
                "title": st.one_of(st.text(max_size=400), JSON_VALUES),
                "content": st.one_of(st.text(max_size=800), JSON_VALUES),
                "engine": st.text(max_size=10),
            },
        ),
        JSON_VALUES,
    ),
    max_size=8,
)
"""Results as SearXNG's are, nearly, and anything in their place."""

ANSWERS = st.one_of(
    st.builds(
        lambda results, unresponsive: found(results) | {"unresponsive_engines": unresponsive},
        RESULTS,
        st.one_of(
            st.lists(st.lists(st.text(max_size=10), min_size=2, max_size=2), max_size=3),
            JSON_VALUES,
        ),
    ),
    st.dictionaries(st.sampled_from(["results", "unresponsive_engines", "query"]), JSON_VALUES),
    JSON_VALUES,
)
"""What SearXNG answers, nearly, and JSON of any shape."""

BODIES = st.one_of(
    ANSWERS.map(lambda value: json.dumps(value).encode()),
    ANSWERS.map(
        lambda value: json.dumps(value, ensure_ascii=False).encode("utf-8", "surrogatepass")
    ),
    st.binary(max_size=200),
)
"""A body: of JSON, its text escaped or not, or bytes of any kind."""

HEADERS = st.lists(
    st.sampled_from(
        [
            ("Content-Type", "application/json"),
            ("Content-Type", "text/html; charset=utf-8"),
            ("Content-Length", "0"),
            ("Content-Length", "12"),
            ("Content-Length", str(BYTES_AT_MOST + 1)),
            ("Content-Length", "-1"),
            ("Content-Length", "²"),
            ("Content-Length", "x"),
            ("Content-Encoding", "gzip"),
            ("Content-Encoding", "deflate"),
            ("Content-Encoding", "br"),
            ("Content-Encoding", "identity"),
            ("Content-Encoding", "gzip, deflate"),
            ("Location", "https://velora.example/"),
            ("Set-Cookie", "a=b"),
        ]
    ),
    max_size=4,
)

STATUSES = st.sampled_from([200, 200, 200, 200, 201, 204, 301, 302, 403, 404, 429, 500, 503])

ERRORS: list[BaseException] = [
    httpx2.ConnectError("can't be connected to"),
    httpx2.ConnectTimeout("took too long to connect"),
    httpx2.ReadError("broke off"),
    httpx2.RemoteProtocolError("isn't HTTP"),
    ssl.SSLError(1, "record layer failure"),
    ConnectionResetError("hung up"),
    ValueError("of a kind nobody expected"),
]
"""What a transport may raise in the place of an answer."""

REPLIES = st.one_of(
    st.tuples(STATUSES, HEADERS, BODIES, st.integers(min_value=1, max_value=4)),
    st.sampled_from(ERRORS),
)
"""An answer, its status, headers, body and how many pieces it comes in; or an error in
its place."""


def replied(reply: tuple[int, list[tuple[str, str]], bytes, int] | BaseException) -> Any:
    if isinstance(reply, BaseException):
        return reply
    status, headers, body, pieces = reply
    size = -(-len(body) // pieces) or 1
    parts = [body[at : at + size] for at in range(0, len(body), size)]
    return httpx2.Response(
        status,
        headers=[(name.encode(), value.encode()) for name, value in headers],
        stream=InPieces(*parts),
    )


@settings(deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(reply=REPLIES)
@example(reply=(200, [], b"[" * 100_000, 1))
@example(reply=(200, [("Content-Encoding", "gzip")], b"not gzip", 1))
@example(reply=(200, [], json.dumps(found(VELORA)).encode(), 3))
@example(reply=(200, [], json.dumps(found([], [("yahoo", "timeout")])).encode(), 1))
@example(reply=(302, [("Location", "https://velora.example/")], b"", 1))
def test_whatever_comes_a_search_ends_in_results_within_their_bounds_or_a_kind(
    reply: tuple[int, list[tuple[str, str]], bytes, int] | BaseException,
) -> None:
    """Whatever status, headers and body come, bytes of any kind and JSON of any shape
    among them, or an error in the answer's place, a search ends in a tuple of results,
    each of its three storable and within its bounds, at most five, each address once and
    of the web; or in a `NotSearchedError` with nothing chained to it. Never in another
    error."""

    async def play() -> tuple[Result, ...] | NotSearchedError:
        transport = Answering(replied(reply))
        try:
            return await Searcher(URL, transport=lambda: transport).search(QUERY)
        except NotSearchedError as error:
            return error

    outcome = asyncio.run(asyncio.wait_for(play(), PATIENCE_S))

    if isinstance(outcome, NotSearchedError):
        assert outcome.__cause__ is None
        assert outcome.__context__ is None
        return
    assert len(outcome) <= RESULTS_AT_MOST
    assert len({result.url for result in outcome}) == len(outcome)
    for result in outcome:
        for text in (result.url, result.title, result.excerpt):
            assert storable(text) == text
        assert len(result.url) <= ADDRESS_AT_MOST
        assert all(each.isprintable() and not each.isspace() for each in result.url)
        assert urlsplit(result.url).scheme in ("http", "https")
        assert urlsplit(result.url).hostname
        assert 0 < len(result.title) <= TITLE_AT_MOST
        assert len(result.excerpt) <= EXCERPT_AT_MOST
        assert result.title == " ".join(result.title.split())
        assert result.excerpt == " ".join(result.excerpt.split())
