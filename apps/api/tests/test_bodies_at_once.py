"""How many requests' bodies the API holds and parses at once (`BodiesAtOnce` in
`actio.api.body`; ADR 0023, revision of 2026-12-24).

The framework reads and parses a body whole before anything looks at who is asking, and
parsed it can be thirty times its size: twelve of 2 MB at once, from somebody with no
session, killed the API's container.

On the app itself, with a route of the test's own on each surface: its dependency waits,
as the look for a session or a key waits for the database, then its route does, as one
does for a model. The numbers are written here as they are meant, never read from the
code."""

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator, Callable
from typing import Annotated, Any

import httpx
import pytest
from fastapi import Depends
from pydantic import SecretStr
from starlette.responses import StreamingResponse

from actio.api import documents
from actio.api.body import Body
from actio.api.problems import Problem
from actio.app import create_app
from actio.core.ids import new_id
from actio.core.settings import Settings

pytestmark = pytest.mark.anyio

SMALL = 32_000
"""The longest body that counts as a small one, in bytes."""
LARGE = SMALL + 1
LONGEST = 2_000_000
"""The longest the proxy lets through, but for a document."""
AT_ONCE = 12
"""How many of the longest the API holds at once: 24 MB."""
PATIENCE_S = 5.0
"""How long a test waits for the app to get somewhere. It takes milliseconds; this only
keeps a broken app from hanging the run."""
JSON = {"Content-Type": "application/json"}


class Said(Body):
    text: str


def of(length: int) -> bytes:
    """A body of `length` bytes."""
    return b'{"text":"' + b"a" * (length - len(b'{"text":""}')) + b'"}'


async def until(condition: Callable[[], bool]) -> None:
    """Wait until `condition` holds: the app gets there in a moment."""
    async with asyncio.timeout(PATIENCE_S):
        while True:
            if condition():
                return
            await asyncio.sleep(0.005)


class Asking:
    """Requests of a test, each by its name: how far each has come, and what lets it go
    on. One that `goes` waits for nothing."""

    def __init__(self, client: httpx.AsyncClient, path: str = "/api/said") -> None:
        self.client = client
        self.path = path
        self.parsed: list[str] = []
        """Whose bodies have been parsed: they wait at the dependency, until `known`."""
        self.running: list[str] = []
        """Whose bodies were taken in: their route runs, until `answered`."""
        self.known: dict[str, asyncio.Event] = defaultdict(asyncio.Event)
        self.answered: dict[str, asyncio.Event] = defaultdict(asyncio.Event)
        self.strangers: set[str] = set()
        """Who is refused, once it is `known` who they are."""
        self.tasks: dict[str, asyncio.Task[httpx.Response]] = {}

    def goes(self, name: str) -> None:
        self.known[name].set()
        self.answered[name].set()

    def ask(self, name: str, content: Any, path: str | None = None) -> asyncio.Task[httpx.Response]:
        """Send `content` as the body of the request called `name`, and don't wait."""
        self.tasks[name] = asked = asyncio.create_task(
            self.client.post(
                path or self.path, params={"name": name}, content=content, headers=JSON
            )
        )
        return asked

    async def answer(self, name: str, content: Any, path: str | None = None) -> httpx.Response:
        """What a request that `goes` is answered."""
        self.goes(name)
        async with asyncio.timeout(PATIENCE_S):
            return await self.ask(name, content, path)

    async def cut_off(self) -> None:
        """Cut every request off that is still under way."""
        for task in self.tasks.values():
            task.cancel()
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)

    async def fill(self) -> asyncio.Event:
        """Send as many of the longest bodies as the API holds at once, none of them to
        its end, and wait until it has them. The event ends them all."""
        rest = asyncio.Event()
        held: list[int] = []

        async def unfinished() -> AsyncIterator[bytes]:
            yield of(LONGEST)
            held.append(1)
            await rest.wait()

        for number in range(AT_ONCE):
            self.goes(f"held {number}")
            self.ask(f"held {number}", unfinished())
        await until(lambda: len(held) == AT_ONCE)
        return rest


@pytest.fixture
async def asking() -> AsyncIterator[Asking]:
    """The app, with the routes of the test's own. They need no database and no Valkey,
    and nothing starts the app: nothing listens where its settings point."""
    app = create_app(
        Settings(
            database_url=SecretStr("postgresql://actio:unused@127.0.0.1:1/actio"),
            valkey_url=SecretStr("valkey://127.0.0.1:1/0"),
        )
    )

    async def who(name: str) -> None:
        asked.parsed.append(name)
        await asked.known[name].wait()
        if name in asked.strangers:
            raise Problem(401, "Nobody knows you.")

    async def said(name: str, _: Annotated[None, Depends(who)], body: Said) -> int:
        asked.running.append(name)
        await asked.answered[name].wait()
        return len(body.text)

    async def streamed(name: str) -> StreamingResponse:
        async def pieces() -> AsyncIterator[bytes]:
            asked.running.append(name)
            await asked.answered[name].wait()
            yield b"done"

        return StreamingResponse(pieces())

    for path in ("/api/said", "/v1/said", "/v1/messages/said"):
        app.add_api_route(path, said, methods=["POST"])
    app.add_api_route("/api/streamed", streamed, methods=["POST"])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://localhost:8080"
    ) as client:
        asked = Asking(client)
        yield asked
        await asked.cut_off()


@pytest.mark.parametrize(
    ("length", "at_once", "other"),
    [(LARGE, 2, SMALL), (SMALL, 64, LARGE)],
    ids=["large ones", "small ones"],
)
async def test_only_so_many_bodies_of_a_size_are_parsed_at_once_and_the_other_size_goes_on(
    asking: Asking, length: int, at_once: int, other: int
) -> None:
    """Each waits at the look for who is asking, its body parsed: the next isn't until
    one of them is through with it, and a small one never waits for the large."""
    names = [f"{number}" for number in range(at_once + 2)]
    for name in names:
        asking.ask(name, of(length))
    await until(lambda: len(asking.parsed) >= at_once)

    passed = await asking.answer("other", of(other))

    assert passed.status_code == 200, passed.text
    assert asking.parsed == [*names[:at_once], "other"]


@pytest.mark.parametrize("over", ["refused", "taken in", "gone"])
async def test_the_next_large_body_is_parsed_once_one_before_it_is_through_with_its_own(
    asking: Asking, over: str
) -> None:
    """Once its request is refused; once its body was taken in, though its route
    still runs, as a model's answer takes minutes; and once its call is cut off. One
    place is given back then, and never a second, also not when the request ends."""
    for name in ("first", "second", "third", "fourth"):
        asking.ask(name, of(LARGE))
    await until(lambda: len(asking.parsed) >= 2)
    assert asking.parsed == ["first", "second"]

    if over == "gone":
        asking.tasks["first"].cancel()
    else:
        if over == "refused":
            asking.strangers.add("first")
        asking.known["first"].set()
    await until(lambda: "third" in asking.parsed)
    assert asking.running == (["first"] if over == "taken in" else [])
    asking.answered["first"].set()
    await until(asking.tasks["first"].done)
    await asking.answer("small", of(SMALL))

    assert asking.parsed == ["first", "second", "third", "small"]


async def test_a_request_cut_off_while_it_waits_for_a_place_leaves_none_taken(
    asking: Asking,
) -> None:
    """The place it waited for goes to the next, once there is one."""
    for name in ("first", "second", "waits", "next"):
        asking.ask(name, of(LARGE))
    await until(lambda: len(asking.parsed) >= 2)
    asking.tasks["waits"].cancel()
    await until(asking.tasks["waits"].done)

    asking.goes("first")

    await until(lambda: asking.parsed == ["first", "second", "next"])


async def test_a_request_answered_before_its_body_was_read_holds_no_place(asking: Asking) -> None:
    """A stream listens for its reader to leave, and is handed the body nobody read."""
    for name in ("first", "second"):
        asking.ask(name, of(LARGE))
    await until(lambda: len(asking.parsed) >= 2)
    asking.ask("stream", of(LARGE), "/api/streamed")
    await until(lambda: asking.running == ["stream"])
    for name in ("third", "fourth"):
        asking.ask(name, of(LARGE))

    asking.goes("first")
    asking.goes("second")

    await until(lambda: asking.parsed == ["first", "second", "third", "fourth"])
    assert not asking.tasks["stream"].done()


@pytest.mark.parametrize(
    ("path", "said"),
    [
        ("/api/said", lambda told: told["detail"]),
        ("/v1/said", lambda told: told["error"]["message"]),
        ("/v1/messages/said", lambda told: told["error"]["message"]),
    ],
    ids=["a problem document", "OpenAI's", "Anthropic's"],
)
async def test_a_large_body_past_the_24_mb_held_at_once_is_refused_for_now(
    asking: Asking, path: str, said: Callable[[Any], str]
) -> None:
    """In the form of its surface, and a small one is taken all the same. Each that ends
    or is cut off gives back what it held, no more and no less: the next is taken then,
    and in the end as many as at first."""
    for ends in ("finished", "gone"):
        rest = await asking.fill()

        refused = await asking.answer("refused", of(LARGE), path)
        small = await asking.answer("small", of(SMALL), path)

        assert refused.status_code == 503, refused.text
        assert refused.headers["retry-after"] == "1"
        assert said(refused.json()) == (
            "The server is taking in too much at once. Try again in a moment."
        )
        assert small.status_code == 200, small.text

        asking.tasks["held 0"].cancel()
        await until(asking.tasks["held 0"].done)
        assert (await asking.answer("taken", of(LONGEST), path)).status_code == 200
        if ends == "finished":
            rest.set()
            for number in range(1, AT_ONCE):
                async with asyncio.timeout(PATIENCE_S):
                    assert (await asking.tasks[f"held {number}"]).status_code == 200
        else:
            await asking.cut_off()
    await asking.fill()
    assert (await asking.answer("refused again", of(LARGE), path)).status_code == 503


@pytest.mark.usefixtures("migrated")
async def test_a_documents_upload_isnt_counted(
    start_app: Any, settings: Settings, plans_with: Any
) -> None:
    """Its route reads it piece by piece, within a bound of its own (ADR 0055): it is
    taken while large bodies are held to the last byte, and holds none back."""
    client: httpx.AsyncClient = await start_app(settings, plans=plans_with(documents=1))
    assert (await client.post("/api/session/guest")).status_code == 201
    asking = Asking(client, path=f"/api/conversations/{new_id()}/turns")
    reached, rest = asyncio.Event(), asyncio.Event()

    async def a_document() -> AsyncIterator[bytes]:
        yield b"%PDF-1.7\n" + b"a" * LONGEST
        reached.set()
        await rest.wait()

    asking.tasks["upload"] = upload = asyncio.create_task(
        client.post(documents.PATH, content=a_document(), headers={"Document-Name": "manual.pdf"})
    )
    try:
        await until(reached.is_set)
        await asking.fill()
        refused = await asking.answer("refused", of(LARGE))
        rest.set()
        async with asyncio.timeout(PATIENCE_S):
            made = await upload
    finally:
        await asking.cut_off()

    assert refused.status_code == 503, refused.text
    assert made.status_code == 201, made.text
