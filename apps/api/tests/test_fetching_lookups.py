"""How the fetcher looks a name up (`actio.core.fetching.addresses_of`): on a daemon
thread of its own, never on the loop's threads, `RESOLVING_AT_ONCE` at once in the whole
process, each keeping its place until the system's resolver has returned on its thread,
and giving it back before its fetch is told.

The system's resolver is `socket.getaddrinfo`, which each test here replaces with one of
its own (`Hanging`): a name under `hangs.example` hangs as one whose server never answers,
until the test lets it go; a name of its table gives the addresses the table says; any
other is the system's, which the tests ask only for IP addresses, which it gives back as
they are, asking no name server. Every test has a time limit, and lets every lookup it
held go before it ends, so that no place stays taken for the tests after it.
"""

import asyncio
import socket
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from typing import Any

import pytest
from apps.api.tests.test_fetching import (
    PATIENCE_S,
    SHORT_S,
    Network,
    answer,
    no_way_out,
    refused,
    serving,
)

from actio.core import fetching
from actio.core.fetching import RESOLVING_AT_ONCE, Fetcher, Why

pytestmark = pytest.mark.anyio

HANGS = ".hangs.example"
"""The names under this hang until the test lets them go."""


class Hanging:
    """`socket.getaddrinfo` as the tests here have it: a name under `HANGS` waits for
    `go`, as a lookup whose server never answers does, and then fails; a name of `table`
    gives its addresses; any other is the system's own (`system`). Each ask is noted, by
    its name and the thread it was asked on."""

    def __init__(
        self, system: Callable[..., Any], table: Mapping[str, Sequence[str]] | None = None
    ) -> None:
        self._system = system
        self._table = dict(table or {})
        self.go = threading.Event()
        self.asked: list[tuple[str, threading.Thread]] = []
        self._noted = threading.Condition()

    def __call__(self, host: str, port: int, *more: Any, **named: Any) -> Any:
        if host in self._table:
            self._note(host)
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))
                for address in self._table[host]
            ]
        if not host.endswith(HANGS):
            return self._system(host, port, *more, **named)
        self._note(host)
        # A bound of its own, so that a test that breaks never holds the run up.
        self.go.wait(PATIENCE_S)
        raise socket.gaierror(socket.EAI_AGAIN, f"{host} wasn't answered")

    def _note(self, host: str) -> None:
        with self._noted:
            self.asked.append((host, threading.current_thread()))
            self._noted.notify_all()

    @property
    def names(self) -> list[str]:
        return [host for host, _ in self.asked]

    @property
    def threads(self) -> list[threading.Thread]:
        return [thread for _, thread in self.asked]

    def until_asked(self, count: int) -> None:
        """Wait, on the test's own thread, until `count` lookups were asked."""
        with self._noted:
            assert self._noted.wait_for(lambda: len(self.asked) >= count, PATIENCE_S)

    def let_go(self) -> None:
        """Let every lookup that hangs go, and wait until its thread has returned."""
        self.go.set()
        for thread in self.threads:
            thread.join(PATIENCE_S)
            assert not thread.is_alive()


@pytest.fixture
def hanging(monkeypatch: pytest.MonkeyPatch) -> Iterator[Hanging]:
    resolver = Hanging(socket.getaddrinfo, {"private.example": ["10.0.0.5"]})
    monkeypatch.setattr(socket, "getaddrinfo", resolver)
    try:
        yield resolver
    finally:
        resolver.let_go()


async def asked(hanging: Hanging, count: int) -> None:
    """`hanging.until_asked`, off the loop, within `PATIENCE_S`: on a thread of the loop's
    default executor, which lookups made there in a broken fetcher would fill first."""
    async with asyncio.timeout(PATIENCE_S):
        await asyncio.to_thread(hanging.until_asked, count)


async def all_let_go(hanging: Hanging) -> None:
    """`hanging.let_go`, off the loop, which the threads hand their results to."""
    await asyncio.to_thread(hanging.let_go)


async def test_lookups_that_hang_fill_their_places_and_never_the_loops_threads(
    hanging: Hanging,
) -> None:
    """With `RESOLVING_AT_ONCE` lookups hanging, another fails at once, without being
    asked, as a name that gives no address; and the loop's own lookup, through threads as
    few as the lookups that hang, answers within a second meanwhile. Each lookup that
    hangs is on a daemon thread of the fetcher's own."""
    loop = asyncio.get_running_loop()
    loop.set_default_executor(ThreadPoolExecutor(max_workers=RESOLVING_AT_ONCE))
    lookups = [
        asyncio.create_task(fetching.addresses_of(f"n{n}{HANGS}", 80))
        for n in range(RESOLVING_AT_ONCE)
    ]
    try:
        await asked(hanging, RESOLVING_AT_ONCE)

        started = loop.time()
        ninth = await refused(Fetcher(transport=no_way_out), f"http://ninth{HANGS}/")
        assert ninth.why == Why.UNRESOLVED
        assert loop.time() - started < SHORT_S
        assert f"ninth{HANGS}" not in hanging.names

        async with asyncio.timeout(1.0):
            # An address, which the system's resolver gives back as it is: no name server
            # is asked, and only the loop's threads can make it wait.
            found = await loop.getaddrinfo("127.0.0.1", 80, type=socket.SOCK_STREAM)
        assert found

        assert all(thread.daemon for thread in hanging.threads)
        assert {thread.name for thread in hanging.threads} == {"actio-resolve"}
        assert not any(lookup.done() for lookup in lookups)
    finally:
        await all_let_go(hanging)
        async with asyncio.timeout(PATIENCE_S):
            ended = await asyncio.gather(*lookups, return_exceptions=True)
    assert all(isinstance(each, socket.gaierror) for each in ended)


async def test_a_lookup_keeps_its_place_past_its_fetch_until_its_thread_returns(
    hanging: Hanging, caplog: pytest.LogCaptureFixture
) -> None:
    """Fetches given up on at their time leave their lookups hanging, each in its place:
    another lookup fails at once. Once the threads have returned, every place is free
    again, and what they gave, for a fetch no longer waiting, raised nothing anywhere."""
    gave_up = await asyncio.gather(
        *(
            refused(Fetcher(transport=no_way_out, within=SHORT_S), f"http://n{n}{HANGS}/")
            for n in range(RESOLVING_AT_ONCE)
        )
    )
    assert {each.why for each in gave_up} == {Why.TOO_SLOW}
    assert all(thread.is_alive() for thread in hanging.threads)

    other = await refused(Fetcher(transport=no_way_out), f"http://other{HANGS}/")
    assert other.why == Why.UNRESOLVED
    assert f"other{HANGS}" not in hanging.names

    await all_let_go(hanging)
    await asyncio.sleep(0)  # what the threads handed the loop has been run

    # Every place is free: as many lookups as there are places are asked at once.
    async with asyncio.timeout(PATIENCE_S):
        found = await asyncio.gather(
            *(fetching.addresses_of("127.0.0.1", 80) for _ in range(RESOLVING_AT_ONCE))
        )
    assert found == [["127.0.0.1"]] * RESOLVING_AT_ONCE
    assert [record for record in caplog.records if record.levelname == "ERROR"] == []


def test_a_lookup_whose_loop_is_closed_before_it_ends_raises_nothing_and_leaves_no_thread(
    hanging: Hanging, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its thread returns, gives its place back, and lets nothing out: it has nobody to
    hand its result to."""
    raised: list[threading.ExceptHookArgs] = []
    monkeypatch.setattr(threading, "excepthook", raised.append)
    loop = asyncio.new_event_loop()
    try:
        lookup = loop.create_task(fetching.addresses_of(f"closed{HANGS}", 80))
        loop.run_until_complete(asyncio.sleep(0))
        hanging.until_asked(1)
        lookup.cancel()
        with suppress(asyncio.CancelledError):
            loop.run_until_complete(lookup)
    finally:
        loop.close()

    hanging.let_go()

    assert raised == []
    assert asyncio.run(fetching.addresses_of("127.0.0.1", 80)) == ["127.0.0.1"]
    assert fetching._resolving._free == RESOLVING_AT_ONCE


async def test_an_address_the_resolver_gave_is_still_judged_before_anything_connects(
    hanging: Hanging,
) -> None:
    assert (await refused(Fetcher(transport=no_way_out), "http://private.example/")).why == (
        Why.PRIVATE
    )
    assert hanging.names == ["private.example"]


async def test_a_public_address_the_resolver_gave_is_the_one_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolver = Hanging(socket.getaddrinfo, {"pages.example": ["8.8.8.8"]})
    monkeypatch.setattr(socket, "getaddrinfo", resolver)
    async with serving(answer(200, body=b"hello")) as server:
        network = Network(server)
        async with asyncio.timeout(PATIENCE_S):
            got = await Fetcher(transport=network).fetch("http://pages.example/")
    assert got.body == b"hello"
    assert [sent.host for sent in network.sent] == ["8.8.8.8"]
    assert resolver.names == ["pages.example"]
    assert resolver.threads[0].name == "actio-resolve"


def test_the_lookups_at_once_are_the_number_that_was_decided() -> None:
    """By its number: the tests above go by the name, and would pass with any."""
    assert RESOLVING_AT_ONCE == 8


@pytest.mark.parametrize(
    ("error", "why"),
    [
        pytest.param(socket.gaierror(socket.EAI_NONAME, "no such name"), Why.UNRESOLVED, id="none"),
        pytest.param(OSError("the resolver failed"), Why.UNRESOLVED, id="the resolver's failure"),
        pytest.param(UnicodeError("a name it can't encode"), Why.UNRESOLVED, id="no name"),
        pytest.param(RuntimeError("nobody expected it"), Why.FAILED, id="any other error"),
    ],
)
async def test_what_the_systems_resolver_raises_on_its_thread_is_raised_to_the_fetch(
    error: Exception, why: Why, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Raised where the fetch waits, as the error it was, never handed over as if it were
    the addresses: so the fetch reads it by its kind, as it read the loop's own."""

    def raising(*_: Any, **__: Any) -> Any:
        raise error

    monkeypatch.setattr(socket, "getaddrinfo", raising)

    async with asyncio.timeout(PATIENCE_S):
        with pytest.raises(type(error)) as raised:
            await fetching.addresses_of("pages.example", 80)
    assert raised.value is error
    assert (await refused(Fetcher(transport=no_way_out), "http://pages.example/")).why == why
    assert fetching._resolving._free == RESOLVING_AT_ONCE


@pytest.mark.parametrize("gives", [True, False], ids=["addresses", "an error"])
def test_a_lookup_gives_its_place_back_before_its_fetch_is_told(
    gives: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In that order. Told first, a fetch went on while its place was still taken: the
    name its next hop led to found a place fewer, and two tests that counted the places
    right after a fetch saw 7 of 8 on a slower machine. The thread's own function is run
    here on the test's thread, with a loop of the test's own, which notes how many
    places are free at the moment it is handed what came."""
    free_when_told: list[int] = []

    class Loop:
        def call_soon_threadsafe(self, *_: Any) -> None:
            free_when_told.append(fetching._resolving._free)

    def resolver(_host: str, port: int, *_: Any, **__: Any) -> Any:
        if not gives:
            raise socket.gaierror(socket.EAI_NONAME, "no such name")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", port))]

    monkeypatch.setattr(socket, "getaddrinfo", resolver)
    loop: Any = Loop()
    found: Any = None
    assert fetching._resolving._free == RESOLVING_AT_ONCE
    assert fetching._resolving.take()

    fetching._look_up("pages.example", 80, loop, found)

    assert free_when_told == [RESOLVING_AT_ONCE]
