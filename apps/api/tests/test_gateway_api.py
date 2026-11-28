"""The developer gateway over HTTP: the routes under `/v1`, which take an API key and
answer in the form OpenAI's API has, and its errors, which are OpenAI's whoever raised
them (ADR 0034); and a chat completion, a whole answer asked through the chain of
models as a turn is, its credits held and counted for the key's account (ADR 0035), or
streamed from its first piece on (ADR 0036). What OpenAI's own SDK makes of them is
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
from dataclasses import dataclass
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
from actio.api.body import Body
from actio.api.dependencies import get_clock, get_new_id
from actio.api.problems import Problem
from actio.app import create_app
from actio.catalog import Budget, Catalog, Gate
from actio.chat import relay, running
from actio.chat.answering import Asking, Halt
from actio.chat.relay import Piece
from actio.chat.running import TurnRunner
from actio.core.budget import Budgets
from actio.core.ids import new_id
from actio.core.resources import Resources, open_resources
from actio.core.settings import Settings
from actio.identity import accounts
from actio.identity.passwords import Passwords
from actio.usage.limits import Account, UsageLimits
from actio.usage.models import Uncounted, UsageEntry
from actio.usage.plans import Plans
from actio_llm import (
    Assistant,
    ChatRequest,
    ContextOverflowError,
    Finish,
    FinishReason,
    LLMError,
    ModelNotFoundError,
    ProviderError,
    ProviderUnavailableError,
    RateLimitedError,
    ReasoningDelta,
    RequestRejectedError,
    StreamInterruptedError,
    System,
    TextDelta,
    TookTooLongError,
    Usage,
    User,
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
        made = await browser.post("/api/keys", json={"name": "Script"})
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
    is. Each is one `data:` line, and an empty line after it."""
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


REFUSED_BY_NAME: list[tuple[str, dict[str, Any], str]] = [
    ("n", {"n": 2}, "One answer is written for a request here: leave `n` out, or send 1."),
    (
        "tools",
        {"tools": [{"type": "function", "function": {"name": "weather"}}]},
        "Tools aren't offered to a model here yet: leave `tools` out, or send an empty list.",
    ),
    (
        "functions",
        {"functions": [{"name": "weather"}]},
        "Tools aren't offered to a model here yet: leave `functions` out, or send an empty list.",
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
    "A message's role here is `system`, `developer`, `user` or `assistant`: no tools are"
    " offered to a model yet, so no tool's result is taken either."
)
CALLED = (
    "Tools aren't offered to a model here yet, so an earlier answer that called one isn't"
    " taken either: leave its `{member}` out, and send its words as its `content`."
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

REFUSED_IN_A_MESSAGE = [
    ("messages[1].role", {"role": "tool", "content": "Sunny", "tool_call_id": "a"}, ROLE),
    ("messages[1].role", {"role": "function", "content": "Sunny", "name": "weather"}, ROLE),
    ("messages[1].role", {"role": "narrator", "content": "Meanwhile."}, ROLE),
    (
        "messages[1].tool_calls",
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": "a", "type": "function", "function": {"name": "weather"}}],
        },
        CALLED.format(member="tool_calls"),
    ),
    (
        "messages[1].function_call",
        {"role": "assistant", "content": "", "function_call": {"name": "weather"}},
        CALLED.format(member="function_call"),
    ),
    ("messages[1].content", {"role": "assistant"}, WORDLESS),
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


@pytest.mark.parametrize(
    ("param", "sent", "said"),
    [
        *((param, asked(**more), said) for param, more, said in REFUSED_BY_NAME),
        *(
            (param, {"model": "standard", "messages": [EARLIER, message]}, said)
            for param, message, said in REFUSED_IN_A_MESSAGE
        ),
    ],
)
async def test_a_member_the_answer_wouldnt_hold_is_refused_by_name_and_leaves_nothing_behind(
    gateway: Gateway, lineup: Any, db: AsyncSession, param: str, sent: Any, said: str
) -> None:
    """What isn't done here, and what to send instead, with the member as `param`: the
    model is asked nothing, and nothing is held or counted."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(sent)

    assert response.status_code == 400
    assert response.headers["content-type"] == JSON
    assert response.json() == openais(said, code=None, param=param)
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
        "The answer broke off: the connection to the model was lost.",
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
    event stream, the hold given back, and nothing counted. The log says its kind and its
    code, never its text."""
    lineup.add("standard", error)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.limited(catalog))

    response = await opened.ask(streamed() if stream else asked())

    assert response.status_code == status
    assert response.headers["content-type"] == JSON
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
    seconds = max(1, math.ceil(limit.period_ms // limit.size / 1000))

    response = await opened.ask(asked())

    request_id = server_ids.made[-1]
    assert response.status_code == 429
    assert response.headers["retry-after"] == str(seconds)
    assert "x-should-retry" not in response.headers
    assert response.json() == openais(
        "No model can take this request right now: this installation has reached the limits"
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
    """An answer never leaves uncounted."""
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
    made = await browser.post("/api/keys", json={"name": "Script"})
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
    """After the runner's grace, none here. The app leaves no task of it behind."""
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
        "no-cache",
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
            "The answer broke off: the connection to the model was lost.",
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
            made = await browser.post("/api/keys", json={"name": "Script"})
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

    async def relayed(emit: Callable[[Piece], None] | None) -> Any:
        request_id = new_id()
        reserved = await usage.reserve(
            db,
            Account(me, is_guest=False, own_plan="dev"),
            request_id,
            model="deep",
            prompt_tokens=10,
            max_output_tokens=LONGEST,
            hold_for=relay.HELD_FOR,
            now=clock.now,
        )
        await db.commit()
        more = {} if emit is None else {"emit": emit}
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

    handed: list[Piece] = []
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


@pytest.fixture
async def toy() -> AsyncIterator[httpx.AsyncClient]:
    """A tiny app with the error formats installed, to raise each kind of error on
    demand, on the gateway and beside it."""
    app = FastAPI()
    problems.install(app)

    @app.get("/v1/raised/{status}")
    async def raised_on_the_gateway(status: int) -> None:
        raise Problem(status, "Something happened.")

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

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://toy"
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
