"""The official OpenAI SDK reads fakellm's responses: proof that the wire format is right."""

import json
import struct
from collections.abc import AsyncIterator
from typing import Any

import httpx2
import pytest
from fastapi import FastAPI
from openai import APIError, APIStatusError, AsyncOpenAI, NotFoundError, RateLimitError
from openai.types import CompletionUsage
from openai.types.chat import ChatCompletionMessageParam

from actio_fakellm.app import vector_of

pytestmark = pytest.mark.anyio

HELLO: list[ChatCompletionMessageParam] = [{"role": "user", "content": "hello there"}]


@pytest.fixture
async def sdk(app: FastAPI) -> AsyncIterator[AsyncOpenAI]:
    """The SDK's async client, sending its requests straight to the app."""
    http_client = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app))
    async with AsyncOpenAI(
        api_key="unused", base_url="http://fakellm/v1", http_client=http_client, max_retries=0
    ) as client:
        yield client


async def test_sdk_reads_a_completion(sdk: AsyncOpenAI) -> None:
    completion = await sdk.chat.completions.create(model="fake-chat", messages=HELLO)

    assert completion.choices[0].message.content == "Echo: hello there"
    assert completion.usage is not None
    assert completion.usage.total_tokens == 5


async def test_sdk_reads_a_stream_with_usage(sdk: AsyncOpenAI) -> None:
    stream = await sdk.chat.completions.create(
        model="fake-chat", messages=HELLO, stream=True, stream_options={"include_usage": True}
    )
    text = ""
    usage: CompletionUsage | None = None
    async for chunk in stream:
        if chunk.choices:
            text += chunk.choices[0].delta.content or ""
        if chunk.usage is not None:
            usage = chunk.usage

    assert text == "Echo: hello there"
    assert usage is not None
    assert usage.completion_tokens == 3


TEXTS = ["Velora Cycles opens at nine.", "Zincir yağı kasanın yanında satılır."]


def as_32_bit(vector: list[float]) -> list[float]:
    """Each number as the nearest 32-bit float, read back: what a vector sent as base64
    holds."""
    return list(struct.unpack(f"<{len(vector)}f", struct.pack(f"<{len(vector)}f", *vector)))


async def test_sdk_reads_embeddings_it_asks_for_as_base64_unless_told(app: FastAPI) -> None:
    """Told no format, the SDK asks for `base64`, and hands back the numbers it reads
    from it, as lists of floats."""
    sent: list[dict[str, Any]] = []

    async def seen(request: httpx2.Request) -> None:
        sent.append(json.loads(request.content))

    http_client = httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), event_hooks={"request": [seen]}
    )
    async with AsyncOpenAI(
        api_key="unused", base_url="http://fakellm/v1", http_client=http_client, max_retries=0
    ) as sdk:
        response = await sdk.embeddings.create(model="fake-chat", input=TEXTS)

    assert sent == [{"model": "fake-chat", "input": TEXTS, "encoding_format": "base64"}]
    assert [entry.index for entry in response.data] == [0, 1]
    for entry, text in zip(response.data, TEXTS, strict=True):
        assert isinstance(entry.embedding, list)
        assert all(isinstance(number, float) for number in entry.embedding)
        assert entry.embedding == as_32_bit(vector_of(text))
    assert (response.usage.prompt_tokens, response.usage.total_tokens) == (10, 10)


async def test_sdk_reads_embeddings_asked_for_as_numbers(sdk: AsyncOpenAI) -> None:
    response = await sdk.embeddings.create(
        model="fake-chat", input=TEXTS, encoding_format="float", dimensions=256
    )

    assert [entry.embedding for entry in response.data] == [vector_of(text, 256) for text in TEXTS]
    assert response.model == "fake-chat"


async def test_sdk_raises_not_found_for_a_model_that_doesnt_embed_here(sdk: AsyncOpenAI) -> None:
    with pytest.raises(NotFoundError, match="does not exist"):
        await sdk.embeddings.create(model="text-embedding-9", input=TEXTS)


async def test_sdk_lists_the_models(sdk: AsyncOpenAI) -> None:
    assert [model.id async for model in sdk.models.list()] == ["fake-chat", "fake-quiet"]


async def test_sdk_raises_not_found_for_an_unknown_model(sdk: AsyncOpenAI) -> None:
    with pytest.raises(NotFoundError, match="does not exist"):
        await sdk.chat.completions.create(model="gpt-9", messages=HELLO)


CALL: list[ChatCompletionMessageParam] = [
    {"role": "user", "content": '[[call: get_weather {"city": "Izmir"}]] Weather in Izmir?'}
]


async def test_sdk_reads_a_tool_call(sdk: AsyncOpenAI) -> None:
    completion = await sdk.chat.completions.create(model="fake-chat", messages=CALL)

    choice = completion.choices[0]
    assert choice.finish_reason == "tool_calls"
    assert choice.message.tool_calls is not None
    [call] = choice.message.tool_calls
    assert call.type == "function"
    assert (call.id, call.function.name) == ("call_fake_000001", "get_weather")
    assert json.loads(call.function.arguments) == {"city": "Izmir"}


async def test_sdk_puts_a_streamed_tool_call_together(sdk: AsyncOpenAI) -> None:
    stream = await sdk.chat.completions.create(model="fake-chat", messages=CALL, stream=True)
    name, arguments, finish_reason = "", "", None
    async for chunk in stream:
        choice = chunk.choices[0]
        for part in choice.delta.tool_calls or []:
            assert part.index == 0
            assert part.function is not None
            name += part.function.name or ""
            arguments += part.function.arguments or ""
        finish_reason = choice.finish_reason or finish_reason

    assert name == "get_weather"
    assert json.loads(arguments) == {"city": "Izmir"}
    assert finish_reason == "tool_calls"


async def test_sdk_raises_its_rate_limit_error_for_a_scripted_429(sdk: AsyncOpenAI) -> None:
    messages: list[ChatCompletionMessageParam] = [{"role": "user", "content": "[[fail: 429]] hi"}]
    with pytest.raises(RateLimitError, match="scripted failure"):
        await sdk.chat.completions.create(model="fake-chat", messages=messages)


SIGNED_CALL: list[ChatCompletionMessageParam] = [
    {
        "role": "user",
        "content": '[[call: get_weather {"city": "Izmir"}]] [[signature: c2lnbmF0dXJl]] Weather?',
    }
]


async def test_sdk_keeps_a_calls_signature_and_hands_it_back_with_the_message(
    sdk: AsyncOpenAI,
) -> None:
    """The SDK keeps the member it has no field for on the call it read, and writes it
    again when its program hands the message back: the echo after the result names it."""
    called = await sdk.chat.completions.create(model="fake-chat", messages=SIGNED_CALL)
    message = called.choices[0].message
    [call] = message.tool_calls or []
    assert call.to_dict()["extra_content"] == {"google": {"thought_signature": "c2lnbmF0dXJl"}}

    answered = await sdk.chat.completions.create(
        model="fake-chat",
        messages=[
            *SIGNED_CALL,
            message,  # type: ignore[list-item] # the SDK's own, as programs send it
            {"role": "tool", "tool_call_id": call.id, "content": "18 degrees"},
        ],
    )

    assert answered.choices[0].message.content == "Echo: 18 degrees Signed: c2lnbmF0dXJl"


async def test_sdk_raises_its_api_error_for_the_error_a_stream_ends_with(
    sdk: AsyncOpenAI,
) -> None:
    """After the words that came, as for Groq's refusal of an answer it has streamed: an
    error with no status, which the SDK can't try again."""
    messages: list[ChatCompletionMessageParam] = [
        {"role": "user", "content": "[[error: tool_use_failed]] hello there"}
    ]
    stream = await sdk.chat.completions.create(model="fake-chat", messages=messages, stream=True)
    text = ""

    async def read() -> None:
        nonlocal text
        async for chunk in stream:
            text += chunk.choices[0].delta.content or ""

    with pytest.raises(APIError) as raised:
        await read()

    assert text == "Echo: hello there"
    assert not isinstance(raised.value, APIStatusError)
    assert raised.value.message == "fakellm: scripted error (tool_use_failed)"
    assert (raised.value.type, raised.value.code) == ("invalid_request_error", "tool_use_failed")
    assert raised.value.body == {
        "message": "fakellm: scripted error (tool_use_failed)",
        "type": "invalid_request_error",
        "code": "tool_use_failed",
        "failed_generation": "Echo: hello there",
        "status_code": 400,
    }
