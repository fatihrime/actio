"""What one API key has under way at the developer gateway, over HTTP (ADR 0040): how many
chat completions a key may have under way at once, as the plan of its account says
(`key_answers_at_once`). A request takes a place right after its key's pace, a lease in
Valkey by its id, in a set of the key's own; renews it with the hold on its credits; and
gives it back once it is recorded, after the renewing is over and before its answer
leaves, however it ends. One refused after the take gives it back before its refusal
leaves. What OpenAI's own SDK makes of the refusal is `test_gateway_sdk.py`'s, a program
that hangs up over a real connection `test_turns_live.py`'s, and the count itself
`test_at_once.py`'s.

The models are scripted (`lineup`). A request is kept under way by its model, held at an
event of its script, or each at its own (`OneByOne`). The app reads the time from the
test's `clock`, which only the test moves, forward: a key in Valkey expires in real
time. Every wait has a time limit. The few helpers here are this file's own, as
`test_gateway_pace_api.py` writes its own.

No key is written in this file: each is made when the test runs, through the routes,
or drawn as a key is, for one that no row has."""

import asyncio
import hashlib
import json
import logging
import secrets
import string
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import anyio
import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from valkey.asyncio import Valkey
from valkey.exceptions import ConnectionError as ValkeyConnectionError

from actio.api.dependencies import get_clock, get_new_id
from actio.app import create_app
from actio.catalog import Budget, Catalog
from actio.chat import relay
from actio.chat.answering import Asking, Halt
from actio.chat.relay import UnderWay
from actio.chat.running import TurnRunner
from actio.core.at_once import AtOnce, AtOnceUnavailableError, Place
from actio.core.budget import Budgets
from actio.core.ids import new_id
from actio.core.resources import open_resources
from actio.core.settings import Settings
from actio.identity import accounts
from actio.identity.passwords import Passwords
from actio.usage.limits import Account, UsageLimits
from actio.usage.models import UsageEntry
from actio.usage.plans import Plans
from actio_llm import (
    ChatRequest,
    Finish,
    FinishReason,
    ProviderError,
    StreamEvent,
    StreamInterruptedError,
    TextDelta,
    Usage,
    User,
)
from actio_quota.engine import ValkeyQuota

pytestmark = pytest.mark.anyio

JSON = "application/json"
STREAM = "text/event-stream; charset=utf-8"
COMPLETIONS = "/v1/chat/completions"
PATIENCE_S = 5.0
"""How long a test waits for the app to get somewhere. It takes milliseconds; this only
keeps a broken app from hanging the test run."""
DONE = Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=5))
"""An answer's last event, with its provider's count: 17 tokens in all."""
DENIZ = {"email": "deniz@example.com", "password": "a long password"}
ARDA = {"email": "arda@example.com", "password": "another long password"}
LIMIT = "completions-key"
"""The name a key's chat completions under way are counted under, and its pace too."""
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
WEATHER = {
    "type": "function",
    "function": {"name": "get_weather", "parameters": {"type": "object", "properties": {}}},
}
"""A tool a program offers its model."""


def developer(at_once: int | None, *, pace: int | None = None, **more: Any) -> dict[str, Any]:
    """The plan `dev`, as a plans file states it, beside the tests' two, `guest` and
    `member`, which allow no keys: two keys at once, each with `at_once` chat completions
    under way at most, or no such limit for `None`, a pace of `pace` a minute if given,
    and `more`."""
    plan: dict[str, Any] = {"title": "Developer", "api_keys": 2} | more
    if at_once is not None:
        plan["key_answers_at_once"] = at_once
    if pace is not None:
        plan["key_requests_a_minute"] = pace
    return plan


def asked(text: str = "Name a bike part.", *, model: str = "standard", **more: Any) -> Any:
    """A request for a chat completion of one question, with `more` members."""
    return {"model": model, "messages": [{"role": "user", "content": text}], **more}


def streamed(**more: Any) -> Any:
    return asked(stream=True, **more)


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def never_made() -> str:
    """A text of a key's form that no key has: drawn now, as a key is."""
    drawn = string.ascii_letters + string.digits

    def run(length: int) -> str:
        return "".join(secrets.choice(drawn) for _ in range(length))

    return f"act_{run(8)}_{run(43)}"


def openais(message: str, *, kind: str, code: str | None, param: str | None = None) -> Any:
    """OpenAI's error, as a program reads it: always the four members."""
    return {"error": {"message": message, "type": kind, "param": param, "code": code}}


def too_many(title: str, at_most: int) -> Any:
    """The refusal of a request past what its key may have under way, as a program reads
    it."""
    wait = "Wait for it to finish." if at_most == 1 else "Wait for one to finish."
    return openais(
        f"This key asks for more chat completions at once than the plan of its account,"
        f' "{title}", allows: {at_most}. {wait}',
        kind="rate_limit_error",
        code="rate_limit_exceeded",
    )


ONE_AT_ONCE = too_many("Developer", 1)
"""The refusal of a key that may have one under way, while it has."""

ONCE_A_MINUTE = openais(
    'This key asks faster than the plan of its account, "Developer", allows: 1 chat'
    " completion a minute. Try again in 60 seconds.",
    kind="rate_limit_error",
    code="rate_limit_exceeded",
)
"""The refusal of a key with a pace of one a minute, right after its one request."""


@dataclass(frozen=True)
class Key:
    text: str
    id: str
    name: str


@dataclass(frozen=True)
class Opened:
    """An account on `dev`, logged in in `browser`, which has made `key`, and a program
    with no cookie, on the app `app`."""

    db: AsyncSession
    email: str
    password: str
    browser: httpx.AsyncClient
    app: FastAPI
    program: httpx.AsyncClient
    key: Key

    async def made(self, name: str) -> Key:
        """One more key of the account's, made in its browser, with its password."""
        made = await self.browser.post("/api/keys", json={"name": name, "password": self.password})
        assert made.status_code == 201, made.text
        return Key(made.json()["key"], made.json()["id"], name)

    def asking(self, body: Any = None, *, key: Key | None = None) -> asyncio.Task[httpx.Response]:
        """Ask for a chat completion with `key`, or the account's first, and go on
        without waiting."""
        sent = asked() if body is None else body
        return asyncio.create_task(
            self.program.post(COMPLETIONS, json=sent, headers=bearer((key or self.key).text))
        )

    async def ask(self, body: Any = None, *, key: Key | None = None) -> httpx.Response:
        """Ask for a chat completion, and wait for the answer."""
        return await asyncio.wait_for(self.asking(body, key=key), PATIENCE_S)

    async def put_on(self, plan: str | None) -> None:
        """Put the account on `plan` of its own, as `actio plan` does, or with `None`
        take its own plan away."""
        await accounts.put_on_plan(self.db, email=self.email, plan=plan)
        await self.db.commit()

    async def session(self) -> tuple[int, int]:
        """What the account has used of its session, and has held, as `GET /api/usage`
        says it to its browser."""
        response = await self.browser.get("/api/usage")
        assert response.status_code == 200, response.text
        [window] = [w for w in response.json()["windows"] if w["name"] == "session"]
        return window["used"], window["reserved"]

    def scope(self) -> dict[str, Any]:
        """A chat completion's request, as uvicorn hands one on to `app`: ASGI 2.3, so
        that a streamed response listens for its program's hang-up itself."""
        return {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": COMPLETIONS,
            "raw_path": COMPLETIONS.encode(),
            "query_string": b"",
            "root_path": "",
            "headers": [
                (b"host", b"localhost:8080"),
                (b"content-type", b"application/json"),
                (b"authorization", f"Bearer {self.key.text}".encode()),
            ],
            "server": ("localhost", 8080),
            "client": ("127.0.0.1", 50_000),
        }


class Gateway:
    """Apps on this test's database, its clock, its ids and its plans, each started until
    the test is over: an account signs up in a browser and makes a key there, and a
    program carries it, with no cookie."""

    def __init__(
        self,
        stack: AsyncExitStack,
        settings: Settings,
        plans_with: Any,
        db: AsyncSession,
        clock: Any,
        server_ids: Any,
        passwords: Passwords,
    ) -> None:
        self.stack = stack
        self.settings = settings
        self.plans_with = plans_with
        self.db = db
        self.clock = clock
        self.server_ids = server_ids
        self.passwords = passwords

    def plans(
        self,
        catalog: Catalog,
        at_once: int | None,
        *,
        beside: dict[str, Any] | None = None,
        **more: Any,
    ) -> Plans:
        """Plans that price the models of `catalog`, a credit a token, with `dev` at
        `at_once` and its `more`, and the plans `beside` it, as a plans file states
        them."""
        plans: Plans = self.plans_with(
            plans={"dev": developer(at_once, **more)} | (beside or {}),
            models=[offered.name for offered in catalog],
        )
        return plans

    async def app(
        self, settings: Settings, catalog: Catalog, plans: Plans
    ) -> tuple[FastAPI, httpx.AsyncClient]:
        """An app started on `settings`, and a client wired straight to it."""
        app = create_app(settings, passwords=self.passwords, catalog=catalog, plans=plans)
        app.dependency_overrides[get_clock] = lambda: lambda: self.clock.now
        app.dependency_overrides[get_new_id] = lambda: self.server_ids
        await self.stack.enter_async_context(app.router.lifespan_context(app))
        client = await self.stack.enter_async_context(
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 50_000)),
                base_url=settings.public_url,
            )
        )
        return app, client

    async def opened(
        self,
        catalog: Catalog,
        *,
        at_once: int | None = None,
        plans: Plans | None = None,
        account: dict[str, str] = DENIZ,
        program_settings: Settings | None = None,
    ) -> Opened:
        """`account`, signed up, on `dev`, at `at_once` unless `plans` are given, with a
        key it made, `Script`; and a program, whose app runs with `program_settings` if
        given."""
        plans = plans or self.plans(catalog, at_once)
        _, browser = await self.app(self.settings, catalog, plans)
        signed_up = await browser.post("/api/account", json=account)
        assert signed_up.status_code == 201, signed_up.text
        await accounts.put_on_plan(self.db, email=account["email"], plan="dev")
        await self.db.commit()
        made = await browser.post(
            "/api/keys", json={"name": "Script", "password": account["password"]}
        )
        assert made.status_code == 201, made.text
        app, program = await self.app(program_settings or self.settings, catalog, plans)
        key = Key(made.json()["key"], made.json()["id"], "Script")
        return Opened(self.db, account["email"], account["password"], browser, app, program, key)


@pytest.fixture
async def gateway(
    settings: Settings,
    migrated: str,
    plans_with: Any,
    db: AsyncSession,
    clock: Any,
    server_ids: Any,
    passwords: Passwords,
) -> AsyncIterator[Gateway]:
    assert migrated == settings.database_url.get_secret_value()
    async with AsyncExitStack() as stack:
        yield Gateway(stack, settings, plans_with, db, clock, server_ids, passwords)


@pytest.fixture
async def valkey(settings: Settings) -> AsyncIterator[Valkey]:
    """The Valkey the apps under test count in."""
    async with Valkey.from_url(settings.valkey_url.get_secret_value()) as client:
        yield client


def set_of(settings: Settings, key: Key) -> str:
    """The name of the set Valkey keeps a key's chat completions under way in: the limit's
    name and a hash of the key's id, under the app's prefix."""
    hashed = hashlib.sha256(key.id.encode()).hexdigest()[:32]
    return f"{settings.valkey_prefix}:ao:{LIMIT}:{hashed}"


async def under_way(valkey: Valkey, settings: Settings, key: Key) -> list[str]:
    """The ids of the requests that hold a place among `key`'s chat completions under way,
    as Valkey holds them."""
    found = await valkey.zrange(set_of(settings, key), 0, -1)
    return sorted(member.decode() for member in found)


async def rows(db: AsyncSession) -> int:
    counted = await db.scalar(select(func.count()).select_from(UsageEntry)) or 0
    await db.commit()
    return counted


def runners_tasks() -> list[str]:
    """The tasks of this process that a request of the gateway's runs under."""
    kinds = ("request-", "hang-up-", "hold-")
    return sorted(
        task.get_name() for task in asyncio.all_tasks() if task.get_name().startswith(kinds)
    )


async def until(condition: Callable[[], bool]) -> None:
    """Wait until `condition` holds: the app gets there in a moment."""
    async with asyncio.timeout(PATIENCE_S):
        while True:
            if condition():
                return
            await asyncio.sleep(0.005)


async def held(model: Any) -> None:
    """Wait until the model has yielded everything before its hold, and waits there."""
    await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)


async def ended(*asking: asyncio.Task[httpx.Response]) -> list[httpx.Response]:
    return await asyncio.wait_for(asyncio.gather(*asking), PATIENCE_S)


def takes_noted(monkeypatch: pytest.MonkeyPatch) -> list[Place]:
    """Every place the app's count is asked to take from now on, in order."""
    noted: list[Place] = []
    take = AtOnce.take

    async def noting(at_once: AtOnce, place: Place, **kwargs: Any) -> bool:
        noted.append(place)
        return await take(at_once, place, **kwargs)

    monkeypatch.setattr(AtOnce, "take", noting)
    return noted


def renewals_noted(monkeypatch: pytest.MonkeyPatch) -> list[datetime]:
    """The moment of every renewal of a place from now on, once Valkey has taken it. A
    request's renewal is every 10 ms from now on, by the test's `clock`."""
    monkeypatch.setattr(relay, "RENEWED_EVERY", timedelta(milliseconds=10))
    noted: list[datetime] = []
    keep = AtOnce.keep

    async def noting(at_once: AtOnce, place: Place, *, now: datetime, **kwargs: Any) -> None:
        await keep(at_once, place, now=now, **kwargs)
        noted.append(now)

    monkeypatch.setattr(AtOnce, "keep", noting)
    return noted


def receiving(body: Any, then: Callable[[], Awaitable[Any]]) -> Callable[[], Awaitable[Any]]:
    """A program's `receive`, as a web server hands it on: the body, and after it what
    `then` says once it has waited."""
    read = False

    async def receive() -> Any:
        nonlocal read
        if not read:
            read = True
            return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}
        return await then()

    return receive


def bodies(sent: list[Any]) -> str:
    """What a response sent of its body, so far."""
    return b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body").decode()


class OneByOne:
    """A model each of whose answers waits for the test to let it go, each on its own:
    "Fine.", and its provider's count."""

    def __init__(self) -> None:
        self.requests: list[ChatRequest] = []
        self.answers: list[asyncio.Event] = []
        """One for each request, in the order asked: set it to let that one answer."""

    async def stream(self, request: ChatRequest) -> AsyncGenerator[StreamEvent]:
        go = asyncio.Event()
        self.requests.append(request)
        self.answers.append(go)
        await go.wait()
        yield TextDelta("Fine.")
        yield DONE

    def let_go(self) -> None:
        """Let every request asked so far answer."""
        for go in self.answers:
            go.set()


# --- The number -----------------------------------------------------------------------


@pytest.mark.parametrize("at_most", [1, 3])
async def test_a_key_with_its_number_under_way_is_refused_the_next_and_told_to_wait(
    gateway: Gateway, lineup: Any, at_most: int
) -> None:
    """In OpenAI's form, the status's own `code`, no `param`, and neither `Retry-After`
    nor anything that says not to try again: nobody knows when an answer ends, and an
    SDK tries again after its own pause."""
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=at_most)

    asking = [opened.asking() for _ in range(at_most)]
    try:
        await until(lambda: len(model.requests) == at_most)
        refused = await opened.ask()
    finally:
        hold.set()
    answered = await ended(*asking)

    assert refused.status_code == 429
    assert refused.headers["content-type"] == JSON
    assert "retry-after" not in refused.headers
    assert "x-should-retry" not in refused.headers
    assert refused.json() == too_many("Developer", at_most)
    assert [response.status_code for response in answered] == [200] * at_most
    assert len(model.requests) == at_most


async def test_one_that_ends_lets_one_more_in(gateway: Gateway, lineup: Any) -> None:
    model = OneByOne()
    lineup.offer("standard", model)
    opened = await gateway.opened(lineup.catalog(), at_once=2)

    asking = [opened.asking(), opened.asking()]
    try:
        await until(lambda: len(model.requests) == 2)
        refused = await opened.ask()
        model.answers[0].set()  # the first to reach the model, of the two
        await until(lambda: sum(task.done() for task in asking) == 1)
        asking.append(opened.asking())
        await until(lambda: len(model.requests) == 3)
        refused_again = await opened.ask()
    finally:
        model.let_go()
    answered = await ended(*asking)

    assert (refused.json(), refused_again.json()) == (too_many("Developer", 2),) * 2
    assert [response.status_code for response in answered] == [200] * 3


# --- When a place is given back -------------------------------------------------------


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_one_at_once_the_next_request_is_answered_the_moment_the_last_one_is(
    gateway: Gateway, lineup: Any, monkeypatch: pytest.MonkeyPatch, stream: bool
) -> None:
    """Twenty, one after the other, each of which took a place: each place is back by the
    time its answer, or its stream's `[DONE]`, is in."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=1)
    takes = takes_noted(monkeypatch)

    responses = [await opened.ask(streamed() if stream else asked()) for _ in range(20)]

    assert [place.subject for place in takes] == [opened.key.id] * 20
    assert [response.status_code for response in responses] == [200] * 20
    if stream:
        assert all(response.text.endswith("data: [DONE]\n\n") for response in responses)


async def test_a_whole_answer_isnt_sent_before_its_place_is_back(
    gateway: Gateway,
    lineup: Any,
    settings: Settings,
    valkey: Valkey,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The give-back held: the request is recorded by then, and its response waits for
    it."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=1)
    giving, go = asyncio.Event(), asyncio.Event()
    give_back = AtOnce.give_back

    async def held_back(at_once: AtOnce, place: Place) -> None:
        giving.set()
        await go.wait()
        await give_back(at_once, place)

    monkeypatch.setattr(AtOnce, "give_back", held_back)

    asking = opened.asking()
    try:
        await asyncio.wait_for(giving.wait(), PATIENCE_S)
        meanwhile = (
            asking.done(),
            await rows(db),
            len(await under_way(valkey, settings, opened.key)),
        )
    finally:
        go.set()
    [response] = await ended(asking)

    assert meanwhile == (False, 1, 1)
    assert response.status_code == 200, response.text
    assert await under_way(valkey, settings, opened.key) == []


async def test_a_streams_last_chunk_isnt_sent_before_its_place_is_back(
    gateway: Gateway, lineup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The give-back held: the stream has sent its pieces, and neither its last chunk nor
    `[DONE]`, until the place is back."""
    lineup.add("standard", TextDelta("A chain, "), TextDelta("a crank."), DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=1)
    giving, go = asyncio.Event(), asyncio.Event()
    give_back = AtOnce.give_back

    async def held_back(at_once: AtOnce, place: Place) -> None:
        giving.set()
        await go.wait()
        await give_back(at_once, place)

    monkeypatch.setattr(AtOnce, "give_back", held_back)
    sent: list[Any] = []

    async def send(message: Any) -> None:
        sent.append(message)

    asking = asyncio.create_task(
        opened.app(opened.scope(), receiving(streamed(), asyncio.Event().wait), send)
    )
    try:
        await asyncio.wait_for(giving.wait(), PATIENCE_S)
        await until(lambda: "a crank." in bodies(sent))
        meanwhile = bodies(sent)
    finally:
        go.set()
    await asyncio.wait_for(asking, PATIENCE_S)

    assert '"finish_reason":"stop"' not in meanwhile
    assert "[DONE]" not in meanwhile
    assert '"finish_reason":"stop"' in bodies(sent)
    assert bodies(sent).endswith("data: [DONE]\n\n")


ENDINGS = [
    "completed",
    "completed, streamed",
    "its model failed",
    "its model failed after a piece, streamed",
    "a call required and not made",
    "a row that couldn't be written",
    "a mistake of Actio's own",
]


@pytest.mark.parametrize("ending", ENDINGS)
async def test_every_way_a_request_ends_gives_its_place_back(
    gateway: Gateway,
    lineup: Any,
    once: Any,
    settings: Settings,
    valkey: Valkey,
    monkeypatch: pytest.MonkeyPatch,
    ending: str,
) -> None:
    """One at once: each ends as it ends without the number, with no place left in
    Valkey, and the key's next request is answered."""
    body = asked()
    script: list[Any] = [TextDelta("Fine."), DONE]
    match ending:
        case "completed":
            status = 200
        case "completed, streamed":
            body, status = streamed(), 200
        case "its model failed":
            script, status = [once(ProviderError("broken")), *script], 502
        case "its model failed after a piece, streamed":
            body, status = streamed(), 200
            script = [TextDelta("Half "), once(StreamInterruptedError("cut")), *script]
        case "a call required and not made":
            body, status = asked(tools=[WEATHER], tool_choice="required"), 502
        case "a row that couldn't be written":
            status = 503
            record = UsageLimits.record
            failed = False

            def once_unwritable(limits: UsageLimits, *args: Any, **kwargs: Any) -> int:
                nonlocal failed
                if failed:
                    return record(limits, *args, **kwargs)
                failed = True
                raise OperationalError("INSERT INTO usage_ledger", None, OSError("lost"))

            monkeypatch.setattr(UsageLimits, "record", once_unwritable)
        case _:
            script, status = [once(RuntimeError("something of Actio's own")), *script], 500
    lineup.add("standard", *script)
    opened = await gateway.opened(lineup.catalog(), at_once=1)
    takes = takes_noted(monkeypatch)

    if status == 500:
        with pytest.raises(RuntimeError, match="something of Actio's own"):
            await opened.ask(body)
    else:
        response = await opened.ask(body)
        assert response.status_code == status, response.text
        if ending.endswith("streamed"):
            assert response.headers["content-type"] == STREAM
            assert response.text.endswith("data: [DONE]\n\n") is (ending.startswith("completed"))

    # It had one: a request that never took a place would leave none either.
    assert [place.subject for place in takes] == [opened.key.id]
    assert await under_way(valkey, settings, opened.key) == []
    assert await valkey.exists(set_of(settings, opened.key)) == 0
    after = await opened.ask()
    assert after.status_code == 200, after.text


async def test_a_mistake_raised_while_the_relay_makes_an_ending_gives_the_place_back_too(
    gateway: Gateway,
    lineup: Any,
    once: Any,
    settings: Settings,
    valkey: Valkey,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One at once. The model fails, and what the relay asks for the code to answer it
    with raises, from inside the branch that makes the failure's ending: so there is no
    ending, and no record, and the mistake leaves the relay as it came. The place is back
    all the same, and the key's next request is answered, where it would wait for the
    lease to run out, a minute, refused for it. And nothing stays held of the account's
    credits, where the hold would run out as late."""
    lineup.add("standard", once(ProviderError("broken")), TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    # With a usage limit, so that the account's usage says what is held of it.
    plans = gateway.plans(catalog, 1, session_credits=100_000, week_credits=1_000_000)
    opened = await gateway.opened(catalog, plans=plans)
    takes = takes_noted(monkeypatch)

    def broken(_error: Exception) -> str:
        raise RuntimeError("something of Actio's own")

    monkeypatch.setattr(relay, "code_for", broken)

    with pytest.raises(RuntimeError, match="something of Actio's own"):
        await opened.ask()

    assert [place.subject for place in takes] == [opened.key.id]
    assert await under_way(valkey, settings, opened.key) == []
    assert await opened.session() == (0, 0)  # nothing used, and nothing held
    after = await opened.ask()
    assert after.status_code == 200, after.text


@pytest.mark.parametrize(
    "when", ["whole", "streamed, before its first piece", "streamed, after its first piece"]
)
async def test_a_program_that_hangs_up_gives_its_place_back(
    gateway: Gateway, lineup: Any, settings: Settings, valkey: Valkey, when: str
) -> None:
    """Gone before the first piece, which the route answers, or after it, in the middle of
    the stream, which the response hears itself: either stops the model, and the place,
    held until then, is back once the app is done with the request, and the key's next
    request is answered."""
    hold = asyncio.Event()
    begun = when.endswith("after its first piece")
    words = [TextDelta("Half "), hold, TextDelta("and the rest.")] if begun else [hold]
    model = lineup.add("standard", *words, DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=1)
    sent: list[Any] = []
    held_then: list[list[str]] = []

    async def send(message: Any) -> None:
        sent.append(message)

    async def hangs_up() -> Any:
        await model.waiting.wait()
        if begun:
            await until(lambda: "Half " in bodies(sent))
        held_then.append(await under_way(valkey, settings, opened.key))
        return {"type": "http.disconnect"}

    body = asked() if when == "whole" else streamed()
    await asyncio.wait_for(opened.app(opened.scope(), receiving(body, hangs_up), send), PATIENCE_S)

    assert sent[0]["status"] == (200 if begun else 499)
    assert "and the rest." not in bodies(sent)
    assert [len(held) for held in held_then] == [1]
    assert await under_way(valkey, settings, opened.key) == []
    hold.set()
    after = await opened.ask()
    assert after.status_code == 200, after.text


# --- A message, streamed --------------------------------------------------------------
#
# Asked by the body a chat completion is, and streamed by its stream, in Anthropic's form
# (ADR 0045): its own route's wiring is held here too.

MESSAGES = "/v1/messages"


def a_message_scope(opened: Opened) -> dict[str, Any]:
    """A message's request, as uvicorn hands one on: as `Opened.scope`, at its path."""
    return opened.scope() | {"path": MESSAGES, "raw_path": MESSAGES.encode()}


async def test_a_streamed_messages_end_isnt_said_before_it_is_recorded_and_its_place_back(
    gateway: Gateway,
    lineup: Any,
    settings: Settings,
    valkey: Valkey,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The give-back held: the request is recorded by then, and the stream has sent its
    pieces, and neither its block's stop, nor `message_delta` or `message_stop`, until
    the place is back."""
    lineup.add("standard", TextDelta("A chain, "), TextDelta("a crank."), DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=1)
    giving, go = asyncio.Event(), asyncio.Event()
    give_back = AtOnce.give_back

    async def held_back(at_once: AtOnce, place: Place) -> None:
        giving.set()
        await go.wait()
        await give_back(at_once, place)

    monkeypatch.setattr(AtOnce, "give_back", held_back)
    sent: list[Any] = []

    async def send(message: Any) -> None:
        sent.append(message)

    asking = asyncio.create_task(
        opened.app(a_message_scope(opened), receiving(streamed(), asyncio.Event().wait), send)
    )
    try:
        await asyncio.wait_for(giving.wait(), PATIENCE_S)
        await until(lambda: "a crank." in bodies(sent))
        meanwhile = (bodies(sent), await rows(db))
    finally:
        go.set()
    await asyncio.wait_for(asking, PATIENCE_S)

    assert meanwhile[1] == 1
    for unsaid in ("content_block_stop", "message_delta", "message_stop"):
        assert f"event: {unsaid}" not in meanwhile[0], unsaid
        assert f"event: {unsaid}" in bodies(sent), unsaid
    assert bodies(sent).endswith('event: message_stop\ndata: {"type":"message_stop"}\n\n')
    assert await under_way(valkey, settings, opened.key) == []


@pytest.mark.parametrize("begun", [False, True], ids=["before its first piece", "after it"])
async def test_a_program_that_hangs_up_on_a_streamed_message_gives_its_place_back(
    gateway: Gateway, lineup: Any, settings: Settings, valkey: Valkey, begun: bool
) -> None:
    """Gone before the first piece, which the message's route answers with the 499, or
    in the middle of the stream, which the response hears itself: either stops the model,
    and the place, held until then, is back once the app is done with the request, and
    the key's next request is answered."""
    hold = asyncio.Event()
    words = [TextDelta("Half "), hold, TextDelta("and the rest.")] if begun else [hold]
    model = lineup.add("standard", *words, DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=1)
    sent: list[Any] = []
    held_then: list[list[str]] = []

    async def send(message: Any) -> None:
        sent.append(message)

    async def hangs_up() -> Any:
        await model.waiting.wait()
        if begun:
            await until(lambda: "Half " in bodies(sent))
        held_then.append(await under_way(valkey, settings, opened.key))
        return {"type": "http.disconnect"}

    await asyncio.wait_for(
        opened.app(a_message_scope(opened), receiving(streamed(), hangs_up), send), PATIENCE_S
    )

    assert sent[0]["status"] == (200 if begun else 499)
    assert "and the rest." not in bodies(sent)
    assert model.closed.is_set()
    assert [len(held) for held in held_then] == [1]
    assert await under_way(valkey, settings, opened.key) == []
    hold.set()
    after = await opened.ask()
    assert after.status_code == 200, after.text


# --- A response, streamed -------------------------------------------------------------
#
# Asked by the body a chat completion is, and streamed by its stream, in the events of
# OpenAI's Responses API (ADR 0052): its own route's wiring is held here too.

RESPONSES = "/v1/responses"


async def test_a_streamed_responses_end_isnt_said_before_it_is_recorded_and_its_place_back(
    gateway: Gateway,
    lineup: Any,
    settings: Settings,
    valkey: Valkey,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The give-back held: the request is recorded by then, and the stream has sent its
    pieces, and neither its item's end, its text's and its part's, nor
    `response.completed`, until the place is back."""
    lineup.add("standard", TextDelta("A chain, "), TextDelta("a crank."), DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=1)
    giving, go = asyncio.Event(), asyncio.Event()
    give_back = AtOnce.give_back

    async def held_back(at_once: AtOnce, place: Place) -> None:
        giving.set()
        await go.wait()
        await give_back(at_once, place)

    monkeypatch.setattr(AtOnce, "give_back", held_back)
    sent: list[Any] = []

    async def send(message: Any) -> None:
        sent.append(message)

    scope = opened.scope() | {"path": RESPONSES, "raw_path": RESPONSES.encode()}
    body = {"model": "standard", "input": "Name a bike part.", "stream": True}
    asking = asyncio.create_task(opened.app(scope, receiving(body, asyncio.Event().wait), send))
    try:
        await asyncio.wait_for(giving.wait(), PATIENCE_S)
        await until(lambda: "a crank." in bodies(sent))
        meanwhile = (bodies(sent), await rows(db))
    finally:
        go.set()
    await asyncio.wait_for(asking, PATIENCE_S)

    assert meanwhile[1] == 1
    for unsaid in (
        "response.output_text.done",
        "response.content_part.done",
        "response.output_item.done",
        "response.completed",
    ):
        assert f"event: {unsaid}" not in meanwhile[0], unsaid
        assert f"event: {unsaid}" in bodies(sent), unsaid
    assert await under_way(valkey, settings, opened.key) == []


async def keyed(browser: httpx.AsyncClient, db: AsyncSession) -> Key:
    """Sign up in `browser`, put the account on `dev` and make a key there, then leave
    the browser without its cookie: the key."""
    assert (await browser.post("/api/account", json=DENIZ)).status_code == 201
    await accounts.put_on_plan(db, email=DENIZ["email"], plan="dev")
    await db.commit()
    made = await browser.post("/api/keys", json={"name": "Script", "password": DENIZ["password"]})
    assert made.status_code == 201, made.text
    browser.cookies.clear()
    return Key(made.json()["key"], made.json()["id"], "Script")


async def test_a_shutdown_gives_the_place_of_a_request_it_ends_back(
    open_app: Any,
    gateway: Gateway,
    lineup: Any,
    settings: Settings,
    valkey: Valkey,
    db: AsyncSession,
) -> None:
    """Answered 503, as after any shutdown; the next app has the key's next request
    answered."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half an "), hold, DONE)
    catalog = lineup.catalog()
    plans = gateway.plans(catalog, 1)
    async with (
        asyncio.timeout(PATIENCE_S),
        open_app(settings, catalog=catalog, plans=plans) as program,
    ):
        key = await keyed(program, db)
        asking = asyncio.create_task(
            program.post(COMPLETIONS, json=asked(), headers=bearer(key.text))
        )
        await held(model)
        before = await under_way(valkey, settings, key)
        # Leaving the block is the shutdown.
    [response] = await ended(asking)

    assert len(before) == 1
    assert response.status_code == 503
    assert await under_way(valkey, settings, key) == []
    hold.set()
    _, later = await gateway.app(settings, catalog, plans)
    after = await later.post(COMPLETIONS, json=asked(), headers=bearer(key.text))
    assert after.status_code == 200, after.text


@pytest.mark.parametrize("by", ["its task", "a scope around it"])
async def test_a_request_cancelled_from_outside_gives_its_place_back(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    settings: Settings,
    valkey: Valkey,
    db: AsyncSession,
    by: str,
) -> None:
    """Not by its `Halt`: as the runner cuts off a request that a shutdown couldn't end
    in time, or as a caller's time limit does, which cancels again at every wait that
    isn't shielded. The place is given back under the record's shield."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half an "), hold, DONE)
    catalog = lineup.catalog()
    plans = gateway.plans(catalog, 1)
    opened = await gateway.opened(catalog, plans=plans)
    me = uuid.UUID((await opened.browser.get("/api/me")).json()["id"])
    scope = anyio.CancelScope()
    async with open_resources(settings) as resources:
        usage = UsageLimits(resources.quota, plans)
        request_id = new_id()
        reserved = await usage.reserve(
            db,
            Account(me, is_guest=False, own_plan="dev"),
            request_id,
            key_id=uuid.UUID(opened.key.id),
            model="standard",
            prompt_tokens=10,
            max_output_tokens=512,
            hold_for=relay.HELD_FOR,
            now=clock.now,
        )
        await db.commit()
        place = Place(LIMIT, opened.key.id, str(request_id))
        assert await resources.at_once.take(
            place, at_most=1, held_for=relay.HELD_FOR, now=clock.now
        )
        offered = catalog.get("standard")
        asking = [Asking(offered, ChatRequest(model=offered.model, messages=[User("Hello.")]))]

        async def relayed() -> None:
            with scope:
                await relay.relay(
                    asking,
                    model="standard",
                    account=me,
                    request_id=request_id,
                    open_session=resources.database,
                    clock=lambda: clock.now,
                    usage=usage,
                    reserved=reserved,
                    budgets=resources.budgets,
                    tokens=10,
                    halt=Halt(),
                    under_way=UnderWay(resources.at_once, place),
                )

        task = asyncio.create_task(relayed())
        await held(model)
        before = await under_way(valkey, settings, opened.key)
        if by == "its task":
            task.cancel()
        else:
            scope.cancel()
        await asyncio.wait({task}, timeout=PATIENCE_S)

    assert before == [str(request_id)]
    assert task.done()
    assert task.cancelled() is (by == "its task")
    assert await under_way(valkey, settings, opened.key) == []
    hold.set()
    after = await opened.ask()
    assert after.status_code == 200, after.text


@pytest.mark.parametrize("by", ["its task", "a scope around it"])
async def test_a_request_cancelled_before_the_runner_has_it_gives_its_place_back(
    gateway: Gateway,
    lineup: Any,
    settings: Settings,
    valkey: Valkey,
    monkeypatch: pytest.MonkeyPatch,
    by: str,
) -> None:
    """The route's own task, cut off while it waits for its credits to be held, between
    the take and the runner: as a server that drops a request does, or a time limit
    around it, which cancels again at every wait that isn't shielded. The place is back,
    and the key's next request is answered. The give-back has a moment to wait before it
    reaches Valkey here, as for a connection: cut off there, it would never be sent."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=1)
    reached, never = asyncio.Event(), asyncio.Event()
    reserve = UsageLimits.reserve
    give_back = AtOnce.give_back

    async def waits(*_args: Any, **_kwargs: Any) -> Any:
        reached.set()
        await never.wait()

    async def after_a_moment(at_once: AtOnce, place: Place) -> None:
        await asyncio.sleep(0.01)
        await give_back(at_once, place)

    monkeypatch.setattr(UsageLimits, "reserve", waits)
    monkeypatch.setattr(AtOnce, "give_back", after_a_moment)
    scope = anyio.CancelScope()

    async def asks() -> None:
        with scope:
            await opened.program.post(COMPLETIONS, json=asked(), headers=bearer(opened.key.text))

    task = asyncio.create_task(asks())
    await asyncio.wait_for(reached.wait(), PATIENCE_S)
    before = await under_way(valkey, settings, opened.key)
    if by == "its task":
        task.cancel()
    else:
        scope.cancel()
    await asyncio.wait({task}, timeout=PATIENCE_S)
    monkeypatch.setattr(UsageLimits, "reserve", reserve)

    assert len(before) == 1
    assert task.done()
    assert task.cancelled() is (by == "its task")
    assert await under_way(valkey, settings, opened.key) == []
    after = await opened.ask()
    assert after.status_code == 200, after.text


REFUSALS = [
    "a model that isn't ready",
    "reasoning asked of a model that can't",
    "tools offered to a model that can't call them",
    "a refusal for now",
    "a usage limit reached",
    "usage that can't be counted",
    "a commit that fails",
    "a mistake before the runner has it",
]


@pytest.mark.parametrize("refusal", REFUSALS)
async def test_a_request_refused_after_its_place_was_taken_gives_it_back(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    settings: Settings,
    valkey: Valkey,
    monkeypatch: pytest.MonkeyPatch,
    refusal: str,
) -> None:
    """Each refused as it is without the number, its place taken and back before its
    refusal leaves: Valkey holds none of the key's."""
    body = asked()
    more: dict[str, Any] = {}
    raised: type[BaseException] | None = None
    match refusal:
        case "a model that isn't ready":
            lineup.add("standard", state="unreachable")
            status = 503
        case "reasoning asked of a model that can't":
            lineup.add("standard", TextDelta("Never."), DONE, thinking=False)
            body, status = asked(reasoning_effort="low"), 400
        case "tools offered to a model that can't call them":
            lineup.add("standard", TextDelta("Never."), DONE, tools=False)
            body, status = asked(tools=[WEATHER]), 400
        case "a refusal for now":
            lineup.add("standard", TextDelta("Never."), DONE, budget={"requests_a_minute": 10})
            status = 429
        case "a usage limit reached":
            lineup.add("standard", TextDelta("Never."), DONE)
            more, status = {"session_credits": 10, "week_credits": 100}, 429
        case "usage that can't be counted":
            lineup.add("standard", TextDelta("Never."), DONE)
            status = 503

            async def away(*_args: Any, **_kwargs: Any) -> None:
                raise ValkeyConnectionError("Connection refused")

            monkeypatch.setattr(ValkeyQuota, "reserve", away)
        case "a commit that fails":
            lineup.add("standard", TextDelta("Never."), DONE)
            status, raised = 0, OperationalError
            reserve = UsageLimits.reserve

            async def reserve_and_lose_the_database(
                limits: UsageLimits, session: AsyncSession, *args: Any, **kwargs: Any
            ) -> Any:
                reserved = await reserve(limits, session, *args, **kwargs)

                async def lost() -> None:
                    raise OperationalError("COMMIT", None, OSError("connection lost"))

                monkeypatch.setattr(session, "commit", lost)
                return reserved

            monkeypatch.setattr(UsageLimits, "reserve", reserve_and_lose_the_database)
        case _:
            lineup.add("standard", TextDelta("Never."), DONE)
            status, raised = 0, RuntimeError

            def broken(*_args: Any, **_kwargs: Any) -> None:
                raise RuntimeError("something of Actio's own")

            monkeypatch.setattr(TurnRunner, "start", broken)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, 1, **more))
    if refusal == "a refusal for now":
        budget = catalog.get("standard").budget
        assert isinstance(budget, Budget)
        budgets = Budgets(valkey, prefix=f"{settings.valkey_prefix}:b")
        await budgets.add(*((bucket, bucket.size) for bucket in budget.buckets), now=clock.now)
    takes = takes_noted(monkeypatch)

    if raised is not None:
        with pytest.raises(raised):
            await opened.ask(body)
    else:
        response = await opened.ask(body)
        assert response.status_code == status, response.text

    assert [place.subject for place in takes] == [opened.key.id]
    assert await valkey.exists(set_of(settings, opened.key)) == 0


# --- Leases, renewed and run out ------------------------------------------------------


async def test_the_renewing_is_over_before_the_place_is_given_back(
    gateway: Gateway,
    lineup: Any,
    settings: Settings,
    valkey: Valkey,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Renewed every 10 ms for several renewals, then answered: no renewal comes after
    the place was given back, which would hold a place nobody has. The give-back takes a
    few renewals' time here, after it has removed the place."""
    renewed = renewals_noted(monkeypatch)
    give_back = AtOnce.give_back

    async def slow(at_once: AtOnce, place: Place) -> None:
        await give_back(at_once, place)
        await asyncio.sleep(0.05)

    monkeypatch.setattr(AtOnce, "give_back", slow)
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half "), hold, TextDelta("and the rest."), DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=1)

    asking = opened.asking()
    try:
        await held(model)
        await until(lambda: len(renewed) >= 3)
    finally:
        hold.set()
    [response] = await ended(asking)
    right_after = await under_way(valkey, settings, opened.key)
    await asyncio.sleep(0.05)  # a few renewals' time

    assert response.status_code == 200, response.text
    assert right_after == []
    assert await under_way(valkey, settings, opened.key) == []


async def test_a_request_under_way_longer_than_a_lease_keeps_its_place(
    gateway: Gateway, lineup: Any, clock: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A minute and a half of the test's clock, in steps shorter than a lease: its place
    is renewed, and the next request is still refused."""
    renewed = renewals_noted(monkeypatch)
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("At last."), DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=1)

    asking = opened.asking()
    try:
        await held(model)
        for _ in range(2):
            clock.advance(seconds=45)
            await until(lambda: clock.now in renewed)
        refused = await opened.ask()
    finally:
        hold.set()
    [answered] = await ended(asking)

    assert refused.json() == ONE_AT_ONCE
    assert answered.status_code == 200, answered.text


async def test_a_lease_nobody_renews_is_free_once_it_has_run_out(
    gateway: Gateway, lineup: Any, clock: Any, settings: Settings, valkey: Valkey
) -> None:
    """Taken through the app's count, as a request of a process that died leaves it: the
    key's next request is refused a millisecond before the lease's end, and answered at
    it."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=1)
    at_once = AtOnce(valkey, prefix=f"{settings.valkey_prefix}:ao")
    dead = Place(LIMIT, opened.key.id, str(new_id()))
    assert await at_once.take(dead, at_most=1, held_for=relay.HELD_FOR, now=clock.now)

    clock.advance(milliseconds=relay.HELD_FOR // timedelta(milliseconds=1) - 1)
    before = await opened.ask()
    clock.advance(milliseconds=1)
    at_its_end = await opened.ask()

    assert before.json() == ONE_AT_ONCE
    assert at_its_end.status_code == 200, at_its_end.text


@pytest.mark.parametrize("renewed", [False, True], ids=["as taken", "as renewed"])
async def test_a_lease_lasts_a_leases_length_to_the_millisecond_from_when_it_was_last_written(
    gateway: Gateway, lineup: Any, clock: Any, monkeypatch: pytest.MonkeyPatch, renewed: bool
) -> None:
    """A request under way whose renewing stops, as its process's would: the key's next
    request is refused until `HELD_FOR` after the lease was last written, by the take or
    by the one renewal 45 s in, and gets in at that millisecond. So the lease the route
    takes and the one a renewal writes each last as long as the hold on the credits."""
    model = OneByOne()
    lineup.offer("standard", model)
    opened = await gateway.opened(lineup.catalog(), at_once=1)
    keep = AtOnce.keep
    moved: list[datetime] = []  # where the clock was moved to, once it was
    last: list[datetime] = []  # the one renewal there, after which none gets through

    async def until_the_first_there(
        at_once: AtOnce, place: Place, *, now: datetime, **kwargs: Any
    ) -> None:
        if last:
            return
        await keep(at_once, place, now=now, **kwargs)
        if moved and now == moved[0]:
            last.append(now)

    if renewed:
        monkeypatch.setattr(relay, "RENEWED_EVERY", timedelta(milliseconds=10))
        monkeypatch.setattr(AtOnce, "keep", until_the_first_there)

    asking = [opened.asking()]
    try:
        await until(lambda: len(model.requests) == 1)
        if renewed:
            clock.advance(seconds=45)
            moved.append(clock.now)
            await until(lambda: bool(last))
        clock.advance(milliseconds=relay.HELD_FOR // timedelta(milliseconds=1) - 1)
        before = await opened.ask()
        clock.advance(milliseconds=1)
        asking.append(opened.asking())
        await until(lambda: len(model.requests) == 2)
    finally:
        model.let_go()
    answered = await ended(*asking)

    assert before.json() == ONE_AT_ONCE
    assert [response.status_code for response in answered] == [200, 200]


async def test_a_valkey_that_lost_the_set_hears_of_a_request_again_at_its_next_renewal(
    gateway: Gateway,
    lineup: Any,
    server_ids: Any,
    settings: Settings,
    valkey: Valkey,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    renewed = renewals_noted(monkeypatch)
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=1)

    asking = opened.asking()
    try:
        await held(model)
        request_id = server_ids.made[-1]
        # How many keys it removed: asked in a second call, whether the set is gone, a
        # renewal could have come between the two, and put it back.
        lost = await valkey.delete(set_of(settings, opened.key))
        # Two more: the first may have been sent before the set was lost.
        renewals = len(renewed)
        await until(lambda: len(renewed) >= renewals + 2)
        refused = await opened.ask()
        found = await under_way(valkey, settings, opened.key)
    finally:
        hold.set()
    [answered] = await ended(asking)

    assert lost == 1
    assert refused.json() == ONE_AT_ONCE
    assert found == [str(request_id)]
    assert answered.status_code == 200, answered.text


# --- What a refusal leaves, and what it asks ------------------------------------------


async def test_a_refusal_for_what_is_under_way_leaves_nothing_behind_and_says_nothing(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    settings: Settings,
    valkey: Valkey,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """No model asked, nothing held of the credits, no row of the ledger, nothing taken
    of the model's budget, no task of a request's, and no line in the log: all as the
    request under way left them. It has used an id, as every request under `/v1/` does
    (ADR 0050), and taken a token of its key's pace, as every request past its model's
    name does: three a minute, and two taken, as Valkey holds the pace."""
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("Fine."), DONE, budget={"requests_a_minute": 10})
    catalog = lineup.catalog()
    # A session the usage can say: a plan without one has no window to read.
    plans = gateway.plans(catalog, 1, pace=3, session_credits=100_000, week_credits=1_000_000)
    opened = await gateway.opened(catalog, plans=plans)
    budget = catalog.get("standard").budget
    assert isinstance(budget, Budget)
    [bucket] = budget.buckets
    budgets = Budgets(valkey, prefix=f"{settings.valkey_prefix}:b")

    asking = opened.asking()
    try:
        await held(model)
        made, session, tasks = list(server_ids.made), await opened.session(), runners_tasks()
        with caplog.at_level(logging.DEBUG, logger="actio"):
            refused = await opened.ask()
        said = [r.getMessage() for r in caplog.records if r.name.startswith("actio")]
        after = (
            len(model.requests),
            await opened.session(),
            await rows(db),
            runners_tasks(),
            await budgets.look((bucket, bucket.size), now=clock.now),
        )
    finally:
        hold.set()
    [answered] = await ended(asking)

    assert refused.json() == ONE_AT_ONCE
    assert len(server_ids.made) == len(made) + 1
    assert server_ids.made[:-1] == made
    [wait] = after[4]
    # How long until the bucket is full again, in its requests: the first request's one.
    taken_of_the_budget = round(wait / timedelta(milliseconds=1) * bucket.size / bucket.period_ms)
    assert after[:4] == (1, session, 0, tasks)
    assert taken_of_the_budget == 1
    assert session[1] > 0
    assert said == []
    hashed = hashlib.sha256(opened.key.id.encode()).hexdigest()[:32]
    pace = await valkey.get(f"{settings.valkey_prefix}:rl:{LIMIT}:{hashed}")
    now_ms = (clock.now - EPOCH) // timedelta(milliseconds=1)
    assert pace == f"{now_ms + 40_000} {now_ms}".encode()
    assert answered.status_code == 200, answered.text


async def test_the_pace_is_asked_first_and_a_request_refused_for_it_asks_nothing_of_the_count(
    gateway: Gateway,
    lineup: Any,
    server_ids: Any,
    settings: Settings,
    valkey: Valkey,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One a minute and one at once: the second, while the first is under way, is
    refused in the pace's words, and nothing was asked of the count for it."""
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, 1, pace=1))
    takes = takes_noted(monkeypatch)

    asking = opened.asking()
    try:
        await held(model)
        first = server_ids.made[-1]
        refused = await opened.ask()
        found = await under_way(valkey, settings, opened.key)
    finally:
        hold.set()
    [answered] = await ended(asking)

    assert refused.json() == ONCE_A_MINUTE
    assert [place.holder for place in takes] == [str(first)]
    assert found == [str(first)]
    assert answered.status_code == 200, answered.text


async def test_each_key_has_its_own_number(gateway: Gateway, lineup: Any) -> None:
    """Never its account's, nor its name's: one at once, and while the first key has
    one under way, a second key of the account, of the same name, has one too, and so
    has another account's key; then each of the account's two is refused."""
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    plans = gateway.plans(catalog, 1)
    opened = await gateway.opened(catalog, plans=plans)
    second = await opened.made("Script")
    elsewhere = await gateway.opened(catalog, plans=plans, account=ARDA)

    asking = [opened.asking()]
    try:
        await until(lambda: len(model.requests) == 1)
        asking += [opened.asking(key=second), elsewhere.asking()]
        await until(lambda: len(model.requests) == 3)
        refused = [await opened.ask(), await opened.ask(key=second)]
    finally:
        hold.set()
    answered = await ended(*asking)

    assert [response.json() for response in refused] == [ONE_AT_ONCE] * 2
    assert [response.status_code for response in answered] == [200] * 3


async def test_requests_that_come_together_take_no_more_than_the_number_between_them(
    gateway: Gateway, lineup: Any
) -> None:
    """Four at once, and seven at the same moment, of a model held: four under way, and
    three refused."""
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=4)

    asking = [opened.asking() for _ in range(7)]
    try:
        await until(lambda: len(model.requests) == 4 and sum(t.done() for t in asking) == 3)
        refused = [task.result().json() for task in asking if task.done()]
    finally:
        hold.set()
    responses = await ended(*asking)

    assert refused == [too_many("Developer", 4)] * 3
    assert sorted(response.status_code for response in responses) == [200] * 4 + [429] * 3
    assert len(model.requests) == 4


@pytest.mark.parametrize(
    ("at_once", "let_in"), [(None, 25), (20, 20)], ids=["no number", "a number"]
)
async def test_a_plan_without_the_number_refuses_nothing_and_asks_nothing_of_valkey(
    gateway: Gateway,
    lineup: Any,
    settings: Settings,
    valkey: Valkey,
    monkeypatch: pytest.MonkeyPatch,
    at_once: int | None,
    let_in: int,
) -> None:
    """25 at once of a model held: without a number all are under way, and nothing is
    taken, kept or given back; with one of 20, 20 are, and the set holds them."""
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=at_once)
    takes = takes_noted(monkeypatch)

    asking = [opened.asking() for _ in range(25)]
    try:
        await until(
            lambda: len(model.requests) == let_in and sum(t.done() for t in asking) == 25 - let_in
        )
        found = await under_way(valkey, settings, opened.key)
    finally:
        hold.set()
    responses = await ended(*asking)

    assert len(found) == (0 if at_once is None else let_in)
    assert len(takes) == (0 if at_once is None else 25)
    assert sorted(r.status_code for r in responses) == [200] * let_in + [429] * (25 - let_in)
    assert await valkey.exists(set_of(settings, opened.key)) == 0


async def test_a_change_of_plan_holds_from_the_keys_next_request(
    gateway: Gateway, lineup: Any, settings: Settings, valkey: Valkey
) -> None:
    """Three under way on `dev`, at three at once. Put on a plan of one, the key keeps
    its three, and has nothing new until it has none; put on a plan without a number, it
    has as many as it asks for, and what it had under way is given back as before."""
    model = OneByOne()
    lineup.offer("standard", model)
    catalog = lineup.catalog()
    beside = {
        "small": {"title": "Small", "api_keys": 2, "key_answers_at_once": 1},
        "open": {"title": "Open", "api_keys": 2},
    }
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, 3, beside=beside))
    asking = [opened.asking() for _ in range(3)]
    refused: list[httpx.Response] = []
    try:
        await until(lambda: len(model.requests) == 3)
        await opened.put_on("small")
        for n in range(3):
            refused.append(await opened.ask())
            # In the order they reached the model, which needn't be the tasks'.
            model.answers[n].set()
            await until(lambda: sum(task.done() for task in asking) == n + 1)  # noqa: B023
        answered = await ended(*asking)
        asking = [opened.asking()]
        await until(lambda: len(model.requests) == 4)
        await opened.put_on("open")
        asking += [opened.asking() for _ in range(5)]
        await until(lambda: len(model.requests) == 9)
        found = await under_way(valkey, settings, opened.key)
    finally:
        model.let_go()
    rest = await ended(*asking)

    assert [response.json() for response in refused] == [too_many("Small", 1)] * 3
    assert [response.status_code for response in answered] == [200] * 3
    assert len(found) == 1
    assert [response.status_code for response in rest] == [200] * 6
    assert await under_way(valkey, settings, opened.key) == []


@pytest.mark.parametrize(
    "refusal",
    [
        "no key",
        "a key no row has",
        "a plan that allows no keys",
        "a body of the wrong form",
        "a member refused by name",
        "a model nobody offers",
    ],
)
async def test_a_request_refused_before_its_model_is_found_takes_no_place(
    gateway: Gateway, lineup: Any, monkeypatch: pytest.MonkeyPatch, refusal: str
) -> None:
    """Each refused three times, at one at once: nothing is asked of the count, the next
    request gets its place, and the one after it is refused, which shows the number in
    force."""
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=1)
    takes = takes_noted(monkeypatch)
    with_the_key = bearer(opened.key.text)
    match refusal:
        case "no key":
            sent, status = {"json": asked()}, 401
        case "a key no row has":
            sent, status = {"json": asked(), "headers": bearer(never_made())}, 401
        case "a plan that allows no keys":
            await opened.put_on(None)  # the accounts' plan, `member`
            sent, status = {"json": asked(), "headers": with_the_key}, 403
        case "a body of the wrong form":
            sent, status = {"json": asked(messages=[]), "headers": with_the_key}, 400
        case "a member refused by name":
            sent, status = {"json": asked(n=2), "headers": with_the_key}, 400
        case _:
            sent, status = {"json": asked(model="zeppelin"), "headers": with_the_key}, 404

    for _ in range(3):
        response = await asyncio.wait_for(opened.program.post(COMPLETIONS, **sent), PATIENCE_S)
        assert response.status_code == status, response.text
    asked_before = len(takes)
    await opened.put_on("dev")
    asking = opened.asking()
    try:
        await held(model)
        refused = await opened.ask()
    finally:
        hold.set()
    [answered] = await ended(asking)

    assert asked_before == 0
    assert refused.json() == ONE_AT_ONCE
    assert answered.status_code == 200, answered.text
    assert len(model.requests) == 1


async def test_the_gateways_other_routes_and_get_api_key_take_no_place(
    gateway: Gateway, lineup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While the key has its one under way, each is answered, more than once, and asks
    nothing of the count."""
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=1)
    takes = takes_noted(monkeypatch)

    asking = opened.asking()
    try:
        await held(model)
        for path in ("/v1/models", "/v1/models/standard", "/api/key"):
            for _ in range(3):
                read = await opened.program.get(path, headers=bearer(opened.key.text))
                assert read.status_code == 200, path
    finally:
        hold.set()
    [answered] = await ended(asking)

    assert len(takes) == 1
    assert answered.status_code == 200, answered.text


async def test_a_streamed_request_refused_is_a_status_and_never_a_stream(
    gateway: Gateway, lineup: Any
) -> None:
    """As every refusal before a model is asked: nothing was asked."""
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=1)

    asking = opened.asking(streamed())
    try:
        await held(model)
        refused = await opened.ask(streamed())
    finally:
        hold.set()
    [answered] = await ended(asking)

    assert refused.status_code == 429
    assert refused.headers["content-type"] == JSON
    assert refused.json() == ONE_AT_ONCE
    assert (answered.status_code, answered.headers["content-type"]) == (200, STREAM)


# --- Valkey away ----------------------------------------------------------------------


async def test_without_valkey_a_key_with_a_number_is_refused_and_its_model_not_asked(
    gateway: Gateway, lineup: Any, settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    """An outage must not be the moment the number is off. The 503 in OpenAI's form, in
    the rate limiter's words, and a warning that names the error's kind and no key."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    cut_off = settings.model_copy(update={"valkey_url": SecretStr("valkey://127.0.0.1:1/0")})
    opened = await gateway.opened(lineup.catalog(), at_once=4, program_settings=cut_off)

    with caplog.at_level(logging.WARNING, logger="actio"):
        response = await opened.ask()

    assert response.status_code == 503
    assert response.headers["content-type"] == JSON
    assert response.json() == openais(
        "This can't be done right now. Try again in a moment.",
        kind="service_unavailable_error",
        code=None,
    )
    assert model.requests == []
    said = [record.getMessage() for record in caplog.records if record.name.startswith("actio")]
    assert said == ["answers at once: Valkey is unreachable (ConnectionError)"]
    for told in (opened.key.id, opened.key.id.replace("-", ""), opened.key.text[:12]):
        assert told not in caplog.text


@pytest.mark.parametrize("failing", ["the place's", "the credits'"])
async def test_a_renewal_valkey_doesnt_answer_is_a_warning_and_the_other_is_renewed(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    settings: Settings,
    valkey: Valkey,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failing: str,
) -> None:
    """The count fails while the rest of Valkey answers, or the credits' hold does while
    the count answers: the request goes on and is answered, the one that fails is a
    warning at each renewal, and the other is renewed all the same."""
    monkeypatch.setattr(relay, "RENEWED_EVERY", timedelta(milliseconds=10))
    renewed: list[datetime] = []
    if failing == "the place's":

        async def away(*_args: Any, **_kwargs: Any) -> None:
            raise AtOnceUnavailableError from ValkeyConnectionError("Connection refused")

        monkeypatch.setattr(AtOnce, "keep", away)
        extend = UsageLimits.extend

        async def noting(limits: UsageLimits, *args: Any, now: datetime, **kwargs: Any) -> None:
            await extend(limits, *args, now=now, **kwargs)
            renewed.append(now)

        monkeypatch.setattr(UsageLimits, "extend", noting)
    else:

        async def quota_away(*_args: Any, **_kwargs: Any) -> None:
            raise ValkeyConnectionError("Connection refused")

        monkeypatch.setattr(ValkeyQuota, "extend", quota_away)
        renewed = renewals_noted(monkeypatch)
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(
        catalog, plans=gateway.plans(catalog, 1, session_credits=100_000, week_credits=10**6)
    )

    asking = opened.asking()
    try:
        await held(model)
        request_id = server_ids.made[-1]
        warned = (
            f"request {request_id}: its place among its key's chat completions under way"
            " couldn't be renewed (ConnectionError)"
            if failing == "the place's"
            else f"usage: the hold of reservation {request_id} couldn't be renewed in Valkey"
            " (ConnectionError)"
        )
        await until(lambda: caplog.messages.count(warned) >= 2 and len(renewed) >= 2)
        clock.advance(seconds=45)
        await until(lambda: clock.now in renewed)
    finally:
        hold.set()
    [answered] = await ended(asking)

    assert answered.status_code == 200, answered.text
    assert answered.json()["choices"][0]["message"]["content"] == "Fine."
    assert await under_way(valkey, settings, opened.key) == []


async def test_a_place_that_cant_be_given_back_is_a_warning_and_the_answer_is_given(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    settings: Settings,
    valkey: Valkey,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The count fails while the rest of Valkey answers: the answer is given, and its
    place runs out by itself, a lease's length after it was taken."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=1)

    async def away(*_args: Any, **_kwargs: Any) -> None:
        raise AtOnceUnavailableError from ValkeyConnectionError("Connection refused")

    monkeypatch.setattr(AtOnce, "give_back", away)

    answered = await opened.ask()
    request_id = server_ids.made[-1]
    left = await under_way(valkey, settings, opened.key)
    refused = await opened.ask()
    clock.advance(seconds=relay.HELD_FOR.total_seconds())
    later = await opened.ask()

    assert answered.status_code == 200, answered.text
    assert answered.json()["choices"][0]["message"]["content"] == "Fine."
    assert (
        f"request {request_id}: its place among its key's chat completions under way couldn't"
        " be given back (ConnectionError), and runs out by itself"
    ) in caplog.messages
    assert left == [str(request_id)]
    assert refused.json() == ONE_AT_ONCE
    assert later.status_code == 200, later.text


# --- What Valkey holds ----------------------------------------------------------------


async def test_the_set_is_named_by_the_limit_and_a_hash_of_the_keys_id_and_holds_request_ids(
    gateway: Gateway, lineup: Any, server_ids: Any, settings: Settings, valkey: Valkey
) -> None:
    """As every limit's: Valkey holds no key's id, prefix or name, and a member is the id
    of a request under way."""
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), at_once=2)
    named = await opened.made("Nightly import")

    asking = opened.asking(key=named)
    try:
        await held(model)
        request_id = server_ids.made[-1]
        names = sorted(name.decode() for name in await valkey.keys(f"{settings.valkey_prefix}:*"))
        members = await under_way(valkey, settings, named)
    finally:
        hold.set()
    [answered] = await ended(asking)

    assert [name for name in names if ":ao:" in name] == [set_of(settings, named)]
    assert members == [str(request_id)]
    for told in (named.id, named.id.replace("-", ""), named.text[:12], named.name):
        assert not [name for name in names if told in name], told
        assert not [member for member in members if told in member], told
    assert answered.status_code == 200, answered.text
