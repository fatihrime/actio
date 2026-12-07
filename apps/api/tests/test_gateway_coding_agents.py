"""What the coding agents that speak OpenAI's API send the gateway, held to what it does
with it (ADR 0035, revision "Aider, Continue and Cline were run through the gateway, and
Codex speaks another API", and ADR 0052, revision "Codex was run through the gateway by
a recipe, and the form was asked of the cloud models"): the recipes in
`docs/guides/coding-agents.md` rest on these.

The files in `fixtures/gateway/coding_agents/` are requests that Aider 0.86.2, Continue's
command-line tool 1.5.47, Cline's command-line tool 3.0.76, and Codex 0.144.5 and 0.174.0
sent on 2026-12-07, each as it was recorded between the agent and the gateway, and tidied
by a script kept outside the repository: a sentence that says what it is, the agent and
its version, its method, its path and its query, those of the headers `accept`,
`user-agent` and `originator` it sent, no credential, and its body, in which every message
of the role `system`, and of the role `developer` among Codex's `input`, every message of
Aider's, every `instructions`, every `description` and every thought sent back, a chat
completion's `reasoning_content` and every text of an item of type `reasoning` among
Codex's `input`, is `<N characters>`, whatever its length, and so is every other string
over 60 characters;
this machine's paths are `/work` and `/home/someone`, the ids of an installation and of a
session a stand-in UUID, and a thought's signature a stand-in of its own, numbered in its
request's order; a call's `arguments` were tidied inside, and written as compact JSON
again. No text of an agent's prompts is in them. They are replaced when a new version of
an agent is looked at, never edited by hand, and nothing of the repository records them
again.

Each is sent to the app in process as it was recorded, its method, its path with its
query, its headers and its body, with the test's key as `Authorization: Bearer`. Nine are
chat completions, each answered by the model it names, streamed or whole as it asks, and
the scripted model is held to what it was asked with. Eight are Codex's, of OpenAI's
Responses API, which the gateway answers (ADR 0052): the first of Codex as it ships,
which offers tools that aren't functions, refused by name at the first; and seven with
the recipe's settings, five of Codex 0.144.5's and two of 0.174.0's, each answered as a
response, streamed, by the model it names, and the scripted model held to what it was
asked with. The words of each refusal are the code's own, never a copy of them.

The models are scripted (`lineup`): `standard` as the shipped local model is sized, and
`gemini-lite` as the cloud example's, which is sent the thoughts' signatures. The app
reads the time from the test's `clock`, which only the test moves. Every request has a
time limit.

No key is written in this file: each is made when the test runs, through the routes."""

import asyncio
import json
import re
from collections.abc import Mapping
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest
from apps.api.tests import test_messages_api
from apps.api.tests.test_gateway_api import (
    CALLS_DONE,
    COMPLETIONS,
    DEV,
    DONE,
    JSON,
    PATIENCE_S,
    Gateway,
    Opened,
    bearer,
    chunk,
    completion,
    events_of,
    joined,
    ledger,
    openais,
)
from apps.api.tests.test_gateway_pace_api import openais_pace, pace_headers
from apps.api.tests.test_messages_claude_code import members_named, strings_in
from apps.api.tests.test_responses_api import RESPONSES, a_response, call_item, shape, words_item
from sqlalchemy.ext.asyncio import AsyncSession

from actio.api import gateway as the_gateway
from actio.api import responses_format
from actio.core.settings import Settings
from actio_llm import Assistant, System, TextDelta, ToolCall, ToolResult, User

pytestmark = pytest.mark.anyio

RECORDED = Path(__file__).parent / "fixtures" / "gateway" / "coding_agents"
"""The requests the agents sent, one a file."""

AGENTS = {
    "aider": ("Aider", "0.86.2"),
    "continue": ("Continue CLI", "1.5.47"),
    "cline": ("Cline CLI", "3.0.76"),
    "codex": ("Codex CLI", "0.144.5"),
    "codex174": ("Codex CLI", "0.174.0"),
}
"""The agent and the version each file was recorded from, by the first word of its
name."""

LONGEST = {"standard": 4_096, "gemini-lite": 8_192}
"""The longest answer of each model of the lineup, as the shipped models file and the
cloud example state them."""

STREAMED = {
    "aider_edit": "standard",
    "continue_first": "standard",
    "continue_loop": "standard",
    "continue_loop_signed": "gemini-lite",
    "cline_first": "standard",
    "cline_loop": "gemini-lite",
    "cline_loop_thought": "standard",
}
"""The chat completions asked with `stream: true`, each with the model it names."""

WHOLE = {"aider_commit": "standard", "continue_title": "standard"}
"""The chat completions asked whole, each with the model it names."""

ELSEWHERE = "codex_first"
"""Codex's request as it ships, of OpenAI's Responses API, which offers tools that aren't
functions."""

RESPONDED = {
    "codex_recipe_first": "standard",
    "codex_loop": "standard",
    "codex_loop_thought": "standard",
    "codex_loop_unsigned": "gemini-lite",
    "codex_summary": "standard",
    "codex174_first": "standard",
    "codex174_loop": "standard",
}
"""Codex's requests with the recipe's settings, of OpenAI's Responses API, each asked with
`stream: true`, with the model it names."""

ANSWER = "Hi."
"""What each model of the lineup answers, in one piece of words."""

COUNTED = {
    "prompt_tokens": 12,
    "completion_tokens": 5,
    "total_tokens": 17,
    "prompt_tokens_details": {"cached_tokens": 0},
}
"""The tokens counted for each answer, as a chat completion says them: what `DONE` says,
its provider's count."""

TIDIED = re.compile(r"<\d+ characters>")
"""A text the script took out, by its length."""

CREDENTIALS = {"authorization", "x-api-key", "cookie"}
"""The headers that carry a credential, which no file holds."""

AN_AGENTS_WORDS = ("description", "instructions", "reasoning_content")
"""The members whose text is an agent's own words, or a thought written for it, wherever a
body holds one: a tool's `description` and its schema's, Codex's `instructions`, and the
thought Cline sends back. Each is a stand-in, whatever its length."""

INSTRUCTED_BY = {"system", "developer"}
"""The roles whose messages are an agent's instructions: `developer` is the role Codex
gives them among its `input`."""


@pytest.fixture
def gateway(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> Gateway:
    """The chat completions' tests' apps (`test_gateway_api.Gateway`), on this test's
    database, its clock, its ids and its plans."""
    assert migrated == settings.database_url.get_secret_value()
    return Gateway(start_app, settings, plans_with, db)


def recorded(name: str) -> dict[str, Any]:
    """The request in the file `name`, as the file has it."""
    loaded: dict[str, Any] = json.loads((RECORDED / f"{name}.json").read_text())
    return loaded


async def sent(opened: Opened, request: Mapping[str, Any], *, body: Any = None) -> httpx.Response:
    """`request` sent as the agent sent it: its method, its path with its query, its
    headers and its body, or `body` in its place, with the account's key as a bearer, as
    each agent sends the key it is given."""
    query = request["query"]
    return await asyncio.wait_for(
        opened.program.request(
            request["method"],
            f"{request['path']}?{query}" if query else request["path"],
            json=request["body"] if body is None else body,
            headers=request["headers"] | bearer(opened.key),
        ),
        PATIENCE_S,
    )


def models(lineup: Any, *, reasons: bool = True) -> dict[str, Any]:
    """The two models the recorded requests name, each answering in words: `standard`,
    with the shipped local model's window and longest answer, which can reason unless
    `reasons` says otherwise; and `gemini-lite`, with the cloud example's, which can
    reason and is sent the thoughts' signatures of earlier calls."""
    return {
        "standard": lineup.add(
            "standard",
            TextDelta(ANSWER),
            DONE,
            context_window=8_192,
            max_output_tokens=LONGEST["standard"],
            thinking=reasons,
        ),
        "gemini-lite": lineup.add(
            "gemini-lite",
            TextDelta(ANSWER),
            DONE,
            context_window=1_048_576,
            max_output_tokens=LONGEST["gemini-lite"],
            thinking=True,
            thought_signatures=True,
        ),
    }


async def asked(gateway: Gateway, lineup: Any, name: str) -> tuple[httpx.Response, Any]:
    """The request in the file `name` sent to the lineup's two models, and the one it
    names, which a test reads what it was asked with from."""
    named = models(lineup)
    opened = await gateway.opened(lineup.catalog())
    request = recorded(name)
    return await sent(opened, request), named[request["body"]["model"]]


def signatures_sent(name: str) -> list[str]:
    """The thought's signature each earlier call of the request in the file `name` came
    back with, in their order, empty for none: read from the file as it is, apart from
    the gateway's own reading."""
    return [
        ((call.get("extra_content") or {}).get("google") or {}).get("thought_signature") or ""
        for message in recorded(name)["body"]["messages"]
        if message["role"] == "assistant"
        for call in message.get("tool_calls") or []
    ]


def signatures_asked(asked_with: Any) -> list[str]:
    """The signature of each earlier call a model was asked with, in their order."""
    return [
        call.signature
        for message in asked_with.messages
        if isinstance(message, Assistant)
        for call in message.tool_calls
    ]


def signatures_sent_in_input(name: str) -> list[str]:
    """The thought's signature each earlier call of the response's request in the file
    `name` came back with, an item of its `input`, in their order, empty for none: read
    from the file as it is, apart from the gateway's own reading, as `signatures_sent`
    reads a chat completion's."""
    return [
        ((item.get("extra_content") or {}).get("google") or {}).get("thought_signature") or ""
        for item in recorded(name)["body"]["input"]
        if item.get("type") == "function_call"
    ]


def items_of(name: str, kind: str) -> list[dict[str, Any]]:
    """The items of type `kind` of the response's request in the file `name`, in their
    order."""
    return [item for item in recorded(name)["body"]["input"] if item.get("type") == kind]


def ran(call_id: str, command: str) -> ToolCall:
    """A call of Codex's function `exec_command`, which runs `command`: as an earlier
    answer made it, or as a scripted model makes one."""
    return ToolCall(call_id, "exec_command", {"cmd": command})


def words_of(response: httpx.Response) -> str:
    """What the deltas of words of a streamed response add up to."""
    return "".join(
        event["delta"]
        for event in test_messages_api.events_of(response)
        if event["type"] == "response.output_text.delta"
    )


# --- What is answered -----------------------------------------------------------------


@pytest.mark.parametrize("name", STREAMED)
async def test_what_an_agent_asks_as_a_stream_is_streamed_by_the_model_it_names(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any, name: str
) -> None:
    """In OpenAI's chunks, every one naming the model the request names, and nothing
    asked of the other. A request that asks for its usage, `stream_options.include_usage`,
    has `usage` in every chunk, and after the last one more, with no choice, that holds
    the tokens counted; Aider's, which doesn't ask, has no chunk with `usage`."""
    named = models(lineup)
    opened = await gateway.opened(lineup.catalog())
    request = recorded(name)
    assert (request["method"], request["path"]) == ("POST", COMPLETIONS)
    assert request["body"]["stream"] is True
    with_usage = (request["body"].get("stream_options") or {}).get("include_usage") is True
    assert with_usage is (name != "aider_edit")

    response = await sent(opened, request)

    assert response.status_code == 200, response.text
    model = STREAMED[name]
    request_id = server_ids.made[-1]
    usage: dict[str, Any] = {"usage": None} if with_usage else {}
    of = partial(chunk, request_id, clock.now, model=model)
    assert events_of(response) == [
        of({"role": "assistant", "content": ""}, **usage),
        of({"content": ANSWER}, **usage),
        of({}, finish_reason="stop", **usage),
        *([of(None, usage=COUNTED)] if with_usage else []),
        "[DONE]",
    ]
    assert len(named[model].requests) == 1
    [other] = set(named) - {model}
    assert named[other].requests == []


@pytest.mark.parametrize("name", WHOLE)
async def test_what_an_agent_asks_whole_is_answered_whole_by_the_model_it_names(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any, name: str
) -> None:
    """A chat completion, whole, named by the model the request names, and nothing asked
    of the other."""
    named = models(lineup)
    opened = await gateway.opened(lineup.catalog())
    request = recorded(name)
    assert (request["method"], request["path"]) == ("POST", COMPLETIONS)
    assert request["body"].get("stream") in (None, False)

    response = await sent(opened, request)

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == JSON
    model = WHOLE[name]
    assert response.json() == completion(
        server_ids.made[-1], created=clock.now, content=ANSWER, read=12, written=5, model=model
    )
    assert len(named[model].requests) == 1
    [other] = set(named) - {model}
    assert named[other].requests == []


async def test_aiders_edit_asks_with_temperature_0_no_tools_and_its_ten_messages_in_order(
    gateway: Gateway, lineup: Any
) -> None:
    """`aider --message … calc.py`: Aider offers no tools, and its instructions and its
    own examples are messages, a `system`, then `user` and `assistant` in turn, the last
    `user` with the file. The model is sent each with its text, in its role and order."""
    response, model = await asked(gateway, lineup, "aider_edit")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.temperature == 0
    assert request.tools == ()
    assert request.messages == [
        System("<1155 characters>"),
        User("<37 characters>"),
        Assistant("<201 characters>"),
        User("<100 characters>"),
        Assistant("<3 characters>"),
        User("<237 characters>"),
        Assistant("<58 characters>"),
        User("<267 characters>"),
        Assistant("<49 characters>"),
        User("<893 characters>"),
    ]


async def test_aiders_commit_message_is_asked_whole_with_temperature_0(
    gateway: Gateway, lineup: Any
) -> None:
    """The request for the commit's message, after the edit: not streamed, its
    instructions and the change."""
    response, model = await asked(gateway, lineup, "aider_commit")

    assert response.status_code == 200, response.text
    assert response.json()["object"] == "chat.completion"
    [request] = model.requests
    assert request.temperature == 0
    assert request.tools == ()
    assert request.messages == [System("<739 characters>"), User("<298 characters>")]


async def test_continues_first_request_offers_its_eleven_tools_in_their_order(
    gateway: Gateway, lineup: Any
) -> None:
    """`cn -p … --allow Edit --allow Write`: every tool the file offers, by its name, its
    description and its schema, in the file's order; and its instructions and the
    prompt."""
    tools = [tool["function"] for tool in recorded("continue_first")["body"]["tools"]]
    assert len(tools) == 11

    response, model = await asked(gateway, lineup, "continue_first")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert [(tool.name, tool.description, tool.parameters) for tool in request.tools] == [
        (tool["name"], tool["description"], tool["parameters"]) for tool in tools
    ]
    assert request.messages == [System("<1331 characters>"), User("<145 characters>")]


async def test_continues_last_request_of_a_task_sends_three_calls_and_their_results(
    gateway: Gateway, lineup: Any
) -> None:
    """On the shipped local model: each earlier answer with its call, by its id, its name
    and its arguments, two of them with `content` `""` and one with words beside its
    call; and each result, a message of the role `tool`, named by its call."""
    response, model = await asked(gateway, lineup, "continue_loop")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.messages == [
        System("<1331 characters>"),
        User("<145 characters>"),
        Assistant(tool_calls=(ToolCall("call_nkjwcmmq", "Read", {"filepath": "calc.py"}),)),
        ToolResult(
            "call_nkjwcmmq", "Read", "Content of calc.py:\ndef add(a, b):\n    return a - b\n"
        ),
        Assistant(
            "<82 characters>",
            tool_calls=(
                ToolCall(
                    "call_krsc7hdt",
                    "Edit",
                    {
                        "file_path": "calc.py",
                        "old_string": "def add(a, b):\n    return a - b",
                        "new_string": "def add(a, b):\n    return a + b",
                    },
                ),
            ),
        ),
        ToolResult("call_krsc7hdt", "Edit", "<521 characters>"),
        Assistant(
            tool_calls=(
                ToolCall(
                    "call_lj20kcfu",
                    "Bash",
                    {"command": "python3 -c 'import calc; print(calc.add(2, 3))'"},
                ),
            )
        ),
        ToolResult("call_lj20kcfu", "Bash", "5\n"),
    ]


async def test_continue_sends_each_call_back_with_its_signature_to_a_model_that_wants_it(
    gateway: Gateway, lineup: Any
) -> None:
    """On the cloud example's model, whose server signs its calls: Continue sends each
    earlier call back with what the answer gave beside it, and the model that is sent the
    thoughts' signatures is asked with four calls, each with the signature the file gives
    it, and their results. The file gives each call a signature of its own, or this test
    would hold nothing of them, or not which call got which."""
    signed = signatures_sent("continue_loop_signed")
    assert len(set(signed)) == 4  # each call its own
    assert all(signed)
    listed, read, written, ran = signed

    response, model = await asked(gateway, lineup, "continue_loop_signed")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.messages == [
        System("<1333 characters>"),
        User("<145 characters>"),
        Assistant(
            tool_calls=(ToolCall("call_3570403771484568111", "List", {"dirpath": "."}, listed),)
        ),
        ToolResult("call_3570403771484568111", "List", "Files in /work:\ncalc.py (file, 32 bytes)"),
        Assistant(
            tool_calls=(ToolCall("call_266376551468519309", "Read", {"filepath": "calc.py"}, read),)
        ),
        ToolResult(
            "call_266376551468519309",
            "Read",
            "Content of calc.py:\ndef add(a, b):\n    return a - b\n",
        ),
        Assistant(
            tool_calls=(
                ToolCall(
                    "call_2019437511281089671",
                    "Write",
                    {"filepath": "calc.py", "content": "def add(a, b):\n    return a + b\n"},
                    written,
                ),
            )
        ),
        ToolResult("call_2019437511281089671", "Write", "<217 characters>"),
        Assistant(
            tool_calls=(
                ToolCall(
                    "call_7475779289430122485",
                    "Bash",
                    {"command": "python3 -c 'import calc; print(calc.add(2, 3))'"},
                    ran,
                ),
            )
        ),
        ToolResult("call_7475779289430122485", "Bash", "5\n"),
    ]


async def test_continues_title_is_asked_whole_of_16_tokens_at_the_most_and_no_tool(
    gateway: Gateway, lineup: Any
) -> None:
    """A typed session's title: `stream: false` and `max_tokens: 16`, one question. The
    model is asked for no more than the 16 tokens, and offered no tool."""
    body = recorded("continue_title")["body"]
    assert (body["stream"], body["max_tokens"]) == (False, 16)

    response, model = await asked(gateway, lineup, "continue_title")

    assert response.status_code == 200, response.text
    assert response.json()["object"] == "chat.completion"
    [request] = model.requests
    assert request.max_output_tokens == 16
    assert request.tools == ()
    assert request.messages == [User("<316 characters>")]


async def test_clines_first_request_offers_four_tools_and_requires_no_call(
    gateway: Gateway, lineup: Any
) -> None:
    """`cline "…"`: four tools, and `tool_choice` `"auto"`, which leaves it to the model
    whether to call one; its instructions, the prompt, and a second `user` message of
    Cline's own, in that order."""
    assert recorded("cline_first")["body"]["tool_choice"] == "auto"

    response, model = await asked(gateway, lineup, "cline_first")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert [tool.name for tool in request.tools] == [
        "read_files",
        "run_commands",
        "editor",
        "submit_and_exit",
    ]
    assert request.must_call is None
    assert request.messages == [
        System("<4573 characters>"),
        User("<145 characters>"),
        User("<227 characters>"),
    ]


async def test_cline_sends_each_call_back_unsigned_to_a_model_that_wants_signatures(
    gateway: Gateway, lineup: Any
) -> None:
    """On the cloud example's model, whose server signs its calls: Cline sends each
    earlier call back by its own members alone, with `content` `null`, without what the
    answer gave beside it. The model that is sent the thoughts' signatures is asked with
    the four calls, by their ids, names and arguments, none with a signature, and their
    results. Its client sends such a call with a stand-in (ADR 0038)."""
    assert signatures_sent("cline_loop") == ["", "", "", ""]

    response, model = await asked(gateway, lineup, "cline_loop")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.messages == [
        System("<4581 characters>"),
        User("<145 characters>"),
        User("<227 characters>"),
        Assistant(
            tool_calls=(
                ToolCall(
                    "call_7239999939429849588",
                    "run_commands",
                    {"commands": ["pwd; ls -la; find . -type f"]},
                ),
            )
        ),
        ToolResult("call_7239999939429849588", "run_commands", "<332 characters>"),
        Assistant(
            tool_calls=(
                ToolCall(
                    "call_17363504066645366131",
                    "read_files",
                    {"files": [{"path": "/work/calc.py", "end_line": None, "start_line": None}]},
                ),
            )
        ),
        ToolResult("call_17363504066645366131", "read_files", "<174 characters>"),
        Assistant(
            tool_calls=(
                ToolCall(
                    "call_5529972680272836406",
                    "editor",
                    {
                        "path": "/work/calc.py",
                        "old_text": "def add(a, b):\n    return a - b",
                        "new_text": "def add(a, b):\n    return a + b\n",
                    },
                ),
            )
        ),
        ToolResult("call_5529972680272836406", "editor", "<301 characters>"),
        Assistant(
            tool_calls=(
                ToolCall(
                    "call_4310455639749399174",
                    "run_commands",
                    {"commands": ["python3 -c 'import calc; print(calc.add(2, 3))'"]},
                ),
            )
        ),
        ToolResult("call_4310455639749399174", "run_commands", "<91 characters>"),
    ]
    assert signatures_asked(request) == ["", "", "", ""]


async def test_cline_asks_a_model_to_reason_and_its_thoughts_sent_back_are_passed_over(
    gateway: Gateway, lineup: Any
) -> None:
    """`cline --thinking medium "…"`: `reasoning_effort` asks the model to reason. Each
    earlier answer comes back with `content` `null`, its thought as `reasoning_content`
    and its call: the model is sent each as its call alone, and nothing of a thought."""
    body = recorded("cline_loop_thought")["body"]
    assert body["reasoning_effort"] == "medium"
    earlier = [message for message in body["messages"] if message["role"] == "assistant"]
    assert len(earlier) == 2
    assert all(message["content"] is None for message in earlier)
    assert all(message["reasoning_content"] for message in earlier)

    response, model = await asked(gateway, lineup, "cline_loop_thought")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.thinking is True
    assert request.messages == [
        System("<4574 characters>"),
        User("calc.py has a bug: add should add its two numbers. Fix it."),
        User("<227 characters>"),
        Assistant(tool_calls=(ToolCall("call_431cm72e", "read_files", {"files": ["calc.py"]}),)),
        ToolResult("call_431cm72e", "read_files", "<88 characters>"),
        Assistant(
            tool_calls=(
                ToolCall(
                    "call_nqtrey09",
                    "editor",
                    {
                        "path": "/work/calc.py",
                        "old_text": "    return a - b",
                        "new_text": "    return a + b",
                    },
                ),
            )
        ),
        ToolResult("call_nqtrey09", "editor", "<281 characters>"),
    ]


async def test_reasoning_cline_asks_of_a_model_that_cant_is_refused_and_taken_left_out(
    gateway: Gateway, lineup: Any
) -> None:
    """With `--thinking`, Cline asks every request with `reasoning_effort`: refused for a
    model that can't reason, 400 with that `param`; and the same request without it is
    answered, the model told nothing of reasoning."""
    named = models(lineup, reasons=False)
    opened = await gateway.opened(lineup.catalog())
    request = recorded("cline_loop_thought")
    without = {
        member: value for member, value in request["body"].items() if member != "reasoning_effort"
    }

    refused = await sent(opened, request)
    answered = await sent(opened, request, body=without)

    assert refused.status_code == 400
    assert refused.headers["content-type"] == JSON
    assert refused.json() == openais(the_gateway.CANT_REASON, code=None, param="reasoning_effort")
    assert answered.status_code == 200, answered.text
    assert joined(events_of(answered), "content") == ANSWER
    assert [asked_with.thinking for asked_with in named["standard"].requests] == [None]


# --- Codex, by the recipe -------------------------------------------------------------


@pytest.mark.parametrize("name", RESPONDED)
async def test_what_codex_asks_by_the_recipe_is_a_response_streamed_by_the_model_it_names(
    gateway: Gateway, lineup: Any, clock: Any, server_ids: Any, name: str
) -> None:
    """In the Responses API's events, in their order: the response begun, twice; the one
    item of words, its part, its delta, and their ends; and `response.completed`, with the
    response whole, named by the model the request names, and saying the request's
    `parallel_tool_calls`, `tool_choice` and functions as it said them. Nothing is asked
    of the other model."""
    named = models(lineup)
    opened = await gateway.opened(lineup.catalog())
    request = recorded(name)
    body = request["body"]
    assert (request["method"], request["path"]) == ("POST", RESPONSES)
    assert body["stream"] is True

    response = await sent(opened, request)

    assert response.status_code == 200, response.text
    model = RESPONDED[name]
    request_id = server_ids.made[-1]
    events = test_messages_api.events_of(response)
    assert shape(events) == [
        "created",
        "in_progress",
        "output_item.added 0 message",
        "content_part.added",
        "output_text.delta",
        "output_text.done",
        "content_part.done",
        "output_item.done 0 message",
        "completed",
    ]
    assert events[-1]["response"] == a_response(
        request_id,
        [words_item(request_id, 0, ANSWER)],
        created_at=int(clock.now.timestamp()),
        model=model,
        parallel_tool_calls=body["parallel_tool_calls"],
        tool_choice=body["tool_choice"],
        tools=body["tools"],
    )
    assert len(named[model].requests) == 1
    [other] = set(named) - {model}
    assert named[other].requests == []


async def test_codexs_first_request_offers_the_recipes_five_functions_and_asks_no_reasoning(
    gateway: Gateway, lineup: Any
) -> None:
    """`codex exec --profile actio …` on the shipped local model: the five functions the
    recipe leaves Codex, each by its name, its description and its parameters, in the
    file's order; the recipe's instructions first, then Codex's own `developer` message,
    a `System` at its place, its two parts joined by a line break, then its two `user`
    messages; no reasoning asked, as `reasoning` `null` asks none, and no call required,
    as `tool_choice` `"auto"` requires none."""
    body = recorded("codex_recipe_first")["body"]
    tools = body["tools"]
    assert [(tool["type"], tool["name"]) for tool in tools] == [
        ("function", "exec_command"),
        ("function", "write_stdin"),
        ("function", "update_plan"),
        ("function", "request_user_input"),
        ("function", "view_image"),
    ]
    assert (body["reasoning"], body["tool_choice"]) == (None, "auto")

    response, model = await asked(gateway, lineup, "codex_recipe_first")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert [(tool.name, tool.description, tool.parameters) for tool in request.tools] == [
        (tool["name"], tool["description"], tool["parameters"]) for tool in tools
    ]
    assert request.messages == [
        System("<366 characters>"),
        System("<571 characters>\n<1121 characters>"),
        User("<1186 characters>"),
        User("<145 characters>"),
    ]
    assert request.thinking is False
    assert request.must_call is None


async def test_codexs_last_request_of_the_task_sends_its_calls_back_with_their_results(
    gateway: Gateway, lineup: Any
) -> None:
    """On the shipped local model: each earlier call an item of its own, by its
    `call_id`, its name and its arguments, then its result, named by its call; a call with
    nothing before it an answer of no words; and an answer's words, an assistant's
    `message`, on the `Assistant` of the call after them, which is that answer's."""
    response, model = await asked(gateway, lineup, "codex_loop")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.messages == [
        System("<366 characters>"),
        System("<571 characters>\n<1121 characters>"),
        User("<1186 characters>"),
        User("<145 characters>"),
        Assistant(tool_calls=(ran("call_zlhe5sdy", "cat calc.py"),)),
        ToolResult("call_zlhe5sdy", "exec_command", "<134 characters>"),
        Assistant(
            "<121 characters>",
            tool_calls=(
                ran(
                    "call_zt1phx8m",
                    "cat > calc.py << 'EOF'\ndef add(a, b):\n    return a + b\nEOF",
                ),
            ),
        ),
        ToolResult("call_zt1phx8m", "exec_command", "<102 characters>"),
        Assistant(
            tool_calls=(ran("call_n9z302pe", "python3 -c 'import calc; print(calc.add(2, 3))'"),)
        ),
        ToolResult("call_n9z302pe", "exec_command", "<104 characters>"),
    ]


async def test_codex_asks_a_model_to_reason_and_its_thoughts_sent_back_are_passed_over(
    gateway: Gateway, lineup: Any
) -> None:
    """With `model_reasoning_effort = "medium"` and `model_supports_reasoning_summaries =
    true` added to the profile: `reasoning` asks the model to reason, and each earlier
    thought comes back as an item of type `reasoning` before its call, its
    `encrypted_content` `null`. The model is sent the calls and their results, and nothing
    of a thought."""
    assert recorded("codex_loop_thought")["body"]["reasoning"] == {
        "effort": "medium",
        "summary": "auto",
    }
    thoughts = items_of("codex_loop_thought", "reasoning")
    assert len(thoughts) == 2
    assert all(thought["encrypted_content"] is None for thought in thoughts)

    response, model = await asked(gateway, lineup, "codex_loop_thought")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.thinking is True
    assert request.messages == [
        System("<366 characters>"),
        System("<579 characters>\n<1129 characters>"),
        User("<1234 characters>"),
        User("<145 characters>"),
        Assistant(tool_calls=(ran("call_q8sorr7z", "cat calc.py"),)),
        ToolResult("call_q8sorr7z", "exec_command", "<134 characters>"),
        Assistant(
            tool_calls=(ran("call_sc0tib60", "python3 -c 'import calc; print(calc.add(2, 3))'"),)
        ),
        ToolResult("call_sc0tib60", "exec_command", "<105 characters>"),
    ]


async def test_reasoning_codex_asks_of_a_model_that_cant_is_refused_and_taken_left_out(
    gateway: Gateway, lineup: Any
) -> None:
    """With those two lines, Codex asks every request with `reasoning`'s `effort`: refused
    for a model that can't reason, 400 with `param` `reasoning.effort`; and the same
    request without `reasoning` is answered, the model told nothing of reasoning."""
    named = models(lineup, reasons=False)
    opened = await gateway.opened(lineup.catalog())
    request = recorded("codex_loop_thought")
    without = {member: value for member, value in request["body"].items() if member != "reasoning"}

    refused = await sent(opened, request)
    answered = await sent(opened, request, body=without)

    assert refused.status_code == 400
    assert refused.headers["content-type"] == JSON
    assert refused.json() == openais(
        the_gateway.CANT_REASON_IN_A_RESPONSE, code=None, param="reasoning.effort"
    )
    assert answered.status_code == 200, answered.text
    assert words_of(answered) == ANSWER
    assert [asked_with.thinking for asked_with in named["standard"].requests] == [None]


async def test_codex_sends_each_call_back_unsigned_to_a_model_that_wants_signatures(
    gateway: Gateway, lineup: Any
) -> None:
    """On the cloud example's model, whose server signs its calls, with Codex's own
    instructions and eight functions: Codex sends each earlier call back by its own
    members alone, without what the answer gave beside it. The model that is sent the
    thoughts' signatures is asked with the four calls, by their ids, names and arguments,
    none with a signature, the words of two answers each on its call, and the results.
    Its client sends such a call with a stand-in (ADR 0038)."""
    assert signatures_sent_in_input("codex_loop_unsigned") == ["", "", "", ""]

    response, model = await asked(gateway, lineup, "codex_loop_unsigned")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.messages == [
        System("<20751 characters>"),
        System("<564 characters>\n<3173 characters>"),
        User("<1144 characters>"),
        User("<145 characters>"),
        Assistant(tool_calls=(ran("call_8931236799623604765", "git status"),)),
        ToolResult("call_8931236799623604765", "exec_command", "<368 characters>"),
        Assistant(
            tool_calls=(
                ToolCall(
                    "call_10194124277637468873",
                    "update_plan",
                    {
                        "plan": [
                            {
                                "status": "in_progress",
                                "step": "Inspect calc.py and fix add function",
                            },
                            {
                                "status": "pending",
                                "step": "Run verification command and report output",
                            },
                        ]
                    },
                ),
            )
        ),
        ToolResult("call_10194124277637468873", "update_plan", "Plan updated"),
        Assistant(
            "I am inspecting `calc.py` to locate the bug in `add`.",
            tool_calls=(ran("call_15572175338897927744", "cat calc.py"),),
        ),
        ToolResult("call_15572175338897927744", "exec_command", "<134 characters>"),
        Assistant(
            "I am updating `calc.py` to fix the `add` function.",
            tool_calls=(ran("call_11641996245375800561", "<188 characters>"),),
        ),
        ToolResult("call_11641996245375800561", "exec_command", "<102 characters>"),
    ]
    assert signatures_asked(request) == ["", "", "", ""]


async def test_codexs_request_for_a_summary_offers_no_tool_and_asks_for_it_last(
    gateway: Gateway, lineup: Any
) -> None:
    """With `model_context_window = 8192`, when the window it was told is nearly full,
    Codex asks for a summary of its conversation: `tools` `[]`, the conversation's items,
    and last a `user` message of Codex's own that asks for it. The model is offered no
    tool, and asked with the conversation in its order, seven calls with their results,
    the words of six answers each on the call after it, and the request for the summary
    last."""
    body = recorded("codex_summary")["body"]
    assert body["tools"] == []
    assert body["input"][-1]["role"] == "user"

    response, model = await asked(gateway, lineup, "codex_summary")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.tools == ()
    assert request.messages == [
        System("<366 characters>"),
        System("<573 characters>\n<1123 characters>"),
        User("<1198 characters>"),
        User("<165 characters>"),
        Assistant(tool_calls=(ran("call_duu8qyb6", "cat part_0.py"),)),
        ToolResult("call_duu8qyb6", "exec_command", "<2265 characters>"),
        Assistant(
            "The function in part_0.py is: **alder_0**",
            tool_calls=(ran("call_cl2w7qri", "cat part_1.py"),),
        ),
        ToolResult("call_cl2w7qri", "exec_command", "<2265 characters>"),
        Assistant(
            "The function in part_1.py is: **birch_1**",
            tool_calls=(ran("call_nn3b7x8f", "cat part_2.py"),),
        ),
        ToolResult("call_nn3b7x8f", "exec_command", "<2265 characters>"),
        Assistant(
            "The function in part_2.py is: **cedar_2**",
            tool_calls=(ran("call_r4xbhmng", "cat part_3.py"),),
        ),
        ToolResult("call_r4xbhmng", "exec_command", "<2267 characters>"),
        Assistant(
            "The function in part_3.py is: **dogwood_3**",
            tool_calls=(ran("call_xk7oruid", "cat part_4.py"),),
        ),
        ToolResult("call_xk7oruid", "exec_command", "<2263 characters>"),
        Assistant(
            "The function in part_4.py is: **elm_4**",
            tool_calls=(ran("call_7h3lk4zb", "cat part_5.py"),),
        ),
        ToolResult("call_7h3lk4zb", "exec_command", "<2263 characters>"),
        Assistant(
            "The function in part_5.py is: **fir_5**",
            tool_calls=(ran("call_9lu0i02q", "cat part_6.py"),),
        ),
        ToolResult("call_9lu0i02q", "exec_command", "<2266 characters>"),
        User("<426 characters>"),
    ]


async def test_a_newer_codexs_first_request_has_no_instructions_and_asks_no_reasoning(
    gateway: Gateway, lineup: Any, server_ids: Any
) -> None:
    """Codex 0.174.0, with the same profile: no `instructions`, the recipe's file a first
    message of the role `developer`, Codex's own a second, each a `System` at its place,
    before the two `user` messages, each message with an `id`, which is passed over; four
    functions; `reasoning` with a `summary` and no `effort`, which asks for no reasoning;
    and `parallel_tool_calls` `true`, which no model's server is told: the answer holds
    every call the model makes, here two."""
    body = recorded("codex174_first")["body"]
    assert "instructions" not in body
    assert [item["role"] for item in body["input"]] == ["developer", "developer", "user", "user"]
    assert all(item["id"] for item in body["input"])
    assert (body["reasoning"], body["parallel_tool_calls"]) == ({"summary": "auto"}, True)
    named = models(lineup)
    first, second = ran("call_1", "cat calc.py"), ran("call_2", "ls")
    named["standard"].script = [first, second, CALLS_DONE]
    opened = await gateway.opened(lineup.catalog())

    response = await sent(opened, recorded("codex174_first"))

    assert response.status_code == 200, response.text
    [request] = named["standard"].requests
    assert request.messages == [
        System("<366 characters>"),
        System("<1115 characters>\n<4108 characters>"),
        User("<1287 characters>"),
        User("<145 characters>"),
    ]
    assert [tool.name for tool in request.tools] == [
        "exec_command",
        "write_stdin",
        "request_user_input",
        "view_image",
    ]
    assert request.thinking is False
    request_id = server_ids.made[-1]
    said = test_messages_api.events_of(response)[-1]["response"]
    assert said["parallel_tool_calls"] is True
    assert said["output"] == [call_item(request_id, 0, first), call_item(request_id, 1, second)]


async def test_a_newer_codex_sends_each_call_back_with_an_id_and_a_status_passed_over(
    gateway: Gateway, lineup: Any
) -> None:
    """Codex 0.174.0's last request of the task: each earlier call an item with the `id`
    and the `status` the gateway's answer gave it, each result with an `id` of Codex's
    own. The model is sent the five calls, each by its `call_id`, never the item's `id`,
    its name and its arguments, and each result named by its call."""
    calls = items_of("codex174_loop", "function_call")
    assert len(calls) == 5
    assert all(call["id"] and call["status"] == "completed" for call in calls)
    assert all(result["id"] for result in items_of("codex174_loop", "function_call_output"))

    response, model = await asked(gateway, lineup, "codex174_loop")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.messages == [
        System("<366 characters>"),
        System("<1115 characters>\n<4108 characters>"),
        User("<1287 characters>"),
        User("<145 characters>"),
        Assistant(tool_calls=(ran("call_klbsumtu", "<105 characters>"),)),
        ToolResult("call_klbsumtu", "exec_command", "<137 characters>"),
        Assistant(tool_calls=(ran("call_w64uu2y6", "cat calc.py"),)),
        ToolResult("call_w64uu2y6", "exec_command", "<134 characters>"),
        Assistant(
            tool_calls=(
                ToolCall(
                    "call_4jvq6mty",
                    "write_stdin",
                    {"chars": '"""Calculator module."""\n\n\ndef add(a, b):\n    return a + b'},
                ),
            )
        ),
        ToolResult("call_4jvq6mty", "write_stdin", "<82 characters>"),
        Assistant(tool_calls=(ran("call_ty6i0e0j", "<85 characters>"),)),
        ToolResult("call_ty6i0e0j", "exec_command", "<102 characters>"),
        Assistant(
            tool_calls=(ran("call_2fy92m3r", "python3 -c 'import calc; print(calc.add(2, 3))'"),)
        ),
        ToolResult("call_2fy92m3r", "exec_command", "<104 characters>"),
    ]


# --- What is refused here -------------------------------------------------------------


async def test_codexs_request_is_refused_by_name_at_its_first_tool_that_isnt_a_function(
    gateway: Gateway, lineup: Any, db: AsyncSession
) -> None:
    """`codex exec` asks `POST /v1/responses`, OpenAI's Responses API, with `instructions`
    and `input`, and offers among its functions a group of tools and one of OpenAI's own:
    refused by name at the first, the 400 in OpenAI's form with its `param` and the
    words of `responses_format`, never a copy of them. No model is asked, nothing is held
    or counted, and nothing is taken of the key's pace, one a minute: the chat completion
    after it is answered, with that one token (ADR 0052)."""
    named = models(lineup)
    dev = DEV["dev"] | {
        "key_requests_a_minute": 1,
        "session_credits": 100_000,
        "week_credits": 1_000_000,
    }
    opened = await gateway.opened(
        lineup.catalog(), plans=gateway.plans_with(plans={"dev": dev}, models=lineup.names)
    )
    request = recorded(ELSEWHERE)
    assert (request["method"], request["path"]) == ("POST", "/v1/responses")
    assert {"instructions", "input"} <= set(request["body"])
    kinds = [tool["type"] for tool in request["body"]["tools"]]
    first = next(place for place, kind in enumerate(kinds) if kind != "function")

    refused = await sent(opened, request)
    after_it = (
        await ledger(db),
        await opened.session(),
        [list(model.requests) for model in named.values()],  # as they are now
    )
    answered = await opened.ask(
        {"model": "standard", "messages": [{"role": "user", "content": "Say hi."}]}
    )

    assert first > 0
    assert refused.status_code == 400
    assert refused.headers["content-type"] == JSON
    assert refused.json() == openais(
        responses_format.OTHER_TOOL, code=None, param=f"tools[{first}].type"
    )
    assert pace_headers(refused) == {}
    assert after_it == ([], (0, 0), [[], []])
    assert answered.status_code == 200, answered.text
    assert pace_headers(answered) == openais_pace(1, 0, "1m0s")


# --- The files ------------------------------------------------------------------------


def test_the_folder_holds_the_files_read_here_and_nothing_of_an_agents_or_of_a_machine() -> None:
    """Every file is read by a test above, seventeen, and none is there that no test
    reads. Each was recorded from the agent and the version the table says, holds no
    string over 160 characters in its body, no path of the machine it was recorded on,
    and no header that carries a credential. And every text of an agent's own is a
    stand-in, whatever its length: every message of the role `system`, and of the role
    `developer` among Codex's `input`, every message of Aider's, whose examples are
    messages of all three roles, every `description`, `instructions` and
    `reasoning_content` at any level, and every text of an item of type `reasoning`
    among Codex's `input`, a thought sent back. A recording made again can't bring any of
    them in unnoticed."""
    read = {*STREAMED, *WHOLE, ELSEWHERE, *RESPONDED}

    assert len(read) == 17
    assert {path.name for path in RECORDED.iterdir()} == {f"{name}.json" for name in read}
    for name in sorted(read):
        text = (RECORDED / f"{name}.json").read_text()
        request = json.loads(text)
        body = request["body"]
        assert (request["agent"], request["version"]) == AGENTS[name.split("_")[0]], name
        assert max(map(len, strings_in(body))) <= 160, name
        assert "/Users/" not in text, name
        assert "/tmp/" not in text, name  # noqa: S108 - a text looked for, no file used
        assert not {header.lower() for header in request["headers"]} & CREDENTIALS, name
        # A chat completion's messages, and the messages among Codex's `input`.
        for message in [*body.get("messages", []), *body.get("input", [])]:
            role = message.get("role")
            if role in INSTRUCTED_BY or request["agent"] == "Aider":
                content = message["content"]
                texts = (
                    [content] if isinstance(content, str) else [part["text"] for part in content]
                )
                assert texts, (name, role)
                assert all(TIDIED.fullmatch(said) for said in texts), (name, role)
        for member in AN_AGENTS_WORDS:
            # A schema may have a property of such a name: that one is an object, no text.
            said = [value for value in members_named(body, member) if isinstance(value, str)]
            assert all(TIDIED.fullmatch(value) for value in said), (name, member)
        # What a model thought, sent back among Codex's `input`: its text and its summary.
        for item in body.get("input", []):
            if item.get("type") == "reasoning":
                parts = [*(item.get("content") or []), *(item.get("summary") or [])]
                assert all(TIDIED.fullmatch(part["text"]) for part in parts), name
    # The checks above look at something: the files hold each kind of such a text.
    codex = recorded(ELSEWHERE)["body"]
    assert len(members_named(codex, "instructions")) == 1
    assert [item["role"] for item in codex["input"]] == ["developer", "user", "user"]
    assert len(members_named(recorded("cline_loop_thought")["body"], "reasoning_content")) == 2
    assert members_named(recorded("cline_first")["body"], "description")
    thoughts = items_of("codex_loop_thought", "reasoning")
    assert [len(thought["content"]) for thought in thoughts] == [1, 1]
