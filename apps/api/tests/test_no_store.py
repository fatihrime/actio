"""Nothing the API answers may be kept: every response says `Cache-Control: no-store`, in
one line (ADR 0009, revision "no answer of the API's is kept").

Through the app: each kind of answer of its real routes, and every operation of its
description, asked by someone with no session and no key; the refusal of a request from
another site's page, which a middleware sends itself; the 500 of an exception nobody
caught, which the framework's outermost middleware sends, outside every middleware the
app adds; and the streams, which say it themselves. Then the middleware alone, around an
app of the test's own: what it leaves as it came.
"""

import asyncio
import re
import uuid
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from starlette.types import Message, Receive, Scope, Send

from actio.api import openai_format, ui_stream
from actio.api.no_store import NO_STORE, NoStore
from actio.app import create_app
from actio.chat.events import TurnEvents
from actio.core.ids import new_id
from actio.core.settings import Settings
from actio_llm import Finish, FinishReason, TextDelta, Usage

pytestmark = pytest.mark.anyio

JSON = "application/json"
PROBLEM = "application/problem+json"
STREAM = "text/event-stream; charset=utf-8"

PATIENCE_S = 5.0
"""How long a test waits for the app to get somewhere. It takes milliseconds; this only
keeps a broken app from hanging the test run."""

DONE = Finish(FinishReason.STOP, Usage(input_tokens=5, output_tokens=4))


def said(response: httpx.Response) -> list[str]:
    """The response's lines of `Cache-Control`, each as it is: one line, `no-store`, is
    `[NO_STORE]`."""
    return response.headers.get_list("cache-control")


async def until(condition: Callable[[], bool]) -> None:
    """Wait until `condition` holds: the app gets there in a moment."""
    async with asyncio.timeout(PATIENCE_S):
        while True:
            if condition():
                return
            await asyncio.sleep(0.005)


# --- Through the app ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "body", "with_a_session", "status", "media_type"),
    [
        # Someone's own: the list of a guest's conversations.
        ("GET", "/api/conversations", None, True, 200, JSON),
        ("POST", "/api/session/guest", None, False, 201, JSON),
        ("DELETE", "/api/session", None, True, 204, None),
        # A problem document.
        ("GET", "/api/me", None, False, 401, PROBLEM),
        # A body that isn't of the expected form.
        ("POST", "/api/account", {"email": 1}, False, 422, PROBLEM),
        # The framework's own.
        ("GET", "/api/no-such-thing", None, False, 404, PROBLEM),
        ("POST", "/api/healthz", None, False, 405, PROBLEM),
        # OpenAI's error, under `/v1/`.
        ("GET", "/v1/models", None, False, 401, JSON),
        ("GET", "/v1/no-such-thing", None, False, 404, JSON),
        # The API's description of itself, which no operation of it names.
        ("GET", "/api/openapi.json", None, False, 200, JSON),
        ("GET", "/api/docs", None, False, 200, "text/html; charset=utf-8"),
    ],
    ids=[
        "200",
        "201",
        "204",
        "401",
        "422",
        "404",
        "405",
        "401 on the gateway",
        "404 on the gateway",
        "the description",
        "its page",
    ],
)
async def test_each_kind_of_answer_says_no_store_in_one_line(
    api: httpx.AsyncClient,
    method: str,
    path: str,
    body: Any,
    with_a_session: bool,
    status: int,
    media_type: str | None,
) -> None:
    if with_a_session:
        assert (await api.post("/api/session/guest")).status_code == 201

    response = await api.request(method, path, json=body)

    assert response.status_code == status, response.text
    if media_type is not None:  # a 204 has no body to name
        assert response.headers["content-type"] == media_type
    assert said(response) == [NO_STORE]


async def test_every_operation_of_the_description_says_it_to_one_with_no_session_and_no_key(
    api: httpx.AsyncClient,
) -> None:
    """Each operation, its path's parameters made up and nothing sent: a route added
    later can't miss it. No request carries a cookie, though one answer sets it."""
    described = (await api.get("/api/openapi.json")).json()
    operations = [
        (method.upper(), path)
        for path, methods in described["paths"].items()
        for method in methods
        if method in {"get", "put", "post", "delete", "patch"}
    ]
    lines: dict[str, tuple[int, list[str]]] = {}

    async with asyncio.timeout(PATIENCE_S * 4):
        for method, path in operations:
            api.cookies.clear()
            asked = re.sub(r"\{[^}]+\}", lambda _: str(new_id()), path)
            response = await api.request(method, asked)
            lines[f"{method} {path}"] = (response.status_code, said(response))

    assert len(lines) > 20
    assert {name: each for name, each in lines.items() if each[1] != [NO_STORE]} == {}
    # Asked by nobody, and answered: no operation's answer is a mistake of the API's.
    assert {name: each for name, each in lines.items() if each[0] >= 500} == {}


async def test_the_refusal_of_a_request_from_another_sites_page_says_it(
    client: httpx.AsyncClient,
) -> None:
    """Sent by the check itself, before any route: the middleware is outside it."""
    response = await client.post("/api/session/guest", headers={"Sec-Fetch-Site": "cross-site"})

    assert response.status_code == 403
    assert response.headers["content-type"] == PROBLEM
    assert said(response) == [NO_STORE]


class _MistakeError(Exception):
    """A mistake of the route's own: no `Problem`, and nothing catches it."""


@pytest.fixture
async def mistaken() -> AsyncIterator[httpx.AsyncClient]:
    """The app, with a route on each surface that raises a mistake nobody catches,
    through a client that lets the mistake out as the response a program would get from
    a server, instead of raising it into the test. Neither route needs the database or
    Valkey, and nothing starts the app: nothing listens where its settings point."""
    settings = Settings(
        database_url=SecretStr("postgresql://actio:unused@127.0.0.1:1/actio"),
        valkey_url=SecretStr("valkey://127.0.0.1:1/0"),
    )
    app = create_app(settings)

    async def a_mistake() -> None:
        raise _MistakeError

    app.add_api_route("/api/mistake", a_mistake)
    app.add_api_route("/v1/mistake", a_mistake)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url=settings.public_url,
    ) as client:
        yield client


@pytest.mark.parametrize(
    ("path", "media_type"),
    [("/api/mistake", PROBLEM), ("/v1/mistake", JSON)],
    ids=["beside the gateway", "on the gateway"],
)
async def test_the_500_of_a_mistake_nobody_caught_says_it_itself(
    mistaken: httpx.AsyncClient, path: str, media_type: str
) -> None:
    """The framework's outermost middleware sends it, outside every middleware the app
    adds: its handler says it, or nothing does."""
    response = await mistaken.get(path)

    assert response.status_code == 500
    assert response.headers["content-type"] == media_type
    assert said(response) == [NO_STORE]


def test_the_streams_say_it_themselves() -> None:
    """A stream is right by itself, whoever sends it: neither leaves it to the
    middleware."""
    assert ui_stream.HEADERS["Cache-Control"] == NO_STORE
    assert openai_format.STREAM_HEADERS["Cache-Control"] == NO_STORE


async def test_a_turns_stream_and_the_one_read_along_with_it_say_it(
    scripted: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The asker's own stream, and a second reader's, who joins while the answer is
    being written: each is the turn's stream, which says it in one line."""
    followed: list[uuid.UUID] = []
    follow = TurnEvents.follow

    def noted(events: TurnEvents, turn_id: uuid.UUID) -> Any:
        followed.append(turn_id)
        return follow(events, turn_id)

    monkeypatch.setattr(TurnEvents, "follow", noted)
    hold = asyncio.Event()
    model, browser = await scripted(TextDelta("Half an "), hold, TextDelta("answer."), DONE)
    conversation = f"/api/conversations/{new_id()}"
    message = {"id": str(new_id()), "parts": [{"type": "text", "text": "Tell me something."}]}

    asked = asyncio.create_task(browser.post(f"{conversation}/turns", json={"message": message}))
    try:
        async with asyncio.timeout(PATIENCE_S):
            await model.waiting.wait()
            read = await browser.get(conversation)
            turn_id = read.json()["unanswered"]["id"]
            joined = asyncio.create_task(browser.get(f"{conversation}/turns/{turn_id}/stream"))
            # Each reader follows the turn's events once its response has begun.
            await until(lambda: len(followed) == 2)
    finally:
        hold.set()
    async with asyncio.timeout(PATIENCE_S):
        own, theirs = await asyncio.gather(asked, joined)

    for response in (own, theirs):
        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == STREAM
        assert said(response) == [NO_STORE]
    assert own.text == theirs.text


# --- The middleware alone -------------------------------------------------------------


async def passed(*messages: Message) -> list[tuple[Message, int]]:
    """What reaches the server when an app of the test's own sends `messages` through the
    middleware, for an HTTP request: each message, with how many had reached the server
    by the time the app's `send` of it returned."""
    reached: list[Message] = []
    returned: list[int] = []

    async def app(_scope: Scope, _receive: Receive, send: Send) -> None:
        for message in messages:
            await send(message)
            returned.append(len(reached))

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def server(message: Message) -> None:
        reached.append(message)

    scope: Scope = {"type": "http", "method": "GET", "path": "/", "headers": []}
    await NoStore(app)(scope, receive, server)
    assert len(reached) == len(returned)
    return list(zip(reached, returned, strict=True))


def started(*headers: tuple[bytes, bytes]) -> Message:
    return {"type": "http.response.start", "status": 200, "headers": list(headers)}


def body(text: bytes, *, more: bool = False) -> Message:
    return {"type": "http.response.body", "body": text, "more_body": more}


async def test_a_response_that_says_none_is_given_it_as_its_last_line() -> None:
    """Whatever it says beside, and with no `headers` at all, which ASGI allows."""
    plain = started((b"content-type", b"text/plain"), (b"x-said", b"so"))
    bare: Message = {"type": "http.response.start", "status": 404}

    [(first, _), _] = await passed(plain, body(b"done"))
    [(second, _), _] = await passed(bare, body(b""))

    assert first == started(
        (b"content-type", b"text/plain"), (b"x-said", b"so"), (b"cache-control", b"no-store")
    )
    assert second == {
        "type": "http.response.start",
        "status": 404,
        "headers": [(b"cache-control", b"no-store")],
    }


async def test_headers_that_can_be_read_only_once_are_all_handed_on() -> None:
    """ASGI lets a response's headers be any iterable: one read to look for the header,
    and then again to hand them on, would be empty the second time."""
    lines = [(b"content-type", b"text/plain"), (b"x-said", b"so")]
    once: Message = {"type": "http.response.start", "status": 200, "headers": iter(lines)}
    with_its_own: Message = {
        "type": "http.response.start",
        "status": 200,
        "headers": iter([*lines, (b"cache-control", b"max-age=60")]),
    }

    [(first, _), _] = await passed(once, body(b"done"))
    [(second, _), _] = await passed(with_its_own, body(b"kept"))

    assert list(first["headers"]) == [*lines, (b"cache-control", b"no-store")]
    assert list(second["headers"]) == [*lines, (b"cache-control", b"max-age=60")]


@pytest.mark.parametrize("name", [b"cache-control", b"Cache-Control", b"CACHE-control"])
async def test_a_response_that_says_its_own_keeps_it_and_gets_no_second(name: bytes) -> None:
    """Whatever the case of its name's letters: HTTP's names are any case."""
    own = started((b"content-type", b"text/plain"), (name, b"max-age=60"))

    [(start, _), (rest, _)] = await passed(own, body(b"kept"))

    assert start == started((b"content-type", b"text/plain"), (name, b"max-age=60"))
    assert rest == body(b"kept")


async def test_a_body_in_several_messages_is_handed_on_each_before_the_next_is_sent() -> None:
    """Nothing of a body is gathered: a stream goes on as it is written."""
    parts = [body(b"one ", more=True), body(b"two ", more=True), body(b"three", more=True)]

    handed = await passed(started(), *parts, body(b""))

    assert [message for message, _ in handed][1:] == [*parts, body(b"")]
    # When the app's send of each returned, it was there, and the next one wasn't yet.
    assert [by_then for _, by_then in handed] == [1, 2, 3, 4, 5]


@pytest.mark.parametrize("kind", ["lifespan", "websocket"])
async def test_a_scope_that_is_no_http_request_passes_untouched(kind: str) -> None:
    """The app is handed the very scope, `receive` and `send` the server gave."""
    given: list[tuple[Scope, Receive, Send]] = []

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        given.append((scope, receive, send))

    async def receive() -> Message:
        return {"type": f"{kind}.disconnect"}

    async def send(_message: Message) -> None:
        raise AssertionError("nothing is sent here")

    scope: Scope = {"type": kind}
    await NoStore(app)(scope, receive, send)

    [(its_scope, its_receive, its_send)] = given
    assert (its_scope, its_receive, its_send) == (scope, receive, send)
    assert its_scope is scope
    assert its_receive is receive
    assert its_send is send
