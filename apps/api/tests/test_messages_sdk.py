"""Anthropic's official Python SDK reads the gateway's messages' paths: proof that a count
of a request's tokens, a whole message, and every error there, are in the form
Anthropic's Messages API has (ADR 0043, ADR 0044). The SDK sends its requests straight
to the app, in this process, and tries nothing twice, but where a test says otherwise.
And it reads the recorded messages of `fixtures/gateway/` (`test_gateway_fixtures.py`),
at a transport that hands it a file's bytes.

The SDK chooses its exception's class by the status alone, and reads the error's `type`
and `message` from the body's `error` member, and a request's id from the `request-id`
header, which Actio doesn't send. What the gateway answers, member by member, is
`test_messages_api.py`'s.

No key is written in this file: each is made when the test runs, through the routes,
or drawn as a key is, for one that no row has."""

import asyncio
import os
import secrets
import string
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
from anthropic import (
    APIStatusError,
    AsyncAnthropic,
    AuthenticationError,
    BadRequestError,
    GatewayTimeoutError,
    InternalServerError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    ServiceUnavailableError,
    omit,
)
from anthropic.types import Message, MessageParam, MessageTokensCount, TextBlock, ThinkingBlock
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from actio.api.rate_limits import in_words
from actio.app import create_app
from actio.catalog import Catalog
from actio.core.settings import Settings
from actio.identity import accounts
from actio.identity.passwords import Passwords
from actio_llm import (
    Assistant,
    Finish,
    FinishReason,
    LLMError,
    ProviderError,
    ReasoningDelta,
    System,
    TextDelta,
    TookTooLongError,
    Usage,
    User,
    prompt_tokens,
)

pytestmark = pytest.mark.anyio

DENIZ = {"email": "deniz@example.com", "password": "a long password"}
DEV = {"dev": {"title": "Developer", "api_keys": 2}}
"""A plan beside the tests' two, `guest` and `member`, which allow no keys: two at once."""
PACED = {"paced": {"title": "Paced", "api_keys": 2, "key_requests_a_minute": 1}}
"""One more, whose keys may each ask for one message, or chat completion, a minute."""
DONE = Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=5))


def never_made() -> str:
    """A text of a key's form that no key has: drawn now, as a key is."""
    drawn = string.ascii_letters + string.digits

    def run(length: int) -> str:
        return "".join(secrets.choice(drawn) for _ in range(length))

    return f"act_{run(8)}_{run(43)}"


@pytest.fixture(autouse=True)
def _no_settings_of_anthropics(monkeypatch: pytest.MonkeyPatch) -> None:
    """The SDK reads its own variables, such as a key, an address or headers to send:
    none of the developer's reaches the app, and every client here says its own."""
    for name in list(os.environ):
        if name.startswith("ANTHROPIC_"):
            monkeypatch.delenv(name)


@dataclass(frozen=True)
class Gateway:
    """An app that offers four models, `standard`, which says what a test scripts it to
    say, `local`, `away`, which has no server, and `throttled`, whose provider a test may
    tell to wait; and an account on `dev` that has made `key`."""

    app: FastAPI
    settings: Settings
    key: str
    db: AsyncSession
    catalog: Catalog
    models: dict[str, Any]
    sent: list[str]
    """The path of each request any of the SDK's clients sent, in order."""

    def sdk(self, key: str | None, *, retries: int = 0) -> AsyncAnthropic:
        """The SDK's async client, with `key`, or none at all, sending its requests
        straight to the app and trying a request `retries` more times: to be used in
        `async with`, which closes it."""

        async def noted(request: httpx2.Request) -> None:
            self.sent.append(request.url.path)

        return AsyncAnthropic(
            api_key=key or "unused",
            # No key: the SDK is told to send no `Authorization`, as a program that has
            # none would ask.
            default_headers=None if key else {"Authorization": omit},  # type: ignore[dict-item]
            base_url=self.settings.public_url,
            http_client=httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=self.app), event_hooks={"request": [noted]}
            ),
            max_retries=retries,
        )

    async def take_the_plan_away(self) -> None:
        """Take the account's own plan away, as `actio plan` does: it is on the
        accounts' plan, `member`, which allows no keys."""
        await accounts.put_on_plan(self.db, email=DENIZ["email"], plan=None)
        await self.db.commit()


@pytest.fixture
async def gateway(
    settings: Settings,
    migrated: str,
    passwords: Passwords,
    plans_with: Any,
    lineup: Any,
    db: AsyncSession,
) -> AsyncIterator[Gateway]:
    assert migrated == settings.database_url.get_secret_value()
    standard = lineup.add("standard", thinking=True)
    lineup.add("local")
    lineup.add("away", state="unreachable")
    lineup.add("throttled")
    catalog = lineup.catalog()
    app = create_app(
        settings,
        passwords=passwords,
        catalog=catalog,
        plans=plans_with(plans=DEV | PACED, models=lineup.names),
    )
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url=settings.public_url
        ) as browser,
    ):
        signed_up = await browser.post("/api/account", json=DENIZ)
        assert signed_up.status_code == 201, signed_up.text
        await accounts.put_on_plan(db, email=DENIZ["email"], plan="dev")
        await db.commit()
        made = await browser.post(
            "/api/keys", json={"name": "The SDK", "password": DENIZ["password"]}
        )
        assert made.status_code == 201, made.text
        yield Gateway(app, settings, made.json()["key"], db, catalog, {"standard": standard}, [])


QUESTION: list[MessageParam] = [{"role": "user", "content": "Name a bike part."}]


def read(raised: APIStatusError) -> tuple[int, str | None, str | None, str | None]:
    """What the SDK read of a refusal: its status, the error's type and words, and the
    request's id."""
    return raised.status_code, raised.type, raised.api_message, raised.request_id


async def test_the_sdk_reads_a_count_as_its_tokens_count(gateway: Gateway) -> None:
    """Its instructions and an earlier answer among them, as Actio's guess has them."""
    async with gateway.sdk(gateway.key) as sdk:
        count = await sdk.messages.count_tokens(
            model="local",
            system="Answer in one word.",
            messages=[
                {"role": "user", "content": "Name a bike part."},
                {"role": "assistant", "content": [{"type": "text", "text": "A chain."}]},
                {"role": "user", "content": "And another?"},
            ],
        )

    assert isinstance(count, MessageTokensCount)
    assert count.input_tokens == prompt_tokens(
        [
            System("Answer in one word."),
            User("Name a bike part."),
            Assistant("A chain."),
            User("And another?"),
        ]
    )


@pytest.mark.parametrize(
    ("key", "said"),
    [
        (
            None,
            "This needs an API key, sent as Authorization: Bearer followed by the key, or in"
            " x-api-key. An account makes one with POST /api/keys.",
        ),
        ("a key no row has", "This API key isn't known: it may be mistyped, or revoked."),
    ],
    ids=["no key", "a key no row has"],
)
async def test_a_request_without_a_key_that_works_is_the_sdks_authentication_error(
    gateway: Gateway, key: str | None, said: str
) -> None:
    async with gateway.sdk(never_made() if key else None) as sdk:
        with pytest.raises(AuthenticationError) as raised:
            await sdk.messages.count_tokens(model="standard", messages=QUESTION)

    assert read(raised.value) == (401, "authentication_error", said, None)


async def test_a_key_whose_plan_allows_none_is_the_sdks_permission_error(
    gateway: Gateway,
) -> None:
    await gateway.take_the_plan_away()

    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(PermissionDeniedError) as raised:
            await sdk.messages.count_tokens(model="standard", messages=QUESTION)

    assert read(raised.value) == (
        403,
        "permission_error",
        'Your plan, "Member", allows no API keys.',
        None,
    )


async def test_a_model_nobody_offers_is_the_sdks_not_found_error(gateway: Gateway) -> None:
    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(NotFoundError) as raised:
            await sdk.messages.count_tokens(model="zeppelin", messages=QUESTION)

    assert read(raised.value) == (
        404,
        "not_found_error",
        "No model is called that. GET /v1/models lists them.",
        None,
    )


@pytest.mark.parametrize(
    ("sent", "said"),
    [
        (
            {"messages": [{"role": "user", "content": 98765}]},
            "The request doesn't have the expected form: `messages[0].content`: Input should"
            " be a string, or a list of blocks.",
        ),
        (
            {
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": "image/png",
                                    "data": "UE5H",
                                },
                            }
                        ],
                    }
                ]
            },
            "`messages[0].content[0].type`: Only text is taken in a message here: send its"
            " `content` as a string, or as a list of blocks of type `text`.",
        ),
    ],
    ids=["of the wrong form", "with a block that isn't text"],
)
async def test_a_body_that_isnt_taken_is_the_sdks_bad_request_error(
    gateway: Gateway, sent: dict[str, Any], said: str
) -> None:
    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(BadRequestError) as raised:
            await sdk.messages.count_tokens(model="standard", **sent)

    assert read(raised.value) == (400, "invalid_request_error", said, None)


# --- A message ------------------------------------------------------------------------
#
# `max_tokens` is kept small: the SDK refuses, before it sends anything, a whole answer it
# reckons would take over ten minutes, from 21,334 tokens up.


async def test_the_sdk_reads_a_whole_message_as_its_message(gateway: Gateway) -> None:
    """A block of the thought, of its own type, with no signature, then a block of the
    words; why the model stopped; the tokens counted; and the model that wrote it."""
    gateway.models["standard"].script = [ReasoningDelta("Two and two."), TextDelta("Four."), DONE]

    async with gateway.sdk(gateway.key) as sdk:
        answered = await sdk.messages.create(
            model="standard",
            max_tokens=2048,
            messages=[{"role": "user", "content": "2+2?"}],
            thinking={"type": "enabled", "budget_tokens": 1024},
        )

    assert isinstance(answered, Message)
    assert answered.id.startswith("msg_")
    assert (answered.type, answered.role, answered.model) == ("message", "assistant", "standard")
    first, second = answered.content
    assert isinstance(first, ThinkingBlock)
    assert (first.thinking, first.signature) == ("Two and two.", "")
    assert isinstance(second, TextBlock)
    assert second.text == "Four."
    assert (answered.stop_reason, answered.stop_sequence) == ("end_turn", None)
    assert (
        answered.usage.input_tokens,
        answered.usage.output_tokens,
        answered.usage.cache_creation_input_tokens,
        answered.usage.cache_read_input_tokens,
    ) == (12, 5, 0, 0)


STREAM = "`stream`: An answer isn't streamed here: leave `stream` out, or send false."
NO_TOOLS = (
    "`tools`: A model isn't offered tools at `/v1/messages`: leave `tools` out, or send it"
    " empty. `POST /v1/chat/completions` takes them."
)


@pytest.mark.parametrize(
    ("asked", "raised_as", "status", "kind", "said"),
    [
        ({"stream": True}, BadRequestError, 400, "invalid_request_error", STREAM),
        (
            {"tools": [{"name": "get_weather", "input_schema": {"type": "object"}}]},
            BadRequestError,
            400,
            "invalid_request_error",
            NO_TOOLS,
        ),
        (
            {"model": "zeppelin"},
            NotFoundError,
            404,
            "not_found_error",
            "No model is called that. GET /v1/models lists them.",
        ),
        (
            {"model": "away"},
            ServiceUnavailableError,
            503,
            "overloaded_error",
            "This model's server can't be reached.",
        ),
    ],
    ids=["a stream", "tools", "a model nobody offers", "a model that isn't ready"],
)
async def test_a_message_refused_is_the_sdks_error_of_its_status(
    gateway: Gateway,
    asked: Any,
    raised_as: type[APIStatusError],
    status: int,
    kind: str,
    said: str,
) -> None:
    """Each its class, with its type and its words, and no request's id. A message asked
    to be streamed is refused before any of it is, as a status."""
    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(raised_as) as raised:
            await sdk.messages.create(
                **{"model": "standard", "max_tokens": 64, "messages": QUESTION} | asked
            )

    assert type(raised.value) is raised_as
    assert read(raised.value) == (status, kind, said, None)
    assert gateway.models["standard"].requests == []


@pytest.mark.parametrize(
    ("error", "raised_as", "status", "kind", "said"),
    [
        (
            ProviderError("broken"),
            InternalServerError,
            502,
            "api_error",
            "The model's server failed.",
        ),
        (
            TookTooLongError("slow"),
            GatewayTimeoutError,
            504,
            "timeout_error",
            "The model took too long, and wrote no answer.",
        ),
    ],
    ids=["its server failed", "it took too long"],
)
async def test_a_model_that_failed_is_the_sdks_error_of_its_status(
    gateway: Gateway,
    error: LLMError,
    raised_as: type[APIStatusError],
    status: int,
    kind: str,
    said: str,
) -> None:
    gateway.models["standard"].script = [error]

    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(raised_as) as raised:
            await sdk.messages.create(model="standard", max_tokens=64, messages=QUESTION)

    assert type(raised.value) is raised_as
    assert read(raised.value) == (status, kind, said, None)


async def test_a_key_that_asks_faster_than_its_pace_is_the_sdks_rate_limit_error(
    gateway: Gateway,
) -> None:
    """In the words of messages, and `retry-after` among the response's headers, which
    the SDK waits out by itself when it tries again: here it tries nothing twice. The app
    reads the real clock, so the wait is whatever is left of the minute."""
    await accounts.put_on_plan(gateway.db, email=DENIZ["email"], plan="paced")
    await gateway.db.commit()
    gateway.models["standard"].script = [TextDelta("Fine."), DONE]

    async with gateway.sdk(gateway.key) as sdk:
        await sdk.messages.create(model="standard", max_tokens=64, messages=QUESTION)
        with pytest.raises(RateLimitError) as raised:
            await sdk.messages.create(model="standard", max_tokens=64, messages=QUESTION)

    wait = int(raised.value.response.headers["retry-after"])
    assert 1 <= wait <= 60
    assert read(raised.value) == (
        429,
        "rate_limit_error",
        'This key asks faster than the plan of its account, "Paced", allows: 1 message a'
        f" minute. Try again in {in_words(wait)}.",
        None,
    )
    assert len(gateway.models["standard"].requests) == 1


async def test_with_its_own_retries_the_sdk_asks_a_long_refusal_for_now_once(
    gateway: Gateway,
) -> None:
    """The SDK waits out any `Retry-After` by itself, however long, unless told not to:
    a refusal for now longer than two minutes says `x-should-retry: false`, and it asks
    once. With a time limit: an SDK that waited it out would sleep for five minutes."""
    gateway.catalog.get("throttled").own_wait.told(datetime.now(UTC) + timedelta(minutes=5))

    async with gateway.sdk(gateway.key, retries=2) as sdk:
        with pytest.raises(RateLimitError) as raised:
            await asyncio.wait_for(
                sdk.messages.create(model="throttled", max_tokens=64, messages=QUESTION), 5
            )

    assert raised.value.response.headers["x-should-retry"] == "false"
    assert int(raised.value.response.headers["retry-after"]) > 120
    assert gateway.sent == ["/v1/messages"]


# --- The recorded messages ------------------------------------------------------------

RECORDED = Path(__file__).parent / "fixtures" / "gateway"
"""Recorded by `test_gateway_fixtures.py`."""


def replaying(name: str) -> AsyncAnthropic:
    """The SDK, given the recorded file `name` for whatever it asks: no app, and no key
    of anyone's."""
    content = (RECORDED / name).read_bytes()

    def answer(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, headers={"content-type": "application/json"}, content=content)

    return AsyncAnthropic(
        api_key="nobody's",
        base_url="http://actio.test",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(answer)),
        max_retries=0,
    )


@pytest.mark.parametrize(
    ("name", "blocks"),
    [
        ("message.json", [("text", "A chain, a crank and a saddle.")]),
        ("message_thought.json", [("thinking", "Two and two."), ("text", "Four.")]),
    ],
)
async def test_the_sdk_reads_each_recorded_message_as_it_was_meant(
    name: str, blocks: list[tuple[str, str]]
) -> None:
    """Each block as its own class, in its order, a thought's signature empty; why the
    model stopped; and the tokens counted."""
    async with replaying(name) as sdk:
        answered = await sdk.messages.create(model="standard", max_tokens=64, messages=QUESTION)

    assert isinstance(answered, Message)
    assert answered.id.startswith("msg_")
    read_blocks: list[tuple[str, str]] = []
    for block in answered.content:
        if isinstance(block, ThinkingBlock):
            assert block.signature == ""
            read_blocks.append(("thinking", block.thinking))
        else:
            assert isinstance(block, TextBlock)
            read_blocks.append(("text", block.text))
    assert read_blocks == blocks
    assert (answered.model, answered.stop_reason, answered.stop_sequence) == (
        "standard",
        "end_turn",
        None,
    )
    assert answered.usage.to_dict() == {
        "input_tokens": 12,
        "output_tokens": 5,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
    }
