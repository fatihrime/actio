"""`POST /v1/responses` over HTTP (ADR 0052): a program's `input` answered with one
response in the form of OpenAI's Responses API, whole, or with `stream: true` in its
events, asked as a chat completion is, by the same body, with the same limits and the
same ledger, and streamed by the same stream, of which only the events are this form's.
What the shared body and stream do is held by the chat completion's and the message's
tests (`test_gateway_api.py`, `test_messages_api.py`); here, what this form reads of a
request, its refusals by name, the lines of its route that pass what it read on, and
what it writes, whole and as events, and the grammar every recorded stream of it holds
to. What OpenAI's own SDK makes of it, and its types, are `test_responses_sdk.py`'s, the
recorded answers `test_gateway_fixtures.py`'s, a hang-up read in process
`test_gateway_api.py`'s and over a connection `test_turns_live.py`'s.

The models are scripted (`lineup`). The app reads the time from the test's `clock`, which
only the test moves. Every wait has a time limit. The apps and the accounts are
`test_messages_api.py`'s (`Gateway`, `Opened`), and a few helpers here are this file's
own.

No key is written in this file: each is made when the test runs, through the routes."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from apps.api.tests.test_messages_api import (
    CALLS_DONE,
    DONE,
    JSON,
    PATIENCE_S,
    STREAM,
    Gateway,
    Opened,
    bearer,
    events_of,
    ledger,
    openais,
    pace_headers,
    sums,
    told,
    too_fast,
    too_many,
)
from apps.api.tests.test_metrics_api import counted
from sqlalchemy.ext.asyncio import AsyncSession
from valkey.asyncio import Valkey

from actio.api import gateway as the_gateway
from actio.api import openai_format, responses_format
from actio.api.responses_format import OpenAIResponseCreateRequest
from actio.chat.parts import ReasoningPart, TextPart
from actio.chat.relay import Piece
from actio.core.budget import Budgets
from actio.core.settings import Settings
from actio_llm import (
    Assistant,
    ContextOverflowError,
    Finish,
    FinishReason,
    Message,
    MustCall,
    ProviderUnavailableError,
    RateLimitedError,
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

RESPONSES = "/v1/responses"
COMPLETIONS = "/v1/chat/completions"
NOON = datetime(2026, 11, 10, 12, tzinfo=UTC)


@pytest.fixture
def gateway(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> Gateway:
    """The messages' tests' apps (`test_messages_api.Gateway`), on this test's database,
    its clock, its ids and its plans."""
    assert migrated == settings.database_url.get_secret_value()
    return Gateway(start_app, settings, plans_with, db)


@pytest.fixture
async def budgets(settings: Settings) -> AsyncIterator[Budgets]:
    """The budgets of the apps under test, under the keys they count under."""
    async with Valkey.from_url(settings.valkey_url.get_secret_value()) as valkey:
        yield Budgets(valkey, prefix=f"{settings.valkey_prefix}:b")


def asked_for(said: Any = "Name a bike part.", /, **more: Any) -> dict[str, Any]:
    """A request for a response to `said`, its `input`, with `more` members."""
    return {"model": "standard", "input": said, **more}


def responding(
    opened: Opened, body: Any = None, *, key: str | None = None
) -> asyncio.Task[httpx.Response]:
    """Ask for a response, of one question unless `body` says otherwise, with `key`, or
    the account's first, and go on without waiting."""
    return asyncio.create_task(
        opened.program.post(RESPONSES, json=body or asked_for(), headers=bearer(key or opened.key))
    )


async def respond(opened: Opened, body: Any = None, *, key: str | None = None) -> httpx.Response:
    """Ask for a response, and wait for it."""
    return await asyncio.wait_for(responding(opened, body, key=key), PATIENCE_S)


def user(content: Any, **more: Any) -> dict[str, Any]:
    return {"role": "user", "content": content, **more}


def text(said: str, kind: str = "input_text", **more: Any) -> dict[str, Any]:
    """A part of text, of type `kind`."""
    return {"type": kind, "text": said, **more}


def call(call_id: str = "call_1", name: str = "get_weather", given: Any = None, **more: Any) -> Any:
    """An earlier answer's call of a function, as a program sends it back."""
    return {
        "type": "function_call",
        "call_id": call_id,
        "name": name,
        "arguments": json.dumps(given or {}),
        **more,
    }


def result(call_id: str = "call_1", output: Any = "Sunny.", **more: Any) -> Any:
    """A function's result, as a program sends it."""
    return {"type": "function_call_output", "call_id": call_id, "output": output, **more}


def thought(**more: Any) -> Any:
    """What an earlier answer's model thought, as Codex sends it back, with `more`."""
    return {
        "type": "reasoning",
        "summary": [],
        "content": [{"type": "reasoning_text", "text": "MARKER"}],
        "encrypted_content": None,
        **more,
    }


WEATHER: dict[str, Any] = {
    "type": "function",
    "name": "get_weather",
    "description": "The weather in a city, now.",
    "parameters": {"type": "object", "properties": {"city": {"type": "string"}}},
    "strict": True,
}
WEATHER_SPEC = ToolSpec(
    "get_weather",
    "The weather in a city, now.",
    {"type": "object", "properties": {"city": {"type": "string"}}},
)
CLOCK: dict[str, Any] = {"type": "function", "name": "get_time"}
"""A function with no description and no schema."""
CLOCK_SPEC = ToolSpec("get_time", "", {"type": "object", "properties": {}})


# --- What a request stands for --------------------------------------------------------

READ: dict[str, tuple[dict[str, Any], list[Message]]] = {
    "a string": (asked_for("Name a bike part."), [User("Name a bike part.")]),
    "a string, with instructions": (
        asked_for("Name a bike part.", instructions="Answer in one word."),
        [System("Answer in one word."), User("Name a bike part.")],
    ),
    "instructions of nothing but blank space": (
        asked_for("Name a bike part.", instructions=" \n"),
        [User("Name a bike part.")],
    ),
    "the SDK's messages, measured": (
        asked_for(
            [
                {"role": "developer", "content": "Answer in English."},
                user("Hi"),
                {"role": "assistant", "content": "Hello."},
                user([text("Again")]),
            ],
            instructions="Be brief.",
        ),
        [
            System("Be brief."),
            System("Answer in English."),
            User("Hi"),
            Assistant("Hello."),
            User("Again"),
        ],
    ),
    "an earlier answer as the SDK sends it back, measured": (
        asked_for(
            [
                user("Weather in İzmir?"),
                {
                    "id": "msg_1",
                    "type": "message",
                    "role": "assistant",
                    "status": "completed",
                    "content": [text("Let me look.", "output_text", annotations=[])],
                },
                call("call_1", given={"city": "İzmir"}, id="fc_1", status="completed"),
                result("call_1", "Sunny, 18 degrees."),
            ]
        ),
        [
            User("Weather in İzmir?"),
            Assistant(
                "Let me look.",
                tool_calls=(ToolCall("call_1", "get_weather", {"city": "İzmir"}),),
            ),
            ToolResult("call_1", "get_weather", "Sunny, 18 degrees."),
        ],
    ),
    "a task as Codex sends it, measured": (
        asked_for(
            [
                {
                    "type": "message",
                    "role": "developer",
                    "content": [text("Work in /work."), text("Ask before you delete.")],
                },
                {"type": "message", "role": "user", "content": [text("Where am I?")]},
                {"type": "message", "role": "user", "content": [text("Fix calc.py.")]},
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [text("I will read it.", "output_text")],
                },
                call("call_0", "exec_command", {"cmd": "cat calc.py"}),
                result("call_0", "a - b"),
                thought(),
                call("call_1", "exec_command", {"cmd": "sed -i s/-/+/ calc.py"}),
                result("call_1", ""),
            ],
            instructions="You are a coding agent.",
        ),
        [
            System("You are a coding agent."),
            System("Work in /work.\nAsk before you delete."),
            User("Where am I?"),
            User("Fix calc.py."),
            Assistant(
                "I will read it.",
                tool_calls=(ToolCall("call_0", "exec_command", {"cmd": "cat calc.py"}),),
            ),
            ToolResult("call_0", "exec_command", "a - b"),
            Assistant(
                "",
                tool_calls=(ToolCall("call_1", "exec_command", {"cmd": "sed -i s/-/+/ calc.py"}),),
            ),
            ToolResult("call_1", "exec_command", ""),
        ],
    ),
    "two calls, then their results": (
        asked_for(
            [
                user("Weather, and the time?"),
                call("a"),
                call("b", "get_time"),
                result("a"),
                result("b", "Noon."),
            ]
        ),
        [
            User("Weather, and the time?"),
            Assistant(
                "", tool_calls=(ToolCall("a", "get_weather", {}), ToolCall("b", "get_time", {}))
            ),
            ToolResult("a", "get_weather", "Sunny."),
            ToolResult("b", "get_time", "Noon."),
        ],
    ),
    "a thought between an answer's words and its call": (
        asked_for(
            [
                user("Weather?"),
                {"role": "assistant", "content": "Looking."},
                thought(id="rs_1", status="completed"),
                call("a"),
                result("a"),
            ]
        ),
        [
            User("Weather?"),
            Assistant("Looking.", tool_calls=(ToolCall("a", "get_weather", {}),)),
            ToolResult("a", "get_weather", "Sunny."),
        ],
    ),
    "a call with its signature": (
        asked_for(
            [
                user("Weather?"),
                call("a", extra_content={"google": {"thought_signature": "Q2lj"}}),
                result("a"),
            ]
        ),
        [
            User("Weather?"),
            Assistant("", tool_calls=(ToolCall("a", "get_weather", {}, "Q2lj"),)),
            ToolResult("a", "get_weather", "Sunny."),
        ],
    ),
    "a result named by the latest call of its id": (
        asked_for(
            [user("Weather?"), call("a"), result("a"), call("a", "get_time"), result("a", "Noon.")]
        ),
        [
            User("Weather?"),
            Assistant("", tool_calls=(ToolCall("a", "get_weather", {}),)),
            ToolResult("a", "get_weather", "Sunny."),
            Assistant("", tool_calls=(ToolCall("a", "get_time", {}),)),
            ToolResult("a", "get_time", "Noon."),
        ],
    ),
    "parts of either kind in any role, and a result of parts": (
        asked_for(
            [
                user([text("Name"), text("a part.", "output_text")]),
                {"role": "assistant", "content": [text("A chain.")]},
                {"role": "system", "content": [text("Be brief.", "output_text")]},
                call("a"),
                result("a", [text("Sunny,"), text("18 degrees.")]),
            ]
        ),
        [
            User("Name\na part."),
            Assistant("A chain."),
            System("Be brief."),
            Assistant("", tool_calls=(ToolCall("a", "get_weather", {}),)),
            ToolResult("a", "get_weather", "Sunny,\n18 degrees."),
        ],
    ),
    "words after a call are its answer's, as a stream's items come back": (
        asked_for(
            [
                user("Weather?"),
                {"role": "assistant", "content": "Let me look."},
                call("a"),
                thought(),
                {"role": "assistant", "content": [text("One moment.", "output_text")]},
                call("b", "get_time"),
                result("a"),
                result("b", "Noon."),
                {"role": "assistant", "content": "Sunny, at noon."},
            ]
        ),
        [
            User("Weather?"),
            Assistant(
                "Let me look.\nOne moment.",
                tool_calls=(ToolCall("a", "get_weather", {}), ToolCall("b", "get_time", {})),
            ),
            ToolResult("a", "get_weather", "Sunny."),
            ToolResult("b", "get_time", "Noon."),
            Assistant("Sunny, at noon."),
        ],
    ),
    "words after a call of no words are that answer's words": (
        asked_for([user("Weather?"), call("a"), {"role": "assistant", "content": "Looking."}]),
        [User("Weather?"), Assistant("Looking.", tool_calls=(ToolCall("a", "get_weather", {}),))],
    ),
    "no words after a call leave that answer's words as they are": (
        asked_for(
            [
                user("Weather?"),
                {"role": "assistant", "content": "Looking."},
                call("a"),
                {"role": "assistant", "content": ""},
            ]
        ),
        [User("Weather?"), Assistant("Looking.", tool_calls=(ToolCall("a", "get_weather", {}),))],
    ),
    "an answer after an answer without calls is its own, as it was sent": (
        asked_for(
            [
                user("Weather?"),
                {"role": "assistant", "content": "Let me"},
                {"role": "assistant", "content": "Let me look."},
                call("a"),
                result("a"),
                {"role": "assistant", "content": "Sunny."},
                {"role": "assistant", "content": "Anything else?"},
            ]
        ),
        [
            User("Weather?"),
            Assistant("Let me"),
            Assistant("Let me look.", tool_calls=(ToolCall("a", "get_weather", {}),)),
            ToolResult("a", "get_weather", "Sunny."),
            Assistant("Sunny."),
            Assistant("Anything else?"),
        ],
    ),
    "thoughts and members passed over": (
        asked_for(
            [thought(), user("Name a bike part.", id="msg_0", status="completed"), thought(more=1)],
            store=True,
            include=["reasoning.encrypted_content"],
            metadata={"MARKER": "1"},
            prompt_cache_key="MARKER",
        ),
        [User("Name a bike part.")],
    ),
}
"""Requests, each with the neutral messages it stands for."""


@pytest.mark.parametrize("case", READ)
def test_a_requests_neutral_messages_have_their_roles_and_their_order(case: str) -> None:
    """Instructions first, then a string's one question, or each item in its order, and
    nothing added: an instruction among them at its place; an earlier answer a run of an
    assistant's items, its words and its calls, a thought passed over among them, a call
    of no words before it an answer of its own; each call with its id, name, arguments
    and signature; each result named by the latest call of its `call_id`; and a list's
    texts joined by a line break."""
    sent, stands_for = READ[case]
    request = OpenAIResponseCreateRequest.model_validate(sent)

    assert responses_format.refused(request) is None
    assert responses_format.messages_of(request) == stands_for


@pytest.mark.parametrize(
    "case", ["a string, with instructions", "a task as Codex sends it, measured"]
)
async def test_the_model_is_asked_with_the_neutral_messages_the_request_stands_for(
    gateway: Gateway, lineup: Any, case: str
) -> None:
    """The route passes on what the form read, nothing added."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())
    sent, stands_for = READ[case]

    response = await respond(opened, sent)

    assert response.status_code == 200, response.text
    [asked] = model.requests
    assert asked.messages == stands_for


# --- What is refused by name, and in what order ---------------------------------------

REFUSED: dict[str, tuple[dict[str, Any], str, str]] = {
    **{
        f"`{member}` of {said}": (
            asked_for(**{member: value}),
            member,
            words,
        )
        for member, words in (
            ("previous_response_id", responses_format.NOTHING_KEPT),
            ("conversation", responses_format.NO_CONVERSATION),
            ("prompt", responses_format.NO_PROMPT),
        )
        for said, value in (
            ("an id", "MARKER"),
            ("an empty string", ""),
            ("false", False),
            ("an object", {"id": "MARKER"}),
            ("an empty object", {}),
        )
    },
    "`background` as true": (
        asked_for(background=True),
        "background",
        responses_format.NOT_IN_THE_BACKGROUND,
    ),
    "one of OpenAI's own tools": (
        asked_for(tools=[WEATHER, {"type": "web_search", "MARKER": 1}]),
        "tools[1].type",
        responses_format.OTHER_TOOL,
    ),
    "a group of tools, as Codex sends one": (
        asked_for(tools=[{"type": "namespace", "name": "MARKER", "tools": [WEATHER]}]),
        "tools[0].type",
        responses_format.OTHER_TOOL,
    ),
    "two tools of one name": (
        asked_for(tools=[WEATHER, WEATHER]),
        "tools[1].name",
        openai_format.SAME_NAME,
    ),
    "a call required of tools refused alone": (
        asked_for(tools=[{"type": "web_search"}], tool_choice="required"),
        "tools[0].type",
        responses_format.OTHER_TOOL,
    ),
    "a `tool_choice` of another word": (
        asked_for(tools=[WEATHER], tool_choice="MARKER"),
        "tool_choice",
        responses_format.CHOICE_FORM,
    ),
    "a `tool_choice` of another type": (
        asked_for(tools=[WEATHER], tool_choice={"type": "web_search"}),
        "tool_choice",
        responses_format.CHOICE_FORM,
    ),
    "a `tool_choice` of a function without its name": (
        asked_for(tools=[WEATHER], tool_choice={"type": "function"}),
        "tool_choice",
        responses_format.CHOICE_FORM,
    ),
    "a call required with no tool": (
        asked_for(tool_choice="required"),
        "tool_choice",
        openai_format.NO_TOOL_TO_CALL,
    ),
    "a call required of a function no tool is": (
        asked_for(tools=[WEATHER], tool_choice={"type": "function", "name": "MARKER"}),
        "tool_choice",
        responses_format.NOT_OFFERED,
    ),
    "an answer in JSON's form": (
        asked_for(text={"format": {"type": "json_schema", "schema": {"MARKER": 1}}}),
        "text.format",
        responses_format.JSON_FORM,
    ),
    "an item of another type": (
        asked_for([user("Hi"), {"type": "item_reference", "id": "MARKER"}]),
        "input[1].type",
        responses_format.OTHER_ITEM,
    ),
    "a role of another name": (
        asked_for([{"role": "tool", "content": "MARKER"}]),
        "input[0].role",
        responses_format.ROLE,
    ),
    "a part that isn't text": (
        asked_for([user([text("What is this?"), {"type": "input_image", "image_url": "MARKER"}])]),
        "input[0].content",
        responses_format.NOT_TEXT,
    ),
    "a result of no call": (
        asked_for([user("Hi"), result("MARKER")]),
        "input[1].call_id",
        responses_format.UNANSWERED,
    ),
    "a result without its `call_id`": (
        asked_for([user("Hi"), {"type": "function_call_output", "output": "MARKER"}]),
        "input[1].call_id",
        responses_format.UNANSWERED,
    ),
    "a result whose call comes after it": (
        asked_for([user("Hi"), result("a"), call("a")]),
        "input[1].call_id",
        responses_format.UNANSWERED,
    ),
    "a result that isn't text": (
        asked_for(
            [user("Hi"), call("a"), result("a", [{"type": "input_image", "image_url": "M"}])]
        ),
        "input[2].output",
        responses_format.NOT_TEXT_IN_RESULT,
    ),
    "a result of a model's words": (
        asked_for([user("Hi"), call("a"), result("a", [text("MARKER", "output_text")])]),
        "input[2].output",
        responses_format.NOT_TEXT_IN_RESULT,
    ),
    "thoughts alone": (
        asked_for([thought(), thought()]),
        "input",
        responses_format.NOTHING_TO_ANSWER,
    ),
}
"""Requests refused by name, each with the member it names and the module's words."""


@pytest.mark.parametrize("case", REFUSED)
async def test_what_isnt_done_here_is_refused_by_name_and_takes_nothing(
    gateway: Gateway, lineup: Any, db: AsyncSession, case: str
) -> None:
    """In OpenAI's form, with its `param` and the module's words, never what was sent: no
    model is asked, nothing is held or counted, and nothing is taken of the key's pace,
    one a minute: the response after it is answered, with that one token."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(
        catalog,
        plans=gateway.plans(
            catalog, key_requests_a_minute=1, session_credits=100_000, week_credits=10**6
        ),
    )
    sent, param, words = REFUSED[case]

    refused = await respond(opened, sent)
    after_it = (list(model.requests), await ledger(db), await opened.session())
    answered = await respond(opened)

    assert (refused.status_code, refused.headers["content-type"]) == (400, JSON)
    assert refused.json() == openais(words, kind="invalid_request_error", code=None, param=param)
    assert "MARKER" not in refused.text
    assert pace_headers(refused) == {}
    assert after_it == ([], [], (0, 0))
    assert answered.status_code == 200, answered.text
    assert pace_headers(answered)["x-ratelimit-remaining-requests"] == "0"


@pytest.mark.parametrize(
    ("member", "sent"),
    [
        ("previous_response_id", None),
        ("conversation", None),
        ("prompt", None),
        ("background", None),
        ("background", False),
    ],
)
async def test_a_member_refused_for_what_it_asks_is_taken_when_it_asks_nothing(
    gateway: Gateway, lineup: Any, member: str, sent: Any
) -> None:
    """`null` for each, and `false` for `background`, which OpenAI's API has as its
    default."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await respond(opened, asked_for(**{member: sent}))

    assert response.status_code == 200, response.text


async def test_what_is_refused_is_refused_for_the_earliest_member_first(
    gateway: Gateway, lineup: Any
) -> None:
    """Each taken away in turn, the next is said, in the order the module's refusal asks
    them: asked to be streamed, which is taken, as every refusal is a status."""
    lineup.add("standard", TextDelta("Never."), DONE)
    opened = await gateway.opened(lineup.catalog())
    sent = asked_for(
        [
            {"type": "item_reference", "id": "x"},
            {"role": "tool", "content": "x"},
            user([{"type": "input_image"}]),
            result("x"),
            thought(),
        ],
        stream=True,
        previous_response_id="x",
        conversation="x",
        prompt={"id": "x"},
        background=True,
        tools=[{"type": "web_search"}],
        tool_choice="x",
        text={"format": {"type": "json_object"}},
    )
    said: list[tuple[str, str]] = []

    members = [
        "previous_response_id",
        "conversation",
        "prompt",
        "background",
        "tools",
        "tool_choice",
        "text",
    ]
    for member in [*members, 0, 0, 0, 0, None]:
        response = await respond(opened, sent)
        assert (response.status_code, response.headers["content-type"]) == (400, JSON)
        error = response.json()["error"]
        said.append((error["param"], error["message"]))
        if isinstance(member, str):
            del sent[member]
        elif member is not None:
            del sent["input"][member]

    assert said == [
        ("previous_response_id", responses_format.NOTHING_KEPT),
        ("conversation", responses_format.NO_CONVERSATION),
        ("prompt", responses_format.NO_PROMPT),
        ("background", responses_format.NOT_IN_THE_BACKGROUND),
        ("tools[0].type", responses_format.OTHER_TOOL),
        ("tool_choice", responses_format.CHOICE_FORM),
        ("text.format", responses_format.JSON_FORM),
        ("input[0].type", responses_format.OTHER_ITEM),
        ("input[0].role", responses_format.ROLE),
        ("input[0].content", responses_format.NOT_TEXT),
        ("input[0].call_id", responses_format.UNANSWERED),
        ("input", responses_format.NOTHING_TO_ANSWER),
    ]


@pytest.mark.parametrize(
    ("sent", "param"),
    [
        (asked_for([user(98765)]), "input[0].content"),
        (asked_for(tools=[{"type": "function", "name": "MARKER and more"}]), "tools[0].name"),
        (asked_for(98765), "input"),
        (asked_for([]), "input"),
        (asked_for(tool_choice=98765), "tool_choice"),
        (asked_for([user("Hi"), call(arguments="MARKER")]), "input[1].arguments"),
        (asked_for([user("Hi"), call(arguments='{"n": NaN}')]), "input[1].arguments"),
        (
            asked_for([user("Hi"), {"type": "function_call", "name": "x", "arguments": ""}]),
            "input[1].call_id",
        ),
        (asked_for(max_output_tokens=0), "max_output_tokens"),
        (asked_for(temperature=2.5), "temperature"),
        (asked_for(reasoning={"effort": "MARKER"}), "reasoning.effort"),
        (asked_for(stream="MARKER"), "stream"),
    ],
)
async def test_a_body_of_the_wrong_form_is_a_400_that_names_the_place_as_written(
    gateway: Gateway, lineup: Any, sent: Any, param: str
) -> None:
    """As the request wrote it, never a union's tag, and never what was sent."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await respond(opened, sent)

    assert response.status_code == 400
    error = response.json()["error"]
    assert (error["type"], error["param"], error["code"]) == ("invalid_request_error", param, None)
    assert error["message"].startswith(f"The request doesn't have the expected form: `{param}`")
    assert "MARKER" not in response.text
    assert model.requests == []


async def test_what_is_passed_over_changes_nothing(gateway: Gateway, lineup: Any) -> None:
    """`store`, `include`, `metadata`, `truncation`, what Codex sends beside them, a
    thought of any members, an item's `id` and `status`, a part's `annotations` and
    `logprobs`, and a member nobody knows; and a query and headers of a program's own:
    the model is asked as without them, and the answer is the same."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())
    plain = asked_for([user("Hi"), call("a"), result("a")])
    with_more = asked_for(
        [
            thought(id="rs_0", encrypted_content="MARKER", more={"MARKER": 1}),
            user(
                [text("Hi", annotations=["MARKER"], logprobs=["MARKER"])],
                id="msg_0",
                status="completed",
                phase="final_answer",
            ),
            call("a", id="fc_0", status="completed", namespace="MARKER"),
            result("a", id="fco_0", status="completed"),
        ],
        store=True,
        include=["reasoning.encrypted_content"],
        metadata={"a": "b"},
        truncation="auto",
        service_tier="flex",
        text={"verbosity": "low"},
        prompt_cache_key="MARKER",
        client_metadata={"x-codex-turn-metadata": "MARKER"},
        context_management=[{"type": "compaction", "compact_threshold": 1}],
        user="MARKER",
        stream_options={"include_obfuscation": False},
        nobody_knows={"MARKER": 1},
    )

    first = await respond(opened, plain)
    model.script = [TextDelta("Fine."), DONE]
    second = await respond(opened, with_more)
    model.script = [TextDelta("Fine."), DONE]
    third = await opened.program.post(
        f"{RESPONSES}?beta=MARKER",
        json=plain,
        headers={**bearer(opened.key), "openai-beta": "MARKER", "x-codex-window-id": "MARKER"},
    )

    assert (first.status_code, second.status_code, third.status_code) == (200, 200, 200), (
        second.text,
        third.text,
    )
    before, after, with_headers = model.requests
    assert after == with_headers == before
    for other in (second, third):
        assert other.json()["output"] == [
            {**item, "id": item["id"].replace(first.json()["id"][5:], other.json()["id"][5:])}
            for item in first.json()["output"]
        ]


# --- The route's own wiring -----------------------------------------------------------


async def test_what_the_request_asks_reaches_the_model(gateway: Gateway, lineup: Any) -> None:
    """Instructions, the longest answer, temperature, top_p, reasoning, the functions
    shown, a call required of one by name, one call at most and a stream, each passed on
    by this route's own lines."""
    model = lineup.add(
        "standard",
        TextDelta("Let me look."),
        ToolCall("call_1", "get_weather", {"city": "İzmir"}),
        ToolCall("call_2", "get_weather", {"city": "Bursa"}),
        CALLS_DONE,
        thinking=True,
    )
    opened = await gateway.opened(lineup.catalog())

    response = await respond(
        opened,
        asked_for(
            "Weather in İzmir?",
            instructions="Be brief.",
            max_output_tokens=64,
            temperature=0.5,
            top_p=0.75,
            reasoning={"effort": "low", "summary": "auto"},
            tools=[WEATHER, CLOCK],
            tool_choice={"type": "function", "name": "get_weather"},
            parallel_tool_calls=False,
            stream=True,
        ),
    )

    assert (response.status_code, response.headers["content-type"]) == (200, STREAM)
    [asked] = model.requests
    assert asked.messages == [System("Be brief."), User("Weather in İzmir?")]
    assert (asked.max_output_tokens, asked.temperature, asked.top_p, asked.thinking) == (
        64,
        0.5,
        0.75,
        True,
    )
    assert asked.tools == (WEATHER_SPEC, CLOCK_SPEC)
    assert asked.must_call == MustCall("get_weather")
    # One call at most: the second is dropped.
    calls = [e for e in events_of(response) if e["type"] == "response.output_item.done"]
    assert [e["item"]["type"] for e in calls] == ["message", "function_call"]


@pytest.mark.parametrize(
    ("more", "tools", "must_call", "thinking"),
    [
        ({}, (), None, False),
        ({"tools": [WEATHER], "tool_choice": "required"}, (WEATHER_SPEC,), MustCall(), False),
        ({"tools": [WEATHER], "tool_choice": "none"}, (), None, False),
        ({"tools": [WEATHER], "tool_choice": "auto"}, (WEATHER_SPEC,), None, False),
        ({"reasoning": {"effort": "none"}}, (), None, False),
        ({"reasoning": None}, (), None, False),
        ({"reasoning": {"summary": "auto"}}, (), None, False),
        ({"reasoning": {"effort": "minimal"}}, (), None, True),
    ],
    ids=[
        "neither",
        "required",
        "none",
        "auto",
        "effort none",
        "reasoning null",
        "no effort",
        "effort minimal",
    ],
)
async def test_a_call_is_required_only_with_functions_shown_and_reasoning_only_by_its_effort(
    gateway: Gateway,
    lineup: Any,
    more: Any,
    tools: tuple[ToolSpec, ...],
    must_call: MustCall | None,
    thinking: bool | None,
) -> None:
    """`none` shows the model no tools and requires nothing; `reasoning` asks to reason
    only by an `effort` other than `none`."""
    model = lineup.add("standard", TextDelta("Fine."), DONE, thinking=True)
    opened = await gateway.opened(lineup.catalog())

    await respond(opened, asked_for(**more))

    [asked] = model.requests
    assert (asked.tools, asked.must_call, asked.thinking) == (tools, must_call, thinking)


def words_item(request_id: Any, index: int, said: str, status: str = "completed") -> Any:
    return {
        "id": f"msg_{request_id}_{index}",
        "type": "message",
        "status": status,
        "role": "assistant",
        "content": [{"type": "output_text", "text": said, "annotations": []}],
    }


def thought_item(request_id: Any, index: int, said: str) -> Any:
    return {
        "id": f"rs_{request_id}_{index}",
        "type": "reasoning",
        "summary": [],
        "content": [{"type": "reasoning_text", "text": said}],
    }


def call_item(request_id: Any, index: int, made: ToolCall, **more: Any) -> Any:
    return {
        "id": f"fc_{request_id}_{index}",
        "type": "function_call",
        "status": "completed",
        "call_id": made.id,
        "name": made.name,
        "arguments": json.dumps(made.arguments, separators=(",", ":"), ensure_ascii=False),
        **more,
    }


def a_response(
    request_id: Any,
    output: list[Any],
    *,
    created_at: int,
    status: str = "completed",
    incomplete: Any = None,
    model: str = "standard",
    read: int = 12,
    from_cache: int = 0,
    written: int = 5,
    parallel_tool_calls: bool = True,
    tool_choice: Any = "auto",
    tools: list[Any] | None = None,
) -> Any:
    """A whole response, as a program reads it."""
    return {
        "id": f"resp_{request_id}",
        "object": "response",
        "created_at": created_at,
        "status": status,
        "error": None,
        "incomplete_details": incomplete,
        "model": model,
        "output": output,
        "parallel_tool_calls": parallel_tool_calls,
        "tool_choice": tool_choice,
        "tools": tools or [],
        "usage": {
            "input_tokens": read,
            "input_tokens_details": {"cached_tokens": from_cache, "cache_write_tokens": 0},
            "output_tokens": written,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": read + written,
        },
    }


SIGNED_IZMIR = ToolCall("call_1", "get_weather", {"city": "İzmir"}, "Q2lj")


async def test_a_whole_response_has_exactly_its_members_counted_for_the_key(
    gateway: Gateway, lineup: Any, db: AsyncSession, server_ids: Any, clock: Any
) -> None:
    """Its id the request's after `resp_`, `created_at` the request's moment, an item for
    each part in its order and one for each call, each id its kind's prefix, the request's
    id and its place; the request's functions, `tool_choice` and `parallel_tool_calls` as
    it said them; a call's signature beside it; and the ledger's row, under the request's
    id, naming the key, whose sums are one request more. What came from the cache is said
    apart, no more than was read."""
    lineup.add(
        "standard",
        ReasoningDelta("Weather is a function's."),
        TextDelta("Let me look."),
        SIGNED_IZMIR,
        Finish(
            FinishReason.TOOL_CALLS, Usage(input_tokens=12, output_tokens=5, cached_input_tokens=5)
        ),
        thinking=True,
    )
    catalog = lineup.catalog()
    opened = await gateway.opened(
        catalog, plans=gateway.plans(catalog, session_credits=100_000, week_credits=10**6)
    )
    [key_id] = await sums(db)

    response = await respond(
        opened,
        asked_for(
            "Weather?",
            tools=[WEATHER, CLOCK],
            tool_choice={"type": "function", "name": "get_weather", "MARKER": 1},
            parallel_tool_calls=True,
            reasoning={"effort": "high"},
        ),
    )

    request_id = server_ids.made[-1]
    assert (response.status_code, response.headers["content-type"]) == (200, JSON)
    assert response.headers["x-request-id"] == str(request_id)
    assert response.json() == a_response(
        request_id,
        [
            thought_item(request_id, 0, "Weather is a function's."),
            words_item(request_id, 1, "Let me look."),
            call_item(
                request_id, 2, SIGNED_IZMIR, extra_content={"google": {"thought_signature": "Q2lj"}}
            ),
        ],
        created_at=int(clock.now.timestamp()),
        from_cache=5,
        tool_choice={"type": "function", "name": "get_weather"},
        tools=[
            WEATHER,
            {
                "type": "function",
                "name": "get_time",
                "description": None,
                "parameters": None,
                "strict": None,
            },
        ],
    )
    [entry] = await ledger(db)
    assert (entry.reservation_id, entry.key_id, entry.model) == (request_id, key_id, "standard")
    assert await sums(db) == {key_id: (entry.credits, 1)}


@pytest.mark.parametrize(
    ("more", "parallel", "choice", "tools"),
    [
        ({}, True, "auto", []),
        (
            {"parallel_tool_calls": False, "tool_choice": "none", "tools": [CLOCK]},
            False,
            "none",
            [CLOCK],
        ),
        ({"tool_choice": "required", "tools": [CLOCK]}, True, "required", [CLOCK]),
    ],
    ids=["said neither", "none, one call", "required"],
)
async def test_a_response_says_the_requests_choices_as_it_said_them(
    gateway: Gateway, lineup: Any, more: Any, parallel: bool, choice: Any, tools: list[Any]
) -> None:
    """`true` and `auto` when the request said neither; its functions also when `none`
    showed the model none."""
    if choice == "required":
        lineup.add("standard", ToolCall("call_1", "get_time", {}), CALLS_DONE)
    else:
        lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await respond(opened, asked_for(**more))

    said = response.json()
    taken = [{"description": None, "parameters": None, "strict": None, **tool} for tool in tools]
    assert (said["parallel_tool_calls"], said["tool_choice"], said["tools"]) == (
        parallel,
        choice,
        taken,
    )


@pytest.mark.parametrize(
    ("finish_reason", "status", "reason"),
    [
        ("stop", "completed", None),
        ("tool_calls", "completed", None),
        (None, "completed", None),
        ("length", "incomplete", "max_output_tokens"),
        ("context_window", "incomplete", "max_output_tokens"),
        ("time_limit", "incomplete", "max_output_tokens"),
        ("content_filter", "incomplete", "content_filter"),
    ],
)
def test_how_an_answer_ended_is_said_by_one_table_whole_and_streamed(
    finish_reason: str | None, status: str, reason: str | None
) -> None:
    """The words an ending is recorded with: an answer that was cut, by whichever limit,
    `incomplete` for its longest, and its provider's filter for its own reason; any
    other `completed`. An incomplete answer's last item, a message, says so too, whole and
    streamed alike; an item before it doesn't."""
    request = OpenAIResponseCreateRequest.model_validate(asked_for())
    rid, created = uuid.UUID("01900000-0000-7000-8000-000000000002"), NOON
    whole = responses_format.response(
        rid,
        created=created,
        model="standard",
        parts=[ReasoningPart(text="Hm."), TextPart(text="One, two")],
        finish_reason=finish_reason,
        counted=responses_format.usage(read=12, from_cache=0, written=5),
        request=request,
    ).model_dump(mode="json")
    stream = responses_format.ResponseStream(rid, created, "standard", request=request)

    sent = [stream.begun()]
    sent += list(stream.handed(Piece("reasoning", "Hm.", "standard")))
    sent += list(stream.handed(Piece("text", "One, two", "standard")))
    sent += list(stream.ended(finish_reason, read=12, from_cache=0, written=5))
    last = json.loads(b"".join(sent).decode().split("\n\n")[-2].split("\n")[1][6:])

    expected = {"reason": reason} if reason else None
    for said in (whole, last["response"]):
        assert (said["status"], said["incomplete_details"]) == (status, expected)
        assert [item.get("status") for item in said["output"]] == [
            None,
            "incomplete" if reason else "completed",
        ]
    assert last["type"] == f"response.{status}"
    assert last["response"]["output"] == whole["output"]


@pytest.mark.parametrize(
    ("script", "estimated"),
    [
        ((TextDelta("Cut"), Finish(FinishReason.LENGTH, Usage(40, 5))), False),
        ((TextDelta("Half an answer"), TookTooLongError("over")), True),
    ],
    ids=["at its longest", "at its server's time"],
)
@pytest.mark.parametrize("streamed", [False, True], ids=["whole", "streamed"])
async def test_an_answer_cut_says_so_three_ways_that_agree(
    gateway: Gateway,
    lineup: Any,
    db: AsyncSession,
    script: tuple[Any, ...],
    estimated: bool,
    streamed: bool,
) -> None:
    """Its status `incomplete`, its reason `max_output_tokens`, and its last message
    `incomplete`: whole, and streamed, where it ends `response.incomplete`. The one at its
    server's time, with something written, is counted by guess."""
    lineup.add("standard", *script)
    opened = await gateway.opened(lineup.catalog())

    response = await respond(opened, asked_for(stream=streamed))

    assert response.status_code == 200, response.text
    [entry] = await ledger(db)
    assert entry.estimated is estimated
    said = events_of(response)[-1]["response"] if streamed else response.json()
    if streamed:
        assert events_of(response)[-1]["type"] == "response.incomplete"
    assert (said["status"], said["incomplete_details"]) == (
        "incomplete",
        {"reason": "max_output_tokens"},
    )
    assert [item["status"] for item in said["output"]] == ["incomplete"]


# --- A response, streamed -------------------------------------------------------------


def shape(events: list[dict[str, Any]]) -> list[str]:
    """A stream's events in short: an item's begin and end with its place and type, and
    the others by their type, without `response.`."""
    said: list[str] = []
    for event in events:
        kind = event["type"].removeprefix("response.")
        if "item" in event:
            said.append(f"{kind} {event['output_index']} {event['item']['type']}")
        else:
            said.append(kind)
    return said


async def test_a_streamed_response_is_its_events_each_numbered_and_counted_as_a_whole_one(
    gateway: Gateway, lineup: Any, server_ids: Any, clock: Any, db: AsyncSession
) -> None:
    """The bytes exactly: an `event:` line and a compact `data:` line, its text as it is,
    a line break escaped by JSON; the response at the start twice, nothing in it, no
    usage; the item, its part, a delta for each piece, and once it ends its text, its
    part and itself whole; and the response whole, with the ledger's row."""
    lineup.add("standard", TextDelta("A chain,\n"), TextDelta("Zürich's 北京."), DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await respond(opened, asked_for(stream=True))

    rid = server_ids.made[-1]
    assert (response.status_code, response.headers["content-type"]) == (200, STREAM)
    assert response.headers["x-request-id"] == str(rid)
    item_id = f"msg_{rid}_0"
    begun = a_response(rid, [], created_at=int(clock.now.timestamp())) | {
        "status": "in_progress",
        "usage": None,
    }
    whole = words_item(rid, 0, "A chain,\nZürich's 北京.")
    expected = [
        {"type": "response.created", "sequence_number": 0, "response": begun},
        {"type": "response.in_progress", "sequence_number": 1, "response": begun},
        {
            "type": "response.output_item.added",
            "sequence_number": 2,
            "output_index": 0,
            "item": whole | {"status": "in_progress", "content": []},
        },
        {
            "type": "response.content_part.added",
            "sequence_number": 3,
            "item_id": item_id,
            "output_index": 0,
            "content_index": 0,
            "part": {"type": "output_text", "text": "", "annotations": []},
        },
        *(
            {
                "type": "response.output_text.delta",
                "sequence_number": number,
                "item_id": item_id,
                "output_index": 0,
                "content_index": 0,
                "delta": piece,
                "logprobs": [],
            }
            for number, piece in ((4, "A chain,\n"), (5, "Zürich's 北京."))
        ),
        {
            "type": "response.output_text.done",
            "sequence_number": 6,
            "item_id": item_id,
            "output_index": 0,
            "content_index": 0,
            "text": "A chain,\nZürich's 北京.",
            "logprobs": [],
        },
        {
            "type": "response.content_part.done",
            "sequence_number": 7,
            "item_id": item_id,
            "output_index": 0,
            "content_index": 0,
            "part": whole["content"][0],
        },
        {
            "type": "response.output_item.done",
            "sequence_number": 8,
            "output_index": 0,
            "item": whole,
        },
        {
            "type": "response.completed",
            "sequence_number": 9,
            "response": a_response(rid, [whole], created_at=int(clock.now.timestamp())),
        },
    ]
    assert response.text == "".join(
        f"event: {event['type']}\n"
        f"data: {json.dumps(event, separators=(',', ':'), ensure_ascii=False)}\n\n"
        for event in expected
    )
    [entry] = await ledger(db)
    assert (entry.reservation_id, entry.credits) == (rid, 17)


@pytest.mark.parametrize(
    ("script", "shaped"),
    [
        (
            (TextDelta("Let me look. "), ToolCall("call_1", "get_weather", {}), TextDelta("Done.")),
            [
                "output_item.added 0 message",
                "output_item.done 0 message",
                "output_item.added 1 function_call",
                "output_item.done 1 function_call",
                "output_item.added 2 message",
                "output_item.done 2 message",
            ],
        ),
        (
            (ToolCall("call_1", "get_weather", {}), ToolCall("call_2", "get_time", {})),
            [
                "output_item.added 0 function_call",
                "output_item.done 0 function_call",
                "output_item.added 1 function_call",
                "output_item.done 1 function_call",
            ],
        ),
        (
            (ReasoningDelta("Hm. "), TextDelta("One."), ReasoningDelta("Or two?")),
            [
                "output_item.added 0 reasoning",
                "output_item.done 0 reasoning",
                "output_item.added 1 message",
                "output_item.done 1 message",
                "output_item.added 2 reasoning",
                "output_item.done 2 reasoning",
            ],
        ),
    ],
    ids=["words, a call, words", "two calls", "a thought, words, a thought"],
)
async def test_each_run_of_one_kind_and_each_call_is_an_item_of_its_own(
    gateway: Gateway, lineup: Any, script: tuple[Any, ...], shaped: list[str]
) -> None:
    """An item ends before the next begins; the last response's output is the items in
    the order begun."""
    lineup.add("standard", *script, CALLS_DONE, thinking=True)
    opened = await gateway.opened(lineup.catalog())

    response = await respond(
        opened, asked_for(stream=True, tools=[WEATHER, CLOCK], reasoning={"effort": "low"})
    )

    events = events_of(response)
    assert [said for said in shape(events) if said.startswith("output_item")] == shaped
    done = [event["item"] for event in events if event["type"] == "response.output_item.done"]
    assert events[-1]["response"]["output"] == done


async def test_an_answer_of_no_piece_is_a_stream_of_three_events(
    gateway: Gateway, lineup: Any
) -> None:
    lineup.add("standard", Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=0)))
    opened = await gateway.opened(lineup.catalog())

    response = await respond(opened, asked_for(stream=True))

    events = events_of(response)
    assert shape(events) == ["created", "in_progress", "completed"]
    assert events[-1]["response"]["output"] == []


@pytest.mark.parametrize(
    ("then", "code", "said"),
    [
        (
            StreamInterruptedError("cut"),
            "server_error",
            "The answer broke off: nothing more of it came from the model's server. Try again"
            " in a moment.",
        ),
        (
            ContextOverflowError("too long"),
            "context_length_exceeded",
            the_gateway.TOO_LONG_AS_INPUT,
        ),
    ],
    ids=["a model that failed", "too long for its model"],
)
async def test_what_goes_wrong_after_the_first_piece_is_response_failed_and_nothing_after(
    gateway: Gateway, lineup: Any, then: Exception, code: str, said: str
) -> None:
    """Its `sequence_number` goes on from the stream's; its response `failed`, with no
    usage, the items that had ended, none for the one that was open, and the failure's
    words, with its code, or `server_error`. Never an event of type `error`."""
    lineup.add("standard", ReasoningDelta("Hm."), TextDelta("Half an "), then)
    opened = await gateway.opened(lineup.catalog())

    response = await respond(opened, asked_for(stream=True))

    events = events_of(response)
    last = events[-1]
    assert [event["sequence_number"] for event in events] == list(range(len(events)))
    assert last["type"] == "response.failed"
    assert "error" not in [event["type"] for event in events]
    failed = last["response"]
    assert (failed["status"], failed["usage"], failed["error"]) == (
        "failed",
        None,
        {"code": code, "message": said},
    )
    assert [item["type"] for item in failed["output"]] == ["reasoning"]
    assert shape(events)[-2] == "output_text.delta"


async def test_before_its_first_piece_a_streamed_response_is_its_status_and_its_json(
    gateway: Gateway, lineup: Any
) -> None:
    """A model that failed before anything: the 502 as a whole answer's, never a
    stream."""
    lineup.add("standard", StreamInterruptedError("cut"))
    opened = await gateway.opened(lineup.catalog())

    response = await respond(opened, asked_for(stream=True))

    assert (response.status_code, response.headers["content-type"]) == (502, JSON)
    assert response.json()["error"]["type"] == "server_error"


# --- The order, as a chat completion's ------------------------------------------------


@pytest.mark.parametrize("streamed", [False, True], ids=["whole", "streamed"])
async def test_a_conversation_too_long_for_the_model_is_said_of_its_input(
    gateway: Gateway, lineup: Any, streamed: bool
) -> None:
    """The 400 a chat completion says of its `messages`, in this form's words, with the
    member that holds a response's conversation as its `param`; and a chat completion's
    own beside it, as it was."""
    model = lineup.add("standard", ContextOverflowError("too long"))
    opened = await gateway.opened(lineup.catalog())

    response = await respond(opened, asked_for(stream=streamed))
    model.script = [ContextOverflowError("too long")]
    beside = await opened.asking(
        {"model": "standard", "messages": [{"role": "user", "content": "Hi"}]}
    )

    assert (response.status_code, beside.status_code) == (400, 400)
    assert response.json() == openais(
        the_gateway.TOO_LONG_AS_INPUT,
        kind="invalid_request_error",
        code="context_length_exceeded",
        param="input",
    )
    assert beside.json() == openais(
        the_gateway.TOO_LONG,
        kind="invalid_request_error",
        code="context_length_exceeded",
        param="messages",
    )


async def test_a_stand_in_names_itself_as_the_model_of_a_whole_response(
    gateway: Gateway, lineup: Any, server_ids: Any
) -> None:
    """Whoever wrote it: the model asked couldn't, before its first word."""
    lineup.add("deep", ProviderUnavailableError("busy"), then=["plain"])
    lineup.add("plain", TextDelta("From the stand-in."), DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await respond(opened, asked_for(model="deep"))

    assert response.status_code == 200, response.text
    answered = response.json()
    assert answered["id"] == f"resp_{server_ids.made[-1]}"
    assert answered["model"] == "plain"
    assert answered["output"][0]["content"][0]["text"] == "From the stand-in."


async def test_reasoning_and_tools_asked_of_a_model_that_cant_are_refused_in_this_forms_words(
    gateway: Gateway, lineup: Any
) -> None:
    lineup.add("standard", TextDelta("Never."), DONE, thinking=False, tools=False)
    opened = await gateway.opened(lineup.catalog())

    reasoning = await respond(opened, asked_for(reasoning={"effort": "high"}))
    tools = await respond(opened, asked_for(tools=[WEATHER]))

    assert reasoning.status_code == tools.status_code == 400
    assert reasoning.json() == openais(
        the_gateway.CANT_REASON_IN_A_RESPONSE,
        kind="invalid_request_error",
        code=None,
        param="reasoning.effort",
    )
    assert tools.json() == openais(
        the_gateway.CANT_CALL, kind="invalid_request_error", code=None, param="tools"
    )


@pytest.mark.parametrize("streamed", [False, True], ids=["whole", "streamed"])
async def test_a_call_required_and_not_made_is_the_502_with_param_tool_choice(
    gateway: Gateway, lineup: Any, streamed: bool
) -> None:
    lineup.add("standard", TextDelta("Hello."), DONE)
    opened = await gateway.opened(lineup.catalog())

    response = await respond(
        opened, asked_for(tools=[WEATHER], tool_choice="required", stream=streamed)
    )

    assert (response.status_code, response.headers["content-type"]) == (502, JSON)
    assert response.headers["x-should-retry"] == "false"
    assert response.json() == openais(
        f"{the_gateway.NOT_CALLED} {the_gateway.COUNTED}",
        kind="server_error",
        code=None,
        param="tool_choice",
    )


async def test_a_response_and_a_chat_completion_take_from_one_pace_each_refused_in_its_words(
    gateway: Gateway, lineup: Any
) -> None:
    """A pace of one a minute, and two keys of the account: a response then a chat
    completion, and a chat completion then a response. The second is refused either way,
    in its own words, with what the take left of the bucket, in OpenAI's names."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, key_requests_a_minute=1))
    second_key = await opened.made("Second")

    response_first = await respond(opened)
    completion_after = await asyncio.wait_for(opened.asking(), PATIENCE_S)
    completion_first = await asyncio.wait_for(opened.asking(key=second_key), PATIENCE_S)
    response_after = await respond(opened, key=second_key)

    assert (response_first.status_code, completion_first.status_code) == (200, 200)
    assert (completion_after.status_code, response_after.status_code) == (429, 429)
    assert completion_after.json() == openais(
        too_fast("chat completion"), kind="rate_limit_error", code="rate_limit_exceeded"
    )
    assert response_after.json() == openais(
        too_fast("response"), kind="rate_limit_error", code="rate_limit_exceeded"
    )
    assert pace_headers(response_first) == {
        "x-ratelimit-limit-requests": "1",
        "x-ratelimit-remaining-requests": "0",
        "x-ratelimit-reset-requests": "1m0s",
    }
    assert pace_headers(response_after)["x-ratelimit-remaining-requests"] == "0"


async def test_a_response_and_a_chat_completion_take_from_one_number_under_way(
    gateway: Gateway, lineup: Any
) -> None:
    """One at once: while a response is under way, streamed, a chat completion is refused,
    and while a chat completion is, a response, each in its own words, with no wait."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Fine "), hold, TextDelta("now."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, key_answers_at_once=1))

    under_way = responding(opened, asked_for(stream=True))
    try:
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        completion_refused = await asyncio.wait_for(opened.asking(), PATIENCE_S)
    finally:
        hold.set()
    first = await asyncio.wait_for(under_way, PATIENCE_S)
    another = asyncio.Event()
    model.script = [another, TextDelta("Fine."), DONE]
    under_way = opened.asking()
    try:
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        response_refused = await respond(opened)
    finally:
        another.set()
    second = await asyncio.wait_for(under_way, PATIENCE_S)

    assert (first.status_code, second.status_code) == (200, 200)
    assert (completion_refused.status_code, response_refused.status_code) == (429, 429)
    assert "retry-after" not in response_refused.headers
    assert completion_refused.json() == openais(
        too_many("chat completions"), kind="rate_limit_error", code="rate_limit_exceeded"
    )
    assert response_refused.json() == openais(
        too_many("responses"), kind="rate_limit_error", code="rate_limit_exceeded"
    )


async def test_a_whole_response_a_stream_and_a_refusal_say_the_pace_and_the_usage(
    gateway: Gateway, lineup: Any
) -> None:
    """In OpenAI's three names of the pace, and Actio's of the usage: a whole response
    its cost too, a stream none, and a refusal past the hold, the usage limit's, the
    windows as they stand. A credit a token: the session holds two answers of 17 and not
    the hold of a third, its guessed question and its longest answer, 5."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    hold = prompt_tokens([User("Name a bike part.")]) + 5
    session = 2 * 17 + hold - 1
    opened = await gateway.opened(
        catalog,
        plans=gateway.plans(
            catalog, key_requests_a_minute=3, session_credits=session, week_credits=10**6
        ),
    )

    whole = await respond(opened, asked_for(max_output_tokens=5))
    streamed = await respond(opened, asked_for(stream=True, max_output_tokens=5))
    refused = await respond(opened, asked_for(max_output_tokens=5))

    assert [r.status_code for r in (whole, streamed, refused)] == [200, 200, 429]
    for said, left in ((whole, "2"), (streamed, "1"), (refused, "0")):
        assert pace_headers(said)["x-ratelimit-remaining-requests"] == left
        assert not [name for name in said.headers if name.startswith("anthropic-")]
        assert said.headers["x-usage-session-limit"] == str(session)
    assert whole.headers["x-usage-cost"] == "17"
    assert "x-usage-cost" not in streamed.headers
    assert "x-usage-cost" not in refused.headers
    assert refused.json()["error"]["code"] == "insufficient_quota"


async def test_its_errors_are_openais_its_id_said_and_its_route_counted(
    gateway: Gateway, lineup: Any, server_ids: Any
) -> None:
    """Without a key, the 401 in OpenAI's form; a model nobody offers, its 404 with
    `model_not_found`; each with `x-request-id`, never `request-id`; and `GET /metrics`
    counts each by the route's own path."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())

    no_key = await opened.program.post(RESPONSES, json=asked_for())
    nobodys = await respond(opened, asked_for(model="MARKER"))
    answered = await respond(opened)
    said = await counted(opened.program)

    assert no_key.status_code == 401
    assert no_key.json()["error"]["code"] == "invalid_api_key"
    assert nobodys.status_code == 404
    assert nobodys.json() == openais(
        the_gateway.NO_SUCH_MODEL, kind="invalid_request_error", code="model_not_found"
    )
    for each in (no_key, nobodys, answered):
        assert each.headers["x-request-id"] in {str(made) for made in server_ids.made}
        assert "request-id" not in each.headers
    assert {
        status: said.requests.get(("POST", RESPONSES, status)) for status in ("401", "404", "200")
    } == {"401": 1, "404": 1, "200": 1}


async def test_a_request_no_model_has_room_for_meets_its_providers_429_once_and_is_then_refused(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    budgets: Budgets,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The case seen with Codex at Groq: a lone model whose minute takes fewer tokens
    than the request by Actio's guess. The first request is answered, and its count
    takes the whole minute. The second meets the provider's 429, which names 49 s, and is
    answered 503, as before. The third, the same request 10 s later, is refused for now,
    in this form's error, for what is left of the provider's wait, though the count's,
    read from the bucket, is the longer; the model is never sent it, and the line says
    the provider's wait by the request's id."""
    model = lineup.add(
        "standard", TextDelta("Fine."), DONE, tokens_a_minute=5, budget={"tokens_a_minute": 5}
    )
    catalog = lineup.catalog()
    [bucket] = catalog.get("standard").budget.buckets
    opened = await gateway.opened(catalog)

    answered = await respond(opened)
    model.script = [RateLimitedError("429: slow down", retry_after_s=49)]
    met = await respond(opened)
    clock.advance(seconds=10)
    [by_count] = await budgets.look((bucket, bucket.size), now=clock.now)
    refused = await respond(opened)

    # What the test rests on: no room, and the count's wait longer than the provider's.
    assert prompt_tokens([User("Name a bike part.")]) > 5
    assert by_count > timedelta(seconds=39)
    assert (answered.status_code, met.status_code) == (200, 503)
    assert refused.status_code == 429
    assert refused.headers["retry-after"] == "39"
    assert "x-should-retry" not in refused.headers
    assert refused.json() == openais(
        "This model can't take this request right now: this installation has reached a"
        " limit of its models' providers. Try again in 39 seconds.",
        kind="rate_limit_error",
        code="rate_limit_exceeded",
    )
    assert len(model.requests) == 2
    request_id = uuid.UUID(refused.headers["x-request-id"])
    assert told(caplog, request_id) == [
        f"request {request_id}: no model has budget left for the request, which is refused"
        " for about 39 s: standard for about 39 s (its provider's own wait)"
    ]


# --- The recorded streams' grammar ----------------------------------------------------

RECORDED = Path(__file__).parent / "fixtures" / "gateway"
"""Recorded by `test_gateway_fixtures.py`."""

LAST = {"response.completed", "response.incomplete", "response.failed"}
"""The three kinds of a stream's last event."""


def read_recorded(path: Path) -> list[dict[str, Any]]:
    """The events of a recorded stream, each its `data:` line's JSON, its `event:` line
    saying the same type."""
    events: list[dict[str, Any]] = []
    for each in path.read_text().removesuffix("\n\n").split("\n\n"):
        named, data = each.split("\n")
        made: dict[str, Any] = json.loads(data.removeprefix("data: "))
        assert named == f"event: {made['type']}", path.name
        events.append(made)
    return events


@pytest.mark.parametrize("path", sorted(RECORDED.glob("response*.sse")), ids=lambda path: path.name)
def test_every_recorded_stream_holds_to_its_forms_grammar(path: Path) -> None:
    """Read by a reader of this test's own, apart from the writer: `sequence_number` 0,
    1, 2 … to the last event; the response at the start twice; every item begun ended, in
    that order, before the next begins, but for one a failure cut; `output_index`
    counting the items from 0; each event of an item naming the item's id and place; the
    texts of an item's deltas joined, its `done`'s text, its part's and its item's; and
    exactly one last event, of the three kinds, whose response's output is the ended
    items in order."""
    events = read_recorded(path)

    assert [event["sequence_number"] for event in events] == list(range(len(events)))
    assert [event["type"] for event in events[:2]] == ["response.created", "response.in_progress"]
    assert [event["type"] for event in events if event["type"] in LAST] == [events[-1]["type"]]
    ended: list[dict[str, Any]] = []
    open_item: dict[str, Any] | None = None
    deltas: list[str] = []
    for event in events[2:-1]:
        kind = event["type"]
        if kind == "response.output_item.added":
            assert open_item is None, path.name
            assert event["output_index"] == len(ended), path.name
            open_item, deltas = event["item"], []
            continue
        assert open_item is not None, (path.name, kind)
        assert event["output_index"] == len(ended), path.name
        if kind == "response.output_item.done":
            item = event["item"]
            assert item["id"] == open_item["id"], path.name
            joined = "".join(deltas)
            said = (
                item["arguments"] if item["type"] == "function_call" else item["content"][0]["text"]
            )
            assert said == joined, path.name
            ended.append(item)
            open_item = None
            continue
        assert event["item_id"] == open_item["id"], path.name
        if kind.endswith(".delta"):
            deltas.append(event["delta"])
        elif kind == "response.content_part.done":
            assert event["part"]["text"] == "".join(deltas), path.name
        elif kind.endswith(".done"):
            done = event["arguments"] if "arguments" in event else event["text"]
            assert done == "".join(deltas), path.name
    last = events[-1]
    if last["type"] != "response.failed":
        assert open_item is None, path.name
    assert last["response"]["output"] == ended, path.name
