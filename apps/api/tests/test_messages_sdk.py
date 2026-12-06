"""Anthropic's official Python SDK reads the gateway's messages' paths: proof that a count
of a request's tokens, a message, whole and streamed, its calls of a program's tools and
the loop they make, and every error there, are in the form Anthropic's Messages API has
(ADR 0043, ADR 0044, ADR 0045, ADR 0046), and so are the headers that say a key's pace
(ADR 0048), beside which a program reads its account's usage (ADR 0049). The SDK sends
its requests straight to the
app, in this process, and tries nothing twice, but where a test says otherwise. And it
reads the recorded messages of `fixtures/gateway/`, whole and streamed
(`test_gateway_fixtures.py`), at a transport that hands it a file's bytes.

The SDK chooses its exception's class by the status alone, and reads the error's `type`
and `message` from the body's `error` member, and a request's id from the `request-id`
header, which every answer here says (ADR 0050): the app makes its ids from 1
(`server_ids`), so a test knows a request's beforehand. What the gateway answers, member
by member, is `test_messages_api.py`'s.

No key is written in this file: each is made when the test runs, through the routes,
or drawn as a key is, for one that no row has."""

import asyncio
import math
import os
import secrets
import string
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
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
    beta_async_tool,
    omit,
)
from anthropic.types import (
    Message,
    MessageParam,
    MessageTokensCount,
    TextBlock,
    ThinkingBlock,
    ToolParam,
    ToolUseBlock,
)
from anthropic.types.beta import BetaMessageParam
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from actio.api.dependencies import get_new_id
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
    StreamInterruptedError,
    System,
    TextDelta,
    TookTooLongError,
    ToolCall,
    ToolResult,
    ToolSpec,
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
METERED = {
    "metered": {
        "title": "Metered",
        "api_keys": 2,
        "session_credits": 1_000,
        "week_credits": 10_000,
    }
}
"""And one with a thousand credits a session and ten thousand a week, a credit a token."""
DONE = Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=5))
BROKE_OFF = (
    "The answer broke off: nothing more of it came from the model's server. Try again in a moment."
)
STOPPING = "This server is stopping, and the answer wasn't finished. Try again in a moment."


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
    ids: Any
    """The ids the app makes, from 1 (`server_ids`): a request on the gateway is named by
    the next as it comes in, and a key made by one."""

    def coming(self) -> str:
        """The id the next request on the gateway is named by, as its answer says it."""
        return str(self.ids.number(len(self.ids.made) + 1))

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
    server_ids: Any,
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
        plans=plans_with(plans=DEV | PACED | METERED, models=lineup.names),
    )
    # So that a test knows a request's id beforehand.
    app.dependency_overrides[get_new_id] = lambda: server_ids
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
        yield Gateway(
            app, settings, made.json()["key"], db, catalog, {"standard": standard}, [], server_ids
        )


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
    named = gateway.coming()
    async with gateway.sdk(never_made() if key else None) as sdk:
        with pytest.raises(AuthenticationError) as raised:
            await sdk.messages.count_tokens(model="standard", messages=QUESTION)

    assert read(raised.value) == (401, "authentication_error", said, named)


async def test_a_key_whose_plan_allows_none_is_the_sdks_permission_error(
    gateway: Gateway,
) -> None:
    await gateway.take_the_plan_away()
    named = gateway.coming()

    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(PermissionDeniedError) as raised:
            await sdk.messages.count_tokens(model="standard", messages=QUESTION)

    assert read(raised.value) == (
        403,
        "permission_error",
        'Your plan, "Member", allows no API keys.',
        named,
    )


async def test_a_model_nobody_offers_is_the_sdks_not_found_error(gateway: Gateway) -> None:
    named = gateway.coming()
    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(NotFoundError) as raised:
            await sdk.messages.count_tokens(model="zeppelin", messages=QUESTION)

    assert read(raised.value) == (
        404,
        "not_found_error",
        "No model is called that. GET /v1/models lists them.",
        named,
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
            "`messages[0].content[0].type`: A `user` message here holds blocks of type"
            " `text`, and of type `tool_result` for the result of an earlier answer's call:"
            " send its `content` as a string, or as a list of such blocks.",
        ),
    ],
    ids=["of the wrong form", "with a block that isn't taken"],
)
async def test_a_body_that_isnt_taken_is_the_sdks_bad_request_error(
    gateway: Gateway, sent: dict[str, Any], said: str
) -> None:
    named = gateway.coming()
    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(BadRequestError) as raised:
            await sdk.messages.count_tokens(model="standard", **sent)

    assert read(raised.value) == (400, "invalid_request_error", said, named)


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


async def test_the_sdk_reads_each_answers_request_id_as_the_test_knew_it(
    gateway: Gateway,
) -> None:
    """A count's and a whole message's `_request_id`, which the SDK reads from the
    `request-id` header, each the id its request was named by as it came in, the next of
    the app's, which a message's own `id` ends with (ADR 0050)."""
    gateway.models["standard"].script = [TextDelta("Four."), DONE]

    async with gateway.sdk(gateway.key) as sdk:
        counted_as = gateway.coming()
        count = await sdk.messages.count_tokens(model="standard", messages=QUESTION)
        asked_as = gateway.coming()
        answered = await sdk.messages.create(model="standard", max_tokens=64, messages=QUESTION)

    assert (count._request_id, answered._request_id) == (counted_as, asked_as)
    assert counted_as != asked_as
    assert answered.id == f"msg_{asked_as}"


async def test_the_sdk_sends_instructions_among_the_messages_and_the_model_has_them_there(
    gateway: Gateway,
) -> None:
    """A message of the role `system`, as the SDK's types write one (`SystemMessageParam`),
    of a string and of text blocks, beside the request's own `system`: the count takes
    it, and the model is asked with each instruction at its place, which its client joins
    (ADR 0047)."""
    gateway.models["standard"].script = [TextDelta("Rome."), DONE]
    messages: list[MessageParam] = [
        {"role": "user", "content": "The capital of France?"},
        {"role": "assistant", "content": "Paris."},
        {"role": "system", "content": "Answer in one word."},
        {"role": "user", "content": "And of Italy?"},
        {"role": "system", "content": [{"type": "text", "text": "End with KIWI."}]},
    ]

    async with gateway.sdk(gateway.key) as sdk:
        count = await sdk.messages.count_tokens(
            model="standard", system="Be brief.", messages=messages
        )
        answered = await sdk.messages.create(
            model="standard", max_tokens=64, system="Be brief.", messages=messages
        )

    [said] = answered.content
    assert isinstance(said, TextBlock)
    assert said.text == "Rome."
    [asked] = gateway.models["standard"].requests
    assert asked.messages == [
        System("Be brief."),
        User("The capital of France?"),
        Assistant("Paris."),
        System("Answer in one word."),
        User("And of Italy?"),
        System("End with KIWI."),
    ]
    assert count.input_tokens == prompt_tokens(asked.messages)


OTHER_TOOL = (
    "`tools[0].type`: Only a tool the program runs is offered to a model here, of type"
    " `custom` or with no type: Anthropic's own tools, which its servers run or define,"
    " aren't."
)


@pytest.mark.parametrize(
    ("asked", "raised_as", "status", "kind", "said"),
    [
        (
            {"tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 5}]},
            BadRequestError,
            400,
            "invalid_request_error",
            OTHER_TOOL,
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
    ids=["one of Anthropic's own tools", "a model nobody offers", "a model that isn't ready"],
)
@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_a_message_refused_is_the_sdks_error_of_its_status(
    gateway: Gateway,
    asked: Any,
    raised_as: type[APIStatusError],
    status: int,
    kind: str,
    said: str,
    stream: bool,
) -> None:
    """Each its class, with its type and its words, and its request's id; and asked to be
    streamed, the same, since nothing of a stream had begun."""
    named = gateway.coming()
    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(raised_as) as raised:
            await sdk.messages.create(
                **{"model": "standard", "max_tokens": 64, "messages": QUESTION}
                | asked
                | ({"stream": True} if stream else {})
            )

    assert type(raised.value) is raised_as
    assert read(raised.value) == (status, kind, said, named)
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
    named = gateway.coming()

    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(raised_as) as raised:
            await sdk.messages.create(model="standard", max_tokens=64, messages=QUESTION)

    assert type(raised.value) is raised_as
    assert read(raised.value) == (status, kind, said, named)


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
        named = gateway.coming()
        with pytest.raises(RateLimitError) as raised:
            await sdk.messages.create(model="standard", max_tokens=64, messages=QUESTION)

    wait = int(raised.value.response.headers["retry-after"])
    assert 1 <= wait <= 60
    assert read(raised.value) == (
        429,
        "rate_limit_error",
        'This key asks faster than the plan of its account, "Paced", allows: 1 message a'
        f" minute. Try again in {in_words(wait)}.",
        named,
    )
    assert len(gateway.models["standard"].requests) == 1


async def test_a_program_reads_its_keys_pace_from_the_raw_response_and_the_refusal(
    gateway: Gateway,
) -> None:
    """The SDK reads none of Anthropic's three headers of a pace itself: a program reads
    them from the response, as its raw response gives them, and from a refusal's. One a
    minute: the answer leaves none, and the bucket is full again a minute after it, said
    in RFC 3339, in UTC and at whole seconds, rounded up; the refusal says none, and its
    wait in milliseconds too, which the SDK waits out first when it tries again. The app
    reads the real clock: the moment is held between those around the request."""
    await accounts.put_on_plan(gateway.db, email=DENIZ["email"], plan="paced")
    await gateway.db.commit()
    gateway.models["standard"].script = [TextDelta("Fine."), DONE]

    async with gateway.sdk(gateway.key) as sdk:
        before = datetime.now(UTC)
        raw = await sdk.messages.with_raw_response.create(
            model="standard", max_tokens=64, messages=QUESTION
        )
        after = datetime.now(UTC)
        answered = await raw.parse()
        with pytest.raises(RateLimitError) as raised:
            await sdk.messages.create(model="standard", max_tokens=64, messages=QUESTION)

    assert answered.content == [TextBlock(type="text", text="Fine.")]
    said = [raw.headers[f"anthropic-ratelimit-requests-{name}"] for name in RATE_LIMIT]
    assert said[:2] == ["1", "0"]
    full_again = datetime.strptime(said[2], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    whole_minute = timedelta(minutes=1)
    assert before.replace(microsecond=0) + whole_minute <= full_again
    assert full_again <= after.replace(microsecond=0) + whole_minute + timedelta(seconds=1)
    refused = raised.value.response.headers
    wait_ms = int(refused["retry-after-ms"])
    assert 0 < wait_ms <= 60_000
    assert int(refused["retry-after"]) == math.ceil(wait_ms / 1_000)
    assert [refused[f"anthropic-ratelimit-requests-{name}"] for name in RATE_LIMIT] == [
        "1",
        "0",
        said[2],
    ]
    assert not [name for name in refused if name.startswith("x-ratelimit-")]


RATE_LIMIT = ("limit", "remaining", "reset")
"""What Anthropic's headers of a pace of requests say, each in one of its own."""


async def test_a_program_reads_its_accounts_usage_from_the_raw_response(
    gateway: Gateway,
) -> None:
    """The SDK reads none of the gateway's headers of the account's usage itself: a
    program reads them from the response, as its raw response gives them, by the names a
    chat completion's says them in (ADR 0049). On `metered`, a thousand credits a session
    and ten thousand a week, and the message cost 17. The app reads the real clock: the
    session the request opened starts over five hours after it, at a whole second, held
    between the moments around the request, and the week at a Monday's start within the
    next seven days."""
    await accounts.put_on_plan(gateway.db, email=DENIZ["email"], plan="metered")
    await gateway.db.commit()
    gateway.models["standard"].script = [TextDelta("Fine."), DONE]

    async with gateway.sdk(gateway.key) as sdk:
        before = datetime.now(UTC)
        raw = await sdk.messages.with_raw_response.create(
            model="standard", max_tokens=64, messages=QUESTION
        )
        after = datetime.now(UTC)
        answered = await raw.parse()

    assert answered.content == [TextBlock(type="text", text="Fine.")]
    said = [
        raw.headers[f"x-usage-{name}"]
        for name in ("session-limit", "session-remaining", "week-limit", "week-remaining", "cost")
    ]
    assert said == ["1000", "983", "10000", "9983", "17"]
    five_hours = timedelta(hours=5)
    session_ends = moment(raw.headers["x-usage-session-reset"])
    assert before.replace(microsecond=0) + five_hours <= session_ends
    assert session_ends <= after.replace(microsecond=0) + five_hours + timedelta(seconds=1)
    week_ends = moment(raw.headers["x-usage-week-reset"])
    assert (week_ends.weekday(), week_ends.time()) == (0, time(0))
    assert after < week_ends <= before + timedelta(days=7)


def moment(said: str) -> datetime:
    """A moment as a header of the gateway's says it, in RFC 3339, at whole seconds."""
    return datetime.strptime(said, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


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


# --- A message, streamed --------------------------------------------------------------

TWO_AND_TWO: list[MessageParam] = [{"role": "user", "content": "2+2?"}]
THINKING: Any = {"type": "enabled", "budget_tokens": 1024}


def answers(message: Message) -> dict[str, Any]:
    """What the gateway answers of a message, member by member, as the SDK read it: its
    other members, such as `stop_details`, are the SDK's own, which its helper sets to
    `None` and a whole message leaves unset."""
    return message.model_dump(
        include={
            "id",
            "type",
            "role",
            "model",
            "content",
            "stop_reason",
            "stop_sequence",
            "usage",
        }
    )


async def test_the_sdk_reads_a_streamed_message_event_by_event(gateway: Gateway) -> None:
    """`create(stream=True)`: the first event says the model that writes and the guess at
    what it reads, which the count says, and nothing else counted; each piece is a delta
    of its block, a block for the thought and one for the words; and the last two say why
    the model stopped and what was counted."""
    gateway.models["standard"].script = [
        ReasoningDelta("Two and two."),
        TextDelta("Fo"),
        TextDelta("ur."),
        DONE,
    ]

    async with gateway.sdk(gateway.key) as sdk:
        events = [
            event
            async for event in await sdk.messages.create(
                model="standard",
                max_tokens=2048,
                messages=TWO_AND_TWO,
                thinking=THINKING,
                stream=True,
            )
        ]
        count = await sdk.messages.count_tokens(model="standard", messages=TWO_AND_TWO)

    assert [event.type for event in events] == [
        "message_start",
        "content_block_start",
        "content_block_delta",
        "content_block_stop",
        "content_block_start",
        "content_block_delta",
        "content_block_delta",
        "content_block_stop",
        "message_delta",
        "message_stop",
    ]
    start, *_, said, _ = events
    assert start.type == "message_start"
    assert start.message.model == "standard"
    assert start.message.usage.to_dict() == {
        "input_tokens": count.input_tokens,
        "output_tokens": 0,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
    }
    deltas = [
        (event.index, event.delta.to_dict())
        for event in events
        if event.type == "content_block_delta"
    ]
    assert deltas == [
        (0, {"type": "thinking_delta", "thinking": "Two and two."}),
        (1, {"type": "text_delta", "text": "Fo"}),
        (1, {"type": "text_delta", "text": "ur."}),
    ]
    assert said.type == "message_delta"
    assert (said.delta.stop_reason, said.delta.stop_sequence) == ("end_turn", None)
    assert said.usage.to_dict() == {
        "input_tokens": 12,
        "output_tokens": 5,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
    }


async def test_the_sdks_helper_ends_with_the_message_the_same_answer_asked_whole_is(
    gateway: Gateway,
) -> None:
    """`stream()`, whose final message, member for member, is the one the same script
    asked whole gives, but for the request's own id: its blocks, `stop_reason`,
    `stop_sequence`, `model` and `usage`."""
    gateway.models["standard"].script = [
        ReasoningDelta("Two and "),
        ReasoningDelta("two."),
        TextDelta("Four."),
        ReasoningDelta("Or is it?"),
        TextDelta(" Yes."),
        DONE,
    ]
    asked: Any = {
        "model": "standard",
        "max_tokens": 2048,
        "messages": TWO_AND_TWO,
        "thinking": THINKING,
    }

    async with gateway.sdk(gateway.key) as sdk:
        async with sdk.messages.stream(**asked) as stream:
            final = await stream.get_final_message()
        whole = await sdk.messages.create(**asked)

    assert isinstance(final, Message)
    assert final.id != whole.id
    assert answers(final) | {"id": whole.id} == answers(whole)
    assert [block.type for block in final.content] == ["thinking", "text", "thinking", "text"]


async def test_a_streamed_message_that_breaks_off_is_the_sdks_status_error_with_200(
    gateway: Gateway,
) -> None:
    """After the words that came, the stream's last event: raised as the SDK's
    `APIStatusError`, with the status the stream had, the error's type and its words, and
    the request's id, which the SDK reads from the stream's header, the event saying
    none."""
    gateway.models["standard"].script = [TextDelta("Half an "), StreamInterruptedError("cut")]
    words = ""
    named = gateway.coming()

    async def streamed() -> None:
        nonlocal words
        async with gateway.sdk(gateway.key) as sdk:
            async for event in await sdk.messages.create(
                model="standard", max_tokens=64, messages=QUESTION, stream=True
            ):
                if event.type == "content_block_delta" and event.delta.type == "text_delta":
                    words += event.delta.text

    with pytest.raises(APIStatusError) as raised:
        await streamed()

    assert words == "Half an "
    assert type(raised.value) is APIStatusError
    assert read(raised.value) == (200, "api_error", BROKE_OFF, named)


# --- A program's own tools ------------------------------------------------------------

WEATHER: ToolParam = {
    "name": "get_weather",
    "description": "The weather in a city, now.",
    "input_schema": {
        "type": "object",
        "properties": {"city": {"type": "string"}},
        "required": ["city"],
    },
}
WEATHER_SPEC = ToolSpec(
    "get_weather",
    "The weather in a city, now.",
    {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]},
)
"""`WEATHER`, as the model is offered it, in the neutral format."""
WEATHER_QUESTION: list[MessageParam] = [{"role": "user", "content": "Weather in Izmir?"}]
CALLS_DONE = Finish(FinishReason.TOOL_CALLS, Usage(input_tokens=12, output_tokens=5))


@pytest.mark.parametrize("helper", [False, True], ids=["whole", "by the stream helper"])
async def test_the_sdk_runs_a_programs_loop_of_tools_through_the_gateway(
    gateway: Gateway, helper: bool
) -> None:
    """Tools offered; the model's call read as the SDK's `ToolUseBlock`, its signature
    kept beside it; the answer sent back as the SDK writes it, with the tool's result;
    and the next answer read. The model is sent the call back with its signature, and
    the result named by the call's tool (ADR 0046)."""
    standard = gateway.models["standard"]
    standard.script = [ToolCall("call_1", "get_weather", {"city": "Izmir"}, "Q2lj"), CALLS_DONE]

    async with gateway.sdk(gateway.key) as sdk:
        called: Message
        if helper:
            async with sdk.messages.stream(
                model="standard", max_tokens=64, messages=WEATHER_QUESTION, tools=[WEATHER]
            ) as stream:
                called = await stream.get_final_message()
        else:
            called = await sdk.messages.create(
                model="standard", max_tokens=64, messages=WEATHER_QUESTION, tools=[WEATHER]
            )
        [block] = called.content
        assert isinstance(block, ToolUseBlock)
        standard.script = [TextDelta("Sunny in Izmir."), DONE]
        answered = await sdk.messages.create(
            model="standard",
            max_tokens=64,
            tools=[WEATHER],
            messages=[
                *WEATHER_QUESTION,
                {"role": "assistant", "content": called.content},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": "Sunny, 18 degrees.",
                        }
                    ],
                },
            ],
        )

    assert called.stop_reason == "tool_use"
    assert (block.id, block.name, block.input) == ("call_1", "get_weather", {"city": "Izmir"})
    assert block.model_extra == {"extra_content": {"google": {"thought_signature": "Q2lj"}}}
    [said] = answered.content
    assert isinstance(said, TextBlock)
    assert (said.text, answered.stop_reason) == ("Sunny in Izmir.", "end_turn")
    first, second = standard.requests
    assert first.tools == second.tools == (WEATHER_SPEC,)
    assert second.messages == [
        User("Weather in Izmir?"),
        Assistant("", tool_calls=(ToolCall("call_1", "get_weather", {"city": "Izmir"}, "Q2lj"),)),
        ToolResult("call_1", "get_weather", "Sunny, 18 degrees."),
    ]


NO_THREAD = (
    "`thread`: No conversation is kept here between requests: leave `thread` out, and send"
    " every message of the conversation with each request. An SDK's tool runner does so"
    " when it is created with its `thread` as false."
)
RUNNERS_QUESTION: list[BetaMessageParam] = [{"role": "user", "content": "Weather in Izmir?"}]
"""`WEATHER_QUESTION`, as the SDK's tool runner types its messages."""


async def test_the_sdks_tool_runner_is_refused_for_its_thread_before_it_runs_a_tool(
    gateway: Gateway,
) -> None:
    """The SDK's own tool runner keeps its conversation on the server unless it is told
    not to: its first request asks for a `thread`, and each later one sends the messages
    since the last answer alone. Nothing is kept here, so the first request is refused
    by name, in words that say what to do, before a model was asked or a tool ran."""
    ran: list[str] = []

    @beta_async_tool
    async def get_weather(city: str) -> str:
        """The weather in a city, now."""
        ran.append(city)
        return "Sunny, 18 degrees."

    standard = gateway.models["standard"]
    standard.script = [ToolCall("call_1", "get_weather", {"city": "Izmir"}), CALLS_DONE]
    named = gateway.coming()

    async with gateway.sdk(gateway.key) as sdk:
        runner = sdk.beta.messages.tool_runner(
            model="standard", max_tokens=64, tools=[get_weather], messages=RUNNERS_QUESTION
        )
        with pytest.raises(BadRequestError) as raised:
            async for _ in runner:
                pass

    assert read(raised.value) == (400, "invalid_request_error", NO_THREAD, named)
    assert ran == []
    assert standard.requests == []


async def test_the_sdks_tool_runner_runs_its_loop_once_it_is_created_without_a_thread(
    gateway: Gateway,
) -> None:
    """With `thread=False` the runner sends every message with each request, as the
    gateway takes them: the model's call, the tool run by the runner, its result sent
    back after the answer that called it, and the next answer."""
    ran: list[str] = []

    @beta_async_tool
    async def get_weather(city: str) -> str:
        """The weather in a city, now."""
        ran.append(city)
        return "Sunny, 18 degrees."

    standard = gateway.models["standard"]
    standard.script = [ToolCall("call_1", "get_weather", {"city": "Izmir"}), CALLS_DONE]

    answers: list[Any] = []
    async with gateway.sdk(gateway.key) as sdk:
        runner = sdk.beta.messages.tool_runner(
            model="standard",
            max_tokens=64,
            tools=[get_weather],
            messages=RUNNERS_QUESTION,
            thread=False,
        )
        async for answered in runner:
            answers.append((answered.stop_reason, [block.type for block in answered.content]))
            standard.script = [TextDelta("Sunny in Izmir."), DONE]

    assert answers == [("tool_use", ["tool_use"]), ("end_turn", ["text"])]
    assert ran == ["Izmir"]
    first, second = standard.requests
    assert [tool.name for tool in first.tools] == [tool.name for tool in second.tools]
    assert [tool.name for tool in second.tools] == ["get_weather"]
    assert second.messages == [
        User("Weather in Izmir?"),
        Assistant("", tool_calls=(ToolCall("call_1", "get_weather", {"city": "Izmir"}),)),
        ToolResult("call_1", "get_weather", "Sunny, 18 degrees."),
    ]


async def test_a_call_required_and_not_made_is_the_sdks_internal_server_error_asked_once(
    gateway: Gateway,
) -> None:
    """The 502 of a call required and not made, in a message's words: the SDK's
    `InternalServerError`, which it would try twice more by itself, but for
    `x-should-retry: false`."""
    gateway.models["standard"].script = [TextDelta("Hello."), DONE]
    named = gateway.coming()

    async with gateway.sdk(gateway.key, retries=2) as sdk:
        with pytest.raises(InternalServerError) as raised:
            await sdk.messages.create(
                model="standard",
                max_tokens=64,
                messages=WEATHER_QUESTION,
                tools=[WEATHER],
                tool_choice={"type": "any"},
            )

    assert read(raised.value) == (
        502,
        "api_error",
        "The model didn't call a tool, as the request's `tool_choice` requires. Try again, or"
        ' send `tool_choice` as {"type": "auto"}. What the model wrote was counted against'
        " this key's account.",
        named,
    )
    assert gateway.sent == ["/v1/messages"]


# --- The recorded messages ------------------------------------------------------------

RECORDED = Path(__file__).parent / "fixtures" / "gateway"
"""Recorded by `test_gateway_fixtures.py`."""


def replaying(name: str) -> AsyncAnthropic:
    """The SDK, given the recorded file `name` for whatever it asks: no app, and no key
    of anyone's."""
    content = (RECORDED / name).read_bytes()
    kind = "application/json" if name.endswith(".json") else "text/event-stream; charset=utf-8"

    def answer(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, headers={"content-type": kind}, content=content)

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


@pytest.mark.parametrize(
    ("name", "words", "signature"),
    [
        ("message_called.json", ["Let me look. "], None),
        ("message_called_signed.json", [], "made-up-signature"),
    ],
)
async def test_the_sdk_reads_a_recorded_messages_call_as_its_tool_use_block(
    name: str, words: list[str], signature: str | None
) -> None:
    """After the words, the call: the SDK's `ToolUseBlock`, with its id, the tool's name
    and its input as an object, and the signature its model's server gave with it, kept
    beside it to be sent back, where there is one; and `tool_use` as why the model
    stopped."""
    async with replaying(name) as sdk:
        answered = await sdk.messages.create(model="standard", max_tokens=64, messages=QUESTION)

    *texts, call = answered.content
    assert [block.text for block in texts if isinstance(block, TextBlock)] == words
    assert len(texts) == len(words)
    assert isinstance(call, ToolUseBlock)
    assert (call.id, call.name, call.input) == ("call_1", "get_weather", {"city": "Izmir"})
    signed = {"extra_content": {"google": {"thought_signature": signature}}}
    assert call.model_extra == ({} if signature is None else signed)
    assert answered.stop_reason == "tool_use"


@dataclass(frozen=True)
class Streamed:
    """What the SDK made of a recorded message's stream, event by event: each block's
    place and type, as its start said them; the words and the thought, of the deltas,
    and the input of each call, as its delta said it; the model and the tokens it reads,
    as `message_start` said them; why the model stopped and the tokens counted, as
    `message_delta` said them; and the error it raised, when it raised one: its status,
    type and words."""

    blocks: list[tuple[int, str]]
    words: str
    thought: str
    model: str
    guessed: int
    reasons: list[str | None]
    counted: dict[str, int] | None
    error: tuple[int, str | None, str | None] | None = None
    inputs: tuple[str, ...] = ()


GUESS = prompt_tokens([User("Name three bike parts.")])
"""Actio's guess at the question the recorded streams were asked, which `message_start`
says: the count's."""
GUESS_WITH_TOOLS = prompt_tokens(
    [User("Name three bike parts.")],
    (
        WEATHER_SPEC,
        ToolSpec("get_time", "The time now.", {"type": "object", "properties": {}}),
    ),
)
"""The same, with the two tools the recorded calls were asked with: the program's
(`test_gateway_fixtures.ANTHROPICS_TOOLS`)."""
COUNTED = {
    "input_tokens": 12,
    "output_tokens": 5,
    "cache_creation_input_tokens": 0,
    "cache_read_input_tokens": 0,
}
"""The tokens the recorded answers were counted by, which `message_delta` says."""
WORDS = "A chain, a crank and a saddle."

RECORDED_STREAMS = {
    "message.sse": Streamed([(0, "text")], WORDS, "", "standard", GUESS, ["end_turn"], COUNTED),
    "message_thought.sse": Streamed(
        [(0, "thinking"), (1, "text")],
        "Four.",
        "Two and two.",
        "standard",
        GUESS,
        ["end_turn"],
        COUNTED,
    ),
    "message_stood_in.sse": Streamed(
        [(0, "text")],
        "From the model that stood in.",
        "",
        "second",
        prompt_tokens([User("Who answers?")]),
        ["end_turn"],
        COUNTED,
    ),
    "message_cut_off.sse": Streamed(
        [(0, "text")], "One, two, three", "", "standard", GUESS, ["max_tokens"], COUNTED
    ),
    "message_nothing.sse": Streamed(
        [], "", "", "standard", GUESS, ["end_turn"], COUNTED | {"output_tokens": 0}
    ),
    "message_broke_off.sse": Streamed(
        [(0, "text")], "Half an ", "", "standard", GUESS, [], None, (200, "api_error", BROKE_OFF)
    ),
    "message_stopping.sse": Streamed(
        [(0, "text")],
        "Half an ",
        "",
        "standard",
        GUESS,
        [],
        None,
        (200, "overloaded_error", STOPPING),
    ),
    "message_called.sse": Streamed(
        [(0, "text"), (1, "tool_use")],
        "Let me look. ",
        "",
        "standard",
        GUESS_WITH_TOOLS,
        ["tool_use"],
        COUNTED,
        inputs=('{"city":"Izmir"}',),
    ),
    "message_called_twice.sse": Streamed(
        [(0, "thinking"), (1, "tool_use"), (2, "tool_use")],
        "",
        "The weather and the time are tools' to say.",
        "standard",
        GUESS_WITH_TOOLS,
        ["tool_use"],
        COUNTED,
        inputs=('{"city":"Izmir"}', "{}"),
    ),
    "message_called_signed.sse": Streamed(
        [(0, "tool_use")],
        "",
        "",
        "standard",
        GUESS_WITH_TOOLS,
        ["tool_use"],
        COUNTED,
        inputs=('{"city":"Izmir"}',),
    ),
}


@pytest.mark.parametrize(("name", "expected"), RECORDED_STREAMS.items())
async def test_the_sdk_reads_each_recorded_message_stream_as_it_was_meant(
    name: str, expected: Streamed
) -> None:
    """By `create(stream=True)`: the blocks, a thought's and the words', each in its
    place; the model and the guess at what it reads, at the start; why the model stopped
    and what was counted, at the end; and for a stream that went wrong after some words,
    those words, and the SDK's `APIStatusError`, with the status the stream had, the
    error's type and its words."""
    blocks: list[tuple[int, str]] = []
    words, thought, model, guessed = "", "", "", -1
    inputs: list[str] = []
    reasons: list[str | None] = []
    counted: dict[str, int] | None = None
    error = None
    async with replaying(name) as sdk:
        try:
            async for event in await sdk.messages.create(
                model="standard", max_tokens=64, messages=QUESTION, stream=True
            ):
                if event.type == "message_start":
                    model, guessed = event.message.model, event.message.usage.input_tokens
                elif event.type == "content_block_start":
                    blocks.append((event.index, event.content_block.type))
                elif event.type == "content_block_delta":
                    if event.delta.type == "text_delta":
                        words += event.delta.text
                    elif event.delta.type == "thinking_delta":
                        thought += event.delta.thinking
                    elif event.delta.type == "input_json_delta":
                        inputs.append(event.delta.partial_json)
                elif event.type == "message_delta":
                    reasons.append(event.delta.stop_reason)
                    counted = event.usage.model_dump(exclude_none=True)
        except APIStatusError as raised:
            error = (raised.status_code, raised.type, raised.api_message)

    assert (
        Streamed(blocks, words, thought, model, guessed, reasons, counted, error, tuple(inputs))
        == expected
    )


@pytest.mark.parametrize(
    ("name", "whole"),
    [
        ("message.sse", "message.json"),
        ("message_thought.sse", "message_thought.json"),
        ("message_called.sse", "message_called.json"),
        ("message_called_signed.sse", "message_called_signed.json"),
    ],
)
async def test_the_sdks_helper_ends_a_recorded_stream_with_the_whole_message(
    name: str, whole: str
) -> None:
    """`stream()`, from the recorded stream: its final message is the same answer's,
    recorded whole, member for member, its id, blocks, `stop_reason`, `stop_sequence`,
    `model` and `usage` among them, a call's input the object its one delta's text
    makes, and its signature kept beside it. The SDK takes all four counters of
    `message_delta` over those `message_start` said."""
    async with (
        replaying(name) as sdk,
        sdk.messages.stream(model="standard", max_tokens=64, messages=QUESTION) as stream,
    ):
        final = await stream.get_final_message()
    async with replaying(whole) as sdk:
        answered = await sdk.messages.create(model="standard", max_tokens=64, messages=QUESTION)

    assert isinstance(final, Message)
    assert answers(final) == answers(answered)
    assert [block.model_extra for block in final.content] == [
        block.model_extra for block in answered.content
    ]


async def test_the_sdks_helper_ends_a_recorded_stream_of_a_thought_and_two_calls() -> None:
    """`message_called_twice.sse`: a thought's block, then a `ToolUseBlock` for each call,
    each with its input as an object, `{}` for none."""
    async with (
        replaying("message_called_twice.sse") as sdk,
        sdk.messages.stream(model="standard", max_tokens=64, messages=QUESTION) as stream,
    ):
        final = await stream.get_final_message()

    thought, *calls = final.content
    assert isinstance(thought, ThinkingBlock)
    assert (thought.thinking, thought.signature) == (
        "The weather and the time are tools' to say.",
        "",
    )
    assert [
        (call.id, call.name, call.input) for call in calls if isinstance(call, ToolUseBlock)
    ] == [("call_1", "get_weather", {"city": "Izmir"}), ("call_2", "get_time", {})]
    assert final.stop_reason == "tool_use"
