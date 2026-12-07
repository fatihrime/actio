"""Recorded chat completions, messages and responses of the developer gateway's: what it
answers, kept as files, for OpenAI's own SDKs and Anthropic's to read (ADR 0036, ADR
0044, ADR 0045, ADR 0052).

Each scenario asks the gateway for a chat completion of a scripted model, a message or a
response, with known ids and a fixed clock, and compares what it answers, byte for byte,
with a file in `fixtures/gateway/`: the events of a stream, and for `whole.json` the body
of the same answer asked whole; and for each `.json` file whose name starts with `message`
the body of a message; and for each `.sse` file whose name starts with `message`, the
events of a message streamed, in Anthropic's form (`MESSAGE_STREAMS`); and for each file
whose name starts with `response`, a response of OpenAI's Responses API, whole or
streamed (`RESPONSE_STREAMS`). OpenAI's SDKs read the chat completions, each at a
transport that hands it a file's bytes: the Python one in `test_gateway_sdk.py`, and the
JavaScript one in `apps/web/tests/contract/gateway-stream.test.ts`; and the responses, the
Python one in `test_responses_sdk.py`, and the JavaScript one in
`apps/web/tests/contract/responses.test.ts`. Anthropic's read the messages the same way,
whole and streamed: the Python one in `test_messages_sdk.py`, and the JavaScript one in
`apps/web/tests/contract/messages.test.ts`. So the gateway and what they read can't drift
apart silently:

- change what the gateway answers, and the comparison here fails;
- record the files again, and an SDK's test fails if it reads them otherwise.

To record them again, after a change to what the gateway answers that is meant:

    ACTIO_RECORD_GATEWAY=1 uv run pytest apps/api/tests/test_gateway_fixtures.py
    uv run pytest apps/api/tests/test_gateway_sdk.py apps/api/tests/test_messages_sdk.py \
        apps/api/tests/test_responses_sdk.py
    pnpm --dir apps/web run test tests/contract/gateway-stream.test.ts \
        tests/contract/messages.test.ts tests/contract/responses.test.ts

and review the difference in the files.
"""

import asyncio
import json
import os
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from actio.catalog import Catalog
from actio.core.settings import Settings
from actio.identity import accounts
from actio_llm import (
    Finish,
    FinishReason,
    ProviderUnavailableError,
    ReasoningDelta,
    StreamInterruptedError,
    TextDelta,
    ToolCall,
    Usage,
)

pytestmark = pytest.mark.anyio

FIXTURES = Path(__file__).parent / "fixtures" / "gateway"
RECORD = os.environ.get("ACTIO_RECORD_GATEWAY") == "1"
PATIENCE_S = 5.0
COMPLETIONS = "/v1/chat/completions"
MESSAGES = "/v1/messages"
RESPONSES = "/v1/responses"
DONE = Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=5))
DEV = {"dev": {"title": "Developer", "api_keys": 2}}
"""A plan beside the tests' two, `guest` and `member`, which allow no keys."""
ACCOUNT = {"email": "deniz@example.com", "password": "a long password"}
WORDS = (TextDelta("A chain, "), TextDelta("a crank "), TextDelta("and a saddle."), DONE)
"""An answer in three pieces, with its provider's count."""
TOOLS = [
    {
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
    },
    {"type": "function", "function": {"name": "get_time", "description": "The time now."}},
]
"""The program's tools, offered to the model."""
CALLED = (
    ReasoningDelta("The weather is a tool's to say."),
    TextDelta("Let me look. "),
    ToolCall("call_1", "get_weather", {"city": "Izmir"}),
    Finish(FinishReason.TOOL_CALLS, Usage(input_tokens=12, output_tokens=5)),
)
"""A thought, words, then one call of a tool."""
CALLED_TWICE = (
    ToolCall("call_1", "get_weather", {"city": "Izmir"}),
    ToolCall("call_2", "get_time", {}),
    Finish(FinishReason.TOOL_CALLS, Usage(input_tokens=12, output_tokens=5)),
)
"""Two calls, and no words."""
CALLED_SIGNED = (
    ToolCall("call_1", "get_weather", {"city": "Izmir"}, "made-up-signature"),
    Finish(FinishReason.TOOL_CALLS, Usage(input_tokens=12, output_tokens=5)),
)
"""One call, with the thought's signature its model's server gave with it, made up here:
the Gemini API's own are some hundreds of characters (ADR 0038)."""
ANTHROPICS_TOOLS = [
    {
        "name": "get_weather",
        "description": "The weather in a city, now.",
        "input_schema": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    },
    {"name": "get_time", "description": "The time now."},
]
"""The program's tools, as a message's request offers them (ADR 0046)."""
MESSAGE_CALLED = (
    TextDelta("Let me look. "),
    ToolCall("call_1", "get_weather", {"city": "Izmir"}),
    Finish(FinishReason.TOOL_CALLS, Usage(input_tokens=12, output_tokens=5)),
)
"""Words, then one call of a tool, and nothing else: the shape of the answer of
Anthropic's own API recorded in `anthropic/tool_call.sse`, which a message's stream is
held to."""
MESSAGE_CALLED_TWICE = (
    ReasoningDelta("The weather and the time are tools' to say."),
    ToolCall("call_1", "get_weather", {"city": "Izmir"}),
    ToolCall("call_2", "get_time", {}),
    Finish(FinishReason.TOOL_CALLS, Usage(input_tokens=12, output_tokens=5)),
)
"""A thought, then two calls, and no words."""
RESPONSES_TOOLS = [
    {
        "type": "function",
        "name": "get_weather",
        "description": "The weather in a city, now.",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
        "strict": False,
    },
    {"type": "function", "name": "get_time", "description": "The time now."},
]
"""The program's tools, as a response's request offers them, flat (ADR 0052)."""
THOUGHT = (ReasoningDelta("Two "), ReasoningDelta("and two."), TextDelta("Four."), DONE)
"""A thought in two pieces, then words."""
CUT_OFF = (
    TextDelta("One, two, "),
    TextDelta("three"),
    Finish(FinishReason.LENGTH, Usage(input_tokens=12, output_tokens=5)),
)
"""An answer cut at its longest."""

# The key's id comes from the test's `server_ids`, 01900000-0000-7000-8000-000000000001,
# and the request's after it, …002: every chunk's `id` says `chatcmpl-` and the second.


def as_recorded(name: str, produced: str) -> None:
    """Compare `produced` with the file `name`, or write the file when recording."""
    path = FIXTURES / name
    if RECORD:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(produced)
        return
    assert path.exists(), f"{path} is missing. Record it: see this file's first lines."
    assert produced == path.read_text(), (
        f"What the gateway answers no longer matches {path.name}. If the change is meant, "
        "record the files again: see this file's first lines."
    )


def body(text: str = "Name three bike parts.", **more: Any) -> Any:
    return {"model": "standard", "messages": [{"role": "user", "content": text}], **more}


async def keyed(program: httpx.AsyncClient, db: AsyncSession) -> dict[str, str]:
    """Sign up in `program`, put the account on `dev`, make a key there, and leave the
    program without its cookie: the headers that carry the key."""
    assert (await program.post("/api/account", json=ACCOUNT)).status_code == 201
    await accounts.put_on_plan(db, email=ACCOUNT["email"], plan="dev")
    await db.commit()
    made = await program.post("/api/keys", json={"name": "Script", "password": ACCOUNT["password"]})
    assert made.status_code == 201, made.text
    program.cookies.clear()
    return {"Authorization": f"Bearer {made.json()['key']}"}


async def asked(
    start_app: Any,
    settings: Settings,
    plans_with: Any,
    db: AsyncSession,
    catalog: Catalog,
    sent: Any,
    *,
    path: str = COMPLETIONS,
) -> httpx.Response:
    """What the gateway of an app that offers `catalog` answers `sent`, at `path`."""
    program: httpx.AsyncClient = await start_app(
        settings, catalog=catalog, plans=plans_with(plans=DEV, models=[m.name for m in catalog])
    )
    headers = await keyed(program, db)
    return await asyncio.wait_for(program.post(path, json=sent, headers=headers), PATIENCE_S)


@pytest.mark.parametrize(
    ("name", "script", "more"),
    [
        ("words.sse", WORDS, {}),
        ("usage.sse", WORDS, {"stream_options": {"include_usage": True}}),
        (
            "thought.sse",
            (ReasoningDelta("Two "), ReasoningDelta("and two."), TextDelta("Four."), DONE),
            {"reasoning_effort": "low"},
        ),
        (
            "cut_off.sse",
            (
                TextDelta("One, two, "),
                TextDelta("three"),
                Finish(FinishReason.LENGTH, Usage(input_tokens=12, output_tokens=5)),
            ),
            {},
        ),
        ("nothing.sse", (Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=0)),), {}),
        ("broke_off.sse", (TextDelta("Half an "), StreamInterruptedError("cut")), {}),
        ("called.sse", CALLED, {"tools": TOOLS, "reasoning_effort": "low"}),
        (
            "called_twice.sse",
            CALLED_TWICE,
            {"tools": TOOLS, "stream_options": {"include_usage": True}},
        ),
        ("called_signed.sse", CALLED_SIGNED, {"tools": TOOLS}),
    ],
)
async def test_a_stream_is_what_was_recorded(
    start_app: Any,
    settings: Settings,
    migrated: str,
    plans_with: Any,
    db: AsyncSession,
    lineup: Any,
    name: str,
    script: tuple[Any, ...],
    more: Any,
) -> None:
    """An answer in several pieces, with and without its usage; a thought in two pieces,
    then words; an answer cut at its longest; one of no words; one whose model's stream
    broke off after some words, which ends with the error, and no `[DONE]`; and, with
    the program's tools offered, a thought, words and a call, and two calls and no words,
    with the usage (ADR 0037), and one call with its thought's signature (ADR 0038)."""
    assert migrated
    lineup.add("standard", *script, thinking=True)

    response = await asked(
        start_app, settings, plans_with, db, lineup.catalog(), body(stream=True, **more)
    )

    assert response.status_code == 200, response.text
    as_recorded(name, response.text)


async def test_the_same_answer_asked_whole_is_what_was_recorded(
    start_app: Any,
    settings: Settings,
    migrated: str,
    plans_with: Any,
    db: AsyncSession,
    lineup: Any,
) -> None:
    """The body of the response, for an SDK to read as a whole chat completion beside the
    streams of the same answer."""
    assert migrated
    lineup.add("standard", *WORDS)

    response = await asked(start_app, settings, plans_with, db, lineup.catalog(), body())

    assert response.status_code == 200, response.text
    as_recorded("whole.json", json.dumps(response.json(), indent=2) + "\n")


async def test_the_answer_of_a_call_asked_whole_is_what_was_recorded(
    start_app: Any,
    settings: Settings,
    migrated: str,
    plans_with: Any,
    db: AsyncSession,
    lineup: Any,
) -> None:
    """The body of `called.sse`'s answer, asked whole: its message holds the call, for an
    SDK to read beside the stream, and to send back in the loop's next request."""
    assert migrated
    lineup.add("standard", *CALLED, thinking=True)

    response = await asked(
        start_app,
        settings,
        plans_with,
        db,
        lineup.catalog(),
        body(tools=TOOLS, reasoning_effort="low"),
    )

    assert response.status_code == 200, response.text
    as_recorded("called.json", json.dumps(response.json(), indent=2) + "\n")


async def test_the_answer_of_a_signed_call_asked_whole_is_what_was_recorded(
    start_app: Any,
    settings: Settings,
    migrated: str,
    plans_with: Any,
    db: AsyncSession,
    lineup: Any,
) -> None:
    """The body of `called_signed.sse`'s answer, asked whole: its call holds the
    signature beside its function, for an SDK to read, and to send back with the call."""
    assert migrated
    lineup.add("standard", *CALLED_SIGNED)

    response = await asked(start_app, settings, plans_with, db, lineup.catalog(), body(tools=TOOLS))

    assert response.status_code == 200, response.text
    as_recorded("called_signed.json", json.dumps(response.json(), indent=2) + "\n")


@pytest.mark.parametrize(
    ("name", "script", "more"),
    [
        ("message.json", WORDS, {}),
        (
            "message_thought.json",
            (ReasoningDelta("Two "), ReasoningDelta("and two."), TextDelta("Four."), DONE),
            {"thinking": {"type": "enabled", "budget_tokens": 1024}},
        ),
        ("message_called.json", MESSAGE_CALLED, {"tools": ANTHROPICS_TOOLS}),
        ("message_called_signed.json", CALLED_SIGNED, {"tools": ANTHROPICS_TOOLS}),
    ],
)
async def test_a_message_is_what_was_recorded(
    start_app: Any,
    settings: Settings,
    migrated: str,
    plans_with: Any,
    db: AsyncSession,
    lineup: Any,
    name: str,
    script: tuple[Any, ...],
    more: Any,
) -> None:
    """The body of a message, in Anthropic's form (ADR 0044): the same answer in three
    pieces as `whole.json`, one block of words; a thought in two pieces, then words, a
    block of each; and, with the program's tools offered, words and one call, and one
    call with its thought's signature (ADR 0046)."""
    assert migrated
    lineup.add("standard", *script, thinking=True)

    response = await asked(
        start_app,
        settings,
        plans_with,
        db,
        lineup.catalog(),
        body(max_tokens=1024, **more),
        path=MESSAGES,
    )

    assert response.status_code == 200, response.text
    as_recorded(name, json.dumps(response.json(), indent=2) + "\n")


async def test_a_stream_by_a_model_that_stood_in_is_what_was_recorded(
    start_app: Any,
    settings: Settings,
    migrated: str,
    plans_with: Any,
    db: AsyncSession,
    lineup: Any,
) -> None:
    """The model asked failed before its first word, and the one it names to stand in
    for it answered: every chunk names that one."""
    assert migrated
    lineup.add("standard", ProviderUnavailableError("busy"), then=["second"])
    lineup.add("second", TextDelta("From the model "), TextDelta("that stood in."), DONE)

    response = await asked(
        start_app, settings, plans_with, db, lineup.catalog(), body("Who answers?", stream=True)
    )

    assert response.status_code == 200, response.text
    as_recorded("stood_in.sse", response.text)


async def test_a_stream_a_shutdown_ended_is_what_was_recorded(
    open_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession, lineup: Any
) -> None:
    """The server was told to stop after some words, and the answer was halted at the
    end of its grace, none here: the stream ends with the error, and no `[DONE]`."""
    assert migrated
    never = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half an "), never, DONE)
    plans = plans_with(plans=DEV, models=lineup.names)
    async with (
        asyncio.timeout(PATIENCE_S),
        open_app(settings, catalog=lineup.catalog(), plans=plans) as program,
    ):
        headers = await keyed(program, db)
        asking = asyncio.create_task(
            program.post(COMPLETIONS, json=body(stream=True), headers=headers)
        )
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        # Leaving the block is the shutdown.
    response = await asyncio.wait_for(asking, PATIENCE_S)

    assert response.status_code == 200, response.text
    as_recorded("stopping.sse", response.text)


@pytest.mark.parametrize(
    ("name", "script", "more"),
    [
        ("message.sse", WORDS, {}),
        (
            "message_thought.sse",
            (ReasoningDelta("Two "), ReasoningDelta("and two."), TextDelta("Four."), DONE),
            {"thinking": {"type": "enabled", "budget_tokens": 1024}},
        ),
        (
            "message_cut_off.sse",
            (
                TextDelta("One, two, "),
                TextDelta("three"),
                Finish(FinishReason.LENGTH, Usage(input_tokens=12, output_tokens=5)),
            ),
            {},
        ),
        (
            "message_nothing.sse",
            (Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=0)),),
            {},
        ),
        ("message_broke_off.sse", (TextDelta("Half an "), StreamInterruptedError("cut")), {}),
        ("message_called.sse", MESSAGE_CALLED, {"tools": ANTHROPICS_TOOLS}),
        (
            "message_called_twice.sse",
            MESSAGE_CALLED_TWICE,
            {"tools": ANTHROPICS_TOOLS, "thinking": {"type": "enabled", "budget_tokens": 1024}},
        ),
        ("message_called_signed.sse", CALLED_SIGNED, {"tools": ANTHROPICS_TOOLS}),
    ],
)
async def test_a_message_stream_is_what_was_recorded(
    start_app: Any,
    settings: Settings,
    migrated: str,
    plans_with: Any,
    db: AsyncSession,
    lineup: Any,
    name: str,
    script: tuple[Any, ...],
    more: Any,
) -> None:
    """A message streamed, in Anthropic's form (ADR 0045): `message.json`'s answer, one
    block of words in three pieces; `message_thought.json`'s, a block of the thought in
    two pieces, then one of words; an answer cut at its longest; one of no piece, three
    events; one whose model's stream broke off after some words, which ends with the
    error, and no `message_delta` or `message_stop`; and, with the program's tools offered
    (ADR 0046), `message_called.json`'s answer, a block of words and one of the call;
    a thought, then two calls; and `message_called_signed.json`'s, one call with its
    thought's signature."""
    assert migrated
    lineup.add("standard", *script, thinking=True)

    response = await asked(
        start_app,
        settings,
        plans_with,
        db,
        lineup.catalog(),
        body(max_tokens=1024, stream=True, **more),
        path=MESSAGES,
    )

    assert response.status_code == 200, response.text
    as_recorded(name, response.text)


async def test_a_message_stream_by_a_model_that_stood_in_is_what_was_recorded(
    start_app: Any,
    settings: Settings,
    migrated: str,
    plans_with: Any,
    db: AsyncSession,
    lineup: Any,
) -> None:
    """As `stood_in.sse`'s answer: `message_start` names the model that answers."""
    assert migrated
    lineup.add("standard", ProviderUnavailableError("busy"), then=["second"])
    lineup.add("second", TextDelta("From the model "), TextDelta("that stood in."), DONE)

    response = await asked(
        start_app,
        settings,
        plans_with,
        db,
        lineup.catalog(),
        body("Who answers?", max_tokens=1024, stream=True),
        path=MESSAGES,
    )

    assert response.status_code == 200, response.text
    as_recorded("message_stood_in.sse", response.text)


async def test_a_message_stream_a_shutdown_ended_is_what_was_recorded(
    open_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession, lineup: Any
) -> None:
    """As `stopping.sse`'s: the stream ends with the error, and nothing after it."""
    assert migrated
    never = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half an "), never, DONE)
    plans = plans_with(plans=DEV, models=lineup.names)
    async with (
        asyncio.timeout(PATIENCE_S),
        open_app(settings, catalog=lineup.catalog(), plans=plans) as program,
    ):
        headers = await keyed(program, db)
        asking = asyncio.create_task(
            program.post(MESSAGES, json=body(max_tokens=1024, stream=True), headers=headers)
        )
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        # Leaving the block is the shutdown.
    response = await asyncio.wait_for(asking, PATIENCE_S)

    assert response.status_code == 200, response.text
    as_recorded("message_stopping.sse", response.text)


def asked_for(text: str = "Name three bike parts.", **more: Any) -> Any:
    """A request for a response to `text`, in the form of OpenAI's Responses API."""
    return {"model": "standard", "input": text, **more}


@pytest.mark.parametrize(
    ("name", "script", "more"),
    [
        ("response.json", WORDS, {}),
        ("response_thought.json", THOUGHT, {"reasoning": {"effort": "low"}}),
        ("response_cut_off.json", CUT_OFF, {}),
        (
            "response_called.json",
            CALLED,
            {"tools": RESPONSES_TOOLS, "reasoning": {"effort": "low"}},
        ),
        ("response_called_signed.json", CALLED_SIGNED, {"tools": RESPONSES_TOOLS}),
    ],
)
async def test_a_response_is_what_was_recorded(
    start_app: Any,
    settings: Settings,
    migrated: str,
    plans_with: Any,
    db: AsyncSession,
    lineup: Any,
    name: str,
    script: tuple[Any, ...],
    more: Any,
) -> None:
    """The body of a response, in the form of OpenAI's Responses API (ADR 0052): the same
    answer in three pieces as `whole.json`, one item of words; a thought in two pieces,
    then words, an item of each; an answer cut at its longest, `incomplete`; and, with the
    program's functions offered, `called.json`'s answer, a thought, words and a call, and
    one call with its thought's signature."""
    assert migrated
    lineup.add("standard", *script, thinking=True)

    response = await asked(
        start_app, settings, plans_with, db, lineup.catalog(), asked_for(**more), path=RESPONSES
    )

    assert response.status_code == 200, response.text
    as_recorded(name, json.dumps(response.json(), indent=2) + "\n")


@pytest.mark.parametrize(
    ("name", "script", "more"),
    [
        ("response.sse", WORDS, {}),
        ("response_thought.sse", THOUGHT, {"reasoning": {"effort": "low"}}),
        ("response_cut_off.sse", CUT_OFF, {}),
        (
            "response_nothing.sse",
            (Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=0)),),
            {},
        ),
        ("response_broke_off.sse", (TextDelta("Half an "), StreamInterruptedError("cut")), {}),
        ("response_called.sse", CALLED, {"tools": RESPONSES_TOOLS, "reasoning": {"effort": "low"}}),
        ("response_called_twice.sse", CALLED_TWICE, {"tools": RESPONSES_TOOLS}),
        ("response_called_signed.sse", CALLED_SIGNED, {"tools": RESPONSES_TOOLS}),
    ],
)
async def test_a_response_stream_is_what_was_recorded(
    start_app: Any,
    settings: Settings,
    migrated: str,
    plans_with: Any,
    db: AsyncSession,
    lineup: Any,
    name: str,
    script: tuple[Any, ...],
    more: Any,
) -> None:
    """A response streamed, in the events of OpenAI's Responses API (ADR 0052):
    `response.json`'s answer, one item of words in three pieces; `response_thought.json`'s,
    an item of the thought in two pieces, then one of words; an answer cut at its
    longest, which ends `response.incomplete`; one of no piece, three events; one whose
    model's stream broke off after some words, which ends with `response.failed`, and
    nothing after it; and, with the program's functions offered, `response_called.json`'s
    answer, a thought, words and a call; two calls and no words; and
    `response_called_signed.json`'s, one call with its thought's signature."""
    assert migrated
    lineup.add("standard", *script, thinking=True)

    response = await asked(
        start_app,
        settings,
        plans_with,
        db,
        lineup.catalog(),
        asked_for(stream=True, **more),
        path=RESPONSES,
    )

    assert response.status_code == 200, response.text
    as_recorded(name, response.text)


async def test_a_response_stream_by_a_model_that_stood_in_is_what_was_recorded(
    start_app: Any,
    settings: Settings,
    migrated: str,
    plans_with: Any,
    db: AsyncSession,
    lineup: Any,
) -> None:
    """As `stood_in.sse`'s answer: every response the stream says names the model that
    answers."""
    assert migrated
    lineup.add("standard", ProviderUnavailableError("busy"), then=["second"])
    lineup.add("second", TextDelta("From the model "), TextDelta("that stood in."), DONE)

    response = await asked(
        start_app,
        settings,
        plans_with,
        db,
        lineup.catalog(),
        asked_for("Who answers?", stream=True),
        path=RESPONSES,
    )

    assert response.status_code == 200, response.text
    as_recorded("response_stood_in.sse", response.text)


async def test_a_response_stream_a_shutdown_ended_is_what_was_recorded(
    open_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession, lineup: Any
) -> None:
    """As `stopping.sse`'s: the stream ends with `response.failed`, and nothing after
    it."""
    assert migrated
    never = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half an "), never, DONE)
    plans = plans_with(plans=DEV, models=lineup.names)
    async with (
        asyncio.timeout(PATIENCE_S),
        open_app(settings, catalog=lineup.catalog(), plans=plans) as program,
    ):
        headers = await keyed(program, db)
        asking = asyncio.create_task(
            program.post(RESPONSES, json=asked_for(stream=True), headers=headers)
        )
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        # Leaving the block is the shutdown.
    response = await asyncio.wait_for(asking, PATIENCE_S)

    assert response.status_code == 200, response.text
    as_recorded("response_stopping.sse", response.text)


MESSAGE_STREAMS = "message*.sse"
"""The recorded streams of messages, in Anthropic's form."""

RESPONSE_STREAMS = "response*.sse"
"""The recorded streams of responses, in the events of OpenAI's Responses API: each `.sse`
file of the folder that is neither a message's nor a response's is a chat completion's,
in OpenAI's chunks."""

RESPONSE_EVENTS = frozenset(
    {
        "response.created",
        "response.in_progress",
        "response.output_item.added",
        "response.output_item.done",
        "response.content_part.added",
        "response.content_part.done",
        "response.output_text.delta",
        "response.output_text.done",
        "response.reasoning_text.delta",
        "response.reasoning_text.done",
        "response.function_call_arguments.delta",
        "response.function_call_arguments.done",
        "response.completed",
        "response.incomplete",
        "response.failed",
    }
)
"""The kinds of event a response's stream has: never one of type `error`."""

EVENTS = frozenset(
    {
        "message_start",
        "content_block_start",
        "content_block_delta",
        "content_block_stop",
        "message_delta",
        "message_stop",
        "error",
    }
)
"""The kinds of event a message's stream has: the six of an answer, and the error."""


def test_every_recorded_stream_is_its_forms_lines_alone() -> None:
    """No line keeps a silent connection open, as a turn's stream has one (ADR 0036, ADR
    0045, ADR 0052): each `.sse` file of the folder, by its listing, so that one recorded
    later is held too, and by its name's start, which says its form. A chat completion's
    holds `data:` lines and the empty lines between events, and nothing else; a
    message's, events of two lines each, an `event:` line of one of the seven kinds, never
    a `ping`, and a `data:` line whose JSON says the same `type`, each followed by an
    empty line, and nothing else; and a response's the same, of its fifteen kinds, never
    an `error`."""
    streams = sorted(FIXTURES.glob("*.sse"))
    messages = sorted(FIXTURES.glob(MESSAGE_STREAMS))
    responses = sorted(FIXTURES.glob(RESPONSE_STREAMS))

    assert (len(messages), len(responses)) == (10, 10)
    assert set(messages) < set(streams)
    assert set(responses) < set(streams)
    for path in streams:
        text = path.read_text()
        kinds = EVENTS if path in messages else RESPONSE_EVENTS
        if path in messages or path in responses:
            assert text.endswith("\n\n"), path.name
            for each in text.removesuffix("\n\n").split("\n\n"):
                named, data = each.split("\n")
                kind = named.removeprefix("event: ")
                assert named == f"event: {kind}", path.name
                assert kind in kinds, path.name
                assert data.startswith("data: "), path.name
                assert json.loads(data.removeprefix("data: "))["type"] == kind, path.name
        else:
            lines = text.split("\n")
            assert any(line.startswith("data: ") for line in lines), path.name
            assert [line for line in lines if line and not line.startswith("data: ")] == [], (
                path.name
            )
