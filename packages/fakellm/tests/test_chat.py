"""The Chat Completions endpoint, checked against OpenAI's wire format."""

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from actio_fakellm.app import DEFAULT_MODELS, create_app, read_script
from actio_fakellm.schemas import ChatCompletionRequest, Message

pytestmark = pytest.mark.anyio

URL = "/v1/chat/completions"
HELLO = {"role": "user", "content": "hello there"}


async def test_reply_echoes_the_last_user_message(client: httpx.AsyncClient, now: int) -> None:
    system = {"role": "system", "content": "Be brief."}
    response = await client.post(URL, json={"model": "fake-chat", "messages": [system, HELLO]})

    assert response.status_code == 200
    assert response.json() == {
        "id": "chatcmpl-fake-000001",
        "object": "chat.completion",
        "created": now,
        "model": "fake-chat",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "Echo: hello there"},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 4, "completion_tokens": 3, "total_tokens": 7},
    }


@pytest.mark.parametrize("limit", ["max_completion_tokens", "max_tokens"])
async def test_output_limit_cuts_the_reply_short(client: httpx.AsyncClient, limit: str) -> None:
    response = await client.post(URL, json={"model": "fake-chat", "messages": [HELLO], limit: 2})

    body = response.json()
    assert body["choices"][0]["message"]["content"] == "Echo: hello "
    assert body["choices"][0]["finish_reason"] == "length"
    assert body["usage"]["completion_tokens"] == 2


async def test_text_parts_of_a_multi_part_message_are_read(client: httpx.AsyncClient) -> None:
    parts = [
        {"type": "text", "text": "hello"},
        {"type": "image_url", "image_url": {"url": "data:,"}},
        {"type": "text", "text": "there"},
    ]
    message = {"role": "user", "content": parts}
    response = await client.post(URL, json={"model": "fake-chat", "messages": [message]})

    assert response.json()["choices"][0]["message"]["content"] == "Echo: hello there"


async def test_each_completion_gets_the_next_id(client: httpx.AsyncClient) -> None:
    request = {"model": "fake-chat", "messages": [HELLO]}
    first = (await client.post(URL, json=request)).json()
    second = (await client.post(URL, json=request)).json()

    assert [first["id"], second["id"]] == ["chatcmpl-fake-000001", "chatcmpl-fake-000002"]
    assert first["choices"] == second["choices"]


async def stream_events(client: httpx.AsyncClient, request: dict[str, Any]) -> list[str]:
    """POST a streaming request and return the `data:` payloads in order."""
    async with client.stream("POST", URL, json=request | {"stream": True}) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        return [line.removeprefix("data: ") async for line in response.aiter_lines() if line]


async def test_stream_sends_role_then_tokens_then_finish(
    client: httpx.AsyncClient, now: int
) -> None:
    events = await stream_events(client, {"model": "fake-chat", "messages": [HELLO]})

    assert events[-1] == "[DONE]"
    chunks = [json.loads(event) for event in events[:-1]]
    assert {(c["id"], c["object"], c["created"], c["model"]) for c in chunks} == {
        ("chatcmpl-fake-000001", "chat.completion.chunk", now, "fake-chat")
    }
    deltas = [c["choices"][0]["delta"] for c in chunks]
    assert deltas[0] == {"role": "assistant", "content": ""}
    assert "".join(delta["content"] or "" for delta in deltas) == "Echo: hello there"
    assert [c["choices"][0]["finish_reason"] for c in chunks] == [None, None, None, None, "stop"]
    assert all(c["usage"] is None for c in chunks)


async def test_stream_ends_with_a_usage_chunk_when_asked(client: httpx.AsyncClient) -> None:
    request = {"model": "fake-chat", "messages": [HELLO], "stream_options": {"include_usage": True}}
    events = await stream_events(client, request)

    usage_chunk = json.loads(events[-2])
    assert usage_chunk["choices"] == []
    assert usage_chunk["usage"] == {"prompt_tokens": 2, "completion_tokens": 3, "total_tokens": 5}
    assert events[-1] == "[DONE]"


async def test_unknown_model_is_an_openai_style_404(client: httpx.AsyncClient) -> None:
    response = await client.post(URL, json={"model": "gpt-9", "messages": [HELLO]})

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "message": "The model `gpt-9` does not exist.",
            "type": "invalid_request_error",
            "param": "model",
            "code": "model_not_found",
        }
    }


async def test_invalid_request_is_an_openai_style_400(client: httpx.AsyncClient) -> None:
    response = await client.post(URL, json={"model": "fake-chat", "messages": []})

    assert response.status_code == 400
    error = response.json()["error"]
    assert (error["type"], error["param"], error["code"]) == (
        "invalid_request_error",
        "messages",
        None,
    )


async def test_models_lists_the_served_models(client: httpx.AsyncClient) -> None:
    response = await client.get("/v1/models")

    assert response.json() == {
        "object": "list",
        "data": [
            {"id": "fake-chat", "object": "model", "created": 0, "owned_by": "fakellm"},
            {"id": "fake-quiet", "object": "model", "created": 0, "owned_by": "fakellm"},
        ],
    }


async def test_healthz_reports_ok(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz")

    assert response.json() == {"status": "ok"}


# --- Scripted replies: directives in the last user message ----------------------------


def asking(content: str, **fields: Any) -> dict[str, Any]:
    return {"model": "fake-chat", "messages": [{"role": "user", "content": content}], **fields}


async def test_think_puts_reasoning_before_the_answer(client: httpx.AsyncClient) -> None:
    response = await client.post(URL, json=asking("[[think: two plus two]] What is 2+2?"))

    body = response.json()
    assert body["choices"][0]["message"] == {
        "role": "assistant",
        "content": "Echo: What is 2+2?",  # the directive is left out of the echo
        "reasoning": "two plus two",
    }
    assert body["usage"] == {"prompt_tokens": 7, "completion_tokens": 7, "total_tokens": 14}


async def test_think_streams_reasoning_deltas_first(client: httpx.AsyncClient) -> None:
    events = await stream_events(client, asking("[[think: two plus two]] What is 2+2?"))

    deltas = [json.loads(event)["choices"][0]["delta"] for event in events[:-1]]
    assert deltas[0] == {"role": "assistant", "content": ""}  # no reasoning key when unset
    assert [delta.get("reasoning") for delta in deltas[1:4]] == ["two ", "plus ", "two"]
    assert "".join(delta["content"] or "" for delta in deltas) == "Echo: What is 2+2?"


async def test_the_output_limit_cuts_the_reasoning_first(client: httpx.AsyncClient) -> None:
    request = asking("[[think: two plus two]] What is 2+2?", max_completion_tokens=2)
    choice = (await client.post(URL, json=request)).json()["choices"][0]

    assert choice["message"] == {"role": "assistant", "content": "", "reasoning": "two plus "}
    assert choice["finish_reason"] == "length"


async def test_call_returns_a_tool_call_instead_of_an_answer(client: httpx.AsyncClient) -> None:
    response = await client.post(URL, json=asking('[[call: get_weather {"city": "Izmir"}]] Go'))

    body = response.json()
    assert body["choices"][0] == {
        "index": 0,
        "message": {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_fake_000001",
                    "type": "function",
                    "function": {"name": "get_weather", "arguments": '{"city": "Izmir"}'},
                }
            ],
        },
        "finish_reason": "tool_calls",
    }
    assert body["usage"]["completion_tokens"] == 3  # the name, and two words of arguments


async def test_call_streams_its_arguments_in_fragments(client: httpx.AsyncClient) -> None:
    events = await stream_events(client, asking('[[call: get_weather {"city": "Izmir"}]] Go'))

    chunks = [json.loads(event) for event in events[:-1]]
    parts = [part for c in chunks for part in c["choices"][0]["delta"].get("tool_calls", [])]
    assert parts == [
        {
            "index": 0,
            "id": "call_fake_000001",
            "type": "function",
            "function": {"name": "get_weather", "arguments": ""},
        },
        {"index": 0, "function": {"arguments": '{"city": "Iz'}},
        {"index": 0, "function": {"arguments": 'mir"}'}},
    ]
    assert chunks[-1]["choices"][0]["finish_reason"] == "tool_calls"
    assert all(not c["choices"][0]["delta"]["content"] for c in chunks)


async def test_two_calls_get_their_own_index_and_id(client: httpx.AsyncClient) -> None:
    response = await client.post(URL, json=asking("[[call: first]] [[call: second {}]] Go"))

    calls = response.json()["choices"][0]["message"]["tool_calls"]
    assert [(call["id"], call["function"]) for call in calls] == [
        ("call_fake_000001", {"name": "first", "arguments": "{}"}),
        ("call_fake_000002", {"name": "second", "arguments": "{}"}),
    ]


IZMIR = '[[call: get_weather {"city": "Izmir"}]]'
SIGNED = {"google": {"thought_signature": "c2lnbmF0dXJl"}}
"""A call's member with its thought's signature, as the Gemini API writes it."""


async def test_signature_signs_the_call_scripted_before_it(client: httpx.AsyncClient) -> None:
    """As the Gemini API's layer gives a call its thought's signature. It counts for
    nothing: what is written is counted as without it."""
    signed = await client.post(URL, json=asking(f"{IZMIR} [[signature: c2lnbmF0dXJl]] Go"))
    unsigned = await client.post(URL, json=asking(f"{IZMIR} Go"))

    assert signed.json()["choices"][0]["message"]["tool_calls"] == [
        {
            "id": "call_fake_000001",
            "type": "function",
            "function": {"name": "get_weather", "arguments": '{"city": "Izmir"}'},
            "extra_content": SIGNED,
        }
    ]
    assert signed.json()["usage"]["completion_tokens"] == 3
    assert unsigned.json()["usage"]["completion_tokens"] == 3
    # A call without one has no such member at all.
    [call] = unsigned.json()["choices"][0]["message"]["tool_calls"]
    assert "extra_content" not in call


async def test_a_call_after_the_signed_one_has_no_signature_of_its_own(
    client: httpx.AsyncClient,
) -> None:
    """As the Gemini API signs the first of two calls at once, and not the second."""
    request = asking("[[call: first]] [[signature: c2lnbmF0dXJl]] [[call: second]] Go")

    calls = (await client.post(URL, json=request)).json()["choices"][0]["message"]["tool_calls"]

    assert [call["function"]["name"] for call in calls] == ["first", "second"]
    assert calls[0]["extra_content"] == SIGNED
    assert "extra_content" not in calls[1]


async def test_a_streamed_call_carries_its_signature_on_its_opening_fragment_alone(
    client: httpx.AsyncClient,
) -> None:
    events = await stream_events(
        client, asking(f"{IZMIR} [[signature: c2lnbmF0dXJl]] [[call: second]] Go")
    )

    chunks = [json.loads(event) for event in events[:-1]]
    parts = [part for c in chunks for part in c["choices"][0]["delta"].get("tool_calls", [])]
    assert parts == [
        {
            "index": 0,
            "id": "call_fake_000001",
            "type": "function",
            "function": {"name": "get_weather", "arguments": ""},
            "extra_content": SIGNED,
        },
        {"index": 0, "function": {"arguments": '{"city": "Iz'}},
        {"index": 0, "function": {"arguments": 'mir"}'}},
        {
            "index": 1,
            "id": "call_fake_000002",
            "type": "function",
            "function": {"name": "second", "arguments": ""},
        },
        {"index": 1, "function": {"arguments": "{}"}},
    ]


async def test_after_a_tool_result_the_reply_echoes_it(client: httpx.AsyncClient) -> None:
    """So a scripted tool call isn't repeated for ever: the next step gets a plain answer."""
    messages = [
        {"role": "user", "content": "[[call: get_weather]] Weather?"},
        {"role": "assistant", "content": None, "tool_calls": []},
        {"role": "tool", "tool_call_id": "call_fake_000001", "content": "[[fail: 500]] 18 degrees"},
    ]
    response = await client.post(URL, json={"model": "fake-chat", "messages": messages})

    # A directive inside a tool's result is just text: only the user scripts the fake.
    assert response.json()["choices"][0]["message"]["content"] == "Echo: [[fail: 500]] 18 degrees"


def sent_back(*signatures: Any) -> dict[str, Any]:
    """A call as a client sends it back in an earlier answer, with `signatures` in the
    place the Gemini API reads a thought's signature from; none, without the member."""
    call: dict[str, Any] = {
        "id": "call_fake_000001",
        "type": "function",
        "function": {"name": "get_weather", "arguments": "{}"},
    }
    if signatures:
        [signature] = signatures
        call["extra_content"] = {"google": {"thought_signature": signature}}
    return call


def after(*answers: dict[str, Any]) -> dict[str, Any]:
    """A request whose last message is a tool's result, after these earlier answers."""
    return {
        "model": "fake-chat",
        "messages": [
            {"role": "user", "content": "[[call: get_weather]] Weather?"},
            *answers,
            {"role": "tool", "tool_call_id": "call_fake_000001", "content": "18 degrees"},
        ],
    }


def calling(*calls: Any) -> dict[str, Any]:
    """An earlier answer of `calls`."""
    return {"role": "assistant", "content": None, "tool_calls": list(calls)}


@pytest.mark.parametrize(
    ("asked", "said"),
    [
        (after(calling(sent_back("c2lnbmF0dXJl"))), "Echo: 18 degrees Signed: c2lnbmF0dXJl"),
        (
            after(calling(sent_back("first"), sent_back("second"))),
            "Echo: 18 degrees Signed: first second",
        ),
        (
            after(calling(sent_back("first")), calling(sent_back(), sent_back("second"))),
            "Echo: 18 degrees Signed: first second",
        ),
        (after(calling(sent_back())), "Echo: 18 degrees"),
    ],
    ids=["one", "two calls of an answer", "two answers, a call between unsigned", "none"],
)
async def test_after_a_tool_result_the_echo_names_the_signatures_sent_back(
    client: httpx.AsyncClient, asked: dict[str, Any], said: str
) -> None:
    """In the request's order, after the result: a test sees from the reply alone what a
    client sent back. Without any, the reply is the echo alone, as ever."""
    response = await client.post(URL, json=asked)

    assert response.json()["choices"][0]["message"]["content"] == said
    assert response.json()["usage"]["completion_tokens"] == len(said.split())


@pytest.mark.parametrize(
    "answer",
    [
        calling(sent_back("")),
        calling(sent_back(None)),
        calling(sent_back(42)),
        calling(sent_back({"text": "c2ln"})),
        calling(sent_back() | {"extra_content": {"google": "c2ln"}}),
        calling(sent_back() | {"extra_content": "c2ln"}),
        calling("c2ln"),
        {"role": "assistant", "content": None, "tool_calls": {"extra_content": SIGNED}},
        {"role": "user", "content": "Weather?", "tool_calls": [sent_back("c2ln")]},
    ],
    ids=[
        "empty",
        "null",
        "a number",
        "an object",
        "google no object",
        "extra_content no object",
        "a call no object",
        "calls no list",
        "a user's message",
    ],
)
async def test_what_isnt_a_signature_sent_back_leaves_the_echo_alone(
    client: httpx.AsyncClient, answer: dict[str, Any]
) -> None:
    """A member of another type there is no signature, and no error: the calls are a
    message's extra members, as they came. And only an earlier answer sends calls back."""
    response = await client.post(URL, json=after(answer))

    assert response.status_code == 200
    assert response.json()["choices"][0]["message"]["content"] == "Echo: 18 degrees"


async def test_directives_in_earlier_messages_are_ignored(client: httpx.AsyncClient) -> None:
    messages = [
        {"role": "user", "content": "[[fail: 503]] first"},
        {"role": "assistant", "content": "ok"},
        {"role": "user", "content": "second"},
    ]
    response = await client.post(URL, json={"model": "fake-chat", "messages": messages})

    assert response.json()["choices"][0]["message"]["content"] == "Echo: second"


@pytest.mark.parametrize(
    ("directive", "status", "kind", "code"),
    [
        ("[[fail: 503]]", 503, "server_error", None),
        (
            "[[fail: 400 context_length_exceeded]]",
            400,
            "invalid_request_error",
            "context_length_exceeded",
        ),
    ],
)
async def test_fail_answers_with_an_openai_style_error(
    client: httpx.AsyncClient, directive: str, status: int, kind: str, code: str | None
) -> None:
    response = await client.post(URL, json=asking(f"{directive} hello", stream=True))

    assert response.status_code == status
    assert response.json() == {
        "error": {
            "message": f"fakellm: scripted failure ({status})",
            "type": kind,
            "param": None,
            "code": code,
        }
    }
    assert "retry-after" not in response.headers


async def test_a_scripted_429_says_when_to_retry(client: httpx.AsyncClient) -> None:
    response = await client.post(URL, json=asking("[[fail: 429]] hello"))

    assert response.status_code == 429
    assert response.headers["retry-after"] == "1"


@pytest.mark.parametrize(
    ("directives", "seconds"),
    [
        ("[[fail: 429]] [[retry-after: 30]]", "30"),
        ("[[retry-after: 83280]] [[fail: 429]]", "83280"),
        ("[[fail: 429]] [[retry-after: 0]]", "0"),
    ],
    ids=["30 seconds", "23 hours, named first", "none at all"],
)
async def test_retry_after_says_how_long_a_scripted_429_asks_to_wait(
    client: httpx.AsyncClient, directives: str, seconds: str
) -> None:
    response = await client.post(URL, json=asking(f"{directives} hello", stream=True))

    assert response.status_code == 429
    assert response.headers["retry-after"] == seconds
    assert response.json()["error"]["message"] == "fakellm: scripted failure (429)"


async def test_retry_after_changes_nothing_but_a_scripted_429(client: httpx.AsyncClient) -> None:
    """With another status there is no `Retry-After`, and without `[[fail: ...]]` the
    reply is an echo, without the directive."""
    failed = await client.post(URL, json=asking("[[fail: 503]] [[retry-after: 30]] hello"))
    answered = await client.post(URL, json=asking("[[retry-after: 30]] hello"))

    assert failed.status_code == 503
    assert "retry-after" not in failed.headers
    assert answered.status_code == 200
    assert "retry-after" not in answered.headers
    assert answered.json()["choices"][0]["message"]["content"] == "Echo: hello"


async def test_drop_ends_the_stream_without_finishing_it(client: httpx.AsyncClient) -> None:
    events = await stream_events(client, asking("[[drop: 2]] hello there"))

    chunks = [json.loads(event) for event in events]  # no "[DONE]" among them
    assert [c["choices"][0]["delta"]["content"] for c in chunks] == ["", "Echo: ", "hello "]
    assert all(c["choices"][0]["finish_reason"] is None for c in chunks)


async def stream_lines(client: httpx.AsyncClient, request: dict[str, Any]) -> list[str]:
    """POST a streaming request and return the lines of its body that aren't empty, as
    they came: an event's other fields too."""
    async with client.stream("POST", URL, json=request | {"stream": True}) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        return [line async for line in response.aiter_lines() if line]


def scripted_error(code: str, written: str) -> dict[str, Any]:
    """The error a stream ends with for `[[error: code]]`, as Groq's layer writes one,
    quoting what the reply wrote."""
    return {
        "error": {
            "message": f"fakellm: scripted error ({code})",
            "type": "invalid_request_error",
            "code": code,
            "failed_generation": written,
            "status_code": 400,
        }
    }


def chunks_of(lines: list[str]) -> list[dict[str, Any]]:
    """The chunks of lines that are each a `data:` field of one."""
    assert all(line.startswith("data: {") for line in lines)
    return [json.loads(line.removeprefix("data: ")) for line in lines]


async def test_error_ends_a_stream_with_an_error_event_in_the_place_of_its_finish(
    client: httpx.AsyncClient,
) -> None:
    """As Groq's layer refuses an answer it has streamed: the reasoning and the words as
    ever, then a line `event: error` and the error, which quotes the words. No finish
    reason, no usage, no `[DONE]`, though the usage was asked for."""
    request = asking(
        "[[think: hm]] [[error: tool_use_failed]] hello there",
        stream_options={"include_usage": True},
    )

    *data, event, error = await stream_lines(client, request)

    chunks = chunks_of(data)
    deltas = [c["choices"][0]["delta"] for c in chunks]
    assert [delta.get("reasoning") for delta in deltas] == [None, "hm", None, None, None]
    assert [delta["content"] for delta in deltas] == ["", None, "Echo: ", "hello ", "there"]
    assert all(c["choices"][0]["finish_reason"] is None for c in chunks)
    assert all(c["usage"] is None for c in chunks)
    assert event == "event: error"
    assert error.startswith("data: {")
    assert json.loads(error.removeprefix("data: ")) == scripted_error(
        "tool_use_failed", "Echo: hello there"
    )


async def test_error_comes_after_a_streamed_call(client: httpx.AsyncClient) -> None:
    """A call is no words: the error quotes none."""
    *data, event, error = await stream_lines(
        client, asking(f"{IZMIR} [[signature: c2lnbmF0dXJl]] [[error: tool_use_failed]] Go")
    )

    parts = [p for c in chunks_of(data) for p in c["choices"][0]["delta"].get("tool_calls", [])]
    assert [part.get("id") for part in parts] == ["call_fake_000001", None, None]
    assert parts[0]["extra_content"] == SIGNED
    assert event == "event: error"
    assert json.loads(error.removeprefix("data: ")) == scripted_error("tool_use_failed", "")


async def test_error_with_drop_comes_after_the_tokens_that_came(
    client: httpx.AsyncClient,
) -> None:
    """`[[drop: N]]` cuts the stream, and the error still ends it, quoting what came."""
    *data, event, error = await stream_lines(
        client, asking("[[error: some-code_2]] [[drop: 2]] hello there")
    )

    chunks = chunks_of(data)
    assert [c["choices"][0]["delta"]["content"] for c in chunks] == ["", "Echo: ", "hello "]
    assert event == "event: error"
    assert json.loads(error.removeprefix("data: ")) == scripted_error("some-code_2", "Echo: hello ")


async def test_error_refuses_a_reply_that_is_not_streamed_with_a_400_of_its_code(
    client: httpx.AsyncClient,
) -> None:
    """As Groq answers a whole request it refuses."""
    response = await client.post(URL, json=asking("[[error: tool_use_failed]] hello"))

    assert response.status_code == 400
    assert response.json() == {
        "error": {
            "message": "fakellm: scripted error (tool_use_failed)",
            "type": "invalid_request_error",
            "param": None,
            "code": "tool_use_failed",
        }
    }


@pytest.mark.parametrize("stream", [False, True])
async def test_fail_comes_before_error(client: httpx.AsyncClient, stream: bool) -> None:
    """A status is the answer's first line: with both scripted, the request fails with
    its status, and nothing is streamed that an error could end."""
    request = asking("[[error: tool_use_failed]] [[fail: 503]] hello", stream=stream)

    response = await client.post(URL, json=request)

    assert response.status_code == 503
    assert response.headers["content-type"] == "application/json"
    assert response.json()["error"]["message"] == "fakellm: scripted failure (503)"
    assert response.json()["error"]["code"] is None


@pytest.mark.parametrize("stream", [False, True])
async def test_delay_waits_before_answering(client: httpx.AsyncClient, stream: bool) -> None:
    started = time.monotonic()
    response = await client.post(URL, json=asking("[[delay: 0.2]] hello", stream=stream))

    assert response.status_code == 200
    assert time.monotonic() - started >= 0.2


async def test_pace_waits_between_the_pieces_of_a_stream(client: httpx.AsyncClient) -> None:
    """A real model takes its time over an answer. A test that stops one half-way, or
    watches a page follow it, needs the fake to take some too."""
    started = time.monotonic()
    events = await stream_events(client, asking("[[pace: 0.05]] one two three"))

    # The role, four tokens and the finish: five waits between six pieces.
    contents = [json.loads(event)["choices"][0]["delta"].get("content") for event in events[:-1]]
    assert contents == ["", "Echo: ", "one ", "two ", "three", None]
    assert time.monotonic() - started >= 5 * 0.05


async def test_pace_changes_nothing_in_a_reply_that_is_not_streamed(
    client: httpx.AsyncClient,
) -> None:
    started = time.monotonic()
    response = await client.post(URL, json=asking("[[pace: 1]] one two three", stream=False))

    assert response.json()["choices"][0]["message"]["content"] == "Echo: one two three"
    assert time.monotonic() - started < 1


@pytest.mark.parametrize(
    "directive",
    [
        "[[dance: now]]",
        "[[fail: 200]]",
        "[[fail: soon]]",
        "[[call: f not-json]]",
        "[[call: f [1, 2]]]",
        "[[drop: -1]]",
        "[[delay: 3600]]",
        "[[pace: -0.1]]",
        "[[pace: 60]]",
        "[[pace: slowly]]",
        "[[say: ]]",
        "[[retry-after: -1]]",
        "[[retry-after: 1.5]]",
        "[[retry-after: +30]]",
        "[[retry-after: soon]]",
        "[[retry-after: ]]",
        "[[signature: c2ln]] [[call: f]]",
        "[[call: f]] [[signature: c2ln]] [[signature: c2ln]]",
        "[[call: f]] [[signature: ]]",
        "[[error: ]]",
        "[[error: two words]]",
        "[[error: a.b]]",
        "[[only: ]]",
        "[[only: gpt-9]]",
        "[[only: fake-chat]] [[only: fake-chat]]",
        "[[only: fake-chat]] [[only: fake-quiet]]",
    ],
)
async def test_a_directive_that_cannot_be_read_is_a_400(
    client: httpx.AsyncClient, directive: str
) -> None:
    """A typo in a test's script should fail that test, not be echoed back as text."""
    response = await client.post(URL, json=asking(f"{directive} hello"))

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["message"].startswith("fakellm: ")
    assert error["param"] == "messages"


# --- The quiet model: it says only what it is told ------------------------------------


def asking_quietly(content: str, **fields: Any) -> dict[str, Any]:
    return asking(content, **fields) | {"model": "fake-quiet"}


@pytest.mark.parametrize(
    "messages",
    [
        [{"role": "user", "content": "How do I fix a flat tyre?"}],
        [
            {"role": "user", "content": "[[call: get_weather]] Weather?"},
            {"role": "assistant", "content": None, "tool_calls": []},
            {"role": "tool", "tool_call_id": "call_fake_000001", "content": "18 degrees"},
        ],
        after(calling(sent_back("c2lnbmF0dXJl")))["messages"],
    ],
    ids=["a question", "a tool's result", "a tool's result after a signed call"],
)
async def test_the_quiet_model_says_nothing_by_itself_and_finishes(
    client: httpx.AsyncClient, messages: list[dict[str, Any]]
) -> None:
    response = await client.post(URL, json={"model": "fake-quiet", "messages": messages})

    body = response.json()
    assert response.status_code == 200
    assert body["model"] == "fake-quiet"
    assert body["choices"] == [
        {"index": 0, "message": {"role": "assistant", "content": ""}, "finish_reason": "stop"}
    ]
    assert body["usage"]["completion_tokens"] == 0
    assert body["usage"]["prompt_tokens"] > 0  # what it read is counted as ever


async def test_the_quiet_model_streams_a_finished_reply_without_text(
    client: httpx.AsyncClient,
) -> None:
    request = asking_quietly("How do I fix a flat tyre?", stream_options={"include_usage": True})

    events = await stream_events(client, request)

    assert events[-1] == "[DONE]"
    chunks = [json.loads(event) for event in events[:-1]]
    deltas = [c["choices"][0]["delta"] for c in chunks if c["choices"]]
    assert "".join(delta["content"] or "" for delta in deltas) == ""
    assert [c["choices"][0]["finish_reason"] for c in chunks if c["choices"]] == [None, "stop"]
    assert chunks[-1]["usage"]["completion_tokens"] == 0


@pytest.mark.parametrize(
    ("content", "said"),
    [
        ("[[say: Flat tyres]] How do I fix a puncture?", "Flat tyres"),
        ("[[say: Flat]] How do I fix a puncture? [[say: tyres]]", "Flat tyres"),
    ],
    ids=["once", "twice, in order"],
)
async def test_the_quiet_model_says_what_it_is_told(
    client: httpx.AsyncClient, content: str, said: str
) -> None:
    response = await client.post(URL, json=asking_quietly(content))

    choice = response.json()["choices"][0]
    assert choice["message"]["content"] == said
    assert choice["finish_reason"] == "stop"
    assert response.json()["usage"]["completion_tokens"] == 2


async def test_the_quiet_model_takes_the_other_directives_too(
    client: httpx.AsyncClient,
) -> None:
    request = asking_quietly("[[think: tyres]] [[say: Flat tyres]] How do I fix a puncture?")

    message = (await client.post(URL, json=request)).json()["choices"][0]["message"]

    assert message == {"role": "assistant", "content": "Flat tyres", "reasoning": "tyres"}


async def test_the_echoing_model_leaves_what_it_is_told_to_say_out_of_its_echo(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post(URL, json=asking("[[say: Flat tyres]] How do I fix it?"))

    assert response.json()["choices"][0]["message"]["content"] == "Echo: How do I fix it?"


# --- One name alone: [[only: ...]] -----------------------------------------------------


FRAIL = "fake-frail"
"""A third name the fake serves, as the end-to-end stack's does: it echoes, as
`fake-chat` does, and a test has a question fail under it alone."""
ONLY = f"[[only: {FRAIL}]]"


@pytest.fixture
async def frail_too(now: int) -> AsyncIterator[httpx.AsyncClient]:
    """A client of a fake that serves `FRAIL` beside its two default names."""
    app = create_app(models=(*DEFAULT_MODELS, FRAIL), clock=lambda: now)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://fakellm") as client:
        yield client


def asking_as(model: str, content: str, **fields: Any) -> dict[str, Any]:
    return asking(content, **fields) | {"model": model}


def with_only(directives: str, named: str) -> str:
    """A question with `directives`, and `ONLY` before them or after its text."""
    if named == "first":
        return f"{ONLY} {directives} hello there"
    return f"{directives} hello there {ONLY}"


async def reply(client: httpx.AsyncClient, request: dict[str, Any]) -> tuple[Any, int]:
    """A reply that came, by what it says and nothing that differs from one request to
    the next: whole, its choices; streamed, each chunk's choices in order, its usage
    asked for. And the tokens it wrote. Not its id, which counts up, nor what it read,
    which counts every word of the message, its directives' too."""
    if request.get("stream"):
        events = await stream_events(client, request | {"stream_options": {"include_usage": True}})
        assert events[-1] == "[DONE]"
        chunks = [json.loads(event) for event in events[:-1]]
        return [chunk["choices"] for chunk in chunks], chunks[-1]["usage"]["completion_tokens"]
    response = await client.post(URL, json=request)
    assert response.status_code == 200
    assert "retry-after" not in response.headers
    body = response.json()
    return body["choices"], body["usage"]["completion_tokens"]


EVERY = [
    "[[fail: 503]]",
    "[[fail: 429]] [[retry-after: 10]]",
    "[[fail: 400 context_length_exceeded]]",
    "[[think: two plus two]]",
    '[[call: get_weather {"city": "Izmir"}]]',
    "[[call: get_weather]] [[signature: c2ln]]",
    "[[error: tool_use_failed]]",
    "[[drop: 1]]",
    "[[say: Flat tyres]]",
]
"""Every directive that changes what a reply says, or whether it comes. `[[delay: ...]]`
and `[[pace: ...]]` change only when, which the script says (below)."""


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize("named", ["first", "last"])
@pytest.mark.parametrize("directives", EVERY)
async def test_asked_under_another_name_the_reply_is_as_if_the_message_had_no_directive(
    frail_too: httpx.AsyncClient, directives: str, named: str, stream: bool
) -> None:
    """As a model of the stack fails, or is told to wait, where the one that stands in
    for it, asked the same question under another name, answers: whatever the
    directives, before `[[only: ...]]` or after it."""
    scripted = asking_as("fake-chat", with_only(directives, named), stream=stream)

    assert await reply(frail_too, scripted) == await reply(
        frail_too, asking_as("fake-chat", "hello there", stream=stream)
    )


async def test_asked_under_another_name_a_failure_kept_to_one_name_is_an_echo_counted_as_ever(
    frail_too: httpx.AsyncClient,
) -> None:
    response = await frail_too.post(URL, json=asking_as("fake-chat", f"{ONLY} [[fail: 503]] hi"))

    assert response.status_code == 200
    body = response.json()
    assert body["model"] == "fake-chat"
    assert body["choices"] == [
        {
            "index": 0,
            "message": {"role": "assistant", "content": "Echo: hi"},
            "finish_reason": "stop",
        }
    ]
    # What it read is every word of the message, as ever; what it wrote, the echo.
    assert body["usage"] == {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize("named", ["first", "last"])
@pytest.mark.parametrize(
    ("directives", "status", "retry_after"),
    [("[[fail: 503]]", 503, None), ("[[fail: 429]] [[retry-after: 10]]", 429, "10")],
    ids=["503", "429 with a wait"],
)
async def test_asked_under_the_name_it_gives_a_failure_is_what_it_says(
    frail_too: httpx.AsyncClient,
    directives: str,
    status: int,
    retry_after: str | None,
    named: str,
    stream: bool,
) -> None:
    response = await frail_too.post(
        URL, json=asking_as(FRAIL, with_only(directives, named), stream=stream)
    )

    assert response.status_code == status
    assert response.headers.get("retry-after") == retry_after
    assert response.json()["error"]["message"] == f"fakellm: scripted failure ({status})"


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize("named", ["first", "last"])
@pytest.mark.parametrize(
    "directives",
    [
        "[[think: two plus two]]",
        '[[call: get_weather {"city": "Izmir"}]] [[signature: c2ln]]',
        "[[say: Flat tyres]]",
    ],
)
async def test_asked_under_the_name_it_gives_the_reply_is_as_without_it(
    frail_too: httpx.AsyncClient, directives: str, named: str, stream: bool
) -> None:
    """The other directives do what they say, and the name changes nothing else: it is
    left out of the echo, as every directive is."""
    scripted = asking_as(FRAIL, with_only(directives, named), stream=stream)

    assert await reply(frail_too, scripted) == await reply(
        frail_too, asking_as(FRAIL, f"{directives} hello there", stream=stream)
    )


@pytest.mark.parametrize("named", ["first", "last"])
@pytest.mark.parametrize(
    ("model", "delay_s", "pace_s"),
    [(FRAIL, 30.0, 0.5), ("fake-chat", 0.0, 0.0)],
    ids=["the name", "another"],
)
async def test_a_delay_and_a_pace_are_kept_to_the_name_given(
    model: str, delay_s: float, pace_s: float, named: str
) -> None:
    """What the script says, which is when the reply comes, and not how long a request
    took: under the name, the reply would wait half a minute."""
    message = Message(role="user", content=with_only("[[delay: 30]] [[pace: 0.5]]", named))
    request = ChatCompletionRequest(model=model, messages=[message])

    script = read_script(request, served=(*DEFAULT_MODELS, FRAIL))

    assert (script.delay_s, script.pace_s) == (delay_s, pace_s)
    assert "".join(script.answer) == "Echo: hello there"


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize(
    ("named", "as_if"),
    [
        ("fake-quiet", "[[say: Flat tyres]] How do I fix a puncture?"),
        ("fake-chat", "How do I fix a puncture?"),
    ],
    ids=["its own", "another"],
)
async def test_what_the_quiet_model_is_told_to_say_is_kept_to_the_name_given(
    client: httpx.AsyncClient, named: str, as_if: str, stream: bool
) -> None:
    """Under its own name the quiet model says what it is told; under another's it says
    nothing, as for a message with no directive."""
    told = asking_quietly(
        f"[[only: {named}]] [[say: Flat tyres]] How do I fix a puncture?", stream=stream
    )

    assert await reply(client, told) == await reply(client, asking_quietly(as_if, stream=stream))


@pytest.mark.parametrize(
    "content",
    [
        "[[only: fake-quiet]] [[delay: 3600]] hello",
        "[[only: fake-quiet]] hello [[dance: now]]",
        "[[call: f not-json]] [[only: fake-quiet]] hello",
    ],
    ids=["a value it can't take", "an unknown name", "before it"],
)
async def test_a_directive_that_cannot_be_read_is_a_400_under_any_name(
    client: httpx.AsyncClient, content: str
) -> None:
    """Read under every name: a typo in a test's script fails that test, whichever name
    the request went to first."""
    response = await client.post(URL, json=asking(content))

    assert response.status_code == 400
    assert response.json()["error"]["message"].startswith("fakellm: ")


async def test_an_empty_name_is_a_400_also_where_the_fake_serves_one(now: int) -> None:
    """`[[only: ]]` gives no name: refused for that, and not only because no fake of the
    tests' serves a model with no name."""
    app = create_app(models=(*DEFAULT_MODELS, ""), clock=lambda: now)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://fakellm") as nameless:
        response = await nameless.post(URL, json=asking("[[only: ]] hello"))

    assert response.status_code == 400
    assert response.json()["error"]["message"] == "fakellm: can't read the directive [[only: ]]"


async def test_a_failure_kept_to_one_name_leaves_nothing_behind(
    frail_too: httpx.AsyncClient,
) -> None:
    """The fake keeps no state: a request is judged by its own message and the name it
    is asked under, whatever was asked before it, under that name or another."""
    failing = f"{ONLY} [[fail: 503]] hi"

    async def answered(model: str, content: str) -> int | str:
        response = await frail_too.post(URL, json=asking_as(model, content))
        if response.status_code != 200:
            return response.status_code
        return str(response.json()["choices"][0]["message"]["content"])

    assert [
        await answered(FRAIL, failing),
        await answered(FRAIL, "hi"),
        await answered("fake-chat", failing),
        await answered(FRAIL, failing),
        await answered("fake-chat", "hi"),
    ] == [503, "Echo: hi", "Echo: hi", 503, "Echo: hi"]


async def test_after_a_tool_result_a_name_given_changes_nothing(client: httpx.AsyncClient) -> None:
    """No directive applies after a tool's result, under the name given either."""
    messages = [
        {"role": "user", "content": "[[only: fake-chat]] [[fail: 503]] Weather?"},
        {"role": "assistant", "content": None, "tool_calls": []},
        {"role": "tool", "tool_call_id": "call_fake_000001", "content": "18 degrees"},
    ]
    response = await client.post(URL, json={"model": "fake-chat", "messages": messages})

    assert response.status_code == 200
    assert response.json()["choices"][0]["message"]["content"] == "Echo: 18 degrees"
