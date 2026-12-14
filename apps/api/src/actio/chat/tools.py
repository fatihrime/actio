"""The chat's tools: what a turn's model may call, and Actio runs (ADR 0068).

A tool is a name, a description and a JSON Schema of its arguments, the three a model is
shown of it (`actio_llm.ToolSpec`), and one coroutine that runs it with the arguments a
model gave and the moment it is run at, `now`, never the clock itself. It gives back two
things (`Ran`): what the model is told, as text, and what is shown and kept of it, a
small JSON object: what the page will draw, never the text the model read. A tool that
can't do what was asked raises `ToolError`, which carries the one sentence the model is
told, and the person shown: never what the model wrote.

The tools on offer are a `Toolbox`, by name, built once when the app is made, and handed
to the routes as the catalog is (`actio.api.dependencies.Tools`), so that a test puts
tools of its own in. The shipped one holds `current_time` and `read_page`, and
`search_web` where the installation has a web search (`shipped`).

How a turn offers them, runs a call, and what it does with what a tool gives or raises,
are `actio.chat.answering`'s: nothing here counts or logs anything, and the only limits
are `read_page`'s own and `search_web`'s, on how many pages are read and how many
searches are made at once in the whole installation (`FETCHES_AT_ONCE`,
`SEARCHES_AT_ONCE`). Adding a tool is one class here, with the three of its `spec` and
its `run`, and a place in `shipped`.
"""

import asyncio
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, tzinfo
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from actio.core import pages, searching
from actio.core.fetching import Fetched, Fetcher, NotFetchedError, Why
from actio.core.searching import NotSearchedError, Result, Searcher
from actio_llm import ToolSpec, tokens_in


class ToolError(Exception):
    """A tool couldn't do what it was asked: `said` is the one sentence the model is told
    of it, and the person shown. Written by the tool, never quoting the call."""

    def __init__(self, said: str) -> None:
        super().__init__(said)
        self.said = said


@dataclass(frozen=True, slots=True)
class Ran:
    """What a tool gave."""

    told: str
    """What the model is told: text, which goes back to it as the call's result."""
    shown: Mapping[str, Any] = field(hash=False)
    """What is shown and kept of it: a small JSON object, a few kilobytes at the most, as
    five results of a search at their bounds, which the page draws. Never the text the
    model was told."""


class Tool(Protocol):
    """One tool: what a model is shown of it, and what runs it."""

    @property
    def spec(self) -> ToolSpec:
        """Its name, its description and the JSON Schema of its arguments, as a model is
        shown them."""
        ...

    async def run(self, arguments: Mapping[str, Any], *, now: datetime) -> Ran:
        """Run it with `arguments`, as a model gave them, made storable, at `now`. Raises
        `ToolError` when it can't do what was asked. A member of the arguments it doesn't
        know is passed over."""
        ...


class Toolbox:
    """The tools on offer, by name. Empty, it offers none, and a turn that asks for tools
    is asked without them."""

    def __init__(self, tools: Iterable[Tool] = ()) -> None:
        self._tools = {tool.spec.name: tool for tool in tools}

    def __bool__(self) -> bool:
        return bool(self._tools)

    def __iter__(self) -> Iterator[Tool]:
        return iter(self._tools.values())

    def get(self, name: str) -> Tool | None:
        """The tool called `name`, as a model calls it, or `None` when none is."""
        return self._tools.get(name)

    @property
    def specs(self) -> tuple[ToolSpec, ...]:
        """What a model is shown of each tool, in the order they were given."""
        return tuple(tool.spec for tool in self._tools.values())


NO_SUCH_ZONE = (
    "No time zone is called that. Name one as Europe/Istanbul is named, or leave it out for UTC."
)
"""What `current_time` says of a `timezone` it can't take: never what the model wrote."""


class CurrentTime:
    """`current_time`: the date and time now, in a time zone a model names by its IANA
    name, or in UTC. It needs no web, and reads `now`, never the clock.

    It tells the model, for example, `Monday, 14 December 2026, 14:36 in Asia/Tokyo
    (UTC+09:00)`, the weekday and the month in English, as the instructions write the
    day (`actio.chat.context.instructions`), and shows `{"time":
    "2026-12-14T14:36:00+09:00", "timezone": "Asia/Tokyo"}`. A `timezone` left out, or
    empty, is UTC; one that is no string, or that `zoneinfo.ZoneInfo` doesn't take for
    whatever reason, is its `ToolError`, `NO_SUCH_ZONE`. Any other member of the arguments
    is passed over."""

    spec = ToolSpec(
        name="current_time",
        description=(
            "Says the current date and time in a time zone. Use it when a question depends"
            " on what time it is now."
        ),
        parameters={
            "type": "object",
            "properties": {
                "timezone": {
                    "type": "string",
                    "description": (
                        "An IANA time zone name, such as Europe/Istanbul or America/New_York."
                        " Leave it out for UTC."
                    ),
                }
            },
        },
    )

    async def run(self, arguments: Mapping[str, Any], *, now: datetime) -> Ran:
        name, zone = _zone(arguments.get("timezone"))
        local = now.astimezone(zone)
        told = (
            f"{local:%A}, {local.day} {local:%B %Y}, {local:%H:%M} in {name} (UTC{_offset(local)})"
        )
        return Ran(told, {"time": local.isoformat(timespec="seconds"), "timezone": name})


def _zone(asked: object) -> tuple[str, tzinfo]:
    """The time zone a `timezone` names, with its name: UTC for none, or an empty one."""
    if asked is None or asked == "":
        return "UTC", UTC
    if not isinstance(asked, str):
        raise ToolError(NO_SUCH_ZONE)
    try:
        return asked, ZoneInfo(asked)
    # For whatever reason: a key it can't find, one that is a folder, a path that leads
    # elsewhere, one too long for a file's name, a character no file's name holds. Each
    # is another kind, and each says the same to the model.
    except Exception:  # noqa: BLE001
        raise ToolError(NO_SUCH_ZONE) from None


def _offset(local: datetime) -> str:
    """How far `local` is from UTC, as `+09:00` or `-05:00`."""
    offset = local.utcoffset()
    minutes = 0 if offset is None else int(offset.total_seconds()) // 60
    sign = "-" if minutes < 0 else "+"
    hours, minutes = divmod(abs(minutes), 60)
    return f"{sign}{hours:02d}:{minutes:02d}"


FETCHES_AT_ONCE = 4
"""How many calls of `read_page` fetch a page and make its text at once, in the whole
installation, whoever asked: a fetch holds up to 5 MB of body, and the making of a
hostile page's text some tens of megabytes more. A later call waits for a place, inside
the 20 s its turn gives a tool."""

PAGE_CHARACTERS_AT_MOST = 7_500
"""How many characters of a page's text its model is told at the most."""

PAGE_TOKENS_AT_MOST = 2_000
"""How many tokens of a page's text, by Actio's guess (`actio_llm.tokens_in`), its model
is told at the most. Cut at 7,500 characters alone, a page of English made the request
that followed it, with the instructions, the tools and the question in it, 2,433 tokens
by the shipped model's server, one of Turkish 3,112 and one of Japanese 4,931, two of
which no longer fit its window of 8,192. Cut by the guess, a page costs about the same in
every script."""

READS_A_PAGE = (
    "Reads the web page at an address and gives its text. Use it when a question gives an"
    " address, or names a page to read. It reads the one page: it doesn't search the web."
)
"""How `read_page` is described to a model, in the words that were measured (ADR 0069).
Two wordings against addresses a model guesses at did no better on the shipped model,
told a paragraph that named nothing it lacks: with them it read 12 and 14 of 16
addresses a person named, with this one 41 of 48, and asked to search it made addresses
up under each."""

NO_ADDRESS = "Give the page's address as url, such as https://example.com/page."
"""What `read_page` says of a call without an address it can take."""

NOT_FETCHED: Mapping[Why, str] = {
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
"""What `read_page` says of an address that wasn't fetched, by why: one sentence a kind,
which quotes nothing of the address."""

ANSWERED_WITH_AN_ERROR = (
    "The site answered with an error, status {status}, in the place of the page."
)
"""What `read_page` says of an answer whose status is outside 200 to 299, with the
status's number and nothing else of the answer. A second sentence, that asking for it
again won't help, didn't lessen how often the shipped model asked for a failed address
again: 7 times in 21 such turns with it, 3 in 14 without."""

NOT_TEXT = "That address holds no page of text: only HTML and plain text are read."
"""What `read_page` says of a body of a kind that isn't read (`actio.core.pages`)."""

NO_WORDS = "The page holds no text that could be read: it may need JavaScript, which isn't run."
"""What `read_page` says of a page whose text is nothing, or white space."""

PAGE_CUT = (
    "[The page goes on, and the rest wasn't read: these are the first {kept:,} of its"
    " {whole:,} characters. If what was asked isn't in them, say that this part of the page"
    " doesn't have it.]"
)
"""The last line of a page that was cut, after a blank line, with how many characters
were told and how many the text has. Measured: with a line that only said the page goes
on, 2 of 7 of the shipped model's answers to questions whose answer stood past the cut
were made up; with this one, 4 of 6 said that the part read doesn't have it, and none
was made up."""


class ReadPage:
    """`read_page`: the text of the web page at an address a model names, read through
    the one fetcher (`actio.core.fetching.Fetcher`, ADR 0067) and made text by
    `actio.core.pages`, in a thread (ADR 0069).

    An address without `://` is asked with `https://` before it, as a person writes
    `news.ycombinator.com`; nothing else is done to it: the fetcher vets it. A call waits
    for one of `FETCHES_AT_ONCE` places, kept by the instance for the whole installation,
    and its place is taken until the text is made: a call that is cancelled while its
    text is being made, by its turn's time limit or a stop, can't stop the thread, so the
    place comes back when the thread returns, and at once for whatever ends a call before
    that. It tells the model
    `Address: <the address after the redirects>`, `Title: <the title>` when there is one,
    a blank line and the text, cut at `PAGE_CHARACTERS_AT_MOST` characters or
    `PAGE_TOKENS_AT_MOST` tokens, whichever comes first, with a last line that says so
    (`PAGE_CUT`); and shows `{"url": …, "title": …}`, the title `""` for none.

    What it can't do is its `ToolError`, each a constant sentence that quotes nothing of
    the address or of the page, but a status's number and the cut's: `NO_ADDRESS`,
    `NOT_FETCHED` by why, `ANSWERED_WITH_AN_ERROR`, `NOT_TEXT` and `NO_WORDS`. It writes
    no log line, and reads no `now`."""

    spec = ToolSpec(
        name="read_page",
        description=READS_A_PAGE,
        parameters={
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "The page's address, such as https://example.com/page.",
                }
            },
            "required": ["url"],
        },
    )

    def __init__(self, fetcher: Fetcher) -> None:
        self._fetcher = fetcher
        self._places = asyncio.Semaphore(FETCHES_AT_ONCE)

    async def run(self, arguments: Mapping[str, Any], *, now: datetime) -> Ran:  # noqa: ARG002 - a tool's, which this one doesn't read
        url = arguments.get("url")
        if not isinstance(url, str) or not url.strip():
            raise ToolError(NO_ADDRESS)
        url = url.strip()
        if "://" not in url:
            url = f"https://{url}"
        await self._places.acquire()
        making: asyncio.Task[Ran] | None = None
        try:
            try:
                fetched = await self._fetcher.fetch(url)
            except NotFetchedError as error:
                raise ToolError(NOT_FETCHED[error.why]) from None
            if not 200 <= fetched.status <= 299:
                raise ToolError(ANSWERED_WITH_AN_ERROR.format(status=fetched.status))
            # Off the loop: a page made to be slow takes seconds to read, and holds no
            # other request up there.
            making = asyncio.create_task(asyncio.to_thread(_read, fetched))
            making.add_done_callback(self._made)
        finally:
            if making is None:
                self._places.release()
        # Shielded: a call that is cancelled here, by its turn's time limit or a stop,
        # can't stop the thread, which goes on making the text. So the place is the
        # making's from here on, and comes back when its thread returns (`_made`), never
        # when the call stopped waiting for it.
        return await asyncio.shield(making)

    def _made(self, making: asyncio.Task[Ran]) -> None:
        """The making of a page's text is over: its place comes back. And what it raised
        is taken, so that a making nobody waits for any longer leaves no line in the log
        for an error nobody read."""
        self._places.release()
        if not making.cancelled():
            making.exception()


def _read(fetched: Fetched) -> Ran:
    """What `read_page` tells and shows of what an address gave: see `ReadPage`."""
    try:
        page = pages.page_of(fetched.body, media_type=fetched.media_type, charset=fetched.charset)
    except pages.NotTextError:
        raise ToolError(NOT_TEXT) from None
    if not page.text.strip():
        raise ToolError(NO_WORDS)
    told = f"Address: {fetched.url}\n" + (f"Title: {page.title}\n" if page.title else "")
    kept = _kept(page.text)
    told += f"\n{page.text[:kept]}"
    if kept < len(page.text):
        told += "\n\n" + PAGE_CUT.format(kept=kept, whole=len(page.text))
    return Ran(told, {"url": fetched.url, "title": page.title})


def _kept(text: str) -> int:
    """How many of `text`'s first characters its model is told: all of them, or the most
    that stand within `PAGE_CHARACTERS_AT_MOST` and whose guess at their tokens is within
    `PAGE_TOKENS_AT_MOST`. Found by halving: the guess never shrinks as the text grows."""
    head = text[:PAGE_CHARACTERS_AT_MOST]
    if tokens_in(head) <= PAGE_TOKENS_AT_MOST:
        return len(head)
    within, past = 0, len(head)
    while past - within > 1:
        middle = (within + past) // 2
        if tokens_in(head[:middle]) <= PAGE_TOKENS_AT_MOST:
            within = middle
        else:
            past = middle
    return within


SEARCHES_AT_ONCE = 2
"""How many calls of `search_web` search at once, in the whole installation, whoever
asked: every search is three requests to search engines from the installation's
address, and an engine that is asked too often answers with a CAPTCHA, and is then left
out for an hour. A later call waits for a place, inside the 20 s its turn gives a
tool."""

QUERY_AT_MOST = 400
"""How many characters of a query are searched for at the most, once its white space is
run together."""

SEARCHES_THE_WEB = (
    "Searches the web and gives the first results: each one's title, address and a short"
    " excerpt. Use it when a question needs something recent, or something you don't know,"
    " or asks you to search. To read a result's page, call read_page with its address."
)
"""How `search_web` is described to a model, in the words that were measured (ADR 0070),
on the shipped model, offered the three tools and a search that answered from results
gathered once: 22 of 24 questions that ask for a search or need something recent
brought the search, 17 of them a read of a result's page after it, every such page but
one, which its question named, by a result's address to the character; and none of 45
ordinary questions brought a call. Without "or something you don't know" and the last
sentence, 18 of the 24 brought the search."""

NO_QUERY = "Give what to search for as query."
"""What `search_web` says of a call without a query it can take."""

NO_RESULTS = "No results were found for that search."
"""What `search_web` tells the model of a search that found nothing: a result, not an
error. Told it, the shipped model answered that nothing was found, 4 times of 4 (ADR
0070)."""

NOT_SEARCHED: Mapping[searching.Why, str] = {
    searching.Why.AWAY: (
        "The web search isn't answering now. Say that you couldn't search, and answer from"
        " what you know if you can."
    ),
    searching.Why.NOT_A_SEARCH: (
        "The web search isn't answering now. Say that you couldn't search, and answer from"
        " what you know if you can."
    ),
    searching.Why.NO_ENGINE: (
        "The search engines aren't answering now. Say that you couldn't search, and answer"
        " from what you know if you can."
    ),
}
"""What `search_web` says of a search that gave no results for a reason, by why: one
text a kind, which quotes nothing of the query or of what came, in the words that were
measured (ADR 0070). Its second sentence is for the model, and a person who is shown a
call's error reads it too. Told the first sentence alone, the shipped model said that
the search couldn't be made in 6 of 13 answers, and in the others read a page it knew
or made up, or answered as if a search had found nothing; told both, in 12 of 15, and
it read no page."""


class SearchWeb:
    """`search_web`: the first results of a query a model gives, asked of the
    installation's SearXNG through `actio.core.searching.Searcher` (ADR 0070).

    The query has its white space run together, and is cut at `QUERY_AT_MOST`
    characters. A call waits for one of `SEARCHES_AT_ONCE` places, kept by the instance
    for the whole installation, which comes back whatever ends the call. It tells the
    model `Search results for: <the query>`, then for each result a blank line, its
    number and its title, its address on a line of its own, and its excerpt on the next
    when there is one; or `NO_RESULTS`. And it shows `{"query": …, "results": [{"url": …,
    "title": …}, …]}`: the excerpts never.

    What it can't do is its `ToolError`, each a constant sentence that quotes nothing of
    the query or of what came: `NO_QUERY`, and `NOT_SEARCHED` by why. It writes no log
    line, and reads no `now`."""

    spec = ToolSpec(
        name="search_web",
        description=SEARCHES_THE_WEB,
        parameters={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "What to search for, as you would type it into a search engine."
                    ),
                }
            },
            "required": ["query"],
        },
    )

    def __init__(self, searcher: Searcher) -> None:
        self._searcher = searcher
        self._places = asyncio.Semaphore(SEARCHES_AT_ONCE)

    async def run(self, arguments: Mapping[str, Any], *, now: datetime) -> Ran:  # noqa: ARG002 - a tool's, which this one doesn't read
        query = arguments.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ToolError(NO_QUERY)
        # No space at the cut's end: a query cut after a word's space would end in one.
        query = " ".join(query.split())[:QUERY_AT_MOST].rstrip()
        async with self._places:
            try:
                results = await self._searcher.search(query)
            except NotSearchedError as error:
                raise ToolError(NOT_SEARCHED[error.why]) from None
        return _found(query, results)


def _found(query: str, results: tuple[Result, ...]) -> Ran:
    """What `search_web` tells and shows of what `query` found: see `SearchWeb`."""
    shown = {
        "query": query,
        "results": [{"url": result.url, "title": result.title} for result in results],
    }
    if not results:
        return Ran(NO_RESULTS, shown)
    told = f"Search results for: {query}"
    for number, result in enumerate(results, start=1):
        told += f"\n\n{number}. {result.title}\n{result.url}"
        if result.excerpt:
            told += f"\n{result.excerpt}"
    return Ran(told, shown)


def shipped(fetcher: Fetcher, searcher: Searcher | None = None) -> Toolbox:
    """The tools a turn may offer, as Actio ships them: `current_time`; `read_page`,
    which reads through `fetcher`; and, given a `searcher`, `search_web`, which asks it.
    In that order."""
    offered: list[Tool] = [CurrentTime(), ReadPage(fetcher)]
    if searcher is not None:
        offered.append(SearchWeb(searcher))
    return Toolbox(offered)
