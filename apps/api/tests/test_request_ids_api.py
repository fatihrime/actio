"""A request under `/v1/` is named by one id, made as it comes in (ADR 0050): every answer
under `/v1/` says it in one line of its form's own header, `request-id` on the messages'
paths and `x-request-id` on the rest of `/v1/`, never both, whatever its status; an error
on the messages' paths says it in its body too, as `request_id`; and it is the gateway's
own id of the request, which its answer's `id`, its row of the ledger, its place among
its key's under way and the log's lines say. No request outside `/v1/` is named.

The ways a chat completion ends, past its key's pace, past the hold on its account's
credits and before it, are held to their header where `test_gateway_pace_api.py` and
`test_gateway_usage_api.py` list them; here, each form's own, and what is beside them:
the framework's own answers, the gateway's other routes, the 499 and the 500. Whether
uvicorn's access line of a request ends with its id is `test_turns_live.py`'s, under a
real server, and what each SDK reads of it `test_gateway_sdk.py`'s and
`test_messages_sdk.py`'s.

The helpers are `test_gateway_pace_api.py`'s, `test_gateway_usage_api.py`'s and
`test_gateway_api.py`'s, imported. The app makes its ids from 1 (`server_ids`), so a test
knows a request's id beforehand: the next. The models are scripted (`lineup`). Every
wait has a time limit.

No key is written in this file: each is made when the test runs, through the routes, or
drawn as a key is, for one that no row has."""

import asyncio
import hashlib
import json
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from apps.api.tests.test_gateway_api import (
    Bare,
    bare,  # noqa: F401 - a fixture, which pytest finds by its name here
    bodies,
)
from apps.api.tests.test_gateway_pace_api import (
    COMPLETIONS,
    DONE,
    JSON,
    LIMIT,
    PATIENCE_S,
    STREAM,
    Gateway,
    Opened,
    asked,
    bearer,
    cannot_write,
    never_made,
    valkey,  # noqa: F401 - a fixture, which pytest finds by its name here
)
from apps.api.tests.test_gateway_usage_api import MESSAGES, message
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.types import Message, Receive, Scope, Send
from valkey.asyncio import Valkey

from actio.api.dependencies import get_new_id
from actio.api.request_ids import NamedRequests
from actio.app import create_app
from actio.core.settings import Settings
from actio.usage.limits import UsageLimits
from actio.usage.models import UsageEntry
from actio_llm import ProviderError, TextDelta

pytestmark = pytest.mark.anyio

ANTHROPICS = "request-id"
"""The header Anthropic's SDKs read a request's id from."""
OPENAIS = "x-request-id"
"""The header OpenAI's SDKs read a request's id from."""
COUNT = f"{MESSAGES}/count_tokens"

FORMS = {
    "a chat completion": (COMPLETIONS, asked, OPENAIS),
    "a message": (MESSAGES, message, ANTHROPICS),
}
"""Each route that answers a question: its path, a request of one question with more
members, and the header its answers name their request in."""


def named(response: httpx.Response) -> dict[str, list[str]]:
    """The lines of either form's header that names a request, as `response` has them."""
    return {name: response.headers.get_list(name) for name in (ANTHROPICS, OPENAIS)}


def said_in(header: str, request_id: uuid.UUID) -> dict[str, list[str]]:
    """What an answer says to name its request: one line of `header`, the id as the log
    writes it, and none of the other form's."""
    return {ANTHROPICS: [], OPENAIS: []} | {header: [str(request_id)]}


NOT_NAMED: dict[str, list[str]] = {ANTHROPICS: [], OPENAIS: []}
"""What an answer of a request that has no id says to name it: nothing."""


def coming(server_ids: Any) -> uuid.UUID:
    """The id the next request on the gateway is named by: the next the app makes."""
    made: uuid.UUID = server_ids.number(len(server_ids.made) + 1)
    return made


def first_event(response: httpx.Response) -> Any:
    """The JSON of a stream's first event, in either form: its first `data:` line."""
    [data] = [
        line.removeprefix("data: ")
        for line in response.text.split("\n\n")[0].split("\n")
        if line.startswith("data: ")
    ]
    return json.loads(data)


@pytest.fixture
def gateway(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> Gateway:
    """The pace's tests' apps (`test_gateway_pace_api.Gateway`), on this test's database,
    its clock, its ids and its plans."""
    assert migrated == settings.database_url.get_secret_value()
    return Gateway(start_app, settings, plans_with, db)


async def posted(
    opened: Opened, path: str, body: Any, headers: dict[str, str] | None = None
) -> httpx.Response:
    """Ask `path` for `body`, with the account's key unless `headers` say otherwise."""
    sent = bearer(opened.key.text) if headers is None else headers
    return await asyncio.wait_for(opened.program.post(path, json=body, headers=sent), PATIENCE_S)


# --- Every answer of the two routes ---------------------------------------------------

ENDS: dict[str, int] = {
    "a whole answer": 200,
    "a stream that began": 200,
    "a stream of no piece": 200,
    "no key": 401,
    "a key no row has": 401,
    "a plan that allows no keys": 403,
    "a body of the wrong form": 400,
    "a model nobody offers": 404,
    "its pace": 429,
    "its number under way": 429,
    "none ready": 503,
    "a usage limit reached": 429,
    "a model that failed": 502,
    "a row that couldn't be written": 503,
}
"""Ways a request of either route ends, by its status: answered, refused before its
model is found, at its key's limits, before its credits are held and after."""


@pytest.mark.parametrize("case", ENDS)
@pytest.mark.parametrize("form", FORMS)
async def test_every_answer_names_its_request_in_its_forms_header_by_the_id_made_for_it(
    gateway: Gateway,
    lineup: Any,
    server_ids: Any,
    monkeypatch: pytest.MonkeyPatch,
    form: str,
    case: str,
) -> None:
    """One line of its form's header, none of the other's, the id the app made next as
    the request came in, before its key was looked at: also for a request refused
    before its model was found, and one refused for its pace. An error on the messages'
    paths says the same id in its body, as `request_id`; OpenAI's error has no member
    for it, and gains none."""
    path, body_of, header = FORMS[form]
    hold = asyncio.Event()
    script: list[Any] = [TextDelta("Fine."), DONE]
    body = body_of()
    headers: dict[str, str] | None = None
    more: dict[str, Any] = {}
    kind: dict[str, Any] = {}
    pace = None
    match case:
        case "a stream that began":
            body = body_of(stream=True)
        case "a stream of no piece":
            script = [DONE]
            body = body_of(stream=True)
        case "no key":
            headers = {}
        case "a key no row has":
            headers = bearer(never_made())
        case "a body of the wrong form":
            body = body_of(messages=[])
        case "a model nobody offers":
            body = body_of(model="zeppelin")
        case "its pace":
            pace = 1
        case "its number under way":
            script = [hold, TextDelta("Fine."), DONE]
            more = {"key_answers_at_once": 1}
        case "none ready":
            kind = {"state": "unreachable"}
        case "a usage limit reached":
            more = {"session_credits": 10, "week_credits": 100}
        case "a model that failed":
            script = [ProviderError("broken")]
        case "a row that couldn't be written":
            monkeypatch.setattr(UsageLimits, "record", cannot_write)
    model = lineup.add("standard", *script, **kind)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, pace, **more))
    if case == "a plan that allows no keys":
        await opened.put_on(None)  # the accounts' plan, `member`
    if case == "its pace":
        assert (await posted(opened, path, body_of())).status_code == 200
    before = None
    if case == "its number under way":
        before = asyncio.create_task(posted(opened, path, body_of()))
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    request_id = coming(server_ids)

    try:
        response = await posted(opened, path, body, headers)
    finally:
        hold.set()
    if before is not None:
        assert (await asyncio.wait_for(before, PATIENCE_S)).status_code == 200

    assert response.status_code == ENDS[case], response.text
    assert named(response) == said_in(header, request_id)
    if response.status_code < 400:
        return
    assert response.headers["content-type"] == JSON
    if header == ANTHROPICS:
        assert set(response.json()) == {"type", "error", "request_id"}
        assert response.json()["request_id"] == str(request_id)
    else:
        assert set(response.json()) == {"error"}
        assert set(response.json()["error"]) == {"message", "type", "param", "code"}


async def test_the_gateways_other_routes_name_their_request_too(
    gateway: Gateway, lineup: Any, server_ids: Any
) -> None:
    """The list of models, a model, and the count of a request's tokens, each in its
    form's header, by the id the app made next: they take nothing of a key's limits, and
    are named all the same."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())
    with_the_key = bearer(opened.key.text)
    asking = [
        ("GET", "/v1/models", None, OPENAIS),
        ("GET", "/v1/models/standard", None, OPENAIS),
        ("POST", COUNT, message(), ANTHROPICS),
    ]

    for method, path, body, header in asking:
        request_id = coming(server_ids)
        response = await opened.program.request(method, path, json=body, headers=with_the_key)

        assert response.status_code == 200, path
        assert named(response) == said_in(header, request_id), path


@pytest.mark.parametrize(
    ("method", "path", "status", "header"),
    [
        ("GET", "/v1/nowhere", 404, OPENAIS),
        ("GET", "/v1/messages/nowhere", 404, ANTHROPICS),
        ("POST", "/v1/models", 405, OPENAIS),
        ("GET", COUNT, 405, ANTHROPICS),
        ("GET", MESSAGES, 405, ANTHROPICS),
        # By the path's text, as an error's form goes (`problems.on_the_messages`).
        ("POST", "/v1/messagesx", 404, OPENAIS),
        ("POST", "/v1/Messages/count_tokens", 404, OPENAIS),
        ("POST", "/v1//messages", 404, OPENAIS),
        # A path with a tab in it, which the server hands the app as it is and the
        # request's URL leaves out: both go by the URL's reading (`problems.path_of`). By
        # the other reading for the header alone, the first would say OpenAI's name
        # beside Anthropic's error, and the second would have no id for its body.
        ("POST", "/v1/messages%09", 404, ANTHROPICS),
        ("GET", "/v1%09/messages", 404, ANTHROPICS),
    ],
)
async def test_the_frameworks_own_answers_name_their_request_by_the_errors_rule(
    client: httpx.AsyncClient,
    server_ids: Any,
    method: str,
    path: str,
    status: int,
    header: str,
) -> None:
    """A path no route has, and a method a route doesn't take, answered before any key
    is looked at: named all the same, in the header of the form its error is in, which
    goes by the path, as the path is read for both."""
    request_id = coming(server_ids)

    response = await client.request(method, path)

    assert response.status_code == status
    assert named(response) == said_in(header, request_id)
    if header == ANTHROPICS:
        assert response.json()["type"] == "error"
        assert response.json()["request_id"] == str(request_id)
    else:
        assert set(response.json()) == {"error"}


@pytest.mark.parametrize("path", ["/v1", "/v10/models", "/api/nowhere", "/messages"])
async def test_a_request_beside_the_gateway_is_named_by_no_id(
    client: httpx.AsyncClient, server_ids: Any, path: str
) -> None:
    """A path that isn't the gateway's, though it starts as one does: a problem document,
    with neither header, and no id made."""
    response = await client.get(path)

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert named(response) == NOT_NAMED
    assert server_ids.made == []


async def test_nothing_under_api_is_named_get_api_key_with_a_key_among_it(
    gateway: Gateway, lineup: Any, server_ids: Any
) -> None:
    """The account's and the key's own reads, a 404 and a 405 under `/api/`: none says
    either header, and no id is made for any of them. `GET /api/key` takes a key, as the
    gateway's routes do, and is no route of the gateway's."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())
    made = list(server_ids.made)
    with_the_key = bearer(opened.key.text)

    answers = [
        await opened.program.get("/api/key", headers=with_the_key),
        await opened.browser.get("/api/usage"),
        await opened.browser.get("/api/models"),
        await opened.program.get("/api/healthz"),
        await opened.program.get("/api/nowhere", headers=with_the_key),
        await opened.program.post("/api/healthz"),
    ]

    assert [response.status_code for response in answers] == [200, 200, 200, 200, 404, 405]
    for response in answers:
        assert named(response) == NOT_NAMED, response.url
    assert server_ids.made == made


# --- The gateway's own id -------------------------------------------------------------


@pytest.mark.parametrize("streamed", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize("form", FORMS)
async def test_the_id_an_answer_says_is_the_gateways_own_id_of_its_request(
    gateway: Gateway,
    lineup: Any,
    server_ids: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
    form: str,
    streamed: bool,
) -> None:
    """One id for a request, made once: the one its header says is the one its answer's
    `id` ends with, after `chatcmpl-` or `msg_`, its row of the ledger is under, and the
    log's line that names its key says."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())
    path, body_of, header = FORMS[form]
    request_id = coming(server_ids)

    with caplog.at_level(logging.INFO, logger="actio"):
        response = await posted(opened, path, body_of(stream=True) if streamed else body_of())

    assert response.status_code == 200, response.text
    assert named(response) == said_in(header, request_id)
    if streamed:
        assert response.headers["content-type"] == STREAM
        answered = first_event(response)
        said = answered["id"] if header == OPENAIS else answered["message"]["id"]
    else:
        said = response.json()["id"]
    assert said == f"{'chatcmpl-' if header == OPENAIS else 'msg_'}{request_id}"
    [entry] = (await db.scalars(select(UsageEntry))).all()
    await db.commit()
    assert entry.reservation_id == request_id
    asked_with = [
        message
        for message in caplog.messages
        if message.startswith("request ") and ": asked with the API key " in message
    ]
    assert asked_with == [
        f"request {request_id}: asked with the API key {opened.key.id}, of account"
        f" {entry.user_id}, for model standard"
    ]


@pytest.mark.parametrize("form", FORMS)
async def test_a_request_under_way_holds_its_keys_place_by_the_id_its_answer_says(
    gateway: Gateway,
    lineup: Any,
    server_ids: Any,
    settings: Settings,
    valkey: Valkey,  # noqa: F811 - the fixture imported above
    form: str,
) -> None:
    """Held at its model while Valkey is read: the one member of its key's set, named by
    the limit and a hash of the key's id, is the request's id, which its answer says once
    it is over."""
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(
        catalog, plans=gateway.plans(catalog, None, key_answers_at_once=2)
    )
    path, body_of, header = FORMS[form]

    hashed = hashlib.sha256(opened.key.id.encode()).hexdigest()[:32]
    places = f"{settings.valkey_prefix}:ao:{LIMIT}:{hashed}"

    asking = asyncio.create_task(posted(opened, path, body_of()))
    try:
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        held = sorted(member.decode() for member in await valkey.zrange(places, 0, -1))
    finally:
        hold.set()
    response = await asyncio.wait_for(asking, PATIENCE_S)

    assert response.status_code == 200, response.text
    assert held == named(response)[header] == [str(server_ids.made[-1])]


async def test_each_request_has_its_own_and_never_one_it_sent(
    gateway: Gateway, lineup: Any, server_ids: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """Two requests of each form, two ids, each the app's next. A request that sends a
    `request-id` and an `x-request-id` of its own is named by the server's all the same:
    what it sent is said back in no header and no body, and written in no line of the
    log."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())
    own = {ANTHROPICS: str(uuid.uuid4()), OPENAIS: str(uuid.uuid4())}
    sending = bearer(opened.key.text) | own
    answers: list[tuple[httpx.Response, uuid.UUID, str]] = []

    with caplog.at_level(logging.DEBUG):
        for path, body_of, header in [*FORMS.values(), *FORMS.values()]:
            request_id = coming(server_ids)
            response = await posted(opened, path, body_of(), sending)
            answers.append((response, request_id, header))

    for response, request_id, header in answers:
        assert response.status_code == 200, response.text
        assert named(response) == said_in(header, request_id)
        for sent in own.values():
            assert sent not in response.text
            assert [value for value in response.headers.values() if sent in value] == []
    assert len({request_id for _, request_id, _ in answers}) == 4
    for sent in own.values():
        assert sent not in caplog.text


# --- What no middleware of the app's sees ---------------------------------------------


@pytest.mark.parametrize("form", FORMS)
async def test_the_499_names_its_request_as_any_answer_does(
    bare: Any,  # noqa: F811 - the fixture imported above
    gateway: Gateway,
    lineup: Any,
    server_ids: Any,
    form: str,
) -> None:
    """A program that hangs up before its answer is whole, read in process, as a server
    hands the app a request: the empty 499, which nobody reads, in its form's header,
    one line."""
    never = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half an answer"), never, TextDelta("."), DONE)
    catalog = lineup.catalog()
    served: Bare = await bare(catalog, gateway.plans(catalog, None))
    path, body_of, header = FORMS[form]
    sent: list[Any] = []
    hangs_up = asyncio.Event()
    read = False

    async def receive() -> Any:
        nonlocal read
        if not read:
            read = True
            return {"type": "http.request", "body": json.dumps(body_of()).encode()}
        await hangs_up.wait()
        return {"type": "http.disconnect"}

    async def send(sending: Any) -> None:
        sent.append(sending)

    request_id = coming(server_ids)
    scope = served.scope() | {"path": path, "raw_path": path.encode()}
    asking = asyncio.create_task(served.app(scope, receive, send))
    await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    hangs_up.set()
    await asyncio.wait_for(asking, PATIENCE_S)
    await asyncio.wait_for(model.closed.wait(), PATIENCE_S)

    [started] = [m for m in sent if m["type"] == "http.response.start"]
    assert started["status"] == 499
    assert bodies(sent) == ""
    lines = [(name, value) for name, value in started["headers"] if b"request-id" in name]
    assert lines == [(header.encode(), str(request_id).encode())]


class _MistakeError(Exception):
    """A mistake of the route's own: no `Problem`, and nothing catches it."""


@pytest.fixture
async def mistaken(server_ids: Any) -> AsyncIterator[httpx.AsyncClient]:
    """The app, with a route on each surface that raises a mistake nobody catches, its
    ids the test's, through a client that lets the mistake out as the response a
    program would get from a server. No route needs the database or Valkey, and nothing
    starts the app: nothing listens where its settings point."""
    settings = Settings(
        database_url=SecretStr("postgresql://actio:unused@127.0.0.1:1/actio"),
        valkey_url=SecretStr("valkey://127.0.0.1:1/0"),
    )
    app = create_app(settings)
    app.dependency_overrides[get_new_id] = lambda: server_ids

    async def a_mistake() -> None:
        raise _MistakeError

    for path in ("/api/mistake", "/v1/mistake", "/v1/messages/mistake"):
        app.add_api_route(path, a_mistake)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url=settings.public_url,
    ) as client:
        yield client


@pytest.mark.parametrize(
    ("path", "header"),
    [("/v1/mistake", OPENAIS), ("/v1/messages/mistake", ANTHROPICS), ("/api/mistake", None)],
    ids=["on the gateway", "on the messages' paths", "beside the gateway"],
)
async def test_the_500_of_a_mistake_nobody_caught_says_its_requests_id_itself(
    mistaken: httpx.AsyncClient, server_ids: Any, path: str, header: str | None
) -> None:
    """The framework's outermost middleware sends it, outside every middleware the app
    adds: its handler says the header, one line, by the id the request was named by as
    it came in, and Anthropic's error the same in its body; beside the gateway, neither,
    and no id was made."""
    request_id = coming(server_ids)

    response = await mistaken.get(path)

    assert response.status_code == 500
    if header is None:
        assert named(response) == NOT_NAMED
        assert server_ids.made == []
        return
    assert named(response) == said_in(header, request_id)
    if header == ANTHROPICS:
        assert response.json()["request_id"] == str(request_id)
    else:
        assert set(response.json()) == {"error"}


# --- The middleware alone -------------------------------------------------------------


class _App:
    """What the middleware asks of the app it is in front of: the overrides of its
    dependencies, the maker of ids among them."""

    def __init__(self, ids: list[uuid.UUID]) -> None:
        self.dependency_overrides = {get_new_id: lambda: lambda: ids.pop(0)}


async def test_header_lines_that_can_be_read_only_once_are_all_handed_on_with_the_id() -> None:
    """ASGI lets a response's headers be any iterable: one read to add the line, and then
    again to hand them on, would be empty the second time."""
    request_id = uuid.uuid4()
    lines = [(b"content-type", b"application/json"), (b"x-said", b"so")]
    reached: list[Message] = []

    async def app(_scope: Scope, _receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": iter(lines)})
        await send({"type": "http.response.body", "body": b"{}", "more_body": False})

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def server(message: Message) -> None:
        reached.append(message)

    scope: Scope = {
        "type": "http",
        "method": "GET",
        "path": "/v1/models",
        "headers": [],
        "app": _App([request_id]),
    }
    await NamedRequests(app)(scope, receive, server)

    [start, _] = reached
    assert list(start["headers"]) == [*lines, (b"x-request-id", str(request_id).encode())]
