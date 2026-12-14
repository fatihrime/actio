"""The chat's tools (`actio.chat.tools`): the toolbox; `current_time`, which says the
date and time now in a time zone a model names, or in UTC, from the moment it is given;
and `read_page`, which reads the web page at an address through the one fetcher, and
tells the model the first part of its text.

`read_page` reads through a `Fetcher` with the seams of `test_fetching.py`: a resolver
and a network of the test's own, and a server on 127.0.0.1, so that no test resolves a
real name or leaves the machine. Each test that waits has a time limit."""

import asyncio
import contextlib
import gc
import json
import threading
from collections.abc import AsyncIterator, Callable, Mapping
from datetime import UTC, datetime
from typing import Any

import httpx2
import pytest
from apps.api.tests.test_fetching import (
    MARK,
    PATIENCE_S,
    SHORT_S,
    Connection,
    InPieces,
    Names,
    Network,
    answer,
    head,
    held,
    no_way_out,
    said,
    serving,
    unresolved,
)

from actio.chat import tools
from actio.chat.tools import (
    ANSWERED_WITH_AN_ERROR,
    FETCHES_AT_ONCE,
    NO_ADDRESS,
    NO_WORDS,
    NOT_FETCHED,
    NOT_TEXT,
    PAGE_CHARACTERS_AT_MOST,
    PAGE_CUT,
    PAGE_TOKENS_AT_MOST,
    READS_A_PAGE,
    CurrentTime,
    Ran,
    ReadPage,
    Toolbox,
    ToolError,
)
from actio.core import pages
from actio.core.fetching import BYTES_AT_MOST, Fetcher, Why
from actio.core.text import MARK as REPLACED
from actio.core.text import storable
from actio_llm import tokens_in

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 14, 5, 36, 12, 345_000, tzinfo=UTC)
"""When the tool is run: a Monday morning in UTC, with seconds and a fraction of one."""

NO_SUCH_ZONE = (
    "No time zone is called that. Name one as Europe/Istanbul is named, or leave it out for UTC."
)


async def told(arguments: dict[str, Any]) -> Ran:
    return await CurrentTime().run(arguments, now=NOW)


def test_the_shipped_toolbox_holds_current_time_and_read_page_in_that_order() -> None:
    fetcher = Fetcher()
    shipped = tools.shipped(fetcher)

    assert [tool.spec.name for tool in shipped] == ["current_time", "read_page"]
    assert shipped.specs == (CurrentTime.spec, ReadPage.spec)
    assert isinstance(shipped.get("current_time"), CurrentTime)
    reading = shipped.get("read_page")
    assert isinstance(reading, ReadPage)
    assert reading._fetcher is fetcher
    assert shipped.get("search") is None
    assert shipped
    assert not Toolbox()


def test_current_time_is_shown_to_a_model_in_the_words_that_were_measured() -> None:
    spec = CurrentTime.spec

    assert spec.name == "current_time"
    assert spec.description == (
        "Says the current date and time in a time zone. Use it when a question depends on"
        " what time it is now."
    )
    assert spec.parameters == {
        "type": "object",
        "properties": {
            "timezone": {
                "type": "string",
                "description": (
                    "An IANA time zone name, such as Europe/Istanbul or America/New_York. Leave"
                    " it out for UTC."
                ),
            }
        },
    }


@pytest.mark.parametrize("arguments", [{}, {"timezone": ""}, {"timezone": None}])
async def test_current_time_says_utc_when_no_zone_is_named(arguments: dict[str, Any]) -> None:
    ran = await told(arguments)

    assert ran.told == "Monday, 14 December 2026, 05:36 in UTC (UTC+00:00)"
    assert ran.shown == {"time": "2026-12-14T05:36:12+00:00", "timezone": "UTC"}


@pytest.mark.parametrize(
    ("zone", "said", "time"),
    [
        (
            "Asia/Tokyo",
            "Monday, 14 December 2026, 14:36 in Asia/Tokyo (UTC+09:00)",
            "2026-12-14T14:36:12+09:00",
        ),
        # The day before, and west of UTC.
        (
            "America/New_York",
            "Monday, 14 December 2026, 00:36 in America/New_York (UTC-05:00)",
            "2026-12-14T00:36:12-05:00",
        ),
        (
            "America/Los_Angeles",
            "Sunday, 13 December 2026, 21:36 in America/Los_Angeles (UTC-08:00)",
            "2026-12-13T21:36:12-08:00",
        ),
        # Half an hour, and a quarter.
        (
            "Asia/Kolkata",
            "Monday, 14 December 2026, 11:06 in Asia/Kolkata (UTC+05:30)",
            "2026-12-14T11:06:12+05:30",
        ),
        (
            "Asia/Kathmandu",
            "Monday, 14 December 2026, 11:21 in Asia/Kathmandu (UTC+05:45)",
            "2026-12-14T11:21:12+05:45",
        ),
    ],
)
async def test_current_time_says_the_time_now_in_a_zone_named_by_its_iana_name(
    zone: str, said: str, time: str
) -> None:
    """From the moment it is given, never the clock; and a member of the arguments it
    doesn't know is passed over."""
    ran = await told({"timezone": zone, "format": "unix"})

    assert ran.told == said
    assert ran.shown == {"time": time, "timezone": zone}


@pytest.mark.parametrize(
    "zone",
    [
        "Europe",  # a folder of zones
        "../etc/passwd",
        "/etc/localtime",
        "Mars/Olympus_Mons",
        "x" * 5_000,
        "Asia/Tokyo\x00",
        5,
        ["Asia/Tokyo"],
        {"name": "Asia/Tokyo"},
    ],
    ids=[
        "a folder",
        "a path that leads out",
        "an absolute path",
        "no such zone",
        "a very long text",
        "a null",
        "a number",
        "a list",
        "an object",
    ],
)
async def test_current_time_says_its_own_sentence_of_a_zone_it_cant_take(zone: Any) -> None:
    """Whatever `zoneinfo` raised, or the zone being no string: the one sentence, which
    repeats nothing of what the model wrote."""
    with pytest.raises(ToolError) as refused:
        await told({"timezone": zone})

    assert refused.value.said == NO_SUCH_ZONE == tools.NO_SUCH_ZONE


# --- read_page --------------------------------------------------------------------------


NAMES = {
    "pages.example": ["8.8.8.8"],
    "inside.example": ["10.0.0.5"],
    f"{MARK}.example": ["8.8.8.8"],
    f"{MARK}.inside": ["10.0.0.5"],
}
"""The names the tests below ask by, and where each leads."""

URL = "http://pages.example/a"

HTML = "text/html; charset=utf-8"

TEXT = "text/plain; charset=utf-8"

VELORA = (
    "<html><head><title>Velora Cycles</title></head><body>"
    "<nav><a href='/'>Home</a></nav>"
    "<main><h1>Saddles</h1><p>A saddle is the seat of a bicycle.</p></main>"
    "</body></html>"
)


def page(body: str, content_type: str | None = HTML, *, status: int = 200) -> Any:
    """An answer of `body`, in UTF-8, said to be of `content_type`."""
    headers = () if content_type is None else (("Content-Type", content_type),)
    return answer(status, *headers, body=body.encode())


@contextlib.asynccontextmanager
async def reading(*acts: Any, **fetching: Any) -> AsyncIterator[ReadPage]:
    """`read_page` through a fetcher whose names lead where `NAMES` says, and whose hops
    are answered by a server of the test's own, by `acts` in their order."""
    async with serving(*acts) as server:
        yield ReadPage(Fetcher(resolve=Names(NAMES), transport=Network(server), **fetching))


async def read(tool: ReadPage, arguments: Mapping[str, Any]) -> Ran:
    async with asyncio.timeout(PATIENCE_S):
        return await tool.run(arguments, now=NOW)


async def refusal(tool: ReadPage, arguments: Mapping[str, Any]) -> ToolError:
    async with asyncio.timeout(PATIENCE_S):
        with pytest.raises(ToolError) as refused:
            await tool.run(arguments, now=NOW)
    return refused.value


async def told_of(body: str, content_type: str = TEXT) -> str:
    """What the model is told of a page of `body`, at `URL`."""
    async with reading(page(body, content_type)) as tool:
        return (await read(tool, {"url": URL})).told


def test_read_page_is_shown_to_a_model_in_the_words_that_were_measured() -> None:
    spec = ReadPage.spec

    assert spec.name == "read_page"
    assert spec.description == READS_A_PAGE
    assert READS_A_PAGE == (
        "Reads the web page at an address and gives its text. Use it when a question gives an"
        " address, or names a page to read. It reads the one page: it doesn't search the web."
    )
    assert spec.parameters == {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "The page's address, such as https://example.com/page.",
            }
        },
        "required": ["url"],
    }


async def test_a_page_is_told_by_its_address_its_title_and_its_text() -> None:
    """And shown by its address and its title, nothing of its text. What stands around
    the page, here its navigation, is left out (`actio.core.pages`)."""
    async with reading(page(VELORA)) as tool:
        ran = await read(tool, {"url": URL})

    assert ran.told == (
        "Address: http://pages.example/a\nTitle: Velora Cycles\n\n"
        "# Saddles\n\nA saddle is the seat of a bicycle."
    )
    assert ran.shown == {"url": URL, "title": "Velora Cycles"}


async def test_a_page_without_a_title_is_told_without_one() -> None:
    async with reading(page("Plain words.\n", TEXT)) as tool:
        ran = await read(tool, {"url": URL})

    assert ran.told == "Address: http://pages.example/a\n\nPlain words.\n"
    assert ran.shown == {"url": URL, "title": ""}


async def test_the_address_told_and_shown_is_the_one_after_the_redirects() -> None:
    async with reading(answer(302, ("Location", "/b?c=d")), page(VELORA)) as tool:
        ran = await read(tool, {"url": URL})

    assert ran.told.startswith("Address: http://pages.example/b?c=d\nTitle: Velora Cycles\n\n")
    assert ran.shown == {"url": "http://pages.example/b?c=d", "title": "Velora Cycles"}


@pytest.mark.parametrize(
    ("url", "port"),
    [
        pytest.param("  pages.example/a ", 443, id="without a scheme: https"),
        pytest.param(" http://pages.example/a\n", 80, id="with one: as it is"),
    ],
)
async def test_an_address_without_a_scheme_is_asked_by_https(url: str, port: int) -> None:
    """As a person writes `news.ycombinator.com`; and nothing else is done to it, which
    the fetcher vets."""
    names = Names({"pages.example": ["10.0.0.5"]})
    tool = ReadPage(Fetcher(resolve=names, transport=no_way_out))

    refused = await refusal(tool, {"url": url})

    assert refused.said == NOT_FETCHED[Why.PRIVATE]
    assert names.asked == [("pages.example", port)]


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param({}, id="missing"),
        pytest.param({"url": None}, id="null"),
        pytest.param({"url": 5}, id="a number"),
        pytest.param({"url": [URL]}, id="a list"),
        pytest.param({"url": ""}, id="empty"),
        pytest.param({"url": " \n\t"}, id="blank"),
        pytest.param({"address": URL}, id="by another name"),
    ],
)
async def test_a_call_without_an_address_is_told_how_to_give_one(arguments: dict[str, Any]) -> None:
    tool = ReadPage(Fetcher(resolve=unresolved, transport=no_way_out))

    refused = await refusal(tool, arguments)

    assert refused.said == NO_ADDRESS
    assert NO_ADDRESS == "Give the page's address as url, such as https://example.com/page."


def test_every_kind_that_isnt_fetched_has_a_sentence_of_its_own() -> None:
    """A new kind without one fails here, and the call that met it would be "The tool
    failed."."""
    assert set(NOT_FETCHED) == set(Why)
    assert NOT_FETCHED == {
        Why.UNSUPPORTED: (
            "That address can't be read: only http and https addresses of public sites are."
        ),
        Why.UNRESOLVED: "No site was found at that address.",
        Why.PRIVATE: "That address isn't on the public web, and isn't read.",
        Why.FAILED: "The site couldn't be reached, or its answer couldn't be read.",
        Why.REDIRECTS: "The address led from one address to another too many times.",
        Why.TOO_LARGE: "The page is too large to read.",
        Why.TOO_SLOW: "The site took too long to answer.",
    }


async def too_large(connection: Connection) -> bool:
    """An answer whose length is said to be over the fetcher's bound."""
    await connection.send(head(200, ("Content-Length", str(BYTES_AT_MOST + 1))))
    await connection.until_closed()
    return False


async def not_http(connection: Connection) -> bool:
    """An answer that isn't HTTP."""
    await connection.send(f"NOT HTTP AT ALL {MARK}\r\n\r\n".encode())
    return False


NOT_FETCHED_BY: dict[Why, tuple[str, tuple[Any, ...], dict[str, Any]]] = {
    Why.UNSUPPORTED: ("ftp://pages.example/", (), {}),
    Why.UNRESOLVED: ("http://nowhere.example/", (), {}),
    Why.PRIVATE: ("http://inside.example/", (), {}),
    Why.FAILED: (URL, (not_http,), {}),
    Why.REDIRECTS: (URL, (answer(302, ("Location", "/")),) * 4, {}),
    Why.TOO_LARGE: (URL, (too_large,), {}),
    Why.TOO_SLOW: (URL, (held,), {"within": SHORT_S}),
}
"""How the fetcher is brought to each kind: an address, its server's answers, and the
fetcher's own time where it is shorter."""


@pytest.mark.parametrize("why", list(Why))
async def test_an_address_that_isnt_fetched_is_said_by_the_sentence_of_its_kind(why: Why) -> None:
    url, acts, fetching = NOT_FETCHED_BY[why]
    async with reading(*acts, **fetching) as tool:
        refused = await refusal(tool, {"url": url})

    assert refused.said == NOT_FETCHED[why]


def test_read_pages_bounds_are_the_numbers_that_were_decided() -> None:
    """Each by its number: the tests below go by the names, and would pass with any."""
    assert (FETCHES_AT_ONCE, PAGE_CHARACTERS_AT_MOST, PAGE_TOKENS_AT_MOST) == (4, 7_500, 2_000)


@pytest.mark.parametrize("status", [404, 500, 304, 300])
async def test_an_answer_with_an_error_is_said_by_its_status(status: int) -> None:
    async with reading(answer(status, ("Content-Type", HTML))) as tool:
        refused = await refusal(tool, {"url": URL})

    assert refused.said == ANSWERED_WITH_AN_ERROR.format(status=status)
    assert (
        refused.said
        == f"The site answered with an error, status {status}, in the place of the page."
    )


@pytest.mark.parametrize("content_type", ["application/pdf", "image/png", None])
async def test_a_body_of_a_kind_that_isnt_read_is_said_so(content_type: str | None) -> None:
    async with reading(page("%PDF-1.7 <p>words</p>", content_type)) as tool:
        refused = await refusal(tool, {"url": URL})

    assert refused.said == NOT_TEXT
    assert NOT_TEXT == "That address holds no page of text: only HTML and plain text are read."


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        pytest.param('<div id="root"></div><script>render()</script>', HTML, id="a page of script"),
        pytest.param(" \n\t ", TEXT, id="white space"),
        pytest.param("", TEXT, id="nothing"),
    ],
)
async def test_a_page_of_no_words_is_said_so(body: str, content_type: str) -> None:
    async with reading(page(body, content_type)) as tool:
        refused = await refusal(tool, {"url": URL})

    assert refused.said == NO_WORDS
    assert NO_WORDS == (
        "The page holds no text that could be read: it may need JavaScript, which isn't run."
    )


# --- The cut ----------------------------------------------------------------------------


def cut(body: str, kept: int) -> str:
    """What the model is told of a page of `body` at `URL` cut after `kept` characters."""
    return f"Address: {URL}\n\n{body[:kept]}\n\n{PAGE_CUT.format(kept=kept, whole=len(body))}"


def test_the_last_line_of_a_page_that_was_cut_is_in_the_words_that_were_measured() -> None:
    assert PAGE_CUT.format(kept=7_312, whole=45_036) == (
        "[The page goes on, and the rest wasn't read: these are the first 7,312 of its 45,036"
        " characters. If what was asked isn't in them, say that this part of the page doesn't"
        " have it.]"
    )


async def test_a_page_is_cut_at_its_most_characters() -> None:
    """Words of English: a token each five characters, so the characters' bound comes
    first."""
    body = "word " * 2_000

    assert await told_of(body) == cut(body, PAGE_CHARACTERS_AT_MOST)
    assert (await told_of(body)).endswith(
        "the first 7,500 of its 10,000 characters. If what was asked isn't in them, say that this part of the page doesn't have it.]"
    )


async def test_a_page_of_digits_is_cut_at_its_most_tokens() -> None:
    """A digit is a token by Actio's guess."""
    body = "0123456789" * 1_000

    assert await told_of(body) == cut(body, PAGE_TOKENS_AT_MOST)


async def test_a_page_of_japanese_is_cut_at_its_most_tokens() -> None:
    """Three bytes a character, and four bytes a token: the tokens' bound comes long
    before the characters'. It is cut where one character more would pass it."""
    body = "自転車は二つの車輪を持つ乗り物です。" * 400

    told = await told_of(body)

    kept = len(told.removeprefix(f"Address: {URL}\n\n").partition("\n\n[")[0])
    assert told == cut(body, kept)
    assert tokens_in(body[:kept]) <= PAGE_TOKENS_AT_MOST < tokens_in(body[: kept + 1])
    assert kept < PAGE_CHARACTERS_AT_MOST


@pytest.mark.parametrize(
    "body",
    [
        pytest.param("word " * 1_500, id="its most characters"),
        pytest.param("7" * PAGE_TOKENS_AT_MOST, id="its most tokens"),
    ],
)
async def test_a_page_just_within_both_bounds_is_told_whole(body: str) -> None:
    assert await told_of(body) == f"Address: {URL}\n\n{body}"
    assert await told_of(body + "7") == cut(body + "7", len(body))


# --- What it says, and what it shows ----------------------------------------------------


MARKED = f"http://{MARK}.example/{MARK}?{MARK}=1"
"""An address whose name, path and query hold the marker."""


@pytest.mark.parametrize(
    ("url", "acts"),
    [
        pytest.param(f"ftp://{MARK}.example/", (), id="not taken as written"),
        pytest.param(f"http://{MARK}.nowhere/", (), id="unresolved"),
        pytest.param(f"http://{MARK}.inside/{MARK}", (), id="private"),
        pytest.param(MARKED, (not_http,), id="failed"),
        pytest.param(MARKED, (page(f"<p>{MARK}</p>", status=404),), id="an error"),
        pytest.param(MARKED, (page(f"%PDF {MARK}", "application/pdf"),), id="not read"),
        pytest.param(MARKED, (page(f"<script>{MARK}</script>"),), id="no words"),
    ],
)
async def test_what_read_page_says_of_a_page_it_couldnt_read_quotes_none_of_it(
    url: str, acts: tuple[Any, ...]
) -> None:
    """Neither the address nor anything the page sent, in the error's text, its trace or
    anything chained to it."""
    async with reading(*acts) as tool:
        refused = await refusal(tool, {"url": url})

    assert MARK not in said(refused)


async def test_what_read_page_shows_can_be_stored_and_is_small() -> None:
    """An address near the longest the fetcher takes, and a title longer than is kept,
    with a U+0000 in it."""
    url = "http://pages.example/" + "p" * 2_000
    title = "Velora\x00" + "w" * 400
    async with reading(page(f"<title>{title}</title><p>Words.</p>")) as tool:
        ran = await read(tool, {"url": url})

    assert ran.shown == {"url": url, "title": f"Velora{REPLACED}{'w' * 193}"}
    shown = json.dumps(ran.shown, ensure_ascii=False)
    assert storable(shown) == shown
    assert len(shown) < 2_300


# --- How many at once, and off the loop ---------------------------------------------------


class Holding(httpx2.AsyncBaseTransport):
    """A network of the test's own that holds each request until the test answers it."""

    def __init__(self) -> None:
        self.held: list[asyncio.Future[httpx2.Response]] = []
        self._more = asyncio.Event()

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:  # noqa: ARG002
        answered: asyncio.Future[httpx2.Response] = asyncio.get_running_loop().create_future()
        self.held.append(answered)
        self._more.set()
        return await answered

    async def asked(self, count: int) -> None:
        """Wait until `count` requests have been held."""
        async with asyncio.timeout(PATIENCE_S):
            while len(self.held) < count:
                self._more.clear()
                await self._more.wait()

    def answer_all(self) -> None:
        for answered in self.held:
            if not answered.done():
                answered.set_result(words())


def words(status: int = 200) -> httpx2.Response:
    return httpx2.Response(
        status, headers=[("Content-Type", "text/plain")], stream=InPieces(b"Some ", b"words.")
    )


async def settled() -> None:
    """Every task that can go on has gone as far as it can: a call's way to its fetch is
    a few steps of the loop, none of which waits for anything."""
    for _ in range(100):
        await asyncio.sleep(0)


def raising(*_: Any, **__: Any) -> pages.Page:
    raise RuntimeError("a mistake in the making of a page's text")


@pytest.mark.parametrize("ending", ["a ToolError", "a cancellation", "a making that raised"])
async def test_four_pages_are_read_at_once_and_a_place_comes_back_however_a_call_ends(
    ending: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With four calls held at their fetch, a fifth waits for a place, and its fetch
    starts once one of the four ends: by its tool's error, a cancellation, or an error of
    the making of its text."""
    holding = Holding()
    tool = ReadPage(Fetcher(resolve=Names(NAMES), transport=lambda _: holding))
    calls = [
        asyncio.create_task(tool.run({"url": f"http://pages.example/{n}"}, now=NOW))
        for n in range(FETCHES_AT_ONCE + 1)
    ]
    try:
        await holding.asked(FETCHES_AT_ONCE)
        await settled()
        assert len(holding.held) == FETCHES_AT_ONCE

        if ending == "a ToolError":
            holding.held[0].set_result(words(404))
            expected: type[BaseException] = ToolError
        elif ending == "a cancellation":
            calls[0].cancel()
            expected = asyncio.CancelledError
        else:
            monkeypatch.setattr(pages, "page_of", raising)
            holding.held[0].set_result(words())
            expected = RuntimeError
        await holding.asked(FETCHES_AT_ONCE + 1)

        async with asyncio.timeout(PATIENCE_S):
            with pytest.raises(expected):
                await calls[0]
        assert len(holding.held) == FETCHES_AT_ONCE + 1
    finally:
        holding.answer_all()
        async with asyncio.timeout(PATIENCE_S):
            await asyncio.gather(*calls, return_exceptions=True)


async def test_a_call_cancelled_while_its_text_is_made_keeps_its_place_until_the_thread_returns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cancellation can't stop the thread that makes a page's text: so the place stays
    the making's, and a fifth call's fetch starts only when the thread has returned,
    never when the call that waited for it was cancelled."""
    entered, release = threading.Event(), threading.Event()
    making: Callable[..., pages.Page] = pages.page_of

    def slow(body: bytes, *, media_type: str, charset: str | None) -> pages.Page:
        entered.set()
        release.wait(PATIENCE_S)
        return making(body, media_type=media_type, charset=charset)

    monkeypatch.setattr(pages, "page_of", slow)
    holding = Holding()
    tool = ReadPage(Fetcher(resolve=Names(NAMES), transport=lambda _: holding))
    calls = [
        asyncio.create_task(tool.run({"url": f"http://pages.example/{n}"}, now=NOW))
        for n in range(FETCHES_AT_ONCE + 1)
    ]
    try:
        await holding.asked(FETCHES_AT_ONCE)
        holding.held[0].set_result(words())
        assert await asyncio.to_thread(entered.wait, PATIENCE_S)

        calls[0].cancel()
        async with asyncio.timeout(PATIENCE_S):
            with pytest.raises(asyncio.CancelledError):
                await calls[0]
        await settled()
        assert len(holding.held) == FETCHES_AT_ONCE  # the fifth still waits for a place

        release.set()
        await holding.asked(FETCHES_AT_ONCE + 1)
    finally:
        release.set()
        holding.answer_all()
        async with asyncio.timeout(PATIENCE_S):
            await asyncio.gather(*calls, return_exceptions=True)


async def test_a_making_nobody_waits_for_any_longer_leaves_no_line_in_the_log(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A call cancelled while its text is made, whose making then fails: its error is
    nobody's to read, and asyncio is told so, or it would write the error into the log
    when the making's task is collected."""
    entered, release = threading.Event(), threading.Event()

    def failing(*_: Any, **__: Any) -> pages.Page:
        entered.set()
        release.wait(PATIENCE_S)
        raise RuntimeError("a mistake in the making of a page's text")

    monkeypatch.setattr(pages, "page_of", failing)
    async with reading(page(VELORA), page(VELORA)) as tool:
        call = asyncio.create_task(tool.run({"url": URL}, now=NOW))
        assert await asyncio.to_thread(entered.wait, PATIENCE_S)
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call
        release.set()
        # The place is back once the making is over: a second call gets it.
        monkeypatch.setattr(pages, "page_of", raising)
        async with asyncio.timeout(PATIENCE_S):
            with pytest.raises(RuntimeError):
                await tool.run({"url": URL}, now=NOW)
    gc.collect()
    await settled()

    assert [record for record in caplog.records if "never retrieved" in record.getMessage()] == []


async def test_a_pages_text_is_made_off_the_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    """While the making of a page's text holds its thread, the loop runs on: a coroutine
    is run to its end, and only then is the making let go. Made on the loop, the making
    would hold the loop until its own wait ran out, and say so."""
    entered, release = threading.Event(), threading.Event()
    released: list[bool] = []
    making: Callable[..., pages.Page] = pages.page_of

    def slow(body: bytes, *, media_type: str, charset: str | None) -> pages.Page:
        entered.set()
        released.append(release.wait(PATIENCE_S))
        return making(body, media_type=media_type, charset=charset)

    monkeypatch.setattr(pages, "page_of", slow)
    async with reading(page(VELORA)) as tool:
        call = asyncio.create_task(read(tool, {"url": URL}))
        try:
            assert await asyncio.to_thread(entered.wait, PATIENCE_S)
            other = asyncio.create_task(asyncio.sleep(0, result="ran"))
            assert await asyncio.wait_for(other, SHORT_S) == "ran"
        finally:
            release.set()
        ran = await call

    assert released == [True]
    assert ran.shown == {"url": URL, "title": "Velora Cycles"}
