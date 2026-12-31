"""The developer gateway over HTTP: the routes under `/v1`, which take an API key and
answer in the form OpenAI's API has, and its errors, which are OpenAI's whoever raised
them (ADR 0034); and a chat completion, a whole answer asked through the chain of
models as a turn is, its credits held and counted for the key's account (ADR 0035), or
streamed from its first piece on (ADR 0036), and whose model may call the program's own
tools (ADR 0037); and what it cost, in its row of the ledger, which names the key that
asked, and added to that key's sums (ADR 0041). What OpenAI's own SDK makes of them is
`test_gateway_sdk.py`'s, a stream's recorded bytes `test_gateway_fixtures.py`'s, and a
program that hangs up over a connection `test_turns_live.py`'s: only a real connection
closes. Here, a program that hangs up as a stream begins, or reads slowly, is the app
called as ASGI by hand.

The models of a chat completion are scripted (`lineup`). The app reads the time from
the test's `clock`, which only the test moves. Every wait has a time limit.

No key is written in this file: each is made when the test runs, through the routes,
or drawn as a key is, for one that no row has."""

import asyncio
import json
import logging
import math
import secrets
import string
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial
from typing import Any

import anyio
import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import QueuePool
from valkey.asyncio import Valkey
from valkey.exceptions import ConnectionError as ValkeyConnectionError

import actio.app
from actio.api import gateway as gateway_routes
from actio.api import problems
from actio.api import turns as turn_routes
from actio.api.body import Body
from actio.api.dependencies import get_clock, get_new_id
from actio.api.problems import Problem
from actio.app import create_app
from actio.catalog import Budget, Catalog, Gate
from actio.chat import events as turn_events
from actio.chat import relay, running
from actio.chat.answering import Asking, Halt
from actio.chat.relay import Called, Handed, Piece
from actio.chat.running import TurnRunner
from actio.core.budget import Budgets
from actio.core.ids import new_id
from actio.core.resources import Resources, open_resources
from actio.core.settings import Settings
from actio.core.text import NESTED_AT_MOST
from actio.identity import accounts, keys
from actio.identity.models import ApiKey
from actio.identity.passwords import Passwords
from actio.usage.limits import Account, UsageLimits, held_for_prompt
from actio.usage.models import Uncounted, UsageEntry
from actio.usage.plans import Plans
from actio_llm import (
    Assistant,
    ChatRequest,
    ContextOverflowError,
    Finish,
    FinishReason,
    LLMError,
    Message,
    ModelNotFoundError,
    MustCall,
    ProviderError,
    ProviderUnavailableError,
    RateLimitedError,
    ReasoningDelta,
    RequestRejectedError,
    StreamInterruptedError,
    System,
    TextDelta,
    TookTooLongError,
    ToolCall,
    ToolResult,
    ToolSpec,
    ToolUseFailedError,
    UnsupportedFeatureError,
    Usage,
    User,
    call_tokens,
    prompt_tokens,
    tokens_in,
)
from actio_llm.breaker import AT_LEAST
from actio_quota.engine import ValkeyQuota

pytestmark = pytest.mark.anyio

JSON = "application/json"
PROBLEM = "application/problem+json"
STREAM = "text/event-stream; charset=utf-8"
DENIZ = {"email": "deniz@example.com", "password": "a long password"}
DEV = {"dev": {"title": "Developer", "api_keys": 2}}
"""A plan beside the tests' two, `guest` and `member`, which allow no keys: two at once."""


def making(name: str, who: dict[str, str] = DENIZ) -> dict[str, str]:
    """The body that makes a key called `name`, with the password of the account `who`."""
    return {"name": name, "password": who["password"]}


PATHS = ["/v1/models", "/v1/models/standard"]
"""The gateway's two routes, as a program asks them of the tests' one model."""
COMPLETIONS = "/v1/chat/completions"
PATIENCE_S = 5.0
"""How long a test waits for the app to get somewhere. It takes milliseconds; this only
keeps a broken app from hanging the test run."""
DONE = Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=5))
"""An answer's last event, with its provider's count: 17 tokens in all."""
LONGEST = 512
"""The longest answer of a `lineup`'s model, unless a test gives it another."""

NO_KEY = (
    "This needs an API key, sent as Authorization: Bearer followed by the key, or in"
    " x-api-key. An account makes one with POST /api/keys."
)
UNKNOWN = "This API key isn't known: it may be mistyped, or revoked."
TWO_KEYS = (
    "This request carries two different API keys, one in Authorization and one in"
    " x-api-key. Send one of them."
)
NO_SUCH_MODEL = "No model is called that. GET /v1/models lists them."
NOT_CAUGHT = "Something went wrong on the server. Its log says what happened."
"""What a mistake of the API's own is answered with, an exception nobody caught."""
BROKE_OFF = (
    "The answer broke off: nothing more of it came from the model's server. Try again in a moment."
)
"""What a request whose model's answer broke off (`answer_interrupted`) is answered with:
whole, and as a stream's last event."""


def never_made() -> str:
    """A text of a key's form that no key has: drawn now, as a key is."""
    drawn = string.ascii_letters + string.digits

    def run(length: int) -> str:
        return "".join(secrets.choice(drawn) for _ in range(length))

    return f"act_{run(8)}_{run(43)}"


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def openais(
    message: str, *, kind: str = "invalid_request_error", code: str | None, param: str | None = None
) -> Any:
    """OpenAI's error, as a program reads it: always the four members."""
    return {"error": {"message": message, "type": kind, "param": param, "code": code}}


def listed(name: str) -> dict[str, Any]:
    """A model on offer, as the gateway gives it."""
    return {"id": name, "object": "model", "created": 0, "owned_by": "actio"}


@dataclass(frozen=True)
class Opened:
    browser: httpx.AsyncClient
    """Logged in to an account on `dev`, which has made `key`."""
    program: httpx.AsyncClient
    """Has no cookie."""
    key: str

    def asking(self, body: Any) -> asyncio.Task[httpx.Response]:
        """Ask for a chat completion with the key, and go on without waiting: the
        response comes once the answer is whole."""
        return asyncio.create_task(
            self.program.post(COMPLETIONS, json=body, headers=bearer(self.key))
        )

    async def ask(self, body: Any) -> httpx.Response:
        """Ask for a chat completion with the key, and wait for the answer."""
        return await asyncio.wait_for(self.asking(body), PATIENCE_S)

    async def session(self) -> tuple[int, int]:
        """What the account has used of its session, and has held, as `GET /api/usage`
        says it to its browser."""
        response = await self.browser.get("/api/usage")
        assert response.status_code == 200, response.text
        [window] = [w for w in response.json()["windows"] if w["name"] == "session"]
        return window["used"], window["reserved"]


class Gateway:
    """Apps on this test's database, its clock and its plans: an account signs up in a
    browser and makes a key there, and a program carries it, with no cookie."""

    def __init__(
        self, start_app: Any, settings: Settings, plans_with: Any, db: AsyncSession
    ) -> None:
        self.start_app = start_app
        self.settings = settings
        self.plans_with = plans_with
        self.db = db

    def limited(self, catalog: Catalog, *, session: int = 100_000, **more: Any) -> Plans:
        """Plans that price the models of `catalog`, a credit a token, and give `dev` a
        session of `session` credits, and a week ten times as much: limits a test can
        read in `GET /api/usage`, or reach. `more` goes to `plans_with`."""
        plans: Plans = self.plans_with(
            plans={"dev": DEV["dev"] | {"session_credits": session, "week_credits": 10 * session}},
            models=more.pop("models", [offered.name for offered in catalog]),
            **more,
        )
        return plans

    async def opened(self, catalog: Catalog | None = None, *, plans: Plans | None = None) -> Opened:
        """Apps that offer `catalog`, or the tests' one model, `standard`, with `plans`, or
        plans of no limits that price those models."""
        names = ["standard"] if catalog is None else [offered.name for offered in catalog]
        plans = plans or self.plans_with(plans=DEV, models=names)
        browser: httpx.AsyncClient = await self.start_app(
            self.settings, catalog=catalog, plans=plans
        )
        signed_up = await browser.post("/api/account", json=DENIZ)
        assert signed_up.status_code == 201, signed_up.text
        await self.put_on("dev")
        made = await browser.post("/api/keys", json=making("Script"))
        assert made.status_code == 201, made.text
        program: httpx.AsyncClient = await self.start_app(
            self.settings, catalog=catalog, plans=plans
        )
        return Opened(browser, program, made.json()["key"])

    async def put_on(self, plan: str | None) -> None:
        """Put the account on `plan` of its own, as `actio plan` does, or with `None`
        take its own plan away."""
        await accounts.put_on_plan(self.db, email=DENIZ["email"], plan=plan)
        await self.db.commit()


@pytest.fixture
def gateway(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> Gateway:
    assert migrated == settings.database_url.get_secret_value()
    return Gateway(start_app, settings, plans_with, db)


# --- The key at the door --------------------------------------------------------------


@pytest.mark.parametrize("path", PATHS)
async def test_a_request_without_a_key_that_works_is_refused_in_openais_form(
    gateway: Gateway, path: str
) -> None:
    """In the words `GET /api/key` says, with `invalid_api_key`, and never the key sent."""
    opened = await gateway.opened()
    unknown = never_made()
    sent = {
        "no key": ({}, NO_KEY),
        "a key no row has": (bearer(unknown), UNKNOWN),
        "two different keys": (bearer(opened.key) | {"x-api-key": unknown}, TWO_KEYS),
    }

    for why, (headers, said) in sent.items():
        response = await opened.program.get(path, headers=headers)
        at_the_api = await opened.program.get("/api/key", headers=headers)

        assert not opened.program.cookies
        assert response.status_code == 401, why
        assert response.headers["content-type"] == JSON, why
        assert response.headers["www-authenticate"] == "Bearer", why
        assert response.json() == openais(said, code="invalid_api_key"), why
        assert at_the_api.json()["detail"] == said, why
        for key in (unknown, opened.key):
            assert key[12:] not in response.text, why


async def test_a_key_whose_accounts_plan_allows_none_is_refused_with_no_code(
    gateway: Gateway,
) -> None:
    opened = await gateway.opened()
    await gateway.put_on(None)  # the accounts' plan, `member`

    for path in PATHS:
        response = await opened.program.get(path, headers=bearer(opened.key))

        assert response.status_code == 403
        assert response.headers["content-type"] == JSON
        assert "www-authenticate" not in response.headers
        assert response.json() == openais('Your plan, "Member", allows no API keys.', code=None)


async def test_a_sessions_cookie_is_no_key_here(gateway: Gateway) -> None:
    opened = await gateway.opened()
    assert (await opened.browser.get("/api/me")).status_code == 200

    for path in PATHS:
        response = await opened.browser.get(path)

        assert response.status_code == 401
        assert response.json() == openais(NO_KEY, code="invalid_api_key")


async def test_a_key_in_x_api_key_works_as_one_sent_as_a_bearer(gateway: Gateway) -> None:
    opened = await gateway.opened()

    for path in PATHS:
        as_a_bearer = await opened.program.get(path, headers=bearer(opened.key))
        in_x_api_key = await opened.program.get(path, headers={"x-api-key": opened.key})

        assert (as_a_bearer.status_code, in_x_api_key.status_code) == (200, 200)
        assert in_x_api_key.json() == as_a_bearer.json()


# --- The models -----------------------------------------------------------------------


async def test_every_model_on_offer_is_listed_by_its_name_in_the_files_order(
    gateway: Gateway, lineup: Any
) -> None:
    """The one that names conversations too, and one whose server isn't there: as
    `GET /api/models` names them, for whichever plan."""
    lineup.add("standard")
    lineup.add("local")
    lineup.add("away", state="unreachable")
    lineup.add("namer")
    opened = await gateway.opened(lineup.catalog(titles="namer"))

    response = await opened.program.get("/v1/models", headers=bearer(opened.key))
    for_the_page = (await opened.browser.get("/api/models")).json()

    assert response.status_code == 200
    assert response.headers["content-type"] == JSON
    assert response.json() == {
        "object": "list",
        "data": [listed("standard"), listed("local"), listed("away"), listed("namer")],
    }
    assert [model["id"] for model in for_the_page["models"]] == [
        model["id"] for model in response.json()["data"]
    ]


async def test_no_models_server_is_asked_for_the_list_or_for_a_model(
    gateway: Gateway, lineup: Any, asks_ended: Any
) -> None:
    """Not for a model whose server isn't there, nor for one that isn't on its server:
    the catalog alone says what is on offer."""
    lineup.add("standard")
    lineup.add("away", state="unreachable")
    lineup.add("missing", state="missing")
    opened = await gateway.opened(lineup.catalog())

    the_list = await opened.program.get("/v1/models", headers=bearer(opened.key))
    one = await opened.program.get("/v1/models/away", headers=bearer(opened.key))
    another = await opened.program.get("/v1/models/missing", headers=bearer(opened.key))
    await asks_ended()

    assert [the_list.status_code, one.status_code, another.status_code] == [200, 200, 200]
    assert (one.json(), another.json()) == (listed("away"), listed("missing"))
    assert lineup.asked == []


async def test_one_model_is_read_by_its_name_and_one_nobody_offers_is_not_found(
    gateway: Gateway, lineup: Any
) -> None:
    """Never by its name on its server, and the id sent is not said back: a path's text
    has no bound."""
    lineup.add("standard")
    lineup.add("local")
    opened = await gateway.opened(lineup.catalog())

    one = await opened.program.get("/v1/models/local", headers=bearer(opened.key))
    refused = {
        sent: await opened.program.get(f"/v1/models/{sent}", headers=bearer(opened.key))
        for sent in ("zeppelin", "scripted-local")
    }

    assert one.status_code == 200
    assert one.json() == listed("local")
    for sent, response in refused.items():
        assert response.status_code == 404, sent
        assert response.headers["content-type"] == JSON, sent
        assert response.json() == openais(NO_SUCH_MODEL, code="model_not_found"), sent
        assert sent not in response.text, sent


@pytest.mark.parametrize(
    "sent",
    ["openai/gpt-oss-20b", "openai%2Fgpt-oss-20b", "standard/local", "standard/", "a/b/c", ""],
)
async def test_all_that_follows_in_the_path_is_the_models_id_and_none_is_no_model(
    gateway: Gateway, lineup: Any, sent: str
) -> None:
    """An id with a slash in it, encoded or not, is one id, and a model nobody offers:
    never the framework's own 404 for a path no route has, which has no code. And a path
    that ends at `/v1/models/` names no model: not the default one."""
    lineup.add("standard")
    lineup.add("local")
    opened = await gateway.opened(lineup.catalog())

    response = await opened.program.get(f"/v1/models/{sent}", headers=bearer(opened.key))

    assert response.status_code == 404
    assert response.headers["content-type"] == JSON
    assert response.json() == openais(NO_SUCH_MODEL, code="model_not_found")


# --- A chat completion: helpers -------------------------------------------------------


def asked(text: str = "Name a bike part.", *, model: str = "standard", **more: Any) -> Any:
    """A request for a chat completion of one question, with `more` members."""
    return {"model": model, "messages": [{"role": "user", "content": text}], **more}


def completion(
    request_id: uuid.UUID,
    *,
    created: datetime,
    content: str,
    read: int,
    written: int,
    model: str = "standard",
    finish_reason: str = "stop",
    reasoning: str | None = None,
) -> Any:
    """A chat completion, as a program reads it."""
    message = {"role": "assistant", "content": content}
    if reasoning is not None:
        message["reasoning"] = reasoning
    return {
        "id": f"chatcmpl-{request_id}",
        "object": "chat.completion",
        "created": int(created.timestamp()),
        "model": model,
        "choices": [
            {"index": 0, "message": message, "logprobs": None, "finish_reason": finish_reason}
        ],
        "usage": {
            "prompt_tokens": read,
            "completion_tokens": written,
            "total_tokens": read + written,
            "prompt_tokens_details": {"cached_tokens": 0},
        },
    }


def streamed(text: str = "Name a bike part.", **more: Any) -> Any:
    """A request for a streamed chat completion of one question, with `more` members."""
    return asked(text, stream=True, **more)


WITH_USAGE: dict[str, Any] = {"stream_options": {"include_usage": True}}
"""The member that asks a stream for the tokens counted."""


def chunk(
    request_id: uuid.UUID,
    created: datetime,
    delta: dict[str, Any] | None,
    *,
    finish_reason: str | None = None,
    model: str = "standard",
    **usage: Any,
) -> dict[str, Any]:
    """A chunk of a streamed answer, as a program reads it: of the one answer, adding
    `delta`, or with `delta` `None` no choice at all; and `usage=…` when the request
    asked for it."""
    choices = (
        []
        if delta is None
        else [{"index": 0, "delta": delta, "logprobs": None, "finish_reason": finish_reason}]
    )
    return {
        "id": f"chatcmpl-{request_id}",
        "object": "chat.completion.chunk",
        "created": int(created.timestamp()),
        "model": model,
        "choices": choices,
        **usage,
    }


def as_sent(*events: Any) -> str:
    """What a stream of these events is, as sent: each on one `data:` line of compact
    JSON, its text as it is, and an empty line after it, and `[DONE]` as it is."""
    return "".join(
        "data: "
        + (
            event
            if isinstance(event, str)
            else json.dumps(event, separators=(",", ":"), ensure_ascii=False)
        )
        + "\n\n"
        for event in events
    )


def events_of(response: httpx.Response) -> list[Any]:
    """The events of a streamed answer, in order: each as its JSON, and `[DONE]` as it
    is. Each is one `data:` line, and an empty line after it, and nothing else is there:
    a line that is neither, such as a comment that keeps a silent connection open, fails
    every test that reads a stream through this."""
    assert response.headers["content-type"] == STREAM, response.text
    blocks = response.text.split("\n\n")
    assert blocks[-1] == "", response.text
    found: list[Any] = []
    for block in blocks[:-1]:
        assert block.startswith("data: "), block
        assert "\n" not in block, block
        data = block.removeprefix("data: ")
        found.append(data if data == "[DONE]" else json.loads(data))
    return found


def joined(events: list[Any], member: str) -> str:
    """What the chunks of a stream add to the answer's `content`, or its `reasoning`."""
    return "".join(
        event["choices"][0]["delta"].get(member, "")
        for event in events
        if isinstance(event, dict) and event.get("choices")
    )


async def ledger(db: AsyncSession) -> list[UsageEntry]:
    rows = await db.scalars(
        select(UsageEntry)
        .order_by(UsageEntry.occurred_at)
        .execution_options(populate_existing=True)
    )
    found = list(rows.all())
    await db.commit()  # the next look starts from what the database has then
    return found


async def count(db: AsyncSession, table: type) -> int:
    counted = await db.scalar(select(func.count()).select_from(table)) or 0
    await db.commit()
    return counted


async def sums(db: AsyncSession) -> dict[uuid.UUID, tuple[int, int]]:
    """What each key has spent, in credits and in requests, as the database has it now:
    read from the table, never from a session's objects."""
    rows = await db.execute(select(ApiKey.id, ApiKey.spent_credits, ApiKey.spent_requests))
    found = {key_id: (credits, requests) for key_id, credits, requests in rows}
    await db.commit()  # the next look starts from what the database has then
    return found


def of_the_ledger(entries: list[UsageEntry]) -> dict[uuid.UUID | None, tuple[int, int]]:
    """What the ledger's rows say each key spent: the credits of the rows that name it,
    added up, and how many they are. A turn's rows under `None`."""
    found: dict[uuid.UUID | None, tuple[int, int]] = {}
    for entry in entries:
        credits, requests = found.get(entry.key_id, (0, 0))
        found[entry.key_id] = (credits + entry.credits, requests + 1)
    return found


async def keys_listed(
    browser: httpx.AsyncClient,
) -> dict[str, tuple[uuid.UUID, dict[str, int]]]:
    """The account's keys, by their names, each with its id and what it has spent, as
    `GET /api/keys` says them to the account's browser."""
    response = await browser.get("/api/keys")
    assert response.status_code == 200, response.text
    return {key["name"]: (uuid.UUID(key["id"]), key["spent"]) for key in response.json()["keys"]}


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


async def ended(asking: asyncio.Task[httpx.Response]) -> httpx.Response:
    return await asyncio.wait_for(asking, PATIENCE_S)


def told(caplog: pytest.LogCaptureFixture, request_id: uuid.UUID) -> list[str]:
    """What the log says of a request, in warnings and errors, in order."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.levelno >= logging.WARNING
        and record.getMessage().startswith(f"request {request_id}: ")
    ]


@asynccontextmanager
async def budgets_away(settings: Settings) -> AsyncIterator[Resources]:
    """The app's resources, with the budgets' counters where nothing listens: a look at
    them can't be had. In `open_resources`' place: `monkeypatch.setattr(actio.app,
    "open_resources", budgets_away)`."""
    async with (
        open_resources(settings) as resources,
        Valkey.from_url("valkey://127.0.0.1:1/0") as nowhere,
    ):
        yield replace(resources, budgets=Budgets(nowhere))


def named(prefix: str) -> list[asyncio.Task[Any]]:
    """The tasks of this process whose names start with `prefix`."""
    return [task for task in asyncio.all_tasks() if task.get_name().startswith(prefix)]


@pytest.fixture
async def budgets(settings: Settings) -> AsyncIterator[Budgets]:
    """The budgets of the apps under test, under the keys they count under: for the test
    to fill, and to read back."""
    async with Valkey.from_url(settings.valkey_url.get_secret_value()) as valkey:
        yield Budgets(valkey, prefix=f"{settings.valkey_prefix}:b")


async def spend(budgets: Budgets, budget: Budget, now: datetime) -> None:
    """Leave nothing in any bucket of the budget."""
    await budgets.add(*((bucket, bucket.size) for bucket in budget.buckets), now=now)


async def taken(budgets: Budgets, budget: Budget, now: datetime) -> dict[str, int]:
    """What each bucket of the budget holds taken, by its limit in words: read back
    through a look, from how long until it is full again."""
    waits = await budgets.look(*((bucket, bucket.size) for bucket in budget.buckets), now=now)
    return {
        str(bucket): round(wait / timedelta(milliseconds=1) * bucket.size / bucket.period_ms)
        for bucket, wait in zip(budget.buckets, waits, strict=True)
    }


def budget_of(catalog: Catalog, name: str) -> Budget:
    budget = catalog.get(name).budget
    assert budget is not None
    return budget


@pytest.fixture
def resources_opened(monkeypatch: pytest.MonkeyPatch) -> list[Resources]:
    """The resources of each app started from now on, in the order they were opened."""
    opened: list[Resources] = []

    @asynccontextmanager
    async def noting(settings: Settings) -> AsyncIterator[Resources]:
        async with open_resources(settings) as resources:
            opened.append(resources)
            yield resources

    monkeypatch.setattr(actio.app, "open_resources", noting)
    return opened


async def holding_a_place(gate: Gate, passed: asyncio.Event, go: asyncio.Event) -> None:
    """Another account's answer: it passes the gate, says so, and holds its place until
    it is let go."""
    async with gate.passing("another account"):
        passed.set()
        await go.wait()


# --- A chat completion: the answer ----------------------------------------------------


async def test_a_whole_answer_is_a_chat_completion_in_openais_form_counted_for_the_keys_account(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any, db: AsyncSession
) -> None:
    """With the provider's count: the ledger's row is the request's, under its own id,
    and noted as counted once the counters were told."""
    model = lineup.add("standard", TextDelta("A chain, "), TextDelta("and a crank."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(asked("Name two bike parts."))

    request_id = server_ids.made[-1]
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == JSON
    assert response.json() == completion(
        request_id, created=clock.now, content="A chain, and a crank.", read=12, written=5
    )
    [request] = model.requests
    assert request.messages == [User("Name two bike parts.")]
    assert (request.max_output_tokens, request.context_window, request.thinking) == (
        LONGEST,
        4096,
        None,
    )
    [entry] = await ledger(db)
    me = (await opened.browser.get("/api/me")).json()["id"]
    assert (entry.reservation_id, str(entry.user_id), entry.model, entry.credits) == (
        request_id,
        me,
        "standard",
        17,
    )
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (12, 5, False)
    assert await count(db, Uncounted) == 0
    assert await opened.session() == (17, 0)


async def test_the_messages_go_to_the_model_as_they_were_sent_and_nothing_is_added(
    gateway: Gateway, lineup: Any
) -> None:
    """Instructions by either name, a content's parts joined by a line break, an earlier
    answer, and a message's own name passed over. And what the request says of the
    answer goes with it."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())
    messages = [
        {"role": "system", "content": "Be brief."},
        {"role": "developer", "content": [{"type": "text", "text": "Use metric units."}]},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "My tyre is flat."},
                {"type": "text", "text": "What now?"},
            ],
            "name": "deniz",
        },
        {"role": "assistant", "content": "Find the hole first."},
        {"role": "user", "content": "Found it."},
    ]

    listed = await opened.ask(
        {
            "model": "standard",
            "messages": messages,
            "temperature": 0.5,
            "top_p": 0.9,
            "seed": 7,
            "stop": ["END", "STOP"],
            "max_completion_tokens": 100,
        }
    )
    one = await opened.ask(asked(stop="END", max_tokens=50))

    assert (listed.status_code, one.status_code) == (200, 200)
    first, second = model.requests
    assert first.messages == [
        System("Be brief."),
        System("Use metric units."),
        User("My tyre is flat.\nWhat now?"),
        Assistant("Find the hole first."),
        User("Found it."),
    ]
    assert (first.temperature, first.top_p, first.seed, first.stop) == (
        0.5,
        0.9,
        7,
        ("END", "STOP"),
    )
    assert first.max_output_tokens == 100
    assert (second.stop, second.max_output_tokens) == (("END",), 50)
    assert (second.temperature, second.top_p, second.seed) == (None, None, None)


async def test_what_the_account_wrote_for_its_chat_is_told_to_no_programs_model(
    gateway: Gateway, lineup: Any
) -> None:
    """The account's instructions and its style are for the page's turns (ADR 0098, ADR
    0099): a program says its own, or none, and its model is asked with its messages
    alone."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())
    own = {"text": "Always answer in Turkish.", "style": "formal"}
    kept = await opened.browser.put("/api/instructions", json=own)
    told = [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "Hello"}]

    answered = [await opened.ask(asked("Hello")), await opened.ask(asked() | {"messages": told})]

    assert [response.status_code for response in (kept, *answered)] == [200, 200, 200]
    assert [request.messages for request in model.requests] == [
        [User("Hello")],
        [System("Be brief."), User("Hello")],
    ]


async def test_a_member_passed_over_changes_nothing(gateway: Gateway, lineup: Any) -> None:
    """Members OpenAI's API knows and this installation has no use for, one it doesn't
    know, and those taken for what they say when they ask for nothing that isn't done."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())
    passed_over: dict[str, Any] = {
        "user": "someone",
        "metadata": {"kept": "nowhere"},
        "store": True,
        "service_tier": "flex",
        "frequency_penalty": 0.5,
        "presence_penalty": 0.5,
        "logit_bias": {"50256": -100},
        "tool_choice": "none",
        "parallel_tool_calls": False,
        "top_logprobs": 2,
        "stream_options": {"include_usage": True},
        "a_member_of_a_newer_sdk": [1, {"two": 3}],
        "stream": False,
        "n": 1,
        "tools": [],
        "functions": [],
        "response_format": {"type": "text", "more": "passed over too"},
        "logprobs": False,
        "modalities": ["text"],
        "audio": None,
    }

    plain = await opened.ask(asked())
    with_more = await opened.ask(asked(**passed_over))

    assert (plain.status_code, with_more.status_code) == (200, 200), with_more.text
    first, second = model.requests
    assert second == first
    assert with_more.json()["choices"] == plain.json()["choices"]


WEATHER: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "The weather in a city, now.",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
        "strict": True,
    },
}
"""A tool a program offers, as OpenAI's API takes one: `strict` is passed over."""
WEATHER_SPEC = ToolSpec(
    "get_weather",
    "The weather in a city, now.",
    {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]},
)
"""`WEATHER` as the model is offered it, in the neutral format."""
CLOCK_TOOL: dict[str, Any] = {"type": "function", "function": {"name": "get_time"}}
"""A tool with no description and no parameters."""
CLOCK_SPEC = ToolSpec("get_time", "", {"type": "object", "properties": {}})

NO_TOOL_TO_CALL = (
    "The request offers no tool, so none can be required: send its `tools`, or leave"
    " `tool_choice` out."
)
CHOICE_FORM = (
    'A `tool_choice` here is "auto", "none", "required", or one of the request\'s tools by'
    ' its name: {"type": "function", "function": {"name": …}}.'
)
NAMED = {"type": "function", "function": {"name": "get_weather"}}
"""A `tool_choice` that names `WEATHER`."""

REFUSED_BY_NAME: list[tuple[str, dict[str, Any], str]] = [
    ("n", {"n": 2}, "One answer is written for a request here: leave `n` out, or send 1."),
    (
        "tools[1].type",
        {"tools": [WEATHER, {"type": "custom", "custom": {"name": "grep"}}]},
        'Only functions are offered to a model here: send each tool of type "function", with'
        " its `function`.",
    ),
    (
        "tools[2].function.name",
        {"tools": [WEATHER, CLOCK_TOOL, WEATHER]},
        "Two tools of this request have the same name: give each a name of its own.",
    ),
    (
        "functions",
        {"functions": [{"name": "weather"}]},
        "`functions` is OpenAI's older form of tools, and isn't taken here: send them as"
        ' `tools`, each of type "function".',
    ),
    ("tool_choice", {"tool_choice": "required"}, NO_TOOL_TO_CALL),
    ("tool_choice", {"tools": [], "tool_choice": "required"}, NO_TOOL_TO_CALL),
    ("tool_choice", {"tools": None, "tool_choice": NAMED}, NO_TOOL_TO_CALL),
    (
        "tool_choice",
        {"tools": [CLOCK_TOOL], "tool_choice": NAMED},
        "`tool_choice` names a tool that `tools` doesn't offer: name one of them, by its"
        " `function.name`.",
    ),
    (
        "tool_choice",
        {
            "tools": [WEATHER],
            "tool_choice": {
                "type": "allowed_tools",
                "allowed_tools": {"mode": "auto", "tools": [NAMED]},
            },
        },
        CHOICE_FORM,
    ),
    (
        "tool_choice",
        {"tools": [WEATHER], "tool_choice": {"type": "custom", "custom": {"name": "grep"}}},
        CHOICE_FORM,
    ),
    (
        "response_format",
        {"response_format": {"type": "json_object"}},
        "An answer is written as text here, never in JSON's form: leave `response_format` out,"
        ' or send its type as "text".',
    ),
    (
        "logprobs",
        {"logprobs": True},
        "The chance of each token isn't given here: leave `logprobs` out, or send false.",
    ),
    (
        "modalities",
        {"modalities": ["text", "audio"]},
        'Answers here are text alone: leave `modalities` out, or send ["text"].',
    ),
    (
        "audio",
        {"audio": {"voice": "alloy", "format": "mp3"}},
        "Answers here are text alone, never audio: leave `audio` out.",
    ),
]

ROLE = (
    "A message's role here is `system`, `developer`, `user`, `assistant`, or `tool` for a"
    " tool's result."
)
FUNCTION_ROLE = (
    "The role `function` is OpenAI's older form of a tool's result, and isn't taken here:"
    " send the result with the role `tool`, and the `id` of its call as its `tool_call_id`."
)
FUNCTION_CALL = (
    "`function_call` is OpenAI's older form of an earlier answer's call, and isn't taken"
    " here: send the call in its `tool_calls`."
)
NO_CALL_ID = (
    "A tool's result needs the `id` of the call it is the result of, as its `tool_call_id`."
)
UNANSWERED = (
    "A tool's result is the result of a call that an earlier answer in the request made:"
    " its `tool_call_id` is the `id` of no call before it."
)
WORDLESS = (
    "A message here needs its words: send its `content`, as a string or a list of parts of"
    " type `text`."
)
NOT_TEXT = (
    "Only text is taken in a message here: send its `content` as a string, or as a list of"
    " parts of type `text`."
)
EARLIER = {"role": "user", "content": "What is a derailleur?"}


def called(call_id: str = "call_1", name: str = "get_weather", arguments: str = "{}") -> Any:
    """A call of a tool in an earlier answer, as a program sends it back."""
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}


def calling(*calls: Any, **more: Any) -> Any:
    """An earlier answer that made `calls`, as a program sends it back."""
    return {"role": "assistant", "tool_calls": list(calls), **more}


def result(call_id: str | None = "call_1", content: Any = "Sunny, 18 degrees.") -> Any:
    """A tool's result, as a program sends it: `None` for an id of `null`."""
    return {"role": "tool", "tool_call_id": call_id, "content": content}


REFUSED_IN_A_MESSAGE = [
    ("messages[1].tool_call_id", result("a"), UNANSWERED),
    ("messages[1].tool_call_id", {"role": "tool", "content": "Sunny"}, NO_CALL_ID),
    ("messages[1].tool_call_id", result(""), NO_CALL_ID),
    ("messages[1].tool_call_id", result(None), NO_CALL_ID),
    (
        "messages[1].role",
        {"role": "function", "content": "Sunny", "name": "weather"},
        FUNCTION_ROLE,
    ),
    ("messages[1].role", {"role": "narrator", "content": "Meanwhile."}, ROLE),
    (
        "messages[1].tool_calls[1].type",
        calling(called(), {"id": "c2", "type": "custom", "custom": {"name": "grep", "input": ""}}),
        "Only calls of functions are taken in an earlier answer here: send each call of type"
        ' "function", with its `function`.',
    ),
    (
        "messages[1].function_call",
        {"role": "assistant", "content": "", "function_call": {"name": "weather"}},
        FUNCTION_CALL,
    ),
    ("messages[1].content", {"role": "assistant"}, WORDLESS),
    ("messages[1].content", {"role": "assistant", "tool_calls": []}, WORDLESS),
    ("messages[1].content", {"role": "tool", "tool_call_id": "call_1"}, WORDLESS),
    ("messages[1].content", {"role": "user", "content": None}, WORDLESS),
    (
        "messages[1].content",
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "And this?"},
                {"type": "image_url", "image_url": {"url": "https://example.com/a.png"}},
            ],
        },
        NOT_TEXT,
    ),
    (
        "messages[1].content",
        {"role": "assistant", "content": [{"type": "refusal", "refusal": "No."}]},
        NOT_TEXT,
    ),
]

REFUSED_IN_THE_MESSAGES: list[tuple[str, list[Any], str]] = [
    # A result that comes before its call.
    ("messages[1].tool_call_id", [EARLIER, result(), calling(called())], UNANSWERED),
    # One whose id the earlier answer's call doesn't have: matched exactly.
    (
        "messages[2].tool_call_id",
        [EARLIER, calling(called("call_1")), result("Call_1")],
        UNANSWERED,
    ),
    (
        "messages[2].tool_call_id",
        [EARLIER, calling(called("call_1")), result("call_1 ")],
        UNANSWERED,
    ),
    # Calls in a message that isn't an earlier answer are passed over: none was made.
    (
        "messages[1].tool_call_id",
        [{"role": "user", "content": "Weather?", "tool_calls": [called()]}, result()],
        UNANSWERED,
    ),
]
"""Messages refused for what comes before them: as the request sends them, whole."""


@pytest.mark.parametrize(
    ("param", "sent", "said"),
    [
        *((param, asked(**more), said) for param, more, said in REFUSED_BY_NAME),
        *(
            (param, {"model": "standard", "messages": [EARLIER, message]}, said)
            for param, message, said in REFUSED_IN_A_MESSAGE
        ),
        *(
            (param, {"model": "standard", "messages": messages, "tools": [WEATHER]}, said)
            for param, messages, said in REFUSED_IN_THE_MESSAGES
        ),
    ],
)
async def test_a_member_the_answer_wouldnt_hold_is_refused_by_name_and_leaves_nothing_behind(
    gateway: Gateway, lineup: Any, db: AsyncSession, param: str, sent: Any, said: str
) -> None:
    """What isn't done here, and what to send instead, with the member as `param`: the
    model is asked nothing, and nothing is held or counted. Never what was sent: no
    tool's name, no id."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(sent)

    assert response.status_code == 400
    assert response.headers["content-type"] == JSON
    assert response.json() == openais(said, code=None, param=param)
    for sent_name in ("weather", "get_time", "grep", "call_1", "Call_1"):
        assert sent_name not in response.text
    assert model.requests == []
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)


PREFIX = "The request doesn't have the expected form: "


@pytest.mark.parametrize(
    ("sent", "param", "said"),
    [
        (
            {
                "content": b'{"model": "standard", "messages": [',
                "headers": {"content-type": "application/json"},
            },
            None,
            "its body: JSON decode error.",
        ),
        ({}, None, "its body: Field required."),
        (
            {"json": [asked()]},
            None,
            "its body: Input should be a valid dictionary or object to extract fields from.",
        ),
        (
            {
                "content": b'{"model": "standard", "messages": []}',
                "headers": {"content-type": "text/plain"},
            },
            None,
            "its body: Input should be a valid dictionary or object to extract fields from.",
        ),
        ({"json": {"messages": [EARLIER]}}, "model", "`model`: Field required."),
        (
            {"json": {"model": "standard", "messages": []}},
            "messages",
            "`messages`: List should have at least 1 item after validation, not 0.",
        ),
        (
            {"json": {"model": "standard", "messages": [EARLIER, {"content": "MARKER"}]}},
            "messages[1].role",
            "`messages[1].role`: Field required.",
        ),
        (
            {"json": {"model": "standard", "messages": [{"role": "user", "content": 3}]}},
            "messages[0].content",
            "`messages[0].content`: Input should be a string, or a list of parts.",
        ),
        (
            {
                "json": {
                    "model": "standard",
                    "messages": [{"role": "user", "content": [{"type": "text"}]}],
                }
            },
            "messages[0].content[0]",
            "`messages[0].content[0]`: A part of type `text` needs its `text`.",
        ),
        (
            {
                "json": {
                    "model": "standard",
                    "messages": [{"role": "user", "content": [{"type": 4, "text": "MARKER"}]}],
                }
            },
            "messages[0].content[0].type",
            "`messages[0].content[0].type`: Input should be a valid string.",
        ),
        (
            {"json": asked(temperature=2.5)},
            "temperature",
            "`temperature`: Input should be less than or equal to 2.",
        ),
        (
            {"json": asked(top_p=-0.1)},
            "top_p",
            "`top_p`: Input should be greater than or equal to 0.",
        ),
        (
            {"json": asked(max_tokens=0)},
            "max_tokens",
            "`max_tokens`: Input should be greater than or equal to 1.",
        ),
        (
            {"json": asked(stop=["a", "b", "c", "d", "MARKER"])},
            "stop",
            "`stop`: List should have at most 4 items after validation, not 5.",
        ),
        (
            {"json": asked(stop={"MARKER": 1})},
            "stop",
            "`stop`: Input should be a string, or a list of 1 to 4 strings.",
        ),
        (
            {"json": asked(reasoning_effort="MARKER")},
            "reasoning_effort",
            "`reasoning_effort`: Input should be 'none', 'minimal', 'low', 'medium', 'high',"
            " 'xhigh' or 'max'.",
        ),
        # What `stream_options` says is passed over for a whole answer; its form is checked
        # all the same, as every member's that the API knows.
        (
            {"json": asked(stream_options="MARKER")},
            "stream_options",
            "`stream_options`: Input should be a valid dictionary or object to extract fields"
            " from.",
        ),
        (
            {"json": streamed(stream_options={"include_usage": "MARKER"})},
            "stream_options.include_usage",
            "`stream_options.include_usage`: Input should be a valid boolean, unable to"
            " interpret input.",
        ),
        (
            {"json": {"model": 7, "messages": "MARKER", "temperature": "MARKER"}},
            "model",
            "`model`: Input should be a valid string. 2 more things are wrong in it too.",
        ),
        (
            {"json": {"model": "standard", "messages": [{"role": 7, "content": 8}]}},
            "messages[0].role",
            "`messages[0].role`: Input should be a valid string. One more thing is wrong in it"
            " too.",
        ),
    ],
)
async def test_a_body_that_isnt_of_the_expected_form_names_the_place_of_its_first_mistake(
    gateway: Gateway, lineup: Any, sent: Any, param: str | None, said: str
) -> None:
    """As the request wrote it, never a name of the code's own, nor an offset in a text
    that is no JSON: `null` for the body as a whole. And nothing of what was sent."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    opened = await gateway.opened(lineup.catalog())
    headers = bearer(opened.key) | sent.get("headers", {})
    body = {name: value for name, value in sent.items() if name != "headers"}

    response = await asyncio.wait_for(
        opened.program.post(COMPLETIONS, **body, headers=headers), PATIENCE_S
    )

    assert response.status_code == 400
    assert response.headers["content-type"] == JSON
    assert response.json() == openais(PREFIX + said, code=None, param=param)
    assert "MARKER" not in response.text
    assert model.requests == []


async def test_the_key_is_looked_at_before_the_bodys_form(gateway: Gateway) -> None:
    opened = await gateway.opened()

    response = await opened.program.post(COMPLETIONS, json={"model": 7})

    assert response.status_code == 401
    assert response.json() == openais(NO_KEY, code="invalid_api_key")


@pytest.mark.parametrize("name", ["", "scripted-standard", "Standard", "zeppelin"])
async def test_a_model_is_asked_for_by_its_name_as_it_is_and_none_is_no_model(
    gateway: Gateway, lineup: Any, db: AsyncSession, name: str
) -> None:
    """Never the default model for no name, nor a model by its name on its server."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(asked(model=name))

    assert response.status_code == 404
    assert response.json() == openais(NO_SUCH_MODEL, code="model_not_found")
    assert model.requests == []
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)


async def test_a_model_that_isnt_ready_nor_any_in_its_place_is_a_503_without_its_status(
    gateway: Gateway, lineup: Any, db: AsyncSession
) -> None:
    lineup.add("standard", TextDelta("Never."), DONE, state="unreachable")
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(asked())

    assert response.status_code == 503
    assert response.json() == openais(
        "This model's server can't be reached.", kind="service_unavailable_error", code=None
    )
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)


# --- Reasoning ------------------------------------------------------------------------


async def test_reasoning_asked_for_is_on_and_none_or_none_said_is_off(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any
) -> None:
    """The level isn't passed on: the model is told whether to. What it thought is the
    message's `reasoning`, and the message has none when it thought nothing."""
    model = lineup.add(
        "standard", ReasoningDelta("Two and two."), TextDelta("Four."), DONE, thinking=True
    )
    opened = await gateway.opened(lineup.catalog())

    thought = await opened.ask(asked("2+2?", reasoning_effort="high"))
    model.script = [TextDelta("Four."), DONE]
    told_none = await opened.ask(asked("2+2?", reasoning_effort="none"))
    left_out = await opened.ask(asked("2+2?"))

    assert [request.thinking for request in model.requests] == [True, False, False]
    assert thought.json()["choices"][0]["message"] == {
        "role": "assistant",
        "content": "Four.",
        "reasoning": "Two and two.",
    }
    for response in (told_none, left_out):
        assert response.json()["choices"][0]["message"] == {"role": "assistant", "content": "Four."}
    assert left_out.json() == completion(
        server_ids.made[-1], created=clock.now, content="Four.", read=12, written=5
    )


async def test_a_model_that_cant_reason_is_told_nothing_and_refuses_a_level_asked_of_it(
    gateway: Gateway, lineup: Any
) -> None:
    model = lineup.add("standard", TextDelta("Four."), DONE, thinking=False)
    opened = await gateway.opened(lineup.catalog())

    left_out = await opened.ask(asked())
    told_none = await opened.ask(asked(reasoning_effort="none"))
    refused = await opened.ask(asked(reasoning_effort="low"))

    assert (left_out.status_code, told_none.status_code) == (200, 200)
    assert [request.thinking for request in model.requests] == [None, None]
    assert refused.status_code == 400
    assert refused.json() == openais(
        'This model can\'t reason before it answers: leave `reasoning_effort` out, or send "none".',
        code=None,
        param="reasoning_effort",
    )


# --- A model in another's place -------------------------------------------------------


async def test_a_stand_in_names_itself_as_the_model_and_the_request_is_the_asked_models(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """At the asked model's price, whoever answers, and the stand-in told about reasoning
    by its own status: one that can't is told nothing."""
    deep = lineup.add("deep", ProviderUnavailableError("busy"), then=["plain"], thinking=True)
    plain = lineup.add("plain", TextDelta("From the stand-in."), DONE, thinking=False)
    catalog = lineup.catalog()
    plans = gateway.limited(
        catalog,
        prices={
            "deep": {"input": 2_000_000, "output": 2_000_000},
            "plain": {"input": 0, "output": 0},
        },
    )
    opened = await gateway.opened(catalog, plans=plans)

    response = await opened.ask(asked(model="deep", reasoning_effort="medium"))

    request_id = server_ids.made[-1]
    assert response.status_code == 200, response.text
    assert response.json() == completion(
        request_id,
        created=clock.now,
        content="From the stand-in.",
        read=12,
        written=5,
        model="plain",
    )
    assert ([r.thinking for r in deep.requests], [r.thinking for r in plain.requests]) == (
        [True],
        [None],
    )
    [entry] = await ledger(db)
    assert (entry.model, entry.credits) == ("deep", 34)
    assert told(caplog, request_id) == [
        f"request {request_id}: model deep failed (ProviderUnavailableError), and plain is"
        " asked next",
        f"request {request_id}: model plain answered in place of deep",
    ]


async def test_the_log_says_who_is_passed_over_and_who_is_asked_last_by_the_requests_id(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    budgets: Budgets,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """In a turn's words: the asked model not ready, the next without budget for the
    request, asked after the third, which answers."""
    lineup.add("standard", then=["spent", "third"], state="unreachable")
    spent = lineup.add("spent", TextDelta("Never."), DONE, budget={"requests_a_day": 1})
    lineup.add("third", TextDelta("From the third."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    await spend(budgets, budget_of(catalog, "spent"), clock.now)

    response = await opened.ask(asked())

    request_id = server_ids.made[-1]
    assert response.json()["model"] == "third"
    assert spent.requests == []
    assert told(caplog, request_id) == [
        f"request {request_id}: model standard is unreachable, and is passed over",
        f"request {request_id}: model spent has no budget left for the request for about"
        " 86400 s (requests a day): it is asked after those that have",
        f"request {request_id}: model third answered in place of standard",
    ]


# --- What a request leaves with its models --------------------------------------------
#
# A request asks its models through the client a turn asks them through
# (`actio.catalog.asked_through`): what it takes of a model's budget is counted where a
# turn's is, and each try of a model is told to its breaker, and to its provider's wait.


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_what_a_request_takes_of_its_models_budget_is_counted_as_a_turns_is(
    gateway: Gateway, lineup: Any, clock: Any, budgets: Budgets, stream: bool
) -> None:
    """One request, and the tokens its provider counted, 12 read and 5 written, whether
    its answer comes whole or streamed."""
    lineup.add(
        "standard",
        TextDelta("Fine."),
        DONE,
        budget={"requests_a_minute": 10, "tokens_a_minute": 1000},
    )
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog)
    budget = budget_of(catalog, "standard")
    assert set((await taken(budgets, budget, clock.now)).values()) == {0}

    response = await opened.ask(streamed() if stream else asked())

    assert response.status_code == 200, response.text
    assert await taken(budgets, budget, clock.now) == {
        "requests a minute": 1,
        "tokens a minute": 17,
    }


async def test_a_wait_its_models_provider_names_refuses_the_next_request_for_now(
    gateway: Gateway, lineup: Any, clock: Any
) -> None:
    """A provider's 429 that names half a minute is noted by the request that met it, as
    a turn's is: until it is over the model has no budget left, and the next request is
    refused for now, for that long, without asking it."""
    model = lineup.add("standard", RateLimitedError("slow down", retry_after_s=30))
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog)
    own_wait = catalog.get("standard").own_wait
    assert own_wait.left(clock.now) is None

    first = await opened.ask(asked())
    second = await opened.ask(asked())

    assert first.status_code == 503
    assert own_wait.left(clock.now) == timedelta(seconds=30)
    assert (second.status_code, second.headers["retry-after"]) == (429, "30")
    assert len(model.requests) == 1


async def test_a_model_that_keeps_failing_requests_is_said_to_by_its_breaker(
    gateway: Gateway, lineup: Any, clock: Any
) -> None:
    """Each try a request makes of a model is recorded in its breaker, as a turn's is."""
    lineup.add("standard", ProviderUnavailableError("busy"))
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog)
    breaker = catalog.get("standard").breaker
    assert breaker.failing(clock.now) is None

    for _ in range(AT_LEAST):
        assert (await opened.ask(asked())).status_code == 503

    assert breaker.failing(clock.now) is not None


async def test_a_model_that_keeps_breaking_off_streams_is_said_to_by_its_breaker(
    gateway: Gateway, lineup: Any, clock: Any
) -> None:
    """Each try a streamed request makes is recorded too: here each broke off after its
    first word, so that each was answered as a stream, which ends in an error."""
    lineup.add("standard", TextDelta("Half an "), StreamInterruptedError("cut"))
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog)
    breaker = catalog.get("standard").breaker
    assert breaker.failing(clock.now) is None

    for _ in range(AT_LEAST):
        response = await opened.ask(asked(stream=True))
        assert response.status_code == 200
        assert "error" in events_of(response)[-1]

    assert breaker.failing(clock.now) is not None


# --- What is held, and what is counted ------------------------------------------------


@pytest.mark.parametrize(
    ("more", "longest", "given"),
    [
        ({}, LONGEST, LONGEST),
        ({"max_completion_tokens": 100}, LONGEST, 100),
        ({"max_tokens": 50}, LONGEST, 50),
        ({"max_completion_tokens": 100, "max_tokens": 50}, LONGEST, 100),
        ({"max_completion_tokens": 10_000}, LONGEST, LONGEST),
        ({"max_completion_tokens": 300}, 200, 200),
    ],
)
async def test_a_model_is_asked_for_no_longer_an_answer_than_its_own_longest_nor_the_requests(
    gateway: Gateway, lineup: Any, more: Any, longest: int, given: int
) -> None:
    model = lineup.add("standard", TextDelta("Fine."), DONE, max_output_tokens=longest)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(asked(**more))

    assert response.status_code == 200
    [request] = model.requests
    assert request.max_output_tokens == given


async def test_a_stand_in_is_asked_for_no_longer_an_answer_than_its_own_longest(
    gateway: Gateway, lineup: Any
) -> None:
    """Each model of the chain by its own: the credits are held for the asked model's
    longest answer, and a stand-in whose own is shorter is asked for its own."""
    deep = lineup.add(
        "deep", ProviderUnavailableError("busy"), then=["plain"], max_output_tokens=400
    )
    plain = lineup.add("plain", TextDelta("Fine."), DONE, max_output_tokens=100)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(asked(model="deep"))

    assert response.status_code == 200, response.text
    assert (
        [request.max_output_tokens for request in deep.requests],
        [request.max_output_tokens for request in plain.requests],
    ) == ([400], [100])


@pytest.mark.parametrize(("reported", "said"), [(4, 4), (40, 12)])
async def test_what_was_read_from_the_cache_is_said_and_never_more_than_was_read(
    gateway: Gateway, lineup: Any, db: AsyncSession, reported: int, said: int
) -> None:
    """As its row of the ledger has it: a provider that says more was read from its cache
    than was read at all is taken to mean all of it."""
    lineup.add(
        "standard",
        TextDelta("Fine."),
        Finish(
            FinishReason.STOP,
            Usage(input_tokens=12, output_tokens=5, cached_input_tokens=reported),
        ),
    )
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(asked())

    assert response.status_code == 200, response.text
    usage = response.json()["usage"]
    assert (usage["prompt_tokens"], usage["prompt_tokens_details"]) == (12, {"cached_tokens": said})
    [entry] = await ledger(db)
    assert (entry.input_tokens, entry.cached_input_tokens) == (12, said)


async def test_near_a_usage_limit_the_answer_is_cut_at_what_was_held(
    gateway: Gateway, lineup: Any
) -> None:
    """Fewer tokens than the request asked for, and the stand-in no more than that
    either, though its own longest answer is longer."""
    lineup.add("standard", ProviderUnavailableError("busy"), then=["roomy"])
    roomy = lineup.add("roomy", TextDelta("Short."), DONE, max_output_tokens=4_000)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog, session=200))

    response = await opened.ask(asked(max_completion_tokens=300))

    assert response.status_code == 200
    [request] = roomy.requests
    assert 16 <= request.max_output_tokens < 200


async def test_a_count_that_cant_be_right_is_no_count_and_the_request_is_counted_by_guess(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Its answer says the guess, as its row of the ledger does, and the log says what
    the server reported, in the request's line."""
    lineup.add(
        "standard",
        TextDelta("A spoke wrench."),
        Finish(FinishReason.STOP, Usage(input_tokens=-1, output_tokens=5)),
    )
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(asked("Name a tool."))

    request_id = server_ids.made[-1]
    read, written = prompt_tokens([User("Name a tool.")]), tokens_in("A spoke wrench.")
    assert response.json() == completion(
        request_id, created=clock.now, content="A spoke wrench.", read=read, written=written
    )
    [entry] = await ledger(db)
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (read, written, True)
    assert told(caplog, request_id) == [
        f"request {request_id}: its model's server reported counts that can't be right (read"
        " -1, 0 of that from its cache, wrote 5); it is counted by guess"
    ]


async def test_an_answer_its_server_counted_nothing_of_is_counted_by_guess(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any, db: AsyncSession
) -> None:
    lineup.add("standard", TextDelta("A spoke wrench."), Finish(FinishReason.STOP, None))
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(asked("Name a tool."))

    read, written = prompt_tokens([User("Name a tool.")]), tokens_in("A spoke wrench.")
    assert response.json() == completion(
        server_ids.made[-1],
        created=clock.now,
        content="A spoke wrench.",
        read=read,
        written=written,
    )
    [entry] = await ledger(db)
    assert (entry.credits, entry.estimated) == (read + written, True)
    assert await opened.session() == (read + written, 0)


async def test_an_answer_of_nothing_with_no_count_costs_nothing_and_says_zeros(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any, db: AsyncSession
) -> None:
    lineup.add("standard", Finish(FinishReason.STOP, None))
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(asked())

    assert response.json() == completion(
        server_ids.made[-1], created=clock.now, content="", read=0, written=0
    )
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)


FAILED: list[tuple[LLMError, int, str, str, str | None, str | None]] = [
    (
        ProviderUnavailableError("busy"),
        503,
        "service_unavailable_error",
        "The model's server can't be reached, or is too busy. Try again in a moment.",
        None,
        None,
    ),
    (
        ModelNotFoundError("scripted-standard"),
        503,
        "service_unavailable_error",
        "The model isn't on its server.",
        None,
        None,
    ),
    (
        TookTooLongError("slow"),
        504,
        "server_error",
        "The model took too long, and wrote no answer.",
        None,
        None,
    ),
    (
        StreamInterruptedError("cut"),
        502,
        "server_error",
        BROKE_OFF,
        None,
        None,
    ),
    (ProviderError("broken"), 502, "server_error", "The model's server failed.", None, None),
    (
        RequestRejectedError("no"),
        400,
        "invalid_request_error",
        "The model's server refused the request.",
        None,
        None,
    ),
    (
        ContextOverflowError("too long"),
        400,
        "invalid_request_error",
        "These messages are too long for the model. Send fewer, or shorter ones.",
        "context_length_exceeded",
        "messages",
    ),
]
"""Each row of the failures' table (`gateway.FAILED`), by an error that a model's client
raises for it: the status, the `type`, the words, the `code` and the `param` that a whole
answer is given for it."""

FAILURE = ("error", "status", "kind", "said", "code", "param")


@pytest.mark.parametrize(FAILURE, FAILED)
@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_a_model_that_failed_is_answered_by_its_code_and_costs_nothing(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
    error: LLMError,
    status: int,
    kind: str,
    said: str,
    code: str | None,
    param: str | None,
    stream: bool,
) -> None:
    """Before its first word, asked whole or streamed: the status and the JSON, never an
    event stream, the hold given back, and nothing counted, which is why an SDK may try
    it again by itself: no `x-should-retry`. The log says its kind and its code, never
    its text."""
    lineup.add("standard", error)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(streamed() if stream else asked())

    assert response.status_code == status
    assert response.headers["content-type"] == JSON
    assert "x-should-retry" not in response.headers
    assert response.json() == openais(said, kind=kind, code=code, param=param)
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)
    request_id = server_ids.made[-1]
    [line] = [m for m in told(caplog, request_id) if "the model failed" in m]
    assert line.startswith(f"request {request_id}: the model failed ({type(error).__name__}), and")


async def test_a_model_that_failed_after_some_words_costs_nothing_either(
    gateway: Gateway, lineup: Any, db: AsyncSession, server_ids: Any, caplog: Any
) -> None:
    lineup.add("standard", TextDelta("Half an "), StreamInterruptedError("cut"))
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(asked())

    request_id = server_ids.made[-1]
    assert response.status_code == 502
    assert "x-should-retry" not in response.headers
    assert "Half an" not in response.text
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)
    assert told(caplog, request_id) == [
        f"request {request_id}: the model failed (StreamInterruptedError), and it is answered"
        " as answer_interrupted"
    ]


async def test_an_answer_cut_at_its_servers_time_with_words_is_whole_and_counted_by_guess(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    lineup.add("standard", TextDelta("Half an answer"), TookTooLongError("over"))
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(asked("Go on."))

    request_id = server_ids.made[-1]
    read, written = prompt_tokens([User("Go on.")]), tokens_in("Half an answer")
    assert response.json() == completion(
        request_id,
        created=clock.now,
        content="Half an answer",
        read=read,
        written=written,
        finish_reason="length",
    )
    [entry] = await ledger(db)
    assert entry.estimated is True
    assert told(caplog, request_id) == [
        f"request {request_id}: model standard was still writing when its server's time for an"
        " answer was over, and the answer stops here"
    ]


@pytest.mark.parametrize(
    ("finish", "said"),
    [
        (Finish(FinishReason.LENGTH, Usage(input_tokens=40, output_tokens=5)), "length"),
        (Finish(FinishReason.LENGTH, Usage(input_tokens=4_000, output_tokens=96)), "length"),
        (
            Finish(FinishReason.CONTENT_FILTER, Usage(input_tokens=40, output_tokens=5)),
            "content_filter",
        ),
    ],
)
async def test_why_the_model_stopped_is_said_in_openais_words(
    gateway: Gateway, lineup: Any, finish: Finish, said: str
) -> None:
    """At its longest, and at the end of its window, which is `length` too."""
    lineup.add("standard", TextDelta("Cut"), finish)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(asked())

    assert response.json()["choices"][0]["finish_reason"] == said


# --- Refusals, and what they leave ----------------------------------------------------


async def test_a_request_no_model_has_budget_for_is_refused_for_now_before_its_credits(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    budgets: Budgets,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Before a usage limit too, which the plan's tiny session has reached for any
    request: `Retry-After`, the status's code, and nothing else of a turn's refusal.
    Nothing is held, counted, or taken from the budget."""
    model = lineup.add("standard", TextDelta("Never."), DONE, budget={"requests_a_minute": 10})
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog, session=10))
    budget = budget_of(catalog, "standard")
    await spend(budgets, budget, clock.now)
    [limit] = budget.buckets
    seconds = max(1, math.ceil(limit.period_ms * 1_000 // limit.size / 1_000_000))

    response = await opened.ask(asked())

    request_id = server_ids.made[-1]
    assert response.status_code == 429
    assert response.headers["retry-after"] == str(seconds)
    assert "x-should-retry" not in response.headers
    assert response.json() == openais(
        "This model can't take this request right now: this installation has reached a limit"
        f" of its models' providers. Try again in {seconds} seconds.",
        kind="rate_limit_error",
        code="rate_limit_exceeded",
    )
    assert model.requests == []
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)
    assert await taken(budgets, budget, clock.now) == {"requests a minute": limit.size}
    assert told(caplog, request_id) == [
        f"request {request_id}: no model has budget left for the request, which is refused for"
        f" about {seconds} s: standard for about {seconds} s (requests a minute)"
    ]


async def test_a_request_no_model_has_room_for_is_refused_for_now_when_its_provider_said_to_wait(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The lone model's room is smaller than the request by Actio's guess, which refuses
    nothing, and its provider said to wait 49 s, which does: OpenAI's error with
    `Retry-After`, the line by the request's id, and nothing held, counted, or sent to
    the model's server."""
    model = lineup.add("standard", TextDelta("Never."), DONE, tokens_a_minute=5)
    catalog = lineup.catalog()
    catalog.get("standard").own_wait.told(clock.now + timedelta(seconds=49))
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(asked())

    request_id = server_ids.made[-1]
    assert prompt_tokens([User("Name a bike part.")]) > 5  # what the test rests on
    assert response.status_code == 429
    assert response.headers["retry-after"] == "49"
    assert "x-should-retry" not in response.headers
    assert response.json() == openais(
        "This model can't take this request right now: this installation has reached a limit"
        " of its models' providers. Try again in 49 seconds.",
        kind="rate_limit_error",
        code="rate_limit_exceeded",
    )
    assert model.requests == []
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)
    assert told(caplog, request_id) == [
        f"request {request_id}: no model has budget left for the request, which is refused for"
        " about 49 s: standard for about 49 s (its provider's own wait)"
    ]


@pytest.mark.parametrize(
    ("seconds", "should_retry"),
    [(120, None), (121, "false")],
    ids=["two minutes, which an SDK waits out", "a second more, which none does"],
)
async def test_a_refusal_for_now_longer_than_an_sdk_waits_out_says_not_to_try_it_again(
    seconds: int,
    should_retry: str | None,
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    db: AsyncSession,
) -> None:
    """The lone model's provider said to wait, exactly so long by the test's clock. Up to
    the longest wait an SDK of OpenAI's waits out, the Python SDK's two minutes, the
    refusal says `Retry-After` alone, as a shorter one does; past it, `x-should-retry:
    false` beside it. Either way nothing is held or counted, and no model is asked."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    catalog = lineup.catalog()
    catalog.get("standard").own_wait.told(clock.now + timedelta(seconds=seconds))
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(asked())

    assert gateway_routes.SDKS_WAIT_AT_MOST_S == 120
    assert response.status_code == 429
    assert response.headers["retry-after"] == str(seconds)
    assert response.headers.get("x-should-retry") == should_retry
    assert response.json()["error"]["code"] == "rate_limit_exceeded"
    assert model.requests == []
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)


async def test_a_request_refused_for_a_providers_wait_says_first_that_the_budgets_were_unread(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The model has a budget, which can't be read where nothing listens, and its
    provider said to wait: by Actio's own count it has some left, and by its provider's
    word none, so the request is refused for now. The log says, by the request's id,
    that the budgets couldn't be read, then the refusal, as a turn's start does."""
    monkeypatch.setattr(actio.app, "open_resources", budgets_away)
    model = lineup.add("standard", TextDelta("Never."), DONE, budget={"requests_a_minute": 10})
    catalog = lineup.catalog()
    catalog.get("standard").own_wait.told(clock.now + timedelta(seconds=49))
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(asked())

    request_id = server_ids.made[-1]
    assert response.status_code == 429
    assert response.headers["retry-after"] == "49"
    assert model.requests == []
    assert told(caplog, request_id) == [
        f"request {request_id}: the models' budgets couldn't be read (ConnectionError), and by"
        " Actio's own count each is taken to have some left",
        f"request {request_id}: no model has budget left for the request, which is refused for"
        " about 49 s: standard for about 49 s (its provider's own wait)",
    ]


async def test_a_request_that_runs_with_the_budgets_unread_says_so_by_its_id(
    gateway: Gateway,
    lineup: Any,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The model has a budget, which can't be read where nothing listens, and no
    provider said to wait: the request is answered, and the first thing the log says of
    it, by its id, is that the budgets couldn't be read, in the words a refused one's
    says it in."""
    monkeypatch.setattr(actio.app, "open_resources", budgets_away)
    lineup.add("standard", TextDelta("Fine."), DONE, budget={"requests_a_minute": 10})
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(asked())

    assert response.status_code == 200, response.text
    request_id = uuid.UUID(response.json()["id"].removeprefix("chatcmpl-"))
    assert told(caplog, request_id)[:1] == [
        f"request {request_id}: the models' budgets couldn't be read (ConnectionError), and by"
        " Actio's own count each is taken to have some left"
    ]


async def test_a_request_larger_than_the_plan_allows_is_refused_for_good_and_asks_no_model(
    gateway: Gateway, lineup: Any, clock: Any, budgets: Budgets, db: AsyncSession
) -> None:
    """`insufficient_quota`, which OpenAI's SDKs are told not to try again: no
    `Retry-After`, since waiting changes nothing. No model's budget is touched."""
    model = lineup.add("standard", TextDelta("Never."), DONE, budget={"requests_a_minute": 10})
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog, session=10))

    response = await opened.ask(asked())

    assert response.status_code == 429
    assert response.headers["x-should-retry"] == "false"
    assert "retry-after" not in response.headers
    assert response.json() == openais(
        "This request alone needs more than the plan of this key's account allows in a session.",
        kind="rate_limit_error",
        code="insufficient_quota",
    )
    assert model.requests == []
    assert await ledger(db) == []
    assert await taken(budgets, budget_of(catalog, "standard"), clock.now) == {
        "requests a minute": 0
    }


async def test_a_usage_limit_reached_says_when_it_starts_over_and_not_to_try_before(
    gateway: Gateway, lineup: Any, db: AsyncSession
) -> None:
    """The first request is admitted with less room for its answer than it asked for,
    and uses up the session; the second is refused until the session starts over."""
    model = lineup.add("standard", TextDelta("Long."), Finish(FinishReason.STOP, Usage(100, 100)))
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog, session=200))

    first = await opened.ask(asked(max_completion_tokens=300))
    second = await opened.ask(asked())

    assert first.status_code == 200
    [request] = model.requests
    assert request.max_output_tokens < 200
    assert second.status_code == 429
    assert (second.headers["retry-after"], second.headers["x-should-retry"]) == ("18000", "false")
    assert second.json() == openais(
        "The usage limit of this key's account is reached for this session. It resets in 5 hours.",
        kind="rate_limit_error",
        code="insufficient_quota",
    )
    assert len(await ledger(db)) == 1


async def test_usage_that_cant_be_counted_is_a_503_and_asks_no_model(
    gateway: Gateway, lineup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = lineup.add("standard", TextDelta("Never."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    async def away(*_args: Any, **_kwargs: Any) -> None:
        raise ValkeyConnectionError("Connection refused")

    monkeypatch.setattr(ValkeyQuota, "reserve", away)

    response = await opened.ask(asked())

    assert response.status_code == 503
    assert response.json() == openais(
        "Usage can't be counted right now. Try again in a moment.",
        kind="service_unavailable_error",
        code=None,
    )
    assert model.requests == []


# --- The record of a request ----------------------------------------------------------


async def test_the_ledgers_row_is_there_with_its_note_before_the_counters_are_told(
    gateway: Gateway, lineup: Any, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In one transaction, committed before the settle; the note is taken away after."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    seen: list[tuple[int, int]] = []
    settle = UsageLimits.settle

    async def looking_first(limits: UsageLimits, *args: Any, **kwargs: Any) -> Any:
        seen.append((await count(db, UsageEntry), await count(db, Uncounted)))
        return await settle(limits, *args, **kwargs)

    monkeypatch.setattr(UsageLimits, "settle", looking_first)

    response = await opened.ask(asked())

    assert response.status_code == 200
    assert seen == [(1, 1)]
    assert await count(db, Uncounted) == 0


async def test_an_answer_whose_settle_valkey_missed_is_given_and_left_noted_for_the_worker(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    server_ids: Any,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    async def away(*_args: Any, **_kwargs: Any) -> None:
        raise ValkeyConnectionError("Connection refused")

    monkeypatch.setattr(ValkeyQuota, "settle", away)

    response = await opened.ask(asked())

    request_id = server_ids.made[-1]
    assert response.status_code == 200
    assert response.json()["choices"][0]["message"]["content"] == "Fine."
    [entry] = await ledger(db)
    assert (entry.reservation_id, entry.credits) == (request_id, 17)
    noted = await db.scalars(select(Uncounted.reservation_id))
    assert list(noted) == [request_id]
    assert "couldn't be settled in Valkey" in caplog.text


async def test_an_answer_whose_row_cant_be_written_is_not_given_and_its_hold_is_given_back(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    server_ids: Any,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An answer never leaves uncounted. Nor is it added to its key's sums, which are
    written with the row (ADR 0041)."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    def cannot_write(*_args: Any, **_kwargs: Any) -> int:
        raise OperationalError("INSERT INTO usage_ledger", None, OSError("connection lost"))

    monkeypatch.setattr(UsageLimits, "record", cannot_write)

    response = await opened.ask(asked())

    request_id = server_ids.made[-1]
    assert response.status_code == 503
    assert response.json() == openais(
        "Usage can't be counted right now. Try again in a moment.",
        kind="service_unavailable_error",
        code=None,
    )
    assert "Fine." not in response.text
    assert await ledger(db) == []
    assert list((await sums(db)).values()) == [(0, 0)]
    assert await opened.session() == (0, 0)
    assert told(caplog, request_id) == [
        f"request {request_id}: what it used couldn't be recorded (OperationalError)"
    ]


async def test_a_streamed_answer_of_no_piece_whose_row_cant_be_written_is_the_503_of_a_whole_one(
    gateway: Gateway, lineup: Any, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing of a stream was sent, so nothing has left: the status and the JSON of a
    whole answer, never a stream that holds the error alone."""
    lineup.add("standard", DONE)  # no piece, and tokens to count
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    def cannot_write(*_args: Any, **_kwargs: Any) -> int:
        raise OperationalError("INSERT INTO usage_ledger", None, OSError("connection lost"))

    monkeypatch.setattr(UsageLimits, "record", cannot_write)

    response = await opened.ask(streamed())

    assert response.status_code == 503
    assert response.headers["content-type"] == JSON
    assert response.json() == openais(
        "Usage can't be counted right now. Try again in a moment.",
        kind="service_unavailable_error",
        code=None,
    )
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)


async def test_no_connection_to_the_database_is_held_while_the_model_writes(
    gateway: Gateway, lineup: Any, resources_opened: list[Resources]
) -> None:
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half "), hold, TextDelta("and the rest."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    pools: list[QueuePool] = []
    for resources in resources_opened:
        pool = resources.engine.pool
        assert isinstance(pool, QueuePool)
        pools.append(pool)
    assert len(pools) == 2

    asking = opened.asking(asked())
    try:
        await held(model)
        held_meanwhile = [pool.checkedout() for pool in pools]
    finally:
        hold.set()
    response = await ended(asking)

    assert held_meanwhile == [0, 0]
    assert response.json()["choices"][0]["message"]["content"] == "Half and the rest."


async def test_a_request_whose_session_cant_be_given_back_holds_no_credits_and_asks_no_model(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Between the hold and the model, the request's database session is committed, and a
    database that is gone by then fails that: the request never started, and its hold is
    given back at once, where it would otherwise stay until it runs out by itself."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    reserve = UsageLimits.reserve
    held: list[int] = []

    async def reserve_and_lose_the_database(
        self: UsageLimits, session: AsyncSession, *args: Any, **kwargs: Any
    ) -> Any:
        reserved = await reserve(self, session, *args, **kwargs)
        held.append((await opened.session())[1])

        async def lost() -> None:
            raise OperationalError("COMMIT", None, OSError("connection lost"))

        # The commit that follows the hold, of this request's session alone.
        monkeypatch.setattr(session, "commit", lost)
        return reserved

    monkeypatch.setattr(UsageLimits, "reserve", reserve_and_lose_the_database)

    with pytest.raises(OperationalError):
        await opened.ask(asked())

    # Something was held, so that its being given back says something.
    assert len(held) == 1
    assert held[0] > 0
    assert await opened.session() == (0, 0)
    assert await ledger(db) == []
    assert model.requests == []
    assert named("request-") == []


async def test_the_hold_on_a_requests_credits_is_renewed_while_it_waits_at_a_gate(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Behind another account's answer, for three minutes of the test's clock: a hold
    lasts one, and the request's is renewed, as a turn's is, and still there."""
    monkeypatch.setattr(relay, "RENEWED_EVERY", timedelta(milliseconds=10))
    renewed: list[datetime] = []
    extend = UsageLimits.extend

    async def noting(limits: UsageLimits, *args: Any, now: datetime, **kwargs: Any) -> None:
        await extend(limits, *args, now=now, **kwargs)
        renewed.append(now)

    monkeypatch.setattr(UsageLimits, "extend", noting)
    gate = Gate(1)
    lineup.add("standard", TextDelta("At last."), DONE, gate=gate)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    passed, go = asyncio.Event(), asyncio.Event()
    holding = asyncio.create_task(holding_a_place(gate, passed, go))
    await asyncio.wait_for(passed.wait(), PATIENCE_S)

    asking = opened.asking(asked())
    try:
        await until(lambda: gate.waiting == 1)
        at_first = await opened.session()
        for _ in range(4):  # in steps shorter than a hold lasts
            clock.advance(seconds=45)
            await until(lambda: clock.now in renewed)
        after_three_minutes = await opened.session()
    finally:
        go.set()
    response = await ended(asking)
    await asyncio.wait_for(holding, PATIENCE_S)

    assert at_first[1] > 0
    assert after_three_minutes == at_first
    assert response.status_code == 200
    request_id = server_ids.made[-1]
    assert f"request {request_id}: waited 180.0 s for the model's server" in told(
        caplog, request_id
    )


# --- A shutdown, and a mistake of Actio's own -----------------------------------------


async def keyed(browser: httpx.AsyncClient, db: AsyncSession) -> str:
    """Sign up in `browser`, put the account on `dev` and make a key there, then leave
    the browser without its cookie: the key."""
    assert (await browser.post("/api/account", json=DENIZ)).status_code == 201
    await accounts.put_on_plan(db, email=DENIZ["email"], plan="dev")
    await db.commit()
    made = await browser.post("/api/keys", json=making("Script"))
    assert made.status_code == 201, made.text
    browser.cookies.clear()
    key: str = made.json()["key"]
    return key


async def test_a_shutdown_ends_a_request_that_is_being_answered_as_a_503_that_costs_nothing(
    open_app: Any,
    settings: Settings,
    migrated: str,
    lineup: Any,
    plans_with: Any,
    db: AsyncSession,
) -> None:
    """After the runner's grace, none here. The app leaves no task of it behind, and adds
    nothing to the key's sums."""
    assert migrated
    never = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half an "), never, DONE)
    plans = plans_with(plans=DEV, models=lineup.names)
    async with (
        asyncio.timeout(PATIENCE_S),
        open_app(settings, catalog=lineup.catalog(), plans=plans) as program,
    ):
        key = await keyed(program, db)
        asking = asyncio.create_task(program.post(COMPLETIONS, json=asked(), headers=bearer(key)))
        await held(model)
        # Leaving the block is the shutdown.
    response = await ended(asking)

    assert response.status_code == 503
    assert response.json() == openais(
        "This server is stopping, and the answer wasn't finished. Try again in a moment.",
        kind="service_unavailable_error",
        code=None,
    )
    assert model.closed.is_set()
    assert await ledger(db) == []
    assert list((await sums(db)).values()) == [(0, 0)]
    assert [named(prefix) for prefix in ("request-", "hang-up-", "hold-")] == [[], [], []]


async def test_a_request_a_shutdown_had_to_cut_off_is_answered_503_all_the_same(
    open_app: Any,
    settings: Settings,
    migrated: str,
    lineup: Any,
    plans_with: Any,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Halted at the shutdown, it can't give its hold back, as with a Valkey that doesn't
    answer, and once the runner has waited for its last words it cuts the request off:
    its program is answered as after any shutdown, and no task is left behind."""
    assert migrated
    monkeypatch.setattr(running, "LAST_WORDS", timedelta(milliseconds=50))

    async def never_answers(*_args: Any, **_kwargs: Any) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(UsageLimits, "release", never_answers)
    never = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half an "), never, DONE)
    plans = plans_with(plans=DEV, models=lineup.names)
    async with (
        asyncio.timeout(PATIENCE_S),
        open_app(settings, catalog=lineup.catalog(), plans=plans) as program,
    ):
        key = await keyed(program, db)
        asking = asyncio.create_task(program.post(COMPLETIONS, json=asked(), headers=bearer(key)))
        await held(model)
        # Leaving the block is the shutdown.
    response = await ended(asking)

    assert response.status_code == 503
    assert response.json() == openais(
        "This server is stopping, and the answer wasn't finished. Try again in a moment.",
        kind="service_unavailable_error",
        code=None,
    )
    assert model.closed.is_set()
    assert await ledger(db) == []
    assert [named(prefix) for prefix in ("request-", "hang-up-", "hold-")] == [[], [], []]


async def test_a_mistake_of_actios_own_reaches_the_route_once_and_costs_nothing(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Raised by the route, whose server logs it with its trace: not by the runner too."""
    lineup.add("standard", TextDelta("Half an "), RuntimeError("something of Actio's own"))
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    with pytest.raises(RuntimeError, match="something of Actio's own"):
        await opened.ask(asked())

    assert "it ended with an error" not in caplog.text
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)
    assert named("request-") == []


async def test_a_mistake_of_actios_own_is_answered_500_in_openais_form_that_says_nothing_of_it(
    gateway: Gateway, lineup: Any
) -> None:
    """What its program gets of it, raised by the route: the app's answer to an exception
    nobody caught, before it goes on out to the server. The program's client lets a
    mistake of the app's out as the response a program would get, instead of raising it
    into the test."""
    lineup.add("standard", TextDelta("Half an "), RuntimeError("something of Actio's own"))
    opened = await gateway.opened(lineup.catalog())
    served = opened.program._transport
    assert isinstance(served, httpx.ASGITransport)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=served.app, raise_app_exceptions=False),
        base_url=gateway.settings.public_url,
    ) as program:
        response = await asyncio.wait_for(
            program.post(COMPLETIONS, json=asked(), headers=bearer(opened.key)), PATIENCE_S
        )

    assert response.status_code == 500
    assert response.headers["content-type"] == JSON
    assert response.json() == openais(NOT_CAUGHT, kind="server_error", code=None)
    for kept_out in ("something of Actio's own", "RuntimeError"):
        assert kept_out not in response.text


async def test_a_request_runs_under_its_own_names_and_leaves_no_task_behind(
    gateway: Gateway, lineup: Any, server_ids: Any
) -> None:
    """While its model writes: the runner's task, a request's and no turn's, the task
    that listens for its program's hang-up, and the one that renews its hold. None of
    them once it is answered."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half "), hold, TextDelta("and the rest."), DONE)
    opened = await gateway.opened(lineup.catalog())
    kinds = ("request-", "hang-up-", "hold-", "turn-")

    asking = opened.asking(asked())
    try:
        await held(model)
        request_id = server_ids.made[-1]
        meanwhile = [[task.get_name() for task in named(kind)] for kind in kinds]
    finally:
        hold.set()
    response = await ended(asking)

    assert response.status_code == 200, response.text
    assert meanwhile == [
        [f"request-{request_id}"],
        [f"hang-up-{request_id}"],
        [f"hold-{request_id}"],
        [],
    ]
    assert [named(kind) for kind in kinds] == [[], [], [], []]


async def test_the_wait_for_an_answer_leaves_nothing_listening_for_a_hang_up() -> None:
    """Whatever the connection does once the answer is in: here it says nothing more,
    ever, where a web server says that it closed once the response was sent."""

    async def says_nothing() -> Any:
        await asyncio.Event().wait()

    outcome: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
    request_id = new_id()
    waiting = asyncio.create_task(
        gateway_routes._answered_or_gone(outcome, says_nothing, TurnRunner(), request_id)
    )
    await until(
        lambda: [task.get_name() for task in named("hang-up-")] == [f"hang-up-{request_id}"]
    )

    outcome.set_result("an answer")
    gone = await asyncio.wait_for(waiting, PATIENCE_S)

    assert gone is False
    assert named("hang-up-") == []


@pytest.mark.parametrize("by", ["its task", "a scope around it"])
async def test_a_request_cancelled_from_outside_gives_its_hold_back_and_costs_nothing(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    resources_opened: list[Resources],
    db: AsyncSession,
    by: str,
) -> None:
    """Not by its `Halt`: by its task's cancellation, as the runner cuts off a request
    that a shutdown couldn't end in time, or by a cancel scope around it, as a caller's
    time limit is, which cancels again at every wait that isn't shielded. Either way it
    ends as a shutdown's does: its model's stream closed, nothing counted, though it had
    written something, and its hold given back at once."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half an "), hold, DONE)
    catalog = lineup.catalog()
    plans = gateway.limited(catalog)
    opened = await gateway.opened(catalog, plans=plans)
    resources = resources_opened[-1]
    usage = UsageLimits(resources.quota, plans)
    me = uuid.UUID((await opened.browser.get("/api/me")).json()["id"])
    request_id = new_id()
    reserved = await usage.reserve(
        db,
        Account(me, is_guest=False, own_plan="dev"),
        request_id,
        key_id=None,
        model="standard",
        prompt_tokens=10,
        max_output_tokens=LONGEST,
        hold_for=relay.HELD_FOR,
        now=clock.now,
    )
    await db.commit()
    held_before = (await opened.session())[1]
    offered = catalog.get("standard")
    asking = [Asking(offered, ChatRequest(model=offered.model, messages=[User("Hello.")]))]
    scope = anyio.CancelScope()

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
            )

    task = asyncio.create_task(relayed())
    await held(model)
    if by == "its task":
        task.cancel()
    else:
        scope.cancel()
    await asyncio.wait({task}, timeout=PATIENCE_S)

    assert held_before > 0
    assert task.done()
    assert task.cancelled() is (by == "its task")
    assert model.closed.is_set()
    assert await opened.session() == (0, 0)
    assert await ledger(db) == []
    assert named("hold-") == []


# --- A chat completion, streamed -----------------------------------------------------
#
# With `stream: true` the answer comes as OpenAI's API streams one, from its first piece
# on (ADR 0036). In process a response comes back whole: a test looks at its bytes
# afterwards, and what takes a connection that closes is `test_turns_live.py`'s. A test
# that has to hold the program's side, its reading or its hang-up, calls the app as
# ASGI, by hand (`bare`).


async def test_a_stream_whose_model_is_silent_is_sent_its_chunks_and_nothing_else(
    gateway: Gateway, lineup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Held after its first piece for 150 ms of real time, where a turn's reader is sent
    the line that keeps a silent connection open after 30 ms, and every 30 ms after it,
    the turn's events being looked at every 10 ms: the stream is its chunks, then
    `[DONE]`. This catches the turn's way of streaming given to the gateway; it can't
    catch a keep-alive of the gateway's own that waits longer than 150 ms."""
    monkeypatch.setattr(turn_events, "TICK", timedelta(milliseconds=10))
    monkeypatch.setattr(turn_routes, "KEEP_ALIVE_AFTER", timedelta(milliseconds=30))
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half "), hold, TextDelta("an answer."), DONE)
    opened = await gateway.opened(lineup.catalog())

    asking = opened.asking(streamed())
    await held(model)
    await asyncio.sleep(0.15)
    hold.set()
    response = await ended(asking)

    assert response.status_code == 200, response.text
    assert "keep-alive" not in response.text
    events = events_of(response)
    assert joined(events, "content") == "Half an answer."
    assert events[-1] == "[DONE]"


async def test_a_streamed_answer_is_openais_chunks_one_for_each_piece_and_counted_as_ever(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any, db: AsyncSession
) -> None:
    """The bytes exactly: the same id, moment and model in every chunk, the role first,
    each piece in a chunk of its own, the last chunk's reason, and `[DONE]`; as an event
    stream that a proxy passes on as it comes. Its row of the ledger is the request's, by
    the provider's count, and noted as counted."""
    lineup.add(
        "standard", TextDelta("A chain, "), TextDelta("a crank "), TextDelta("a bell."), DONE
    )
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(streamed("Name three bike parts."))

    request_id = server_ids.made[-1]
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == STREAM
    assert (response.headers["cache-control"], response.headers["x-accel-buffering"]) == (
        "no-store",
        "no",
    )
    assert "x-vercel-ai-ui-message-stream" not in response.headers
    of = partial(chunk, request_id, clock.now)
    assert response.text == as_sent(
        of({"role": "assistant", "content": ""}),
        of({"content": "A chain, "}),
        of({"content": "a crank "}),
        of({"content": "a bell."}),
        of({}, finish_reason="stop"),
        "[DONE]",
    )
    [entry] = await ledger(db)
    assert (entry.reservation_id, entry.model, entry.credits, entry.estimated) == (
        request_id,
        "standard",
        17,
        False,
    )
    assert await count(db, Uncounted) == 0
    assert await opened.session() == (17, 0)


@pytest.mark.parametrize(
    ("finish", "words", "counts"),
    [
        (DONE, "Fine.", (12, 0, 5)),
        (
            Finish(
                FinishReason.STOP, Usage(input_tokens=12, output_tokens=5, cached_input_tokens=40)
            ),
            "Fine.",
            (12, 12, 5),
        ),
        (
            Finish(FinishReason.STOP, None),
            "A spoke wrench.",
            (prompt_tokens([User("Name a bike part.")]), 0, tokens_in("A spoke wrench.")),
        ),
    ],
    ids=["its provider's count", "more from the cache than read", "a guess"],
)
async def test_the_usage_asked_for_is_in_every_chunk_and_after_the_last_the_ledgers_numbers(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    db: AsyncSession,
    finish: Finish,
    words: str,
    counts: tuple[int, int, int],
) -> None:
    """`null` in each chunk of the answer, and one more chunk after the last, with no
    choice, says the tokens its row of the ledger counts."""
    lineup.add("standard", TextDelta(words), finish)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(streamed(**WITH_USAGE))

    request_id = server_ids.made[-1]
    read, cached, written = counts
    of = partial(chunk, request_id, clock.now)
    assert events_of(response) == [
        of({"role": "assistant", "content": ""}, usage=None),
        of({"content": words}, usage=None),
        of({}, finish_reason="stop", usage=None),
        of(
            None,
            usage={
                "prompt_tokens": read,
                "completion_tokens": written,
                "total_tokens": read + written,
                "prompt_tokens_details": {"cached_tokens": cached},
            },
        ),
        "[DONE]",
    ]
    [entry] = await ledger(db)
    assert (entry.input_tokens, entry.cached_input_tokens, entry.output_tokens) == counts


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"stream_options": {"include_usage": False}},
        {"stream_options": {}},
        {"stream_options": None},
    ],
    ids=["left out", "false", "empty", "null"],
)
async def test_a_stream_not_asked_for_its_usage_has_no_usage_and_a_choice_in_every_chunk(
    gateway: Gateway, lineup: Any, options: Any
) -> None:
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(streamed(**options))

    chunks = events_of(response)[:-1]
    assert len(chunks) == 3
    for each in chunks:
        assert "usage" not in each
        assert len(each["choices"]) == 1


@pytest.mark.parametrize(
    "more",
    [
        {"stream_options": {"include_usage": True}},
        {"stream": False, "stream_options": {"include_usage": True}},
        {"stream": None, "stream_options": {"include_usage": True, "include_obfuscation": True}},
        {"stream": False, "stream_options": None},
    ],
    ids=["stream left out", "stream false", "stream null, and a member of its own", "null"],
)
async def test_stream_options_change_nothing_of_a_whole_answer(
    gateway: Gateway, lineup: Any, server_ids: Any, more: Any
) -> None:
    """Byte for byte, but for the request's own id."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())

    plain = await opened.ask(asked())
    plain_id = server_ids.made[-1]
    with_options = await opened.ask(asked(**more))
    options_id = server_ids.made[-1]

    assert with_options.headers["content-type"] == JSON
    assert with_options.text.replace(str(options_id), "ID") == plain.text.replace(
        str(plain_id), "ID"
    )


async def test_a_thought_and_words_are_streamed_piece_by_piece_as_they_are_stored(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any
) -> None:
    """In the order written, a model that goes back and forth included, each piece in a
    chunk of its own, its text as it can be stored, and none for an empty piece: joined,
    they are what the whole answer says, for the same script."""
    script = [
        ReasoningDelta("Two "),
        ReasoningDelta("and two."),
        TextDelta(""),
        TextDelta("Fo\x00ur"),
        ReasoningDelta(" Or so."),
        TextDelta(", I think."),
        DONE,
    ]
    model = lineup.add("standard", *script, thinking=True)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(streamed("2+2?", reasoning_effort="low"))
    request_id = server_ids.made[-1]
    whole = await opened.ask(asked("2+2?", reasoning_effort="low"))

    assert [request.thinking for request in model.requests] == [True, True]

    of = partial(chunk, request_id, clock.now)
    events = events_of(response)
    assert events == [
        of({"role": "assistant", "content": ""}),
        of({"reasoning": "Two "}),
        of({"reasoning": "and two."}),
        of({"content": "Fo�ur"}),
        of({"reasoning": " Or so."}),
        of({"content": ", I think."}),
        of({}, finish_reason="stop"),
        "[DONE]",
    ]
    message = whole.json()["choices"][0]["message"]
    assert (joined(events, "content"), joined(events, "reasoning")) == (
        message["content"],
        message["reasoning"],
    )


async def test_a_streamed_answer_by_a_stand_in_names_it_in_every_chunk_at_the_asked_models_price(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any, db: AsyncSession
) -> None:
    """The asked model failed before its first word: the one asked in its place is
    streamed, and the ledger's row is the asked model's, at its price."""
    lineup.add("deep", ProviderUnavailableError("busy"), then=["plain"])
    lineup.add("plain", TextDelta("From the "), TextDelta("stand-in."), DONE)
    catalog = lineup.catalog()
    plans = gateway.limited(
        catalog,
        prices={
            "deep": {"input": 2_000_000, "output": 2_000_000},
            "plain": {"input": 0, "output": 0},
        },
    )
    opened = await gateway.opened(catalog, plans=plans)

    response = await opened.ask(streamed(model="deep"))

    of = partial(chunk, server_ids.made[-1], clock.now, model="plain")
    assert events_of(response) == [
        of({"role": "assistant", "content": ""}),
        of({"content": "From the "}),
        of({"content": "stand-in."}),
        of({}, finish_reason="stop"),
        "[DONE]",
    ]
    [entry] = await ledger(db)
    assert (entry.model, entry.credits) == ("deep", 34)


async def test_a_stand_in_that_writes_nothing_is_named_in_the_stream_all_the_same(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any
) -> None:
    """No piece ever said who writes: the ending does, and both chunks name the model
    that answered in the asked one's place."""
    lineup.add("deep", ProviderUnavailableError("busy"), then=["plain"])
    lineup.add("plain", Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=0)))
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(streamed(model="deep"))

    of = partial(chunk, server_ids.made[-1], clock.now, model="plain")
    assert events_of(response) == [
        of({"role": "assistant", "content": ""}),
        of({}, finish_reason="stop"),
        "[DONE]",
    ]


async def test_a_streams_text_is_sent_as_it_is_never_escaped_to_ascii(
    gateway: Gateway, lineup: Any
) -> None:
    """As a turn's stream writes it: the bytes are the text's own, in UTF-8."""
    lineup.add("standard", TextDelta("Zürich, 北京 "), ReasoningDelta("naïve"), DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(streamed())

    assert '"content":"Zürich, 北京 "'.encode() in response.content
    assert '"reasoning":"naïve"'.encode() in response.content
    assert b"\\u" not in response.content


@pytest.mark.parametrize(
    ("more", "usage"),
    [
        ({}, {}),
        (
            WITH_USAGE,
            {
                "usage": {
                    "prompt_tokens": 12,
                    "completion_tokens": 0,
                    "total_tokens": 12,
                    "prompt_tokens_details": {"cached_tokens": 0},
                }
            },
        ),
    ],
    ids=["without its usage", "with it"],
)
async def test_an_answer_of_no_words_is_a_stream_all_the_same(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any, more: Any, usage: Any
) -> None:
    """The model wrote nothing, and finished: no piece ever began the stream, and it is
    one when the request is over: the first chunk, the last, the usage if asked for, and
    `[DONE]`."""
    lineup.add("standard", Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=0)))
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(streamed(**more))

    of = partial(chunk, server_ids.made[-1], clock.now)
    each: dict[str, Any] = {"usage": None} if usage else {}
    assert events_of(response) == [
        of({"role": "assistant", "content": ""}, **each),
        of({}, finish_reason="stop", **each),
        *([of(None, **usage)] if usage else []),
        "[DONE]",
    ]


@pytest.mark.parametrize(
    ("script", "said", "estimated"),
    [
        ((TextDelta("Cut"), DONE), "stop", False),
        ((TextDelta("Cut"), Finish(FinishReason.LENGTH, Usage(40, 5))), "length", False),
        (
            (TextDelta("Cut"), Finish(FinishReason.CONTENT_FILTER, Usage(40, 5))),
            "content_filter",
            False,
        ),
        ((TextDelta("Cut"), Finish(FinishReason.LENGTH, Usage(4_000, 96))), "length", False),
        ((TextDelta("Half an answer"), TookTooLongError("over")), "length", True),
    ],
    ids=["stop", "at its longest", "its provider's filter", "the end of the window", "time"],
)
async def test_the_last_chunk_says_why_the_model_stopped_in_openais_words(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    script: tuple[Any, ...],
    said: str,
    estimated: bool,
) -> None:
    """The answer cut at its server's time for a whole answer, with something written,
    is counted by guess."""
    lineup.add("standard", *script)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(streamed())

    *_, last, done = events_of(response)
    assert done == "[DONE]"
    assert last["choices"] == [{"index": 0, "delta": {}, "logprobs": None, "finish_reason": said}]
    [entry] = await ledger(db)
    assert entry.estimated is estimated


def _refusal_case(lineup: Any, why: str) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    """The model a refusal is met with, the members a request is refused for, and what
    the plans that refuse it say beside the gateway's own."""
    model = lineup.add(
        "standard",
        TextDelta("Never."),
        DONE,
        state="unreachable" if why == "none ready" else "ready",
        budget={"requests_a_minute": 10},
    )
    members: dict[str, dict[str, Any]] = {
        "a member refused by name": {"n": 2},
        "a body of the wrong form": {"temperature": 9},
        "a model nobody offers": {"model": "zeppelin"},
        "reasoning of a model that can't": {"reasoning_effort": "low"},
    }
    return model, members.get(why, {}), {"session": 10} if why == "a usage limit" else {}


@pytest.mark.parametrize(
    "why",
    [
        "a member refused by name",
        "a body of the wrong form",
        "a model nobody offers",
        "none ready",
        "reasoning of a model that can't",
        "refused for now",
        "a usage limit",
    ],
)
async def test_a_refusal_before_a_model_is_asked_is_the_same_streamed_and_leaves_nothing(
    gateway: Gateway, lineup: Any, clock: Any, budgets: Budgets, db: AsyncSession, why: str
) -> None:
    """The status, the JSON and the headers a whole answer is refused with, never an
    event stream: nothing held, counted, or taken from the model's budget."""
    model, more, limits = _refusal_case(lineup, why)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog, **limits))
    budget = budget_of(catalog, "standard")
    if why == "refused for now":
        await spend(budgets, budget, clock.now)
    before = await taken(budgets, budget, clock.now)

    whole = await opened.ask(asked(**more))
    stream = await opened.ask(streamed(**more, **WITH_USAGE))

    assert whole.status_code in (400, 404, 429, 503), whole.text
    assert (stream.status_code, stream.headers["content-type"]) == (whole.status_code, JSON)
    assert stream.json() == whole.json()
    for header in ("retry-after", "x-should-retry"):
        assert stream.headers.get(header) == whole.headers.get(header), header
    assert model.requests == []
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)
    assert await taken(budgets, budget, clock.now) == before


@pytest.mark.parametrize(
    ("error", "kind", "said", "code", "param"),
    [
        (error, kind, said, code, param)
        for error, _, kind, said, code, param in FAILED
        # Still writing at its server's time, an answer with words is one cut there.
        if not isinstance(error, TookTooLongError)
    ],
)
async def test_a_model_that_fails_after_a_piece_ends_its_stream_with_the_error_alone(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    db: AsyncSession,
    error: LLMError,
    kind: str,
    said: str,
    code: str | None,
    param: str | None,
) -> None:
    """200, the pieces, then the one error a whole answer would have been given, its
    status's type with its words, code and param, as the last event: no last chunk, no
    usage, though asked for, and no `[DONE]`. Nothing is counted, and the hold is given
    back."""
    lineup.add("standard", TextDelta("Half an "), error)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(streamed(**WITH_USAGE))

    of = partial(chunk, server_ids.made[-1], clock.now, usage=None)
    assert response.status_code == 200
    assert events_of(response) == [
        of({"role": "assistant", "content": ""}),
        of({"content": "Half an "}),
        openais(said, kind=kind, code=code, param=param),
    ]
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)
    assert [named(prefix) for prefix in ("request-", "hang-up-", "hold-")] == [[], [], []]


async def test_a_request_that_handed_a_piece_on_is_a_stream_however_late_the_route_looks(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Whether a request is answered as a stream goes by whether a piece was handed on,
    never by how far the request had come when the route looked. Here it is over by then,
    its model having failed after a piece: it is the stream it would have been, the error
    its last event, and not that error's status, which a request is given only while no
    piece was handed on."""
    lineup.add("standard", TextDelta("Half an "), StreamInterruptedError("cut"))
    opened = await gateway.opened(lineup.catalog())
    waited = gateway_routes._answered_or_gone

    async def late(outcome: Any, *more: Any, **named_more: Any) -> bool:
        gone = await waited(outcome, *more, **named_more)
        await asyncio.wait({outcome})  # the route looks only once the request is over
        return gone

    monkeypatch.setattr(gateway_routes, "_answered_or_gone", late)

    response = await asyncio.wait_for(opened.ask(streamed()), PATIENCE_S)

    of = partial(chunk, server_ids.made[-1], clock.now)
    assert response.status_code == 200
    assert events_of(response) == [
        of({"role": "assistant", "content": ""}),
        of({"content": "Half an "}),
        openais(
            BROKE_OFF,
            kind="server_error",
            code=None,
        ),
    ]


@pytest.mark.parametrize(
    ("script", "written"), [(("Half an ",), True), ((), False)], ids=["after a piece", "before"]
)
async def test_a_shutdown_ends_a_streamed_answer_with_its_error_or_before_a_piece_its_503(
    open_app: Any,
    settings: Settings,
    migrated: str,
    lineup: Any,
    plans_with: Any,
    clock: Any,
    server_ids: Any,
    db: AsyncSession,
    script: tuple[str, ...],
    written: bool,
) -> None:
    """After the runner's grace, none here: with a piece streamed, the stream's last
    event; before one, the 503 a whole answer gets. Either costs nothing, and leaves no
    task behind."""
    assert migrated
    never = asyncio.Event()
    model = lineup.add("standard", *(TextDelta(text) for text in script), never, DONE)
    plans = plans_with(plans=DEV, models=lineup.names)
    async with (
        asyncio.timeout(PATIENCE_S),
        open_app(settings, catalog=lineup.catalog(), plans=plans) as program,
    ):
        key = await keyed(program, db)
        asking = asyncio.create_task(
            program.post(COMPLETIONS, json=streamed(), headers=bearer(key))
        )
        await held(model)
        # Leaving the block is the shutdown.
    response = await ended(asking)

    stopping = openais(
        "This server is stopping, and the answer wasn't finished. Try again in a moment.",
        kind="service_unavailable_error",
        code=None,
    )
    if written:
        of = partial(chunk, server_ids.made[-1], clock.now)
        assert response.status_code == 200
        assert events_of(response) == [
            of({"role": "assistant", "content": ""}),
            of({"content": "Half an "}),
            stopping,
        ]
    else:
        assert (response.status_code, response.headers["content-type"]) == (503, JSON)
        assert response.json() == stopping
    assert model.closed.is_set()
    assert await ledger(db) == []
    assert [named(prefix) for prefix in ("request-", "hang-up-", "hold-")] == [[], [], []]


async def test_a_streamed_answer_whose_row_cant_be_written_ends_with_the_error_after_its_pieces(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The model finished, and its last chunk would have been said: the row isn't there,
    so the stream's last event is the error a whole answer is given for it, and no last
    chunk. Its pieces had left already. The hold is given back."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    def cannot_write(*_args: Any, **_kwargs: Any) -> int:
        raise OperationalError("INSERT INTO usage_ledger", None, OSError("connection lost"))

    monkeypatch.setattr(UsageLimits, "record", cannot_write)

    response = await opened.ask(streamed(**WITH_USAGE))

    request_id = server_ids.made[-1]
    of = partial(chunk, request_id, clock.now, usage=None)
    assert events_of(response) == [
        of({"role": "assistant", "content": ""}),
        of({"content": "Fine."}),
        openais(
            "Usage can't be counted right now. Try again in a moment.",
            kind="service_unavailable_error",
            code=None,
        ),
    ]
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)
    assert told(caplog, request_id) == [
        f"request {request_id}: what it used couldn't be recorded (OperationalError)"
    ]


@pytest.mark.parametrize("script", [("Half an ",), ()], ids=["after a piece", "before"])
async def test_a_mistake_of_actios_own_in_a_stream_is_its_error_and_one_trace_or_raised_once(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
    script: tuple[str, ...],
) -> None:
    """After a piece: the stream's last event, in a failed answer's words, and one line
    of the log with its trace, by the request's id. Before one: raised by the route, as
    for a whole answer. Never a line of the runner's, and nothing counted."""
    lineup.add(
        "standard", *(TextDelta(text) for text in script), RuntimeError("something of Actio's own")
    )
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    if not script:
        with pytest.raises(RuntimeError, match="something of Actio's own"):
            await opened.ask(streamed())
    else:
        response = await opened.ask(streamed())
        request_id = server_ids.made[-1]
        of = partial(chunk, request_id, clock.now)
        assert events_of(response) == [
            of({"role": "assistant", "content": ""}),
            of({"content": "Half an "}),
            openais(
                "Something went wrong while the answer was being written.",
                kind="server_error",
                code=None,
            ),
        ]
        traced = [record for record in caplog.records if record.exc_info is not None]
        assert [record.getMessage() for record in traced] == [
            f"request {request_id}: something went wrong while its answer was streamed"
        ]
        exc_info = traced[0].exc_info
        assert exc_info is not None
        assert isinstance(exc_info[1], RuntimeError)
        assert exc_info[2] is not None
    assert "it ended with an error" not in caplog.text
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)
    assert named("request-") == []


async def test_a_stream_runs_under_its_requests_names_holding_no_connection_and_leaves_none(
    gateway: Gateway, lineup: Any, server_ids: Any, resources_opened: list[Resources]
) -> None:
    """While its model writes, once the stream has begun: the runner's task and the one
    that renews its hold, and no database connection checked out. The route's own
    listener for a hang-up is gone by then: the response listens. None of them once the
    stream is over."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half "), hold, TextDelta("and the rest."), DONE)
    opened = await gateway.opened(lineup.catalog())
    pools: list[QueuePool] = []
    for resources in resources_opened:
        pool = resources.engine.pool
        assert isinstance(pool, QueuePool)
        pools.append(pool)
    kinds = ("request-", "hang-up-", "hold-")

    asking = opened.asking(streamed())
    try:
        await held(model)
        await until(lambda: named("hang-up-") == [])
        request_id = server_ids.made[-1]
        meanwhile = [[task.get_name() for task in named(kind)] for kind in kinds]
        held_meanwhile = [pool.checkedout() for pool in pools]
    finally:
        hold.set()
    response = await ended(asking)

    assert meanwhile == [[f"request-{request_id}"], [], [f"hold-{request_id}"]]
    assert held_meanwhile == [0, 0]
    assert joined(events_of(response), "content") == "Half and the rest."
    assert [named(kind) for kind in kinds] == [[], [], []]


async def test_the_models_are_asked_the_same_whether_the_answer_is_streamed_or_whole(
    gateway: Gateway, lineup: Any
) -> None:
    model = lineup.add("standard", TextDelta("Fine."), DONE, thinking=True)
    opened = await gateway.opened(lineup.catalog())
    body = asked(
        temperature=0.5,
        top_p=0.9,
        seed=7,
        stop=["END"],
        max_completion_tokens=100,
        reasoning_effort="low",
    )

    whole = await opened.ask(body)
    stream = await opened.ask({**body, "stream": True, **WITH_USAGE})

    assert (whole.status_code, stream.status_code) == (200, 200)
    first, second = model.requests
    assert second == first


# --- Tools ------------------------------------------------------------------------------
#
# A program offers its own tools to the model, reads the model's calls of them, whole or
# in a stream, runs them itself, and sends the results back in its next request (ADR
# 0037). Nothing here runs a tool: the tools are passed on to the model, and its calls on
# to the program.

CALLS_DONE = Finish(FinishReason.TOOL_CALLS, Usage(input_tokens=12, output_tokens=5))
"""An answer's last event when its model called tools, with its provider's count."""
IZMIR = ToolCall("call_1", "get_weather", {"city": "İzmir", "days": [1, 2]})
"""A call as a model's client hands it on: whole, its arguments read."""
IZMIR_SAID = {
    "id": "call_1",
    "type": "function",
    "function": {"name": "get_weather", "arguments": '{"city":"İzmir","days":[1,2]}'},
}
"""`IZMIR`, as an answer says it: its arguments JSON's compact text, their characters as
they are."""
THE_TIME = ToolCall("call_2", "get_time", {})
THE_TIME_SAID = {
    "id": "call_2",
    "type": "function",
    "function": {"name": "get_time", "arguments": "{}"},
}
NOT_CALLED = (
    "The model didn't call a tool, as the request's `tool_choice` requires. Try again, or"
    ' send `tool_choice` as "auto".'
)
CANT_CALL = "This model can't call tools: leave `tools` out, or ask another model."
COUNTED = "What the model wrote was counted against this key's account."
"""Said after a failure's own words, once, when the request was counted all the same: a
call required and not made, an answer its model's server refused for its tools, or a
call by a model offered none."""


def counted_line(request_id: uuid.UUID, read: int, written: int, *, guessed: bool) -> str:
    """The log's line for a request that failed and is counted all the same."""
    by = "by guess" if guessed else "by its server's count"
    return (
        f"request {request_id}: what its model wrote is counted all the same (read {read},"
        f" wrote {written}, {by})"
    )


def with_tools(text: str = "Weather in İzmir?", **more: Any) -> Any:
    """A request for a chat completion of one question, which offers `WEATHER`."""
    return asked(text, **({"tools": [WEATHER]} | more))


def message_of(response: httpx.Response) -> Any:
    """The message of a whole answer."""
    assert response.status_code == 200, response.text
    return response.json()["choices"][0]["message"]


async def sent_as_text(opened: Opened, body: Any) -> httpx.Response:
    """Ask for a chat completion of `body`, as Python's own `json` writes it: `NaN` and
    `Infinity` as they are, which a client's `json=` refuses to write, and half a
    surrogate pair as its escape."""
    return await asyncio.wait_for(
        opened.program.post(
            COMPLETIONS,
            content=json.dumps(body).encode(),
            headers=bearer(opened.key) | {"content-type": JSON},
        ),
        PATIENCE_S,
    )


async def test_a_call_of_a_tool_offered_is_in_the_whole_answer_its_arguments_compact(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any
) -> None:
    """The tools go to the model in the neutral format, `strict` passed over, a tool of
    no parameters given a schema of none, and nothing required of it. The answer's
    message holds the call, `content` empty, and its reason is `tool_calls`."""
    model = lineup.add("standard", IZMIR, CALLS_DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(asked("Weather in İzmir?", tools=[WEATHER, CLOCK_TOOL]))

    expected = completion(
        server_ids.made[-1],
        created=clock.now,
        content="",
        read=12,
        written=5,
        finish_reason="tool_calls",
    )
    expected["choices"][0]["message"]["tool_calls"] = [IZMIR_SAID]
    assert response.status_code == 200, response.text
    assert response.json() == expected
    assert '"arguments":"{\\"city\\":\\"İzmir\\",\\"days\\":[1,2]}"' in response.text
    [request] = model.requests
    assert (list(request.tools), request.must_call) == ([WEATHER_SPEC, CLOCK_SPEC], None)


@pytest.mark.parametrize(
    ("more", "usage"),
    [
        ({}, {}),
        (
            WITH_USAGE,
            {
                "usage": {
                    "prompt_tokens": 12,
                    "completion_tokens": 5,
                    "total_tokens": 17,
                    "prompt_tokens_details": {"cached_tokens": 0},
                }
            },
        ),
    ],
    ids=["without its usage", "with it"],
)
async def test_a_stream_that_begins_with_a_call_says_it_whole_in_a_chunk_of_its_own(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any, more: Any, usage: Any
) -> None:
    """The first chunk as ever, the call's with all five of its members, the last chunk
    with `tool_calls`, the usage after it when asked for, and `[DONE]`."""
    lineup.add("standard", IZMIR, CALLS_DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(streamed("Weather in İzmir?", tools=[WEATHER], **more))

    each: dict[str, Any] = {"usage": None} if usage else {}
    of = partial(chunk, server_ids.made[-1], clock.now)
    assert response.status_code == 200
    assert events_of(response) == [
        of({"role": "assistant", "content": ""}, **each),
        of({"tool_calls": [{"index": 0, **IZMIR_SAID}]}, **each),
        of({}, finish_reason="tool_calls", **each),
        *([of(None, **usage)] if usage else []),
        "[DONE]",
    ]


async def test_calls_keep_their_place_among_the_pieces_and_are_counted_from_0(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any
) -> None:
    """A thought, words, a call, more words and a second call: streamed in that order, the
    calls `index` 0 and 1; and whole, the words joined, and the calls in their order."""
    script = [
        ReasoningDelta("Both."),
        TextDelta("Let me look. "),
        IZMIR,
        TextDelta("And the time. "),
        THE_TIME,
        CALLS_DONE,
    ]
    lineup.add("standard", *script, thinking=True)
    opened = await gateway.opened(lineup.catalog())
    sent = asked("Both?", tools=[WEATHER, CLOCK_TOOL], reasoning_effort="low")

    response = await opened.ask({**sent, "stream": True})
    request_id = server_ids.made[-1]
    whole = await opened.ask(sent)

    of = partial(chunk, request_id, clock.now)
    assert events_of(response) == [
        of({"role": "assistant", "content": ""}),
        of({"reasoning": "Both."}),
        of({"content": "Let me look. "}),
        of({"tool_calls": [{"index": 0, **IZMIR_SAID}]}),
        of({"content": "And the time. "}),
        of({"tool_calls": [{"index": 1, **THE_TIME_SAID}]}),
        of({}, finish_reason="tool_calls"),
        "[DONE]",
    ]
    assert message_of(whole) == {
        "role": "assistant",
        "content": "Let me look. And the time. ",
        "reasoning": "Both.",
        "tool_calls": [IZMIR_SAID, THE_TIME_SAID],
    }


def not_offered_line(request_id: uuid.UUID) -> str:
    """The log's line for a request whose model, offered no tools, called one."""
    return (
        f"request {request_id}: the model failed (ToolNotOfferedError), and it is answered as"
        " model_error"
    )


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize(
    "more",
    [{}, {"tools": []}, {"tools": [WEATHER], "tool_choice": "none"}],
    ids=["no tools", "an empty list", "tool_choice none"],
)
async def test_a_call_by_a_model_offered_no_tools_is_its_failure_and_counted_by_guess(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
    more: Any,
    stream: bool,
) -> None:
    """With `tool_choice` "none" the tools aren't shown to the model at all: a model that
    calls one all the same has called a tool nobody offered it. The 502 of a model's
    failure, before anything was handed on, whole or streamed, but one its sender can
    bring about, as a turn's model's call is: counted all the same, by guess, the prompt
    as the model was sent it, with no tools in it, and the call by its guess, which the
    error says once, with `x-should-retry: false`. The log says how it failed, by the
    error's kind, then what is counted."""
    model = lineup.add("standard", IZMIR, CALLS_DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    [(key_id, _)] = (await keys_listed(opened.browser)).values()

    response = await opened.ask(streamed(**more) if stream else asked(**more))

    request_id = server_ids.made[-1]
    assert response.status_code == 502
    assert response.headers["content-type"] == JSON
    assert response.headers["x-should-retry"] == "false"
    assert response.json() == openais(
        f"The model's server failed. {COUNTED}", kind="server_error", code=None
    )
    [request] = model.requests
    assert (list(request.tools), request.must_call) == ([], None)
    read = prompt_tokens([User("Name a bike part.")])
    written = call_tokens(IZMIR)
    [entry] = await ledger(db)
    assert (entry.reservation_id, entry.key_id, entry.credits) == (
        request_id,
        key_id,
        read + written,
    )
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (read, written, True)
    assert await sums(db) == {key_id: (read + written, 1)}
    assert await opened.session() == (read + written, 0)
    assert told(caplog, request_id) == [
        not_offered_line(request_id),
        counted_line(request_id, read, written, guessed=True),
    ]


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_a_call_by_a_model_offered_no_tools_after_words_is_counted_with_them(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    db: AsyncSession,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
    stream: bool,
) -> None:
    """Streamed, the words as they came, and then the error, which says once that it was
    counted, the stream's last event: nothing after it. Whole, the 502 with the same
    words and `x-should-retry: false`, and nothing of the answer. Either way counted by
    guess, the words and the call's guess."""
    lineup.add("standard", TextDelta("Let me look. "), IZMIR, CALLS_DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    [(key_id, _)] = (await keys_listed(opened.browser)).values()

    response = await opened.ask(asked(stream=stream))

    request_id = server_ids.made[-1]
    if stream:
        of = partial(chunk, request_id, clock.now)
        assert events_of(response) == [
            of({"role": "assistant", "content": ""}),
            of({"content": "Let me look. "}),
            MODEL_FAILED_COUNTED,
        ]
    else:
        assert (response.status_code, response.headers["content-type"]) == (502, JSON)
        assert response.headers["x-should-retry"] == "false"
        assert response.json() == MODEL_FAILED_COUNTED
    read = prompt_tokens([User("Name a bike part.")])
    written = tokens_in("Let me look. ") + call_tokens(IZMIR)
    [entry] = await ledger(db)
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (read, written, True)
    assert await sums(db) == {key_id: (read + written, 1)}
    assert await opened.session() == (read + written, 0)
    assert told(caplog, request_id) == [
        not_offered_line(request_id),
        counted_line(request_id, read, written, guessed=True),
    ]


async def test_the_guess_at_the_prompt_counts_the_tools_shown_to_the_model_and_none_for_none(
    gateway: Gateway, lineup: Any, db: AsyncSession
) -> None:
    """The credits are held by it, and the request counted by it without a provider's
    count, as its row of the ledger has it: the tools shown to the model are read with
    the messages, and with `tool_choice` "none" none is shown, nor counted. With "auto"
    the same request offers them."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Sunny."), hold, Finish(FinishReason.STOP, None))
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    question = [User("Weather in İzmir?")]
    sent: dict[str, dict[str, Any]] = {
        "no tools": {},
        "none shown": {"tools": [WEATHER], "tool_choice": "none"},
        "one": {"tools": [WEATHER], "tool_choice": "auto"},
        "two": {"tools": [WEATHER, CLOCK_TOOL]},
    }
    guesses = {
        "no tools": prompt_tokens(question),
        "none shown": prompt_tokens(question),
        "one": prompt_tokens(question, [WEATHER_SPEC]),
        "two": prompt_tokens(question, [WEATHER_SPEC, CLOCK_SPEC]),
    }
    holding: dict[str, int] = {}

    for name, more in sent.items():
        hold.clear()
        asking = opened.asking(asked("Weather in İzmir?", **more))
        try:
            await held(model)
            holding[name] = (await opened.session())[1]
        finally:
            hold.set()
        assert (await ended(asking)).status_code == 200

    assert [list(request.tools) for request in model.requests] == [
        [],
        [],
        [WEATHER_SPEC],
        [WEATHER_SPEC, CLOCK_SPEC],
    ]
    assert guesses["no tools"] < guesses["one"] < guesses["two"]
    # By guess, the prompt's: the rows' moments are the same, by the test's clock.
    assert sorted(entry.input_tokens for entry in await ledger(db)) == sorted(guesses.values())
    for name, guess in guesses.items():
        assert holding[name] - holding["no tools"] == held_for_prompt(guess) - held_for_prompt(
            guesses["no tools"]
        ), name


async def test_what_a_request_with_tools_takes_of_its_models_budget_counts_them_and_its_calls(
    gateway: Gateway, lineup: Any, clock: Any, budgets: Budgets
) -> None:
    """Without a provider's count: the guess at the prompt, the tools shown to the model
    in it, and what was handed on, a call as its name and its arguments' text."""
    # A bucket's key lives in real time as long as the bucket takes to refill what was
    # taken, while the test's clock stands still: of a day's 90,000 kept, about one token
    # a second, so the hundred-odd tokens of these three requests live minutes. Of 9,000
    # a minute they lived a tenth of a second, and a busy machine read nothing back.
    model = lineup.add(
        "standard",
        TextDelta("Fine."),
        Finish(FinishReason.STOP, None),
        budget={"tokens_a_day": 100_000},
    )
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog)
    budget = budget_of(catalog, "standard")
    question = [User("Weather in İzmir?")]

    async def took(body: Any) -> int:
        before = (await taken(budgets, budget, clock.now))["tokens a day"]
        assert (await opened.ask(body)).status_code == 200
        return (await taken(budgets, budget, clock.now))["tokens a day"] - before

    plain = await took(asked("Weather in İzmir?"))
    offered = await took(with_tools())
    model.script = [IZMIR, Finish(FinishReason.TOOL_CALLS, None)]
    called_it = await took(with_tools())

    assert plain == prompt_tokens(question) + tokens_in("Fine.")
    assert offered == prompt_tokens(question, [WEATHER_SPEC]) + tokens_in("Fine.")
    assert called_it == prompt_tokens(question, [WEATHER_SPEC]) + call_tokens(IZMIR)


@pytest.mark.parametrize(
    ("finish", "counts"),
    [
        (
            Finish(FinishReason.TOOL_CALLS, None),
            (prompt_tokens([User("Weather?")], [WEATHER_SPEC]), call_tokens(IZMIR), True),
        ),
        (
            Finish(FinishReason.TOOL_CALLS, Usage(input_tokens=12, output_tokens=0)),
            (prompt_tokens([User("Weather?")], [WEATHER_SPEC]), call_tokens(IZMIR), True),
        ),
        (CALLS_DONE, (12, 5, False)),
    ],
    ids=["no count", "a count of nothing written", "a count"],
)
async def test_an_answer_that_is_a_call_alone_is_never_free(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
    finish: Finish,
    counts: tuple[int, int, bool],
) -> None:
    """Without a count, or with one that says nothing was written beside the call, which
    can't be right either, by guess, the call counted as its name and its arguments'
    text; with a count, by the count."""
    lineup.add("standard", IZMIR, finish)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(with_tools("Weather?"))

    request_id = server_ids.made[-1]
    assert message_of(response)["tool_calls"] == [IZMIR_SAID]
    [entry] = await ledger(db)
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == counts
    assert entry.credits > 0
    disbelieved = [line for line in told(caplog, request_id) if "can't be right" in line]
    assert len(disbelieved) == (finish.usage is not None and finish.usage.output_tokens == 0)


async def test_a_model_that_cant_call_tools_is_refused_them_and_asked_without(
    gateway: Gateway, lineup: Any, db: AsyncSession
) -> None:
    """No ready model of its chain can call any: 400, `param` `tools`, before anything is
    held. With `tool_choice` "none" no tool is offered to it, and it is asked."""
    model = lineup.add("standard", TextDelta("Sunny."), DONE, tools=False)
    lineup.add("away", then=["standard"], state="unreachable")
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    refused = await opened.ask(with_tools())
    refused_for_its_stand_in = await opened.ask(with_tools(model="away"))
    left = (model.requests[:], await ledger(db), await opened.session())
    shown_none = await opened.ask(with_tools(tool_choice="none"))

    for response in (refused, refused_for_its_stand_in):
        assert response.status_code == 400
        assert response.json() == openais(CANT_CALL, code=None, param="tools")
    assert left == ([], [], (0, 0))
    assert message_of(shown_none)["content"] == "Sunny."
    [request] = model.requests
    assert list(request.tools) == []
    assert len(await ledger(db)) == 1


async def test_a_model_that_cant_call_tools_is_asked_with_them_beside_a_stand_in_that_can(
    gateway: Gateway, lineup: Any
) -> None:
    """As any: its server refuses, and the walk moves on, to one that calls."""
    deep = lineup.add("deep", UnsupportedFeatureError("no tools"), then=["plain"], tools=False)
    plain = lineup.add("plain", IZMIR, CALLS_DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(with_tools(model="deep"))

    assert response.json()["model"] == "plain"
    assert message_of(response)["tool_calls"] == [IZMIR_SAID]
    assert [list(r.tools) for r in (*deep.requests, *plain.requests)] == [[WEATHER_SPEC]] * 2


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_a_stand_ins_call_names_the_stand_in(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any, stream: bool
) -> None:
    lineup.add("deep", ProviderUnavailableError("busy"), then=["plain"])
    lineup.add("plain", IZMIR, CALLS_DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(with_tools(model="deep", stream=stream))

    if stream:
        of = partial(chunk, server_ids.made[-1], clock.now, model="plain")
        assert events_of(response)[:2] == [
            of({"role": "assistant", "content": ""}),
            of({"tool_calls": [{"index": 0, **IZMIR_SAID}]}),
        ]
    else:
        assert response.json()["model"] == "plain"
        assert message_of(response)["tool_calls"] == [IZMIR_SAID]


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_a_calls_id_name_and_arguments_are_made_storable_where_they_come_in(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any, stream: bool
) -> None:
    """Half a surrogate pair and U+0000, in its id, its name, its arguments' values and
    their members' names, at any depth, and in the signature its server gave with it:
    U+FFFD, answered as strict JSON."""
    odd = ToolCall(
        "call_\ud800",
        "get_\udc00weather",
        {"city": "\ud800zmir", "deep": [{"\udc00": {"x": "\x00"}}]},
        "Q2\ud800lj\x00",
    )
    lineup.add("standard", odd, CALLS_DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(with_tools(stream=stream))

    said = {
        "id": "call_�",
        "type": "function",
        "function": {
            "name": "get_�weather",
            "arguments": '{"city":"�zmir","deep":[{"�":{"x":"�"}}]}',
        },
        "extra_content": {"google": {"thought_signature": "Q2�lj�"}},
    }
    if stream:
        of = partial(chunk, server_ids.made[-1], clock.now)
        assert events_of(response)[1] == of({"tool_calls": [{"index": 0, **said}]})
    else:
        assert message_of(response)["tool_calls"] == [said]


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize(
    "arguments",
    [{"t": math.nan}, {"t": [1, {"u": math.inf}]}, {"t": -math.inf}],
    ids=["NaN", "Infinity, deeper", "minus Infinity"],
)
async def test_a_call_whose_arguments_json_cant_write_is_the_models_failure(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
    arguments: Any,
    stream: bool,
) -> None:
    """Never a 500: the 502 of a model's failure, whole or streamed, nothing having been
    handed on, and nothing counted."""
    lineup.add("standard", ToolCall("call_1", "get_weather", arguments), CALLS_DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(with_tools(stream=stream))

    request_id = server_ids.made[-1]
    assert response.status_code == 502
    assert response.json() == openais("The model's server failed.", kind="server_error", code=None)
    assert await ledger(db) == []
    assert told(caplog, request_id) == [
        f"request {request_id}: the model failed (ProviderError), and it is answered as model_error"
    ]


async def test_a_model_that_fails_after_a_call_ends_the_stream_with_its_error_and_no_stand_in(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any, db: AsyncSession
) -> None:
    """A call is something handed on: the walk doesn't move on after it. The stream's last
    event is the error, with no `[DONE]`, and nothing is counted."""
    lineup.add("standard", IZMIR, StreamInterruptedError("cut"), then=["second"])
    second = lineup.add("second", TextDelta("Never."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(with_tools(stream=True))

    of = partial(chunk, server_ids.made[-1], clock.now)
    assert events_of(response) == [
        of({"role": "assistant", "content": ""}),
        of({"tool_calls": [{"index": 0, **IZMIR_SAID}]}),
        openais(
            BROKE_OFF,
            kind="server_error",
            code=None,
        ),
    ]
    assert second.requests == []
    assert await ledger(db) == []


async def test_a_model_that_fails_after_a_call_fails_a_whole_answer_and_no_stand_in_is_asked(
    gateway: Gateway, lineup: Any, db: AsyncSession
) -> None:
    """The same for an answer asked whole: its status, nothing of the call, nothing
    counted, and the model that stands in never asked."""
    lineup.add("standard", IZMIR, StreamInterruptedError("cut"), then=["second"])
    second = lineup.add("second", TextDelta("Never."), DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(with_tools())

    assert (response.status_code, response.headers["content-type"]) == (502, JSON)
    assert response.json() == openais(
        BROKE_OFF,
        kind="server_error",
        code=None,
    )
    assert second.requests == []
    assert await ledger(db) == []


THREE_CALLS = (
    IZMIR,
    THE_TIME,
    ToolCall("call_3", "get_weather", {"city": "Bursa"}),
    CALLS_DONE,
)


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_one_call_at_most_keeps_the_models_first_and_drops_the_others(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
    stream: bool,
) -> None:
    """`parallel_tool_calls: false`, of a model that makes three: the first, `index` 0,
    and the reason `tool_calls`; the log says how many were dropped, by the request's id,
    and nothing else of them. The model's server isn't told."""
    model = lineup.add("standard", *THREE_CALLS)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(
        asked(tools=[WEATHER, CLOCK_TOOL], parallel_tool_calls=False, stream=stream)
    )

    request_id = server_ids.made[-1]
    if stream:
        of = partial(chunk, request_id, clock.now)
        assert events_of(response) == [
            of({"role": "assistant", "content": ""}),
            of({"tool_calls": [{"index": 0, **IZMIR_SAID}]}),
            of({}, finish_reason="tool_calls"),
            "[DONE]",
        ]
    else:
        assert message_of(response)["tool_calls"] == [IZMIR_SAID]
        assert response.json()["choices"][0]["finish_reason"] == "tool_calls"
    assert told(caplog, request_id) == [
        f"request {request_id}: dropped 2 of the model's calls, after the first: its request"
        " takes one at most"
    ]
    [request] = model.requests
    assert request.must_call is None


@pytest.mark.parametrize("parallel", [{}, {"parallel_tool_calls": True}], ids=["left out", "true"])
async def test_without_one_call_at_most_every_call_is_in_the_answer(
    gateway: Gateway, lineup: Any, server_ids: Any, caplog: pytest.LogCaptureFixture, parallel: Any
) -> None:
    lineup.add("standard", *THREE_CALLS)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(asked(tools=[WEATHER, CLOCK_TOOL], **parallel))

    assert [call["id"] for call in message_of(response)["tool_calls"]] == [
        "call_1",
        "call_2",
        "call_3",
    ]
    assert told(caplog, server_ids.made[-1]) == []


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize(
    ("choice", "required"),
    [("required", MustCall()), (NAMED, MustCall("get_weather"))],
    ids=["any tool", "the one named"],
)
@pytest.mark.parametrize(
    "finish",
    [DONE, Finish(FinishReason.STOP, None), Finish(FinishReason.STOP, Usage(12, 0))],
    ids=["with a count", "without one", "with a count that can't be right"],
)
async def test_a_call_required_is_passed_on_and_an_answer_in_words_is_a_502_that_is_counted(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
    choice: Any,
    required: MustCall,
    stream: bool,
    finish: Finish,
) -> None:
    """Whoever answered: the request each model is asked with says it, and the answer is
    held to it here. Nothing of the model's words was handed on while no call came, so a
    stream never began: the 502 status, with `param` `tool_choice`, and no event, as a
    whole answer's, which says once that what the model wrote was counted, and tells an
    SDK not to try it again. Counted all the same, as the answer would have been: by its
    server's count, or by guess without one, and with one that can't be right, nothing
    written beside the words, as a completed answer's count is checked; in the request's
    row of the ledger, which names its key, in the key's sums and in the account's usage.
    The log says how it failed, then that it is counted, by the request's id and numbers
    alone."""
    model = lineup.add("standard", ReasoningDelta("Hm."), TextDelta("It is sunny."), finish)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    [(key_id, _)] = (await keys_listed(opened.browser)).values()

    response = await opened.ask(
        asked(tools=[WEATHER, CLOCK_TOOL], tool_choice=choice, stream=stream, **WITH_USAGE)
    )

    request_id = server_ids.made[-1]
    assert response.status_code == 502
    assert response.headers["content-type"] == JSON
    assert response.headers["x-should-retry"] == "false"
    assert response.json() == openais(
        f"{NOT_CALLED} {COUNTED}", kind="server_error", code=None, param="tool_choice"
    )
    assert "sunny" not in response.text
    [request] = model.requests
    assert (list(request.tools), request.must_call) == ([WEATHER_SPEC, CLOCK_SPEC], required)
    cant_be_right = []
    if finish.usage is not None and finish.usage.output_tokens > 0:
        read, written, guessed = 12, 5, False
    else:
        read = prompt_tokens([User("Name a bike part.")], [WEATHER_SPEC, CLOCK_SPEC])
        written, guessed = tokens_in("Hm.") + tokens_in("It is sunny."), True
        if finish.usage is not None:
            cant_be_right = [
                f"request {request_id}: its model's server reported counts that can't be right"
                " (read 12, 0 of that from its cache, wrote 0); it is counted by guess"
            ]
    [entry] = await ledger(db)
    assert (entry.reservation_id, entry.key_id, entry.credits) == (
        request_id,
        key_id,
        read + written,
    )
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (read, written, guessed)
    assert await sums(db) == {key_id: (read + written, 1)}
    [(_, spent)] = (await keys_listed(opened.browser)).values()
    assert spent == {"credits": read + written, "requests": 1}
    assert await opened.session() == (read + written, 0)
    assert told(caplog, request_id) == [
        f"request {request_id}: the model's answer holds no call of the tool its request"
        " requires, and it is answered as tool_not_called",
        *cant_be_right,
        counted_line(request_id, read, written, guessed=guessed),
    ]


async def test_a_failure_that_is_counted_whose_row_cant_be_written_says_nothing_of_a_count(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    server_ids: Any,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A call required and not made, whose row the ledger refuses: the 503 of a row that
    can't be written, as an answer's, with nothing counted and nothing added to its key,
    and the log doesn't say that it is counted: it says so only once the row is there."""
    lineup.add("standard", TextDelta("It is sunny."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    def cannot_write(*_args: Any, **_kwargs: Any) -> int:
        raise OperationalError("INSERT INTO usage_ledger", None, OSError("connection lost"))

    monkeypatch.setattr(UsageLimits, "record", cannot_write)

    response = await opened.ask(with_tools(tool_choice="required"))

    request_id = server_ids.made[-1]
    assert response.status_code == 503, response.text
    assert COUNTED not in response.text
    assert await ledger(db) == []
    assert list((await sums(db)).values()) == [(0, 0)]
    assert await opened.session() == (0, 0)
    assert told(caplog, request_id) == [
        f"request {request_id}: the model's answer holds no call of the tool its request"
        " requires, and it is answered as tool_not_called",
        f"request {request_id}: what it used couldn't be recorded (OperationalError)",
    ]


@pytest.mark.parametrize(
    ("script", "choice", "answered"),
    [
        ((TextDelta("It is sunny."), DONE), "auto", True),
        ((TextDelta("It is sunny."), DONE), None, True),
        ((IZMIR, CALLS_DONE), "required", True),
        ((THE_TIME, CALLS_DONE), "required", True),
        ((IZMIR, CALLS_DONE), NAMED, True),
        ((IZMIR, THE_TIME, CALLS_DONE), NAMED, True),
        ((THE_TIME, CALLS_DONE), NAMED, False),
    ],
    ids=[
        "words, auto",
        "words, left out",
        "a call, required",
        "another call, required",
        "the call named",
        "the call named, and another",
        "another than the one named",
    ],
)
async def test_an_answer_is_held_to_the_call_required_and_to_nothing_else(
    gateway: Gateway, lineup: Any, db: AsyncSession, script: Any, choice: Any, answered: bool
) -> None:
    """With a tool named, a call of any other tool is dropped: an answer that holds none
    but such calls fails the request, as one of words does, and is counted all the same,
    by its server's count."""
    lineup.add("standard", *script)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    more = {} if choice is None else {"tool_choice": choice}

    response = await opened.ask(asked(tools=[WEATHER, CLOCK_TOOL], **more))

    assert response.status_code == (200 if answered else 502), response.text
    [entry] = await ledger(db)
    assert (entry.input_tokens, entry.output_tokens) == (12, 5)


@pytest.mark.parametrize(
    "script",
    [(TextDelta("It is sunny."), DONE), (Finish(FinishReason.STOP, Usage(12, 0)),)],
    ids=["words", "nothing at all"],
)
async def test_a_call_required_and_not_made_streams_nothing_and_its_twin_streams_as_ever(
    gateway: Gateway, lineup: Any, db: AsyncSession, clock: Any, server_ids: Any, script: Any
) -> None:
    """Required: the 502 status, as a whole answer's, never an event, counted all the same
    for the words its model wrote, and saying so. An answer of nothing at all is the same
    502, and costs nothing, whatever its server counted for reading the request: no row,
    and no word of a count. The same script with `"auto"` streams its words as they came,
    and completes."""
    lineup.add("standard", *script)
    opened = await gateway.opened(lineup.catalog())
    wrote = len(script) == 2

    required = await opened.ask(with_tools(stream=True, tool_choice="required"))
    counted = len(await ledger(db))
    auto = await opened.ask(with_tools(stream=True, tool_choice="auto"))

    assert (required.status_code, required.headers["content-type"]) == (502, JSON)
    assert required.headers["x-should-retry"] == "false"
    assert required.json() == openais(
        f"{NOT_CALLED} {COUNTED}" if wrote else NOT_CALLED,
        kind="server_error",
        code=None,
        param="tool_choice",
    )
    assert counted == (1 if wrote else 0)
    of = partial(chunk, server_ids.made[-1], clock.now)
    words = [of({"content": "It is sunny."})] if wrote else []
    assert events_of(auto) == [
        of({"role": "assistant", "content": ""}),
        *words,
        of({}, finish_reason="stop"),
        "[DONE]",
    ]


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_a_call_of_another_tool_than_the_one_named_is_dropped_before_the_named_one(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
    stream: bool,
) -> None:
    """Never handed on, nor in the answer: the named one is the answer's call, `index`
    0, and the log says how many were dropped, by the request's id, and no name."""
    lineup.add("standard", THE_TIME, IZMIR, ToolCall("call_4", "get_time", {}), CALLS_DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(
        asked(tools=[WEATHER, CLOCK_TOOL], tool_choice=NAMED, stream=stream)
    )

    request_id = server_ids.made[-1]
    if stream:
        of = partial(chunk, request_id, clock.now)
        assert events_of(response) == [
            of({"role": "assistant", "content": ""}),
            of({"tool_calls": [{"index": 0, **IZMIR_SAID}]}),
            of({}, finish_reason="tool_calls"),
            "[DONE]",
        ]
    else:
        assert message_of(response)["tool_calls"] == [IZMIR_SAID]
    assert told(caplog, request_id) == [
        f"request {request_id}: dropped 2 of the model's calls, of other tools than the one"
        " its request requires"
    ]


async def test_one_call_at_most_of_the_tool_named_is_its_first_call(
    gateway: Gateway, lineup: Any, server_ids: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """`parallel_tool_calls: false` counts the calls handed on: of a model that calls the
    named tool twice, the answer holds the first."""
    bursa = ToolCall("call_3", "get_weather", {"city": "Bursa"})
    lineup.add("standard", THE_TIME, IZMIR, bursa, CALLS_DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(
        asked(tools=[WEATHER, CLOCK_TOOL], tool_choice=NAMED, parallel_tool_calls=False)
    )

    request_id = server_ids.made[-1]
    assert message_of(response)["tool_calls"] == [IZMIR_SAID]
    assert told(caplog, request_id) == [
        f"request {request_id}: dropped 1 of the model's calls, of other tools than the one"
        " its request requires",
        f"request {request_id}: dropped 1 of the model's calls, after the first: its request"
        " takes one at most",
    ]


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_a_call_required_of_an_answer_cut_at_its_servers_time_holds_it_too(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
    stream: bool,
) -> None:
    """Completed with what was written, words or a call, and held to the call required
    as any completed answer is: words alone are the 502, nothing of them handed on, and
    counted by guess all the same, as the cut answer would have been; and a call is the
    answer, cut there, counted by guess."""
    model = lineup.add("standard", TextDelta("It is "), TookTooLongError("over"))
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    [(key_id, _)] = (await keys_listed(opened.browser)).values()

    words_only = await opened.ask(with_tools(tool_choice="required", stream=stream))
    words_id = server_ids.made[-1]
    model.script = [IZMIR, TookTooLongError("over")]
    called_it = await opened.ask(with_tools(tool_choice="required"))
    called_id = server_ids.made[-1]

    assert (words_only.status_code, words_only.headers["content-type"]) == (502, JSON)
    assert words_only.headers["x-should-retry"] == "false"
    assert words_only.json() == openais(
        f"{NOT_CALLED} {COUNTED}", kind="server_error", code=None, param="tool_choice"
    )
    assert message_of(called_it)["tool_calls"] == [IZMIR_SAID]
    assert called_it.json()["choices"][0]["finish_reason"] == "length"
    read = prompt_tokens([User("Weather in İzmir?")], [WEATHER_SPEC])
    entries = await ledger(db)
    assert {
        entry.reservation_id: (entry.input_tokens, entry.output_tokens, entry.estimated)
        for entry in entries
    } == {
        words_id: (read, tokens_in("It is "), True),
        called_id: (read, call_tokens(IZMIR), True),
    }
    assert await sums(db) == {key_id: (sum(entry.credits for entry in entries), 2)}
    assert told(caplog, words_id)[-1] == counted_line(
        words_id, read, tokens_in("It is "), guessed=True
    )


# A call that is dropped, of another tool than the one named, or after the first of a
# request that takes one at most, is counted by guess as it is dropped, and nothing else
# of it is kept: an answer of dropped calls alone is never free (ADR 0037, revision of
# 2026-12-03).


def no_call_line(request_id: uuid.UUID) -> str:
    """The log's line for a request whose answer ended without the call it requires."""
    return (
        f"request {request_id}: the model's answer holds no call of the tool its request"
        " requires, and it is answered as tool_not_called"
    )


def dropped_line(request_id: uuid.UUID, how_many: int, *, of_others: bool) -> str:
    """The log's line for the calls a request dropped: of other tools than the one it
    names, or after the first."""
    if of_others:
        return (
            f"request {request_id}: dropped {how_many} of the model's calls, of other tools"
            " than the one its request requires"
        )
    return (
        f"request {request_id}: dropped {how_many} of the model's calls, after the first: its"
        " request takes one at most"
    )


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize(
    "finish",
    [Finish(FinishReason.TOOL_CALLS, None), Finish(FinishReason.TOOL_CALLS, Usage(12, 0))],
    ids=["without a count", "with a count of nothing written"],
)
async def test_an_answer_of_a_call_of_another_tool_than_the_one_named_alone_is_counted_by_guess(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
    finish: Finish,
    stream: bool,
) -> None:
    """No call was kept: the 502 of a call not made, with `param` `tool_choice`, the
    sentence that it was counted and `x-should-retry: false`, as a status for a stream
    too. The call dropped is what the model wrote, by guess, in the request's row of the
    ledger, which names its key, in the key's sums and in the account's usage; a count
    of nothing written can't be right beside it, as beside a call kept. The log says how
    the request failed, how many calls were dropped, and what is counted, by numbers
    alone."""
    lineup.add("standard", THE_TIME, finish)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    [(key_id, _)] = (await keys_listed(opened.browser)).values()

    response = await opened.ask(
        asked(tools=[WEATHER, CLOCK_TOOL], tool_choice=NAMED, stream=stream, **WITH_USAGE)
    )

    request_id = server_ids.made[-1]
    assert (response.status_code, response.headers["content-type"]) == (502, JSON)
    assert response.headers["x-should-retry"] == "false"
    assert response.json() == openais(
        f"{NOT_CALLED} {COUNTED}", kind="server_error", code=None, param="tool_choice"
    )
    read = prompt_tokens([User("Name a bike part.")], [WEATHER_SPEC, CLOCK_SPEC])
    written = call_tokens(THE_TIME)
    [entry] = await ledger(db)
    assert (entry.reservation_id, entry.key_id, entry.credits) == (
        request_id,
        key_id,
        read + written,
    )
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (read, written, True)
    assert await sums(db) == {key_id: (read + written, 1)}
    assert await opened.session() == (read + written, 0)
    cant_be_right = (
        []
        if finish.usage is None
        else [
            f"request {request_id}: its model's server reported counts that can't be right"
            " (read 12, 0 of that from its cache, wrote 0); it is counted by guess"
        ]
    )
    assert told(caplog, request_id) == [
        no_call_line(request_id),
        *cant_be_right,
        dropped_line(request_id, 1, of_others=True),
        counted_line(request_id, read, written, guessed=True),
    ]


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_an_answer_cut_at_its_servers_time_after_a_call_dropped_alone_is_no_call_counted(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
    stream: bool,
) -> None:
    """A call dropped was written: the answer is no longer the 504 of a model that wrote
    nothing in its time, but one cut there without the call its request requires, the
    502 of a call not made, counted by guess, with the sentence and the header. The log
    says that the answer was cut, that it holds no call, how many calls were dropped,
    and what is counted, in that order."""
    lineup.add("standard", THE_TIME, TookTooLongError("over"))
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    [(key_id, _)] = (await keys_listed(opened.browser)).values()

    response = await opened.ask(
        asked(tools=[WEATHER, CLOCK_TOOL], tool_choice=NAMED, stream=stream)
    )

    request_id = server_ids.made[-1]
    assert (response.status_code, response.headers["content-type"]) == (502, JSON)
    assert response.headers["x-should-retry"] == "false"
    assert response.json() == openais(
        f"{NOT_CALLED} {COUNTED}", kind="server_error", code=None, param="tool_choice"
    )
    read = prompt_tokens([User("Name a bike part.")], [WEATHER_SPEC, CLOCK_SPEC])
    written = call_tokens(THE_TIME)
    [entry] = await ledger(db)
    assert (entry.reservation_id, entry.key_id) == (request_id, key_id)
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (read, written, True)
    assert await sums(db) == {key_id: (read + written, 1)}
    assert await opened.session() == (read + written, 0)
    assert told(caplog, request_id) == [
        f"request {request_id}: model standard was still writing when its server's time for an"
        " answer was over, and the answer stops here",
        no_call_line(request_id),
        dropped_line(request_id, 1, of_others=True),
        counted_line(request_id, read, written, guessed=True),
    ]


WITHOUT_A_COUNT = Finish(FinishReason.TOOL_CALLS, None)
"""An answer's last event when its model called tools, and its provider counted
nothing."""


@pytest.mark.parametrize(
    ("script", "more", "dropped"),
    [
        (
            (IZMIR, THE_TIME, THE_TIME, WITHOUT_A_COUNT),
            {"parallel_tool_calls": False},
            [THE_TIME, THE_TIME],
        ),
        (
            (THE_TIME, IZMIR, ToolCall("call_4", "get_time", {}), WITHOUT_A_COUNT),
            {"tool_choice": NAMED},
            [THE_TIME, ToolCall("call_4", "get_time", {})],
        ),
        (
            (ToolCall("call_3", "get_time", {"zone": math.nan}), IZMIR, WITHOUT_A_COUNT),
            {"tool_choice": NAMED},
            [ToolCall("call_3", "get_time", {"zone": math.nan})],
        ),
    ],
    ids=[
        "one call at most, two after the first",
        "a tool named, another's before it and after it",
        "a tool named, another's whose arguments JSON can't write",
    ],
)
async def test_calls_dropped_beside_the_call_kept_are_counted_by_guess_with_it(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
    script: Any,
    more: Any,
    dropped: list[ToolCall],
) -> None:
    """The answer holds the call kept alone, and its provider counted nothing: what the
    model wrote is that call and each call dropped, by guess. A call dropped is never
    made storable: one whose arguments JSON can't write fails nothing, and is counted as
    it came."""
    lineup.add("standard", *script)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    [(key_id, _)] = (await keys_listed(opened.browser)).values()

    response = await opened.ask(asked(tools=[WEATHER, CLOCK_TOOL], **more))

    request_id = server_ids.made[-1]
    assert message_of(response)["tool_calls"] == [IZMIR_SAID]
    read = prompt_tokens([User("Name a bike part.")], [WEATHER_SPEC, CLOCK_SPEC])
    written = call_tokens(IZMIR) + sum(call_tokens(call) for call in dropped)
    assert response.json()["usage"]["completion_tokens"] == written
    [entry] = await ledger(db)
    assert (entry.reservation_id, entry.key_id) == (request_id, key_id)
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (read, written, True)
    assert await sums(db) == {key_id: (read + written, 1)}
    assert told(caplog, request_id) == [
        dropped_line(request_id, len(dropped), of_others="tool_choice" in more)
    ]


# The loop's second request: an earlier answer's calls, and their results, sent back.

ODD_IDS = [
    "fc_89ca8b03-4d36-4b23-a2e6-4f13072074e7",  # as Groq writes one
    "call_7538256037716524643",  # as the Gemini API does
    "call_k2httecv",  # as Ollama does
    "call/with:a.slash-colon-dot",
    "c" * 300,
]


@pytest.mark.parametrize("call_id", ODD_IDS)
async def test_an_earlier_answers_call_and_its_result_go_to_the_model_by_its_id_as_it_is(
    gateway: Gateway, lineup: Any, call_id: str
) -> None:
    """Ids as other systems write them, taken as they are and matched exactly: the
    result's name is that of the tool its call called, which Ollama links it by."""
    model = lineup.add("standard", TextDelta("It is 18 degrees in İzmir."), DONE)
    opened = await gateway.opened(lineup.catalog())
    messages = [
        {"role": "user", "content": "Weather in İzmir?"},
        calling(called(call_id, arguments='{"city": "İzmir"}'), content=None),
        result(call_id, "18 degrees"),
    ]

    response = await opened.ask({"model": "standard", "messages": messages, "tools": [WEATHER]})

    assert message_of(response)["content"] == "It is 18 degrees in İzmir."
    [request] = model.requests
    assert request.messages == [
        User("Weather in İzmir?"),
        Assistant("", tool_calls=(ToolCall(call_id, "get_weather", {"city": "İzmir"}),)),
        ToolResult(call_id, "get_weather", "18 degrees"),
    ]


@pytest.mark.parametrize(
    ("content", "said"),
    [
        ({}, ""),
        ({"content": None}, ""),
        ({"content": ""}, ""),
        ({"content": "Let me look."}, "Let me look."),
        (
            {"content": [{"type": "text", "text": "Let me"}, {"type": "text", "text": "look."}]},
            "Let me\nlook.",
        ),
    ],
    ids=["left out", "null", "empty", "words", "parts"],
)
async def test_an_earlier_answer_with_calls_needs_no_words(
    gateway: Gateway, lineup: Any, content: Any, said: str
) -> None:
    """Whether or not the request offers tools now. Two results for one call, and a call
    with no result, are the model's server's to make of, and taken."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())
    messages = [
        {"role": "user", "content": "Weather and time?"},
        calling(called("call_1"), called("call_2", "get_time"), **content),
        result("call_1", "Sunny"),
        result("call_1", "Still sunny"),
    ]

    response = await opened.ask({"model": "standard", "messages": messages})

    assert message_of(response)["content"] == "Fine."
    [request] = model.requests
    assert request.messages == [
        User("Weather and time?"),
        Assistant(
            said,
            tool_calls=(
                ToolCall("call_1", "get_weather", {}),
                ToolCall("call_2", "get_time", {}),
            ),
        ),
        ToolResult("call_1", "get_weather", "Sunny"),
        ToolResult("call_1", "get_weather", "Still sunny"),
    ]
    assert list(request.tools) == []


async def test_a_result_is_named_by_the_latest_call_before_it_of_its_id(
    gateway: Gateway, lineup: Any
) -> None:
    """Two answers of one conversation may both have called `call_1`: a server that gives
    its calls no ids has them numbered from 1 in each answer. Each result is its own
    answer's call's, the latest before it, and takes that tool's name, which Ollama links
    a result to its call by."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())
    messages = [
        {"role": "user", "content": "Weather and time?"},
        calling(called("call_1")),
        result("call_1", "Sunny"),
        calling(called("call_1", "get_time")),
        result("call_1", "Noon"),
    ]

    response = await opened.ask({"model": "standard", "messages": messages})

    assert message_of(response)["content"] == "Fine."
    [request] = model.requests
    assert [said for said in request.messages if isinstance(said, ToolResult)] == [
        ToolResult("call_1", "get_weather", "Sunny"),
        ToolResult("call_1", "get_time", "Noon"),
    ]


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize(
    ("script", "answered"),
    [((TextDelta("It is sunny."), DONE), False), ((IZMIR, CALLS_DONE), True)],
    ids=["words", "a call"],
)
async def test_a_stand_in_is_held_to_the_call_required_as_the_asked_model_is(
    gateway: Gateway, lineup: Any, db: AsyncSession, script: Any, answered: bool, stream: bool
) -> None:
    """Whoever answered: the model asked in another's place is sent the requirement, and
    its answer waits for the call as the asked model's does. In words, the 502 status and
    nothing of them, for a stream too, counted all the same; with the call, the answer,
    which names it."""
    lineup.add("deep", ProviderUnavailableError("busy"), then=["plain"])
    plain = lineup.add("plain", *script)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(with_tools(model="deep", tool_choice="required", stream=stream))

    [request] = plain.requests
    assert request.must_call == MustCall()
    if answered:
        assert response.status_code == 200, response.text
        named_as = events_of(response)[0]["model"] if stream else response.json()["model"]
        assert named_as == "plain"
    else:
        assert (response.status_code, response.headers["content-type"]) == (502, JSON)
        assert response.json() == openais(
            f"{NOT_CALLED} {COUNTED}", kind="server_error", code=None, param="tool_choice"
        )
        assert "sunny" not in response.text
    # The asked model's request, at its price, whoever answered.
    [entry] = await ledger(db)
    assert (entry.model, entry.input_tokens, entry.output_tokens) == ("deep", 12, 5)


async def test_a_shutdown_while_words_wait_for_the_call_required_is_the_503_and_no_stream(
    open_app: Any,
    settings: Settings,
    migrated: str,
    lineup: Any,
    plans_with: Any,
    db: AsyncSession,
) -> None:
    """The words wait in the relay for a call that never comes: a shutdown ends the
    request as it ends a whole answer's, the 503 status, and nothing of the words is
    handed on on the way out. Without the requirement the same script is the stream that
    ends with the error (the test of a streamed answer's shutdown, after a piece)."""
    assert migrated
    never = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half an "), never, DONE)
    plans = plans_with(plans=DEV, models=lineup.names)
    async with (
        asyncio.timeout(PATIENCE_S),
        open_app(settings, catalog=lineup.catalog(), plans=plans) as program,
    ):
        key = await keyed(program, db)
        body = with_tools(stream=True, tool_choice="required")
        asking = asyncio.create_task(program.post(COMPLETIONS, json=body, headers=bearer(key)))
        await held(model)
        # Leaving the block is the shutdown.
    response = await ended(asking)

    assert (response.status_code, response.headers["content-type"]) == (503, JSON)
    assert response.json() == openais(
        "This server is stopping, and the answer wasn't finished. Try again in a moment.",
        kind="service_unavailable_error",
        code=None,
    )
    assert "Half" not in response.text
    assert model.closed.is_set()
    assert await ledger(db) == []
    assert [named(prefix) for prefix in ("request-", "hang-up-", "hold-")] == [[], [], []]


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_a_model_that_fails_while_words_wait_for_the_call_required_is_its_status(
    gateway: Gateway, lineup: Any, db: AsyncSession, stream: bool
) -> None:
    """Nothing was handed on, so the failure is a status for a stream too, by the code
    the model's failure is answered with: never a stream that begins with the words on
    its way out and ends in an error. Without the requirement the same script is that
    stream (the test of a model that fails after a piece)."""
    lineup.add("standard", TextDelta("Half an "), StreamInterruptedError("cut"))
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(with_tools(tool_choice="required", stream=stream))

    assert (response.status_code, response.headers["content-type"]) == (502, JSON)
    assert response.json() == openais(
        BROKE_OFF,
        kind="server_error",
        code=None,
    )
    assert "Half" not in response.text
    assert await ledger(db) == []


# A model's server may refuse an answer for what it did with the request's tools once the
# answer is written, as Groq's layer does at the end of its stream: no call where one was
# required, a call where none was offered, or a call its schema doesn't take.


def refused_for_its_tools() -> ToolUseFailedError:
    """A model's server that refused the answer for its use of tools, as the model's
    client raises it: in its server's words, which may name a tool and must stay out of
    the log."""
    return ToolUseFailedError(
        "groq refused the model's answer for its use of tools: Tool choice is required, but"
        " model did not call a tool (QUOTEDMARK)"
    )


def refused_line(request_id: uuid.UUID) -> str:
    """The log's line for a request whose model's server refused an answer without the
    call it requires."""
    return (
        f"request {request_id}: the model's server refused an answer with no call of the tool"
        " its request requires (ToolUseFailedError), and it is answered as tool_not_called"
    )


MODEL_FAILED = openais("The model's server failed.", kind="server_error", code=None)
"""What a request whose model failed (`model_error`) is answered with: whole, and as a
stream's last event."""
MODEL_FAILED_COUNTED = openais(
    f"The model's server failed. {COUNTED}", kind="server_error", code=None
)
"""The same, for a request counted all the same: its model's server refused the answer
for its use of tools after something was written, or its model, offered no tools, called
one."""


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize(
    ("choice", "required"),
    [("required", MustCall()), (NAMED, MustCall("get_weather"))],
    ids=["any tool", "the one named"],
)
@pytest.mark.parametrize(
    "before",
    [(ReasoningDelta("Hm."), TextDelta("It is sunny.")), ()],
    ids=["after a thought and words", "before anything"],
)
async def test_a_call_required_whose_answer_its_server_refused_is_the_502_of_one_not_made(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
    before: tuple[Any, ...],
    choice: Any,
    required: MustCall,
    stream: bool,
) -> None:
    """The model's server held the answer to the call itself, and refused it: the same as
    an answer that ends without it here. Nothing was handed on, so a stream never began:
    the 502 status, with `param` `tool_choice`, `x-should-retry: false`, and nothing of
    the thought or the words. What the model wrote is counted all the same, by guess,
    which the error says once; before anything was written, nothing is counted, and
    the error says nothing of it, the hold given back. The log says how it failed once,
    by the request's id and the error's kind, never its text, then what is counted."""
    model = lineup.add("standard", *before, refused_for_its_tools())
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    [(key_id, _)] = (await keys_listed(opened.browser)).values()

    response = await opened.ask(
        asked(tools=[WEATHER, CLOCK_TOOL], tool_choice=choice, stream=stream, **WITH_USAGE)
    )

    request_id = server_ids.made[-1]
    assert response.status_code == 502
    assert response.headers["content-type"] == JSON
    assert response.headers["x-should-retry"] == "false"
    said = f"{NOT_CALLED} {COUNTED}" if before else NOT_CALLED
    assert response.json() == openais(said, kind="server_error", code=None, param="tool_choice")
    assert "Hm." not in response.text
    assert "sunny" not in response.text
    [request] = model.requests
    assert request.must_call == required
    if before:
        read = prompt_tokens([User("Name a bike part.")], [WEATHER_SPEC, CLOCK_SPEC])
        written = tokens_in("Hm.") + tokens_in("It is sunny.")
        [entry] = await ledger(db)
        assert (entry.reservation_id, entry.key_id) == (request_id, key_id)
        assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (read, written, True)
        assert await sums(db) == {key_id: (read + written, 1)}
        assert await opened.session() == (read + written, 0)
        assert told(caplog, request_id) == [
            refused_line(request_id),
            counted_line(request_id, read, written, guessed=True),
        ]
    else:
        assert await ledger(db) == []
        assert await sums(db) == {key_id: (0, 0)}
        assert await opened.session() == (0, 0)
        assert told(caplog, request_id) == [refused_line(request_id)]
    assert "QUOTEDMARK" not in caplog.text


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize(
    "before", [(), (ReasoningDelta("Hm."),)], ids=["before anything", "after a thought"]
)
async def test_a_refusal_for_its_tools_before_anything_has_the_stand_in_asked_and_after_not(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    db: AsyncSession,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
    before: tuple[Any, ...],
    stream: bool,
) -> None:
    """Before anything was handed on, the walk moves on as after any failure: the model
    that stands in is asked, held to the call, and its call is the answer. After a
    thought the answer is the asked model's, though the program was given nothing of it:
    the stand-in is never asked, and the request is the 502 of a call not made, its
    thought counted by guess."""
    lineup.add("standard", *before, refused_for_its_tools(), then=["second"])
    second = lineup.add("second", IZMIR, CALLS_DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(with_tools(tool_choice="required", stream=stream))

    request_id = server_ids.made[-1]
    if before:
        assert second.requests == []
        assert (response.status_code, response.headers["content-type"]) == (502, JSON)
        assert response.json() == openais(
            f"{NOT_CALLED} {COUNTED}", kind="server_error", code=None, param="tool_choice"
        )
        read = prompt_tokens([User("Weather in İzmir?")], [WEATHER_SPEC])
        assert told(caplog, request_id) == [
            refused_line(request_id),
            counted_line(request_id, read, tokens_in("Hm."), guessed=True),
        ]
        [entry] = await ledger(db)
        assert (entry.output_tokens, entry.estimated) == (tokens_in("Hm."), True)
    else:
        [request] = second.requests
        assert request.must_call == MustCall()
        if stream:
            of = partial(chunk, request_id, clock.now, model="second")
            assert events_of(response) == [
                of({"role": "assistant", "content": ""}),
                of({"tool_calls": [{"index": 0, **IZMIR_SAID}]}),
                of({}, finish_reason="tool_calls"),
                "[DONE]",
            ]
        else:
            assert message_of(response)["tool_calls"] == [IZMIR_SAID]
            assert response.json()["model"] == "second"
        assert told(caplog, request_id) == [
            f"request {request_id}: model standard failed (ToolUseFailedError), and second is"
            " asked next",
            f"request {request_id}: model second answered in place of standard",
        ]
        assert len(await ledger(db)) == 1
    assert "QUOTEDMARK" not in caplog.text


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_a_refusal_for_its_tools_after_the_call_required_was_handed_on_is_the_models_failure(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    db: AsyncSession,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
    stream: bool,
) -> None:
    """The call was kept, and handed on: the request had what it required, and the
    refusal is its model's failure as any other after something was handed on, but
    counted all the same, by guess, the call's tokens in it. Streamed, the call's chunk
    and then the error, the stream's last event; whole, the 502 of a model that failed,
    with `x-should-retry: false`. Each says once that it was counted. Never
    `tool_not_called`."""
    lineup.add("standard", IZMIR, refused_for_its_tools())
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    [(key_id, _)] = (await keys_listed(opened.browser)).values()

    response = await opened.ask(with_tools(tool_choice="required", stream=stream))

    request_id = server_ids.made[-1]
    if stream:
        of = partial(chunk, request_id, clock.now)
        assert events_of(response) == [
            of({"role": "assistant", "content": ""}),
            of({"tool_calls": [{"index": 0, **IZMIR_SAID}]}),
            MODEL_FAILED_COUNTED,
        ]
    else:
        assert (response.status_code, response.headers["content-type"]) == (502, JSON)
        assert response.headers["x-should-retry"] == "false"
        assert response.json() == MODEL_FAILED_COUNTED
    read = prompt_tokens([User("Weather in İzmir?")], [WEATHER_SPEC])
    [entry] = await ledger(db)
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (
        read,
        call_tokens(IZMIR),
        True,
    )
    assert await sums(db) == {key_id: (read + call_tokens(IZMIR), 1)}
    assert await opened.session() == (read + call_tokens(IZMIR), 0)
    assert told(caplog, request_id) == [
        f"request {request_id}: the model failed (ToolUseFailedError), and it is answered as"
        " model_error",
        counted_line(request_id, read, call_tokens(IZMIR), guessed=True),
    ]
    assert "QUOTEDMARK" not in caplog.text


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_a_refusal_for_its_tools_after_a_call_of_another_than_the_one_named_is_counted(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
    stream: bool,
) -> None:
    """A call of another tool was dropped as it came: no call was kept, and the request is
    the 502 of a call not made, its status for a stream too, with `x-should-retry:
    false`. The call dropped was counted by guess as it was dropped, and nothing else was
    written: it alone is counted, which the error says once."""
    lineup.add("standard", THE_TIME, refused_for_its_tools())
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    [(key_id, _)] = (await keys_listed(opened.browser)).values()

    response = await opened.ask(
        asked(tools=[WEATHER, CLOCK_TOOL], tool_choice=NAMED, stream=stream)
    )

    request_id = server_ids.made[-1]
    assert (response.status_code, response.headers["content-type"]) == (502, JSON)
    assert response.headers["x-should-retry"] == "false"
    assert response.json() == openais(
        f"{NOT_CALLED} {COUNTED}", kind="server_error", code=None, param="tool_choice"
    )
    read = prompt_tokens([User("Name a bike part.")], [WEATHER_SPEC, CLOCK_SPEC])
    written = call_tokens(THE_TIME)
    [entry] = await ledger(db)
    assert (entry.reservation_id, entry.key_id, entry.credits) == (
        request_id,
        key_id,
        read + written,
    )
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (read, written, True)
    assert await sums(db) == {key_id: (read + written, 1)}
    assert await opened.session() == (read + written, 0)
    assert told(caplog, request_id) == [
        refused_line(request_id),
        f"request {request_id}: dropped 1 of the model's calls, of other tools than the one"
        " its request requires",
        counted_line(request_id, read, written, guessed=True),
    ]
    assert "QUOTEDMARK" not in caplog.text


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize(
    "more",
    [
        {"tools": [WEATHER]},
        {"tools": [WEATHER], "tool_choice": "auto"},
        {"tools": [WEATHER], "tool_choice": "none"},
        {},
    ],
    ids=["tool_choice left out", "auto", "none", "no tools"],
)
@pytest.mark.parametrize(
    "before", [(ReasoningDelta("Hm."),), ()], ids=["after a thought", "before anything"]
)
async def test_a_refusal_for_its_tools_of_a_request_that_requires_no_call_is_the_models_failure(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    db: AsyncSession,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
    before: tuple[Any, ...],
    more: Any,
    stream: bool,
) -> None:
    """As a model's server refuses a call where no tool was offered, or one its schema
    doesn't take: no call was required, so nothing waited, and the refusal is its model's
    failure, as any other, but one whoever sends the request can bring about. After a
    thought it is counted all the same, by guess: whole, the 502 of a model that failed,
    which says once that it was counted, with `x-should-retry: false`; streamed, the
    thought and then that error, the stream's last event. Before anything, nothing is
    counted: that 502, no stream having begun, which says nothing of it and has no
    `x-should-retry`. Never the words of a call not made, which the request never asked
    for, nor of an answer that broke off."""
    model = lineup.add("standard", *before, refused_for_its_tools())
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    [(key_id, _)] = (await keys_listed(opened.browser)).values()

    response = await opened.ask(asked(stream=stream, **more))

    request_id = server_ids.made[-1]
    [request] = model.requests
    assert request.must_call is None
    failed = MODEL_FAILED_COUNTED if before else MODEL_FAILED
    if stream and before:
        of = partial(chunk, request_id, clock.now)
        assert events_of(response) == [
            of({"role": "assistant", "content": ""}),
            of({"reasoning": "Hm."}),
            failed,
        ]
    else:
        assert (response.status_code, response.headers["content-type"]) == (502, JSON)
        assert response.headers.get("x-should-retry") == ("false" if before else None)
        assert response.json() == failed
    line = (
        f"request {request_id}: the model failed (ToolUseFailedError), and it is answered as"
        " model_error"
    )
    if before:
        shown = [WEATHER_SPEC] if more.get("tools") and more.get("tool_choice") != "none" else []
        read = prompt_tokens([User("Name a bike part.")], shown)
        [entry] = await ledger(db)
        assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (
            read,
            tokens_in("Hm."),
            True,
        )
        assert await sums(db) == {key_id: (read + tokens_in("Hm."), 1)}
        assert await opened.session() == (read + tokens_in("Hm."), 0)
        assert told(caplog, request_id) == [
            line,
            counted_line(request_id, read, tokens_in("Hm."), guessed=True),
        ]
    else:
        assert await ledger(db) == []
        assert await opened.session() == (0, 0)
        assert told(caplog, request_id) == [line]
    assert "QUOTEDMARK" not in caplog.text


@pytest.mark.parametrize(
    ("after", "body", "senders"),
    [
        ((refused_for_its_tools(),), with_tools(tool_choice="required"), True),
        ((IZMIR, CALLS_DONE), asked(), True),
        ((StreamInterruptedError("cut"),), with_tools(tool_choice="required"), False),
    ],
    ids=["refused for its tools", "a call by a model offered none", "broke off"],
)
async def test_answers_that_fail_by_their_senders_doing_never_have_their_model_asked_last(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    caplog: pytest.LogCaptureFixture,
    after: tuple[Any, ...],
    body: Any,
    senders: bool,
) -> None:
    """Any program with a key can have its answers refused for their tools, or have a
    model it offers no tools call one, as often as it likes: each try ended once its
    model wrote a thought, an answer for the model's breaker, which all share. A plain
    question after ten still goes to the model first. The same requests with an answer
    that broke off in their place open the breaker at the fifth, and the plain question
    goes to its stand-in."""
    model = lineup.add("standard", ReasoningDelta("Hm."), *after, then=["second"])
    second = lineup.add("second", TextDelta("From the stand-in."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog)

    for _ in range(2 * AT_LEAST):
        refused = await opened.ask(body)
        assert refused.status_code == 502
    model.script = [TextDelta("From the model."), DONE]
    plain = await opened.ask(asked())

    breaker = catalog.get("standard").breaker
    if senders:
        assert breaker.failing(clock.now) is None
        assert message_of(plain)["content"] == "From the model."
        assert (len(model.requests), second.requests) == (2 * AT_LEAST + 1, [])
        assert "requests failed" not in caplog.text
    else:
        assert breaker.failing(clock.now) is not None
        assert message_of(plain)["content"] == "From the stand-in."
        assert len(model.requests) == AT_LEAST  # its stand-in asked first from the sixth
        assert "model standard: 5 of its last 5 requests failed" in caplog.text


@pytest.mark.parametrize(
    ("script", "choice"),
    [
        ((TextDelta("It is sunny."), Finish(FinishReason.STOP, Usage(100, 100))), "required"),
        ((ReasoningDelta("x" * 1_000), refused_for_its_tools()), "auto"),
    ],
    ids=["a call required and not made", "refused for its tools"],
)
async def test_answers_that_fail_by_their_senders_doing_reach_the_usage_limit(
    gateway: Gateway, lineup: Any, db: AsyncSession, script: Any, choice: str
) -> None:
    """What such answers cost is the account's usage, and its limits bound them: the
    first request, admitted with less room than it asked for, fails and uses up the
    session, by its server's count or by guess; the next is refused until the session
    starts over, `insufficient_quota`, and asks no model. Before this step both cost
    nothing, and a program could have its model write for ever."""
    model = lineup.add("standard", *script)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog, session=200))

    failed = await opened.ask(with_tools(tool_choice=choice))
    model.script = [TextDelta("Never."), DONE]
    refused = await opened.ask(asked())

    assert failed.status_code == 502, failed.text
    [entry] = await ledger(db)
    assert entry.credits >= 200
    assert await opened.session() == (entry.credits, 0)
    assert refused.status_code == 429
    assert refused.headers["x-should-retry"] == "false"
    assert refused.json()["error"]["code"] == "insufficient_quota"
    assert len(model.requests) == 1


async def test_only_a_failure_its_sender_can_bring_about_is_counted_and_says_so(
    gateway: Gateway, lineup: Any, db: AsyncSession, server_ids: Any
) -> None:
    """Of the same thought and words, a model whose answer broke off, or whose server
    failed, costs nothing and says nothing of it, with no `x-should-retry`; refused for
    its use of tools, with no call required, it is counted, and says so once."""
    model = lineup.add("standard")
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    said: dict[str, tuple[Any, str | None]] = {}
    ids: dict[str, uuid.UUID] = {}

    for name, error in (
        ("broke off", StreamInterruptedError("cut")),
        ("failed", ProviderError("broken")),
        ("refused for its tools", refused_for_its_tools()),
    ):
        model.script = [ReasoningDelta("Hm."), TextDelta("It is sunny."), error]
        response = await opened.ask(with_tools())
        ids[name] = server_ids.made[-1]
        assert response.status_code == 502, name
        said[name] = (response.json()["error"]["message"], response.headers.get("x-should-retry"))

    assert said == {
        "broke off": (BROKE_OFF, None),
        "failed": ("The model's server failed.", None),
        "refused for its tools": (f"The model's server failed. {COUNTED}", "false"),
    }
    assert [entry.reservation_id for entry in await ledger(db)] == [ids["refused for its tools"]]


# A thought's signature, which the model's server gave with a call, goes back with it
# (ADR 0038).

SIGNED_IZMIR = replace(IZMIR, signature="Q2lj")
"""`IZMIR`, with the signature its model's server gave with it, as the Gemini API's do."""


def signature_said(signature: Any) -> Any:
    """What a call is said with beside it, and sent back with, for its signature."""
    return {"extra_content": {"google": {"thought_signature": signature}}}


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_a_models_signed_call_says_its_signature_after_its_function_and_another_nothing(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any, stream: bool
) -> None:
    """Two calls, as the Gemini API makes them: the first with its signature, as the
    model's server gave it, and the second, which has none, with no such member, `null`
    or empty, whole or streamed."""
    lineup.add("standard", SIGNED_IZMIR, THE_TIME, CALLS_DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(asked(tools=[WEATHER, CLOCK_TOOL], stream=stream))

    if stream:
        of = partial(chunk, server_ids.made[-1], clock.now)
        assert events_of(response) == [
            of({"role": "assistant", "content": ""}),
            of({"tool_calls": [{"index": 0, **IZMIR_SAID, **signature_said("Q2lj")}]}),
            of({"tool_calls": [{"index": 1, **THE_TIME_SAID}]}),
            of({}, finish_reason="tool_calls"),
            "[DONE]",
        ]
    else:
        assert message_of(response)["tool_calls"] == [
            IZMIR_SAID | signature_said("Q2lj"),
            THE_TIME_SAID,
        ]
    # After its function, as the Gemini API's own layer writes it.
    assert response.text.count("extra_content") == 1
    assert (
        '"arguments":"{\\"city\\":\\"İzmir\\",\\"days\\":[1,2]}"},'
        '"extra_content":{"google":{"thought_signature":"Q2lj"}}}'
    ) in response.text


async def test_a_call_sent_back_as_it_came_goes_to_the_model_with_its_signature_unchanged(
    gateway: Gateway, lineup: Any
) -> None:
    """The loop, in process: the answer's message handed back as the program read it,
    with a result for each call. The model's next request holds each call as it was made,
    the first with its signature and the second without, which its client sends on."""
    model = lineup.add("standard", SIGNED_IZMIR, THE_TIME, CALLS_DONE)
    opened = await gateway.opened(lineup.catalog())
    question = {"role": "user", "content": "Weather and time?"}

    called_them = await opened.ask(
        {"model": "standard", "messages": [question], "tools": [WEATHER, CLOCK_TOOL]}
    )
    model.script = [TextDelta("Sunny, at noon."), DONE]
    answered = await opened.ask(
        {
            "model": "standard",
            "messages": [
                question,
                message_of(called_them),
                result("call_1", "Sunny"),
                result("call_2", "Noon"),
            ],
            "tools": [WEATHER, CLOCK_TOOL],
        }
    )

    assert message_of(answered)["content"] == "Sunny, at noon."
    _, second = model.requests
    earlier = second.messages[1]
    assert earlier == Assistant("", tool_calls=(SIGNED_IZMIR, THE_TIME))
    assert isinstance(earlier, Assistant)
    assert [call.signature for call in earlier.tool_calls] == ["Q2lj", ""]


@pytest.mark.parametrize(
    ("beside", "signature"),
    [
        ({}, ""),
        ({"extra_content": None}, ""),
        ({"extra_content": {}}, ""),
        ({"extra_content": {"google": None}}, ""),
        ({"extra_content": {"google": {}}}, ""),
        ({"extra_content": {"google": {"thought_signature": None}}}, ""),
        ({"extra_content": {"google": {"thought_signature": ""}}}, ""),
        (signature_said("Q2lj"), "Q2lj"),
        # Members beside them are passed over, at either level.
        (
            {
                "extra_content": {
                    "google": {"thought_signature": "Q2lj", "thought": True},
                    "another": {"x": 1},
                }
            },
            "Q2lj",
        ),
    ],
    ids=[
        "left out",
        "extra_content null",
        "extra_content empty",
        "google null",
        "google empty",
        "thought_signature null",
        "thought_signature empty",
        "a signature",
        "members beside",
    ],
)
async def test_an_earlier_calls_signature_is_taken_as_it_came_and_none_said_is_none(
    gateway: Gateway, lineup: Any, beside: Any, signature: str
) -> None:
    """Nothing looks into it, or asks which model made it."""
    model = lineup.add("standard", TextDelta("Sunny."), DONE)
    opened = await gateway.opened(lineup.catalog())
    messages = [EARLIER, calling(called() | beside), result()]

    response = await opened.ask({"model": "standard", "messages": messages})

    assert message_of(response)["content"] == "Sunny."
    [request] = model.requests
    assert request.messages[1] == Assistant(
        "", tool_calls=(ToolCall("call_1", "get_weather", {}, signature),)
    )


async def test_a_programs_signature_that_cant_be_stored_reaches_the_model_made_storable(
    gateway: Gateway, lineup: Any
) -> None:
    """U+0000 and half a surrogate pair, as a program may send them: U+FFFD, made so
    where the body is read, as every string of it is."""
    model = lineup.add("standard", TextDelta("Sunny."), DONE)
    opened = await gateway.opened(lineup.catalog())
    messages = [EARLIER, calling(called() | signature_said("Q2\x00l\ud800j")), result()]

    response = await sent_as_text(opened, {"model": "standard", "messages": messages})

    assert response.status_code == 200, response.text
    [request] = model.requests
    earlier = request.messages[1]
    assert isinstance(earlier, Assistant)
    [call] = earlier.tool_calls
    assert call.signature == "Q2�l�j"


async def test_a_signature_in_a_message_that_isnt_an_earlier_answer_changes_nothing(
    gateway: Gateway, lineup: Any
) -> None:
    """Calls are passed over there, and so is what they were sent with: the model's
    request is the one of the same message without them."""
    model = lineup.add("standard", TextDelta("Sunny."), DONE)
    opened = await gateway.opened(lineup.catalog())
    plain = {"role": "user", "content": "Weather?"}
    with_calls = plain | {"tool_calls": [called() | signature_said("Q2lj")]}

    responses = [
        await opened.ask({"model": "standard", "messages": [message], "tools": [WEATHER]})
        for message in (plain, with_calls)
    ]

    assert [response.status_code for response in responses] == [200, 200]
    first, second = model.requests
    assert second == first
    assert second.messages == [User("Weather?")]


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize(
    ("script", "more", "kept"),
    [
        # The first call kept, with its own, and never the dropped one's.
        ((IZMIR, replace(THE_TIME, signature="Um9t")), {"parallel_tool_calls": False}, IZMIR),
        (
            (SIGNED_IZMIR, replace(THE_TIME, signature="Um9t")),
            {"parallel_tool_calls": False},
            SIGNED_IZMIR,
        ),
        # The call of the tool named, after a signed call of another, which is dropped and
        # takes its signature with it.
        ((replace(THE_TIME, signature="Um9t"), IZMIR), {"tool_choice": NAMED}, IZMIR),
        ((THE_TIME, SIGNED_IZMIR), {"tool_choice": NAMED}, SIGNED_IZMIR),
    ],
    ids=[
        "one call, the second signed",
        "one call, both signed",
        "a tool named, another's call signed",
        "a tool named, its call signed",
    ],
)
async def test_the_call_kept_of_several_carries_its_own_signature_and_never_a_dropped_ones(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    script: Any,
    more: Any,
    kept: ToolCall,
    stream: bool,
) -> None:
    lineup.add("standard", *script, CALLS_DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(asked(tools=[WEATHER, CLOCK_TOOL], stream=stream, **more))

    said = IZMIR_SAID | (signature_said(kept.signature) if kept.signature else {})
    if stream:
        of = partial(chunk, server_ids.made[-1], clock.now)
        assert events_of(response)[1] == of({"tool_calls": [{"index": 0, **said}]})
    else:
        assert message_of(response)["tool_calls"] == [said]
    assert "Um9t" not in response.text


async def test_a_signature_on_an_earlier_call_adds_nothing_to_the_guess_at_the_prompt(
    gateway: Gateway, lineup: Any, db: AsyncSession
) -> None:
    """The same request, its earlier call with a long signature and without, to a model
    that isn't sent signatures: the same credits held, and the same prompt counted by
    guess in the ledger."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Sunny."), hold, Finish(FinishReason.STOP, None))
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    holding: list[int] = []
    besides: list[Any] = [{}, signature_said("Q2lj" * 176)]

    for beside in besides:
        hold.clear()
        messages = [EARLIER, calling(called() | beside), result()]
        asking = opened.asking({"model": "standard", "messages": messages, "tools": [WEATHER]})
        try:
            await held(model)
            holding.append((await opened.session())[1])
        finally:
            hold.set()
        assert (await ended(asking)).status_code == 200

    unsigned, signed = await ledger(db)
    earlier = model.requests[1].messages[1]
    assert isinstance(earlier, Assistant)
    assert [call.signature for call in earlier.tool_calls] == ["Q2lj" * 176]
    assert holding[0] == holding[1] > 0
    assert (signed.input_tokens, signed.credits) == (unsigned.input_tokens, unsigned.credits)
    assert signed.input_tokens == prompt_tokens(model.requests[0].messages, [WEATHER_SPEC])


# A model that is sent back the thoughts' signatures of a request's earlier calls reads
# them: Actio's guess at a request to it counts them, at four bytes a token, and at a
# request to any other model nothing (ADR 0038, revision of 2026-12-03).

SIGNATURE = "Q2lj" * 100
"""A thought's signature of 400 characters: 100 tokens by Actio's guess."""
SIGNATURE_TOKENS = 100

SENT_BACK: list[Message] = [
    User("What is a derailleur?"),
    Assistant("", tool_calls=(ToolCall("call_1", "get_weather", {}, SIGNATURE),)),
    ToolResult("call_1", "get_weather", "Sunny, 18 degrees."),
]
"""The loop's second request (`looped`), as the models are sent it."""


def looped(signature: str = SIGNATURE) -> Any:
    """The loop's second request, which offers `WEATHER`: a question, an earlier answer's
    call sent back with `signature`, or with none when it is empty, and its result."""
    beside = signature_said(signature) if signature else {}
    messages = [EARLIER, calling(called() | beside), result()]
    return {"model": "standard", "messages": messages, "tools": [WEATHER]}


@pytest.mark.parametrize(
    "finish", [Finish(FinishReason.STOP, None), DONE], ids=["without a count", "with one"]
)
async def test_a_model_sent_signatures_has_them_held_and_counted_by_guess(
    gateway: Gateway, lineup: Any, db: AsyncSession, finish: Finish
) -> None:
    """The same request, its earlier call with the signature and without: while the
    answer is held, the credits held are for 100 tokens more with it. Finished without a
    count, its row reads the prompt and the 100, and the other the prompt alone; with
    its server's count, that count."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Sunny."), hold, finish, thought_signatures=True)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    holding: list[int] = []

    for signature in ("", SIGNATURE):
        hold.clear()
        asking = opened.asking(looped(signature))
        try:
            await held(model)
            holding.append((await opened.session())[1])
        finally:
            hold.set()
        assert (await ended(asking)).status_code == 200

    tokens = prompt_tokens(SENT_BACK, [WEATHER_SPEC])
    assert model.requests[1].messages == SENT_BACK
    assert holding[1] - holding[0] == held_for_prompt(tokens + SIGNATURE_TOKENS) - held_for_prompt(
        tokens
    )
    unsigned, signed = await ledger(db)
    if finish.usage is None:
        assert (unsigned.input_tokens, unsigned.estimated) == (tokens, True)
        assert (signed.input_tokens, signed.estimated) == (tokens + SIGNATURE_TOKENS, True)
    else:
        assert (signed.input_tokens, signed.output_tokens, signed.estimated) == (12, 5, False)


@pytest.mark.parametrize("sent_them", [True, False], ids=["sent signatures", "not sent them"])
async def test_what_a_request_takes_of_its_models_budget_is_the_request_as_that_model_is_sent_it(
    gateway: Gateway, lineup: Any, clock: Any, budgets: Budgets, sent_them: bool
) -> None:
    """Read while the answer is held: the prompt, and the 100 tokens of the signature
    for a model that is sent it. A day's bucket, of 90,000 kept, refills about a token a
    second, so the take's key outlives the test by minutes, its clock standing still."""
    hold = asyncio.Event()
    model = lineup.add(
        "standard",
        TextDelta("Sunny."),
        hold,
        Finish(FinishReason.STOP, None),
        budget={"tokens_a_day": 100_000},
        thought_signatures=sent_them,
    )
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog)
    budget = budget_of(catalog, "standard")

    asking = opened.asking(looped())
    try:
        await held(model)
        while_held = await taken(budgets, budget, clock.now)
    finally:
        hold.set()
    assert (await ended(asking)).status_code == 200

    tokens = prompt_tokens(SENT_BACK, [WEATHER_SPEC])
    assert while_held == {"tokens a day": tokens + (SIGNATURE_TOKENS if sent_them else 0)}


async def test_a_chain_holds_the_credits_by_the_largest_request_and_counts_by_the_one_answering(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A model that isn't sent signatures, and a stand-in that is: the credits are held
    for the request as the stand-in reads it, whoever answers. Answered by the first,
    without a count, the row reads the prompt alone; answered by the stand-in, the first
    having failed before its first word, the prompt and the signature's 100."""
    hold = asyncio.Event()
    first = lineup.add(
        "standard", TextDelta("Sunny."), hold, Finish(FinishReason.STOP, None), then=["signed"]
    )
    lineup.add(
        "signed", TextDelta("Sunny."), Finish(FinishReason.STOP, None), thought_signatures=True
    )
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    asking = opened.asking(looped())
    try:
        await held(first)
        holding = (await opened.session())[1]
    finally:
        hold.set()
    by_first = await ended(asking)
    first.script = [ProviderUnavailableError("busy")]
    by_stand_in = await opened.ask(looped())

    tokens = prompt_tokens(SENT_BACK, [WEATHER_SPEC])
    assert holding == held_for_prompt(tokens + SIGNATURE_TOKENS) + LONGEST
    assert (by_first.json()["model"], by_stand_in.json()["model"]) == ("standard", "signed")
    answered, stood_in = await ledger(db)
    assert (answered.input_tokens, answered.estimated) == (tokens, True)
    assert (stood_in.input_tokens, stood_in.estimated) == (tokens + SIGNATURE_TOKENS, True)
    assert told(caplog, server_ids.made[-1]) == [
        f"request {server_ids.made[-1]}: model standard failed (ProviderUnavailableError), and"
        " signed is asked next",
        f"request {server_ids.made[-1]}: model signed answered in place of standard",
    ]


@pytest.mark.parametrize("written", ["Let me look. ", ""], ids=["after a word", "before one"])
async def test_a_program_that_hangs_up_pays_for_no_signature_its_model_isnt_sent(
    bare: Any, gateway: Gateway, lineup: Any, db: AsyncSession, written: str
) -> None:
    """The same chain, the first asked and held, and its program hanging up: what it
    wrote, if anything, is counted by guess, with the prompt as that model was sent it,
    without the signature the stand-in would have read."""
    never = asyncio.Event()
    words = [TextDelta(written)] if written else []
    first = lineup.add("standard", *words, never, DONE, then=["signed"])
    lineup.add("signed", TextDelta("Never."), DONE, thought_signatures=True)
    catalog = lineup.catalog()
    served: Bare = await bare(catalog, gateway.limited(catalog))
    sent: list[Any] = []
    hangs_up = asyncio.Event()
    read = False

    async def receive() -> Any:
        nonlocal read
        if not read:
            read = True
            body = looped() | {"stream": True}
            return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}
        await hangs_up.wait()
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        sent.append(message)

    asking = asyncio.create_task(served.app(served.scope(), receive, send))
    await held(first)
    hangs_up.set()
    await asyncio.wait_for(asking, PATIENCE_S)
    await asyncio.wait_for(first.closed.wait(), PATIENCE_S)

    [entry] = await ledger(db)
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (
        prompt_tokens(SENT_BACK, [WEATHER_SPEC]),
        tokens_in(written),
        True,
    )


async def test_a_model_sent_signatures_without_room_for_them_is_passed_over_for_one_that_isnt(
    gateway: Gateway, lineup: Any, server_ids: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """The asked model is sent signatures, and its room fits the prompt and not the
    prompt with the signature; its stand-in isn't sent them, with the same room: the
    stand-in answers, and the log says the first was passed over, with its room and the
    request as it would have been sent it. No line holds the signature."""
    caplog.set_level(logging.DEBUG)
    tokens = prompt_tokens(SENT_BACK, [WEATHER_SPEC])
    room = tokens + SIGNATURE_TOKENS // 2
    signed = lineup.add(
        "standard",
        TextDelta("Never."),
        DONE,
        then=["plain"],
        tokens_a_minute=room,
        thought_signatures=True,
    )
    lineup.add("plain", TextDelta("Sunny."), DONE, tokens_a_minute=room)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask(looped())

    request_id = server_ids.made[-1]
    assert response.json()["model"] == "plain"
    assert signed.requests == []
    assert told(caplog, request_id) == [
        f"request {request_id}: model standard has room for {room} tokens, and the request is"
        f" about {tokens + SIGNATURE_TOKENS}: it is passed over",
        f"request {request_id}: model plain answered in place of standard",
    ]
    assert "Q2lj" not in caplog.text


async def test_a_model_sent_signatures_without_budget_for_them_is_asked_after_one_that_isnt(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    budgets: Budgets,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The asked model is sent signatures, and its bucket of tokens has room for the
    prompt and half the signature: the look says it has no budget left for the request
    as it is sent it, and its stand-in, which isn't sent them, is asked first, and
    answers."""
    tokens = prompt_tokens(SENT_BACK, [WEATHER_SPEC])
    signed = lineup.add(
        "standard",
        TextDelta("Never."),
        DONE,
        then=["plain"],
        budget={"tokens_a_day": 100_000},
        thought_signatures=True,
    )
    lineup.add("plain", TextDelta("Sunny."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog)
    [day] = budget_of(catalog, "standard").buckets
    # Of the 90,000 kept a day, a key that lives most of one: 50 tokens short are 48 s.
    await budgets.add((day, day.size - tokens - SIGNATURE_TOKENS // 2), now=clock.now)

    response = await opened.ask(looped())

    request_id = server_ids.made[-1]
    assert response.json()["model"] == "plain"
    assert signed.requests == []
    assert told(caplog, request_id) == [
        f"request {request_id}: model standard has no budget left for the request for about"
        " 48 s (tokens a day): it is asked after those that have",
        f"request {request_id}: model plain answered in place of standard",
    ]


TOOLS_OF_THE_WRONG_FORM: list[tuple[Any, str, str]] = [
    (
        # The form of an earlier answer's calls, and of a result's id, is checked in any
        # message, whatever its role: what they say is passed over where they don't belong.
        {"messages": [{"role": "user", "content": "MARKER", "tool_calls": [1]}]},
        "messages[0].tool_calls[0]",
        "Input should be a valid dictionary or object to extract fields from",
    ),
    (
        {"messages": [{"role": "user", "content": "MARKER", "tool_call_id": 5}]},
        "messages[0].tool_call_id",
        "Input should be a valid string",
    ),
    (
        {"tools": [{"type": "function", "function": {"name": "get weather"}}]},
        "tools[0].function.name",
        "String should match pattern '^[A-Za-z0-9_-]{1,64}$'",
    ),
    (
        {"tools": [{"type": "function", "function": {"name": "x" * 65}}]},
        "tools[0].function.name",
        "String should match pattern '^[A-Za-z0-9_-]{1,64}$'",
    ),
    (
        {"tools": [{"type": "function", "function": {"name": ""}}]},
        "tools[0].function.name",
        "String should match pattern '^[A-Za-z0-9_-]{1,64}$'",
    ),
    (
        {"tools": [WEATHER, {"type": "function"}]},
        "tools[1]",
        "A tool of type `function` needs its `function`",
    ),
    (
        {"tools": [CLOCK_TOOL] * 129},
        "tools",
        "List should have at most 128 items after validation, not 129",
    ),
    (
        {"tools": [{"type": "function", "function": {"name": "f", "parameters": [1]}}]},
        "tools[0].function.parameters",
        "Input should be a valid dictionary",
    ),
    (
        {"tools": [WEATHER], "tool_choice": "always"},
        "tool_choice",
        "Input should be 'auto', 'none' or 'required'",
    ),
    (
        {"tools": [WEATHER], "tool_choice": 1},
        "tool_choice",
        'Input should be "auto", "none", "required", or an object that names a tool',
    ),
    (
        {"tools": [WEATHER], "tool_choice": {"type": "function"}},
        "tool_choice",
        "A choice of type `function` needs its `function`",
    ),
    (
        {"tools": [WEATHER], "parallel_tool_calls": "MARKER"},
        "parallel_tool_calls",
        "Input should be a valid boolean, unable to interpret input",
    ),
    # What an earlier answer gave beside a call, sent back: the form of each of its three
    # levels is checked, as every member's that the API knows, in any message, whatever
    # its role.
    *(
        (
            {"messages": [EARLIER, calling(called() | {"extra_content": wrong})]},
            "messages[1].tool_calls[0].extra_content",
            "Input should be a valid dictionary or object to extract fields from",
        )
        for wrong in ("MARKER", ["MARKER"], 7, True)
    ),
    *(
        (
            {"messages": [EARLIER, calling(called() | {"extra_content": {"google": wrong}})]},
            "messages[1].tool_calls[0].extra_content.google",
            "Input should be a valid dictionary or object to extract fields from",
        )
        for wrong in ("MARKER", ["MARKER"], 7)
    ),
    *(
        (
            {"messages": [EARLIER, calling(called() | signature_said(wrong))]},
            "messages[1].tool_calls[0].extra_content.google.thought_signature",
            "Input should be a valid string",
        )
        for wrong in ({"MARKER": 1}, ["MARKER"], 7, 7.5, True)
    ),
    (
        {
            "messages": [
                {
                    "role": "user",
                    "content": "Weather?",
                    "tool_calls": [called() | {"extra_content": "MARKER"}],
                }
            ]
        },
        "messages[0].tool_calls[0].extra_content",
        "Input should be a valid dictionary or object to extract fields from",
    ),
]


@pytest.mark.parametrize(("more", "param", "said"), TOOLS_OF_THE_WRONG_FORM)
async def test_a_tool_or_a_choice_of_the_wrong_form_is_the_bodys_400_and_leaves_nothing(
    gateway: Gateway, lineup: Any, db: AsyncSession, more: Any, param: str, said: str
) -> None:
    model = lineup.add("standard", TextDelta("Never."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(asked(**more))

    assert response.status_code == 400
    assert response.json()["error"]["param"] == param
    assert response.json()["error"]["message"].startswith(f"{PREFIX}`{param}`: {said}.")
    assert "MARKER" not in response.text
    assert model.requests == []
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)


def nested(depth: int, innermost: Any) -> Any:
    """`innermost` inside `depth` objects, each the member `a` of the one around it: with
    `{}` innermost, `depth` and one levels in all."""
    for _ in range(depth):
        innermost = {"a": innermost}
    return innermost


AT_THE_BOUND = nested(NESTED_AT_MOST - 1, {})
"""`NESTED_AT_MOST` objects inside each other, the most JSON passed on may hold."""
PAST_THE_BOUND = nested(NESTED_AT_MOST, {})
"""One level more."""


def a_tool(parameters: Any) -> Any:
    return {"type": "function", "function": {"name": "f", "parameters": parameters}}


def a_call(arguments: str) -> Any:
    """An earlier answer of one call, with these arguments, after a question."""
    return [EARLIER, calling(called(arguments=arguments))]


ARGUMENTS = "messages[1].tool_calls[0].function.arguments"


@pytest.mark.parametrize(
    ("body", "param", "said"),
    [
        *(
            (
                asked(tools=[a_tool(nested(depth, {"t": number}))]),
                "tools[0].function.parameters",
                "number",
            )
            for depth in (0, 30)
            for number in (math.nan, math.inf, -math.inf)
        ),
        (
            asked(tools=[a_tool({"t": [1, 2, {"u": math.nan}]})]),
            "tools[0].function.parameters",
            "number",
        ),
        *(
            (
                {"model": "standard", "messages": a_call(json.dumps(nested(depth, {"t": number})))},
                ARGUMENTS,
                "number",
            )
            for depth in (0, 30)
            for number in (math.nan, math.inf)
        ),
        *(
            (asked(tools=[a_tool(deep)]), "tools[0].function.parameters", "deep")
            for deep in (PAST_THE_BOUND, nested(5_000, {}))
        ),
        *(
            ({"model": "standard", "messages": a_call(json.dumps(deep))}, ARGUMENTS, "deep")
            for deep in (PAST_THE_BOUND, nested(5_000, {}))
        ),
        *(
            ({"model": "standard", "messages": a_call(arguments)}, ARGUMENTS, "object")
            for arguments in ("[1]", "1", "null", '"a"', "{", " ", "NaN")
        ),
    ],
)
async def test_json_passed_on_that_its_text_cant_write_or_nested_too_deep_is_the_bodys_400(
    gateway: Gateway, lineup: Any, db: AsyncSession, body: Any, param: str, said: str
) -> None:
    """`NaN`, `Infinity` and `-Infinity` at any depth of a tool's schema, or of an earlier
    call's arguments, which are JSON inside a string; one level past the bound, and 5,000,
    which Python reads; and arguments that are no object: never an error of the model's
    client while it writes the body, nor a 500."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    words = {
        "number": "Input should hold JSON's numbers alone, never NaN or Infinity",
        "deep": f"Input should hold {NESTED_AT_MOST} objects and lists inside each other at"
        " the most",
        "object": "Input should be JSON's text of an object, or empty for none",
    }

    response = await sent_as_text(opened, body)

    assert response.status_code == 400
    assert response.json() == openais(f"{PREFIX}`{param}`: {words[said]}.", code=None, param=param)
    assert model.requests == []
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)


async def test_1e999_which_python_reads_as_infinite_is_the_bodys_400_too(
    gateway: Gateway, lineup: Any
) -> None:
    model = lineup.add("standard", TextDelta("Never."), DONE)
    opened = await gateway.opened(lineup.catalog())
    text = json.dumps(asked(tools=[a_tool({"maximum": "HUGE"})])).replace('"HUGE"', "1e999")
    in_arguments = json.dumps({"model": "standard", "messages": a_call('{"t": 1e999}')})

    for sent, param in ((text, "tools[0].function.parameters"), (in_arguments, ARGUMENTS)):
        response = await asyncio.wait_for(
            opened.program.post(
                COMPLETIONS,
                content=sent.encode(),
                headers=bearer(opened.key) | {"content-type": JSON},
            ),
            PATIENCE_S,
        )
        assert response.status_code == 400, param
        assert response.json()["error"]["param"] == param
    assert model.requests == []


async def test_json_passed_on_at_the_bound_is_taken_whole(gateway: Gateway, lineup: Any) -> None:
    """`NESTED_AT_MOST` levels, a tool's schema and an earlier call's arguments: passed on
    to the model as they came."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())
    body = {
        "model": "standard",
        "messages": [*a_call(json.dumps(AT_THE_BOUND)), result()],
        "tools": [a_tool(AT_THE_BOUND)],
    }

    response = await opened.ask(body)

    assert response.status_code == 200, response.text
    [request] = model.requests
    [tool] = request.tools
    assert tool.parameters == AT_THE_BOUND
    assert request.messages[1] == Assistant(
        "", tool_calls=(ToolCall("call_1", "get_weather", AT_THE_BOUND),)
    )


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_a_models_call_is_taken_to_the_bound_and_one_level_past_it_is_its_failure(
    gateway: Gateway, lineup: Any, db: AsyncSession, stream: bool
) -> None:
    """At `NESTED_AT_MOST` levels its arguments are answered as they came; one level more
    is the model's failure, the 502 of `model_error`, nothing handed on, nothing counted,
    whole or streamed."""
    model = lineup.add("standard", ToolCall("call_1", "get_weather", AT_THE_BOUND), CALLS_DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    taken = await opened.ask(with_tools())
    model.script = [ToolCall("call_1", "get_weather", PAST_THE_BOUND), CALLS_DONE]
    refused = await opened.ask(with_tools(stream=stream))

    [call] = message_of(taken)["tool_calls"]
    assert json.loads(call["function"]["arguments"]) == AT_THE_BOUND
    assert (refused.status_code, refused.headers["content-type"]) == (502, JSON)
    assert refused.json() == openais("The model's server failed.", kind="server_error", code=None)
    assert len(await ledger(db)) == 1


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize(
    "arguments",
    [{"t": [1, {"u": math.nan}]}, PAST_THE_BOUND],
    ids=["a number JSON can't write", "one level past the bound"],
)
async def test_a_call_by_a_model_offered_no_tools_that_cant_be_passed_on_fails_no_more(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
    arguments: Any,
    stream: bool,
) -> None:
    """Never made storable, nor looked at: the call's guess alone is taken, which takes
    any arguments. The same failure as any call by a model offered none, and the same
    count, by guess, and nothing more said of it."""
    call = ToolCall("call_1", "get_weather", arguments)
    lineup.add("standard", call, CALLS_DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(asked(stream=stream))

    request_id = server_ids.made[-1]
    assert (response.status_code, response.headers["content-type"]) == (502, JSON)
    assert response.headers["x-should-retry"] == "false"
    assert response.json() == MODEL_FAILED_COUNTED
    read = prompt_tokens([User("Name a bike part.")])
    [entry] = await ledger(db)
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (
        read,
        call_tokens(call),
        True,
    )
    assert told(caplog, request_id) == [
        not_offered_line(request_id),
        counted_line(request_id, read, call_tokens(call), guessed=True),
    ]


async def test_empty_arguments_are_none(gateway: Gateway, lineup: Any) -> None:
    """As the model's client reads a call: `{}`."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.ask({"model": "standard", "messages": [*a_call(""), result()]})

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.messages[1] == Assistant("", tool_calls=(ToolCall("call_1", "get_weather", {}),))


async def test_what_body_doesnt_look_at_is_made_storable_where_it_is_taken(
    gateway: Gateway, lineup: Any
) -> None:
    """Half a surrogate pair and U+0000 in a tool's schema below the sixteen levels `Body`
    looks through, names of members too, and inside an earlier call's arguments, which
    `Body` sees as plain text: U+FFFD, and the request is answered."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())
    odd = {"description": "\ud800 and \x00", "\udc00": ["\x00"]}
    arguments = json.dumps({"city": "\ud800zmir", "\udc00": [{"x": "\x00"}]})
    assert "\\ud800" in arguments  # JSON's escape, inside the string
    body = {
        "model": "standard",
        "messages": [*a_call(arguments), result()],
        "tools": [a_tool(nested(30, odd))],
    }

    response = await sent_as_text(opened, body)

    assert response.status_code == 200, response.text
    [request] = model.requests
    [tool] = request.tools
    assert tool.parameters == nested(30, {"description": "� and �", "�": ["�"]})
    assert request.messages[1] == Assistant(
        "",
        tool_calls=(ToolCall("call_1", "get_weather", {"city": "�zmir", "�": [{"x": "�"}]}),),
    )


async def test_the_log_says_nothing_of_a_tool(
    gateway: Gateway, lineup: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """No name, no description, no argument, no result, no signature, at any level: a
    request that offers tools, and sends an earlier call back with its signature, one
    whose answer is a signed call, one whose calls after the first are dropped, one whose
    calls of another tool than the one named are, one whose model didn't call as
    required, and one whose model's signed call can't be passed on, whose error's text
    holds none of it either."""
    caplog.set_level(logging.DEBUG)
    call = ToolCall("call_1", "LOOKUPMARK", {"sku": "VALUEMARK"}, "SIGNATUREMARK")
    model = lineup.add(
        "standard", call, ToolCall("call_2", "LOOKUPMARK", {}, "SIGNATUREMARK"), CALLS_DONE
    )
    opened = await gateway.opened(lineup.catalog())
    tool = {
        "type": "function",
        "function": {
            "name": "LOOKUPMARK",
            "description": "DESCRIBEDMARK",
            "parameters": {"type": "object", "properties": {"SCHEMAMARK": {}}},
        },
    }
    messages = [
        {"role": "user", "content": "Is it in stock?"},
        calling(
            called("call_0", "LOOKUPMARK", '{"sku": "VALUEMARK"}') | signature_said("SIGNATUREMARK")
        ),
        result("call_0", "RESULTMARK"),
    ]

    answered = await opened.ask({"model": "standard", "messages": messages, "tools": [tool]})
    dropped = await opened.ask(
        {"model": "standard", "messages": messages, "tools": [tool], "parallel_tool_calls": False}
    )
    model.script = [
        ToolCall("call_3", "OTHERMARK", {"x": "VALUEMARK"}, "SIGNATUREMARK"),
        call,
        CALLS_DONE,
    ]
    other = {"type": "function", "function": {"name": "OTHERMARK"}}
    named = {"type": "function", "function": {"name": "LOOKUPMARK"}}
    another_dropped = await opened.ask(
        {"model": "standard", "messages": messages, "tools": [tool, other], "tool_choice": named}
    )
    model.script = [TextDelta("In stock."), DONE]
    not_called = await opened.ask(
        {"model": "standard", "messages": messages, "tools": [tool], "tool_choice": "required"}
    )
    streamed_call = await opened.ask(
        {"model": "standard", "messages": messages, "tools": [tool], "stream": True}
    )
    model.script = [
        ToolCall("call_4", "LOOKUPMARK", {"sku": math.nan}, "SIGNATUREMARK"),
        CALLS_DONE,
    ]
    unwritable = await opened.ask({"model": "standard", "messages": messages, "tools": [tool]})

    assert [
        r.status_code
        for r in (answered, dropped, another_dropped, not_called, streamed_call, unwritable)
    ] == [200, 200, 200, 502, 200, 502]
    assert "SIGNATUREMARK" in answered.text
    assert "MARK" not in unwritable.text
    assert model.requests[0].messages[1] == Assistant(
        "", tool_calls=(ToolCall("call_0", "LOOKUPMARK", {"sku": "VALUEMARK"}, "SIGNATUREMARK"),)
    )
    assert sum(" dropped " in m for m in caplog.messages) == 2
    assert sum("tool_not_called" in m for m in caplog.messages) == 1
    assert sum("the model failed (ProviderError)" in m for m in caplog.messages) == 1
    for record in caplog.records:
        written = " ".join([record.getMessage(), str(record.args), record.exc_text or ""])
        assert "MARK" not in written, record.getMessage()


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_nothing_says_a_call_by_a_model_offered_no_tools(
    gateway: Gateway, lineup: Any, caplog: pytest.LogCaptureFixture, stream: bool
) -> None:
    """Its name, its arguments and its signature, after words and alone: in no line of the
    log, at any level, and in no answer, whose error says that it was counted, and
    nothing of the call."""
    caplog.set_level(logging.DEBUG)
    call = ToolCall("call_1", "LOOKUPMARK", {"sku": "VALUEMARK"}, "SIGNATUREMARK")
    model = lineup.add("standard", TextDelta("Let me look. "), call, CALLS_DONE)
    opened = await gateway.opened(lineup.catalog())

    after_words = await opened.ask(asked(stream=stream))
    model.script = [call, CALLS_DONE]
    alone = await opened.ask(asked(stream=stream))

    for response in (after_words, alone):
        assert COUNTED in response.text
        assert "MARK" not in response.text
    assert sum("(ToolNotOfferedError)" in m for m in caplog.messages) == 2
    for record in caplog.records:
        written = " ".join([record.getMessage(), str(record.args), record.exc_text or ""])
        assert "MARK" not in written, record.getMessage()


# --- A stream, and the program that reads it -------------------------------------------


@dataclass(frozen=True)
class Bare:
    """An app called as ASGI by hand, as a web server calls it, on this test's database,
    clock and ids, and an account on `dev` that has made `key` in `browser`, which keeps
    its session."""

    app: FastAPI
    browser: httpx.AsyncClient
    key: str

    async def session(self) -> tuple[int, int]:
        """What the account has used of its session, and has held."""
        response = await self.browser.get("/api/usage")
        [window] = [w for w in response.json()["windows"] if w["name"] == "session"]
        return window["used"], window["reserved"]

    def scope(self) -> dict[str, Any]:
        """A chat completion's request, as uvicorn hands one on: ASGI 2.3, so that a
        streamed response listens for its program's hang-up itself."""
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
                (b"authorization", f"Bearer {self.key}".encode()),
            ],
            "server": ("localhost", 8080),
            "client": ("127.0.0.1", 50_000),
        }


@pytest.fixture
async def bare(
    settings: Settings,
    migrated: str,
    clock: Any,
    server_ids: Any,
    passwords: Passwords,
    db: AsyncSession,
) -> AsyncIterator[Callable[[Catalog, Plans], Awaitable[Bare]]]:
    """Call with a catalog and plans for a `Bare` app, started until the test is over."""
    assert migrated == settings.database_url.get_secret_value()
    async with AsyncExitStack() as stack:

        async def start(catalog: Catalog, plans: Plans) -> Bare:
            app = create_app(settings, passwords=passwords, catalog=catalog, plans=plans)
            app.dependency_overrides[get_clock] = lambda: lambda: clock.now
            app.dependency_overrides[get_new_id] = lambda: server_ids
            await stack.enter_async_context(app.router.lifespan_context(app))
            browser = await stack.enter_async_context(
                httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url=settings.public_url
                )
            )
            assert (await browser.post("/api/account", json=DENIZ)).status_code == 201
            await accounts.put_on_plan(db, email=DENIZ["email"], plan="dev")
            await db.commit()
            made = await browser.post("/api/keys", json=making("Script"))
            assert made.status_code == 201, made.text
            return Bare(app, browser, made.json()["key"])

        yield start


def receiving(body: Any, then: Callable[[], Awaitable[Any]]) -> Any:
    """A program's `receive`, as a web server hands it on: the body, and after it what
    `then` says once it has waited, to every task but the route's own listener for a
    hang-up, to which it says nothing: a hang-up before the first piece is another
    test's."""
    read = False

    async def receive() -> Any:
        nonlocal read
        if not read:
            read = True
            return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}
        task = asyncio.current_task()
        if task is not None and task.get_name().startswith("hang-up-"):
            await asyncio.Event().wait()
        return await then()

    return receive


async def gone() -> Any:
    return {"type": "http.disconnect"}


def bodies(sent: list[Any]) -> str:
    """What a response sent of its body, so far."""
    return b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body").decode()


async def eventually(check: Callable[[], Awaitable[bool]]) -> None:
    """Wait until `check` says so: the app gets there in a moment."""
    async with asyncio.timeout(PATIENCE_S):
        while True:
            if await check():
                return
            await asyncio.sleep(0.005)


async def test_the_relay_never_waits_for_a_program_that_reads_slowly(
    bare: Any, gateway: Gateway, lineup: Any, db: AsyncSession
) -> None:
    """A program that has taken the first piece, and then nothing, while its model
    writes to its end: the request is recorded, and its place at the gate given back,
    while the program still reads nothing. Then it reads the rest, all of it."""
    gate = Gate(1)
    lineup.add("standard", TextDelta("A chain, "), TextDelta("a crank."), DONE, gate=gate)
    catalog = lineup.catalog()
    served: Bare = await bare(catalog, gateway.limited(catalog))
    sent: list[Any] = []
    reads_on, took_the_first = asyncio.Event(), asyncio.Event()

    async def send(message: Any) -> None:
        if took_the_first.is_set():
            await reads_on.wait()
        sent.append(message)
        if "A chain, " in bodies(sent):
            took_the_first.set()

    asking = asyncio.create_task(
        served.app(served.scope(), receiving(streamed(), asyncio.Event().wait), send)
    )
    try:
        await asyncio.wait_for(took_the_first.wait(), PATIENCE_S)
        # The request's task ends once it is recorded, and the counters told.
        await until(lambda: named("request-") == [])
        meanwhile = (
            len(await ledger(db)),
            gate.full,
            gate.waiting,
            await served.session(),
            asking.done(),
        )
    finally:
        reads_on.set()
    await asyncio.wait_for(asking, PATIENCE_S)

    assert meanwhile == (1, False, 0, (17, 0), False)
    assert '"content":"a crank."' in bodies(sent)
    assert bodies(sent).endswith("data: [DONE]\n\n")


async def test_a_program_that_hangs_up_while_its_request_waits_at_a_gate_pays_nothing(
    bare: Any, gateway: Gateway, lineup: Any, db: AsyncSession
) -> None:
    """Behind another account's answer: its model was never asked, and nothing is held."""
    gate = Gate(1)
    model = lineup.add("standard", TextDelta("Never."), DONE, gate=gate)
    catalog = lineup.catalog()
    served: Bare = await bare(catalog, gateway.limited(catalog))
    passed, go = asyncio.Event(), asyncio.Event()
    holding = asyncio.create_task(holding_a_place(gate, passed, go))
    await asyncio.wait_for(passed.wait(), PATIENCE_S)
    sent: list[Any] = []
    read = False

    async def receive() -> Any:
        nonlocal read
        if not read:
            read = True
            return {
                "type": "http.request",
                "body": json.dumps(asked()).encode(),
                "more_body": False,
            }
        await until(lambda: gate.waiting == 1)
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        sent.append(message)

    await asyncio.wait_for(served.app(served.scope(), receive, send), PATIENCE_S)
    go.set()
    await asyncio.wait_for(holding, PATIENCE_S)

    assert [m.get("status") for m in sent if m["type"] == "http.response.start"] == [499]
    assert model.requests == []
    assert await ledger(db) == []
    assert await served.session() == (0, 0)


async def test_a_program_gone_before_its_stream_was_read_has_its_model_stopped(
    bare: Any,
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Gone as the response begins: the response's own listener hears it at once, and
    nothing of the stream is taken, so nothing of the stream runs. The model is stopped
    all the same, what it had written counted by guess, and the hold given back."""
    never = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half an "), never, DONE)
    catalog = lineup.catalog()
    served: Bare = await bare(catalog, gateway.limited(catalog))
    sent: list[Any] = []

    async def send(message: Any) -> None:
        sent.append(message)
        if message["type"] == "http.response.start":
            await asyncio.Event().wait()  # taken by nobody

    await asyncio.wait_for(
        served.app(served.scope(), receiving(streamed(), gone), send), PATIENCE_S
    )
    await asyncio.wait_for(model.closed.wait(), PATIENCE_S)

    assert bodies(sent) == ""
    [entry] = await ledger(db)
    assert (entry.estimated, entry.output_tokens) == (True, tokens_in("Half an "))
    assert await served.session() == (entry.credits, 0)
    stopped = [
        m for m in caplog.messages if m.endswith(": its program hung up, and its model was stopped")
    ]
    assert stopped == [
        f"request {entry.reservation_id}: its program hung up, and its model was stopped"
    ]
    assert [named(prefix) for prefix in ("request-", "hang-up-", "hold-")] == [[], [], []]


async def test_a_program_that_hangs_up_once_its_model_has_ended_stops_nothing(
    bare: Any,
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """With pieces it never read: the request is recorded as it ended, completed and
    counted in full, by its provider's count, and its model wasn't stopped."""
    lineup.add("standard", TextDelta("A chain, "), TextDelta("a crank."), DONE)
    catalog = lineup.catalog()
    served: Bare = await bare(catalog, gateway.limited(catalog))
    sent: list[Any] = []
    took_the_first, hangs_up = asyncio.Event(), asyncio.Event()

    async def send(message: Any) -> None:
        if took_the_first.is_set():
            await asyncio.Event().wait()  # reads nothing more
        sent.append(message)
        if "A chain, " in bodies(sent):
            took_the_first.set()

    async def hung_up() -> Any:
        await hangs_up.wait()
        return {"type": "http.disconnect"}

    asking = asyncio.create_task(served.app(served.scope(), receiving(streamed(), hung_up), send))
    await asyncio.wait_for(took_the_first.wait(), PATIENCE_S)

    async def recorded() -> bool:
        return len(await ledger(db)) == 1

    await eventually(recorded)
    await until(lambda: named("request-") == [])
    hangs_up.set()
    await asyncio.wait_for(asking, PATIENCE_S)

    [entry] = await ledger(db)
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (12, 5, False)
    assert "a crank." not in bodies(sent)
    assert not any("hung up" in m for m in caplog.messages)


async def test_a_program_that_hangs_up_after_a_calls_chunk_stops_its_model_and_pays_for_the_call(
    bare: Any,
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """It read the call, and the model goes on: the program hangs up. The model is
    stopped, what was handed on counted by guess, words and the call, as its name and
    its arguments' text, with the guess at the prompt the tools are read in, and the
    hold given back."""
    never = asyncio.Event()
    model = lineup.add("standard", TextDelta("Let me look. "), IZMIR, never, CALLS_DONE)
    catalog = lineup.catalog()
    served: Bare = await bare(catalog, gateway.limited(catalog))
    sent: list[Any] = []
    took_the_call = asyncio.Event()

    async def send(message: Any) -> None:
        sent.append(message)
        if '"tool_calls"' in bodies(sent):
            took_the_call.set()

    async def hangs_up() -> Any:
        await took_the_call.wait()
        return {"type": "http.disconnect"}

    await asyncio.wait_for(
        served.app(served.scope(), receiving(with_tools(stream=True), hangs_up), send),
        PATIENCE_S,
    )
    await asyncio.wait_for(model.closed.wait(), PATIENCE_S)

    assert '"delta":{"tool_calls":[{"index":0,"id":"call_1"' in bodies(sent)
    [entry] = await ledger(db)
    assert (entry.estimated, entry.input_tokens, entry.output_tokens) == (
        True,
        prompt_tokens([User("Weather in İzmir?")], [WEATHER_SPEC]),
        tokens_in("Let me look. ") + call_tokens(IZMIR),
    )
    assert await served.session() == (entry.credits, 0)
    assert [m for m in caplog.messages if m.endswith("its model was stopped")] == [
        f"request {entry.reservation_id}: its program hung up, and its model was stopped"
    ]
    assert [named(prefix) for prefix in ("request-", "hang-up-", "hold-")] == [[], [], []]


def events_in(sent: list[Any]) -> list[Any]:
    """The events a response sent of its body, so far: each as its JSON, and `[DONE]`
    as it is."""
    return [
        data if data == "[DONE]" else json.loads(data)
        for block in bodies(sent).split("\n\n")
        if (data := block.removeprefix("data: "))
    ]


async def test_with_a_call_required_nothing_is_sent_before_the_call_and_then_all_as_it_came(
    bare: Any, gateway: Gateway, lineup: Any, clock: Any, server_ids: Any
) -> None:
    """The model has thought and written, and waits before its call: the response hasn't
    begun. Once the call comes, the thought, the words and the call go out, in that
    order; and what the model writes after the call goes out as it comes, while it
    still writes."""
    before_the_call, after_it = asyncio.Event(), asyncio.Event()
    model = lineup.add(
        "standard",
        ReasoningDelta("A tool's to say."),
        TextDelta("Let me look. "),
        before_the_call,
        IZMIR,
        TextDelta("Looking."),
        after_it,
        TextDelta(" Done."),
        CALLS_DONE,
        thinking=True,
    )
    catalog = lineup.catalog()
    served: Bare = await bare(catalog, gateway.limited(catalog))
    sent: list[Any] = []

    async def send(message: Any) -> None:
        sent.append(message)

    body = with_tools(stream=True, tool_choice="required", reasoning_effort="low")
    asking = asyncio.create_task(
        served.app(served.scope(), receiving(body, asyncio.Event().wait), send)
    )
    try:
        await held(model)
        before = list(sent)
        before_the_call.set()
        await until(lambda: '"Looking."' in bodies(sent))
        while_writing = (events_in(sent), model.closed.is_set())
    finally:
        before_the_call.set()
        after_it.set()
    await asyncio.wait_for(asking, PATIENCE_S)

    of = partial(chunk, server_ids.made[-1], clock.now)
    begun = [
        of({"role": "assistant", "content": ""}),
        of({"reasoning": "A tool's to say."}),
        of({"content": "Let me look. "}),
        of({"tool_calls": [{"index": 0, **IZMIR_SAID}]}),
        of({"content": "Looking."}),
    ]
    assert before == []
    assert while_writing == (begun, False)
    assert events_in(sent) == [
        *begun,
        of({"content": " Done."}),
        of({}, finish_reason="tool_calls"),
        "[DONE]",
    ]


async def test_a_program_that_hangs_up_while_the_words_wait_for_the_call_stops_its_model(
    bare: Any,
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Nothing was sent: the route's own listener hears it, as before a first piece. The
    model is stopped, what it wrote counted by guess, the hold given back, and the
    relay's line says so once."""
    never = asyncio.Event()
    model = lineup.add("standard", TextDelta("Let me look. "), never, IZMIR, CALLS_DONE)
    catalog = lineup.catalog()
    served: Bare = await bare(catalog, gateway.limited(catalog))
    sent: list[Any] = []
    hangs_up = asyncio.Event()
    read = False

    async def receive() -> Any:
        nonlocal read
        if not read:
            read = True
            body = with_tools(stream=True, tool_choice="required")
            return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}
        await hangs_up.wait()
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        sent.append(message)

    asking = asyncio.create_task(served.app(served.scope(), receive, send))
    await held(model)
    hangs_up.set()
    await asyncio.wait_for(asking, PATIENCE_S)
    await asyncio.wait_for(model.closed.wait(), PATIENCE_S)

    assert [m.get("status") for m in sent if m["type"] == "http.response.start"] == [499]
    assert bodies(sent) == ""
    [entry] = await ledger(db)
    assert (entry.estimated, entry.output_tokens) == (True, tokens_in("Let me look. "))
    assert await served.session() == (entry.credits, 0)
    assert [m for m in caplog.messages if m.endswith("its model was stopped")] == [
        f"request {entry.reservation_id}: its program hung up, and its model was stopped"
    ]
    assert [named(prefix) for prefix in ("request-", "hang-up-", "hold-")] == [[], [], []]


async def test_a_program_that_hangs_up_on_a_message_is_answered_the_499_nobody_reads(
    bare: Any,
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
) -> None:
    """`POST /v1/messages`, asked by the body a chat completion is (ADR 0044): its route
    answers a hang-up as a chat completion's does, with the empty 499, and raises
    nothing, where an answer made of an outcome that isn't one would be a mistake in the
    server's log at every hang-up. The model is stopped, and what it wrote counted."""
    never = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half an answer"), never, TextDelta("."), DONE)
    catalog = lineup.catalog()
    served: Bare = await bare(catalog, gateway.limited(catalog))
    sent: list[Any] = []
    hangs_up = asyncio.Event()
    read = False

    async def receive() -> Any:
        nonlocal read
        if not read:
            read = True
            body = {"model": "standard", "messages": [{"role": "user", "content": "Hi"}]}
            return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}
        await hangs_up.wait()
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        sent.append(message)

    scope = served.scope() | {"path": "/v1/messages", "raw_path": b"/v1/messages"}
    asking = asyncio.create_task(served.app(scope, receive, send))
    await held(model)
    hangs_up.set()
    await asyncio.wait_for(asking, PATIENCE_S)
    await asyncio.wait_for(model.closed.wait(), PATIENCE_S)

    assert [m.get("status") for m in sent if m["type"] == "http.response.start"] == [499]
    assert bodies(sent) == ""
    [entry] = await ledger(db)
    assert (entry.estimated, entry.output_tokens) == (True, tokens_in("Half an answer"))
    assert await served.session() == (entry.credits, 0)


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed, before its first piece"])
async def test_a_program_that_hangs_up_on_a_response_is_answered_the_499_nobody_reads(
    bare: Any,
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    stream: bool,
) -> None:
    """`POST /v1/responses`, asked by the body a chat completion is (ADR 0052): its route
    answers a hang-up before anything of a stream as a chat completion's does, with the
    empty 499, and raises nothing. The model is stopped, its prompt and what it wrote, if
    anything, are counted, and nothing is held."""
    never = asyncio.Event()
    words = () if stream else (TextDelta("Half an answer"),)
    model = lineup.add("standard", *words, never, TextDelta("."), DONE)
    catalog = lineup.catalog()
    served: Bare = await bare(catalog, gateway.limited(catalog))
    sent: list[Any] = []
    hangs_up = asyncio.Event()
    read = False

    async def receive() -> Any:
        nonlocal read
        if not read:
            read = True
            body = {"model": "standard", "input": "Hi", "stream": stream}
            return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}
        await hangs_up.wait()
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        sent.append(message)

    scope = served.scope() | {"path": "/v1/responses", "raw_path": b"/v1/responses"}
    asking = asyncio.create_task(served.app(scope, receive, send))
    await held(model)
    hangs_up.set()
    await asyncio.wait_for(asking, PATIENCE_S)
    await asyncio.wait_for(model.closed.wait(), PATIENCE_S)

    assert [m.get("status") for m in sent if m["type"] == "http.response.start"] == [499]
    assert bodies(sent) == ""
    [entry] = await ledger(db)
    assert (entry.estimated, entry.input_tokens, entry.output_tokens) == (
        True,
        prompt_tokens([User("Hi")]),
        0 if stream else tokens_in("Half an answer"),
    )
    assert await served.session() == (entry.credits, 0)


async def test_a_program_that_hangs_up_before_a_streamed_messages_first_piece_gets_the_499(
    bare: Any,
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A message asked with `stream: true` (ADR 0045), whose model is held before it
    hands anything on: nothing of a stream had begun, so its route hears the hang-up, as
    for a whole message, stops the model and answers the empty 499, raising nothing.
    Nothing was written: the prompt alone is counted, and nothing is held."""
    never = asyncio.Event()
    model = lineup.add("standard", never, TextDelta("Too late."), DONE)
    catalog = lineup.catalog()
    served: Bare = await bare(catalog, gateway.limited(catalog))
    sent: list[Any] = []
    hangs_up = asyncio.Event()
    read = False

    async def receive() -> Any:
        nonlocal read
        if not read:
            read = True
            body = {
                "model": "standard",
                "messages": [{"role": "user", "content": "Hi"}],
                "stream": True,
            }
            return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}
        await hangs_up.wait()
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        sent.append(message)

    scope = served.scope() | {"path": "/v1/messages", "raw_path": b"/v1/messages"}
    asking = asyncio.create_task(served.app(scope, receive, send))
    await held(model)
    hangs_up.set()
    await asyncio.wait_for(asking, PATIENCE_S)
    await asyncio.wait_for(model.closed.wait(), PATIENCE_S)

    assert [m.get("status") for m in sent if m["type"] == "http.response.start"] == [499]
    assert bodies(sent) == ""
    [entry] = await ledger(db)
    assert (entry.estimated, entry.input_tokens, entry.output_tokens) == (
        True,
        prompt_tokens([User("Hi")]),
        0,
    )
    assert await served.session() == (entry.credits, 0)
    assert len([m for m in caplog.messages if m.endswith("its model was stopped")]) == 1
    assert [named(prefix) for prefix in ("request-", "hang-up-", "hold-")] == [[], [], []]


async def test_a_program_gone_before_its_streamed_message_was_read_has_its_model_stopped(
    bare: Any,
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A message's stream had begun, and its program was gone as the response began:
    nothing of the stream is taken, and the model is stopped all the same, what it had
    written counted by guess, the hold given back, and the log says so once."""
    never = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half an "), never, DONE)
    catalog = lineup.catalog()
    served: Bare = await bare(catalog, gateway.limited(catalog))
    sent: list[Any] = []

    async def send(message: Any) -> None:
        sent.append(message)
        if message["type"] == "http.response.start":
            await asyncio.Event().wait()  # taken by nobody

    body = {"model": "standard", "messages": [{"role": "user", "content": "Hi"}], "stream": True}
    scope = served.scope() | {"path": "/v1/messages", "raw_path": b"/v1/messages"}
    await asyncio.wait_for(served.app(scope, receiving(body, gone), send), PATIENCE_S)
    await asyncio.wait_for(model.closed.wait(), PATIENCE_S)

    assert bodies(sent) == ""
    [entry] = await ledger(db)
    assert (entry.estimated, entry.output_tokens) == (True, tokens_in("Half an "))
    assert await served.session() == (entry.credits, 0)
    assert [m for m in caplog.messages if m.endswith("its model was stopped")] == [
        f"request {entry.reservation_id}: its program hung up, and its model was stopped"
    ]
    assert [named(prefix) for prefix in ("request-", "hang-up-", "hold-")] == [[], [], []]


async def test_a_program_that_hangs_up_after_a_call_dropped_alone_pays_for_that_call(
    bare: Any,
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The model is held after a call of another tool than the one named, which was
    dropped: nothing was kept, and nothing sent. The program hangs up: the 499, the model
    stopped, and the call dropped is what it wrote, counted by guess, the hold given
    back. The log says how many calls were dropped, then that the program hung up."""
    never = asyncio.Event()
    model = lineup.add("standard", THE_TIME, never, IZMIR, CALLS_DONE)
    catalog = lineup.catalog()
    served: Bare = await bare(catalog, gateway.limited(catalog))
    sent: list[Any] = []
    hangs_up = asyncio.Event()
    read = False

    async def receive() -> Any:
        nonlocal read
        if not read:
            read = True
            body = asked(tools=[WEATHER, CLOCK_TOOL], tool_choice=NAMED, stream=True)
            return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}
        await hangs_up.wait()
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        sent.append(message)

    asking = asyncio.create_task(served.app(served.scope(), receive, send))
    await held(model)
    hangs_up.set()
    await asyncio.wait_for(asking, PATIENCE_S)
    await asyncio.wait_for(model.closed.wait(), PATIENCE_S)

    assert [m.get("status") for m in sent if m["type"] == "http.response.start"] == [499]
    assert bodies(sent) == ""
    prompt = prompt_tokens([User("Name a bike part.")], [WEATHER_SPEC, CLOCK_SPEC])
    [entry] = await ledger(db)
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (
        prompt,
        call_tokens(THE_TIME),
        True,
    )
    assert await served.session() == (entry.credits, 0)
    assert told(caplog, entry.reservation_id) == [
        dropped_line(entry.reservation_id, 1, of_others=True),
        f"request {entry.reservation_id}: its program hung up, and its model was stopped",
    ]
    assert [named(prefix) for prefix in ("request-", "hang-up-", "hold-")] == [[], [], []]


# --- The relay by itself -----------------------------------------------------------------


async def test_the_relay_hands_each_piece_on_once_in_order_with_the_model_that_writes(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    resources_opened: list[Resources],
    db: AsyncSession,
) -> None:
    """As each comes, nothing for an empty piece, and each with the model that stood in;
    and without anything to hand them to, it relays the same answer, as before."""
    script = [
        ReasoningDelta("Let me "),
        ReasoningDelta(""),
        ReasoningDelta("think."),
        TextDelta(""),
        TextDelta("Four"),
        TextDelta("."),
        DONE,
    ]
    deep = lineup.add("deep", ProviderUnavailableError("busy"), then=["plain"])
    plain = lineup.add("plain", *script)
    catalog = lineup.catalog()
    plans = gateway.limited(catalog)
    opened = await gateway.opened(catalog, plans=plans)
    resources = resources_opened[-1]
    usage = UsageLimits(resources.quota, plans)
    me = uuid.UUID((await opened.browser.get("/api/me")).json()["id"])
    asking = [
        Asking(catalog.get(name), ChatRequest(model=f"scripted-{name}", messages=[User("2+2?")]))
        for name in ("deep", "plain")
    ]

    async def relayed(emit: Callable[[Handed], None] | None) -> Any:
        request_id = new_id()
        reserved = await usage.reserve(
            db,
            Account(me, is_guest=False, own_plan="dev"),
            request_id,
            key_id=None,
            model="deep",
            prompt_tokens=10,
            max_output_tokens=LONGEST,
            hold_for=relay.HELD_FOR,
            now=clock.now,
        )
        await db.commit()
        more: dict[str, Any] = {} if emit is None else {"emit": emit}
        return await asyncio.wait_for(
            relay.relay(
                asking,
                model="deep",
                account=me,
                request_id=request_id,
                open_session=resources.database,
                clock=lambda: clock.now,
                usage=usage,
                reserved=reserved,
                budgets=resources.budgets,
                tokens=10,
                halt=Halt(),
                **more,
            ),
            PATIENCE_S,
        )

    handed: list[Handed] = []
    with_emit = await relayed(handed.append)
    without = await relayed(None)

    assert handed == [
        Piece("reasoning", "Let me ", "plain"),
        Piece("reasoning", "think.", "plain"),
        Piece("text", "Four", "plain"),
        Piece("text", ".", "plain"),
    ]
    assert without.ending == with_emit.ending
    assert [part.text for part in with_emit.ending.parts] == ["Let me think.", "Four."]
    assert with_emit.ending.answered_by == "plain"
    assert (len(deep.requests), len(plain.requests)) == (2, 2)


async def test_the_relay_hands_each_call_on_whole_among_the_pieces_and_returns_them_in_order(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    resources_opened: list[Resources],
    db: AsyncSession,
) -> None:
    """Each with the model that writes, and in what it returns, in the order made, the
    first with the signature its server gave with it; with one call at most, the first
    alone. The answer is completed, by its model's reason."""
    lineup.add("standard", TextDelta("Both. "), SIGNED_IZMIR, THE_TIME, CALLS_DONE)
    catalog = lineup.catalog()
    plans = gateway.limited(catalog)
    opened = await gateway.opened(catalog, plans=plans)
    resources = resources_opened[-1]
    usage = UsageLimits(resources.quota, plans)
    me = uuid.UUID((await opened.browser.get("/api/me")).json()["id"])
    offered = catalog.get("standard")
    request = ChatRequest(
        model=offered.model, messages=[User("Both?")], tools=[WEATHER_SPEC, CLOCK_SPEC]
    )

    async def relayed(one_call: bool) -> tuple[list[Handed], relay.Relayed]:
        handed: list[Handed] = []
        request_id = new_id()
        reserved = await usage.reserve(
            db,
            Account(me, is_guest=False, own_plan="dev"),
            request_id,
            key_id=None,
            model="standard",
            prompt_tokens=10,
            max_output_tokens=LONGEST,
            hold_for=relay.HELD_FOR,
            now=clock.now,
        )
        await db.commit()
        done = await asyncio.wait_for(
            relay.relay(
                [Asking(offered, request)],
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
                emit=handed.append,
                one_call=one_call,
            ),
            PATIENCE_S,
        )
        return handed, done

    every, with_every = await relayed(one_call=False)
    first, with_one = await relayed(one_call=True)

    assert every == [
        Piece("text", "Both. ", "standard"),
        Called(SIGNED_IZMIR, "standard"),
        Called(THE_TIME, "standard"),
    ]
    assert with_every.calls == (SIGNED_IZMIR, THE_TIME)
    assert [call.signature for call in with_every.calls] == ["Q2lj", ""]
    assert (with_every.ending.status, with_every.ending.finish_reason) == (
        "completed",
        "tool_calls",
    )
    assert first == every[:2]
    assert with_one.calls == (SIGNED_IZMIR,)


@pytest.mark.parametrize(
    ("signature", "taken"),
    [("", ""), ("Q2lj", "Q2lj"), ("Q2\x00lj", "Q2�lj"), ("Q2\ud800lj\udfff", "Q2�lj�")],
    ids=["none", "a signature", "U+0000", "halves of a pair"],
)
def test_a_call_is_taken_with_its_signature_made_storable(signature: str, taken: str) -> None:
    """Where the call comes in, as its id and its name are: a model's server may send
    either character, and the call is handed on and returned with it."""
    call = relay._taken(ToolCall("call_\x00", "get_\ud800weather", {"city": "İzmir"}, signature))

    assert call == ToolCall("call_�", "get_�weather", {"city": "İzmir"}, taken)


# --- Which key asked, and what each key spent -----------------------------------------
#
# A chat completion's row of the ledger names the key that asked, and what it cost is
# added to that key's own sums in the transaction that writes the row (ADR 0041): so a
# key's `spent_credits` is the credits of the rows that name it, added up, and its
# `spent_requests` their number. The rule itself, two at once among it, is
# `test_keys.py`'s.

PRICED = {"input": 3_000_000, "output": 7_000_000, "cached_input": 1_000_000}
"""Three credits a token read, seven a token written, and one a token read from the
cache: prices under which a count of tokens, or of requests, never passes for one of
credits."""


async def test_each_row_of_a_chat_completion_names_the_key_that_asked_it(
    gateway: Gateway, lineup: Any, server_ids: Any, db: AsyncSession
) -> None:
    """Of two keys of one account, one asks for a whole answer and the other for a
    streamed one: each row names its own key, and each key has its own request."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    made = await opened.browser.post("/api/keys", json=making("Nightly export"))
    assert made.status_code == 201, made.text
    second = made.json()["key"]
    ids = {name: key_id for name, (key_id, _) in (await keys_listed(opened.browser)).items()}

    whole = await opened.ask(asked())
    whole_id = server_ids.made[-1]
    in_pieces = await asyncio.wait_for(
        opened.program.post(COMPLETIONS, json=streamed(), headers=bearer(second)), PATIENCE_S
    )
    streamed_id = server_ids.made[-1]

    assert (whole.status_code, in_pieces.status_code) == (200, 200)
    assert events_of(in_pieces)[-1] == "[DONE]"
    assert {entry.reservation_id: entry.key_id for entry in await ledger(db)} == {
        whole_id: ids["Script"],
        streamed_id: ids["Nightly export"],
    }
    assert await sums(db) == {ids["Script"]: (17, 1), ids["Nightly export"]: (17, 1)}


async def test_what_a_key_spent_is_the_credits_of_its_rows_added_up_and_their_number(
    bare: Any, gateway: Gateway, lineup: Any, db: AsyncSession
) -> None:
    """By a provider's count, twice; with some of it read from the cache, at the cache's
    price; and by guess, for a program that hung up after the first words. Read from the
    database, and through `GET /api/keys`."""
    never = asyncio.Event()
    lineup.add("standard", TextDelta("A chain, "), TextDelta("a crank."), DONE)
    lineup.add(
        "cached",
        TextDelta("A chain."),
        Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=5, cached_input_tokens=4)),
    )
    slow = lineup.add("slow", TextDelta("Half an "), never, DONE)
    catalog = lineup.catalog()
    priced = dict.fromkeys(lineup.names, PRICED)
    served: Bare = await bare(catalog, gateway.limited(catalog, prices=priced))

    answered = [
        await asyncio.wait_for(
            served.browser.post(COMPLETIONS, json=body, headers=bearer(served.key)), PATIENCE_S
        )
        for body in (asked(), asked(model="cached"), asked())
    ]

    async def send(message: Any) -> None:
        if message["type"] == "http.response.start":
            await asyncio.Event().wait()  # taken by nobody

    await asyncio.wait_for(
        served.app(served.scope(), receiving(streamed(model="slow"), gone), send), PATIENCE_S
    )
    await asyncio.wait_for(slow.closed.wait(), PATIENCE_S)

    assert [response.status_code for response in answered] == [200, 200, 200]
    entries = await ledger(db)
    [(key_id, said)] = (await keys_listed(served.browser)).values()
    assert {entry.key_id for entry in entries} == {key_id}
    guessed = 3 * prompt_tokens([User("Name a bike part.")]) + 7 * tokens_in("Half an ")
    assert sorted((entry.model, entry.estimated, entry.credits) for entry in entries) == [
        ("cached", False, 3 * 8 + 1 * 4 + 7 * 5),
        ("slow", True, guessed),
        ("standard", False, 3 * 12 + 7 * 5),
        ("standard", False, 3 * 12 + 7 * 5),
    ]
    total = sum(entry.credits for entry in entries)
    assert await sums(db) == {key_id: (total, 4)}
    assert said == {"credits": total, "requests": 4}


async def test_a_keys_requests_add_to_it_alone_and_its_accounts_turn_to_no_key(
    gateway: Gateway, lineup: Any, db: AsyncSession
) -> None:
    """Another key of the account, and a key of another account, keep their zeros, and
    the account's own turn in the chat, whose row names no key, adds to none."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    plans = gateway.limited(catalog)
    opened = await gateway.opened(catalog, plans=plans)
    assert (await opened.browser.post("/api/keys", json=making("Second"))).status_code == 201
    ece = await gateway.start_app(gateway.settings, catalog=catalog, plans=plans)
    ece_signs_up = {"email": "ece@example.com", "password": "another long password"}
    assert (await ece.post("/api/account", json=ece_signs_up)).status_code == 201
    await accounts.put_on_plan(db, email="ece@example.com", plan="dev")
    await db.commit()
    assert (await ece.post("/api/keys", json=making("Ece's", ece_signs_up))).status_code == 201

    asked_with_the_key = [await opened.ask(asked()) for _ in range(2)]
    turn = await opened.browser.post(
        f"/api/conversations/{new_id()}/turns",
        json={
            "message": {"id": str(new_id()), "parts": [{"type": "text", "text": "Hello."}]},
            "parent_id": None,
        },
    )

    assert [response.status_code for response in asked_with_the_key] == [200, 200]
    assert turn.status_code == 200, turn.text
    deniz, others = await keys_listed(opened.browser), await keys_listed(ece)
    assert {name: said for name, (_, said) in deniz.items()} == {
        "Script": {"credits": 34, "requests": 2},
        "Second": {"credits": 0, "requests": 0},
    }
    assert {name: said for name, (_, said) in others.items()} == {
        "Ece's": {"credits": 0, "requests": 0}
    }
    assert of_the_ledger(await ledger(db)) == {deniz["Script"][0]: (34, 2), None: (17, 1)}
    assert await sums(db) == {
        deniz["Script"][0]: (34, 2),
        deniz["Second"][0]: (0, 0),
        others["Ece's"][0]: (0, 0),
    }


async def test_a_model_that_answers_for_nothing_is_one_request_more_and_no_credit(
    gateway: Gateway, lineup: Any, db: AsyncSession
) -> None:
    """It is counted, at its price of nothing: a row of no credits, and one more request
    on its key."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    lineup.add("local", TextDelta("Free."), DONE)
    catalog = lineup.catalog()
    plans = gateway.limited(catalog, prices={"local": {"input": 0, "output": 0}})
    opened = await gateway.opened(catalog, plans=plans)

    answered = [await opened.ask(asked(model=model)) for model in ("local", "standard", "local")]

    assert [response.status_code for response in answered] == [200, 200, 200]
    [(key_id, said)] = (await keys_listed(opened.browser)).values()
    entries = await ledger(db)
    assert sorted((entry.model, entry.credits) for entry in entries) == [
        ("local", 0),
        ("local", 0),
        ("standard", 17),
    ]
    assert await sums(db) == {key_id: (17, 3)}
    assert said == {"credits": 17, "requests": 3}


COST_NOTHING = [
    "a model that failed",
    "the body's form",
    "a model nobody offers",
    "the pace",
    "the number under way",
    "none ready",
    "no budget",
    "a usage limit reached",
]
"""What a request of a key's can meet that costs nothing, and leaves no row of the ledger:
its model's failure, and each refusal on the way, in the order the route asks them. A
shutdown is `test_a_shutdown_ends_a_request_…`'s. A call required and not made, and an
answer refused for its use of tools, are counted, as their own tests hold
(`test_a_call_required_is_passed_on_…`)."""


@pytest.mark.parametrize("why", COST_NOTHING)
async def test_what_cost_nothing_adds_nothing_to_its_key_and_writes_no_row(
    gateway: Gateway, lineup: Any, clock: Any, budgets: Budgets, db: AsyncSession, why: str
) -> None:
    """After a request of the key that was answered: its row stays the ledger's only one,
    and its sums the key's. With one more under way, for the number, whose row and sums
    come once it is answered."""
    hold = asyncio.Event()
    lineup.add("standard", TextDelta("Fine."), DONE, budget={"requests_a_minute": 10})
    lineup.add("broken", ProviderError("broken"))
    slow = lineup.add("slow", TextDelta("Half "), hold, DONE)
    lineup.add("away", state="unreachable")
    catalog = lineup.catalog()
    dev = DEV["dev"] | {"session_credits": 100_000, "week_credits": 1_000_000}
    body = asked()
    match why:
        case "a model that failed":
            body, status = asked(model="broken"), 502
        case "the body's form":
            body, status = {"model": "standard"}, 400
        case "a model nobody offers":
            body, status = asked(model="zeppelin"), 404
        case "the pace":
            dev, status = dev | {"key_requests_a_minute": 1}, 429
        case "the number under way":
            dev, status = dev | {"key_answers_at_once": 1}, 429
        case "none ready":
            body, status = asked(model="away"), 503
        case "no budget":
            status = 429
        case _:
            # Room for the first request's hold, and not for the next one's after it. A
            # hold is, a credit a token, the guess at the prompt and a quarter more, and
            # the shortest answer the plans allow; the first request uses what DONE says.
            guess = prompt_tokens([User(message["content"]) for message in asked()["messages"]])
            a_hold = held_for_prompt(guess) + gateway.plans_with().min_answer_tokens
            assert DONE.usage is not None
            used = DONE.usage.input_tokens + DONE.usage.output_tokens
            session = a_hold + used // 2
            assert a_hold <= session < a_hold + used
            dev, status = dev | {"session_credits": session, "week_credits": 10 * session}, 429
    opened = await gateway.opened(
        catalog, plans=gateway.plans_with(plans={"dev": dev}, models=lineup.names)
    )
    first = await opened.ask(asked())
    assert first.status_code == 200, first.text
    if why == "no budget":
        await spend(budgets, budget_of(catalog, "standard"), clock.now)
    under_way = opened.asking(asked(model="slow")) if why == "the number under way" else None
    try:
        if under_way is not None:
            await held(slow)
        before = ([entry.reservation_id for entry in await ledger(db)], await sums(db))
        response = await opened.ask(body)
        after = ([entry.reservation_id for entry in await ledger(db)], await sums(db))
    finally:
        hold.set()
    if under_way is not None:
        assert (await ended(under_way)).status_code == 200

    assert response.status_code == status, response.text
    [key_id] = before[1]
    assert before == ([before[0][0]], {key_id: (17, 1)})
    assert after == before
    entries = await ledger(db)
    assert await sums(db) == of_the_ledger(entries)
    assert len(entries) == (2 if under_way is not None else 1)


async def test_a_keys_sums_that_cant_be_written_leave_no_row_and_the_answer_is_not_given(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    server_ids: Any,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Written with the ledger's row, in its transaction: neither is committed, the hold
    is given back, and the answer is the 503 of usage that can't be counted, as for a row
    that can't be written."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    async def cannot_add(*_args: Any, **_kwargs: Any) -> None:
        raise OperationalError("UPDATE api_keys", None, OSError("connection lost"))

    monkeypatch.setattr(keys, "spent", cannot_add)

    response = await opened.ask(asked())

    request_id = server_ids.made[-1]
    assert response.status_code == 503
    assert response.json() == openais(
        "Usage can't be counted right now. Try again in a moment.",
        kind="service_unavailable_error",
        code=None,
    )
    assert "Fine." not in response.text
    assert await ledger(db) == []
    assert await count(db, Uncounted) == 0
    assert list((await sums(db)).values()) == [(0, 0)]
    assert await opened.session() == (0, 0)
    assert told(caplog, request_id) == [
        f"request {request_id}: what it used couldn't be recorded (OperationalError)"
    ]


async def test_a_row_the_database_refuses_takes_what_was_added_to_its_key_back_with_it(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    db: AsyncSession,
    server_ids: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The ledger has a row under the request's own id already, as if the request were
    recorded a second time: the database refuses the row, and the key's sums, written in
    the row's transaction, stay as they were. Added in a transaction of their own, they
    would have moved, with no row to show for it."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    [(key_id, _)] = (await keys_listed(opened.browser)).values()
    me = uuid.UUID((await opened.browser.get("/api/me")).json()["id"])
    request_id = server_ids.number(len(server_ids.made) + 1)  # the next id the app makes
    db.add(
        UsageEntry(
            reservation_id=request_id,
            user_id=me,
            key_id=None,
            model="standard",
            credits=1,
            input_tokens=1,
            cached_input_tokens=0,
            output_tokens=0,
            estimated=False,
            windows={},
            occurred_at=clock.now,
        )
    )
    await db.commit()

    response = await opened.ask(asked())

    assert server_ids.made[-1] == request_id  # the request was given the id of that row
    assert response.status_code == 503
    assert response.json() == openais(
        "Usage can't be counted right now. Try again in a moment.",
        kind="service_unavailable_error",
        code=None,
    )
    assert "Fine." not in response.text
    [entry] = await ledger(db)
    assert (entry.credits, entry.key_id) == (1, None)  # the row that was there, alone
    assert await sums(db) == {key_id: (0, 0)}
    assert await opened.session() == (0, 0)
    assert told(caplog, request_id) == [
        f"request {request_id}: what it used couldn't be recorded (IntegrityError)"
    ]


async def test_a_key_revoked_while_its_request_is_under_way_has_what_the_request_cost(
    gateway: Gateway,
    lineup: Any,
    server_ids: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The answer is given and counted, and its row names the key, whose row is kept: it
    takes what the request cost, and the account's list says it under the revoked keys.
    Nothing is said."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half "), hold, TextDelta("and the rest."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    [(key_id, _)] = (await keys_listed(opened.browser)).values()

    asking = opened.asking(asked())
    try:
        await held(model)
        request_id = server_ids.made[-1]
        revoked = await opened.browser.delete(f"/api/keys/{key_id}")
    finally:
        hold.set()
    response = await ended(asking)

    assert revoked.status_code == 204
    assert response.status_code == 200, response.text
    assert response.json()["choices"][0]["message"]["content"] == "Half and the rest."
    [entry] = await ledger(db)
    assert (entry.reservation_id, entry.key_id, entry.credits) == (request_id, key_id, 17)
    assert await sums(db) == {key_id: (17, 1)}
    listed = (await opened.browser.get("/api/keys")).json()
    assert listed["keys"] == []
    assert [(key["id"], key["spent"]) for key in listed["revoked"]] == [
        (str(key_id), {"credits": 17, "requests": 1})
    ]
    assert told(caplog, request_id) == []


# --- The log --------------------------------------------------------------------------


async def test_no_line_of_the_log_holds_a_word_of_the_messages_or_of_the_answer(
    gateway: Gateway,
    lineup: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """At any level: an answer, one whose count can't be right, a model that failed
    with an error that quotes what it had, a member refused, and a body of the wrong
    form."""
    caplog.set_level(logging.DEBUG)
    model = lineup.add(
        "standard",
        TextDelta("ANSWERMARK"),
        Finish(FinishReason.STOP, Usage(input_tokens=-1, output_tokens=1)),
    )
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    question = asked("QUESTIONMARK")

    answered = await opened.ask(question)
    streamed_whole = await opened.ask(
        asked("QUESTIONMARK", stream=True, stream_options={"include_usage": True})
    )
    model.script = [TextDelta("ANSWERMARK"), StreamInterruptedError("ANSWERMARK QUESTIONMARK")]
    failed = await opened.ask(question)
    streamed_broke_off = await opened.ask(asked("QUESTIONMARK", stream=True))
    refused = await opened.ask(asked("QUESTIONMARK", n=2))
    malformed = await opened.ask(asked("QUESTIONMARK", temperature="QUESTIONMARK"))

    assert [
        r.status_code
        for r in (answered, streamed_whole, failed, streamed_broke_off, refused, malformed)
    ] == [200, 200, 502, 200, 400, 400]
    assert events_of(streamed_whole)[-1] == "[DONE]"
    assert "error" in events_of(streamed_broke_off)[-1]
    assert sum("counts that can't be right" in m for m in caplog.messages) == 2
    assert sum("the model failed (StreamInterruptedError)" in m for m in caplog.messages) == 2
    for record in caplog.records:
        written = " ".join([record.getMessage(), str(record.args), record.exc_text or ""])
        assert "MARK" not in written, record.getMessage()


async def test_the_log_says_which_key_asked_first_of_all_a_request_says(
    gateway: Gateway, lineup: Any, server_ids: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """One line at `info`, by the request's id, with the key's id, its account's and the
    model's name, as soon as the request has its place among its key's under way: of a
    request that is answered, of one whose model failed, which leaves no row, and of one
    refused after that, no model being ready, which says nothing else. Never the key's
    name, its prefix or the key. A request refused for its key's pace, or for its number
    under way, says nothing at all: the pace's and the number's tests hold that
    (`test_gateway_pace_api.py`, `test_gateway_at_once_api.py`). That the API's process
    writes a line at `info` is the command line's test (`test_cli.py`)."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    lineup.add("broken", ProviderError("broken"))
    lineup.add("away", state="unreachable")
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))
    made = await opened.browser.post("/api/keys", json=making("Nightly export"))
    assert made.status_code == 201, made.text
    key, key_id = made.json()["key"], made.json()["id"]
    me = (await opened.browser.get("/api/me")).json()["id"]
    caplog.set_level(logging.DEBUG, logger="actio")
    asked_for: dict[str, tuple[uuid.UUID, int]] = {}

    for model in ("standard", "broken", "away"):
        response = await asyncio.wait_for(
            opened.program.post(COMPLETIONS, json=asked(model=model), headers=bearer(key)),
            PATIENCE_S,
        )
        asked_for[model] = (server_ids.made[-1], response.status_code)

    assert {model: status for model, (_, status) in asked_for.items()} == {
        "standard": 200,
        "broken": 502,
        "away": 503,
    }
    for model, (request_id, _) in asked_for.items():
        said = [
            (record.levelno, record.name, record.getMessage())
            for record in caplog.records
            if record.getMessage().startswith(f"request {request_id}: ")
        ]
        line = (
            f"request {request_id}: asked with the API key {key_id}, of account {me}, for model"
            f" {model}"
        )
        assert said[0] == (logging.INFO, "actio.api.gateway", line), model
        assert [message for *_, message in said].count(line) == 1, model
    assert len(told(caplog, asked_for["broken"][0])) == 1  # and the model's failure after it
    assert told(caplog, asked_for["away"][0]) == []  # refused, and nothing more is said
    for written in ("Nightly export", key[:12], key[12:]):
        assert written not in caplog.text


# --- Errors on the gateway, and beside it ---------------------------------------------


async def test_a_path_or_a_method_no_route_has_under_v1_is_refused_in_openais_form(
    client: httpx.AsyncClient,
) -> None:
    missing = await client.get("/v1/nothing/here")
    not_taken = await client.post("/v1/models")

    assert missing.status_code == 404
    assert missing.headers["content-type"] == JSON
    assert missing.json() == openais("Not Found", code=None)
    assert not_taken.status_code == 405
    assert not_taken.headers["content-type"] == JSON
    assert not_taken.headers["allow"] == "GET"
    assert not_taken.json() == openais("Method Not Allowed", code=None)


@pytest.mark.parametrize("path", ["/v10/models", "/api/no-such-thing", "/api/v1/models"])
async def test_beside_the_gateway_an_error_is_a_problem_document_as_ever(
    client: httpx.AsyncClient, path: str
) -> None:
    """The gateway is a path that starts with `/v1/`: not one that starts with `/v1`,
    nor one that has `/v1/` further in."""
    response = await client.get(path)

    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": "Not Found",
    }


class ToysOwnMistakeError(Exception):
    """A mistake of the toy's own: no `Problem`, and nothing catches it."""


MISTAKE = "a word someone wrote: Velora"
"""The text of the toy's own mistake: the text of an exception may quote what people
wrote."""


@pytest.fixture
def toy_app() -> FastAPI:
    """A tiny app with the error formats installed, to raise each kind of error on
    demand, on the gateway and beside it."""
    app = FastAPI()
    problems.install(app)

    @app.get("/v1/raised/{status}")
    async def raised_on_the_gateway(status: int) -> None:
        # A 429 names the limit that refused it, which no answer says.
        raise Problem(status, "Something happened.", limit="key_pace" if status == 429 else None)

    @app.get("/v1/refused-with-a-code")
    async def refused_with_a_code_of_its_own() -> None:
        raise Problem(401, "Something happened.", code="its_own")

    @app.get("/v1/too-fast")
    async def too_fast_on_the_gateway() -> None:
        raise Problem(
            429,
            "Too fast.",
            headers={"Retry-After": "7"},
            code="slow_down",
            param="speed",
            limit="key_pace",
            retry_after=7,
        )

    @app.get("/api/too-fast")
    async def too_fast_beside_it() -> None:
        raise Problem(
            429,
            "Too fast.",
            headers={"Retry-After": "7"},
            code="slow_down",
            param="speed",
            limit="turn_pace",
            retry_after=7,
        )

    class Sent(Body):
        number: int

    @app.post("/v1/sent")
    async def sent_on_the_gateway(body: Sent) -> int:
        return body.number

    @app.post("/api/sent")
    async def sent_beside_it(body: Sent) -> int:
        return body.number

    @app.get("/v1/mistake")
    async def a_mistake_on_the_gateway() -> None:
        raise ToysOwnMistakeError(MISTAKE)

    @app.get("/api/mistake")
    async def a_mistake_beside_it() -> None:
        raise ToysOwnMistakeError(MISTAKE)

    return app


@pytest.fixture
async def toy(toy_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """A client of the toy that raises a mistake of the app's own into the test, as every
    client of the tests' does."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=toy_app), base_url="http://toy"
    ) as client:
        yield client


@pytest.fixture
async def toy_as_served(toy_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """A client of the toy that lets a mistake of the app's own out as the response a
    program would get from a server, instead of raising it into the test."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=toy_app, raise_app_exceptions=False),
        base_url="http://toy",
    ) as client:
        yield client


TYPES = {
    400: "invalid_request_error",
    401: "invalid_request_error",
    403: "invalid_request_error",
    404: "invalid_request_error",
    405: "invalid_request_error",
    409: "invalid_request_error",
    413: "invalid_request_error",
    422: "invalid_request_error",
    429: "rate_limit_error",
    500: "server_error",
    502: "server_error",
    503: "service_unavailable_error",
}
"""An error's `type` by its status, as the gateway says it."""


CODES = {401: "invalid_api_key", 429: "rate_limit_exceeded"}
"""An error's `code` by its status, where its raiser gave none."""


@pytest.mark.parametrize("status", TYPES)
async def test_an_errors_type_goes_by_its_status_and_so_does_a_401s_code_and_a_429s(
    toy: httpx.AsyncClient, status: int
) -> None:
    response = await toy.get(f"/v1/raised/{status}")

    assert response.status_code == status
    assert response.headers["content-type"] == JSON
    assert response.json() == openais(
        "Something happened.", kind=TYPES[status], code=CODES.get(status)
    )


async def test_a_code_its_raiser_gave_is_said_on_a_401_too(toy: httpx.AsyncClient) -> None:
    """`invalid_api_key` is for a 401 whose raiser gave none: never in a given one's
    place."""
    response = await toy.get("/v1/refused-with-a-code")

    assert response.status_code == 401
    assert response.json() == openais("Something happened.", code="its_own")


async def test_a_problems_headers_go_out_on_both_surfaces_and_each_says_what_is_its_own(
    toy: httpx.AsyncClient,
) -> None:
    """Its code and its param on the gateway alone, and its extra members beside it
    alone."""
    on_the_gateway = await toy.get("/v1/too-fast")
    beside_it = await toy.get("/api/too-fast")

    assert on_the_gateway.status_code == 429
    assert on_the_gateway.headers["content-type"] == JSON
    assert on_the_gateway.headers["retry-after"] == "7"
    assert on_the_gateway.json() == openais(
        "Too fast.", kind="rate_limit_error", code="slow_down", param="speed"
    )
    assert beside_it.status_code == 429
    assert beside_it.headers["content-type"] == PROBLEM
    assert beside_it.headers["retry-after"] == "7"
    assert beside_it.json() == {
        "type": "about:blank",
        "title": "Too Many Requests",
        "status": 429,
        "detail": "Too fast.",
        "retry_after": 7,
    }


async def test_a_body_of_the_wrong_form_is_a_400_on_the_gateway_and_a_422_beside_it(
    toy: httpx.AsyncClient,
) -> None:
    """OpenAI's own status for it, with the place as `param`, and the problem document
    beside it as it ever was, neither of them with what was sent."""
    on_the_gateway = await toy.post("/v1/sent", json={"number": "MARKER"})
    beside_it = await toy.post("/api/sent", json={"number": "MARKER"})

    assert on_the_gateway.status_code == 400
    assert on_the_gateway.headers["content-type"] == JSON
    assert on_the_gateway.json() == openais(
        "The request doesn't have the expected form: `number`: Input should be a valid"
        " integer, unable to parse string as an integer.",
        code=None,
        param="number",
    )
    assert beside_it.status_code == 422
    assert beside_it.headers["content-type"] == PROBLEM
    assert beside_it.json() == {
        "type": "about:blank",
        "title": "Unprocessable Content",
        "status": 422,
        "detail": "The request doesn't have the expected form.",
        "errors": [
            {
                "where": "body.number",
                "problem": "Input should be a valid integer, unable to parse string as an integer",
            }
        ],
    }
    for response in (on_the_gateway, beside_it):
        assert "MARKER" not in response.text


@pytest.mark.parametrize(
    ("path", "media_type", "said"),
    [
        ("/v1/mistake", JSON, openais(NOT_CAUGHT, kind="server_error", code=None)),
        (
            "/api/mistake",
            PROBLEM,
            {
                "type": "about:blank",
                "title": "Internal Server Error",
                "status": 500,
                "detail": NOT_CAUGHT,
            },
        ),
    ],
    ids=["on the gateway", "beside it"],
)
async def test_a_mistake_nobody_caught_is_a_500_in_the_surfaces_form_that_says_nothing_of_it(
    toy: httpx.AsyncClient,
    toy_as_served: httpx.AsyncClient,
    path: str,
    media_type: str,
    said: Any,
) -> None:
    """In the API's own words, for people: neither the exception's text, which may quote
    what people wrote, nor its kind, in the body or a header, and nothing that says when
    to try again. And the exception still leaves the app after the response, for the
    server to log with its trace: a client that raises the app's mistakes raises it."""
    response = await toy_as_served.get(path)

    assert response.status_code == 500
    assert response.headers["content-type"] == media_type
    assert response.json() == said
    for kept_out in (MISTAKE, ToysOwnMistakeError.__name__):
        assert kept_out not in response.text
        assert [value for value in response.headers.values() if kept_out in value] == []
    assert "retry-after" not in response.headers
    assert "x-should-retry" not in response.headers
    with pytest.raises(ToysOwnMistakeError, match=MISTAKE):
        await toy.get(path)
