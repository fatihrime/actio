"""OpenAI's official Python SDK reads the gateway's answers: proof that their form is
OpenAI's (ADR 0034, ADR 0035, ADR 0036), the calls of a program's tools among them, and
that what it sends back of them is taken (ADR 0037), and a key's pace (ADR 0039), which a
program reads in the headers of its answers (ADR 0048), as it reads its account's usage
(ADR 0049), and what it has under way (ADR 0040). The SDK sends its requests straight to the app, in this
process, and tries nothing twice, but where a test says otherwise.
And it reads the recorded answers of `fixtures/gateway/` (`test_gateway_fixtures.py`),
each at a transport that hands it a file's bytes.

The SDK chooses its exception's class by the status alone, and reads `message`, `type`,
`param` and `code` from the body's `error` member: so a refusal is one of its own kind,
with what it says. A stream's error has no status: it is the SDK's `APIError`. It reads a
request's id from `x-request-id`, which every answer under `/v1/` but the messages'
says (ADR 0050): the app makes its ids from 1 (`server_ids`), so a test knows a
request's beforehand. What the gateway answers, member by member, is
`test_gateway_api.py`'s.

No key is written in this file: each is made when the test runs, through the routes,
or drawn as a key is, for one that no row has."""

import asyncio
import json
import math
import secrets
import string
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi import FastAPI
from openai import (
    APIError,
    APIStatusError,
    AsyncOpenAI,
    AuthenticationError,
    BadRequestError,
    InternalServerError,
    LengthFinishReasonError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
)
from openai._constants import MAX_RETRY_AFTER_DELAY
from openai.lib.streaming.chat import FunctionToolCallArgumentsDoneEvent
from openai.types.chat import ChatCompletion, ChatCompletionChunk
from sqlalchemy.ext.asyncio import AsyncSession

from actio.api import gateway as gateway_routes
from actio.api.dependencies import get_new_id
from actio.api.openai_format import reset_after
from actio.api.rate_limits import in_words
from actio.app import create_app
from actio.core.settings import Settings
from actio.identity import accounts
from actio.identity.passwords import Passwords
from actio_llm import (
    Assistant,
    Finish,
    FinishReason,
    LLMError,
    ProviderUnavailableError,
    ReasoningDelta,
    StreamInterruptedError,
    TextDelta,
    TookTooLongError,
    ToolCall,
    ToolResult,
    Usage,
    User,
)

pytestmark = pytest.mark.anyio

DENIZ = {"email": "deniz@example.com", "password": "a long password"}
DEV = {
    "dev": {"title": "Developer", "api_keys": 2, "session_credits": 1_000, "week_credits": 10_000}
}
"""A plan beside the tests' two, `guest` and `member`, which allow no keys: two at once,
and a thousand credits a session, a credit a token."""
PACED = {"paced": {"title": "Paced", "api_keys": 2, "key_requests_a_minute": 1}}
"""One more, whose keys may each ask for one chat completion a minute (ADR 0039)."""
ONE_AT_A_TIME = {"one": {"title": "One at a time", "api_keys": 2, "key_answers_at_once": 1}}
"""And one whose keys may each have one chat completion under way (ADR 0040)."""
OFFERED = ["standard", "local", "away", "rationed"]
DONE = Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=5))
TOO_LONG = "pedal " * 2_000
"""A message that alone needs more than the plan allows in a session."""


def never_made() -> str:
    """A text of a key's form that no key has: drawn now, as a key is."""
    drawn = string.ascii_letters + string.digits

    def run(length: int) -> str:
        return "".join(secrets.choice(drawn) for _ in range(length))

    return f"act_{run(8)}_{run(43)}"


@dataclass(frozen=True)
class Gateway:
    """An app that offers four models, one of which has no server and one a budget of
    one request a minute, and an account on `dev` that has made `key`. `standard` and
    `rationed` say what a test scripts them to say."""

    app: FastAPI
    settings: Settings
    key: str
    db: AsyncSession
    models: dict[str, Any]
    sent: list[str]
    """The path of each request any of the SDK's clients sent, in order."""
    ids: Any
    """The ids the app makes, from 1 (`server_ids`): a request on the gateway is named by
    the next as it comes in, and a key made by one."""

    def coming(self) -> str:
        """The id the next request on the gateway is named by, as its answer says it."""
        return str(self.ids.number(len(self.ids.made) + 1))

    def sdk(self, key: str, *, retries: int = 0, as_served: bool = False) -> AsyncOpenAI:
        """The SDK's async client, with `key`, sending its requests straight to the app,
        and trying a request `retries` more times: to be used in `async with`, which
        closes it. A mistake of the app's own is raised into the test, or with
        `as_served` handed to the SDK as the response a server would give."""

        async def noted(request: httpx2.Request) -> None:
            self.sent.append(request.url.path)

        return AsyncOpenAI(
            api_key=key,
            base_url=f"{self.settings.public_url}/v1",
            http_client=httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=self.app, raise_app_exceptions=not as_served),
                event_hooks={"request": [noted]},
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
    rationed = lineup.add("rationed", budget={"requests_a_minute": 1})
    app = create_app(
        settings,
        passwords=passwords,
        catalog=lineup.catalog(),
        plans=plans_with(plans=DEV | PACED | ONE_AT_A_TIME, models=lineup.names),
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
        models = {"standard": standard, "rationed": rationed}
        yield Gateway(app, settings, made.json()["key"], db, models, [], server_ids)


async def test_the_sdk_lists_the_models_and_reads_one(gateway: Gateway) -> None:
    async with gateway.sdk(gateway.key) as sdk:
        models = [model async for model in sdk.models.list()]
        one = await sdk.models.retrieve("local")

    assert [model.to_dict() for model in models] == [
        {"id": name, "object": "model", "created": 0, "owned_by": "actio"} for name in OFFERED
    ]
    assert one.to_dict() == {"id": "local", "object": "model", "created": 0, "owned_by": "actio"}


async def test_a_key_no_row_has_is_the_sdks_authentication_error(gateway: Gateway) -> None:
    async with gateway.sdk(never_made()) as sdk:
        with pytest.raises(AuthenticationError) as raised:
            await sdk.models.list()

    assert raised.value.status_code == 401
    assert (raised.value.type, raised.value.code, raised.value.param) == (
        "invalid_request_error",
        "invalid_api_key",
        None,
    )
    assert raised.value.message == (
        "Error code: 401 - This API key isn't known: it may be mistyped, or revoked."
    )


async def test_a_key_whose_plan_allows_none_is_the_sdks_permission_error(
    gateway: Gateway,
) -> None:
    await gateway.take_the_plan_away()

    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(PermissionDeniedError) as raised:
            await sdk.models.retrieve("standard")

    assert raised.value.status_code == 403
    assert (raised.value.type, raised.value.code, raised.value.param) == (
        "invalid_request_error",
        None,
        None,
    )
    assert raised.value.message == 'Error code: 403 - Your plan, "Member", allows no API keys.'


@pytest.mark.parametrize("asked", ["zeppelin", "openai/gpt-oss-20b"])
async def test_a_model_nobody_offers_is_the_sdks_not_found_error(
    gateway: Gateway, asked: str
) -> None:
    """Also an id with a slash in it, which the SDK sends as one id, the slash encoded:
    the same refusal, with its code, and not the framework's own for a path no route
    has."""
    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(NotFoundError) as raised:
            await sdk.models.retrieve(asked)

    assert raised.value.status_code == 404
    assert (raised.value.type, raised.value.code, raised.value.param) == (
        "invalid_request_error",
        "model_not_found",
        None,
    )
    assert raised.value.message == (
        "Error code: 404 - No model is called that. GET /v1/models lists them."
    )


# --- A chat completion ----------------------------------------------------------------


def question(text: str = "2+2?") -> Any:
    return [{"role": "user", "content": text}]


async def test_the_sdk_reads_a_whole_answer_as_its_chat_completion(gateway: Gateway) -> None:
    """With the words, why the model stopped, the tokens counted and the model that
    wrote it; and the thought as the message's `reasoning`, which the SDK keeps as a
    member of its own."""
    gateway.models["standard"].script = [ReasoningDelta("Two and two."), TextDelta("Four."), DONE]

    async with gateway.sdk(gateway.key) as sdk:
        answered = await sdk.chat.completions.create(
            model="standard", messages=question(), reasoning_effort="low"
        )

    assert isinstance(answered, ChatCompletion)
    assert answered.id.startswith("chatcmpl-")
    assert (answered.object, answered.model) == ("chat.completion", "standard")
    [choice] = answered.choices
    assert (choice.index, choice.finish_reason, choice.logprobs) == (0, "stop", None)
    assert (choice.message.role, choice.message.content) == ("assistant", "Four.")
    assert choice.message.to_dict()["reasoning"] == "Two and two."
    assert answered.usage is not None
    assert (
        answered.usage.prompt_tokens,
        answered.usage.completion_tokens,
        answered.usage.total_tokens,
    ) == (12, 5, 17)
    assert answered.usage.prompt_tokens_details is not None
    assert answered.usage.prompt_tokens_details.cached_tokens == 0


async def test_the_sdk_reads_each_requests_id_as_the_test_knew_it(gateway: Gateway) -> None:
    """A chat completion's `_request_id`, and an error's `request_id`, a model nobody
    offers and a key no row has, which the SDK reads from `x-request-id`: each the id its
    request was named by as it came in, the next of the app's, which a chat completion's
    own `id` ends with (ADR 0050)."""
    gateway.models["standard"].script = [TextDelta("Four."), DONE]

    async with gateway.sdk(gateway.key) as sdk:
        asked_as = gateway.coming()
        answered = await sdk.chat.completions.create(model="standard", messages=question())
        missing_as = gateway.coming()
        with pytest.raises(NotFoundError) as missing:
            await sdk.chat.completions.create(model="zeppelin", messages=question())
    unknown_as = gateway.coming()
    async with gateway.sdk(never_made()) as sdk:
        with pytest.raises(AuthenticationError) as unknown:
            await sdk.models.list()

    assert answered._request_id == asked_as
    assert answered.id == f"chatcmpl-{asked_as}"
    assert (missing.value.request_id, unknown.value.request_id) == (missing_as, unknown_as)
    assert len({asked_as, missing_as, unknown_as}) == 3


@pytest.mark.parametrize(
    ("asked", "param", "said"),
    [
        ({"n": 2}, "n", "One answer is written for a request here: leave `n` out, or send 1."),
        (
            {"messages": []},
            "messages",
            "The request doesn't have the expected form: `messages`: List should have at least"
            " 1 item after validation, not 0.",
        ),
    ],
)
async def test_a_request_the_gateway_refuses_is_the_sdks_bad_request_with_its_param(
    gateway: Gateway, asked: Any, param: str, said: str
) -> None:
    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(BadRequestError) as raised:
            await sdk.chat.completions.create(
                **{"model": "standard", "messages": question()} | asked
            )

    assert raised.value.status_code == 400
    assert (raised.value.type, raised.value.code, raised.value.param) == (
        "invalid_request_error",
        None,
        param,
    )
    assert raised.value.message == f"Error code: 400 - {said}"
    assert gateway.models["standard"].requests == []


async def test_a_model_nobody_offers_is_the_sdks_not_found_error_for_a_chat_completion(
    gateway: Gateway,
) -> None:
    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(NotFoundError) as raised:
            await sdk.chat.completions.create(model="zeppelin", messages=question())

    assert (raised.value.status_code, raised.value.code) == (404, "model_not_found")


async def test_both_refusals_of_a_429_are_the_sdks_rate_limit_error_each_with_its_code(
    gateway: Gateway,
) -> None:
    """A usage limit of the key's account, and a model whose provider's budget is spent,
    which it was by the request before."""
    gateway.models["rationed"].script = [TextDelta("Once."), DONE]

    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(RateLimitError) as over_the_plan:
            await sdk.chat.completions.create(model="standard", messages=question(TOO_LONG))
        await sdk.chat.completions.create(model="rationed", messages=question())
        with pytest.raises(RateLimitError) as no_budget:
            await sdk.chat.completions.create(model="rationed", messages=question())

    assert (over_the_plan.value.type, over_the_plan.value.code) == (
        "rate_limit_error",
        "insufficient_quota",
    )
    assert over_the_plan.value.response.headers["x-should-retry"] == "false"
    assert (no_budget.value.type, no_budget.value.code) == (
        "rate_limit_error",
        "rate_limit_exceeded",
    )
    assert int(no_budget.value.response.headers["retry-after"]) > 0


async def test_a_key_that_asks_faster_than_its_pace_is_the_sdks_rate_limit_error(
    gateway: Gateway,
) -> None:
    """Its words, the status's code, and `retry-after` among the response's headers,
    which the SDK waits out by itself when it tries again: here it tries nothing twice.
    The app reads the real clock, so the wait is whatever is left of the minute."""
    await accounts.put_on_plan(gateway.db, email=DENIZ["email"], plan="paced")
    await gateway.db.commit()
    gateway.models["standard"].script = [TextDelta("Fine."), DONE]

    async with gateway.sdk(gateway.key) as sdk:
        await sdk.chat.completions.create(model="standard", messages=question())
        with pytest.raises(RateLimitError) as raised:
            await sdk.chat.completions.create(model="standard", messages=question())

    wait = int(raised.value.response.headers["retry-after"])
    assert 1 <= wait <= 60
    assert (raised.value.status_code, raised.value.type, raised.value.code) == (
        429,
        "rate_limit_error",
        "rate_limit_exceeded",
    )
    assert raised.value.param is None
    assert raised.value.message == (
        'Error code: 429 - This key asks faster than the plan of its account, "Paced",'
        f" allows: 1 chat completion a minute. Try again in {in_words(wait)}."
    )
    assert "x-should-retry" not in raised.value.response.headers
    assert len(gateway.models["standard"].requests) == 1


async def test_a_program_reads_its_keys_pace_from_the_raw_response_and_the_refusal(
    gateway: Gateway,
) -> None:
    """The SDK reads none of OpenAI's three headers of a pace itself: a program reads
    them from the response, as its raw response gives them, and from a refusal's. One a
    minute: the answer leaves none, and a minute until the bucket is full; the refusal
    says none, and the wait, which for a bucket of one is the time until it is full, in
    milliseconds too, which the SDK waits out first when it tries again. The app reads
    the real clock, so the wait is whatever is left of the minute."""
    await accounts.put_on_plan(gateway.db, email=DENIZ["email"], plan="paced")
    await gateway.db.commit()
    gateway.models["standard"].script = [TextDelta("Fine."), DONE]

    async with gateway.sdk(gateway.key) as sdk:
        raw = await sdk.chat.completions.with_raw_response.create(
            model="standard", messages=question()
        )
        answered = raw.parse()
        with pytest.raises(RateLimitError) as raised:
            await sdk.chat.completions.create(model="standard", messages=question())

    assert answered.choices[0].message.content == "Fine."
    assert [
        raw.headers[f"x-ratelimit-{name}-requests"] for name in ("limit", "remaining", "reset")
    ] == ["1", "0", "1m0s"]
    refused = raised.value.response.headers
    wait_ms = int(refused["retry-after-ms"])
    assert 0 < wait_ms <= 60_000
    assert int(refused["retry-after"]) == math.ceil(wait_ms / 1_000)
    assert [
        refused[f"x-ratelimit-{name}-requests"] for name in ("limit", "remaining", "reset")
    ] == ["1", "0", reset_after(timedelta(milliseconds=wait_ms))]
    assert not [name for name in refused if name.startswith("anthropic-")]


async def test_a_program_reads_its_accounts_usage_from_the_raw_response(
    gateway: Gateway,
) -> None:
    """The SDK reads none of the gateway's headers of the account's usage itself: a
    program reads them from the response, as its raw response gives them (ADR 0049).
    `dev` allows a thousand credits a session and ten thousand a week, and the answer
    cost 17. The app reads the real clock: the session the request opened starts over
    five hours after it, at a whole second, held between the moments around the request,
    and the week at a Monday's start within the next seven days."""
    gateway.models["standard"].script = [TextDelta("Fine."), DONE]

    async with gateway.sdk(gateway.key) as sdk:
        before = datetime.now(UTC)
        raw = await sdk.chat.completions.with_raw_response.create(
            model="standard", messages=question()
        )
        after = datetime.now(UTC)
        answered = raw.parse()

    assert answered.choices[0].message.content == "Fine."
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


async def test_a_key_with_as_many_under_way_as_its_plan_allows_is_the_sdks_rate_limit_error(
    gateway: Gateway,
) -> None:
    """Its words, the status's code, and neither `retry-after` nor `x-should-retry`
    among the response's headers: nobody knows when an answer ends, and the SDK, which
    tries nothing twice here, would try again after its own pause."""
    await accounts.put_on_plan(gateway.db, email=DENIZ["email"], plan="one")
    await gateway.db.commit()
    hold = asyncio.Event()
    model = gateway.models["standard"]
    model.script = [hold, TextDelta("Fine."), DONE]

    async with gateway.sdk(gateway.key) as sdk:
        first = asyncio.create_task(
            sdk.chat.completions.create(model="standard", messages=question())
        )
        try:
            await asyncio.wait_for(model.waiting.wait(), 5)
            with pytest.raises(RateLimitError) as raised:
                # With a time limit: one that isn't refused waits for the held model.
                await asyncio.wait_for(
                    sdk.chat.completions.create(model="standard", messages=question()), 5
                )
        finally:
            hold.set()
        answered = await asyncio.wait_for(first, 5)

    assert (raised.value.status_code, raised.value.type, raised.value.code) == (
        429,
        "rate_limit_error",
        "rate_limit_exceeded",
    )
    assert raised.value.param is None
    assert raised.value.message == (
        "Error code: 429 - This key asks for more chat completions at once than the plan of"
        ' its account, "One at a time", allows: 1. Wait for it to finish.'
    )
    assert "retry-after" not in raised.value.response.headers
    assert "x-should-retry" not in raised.value.response.headers
    assert answered.choices[0].message.content == "Fine."
    assert len(model.requests) == 1


@pytest.mark.parametrize(
    ("error", "status", "kind"),
    [
        (ProviderUnavailableError("busy"), 503, "service_unavailable_error"),
        (StreamInterruptedError("cut"), 502, "server_error"),
        (TookTooLongError("slow"), 504, "server_error"),
    ],
)
async def test_a_model_that_failed_is_the_sdks_status_error(
    gateway: Gateway, error: LLMError, status: int, kind: str
) -> None:
    gateway.models["standard"].script = [error]

    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(InternalServerError) as raised:
            await sdk.chat.completions.create(model="standard", messages=question())

    assert isinstance(raised.value, APIStatusError)
    assert (raised.value.status_code, raised.value.type, raised.value.code) == (status, kind, None)


async def test_a_mistake_of_actios_own_is_the_sdks_internal_server_error_with_its_words(
    gateway: Gateway,
) -> None:
    """An exception nobody caught, answered as a server answers it: the status's error,
    with words of the API's own that say nothing of the mistake."""
    gateway.models["standard"].script = [RuntimeError("something of Actio's own")]

    async with gateway.sdk(gateway.key, as_served=True) as sdk:
        with pytest.raises(InternalServerError) as raised:
            await sdk.chat.completions.create(model="standard", messages=question())

    assert raised.value.status_code == 500
    assert (raised.value.type, raised.value.code, raised.value.param) == (
        "server_error",
        None,
        None,
    )
    assert raised.value.message == (
        "Error code: 500 - Something went wrong on the server. Its log says what happened."
    )


async def test_with_its_own_retries_the_sdk_sends_a_request_over_the_usage_limit_once(
    gateway: Gateway,
) -> None:
    """It would try a 429 twice more, unless told not to: `x-should-retry` tells it."""
    async with gateway.sdk(gateway.key, retries=2) as sdk:
        with pytest.raises(RateLimitError) as raised:
            await sdk.chat.completions.create(model="standard", messages=question(TOO_LONG))

    assert raised.value.code == "insufficient_quota"
    assert gateway.sent == ["/v1/chat/completions"]


def test_a_refusal_for_now_says_not_to_try_it_again_past_the_wait_this_sdk_waits_out() -> None:
    """The gateway's number is this SDK's own longest wait: an upgrade that moves it
    fails here, and the number is chosen again (`gateway.SDKS_WAIT_AT_MOST_S`)."""
    assert gateway_routes.SDKS_WAIT_AT_MOST_S == MAX_RETRY_AFTER_DELAY


# --- A chat completion, streamed ------------------------------------------------------


async def test_the_sdk_reads_a_streamed_answer_chunk_by_chunk_with_and_without_its_usage(
    gateway: Gateway,
) -> None:
    gateway.models["standard"].script = [TextDelta("Two and "), TextDelta("two."), DONE]

    async with gateway.sdk(gateway.key) as sdk:
        plain = [
            chunk
            async for chunk in await sdk.chat.completions.create(
                model="standard", messages=question(), stream=True
            )
        ]
        counted = [
            chunk
            async for chunk in await sdk.chat.completions.create(
                model="standard",
                messages=question(),
                stream=True,
                stream_options={"include_usage": True},
            )
        ]

    for chunks in (plain, counted):
        assert all(isinstance(chunk, ChatCompletionChunk) for chunk in chunks)
        assert len({chunk.id for chunk in chunks}) == 1
        assert {chunk.model for chunk in chunks} == {"standard"}
        assert "".join(
            chunk.choices[0].delta.content or "" for chunk in chunks if chunk.choices
        ) == ("Two and two.")
        assert [c.choices[0].finish_reason for c in chunks if c.choices][-1] == "stop"
    assert all(chunk.choices and chunk.usage is None for chunk in plain)
    *answer, last = counted
    assert all(chunk.choices and chunk.usage is None for chunk in answer)
    assert last.choices == []
    assert last.usage is not None
    assert (last.usage.prompt_tokens, last.usage.completion_tokens, last.usage.total_tokens) == (
        12,
        5,
        17,
    )


async def test_a_streamed_answer_whose_model_failed_before_its_first_piece_is_the_status_error(
    gateway: Gateway,
) -> None:
    """Raised as the status's class, as for a whole answer: the stream never began."""
    gateway.models["standard"].script = [ProviderUnavailableError("busy")]

    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(InternalServerError) as raised:
            await sdk.chat.completions.create(model="standard", messages=question(), stream=True)

    assert (raised.value.status_code, raised.value.type) == (503, "service_unavailable_error")


async def test_a_streamed_request_the_gateway_refuses_is_the_sdks_bad_request(
    gateway: Gateway,
) -> None:
    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(BadRequestError) as raised:
            await sdk.chat.completions.create(
                model="standard", messages=question(), stream=True, n=2
            )

    assert (raised.value.status_code, raised.value.param) == (400, "n")
    assert gateway.models["standard"].requests == []


# --- Tools ----------------------------------------------------------------------------

WEATHER: Any = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "The weather in a city, now.",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    },
}
IZMIR = ToolCall("call_1", "get_weather", {"city": "Izmir"})
CALLS_DONE = Finish(FinishReason.TOOL_CALLS, Usage(input_tokens=12, output_tokens=5))


async def test_the_sdks_own_message_of_a_call_sent_back_with_its_result_is_answered(
    gateway: Gateway,
) -> None:
    """The loop: the program reads the call, runs the tool, and sends back the SDK's own
    message object, as it hands it on, with `content` empty and the model's `reasoning`
    beside its calls, and the result after it. The model is sent the earlier answer's
    call, and the result, linked to it by its id and the tool's name; the reasoning is
    passed over."""
    standard = gateway.models["standard"]
    standard.script = [ReasoningDelta("A tool's to say."), IZMIR, CALLS_DONE]
    asked: list[Any] = [{"role": "user", "content": "Weather in Izmir?"}]

    async with gateway.sdk(gateway.key) as sdk:
        called = await sdk.chat.completions.create(
            model="standard", messages=asked, tools=[WEATHER], reasoning_effort="low"
        )
        [choice] = called.choices
        assert choice.finish_reason == "tool_calls"
        assert choice.message.content == ""
        assert choice.message.to_dict()["reasoning"] == "A tool's to say."
        [call] = choice.message.tool_calls or []
        assert call.type == "function"
        assert (call.id, call.function.name) == ("call_1", "get_weather")
        assert json.loads(call.function.arguments) == {"city": "Izmir"}
        standard.script = [TextDelta("It is 18 degrees."), DONE]
        answered = await sdk.chat.completions.create(
            model="standard",
            messages=[
                *asked,
                choice.message,  # type: ignore[list-item] # the SDK's own, as programs send it
                {"role": "tool", "tool_call_id": call.id, "content": "18 degrees"},
            ],
            tools=[WEATHER],
        )

    assert answered.choices[0].message.content == "It is 18 degrees."
    first, second = standard.requests
    assert first.tools == second.tools
    assert second.messages == [
        User("Weather in Izmir?"),
        Assistant("", tool_calls=(IZMIR,)),
        ToolResult("call_1", "get_weather", "18 degrees"),
    ]


SIGNED_IZMIR = ToolCall("call_1", "get_weather", {"city": "Izmir"}, "Q2lj")
"""A call with the thought's signature its model's server gave with it."""


async def test_the_sdks_own_message_of_a_signed_call_sends_its_signature_back_with_it(
    gateway: Gateway,
) -> None:
    """The loop through a model that gave a signature with its call (ADR 0038): the
    program hands back the SDK's own message object, which kept the call's member as it
    came, and the model's next request holds the signature unchanged. A program written
    for OpenAI's API does nothing more."""
    standard = gateway.models["standard"]
    standard.script = [SIGNED_IZMIR, CALLS_DONE]
    asked: list[Any] = [{"role": "user", "content": "Weather in Izmir?"}]

    async with gateway.sdk(gateway.key) as sdk:
        called = await sdk.chat.completions.create(
            model="standard", messages=asked, tools=[WEATHER]
        )
        [choice] = called.choices
        [call] = choice.message.tool_calls or []
        assert call.to_dict()["extra_content"] == {"google": {"thought_signature": "Q2lj"}}
        standard.script = [TextDelta("It is 18 degrees."), DONE]
        answered = await sdk.chat.completions.create(
            model="standard",
            messages=[
                *asked,
                choice.message,  # type: ignore[list-item] # the SDK's own, as programs send it
                {"role": "tool", "tool_call_id": call.id, "content": "18 degrees"},
            ],
            tools=[WEATHER],
        )

    assert answered.choices[0].message.content == "It is 18 degrees."
    _, second = standard.requests
    assert second.messages[1] == Assistant("", tool_calls=(SIGNED_IZMIR,))
    earlier = second.messages[1]
    assert isinstance(earlier, Assistant)
    assert earlier.tool_calls[0].signature == "Q2lj"


async def test_the_sdk_reads_calls_streamed_by_its_helper_whose_final_message_has_them(
    gateway: Gateway,
) -> None:
    gateway.models["standard"].script = [TextDelta("Let me look. "), IZMIR, CALLS_DONE]

    async with (
        gateway.sdk(gateway.key) as sdk,
        sdk.chat.completions.stream(
            model="standard", messages=question("Weather in Izmir?"), tools=[WEATHER]
        ) as stream,
    ):
        done = [
            (event.index, event.name)
            async for event in stream
            if isinstance(event, FunctionToolCallArgumentsDoneEvent)
        ]
        final = await stream.get_final_completion()

    assert done == [(0, "get_weather")]
    [choice] = final.choices
    assert (choice.message.content, choice.finish_reason) == ("Let me look. ", "tool_calls")
    [call] = choice.message.tool_calls or []
    assert (call.id, call.function.name, call.function.arguments) == (
        "call_1",
        "get_weather",
        '{"city":"Izmir"}',
    )


async def test_a_call_required_that_the_model_didnt_make_is_the_sdks_status_error(
    gateway: Gateway,
) -> None:
    gateway.models["standard"].script = [TextDelta("It is sunny."), DONE]

    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(InternalServerError) as raised:
            await sdk.chat.completions.create(
                model="standard",
                messages=question("Weather in Izmir?"),
                tools=[WEATHER],
                tool_choice="required",
            )

    assert (raised.value.status_code, raised.value.type, raised.value.param) == (
        502,
        "server_error",
        "tool_choice",
    )


async def test_with_its_own_retries_the_sdk_sends_a_request_whose_call_wasnt_made_once(
    gateway: Gateway,
) -> None:
    """It would try a 502 twice more, each try counted again, unless told not to:
    `x-should-retry` tells it, as for a usage limit's refusal."""
    standard = gateway.models["standard"]
    standard.script = [TextDelta("It is sunny."), DONE]

    async with gateway.sdk(gateway.key, retries=2) as sdk:
        with pytest.raises(InternalServerError) as raised:
            await sdk.chat.completions.create(
                model="standard",
                messages=question("Weather in Izmir?"),
                tools=[WEATHER],
                tool_choice="required",
            )

    assert (raised.value.status_code, raised.value.param) == (502, "tool_choice")
    assert gateway.sent == ["/v1/chat/completions"]
    assert len(standard.requests) == 1


# --- The recorded answers -------------------------------------------------------------

RECORDED = Path(__file__).parent / "fixtures" / "gateway"
"""Recorded by `test_gateway_fixtures.py`."""


def replaying(name: str) -> AsyncOpenAI:
    """The SDK, given the recorded file `name` for whatever it asks: no app, and no key
    of anyone's."""
    content = (RECORDED / name).read_bytes()
    kind = "application/json" if name.endswith(".json") else "text/event-stream; charset=utf-8"

    def answer(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, headers={"content-type": kind}, content=content)

    return AsyncOpenAI(
        api_key="nobody's",
        base_url="http://actio.test/v1",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(answer)),
        max_retries=0,
    )


@dataclass(frozen=True)
class Read:
    """What the SDK made of a recorded stream, chunk by chunk."""

    words: str
    thought: str
    reasons: list[str]
    models: set[str]
    usage: tuple[int, int, int, int] | None
    """Read, written, both, and read from the cache, in the last chunk that says them."""
    without_a_choice: int
    error: tuple[str, str | None, str | None, bool] | None
    """Its message, type and code, when it raised an `APIError`, and whether that is one
    that has a status."""
    calls: tuple[tuple[int, str, str, str, str], ...] = ()
    """Each call of a tool, as its chunk had it: its index, id, type, name and
    arguments."""


USAGE = (12, 5, 17, 0)
"""The tokens the recorded answers were counted by, where they are said."""
WORDS = "A chain, a crank and a saddle."
BROKE_OFF = (
    "The answer broke off: nothing more of it came from the model's server. Try again in a moment.",
    "server_error",
    None,
    False,
)
STOPPING = (
    "This server is stopping, and the answer wasn't finished. Try again in a moment.",
    "service_unavailable_error",
    None,
    False,
)

RECORDED_STREAMS = {
    "words.sse": Read(WORDS, "", ["stop"], {"standard"}, None, 0, None),
    "usage.sse": Read(WORDS, "", ["stop"], {"standard"}, USAGE, 1, None),
    "thought.sse": Read("Four.", "Two and two.", ["stop"], {"standard"}, None, 0, None),
    "stood_in.sse": Read("From the model that stood in.", "", ["stop"], {"second"}, None, 0, None),
    "cut_off.sse": Read("One, two, three", "", ["length"], {"standard"}, None, 0, None),
    "nothing.sse": Read("", "", ["stop"], {"standard"}, None, 0, None),
    "broke_off.sse": Read("Half an ", "", [], {"standard"}, None, 0, BROKE_OFF),
    "stopping.sse": Read("Half an ", "", [], {"standard"}, None, 0, STOPPING),
    "called.sse": Read(
        "Let me look. ",
        "The weather is a tool's to say.",
        ["tool_calls"],
        {"standard"},
        None,
        0,
        None,
        ((0, "call_1", "function", "get_weather", '{"city":"Izmir"}'),),
    ),
    "called_twice.sse": Read(
        "",
        "",
        ["tool_calls"],
        {"standard"},
        USAGE,
        1,
        None,
        (
            (0, "call_1", "function", "get_weather", '{"city":"Izmir"}'),
            (1, "call_2", "function", "get_time", "{}"),
        ),
    ),
    "called_signed.sse": Read(
        "",
        "",
        ["tool_calls"],
        {"standard"},
        None,
        0,
        None,
        ((0, "call_1", "function", "get_weather", '{"city":"Izmir"}'),),
    ),
}
SIGNED = {"google": {"thought_signature": "made-up-signature"}}
"""What the recorded call of `called_signed.sse` and `called_signed.json` holds beside its
function."""


@pytest.mark.parametrize(("name", "expected"), RECORDED_STREAMS.items())
async def test_the_sdk_reads_each_recorded_stream_as_it_was_meant(
    name: str, expected: Read
) -> None:
    """The words, the thought, why the model stopped, the model, the usage where there
    is one, how many chunks have no choice, and each call of a tool, whole in its chunk;
    and for a stream that broke off, the words before it, and the error, with no
    status."""
    words, thought, reasons, models = "", "", list[str](), set[str]()
    usage, without_a_choice, error = None, 0, None
    calls: list[tuple[int, str, str, str, str]] = []
    async with replaying(name) as sdk:
        try:
            async for chunk in await sdk.chat.completions.create(
                model="standard", messages=question(), stream=True
            ):
                models.add(chunk.model)
                if chunk.usage is not None:
                    details = chunk.usage.prompt_tokens_details
                    usage = (
                        chunk.usage.prompt_tokens,
                        chunk.usage.completion_tokens,
                        chunk.usage.total_tokens,
                        -1 if details is None else details.cached_tokens or 0,
                    )
                if not chunk.choices:
                    without_a_choice += 1
                    continue
                [choice] = chunk.choices
                words += choice.delta.content or ""
                thought += str(choice.delta.to_dict().get("reasoning", ""))
                for call in choice.delta.tool_calls or ():
                    assert call.function is not None
                    calls.append(
                        (
                            call.index,
                            call.id or "",
                            call.type or "",
                            call.function.name or "",
                            call.function.arguments or "",
                        )
                    )
                if choice.finish_reason is not None:
                    reasons.append(choice.finish_reason)
        except APIError as raised:
            # A status error is what the SDK raises for a status: a stream has none.
            error = (raised.message, raised.type, raised.code, isinstance(raised, APIStatusError))

    assert (
        Read(words, thought, reasons, models, usage, without_a_choice, error, tuple(calls))
        == expected
    )


async def test_the_sdks_helper_makes_the_whole_answer_of_a_stream_with_its_usage() -> None:
    """`stream()`, from the recorded stream: the words, the reason, the model and the
    usage that the same answer asked whole has, as the SDK reads that one."""
    async with (
        replaying("usage.sse") as sdk,
        sdk.chat.completions.stream(
            model="standard", messages=question(), stream_options={"include_usage": True}
        ) as stream,
    ):
        async for _ in stream:
            pass
        final = await stream.get_final_completion()
    async with replaying("whole.json") as sdk:
        whole = await sdk.chat.completions.create(model="standard", messages=question())

    assert isinstance(whole, ChatCompletion)
    for read in (final, whole):
        [choice] = read.choices
        assert (choice.message.content, choice.finish_reason, read.model) == (
            WORDS,
            "stop",
            "standard",
        )
        assert read.usage is not None
        assert read.usage.to_dict() == {
            "prompt_tokens": 12,
            "completion_tokens": 5,
            "total_tokens": 17,
            "prompt_tokens_details": {"cached_tokens": 0},
        }
    assert final.id == whole.id


async def test_the_sdks_helper_has_the_whole_thought_in_its_final_message() -> None:
    """`stream()`, from the recorded stream of a thought in two pieces: the final message's
    `reasoning`, a member the SDK doesn't know, is all of it. The getting-started page
    says so beside what the JavaScript SDK's helper does, which keeps the last piece
    alone (`apps/web/tests/contract/gateway-stream.test.ts`): this fails when a newer
    SDK does otherwise."""
    async with (
        replaying("thought.sse") as sdk,
        sdk.chat.completions.stream(model="standard", messages=question()) as stream,
    ):
        async for _ in stream:
            pass
        final = await stream.get_final_completion()

    [choice] = final.choices
    assert choice.message.to_dict()["reasoning"] == "Two and two."
    assert choice.message.content == "Four."


STRICT_WEATHER: Any = {
    "type": "function",
    "function": WEATHER["function"]
    | {
        "strict": True,
        "parameters": WEATHER["function"]["parameters"] | {"additionalProperties": False},
    },
}
"""`WEATHER` as a program marks a tool whose arguments it wants held to the schema."""


READ_TO_ITS_END = "the stream was read to its end"


@pytest.mark.parametrize(
    ("asked", "raised_after"),
    [
        pytest.param({}, ["content.done", READ_TO_ITS_END], id="no-tools"),
        pytest.param({"tools": [WEATHER]}, ["content.done", READ_TO_ITS_END], id="a-tool"),
        pytest.param({"tools": [STRICT_WEATHER]}, [], id="a-strict-tool"),
    ],
)
async def test_the_sdks_helper_gives_a_cut_answers_words_and_then_raises(
    asked: dict[str, Any], raised_after: list[str]
) -> None:
    """`stream()`, from the recorded stream of an answer cut at its longest: the words
    come whole in its events, and then it raises the SDK's own `LengthFinishReasonError`,
    whose completion has the words. With no tools, and with a tool, every event comes
    first, and `get_final_completion()` raises; with a tool marked `strict`, the reading
    of the events raises already, at the last chunk, the one with the reason. The SDK's
    doing, with any server: the getting-started page says so, and this fails when a newer
    SDK does otherwise. `create(stream=True)` raises nothing for the same file, and its
    last chunk says `length` (`RECORDED_STREAMS`)."""
    words: list[str] = []
    told: list[str] = []

    async def read() -> None:
        async with (
            replaying("cut_off.sse") as sdk,
            sdk.chat.completions.stream(model="standard", messages=question(), **asked) as stream,
        ):
            async for event in stream:
                if event.type == "content.delta":
                    words.append(event.delta)
                if event.type != "chunk":
                    told.append(event.type)
            told.append(READ_TO_ITS_END)
            await stream.get_final_completion()

    with pytest.raises(LengthFinishReasonError) as raised:
        await read()

    assert "".join(words) == "One, two, three"
    assert told == ["content.delta"] * 3 + raised_after
    [choice] = raised.value.completion.choices
    assert (choice.message.content, choice.finish_reason) == ("One, two, three", "length")


async def test_the_sdks_helper_makes_of_a_stream_with_a_call_the_message_the_whole_answer_has() -> (
    None
):
    """`stream()`, from `called.sse`: its final message has the call, and the words, as
    the same answer asked whole, `called.json`, has them; and the helper says that the
    call's arguments are done, once."""
    async with (
        replaying("called.sse") as sdk,
        sdk.chat.completions.stream(
            model="standard", messages=question(), tools=[WEATHER]
        ) as stream,
    ):
        done = [
            (event.index, event.name, json.loads(event.arguments))
            async for event in stream
            if isinstance(event, FunctionToolCallArgumentsDoneEvent)
        ]
        final = await stream.get_final_completion()
    async with replaying("called.json") as sdk:
        whole = await sdk.chat.completions.create(
            model="standard", messages=question(), tools=[WEATHER]
        )

    assert done == [(0, "get_weather", {"city": "Izmir"})]
    for read in (final, whole):
        [choice] = read.choices
        assert (choice.message.content, choice.finish_reason) == ("Let me look. ", "tool_calls")
        [call] = choice.message.tool_calls or []
        assert call.type == "function"
        assert (call.id, call.function.name, call.function.arguments) == (
            "call_1",
            "get_weather",
            '{"city":"Izmir"}',
        )
        assert "extra_content" not in call.to_dict()
    assert final.id == whole.id


async def test_the_sdk_keeps_a_calls_signature_chunk_by_chunk_by_its_helper_and_whole() -> None:
    """From `called_signed.sse` and `called_signed.json`: the call's sixth member, which
    the SDK has no field for, is kept as it came, in the chunk's call, in the final
    message of the `stream()` helper and in the whole answer's, so that a program that
    hands the message back sends it back."""
    async with replaying("called_signed.sse") as sdk:
        chunked = [
            call.to_dict()
            async for chunk in await sdk.chat.completions.create(
                model="standard", messages=question(), tools=[WEATHER], stream=True
            )
            for choice in chunk.choices
            for call in choice.delta.tool_calls or ()
        ]
    async with (
        replaying("called_signed.sse") as sdk,
        sdk.chat.completions.stream(
            model="standard", messages=question(), tools=[WEATHER]
        ) as stream,
    ):
        async for _ in stream:
            pass
        final = await stream.get_final_completion()
    async with replaying("called_signed.json") as sdk:
        whole = await sdk.chat.completions.create(
            model="standard", messages=question(), tools=[WEATHER]
        )

    [in_its_chunk] = chunked
    assert in_its_chunk["extra_content"] == SIGNED
    for read in (final, whole):
        [choice] = read.choices
        assert choice.finish_reason == "tool_calls"
        [call] = choice.message.tool_calls or []
        assert call.type == "function"
        assert (call.id, call.function.name, call.function.arguments) == (
            "call_1",
            "get_weather",
            '{"city":"Izmir"}',
        )
        assert call.to_dict()["extra_content"] == SIGNED
    assert final.id == whole.id
