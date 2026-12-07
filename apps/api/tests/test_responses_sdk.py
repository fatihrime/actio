"""OpenAI's official Python SDK reads the gateway's responses: proof that a response,
whole and streamed, its calls of a program's functions and the loop they make, and its
refusals are in the form OpenAI's Responses API has (ADR 0052), and that what the SDK
sends, a string or its own items, an earlier answer's sent back among them, is taken.
The SDK sends its requests straight to the app, in this process, and tries nothing twice
(`test_gateway_sdk.Gateway`). And it reads the recorded responses of `fixtures/gateway/`,
whole and streamed (`test_gateway_fixtures.py`), at a transport that hands it a file's
bytes; and every recorded response, and every event of a recorded stream, is held to the
SDK's own type of its kind, and says no member that type doesn't declare, but the one of
Actio's own beside a call that was given a thought's signature.

The SDK reads a request's id from `x-request-id` (ADR 0050): the app makes its ids from 1
(`server_ids`), so a test knows a request's beforehand. What the route answers, member by
member, is `test_responses_api.py`'s.

No key is written in this file: each is made when the test runs, through the routes."""

import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from apps.api.tests import test_gateway_sdk
from apps.api.tests.test_gateway_sdk import Gateway
from openai import AsyncOpenAI, BadRequestError
from openai.types.responses import (
    FunctionToolParam,
    Response,
    ResponseFunctionToolCall,
    ResponseInputParam,
    ResponseStreamEvent,
)
from pydantic import BaseModel, TypeAdapter

from actio.api import responses_format
from actio_llm import (
    Assistant,
    Finish,
    FinishReason,
    ReasoningDelta,
    StreamInterruptedError,
    System,
    TextDelta,
    ToolCall,
    ToolResult,
    ToolSpec,
    Usage,
    User,
)

pytestmark = pytest.mark.anyio

DONE = Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=5))
CALLS_DONE = Finish(FinishReason.TOOL_CALLS, Usage(input_tokens=12, output_tokens=5))
BROKE_OFF = (
    "The answer broke off: nothing more of it came from the model's server. Try again in a moment."
)
STOPPING = "This server is stopping, and the answer wasn't finished. Try again in a moment."

gateway = test_gateway_sdk.gateway
"""The OpenAI SDK's tests' app and account (`test_gateway_sdk.Gateway`): a fixture, which
pytest finds by its name here."""


@pytest.fixture(autouse=True)
def _no_settings_of_openais(monkeypatch: pytest.MonkeyPatch) -> None:
    """The SDK reads its own variables, such as a key, an address or a project: none of
    the developer's reaches the app, and every client here says its own."""
    for name in list(os.environ):
        if name.startswith("OPENAI_"):
            monkeypatch.delenv(name)


def usage_of(response: Response) -> tuple[int, int, int, int, int, int] | None:
    """What a response says it counted: read, of it from a cache, written to a cache,
    written, of it thought, and all."""
    counted = response.usage
    if counted is None:
        return None
    return (
        counted.input_tokens,
        counted.input_tokens_details.cached_tokens,
        counted.input_tokens_details.cache_write_tokens,
        counted.output_tokens,
        counted.output_tokens_details.reasoning_tokens,
        counted.total_tokens,
    )


COUNTED = (12, 0, 0, 5, 0, 17)
"""What `DONE` counted, as a response says it."""


def items_of(response: Response) -> list[tuple[str, str, str]]:
    """Each item of a response's `output`, as the SDK read it: its type, its status, and
    its text, or of a call its name and arguments."""
    found: list[tuple[str, str, str]] = []
    for item in response.output:
        match item.type:
            case "message":
                found.append(
                    (item.type, item.status, "".join(part.text for part in item.content))  # type: ignore[union-attr]
                )
            case "reasoning":
                found.append((item.type, "", "".join(part.text for part in item.content or ())))
            case "function_call":
                found.append((item.type, item.status or "", f"{item.name} {item.arguments}"))
            case other:
                raise AssertionError(f"An item the gateway never writes: {other}")
    return found


async def test_the_sdk_reads_a_whole_response_to_a_string_as_its_response(
    gateway: Gateway,
) -> None:
    """A string is one question: the response's id is the request's, as `x-request-id`
    says it, its one item the words, and its usage the ledger's row, a thought's tokens
    among those written."""
    standard = gateway.models["standard"]
    standard.script = [TextDelta("A chain."), DONE]
    named = gateway.coming()

    async with gateway.sdk(gateway.key) as sdk:
        answered = await sdk.responses.create(model="standard", input="Name a bike part.")

    assert isinstance(answered, Response)
    assert (answered.id, answered._request_id) == (f"resp_{named}", named)
    assert (answered.object, answered.status, answered.model) == (
        "response",
        "completed",
        "standard",
    )
    assert answered.output_text == "A chain."
    assert items_of(answered) == [("message", "completed", "A chain.")]
    assert usage_of(answered) == COUNTED
    assert (answered.error, answered.incomplete_details) == (None, None)
    [asked] = standard.requests
    assert asked.messages == [User("Name a bike part.")]


async def test_the_sdk_sends_messages_instructions_and_reasoning_and_the_model_has_them(
    gateway: Gateway,
) -> None:
    """As the SDK sends them, measured: a message of each role, a list's parts among
    them, `instructions`, `max_output_tokens`, `reasoning`, `temperature`, `top_p` and
    `store`. The instructions first, then each message in its order, a `developer`'s an
    instruction at its place; the model is told to reason, and the rest."""
    standard = gateway.models["standard"]
    standard.script = [ReasoningDelta("They greet me."), TextDelta("Hello again."), DONE]
    said: ResponseInputParam = [
        {"role": "developer", "content": "Answer in English."},
        {"role": "user", "content": "Hi"},
        {"role": "assistant", "content": "Hello."},
        {"role": "user", "content": [{"type": "input_text", "text": "Again"}]},
    ]

    async with gateway.sdk(gateway.key) as sdk:
        answered = await sdk.responses.create(
            model="standard",
            input=said,
            instructions="Be brief.",
            max_output_tokens=50,
            reasoning={"effort": "low"},
            store=False,
            temperature=0.2,
            top_p=0.9,
        )

    assert items_of(answered) == [
        ("reasoning", "", "They greet me."),
        ("message", "completed", "Hello again."),
    ]
    [asked] = standard.requests
    assert asked.messages == [
        System("Be brief."),
        System("Answer in English."),
        User("Hi"),
        Assistant("Hello."),
        User("Again"),
    ]
    assert (asked.thinking, asked.max_output_tokens, asked.temperature, asked.top_p) == (
        True,
        50,
        0.2,
        0.9,
    )


async def test_the_sdk_reads_a_streamed_response_event_by_event(gateway: Gateway) -> None:
    """`create(stream=True)`: the response at the start, twice, an item for the thought
    and one for the words, each a delta for each piece, and the response whole at the
    end, as the SDK's own event of each type."""
    gateway.models["standard"].script = [
        ReasoningDelta("Two and two."),
        TextDelta("Fo"),
        TextDelta("ur."),
        DONE,
    ]

    async with gateway.sdk(gateway.key) as sdk:
        events = [
            event
            async for event in await sdk.responses.create(
                model="standard", input="2+2?", reasoning={"effort": "low"}, stream=True
            )
        ]

    assert [event.type for event in events] == [
        "response.created",
        "response.in_progress",
        "response.output_item.added",
        "response.content_part.added",
        "response.reasoning_text.delta",
        "response.reasoning_text.done",
        "response.content_part.done",
        "response.output_item.done",
        "response.output_item.added",
        "response.content_part.added",
        "response.output_text.delta",
        "response.output_text.delta",
        "response.output_text.done",
        "response.content_part.done",
        "response.output_item.done",
        "response.completed",
    ]
    assert [event.sequence_number for event in events] == list(range(len(events)))
    deltas = [event.delta for event in events if event.type.endswith(".delta")]  # type: ignore[union-attr]
    assert deltas == ["Two and two.", "Fo", "ur."]
    last = events[-1]
    assert last.type == "response.completed"
    assert last.response.output_text == "Four."
    assert usage_of(last.response) == COUNTED


def answers(response: Response) -> dict[str, Any]:
    """What the gateway answers of a response, member by member, as the SDK read it, the
    request's own id taken out of the ids, where two requests' differ."""
    said = response.model_dump(
        mode="json",
        include={
            "object",
            "status",
            "error",
            "incomplete_details",
            "model",
            "output",
            "parallel_tool_calls",
            "tool_choice",
            "tools",
            "usage",
        },
    )
    loaded: dict[str, Any] = json.loads(
        json.dumps(said).replace(response.id.removeprefix("resp_"), "…")
    )
    for item in loaded["output"]:
        # The helper's own, which a whole response leaves unset.
        for member in ("parsed_arguments", "parsed"):
            item.pop(member, None)
        for part in item.get("content") or ():
            part.pop("parsed", None)
    return loaded


async def test_the_sdks_helper_ends_with_the_response_the_same_answer_asked_whole_is(
    gateway: Gateway,
) -> None:
    """`responses.stream()`, whose final response, member for member, is the one the
    same script asked whole gives, but for the request's own id: its items, their ids
    after the request's, their order and texts, its status and its usage."""
    gateway.models["standard"].script = [
        ReasoningDelta("Two and "),
        ReasoningDelta("two."),
        TextDelta("Four."),
        DONE,
    ]
    asked: Any = {"model": "standard", "input": "2+2?", "reasoning": {"effort": "low"}}

    async with gateway.sdk(gateway.key) as sdk:
        async with sdk.responses.stream(**asked) as stream:
            final = await stream.get_final_response()
        whole = await sdk.responses.create(**asked)

    assert final.id != whole.id
    assert answers(final) == answers(whole)
    assert [item.type for item in final.output] == ["reasoning", "message"]


WEATHER: FunctionToolParam = {
    "type": "function",
    "name": "get_weather",
    "description": "The weather in a city, now.",
    "parameters": {"type": "object", "properties": {"city": {"type": "string"}}},
    "strict": False,
}
WEATHER_SPEC = ToolSpec(
    "get_weather",
    "The weather in a city, now.",
    {"type": "object", "properties": {"city": {"type": "string"}}},
)
WEATHER_QUESTION: ResponseInputParam = [{"role": "user", "content": "Weather in Izmir?"}]


@pytest.mark.parametrize("helper", [False, True], ids=["whole", "by the stream helper"])
async def test_the_sdk_runs_a_programs_loop_of_functions_through_the_gateway(
    gateway: Gateway, helper: bool
) -> None:
    """A function offered; the model's words and its call read as the SDK's items, the
    call's signature kept beside it; the answer's items sent back as the SDK gives them,
    with the function's result; and the next answer read. The model is sent the call
    back in the answer it was made in, with its signature, and the result named by the
    call's function (ADR 0052)."""
    standard = gateway.models["standard"]
    standard.script = [
        TextDelta("Let me look."),
        ToolCall("call_1", "get_weather", {"city": "Izmir"}, "Q2lj"),
        CALLS_DONE,
    ]

    async with gateway.sdk(gateway.key) as sdk:
        called: Response
        if helper:
            async with sdk.responses.stream(
                model="standard", input=WEATHER_QUESTION, tools=[WEATHER]
            ) as stream:
                called = await stream.get_final_response()
        else:
            called = await sdk.responses.create(
                model="standard", input=WEATHER_QUESTION, tools=[WEATHER]
            )
        call = called.output[-1]
        assert isinstance(call, ResponseFunctionToolCall)
        standard.script = [TextDelta("Sunny in Izmir."), DONE]
        answered = await sdk.responses.create(
            model="standard",
            tools=[WEATHER],
            input=[
                *WEATHER_QUESTION,
                *called.output,  # type: ignore[list-item]
                {"type": "function_call_output", "call_id": call.call_id, "output": "Sunny."},
            ],
        )

    assert items_of(called) == [
        ("message", "completed", "Let me look."),
        ("function_call", "completed", 'get_weather {"city":"Izmir"}'),
    ]
    assert call.call_id == "call_1"
    assert call.model_extra == {"extra_content": {"google": {"thought_signature": "Q2lj"}}}
    assert answered.output_text == "Sunny in Izmir."
    first, second = standard.requests
    assert first.tools == second.tools == (WEATHER_SPEC,)
    assert second.messages == [
        User("Weather in Izmir?"),
        Assistant(
            "Let me look.",
            tool_calls=(ToolCall("call_1", "get_weather", {"city": "Izmir"}, "Q2lj"),),
        ),
        ToolResult("call_1", "get_weather", "Sunny."),
    ]


async def test_a_response_refused_by_name_is_the_sdks_bad_request_error_with_its_param(
    gateway: Gateway,
) -> None:
    """A response to go on from, which nothing here keeps; and `parse()`, which asks for
    an answer in JSON's form: each the SDK's `BadRequestError`, with the module's words
    and the member it names, and no model asked."""
    standard = gateway.models["standard"]
    standard.script = [TextDelta("Never."), DONE]

    class Answer(BaseModel):
        a: int

    async with gateway.sdk(gateway.key) as sdk:
        with pytest.raises(BadRequestError) as gone_on:
            await sdk.responses.create(
                model="standard", input="And then?", previous_response_id="resp_earlier"
            )
        with pytest.raises(BadRequestError) as parsed:
            await sdk.responses.parse(model="standard", input="Give a.", text_format=Answer)

    read = [
        (raised.value.message, raised.value.type, raised.value.param, raised.value.code)
        for raised in (gone_on, parsed)
    ]
    assert read == [
        (
            f"Error code: 400 - {responses_format.NOTHING_KEPT}",
            "invalid_request_error",
            "previous_response_id",
            None,
        ),
        (
            f"Error code: 400 - {responses_format.JSON_FORM}",
            "invalid_request_error",
            "text.format",
            None,
        ),
    ]
    assert standard.requests == []


async def test_a_streamed_response_that_breaks_off_ends_with_its_failed_event(
    gateway: Gateway,
) -> None:
    """After the words that came, `response.failed`, the SDK's own event, with the
    failure's words and `server_error`, the items that had ended, none, and nothing after
    it; and the SDK's helper, which needs `response.completed`, raises for it."""
    standard = gateway.models["standard"]
    standard.script = [TextDelta("Half an "), StreamInterruptedError("cut")]

    async with gateway.sdk(gateway.key) as sdk:
        events = [
            event
            async for event in await sdk.responses.create(
                model="standard", input="Name a bike part.", stream=True
            )
        ]
        standard.script = [TextDelta("Half an "), StreamInterruptedError("cut")]
        with pytest.raises(RuntimeError, match=r"response\.completed"):
            async with sdk.responses.stream(model="standard", input="Name a bike part.") as stream:
                await stream.get_final_response()

    last = events[-1]
    assert last.type == "response.failed"
    assert last.response.status == "failed"
    assert last.response.error is not None
    assert (last.response.error.code, last.response.error.message) == ("server_error", BROKE_OFF)
    assert (last.response.output, last.response.usage) == ([], None)
    assert [event.type for event in events].count("response.failed") == 1


# --- The recorded responses -----------------------------------------------------------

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


IZMIR = ("function_call", "completed", 'get_weather {"city":"Izmir"}')
"""The call the recorded calls hold, as `items_of` reads it."""

RECORDED_WHOLE = {
    "response.json": (
        "completed",
        None,
        [("message", "completed", "A chain, a crank and a saddle.")],
    ),
    "response_thought.json": (
        "completed",
        None,
        [("reasoning", "", "Two and two."), ("message", "completed", "Four.")],
    ),
    "response_cut_off.json": (
        "incomplete",
        "max_output_tokens",
        [("message", "incomplete", "One, two, three")],
    ),
    "response_called.json": (
        "completed",
        None,
        [
            ("reasoning", "", "The weather is a tool's to say."),
            ("message", "completed", "Let me look. "),
            IZMIR,
        ],
    ),
    "response_called_signed.json": ("completed", None, [IZMIR]),
}
"""What each recorded whole response says: its status, why it is incomplete, if it is,
and its items."""


@pytest.mark.parametrize(("name", "expected"), RECORDED_WHOLE.items())
async def test_the_sdk_reads_each_recorded_response_as_it_was_meant(
    name: str, expected: tuple[str, str | None, list[tuple[str, str, str]]]
) -> None:
    """Each item as its own class, in its order; the status, and an answer cut at its
    longest said three ways that agree; and the tokens counted."""
    async with replaying(name) as sdk:
        answered = await sdk.responses.create(model="standard", input="Name three bike parts.")

    reason = None if answered.incomplete_details is None else answered.incomplete_details.reason
    assert (answered.status, reason, items_of(answered)) == expected
    assert answered.id == "resp_01900000-0000-7000-8000-000000000002"
    assert usage_of(answered) == COUNTED


RECORDED_STREAMS: dict[str, tuple[str, str, list[str], str, str]] = {
    "response.sse": ("A chain, a crank and a saddle.", "", [], "response.completed", "standard"),
    "response_thought.sse": ("Four.", "Two and two.", [], "response.completed", "standard"),
    "response_stood_in.sse": (
        "From the model that stood in.",
        "",
        [],
        "response.completed",
        "second",
    ),
    "response_cut_off.sse": ("One, two, three", "", [], "response.incomplete", "standard"),
    "response_nothing.sse": ("", "", [], "response.completed", "standard"),
    "response_broke_off.sse": ("Half an ", "", [], "response.failed", "standard"),
    "response_stopping.sse": ("Half an ", "", [], "response.failed", "standard"),
    "response_called.sse": (
        "Let me look. ",
        "The weather is a tool's to say.",
        ['get_weather {"city":"Izmir"}'],
        "response.completed",
        "standard",
    ),
    "response_called_twice.sse": (
        "",
        "",
        ['get_weather {"city":"Izmir"}', "get_time {}"],
        "response.completed",
        "standard",
    ),
    "response_called_signed.sse": (
        "",
        "",
        ['get_weather {"city":"Izmir"}'],
        "response.completed",
        "standard",
    ),
}
"""What each recorded stream says, read event by event: its words, its thought, its
calls, its last event and the model every response in it names."""

FAILURES = {"response_broke_off.sse": BROKE_OFF, "response_stopping.sse": STOPPING}
"""The words of each recorded stream that ends with `response.failed`."""


@pytest.mark.parametrize(("name", "expected"), RECORDED_STREAMS.items())
async def test_the_sdk_reads_each_recorded_response_stream_as_it_was_meant(
    name: str, expected: tuple[str, str, list[str], str, str]
) -> None:
    """The words and the thought, by their deltas; each call, whole in the item its
    `response.output_item.done` has; the last event, of the three kinds; and the model
    every response of the stream names. A stream that ends with `response.failed` says
    its failure's words, and `server_error`."""
    words, thought, calls, models = "", "", list[str](), set[str]()
    async with replaying(name) as sdk:
        events = [
            event
            async for event in await sdk.responses.create(
                model="standard", input="Name three bike parts.", stream=True
            )
        ]
    for event in events:
        match event.type:
            case "response.output_text.delta":
                words += event.delta
            case "response.reasoning_text.delta":
                thought += event.delta
            case "response.output_item.done" if event.item.type == "function_call":
                calls.append(f"{event.item.name} {event.item.arguments}")
            case "response.created" | "response.completed" | "response.incomplete":
                models.add(event.response.model)
            case "response.failed":
                models.add(event.response.model)
                assert event.response.error is not None
                assert (event.response.error.code, event.response.error.message) == (
                    "server_error",
                    FAILURES[name],
                )
            case _:
                pass

    [model] = models
    assert (words, thought, calls, events[-1].type, model) == expected


@pytest.mark.parametrize(
    ("stream", "whole"),
    [
        ("response.sse", "response.json"),
        ("response_thought.sse", "response_thought.json"),
        ("response_called.sse", "response_called.json"),
        ("response_called_signed.sse", "response_called_signed.json"),
    ],
)
async def test_the_sdks_helper_ends_a_recorded_stream_with_the_whole_response(
    stream: str, whole: str
) -> None:
    """Its final response is the one asked whole, member for member, a call's signature
    kept beside it."""
    async with (
        replaying(stream) as sdk,
        sdk.responses.stream(model="standard", input="Name three bike parts.") as streamed,
    ):
        final = await streamed.get_final_response()
    async with replaying(whole) as sdk:
        asked = await sdk.responses.create(model="standard", input="Name three bike parts.")

    assert answers(final) == answers(asked)
    assert final.id == asked.id


async def test_the_sdks_helper_raises_for_a_recorded_stream_of_an_answer_cut_at_its_longest() -> (
    None
):
    """Its final response needs `response.completed`, measured: a cut answer is
    `response.incomplete`, which the SDK reads event by event, and its helper raises for."""
    with pytest.raises(RuntimeError, match=r"response\.completed"):
        async with (
            replaying("response_cut_off.sse") as sdk,
            sdk.responses.stream(model="standard", input="Name three bike parts.") as streamed,
        ):
            await streamed.get_final_response()


# --- The form, by OpenAI's own types --------------------------------------------------

BESIDE = {"extra_content"}
"""The one member of Actio's own, beside a call whose model's server gave a thought's
signature with it (ADR 0038), which no type of OpenAI's declares."""

EVENTS: TypeAdapter[Any] = TypeAdapter(ResponseStreamEvent)


def undeclared(read: Any, at: str) -> Iterator[str]:
    """Where `read`, as the SDK's types read it, holds a member its type doesn't declare,
    at any level: never below a call's `arguments`, a text, or a function's `parameters`,
    a mapping the SDK's type takes whatever it holds."""
    if isinstance(read, BaseModel):
        for member in read.model_extra or {}:
            yield f"{at}.{member}"
        for member in type(read).model_fields:
            yield from undeclared(getattr(read, member), f"{at}.{member}")
    elif isinstance(read, list):
        for place, each in enumerate(read):
            yield from undeclared(each, f"{at}[{place}]")


def beside_a_signed_call(read: Any, at: str) -> Iterator[str]:
    """Where `read` holds a call that a thought's signature was given with."""
    if isinstance(read, ResponseFunctionToolCall) and read.model_extra:
        yield at
    if isinstance(read, BaseModel):
        for member in type(read).model_fields:
            yield from beside_a_signed_call(getattr(read, member), f"{at}.{member}")
    elif isinstance(read, list):
        for place, each in enumerate(read):
            yield from beside_a_signed_call(each, f"{at}[{place}]")


def test_every_recorded_response_is_of_openais_own_types_and_says_nothing_beside() -> None:
    """Every recorded whole response validates as the SDK's `Response`, every member it
    requires written with a value of its type, and every event of every recorded stream
    as the SDK's event of its `type`; and nothing of any of them, at any level, is a
    member its type doesn't declare, but `extra_content` beside a signed call, which is
    there exactly where the signed calls are."""
    wholes = sorted(RECORDED.glob("response*.json"))
    streams = sorted(RECORDED.glob("response*.sse"))
    read: list[tuple[str, Any]] = [
        (path.name, Response.model_validate(json.loads(path.read_text()))) for path in wholes
    ]
    for path in streams:
        for line in path.read_text().splitlines():
            if line.startswith("data: "):
                event = EVENTS.validate_python(json.loads(line.removeprefix("data: ")))
                read.append((f"{path.name} {event.sequence_number}", event))

    assert (len(wholes), len(streams)) == (5, 10)
    found = [(name, place) for name, each in read for place in undeclared(each, "")]
    signed = [
        (name, f"{place}.extra_content")
        for name, each in read
        for place in beside_a_signed_call(each, "")
    ]
    assert found == signed
    assert {name.split(" ")[0] for name, _ in signed} == {
        "response_called_signed.json",
        "response_called_signed.sse",
    }
    for _, place in found:
        assert place.rsplit(".", 1)[-1] in BESIDE
