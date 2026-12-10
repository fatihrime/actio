"""The OpenAI-compatible adapter.

The first half talks to fakellm, in process. fakellm is an independent implementation of
the wire format, itself checked with OpenAI's official SDK, so the two keep each other
honest. Directives in the prompt, such as `[[think: ...]]`, script what it answers.

The second half feeds the adapter responses written here: the ways real servers differ
from one another, which one fake shouldn't try to imitate all at once.
"""

import asyncio
import copy
import json
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import aclosing
from dataclasses import replace
from typing import Any

import httpx2
import pytest

from actio_fakellm.app import create_app, vector_of
from actio_llm import (
    Assistant,
    ChatRequest,
    ConnectionFailedError,
    ContextOverflowError,
    Embedded,
    Finish,
    FinishReason,
    LLMError,
    ModelNotFoundError,
    MustCall,
    ProviderError,
    ProviderUnavailableError,
    RateLimitedError,
    ReasoningDelta,
    RequestRejectedError,
    StreamEvent,
    StreamInterruptedError,
    System,
    TextDelta,
    Timeouts,
    Timings,
    TookTooLongError,
    ToolCall,
    ToolResult,
    ToolSpec,
    ToolUseFailedError,
    Usage,
    User,
)
from actio_llm.openai_compatible import (
    _STRAY_LINES,
    OWN_MEMBERS,
    SIGNATURE_STAND_IN,
    OpenAICompatible,
    _error_parts,
    _Parser,
)

pytestmark = pytest.mark.anyio

WEATHER = ToolSpec(
    name="get_weather",
    description="Get the current weather for a city.",
    parameters={"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]},
)


def ask(prompt: str, **options: Any) -> ChatRequest:
    return ChatRequest(model="fake-chat", messages=[User(prompt)], **options)


async def collect(stream: AsyncGenerator[StreamEvent]) -> list[StreamEvent]:
    async with aclosing(stream) as events:
        return [event async for event in events]


def text_of(events: list[StreamEvent]) -> str:
    return "".join(event.text for event in events if isinstance(event, TextDelta))


# --- Against fakellm -----------------------------------------------------------------

type Fake = Callable[..., OpenAICompatible]


@pytest.fixture
async def fake() -> AsyncIterator[Fake]:
    """Call it to get an adapter talking to a fakellm server, in process."""
    clients: list[httpx2.AsyncClient] = []

    def start(**options: Any) -> OpenAICompatible:
        client = httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=create_app()), base_url="http://fakellm/v1"
        )
        clients.append(client)
        return OpenAICompatible(client, provider="fakellm", **options)

    yield start
    for client in clients:
        await client.aclose()


async def test_streams_the_answer_then_one_finish_with_token_counts(fake: Fake) -> None:
    events = await collect(fake().stream(ask("hello there")))

    assert events == [
        TextDelta("Echo: "),
        TextDelta("hello "),
        TextDelta("there"),
        Finish(FinishReason.STOP, Usage(input_tokens=2, output_tokens=3)),
    ]


async def test_max_output_tokens_cuts_the_answer(fake: Fake) -> None:
    events = await collect(fake().stream(ask("hello there", max_output_tokens=2)))

    assert text_of(events) == "Echo: hello "
    assert events[-1] == Finish(FinishReason.LENGTH, Usage(input_tokens=2, output_tokens=2))


async def test_a_server_that_only_knows_max_tokens_can_be_served(fake: Fake) -> None:
    old_style = fake(output_limit_field="max_tokens")
    events = await collect(old_style.stream(ask("hello there", max_output_tokens=1)))

    assert text_of(events) == "Echo: "


async def test_reasoning_streams_before_the_answer(fake: Fake) -> None:
    events = await collect(fake().stream(ask("[[think: two plus two]] What is 2+2?")))

    assert events[:5] == [
        ReasoningDelta("two "),
        ReasoningDelta("plus "),
        ReasoningDelta("two"),
        TextDelta("Echo: "),
        TextDelta("What "),
    ]
    finish = events[-1]
    assert isinstance(finish, Finish)
    assert finish.usage is not None
    assert finish.usage.output_tokens == 3 + 4  # reasoning counts as output


async def test_a_tool_call_is_put_together_from_its_fragments(fake: Fake) -> None:
    """fakellm streams the arguments 12 characters at a time, as OpenAI's format allows."""
    prompt = '[[call: get_weather {"city": "Izmir", "unit": "celsius"}]] Weather in Izmir?'
    events = await collect(fake().stream(ask(prompt, tools=[WEATHER])))

    assert events[0] == ToolCall(
        "call_fake_000001", "get_weather", {"city": "Izmir", "unit": "celsius"}
    )
    finish = events[-1]
    assert isinstance(finish, Finish)
    assert finish.reason is FinishReason.TOOL_CALLS
    assert len(events) == 2


async def test_several_tool_calls_arrive_in_order(fake: Fake) -> None:
    prompt = '[[call: get_weather {"city": "Izmir"}]] [[call: get_time]] Both, please.'
    events = await collect(fake().stream(ask(prompt, tools=[WEATHER])))

    assert events[:2] == [
        ToolCall("call_fake_000001", "get_weather", {"city": "Izmir"}),
        ToolCall("call_fake_000002", "get_time", {}),
    ]


async def test_a_tool_result_goes_back_as_history(fake: Fake) -> None:
    call = ToolCall("call_fake_000001", "get_weather", {"city": "Izmir"})
    request = ChatRequest(
        model="fake-chat",
        messages=[
            User('[[call: get_weather {"city": "Izmir"}]] Weather in Izmir?'),
            Assistant(tool_calls=(call,)),
            ToolResult(call.id, call.name, "18 degrees"),
        ],
        tools=[WEATHER],
    )
    events = await collect(fake().stream(request))

    assert text_of(events) == "Echo: 18 degrees"  # the next step answers; it doesn't call again
    # 7 words in the user's message and 2 in the tool's result: fakellm counts words.
    assert events[-1] == Finish(FinishReason.STOP, Usage(input_tokens=9, output_tokens=3))


async def test_an_unknown_model_is_reported_as_such(fake: Fake) -> None:
    request = ChatRequest(model="gpt-9", messages=[User("hello")])
    with pytest.raises(ModelNotFoundError, match="does not exist") as caught:
        await collect(fake().stream(request))

    assert caught.value.model == "gpt-9"


@pytest.mark.parametrize(
    ("directive", "error"),
    [
        ("[[fail: 503]]", ProviderUnavailableError),
        ("[[fail: 500]]", ProviderError),
        ("[[fail: 401]]", ProviderError),
        ("[[fail: 400]]", RequestRejectedError),
        ("[[fail: 400 context_length_exceeded]]", ContextOverflowError),
    ],
)
async def test_http_errors_become_typed_errors(
    fake: Fake, directive: str, error: type[Exception]
) -> None:
    with pytest.raises(error, match="fakellm answered HTTP") as caught:
        await collect(fake().stream(ask(f"{directive} hello")))

    assert type(caught.value) is error


async def test_a_rate_limit_says_how_long_to_wait(fake: Fake) -> None:
    with pytest.raises(RateLimitedError) as caught:
        await collect(fake().stream(ask("[[fail: 429]] hello")))

    assert caught.value.retry_after_s == 1.0
    assert isinstance(caught.value, ProviderUnavailableError)  # so a router can fall back


async def test_a_rate_limit_says_the_wait_the_fake_was_told_to_name(fake: Fake) -> None:
    """Longer than a walk waits out itself: what a test of a provider's own wait asks
    the fake for."""
    with pytest.raises(RateLimitedError) as caught:
        await collect(fake().stream(ask("[[fail: 429]] [[retry-after: 30]] hello")))

    assert caught.value.retry_after_s == 30.0


async def test_an_answer_that_ends_early_is_an_interruption(fake: Fake) -> None:
    received: list[StreamEvent] = []
    stream = fake().stream(ask("[[drop: 2]] hello there"))

    async def read() -> None:
        async for event in stream:
            received.append(event)  # noqa: PERF401 - the list must outlive the exception

    with pytest.raises(StreamInterruptedError, match="ended before it finished"):
        await read()

    assert received == [TextDelta("Echo: "), TextDelta("hello ")]


async def test_a_server_that_is_too_slow_to_start_is_unavailable(fake: Fake) -> None:
    impatient = fake(timeouts=Timeouts(first_event_s=0.05))
    with pytest.raises(ProviderUnavailableError, match=r"fakellm didn't start answering"):
        await collect(impatient.stream(ask("[[delay: 2]] hello")))


async def test_models_lists_what_the_server_offers(fake: Fake) -> None:
    assert await fake().models() == ["fake-chat", "fake-quiet"]


TEXTS = ["Velora Cycles opens at nine.", "Zincir yağı kasanın yanında satılır."]


async def test_texts_are_embedded_one_vector_each_in_their_order(fake: Fake) -> None:
    """fakellm makes a text's vector from its words, and counts them as tokens."""
    embedded = await fake().embed("fake-chat", TEXTS)

    assert embedded == Embedded([vector_of(text) for text in TEXTS], 5 + 5)
    assert [len(vector) for vector in embedded.vectors] == [1024, 1024]


async def test_embedding_with_a_model_the_server_hasnt_got_says_so(fake: Fake) -> None:
    with pytest.raises(ModelNotFoundError, match="does not exist") as caught:
        await fake().embed("text-embedding-9", TEXTS)

    assert caught.value.model == "text-embedding-9"


# --- Responses written here ----------------------------------------------------------

type Handler = Callable[[httpx2.Request], httpx2.Response]
type Serve = Callable[..., OpenAICompatible]

STOP = {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}


def delta(**fields: Any) -> dict[str, Any]:
    return {"choices": [{"index": 0, "delta": fields, "finish_reason": None}]}


def sse(*events: dict[str, Any] | str) -> bytes:
    lines = [e if isinstance(e, str) else f"data: {json.dumps(e)}" for e in events]
    return "".join(f"{line}\n\n" for line in lines).encode()


def gemini_error(code: int, message: str, status: str) -> dict[str, Any]:
    """An error as the Gemini API writes one: its code a number, and its name in
    `status`. Its chat answers with a list of one such object."""
    return {"error": {"code": code, "message": message, "status": status}}


KEY_REFUSED = "Please pass a valid API key"
INVALID = "Request contains an invalid argument."
TOO_LARGE = {
    "error": {
        "message": "Request too large for model `openai/gpt-oss-120b` on tokens per minute "
        "(TPM): Limit 8000, Requested 9851, please reduce your message size and try again.",
        "type": "tokens",
        "code": "rate_limit_exceeded",
    }
}


@pytest.fixture
async def serve() -> AsyncIterator[Serve]:
    """Call with a handler, or with the body of a 200 response, to get an adapter."""
    clients: list[httpx2.AsyncClient] = []

    def start(answer: Handler | bytes, **options: Any) -> OpenAICompatible:
        def fixed(_request: httpx2.Request) -> httpx2.Response:
            assert isinstance(answer, bytes)
            return httpx2.Response(200, content=answer)

        handler = fixed if isinstance(answer, bytes) else answer
        client = httpx2.AsyncClient(
            base_url="http://provider.test/v1", transport=httpx2.MockTransport(handler)
        )
        clients.append(client)
        return OpenAICompatible(client, provider="Example", **options)

    yield start
    for client in clients:
        await client.aclose()


async def test_a_request_becomes_openais_json(serve: Serve) -> None:
    sent: list[tuple[str, dict[str, Any]]] = []

    def chat(request: httpx2.Request) -> httpx2.Response:
        sent.append((str(request.url), json.loads(request.content)))
        return httpx2.Response(200, content=sse(STOP, "data: [DONE]"))

    call = ToolCall("call_1", "get_weather", {"city": "Izmir"})
    request = ChatRequest(
        model="some-model",
        messages=[
            System("Be brief."),
            User("Weather in Izmir?"),
            Assistant(tool_calls=(call,), reasoning="I should look it up."),
            ToolResult("call_1", "get_weather", "18 degrees"),
            Assistant("It is 18 degrees."),
        ],
        tools=[WEATHER],
        max_output_tokens=512,
        context_window=8192,
        thinking=False,
        temperature=0.2,
        top_p=0.9,
        seed=3,
        stop=["END"],
    )
    await collect(serve(chat).stream(request))

    assert sent == [
        (
            "http://provider.test/v1/chat/completions",
            {
                "model": "some-model",
                "messages": [
                    {"role": "system", "content": "Be brief."},
                    {"role": "user", "content": "Weather in Izmir?"},
                    {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "get_weather",
                                    "arguments": '{"city": "Izmir"}',
                                },
                            }
                        ],
                    },
                    {"role": "tool", "tool_call_id": "call_1", "content": "18 degrees"},
                    {"role": "assistant", "content": "It is 18 degrees."},
                ],
                "stream": True,
                "stream_options": {"include_usage": True},
                "max_completion_tokens": 512,
                "temperature": 0.2,
                "top_p": 0.9,
                "seed": 3,
                "stop": ["END"],
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": "get_weather",
                            "description": "Get the current weather for a city.",
                            "parameters": dict(WEATHER.parameters),
                        },
                    }
                ],
                "reasoning_effort": "none",  # thinking=False; the context window isn't sent
            },
        )
    ]


@pytest.mark.parametrize(
    ("must_call", "sent"),
    [
        (MustCall(), "required"),
        (MustCall("get_weather"), {"type": "function", "function": {"name": "get_weather"}}),
    ],
)
async def test_a_call_required_becomes_tool_choice(
    serve: Serve, must_call: MustCall, sent: Any
) -> None:
    """Of any tool, or of the one named; and a request that requires none, with tools or
    without, has no `tool_choice`, as every request recorded before it has none."""
    bodies: list[dict[str, Any]] = []

    def chat(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        return httpx2.Response(200, content=sse(STOP))

    adapter = serve(chat)
    await collect(adapter.stream(ask("hi", tools=[WEATHER], must_call=must_call)))
    await collect(adapter.stream(ask("hi", tools=[WEATHER])))
    await collect(adapter.stream(ask("hi")))

    required, offered, plain = bodies
    assert required["tool_choice"] == sent
    assert required["tools"] == offered["tools"]
    assert "tool_choice" not in offered
    assert "tool_choice" not in plain


PARIS = ToolCall("call_1", "get_weather", {"city": "Paris"})
ROME = ToolCall("call_2", "get_weather", {"city": "Rome"})


def calls_sent(*answers: tuple[ToolCall, ...]) -> ChatRequest:
    """A request whose earlier answers made these calls, each with its results after it."""
    messages: list[Any] = [User("Weather in Paris and Rome?")]
    for calls in answers:
        messages.append(Assistant(tool_calls=calls))
        messages += [ToolResult(call.id, call.name, "Sunny.") for call in calls]
    return ChatRequest(model="some-model", messages=messages, tools=[WEATHER])


def with_signature(signature: str) -> dict[str, Any]:
    return {"extra_content": {"google": {"thought_signature": signature}}}


async def bodies_of(serve: Serve, request: ChatRequest, **options: Any) -> list[dict[str, Any]]:
    """The bodies a client with `options` sends for `request`, once."""
    bodies: list[dict[str, Any]] = []

    def chat(sent: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(sent.content))
        return httpx2.Response(200, content=sse(STOP))

    await collect(serve(chat, **options).stream(request))
    return bodies


def written_calls(body: dict[str, Any]) -> list[list[dict[str, Any]]]:
    """Each earlier answer's calls, as the body writes them."""
    return [message["tool_calls"] for message in body["messages"] if "tool_calls" in message]


@pytest.mark.parametrize(
    ("answers", "beside"),
    [
        # A call its server signed goes back with its own.
        (((replace(PARIS, signature="Q2lj"),),), [[with_signature("Q2lj")]]),
        # One that has none, as another server's model made it, with Google's stand-in.
        (((PARIS,),), [[with_signature(SIGNATURE_STAND_IN)]]),
        # Of two that have none, the first alone, as the Gemini API signs only the first.
        (((PARIS, ROME),), [[with_signature(SIGNATURE_STAND_IN), {}]]),
        # A signed first and an unsigned second, as the Gemini API gives two: the second
        # gets nothing.
        (((replace(PARIS, signature="Q2lj"), ROME),), [[with_signature("Q2lj"), {}]]),
        # Each with its own, the stand-in never in a signature's place.
        (
            ((replace(PARIS, signature="Q2lj"), replace(ROME, signature="Um9t")),),
            [[with_signature("Q2lj"), with_signature("Um9t")]],
        ),
        (
            ((PARIS, replace(ROME, signature="Um9t")),),
            [[with_signature(SIGNATURE_STAND_IN), with_signature("Um9t")]],
        ),
        # Every answer's first call, in a loop of several steps.
        (
            ((PARIS, ROME), (replace(PARIS, id="call_3"),), (replace(ROME, signature="Um9t"),)),
            [
                [with_signature(SIGNATURE_STAND_IN), {}],
                [with_signature(SIGNATURE_STAND_IN)],
                [with_signature("Um9t")],
            ],
        ),
    ],
    ids=[
        "a signed call",
        "an unsigned call",
        "two unsigned calls",
        "a signed first and an unsigned second",
        "two signed calls",
        "an unsigned first and a signed second",
        "three earlier answers",
    ],
)
async def test_a_model_that_wants_signatures_is_sent_each_calls_and_the_stand_in_for_a_first(
    serve: Serve, answers: tuple[tuple[ToolCall, ...], ...], beside: list[list[dict[str, Any]]]
) -> None:
    """Told, each call is written as before, with its signature beside it where it has
    one, and the first call of an answer that has none with Google's stand-in. Nothing
    else of the body changes."""
    request = calls_sent(*answers)

    [told] = await bodies_of(serve, request, thought_signatures=True)
    [not_told] = await bodies_of(serve, request)

    assert written_calls(told) == [
        [call | more for call, more in zip(calls, mores, strict=True)]
        for calls, mores in zip(written_calls(not_told), beside, strict=True)
    ]
    assert [m for m in told["messages"] if "tool_calls" not in m] == [
        m for m in not_told["messages"] if "tool_calls" not in m
    ]
    assert {name: value for name, value in told.items() if name != "messages"} == {
        name: value for name, value in not_told.items() if name != "messages"
    }


async def test_a_model_that_wants_signatures_is_sent_an_answer_without_calls_as_ever(
    serve: Serve,
) -> None:
    request = ChatRequest(
        model="some-model", messages=[User("Hi."), Assistant("Hello."), User("Weather?")]
    )

    assert await bodies_of(serve, request, thought_signatures=True) == await bodies_of(
        serve, request
    )


@pytest.mark.parametrize("options", [{}, {"thought_signatures": False}], ids=["left out", "false"])
async def test_a_model_not_told_is_sent_no_signature_whatever_its_calls_hold(
    serve: Serve, options: dict[str, Any]
) -> None:
    """The default: every request is written as it was before signatures were read, with
    a signature in a call or without, so that Groq's, fakellm's and every recorded body
    stays as it is."""
    signed_calls = calls_sent(
        (replace(PARIS, signature="Q2lj"), replace(ROME, signature="Um9t")),
        (replace(PARIS, id="call_3", signature="Q2lj"),),
    )
    unsigned = calls_sent((PARIS, ROME), (replace(PARIS, id="call_3"),))

    [body] = await bodies_of(serve, signed_calls, **options)

    assert [body] == await bodies_of(serve, unsigned)
    assert "extra_content" not in json.dumps(body)
    assert "Q2lj" not in json.dumps(body)


async def test_the_stand_in_is_googles_own_and_never_read_into_a_call(serve: Serve) -> None:
    """The string Google documents for a call that has none. A model's call that comes
    without a signature has none, also from a client that sends one back: the stand-in
    is written into a request, and never comes out of the client."""
    answered = sse(delta(tool_calls=[whole_call("call_1", "Paris")]), STOP)
    bodies: list[dict[str, Any]] = []

    def chat(sent: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(sent.content))
        return httpx2.Response(200, content=answered)

    adapter = serve(chat, thought_signatures=True)
    [call, _] = await collect(adapter.stream(ask("Weather in Paris?", tools=[WEATHER])))
    assert isinstance(call, ToolCall)
    await collect(adapter.stream(calls_sent((call,))))

    assert SIGNATURE_STAND_IN == "skip_thought_signature_validator"
    assert call == ToolCall("call_1", "get_weather", {"city": "Paris"})
    assert call.signature == ""
    [[sent_back]] = written_calls(bodies[1])
    assert sent_back["extra_content"] == {"google": {"thought_signature": SIGNATURE_STAND_IN}}


async def test_a_requests_instructions_are_sent_as_one_message_first_wherever_they_stand(
    serve: Serve,
) -> None:
    """One before the conversation, one before the last question, after an answer's call
    and before its result, and one after the last question: one message of the role
    `system`, first, the three in their order with a blank line between, and every other
    message as it is written without them, in its order, the call with its signature. The
    Gemini API's layer keeps the last `system` message of a request alone (ADR 0047)."""
    call = replace(PARIS, signature="Q2lj")
    request = ChatRequest(
        model="some-model",
        messages=[
            System("End every reply with KIWI."),
            User("Weather in Paris?"),
            Assistant(tool_calls=(call,)),
            System("Begin your reply with BANANA."),
            ToolResult("call_1", "get_weather", "Sunny."),
            User("And is it warm?"),
            System("Write the number 42."),
        ],
        tools=[WEATHER],
    )

    [body] = await bodies_of(serve, request, thought_signatures=True)

    assert body["messages"] == [
        {
            "role": "system",
            "content": "End every reply with KIWI.\n\nBegin your reply with BANANA.\n\n"
            "Write the number 42.",
        },
        {"role": "user", "content": "Weather in Paris?"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "get_weather", "arguments": '{"city": "Paris"}'},
                    **with_signature("Q2lj"),
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": "Sunny."},
        {"role": "user", "content": "And is it warm?"},
    ]


@pytest.mark.parametrize(
    ("thinking", "sent"), [(None, None), (True, None), (False, "none"), ("low", "low")]
)
async def test_thinking_becomes_reasoning_effort(
    serve: Serve, thinking: bool | str | None, sent: str | None
) -> None:
    bodies: list[dict[str, Any]] = []

    def chat(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        return httpx2.Response(200, content=sse(STOP))

    await collect(serve(chat).stream(ask("hi", thinking=thinking)))

    assert bodies[0].get("reasoning_effort") == sent


SHOW_THOUGHTS = {"extra_body": {"google": {"thinking_config": {"include_thoughts": True}}}}


@pytest.mark.parametrize(
    ("options", "thinking", "members"),
    [
        # A model that always reasons, and can be told no less than "low".
        ({"thinking_off": {"reasoning_effort": "low"}}, False, {"reasoning_effort": "low"}),
        ({"thinking_off": {"reasoning_effort": "low"}}, True, {}),
        # A model whose thoughts are sent only when asked for.
        ({"thinking_on": SHOW_THOUGHTS}, True, SHOW_THOUGHTS),
        ({"thinking_on": SHOW_THOUGHTS}, False, {"reasoning_effort": "none"}),
        # Told nothing when it is off: an empty mapping isn't one left out.
        ({"thinking_off": {}}, False, {}),
        # A level, or nothing asked: as without the two.
        (
            {"thinking_off": {"reasoning_effort": "low"}, "thinking_on": SHOW_THOUGHTS},
            "high",
            {"reasoning_effort": "high"},
        ),
        ({"thinking_off": {"reasoning_effort": "low"}, "thinking_on": SHOW_THOUGHTS}, None, {}),
    ],
)
async def test_what_a_model_is_told_about_reasoning_is_the_callers_to_say(
    serve: Serve, options: dict[str, Any], thinking: bool | str | None, members: dict[str, Any]
) -> None:
    bodies: list[dict[str, Any]] = []

    def chat(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        return httpx2.Response(200, content=sse(STOP))

    await collect(serve(chat, **options).stream(ask("hi", thinking=thinking)))

    [body] = bodies
    assert {name: value for name, value in body.items() if name not in OWN_MEMBERS} == members


async def test_what_a_model_is_told_about_reasoning_is_copied_and_never_shared(
    serve: Serve,
) -> None:
    bodies: list[dict[str, Any]] = []

    def chat(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        return httpx2.Response(200, content=sse(STOP))

    told = copy.deepcopy(SHOW_THOUGHTS)
    adapter = serve(chat, thinking_on=told)
    told["extra_body"]["google"]["thinking_config"]["include_thoughts"] = False  # its own
    await collect(adapter.stream(ask("hi", thinking=True)))
    first, second = (adapter._body(ask("hi", thinking=True)) for _ in range(2))

    assert bodies[0]["extra_body"] == SHOW_THOUGHTS["extra_body"]
    nested = [body["extra_body"]["google"]["thinking_config"] for body in (first, second)]
    assert nested[0] == nested[1]
    assert nested[0] is not nested[1]


@pytest.mark.parametrize("option", ["thinking_off", "thinking_on"])
@pytest.mark.parametrize("member", sorted(OWN_MEMBERS))
async def test_what_a_model_is_told_about_reasoning_cant_be_what_the_client_writes(
    serve: Serve, option: str, member: str
) -> None:
    with pytest.raises(ValueError, match=f"{option} can't hold '{member}'"):
        serve(b"", **{option: {"reasoning_effort": "low", member: "anything"}})


@pytest.mark.parametrize("output_limit_field", ["max_completion_tokens", "max_tokens"])
async def test_every_member_the_client_writes_is_one_of_its_own(
    serve: Serve, output_limit_field: str
) -> None:
    """So that what a model is told about reasoning never overwrites one of them."""
    bodies: list[dict[str, Any]] = []

    def chat(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        return httpx2.Response(200, content=sse(STOP))

    request = ask(
        "hi",
        tools=[WEATHER],
        must_call=MustCall(),
        max_output_tokens=512,
        temperature=0.2,
        top_p=0.9,
        seed=3,
        stop=["END"],
        thinking="low",
    )
    await collect(serve(chat, output_limit_field=output_limit_field).stream(request))

    [body] = bodies
    assert set(body) - OWN_MEMBERS == {"reasoning_effort"}  # the level, as it was asked


async def test_reasoning_is_read_under_its_older_name_too(serve: Serve) -> None:
    body = sse(delta(reasoning_content="Hmm."), delta(content="Yes."), STOP, "data: [DONE]")
    events = await collect(serve(body).stream(ask("hi")))

    assert events[:2] == [ReasoningDelta("Hmm."), TextDelta("Yes.")]


def thought(content: str) -> dict[str, Any]:
    """A piece of a thought, sent inside the text as the Gemini API sends it."""
    return delta(content=content, extra_content={"google": {"thought": True}})


SIGNED = {
    "choices": [
        {
            "index": 0,
            "delta": {"extra_content": {"google": {"thought_signature": "c2lnbmF0dXJl"}}},
            "finish_reason": "stop",
        }
    ]
}


async def test_thoughts_sent_inside_the_text_are_reasoning(serve: Serve) -> None:
    body = sse(
        thought("<thought>**Seating them**\n\nEli is at an end."),
        thought("**Checking**\n\nDua sits next to Eli."),
        thought("**Done**\n\nIt holds.\n\n"),
        delta(content="</thought>Eli, Dua, Ada,"),
        delta(content=" Ben, Cem."),
        SIGNED,
        "data: [DONE]",
    )
    events = await collect(serve(body).stream(ask("hi", thinking=True)))

    assert events == [
        ReasoningDelta("**Seating them**\n\nEli is at an end."),
        ReasoningDelta("**Checking**\n\nDua sits next to Eli."),
        ReasoningDelta("**Done**\n\nIt holds.\n\n"),
        TextDelta("Eli, Dua, Ada,"),
        TextDelta(" Ben, Cem."),
        Finish(FinishReason.STOP, None),
    ]


async def test_the_thought_tags_are_taken_off_where_they_open_and_close_and_nowhere_else(
    serve: Serve,
) -> None:
    """An answer may write the tags itself. Only the start of a thought loses its
    opening tag, and only the first text after thoughts its closing one."""
    body = sse(
        thought("<thought>Say how a <thought> is written."),
        delta(content="</thought></thought> closes one,"),
        delta(content="</thought> too."),
        STOP,
    )
    events = await collect(serve(body).stream(ask("hi", thinking=True)))

    assert events[:3] == [
        ReasoningDelta("Say how a <thought> is written."),
        TextDelta("</thought> closes one,"),
        TextDelta("</thought> too."),
    ]


async def test_an_answer_without_thoughts_keeps_the_tags_it_writes(serve: Serve) -> None:
    body = sse(
        delta(content="</thought> closes a thought,"),
        delta(content=" and <thought> opens one."),
        STOP,
    )
    events = await collect(serve(body).stream(ask("hi")))

    assert events[:2] == [
        TextDelta("</thought> closes a thought,"),
        TextDelta(" and <thought> opens one."),
    ]


async def test_a_piece_marked_otherwise_than_as_a_thought_stays_text(serve: Serve) -> None:
    """Only `"thought": true` makes a piece a thought. The Gemini API marks other pieces
    under the same member, such as one with a thought's signature beside its text."""
    signed = delta(content="Paris", extra_content={"google": {"thought_signature": "c2ln"}})
    not_a_thought = delta(content=" it is.", extra_content={"google": {"thought": False}})
    events = await collect(serve(sse(signed, not_a_thought, STOP)).stream(ask("hi")))

    assert events == [TextDelta("Paris"), TextDelta(" it is."), Finish(FinishReason.STOP, None)]


async def test_token_counts_include_the_cached_part(serve: Serve) -> None:
    usage = {
        "choices": [],
        "usage": {
            "prompt_tokens": 1200,
            "completion_tokens": 40,
            "total_tokens": 1240,
            "prompt_tokens_details": {"cached_tokens": 1024},
        },
    }
    events = await collect(
        serve(sse(delta(content="ok"), STOP, usage, "data: [DONE]")).stream(ask("hi"))
    )

    assert events[-1] == Finish(
        FinishReason.STOP, Usage(input_tokens=1200, output_tokens=40, cached_input_tokens=1024)
    )


@pytest.mark.parametrize(
    ("counted", "output"),
    [
        # The Gemini API's: `completion_tokens` leaves out the 120 tokens of reasoning
        # that `total_tokens` holds.
        ({"prompt_tokens": 24, "completion_tokens": 7, "total_tokens": 151}, 127),
        # Groq's, and OpenAI's: the reasoning is part of `completion_tokens` already.
        ({"prompt_tokens": 96, "completion_tokens": 40, "total_tokens": 136}, 40),
        ({"prompt_tokens": 96, "completion_tokens": 40}, 40),
        ({"prompt_tokens": 96, "completion_tokens": 40, "total_tokens": 100}, 40),
        ({"prompt_tokens": 96, "completion_tokens": 40, "total_tokens": "151"}, 40),
    ],
)
async def test_output_tokens_are_counted_whole(
    serve: Serve, counted: dict[str, Any], output: int
) -> None:
    usage = {"choices": [], "usage": counted}
    events = await collect(serve(sse(delta(content="ok"), STOP, usage)).stream(ask("hi")))

    assert events[-1] == Finish(
        FinishReason.STOP, Usage(input_tokens=counted["prompt_tokens"], output_tokens=output)
    )


# Groq's, in seconds: 40 tokens written in 0.083 s, after 0.28 s in its queue.
TIMES = {
    "queue_time": 0.281741382,
    "prompt_time": 0.003890232,
    "completion_time": 0.0828675,
    "total_time": 0.086757732,
}


async def test_where_the_time_went_is_read_when_the_usage_says_it(serve: Serve) -> None:
    usage = {"choices": [], "usage": {"prompt_tokens": 96, "completion_tokens": 40, **TIMES}}
    events = await collect(serve(sse(delta(content="ok"), STOP, usage)).stream(ask("hi")))

    finish = events[-1]
    assert isinstance(finish, Finish)
    assert finish.timings == Timings(load_ms=0, prompt_ms=4, generation_ms=83, total_ms=368)
    assert finish.tokens_per_second == pytest.approx(40 / 0.083)


@pytest.mark.parametrize(
    ("times", "timings"),
    [
        ({}, None),  # nothing said of it, as most servers do
        ({"completion_time": 0.5}, Timings(0, 0, 500, 0)),  # the others count 0
        ({"completion_time": 0.0004, "total_time": 1.2}, Timings(0, 0, 0, 1200)),
        (TIMES | {"queue_time": -0.1}, None),
        (TIMES | {"queue_time": -0.001}, None),
        (TIMES | {"prompt_time": "0.003"}, None),
        (TIMES | {"completion_time": None}, None),
        (TIMES | {"total_time": True}, None),
        # `NaN` and `Infinity`, as JSON reads them.
        (TIMES | {"completion_time": float("nan")}, None),
        (TIMES | {"queue_time": float("inf")}, None),
        # Too long to be counted in milliseconds without an error, or to be held.
        (TIMES | {"completion_time": 1e306}, None),
        (TIMES | {"total_time": 10**400}, None),  # an integer of 400 digits
        (TIMES | {"queue_time": 1e308, "total_time": 1e308}, None),
    ],
)
async def test_times_that_cant_be_right_give_none(
    serve: Serve, times: dict[str, Any], timings: Timings | None
) -> None:
    usage = {"choices": [], "usage": {"prompt_tokens": 96, "completion_tokens": 40, **times}}
    events = await collect(serve(sse(delta(content="ok"), STOP, usage)).stream(ask("hi")))

    assert events[0] == TextDelta("ok")  # the answer, yielded all the same
    finish = events[-1]
    assert isinstance(finish, Finish)
    assert finish.timings == timings
    assert finish.usage == Usage(input_tokens=96, output_tokens=40)  # counted all the same


async def test_a_server_that_reports_no_usage_gets_none_not_zeros(serve: Serve) -> None:
    """Zeros would be charged as a free request. `None` tells the caller to count."""
    events = await collect(serve(sse(delta(content="ok"), STOP, "data: [DONE]")).stream(ask("hi")))

    assert events[-1] == Finish(FinishReason.STOP, None)


# --- What was counted by the first piece ----------------------------------------------
#
# The Gemini API's layer counts on every chunk as it writes, and reasons before it sends
# a first piece: by then its count holds the thoughts. Groq's layer, as most servers,
# counts at the end alone.


def counting(chunk: dict[str, Any], written: int) -> dict[str, Any]:
    """`chunk` with a count as the Gemini API states one on every chunk: 69 tokens read,
    and `written` so far, thoughts included, which its `completion_tokens` leaves out."""
    counted = {"prompt_tokens": 69, "completion_tokens": 0, "total_tokens": 69 + written}
    return chunk | {"usage": counted}


CALLED = delta(
    tool_calls=[
        {"id": "call_1", "function": {"name": "get_weather", "arguments": '{"city": "Paris"}'}}
    ]
)
"""A whole call in one fragment, as the Gemini API sends one: it is handed on with the
finish."""


@pytest.mark.parametrize(
    ("chunks", "counted"),
    [
        pytest.param(
            [
                counting(thought("<thought>Seating them."), 336),
                counting(delta(content="</thought>Eli, Dua."), 1812),
                counting(STOP, 1887),
            ],
            336,
            id="the first piece's own count",
        ),
        pytest.param(
            [
                counting(delta(role="assistant", content=""), 5),
                counting(delta(content="Paris"), 9),
                counting(STOP, 14),
            ],
            9,
            id="the first piece in a later chunk",
        ),
        pytest.param(
            [counting(delta(role="assistant", content=""), 5), delta(content="Paris"), STOP],
            None,
            id="a count before the first piece, and none with it",
        ),
        pytest.param(
            [
                delta(content="Paris"),
                STOP,
                {"choices": [], "usage": {"prompt_tokens": 69, "completion_tokens": 14}},
            ],
            None,
            id="a count at the end alone",
        ),
        pytest.param(
            [
                counting(thought("<thought>"), 40),
                counting(thought("Seating them."), 336),
                counting(STOP, 1887),
            ],
            336,
            id="a thought's opening tag alone, which is no piece",
        ),
        pytest.param(
            [
                counting(delta(reasoning="Hmm."), 3),
                counting(delta(content="Yes."), 5),
                counting(STOP, 5),
            ],
            3,
            id="a thought first",
        ),
        pytest.param(
            [counting(CALLED, 16), counting(STOP, 32)],
            32,
            id="a call alone, handed on with the finish",
        ),
        pytest.param(
            [
                counting(delta(role="assistant", content=""), 5),
                delta(content="Paris") | {"usage": {"prompt_tokens": "69", "completion_tokens": 9}},
                counting(STOP, 14),
            ],
            None,
            id="a count on the first piece's chunk that can't be read",
        ),
        pytest.param(
            [
                counting(
                    {
                        "choices": [
                            {"index": 0, "delta": {"content": "Paris."}, "finish_reason": "stop"}
                        ]
                    },
                    7,
                )
            ],
            7,
            id="the whole answer and its count in one chunk",
        ),
    ],
)
async def test_what_was_counted_by_the_first_piece_is_its_own_chunks_count_alone(
    serve: Serve, chunks: list[dict[str, Any]], counted: int | None
) -> None:
    """Read as the answer's whole count is read, from the chunk of the first event handed
    on, and from no chunk before or after it."""
    events = await collect(serve(sse(*chunks, "data: [DONE]")).stream(ask("hi")))

    finish = events[-1]
    assert isinstance(finish, Finish)
    assert finish.first_piece_tokens == counted


async def test_what_was_counted_by_the_first_piece_is_no_part_of_the_answers_count(
    serve: Serve,
) -> None:
    body = sse(
        counting(thought("<thought>Seating them."), 336),
        counting(delta(content="</thought>Eli, Dua."), 1812),
        counting(STOP, 1887),
        "data: [DONE]",
    )
    events = await collect(serve(body).stream(ask("hi", thinking=True)))

    assert events[-1] == Finish(
        FinishReason.STOP,
        Usage(input_tokens=69, output_tokens=1887),
        first_piece_tokens=336,
    )


SAID_TRUE = {"prompt_tokens": 69, "completion_tokens": True}
"""A usage whose count is `true`: no whole number, though Python would count it as 1,
one token that no server stated."""


async def test_a_count_stated_as_true_is_no_count_of_the_first_piece_or_beside_one(
    serve: Serve,
) -> None:
    """Of the first piece it is no count, and where the answer's own counts are whole
    numbers, a `true` for all its tokens or for those from the cache is passed over."""
    body = sse(
        delta(content="Paris") | {"usage": SAID_TRUE},
        STOP
        | {
            "usage": {
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": True,
                "prompt_tokens_details": {"cached_tokens": True},
            }
        },
        "data: [DONE]",
    )
    events = await collect(serve(body).stream(ask("hi")))

    finish = events[-1]
    assert isinstance(finish, Finish)
    assert finish.first_piece_tokens is None
    assert finish.usage is not None
    counts = (
        finish.usage.input_tokens,
        finish.usage.output_tokens,
        finish.usage.cached_input_tokens,
    )
    assert counts == (0, 0, 0)
    assert [type(count) for count in counts] == [int, int, int]


async def test_an_answer_whose_count_is_stated_as_true_has_no_usage(serve: Serve) -> None:
    """As a count that is a string has none: the caller counts the tokens itself."""
    body = sse(delta(content="Paris"), STOP | {"usage": SAID_TRUE}, "data: [DONE]")
    events = await collect(serve(body).stream(ask("hi")))

    finish = events[-1]
    assert isinstance(finish, Finish)
    assert finish.usage is None


async def test_keep_alive_comments_and_a_missing_done_marker_are_tolerated(serve: Serve) -> None:
    body = sse(": keep-alive", "event: message", delta(content="ok"), STOP)
    events = await collect(serve(body).stream(ask("hi")))

    assert events == [TextDelta("ok"), Finish(FinishReason.STOP, None)]


@pytest.mark.parametrize(
    ("reported", "reason"),
    [
        ("content_filter", FinishReason.CONTENT_FILTER),
        ("length", FinishReason.LENGTH),
        ("eos", FinishReason.STOP),  # a server's own word for a normal end
    ],
)
async def test_finish_reasons_are_translated(
    serve: Serve, reported: str, reason: FinishReason
) -> None:
    last = {"choices": [{"index": 0, "delta": {}, "finish_reason": reported}]}
    events = await collect(serve(sse(delta(content="ok"), last)).stream(ask("hi")))

    assert events[-1] == Finish(reason, None)


async def test_a_tool_call_finishing_with_stop_is_still_a_tool_call(serve: Serve) -> None:
    """Some servers repeat the name in every fragment, send no id, and finish with "stop"."""
    parts = [
        delta(tool_calls=[{"index": 0, "function": {"name": "get_time", "arguments": '{"tz":'}}]),
        delta(tool_calls=[{"index": 0, "function": {"name": "get_time", "arguments": ' "UTC"}'}}]),
        STOP,
    ]
    events = await collect(serve(sse(*parts)).stream(ask("hi")))

    assert events == [
        ToolCall("call_1", "get_time", {"tz": "UTC"}),
        Finish(FinishReason.TOOL_CALLS, None),
    ]


def whole_call(call_id: str, city: str) -> dict[str, Any]:
    """A whole call in one fragment without an `index`, as the Gemini API sends one."""
    return {
        "function": {"arguments": json.dumps({"city": city}), "name": "get_weather"},
        "id": call_id,
        "type": "function",
    }


async def test_calls_without_an_index_are_told_apart_by_their_ids(serve: Serve) -> None:
    """Two calls at once, in two events, neither with an `index`: joined, they were one
    call whose arguments couldn't be read."""
    parts = [
        delta(tool_calls=[whole_call("call_1512", "Paris")]),
        delta(tool_calls=[whole_call("call_1513", "Rome")]),
        STOP,
    ]
    events = await collect(serve(sse(*parts)).stream(ask("hi", tools=[WEATHER])))

    assert events == [
        ToolCall("call_1512", "get_weather", {"city": "Paris"}),
        ToolCall("call_1513", "get_weather", {"city": "Rome"}),
        Finish(FinishReason.TOOL_CALLS, None),
    ]


async def test_a_fragment_without_an_index_or_a_new_id_belongs_to_the_last_call(
    serve: Serve,
) -> None:
    parts = [
        delta(tool_calls=[{"id": "call_a", "function": {"name": "get_time", "arguments": "{"}}]),
        delta(tool_calls=[{"id": "call_a", "function": {"arguments": '"tz": '}}]),
        delta(tool_calls=[{"function": {"arguments": '"UTC"}'}}]),
        delta(tool_calls=[whole_call("call_b", "Rome")]),
        STOP,
    ]
    events = await collect(serve(sse(*parts)).stream(ask("hi", tools=[WEATHER])))

    assert events[:2] == [
        ToolCall("call_a", "get_time", {"tz": "UTC"}),
        ToolCall("call_b", "get_weather", {"city": "Rome"}),
    ]


def signed(signature: Any) -> dict[str, Any]:
    """What the Gemini API writes beside a call, on its fragment, for its signature."""
    return {"extra_content": {"google": {"thought_signature": signature}}}


async def test_a_calls_signature_is_read_from_its_fragment_and_only_the_first_call_has_one(
    serve: Serve,
) -> None:
    """As the Gemini API sends two calls at once: each whole, without an `index`, the
    first with its signature and the second without."""
    parts = [
        delta(tool_calls=[whole_call("call_1512", "Paris") | signed("Q2lj")]),
        delta(tool_calls=[whole_call("call_1513", "Rome")]),
        STOP,
    ]
    events = await collect(serve(sse(*parts)).stream(ask("hi", tools=[WEATHER])))

    assert events == [
        ToolCall("call_1512", "get_weather", {"city": "Paris"}, "Q2lj"),
        ToolCall("call_1513", "get_weather", {"city": "Rome"}),
        Finish(FinishReason.TOOL_CALLS, None),
    ]


@pytest.mark.parametrize("on", [0, 1, 2], ids=["the first fragment", "the second", "the last"])
async def test_a_call_in_fragments_keeps_the_signature_whichever_fragment_carried_it(
    serve: Serve, on: int
) -> None:
    """By its `index`, as OpenAI's format sends a call: the signature is the call's,
    wherever among its fragments it came."""
    fragments = [
        {"index": 0, "id": "call_a", "function": {"name": "get_time", "arguments": '{"tz":'}},
        {"index": 0, "function": {"arguments": ' "UT'}},
        {"index": 0, "function": {"arguments": 'C"}'}},
    ]
    fragments[on] |= signed("Q2lj")
    parts = [delta(tool_calls=[fragment]) for fragment in fragments]
    events = await collect(serve(sse(*parts, STOP)).stream(ask("hi", tools=[WEATHER])))

    assert events[0] == ToolCall("call_a", "get_time", {"tz": "UTC"}, "Q2lj")


async def test_of_two_signatures_on_a_calls_fragments_the_first_is_kept(serve: Serve) -> None:
    parts = [
        delta(tool_calls=[{"index": 0, "id": "c", "function": {"name": "f"}} | signed("Zmlyc3Q")]),
        delta(tool_calls=[{"index": 0, "function": {"arguments": "{}"}} | signed("c2Vjb25k")]),
        STOP,
    ]
    events = await collect(serve(sse(*parts)).stream(ask("hi", tools=[WEATHER])))

    assert events[0] == ToolCall("c", "f", {}, "Zmlyc3Q")


@pytest.mark.parametrize(
    "beside",
    [
        {"extra_content": "c2lnbmF0dXJl"},
        {"extra_content": 7},
        {"extra_content": ["c2lnbmF0dXJl"]},
        {"extra_content": None},
        {"extra_content": {"google": "c2lnbmF0dXJl"}},
        {"extra_content": {"google": 7}},
        {"extra_content": {"google": None}},
        {"extra_content": {"google": ["c2lnbmF0dXJl"]}},
        {"extra_content": {"thought_signature": "c2lnbmF0dXJl"}},
        signed(7),
        signed(""),
        signed(None),
        signed(True),
        signed({"value": "c2lnbmF0dXJl"}),
        signed(["c2lnbmF0dXJl"]),
        {"thought_signature": "c2lnbmF0dXJl"},
    ],
)
async def test_what_is_no_signature_beside_a_call_is_none_and_no_error(
    serve: Serve, beside: dict[str, Any]
) -> None:
    """A shape is read wherever it comes from: what isn't a string that says something,
    at the place the Gemini API puts one, is passed over, and the call is read as ever."""
    parts = [delta(tool_calls=[whole_call("call_1", "Paris") | beside]), STOP]
    events = await collect(serve(sse(*parts)).stream(ask("hi", tools=[WEATHER])))

    assert events == [
        ToolCall("call_1", "get_weather", {"city": "Paris"}),
        Finish(FinishReason.TOOL_CALLS, None),
    ]


async def test_a_signature_on_a_delta_that_is_no_calls_changes_no_event(serve: Serve) -> None:
    """The Gemini API gives an answer in words one too, on its last chunk: nothing asks
    for it back. Nor is one on the delta beside a call's fragment that call's."""
    words = [delta(content="Paris."), STOP]
    beside = [delta(content="Paris.", **signed("Q2lj")), SIGNED]
    call = [delta(tool_calls=[whole_call("call_1", "Paris")]), STOP]
    call_beside = [delta(tool_calls=[whole_call("call_1", "Paris")], **signed("Q2lj")), SIGNED]

    plain_words = await collect(serve(sse(*words)).stream(ask("hi")))
    signed_words = await collect(serve(sse(*beside)).stream(ask("hi")))
    plain_call = await collect(serve(sse(*call)).stream(ask("hi", tools=[WEATHER])))
    signed_call = await collect(serve(sse(*call_beside)).stream(ask("hi", tools=[WEATHER])))

    assert signed_words == plain_words == [TextDelta("Paris."), Finish(FinishReason.STOP, None)]
    assert signed_call == plain_call
    assert plain_call[0] == ToolCall("call_1", "get_weather", {"city": "Paris"})


def finished(reason: str) -> dict[str, Any]:
    return {"choices": [{"index": 0, "delta": {}, "finish_reason": reason}]}


async def test_a_call_without_an_index_after_the_calls_were_given_out_is_one_of_its_own(
    serve: Serve,
) -> None:
    """The calls collected are given out at a `finish_reason`. A fragment without an
    `index` that comes after it has no call collected last to belong to."""
    parts = [
        delta(tool_calls=[whole_call("call_a", "Paris")]),
        finished("stop"),
        delta(tool_calls=[whole_call("call_b", "Rome")]),
        finished("stop"),
    ]
    events = await collect(serve(sse(*parts)).stream(ask("hi", tools=[WEATHER])))

    assert events == [
        ToolCall("call_a", "get_weather", {"city": "Paris"}),
        ToolCall("call_b", "get_weather", {"city": "Rome"}),
        Finish(FinishReason.TOOL_CALLS, None),
    ]


async def test_a_nameless_fragment_after_the_calls_were_given_out_is_the_providers_error(
    serve: Serve,
) -> None:
    parts = [
        delta(tool_calls=[whole_call("call_a", "Paris")]),
        finished("stop"),
        delta(tool_calls=[{"function": {"arguments": "{}"}}]),
        finished("stop"),
    ]
    with pytest.raises(LLMError) as caught:
        await collect(serve(sse(*parts)).stream(ask("hi", tools=[WEATHER])))

    assert type(caught.value) is ProviderError
    assert "a tool call that can't be read" in str(caught.value)


@pytest.mark.parametrize(
    "body",
    [
        sse("data: <html>gateway timeout</html>"),
        sse("data: [1, 2, 3]"),
        sse("data: " + "[" * 200_000),  # too deep for the JSON reader: no `ValueError`
        sse(
            delta(tool_calls=[{"index": 0, "function": {"name": "f", "arguments": "[" * 200_000}}]),
            STOP,
        ),
        sse(delta(tool_calls=["nonsense"])),
        sse(
            delta(tool_calls=[{"index": 0, "function": {"name": "f", "arguments": '{"a": '}}]), STOP
        ),
        sse(delta(tool_calls=[{"index": 0, "function": {"arguments": "{}"}}]), STOP),
    ],
)
async def test_a_stream_that_is_not_the_protocol_is_a_provider_error(
    serve: Serve, body: bytes
) -> None:
    with pytest.raises(ProviderError):
        await collect(serve(body).stream(ask("hi")))


async def test_an_event_that_isnt_json_is_said_by_its_length_and_nothing_of_it(
    serve: Serve,
) -> None:
    """Its start may hold part of a thought's signature, as here, or of what the model
    wrote: neither is in the error's text, which a trace may show."""
    event = (
        '{"choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "extra_content":'
        ' {"google": {"thought_signature": "SIGNATURE-MARKER'
    )

    with pytest.raises(ProviderError) as caught:
        await collect(serve(sse(f"data: {event}")).stream(ask("hi")))

    assert str(caught.value) == f"Example sent an event that isn't JSON ({len(event)} characters)"
    assert "MARKER" not in str(caught.value)
    assert isinstance(caught.value.__cause__, ValueError)


async def test_an_error_sent_as_plain_lines_mid_answer_is_an_interruption_that_says_it(
    serve: Serve,
) -> None:
    """As the Gemini API sends one: a list of one error, pretty-printed over several
    lines that are no event, and then nothing, no finish and no `[DONE]`."""
    overloaded = "This model is currently experiencing high demand."
    lines = json.dumps([gemini_error(503, overloaded, "UNAVAILABLE")], indent=2).splitlines()
    body = sse(thought("<thought>Thinking.")) + "\n".join(lines).encode() + b"\n"
    received: list[StreamEvent] = []

    async def read() -> None:
        async for event in serve(body).stream(ask("hi", thinking=True)):
            received.append(event)  # noqa: PERF401 - the list must outlive the exception

    with pytest.raises(StreamInterruptedError) as caught:
        await read()

    assert len(lines) > 2
    assert received == [ReasoningDelta("Thinking.")]
    assert str(caught.value) == f"Example's answer ended before it finished: {overloaded}"


async def test_comments_and_event_lines_are_not_taken_for_part_of_an_error(serve: Serve) -> None:
    """Fields of the stream, a keep-alive comment and an `event:` line, between the
    pieces: they are no part of the error sent as plain lines after them."""
    overloaded = "This model is currently experiencing high demand."
    lines = json.dumps([gemini_error(503, overloaded, "UNAVAILABLE")], indent=2).splitlines()
    pieces = sse(thought("<thought>One."), ": keep-alive", "event: message", thought("Two."))
    body = pieces + "\n".join(lines).encode() + b"\n"

    with pytest.raises(StreamInterruptedError) as caught:
        await collect(serve(body).stream(ask("hi", thinking=True)))

    assert str(caught.value) == f"Example's answer ended before it finished: {overloaded}"


@pytest.mark.parametrize(
    "lines",
    [
        ["something: else", "[1, 2]"],
        ["[" * 200_000],  # too deep for the JSON reader: no `ValueError`
    ],
    ids=["no error", "nested too deep"],
)
async def test_lines_that_are_no_error_leave_an_interruption_unexplained(
    serve: Serve, lines: list[str]
) -> None:
    body = sse(delta(content="Hel"), *lines)
    with pytest.raises(StreamInterruptedError) as caught:
        await collect(serve(body).stream(ask("hi")))

    assert str(caught.value) == "Example's answer ended before it finished"


async def test_no_more_lines_that_are_no_event_are_kept_than_the_bound(serve: Serve) -> None:
    """A server that sends nonsense can't make the client hold all of it."""
    parser = _Parser("Example")
    for number in range(10_000):
        parser.feed(f"nonsense {number}")

    with pytest.raises(StreamInterruptedError):
        parser.finish()
    assert len(parser._stray) == _STRAY_LINES

    body = sse(delta(content="Hel"), *(f"nonsense {number}" for number in range(10_000)))
    with pytest.raises(StreamInterruptedError):
        await collect(serve(body).stream(ask("hi")))


async def test_an_error_event_mid_answer_is_an_interruption(serve: Serve) -> None:
    body = sse(delta(content="Hel"), {"error": {"message": "upstream reset", "code": None}})
    with pytest.raises(StreamInterruptedError, match=r"Example reported an error.*upstream reset"):
        await collect(serve(body).stream(ask("hi")))


GENERATED = '{"name": "get_weather", "arguments": {"city": "GENERATEDMARK"}}'
"""What a refusal for the use of tools quotes of the model's own writing, as Groq's
`failed_generation`: never in an error's text."""
TOOLS_MISUSED = [
    "Tool choice is required, but model did not call a tool",
    "Tool choice is none, but model called a tool",
    "Tool call validation failed: tool call validation failed: parameters for tool set_colour"
    " did not match schema: errors: [`/colour`: value must be 'red']",
]
"""The three messages Groq's layer was seen to refuse an answer with, under one code."""


def refused_for_its_tools(message: Any, **more: Any) -> dict[str, Any]:
    """The error of an event that refuses an answer for its use of tools, as Groq's layer
    sends one."""
    error = {
        "message": message,
        "type": "invalid_request_error",
        "code": "tool_use_failed",
        "failed_generation": GENERATED,
        "status_code": 400,
    }
    return {"error": error | more}


def as_groq_sends(error: dict[str, Any]) -> bytes:
    """An error event as Groq's layer ends a stream with one: an `event:` line, then its
    data, and nothing after it."""
    return f"event: error\ndata: {json.dumps(error)}\n\n".encode()


@pytest.mark.parametrize(
    "message",
    TOOLS_MISUSED,
    ids=["no call where one was required", "a call where none was offered", "off its schema"],
)
async def test_an_answer_refused_for_its_use_of_tools_is_a_kind_of_its_own_after_its_events(
    serve: Serve, message: str
) -> None:
    """In a stream that answered 200: the role, a thought and words, then the refusal
    as an error event, and the end, with no finish, no usage and no `[DONE]`. Every event
    before it is yielded, in order; then the error, which says the server's message."""
    pieces = [delta(role="assistant", content=""), delta(reasoning="Need one word.")]
    pieces += [delta(content="Hi"), delta(content="!")]
    body = sse(*pieces) + as_groq_sends(refused_for_its_tools(message))
    received: list[StreamEvent] = []

    async def read() -> None:
        request = ask("hi", tools=[WEATHER], must_call=MustCall())
        async for event in serve(body).stream(request):
            received.append(event)  # noqa: PERF401 - the list must outlive the exception

    with pytest.raises(ToolUseFailedError) as caught:
        await read()

    assert received == [ReasoningDelta("Need one word."), TextDelta("Hi"), TextDelta("!")]
    assert type(caught.value) is ToolUseFailedError
    assert (
        str(caught.value) == f"Example refused the model's answer for its use of tools: {message}"
    )


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (refused_for_its_tools(TOOLS_MISUSED[1]), f": {TOOLS_MISUSED[1]}"),
        (refused_for_its_tools(None), ""),
        (refused_for_its_tools({"text": GENERATED}), ""),
        (refused_for_its_tools(""), ""),
    ],
    ids=["a message", "none", "one that is no string", "an empty one"],
)
async def test_an_answer_refused_for_its_tools_says_the_servers_message_and_nothing_it_quotes(
    serve: Serve, error: dict[str, Any], said: str
) -> None:
    """What the model wrote, which the refusal quotes, is never in the error's text: nor
    is the rest of the event when it has no message to say."""
    body = sse(delta(reasoning="Rome, then.")) + as_groq_sends(error)

    with pytest.raises(ToolUseFailedError) as caught:
        await collect(serve(body).stream(ask("hi", tools=[WEATHER])))

    assert str(caught.value) == f"Example refused the model's answer for its use of tools{said}"
    assert "GENERATEDMARK" not in str(caught.value)


@pytest.mark.parametrize(
    ("error", "message"),
    [
        ({"message": "upstream reset", "code": "server_error"}, "upstream reset"),
        ({"message": "upstream reset"}, "upstream reset"),
        ({"message": "upstream reset", "code": 400}, "upstream reset"),
        ({"message": "upstream reset", "code": None}, "upstream reset"),
        ({"message": "upstream reset", "code": ["tool_use_failed"]}, "upstream reset"),
        # A code that is a number, its name in `status`, as the Gemini API gives one.
        ({"message": "upstream reset", "code": 400, "status": "tool_use_failed"}, "upstream reset"),
        ("tool_use_failed", "tool_use_failed"),
        ({"message": "tool_use_failed", "code": "server_error"}, "tool_use_failed"),
        (
            {"message": TOOLS_MISUSED[0], "type": "tool_use_failed", "code": "invalid_request"},
            TOOLS_MISUSED[0],
        ),
        ({"message": TOOLS_MISUSED[0], "status_code": 400}, TOOLS_MISUSED[0]),
    ],
    ids=[
        "another code",
        "no code",
        "a number",
        "null",
        "a list",
        "its name in status",
        "an error that is a string",
        "the code in its message",
        "the code as its type",
        "a refusal's message, without its code",
    ],
)
async def test_an_error_event_is_an_answer_refused_for_its_tools_by_its_code_alone(
    serve: Serve, error: Any, message: str
) -> None:
    """Any other is an interruption, in the same words as ever: never by the message,
    the `type`, the `status` or the `status_code`."""
    body = sse(delta(content="Hel")) + as_groq_sends({"error": error})

    with pytest.raises(StreamInterruptedError) as caught:
        await collect(serve(body).stream(ask("hi")))

    assert type(caught.value) is StreamInterruptedError
    assert str(caught.value) == f"Example reported an error mid-answer: {message}"


async def test_a_refusal_for_its_tools_sent_as_plain_lines_is_an_interruption_as_any(
    serve: Serve,
) -> None:
    """Only an event is read by its code. The same error as plain lines that are no
    event, the way the Gemini API ends a stream it breaks off, is an answer that ended
    before it finished, in the words of one: no server was seen to send this error so."""
    lines = json.dumps(refused_for_its_tools(TOOLS_MISUSED[0]), indent=2).splitlines()
    body = sse(delta(reasoning="Hm.")) + "\n".join(lines).encode() + b"\n"

    with pytest.raises(StreamInterruptedError) as caught:
        await collect(serve(body).stream(ask("hi", tools=[WEATHER], must_call=MustCall())))

    assert len(lines) > 2
    assert type(caught.value) is StreamInterruptedError
    assert str(caught.value) == f"Example's answer ended before it finished: {TOOLS_MISUSED[0]}"


async def test_an_event_that_refuses_for_its_tools_and_holds_a_piece_too_is_the_refusal(
    serve: Serve,
) -> None:
    """An error event's own choices are passed over, as any error event's are: the
    pieces before it were handed on, and nothing of the event itself is."""
    both = delta(content="lo") | refused_for_its_tools(TOOLS_MISUSED[0])
    body = sse(delta(content="Hel"), both)
    received: list[StreamEvent] = []

    async def read() -> None:
        async for event in serve(body).stream(ask("hi", tools=[WEATHER])):
            received.append(event)  # noqa: PERF401 - the list must outlive the exception

    with pytest.raises(ToolUseFailedError):
        await read()

    assert received == [TextDelta("Hel")]


@pytest.mark.parametrize(
    ("status", "body", "headers", "error"),
    [
        (429, '{"error":{"message":"slow down"}}', {}, RateLimitedError),
        (429, '{"error":{"message":"slow down"}}', {"retry-after": "tomorrow"}, RateLimitedError),
        (403, '{"error":{"message":"forbidden"}}', {}, ProviderError),
        (404, "<html>Not Found</html>", {}, ProviderError),  # a wrong base URL, not a model
        (400, '{"error":"maximum context length is 8192 tokens"}', {}, ContextOverflowError),
        (422, "", {}, RequestRejectedError),
        (529, '{"error":{"message":"overloaded"}}', {}, ProviderUnavailableError),
        # More than the provider takes from this account in one request, which no wait
        # changes, whatever its `Retry-After` says: as Groq answers it.
        (413, json.dumps(TOO_LARGE), {"retry-after": "14"}, ContextOverflowError),
        # A key the Gemini API doesn't know is refused with 400, from the chat as a list
        # and from the list of models as an object.
        (400, json.dumps([gemini_error(400, KEY_REFUSED, "INVALID_ARGUMENT")]), {}, ProviderError),
        (400, json.dumps(gemini_error(400, KEY_REFUSED, "INVALID_ARGUMENT")), {}, ProviderError),
        (
            400,
            json.dumps([gemini_error(400, INVALID, "INVALID_ARGUMENT")]),
            {},
            RequestRejectedError,
        ),
        # An answer refused for its use of tools, as Groq refuses one asked whole: at the
        # door, before anything, a request refused as any other.
        (400, json.dumps(refused_for_its_tools(TOOLS_MISUSED[0])), {}, RequestRejectedError),
        # Too deep for the JSON reader, which raises no `ValueError` then: as one that
        # isn't JSON, a server's failure.
        (500, "[" * 200_000, {}, ProviderError),
    ],
)
async def test_other_error_shapes_are_understood(
    serve: Serve, status: int, body: str, headers: dict[str, str], error: type[Exception]
) -> None:
    adapter = serve(
        lambda _request: httpx2.Response(status, content=body.encode(), headers=headers)
    )
    with pytest.raises(error) as caught:
        await collect(adapter.stream(ask("hi")))

    assert type(caught.value) is error
    if isinstance(caught.value, RateLimitedError):
        assert caught.value.retry_after_s is None  # absent, or neither a number nor a date


@pytest.mark.parametrize(
    ("failure", "error"),
    [
        (httpx2.ConnectError, ConnectionFailedError),
        (httpx2.ConnectTimeout, ProviderUnavailableError),
        (httpx2.ReadError, ProviderUnavailableError),
        (httpx2.RemoteProtocolError, ProviderUnavailableError),
    ],
    ids=["refused", "never answered", "closed", "hung up on the request"],
)
@pytest.mark.parametrize("call", ["a chat", "a small call"])
async def test_a_server_that_cant_be_reached_is_unavailable(
    serve: Serve, failure: type[httpx2.TransportError], error: type[Exception], call: str
) -> None:
    """A connection that failed at once, with nothing sent, is a kind of its own, which
    is worth asking again at once. Any other failure of the connection before an answer
    is a plain one: its time is spent, or the request may have been read."""

    def fail(request: httpx2.Request) -> httpx2.Response:
        raise failure("the connection failed", request=request)

    adapter = serve(fail)

    async def called() -> object:
        if call == "a chat":
            return await collect(adapter.stream(ask("hi")))
        return await adapter.models()

    with pytest.raises(ProviderUnavailableError, match="can't reach Example") as caught:
        await called()

    assert type(caught.value) is error


async def test_an_error_in_a_list_of_one_says_its_own_message(serve: Serve) -> None:
    body = json.dumps([gemini_error(400, INVALID, "INVALID_ARGUMENT")])
    adapter = serve(lambda _request: httpx2.Response(400, content=body.encode()))

    with pytest.raises(RequestRejectedError) as caught:
        await collect(adapter.stream(ask("hi")))

    assert str(caught.value) == f"Example answered HTTP 400: {INVALID}"


@pytest.mark.parametrize(
    ("body", "parts"),
    [
        (json.dumps([gemini_error(404, "not found", "NOT_FOUND")]), ("not found", "NOT_FOUND")),
        (json.dumps(gemini_error(404, "not found", "NOT_FOUND")), ("not found", "NOT_FOUND")),
        ('{"error":{"message":"gone","code":"model_not_found"}}', ("gone", "model_not_found")),
        ('{"error":{"message":"gone","code":404}}', ("gone", None)),
        ("[]", ("[]", None)),
    ],
)
def test_a_code_that_is_a_number_is_named_by_its_status(
    body: str, parts: tuple[str, str | None]
) -> None:
    """No refusal is told apart by such a name yet: the code is read here alone."""
    assert _error_parts(body) == parts


def retry_info(delay: Any) -> list[dict[str, Any]]:
    """The Gemini API's refusal at a spent quota, which says how long to wait in its body."""
    error = gemini_error(429, "You exceeded your current quota.", "RESOURCE_EXHAUSTED")
    error["error"]["details"] = [
        {"@type": "type.googleapis.com/google.rpc.Help", "links": []},
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay},
    ]
    return [error]


@pytest.mark.parametrize(
    ("delay", "headers", "wait"),
    [
        ("83280s", {}, 83280.0),
        ("1.5s", {}, 1.5),
        ("83280s", {"retry-after": "2"}, 2.0),  # the header wins
        ("soon", {}, None),
        ("-1s", {}, None),
        ("1.5", {}, None),
        (1.5, {}, None),
        ("9" * 400 + "s", {}, None),  # no number of seconds
        # Not plain seconds, the whole of it.
        ("1.5sx", {}, None),
        ("5m", {}, None),
        ("s", {}, None),
        ("", {}, None),
        (17, {}, None),
    ],
)
async def test_a_spent_quota_says_how_long_to_wait_in_its_body(
    serve: Serve, delay: Any, headers: dict[str, str], wait: float | None
) -> None:
    body = json.dumps(retry_info(delay)).encode()
    adapter = serve(lambda _request: httpx2.Response(429, content=body, headers=headers))

    with pytest.raises(RateLimitedError) as caught:
        await collect(adapter.stream(ask("hi")))

    assert caught.value.retry_after_s == wait
    assert "You exceeded your current quota." in str(caught.value)


DATED = "Mon, 30 Nov 2026 12:00:00 GMT"
"""When a refusal below was sent, by its server's own clock: its `Date` header."""


@pytest.mark.parametrize(
    ("retry_after", "date", "wait"),
    [
        # A date, read against the response's own `Date`: the seconds from one to the other.
        ("Mon, 30 Nov 2026 12:00:49 GMT", DATED, 49.0),
        ("Mon, 30 Nov 2026 13:00:00 GMT", DATED, 3600.0),
        # In a zone of its own, and in none, which is UTC, on either side.
        ("Mon, 30 Nov 2026 15:00:49 +0300", DATED, 49.0),
        ("Mon, 30 Nov 2026 12:00:49", DATED, 49.0),
        ("Mon, 30 Nov 2026 12:00:49 GMT", "Mon, 30 Nov 2026 12:00:00", 49.0),
        # At its `Date`, and before it: no wait.
        (DATED, DATED, 0.0),
        ("Mon, 30 Nov 2026 11:59:00 GMT", DATED, 0.0),
        # No `Date` to read it against, or one that can't be read: no wait named.
        ("Mon, 30 Nov 2026 12:00:49 GMT", None, None),
        ("Mon, 30 Nov 2026 12:00:49 GMT", "a moment ago", None),
        # Neither a number nor a date.
        ("tomorrow", DATED, None),
        ("Mon, 32 Nov 2026 12:00:49 GMT", DATED, None),
        # The seconds form, as it was, with a `Date` beside it or none.
        ("49", DATED, 49.0),
        ("49", None, 49.0),
        ("1.5", "a moment ago", 1.5),
        ("-1", DATED, None),
    ],
)
async def test_a_retry_after_given_as_a_date_is_read_against_the_responses_own_date(
    serve: Serve, retry_after: str, date: str | None, wait: float | None
) -> None:
    """Never against a clock of the client's: two moments are compared by the clock that
    dated them. The body says a wait of its own too, which is read only when there is no
    `Retry-After` at all: one that names no wait names none."""
    headers = {"retry-after": retry_after} | ({} if date is None else {"date": date})
    body = json.dumps(retry_info("83280s")).encode()
    adapter = serve(lambda _request: httpx2.Response(429, content=body, headers=headers))

    with pytest.raises(RateLimitedError) as caught:
        await collect(adapter.stream(ask("hi")))

    assert caught.value.retry_after_s == wait


async def test_a_model_listed_by_a_path_is_listed_by_its_name_too(serve: Serve) -> None:
    """The Gemini API lists `models/gemini-3.6-flash`, and its chat takes
    `gemini-3.6-flash`. Another server may take `models/qwen` as it is written, as vLLM
    started with a path does. An id is never there twice."""
    listed = {
        "object": "list",
        "data": [
            {"id": "models/gemini-3.6-flash", "object": "model", "owned_by": "google"},
            {"id": "fake-chat", "object": "model"},
            {"id": "models/qwen"},
            {"id": "qwen"},
        ],
    }
    adapter = serve(lambda _request: httpx2.Response(200, json=listed))

    assert await adapter.models() == [
        "models/gemini-3.6-flash",
        "gemini-3.6-flash",
        "fake-chat",
        "models/qwen",
        "qwen",
    ]


async def test_a_list_of_models_nested_too_deep_is_the_providers_error(serve: Serve) -> None:
    """The JSON reader raises no `ValueError` for it: as a list that isn't JSON."""
    adapter = serve(lambda _request: httpx2.Response(200, content=b"[" * 200_000))

    with pytest.raises(ProviderError, match="isn't JSON"):
        await adapter.models()


PATIENCE_S = 5.0
"""How long a test of the time a whole answer is given waits for the client to end the
answer. Its own times are tenths of a second: this keeps a client that reads such an
answer for ever from hanging the run."""


class Repeating(httpx2.AsyncByteStream):
    """A response body that never ends: the same bytes, again and again, every `every_s`
    seconds, as a server that keeps sending does."""

    def __init__(self, part: bytes, *, every_s: float) -> None:
        self._part = part
        self._every_s = every_s
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        while True:
            yield self._part
            await asyncio.sleep(self._every_s)

    async def aclose(self) -> None:
        self.closed = True


@pytest.mark.parametrize(
    ("part", "words"),
    [
        (sse(delta(content="again ")), True),
        (sse(": keep-alive"), False),
        (sse(delta(content="")), False),
    ],
    ids=["words", "comments", "pieces with no text"],
)
async def test_an_answer_that_goes_on_past_its_time_is_cut_there(
    serve: Serve, part: bytes, words: bool
) -> None:
    """A line a hundred times a second, far more often than the gap a server may leave,
    and never an end: once the answer's time is over, and not before, the answer is
    cut, and its connection closed. Lines with no word in them hand nothing on."""
    body = Repeating(part, every_s=0.01)
    timeouts = Timeouts(idle_s=0.1, answer_s=0.3)
    adapter = serve(lambda _request: httpx2.Response(200, stream=body), timeouts=timeouts)
    received: list[StreamEvent] = []
    loop = asyncio.get_running_loop()
    began = loop.time()

    async def read() -> None:
        async with asyncio.timeout(PATIENCE_S), aclosing(adapter.stream(ask("hi"))) as events:
            async for event in events:
                received.append(event)  # noqa: PERF401 - the list must outlive the exception

    with pytest.raises(TookTooLongError, match=r"Example was still answering after 0\.3 s"):
        await read()

    assert 0.3 <= loop.time() - began < 1.0
    assert body.closed
    if words:
        assert received
        assert set(received) == {TextDelta("again ")}
    else:
        assert received == []
    assert adapter.timeouts == timeouts


# --- Embedding texts, answers written here --------------------------------------------

SECRET = "MARKER 0.4242"
"""A text sent, which no error's text may quote."""


def embeddings(*entries: dict[str, Any] | str, **more: Any) -> bytes:
    """An answer of `/embeddings`: `entries` as its `data`, each written as JSON, or as it
    is when it is text, and `more` beside it."""
    data = ", ".join(each if isinstance(each, str) else json.dumps(each) for each in entries)
    written = ", ".join(f'"{name}": {json.dumps(value)}' for name, value in more.items())
    return f'{{"object": "list", "data": [{data}]{", " if written else ""}{written}}}'.encode()


def at(index: Any, embedding: Any) -> dict[str, Any]:
    return {"object": "embedding", "index": index, "embedding": embedding}


async def test_texts_are_sent_whole_as_numbers_asked_for_and_nothing_else(serve: Serve) -> None:
    """Nothing of what the model is told about reasoning or signatures goes with them."""
    sent: list[tuple[str, dict[str, Any]]] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append((str(request.url), json.loads(request.content)))
        return httpx2.Response(200, content=embeddings(at(0, [0.6, 0.8]), at(1, [0.8, 0.6])))

    adapter = serve(
        answer,
        thinking_off={"reasoning_effort": "low"},
        thinking_on={"reasoning_effort": "high"},
        thought_signatures=True,
    )
    await adapter.embed("some-model", TEXTS)

    assert sent == [
        (
            "http://provider.test/v1/embeddings",
            {"model": "some-model", "input": TEXTS, "encoding_format": "float"},
        )
    ]


async def test_vectors_answered_in_any_order_come_in_the_texts_order(serve: Serve) -> None:
    body = embeddings(at(2, [0.0, 1.0]), at(0, [1.0, 0.0]), at(1, [0.6, 0.8]))
    embedded = await serve(body).embed("some-model", ["one", "two", "three"])

    assert embedded.vectors == [[1.0, 0.0], [0.6, 0.8], [0.0, 1.0]]


@pytest.mark.parametrize(
    ("usage", "tokens"),
    [({"prompt_tokens": 7, "total_tokens": 7}, 7), ({"prompt_tokens": 0}, 0)]
    + [({"prompt_tokens": wrong}, None) for wrong in (True, -1, 2.5, "7", None)]
    + [({}, None), ("seven", None)],
)
async def test_what_the_server_counted_is_said_when_it_is_a_count(
    serve: Serve, usage: Any, tokens: int | None
) -> None:
    embedded = await serve(embeddings(at(0, [0.6, 0.8]), usage=usage)).embed("m", ["one"])

    assert embedded.input_tokens == tokens


async def test_an_answer_that_counts_nothing_says_none(serve: Serve) -> None:
    embedded = await serve(embeddings(at(0, [0.6, 0.8]))).embed("m", ["one"])

    assert embedded.input_tokens is None


WRONG_EMBEDDINGS = {
    "data that is no list": (
        b'{"object": "list", "data": {"0": [0.4242]}}',
        "Example sent no list of embeddings",
    ),
    "no data": (b'{"object": "list"}', "Example sent no list of embeddings"),
    "a vector missing": (embeddings(at(0, [0.4242])), "Example sent 1 embeddings for 2 texts"),
    "a vector too many": (
        embeddings(at(0, [0.4242]), at(1, [0.4242]), at(2, [0.4242])),
        "Example sent 3 embeddings for 2 texts",
    ),
    "a place twice": (
        embeddings(at(1, [0.4242]), at(1, [0.4242])),
        "Example sent two embeddings for the place 1",
    ),
    "a place past the last text": (
        embeddings(at(0, [0.4242]), at(2, [0.4242])),
        "Example sent an embedding with no place from 0 to 1",
    ),
    "a place below the first": (
        embeddings(at(0, [0.4242]), at(-1, [0.4242])),
        "with no place from 0 to 1",
    ),
    "no place": (
        embeddings(at(0, [0.4242]), {"embedding": [0.4242]}),
        "with no place from 0 to 1",
    ),
    "a place that is a yes": (
        embeddings(at(0, [0.4242]), at(True, [0.4242])),
        "with no place from 0 to 1",
    ),
    "a place in quotes": (
        embeddings(at(0, [0.4242]), at("1", [0.4242])),
        "with no place from 0 to 1",
    ),
    "an entry that is no object": (
        embeddings(at(0, [0.4242]), "[0.4242]"),
        "with no place from 0 to 1",
    ),
    "a vector that is null": (
        embeddings(at(0, [0.4242]), at(1, None)),
        "Example sent vector 1 as no list of numbers",
    ),
    "a vector that is a string": (
        embeddings(at(0, [0.4242]), at(1, "AAAAPw==")),
        "Example sent vector 1 as no list of numbers",
    ),
    "a vector with no number": (
        embeddings(at(0, []), at(1, [0.4242])),
        "Example sent vector 0 as no list of numbers",
    ),
    "a string among the numbers": (
        embeddings(at(0, [0.4242, "0.5"]), at(1, [0.4242, 0.5])),
        "Example sent vector 0 with 1 of its 2 values no finite number",
    ),
    "NaN written bare": (
        embeddings(at(0, [0.4242, 0.5]), '{"index": 1, "embedding": [NaN, 0.4242]}'),
        "Example sent vector 1 with 1 of its 2 values no finite number",
    ),
    "vectors of two lengths": (
        embeddings(at(0, [0.4242, 0.5]), at(1, [0.4242])),
        "Example sent vector 1 of 1 numbers, and vector 0 of 2",
    ),
}


@pytest.mark.parametrize("wrong", WRONG_EMBEDDINGS)
async def test_an_answer_that_isnt_one_vector_of_numbers_for_each_text_is_the_providers_error(
    serve: Serve, wrong: str
) -> None:
    """Said by counts and places: never a text sent, nor a number of a vector."""
    body, said = WRONG_EMBEDDINGS[wrong]
    with pytest.raises(ProviderError) as caught:
        await serve(body).embed("some-model", [SECRET, "MARKER two"])

    assert type(caught.value) is ProviderError
    assert said in str(caught.value)
    assert "MARKER" not in str(caught.value)
    assert "4242" not in str(caught.value)


@pytest.mark.parametrize(
    ("texts", "error", "said"),
    [
        ([SECRET, " \t\n"], ValueError, "text 1 is empty, or white space alone: nothing to embed"),
        ("Velora Cycles", TypeError, "the texts are one str, which would be embedded letter by"),
        ([SECRET, None], TypeError, "text 1 is no str"),
    ],
    ids=["white space alone", "one str", "something else among them"],
)
async def test_texts_that_cant_be_embedded_are_refused_before_anything_is_sent(
    serve: Serve, texts: Any, error: type[Exception], said: str
) -> None:
    def fail(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError(f"the adapter asked {request.url.path}")

    with pytest.raises(error) as caught:
        await serve(fail).embed("some-model", texts)

    assert str(caught.value).startswith(said)
    assert "MARKER" not in str(caught.value)


async def test_no_texts_send_nothing_and_get_nothing(serve: Serve) -> None:
    def fail(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError(f"the adapter asked {request.url.path}")

    assert await serve(fail).embed("some-model", []) == Embedded([], 0)


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (
            400,
            {
                "error": {
                    "message": "This model's maximum context length is 8192 tokens.",
                    "code": "context_length_exceeded",
                }
            },
            ContextOverflowError,
        ),
        (
            404,
            {"error": {"message": "model not found", "code": "model_not_found"}},
            ModelNotFoundError,
        ),
        (503, {"error": {"message": "overloaded"}}, ProviderUnavailableError),
        (401, {"error": {"message": "invalid key"}}, ProviderError),
        (400, {"error": {"message": "invalid input"}}, RequestRejectedError),
    ],
)
async def test_a_refusal_is_read_as_a_chats(
    serve: Serve, status: int, body: dict[str, Any], error: type[LLMError]
) -> None:
    adapter = serve(lambda _request: httpx2.Response(status, json=body))
    with pytest.raises(error) as caught:
        await adapter.embed("some-model", [SECRET])

    assert type(caught.value) is error
    assert "MARKER" not in str(caught.value)


async def test_a_refusal_for_now_says_how_long_to_wait(serve: Serve) -> None:
    refused = httpx2.Response(429, headers={"retry-after": "12"}, json={"error": {"message": "x"}})
    with pytest.raises(RateLimitedError) as caught:
        await serve(lambda _request: refused).embed("some-model", ["one"])

    assert caught.value.retry_after_s == 12.0


async def test_texts_are_waited_for_longer_than_a_small_call() -> None:
    """Many texts take seconds, where the catalog gives a small call 3. Here the server
    takes longer than the small calls' time, and less than the texts' own. A real
    connection: only the HTTP client's own transport keeps its read timeout."""

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).lower()
        await reader.readexactly(int(head.split(b"content-length: ")[1].split(b"\r\n")[0]))
        await asyncio.sleep(0.3)  # embedding
        body = embeddings(at(0, [0.6, 0.8]), usage={"prompt_tokens": 3, "total_tokens": 3})
        writer.write(
            b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\n"
            b"content-length: %d\r\n\r\n%b" % (len(body), body)
        )
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(answer, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    patience = Timeouts(request_s=0.05, first_event_s=1.0)
    async with (
        asyncio.timeout(5),
        server,
        httpx2.AsyncClient(base_url=f"http://127.0.0.1:{port}/v1") as client,
    ):
        embedded = await OpenAICompatible(client, timeouts=patience).embed("m", ["one"])

    assert embedded == Embedded([[0.6, 0.8]], 3)


@pytest.mark.parametrize(
    "timeouts",
    [Timeouts(request_s=0.05, first_event_s=0.2), Timeouts(first_event_s=5.0, answer_s=0.2)],
    ids=["the time to begin is the shorter", "the time for an answer is the shorter"],
)
async def test_texts_are_given_as_long_as_a_load_ahead_and_no_longer(timeouts: Timeouts) -> None:
    """The shorter of the time to begin an answer and the time for a whole one, from the
    moment they are sent: a server still silent then is away, and the test bounds when
    it is said, which is never the other time, three seconds and more here."""

    async def silent(_request: httpx2.Request) -> httpx2.Response:
        await asyncio.Event().wait()  # nothing sets it: only a cancellation ends this
        return httpx2.Response(500)

    loop = asyncio.get_running_loop()
    async with httpx2.AsyncClient(
        base_url="http://provider.test/v1", transport=httpx2.MockTransport(silent)
    ) as client:
        adapter = OpenAICompatible(client, provider="Example", timeouts=timeouts)
        began = loop.time()
        with pytest.raises(
            ProviderUnavailableError, match=r"Example didn't answer /embeddings within 0\.2 s"
        ) as caught:
            async with asyncio.timeout(PATIENCE_S):
                await adapter.embed("some-model", [SECRET])

    assert type(caught.value) is ProviderUnavailableError
    assert 0.2 <= loop.time() - began < 1.0
    assert "MARKER" not in str(caught.value)


async def test_closing_the_stream_closes_the_connection(serve: Serve) -> None:
    class Endless(httpx2.AsyncByteStream):
        closed = False

        async def __aiter__(self) -> AsyncIterator[bytes]:
            while True:
                yield sse(delta(content="again "))

        async def aclose(self) -> None:
            self.closed = True

    body = Endless()
    stream = serve(lambda _request: httpx2.Response(200, stream=body)).stream(ask("hi"))
    assert await anext(stream) == TextDelta("again ")
    await stream.aclose()

    assert body.closed
