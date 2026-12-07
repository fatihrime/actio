"""The developer gateway's messages' paths over HTTP (ADR 0043): `/v1/messages` and every
path below it answer their errors in the form Anthropic's Messages API has, whoever
raised them, where the rest of `/v1/` answers in OpenAI's and everything else a problem
document; `POST /v1/messages/count_tokens` says how many tokens a request's messages and
instructions are, by Actio's own guess, from the catalog alone, and costs nothing; and
`POST /v1/messages` answers them with one whole message, asked as a chat completion is,
by the same body, with the same limits and the same ledger (ADR 0044), or with
`stream: true` streamed, as Anthropic's API streams one, by the stream a chat completion
has (ADR 0045). Both take a program's tools, and a message's model may call them, by a
chat completion's rules, in Anthropic's form (ADR 0046): what those rules do is held by
the chat completion's tests (`test_gateway_api.py`), and here that each line of the
message's form is wired to them. What Anthropic's own SDK makes of them is
`test_messages_sdk.py`'s, the
recorded answers `test_gateway_fixtures.py`'s, a program that hangs up over a connection
`test_turns_live.py`'s, and in process, where its 499 is read, `test_gateway_api.py`'s,
which has the rest of the gateway.

The models are scripted (`lineup`): none is asked for a count. The app reads the time
from the test's `clock`, which only the test moves. Every wait has a time limit. The few
helpers here are this file's own, as `test_gateway_pace_api.py` writes its own.

No key is written in this file: each is made when the test runs, through the routes,
or drawn as a key is, for one that no row has."""

import asyncio
import json
import logging
import math
import secrets
import string
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from valkey.asyncio import Valkey

from actio.api import anthropic_format, problems
from actio.api.anthropic_format import AnthropicCountTokensRequest
from actio.api.problems import Problem
from actio.api.request_ids import NamedRequests
from actio.catalog import Catalog
from actio.core.at_once import AtOnce, AtOnceUnavailableError
from actio.core.budget import Budgets
from actio.core.rate_limit import LimiterUnavailableError, Rate, RateLimiter, Take
from actio.core.settings import Settings
from actio.core.text import NESTED_AT_MOST
from actio.identity import accounts
from actio.identity.models import ApiKey
from actio.usage.limits import UsageLimits, UsageUnavailableError
from actio.usage.models import UsageEntry
from actio.usage.plans import Plans
from actio_llm import (
    Assistant,
    ContextOverflowError,
    Finish,
    FinishReason,
    LLMError,
    Message,
    ModelNotFoundError,
    MustCall,
    ProviderError,
    ProviderUnavailableError,
    ReasoningDelta,
    RequestRejectedError,
    StreamInterruptedError,
    System,
    TextDelta,
    TookTooLongError,
    ToolCall,
    ToolResult,
    ToolSpec,
    Usage,
    User,
    call_tokens,
    prompt_tokens,
    signature_tokens,
    tokens_in,
)

pytestmark = pytest.mark.anyio

JSON = "application/json"
PROBLEM = "application/problem+json"
COUNT = "/v1/messages/count_tokens"
MESSAGES = "/v1/messages"
COMPLETIONS = "/v1/chat/completions"
LONGEST = 512
"""The longest answer of a `lineup`'s model, unless a test gives it another."""
PATIENCE_S = 5.0
"""How long a test waits for the app to get somewhere. It takes milliseconds; this only
keeps a broken app from hanging the test run."""
DONE = Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=5))
"""An answer's last event, with its provider's count: 17 tokens in all."""
DENIZ = {"email": "deniz@example.com", "password": "a long password"}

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
WRONG_FORM = "The request doesn't have the expected form"

NOT_TAKEN_FROM_A_QUESTION = (
    "A `user` message here holds blocks of type `text`, and of type `tool_result` for the"
    " result of an earlier answer's call: send its `content` as a string, or as a list of"
    " such blocks."
)
NOT_TAKEN_FROM_AN_ANSWER = (
    "An earlier answer here holds blocks of type `text`, of type `tool_use` for its calls of"
    " tools, and of type `thinking` or `redacted_thinking`, which are passed over: send its"
    " `content` as a string, or as a list of such blocks."
)
NOT_TEXT_IN_SYSTEM = (
    "Only text is taken in the instructions here: send `system` as a string, or as a list"
    " of blocks of type `text`."
)
NOT_TAKEN_FROM_INSTRUCTIONS = (
    "A `system` message here holds blocks of type `text` alone: send its `content` as a"
    " string, or as a list of such blocks."
)
ROLE = "A message's role here is `user`, `assistant`, or `system` for instructions."

TYPES = {
    400: "invalid_request_error",
    401: "authentication_error",
    403: "permission_error",
    404: "not_found_error",
    409: "invalid_request_error",
    413: "request_too_large",
    422: "invalid_request_error",
    429: "rate_limit_error",
    500: "api_error",
    502: "api_error",
    503: "overloaded_error",
    504: "timeout_error",
    529: "overloaded_error",
}
"""An error's `type` by its status, as Anthropic's form says it here."""


def anthropics(message: str, kind: str, *, of: httpx.Response | None = None) -> Any:
    """Anthropic's error, as a program reads it: its kind and its words, and nothing
    else; and, as the status of the response `of` answers it, the request's id beside
    them, the very one its `request-id` header says (ADR 0050). A stream's `error` event,
    given no response, says no id."""
    said: dict[str, Any] = {"type": "error", "error": {"type": kind, "message": message}}
    if of is not None:
        said["request_id"] = of.headers["request-id"]
    return said


def openais(message: str, *, kind: str, code: str | None, param: str | None = None) -> Any:
    """OpenAI's error, as a program reads it: always the four members."""
    return {"error": {"message": message, "type": kind, "param": param, "code": code}}


def user(content: Any) -> dict[str, Any]:
    return {"role": "user", "content": content}


def assistant(content: Any) -> dict[str, Any]:
    return {"role": "assistant", "content": content}


def system_message(content: Any) -> dict[str, Any]:
    """Instructions among the messages, as both of Anthropic's SDKs' types write them."""
    return {"role": "system", "content": content}


def text(words: str, **more: Any) -> dict[str, Any]:
    """A block of text, with `more` members."""
    return {"type": "text", "text": words, **more}


def tool_use(
    call_id: str = "call_1", name: str = "get_weather", given: Any = None, **more: Any
) -> dict[str, Any]:
    """A call of a tool in an earlier answer, as a program sends it back: with `given` as
    its input, none for `None`, and `more` members."""
    return {"type": "tool_use", "id": call_id, "name": name, "input": given or {}, **more}


def tool_result(call_id: str = "call_1", content: Any = "Sunny, 18 degrees.", **more: Any) -> Any:
    """A tool's result, as a program sends it, with `more` members."""
    return {"type": "tool_result", "tool_use_id": call_id, "content": content, **more}


def signed(signature: Any) -> dict[str, Any]:
    """What a call is said with beside it, and sent back with, for its signature."""
    return {"extra_content": {"google": {"thought_signature": signature}}}


def counting(*messages: Any, model: str = "standard", **more: Any) -> dict[str, Any]:
    """A request for the count of `messages`' tokens, with `more` members."""
    return {"model": model, "messages": list(messages), **more}


def counted(*messages: Message) -> Any:
    """What a count of a request that stands for these neutral messages answers: Actio's
    guess at them, as a chat completion's is made."""
    return {"input_tokens": prompt_tokens(messages)}


QUESTION = user("Name a bike part.")
"""One question, as a program asks it."""


def asked_for(*messages: Any, model: str = "standard", **more: Any) -> dict[str, Any]:
    """A request for a message that answers `messages`, with `more` members."""
    return {"model": model, "messages": list(messages), **more}


def thought(thinking: str) -> dict[str, Any]:
    """A block of what the model thought, as an answer says it: with no signature."""
    return {"type": "thinking", "thinking": thinking, "signature": ""}


def a_message(
    request_id: uuid.UUID,
    content: list[Any],
    *,
    model: str = "standard",
    stop_reason: str = "end_turn",
    read: int = 12,
    written: int = 5,
    from_cache: int = 0,
) -> Any:
    """A whole message, as a program reads it: the tokens of what was `read`, of which
    `from_cache`, and of what was `written`."""
    return {
        "id": f"msg_{request_id}",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {
            "input_tokens": read - from_cache,
            "output_tokens": written,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": from_cache,
        },
    }


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def never_made() -> str:
    """A text of a key's form that no key has: drawn now, as a key is."""
    drawn = string.ascii_letters + string.digits

    def run(length: int) -> str:
        return "".join(secrets.choice(drawn) for _ in range(length))

    return f"act_{run(8)}_{run(43)}"


def developer(**more: Any) -> dict[str, Any]:
    """The plan `dev`, as a plans file states it, beside the tests' two, `guest` and
    `member`, which allow no keys: two keys at once, and `more`."""
    return {"title": "Developer", "api_keys": 2} | more


@dataclass(frozen=True)
class Opened:
    """An account on `dev`, logged in in `browser`, which has made `key`, and a program
    with no cookie."""

    browser: httpx.AsyncClient
    program: httpx.AsyncClient
    key: str

    async def count(self, body: Any, *, headers: dict[str, str] | None = None) -> httpx.Response:
        """Ask for the count of a request's tokens, with the key and `headers`."""
        return await asyncio.wait_for(
            self.program.post(COUNT, json=body, headers=bearer(self.key) | (headers or {})),
            PATIENCE_S,
        )

    def asking(self, body: Any = None, *, key: str | None = None) -> asyncio.Task[httpx.Response]:
        """Ask for a chat completion of one question with `key`, or the account's first,
        and go on without waiting."""
        sent = body or {"model": "standard", "messages": [QUESTION]}
        return asyncio.create_task(
            self.program.post(COMPLETIONS, json=sent, headers=bearer(key or self.key))
        )

    def messaging(
        self, body: Any = None, *, key: str | None = None, headers: dict[str, str] | None = None
    ) -> asyncio.Task[httpx.Response]:
        """Ask for a message, of one question unless `body` says otherwise, with `key`, or
        the account's first, and `headers`, and go on without waiting."""
        sent = body or asked_for(QUESTION)
        return asyncio.create_task(
            self.program.post(
                MESSAGES, json=sent, headers=bearer(key or self.key) | (headers or {})
            )
        )

    async def message(
        self, body: Any = None, *, key: str | None = None, headers: dict[str, str] | None = None
    ) -> httpx.Response:
        """Ask for a message, and wait for the answer."""
        return await asyncio.wait_for(self.messaging(body, key=key, headers=headers), PATIENCE_S)

    async def made(self, name: str) -> str:
        """One more key of the account's, made in its browser, with its password."""
        made = await self.browser.post(
            "/api/keys", json={"name": name, "password": DENIZ["password"]}
        )
        assert made.status_code == 201, made.text
        key: str = made.json()["key"]
        return key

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

    def plans(
        self, catalog: Catalog, *, prices: dict[str, Any] | None = None, **more: Any
    ) -> Plans:
        """Plans that price the models of `catalog`, a credit a token unless `prices` say
        otherwise, with `dev` and its `more`, as a plans file states them."""
        plans: Plans = self.plans_with(
            plans={"dev": developer(**more)},
            models=[offered.name for offered in catalog],
            prices=prices,
        )
        return plans

    async def opened(self, catalog: Catalog, *, plans: Plans | None = None) -> Opened:
        """An account, signed up, on `dev`, with a key it made; and a program."""
        plans = plans or self.plans(catalog)
        browser: httpx.AsyncClient = await self.start_app(
            self.settings, catalog=catalog, plans=plans
        )
        signed_up = await browser.post("/api/account", json=DENIZ)
        assert signed_up.status_code == 201, signed_up.text
        await self.put_on("dev")
        made = await browser.post(
            "/api/keys", json={"name": "Script", "password": DENIZ["password"]}
        )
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


async def rows(db: AsyncSession) -> int:
    counted = await db.scalar(select(func.count()).select_from(UsageEntry)) or 0
    await db.commit()
    return counted


async def ledger(db: AsyncSession) -> list[UsageEntry]:
    """The usage ledger's rows, as the database has them now."""
    found = list(
        (
            await db.scalars(
                select(UsageEntry)
                .order_by(UsageEntry.occurred_at)
                .execution_options(populate_existing=True)
            )
        ).all()
    )
    await db.commit()  # the next look starts from what the database has then
    return found


async def sums(db: AsyncSession) -> dict[uuid.UUID, tuple[int, int]]:
    """What each key has spent, in credits and in requests, as the database has it now."""
    found = {
        key_id: (credits, requests)
        for key_id, credits, requests in await db.execute(
            select(ApiKey.id, ApiKey.spent_credits, ApiKey.spent_requests)
        )
    }
    await db.commit()
    return found


def told(caplog: pytest.LogCaptureFixture, request_id: uuid.UUID) -> list[str]:
    """What the log says of a request, in warnings and errors, in order."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.levelno >= logging.WARNING
        and record.getMessage().startswith(f"request {request_id}: ")
    ]


@pytest.fixture
async def budgets(settings: Settings) -> AsyncIterator[Budgets]:
    """The budgets of the apps under test, under the keys they count under."""
    async with Valkey.from_url(settings.valkey_url.get_secret_value()) as valkey:
        yield Budgets(valkey, prefix=f"{settings.valkey_prefix}:b")


async def spent(budgets: Budgets, catalog: Catalog, name: str, clock: Any) -> None:
    """Leave nothing in any bucket of the budget of the model called `name`."""
    budget = catalog.get(name).budget
    assert budget is not None
    await budgets.add(*((bucket, bucket.size) for bucket in budget.buckets), now=clock.now)


# --- The count ------------------------------------------------------------------------


COUNTS: dict[str, tuple[dict[str, Any], list[Message]]] = {
    "a string's content": (counting(QUESTION), [User("Name a bike part.")]),
    "a list of text blocks": (
        counting(user([text("Name a bike part."), text("One with teeth, please.")])),
        [User("Name a bike part.\nOne with teeth, please.")],
    ),
    "the instructions as a string": (
        counting(QUESTION, system="Answer in one word."),
        [System("Answer in one word."), User("Name a bike part.")],
    ),
    "the instructions as blocks": (
        counting(QUESTION, system=[text("Answer in one word."), text("Use metric units.")]),
        [System("Answer in one word.\nUse metric units."), User("Name a bike part.")],
    ),
    "an earlier answer": (
        counting(QUESTION, assistant("A chain."), user("And another?")),
        [User("Name a bike part."), Assistant("A chain."), User("And another?")],
    ),
    "several messages, an answer of blocks among them": (
        counting(
            user("Plan a ride for Velora Cycles' club, 40 km along the river."),
            assistant([text("Start at the old mill at 09:00."), text("Stop at km 20.")]),
            user("Make it 55 km."),
            assistant("Add the loop past the bridge: 15 km more."),
            user("Thanks!"),
            system="You plan rides.",
        ),
        [
            System("You plan rides."),
            User("Plan a ride for Velora Cycles' club, 40 km along the river."),
            Assistant("Start at the old mill at 09:00.\nStop at km 20."),
            User("Make it 55 km."),
            Assistant("Add the loop past the bridge: 15 km more."),
            User("Thanks!"),
        ],
    ),
    "an earlier answer's call, and its result": (
        counting(
            user("Weather in İzmir?"),
            assistant(
                [
                    text("Let me look."),
                    tool_use(given={"city": "İzmir"}, caller={"type": "direct"}),
                ]
            ),
            user([tool_result(is_error=False, cache_control={"type": "ephemeral"})]),
        ),
        [
            User("Weather in İzmir?"),
            Assistant(
                "Let me look.", tool_calls=(ToolCall("call_1", "get_weather", {"city": "İzmir"}),)
            ),
            ToolResult("call_1", "get_weather", "Sunny, 18 degrees."),
        ],
    ),
    "an answer's calls among its words and thought, one with its signature": (
        counting(
            user("Weather here, and the time?"),
            assistant(
                [
                    {"type": "thinking", "thinking": "Weather, then time.", "signature": ""},
                    text("Two looks."),
                    tool_use("a", "get_weather", {"city": "Bursa"}, **signed("Q2lj")),
                    text("And the time."),
                    tool_use("b", "get_time"),
                ]
            ),
            user([tool_result("a", "Sunny."), tool_result("b", "Noon.")]),
        ),
        [
            User("Weather here, and the time?"),
            Assistant(
                "Two looks.\nAnd the time.",
                tool_calls=(
                    ToolCall("a", "get_weather", {"city": "Bursa"}, "Q2lj"),
                    ToolCall("b", "get_time", {}),
                ),
            ),
            ToolResult("a", "get_weather", "Sunny."),
            ToolResult("b", "get_time", "Noon."),
        ],
    ),
    "results, then words": (
        counting(
            QUESTION,
            assistant([tool_use("a"), tool_use("b", "get_time")]),
            user([tool_result("a", "Sunny."), tool_result("b", "Noon."), text("Which is it?")]),
        ),
        [
            User("Name a bike part."),
            Assistant(
                "",
                tool_calls=(ToolCall("a", "get_weather", {}), ToolCall("b", "get_time", {})),
            ),
            ToolResult("a", "get_weather", "Sunny."),
            ToolResult("b", "get_time", "Noon."),
            User("Which is it?"),
        ],
    ),
    "a result of text blocks, and results of nothing": (
        counting(
            QUESTION,
            assistant([tool_use("a"), tool_use("b"), tool_use("c"), tool_use("d")]),
            user(
                [
                    tool_result("a", [text("Sunny,"), text("18 degrees.")]),
                    {"type": "tool_result", "tool_use_id": "b"},
                    tool_result("c", None),
                    tool_result("d", []),
                ]
            ),
        ),
        [
            User("Name a bike part."),
            Assistant(
                "",
                tool_calls=tuple(ToolCall(one, "get_weather", {}) for one in ("a", "b", "c", "d")),
            ),
            ToolResult("a", "get_weather", "Sunny,\n18 degrees."),
            ToolResult("b", "get_weather", ""),
            ToolResult("c", "get_weather", ""),
            ToolResult("d", "get_weather", ""),
        ],
    ),
    "a result named by the latest call of its id": (
        counting(
            QUESTION,
            assistant([tool_use("call_1", "get_weather")]),
            user([tool_result("call_1", "Sunny.")]),
            assistant([tool_use("call_1", "get_time")]),
            user([tool_result("call_1", "Noon.")]),
        ),
        [
            User("Name a bike part."),
            Assistant("", tool_calls=(ToolCall("call_1", "get_weather", {}),)),
            ToolResult("call_1", "get_weather", "Sunny."),
            Assistant("", tool_calls=(ToolCall("call_1", "get_time", {}),)),
            ToolResult("call_1", "get_time", "Noon."),
        ],
    ),
    "no blocks at all": (counting(user([])), [User("")]),
    "instructions among the messages, after the request's own": (
        counting(
            user("Plan a ride along the river."),
            assistant("How far?"),
            system_message("Answer in kilometres."),
            user("Forty, or so."),
            system_message([text("Be brief."), text("No emoji.", cache_control={"x": 1})]),
            system="You plan rides.",
        ),
        [
            System("You plan rides."),
            User("Plan a ride along the river."),
            Assistant("How far?"),
            System("Answer in kilometres."),
            User("Forty, or so."),
            System("Be brief.\nNo emoji."),
        ],
    ),
    "instructions between an earlier answer's call and its result": (
        counting(
            QUESTION,
            assistant([tool_use("a", "get_weather", {"city": "Bursa"})]),
            system_message("Say the weather in one line."),
            user([tool_result("a", "Sunny.")]),
        ),
        [
            User("Name a bike part."),
            Assistant("", tool_calls=(ToolCall("a", "get_weather", {"city": "Bursa"}),)),
            System("Say the weather in one line."),
            ToolResult("a", "get_weather", "Sunny."),
        ],
    ),
    "instructions alone among the messages": (
        counting(system_message("Answer in one word."), QUESTION),
        [System("Answer in one word."), User("Name a bike part.")],
    ),
}


@pytest.mark.parametrize("case", COUNTS)
async def test_a_count_is_the_guess_at_the_neutral_messages_the_request_stands_for(
    gateway: Gateway, lineup: Any, case: str
) -> None:
    """Made by the very function a chat completion's guess is made by, of the messages
    as the model would be sent them: the instructions first, then each message in its
    order, a list's texts joined, an earlier answer's calls and their results among
    them, and nothing added. A model that isn't sent signatures reads none."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())
    sent, stands_for = COUNTS[case]

    response = await opened.count(sent)

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == JSON
    assert response.json() == counted(*stands_for)


@pytest.mark.parametrize("case", COUNTS)
def test_a_requests_neutral_messages_have_their_roles_and_their_order(case: str) -> None:
    """The guess counts a message the same whatever its role and wherever it stands, and
    a line break as nothing: so the count alone holds neither a message's role, nor the
    order, nor what a list's texts are joined by, nor a call's id, a result's name or a
    signature. A later request's models are sent these very messages: an earlier answer
    with its calls, each with its id, name, input and signature; a `user` message's
    results first, each named by the latest call of its id before it, then its words,
    when it has some or no result at all; and a `system` message a `System` at its place,
    after the request's own `system`, which its model's client joins with them (ADR
    0047)."""
    sent, stands_for = COUNTS[case]
    request = AnthropicCountTokensRequest.model_validate(sent)

    assert anthropic_format.refused(request) is None
    assert anthropic_format.messages_of(request) == stands_for


@pytest.mark.parametrize(
    ("extra", "taken"),
    [
        ({}, ""),
        ({"extra_content": None}, ""),
        ({"extra_content": {}}, ""),
        ({"extra_content": {"google": None}}, ""),
        ({"extra_content": {"google": {}}}, ""),
        (signed(None), ""),
        (signed(""), ""),
        (
            {"extra_content": {"google": {"thought_signature": "Q2lj", "more": 1}, "other": 2}},
            "Q2lj",
        ),
    ],
)
def test_an_earlier_calls_signature_is_taken_by_a_chat_completions_rule(
    extra: Any, taken: str
) -> None:
    """Left out, `null` or empty at any of its three levels, none; members beside it
    passed over (ADR 0038, decision 7)."""
    request = AnthropicCountTokensRequest.model_validate(
        counting(QUESTION, assistant([tool_use(**extra)]), user([tool_result()]))
    )

    [_, answer, _] = anthropic_format.messages_of(request)

    assert answer == Assistant("", tool_calls=(ToolCall("call_1", "get_weather", {}, taken),))


WEATHER: dict[str, Any] = {
    "name": "get_weather",
    "description": "The weather in a city, now.",
    "input_schema": {
        "type": "object",
        "properties": {"city": {"type": "string"}},
        "required": ["city"],
    },
    "cache_control": {"type": "ephemeral"},
    "strict": True,
    "input_examples": [{"city": "Bursa"}],
}
"""A tool a program offers, as Anthropic's API takes one: the members beside the three
are passed over."""
WEATHER_SPEC = ToolSpec(
    "get_weather",
    "The weather in a city, now.",
    {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]},
)
"""`WEATHER`, as the model is offered it, in the neutral format."""
CLOCK: dict[str, Any] = {"type": "custom", "name": "get_time"}
"""A tool with no description and no schema, of the one type taken."""
CLOCK_SPEC = ToolSpec("get_time", "", {"type": "object", "properties": {}})

SIGNATURE = "Q2lj" * 100
"""A thought's signature of 400 characters: 100 tokens by Actio's guess."""

LOOPED = (
    user("Weather in İzmir?"),
    assistant([tool_use(given={"city": "İzmir"}, **signed(SIGNATURE))]),
    user([tool_result()]),
)
"""The loop's next request's messages: a question, an earlier answer's call with its
signature, and its result."""
LOOPED_AS_SENT: list[Message] = [
    User("Weather in İzmir?"),
    Assistant("", tool_calls=(ToolCall("call_1", "get_weather", {"city": "İzmir"}, SIGNATURE),)),
    ToolResult("call_1", "get_weather", "Sunny, 18 degrees."),
]
"""`LOOPED`, as the models are sent it."""


async def test_a_count_reads_the_tools_the_model_is_shown_and_the_signatures_it_is_sent(
    gateway: Gateway, lineup: Any
) -> None:
    """The guess a message is asked by, of the messages and the tools shown to the model,
    more than without them; none with a `tool_choice` of type `none`, which shows the
    model none; and the signatures of the earlier calls for a model that is sent them,
    and for no other (ADR 0038)."""
    lineup.add("standard")
    lineup.add("signed", thought_signatures=True)
    opened = await gateway.opened(lineup.catalog())
    tools = [WEATHER, CLOCK]

    offered = await opened.count(counting(*LOOPED, tools=tools))
    without = await opened.count(counting(*LOOPED))
    shown_none = await opened.count(counting(*LOOPED, tools=tools, tool_choice={"type": "none"}))
    to_signed = await opened.count(counting(*LOOPED, tools=tools, model="signed"))

    with_tools = prompt_tokens(LOOPED_AS_SENT, (WEATHER_SPEC, CLOCK_SPEC))
    assert offered.json() == {"input_tokens": with_tools}
    assert with_tools > prompt_tokens(LOOPED_AS_SENT)
    assert without.json() == shown_none.json() == {"input_tokens": prompt_tokens(LOOPED_AS_SENT)}
    assert signature_tokens(LOOPED_AS_SENT) == 100
    assert to_signed.json() == {"input_tokens": with_tools + 100}


@pytest.mark.parametrize(
    "system",
    ["", [], None, " \n\t", [text(""), text("")], [text(" "), text("\n")]],
    ids=["empty", "no blocks", "null", "blank", "two empty blocks", "blank blocks"],
)
async def test_instructions_that_hold_no_text_add_no_message(
    gateway: Gateway, lineup: Any, system: Any
) -> None:
    """As instructions left out: an empty message would be counted as a message, whose
    template's tokens are more than none. Two empty blocks are joined to a line break,
    which is no instruction either."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())

    left_out = await opened.count(counting(QUESTION))
    empty = await opened.count(counting(QUESTION, system=system))

    assert left_out.json() == counted(User("Name a bike part."))
    assert empty.json() == left_out.json()
    assert prompt_tokens([System(""), User("Name a bike part.")]) > left_out.json()["input_tokens"]


@pytest.mark.parametrize(
    "content",
    ["", [], " \n\t", [text(""), text("")], [text(" "), text("\n")]],
    ids=["empty", "no blocks", "blank", "two empty blocks", "blank blocks"],
)
async def test_a_system_message_that_holds_no_text_adds_no_message(
    gateway: Gateway, lineup: Any, content: Any
) -> None:
    """As instructions in `system` that hold none: a message of nothing would be counted
    as a message, whose template's tokens are more than none."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())
    sent = counting(QUESTION, system_message(content), assistant("A chain."))

    response = await opened.count(sent)

    left_out: list[Message] = [User("Name a bike part."), Assistant("A chain.")]
    assert response.json() == counted(*left_out)
    request = AnthropicCountTokensRequest.model_validate(sent)
    assert anthropic_format.refused(request) is None
    assert anthropic_format.messages_of(request) == left_out


THOUGHT = "Let me weigh a chain against a belt, at length, before I answer. " * 8
"""What an earlier answer's model thought: long enough to count for many tokens, were it
counted."""

PASSED_OVER: dict[str, tuple[dict[str, Any], dict[str, str]]] = {
    "a thought in an earlier answer": (
        counting(
            QUESTION,
            assistant(
                [
                    {"type": "thinking", "thinking": THOUGHT, "signature": "c2ln", "text": THOUGHT},
                    text("A chain."),
                ]
            ),
            user("And another?"),
        ),
        {},
    ),
    "a thought hidden from view in an earlier answer": (
        counting(
            QUESTION,
            assistant(
                [{"type": "redacted_thinking", "data": THOUGHT, "text": THOUGHT}, text("A chain.")]
            ),
            user("And another?"),
        ),
        {},
    ),
    "a block's other members": (
        counting(
            QUESTION,
            assistant([text("A chain.", cache_control={"type": "ephemeral"}, citations=[THOUGHT])]),
            user("And another?"),
        ),
        {},
    ),
    "the request's other members": (
        counting(
            QUESTION,
            assistant("A chain."),
            user("And another?"),
            thinking={"type": "enabled", "budget_tokens": 2048},
            metadata={"user_id": THOUGHT},
            output_config={"effort": "high"},
            tools=[],
            tool_choice={"type": "auto", "disable_parallel_tool_use": True},
            mcp_servers=[{"name": THOUGHT}],
        ),
        {},
    ),
    "the headers of Anthropic's API": (
        counting(QUESTION, assistant("A chain."), user("And another?")),
        {"anthropic-version": "1999-12-31", "anthropic-beta": "every-feature-there-is"},
    ),
}


@pytest.mark.parametrize("case", PASSED_OVER)
async def test_what_a_model_thought_and_what_is_passed_over_change_the_count_by_nothing(
    gateway: Gateway, lineup: Any, case: str
) -> None:
    """Whatever it says: a thought, as its own member or as text, is never read, and a
    member or a header nobody asked for here is never refused."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())
    sent, headers = PASSED_OVER[case]

    response = await opened.count(sent, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json() == counted(
        User("Name a bike part."), Assistant("A chain."), User("And another?")
    )


async def test_a_messages_own_members_are_passed_over_by_the_count_whatever_they_say(
    gateway: Gateway, lineup: Any
) -> None:
    """The count shares its reading of the model, the messages, the instructions and the
    tools with a message's request (ADR 0044, ADR 0046), and nothing else: what a message
    takes, or refuses by name or for its form, is passed over here, as any member the
    count doesn't know."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())

    response = await opened.count(
        counting(
            QUESTION,
            stream=True,
            max_tokens=0,
            stop_sequences=["a", "b", "c", "d", "e", 6],
            temperature=9,
            top_p=-1,
            thinking={"type": "MARKER"},
            output_config={"format": {"type": "json_schema", "schema": {}}},
        )
    )

    assert response.status_code == 200, response.text
    assert response.json() == counted(User("Name a bike part."))


A_PICTURE = {
    "type": "image",
    "source": {"type": "base64", "media_type": "image/png", "data": "PNG"},
}

REFUSED: dict[str, tuple[dict[str, Any], str]] = {
    "an image in a message": (
        counting(user([text("What is this part?"), A_PICTURE])),
        f"`messages[0].content[1].type`: {NOT_TAKEN_FROM_A_QUESTION}",
    ),
    "a document in a message": (
        counting(
            QUESTION,
            assistant("A chain."),
            user([{"type": "document", "source": {"type": "text", "data": "MARKER"}}]),
        ),
        f"`messages[2].content[0].type`: {NOT_TAKEN_FROM_A_QUESTION}",
    ),
    "a block of a kind nobody knows": (
        counting(user([{"type": "MARKER", "text": "MARKER"}])),
        f"`messages[0].content[0].type`: {NOT_TAKEN_FROM_A_QUESTION}",
    ),
    "a thought in a question, which no model wrote": (
        counting(user([{"type": "thinking", "thinking": "MARKER", "signature": "c2ln"}])),
        f"`messages[0].content[0].type`: {NOT_TAKEN_FROM_A_QUESTION}",
    ),
    "an image in the instructions": (
        counting(QUESTION, system=[text("Answer in one word."), A_PICTURE]),
        f"`system[1].type`: {NOT_TEXT_IN_SYSTEM}",
    ),
    "a thought in the instructions": (
        counting(QUESTION, system=[{"type": "thinking", "thinking": "MARKER"}]),
        f"`system[0].type`: {NOT_TEXT_IN_SYSTEM}",
    ),
    "a developer's instructions as a message, as OpenAI's form takes them": (
        counting(QUESTION, {"role": "developer", "content": "MARKER"}),
        f"`messages[1].role`: {ROLE}",
    ),
    "a role nobody knows": (
        counting({"role": "MARKER", "content": "Name a bike part."}),
        f"`messages[0].role`: {ROLE}",
    ),
}


@pytest.mark.parametrize("case", REFUSED)
async def test_what_is_refused_by_name_is_a_400_that_says_where_and_what_is_taken_instead(
    gateway: Gateway, lineup: Any, case: str
) -> None:
    """In Anthropic's form, which has no member of its own for the place: its words say
    it, as the request wrote it. Never what was sent."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())
    sent, said = REFUSED[case]

    response = await opened.count(sent)

    assert response.status_code == 400
    assert response.headers["content-type"] == JSON
    assert response.json() == anthropics(said, "invalid_request_error", of=response)
    assert "MARKER" not in response.text


WRONG_FORMS: dict[str, tuple[Any, str]] = {
    "no messages": ({"model": "standard", "MARKER": 1}, "`messages`: Field required."),
    "no message": (
        counting(),
        "`messages`: List should have at least 1 item after validation, not 0.",
    ),
    "a content that is a number": (
        counting(user(98765)),
        "`messages[0].content`: Input should be a string, or a list of blocks.",
    ),
    "instructions that are a number": (
        counting(QUESTION, system=98765),
        "`system`: Input should be a string, or a list of blocks.",
    ),
    "a block without its type": (
        counting(user([{"text": "MARKER"}])),
        "`messages[0].content[0].type`: Field required.",
    ),
    "a block of text without its text": (
        counting(user([{"type": "text", "cache_control": "MARKER"}])),
        "`messages[0].content[0]`: A block of type `text` needs its `text`.",
    ),
    "tools that aren't a list": (
        counting(QUESTION, tools="MARKER"),
        "`tools`: Input should be a valid list.",
    ),
    "JSON that is no object": (
        ["MARKER"],
        "its body: Input should be a valid dictionary or object to extract fields from.",
    ),
}


@pytest.mark.parametrize("case", WRONG_FORMS)
async def test_a_body_of_the_wrong_form_is_a_400_that_names_the_place_and_never_what_was_sent(
    gateway: Gateway, lineup: Any, case: str
) -> None:
    """In the words a chat completion's refusal has, which name the first thing wrong,
    in Anthropic's form: never the 422 the API's own routes answer."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())
    sent, said = WRONG_FORMS[case]

    response = await opened.count(sent)

    assert response.status_code == 400
    assert response.headers["content-type"] == JSON
    assert response.json() == anthropics(
        f"{WRONG_FORM}: {said}", "invalid_request_error", of=response
    )
    assert "MARKER" not in response.text
    assert "98765" not in response.text


async def test_a_body_that_is_no_json_is_a_400_that_never_repeats_it(
    gateway: Gateway, lineup: Any
) -> None:
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())

    response = await opened.program.post(
        COUNT,
        content=b'{"model": "MARKER',
        headers=bearer(opened.key) | {"Content-Type": JSON},
    )

    assert response.status_code == 400
    assert response.json() == anthropics(
        f"{WRONG_FORM}: its body: JSON decode error.", "invalid_request_error", of=response
    )
    assert "MARKER" not in response.text


async def test_the_key_is_looked_at_before_the_bodys_form(gateway: Gateway, lineup: Any) -> None:
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())

    response = await opened.program.post(COUNT, json=counting(user(98765)))

    assert response.status_code == 401
    assert response.json() == anthropics(NO_KEY, "authentication_error", of=response)


@pytest.mark.parametrize("asked", ["", "zeppelin", "scripted-standard", "openai/gpt-oss-20b"])
async def test_a_model_nobody_offers_is_a_404_that_doesnt_repeat_its_name(
    gateway: Gateway, lineup: Any, asked: str
) -> None:
    """By its name as it is: no name at all is no model, never the default one, and a
    model's name on its server is none of the file's."""
    lineup.add("standard")
    lineup.add("local")
    opened = await gateway.opened(lineup.catalog())

    response = await opened.count(counting(QUESTION, model=asked))
    another = await opened.count(counting(QUESTION, model="local"))

    assert response.status_code == 404
    assert response.headers["content-type"] == JSON
    assert response.json() == anthropics(NO_SUCH_MODEL, "not_found_error", of=response)
    if asked:
        assert asked not in response.text
    assert another.status_code == 200
    assert another.json() == counted(User("Name a bike part."))


async def test_a_successful_count_says_that_nothing_may_keep_it(
    gateway: Gateway, lineup: Any
) -> None:
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())

    response = await opened.count(counting(QUESTION))

    assert response.status_code == 200
    assert response.headers.get_list("cache-control") == ["no-store"]


# --- Nothing is asked, waited for or counted -------------------------------------------


async def test_no_models_server_is_asked_and_one_that_isnt_ready_is_counted_all_the_same(
    gateway: Gateway, lineup: Any, asks_ended: Any
) -> None:
    """The catalog alone: neither the model's server nor its status. And a chat
    completion asked of the same model after it, which asks, leaves its trace where the
    count left none."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    lineup.add("away", state="unreachable")
    opened = await gateway.opened(lineup.catalog())

    responses = [
        await opened.count(counting(QUESTION, model=name)) for name in ("standard", "away")
    ]
    await asks_ended()
    asked_after_the_counts = list(lineup.asked)
    answered = await asyncio.wait_for(opened.asking(), PATIENCE_S)

    assert [response.status_code for response in responses] == [200, 200]
    assert asked_after_the_counts == []
    assert answered.status_code == 200
    assert lineup.asked == ["standard"]
    assert len(model.requests) == 1


async def test_a_count_takes_nothing_of_the_keys_pace(gateway: Gateway, lineup: Any) -> None:
    """Two counts in a row with a pace of one a minute, which say nothing of it; and the
    pace is there, as the two chat completions after them show: the first answered, the
    second refused."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, key_requests_a_minute=1))

    counts = [await opened.count(counting(QUESTION)) for _ in range(2)]
    first = await asyncio.wait_for(opened.asking(), PATIENCE_S)
    second = await asyncio.wait_for(opened.asking(), PATIENCE_S)

    assert [response.status_code for response in counts] == [200, 200]
    assert [pace_headers(response) for response in counts] == [{}, {}]
    assert first.status_code == 200
    assert second.status_code == 429


async def test_a_count_takes_no_place_among_what_the_key_has_under_way(
    gateway: Gateway, lineup: Any
) -> None:
    """With one at once and a chat completion under way, a count is answered, where one
    more chat completion is refused."""
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, key_answers_at_once=1))

    under_way = opened.asking()
    try:
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        count = await opened.count(counting(QUESTION))
        one_more = await asyncio.wait_for(opened.asking(), PATIENCE_S)
    finally:
        hold.set()
    answered = await asyncio.wait_for(under_way, PATIENCE_S)

    assert count.status_code == 200
    assert one_more.status_code == 429
    assert answered.status_code == 200


async def test_a_count_holds_no_credits_writes_no_row_and_says_nothing_in_the_log(
    gateway: Gateway, lineup: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """And a chat completion after it, which does all three, shows that each is
    looked at where it would be."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    plans = gateway.plans(catalog, session_credits=100_000, week_credits=1_000_000)
    opened = await gateway.opened(catalog, plans=plans)

    with caplog.at_level(logging.DEBUG, logger="actio"):
        response = await opened.count(counting(QUESTION, system="Answer in one word."))
    said = [record.getMessage() for record in caplog.records if record.name.startswith("actio")]
    after_the_count = (await opened.session(), await rows(db))
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="actio"):
        answered = await asyncio.wait_for(opened.asking(), PATIENCE_S)

    assert response.status_code == 200
    assert said == []
    assert after_the_count == ((0, 0), 0)
    assert answered.status_code == 200
    assert await opened.session() == (17, 0)
    assert await rows(db) == 1
    assert [r for r in caplog.records if r.name.startswith("actio")] != []


async def test_a_count_is_answered_at_a_usage_limit_where_a_chat_completion_is_refused(
    gateway: Gateway, lineup: Any
) -> None:
    """A plan of one credit a session, fewer than any request holds: a count that held
    credits for a moment, and gave them back before it answered, would be refused there,
    which the look at the usage after it can't see."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    plans = gateway.plans(catalog, session_credits=1, week_credits=1)
    opened = await gateway.opened(catalog, plans=plans)

    count = await opened.count(counting(QUESTION))
    refused = await asyncio.wait_for(opened.asking(), PATIENCE_S)

    assert count.status_code == 200
    assert count.json() == counted(User("Name a bike part."))
    assert refused.status_code == 429
    assert refused.json()["error"]["code"] == "insufficient_quota"


# --- A message, whole -----------------------------------------------------------------
#
# `POST /v1/messages` is asked as a chat completion is, by the same body (ADR 0044), and
# answers in the form Anthropic's Messages API has. What the shared order does is held
# member by member by the chat completion's tests (`test_gateway_api.py`); here, that
# this route is wired to it, and what is its own: the request's members, the answer's
# form, and the words of its refusals.


async def test_a_message_is_anthropics_message_counted_for_the_keys_account(
    gateway: Gateway, lineup: Any, server_ids: Any, db: AsyncSession
) -> None:
    """With the provider's count: the ledger's one row is the request's, under its own
    id, which the answer's `id` says after `msg_`, naming the key that asked, whose sums
    are one request more, and the account's usage says it."""
    lineup.add("standard", TextDelta("A chain, "), TextDelta("and a crank."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(
        catalog, plans=gateway.plans(catalog, session_credits=100_000, week_credits=10**6)
    )
    [key_id] = await sums(db)

    response = await opened.message(asked_for(user("Name two bike parts."), max_tokens=64))

    request_id = server_ids.made[-1]
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == JSON
    assert response.json() == a_message(request_id, [text("A chain, and a crank.")])
    [entry] = await ledger(db)
    assert (entry.reservation_id, entry.key_id, entry.model, entry.credits) == (
        request_id,
        key_id,
        "standard",
        17,
    )
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (12, 5, False)
    assert await sums(db) == {key_id: (17, 1)}
    assert await opened.session() == (17, 0)


async def test_a_thought_and_words_are_each_a_block_of_its_own_kind_in_the_order_written(
    gateway: Gateway, lineup: Any, server_ids: Any
) -> None:
    """What the model thought is a block of type `thinking`, with no signature, never
    words; and its words a block of type `text`. Back and forth, each part is a block, in
    the order the model wrote them."""
    lineup.add(
        "standard",
        ReasoningDelta("Two and "),
        ReasoningDelta("two."),
        TextDelta("Four."),
        ReasoningDelta("Or is it?"),
        TextDelta(" Yes, four."),
        DONE,
        thinking=True,
    )
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(
        asked_for(user("2+2?"), thinking={"type": "enabled", "budget_tokens": 1024})
    )

    assert response.status_code == 200, response.text
    assert response.json() == a_message(
        server_ids.made[-1],
        [thought("Two and two."), text("Four."), thought("Or is it?"), text(" Yes, four.")],
    )


async def test_an_answer_of_nothing_has_no_block(
    gateway: Gateway, lineup: Any, server_ids: Any
) -> None:
    lineup.add("standard", Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=0)))
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message()

    assert response.status_code == 200, response.text
    assert response.json() == a_message(server_ids.made[-1], [], written=0)


async def test_a_stand_in_names_itself_as_the_model_and_the_request_is_the_asked_models(
    gateway: Gateway,
    lineup: Any,
    server_ids: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """At the asked model's price, whoever answers, and the log says it by the request's
    id."""
    lineup.add("deep", ProviderUnavailableError("busy"), then=["plain"])
    lineup.add("plain", TextDelta("From the stand-in."), DONE)
    catalog = lineup.catalog()
    plans = gateway.plans(
        catalog,
        prices={
            "deep": {"input": 2_000_000, "output": 2_000_000},
            "plain": {"input": 0, "output": 0},
        },
    )
    opened = await gateway.opened(catalog, plans=plans)

    response = await opened.message(asked_for(QUESTION, model="deep"))

    request_id = server_ids.made[-1]
    assert response.status_code == 200, response.text
    assert response.json() == a_message(request_id, [text("From the stand-in.")], model="plain")
    [entry] = await ledger(db)
    assert (entry.model, entry.credits) == ("deep", 34)
    assert told(caplog, request_id) == [
        f"request {request_id}: model deep failed (ProviderUnavailableError), and plain is"
        " asked next",
        f"request {request_id}: model plain answered in place of deep",
    ]


@pytest.mark.parametrize(
    ("script", "said"),
    [
        ((TextDelta("Done."), Finish(FinishReason.STOP, Usage(40, 5))), "end_turn"),
        ((TextDelta("Cut"), Finish(FinishReason.LENGTH, Usage(40, 5))), "max_tokens"),
        (
            (TextDelta("Cut"), Finish(FinishReason.LENGTH, Usage(4_000, 96))),
            "model_context_window_exceeded",
        ),
        ((TextDelta("Half an answer"), TookTooLongError("over")), "max_tokens"),
        ((TextDelta("Cut"), Finish(FinishReason.CONTENT_FILTER, Usage(40, 5))), "refusal"),
        ((TextDelta("Let me look."), Finish(FinishReason.TOOL_CALLS, Usage(40, 5))), "end_turn"),
    ],
    ids=[
        "finished",
        "at its longest",
        "at the end of its window",
        "at its server's time",
        "by its provider's filter",
        "said to call a tool",
    ],
)
async def test_why_the_model_stopped_is_said_in_anthropics_words_and_never_a_stop_sequence(
    gateway: Gateway, lineup: Any, script: tuple[Any, ...], said: str
) -> None:
    """By the word the ending is recorded with: the end of the window, which the model's
    server says as `length`, is told apart by the counts, as for a turn. No server says
    which stop sequence ended an answer: `stop_sequence` is always `null`. And a server
    that says its model stopped to call a tool, in an answer that holds no call, is
    answered `end_turn`, never `tool_use`: it is the one word here that the table
    doesn't hold, so it holds what any other word is said as too."""
    lineup.add("standard", *script)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(asked_for(QUESTION, stop_sequences=["END"]))

    assert response.status_code == 200, response.text
    assert (response.json()["stop_reason"], response.json()["stop_sequence"]) == (said, None)


@pytest.mark.parametrize(("reported", "from_cache"), [(4, 4), (40, 12)])
async def test_what_was_read_from_the_cache_is_apart_and_the_three_add_up_to_what_was_read(
    gateway: Gateway, lineup: Any, db: AsyncSession, reported: int, from_cache: int
) -> None:
    """As Anthropic's API says them: `input_tokens` leaves out what was read from the
    cache, and with `cache_read_input_tokens` and `cache_creation_input_tokens`, always 0
    here, it is the row's `input_tokens`. A provider that says more was read from its
    cache than was read at all is taken to mean all of it, as the row has it."""
    lineup.add(
        "standard",
        TextDelta("Fine."),
        Finish(
            FinishReason.STOP, Usage(input_tokens=12, output_tokens=5, cached_input_tokens=reported)
        ),
    )
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message()

    assert response.status_code == 200, response.text
    said = response.json()["usage"]
    assert said == {
        "input_tokens": 12 - from_cache,
        "output_tokens": 5,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": from_cache,
    }
    [entry] = await ledger(db)
    assert (entry.input_tokens, entry.cached_input_tokens) == (12, from_cache)
    assert (
        said["input_tokens"] + said["cache_read_input_tokens"] + said["cache_creation_input_tokens"]
        == entry.input_tokens
    )


async def test_an_answer_counted_by_guess_says_the_guess(
    gateway: Gateway, lineup: Any, db: AsyncSession
) -> None:
    lineup.add("standard", TextDelta("A spoke wrench."), Finish(FinishReason.STOP, None))
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(asked_for(user("Name a tool.")))

    read, written = prompt_tokens([User("Name a tool.")]), tokens_in("A spoke wrench.")
    assert response.json()["usage"] == {
        "input_tokens": read,
        "output_tokens": written,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
    }
    [entry] = await ledger(db)
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (read, written, True)


# --- What each model is sent ----------------------------------------------------------


async def test_the_messages_go_to_the_model_as_they_were_sent_with_their_roles_in_order(
    gateway: Gateway, lineup: Any
) -> None:
    """Held as the model is sent them, never through a count, which counts a message the
    same whatever its role and wherever it stands: the instructions first, then each
    message, a list's texts joined, an earlier answer's thought left out."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(
        asked_for(
            user([text("My tyre is flat."), text("What now?")]),
            assistant(
                [{"type": "thinking", "thinking": THOUGHT, "signature": ""}, text("Find the hole.")]
            ),
            user("Found it."),
            system=[text("Be brief."), text("Use metric units.")],
        )
    )

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.messages == [
        System("Be brief.\nUse metric units."),
        User("My tyre is flat.\nWhat now?"),
        Assistant("Find the hole."),
        User("Found it."),
    ]
    assert (request.tools, request.must_call, request.seed) == ((), None, None)


@pytest.mark.parametrize(
    ("more", "longest", "given"),
    [
        ({}, LONGEST, LONGEST),
        ({"max_tokens": 100}, LONGEST, 100),
        ({"max_tokens": 10_000}, LONGEST, LONGEST),
        ({"max_tokens": 300}, 200, 200),
    ],
    ids=["left out", "fewer than the model's longest", "more", "more than a shorter longest"],
)
async def test_a_model_is_asked_for_no_longer_an_answer_than_its_own_longest_nor_max_tokens(
    gateway: Gateway, lineup: Any, more: Any, longest: int, given: int
) -> None:
    """Anthropic's API requires `max_tokens`; here a request without it is taken, and its
    answer is as long as the model allows."""
    model = lineup.add("standard", TextDelta("Fine."), DONE, max_output_tokens=longest)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(asked_for(QUESTION, **more))

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.max_output_tokens == given


async def test_near_a_usage_limit_the_answer_is_cut_at_what_was_held(
    gateway: Gateway, lineup: Any
) -> None:
    model = lineup.add("standard", TextDelta("Short."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(
        catalog, plans=gateway.plans(catalog, session_credits=200, week_credits=2_000)
    )

    response = await opened.message(asked_for(QUESTION, max_tokens=300))

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert 16 <= request.max_output_tokens < 200


async def test_stop_sequences_temperature_and_top_p_go_with_the_request(
    gateway: Gateway, lineup: Any
) -> None:
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())

    said = await opened.message(
        asked_for(QUESTION, stop_sequences=["END", "STOP"], temperature=0.5, top_p=0.9)
    )
    empty = await opened.message(asked_for(QUESTION, stop_sequences=[]))
    left_out = await opened.message()

    assert [r.status_code for r in (said, empty, left_out)] == [200, 200, 200]
    first, second, third = model.requests
    assert (first.stop, first.temperature, first.top_p) == (("END", "STOP"), 0.5, 0.9)
    assert (second.stop, third.stop) == ((), ())
    assert (third.temperature, third.top_p, third.seed) == (None, None, None)


@pytest.mark.parametrize(
    ("thinking", "told"),
    [
        ({"type": "enabled", "budget_tokens": 2048}, True),
        ({"type": "adaptive", "display": "omitted"}, True),
        ({"type": "between_tools"}, True),
        ({"type": "disabled"}, False),
        (None, False),
    ],
    ids=["enabled", "adaptive", "between_tools", "disabled", "left out"],
)
async def test_a_model_that_can_reason_is_told_whether_to_by_the_type_of_thinking(
    gateway: Gateway, lineup: Any, thinking: Any, told: bool
) -> None:
    """Whether, and nothing else: a budget, or how the thought is shown, is passed over."""
    model = lineup.add("standard", TextDelta("Four."), DONE, thinking=True)
    opened = await gateway.opened(lineup.catalog())
    more = {} if thinking is None else {"thinking": thinking}

    response = await opened.message(asked_for(user("2+2?"), **more))

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.thinking is told


async def test_a_stand_in_that_cant_reason_is_told_nothing(gateway: Gateway, lineup: Any) -> None:
    deep = lineup.add("deep", ProviderUnavailableError("busy"), then=["plain"], thinking=True)
    plain = lineup.add("plain", TextDelta("From the stand-in."), DONE, thinking=False)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(
        asked_for(QUESTION, model="deep", thinking={"type": "enabled", "budget_tokens": 1024})
    )

    assert response.status_code == 200, response.text
    assert ([r.thinking for r in deep.requests], [r.thinking for r in plain.requests]) == (
        [True],
        [None],
    )


async def test_a_member_passed_over_changes_nothing(gateway: Gateway, lineup: Any) -> None:
    """Members of Anthropic's API that this installation has no use for, one it doesn't
    know, those taken for what they say when they ask for nothing that isn't done, the
    headers of Anthropic's API and a query: the model is sent the same request, and the
    answer says the same."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())
    passed_over: dict[str, Any] = {
        "tool_choice": {"type": "auto", "disable_parallel_tool_use": True},
        "top_k": 5,
        "metadata": {"user_id": "MARKER"},
        "service_tier": "auto",
        "container": "MARKER",
        "cache_control": {"type": "ephemeral"},
        "diagnostics": {"MARKER": True},
        "inference_geo": "MARKER",
        "speed": "fast",
        "mcp_servers": [{"name": "MARKER"}],
        "context_management": {"edits": []},
        "a_member_of_a_newer_sdk": [1, {"two": 3}],
        "stream": False,
        "tools": [],
        "stop_sequences": [],
        "output_config": {"effort": "high", "format": None},
        "thinking": {"type": "disabled", "budget_tokens": 1024},
    }
    headers = {"anthropic-version": "2026-10-21", "anthropic-beta": "every-feature-there-is"}

    plain = await opened.message()
    with_more = await asyncio.wait_for(
        opened.program.post(
            f"{MESSAGES}?beta=true",
            json=asked_for(QUESTION, **passed_over),
            headers=bearer(opened.key) | headers,
        ),
        PATIENCE_S,
    )

    assert (plain.status_code, with_more.status_code) == (200, 200), with_more.text
    first, second = model.requests
    assert second == first
    assert with_more.json()["content"] == plain.json()["content"]


# --- What is refused, and what it leaves ----------------------------------------------

OTHER_TOOL = (
    "Only a tool the program runs is offered to a model here, of type `custom` or with no"
    " type: Anthropic's own tools, which its servers run or define, aren't."
)
NO_THREAD = (
    "No conversation is kept here between requests: leave `thread` out, and send every"
    " message of the conversation with each request. An SDK's tool runner does so when it"
    " is created with its `thread` as false."
)
CHOICE_TYPE = (
    "A `tool_choice` here is of type `auto`, `any`, `none`, or `tool` with the `name` of one"
    " of the request's tools."
)
JSON_FORM = (
    "`output_config.format`: An answer is written as text here, never in JSON's form: leave"
    " `output_config.format` out."
)
CANT_THINK = (
    "`thinking`: This model can't reason before it answers: leave `thinking` out, or send its"
    ' type as "disabled".'
)

REFUSED_HERE: dict[str, tuple[dict[str, Any], str]] = {
    "one of Anthropic's own tools": (
        asked_for(QUESTION, tools=[{"type": "web_search_20250305", "name": "web_search"}]),
        f"`tools[0].type`: {OTHER_TOOL}",
    ),
    "an answer in JSON's form": (
        asked_for(
            QUESTION, output_config={"format": {"type": "json_schema", "schema": {"MARKER": 1}}}
        ),
        JSON_FORM,
    ),
    "a developer's instructions as a message, as OpenAI's form takes them": (
        asked_for(QUESTION, {"role": "developer", "content": "MARKER"}),
        f"`messages[1].role`: {ROLE}",
    ),
    "an image in a message": (
        asked_for(user([text("What is this part?"), A_PICTURE])),
        f"`messages[0].content[1].type`: {NOT_TAKEN_FROM_A_QUESTION}",
    ),
    "a thought in a question": (
        asked_for(user([{"type": "thinking", "thinking": "MARKER", "signature": "c2ln"}])),
        f"`messages[0].content[0].type`: {NOT_TAKEN_FROM_A_QUESTION}",
    ),
    "an image in the instructions": (
        asked_for(QUESTION, system=[text("Answer in one word."), A_PICTURE]),
        f"`system[1].type`: {NOT_TEXT_IN_SYSTEM}",
    ),
    "a role nobody knows": (
        asked_for({"role": "MARKER", "content": "Name a bike part."}),
        f"`messages[0].role`: {ROLE}",
    ),
}


@pytest.mark.parametrize("case", REFUSED_HERE)
async def test_what_isnt_done_here_is_refused_by_name_and_reaches_no_model(
    gateway: Gateway, lineup: Any, db: AsyncSession, case: str
) -> None:
    """In Anthropic's form, its words saying where and what to send instead, never what
    was sent: no model is asked, and nothing is held or counted."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(
        catalog, plans=gateway.plans(catalog, session_credits=100_000, week_credits=10**6)
    )
    sent, said = REFUSED_HERE[case]

    response = await opened.message(sent)

    assert response.status_code == 400
    assert response.headers["content-type"] == JSON
    assert response.json() == anthropics(said, "invalid_request_error", of=response)
    assert "MARKER" not in response.text
    assert model.requests == []
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)


async def test_the_requests_own_members_are_refused_before_its_instructions_and_messages(
    gateway: Gateway, lineup: Any
) -> None:
    """A `thread`, then `tools`, then `tool_choice`, then `output_config.format`, then a
    block of `system`, then a message: each taken away in turn, the next is said. Asked
    to be streamed, which is taken, as every refusal is a status, before anything of a
    stream."""
    lineup.add("standard", TextDelta("Never."), DONE)
    opened = await gateway.opened(lineup.catalog())
    sent = asked_for(
        user([A_PICTURE]),
        system=[A_PICTURE],
        stream=True,
        thread={"type": "create"},
        tools=[{"type": "bash_20250124", "name": "bash"}],
        tool_choice={"type": "MARKER"},
        output_config={"format": {"type": "json_schema"}},
    )
    said: list[str] = []

    for member in ("thread", "tools", "tool_choice", "output_config", "system", None):
        response = await opened.message(sent)
        assert (response.status_code, response.headers["content-type"]) == (400, JSON)
        said.append(response.json()["error"]["message"])
        if member is not None:
            del sent[member]

    assert said == [
        f"`thread`: {NO_THREAD}",
        f"`tools[0].type`: {OTHER_TOOL}",
        f"`tool_choice.type`: {CHOICE_TYPE}",
        JSON_FORM,
        f"`system[0].type`: {NOT_TEXT_IN_SYSTEM}",
        f"`messages[0].content[0].type`: {NOT_TAKEN_FROM_A_QUESTION}",
    ]


@pytest.mark.parametrize(
    ("more", "said"),
    [
        ({"max_tokens": 0}, "`max_tokens`: Input should be greater than or equal to 1."),
        (
            {"stop_sequences": ["a", "b", "c", "d", "MARKER"]},
            "`stop_sequences`: List should have at most 4 items after validation, not 5.",
        ),
        ({"stop_sequences": "MARKER"}, "`stop_sequences`: Input should be a valid list."),
        ({"temperature": 1.5}, "`temperature`: Input should be less than or equal to 1."),
        ({"top_p": -0.1}, "`top_p`: Input should be greater than or equal to 0."),
        (
            {"thinking": {"type": "MARKER"}},
            "`thinking.type`: Input should be 'enabled', 'adaptive', 'between_tools' or"
            " 'disabled'.",
        ),
        ({"thinking": {"budget_tokens": 1024}}, "`thinking.type`: Field required."),
        (
            {"output_config": "MARKER"},
            "`output_config`: Input should be a valid dictionary or object to extract fields from.",
        ),
        (
            {"stream": "MARKER"},
            "`stream`: Input should be a valid boolean, unable to interpret input.",
        ),
    ],
)
async def test_a_member_of_the_wrong_form_is_a_400_that_names_its_place(
    gateway: Gateway, lineup: Any, more: Any, said: str
) -> None:
    """In Anthropic's form, in the words a chat completion's refusal has, never the 422,
    and never what was sent."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(asked_for(QUESTION, **more))

    assert response.status_code == 400
    assert response.json() == anthropics(
        f"{WRONG_FORM}: {said}", "invalid_request_error", of=response
    )
    assert "MARKER" not in response.text
    assert model.requests == []


# --- The order, as a chat completion's ------------------------------------------------


async def test_the_key_is_looked_at_before_the_messages_body(gateway: Gateway, lineup: Any) -> None:
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())

    response = await opened.program.post(MESSAGES, json=asked_for(user(98765), stream=True))

    assert response.status_code == 401
    assert response.json() == anthropics(NO_KEY, "authentication_error", of=response)


@pytest.mark.parametrize("asked", ["", "zeppelin", "scripted-standard"])
async def test_a_message_of_a_model_nobody_offers_is_the_404_that_doesnt_repeat_its_name(
    gateway: Gateway, lineup: Any, db: AsyncSession, asked: str
) -> None:
    model = lineup.add("standard", TextDelta("Never."), DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(asked_for(QUESTION, model=asked))

    assert response.status_code == 404
    assert response.json() == anthropics(NO_SUCH_MODEL, "not_found_error", of=response)
    if asked:
        assert asked not in response.text
    assert model.requests == []
    assert await ledger(db) == []


def too_fast(noun: str) -> str:
    """A key's pace of one a minute, refused right after its one request."""
    return (
        f'This key asks faster than the plan of its account, "Developer", allows: 1 {noun} a'
        " minute. Try again in 60 seconds."
    )


def too_many(nouns: str) -> str:
    """A key's one at once, refused while it has it under way."""
    return (
        f'This key asks for more {nouns} at once than the plan of its account, "Developer",'
        " allows: 1. Wait for it to finish."
    )


async def test_a_message_and_a_chat_completion_take_from_one_pace_each_refused_in_its_words(
    gateway: Gateway, lineup: Any
) -> None:
    """A pace of one a minute, and two keys of the account, each with its own: a message
    then a chat completion, and a chat completion then a message. The second is refused
    either way, in its own form and in its own words, never the other's."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, key_requests_a_minute=1))
    second_key = await opened.made("Second")

    message_first = await opened.message()
    completion_after = await asyncio.wait_for(opened.asking(), PATIENCE_S)
    completion_first = await asyncio.wait_for(opened.asking(key=second_key), PATIENCE_S)
    message_after = await opened.message(key=second_key)

    assert (message_first.status_code, completion_first.status_code) == (200, 200)
    assert (completion_after.status_code, message_after.status_code) == (429, 429)
    assert completion_after.headers["retry-after"] == message_after.headers["retry-after"] == "60"
    assert completion_after.json() == openais(
        too_fast("chat completion"), kind="rate_limit_error", code="rate_limit_exceeded"
    )
    assert message_after.json() == anthropics(
        too_fast("message"), "rate_limit_error", of=message_after
    )


async def test_a_message_and_a_chat_completion_take_from_one_number_under_way(
    gateway: Gateway, lineup: Any
) -> None:
    """One at once: while a message is under way a chat completion is refused, and while a
    chat completion is, a message, each in its own form and words, with no wait said."""
    lineup_hold = asyncio.Event()
    model = lineup.add("standard", lineup_hold, TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, key_answers_at_once=1))

    under_way = opened.messaging()
    try:
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        completion_refused = await asyncio.wait_for(opened.asking(), PATIENCE_S)
    finally:
        lineup_hold.set()
    first = await asyncio.wait_for(under_way, PATIENCE_S)
    another_hold = asyncio.Event()
    model.script = [another_hold, TextDelta("Fine."), DONE]
    under_way = opened.asking()
    try:
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        message_refused = await opened.message()
    finally:
        another_hold.set()
    second = await asyncio.wait_for(under_way, PATIENCE_S)

    assert (first.status_code, second.status_code) == (200, 200)
    assert (completion_refused.status_code, message_refused.status_code) == (429, 429)
    for refused in (completion_refused, message_refused):
        assert "retry-after" not in refused.headers
        assert "x-should-retry" not in refused.headers
    assert completion_refused.json() == openais(
        too_many("chat completions"), kind="rate_limit_error", code="rate_limit_exceeded"
    )
    assert message_refused.json() == anthropics(
        too_many("messages"), "rate_limit_error", of=message_refused
    )
    assert len(model.requests) == 2


# --- What a message's answer says of the pace ------------------------------------------
#
# Every answer from the take of the key's pace on says what the take left of its bucket,
# in the three headers Anthropic's API says a pace of requests in, the bucket's full
# moment in RFC 3339, rounded up to the second (ADR 0048). A chat completion's, in
# OpenAI's names, are `test_gateway_pace_api.py`'s.


def pace_headers(response: httpx.Response) -> dict[str, str]:
    """The headers of `response` that say a pace, in Anthropic's names or OpenAI's, of
    requests or of tokens: none where nothing is said of one."""
    return {name: value for name, value in response.headers.items() if "ratelimit" in name}


def anthropics_pace(limit: int, remaining: int, reset: str) -> dict[str, str]:
    """What a message's answer says of its key's pace: the plan's number, the tokens the
    request's take left, and the moment the bucket is full again."""
    return {
        "anthropic-ratelimit-requests-limit": str(limit),
        "anthropic-ratelimit-requests-remaining": str(remaining),
        "anthropic-ratelimit-requests-reset": reset,
    }


async def test_a_message_says_what_its_take_left_of_the_pace_in_anthropics_names(
    gateway: Gateway, lineup: Any, clock: Any
) -> None:
    """Three a minute, from 100 ms past noon: the first answer, all but one left and full
    again at 20.1 s past noon, said as the second after it; the third, none and a minute
    later; and the refusal the same, nothing taken, with its wait in seconds and in
    milliseconds. In Anthropic's names alone."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, key_requests_a_minute=3))
    assert clock.now.isoformat() == "2026-11-10T12:00:00+00:00"
    clock.advance(milliseconds=100)

    answered = [await opened.message() for _ in range(3)]
    refused = await opened.message()

    assert [response.status_code for response in answered] == [200] * 3
    assert pace_headers(answered[0]) == anthropics_pace(3, 2, "2026-11-10T12:00:21Z")
    assert pace_headers(answered[1]) == anthropics_pace(3, 1, "2026-11-10T12:00:41Z")
    assert pace_headers(answered[2]) == anthropics_pace(3, 0, "2026-11-10T12:01:01Z")
    assert refused.status_code == 429
    assert (refused.headers["retry-after"], refused.headers["retry-after-ms"]) == ("20", "20000")
    assert pace_headers(refused) == anthropics_pace(3, 0, "2026-11-10T12:01:01Z")
    assert refused.json() == anthropics(
        'This key asks faster than the plan of its account, "Developer", allows: 3 messages a'
        " minute. Try again in 20 seconds.",
        "rate_limit_error",
        of=refused,
    )


async def test_a_message_refused_less_than_a_second_before_its_token_says_the_wait_in_ms(
    gateway: Gateway, lineup: Any, clock: Any
) -> None:
    """Sixty a minute, the bucket emptied through the limiter, under the app's prefix and
    the key's id, and a message 900 ms later: 100 ms before its next token, one second
    rounded up, and 100 in milliseconds; full again a minute after noon, on the second."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, key_requests_a_minute=60))
    key = await opened.program.get("/api/key", headers=bearer(opened.key))
    take = Take("completions-key", key.json()["id"], Rate(60, 60_000))
    async with Valkey.from_url(gateway.settings.valkey_url.get_secret_value()) as valkey:
        limiter = RateLimiter(valkey, prefix=f"{gateway.settings.valkey_prefix}:rl")
        for _ in range(60):
            assert await limiter.spend(take, now=clock.now) == timedelta(0)
    clock.advance(milliseconds=900)

    refused = await opened.message()

    assert refused.status_code == 429
    assert (refused.headers["retry-after"], refused.headers["retry-after-ms"]) == ("1", "100")
    assert pace_headers(refused) == anthropics_pace(60, 0, "2026-11-10T12:01:00Z")


async def test_a_streamed_message_says_what_its_take_left_at_its_start(
    gateway: Gateway, lineup: Any
) -> None:
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, key_requests_a_minute=1))

    streamed = await opened.message(streamed_for(QUESTION))

    assert (streamed.status_code, streamed.headers["content-type"]) == (200, STREAM)
    assert pace_headers(streamed) == anthropics_pace(1, 0, "2026-11-10T12:01:00Z")


async def test_a_chat_completion_and_a_message_of_one_key_each_say_the_one_bucket(
    gateway: Gateway, lineup: Any
) -> None:
    """Three a minute: a chat completion, then a message, each in its own form's names
    alone, the message one token fewer: the two take from one bucket."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, key_requests_a_minute=3))

    completion = await asyncio.wait_for(opened.asking(), PATIENCE_S)
    message = await opened.message()

    assert (completion.status_code, message.status_code) == (200, 200)
    assert pace_headers(completion) == {
        "x-ratelimit-limit-requests": "3",
        "x-ratelimit-remaining-requests": "2",
        "x-ratelimit-reset-requests": "20s",
    }
    assert pace_headers(message) == anthropics_pace(3, 1, "2026-11-10T12:00:40Z")


PAST_THE_PACE: dict[str, int] = {
    "a whole message": 200,
    "its number under way": 429,
    "none ready": 503,
    "reasoning asked of a model that can't": 400,
    "tools offered to a model that can't call them": 400,
    "a refusal for now": 429,
    "a usage limit reached": 429,
    "Valkey away at its place": 503,
    "the usage counters away": 503,
    "a model that failed": 502,
    "a model that took too long": 504,
    "a call required and not made": 502,
    "a row that couldn't be written": 503,
}
"""Each way a message that took its token of the pace can end, by its status: its stream
is `test_a_streamed_message_says_what_its_take_left_at_its_start`'s."""


@pytest.mark.parametrize("pace", [3, None], ids=["a pace", "no pace"])
@pytest.mark.parametrize("case", PAST_THE_PACE)
async def test_every_answer_to_a_message_past_the_take_says_what_it_left(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    pace: int | None,
) -> None:
    """At three a minute, the first message: answered or refused, failed or ended by a
    store that couldn't be reached, its answer says what its take left, beside its own
    headers, in Anthropic's names alone. Refused for the number, it is the second, the
    first under way. On a plan without a pace, the same answer says nothing of one."""
    hold = asyncio.Event()
    script: list[Any] = [TextDelta("Fine."), DONE]
    body = asked_for(QUESTION)
    more: dict[str, Any] = {} if pace is None else {"key_requests_a_minute": pace}
    kind: dict[str, Any] = {}
    match case:
        case "its number under way":
            script = [hold, TextDelta("Fine."), DONE]
            more |= {"key_answers_at_once": 1}
        case "none ready":
            kind = {"state": "unreachable"}
        case "reasoning asked of a model that can't":
            body = asked_for(QUESTION, thinking={"type": "enabled"})
        case "tools offered to a model that can't call them":
            kind = {"tools": False}
            body = asked_for(QUESTION, tools=[WEATHER])
        case "a usage limit reached":
            more |= {"session_credits": 10, "week_credits": 100}
        case "Valkey away at its place":
            more |= {"key_answers_at_once": 4}
        case "a model that failed":
            script = [ProviderError("broken")]
        case "a model that took too long":
            script = [TookTooLongError("slow")]
        case "a call required and not made":
            body = asked_for(QUESTION, tools=[WEATHER], tool_choice={"type": "any"})
    model = lineup.add("standard", *script, **kind)
    catalog = lineup.catalog()
    if case == "a refusal for now":
        catalog.get("standard").own_wait.told(clock.now + timedelta(seconds=49))
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, **more))
    match case:
        case "Valkey away at its place":
            monkeypatch.setattr(AtOnce, "take", unanswered(AtOnceUnavailableError))
        case "the usage counters away":
            monkeypatch.setattr(UsageLimits, "reserve", unanswered(UsageUnavailableError))
        case "a row that couldn't be written":
            monkeypatch.setattr(UsageLimits, "record", cannot_write)
    under_way = None
    if case == "its number under way":
        under_way = opened.messaging()
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)

    try:
        response = await opened.message(body)
    finally:
        hold.set()
    if under_way is not None:
        assert (await asyncio.wait_for(under_way, PATIENCE_S)).status_code == 200

    assert response.status_code == PAST_THE_PACE[case], response.text
    if pace is None:
        assert pace_headers(response) == {}
    elif case == "its number under way":
        assert pace_headers(response) == anthropics_pace(3, 1, "2026-11-10T12:00:40Z")
    else:
        assert pace_headers(response) == anthropics_pace(3, 2, "2026-11-10T12:00:20Z")
    # Only the pace's own refusal says its wait in milliseconds; a problem's own headers
    # stay as they were.
    assert "retry-after-ms" not in response.headers
    if case == "a refusal for now":
        assert response.headers["retry-after"] == "49"
    if case in ("a usage limit reached", "a call required and not made"):
        assert response.headers["x-should-retry"] == "false"


def unanswered(error: type[Exception]) -> Any:
    """A stand-in for a call that Valkey doesn't answer: it raises `error`, from the
    client's own, as the real call does then."""

    async def fails(*_args: Any, **_kwargs: Any) -> Any:
        raise error from ConnectionError("gone")

    return fails


def cannot_write(*_args: Any, **_kwargs: Any) -> Any:
    """A stand-in for writing a request's row of the ledger, whose database is gone."""
    raise OperationalError("INSERT INTO usage_ledger", None, OSError("connection lost"))


@pytest.mark.parametrize(
    "refusal",
    [
        "no key",
        "a plan that allows no keys",
        "a body of the wrong form",
        "a member refused by name",
        "a model nobody offers",
        "a limiter that can't count",
    ],
)
async def test_a_message_refused_before_or_without_its_take_says_nothing_of_the_pace(
    gateway: Gateway, lineup: Any, monkeypatch: pytest.MonkeyPatch, refusal: str
) -> None:
    """Nothing of the bucket was taken, or known: no header of a pace, in either form's
    names."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, key_requests_a_minute=3))
    body, headers, status = asked_for(QUESTION), bearer(opened.key), 200
    match refusal:
        case "no key":
            headers, status = {}, 401
        case "a plan that allows no keys":
            await gateway.put_on(None)
            status = 403
        case "a body of the wrong form":
            body, status = asked_for(), 400
        case "a member refused by name":
            body, status = asked_for(QUESTION, output_config={"format": {"type": "json"}}), 400
        case "a model nobody offers":
            body, status = asked_for(QUESTION, model="zeppelin"), 404
        case _:
            monkeypatch.setattr(RateLimiter, "charge", unanswered(LimiterUnavailableError))
            status = 503

    response = await asyncio.wait_for(
        opened.program.post(MESSAGES, json=body, headers=headers), PATIENCE_S
    )

    assert response.status_code == status, response.text
    assert pace_headers(response) == {}
    assert "retry-after-ms" not in response.headers


async def test_a_message_a_shutdown_ends_says_what_its_take_left(
    open_app: Any,
    settings: Settings,
    migrated: str,
    lineup: Any,
    plans_with: Any,
    db: AsyncSession,
) -> None:
    """Answered 503, as after any shutdown, with what its take left of the pace."""
    assert migrated
    never = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half an "), never, DONE)
    plans = plans_with(plans={"dev": developer(key_requests_a_minute=3)}, models=lineup.names)
    async with (
        asyncio.timeout(PATIENCE_S),
        open_app(settings, catalog=lineup.catalog(), plans=plans) as program,
    ):
        assert (await program.post("/api/account", json=DENIZ)).status_code == 201
        await accounts.put_on_plan(db, email=DENIZ["email"], plan="dev")
        await db.commit()
        made = await program.post(
            "/api/keys", json={"name": "Script", "password": DENIZ["password"]}
        )
        assert made.status_code == 201, made.text
        program.cookies.clear()
        asking = asyncio.create_task(
            program.post(MESSAGES, json=asked_for(QUESTION), headers=bearer(made.json()["key"]))
        )
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        # Leaving the block is the shutdown.
    response = await asyncio.wait_for(asking, PATIENCE_S)

    assert response.status_code == 503
    assert response.json()["error"]["message"].startswith("This server is stopping")
    assert pace_headers(response) == anthropics_pace(3, 2, "2026-11-10T12:00:20Z")


@pytest.mark.parametrize(
    ("moment", "said"),
    [
        (datetime(2026, 12, 6, 15, 4, 5, tzinfo=UTC), "2026-12-06T15:04:05Z"),
        (datetime(2026, 12, 6, 15, 4, 5, 1_000, tzinfo=UTC), "2026-12-06T15:04:06Z"),
        (datetime(2026, 12, 6, 15, 4, 5, 999_000, tzinfo=UTC), "2026-12-06T15:04:06Z"),
        (datetime(2026, 12, 6, 15, 4, 59, 500_000, tzinfo=UTC), "2026-12-06T15:05:00Z"),
        (datetime(2026, 12, 31, 23, 59, 59, 1_000, tzinfo=UTC), "2027-01-01T00:00:00Z"),
        (
            datetime(2026, 12, 6, 18, 4, 5, tzinfo=timezone(timedelta(hours=3))),
            "2026-12-06T15:04:05Z",
        ),
    ],
    ids=[
        "on a second",
        "a millisecond past it",
        "a millisecond before the next",
        "into the next minute",
        "into the next year",
        "told in another zone",
    ],
)
def test_when_a_bucket_is_full_again_is_said_in_rfc_3339_rounded_up(
    moment: datetime, said: str
) -> None:
    """In UTC, with `Z`, at whole seconds, never earlier than the moment itself."""
    assert anthropic_format.reset_at(moment) == said


async def test_a_message_of_a_model_that_isnt_ready_nor_any_in_its_place_is_a_503(
    gateway: Gateway, lineup: Any
) -> None:
    lineup.add("standard", state="unreachable")
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message()

    assert response.status_code == 503
    assert response.json() == anthropics(
        "This model's server can't be reached.", "overloaded_error", of=response
    )


async def test_reasoning_asked_of_a_model_that_cant_is_refused_in_the_words_of_thinking(
    gateway: Gateway, lineup: Any
) -> None:
    """Never a chat completion's member: `reasoning_effort` is no member here. Sent as
    `disabled`, the model is asked, and told nothing."""
    model = lineup.add("standard", TextDelta("Four."), DONE, thinking=False)
    opened = await gateway.opened(lineup.catalog())

    refused = await opened.message(asked_for(QUESTION, thinking={"type": "adaptive"}))
    disabled = await opened.message(asked_for(QUESTION, thinking={"type": "disabled"}))

    assert refused.status_code == 400
    assert refused.json() == anthropics(CANT_THINK, "invalid_request_error", of=refused)
    assert "reasoning_effort" not in refused.text
    assert disabled.status_code == 200
    assert [request.thinking for request in model.requests] == [None]


@pytest.mark.parametrize(
    ("seconds", "should_retry"),
    [(49, None), (120, None), (121, "false")],
    ids=["a short wait", "two minutes", "a second more"],
)
async def test_a_message_refused_for_now_says_how_long_and_past_two_minutes_not_to_try_again(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    db: AsyncSession,
    seconds: int,
    should_retry: str | None,
) -> None:
    """The lone model's provider said to wait so long: `Retry-After`, which Anthropic's
    SDKs wait out however long it is, and past two minutes `x-should-retry: false`, which
    they heed. Nothing is held or counted, and no model is asked."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    catalog = lineup.catalog()
    catalog.get("standard").own_wait.told(clock.now + timedelta(seconds=seconds))
    opened = await gateway.opened(
        catalog, plans=gateway.plans(catalog, session_credits=100_000, week_credits=10**6)
    )

    response = await opened.message()

    assert response.status_code == 429
    assert response.headers["retry-after"] == str(seconds)
    assert response.headers.get("x-should-retry") == should_retry
    assert response.json()["error"]["type"] == "rate_limit_error"
    if seconds == 49:
        assert response.json() == anthropics(
            "This model can't take this request right now: this installation has reached a"
            " limit of its models' providers. Try again in 49 seconds.",
            "rate_limit_error",
            of=response,
        )
    assert model.requests == []
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)


async def test_a_message_no_model_has_room_for_is_refused_for_now_when_its_provider_said_to_wait(
    gateway: Gateway, lineup: Any, clock: Any, db: AsyncSession
) -> None:
    """The lone model's room is smaller than the request by Actio's guess, the number
    the count says, which refuses nothing; its provider said to wait 49 s, which does:
    Anthropic's error with `Retry-After`, and nothing held, counted or sent to the
    model's server."""
    model = lineup.add("standard", TextDelta("Never."), DONE, tokens_a_minute=5)
    catalog = lineup.catalog()
    catalog.get("standard").own_wait.told(clock.now + timedelta(seconds=49))
    opened = await gateway.opened(
        catalog, plans=gateway.plans(catalog, session_credits=100_000, week_credits=10**6)
    )

    guessed = await opened.count(counting(QUESTION))
    response = await opened.message()

    assert guessed.json()["input_tokens"] > 5  # what the test rests on
    assert response.status_code == 429
    assert response.headers["retry-after"] == "49"
    assert "x-should-retry" not in response.headers
    assert response.json() == anthropics(
        "This model can't take this request right now: this installation has reached a"
        " limit of its models' providers. Try again in 49 seconds.",
        "rate_limit_error",
        of=response,
    )
    assert model.requests == []
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)


async def test_a_message_over_the_usage_limit_is_refused_and_not_to_be_tried_again(
    gateway: Gateway, lineup: Any
) -> None:
    model = lineup.add("standard", TextDelta("Never."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(
        catalog, plans=gateway.plans(catalog, session_credits=10, week_credits=100)
    )

    response = await opened.message()

    assert response.status_code == 429
    assert response.headers["x-should-retry"] == "false"
    assert "retry-after" not in response.headers
    assert response.json() == anthropics(
        "This request alone needs more than the plan of this key's account allows in a session.",
        "rate_limit_error",
        of=response,
    )
    assert model.requests == []


TOO_LONG = "pedal " * 2_000
"""A message that alone needs more than a session of 200 credits allows."""


@pytest.mark.parametrize("why", ["none ready", "reasoning", "no budget", "a usage limit"])
async def test_a_refused_message_leaves_nothing_behind_but_its_token_of_the_pace(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    budgets: Budgets,
    db: AsyncSession,
    why: str,
) -> None:
    """With two a minute and one at once: refused, it holds nothing, counts nothing,
    takes nothing of a budget and gives its place back, so that the next is answered;
    and it took its token of the pace, so that the one after that is refused for it."""
    lineup.add("local", TextDelta("Fine."), DONE)
    lineup.add("away", state="unreachable")
    plain = lineup.add("plain", TextDelta("Never."), DONE, thinking=False)
    rationed = lineup.add("rationed", TextDelta("Never."), DONE, budget={"requests_a_minute": 1})
    catalog = lineup.catalog()
    opened = await gateway.opened(
        catalog,
        plans=gateway.plans(
            catalog,
            key_requests_a_minute=2,
            key_answers_at_once=1,
            session_credits=200,
            week_credits=2_000,
        ),
    )
    await spent(budgets, catalog, "rationed", clock)
    body, status = {
        "none ready": (asked_for(QUESTION, model="away"), 503),
        "reasoning": (asked_for(QUESTION, model="plain", thinking={"type": "enabled"}), 400),
        "no budget": (asked_for(QUESTION, model="rationed"), 429),
        "a usage limit": (asked_for(user(TOO_LONG), model="local"), 429),
    }[why]

    refused = await opened.message(body)
    after_it = (await ledger(db), await opened.session())
    answered = await opened.message(asked_for(QUESTION, model="local"))
    paced = await opened.message(asked_for(QUESTION, model="local"))

    assert refused.status_code == status, refused.text
    assert after_it == ([], (0, 0))
    assert (plain.requests, rationed.requests) == ([], [])
    assert answered.status_code == 200, answered.text
    assert paced.status_code == 429
    assert paced.json() == anthropics(
        'This key asks faster than the plan of its account, "Developer", allows: 2 messages a'
        " minute. Try again in 30 seconds.",
        "rate_limit_error",
        of=paced,
    )


# --- When the model fails, and the server -----------------------------------------------

BROKE_OFF = (
    "The answer broke off: nothing more of it came from the model's server. Try again in a moment."
)

FAILED: list[tuple[LLMError, int, str, str]] = [
    (
        ProviderUnavailableError("busy"),
        503,
        "overloaded_error",
        "The model's server can't be reached, or is too busy. Try again in a moment.",
    ),
    (
        ModelNotFoundError("scripted-standard"),
        503,
        "overloaded_error",
        "The model isn't on its server.",
    ),
    (
        TookTooLongError("slow"),
        504,
        "timeout_error",
        "The model took too long, and wrote no answer.",
    ),
    (StreamInterruptedError("cut"), 502, "api_error", BROKE_OFF),
    (ProviderError("broken"), 502, "api_error", "The model's server failed."),
    (
        RequestRejectedError("no"),
        400,
        "invalid_request_error",
        "The model's server refused the request.",
    ),
    (
        ContextOverflowError("too long"),
        400,
        "invalid_request_error",
        "These messages are too long for the model. Send fewer, or shorter ones.",
    ),
]
"""Each row of the failures' table (`gateway.FAILED`) that a model can bring about without
tools, by an error its client raises for it: the status, Anthropic's `type` for it, and
the words."""


@pytest.mark.parametrize(("error", "status", "kind", "said"), FAILED)
async def test_a_model_that_failed_is_answered_in_anthropics_form_and_costs_nothing(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    error: LLMError,
    status: int,
    kind: str,
    said: str,
) -> None:
    """With its status, nothing of a code or a member, and no `x-should-retry`: it cost
    nothing, and an SDK may try it again by itself."""
    lineup.add("standard", error)
    catalog = lineup.catalog()
    opened = await gateway.opened(
        catalog, plans=gateway.plans(catalog, session_credits=100_000, week_credits=10**6)
    )

    response = await opened.message()

    assert response.status_code == status
    assert response.headers["content-type"] == JSON
    assert "x-should-retry" not in response.headers
    assert response.json() == anthropics(said, kind, of=response)
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)


async def test_a_call_by_the_model_offered_no_tools_is_the_502_that_says_it_was_counted(
    gateway: Gateway, lineup: Any, server_ids: Any, db: AsyncSession
) -> None:
    """A message that offers no tools: a model that calls one all the same failed, as a
    chat completion's does, and what it wrote is counted by guess, the call by its own,
    which the error says, with `x-should-retry: false`."""
    call = ToolCall("call_1", "get_weather", {"city": "İzmir"})
    lineup.add("standard", call, Finish(FinishReason.TOOL_CALLS, Usage(12, 5)))
    opened = await gateway.opened(lineup.catalog())
    [key_id] = await sums(db)

    response = await opened.message()

    read, written = prompt_tokens([User("Name a bike part.")]), call_tokens(call)
    assert response.status_code == 502
    assert response.headers["x-should-retry"] == "false"
    assert response.json() == anthropics(
        "The model's server failed. What the model wrote was counted against this key's account.",
        "api_error",
        of=response,
    )
    [entry] = await ledger(db)
    assert (entry.reservation_id, entry.key_id, entry.credits, entry.estimated) == (
        server_ids.made[-1],
        key_id,
        read + written,
        True,
    )


async def test_a_message_a_shutdown_ended_is_the_503_that_costs_nothing(
    open_app: Any, settings: Settings, migrated: str, lineup: Any, plans_with: Any, db: AsyncSession
) -> None:
    assert migrated
    never = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half an "), never, DONE)
    plans = plans_with(plans={"dev": developer()}, models=lineup.names)
    async with (
        asyncio.timeout(PATIENCE_S),
        open_app(settings, catalog=lineup.catalog(), plans=plans) as program,
    ):
        assert (await program.post("/api/account", json=DENIZ)).status_code == 201
        await accounts.put_on_plan(db, email=DENIZ["email"], plan="dev")
        await db.commit()
        made = await program.post(
            "/api/keys", json={"name": "Script", "password": DENIZ["password"]}
        )
        program.cookies.clear()
        asking = asyncio.create_task(
            program.post(MESSAGES, json=asked_for(QUESTION), headers=bearer(made.json()["key"]))
        )
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        # Leaving the block is the shutdown.
    response = await asyncio.wait_for(asking, PATIENCE_S)

    assert response.status_code == 503
    assert response.json() == anthropics(
        "This server is stopping, and the answer wasn't finished. Try again in a moment.",
        "overloaded_error",
        of=response,
    )
    assert model.closed.is_set()
    assert await ledger(db) == []


async def test_a_message_whose_row_cant_be_written_is_not_given(
    gateway: Gateway, lineup: Any, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An answer never leaves uncounted."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())

    def cannot_write(*_args: Any, **_kwargs: Any) -> int:
        raise OperationalError("INSERT INTO usage_ledger", None, OSError("connection lost"))

    monkeypatch.setattr(UsageLimits, "record", cannot_write)

    response = await opened.message()

    assert response.status_code == 503
    assert response.json() == anthropics(
        "Usage can't be counted right now. Try again in a moment.", "overloaded_error", of=response
    )
    assert "Fine." not in response.text
    assert await ledger(db) == []
    assert list((await sums(db)).values()) == [(0, 0)]


async def test_a_mistake_of_actios_own_is_raised_once_and_answered_500_in_anthropics_form(
    gateway: Gateway, lineup: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """Raised by the route, once, with no line of the runner's beside it; and what its
    program gets of it, as a server answers it, says nothing of it."""
    lineup.add("standard", TextDelta("Half an "), RuntimeError("something of Actio's own"))
    opened = await gateway.opened(lineup.catalog())

    with pytest.raises(RuntimeError, match="something of Actio's own"):
        await opened.message()
    served = opened.program._transport
    assert isinstance(served, httpx.ASGITransport)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=served.app, raise_app_exceptions=False),
        base_url=gateway.settings.public_url,
    ) as program:
        response = await asyncio.wait_for(
            program.post(MESSAGES, json=asked_for(QUESTION), headers=bearer(opened.key)),
            PATIENCE_S,
        )

    assert "it ended with an error" not in caplog.text
    assert await ledger(db) == []
    assert response.status_code == 500
    assert response.json() == anthropics(NOT_CAUGHT, "api_error", of=response)
    for kept_out in ("something of Actio's own", "RuntimeError"):
        assert kept_out not in response.text


# --- A message, streamed --------------------------------------------------------------
#
# With `stream: true` the answer comes as Anthropic's API streams a message, from its
# first piece on, by the stream a chat completion has (ADR 0045). In process a response
# comes back whole: a test looks at its bytes afterwards. A program that hangs up is
# `test_turns_live.py`'s over a connection, and `test_gateway_api.py`'s in process, where
# the 499 is read; the place among what a key has under way, at the moment the stream
# says how it ended, `test_gateway_at_once_api.py`'s.

STREAM = "text/event-stream; charset=utf-8"
INTERNAL = "Something went wrong while the answer was being written."
STOPPING = "This server is stopping, and the answer wasn't finished. Try again in a moment."
UNAVAILABLE = "Usage can't be counted right now. Try again in a moment."


def streamed_for(*messages: Any, **more: Any) -> dict[str, Any]:
    """A request for a message that answers `messages`, streamed, with `more` members."""
    return asked_for(*messages, stream=True, **more)


def as_sent(*events: dict[str, Any]) -> str:
    """What a message's stream of these events is, as sent: each an `event:` line that
    names its type, a `data:` line of compact JSON, its text as it is, and an empty
    line."""
    return "".join(
        f"event: {event['type']}\n"
        f"data: {json.dumps(event, separators=(',', ':'), ensure_ascii=False)}\n\n"
        for event in events
    )


def events_of(response: httpx.Response) -> list[dict[str, Any]]:
    """The events of a streamed message, in order, each as its JSON. Each is an `event:`
    line, a `data:` line whose `type` says the same, and an empty line, and nothing else
    is there: a line that is neither, such as a comment, or a `ping`, fails every test
    that reads a stream through this."""
    assert response.headers["content-type"] == STREAM, response.text
    blocks = response.text.split("\n\n")
    assert blocks[-1] == "", response.text
    found: list[dict[str, Any]] = []
    for block in blocks[:-1]:
        named, data = block.split("\n")
        assert data.startswith("data: "), block
        made: dict[str, Any] = json.loads(data.removeprefix("data: "))
        assert named == f"event: {made['type']}", block
        assert made["type"] != "ping", block
        found.append(made)
    return found


def started(request_id: uuid.UUID, reads: int, *, model: str = "standard") -> dict[str, Any]:
    """`message_start`, as a program reads it: the message, with nothing in it yet, and
    what its model reads, `reads`, by Actio's guess."""
    return {
        "type": "message_start",
        "message": {
            "id": f"msg_{request_id}",
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": [],
            "stop_reason": None,
            "stop_sequence": None,
            "usage": {
                "input_tokens": reads,
                "output_tokens": 0,
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 0,
            },
        },
    }


def begins(index: int, kind: str) -> dict[str, Any]:
    """`content_block_start` of a block of `kind`, `thinking` or `text`, at `index`."""
    block = (
        {"type": "thinking", "thinking": "", "signature": ""}
        if kind == "thinking"
        else {"type": "text", "text": ""}
    )
    return {"type": "content_block_start", "index": index, "content_block": block}


def piece(index: int, kind: str, said: str) -> dict[str, Any]:
    """`content_block_delta` of one piece of `kind`, in the block at `index`."""
    delta = (
        {"type": "thinking_delta", "thinking": said}
        if kind == "thinking"
        else {"type": "text_delta", "text": said}
    )
    return {"type": "content_block_delta", "index": index, "delta": delta}


def stops(index: int) -> dict[str, Any]:
    """`content_block_stop` of the block at `index`."""
    return {"type": "content_block_stop", "index": index}


def ends(
    stop_reason: str = "end_turn", *, read: int = 12, written: int = 5, from_cache: int = 0
) -> dict[str, Any]:
    """`message_delta`, as a program reads it: why the model stopped, and the tokens of
    the request's row of the ledger, as a whole message says them."""
    return {
        "type": "message_delta",
        "delta": {"stop_reason": stop_reason, "stop_sequence": None},
        "usage": {
            "input_tokens": read - from_cache,
            "output_tokens": written,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": from_cache,
        },
    }


ENDED = {"type": "message_stop"}


def shape(events: list[dict[str, Any]]) -> list[str]:
    """A stream's events in short: each block's begin with its place and kind, each piece
    and each stop with its block's place, and the others by their type."""
    said: list[str] = []
    for event in events:
        match event["type"]:
            case "content_block_start":
                said.append(f"begin {event['index']} {event['content_block']['type']}")
            case "content_block_delta":
                said.append(f"piece {event['index']}")
            case "content_block_stop":
                said.append(f"stop {event['index']}")
            case other:
                said.append(other)
    return said


def blocks_of(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The blocks a program makes of a stream's events, as a whole message has them: a
    call's input the JSON its deltas' text makes, once its block has stopped, as both of
    Anthropic's SDKs make it."""
    made: list[dict[str, Any]] = []
    inputs: dict[int, str] = {}
    for event in events:
        if event["type"] == "content_block_start":
            assert event["index"] == len(made)
            made.append(dict(event["content_block"]))
        elif event["type"] == "content_block_delta":
            delta = event["delta"]
            if delta["type"] == "input_json_delta":
                inputs[event["index"]] = inputs.get(event["index"], "") + delta["partial_json"]
                continue
            member = "thinking" if delta["type"] == "thinking_delta" else "text"
            made[event["index"]][member] += delta[member]
        elif event["type"] == "content_block_stop" and event["index"] in inputs:
            made[event["index"]]["input"] = json.loads(inputs[event["index"]])
    return made


def tasks_named(prefix: str) -> list[asyncio.Task[Any]]:
    """The tasks of this process whose names start with `prefix`."""
    return [task for task in asyncio.all_tasks() if task.get_name().startswith(prefix)]


async def test_a_streamed_message_is_anthropics_events_and_counted_as_a_whole_one_is(
    gateway: Gateway, lineup: Any, server_ids: Any, db: AsyncSession
) -> None:
    """The bytes exactly, as an event stream that a proxy passes on as it comes: each
    event's `event:` line and its `data:` line, compact, its text as it is, a line break
    in it escaped by JSON and a letter that isn't ASCII as it is. `message_start` with the
    guess at what the model reads, one block of the words, a delta for each piece, and,
    once the request is recorded, why the model stopped and its row of the ledger, which
    is the request's, under its own id, naming the key, whose sums are one request more;
    and the account's usage says it."""
    lineup.add(
        "standard",
        TextDelta("A chain,\n"),
        TextDelta("a crank "),
        TextDelta("and Zürich's 北京."),
        DONE,
    )
    catalog = lineup.catalog()
    opened = await gateway.opened(
        catalog, plans=gateway.plans(catalog, session_credits=100_000, week_credits=10**6)
    )
    [key_id] = await sums(db)

    response = await opened.message(streamed_for(user("Name three bike parts.")))

    request_id = server_ids.made[-1]
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == STREAM
    assert (response.headers["cache-control"], response.headers["x-accel-buffering"]) == (
        "no-store",
        "no",
    )
    assert response.text == as_sent(
        started(request_id, prompt_tokens([User("Name three bike parts.")])),
        begins(0, "text"),
        piece(0, "text", "A chain,\n"),
        piece(0, "text", "a crank "),
        piece(0, "text", "and Zürich's 北京."),
        stops(0),
        ends(),
        ENDED,
    )
    assert '"text":"A chain,\\n"' in response.text
    assert "Zürich's 北京.".encode() in response.content
    assert b"\\u" not in response.content
    [entry] = await ledger(db)
    assert (entry.reservation_id, entry.key_id, entry.model, entry.credits) == (
        request_id,
        key_id,
        "standard",
        17,
    )
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (12, 5, False)
    assert await sums(db) == {key_id: (17, 1)}
    assert await opened.session() == (17, 0)


@pytest.mark.parametrize(
    ("script", "shaped"),
    [
        (
            (ReasoningDelta("Two "), ReasoningDelta("and two."), TextDelta("Four.")),
            ["begin 0 thinking", "piece 0", "piece 0", "stop 0", "begin 1 text", "piece 1"],
        ),
        (
            (TextDelta("One. "), ReasoningDelta("Hm."), TextDelta("Two"), TextDelta(".")),
            [
                "begin 0 text",
                "piece 0",
                "stop 0",
                "begin 1 thinking",
                "piece 1",
                "stop 1",
                "begin 2 text",
                "piece 2",
                "piece 2",
            ],
        ),
        (
            (ReasoningDelta("Only "), ReasoningDelta("a thought.")),
            ["begin 0 thinking", "piece 0", "piece 0"],
        ),
    ],
    ids=["a thought, then words", "words, a thought, words", "a thought alone"],
)
async def test_a_streams_blocks_are_the_whole_answers_each_a_run_of_one_kind(
    gateway: Gateway, lineup: Any, script: tuple[Any, ...], shaped: list[str]
) -> None:
    """A block begins with the first piece of its kind, has a delta for each piece, and
    stops when a piece of the other kind comes, before that one's block begins, or when
    the answer has ended. So the blocks, `stop_reason`, `stop_sequence`, `model` and
    `usage` a program makes of the stream are those of the same script asked whole,
    member for member, a thought's signature empty."""
    lineup.add("standard", *script, DONE, thinking=True)
    opened = await gateway.opened(lineup.catalog())
    sent = streamed_for(user("2+2?"), thinking={"type": "enabled", "budget_tokens": 1024})

    response = await opened.message(sent)
    whole = (await opened.message(sent | {"stream": False})).json()

    events = events_of(response)
    last_block = int(shaped[-1].split(" ")[1])
    assert shape(events) == [
        "message_start",
        *shaped,
        f"stop {last_block}",
        "message_delta",
        "message_stop",
    ]
    start, *_, said, _ = events
    assert blocks_of(events) == whole["content"]
    assert start["message"]["model"] == whole["model"]
    assert said["delta"] == {
        "stop_reason": whole["stop_reason"],
        "stop_sequence": whole["stop_sequence"],
    }
    assert said["usage"] == whole["usage"]


@pytest.mark.parametrize(
    ("finish", "counted"),
    [
        (Finish(FinishReason.STOP, Usage(12, 5)), (12, 0, 5)),
        (Finish(FinishReason.STOP, Usage(12, 5, cached_input_tokens=4)), (12, 4, 5)),
        (Finish(FinishReason.STOP, Usage(12, 5, cached_input_tokens=40)), (12, 12, 5)),
        (Finish(FinishReason.STOP, None), None),
    ],
    ids=["its provider's count", "some read from the cache", "more than was read", "a guess"],
)
async def test_message_start_says_the_counts_guess_and_message_delta_the_ledgers_row(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    finish: Finish,
    counted: tuple[int, int, int] | None,
) -> None:
    """At the first piece nothing is counted yet: `message_start` says Actio's guess at
    what the model reads, the very number `POST /v1/messages/count_tokens` answers for
    the same model, messages and instructions, and zeros beside it. `message_delta` says
    the request's row of the ledger, what was read from the cache apart, no more than
    was read: the provider's count, or a guess where it gave none."""
    lineup.add("standard", TextDelta("A spoke wrench."), finish)
    opened = await gateway.opened(lineup.catalog())
    conversation = (user("Name a tool."), assistant([text("A pump.")]), user("Another?"))

    count = await opened.count(counting(*conversation, system="Be brief."))
    response = await opened.message(streamed_for(*conversation, system="Be brief."))

    guess = count.json()["input_tokens"]
    if counted is None:
        counted = (guess, 0, tokens_in("A spoke wrench."))
    read, from_cache, written = counted
    events = events_of(response)
    assert events[0]["message"]["usage"] == {
        "input_tokens": guess,
        "output_tokens": 0,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
    }
    assert events[-2] == ends(read=read, from_cache=from_cache, written=written)
    [entry] = await ledger(db)
    assert (entry.input_tokens, min(entry.cached_input_tokens, entry.input_tokens)) == (
        read,
        from_cache,
    )
    assert entry.output_tokens == written


INSTRUCTED = (
    user("Plan a ride along the river."),
    assistant("How far?"),
    system_message("Answer in kilometres."),
    user("Forty, or so."),
    system_message([text("Be brief."), text("No emoji.")]),
)
"""A conversation with instructions among its messages: one before its last question,
and one after it, of two blocks."""
INSTRUCTED_AS_ASKED: list[Message] = [
    System("You plan rides."),
    User("Plan a ride along the river."),
    Assistant("How far?"),
    System("Answer in kilometres."),
    User("Forty, or so."),
    System("Be brief.\nNo emoji."),
]
"""`INSTRUCTED`, with `system` "You plan rides.", as each model is asked it: every
instruction at its place, which the model's client joins (ADR 0047)."""


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_instructions_among_the_messages_are_counted_and_asked_at_their_places(
    gateway: Gateway, lineup: Any, stream: bool
) -> None:
    """Both routes take a `system` message: the count is the guess at the neutral
    messages, each instruction a `System` at its place, and a message, whole or
    streamed, asks its model with those very messages; streamed, `message_start` says the
    count's number."""
    model = lineup.add("standard", TextDelta("Forty km, flat."), DONE)
    opened = await gateway.opened(lineup.catalog())

    count = await opened.count(counting(*INSTRUCTED, system="You plan rides."))
    response = await opened.message(asked_for(*INSTRUCTED, system="You plan rides.", stream=stream))

    assert count.json() == counted(*INSTRUCTED_AS_ASKED)
    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.messages == INSTRUCTED_AS_ASKED
    if stream:
        [start, *_] = events_of(response)
        assert start["message"]["usage"]["input_tokens"] == count.json()["input_tokens"]
    else:
        assert response.json()["content"] == [text("Forty km, flat.")]


async def test_a_stand_in_is_named_at_message_start_with_what_it_reads(
    gateway: Gateway, lineup: Any, server_ids: Any, db: AsyncSession
) -> None:
    """The asked model failed before its first word: `message_start` names the one asked
    in its place, and the guess at what that one reads, which differs from the asked
    model's: the request's earlier call carries a thought's signature, which the stand-in
    is sent and the asked model isn't. `count_tokens` says each one's for its name. The
    ledger's row is the asked model's, at its price."""
    lineup.add("deep", ProviderUnavailableError("busy"), then=["plain"])
    lineup.add(
        "plain", TextDelta("From the "), TextDelta("stand-in."), DONE, thought_signatures=True
    )
    catalog = lineup.catalog()
    plans = gateway.plans(
        catalog,
        prices={
            "deep": {"input": 2_000_000, "output": 2_000_000},
            "plain": {"input": 0, "output": 0},
        },
    )
    opened = await gateway.opened(catalog, plans=plans)

    response = await opened.message(streamed_for(*LOOPED, model="deep"))
    # The message's: each count after it is named by an id of its own too.
    request_id = server_ids.made[-1]
    deep = (await opened.count(counting(*LOOPED, model="deep"))).json()["input_tokens"]
    plain = (await opened.count(counting(*LOOPED, model="plain"))).json()["input_tokens"]

    assert deep == prompt_tokens(LOOPED_AS_SENT)
    assert plain == deep + signature_tokens(LOOPED_AS_SENT) > deep
    assert events_of(response) == [
        started(request_id, plain, model="plain"),
        begins(0, "text"),
        piece(0, "text", "From the "),
        piece(0, "text", "stand-in."),
        stops(0),
        ends(),
        ENDED,
    ]
    [entry] = await ledger(db)
    assert (entry.model, entry.credits) == ("deep", 34)


async def test_a_stand_in_that_writes_nothing_is_named_at_message_start_all_the_same(
    gateway: Gateway, lineup: Any, server_ids: Any
) -> None:
    """No piece ever said who writes: the ending does."""
    lineup.add("deep", ProviderUnavailableError("busy"), then=["plain"])
    lineup.add("plain", Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=0)))
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(streamed_for(QUESTION, model="deep"))

    [start, *_] = events_of(response)
    assert start == started(
        server_ids.made[-1], prompt_tokens([User("Name a bike part.")]), model="plain"
    )


async def test_an_answer_of_no_piece_is_a_stream_of_three_events(
    gateway: Gateway, lineup: Any, server_ids: Any
) -> None:
    """The model wrote nothing, and finished: no piece ever began the stream, and it is
    one when the request is over: `message_start`, `message_delta` and `message_stop`,
    and no block."""
    lineup.add("standard", Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=0)))
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(streamed_for(QUESTION))

    assert response.status_code == 200, response.text
    assert events_of(response) == [
        started(server_ids.made[-1], prompt_tokens([User("Name a bike part.")])),
        ends(written=0),
        ENDED,
    ]


@pytest.mark.parametrize(
    ("script", "estimated"),
    [
        ((TextDelta("Cut"), Finish(FinishReason.LENGTH, Usage(40, 5))), False),
        ((TextDelta("Half an answer"), TookTooLongError("over")), True),
    ],
    ids=["at its longest", "at its server's time"],
)
async def test_an_answer_cut_at_its_longest_or_its_servers_time_says_max_tokens(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    script: tuple[Any, ...],
    estimated: bool,
) -> None:
    """The one at its server's time, with something written, is counted by guess."""
    lineup.add("standard", *script)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(streamed_for(QUESTION))

    *_, said, last = events_of(response)
    assert said["delta"] == {"stop_reason": "max_tokens", "stop_sequence": None}
    assert last == ENDED
    [entry] = await ledger(db)
    assert entry.estimated is estimated


@pytest.mark.parametrize(
    ("then", "kind", "said", "counted"),
    [
        (StreamInterruptedError("cut"), "api_error", BROKE_OFF, False),
        (
            ToolCall("call_1", "get_weather", {"city": "İzmir"}),
            "api_error",
            "The model's server failed. What the model wrote was counted against this key's"
            " account.",
            True,
        ),
    ],
    ids=["its model's stream broke off", "its model called a tool"],
)
async def test_what_goes_wrong_after_the_first_piece_is_the_streams_last_event(
    gateway: Gateway,
    lineup: Any,
    server_ids: Any,
    db: AsyncSession,
    then: Any,
    kind: str,
    said: str,
    counted: bool,
) -> None:
    """200, the events so far, and the error a whole answer would have been given, its
    status's type and its words, as the last event: no `content_block_stop` for the open
    block, no `message_delta` and no `message_stop`. A model that called a tool, offered
    none, is counted, which its words say; a stream that broke off costs nothing. Either
    leaves no task behind."""
    lineup.add(
        "standard", TextDelta("Half an "), then, Finish(FinishReason.TOOL_CALLS, Usage(1, 1))
    )
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(streamed_for(QUESTION))

    assert response.status_code == 200
    assert events_of(response) == [
        started(server_ids.made[-1], prompt_tokens([User("Name a bike part.")])),
        begins(0, "text"),
        piece(0, "text", "Half an "),
        anthropics(said, kind),
    ]
    assert len(await ledger(db)) == int(counted)
    assert [tasks_named(prefix) for prefix in ("request-", "hang-up-", "hold-")] == [[], [], []]


@pytest.mark.parametrize(
    ("script", "written"), [(("Half an ",), True), ((), False)], ids=["after a piece", "before"]
)
async def test_a_shutdown_ends_a_streamed_message_with_its_error_or_before_a_piece_its_503(
    open_app: Any,
    settings: Settings,
    migrated: str,
    lineup: Any,
    plans_with: Any,
    server_ids: Any,
    db: AsyncSession,
    script: tuple[str, ...],
    written: bool,
) -> None:
    """After the runner's grace, none here: with a piece streamed, the stream's last
    event, `overloaded_error`; before one, the 503 a whole message gets. Either costs
    nothing."""
    assert migrated
    never = asyncio.Event()
    model = lineup.add("standard", *(TextDelta(words) for words in script), never, DONE)
    plans = plans_with(plans={"dev": developer()}, models=lineup.names)
    async with (
        asyncio.timeout(PATIENCE_S),
        open_app(settings, catalog=lineup.catalog(), plans=plans) as program,
    ):
        assert (await program.post("/api/account", json=DENIZ)).status_code == 201
        await accounts.put_on_plan(db, email=DENIZ["email"], plan="dev")
        await db.commit()
        made = await program.post(
            "/api/keys", json={"name": "Script", "password": DENIZ["password"]}
        )
        program.cookies.clear()
        asking = asyncio.create_task(
            program.post(MESSAGES, json=streamed_for(QUESTION), headers=bearer(made.json()["key"]))
        )
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        # Leaving the block is the shutdown.
    response = await asyncio.wait_for(asking, PATIENCE_S)

    if written:
        assert response.status_code == 200
        assert events_of(response) == [
            started(server_ids.made[-1], prompt_tokens([User("Name a bike part.")])),
            begins(0, "text"),
            piece(0, "text", "Half an "),
            anthropics(STOPPING, "overloaded_error"),
        ]
    else:
        assert (response.status_code, response.headers["content-type"]) == (503, JSON)
        assert response.json() == anthropics(STOPPING, "overloaded_error", of=response)
    assert model.closed.is_set()
    assert await ledger(db) == []


@pytest.mark.parametrize("script", [("Fine.",), ()], ids=["after a piece", "no piece"])
async def test_a_streamed_message_whose_row_cant_be_written_ends_with_its_error_or_its_503(
    gateway: Gateway,
    lineup: Any,
    server_ids: Any,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    script: tuple[str, ...],
) -> None:
    """The model finished, and how it ended would have been said: the row isn't there.
    After a piece, the stream's last event is the error a whole message is given for it,
    and no `message_delta`; for an answer of no piece, nothing of a stream had begun, and
    it is that 503."""
    lineup.add("standard", *(TextDelta(words) for words in script), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(
        catalog, plans=gateway.plans(catalog, session_credits=100_000, week_credits=10**6)
    )

    def cannot_write(*_args: Any, **_kwargs: Any) -> int:
        raise OperationalError("INSERT INTO usage_ledger", None, OSError("connection lost"))

    monkeypatch.setattr(UsageLimits, "record", cannot_write)

    response = await opened.message(streamed_for(QUESTION))

    if script:
        assert events_of(response) == [
            started(server_ids.made[-1], prompt_tokens([User("Name a bike part.")])),
            begins(0, "text"),
            piece(0, "text", "Fine."),
            anthropics(UNAVAILABLE, "overloaded_error"),
        ]
    else:
        assert (response.status_code, response.headers["content-type"]) == (503, JSON)
        assert response.json() == anthropics(UNAVAILABLE, "overloaded_error", of=response)
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)


@pytest.mark.parametrize("script", [("Half an ",), ()], ids=["after a piece", "before"])
async def test_a_mistake_of_actios_own_in_a_streamed_message_is_its_error_and_one_trace(
    gateway: Gateway,
    lineup: Any,
    server_ids: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
    script: tuple[str, ...],
) -> None:
    """After a piece: the stream's last event, 500's `api_error` in a failed answer's
    words, and one line of the log with its trace, by the request's id, once the response
    is over. Before one: raised by the route, as for a whole message. Never a line of the
    runner's, and nothing counted."""
    lineup.add(
        "standard",
        *(TextDelta(words) for words in script),
        RuntimeError("something of Actio's own"),
    )
    opened = await gateway.opened(lineup.catalog())

    if not script:
        with pytest.raises(RuntimeError, match="something of Actio's own"):
            await opened.message(streamed_for(QUESTION))
    else:
        response = await opened.message(streamed_for(QUESTION))
        request_id = server_ids.made[-1]
        assert events_of(response) == [
            started(request_id, prompt_tokens([User("Name a bike part.")])),
            begins(0, "text"),
            piece(0, "text", "Half an "),
            anthropics(INTERNAL, "api_error"),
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
    assert tasks_named("request-") == []


REFUSED_BEFORE = [
    "its model failed",
    "a model nobody offers",
    "reasoning of a model that can't",
    "the usage limit",
    "refused for now",
    "the key's pace",
    "its number under way",
]


@pytest.mark.parametrize("why", REFUSED_BEFORE)
async def test_before_the_first_piece_a_streamed_message_is_its_status_and_its_json(
    gateway: Gateway, lineup: Any, clock: Any, why: str
) -> None:
    """Nothing of a stream had begun: the status, Anthropic's error as JSON and the
    headers a whole message gets, never an event stream."""
    hold = asyncio.Event()
    script: list[Any] = [hold, TextDelta("Fine."), DONE] if why == "its number under way" else []
    model = lineup.add(
        "standard",
        *(script or [ProviderUnavailableError("busy")]),
        thinking=why != "reasoning of a model that can't",
    )
    catalog = lineup.catalog()
    if why == "refused for now":
        catalog.get("standard").own_wait.told(clock.now + timedelta(seconds=121))
    more: dict[str, Any] = {
        "the usage limit": {"session_credits": 10, "week_credits": 100},
        "the key's pace": {"key_requests_a_minute": 1},
        "its number under way": {"key_answers_at_once": 1},
    }.get(why, {})
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, **more))
    sent = streamed_for(
        QUESTION,
        model="zeppelin" if why == "a model nobody offers" else "standard",
        thinking={"type": "enabled"},
    )
    under_way = None
    if why == "the key's pace":
        model.script = [TextDelta("Fine."), DONE]
        assert (await opened.message()).status_code == 200
    if why == "its number under way":
        under_way = opened.messaging()
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)

    try:
        response = await opened.message(sent)
    finally:
        hold.set()
    if under_way is not None:
        assert (await asyncio.wait_for(under_way, PATIENCE_S)).status_code == 200

    expected: dict[str, tuple[int, str, str, dict[str, str]]] = {
        "its model failed": (
            503,
            "overloaded_error",
            "The model's server can't be reached, or is too busy. Try again in a moment.",
            {},
        ),
        "a model nobody offers": (404, "not_found_error", NO_SUCH_MODEL, {}),
        "reasoning of a model that can't": (400, "invalid_request_error", CANT_THINK, {}),
        "the usage limit": (
            429,
            "rate_limit_error",
            "This request alone needs more than the plan of this key's account allows in a"
            " session.",
            {"x-should-retry": "false"},
        ),
        "refused for now": (
            429,
            "rate_limit_error",
            "This model can't take this request right now: this installation has reached a"
            " limit of its models' providers. Try again in 3 minutes.",
            {"retry-after": "121", "x-should-retry": "false"},
        ),
        "the key's pace": (429, "rate_limit_error", too_fast("message"), {"retry-after": "60"}),
        "its number under way": (429, "rate_limit_error", too_many("messages"), {}),
    }
    status, kind, said, headers = expected[why]
    assert (response.status_code, response.headers["content-type"]) == (status, JSON)
    assert response.json() == anthropics(said, kind, of=response)
    for header in ("retry-after", "x-should-retry"):
        assert response.headers.get(header) == headers.get(header), header


async def test_a_streamed_message_takes_from_the_pace_and_the_number_a_chat_completion_does(
    gateway: Gateway, lineup: Any, server_ids: Any, db: AsyncSession
) -> None:
    """Two a minute and one at once: while a streamed message is under way, after its
    first piece, a chat completion of its key passes the pace and is refused for the
    number; once the message is answered, the next is refused for the pace, the two
    having taken it. Each refusal in OpenAI's form and words. The message's row of the
    ledger names its key, whose sums are one request more."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half "), hold, TextDelta("and the rest."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(
        catalog, plans=gateway.plans(catalog, key_requests_a_minute=2, key_answers_at_once=1)
    )
    [key_id] = await sums(db)

    streaming = opened.messaging(streamed_for(QUESTION))
    try:
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        request_id = server_ids.made[-1]
        while_streaming = await asyncio.wait_for(opened.asking(), PATIENCE_S)
    finally:
        hold.set()
    streamed = await asyncio.wait_for(streaming, PATIENCE_S)
    after_it = await asyncio.wait_for(opened.asking(), PATIENCE_S)

    assert streamed.status_code == 200
    assert blocks_of(events_of(streamed)) == [text("Half and the rest.")]
    assert (while_streaming.status_code, after_it.status_code) == (429, 429)
    assert while_streaming.json() == openais(
        too_many("chat completions"), kind="rate_limit_error", code="rate_limit_exceeded"
    )
    assert after_it.json() == openais(
        'This key asks faster than the plan of its account, "Developer", allows: 2 chat'
        " completions a minute. Try again in 30 seconds.",
        kind="rate_limit_error",
        code="rate_limit_exceeded",
    )
    [entry] = await ledger(db)
    assert (entry.reservation_id, entry.key_id) == (request_id, key_id)
    assert await sums(db) == {key_id: (entry.credits, 1)}


@pytest.mark.parametrize("stream", [False, None], ids=["false", "left out"])
async def test_a_message_not_asked_to_be_streamed_is_whole_as_before(
    gateway: Gateway, lineup: Any, server_ids: Any, stream: bool | None
) -> None:
    """`stream: false`, or no `stream`: the whole message, as JSON."""
    lineup.add("standard", TextDelta("A chain, "), TextDelta("and a crank."), DONE)
    opened = await gateway.opened(lineup.catalog())
    sent = asked_for(QUESTION) | ({} if stream is None else {"stream": stream})

    response = await opened.message(sent)

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == JSON
    assert response.json() == a_message(server_ids.made[-1], [text("A chain, and a crank.")])


async def test_the_log_says_nothing_of_a_streamed_messages_messages_or_its_answer(
    gateway: Gateway, lineup: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """At any level: a stream that completed, and one that broke off after its first
    words, never a word of the question, the instructions, a thought or the answer."""
    caplog.set_level(logging.DEBUG)
    model = lineup.add(
        "standard",
        ReasoningDelta("THOUGHTMARK"),
        TextDelta("ANSWERMARK"),
        Finish(FinishReason.STOP, Usage(input_tokens=-1, output_tokens=1)),
        thinking=True,
    )
    opened = await gateway.opened(lineup.catalog())
    sent = streamed_for(
        user("QUESTIONMARK"), system="SYSTEMMARK", thinking={"type": "enabled", "budget_tokens": 1}
    )

    answered = await opened.message(sent)
    model.script = [TextDelta("ANSWERMARK"), StreamInterruptedError("ANSWERMARK QUESTIONMARK")]
    broke_off = await opened.message(sent)

    assert [event["type"] for event in events_of(answered)][-1] == "message_stop"
    assert [event["type"] for event in events_of(broke_off)][-1] == "error"
    assert sum("counts that can't be right" in m for m in caplog.messages) == 1
    assert sum("the model failed (StreamInterruptedError)" in m for m in caplog.messages) == 1
    for record in caplog.records:
        written = " ".join([record.getMessage(), str(record.args), record.exc_text or ""])
        assert "MARK" not in written, record.getMessage()


async def test_the_log_names_the_key_first_and_nothing_of_the_messages_or_the_answer(
    gateway: Gateway,
    lineup: Any,
    server_ids: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """At any level, by `request <id>`: first the key that asked, at `info`, then what a
    chat completion's would say, and never a word of the question, the instructions, a
    thought or the answer."""
    caplog.set_level(logging.DEBUG)
    model = lineup.add(
        "standard",
        ReasoningDelta("THOUGHTMARK"),
        TextDelta("ANSWERMARK"),
        Finish(FinishReason.STOP, Usage(input_tokens=-1, output_tokens=1)),
        thinking=True,
    )
    opened = await gateway.opened(lineup.catalog())
    [key_id] = await sums(db)
    me = (await opened.browser.get("/api/me")).json()["id"]
    sent = asked_for(
        user("QUESTIONMARK"), system="SYSTEMMARK", thinking={"type": "enabled", "budget_tokens": 1}
    )

    answered = await opened.message(sent)
    answered_id = server_ids.made[-1]
    model.script = [TextDelta("ANSWERMARK"), StreamInterruptedError("ANSWERMARK QUESTIONMARK")]
    failed = await opened.message(sent)

    assert (answered.status_code, failed.status_code) == (200, 502)
    first = next(r for r in caplog.records if r.getMessage().startswith(f"request {answered_id}: "))
    assert (first.levelno, first.name, first.getMessage()) == (
        logging.INFO,
        "actio.api.gateway",
        f"request {answered_id}: asked with the API key {key_id}, of account {me}, for model"
        " standard",
    )
    assert sum("counts that can't be right" in m for m in caplog.messages) == 1
    assert sum("the model failed (StreamInterruptedError)" in m for m in caplog.messages) == 1
    for record in caplog.records:
        written = " ".join([record.getMessage(), str(record.args), record.exc_text or ""])
        assert "MARK" not in written, record.getMessage()


# --- A program's own tools --------------------------------------------------------------
#
# A message's model may call the tools its program offers, by a chat completion's rules,
# in Anthropic's form (ADR 0046). What the rules do, the tools shown, a call required, one
# call, calls dropped and counted, is held by the chat completion's tests, through the
# body both routes share; here, each line of the message's own form and wiring.

CALLS_DONE = Finish(FinishReason.TOOL_CALLS, Usage(input_tokens=12, output_tokens=5))
"""An answer's last event when its model called tools, with its provider's count."""
IZMIR = ToolCall("call_1", "get_weather", {"city": "İzmir", "days": [1, 2]})
"""A call as a model's client hands it on: whole, its arguments read."""
THE_TIME = ToolCall("call_2", "get_time", {})
"""A call of no arguments."""
SIGNED_IZMIR = replace(IZMIR, signature="Q2lj")
"""`IZMIR`, with the signature its model's server gave with it, as the Gemini API's do."""
CANT_CALL = "`tools`: This model can't call tools: leave `tools` out, or ask another model."
NOT_CALLED = (
    "The model didn't call a tool, as the request's `tool_choice` requires. Try again, or"
    ' send `tool_choice` as {"type": "auto"}.'
)
COUNTED = "What the model wrote was counted against this key's account."
SAME_NAME = "Two tools of this request have the same name: give each a name of its own."
CHOICE_UNNAMED = (
    "A `tool_choice` of type `tool` names the tool the model has to call: send its `name`,"
    " one of the request's tools."
)
NO_TOOL_TO_CALL = (
    "The request offers no tool, so none can be required: send its `tools`, or leave"
    " `tool_choice` out."
)
NOT_OFFERED = (
    "`tool_choice` names a tool that `tools` doesn't offer: name one of them, by its `name`."
)
RESULT_AFTER_TEXT = (
    "A tool's result comes before any text in its message: send the blocks of type"
    " `tool_result` first, then the words."
)
UNANSWERED = (
    "A tool's result is the result of a call that an earlier answer in the request made:"
    " its `tool_use_id` is the `id` of no block of type `tool_use` before it."
)
NOT_TEXT_IN_RESULT = (
    "Only text is taken in a tool's result here: send its `content` as a string, or as a"
    " list of blocks of type `text`."
)
WEATHER_QUESTION = user("Weather in İzmir?")


def with_tools(*messages: Any, **more: Any) -> dict[str, Any]:
    """A request for a message that answers `messages`, a question of the weather unless
    they are given, which offers `WEATHER` and `CLOCK`, with `more` members."""
    return asked_for(*(messages or (WEATHER_QUESTION,)), **({"tools": [WEATHER, CLOCK]} | more))


def a_call(call: ToolCall, **more: Any) -> dict[str, Any]:
    """A call, as a whole message's block of type `tool_use` says it, with `more`
    members."""
    return {
        "type": "tool_use",
        "id": call.id,
        "name": call.name,
        "input": dict(call.arguments),
        **more,
    }


def call_begins(index: int, call: ToolCall, **more: Any) -> dict[str, Any]:
    """`content_block_start` of a call's block at `index`: its input empty, and `more`
    members."""
    block = {"type": "tool_use", "id": call.id, "name": call.name, "input": {}, **more}
    return {"type": "content_block_start", "index": index, "content_block": block}


def call_input(index: int, written: str) -> dict[str, Any]:
    """`content_block_delta` of a call's block at `index`: all of its input, `written`."""
    delta = {"type": "input_json_delta", "partial_json": written}
    return {"type": "content_block_delta", "index": index, "delta": delta}


async def asked_at(opened: Opened, path: str, body: Any) -> httpx.Response:
    """Ask `path` for `body` with the account's key, and wait for the answer."""
    return await asyncio.wait_for(
        opened.program.post(path, json=body, headers=bearer(opened.key)), PATIENCE_S
    )


async def sent_as_text(opened: Opened, path: str, body: Any) -> httpx.Response:
    """Ask `path` for `body`, as Python's own `json` writes it: `NaN` and `Infinity` as
    they are, which a client's `json=` refuses to write, and half a surrogate pair as its
    escape."""
    return await asyncio.wait_for(
        opened.program.post(
            path,
            content=json.dumps(body).encode(),
            headers=bearer(opened.key) | {"content-type": JSON},
        ),
        PATIENCE_S,
    )


TOOLS_REFUSED: dict[str, tuple[dict[str, Any], str]] = {
    "one of Anthropic's own tools, beside the program's": (
        {
            "messages": [QUESTION],
            "tools": [
                WEATHER,
                {"type": "web_search_20250305", "name": "web_search", "max_uses": 5},
            ],
        },
        f"`tools[1].type`: {OTHER_TOOL}",
    ),
    "a toolset of Anthropic's, which has no name": (
        {"messages": [QUESTION], "tools": [{"type": "mcp_toolset", "mcp_server_name": "MARKER"}]},
        f"`tools[0].type`: {OTHER_TOOL}",
    ),
    "a tool of Anthropic's whose name and schema are no tool's here": (
        {
            "messages": [QUESTION],
            "tools": [
                {"type": "text_editor_20250728", "name": "MARKER!", "input_schema": "MARKER"}
            ],
        },
        f"`tools[0].type`: {OTHER_TOOL}",
    ),
    "a tool of a type nobody knows": (
        {"messages": [QUESTION], "tools": [{"type": "MARKER"}]},
        f"`tools[0].type`: {OTHER_TOOL}",
    ),
    "two tools of one name": (
        {"messages": [QUESTION], "tools": [WEATHER, CLOCK, WEATHER]},
        f"`tools[2].name`: {SAME_NAME}",
    ),
    "a choice of a type nobody knows": (
        {"messages": [QUESTION], "tools": [WEATHER], "tool_choice": {"type": "MARKER"}},
        f"`tool_choice.type`: {CHOICE_TYPE}",
    ),
    "a choice in OpenAI's form": (
        {
            "messages": [QUESTION],
            "tools": [WEATHER],
            "tool_choice": {"type": "function", "function": {"name": "get_weather"}},
        },
        f"`tool_choice.type`: {CHOICE_TYPE}",
    ),
    "a tool to call, unnamed": (
        {"messages": [QUESTION], "tools": [WEATHER], "tool_choice": {"type": "tool"}},
        f"`tool_choice.name`: {CHOICE_UNNAMED}",
    ),
    "a tool to call, named by nothing": (
        {"messages": [QUESTION], "tools": [WEATHER], "tool_choice": {"type": "tool", "name": ""}},
        f"`tool_choice.name`: {CHOICE_UNNAMED}",
    ),
    "a call required with no tools": (
        {"messages": [QUESTION], "tool_choice": {"type": "any"}},
        f"`tool_choice`: {NO_TOOL_TO_CALL}",
    ),
    "a call required with tools that are none": (
        {"messages": [QUESTION], "tools": [], "tool_choice": {"type": "any"}},
        f"`tool_choice`: {NO_TOOL_TO_CALL}",
    ),
    "a tool to call, with no tools": (
        {"messages": [QUESTION], "tool_choice": {"type": "tool", "name": "MARKER"}},
        f"`tool_choice`: {NO_TOOL_TO_CALL}",
    ),
    "a tool to call that no tool is": (
        {
            "messages": [QUESTION],
            "tools": [CLOCK],
            "tool_choice": {"type": "tool", "name": "MARKER"},
        },
        f"`tool_choice.name`: {NOT_OFFERED}",
    ),
    "a result of no call": (
        {"messages": [user([tool_result("MARKER")])]},
        f"`messages[0].content[0].tool_use_id`: {UNANSWERED}",
    ),
    "a result of a call made after it": (
        {"messages": [user([tool_result()]), assistant([tool_use()])]},
        f"`messages[0].content[0].tool_use_id`: {UNANSWERED}",
    ),
    "a result of an id matched exactly": (
        {"messages": [QUESTION, assistant([tool_use("Call_1")]), user([tool_result("call_1")])]},
        f"`messages[2].content[0].tool_use_id`: {UNANSWERED}",
    ),
    "a result after words": (
        {
            "messages": [
                QUESTION,
                assistant([tool_use()]),
                user([text("MARKER"), tool_result(content="MARKER")]),
            ]
        },
        f"`messages[2].content[1].type`: {RESULT_AFTER_TEXT}",
    ),
    "an image in a tool's result": (
        {
            "messages": [
                QUESTION,
                assistant([tool_use()]),
                user([tool_result(content=[text("MARKER"), A_PICTURE])]),
            ]
        },
        f"`messages[2].content[0].content[1].type`: {NOT_TEXT_IN_RESULT}",
    ),
    "a call in a tool's result": (
        {
            "messages": [
                QUESTION,
                assistant([tool_use()]),
                user([tool_result(content=[tool_use("MARKER")])]),
            ]
        },
        f"`messages[2].content[0].content[0].type`: {NOT_TEXT_IN_RESULT}",
    ),
    "a call in a question": (
        {"messages": [user([text("Weather?"), tool_use("MARKER", "MARKER")])]},
        f"`messages[0].content[1].type`: {NOT_TAKEN_FROM_A_QUESTION}",
    ),
    "a result in an earlier answer": (
        {"messages": [QUESTION, assistant([tool_use(), tool_result(content="MARKER")])]},
        f"`messages[1].content[1].type`: {NOT_TAKEN_FROM_AN_ANSWER}",
    ),
    "an image in an earlier answer": (
        {"messages": [QUESTION, assistant([text("Here it is."), A_PICTURE])]},
        f"`messages[1].content[1].type`: {NOT_TAKEN_FROM_AN_ANSWER}",
    ),
    "a call of a server's own tool in an earlier answer": (
        {
            "messages": [
                QUESTION,
                assistant(
                    [
                        {
                            "type": "server_tool_use",
                            "id": "srvtoolu_1",
                            "name": "web_search",
                            "input": 7,
                        }
                    ]
                ),
            ]
        },
        f"`messages[1].content[0].type`: {NOT_TAKEN_FROM_AN_ANSWER}",
    ),
    "a server's result of a form of its own in an earlier answer": (
        {
            "messages": [
                QUESTION,
                assistant(
                    [
                        {
                            "type": "web_search_tool_result",
                            "tool_use_id": 7,
                            "content": {
                                "type": "web_search_tool_result_error",
                                "error_code": "MARKER",
                            },
                        }
                    ]
                ),
            ]
        },
        f"`messages[1].content[0].type`: {NOT_TAKEN_FROM_AN_ANSWER}",
    ),
    "a call in the instructions": (
        {"messages": [QUESTION], "system": [text("Be brief."), tool_use(name="MARKER")]},
        f"`system[1].type`: {NOT_TEXT_IN_SYSTEM}",
    ),
    "a tool's result in the instructions": (
        {"messages": [QUESTION], "system": [tool_result(content="MARKER")]},
        f"`system[0].type`: {NOT_TEXT_IN_SYSTEM}",
    ),
    "a thread the server is to keep, as an SDK's tool runner asks first": (
        {"messages": [QUESTION], "tools": [WEATHER], "thread": {"type": "create"}},
        f"`thread`: {NO_THREAD}",
    ),
    "a thread to go on from, with the messages since alone, before anything else": (
        {
            "messages": [user([tool_result("MARKER")])],
            "thread": {"type": "continue", "previous_message_id": "MARKER"},
        },
        f"`thread`: {NO_THREAD}",
    ),
    "a thread of a form nobody knows": (
        {"messages": [QUESTION], "thread": "MARKER"},
        f"`thread`: {NO_THREAD}",
    ),
    "a thread that says false, which only leaving it out says here": (
        {"messages": [QUESTION], "thread": False},
        f"`thread`: {NO_THREAD}",
    ),
    "a thread of nothing": (
        {"messages": [QUESTION], "thread": {}},
        f"`thread`: {NO_THREAD}",
    ),
    "a thread, before a tool that isn't taken and a choice of no tool": (
        {
            "messages": [QUESTION],
            "thread": {"type": "continue", "previous_message_id": "MARKER"},
            "tools": [{"type": "MARKER"}],
            "tool_choice": {"type": "any"},
        },
        f"`thread`: {NO_THREAD}",
    ),
}
"""What of a program's tools, and of the blocks of calls and their results, is refused by
name, on both routes, which read a request the same way: a tool of another type, or
one of a kind nobody knows, whatever else it holds, and a block of a type a message of
its role doesn't hold, never for a member it lacks. A block of a type nobody knows is
read by its `type` and its `text` alone; a call or a result where its role holds none
has the form of its own members checked first, as anywhere (`TOOLS_OF_THE_WRONG_FORM`).
And a call in the instructions, which hold text alone. And a `thread`, which both SDKs'
tool runners send unless they are told not to: no conversation is kept here, so it is
refused before anything else of the request, whatever it says."""


@pytest.mark.parametrize("case", TOOLS_REFUSED)
@pytest.mark.parametrize("path", [COUNT, MESSAGES], ids=["counted", "asked"])
async def test_what_of_the_tools_isnt_taken_is_refused_by_name_on_both_routes(
    gateway: Gateway, lineup: Any, db: AsyncSession, path: str, case: str
) -> None:
    """A 400 in Anthropic's form whose words begin with the place, as the request wrote
    it, and say what is taken instead: never a name, an id or a text that was sent. No
    model is asked, and nothing is held or counted."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    opened = await gateway.opened(lineup.catalog())
    bits, said = TOOLS_REFUSED[case]

    response = await asked_at(opened, path, {"model": "standard", **bits})

    assert response.status_code == 400
    assert response.headers["content-type"] == JSON
    assert response.json() == anthropics(said, "invalid_request_error", of=response)
    assert "MARKER" not in response.text
    assert model.requests == []
    assert await ledger(db) == []


INSTRUCTIONS_REFUSED: dict[str, tuple[dict[str, Any], str]] = {
    "an image in a system message": (
        {"messages": [QUESTION, system_message([text("Be brief."), A_PICTURE])]},
        f"`messages[1].content[1].type`: {NOT_TAKEN_FROM_INSTRUCTIONS}",
    ),
    "a document in a system message": (
        {
            "messages": [
                system_message(
                    [{"type": "document", "source": {"type": "text", "data": "MARKER"}}]
                ),
                QUESTION,
            ]
        },
        f"`messages[0].content[0].type`: {NOT_TAKEN_FROM_INSTRUCTIONS}",
    ),
    "a thought in a system message": (
        {
            "messages": [
                QUESTION,
                assistant("A chain."),
                system_message([{"type": "thinking", "thinking": "MARKER", "signature": "c2ln"}]),
            ]
        },
        f"`messages[2].content[0].type`: {NOT_TAKEN_FROM_INSTRUCTIONS}",
    ),
    "a thought hidden from view in a system message": (
        {"messages": [QUESTION, system_message([{"type": "redacted_thinking", "data": "MARKER"}])]},
        f"`messages[1].content[0].type`: {NOT_TAKEN_FROM_INSTRUCTIONS}",
    ),
    "a call in a system message": (
        {"messages": [QUESTION, system_message([text("Be brief."), tool_use("MARKER", "MARKER")])]},
        f"`messages[1].content[1].type`: {NOT_TAKEN_FROM_INSTRUCTIONS}",
    ),
    "a result in a system message, after its call": (
        {
            "messages": [
                QUESTION,
                assistant([tool_use()]),
                system_message([tool_result(content="MARKER")]),
            ]
        },
        f"`messages[2].content[0].type`: {NOT_TAKEN_FROM_INSTRUCTIONS}",
    ),
    "a block of a type nobody knows in a system message": (
        {"messages": [QUESTION, system_message([{"type": "MARKER", "text": "MARKER"}])]},
        f"`messages[1].content[0].type`: {NOT_TAKEN_FROM_INSTRUCTIONS}",
    ),
}
"""What a message of the role `system` doesn't hold, which is anything but text, refused
by name, on both routes, in words of its own: an image, a document, a thought's, of
either kind, which no model wrote there, a call of a tool and its result, each of its
form, and a block of a type nobody knows."""


@pytest.mark.parametrize("case", INSTRUCTIONS_REFUSED)
@pytest.mark.parametrize("path", [COUNT, MESSAGES], ids=["counted", "asked"])
async def test_what_a_system_message_doesnt_hold_is_refused_by_name_on_both_routes(
    gateway: Gateway, lineup: Any, db: AsyncSession, path: str, case: str
) -> None:
    """A 400 in Anthropic's form whose words begin with the place, as the request wrote
    it, and say what such a message holds: never a name, an id or a text that was sent.
    No model is asked, and nothing is held or counted."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    opened = await gateway.opened(lineup.catalog())
    bits, said = INSTRUCTIONS_REFUSED[case]

    response = await asked_at(opened, path, {"model": "standard", **bits})

    assert response.status_code == 400
    assert response.headers["content-type"] == JSON
    assert response.json() == anthropics(said, "invalid_request_error", of=response)
    assert "MARKER" not in response.text
    assert model.requests == []
    assert await ledger(db) == []


NOTHING_SAID = (
    "The messages hold nothing but blank instructions, which are none: send a message"
    " that says something, such as a `user` message with what is asked."
)


@pytest.mark.parametrize(
    "bits",
    [
        {"messages": [system_message("")]},
        {"messages": [system_message([text(" "), text("\n")]), system_message("\t")]},
        {"messages": [system_message(" ")], "system": [text(""), text(" \n")]},
    ],
    ids=["one, empty", "two, of blank space", "one, and blank instructions beside"],
)
@pytest.mark.parametrize("path", [COUNT, MESSAGES], ids=["counted", "asked"])
async def test_messages_that_are_blank_instructions_alone_are_refused_by_name_on_both_routes(
    gateway: Gateway, lineup: Any, db: AsyncSession, path: str, bits: dict[str, Any]
) -> None:
    """A blank `system` message is no message: a request of such alone would leave
    nothing to ask a model with, which a model's request refuses to be made of, an error
    of the server's own after credits were held, and nothing to count. A 400 at
    `messages`, on both routes; no model is asked, and nothing is held or counted."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await asked_at(opened, path, {"model": "standard", **bits})

    assert response.status_code == 400
    assert response.headers["content-type"] == JSON
    assert response.json() == anthropics(
        f"`messages`: {NOTHING_SAID}", "invalid_request_error", of=response
    )
    assert model.requests == []
    assert await ledger(db) == []


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_instructions_beside_blank_system_messages_alone_are_counted_and_asked(
    gateway: Gateway, lineup: Any, stream: bool
) -> None:
    """Not refused: the request's own `system` says something, so a neutral message is
    left, the instructions alone, as a chat completion of instructions alone is asked.
    And a `system` message that says something, alone, is one too."""
    model = lineup.add("standard", TextDelta("Rome."), DONE)
    opened = await gateway.opened(lineup.catalog())

    count = await opened.count(counting(system_message(" "), system="Be brief."))
    beside = await opened.message(asked_for(system_message(""), system="Be brief.", stream=stream))
    alone = await opened.message(asked_for(system_message("Be brief."), stream=stream))

    left: list[Message] = [System("Be brief.")]
    assert count.json() == counted(*left)
    assert (beside.status_code, alone.status_code) == (200, 200)
    assert [request.messages for request in model.requests] == [left, left]


TOOLS_OF_THE_WRONG_FORM: list[tuple[dict[str, Any], str, str]] = [
    (
        {"messages": [QUESTION], "tools": [CLOCK] * 129},
        "tools",
        "List should have at most 128 items after validation, not 129",
    ),
    *(
        (
            {"messages": [QUESTION], "tools": [{"name": name}]},
            "tools[0].name",
            "String should match pattern '^[A-Za-z0-9_-]{1,64}$'",
        )
        for name in ("get weather", "x" * 65, "")
    ),
    (
        {"messages": [QUESTION], "tools": [{"type": "custom", "description": "MARKER"}]},
        "tools[0].name",
        "Field required",
    ),
    (
        {"messages": [QUESTION], "tools": [{"description": "MARKER"}]},
        "tools[0].name",
        "Field required",
    ),
    (
        {"messages": [QUESTION], "tools": [{"name": "f", "input_schema": ["MARKER"]}]},
        "tools[0].input_schema",
        "Input should be a valid dictionary",
    ),
    (
        {"messages": [QUESTION], "tools": ["MARKER"]},
        "tools[0]",
        "Input should be a valid dictionary or object to extract fields from",
    ),
    (
        {"messages": [QUESTION], "tools": [WEATHER], "tool_choice": "auto"},
        "tool_choice",
        "Input should be a valid dictionary or object to extract fields from",
    ),
    (
        {"messages": [QUESTION], "tools": [WEATHER], "tool_choice": {"name": "get_weather"}},
        "tool_choice.type",
        "Field required",
    ),
    (
        {
            "messages": [QUESTION],
            "tools": [WEATHER],
            "tool_choice": {"type": "auto", "disable_parallel_tool_use": "MARKER"},
        },
        "tool_choice.disable_parallel_tool_use",
        "Input should be a valid boolean, unable to interpret input",
    ),
    (
        {"messages": [QUESTION, assistant([{"type": "tool_use", "name": "f", "input": {}}])]},
        "messages[1].content[0].id",
        "Field required",
    ),
    (
        {"messages": [QUESTION, assistant([tool_use("")])]},
        "messages[1].content[0].id",
        "String should have at least 1 character",
    ),
    (
        {"messages": [QUESTION, assistant([tool_use(name="")])]},
        "messages[1].content[0].name",
        "String should have at least 1 character",
    ),
    (
        {"messages": [QUESTION, assistant([{"type": "tool_use", "id": "a", "name": "f"}])]},
        "messages[1].content[0].input",
        "Field required",
    ),
    (
        {"messages": [QUESTION, assistant([tool_use(given=["MARKER"])])]},
        "messages[1].content[0].input",
        "Input should be a valid dictionary",
    ),
    (
        {
            "messages": [
                QUESTION,
                assistant([tool_use()]),
                user([{"type": "tool_result", "content": "MARKER"}]),
            ]
        },
        "messages[2].content[0].tool_use_id",
        "Field required",
    ),
    (
        {"messages": [QUESTION, assistant([tool_use()]), user([tool_result("")])]},
        "messages[2].content[0].tool_use_id",
        "String should have at least 1 character",
    ),
    (
        {"messages": [QUESTION, assistant([tool_use()]), user([tool_result(content=98765)])]},
        "messages[2].content[0].content",
        "Input should be a string, or a list of blocks",
    ),
    # What an earlier answer gave beside a call, sent back: the form of each of its three
    # levels is checked, as a chat completion's is, in any message, whatever its role.
    *(
        (
            {"messages": [QUESTION, assistant([tool_use(extra_content=wrong)])]},
            "messages[1].content[0].extra_content",
            "Input should be a valid dictionary or object to extract fields from",
        )
        for wrong in ("MARKER", ["MARKER"], 7, True)
    ),
    *(
        (
            {"messages": [QUESTION, assistant([tool_use(extra_content={"google": wrong})])]},
            "messages[1].content[0].extra_content.google",
            "Input should be a valid dictionary or object to extract fields from",
        )
        for wrong in ("MARKER", ["MARKER"], 7)
    ),
    *(
        (
            {"messages": [QUESTION, assistant([tool_use(**signed(wrong))])]},
            "messages[1].content[0].extra_content.google.thought_signature",
            "Input should be a valid string",
        )
        for wrong in ({"MARKER": 1}, ["MARKER"], 7, 7.5, True)
    ),
    (
        {"messages": [user([tool_use(extra_content="MARKER")])]},
        "messages[0].content[0].extra_content",
        "Input should be a valid dictionary or object to extract fields from",
    ),
]


@pytest.mark.parametrize(("bits", "place", "said"), TOOLS_OF_THE_WRONG_FORM)
@pytest.mark.parametrize("path", [COUNT, MESSAGES], ids=["counted", "asked"])
async def test_tools_and_blocks_of_the_wrong_form_are_the_forms_400_that_says_where(
    gateway: Gateway, lineup: Any, path: str, bits: Any, place: str, said: str
) -> None:
    """Of a tool of the program's, a `tool_choice`, a call and a result, and what a call
    is sent back with beside it: in the form's words, which name the place, never what
    was sent."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await asked_at(opened, path, {"model": "standard", **bits})

    assert response.status_code == 400
    assert response.json()["error"]["message"].startswith(f"{WRONG_FORM}: `{place}`: {said}.")
    assert "MARKER" not in response.text
    assert "98765" not in response.text
    assert model.requests == []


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


def a_schema(schema: Any) -> dict[str, Any]:
    """A request's tools, one with `schema` as its input's."""
    return {"messages": [QUESTION], "tools": [{"name": "f", "input_schema": schema}]}


def an_input(given: Any) -> dict[str, Any]:
    """A request's messages, an earlier answer's call with `given` as its input among
    them."""
    return {"messages": [QUESTION, assistant([tool_use(given=given)]), user([tool_result()])]}


@pytest.mark.parametrize("path", [COUNT, MESSAGES], ids=["counted", "asked"])
@pytest.mark.parametrize(
    ("bits", "place", "said"),
    [
        *(
            (a_schema(nested(depth, {"t": number})), "tools[0].input_schema", "number")
            for depth in (0, 30)
            for number in (math.nan, math.inf, -math.inf)
        ),
        *(
            (an_input(nested(depth, {"t": number})), "messages[1].content[0].input", "number")
            for depth in (0, 30)
            for number in (math.nan, math.inf, -math.inf)
        ),
        *(
            (a_schema(deep), "tools[0].input_schema", "deep")
            for deep in (PAST_THE_BOUND, nested(5_000, {}))
        ),
        *(
            (an_input(deep), "messages[1].content[0].input", "deep")
            for deep in (PAST_THE_BOUND, nested(5_000, {}))
        ),
    ],
)
async def test_json_passed_on_that_its_text_cant_write_or_nested_too_deep_is_the_forms_400(
    gateway: Gateway, lineup: Any, db: AsyncSession, path: str, bits: Any, place: str, said: str
) -> None:
    """`NaN`, `Infinity` and `-Infinity` at any depth of a tool's schema, or of an earlier
    call's input, sent as JSON's text; one level past the bound, and 5,000, which Python
    reads: the form's 400, by a chat completion's rule (`openai_format.Schema`), never an
    error of the model's client while it writes the body, nor a 500."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    opened = await gateway.opened(lineup.catalog())
    words = {
        "number": "Input should hold JSON's numbers alone, never NaN or Infinity",
        "deep": f"Input should hold {NESTED_AT_MOST} objects and lists inside each other at"
        " the most",
    }

    response = await sent_as_text(opened, path, {"model": "standard", **bits})

    assert response.status_code == 400
    assert response.json() == anthropics(
        f"{WRONG_FORM}: `{place}`: {words[said]}.", "invalid_request_error", of=response
    )
    assert model.requests == []
    assert await ledger(db) == []


async def test_json_passed_on_at_the_bound_is_taken_whole_and_made_storable(
    gateway: Gateway, lineup: Any
) -> None:
    """`NESTED_AT_MOST` levels, a tool's schema and an earlier call's input: passed on to
    the model as they came. And half a surrogate pair and U+0000 in either, below the
    sixteen levels `Body` looks through, names of members too: U+FFFD."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())
    odd = {"description": "\ud800 and \x00", "\udc00": ["\x00"]}
    made_storable = {"description": "� and �", "�": ["�"]}
    bound = {
        "messages": [
            QUESTION,
            assistant([tool_use(given=AT_THE_BOUND)]),
            user([tool_result()]),
        ],
        "tools": [{"name": "f", "input_schema": AT_THE_BOUND}],
    }
    unstorable = {
        "messages": [
            QUESTION,
            assistant([tool_use(given=nested(30, odd))]),
            user([tool_result()]),
        ],
        "tools": [{"name": "f", "input_schema": nested(30, odd)}],
    }

    at_the_bound = await asked_at(opened, MESSAGES, {"model": "standard", **bound})
    model.script = [TextDelta("Fine."), DONE]
    storable = await sent_as_text(opened, MESSAGES, {"model": "standard", **unstorable})

    assert (at_the_bound.status_code, storable.status_code) == (200, 200), storable.text
    first, second = model.requests
    assert [tool.parameters for tool in first.tools] == [AT_THE_BOUND]
    assert first.messages[1] == Assistant(
        "", tool_calls=(ToolCall("call_1", "get_weather", AT_THE_BOUND),)
    )
    assert [tool.parameters for tool in second.tools] == [nested(30, made_storable)]
    assert second.messages[1] == Assistant(
        "", tool_calls=(ToolCall("call_1", "get_weather", nested(30, made_storable)),)
    )


async def test_the_tools_go_to_the_model_as_they_were_taken(gateway: Gateway, lineup: Any) -> None:
    """In the neutral format, in their order, each with its name, its description and its
    schema as taken, one with no schema given one of no input, its members beside them
    passed over; and nothing required of the model, which decides."""
    model = lineup.add("standard", TextDelta("Sunny."), DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(with_tools())

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.tools == (WEATHER_SPEC, CLOCK_SPEC)
    assert request.must_call is None
    assert request.messages == [User("Weather in İzmir?")]
    assert response.json()["stop_reason"] == "end_turn"


async def test_a_choice_of_none_shows_the_model_no_tools_counts_none_and_asks_nothing_of_it(
    gateway: Gateway, lineup: Any, db: AsyncSession
) -> None:
    """As a chat completion's "none": the model is sent no tools, the guess the request
    is counted by holds none, and a model that can't call tools is asked all the same,
    where the same request without the choice is refused."""
    model = lineup.add("standard", TextDelta("Fine."), Finish(FinishReason.STOP, None), tools=False)
    opened = await gateway.opened(lineup.catalog())

    shown_none = await opened.message(with_tools(tool_choice={"type": "none"}))
    refused = await opened.message(with_tools())

    assert shown_none.status_code == 200, shown_none.text
    [request] = model.requests
    assert request.tools == ()
    [entry] = await ledger(db)
    assert (entry.input_tokens, entry.estimated) == (
        prompt_tokens([User("Weather in İzmir?")]),
        True,
    )
    assert refused.status_code == 400
    assert refused.json() == anthropics(CANT_CALL, "invalid_request_error", of=refused)


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_tools_offered_to_a_model_that_cant_call_any_are_refused_in_the_words_of_tools(
    gateway: Gateway, lineup: Any, db: AsyncSession, stream: bool
) -> None:
    """A chat completion's refusal, before anything is held, in Anthropic's form, whose
    words begin with the place, `tools`: a status, never a stream."""
    model = lineup.add("standard", TextDelta("Never."), DONE, tools=False)
    catalog = lineup.catalog()
    opened = await gateway.opened(
        catalog, plans=gateway.plans(catalog, session_credits=100_000, week_credits=10**6)
    )

    response = await opened.message(with_tools(stream=stream))

    assert (response.status_code, response.headers["content-type"]) == (400, JSON)
    assert response.json() == anthropics(CANT_CALL, "invalid_request_error", of=response)
    assert model.requests == []
    assert await ledger(db) == []
    assert await opened.session() == (0, 0)


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize(
    ("choice", "required"),
    [
        ({"type": "any"}, MustCall()),
        ({"type": "tool", "name": "get_weather"}, MustCall("get_weather")),
    ],
    ids=["any", "a tool named"],
)
async def test_a_call_required_and_not_made_is_the_502_in_a_messages_words_counted_never_a_stream(
    gateway: Gateway,
    lineup: Any,
    server_ids: Any,
    db: AsyncSession,
    stream: bool,
    choice: Any,
    required: MustCall,
) -> None:
    """The call is required of the model's server, and the answer held to it: a model
    that answers in words fails the request, which says `tool_choice` as a message's
    request writes it, counted for what its model wrote, with `x-should-retry: false`,
    and nothing of the answer given, so a streamed request is the same status as JSON."""
    model = lineup.add("standard", TextDelta("Hello there."), DONE)
    opened = await gateway.opened(lineup.catalog())
    [key_id] = await sums(db)

    response = await opened.message(with_tools(tool_choice=choice, stream=stream))

    [request] = model.requests
    assert request.must_call == required
    assert (response.status_code, response.headers["content-type"]) == (502, JSON)
    assert response.headers["x-should-retry"] == "false"
    assert response.json() == anthropics(f"{NOT_CALLED} {COUNTED}", "api_error", of=response)
    assert "Hello" not in response.text
    [entry] = await ledger(db)
    assert (entry.reservation_id, entry.key_id, entry.credits) == (server_ids.made[-1], key_id, 17)


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_a_tool_named_drops_the_calls_of_other_tools(
    gateway: Gateway, lineup: Any, stream: bool
) -> None:
    """Before the named tool's call and after it: the answer holds the named one's
    alone."""
    model = lineup.add("standard", THE_TIME, IZMIR, ToolCall("call_3", "get_time", {}), CALLS_DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(
        with_tools(tool_choice={"type": "tool", "name": "get_weather"}, stream=stream)
    )

    [request] = model.requests
    assert request.must_call == MustCall("get_weather")
    content = blocks_of(events_of(response)) if stream else response.json()["content"]
    assert content == [a_call(IZMIR)]


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_one_call_at_most_keeps_the_models_first(
    gateway: Gateway, lineup: Any, stream: bool
) -> None:
    """`disable_parallel_tool_use: true`: the first call, and those after it dropped; the
    model's server isn't told."""
    model = lineup.add("standard", IZMIR, THE_TIME, CALLS_DONE)
    opened = await gateway.opened(lineup.catalog())
    choice = {"type": "auto", "disable_parallel_tool_use": True}

    response = await opened.message(with_tools(tool_choice=choice, stream=stream))

    [request] = model.requests
    assert request.must_call is None
    content = blocks_of(events_of(response)) if stream else response.json()["content"]
    assert content == [a_call(IZMIR)]


async def test_a_whole_answers_calls_are_blocks_after_what_its_model_thought_and_wrote(
    gateway: Gateway, lineup: Any, server_ids: Any
) -> None:
    """The thought, the words, then a block of type `tool_use` for each call, in the order
    made, each with the id its model's server gave it, its name and its input; and
    `stop_reason` `tool_use`."""
    lineup.add(
        "standard",
        ReasoningDelta("The weather is a tool's to say."),
        TextDelta("Let me look."),
        IZMIR,
        THE_TIME,
        CALLS_DONE,
        thinking=True,
    )
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(with_tools(thinking={"type": "adaptive"}))

    assert response.status_code == 200, response.text
    assert response.json() == a_message(
        server_ids.made[-1],
        [
            thought("The weather is a tool's to say."),
            text("Let me look."),
            a_call(IZMIR),
            a_call(THE_TIME),
        ],
        stop_reason="tool_use",
    )


async def test_an_answer_of_calls_alone_is_its_calls(
    gateway: Gateway, lineup: Any, server_ids: Any
) -> None:
    lineup.add("standard", IZMIR, CALLS_DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(with_tools())

    assert response.json() == a_message(
        server_ids.made[-1], [a_call(IZMIR)], stop_reason="tool_use"
    )


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_an_answer_cut_with_a_call_in_it_says_it_was_cut_and_holds_the_call(
    gateway: Gateway, lineup: Any, stream: bool
) -> None:
    """A cut stays a cut: `max_tokens`, never `tool_use`, with the call."""
    lineup.add(
        "standard",
        TextDelta("Let me"),
        IZMIR,
        Finish(FinishReason.LENGTH, Usage(input_tokens=12, output_tokens=5)),
    )
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(with_tools(stream=stream))

    if stream:
        events = events_of(response)
        content, reason = blocks_of(events), events[-2]["delta"]["stop_reason"]
    else:
        content, reason = response.json()["content"], response.json()["stop_reason"]
    assert content == [text("Let me"), a_call(IZMIR)]
    assert reason == "max_tokens"


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_an_answer_with_a_call_says_tool_use_whichever_word_its_server_ended_with(
    gateway: Gateway, lineup: Any, stream: bool
) -> None:
    """By whether the answer holds a call, never by its server's word alone: an ending
    recorded as `stop` beside a call, which no model client here hands on today, is
    `tool_use` all the same, since a program that reads `end_turn` runs none of the
    tools its answer calls."""
    lineup.add(
        "standard",
        TextDelta("Let me look."),
        IZMIR,
        Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=5)),
    )
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(with_tools(stream=stream))

    if stream:
        events = events_of(response)
        content, reason = blocks_of(events), events[-2]["delta"]["stop_reason"]
    else:
        content, reason = response.json()["content"], response.json()["stop_reason"]
    assert content == [text("Let me look."), a_call(IZMIR)]
    assert reason == "tool_use"


async def test_a_streamed_call_is_a_block_of_its_own_its_input_whole_in_one_delta(
    gateway: Gateway, lineup: Any, server_ids: Any, db: AsyncSession
) -> None:
    """The bytes exactly: the block of words stopped, then the call's block at the next
    place, its start with its input empty, one delta with all of it, compact and its
    characters as they are, and its stop; then `message_delta` with `tool_use`, once the
    request is recorded. Its row of the ledger is the request's."""
    lineup.add("standard", TextDelta("Let me look."), IZMIR, CALLS_DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(with_tools(stream=True))

    request_id = server_ids.made[-1]
    reads = prompt_tokens([User("Weather in İzmir?")], (WEATHER_SPEC, CLOCK_SPEC))
    assert response.status_code == 200
    assert response.text == as_sent(
        started(request_id, reads),
        begins(0, "text"),
        piece(0, "text", "Let me look."),
        stops(0),
        call_begins(1, IZMIR),
        call_input(1, '{"city":"İzmir","days":[1,2]}'),
        stops(1),
        ends("tool_use"),
        ENDED,
    )
    assert '"partial_json":"{\\"city\\":\\"İzmir\\",\\"days\\":[1,2]}"' in response.text
    assert [entry.reservation_id for entry in await ledger(db)] == [request_id]


@pytest.mark.parametrize(
    ("script", "shaped"),
    [
        (
            (IZMIR, THE_TIME),
            [
                "begin 0 tool_use",
                "piece 0",
                "stop 0",
                "begin 1 tool_use",
                "piece 1",
                "stop 1",
            ],
        ),
        (
            (ReasoningDelta("Weather first."), TextDelta("Let me "), TextDelta("look."), IZMIR),
            [
                "begin 0 thinking",
                "piece 0",
                "stop 0",
                "begin 1 text",
                "piece 1",
                "piece 1",
                "stop 1",
                "begin 2 tool_use",
                "piece 2",
                "stop 2",
            ],
        ),
        (
            (TextDelta("One."), THE_TIME, TextDelta("Two.")),
            [
                "begin 0 text",
                "piece 0",
                "stop 0",
                "begin 1 tool_use",
                "piece 1",
                "stop 1",
                "begin 2 text",
                "piece 2",
                "stop 2",
            ],
        ),
    ],
    ids=[
        "two calls, the first beginning the stream",
        "a thought, words, a call",
        "words after a call",
    ],
)
async def test_a_streams_calls_are_blocks_in_the_order_handed_on(
    gateway: Gateway, lineup: Any, script: tuple[Any, ...], shaped: list[str]
) -> None:
    """A call begins the stream when it comes first, stops the block before it, and
    words or a thought after it begin a block of their own at the next place. Of no
    arguments, its input is `{}`."""
    lineup.add("standard", *script, CALLS_DONE, thinking=True)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(with_tools(stream=True, thinking={"type": "adaptive"}))

    events = events_of(response)
    assert shape(events) == ["message_start", *shaped, "message_delta", "message_stop"]
    assert events[-2]["delta"]["stop_reason"] == "tool_use"
    inputs = [
        event["delta"]["partial_json"]
        for event in events
        if event["type"] == "content_block_delta" and event["delta"]["type"] == "input_json_delta"
    ]
    assert inputs == [
        json.dumps(dict(call.arguments), separators=(",", ":"), ensure_ascii=False)
        for call in script
        if isinstance(call, ToolCall)
    ]
    if THE_TIME in script:
        assert '"partial_json":"{}"' in response.text


async def test_a_streams_blocks_are_the_whole_answers_calls_among_them(
    gateway: Gateway, lineup: Any
) -> None:
    """A thought, words and two calls: the blocks a program makes of the stream are those
    of the same script asked whole, member for member, and so are `stop_reason` and
    `usage`."""
    lineup.add(
        "standard",
        ReasoningDelta("Two looks."),
        TextDelta("Let me look."),
        IZMIR,
        THE_TIME,
        CALLS_DONE,
        thinking=True,
    )
    opened = await gateway.opened(lineup.catalog())
    sent = with_tools(thinking={"type": "adaptive"})

    streamed = await opened.message(sent | {"stream": True})
    whole = (await opened.message(sent)).json()

    events = events_of(streamed)
    assert blocks_of(events) == whole["content"]
    assert events[-2]["delta"]["stop_reason"] == whole["stop_reason"] == "tool_use"
    assert events[-2]["usage"] == whole["usage"]


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_a_signed_call_says_its_signature_after_its_input_and_another_nothing(
    gateway: Gateway, lineup: Any, stream: bool
) -> None:
    """As a chat completion's call says it (ADR 0038): `extra_content` after `input`, in
    a whole answer's block and in the call's `content_block_start`, and nothing of the
    member, `null` or empty, on a call that has none."""
    lineup.add("standard", SIGNED_IZMIR, THE_TIME, CALLS_DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(with_tools(stream=stream))

    if stream:
        said = [
            event["content_block"]
            for event in events_of(response)
            if event["type"] == "content_block_start"
        ]
        given: list[Any] = [{}, {}]
    else:
        said = response.json()["content"]
        given = [dict(IZMIR.arguments), {}]
    assert said == [
        a_call(IZMIR, **signed("Q2lj")) | {"input": given[0]},
        a_call(THE_TIME) | {"input": given[1]},
    ]
    assert list(said[0]) == ["type", "id", "name", "input", "extra_content"]
    assert list(said[1]) == ["type", "id", "name", "input"]


async def test_an_earlier_calls_signature_and_its_results_name_go_to_the_model(
    gateway: Gateway, lineup: Any
) -> None:
    """The loop's next request: the model is sent the earlier answer's call with its
    input and the signature it came back with, and the result, named by its call's tool,
    as a chat completion's model is sent them."""
    model = lineup.add("standard", TextDelta("Sunny in İzmir."), DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await opened.message(asked_for(*LOOPED, tools=[WEATHER]))

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.messages == LOOPED_AS_SENT
    assert request.tools == (WEATHER_SPEC,)


@pytest.mark.parametrize(
    "bits",
    [
        {"tools": [WEATHER, CLOCK]},
        {"messages": list(LOOPED), "tools": [WEATHER, CLOCK]},
        {"tools": [WEATHER, CLOCK], "tool_choice": {"type": "none"}},
    ],
    ids=["with tools", "with an earlier call and its result", "with a choice of none"],
)
async def test_message_start_says_the_counts_number_for_a_request_with_tools(
    gateway: Gateway, lineup: Any, bits: dict[str, Any]
) -> None:
    """One reading of a request, for both routes: what `count_tokens` answers for it is
    what `message_start` says the model reads."""
    lineup.add("standard", TextDelta("Sunny."), DONE)
    opened = await gateway.opened(lineup.catalog())
    sent = {"model": "standard", "messages": [WEATHER_QUESTION]} | bits

    count = await opened.count(sent)
    streamed = await opened.message(sent | {"stream": True})

    [start, *_] = events_of(streamed)
    assert start["message"]["usage"]["input_tokens"] == count.json()["input_tokens"]


async def test_the_log_says_nothing_of_a_messages_tools(
    gateway: Gateway, lineup: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """No name, no description, no input, no result, no signature, at any level: a
    request that offers tools, and sends an earlier call back with its signature and its
    result, whose answer is a signed call, whole and streamed, and one whose model
    didn't call as required."""
    caplog.set_level(logging.DEBUG)
    call = ToolCall("call_1", "LOOKUPMARK", {"sku": "VALUEMARK"}, "SIGNATUREMARK")
    model = lineup.add("standard", call, CALLS_DONE)
    opened = await gateway.opened(lineup.catalog())
    tool = {
        "name": "LOOKUPMARK",
        "description": "DESCRIBEDMARK",
        "input_schema": {"type": "object", "properties": {"SCHEMAMARK": {"type": "string"}}},
    }
    sent = asked_for(
        user("QUESTIONMARK"),
        assistant([tool_use(name="LOOKUPMARK", given={"sku": "INPUTMARK"}, **signed("SENTMARK"))]),
        user([tool_result(content="RESULTMARK")]),
        tools=[tool],
    )

    whole = await opened.message(sent)
    model.script = [call, CALLS_DONE]
    streamed = await opened.message(sent | {"stream": True})
    model.script = [TextDelta("WORDSMARK"), DONE]
    not_called = await opened.message(sent | {"tool_choice": {"type": "any"}})

    assert [r.status_code for r in (whole, streamed, not_called)] == [200, 200, 502]
    assert "SIGNATUREMARK" in whole.text
    for record in caplog.records:
        written = " ".join([record.getMessage(), str(record.args), record.exc_text or ""])
        assert "MARK" not in written, record.getMessage()


# --- Errors ---------------------------------------------------------------------------


async def test_a_request_without_a_key_that_works_is_refused_in_anthropics_form(
    gateway: Gateway, lineup: Any, server_ids: Any
) -> None:
    """In the words `GET /api/key` says, with `WWW-Authenticate`, and never the key sent;
    and the request's id, made for it as it came in, before its key was looked at, in its
    header and its body (ADR 0050)."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())
    unknown = never_made()
    sent = {
        "no key": ({}, NO_KEY),
        "a key no row has": (bearer(unknown), UNKNOWN),
        "two different keys": (bearer(opened.key) | {"x-api-key": unknown}, TWO_KEYS),
    }

    for why, (headers, said) in sent.items():
        coming = server_ids.number(len(server_ids.made) + 1)
        response = await opened.program.post(COUNT, json=counting(QUESTION), headers=headers)

        assert response.status_code == 401, why
        assert response.headers["content-type"] == JSON, why
        assert response.headers["www-authenticate"] == "Bearer", why
        assert response.headers.get_list("request-id") == [str(coming)], why
        assert response.json() == anthropics(said, "authentication_error", of=response), why
        for key in (unknown, opened.key):
            assert key[12:] not in response.text, why


async def test_a_key_in_x_api_key_counts_as_one_sent_as_a_bearer(
    gateway: Gateway, lineup: Any
) -> None:
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())

    in_x_api_key = await opened.program.post(
        COUNT, json=counting(QUESTION), headers={"x-api-key": opened.key}
    )

    assert in_x_api_key.status_code == 200
    assert in_x_api_key.json() == counted(User("Name a bike part."))


async def test_a_key_whose_accounts_plan_allows_none_is_refused_in_anthropics_form(
    gateway: Gateway, lineup: Any
) -> None:
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())
    await gateway.put_on(None)  # the accounts' plan, `member`

    response = await opened.count(counting(QUESTION))

    assert response.status_code == 403
    assert response.headers["content-type"] == JSON
    assert "www-authenticate" not in response.headers
    assert response.json() == anthropics(
        'Your plan, "Member", allows no API keys.', "permission_error", of=response
    )


async def test_the_frameworks_own_404_and_405_below_the_messages_are_anthropics(
    gateway: Gateway, lineup: Any
) -> None:
    """Asked with no key: a path no route has, and a method the count doesn't take, are
    answered before any key is looked at, in the form of their path."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())

    nowhere = await opened.program.post("/v1/messages/nothing/here", json=counting(QUESTION))
    read = await opened.program.get(COUNT)

    assert nowhere.status_code == 404
    assert nowhere.headers["content-type"] == JSON
    assert nowhere.json() == anthropics("Not Found", "not_found_error", of=nowhere)
    assert read.status_code == 405
    assert read.headers["allow"] == "POST"
    assert read.headers["content-type"] == JSON
    assert read.json() == anthropics("Method Not Allowed", "invalid_request_error", of=read)


class ToysOwnMistakeError(Exception):
    """A mistake of the toy's own: no `Problem`, and nothing catches it."""


MISTAKE = "a word someone wrote: Velora"
"""The text of the toy's own mistake: the text of an exception may quote what people
wrote."""


@pytest.fixture
def toy_app() -> FastAPI:
    """A tiny app with the error formats installed, and its requests on the gateway named
    as the app's are, to raise each kind of error on demand, on the messages' paths, on
    the rest of the gateway and beside it."""
    app = FastAPI()
    problems.install(app)
    app.add_middleware(NamedRequests)

    @app.get("/v1/messages/raised/{status}")
    async def raised(status: int) -> None:
        raise Problem(
            status,
            "Something happened.",
            code="its_own",
            param="its_param",
            # A 429 names the limit that refused it, which no answer says.
            limit="key_pace" if status == 429 else None,
            window="session",
        )

    @app.get("/v1/messages/too-fast")
    async def too_fast() -> None:
        raise Problem(
            429,
            "Too fast.",
            headers={"Retry-After": "7", "x-should-retry": "false"},
            code="slow_down",
            param="speed",
            limit="key_pace",
            retry_after=7,
        )

    async def in_the_way() -> None:
        raise Problem(409, "In the way.", code="its_own", param="its_param", turn_id="t1")

    for path in ("/v1/messages", "/v1/x", "/api/x"):
        app.add_api_route(path, in_the_way)

    @app.get("/v1/messages/mistake")
    async def a_mistake() -> None:
        raise ToysOwnMistakeError(MISTAKE)

    return app


@pytest.fixture
async def toy(toy_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """A client of the toy that raises a mistake of the app's own into the test."""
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


@pytest.mark.parametrize("status", TYPES)
async def test_an_errors_type_goes_by_its_status_and_its_code_param_and_extras_never_show(
    toy: httpx.AsyncClient, status: int
) -> None:
    response = await toy.get(f"/v1/messages/raised/{status}")

    assert response.status_code == status
    assert response.headers["content-type"] == JSON
    assert response.json() == anthropics("Something happened.", TYPES[status], of=response)


async def test_a_problems_headers_go_out_in_anthropics_form_too(toy: httpx.AsyncClient) -> None:
    response = await toy.get("/v1/messages/too-fast")

    assert response.status_code == 429
    assert response.headers["retry-after"] == "7"
    assert response.headers["x-should-retry"] == "false"
    assert response.json() == anthropics("Too fast.", "rate_limit_error", of=response)


async def test_a_mistake_nobody_caught_is_a_500_in_anthropics_form_that_says_nothing_of_it(
    toy: httpx.AsyncClient, toy_as_served: httpx.AsyncClient
) -> None:
    """In the API's own words, for people, and nothing may keep it: neither the
    exception's text nor its kind, in the body or a header. And the exception still
    leaves the app after the response, for the server to log with its trace."""
    response = await toy_as_served.get("/v1/messages/mistake")

    assert response.status_code == 500
    assert response.headers["content-type"] == JSON
    assert response.headers.get_list("cache-control") == ["no-store"]
    assert response.json() == anthropics(NOT_CAUGHT, "api_error", of=response)
    for kept_out in (MISTAKE, ToysOwnMistakeError.__name__):
        assert kept_out not in response.text
        assert [value for value in response.headers.values() if kept_out in value] == []
    with pytest.raises(ToysOwnMistakeError, match=MISTAKE):
        await toy.get("/v1/messages/mistake")


async def test_the_same_problem_leaves_in_the_form_of_each_paths_surface(
    toy: httpx.AsyncClient,
) -> None:
    """Anthropic's on the messages' paths, `/v1/messages` itself among them, its words
    alone; OpenAI's on the rest of the gateway, with its code and its param; and a
    problem document beside it, with its extra members."""
    messages = await toy.get("/v1/messages")
    gateway = await toy.get("/v1/x")
    beside = await toy.get("/api/x")

    assert [r.status_code for r in (messages, gateway, beside)] == [409, 409, 409]
    assert messages.headers["content-type"] == JSON
    assert messages.json() == anthropics("In the way.", "invalid_request_error", of=messages)
    assert gateway.headers["content-type"] == JSON
    assert gateway.json() == openais(
        "In the way.", kind="invalid_request_error", code="its_own", param="its_param"
    )
    assert beside.headers["content-type"] == PROBLEM
    assert beside.json() == {
        "type": "about:blank",
        "title": "Conflict",
        "status": 409,
        "detail": "In the way.",
        "turn_id": "t1",
    }


@pytest.mark.parametrize(
    ("path", "form"),
    [
        ("/v1/messages", "anthropic"),
        ("/v1/messages/", "anthropic"),
        ("/v1/messages/count_tokens", "anthropic"),
        ("/v1/messages/count_tokens/x", "anthropic"),
        ("/v1/messagesx", "openai"),
        ("/v1/messages_x/count_tokens", "openai"),
        ("/v1/Messages/count_tokens", "openai"),
        ("/v1//messages", "openai"),
        ("/v1/models", "openai"),
        ("/v1/chat/completions", "openai"),
        ("/v1/", "openai"),
        ("/api/x", "problem"),
        ("/v10/messages", "problem"),
        ("/messages", "problem"),
        ("/v1", "problem"),
        ("//v1/messages", "problem"),
        ("/V1/messages", "problem"),
    ],
)
def test_the_paths_rule_says_which_form_a_paths_errors_have(path: str, form: str) -> None:
    """Asked as the handlers ask it: the messages' paths first, then the gateway's."""
    if problems.on_the_messages(path):
        said = "anthropic"
    else:
        said = "openai" if problems.on_the_gateway(path) else "problem"

    assert said == form
