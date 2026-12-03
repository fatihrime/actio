"""The OpenAI-compatible adapter, against Groq and the Gemini API.

Each test replays a cassette: one real exchange with the provider's OpenAI-compatible
layer, made with a free key (see conftest.py). What the adapter yields is compared with
the cassette's answer, read here apart from the adapter, so that a test holds for the
recorded answer and for a fresh one alike. `make test-cloud` asks the real servers
instead, with your keys: about nineteen short requests, which count against your
accounts' limits. Two of them go to `gemini-3.6-flash`, of which a free account had 20
a day on 2026-11-25: everything else of the Gemini API's is asked of
`gemini-3.5-flash-lite`, which had 500. Six exchanges are never asked live, written from
real answers: five depend on the state of the account or of the provider, such as a
limit that was reached or a model too busy, and one on what the model chose to write, an
answer in words where a call was required.

What each provider was seen to do, and why the adapter reads it as it does: ADR 0027,
and for a thought's signature, which goes back with its call, ADR 0038.
"""

import asyncio
import copy
import json
import os
import re
from collections.abc import AsyncGenerator, Iterator
from contextlib import aclosing
from pathlib import Path
from typing import Any

import httpx2
import pytest

from actio_llm import (
    Assistant,
    ChatRequest,
    ContextOverflowError,
    Finish,
    FinishReason,
    Message,
    ModelNotFoundError,
    MustCall,
    OpenAICompatible,
    ProviderError,
    ProviderUnavailableError,
    RateLimitedError,
    ReasoningDelta,
    RequestRejectedError,
    StreamEvent,
    StreamInterruptedError,
    System,
    TextDelta,
    Timings,
    ToolCall,
    ToolResult,
    ToolSpec,
    ToolUseFailedError,
    Usage,
    User,
)
from actio_llm.openai_compatible import SIGNATURE_STAND_IN

pytestmark = pytest.mark.anyio

FIXTURES = Path(__file__).parent / "fixtures"
WAITS_AT_MOST_S = 60
"""How long a test waits for a real server, live."""

LARGE, SMALL = "openai/gpt-oss-120b", "openai/gpt-oss-20b"
FLASH, LITE = "gemini-3.6-flash", "gemini-3.5-flash-lite"

BRIEFLY = System("You are a helpful assistant. Answer briefly.")
QUESTION = "What is the capital of France? Answer in one short sentence."
TRAIN = (
    "A train leaves at 9:40 and takes 95 minutes. When does it arrive? "
    "Answer in one short sentence."
)
SEATING = (
    "Five friends (Ada, Ben, Cem, Dua, Eli) sit in a row. Ada is not at either end. "
    "Ben sits left of Cem. Dua sits next to Eli. Cem is not next to Ada. Eli is at an "
    "end. Work out one seating that fits, checking each rule, then give it in one line."
)
BOTH_CITIES = (
    "What is the weather in Paris and in Rome right now? "
    "Call the tool once for each city, both calls at once."
)
WEATHER = ToolSpec(
    name="get_weather",
    description="The weather in a city, right now.",
    parameters={
        "type": "object",
        "properties": {"city": {"type": "string", "description": "The city's name"}},
        "required": ["city"],
    },
)
MADE_UP_KEY = "a-made-up-key-for-tests"

# What the models file of config/examples/free-cloud tells a model about reasoning:
# Groq's when a turn asks for none, flash-lite's when a turn asks for some. Asked to
# show its thoughts alone, flash-lite didn't reason at all.
LEAST_REASONING = {"reasoning_effort": "low"}
SHOW_THOUGHTS = {
    "extra_body": {
        "google": {"thinking_config": {"include_thoughts": True, "thinking_level": "high"}}
    }
}


def ask(model: str, prompt: str = QUESTION, *, briefly: bool = True, **options: Any) -> ChatRequest:
    options.setdefault("max_output_tokens", 512)
    messages: list[Message] = [BRIEFLY, User(prompt)] if briefly else [User(prompt)]
    return ChatRequest(model=model, messages=messages, **options)


async def collect(stream: AsyncGenerator[StreamEvent]) -> list[StreamEvent]:
    async with asyncio.timeout(WAITS_AT_MOST_S), aclosing(stream) as events:
        return [event async for event in events]


async def listed(adapter: OpenAICompatible) -> list[str]:
    async with asyncio.timeout(WAITS_AT_MOST_S):
        return await adapter.models()


def text_of(events: list[StreamEvent]) -> str:
    return "".join(event.text for event in events if isinstance(event, TextDelta))


def thoughts_of(events: list[StreamEvent]) -> list[str]:
    return [event.text for event in events if isinstance(event, ReasoningDelta)]


def thought_before_text(events: list[StreamEvent]) -> bool:
    kinds = [type(event) for event in events if isinstance(event, ReasoningDelta | TextDelta)]
    return kinds == sorted(kinds, key=lambda kind: kind is TextDelta)


# --- What the tape holds, read apart from the adapter ---------------------------------


def deltas(tape: Any) -> list[dict[str, Any]]:
    """The delta of each event's choice: each asked for one answer."""
    return [choice["delta"] for event in tape.events for choice in event.get("choices", [])]


def usage_of(tape: Any) -> dict[str, Any]:
    """The last count the answer stated."""
    counted: dict[str, Any] = [event["usage"] for event in tape.events if event.get("usage")][-1]
    return counted


def counted_at_first_piece(events: list[dict[str, Any]]) -> int | None:
    """What an answer had counted as written by the event of its first piece, thoughts it
    never sent included: of the first event whose delta has words, a thought, or more of
    a thought than the tag that opens it, or that finishes the calls before it, all its
    count says was written beyond what was read. `None` when that event counts nothing,
    as an answer whose provider counts at the end alone."""
    calls = False
    for event in events:
        for choice in event.get("choices", [])[:1]:
            delta = choice.get("delta") or {}
            words = delta.get("content") or ""
            if is_thought(delta):
                words = words.removeprefix("<thought>")
            calls = calls or bool(delta.get("tool_calls"))
            if words or delta.get("reasoning") or (calls and choice.get("finish_reason")):
                counted = event.get("usage")
                return counted["total_tokens"] - counted["prompt_tokens"] if counted else None
    return None


def recorded_events(home: str, name: str) -> list[dict[str, Any]]:
    """The data of a cassette's streamed answer as JSON, as a tape's `events` reads it,
    from the file, with no request made."""
    body = json.loads((FIXTURES / home / f"{name}.json").read_text())["body"]
    data = [
        line.removeprefix("data:").strip() for line in body.splitlines() if line.startswith("data:")
    ]
    return [json.loads(each) for each in data if each != "[DONE]"]


def written(tape: Any) -> str:
    """The answer's text, as its events wrote it."""
    return "".join(delta.get("content") or "" for delta in deltas(tape) if not is_thought(delta))


def is_thought(delta: dict[str, Any]) -> bool:
    return ((delta.get("extra_content") or {}).get("google") or {}).get("thought") is True


def fragments_of(tape: Any) -> list[dict[str, Any]]:
    return [part for delta in deltas(tape) for part in delta.get("tool_calls") or []]


def calls_in(tape: Any) -> list[ToolCall]:
    """The tool calls of an answer: each whole in one fragment, as both providers were
    seen to send them, with the thought's signature the Gemini API gives beside one."""
    return [
        ToolCall(
            part["id"],
            part["function"]["name"],
            json.loads(part["function"]["arguments"]),
            ((part.get("extra_content") or {}).get("google") or {}).get("thought_signature", ""),
        )
        for part in fragments_of(tape)
    ]


def finish_reason_of(tape: Any) -> str:
    reasons = [
        choice["finish_reason"]
        for event in tape.events
        for choice in event.get("choices", [])
        if choice.get("finish_reason")
    ]
    return str(reasons[-1])


# --- Groq ------------------------------------------------------------------------------


async def test_groq_reasons_before_it_answers_and_says_where_the_time_went(
    cloud_with: Any,
) -> None:
    """Asked to reason as little as it can: "low", as the example's models file tells
    it when a turn asks for no reasoning."""
    groq, tape = cloud_with("groq", "answer", thinking_off=LEAST_REASONING)
    events = await collect(groq.stream(ask(LARGE, thinking=False)))

    reasoning = [delta["reasoning"] for delta in deltas(tape) if delta.get("reasoning")]
    assert reasoning
    assert thoughts_of(events) == reasoning
    assert text_of(events) == written(tape)
    assert written(tape)
    assert thought_before_text(events)
    usage = usage_of(tape)
    # Its count of the answer holds the reasoning already.
    assert usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"]
    # It counts at the end alone: nothing by the first piece.
    assert counted_at_first_piece(tape.events) is None
    cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0)
    assert events[-1] == Finish(
        FinishReason.STOP,
        Usage(usage["prompt_tokens"], usage["completion_tokens"], cached),
        Timings(
            load_ms=0,
            prompt_ms=round(usage["prompt_time"] * 1000),
            generation_ms=round(usage["completion_time"] * 1000),
            total_ms=round((usage["queue_time"] + usage["total_time"]) * 1000),
        ),
        first_piece_tokens=None,
    )


async def test_groq_refuses_to_be_told_not_to_reason(cloud_with: Any) -> None:
    """The client's own word for no reasoning, "none", which a model on Groq is sent
    unless its `thinking_off` says otherwise."""
    groq, tape = cloud_with("groq", "reasoning_refused")

    with pytest.raises(RequestRejectedError) as caught:
        await collect(groq.stream(ask(LARGE, thinking=False)))

    assert type(caught.value) is RequestRejectedError
    assert str(caught.value) == f"groq answered HTTP 400: {tape.body['error']['message']}"
    assert "reasoning_effort" in str(caught.value)


async def test_groq_calls_a_tool(cloud_with: Any) -> None:
    groq, tape = cloud_with("groq", "tool_call", thinking_off=LEAST_REASONING)
    request = ask(LARGE, BOTH_CITIES, briefly=False, tools=[WEATHER], thinking=False)
    events = await collect(groq.stream(request))

    calls = [event for event in events if isinstance(event, ToolCall)]
    assert calls
    assert calls == calls_in(tape)
    assert all(isinstance(part.get("index"), int) for part in fragments_of(tape))
    assert finish_reason_of(tape) == "tool_calls"
    finish = events[-1]
    assert isinstance(finish, Finish)
    assert finish.reason is FinishReason.TOOL_CALLS
    assert counted_at_first_piece(tape.events) is None  # it counts at the end alone
    assert finish.first_piece_tokens is None


async def test_groq_says_that_it_has_no_such_model(cloud_with: Any) -> None:
    groq, tape = cloud_with("groq", "unknown_model")

    with pytest.raises(ModelNotFoundError) as caught:
        await collect(groq.stream(ask("openai/gpt-oss-999b")))

    assert caught.value.model == "openai/gpt-oss-999b"
    assert tape.body["error"]["code"] == "model_not_found"


async def test_groq_refuses_a_made_up_key(cloud_with: Any) -> None:
    groq, tape = cloud_with("groq", "key_refused", key=MADE_UP_KEY)

    with pytest.raises(ProviderError) as caught:
        await collect(groq.stream(ask(LARGE)))

    assert type(caught.value) is ProviderError
    message = tape.body["error"]["message"]
    assert (
        str(caught.value) == f"groq refused Actio's credentials: groq answered HTTP 401: {message}"
    )


async def test_groq_lists_its_models(cloud_with: Any) -> None:
    groq, tape = cloud_with("groq", "models")

    models = await listed(groq)

    assert models == [entry["id"] for entry in tape.body["data"]]
    assert {LARGE, SMALL} <= set(models)


async def test_groq_refuses_a_request_larger_than_the_account_takes_in_a_minute(
    cloud_with: Any,
) -> None:
    """Over the tokens a minute of the free plan, 8,000, in one request: 413, which no
    wait changes, whatever its `Retry-After` says. Asked once with a long prompt; the
    cassette's request is a short one."""
    groq, tape = cloud_with(
        "groq",
        "too_large",
        replay_only="it depends on the account's state, a request over its tokens a minute",
        thinking_off=LEAST_REASONING,
    )

    with pytest.raises(ContextOverflowError) as caught:
        await collect(groq.stream(ask(LARGE, thinking=False, max_output_tokens=16)))

    assert type(caught.value) is ContextOverflowError
    assert tape.body["error"]["message"] in str(caught.value)


async def test_groq_says_how_long_to_wait_at_its_rate_limit(cloud_with: Any) -> None:
    groq, _ = cloud_with(
        "groq",
        "rate_limited",
        replay_only="it depends on the account's state, its tokens a minute used up",
        thinking_off=LEAST_REASONING,
    )

    with pytest.raises(RateLimitedError) as caught:
        await collect(groq.stream(ask(SMALL, thinking=False, max_output_tokens=64)))

    assert caught.value.retry_after_s == 2.0  # its `Retry-After`


async def test_groq_refuses_an_answer_without_the_call_required_once_it_is_written(
    cloud_with: Any,
) -> None:
    """Asked with a stream, as the client asks, to call a tool, of a question that needs
    none: 200, the role, the model's thought and its words, and then a line `event:
    error` with the refusal as its data, `tool_use_failed`, and the end, with no finish,
    no usage and no `[DONE]`. Everything before it is handed on, and then the error, a
    kind of its own, which says the server's message."""
    groq, tape = cloud_with(
        "groq",
        "tool_not_called",
        replay_only="it depends on what the model chose to write, an answer in words where a"
        " call was required",
        thinking_off=LEAST_REASONING,
    )
    received: list[StreamEvent] = []

    async def read() -> None:
        request = ask(
            SMALL,
            "Say hello in one word.",
            briefly=False,
            tools=[WEATHER],
            thinking=False,
            must_call=MustCall(),
        )
        async with asyncio.timeout(WAITS_AT_MOST_S):
            async for event in groq.stream(request):
                received.append(event)  # noqa: PERF401 - the list must outlive the exception

    with pytest.raises(ToolUseFailedError) as caught:
        await read()

    thoughts = [delta["reasoning"] for delta in deltas(tape) if delta.get("reasoning")]
    words = [delta["content"] for delta in deltas(tape) if delta.get("content")]
    assert thoughts
    assert words
    assert received == [*map(ReasoningDelta, thoughts), *map(TextDelta, words)]
    [refusal] = [event["error"] for event in tape.events if "error" in event]
    assert refusal["code"] == "tool_use_failed"
    assert tape.rest == "event: error"
    assert not any(
        choice.get("finish_reason") for e in tape.events for choice in e.get("choices", [])
    )
    assert type(caught.value) is ToolUseFailedError
    message = refusal["message"]
    assert str(caught.value) == f"groq refused the model's answer for its use of tools: {message}"


# --- The Gemini API --------------------------------------------------------------------


async def test_gemini_answers(cloud_with: Any) -> None:
    gemini, tape = cloud_with("gemini", "answer")
    events = await collect(gemini.stream(ask(LITE)))

    assert written(tape)
    assert text_of(events) == written(tape)
    assert thoughts_of(events) == []
    usage = usage_of(tape)
    # This model doesn't reason unless it is told to.
    assert usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"]
    assert events[-1] == Finish(
        FinishReason.STOP,
        Usage(usage["prompt_tokens"], usage["completion_tokens"]),
        first_piece_tokens=counted_at_first_piece(tape.events),
    )


async def test_gemini_counts_the_reasoning_it_doesnt_show_in_its_total_alone(
    cloud_with: Any,
) -> None:
    """Asked for reasoning, and told nothing more: it reasons, says nothing of it, and
    leaves it out of `completion_tokens`. The output is counted whole all the same."""
    gemini, tape = cloud_with("gemini", "reasoning_unseen")
    events = await collect(gemini.stream(ask(FLASH, TRAIN, thinking=True, max_output_tokens=2048)))

    usage = usage_of(tape)
    unnamed = usage["total_tokens"] - usage["prompt_tokens"] - usage["completion_tokens"]
    assert unnamed > 0
    assert thoughts_of(events) == []
    assert text_of(events) == written(tape)
    # By its first piece it had counted the reasoning it never sent.
    first = counted_at_first_piece(tape.events)
    assert first is not None
    assert first >= unnamed
    assert events[-1] == Finish(
        FinishReason.STOP,
        Usage(usage["prompt_tokens"], usage["completion_tokens"] + unnamed),
        first_piece_tokens=first,
    )


async def test_gemini_reasons_not_at_all_when_told_none(cloud_with: Any) -> None:
    """The client's own word for no reasoning, which this model takes."""
    gemini, tape = cloud_with("gemini", "reasoning_off")
    events = await collect(gemini.stream(ask(FLASH, TRAIN, thinking=False)))

    usage = usage_of(tape)
    assert usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"]
    assert text_of(events) == written(tape)
    assert events[-1] == Finish(
        FinishReason.STOP,
        Usage(usage["prompt_tokens"], usage["completion_tokens"]),
        first_piece_tokens=counted_at_first_piece(tape.events),
    )


async def test_gemini_sends_its_thoughts_inside_the_text_when_asked_to(cloud_with: Any) -> None:
    gemini, tape = cloud_with("gemini", "thoughts", thinking_on=SHOW_THOUGHTS)
    request = ask(LITE, SEATING, briefly=False, thinking=True, max_output_tokens=4096)
    events = await collect(gemini.stream(request))

    thoughts = [delta["content"] for delta in deltas(tape) if is_thought(delta)]
    assert len(thoughts) > 1  # in several pieces
    assert thoughts[0].startswith("<thought>")
    assert written(tape).startswith("</thought>")
    assert thoughts_of(events) == [
        thought for each in thoughts if (thought := each.removeprefix("<thought>"))
    ]
    assert text_of(events) == written(tape).removeprefix("</thought>")
    assert thought_before_text(events)
    usage = usage_of(tape)
    assert usage["total_tokens"] - usage["prompt_tokens"] > usage["completion_tokens"]
    # By its first thought it had counted some of what it wrote, and not all of it.
    first = counted_at_first_piece(tape.events)
    assert first is not None
    assert 0 < first < usage["total_tokens"] - usage["prompt_tokens"]
    assert events[-1] == Finish(
        FinishReason.STOP,
        Usage(usage["prompt_tokens"], usage["total_tokens"] - usage["prompt_tokens"]),
        first_piece_tokens=first,
    )


async def test_gemini_breaks_off_a_stream_with_an_error_that_is_no_event(cloud_with: Any) -> None:
    """Too busy half-way: after three thoughts, its refusal as plain lines of JSON, no
    `data:` line among them, and then the end, with no finish and no `[DONE]`."""
    gemini, tape = cloud_with(
        "gemini",
        "thoughts_broken_off",
        replay_only="it depends on the provider's state, a model too busy half-way",
        thinking_on=SHOW_THOUGHTS,
    )
    received: list[StreamEvent] = []

    async def read() -> None:
        request = ask(LITE, SEATING, briefly=False, thinking=True, max_output_tokens=4096)
        async with asyncio.timeout(WAITS_AT_MOST_S):
            async for event in gemini.stream(request):
                received.append(event)  # noqa: PERF401 - the list must outlive the exception

    with pytest.raises(StreamInterruptedError) as caught:
        await read()

    thoughts = [delta["content"] for delta in deltas(tape) if is_thought(delta)]
    assert len(thoughts) == 3
    assert received == [ReasoningDelta(thought.removeprefix("<thought>")) for thought in thoughts]
    [refusal] = json.loads(tape.rest)
    assert refusal["error"]["code"] == 503
    message = refusal["error"]["message"]
    assert str(caught.value) == f"gemini's answer ended before it finished: {message}"


async def test_gemini_calls_two_tools_at_once_without_an_index(cloud_with: Any) -> None:
    """The first call with its thought's signature, beside it, and the second without:
    only the first call of an answer carries one."""
    gemini, tape = cloud_with("gemini", "tool_calls")
    events = await collect(gemini.stream(ask(LITE, BOTH_CITIES, briefly=False, tools=[WEATHER])))

    calls = [event for event in events if isinstance(event, ToolCall)]
    assert not any("index" in part for part in fragments_of(tape))
    assert len(calls) == 2
    assert len({call.id for call in calls}) == 2
    assert calls == calls_in(tape)
    first, second = calls_in(tape)
    assert first.signature
    assert second.signature == ""
    finish = events[-1]
    assert isinstance(finish, Finish)
    assert finish.reason is FinishReason.TOOL_CALLS  # whatever it says: "stop"
    # The calls are handed on with the finish, whose count is all of the answer's.
    assert finish.first_piece_tokens == counted_at_first_piece(tape.events)


PARIS_NOW = "What is the weather in Paris right now? Call the tool for it."
GROQS = ToolCall("fc_e6b4fe63-1f17-4abc-9a61-80ed4c1877fb", "get_weather", {"city": "Paris"})
"""A call as Groq's model makes one, with Groq's id and no signature: one the Gemini API
didn't make, which a model asked in another's place is sent back."""


def results_of(calls: list[ToolCall]) -> list[ToolResult]:
    return [
        ToolResult(call.id, call.name, f"Sunny, 18 degrees in {call.arguments.get('city')}.")
        for call in calls
    ]


def sent_back(prompt: str, calls: list[ToolCall]) -> ChatRequest:
    """The loop's next request: the question, the answer that made `calls`, and a result
    for each."""
    messages: list[Message] = [User(prompt), Assistant(tool_calls=tuple(calls))]
    messages += results_of(calls)
    return ChatRequest(LITE, messages, tools=[WEATHER], max_output_tokens=512)


def beside_calls(tape: Any) -> list[Any]:
    """What the request a tape saved holds beside each call of its earlier answer: its
    `extra_content`, or `None`."""
    [answer] = [m for m in tape.saved["request"]["messages"] if m.get("tool_calls")]
    return [call.get("extra_content") for call in answer["tool_calls"]]


def in_words(events: list[StreamEvent], tape: Any) -> None:
    """That an answer is words, and no call."""
    assert written(tape)
    assert text_of(events) == written(tape)
    assert not any(isinstance(event, ToolCall) for event in events)
    finish = events[-1]
    assert isinstance(finish, Finish)
    assert finish.reason is FinishReason.STOP
    assert finish.first_piece_tokens == counted_at_first_piece(tape.events)


async def test_gemini_answers_its_calls_sent_back_with_their_signature_in_a_loop(
    cloud_with: Any,
) -> None:
    """The loop through a model that wants signatures: its two calls, and a result for
    each, sent back, the first call with the signature it came with, as it came, and the
    second without one. Answered in words. Recorded together: the second request holds
    what the first answer gave."""
    gemini, called = cloud_with("gemini", "tool_calls", thought_signatures=True)
    events = await collect(gemini.stream(ask(LITE, BOTH_CITIES, briefly=False, tools=[WEATHER])))
    calls = [event for event in events if isinstance(event, ToolCall)]
    assert calls == calls_in(called)
    assert len(calls) == 2
    assert calls[0].signature

    again, answered = cloud_with("gemini", "tool_results", thought_signatures=True)
    events = await collect(again.stream(sent_back(BOTH_CITIES, calls)))

    in_words(events, answered)
    # The signature as the cassettes hold one, live as well: what was sent was the real.
    assert beside_calls(answered) == [{"google": {"thought_signature": SIGNATURE}}, None]


async def test_gemini_answers_a_call_it_didnt_make_sent_back_with_googles_stand_in(
    cloud_with: Any,
) -> None:
    """A call with an id as Groq writes one and no signature, as a model that stood in
    for a Gemini model made it: sent back by a client told to send signatures, it holds
    Google's stand-in, and is answered in words."""
    gemini, tape = cloud_with("gemini", "stand_in_signature", thought_signatures=True)
    events = await collect(gemini.stream(sent_back(PARIS_NOW, [GROQS])))

    in_words(events, tape)
    assert beside_calls(tape) == [{"google": {"thought_signature": SIGNATURE_STAND_IN}}]


async def test_gemini_refuses_a_call_sent_back_without_a_signature(cloud_with: Any) -> None:
    """The same call and result, from a client that isn't told: nothing beside the call,
    and the request refused, as every loop through it was before."""
    gemini, tape = cloud_with("gemini", "signature_missing")

    with pytest.raises(RequestRejectedError) as caught:
        await collect(gemini.stream(sent_back(PARIS_NOW, [GROQS])))

    [refusal] = tape.body  # a list of one
    message = refusal["error"]["message"]
    assert type(caught.value) is RequestRejectedError
    assert str(caught.value) == f"gemini answered HTTP 400: {message}"
    assert refusal["error"]["status"] == "INVALID_ARGUMENT"
    assert "thought_signature" in message
    assert beside_calls(tape) == [None]


async def test_gemini_says_that_it_has_no_such_model(cloud_with: Any) -> None:
    gemini, tape = cloud_with("gemini", "unknown_model")

    with pytest.raises(ModelNotFoundError) as caught:
        await collect(gemini.stream(ask("gemini-9.9-nothing")))

    [refusal] = tape.body  # a list of one
    assert refusal["error"]["status"] == "NOT_FOUND"
    assert caught.value.model == "gemini-9.9-nothing"
    assert str(caught.value) == f"gemini answered HTTP 404: {refusal['error']['message']}"


async def test_gemini_refuses_a_made_up_key_with_400(cloud_with: Any) -> None:
    gemini, tape = cloud_with("gemini", "key_refused", key=MADE_UP_KEY)

    with pytest.raises(ProviderError) as caught:
        await collect(gemini.stream(ask(LITE)))

    [refusal] = tape.body
    message = refusal["error"]["message"]
    assert type(caught.value) is ProviderError
    assert (
        str(caught.value)
        == f"gemini refused Actio's credentials: gemini answered HTTP 400: {message}"
    )


async def test_gemini_refuses_a_made_up_key_its_list_of_models_too(cloud_with: Any) -> None:
    gemini, tape = cloud_with("gemini", "models_key_refused", key=MADE_UP_KEY)

    with pytest.raises(ProviderError) as caught:
        await listed(gemini)

    assert type(caught.value) is ProviderError
    assert tape.body["error"]["message"] in str(caught.value)  # an object, not a list


async def test_gemini_lists_its_models_by_their_paths(cloud_with: Any) -> None:
    gemini, tape = cloud_with("gemini", "models")

    models = await listed(gemini)

    ids = [entry["id"] for entry in tape.body["data"]]
    assert all(each.startswith("models/") for each in ids)
    # Each as it is written, and by the name its chat takes.
    assert models == [spelling for each in ids for spelling in (each, each.removeprefix("models/"))]
    assert {FLASH, LITE, f"models/{FLASH}", f"models/{LITE}"} <= set(models)


async def test_gemini_says_how_long_to_wait_for_a_spent_quota_in_its_body(
    cloud_with: Any,
) -> None:
    """Its answers carry no `Retry-After`. Seen for a model the free tier doesn't
    include, whose limits are 0."""
    gemini, tape = cloud_with(
        "gemini",
        "quota_spent",
        replay_only="it depends on the account's state, a model beyond its free tier",
    )

    with pytest.raises(RateLimitedError) as caught:
        await collect(gemini.stream(ask("gemini-3.1-pro-preview", max_output_tokens=16)))

    [refusal] = tape.body
    assert refusal["error"]["status"] == "RESOURCE_EXHAUSTED"
    assert caught.value.retry_after_s == 83280.0


async def test_gemini_says_when_a_model_is_too_busy(cloud_with: Any) -> None:
    gemini, tape = cloud_with(
        "gemini",
        "overloaded",
        replay_only="it depends on the provider's state, a model too busy to answer",
    )

    with pytest.raises(ProviderUnavailableError) as caught:
        await collect(gemini.stream(ask("gemini-3.8-flash")))

    [refusal] = tape.body
    assert type(caught.value) is ProviderUnavailableError
    assert str(caught.value) == f"gemini answered HTTP 503: {refusal['error']['message']}"


# --- What the recorded answers had counted by their first piece ------------------------


@pytest.mark.skipif(
    os.environ.get("ACTIO_RECORD_CLOUD") == "1",
    reason="the answers are being recorded again: their counts are then read anew, by hand",
)
@pytest.mark.parametrize(
    ("home", "name", "counted"),
    [
        # Of 1,887 tokens written: its first thought came after 336 of them.
        ("gemini", "thoughts", 336),
        # Its reasoning unseen, and its answer in one piece: all of it by then.
        ("gemini", "reasoning_unseen", 166),
        ("gemini", "answer", 2),
        # Two calls, handed on with the finish, whose count is all of the answer's.
        ("gemini", "tool_calls", 32),
        # Groq's layer counts at the end alone.
        ("groq", "answer", None),
        ("groq", "tool_call", None),
    ],
)
def test_the_recorded_answers_had_counted_so_much_by_their_first_piece(
    home: str, name: str, counted: int | None
) -> None:
    """The reading apart, of the answers as they were recorded, from the files and with
    no request: the tests above hold the client to the same reading, live too. Not run
    while the answers are recorded again, which changes the files under it: after that
    it fails until its numbers are those of the new answers, read anew from the files."""
    assert counted_at_first_piece(recorded_events(home, name)) == counted


# --- What a cassette may hold ----------------------------------------------------------

ORGANIZATION = "org_00000000000000000000000000"
"""What a cassette holds in place of the account's organization, which Groq names."""
SIGNATURE = "c2lnbmF0dXJl"
"""What a cassette holds in place of a thought signature."""
REQUEST = "req_00000000000000000000000000"
"""What a cassette holds in place of Groq's id of a request."""
COMPLETION = "chatcmpl-00000000-0000-0000-0000-000000000000"
"""What a cassette holds in place of Groq's id of a chat completion."""


def test_what_is_saved_of_an_answer_names_no_account_and_no_request(tidied: Any) -> None:
    """The ids and the signature are made up here, shaped as the servers' were. The
    check of the cassettes below sees only what was saved already."""
    chunk = {
        "id": "chatcmpl-6a1f0c2e-93b4-4d1a-8e2f-7c5b9a0d3e41",
        "choices": [{"index": 0, "delta": {"content": "Paris."}, "finish_reason": None}],
        "x_groq": {"id": "req_01kmadeupforthesetests0000"},
    }
    signed = {
        "choices": [
            {
                "index": 0,
                "delta": {"extra_content": {"google": {"thought_signature": "Q2lj" * 100}}},
                "finish_reason": "stop",
            }
        ]
    }
    refusal = {
        "error": {"message": "Limit reached in organization `org_01kmadeup0000000000000000`."}
    }
    body = f"data: {json.dumps(chunk)}\n\ndata: {json.dumps(signed)}\n\n"

    answer = tidied("/openai/v1/chat/completions", 200, body)
    refused = tidied("/openai/v1/chat/completions", 429, json.dumps(refusal))

    for made_up in ("6a1f0c2e", "req_01kmadeup", "Q2lj", "org_01kmadeup"):
        assert made_up not in answer + refused
    assert COMPLETION in answer
    assert REQUEST in answer
    assert f'"thought_signature": "{SIGNATURE}"' in answer
    assert ORGANIZATION in refused
    assert "Paris." in answer


def test_what_is_saved_of_a_list_of_models_is_their_ids_alone(tidied: Any) -> None:
    listing = {
        "object": "list",
        "data": [
            {"id": "openai/gpt-oss-20b", "owned_by": "OpenAI", "context_window": 131072},
            {"id": "models/gemini-3.6-flash", "display_name": "Gemini 3.6 Flash"},
        ],
    }

    saved = tidied("/v1beta/openai/models", 200, json.dumps(listing))

    assert json.loads(saved) == {
        "data": [{"id": "openai/gpt-oss-20b"}, {"id": "models/gemini-3.6-flash"}]
    }


async def test_a_replay_fails_when_the_request_is_not_the_recorded_one(cloud_with: Any) -> None:
    groq, _ = cloud_with(
        "groq",
        "answer",
        replay_only="a replay is checked against its cassette's request, and live is no replay",
        thinking_off=LEAST_REASONING,
    )

    with pytest.raises(AssertionError, match="no longer sends the request recorded in answer"):
        await collect(groq.stream(ask(LARGE, "What is the capital of Italy?", thinking=False)))


def strings_in(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, inner in value.items():
            yield key
            yield from strings_in(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from strings_in(inner)


def names_in(value: Any) -> Iterator[str]:
    """The name of every member of what a cassette holds, at any depth: a header kept
    under any of them is among them."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield key
            yield from names_in(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from names_in(inner)


def signatures_in(value: Any) -> Iterator[str]:
    """Every thought signature a request holds, as a member of that name, at any depth."""
    if isinstance(value, dict):
        for key, inner in value.items():
            if key == "thought_signature" and isinstance(inner, str):
                yield inner
            else:
                yield from signatures_in(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from signatures_in(inner)


def faults_in(name: str, recorded: Any) -> list[str]:
    """What a cassette holds that it mustn't: an organization's id other than the stand-in,
    a thought signature longer than the stand-in in its answer, or in its request but for
    Google's own stand-in, which the adapter writes, and a header named `authorization`."""
    text = "\n".join(strings_in(recorded))
    faults = [f"{name}: {org}" for org in re.findall(r"org_\w*", text) if org != ORGANIZATION]
    faults += [
        f"{name}: a thought signature of {len(signature)} characters"
        for signature in re.findall(r'"thought_signature"\s*:\s*"([^"]*)"', text)
        if len(signature) > len(SIGNATURE)
    ]
    faults += [
        f"{name}: a thought signature of {len(signature)} characters in its request"
        for signature in signatures_in(recorded.get("request"))
        if len(signature) > len(SIGNATURE) and signature != SIGNATURE_STAND_IN
    ]
    headers = list(names_in(recorded))
    faults += [f"{name}: a header {each}" for each in headers if each.lower() == "authorization"]
    return faults


def test_no_cassette_names_the_account_or_holds_a_key() -> None:
    """The cassettes are public. Each is tidied as it is written; this is the check."""
    faults = []
    for cassette in sorted(FIXTURES.glob("*/*.json")):
        recorded = json.loads(cassette.read_text())
        faults += faults_in(f"{cassette.parent.name}/{cassette.name}", recorded)

    assert faults == []


def a_request_signed(signature: str) -> Any:
    """A cassette whose request sends back an earlier call with `signature`."""
    call = {"id": "call_1", "extra_content": {"google": {"thought_signature": signature}}}
    messages = [{"role": "assistant", "content": None, "tool_calls": [call]}]
    return {"request": {"model": LITE, "messages": messages}, "body": "data: [DONE]\n\n"}


def test_the_check_finds_a_signature_in_a_request_but_the_stand_ins() -> None:
    """A request's signatures are members of a parsed body, which the answer's text
    doesn't spell: they are looked for apart."""
    real = "Q2lj" * 51  # as long as one the Gemini API gives, made up here

    assert faults_in("gemini/x.json", a_request_signed(real)) == [
        "gemini/x.json: a thought signature of 204 characters in its request"
    ]
    assert faults_in("gemini/x.json", a_request_signed(SIGNATURE)) == []
    assert faults_in("gemini/x.json", a_request_signed(SIGNATURE_STAND_IN)) == []


def test_what_is_saved_of_a_request_holds_no_signature_but_googles_stand_in(
    tidied_request: Any,
) -> None:
    """Each signature at any depth becomes the cassettes' stand-in, and Google's stays as
    the adapter wrote it. The request itself, which is what was sent, is left as it was."""
    real = "Q2lj" * 51
    sent = {
        "model": LITE,
        "messages": [
            {"role": "user", "content": f'"thought_signature": "{real}"'},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {"id": "call_1", "extra_content": {"google": {"thought_signature": real}}},
                    {"id": "call_2"},
                ],
            },
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_3",
                        "extra_content": {"google": {"thought_signature": SIGNATURE_STAND_IN}},
                    }
                ],
            },
        ],
    }
    as_sent = copy.deepcopy(sent)

    saved = tidied_request(sent)

    assert sent == as_sent
    assert list(signatures_in(saved)) == [SIGNATURE, SIGNATURE_STAND_IN]
    # A text that only spells one is what the request said, and stays.
    assert saved["messages"][0] == sent["messages"][0]
    assert saved["messages"][1]["tool_calls"][1] == {"id": "call_2"}


async def test_live_a_request_goes_as_written_its_answer_comes_as_sent_and_both_are_saved_tidied(
    recording: Any, tmp_path: Path
) -> None:
    """The server is sent the signature the adapter wrote, and the adapter given the one
    the server sent: a loop's next request sends back what the answer before it gave.
    What is written down holds the cassettes' stand-in in each place."""
    real, given = "Q2lj" * 51, "R2l2" * 51
    seen: list[Any] = []
    fragment = {
        "function": {"arguments": '{"city": "Rome"}', "name": "get_weather"},
        "id": "call_2",
        "type": "function",
        "extra_content": {"google": {"thought_signature": given}},
    }
    chunks = [
        {"choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [fragment]}}]},
        {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
    ]
    answer = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"

    def server(request: httpx2.Request) -> httpx2.Response:
        seen.append(json.loads(request.content))
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, content=answer.encode()
        )

    gemini, tape = recording("gemini", server, thought_signatures=True)
    paris = ToolCall("call_1", "get_weather", {"city": "Paris"}, real)
    events = await collect(gemini.stream(sent_back(PARIS_NOW, [paris])))

    [request] = seen
    assert request["messages"][1]["tool_calls"][0]["extra_content"] == {
        "google": {"thought_signature": real}
    }
    assert events[0] == ToolCall("call_2", "get_weather", {"city": "Rome"}, given)
    assert calls_in(tape) == [events[0]]
    written_down = (tmp_path / "exchange.json").read_text()
    assert real not in written_down
    assert given not in written_down
    saved = json.loads(written_down)
    assert list(signatures_in(saved["request"])) == [SIGNATURE]
    assert SIGNATURE in saved["body"]
    assert saved == tape.saved
    assert faults_in("gemini/exchange.json", saved) == []
