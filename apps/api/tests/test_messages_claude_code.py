"""What Claude Code, Anthropic's coding agent, sends the gateway's messages' paths, held to
what the routes do with it (ADR 0044, revision "Claude Code was run through the
gateway"): the recipe in `docs/guides/coding-agents.md` rests on these.

The files in `fixtures/gateway/claude_code/` are requests Claude Code 2.1.337 sent on
2026-12-06, each as it was recorded between Claude Code and the gateway, or a stand-in
server, and tidied by a script kept outside the repository: its method, its path and its
query, the four headers that say what the request is, no credential, and its body, in
which every `description`, every block of the instructions and every other string over
60 characters is `<N characters>`, but the stand-ins and the one pixel of the look's own
image; this machine's paths are `/work` and `/home/someone`, who its user is
(`user_identity`) is `0someone`, ids are stand-ins, and so is a thought's signature,
numbered in its request's order. No text of Anthropic's prompts is in them. Each file's
`anthropic-beta` header shows whether Claude Code's experimental betas were on, as they
are unless `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1`, which the recipe sets: what it
sends goes by that, and the recipe's own requests, with them off, are among the files,
as are those with them on. They are replaced when a new version of Claude Code is looked
at, never edited by hand, and nothing of the repository records them again.

Each is sent to the app in process as it was recorded, its path with its query, its four
headers and its body, with the test's key as `Authorization: Bearer`. Seven are answered,
streamed, and the scripted model is held to what it was asked with; one is counted;
four are refused by name; and two name one of Claude's models, which is the 404. The
words of each refusal are the constants of the code's own, never a copy of them.

The models are scripted (`lineup`): `standard` as the shipped local model is sized, and
`gemini-lite` as the cloud example's, which is sent the thoughts' signatures. The app
reads the time from the test's `clock`, which only the test moves. Every request has a
time limit.

No key is written in this file: each is made when the test runs, through the routes."""

import asyncio
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx
import pytest
from apps.api.tests.test_messages_api import (
    DONE,
    JSON,
    PATIENCE_S,
    Gateway,
    Opened,
    anthropics,
    anthropics_pace,
    bearer,
    events_of,
    ledger,
    pace_headers,
    shape,
)
from sqlalchemy.ext.asyncio import AsyncSession

from actio.api import anthropic_format
from actio.api import gateway as the_gateway
from actio.core.settings import Settings
from actio_llm import Assistant, System, TextDelta, ToolCall, ToolResult, User

pytestmark = pytest.mark.anyio

RECORDED = Path(__file__).parent / "fixtures" / "gateway" / "claude_code"
"""The requests Claude Code sent, one a file."""
VERSION = "2.1.337"
"""The version of Claude Code every file was recorded from."""

LONGEST = {"standard": 4_096, "gemini-lite": 8_192}
"""The longest answer of each model of the lineup, as the shipped models file and the
cloud example state them: less than the 32,000 Claude Code asks for."""

ANSWERED = {
    "bare_first": "standard",
    "bare_loop": "standard",
    "full_first": "gemini-lite",
    "full_loop": "gemini-lite",
    "full_loop_signed": "gemini-lite",
    "typed_first": "standard",
    "title_plain": "standard",
}
"""The requests that are answered, each with the model it names."""

STAND_INS = {"user_identity": "0someone", "home_dir": "/home/someone"}
"""What a request's body says, wherever it holds a member of one of these names, in the
place of who the machine's user is and of their home folder."""

COUNTED = "count_tokens"
"""The count `/context` asks for."""

REFUSED_BY_NAME = {
    "title": f"`output_config.format`: {anthropic_format.JSON_FORM}",
    "image_result": (
        f"`messages[2].content[0].content[0].type`: {anthropic_format.NOT_TEXT_IN_RESULT}"
    ),
    "tool_reference": (
        f"`messages[3].content[0].content[0].type`: {anthropic_format.NOT_TEXT_IN_RESULT}"
    ),
    "web_search": f"`tools[0].type`: {anthropic_format.OTHER_TOOL}",
}
"""The requests refused by name, each with what its refusal says: the place, and the
code's own words."""

NAME_CLAUDES_MODELS = {"default_model": "claude-opus-5-5", "auto_check": "claude-sonnet-5"}
"""The requests that name one of Claude's models, each with the name: the one Claude Code
sends when nothing names the model to it, and the one its auto mode makes for its own
check of an action, with its experimental betas off, whatever names the model to it."""

STREAMED_WORDS = [
    "message_start",
    "begin 0 text",
    "piece 0",
    "stop 0",
    "message_delta",
    "message_stop",
]
"""A message streamed of one piece of words, as `shape` says it."""


@pytest.fixture
def gateway(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> Gateway:
    """The messages' tests' apps (`test_messages_api.Gateway`), on this test's database,
    its clock, its ids and its plans."""
    assert migrated == settings.database_url.get_secret_value()
    return Gateway(start_app, settings, plans_with, db)


def recorded(name: str) -> dict[str, Any]:
    """The request in the file `name`, as the file has it."""
    loaded: dict[str, Any] = json.loads((RECORDED / f"{name}.json").read_text())
    return loaded


async def sent(opened: Opened, request: Mapping[str, Any], *, body: Any = None) -> httpx.Response:
    """`request` sent as Claude Code sent it: its method, its path with its query, its
    four headers and its body, or `body` in its place, with the account's key, as
    `ANTHROPIC_AUTH_TOKEN` has Claude Code send it."""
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
            TextDelta("Hi."),
            DONE,
            context_window=8_192,
            max_output_tokens=LONGEST["standard"],
            thinking=reasons,
        ),
        "gemini-lite": lineup.add(
            "gemini-lite",
            TextDelta("Hi."),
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
        block.get("extra_content", {}).get("google", {}).get("thought_signature", "")
        for message in recorded(name)["body"]["messages"]
        if message["role"] == "assistant" and isinstance(message["content"], list)
        for block in message["content"]
        if block["type"] == "tool_use"
    ]


def strings_in(found: Any) -> list[str]:
    """Every string in `found`, a member's name or a value, at every level."""
    if isinstance(found, str):
        return [found]
    if isinstance(found, dict):
        return [said for name, value in found.items() for said in [name, *strings_in(value)]]
    if isinstance(found, list):
        return [said for value in found for said in strings_in(value)]
    return []


def members_named(found: Any, name: str) -> list[Any]:
    """The value of every member called `name` in `found`, at every level."""
    if isinstance(found, dict):
        return [
            said
            for member, value in found.items()
            for said in [*([value] if member == name else []), *members_named(value, name)]
        ]
    if isinstance(found, list):
        return [said for value in found for said in members_named(value, name)]
    return []


# --- What is answered -----------------------------------------------------------------


@pytest.mark.parametrize("name", ANSWERED)
async def test_what_claude_code_asks_is_answered_as_a_stream_no_longer_than_the_models_longest(
    gateway: Gateway, lineup: Any, name: str
) -> None:
    """Streamed, in Anthropic's events, by the model it names, and nothing asked of the
    other. Claude Code asks for an answer of 32,000 tokens of a model it doesn't know,
    which is taken, and bound to the model's own longest: the model is asked for no
    more than that."""
    named = models(lineup)
    opened = await gateway.opened(lineup.catalog())
    request = recorded(name)
    assert request["body"]["max_tokens"] == 32_000

    response = await sent(opened, request)

    assert response.status_code == 200, response.text
    assert shape(events_of(response)) == STREAMED_WORDS
    model = ANSWERED[name]
    [asked_with] = named[model].requests
    assert asked_with.max_output_tokens == LONGEST[model]
    [other] = set(named) - {model}
    assert named[other].requests == []


async def test_the_first_request_in_bare_mode_asks_a_model_that_reasons_with_three_tools(
    gateway: Gateway, lineup: Any
) -> None:
    """`claude --bare -p`: `Bash`, `Edit` and `Read`, `thinking` of type `adaptive`, the
    instructions as three blocks, and `metadata`, `context_management` and
    `output_config.effort`, which are passed over."""
    response, model = await asked(gateway, lineup, "bare_first")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert [tool.name for tool in request.tools] == ["Bash", "Edit", "Read"]
    assert request.thinking is True
    assert request.messages == [
        System("<74 characters>\n<62 characters>\n<79 characters>"),
        User("Say hi in one word."),
    ]


async def test_the_last_request_of_a_task_in_bare_mode_sends_three_calls_and_their_results(
    gateway: Gateway, lineup: Any
) -> None:
    """The recipe's own task, with the experimental betas off as the recipe has them:
    three betas, and `thinking` of type `adaptive` with nothing beside it. Each earlier
    answer a thought, its signature empty, and a call: the model is sent the calls, by
    their ids, names and inputs, and each result named by its call, a string with
    `cache_control` beside it; the thoughts are left out."""
    recorded_as = recorded("bare_loop")
    assert len(recorded_as["headers"]["anthropic-beta"].split(",")) == 3
    assert recorded_as["body"]["thinking"] == {"type": "adaptive"}
    assert "context_management" not in recorded_as["body"]

    response, model = await asked(gateway, lineup, "bare_loop")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert [tool.name for tool in request.tools] == ["Bash", "Edit", "Read"]
    assert request.thinking is True
    assert request.messages == [
        System("<74 characters>\n<62 characters>\n<100 characters>"),
        User("<145 characters>"),
        Assistant(tool_calls=(ToolCall("call_soeyrqti", "Read", {"file_path": "/work/calc.py"}),)),
        ToolResult("call_soeyrqti", "Read", "1\tdef add(a, b):\n2\t    return a - b\n3\t"),
        Assistant(
            tool_calls=(
                ToolCall(
                    "call_cp593gp4",
                    "Edit",
                    {
                        "replace_all": False,
                        "file_path": "/work/calc.py",
                        "old_string": "    return a - b",
                        "new_string": "    return a + b",
                    },
                ),
            ),
        ),
        ToolResult("call_cp593gp4", "Edit", "<192 characters>"),
        Assistant(
            tool_calls=(
                ToolCall(
                    "call_40b52tfs",
                    "Bash",
                    {"command": "python3 -c 'import calc; print(calc.add(2, 3))'"},
                ),
            )
        ),
        ToolResult("call_40b52tfs", "Bash", "5"),
    ]


async def test_the_first_request_of_the_whole_agent_offers_21_tools_and_both_instructions(
    gateway: Gateway, lineup: Any
) -> None:
    """`claude -p` with its experimental betas off: every tool it has, in its order, and
    instructions twice, in `system` and as a message of the role `system` after the
    question, both of which the model is sent."""
    response, model = await asked(gateway, lineup, "full_first")

    assert response.status_code == 200, response.text
    [request] = model.requests
    tools = [tool["name"] for tool in recorded("full_first")["body"]["tools"]]
    assert len(tools) == 21
    assert [tool.name for tool in request.tools] == tools
    assert request.messages == [
        System("<74 characters>\n<62 characters>\n<6886 characters>"),
        User("<576 characters>\n<145 characters>"),
        System("<8816 characters>"),
    ]


async def test_with_its_betas_off_the_last_request_of_a_task_sends_its_calls_unsigned(
    gateway: Gateway, lineup: Any
) -> None:
    """With its experimental betas off, Claude Code sends each earlier call back by its
    own members alone, without what the answer gave beside it: the model that is sent the
    thoughts' signatures, as the cloud example's are, is asked with three calls, by their
    ids, names and inputs, none with a signature, and their three results, after both
    instructions, the thoughts left out. Its client sends such a call with a stand-in
    (ADR 0038)."""
    assert signatures_sent("full_loop") == ["", "", ""]

    response, model = await asked(gateway, lineup, "full_loop")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.messages == [
        System("<74 characters>\n<62 characters>\n<6886 characters>"),
        User("<576 characters>\n<145 characters>"),
        System("<8816 characters>"),
        Assistant(
            tool_calls=(
                ToolCall("call_10929899351252269292", "Read", {"file_path": "/work/calc.py"}),
            )
        ),
        ToolResult(
            "call_10929899351252269292", "Read", "1\tdef add(a, b):\n2\t    return a - b\n3\t"
        ),
        Assistant(
            tool_calls=(
                ToolCall(
                    "call_5519131739344195604",
                    "Edit",
                    {
                        "replace_all": False,
                        "file_path": "/work/calc.py",
                        "old_string": "def add(a, b):\n    return a - b",
                        "new_string": "def add(a, b):\n    return a + b",
                    },
                ),
            )
        ),
        ToolResult("call_5519131739344195604", "Edit", "<196 characters>"),
        Assistant(
            tool_calls=(
                ToolCall(
                    "call_15931734516519280601",
                    "Bash",
                    {
                        "command": "python3 -c 'import calc; print(calc.add(2, 3))'",
                        "description": "<35 characters>",
                    },
                ),
            )
        ),
        ToolResult("call_15931734516519280601", "Bash", "5"),
    ]
    assert [
        call.signature
        for message in request.messages
        if isinstance(message, Assistant)
        for call in message.tool_calls
    ] == ["", "", ""]


async def test_with_its_betas_on_the_last_request_of_a_task_sends_each_call_with_its_signature(
    gateway: Gateway, lineup: Any
) -> None:
    """With its experimental betas on, after Claude Code went on by itself without its
    references to tools, each earlier call comes back with what the answer gave beside
    it: the model that is sent the thoughts' signatures is asked with four calls, each
    with the signature the file gives it, their results, and the instructions, the
    request's and its two messages of the role `system`. The file gives each call a
    signature of its own, or this test would hold nothing of them, or not which call got
    which."""
    signed = signatures_sent("full_loop_signed")
    assert len(set(signed)) == 4  # each call its own
    assert all(signed)
    searched, read, edited, ran = signed

    response, model = await asked(gateway, lineup, "full_loop_signed")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.messages == [
        System("<74 characters>\n<62 characters>\n<6888 characters>"),
        User("<576 characters>\n<145 characters>"),
        System("<9186 characters>"),
        Assistant(
            tool_calls=(
                ToolCall(
                    "call_4084246475789529505",
                    "ToolSearch",
                    {"query": "select:Read,Edit,Write,Bash"},
                    searched,
                ),
            )
        ),
        ToolResult(
            "call_4084246475789529505",
            "ToolSearch",
            "[Tool references removed - tool search not enabled]",
        ),
        System("<134 characters>"),
        Assistant(
            tool_calls=(
                ToolCall("call_12822124966484153588", "Read", {"file_path": "/work/calc.py"}, read),
            )
        ),
        ToolResult(
            "call_12822124966484153588", "Read", "1\tdef add(a, b):\n2\t    return a - b\n3\t"
        ),
        Assistant(
            tool_calls=(
                ToolCall(
                    "call_5617439906843396003",
                    "Edit",
                    {
                        "replace_all": False,
                        "file_path": "/work/calc.py",
                        "old_string": "    return a - b",
                        "new_string": "    return a + b",
                    },
                    edited,
                ),
            )
        ),
        ToolResult("call_5617439906843396003", "Edit", "<197 characters>"),
        Assistant(
            tool_calls=(
                ToolCall(
                    "call_5134157702753340052",
                    "Bash",
                    {
                        "command": "python3 -c 'import calc; print(calc.add(2, 3))'",
                        "description": "<34 characters>",
                    },
                    ran,
                ),
            )
        ),
        ToolResult("call_5134157702753340052", "Bash", "5"),
    ]


async def test_a_typed_sessions_first_request_in_auto_mode_is_answered(
    gateway: Gateway, lineup: Any
) -> None:
    """A prompt typed into `claude --bare` in its auto mode, a new installation's own,
    while its experimental betas are on: `safeguards`, which that mode then sends for the
    check Anthropic's servers make, is passed over, and so is `thinking.display`,
    `updates`; the model is asked as for `claude --bare -p`. (With the betas off it sends
    no `safeguards`, and asks a model of Claude's for the check: the 404, below.)"""
    body = recorded("typed_first")["body"]
    assert "safeguards" in body
    assert body["thinking"] == {"type": "adaptive", "display": "updates"}

    response, model = await asked(gateway, lineup, "typed_first")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert [tool.name for tool in request.tools] == ["Bash", "Edit", "Read"]
    assert request.thinking is True
    assert request.messages == [
        System("<70 characters>\n<61 characters>\n<92 characters>"),
        User("Say hi in one word."),
    ]


async def test_with_its_betas_off_a_typed_sessions_title_is_asked_as_text_and_answered(
    gateway: Gateway, lineup: Any
) -> None:
    """With its experimental betas off, as the recipe has them, Claude Code asks for a
    typed session's title as text: `output_config` holds `effort` and no `format`, and
    the request offers no tool and asks for no reasoning. It is answered as any message
    is; with the betas on it is asked in JSON's form, and refused (below)."""
    body = recorded("title_plain")["body"]
    assert body["output_config"] == {"effort": "high"}
    assert "thinking" not in body

    response, model = await asked(gateway, lineup, "title_plain")

    assert response.status_code == 200, response.text
    [request] = model.requests
    assert request.tools == ()
    assert request.thinking is False  # a model that can reason is told not to, for a title
    assert [type(message) for message in request.messages] == [System, User]


# --- What is counted ------------------------------------------------------------------


async def test_the_count_context_asks_for_is_answered_with_the_number_alone(
    gateway: Gateway, lineup: Any
) -> None:
    """At `/v1/messages/count_tokens`: Actio's guess, a whole number, and nothing else;
    and the three tools the request offers are counted with its message, so the same
    request without them counts fewer."""
    named = models(lineup)
    opened = await gateway.opened(lineup.catalog())
    request = recorded(COUNTED)
    assert len(request["body"]["tools"]) == 3
    without = {member: value for member, value in request["body"].items() if member != "tools"}

    response = await sent(opened, request)
    untooled = await sent(opened, request, body=without)

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == JSON
    counted = response.json()
    assert list(counted) == ["input_tokens"]
    assert isinstance(counted["input_tokens"], int)
    assert untooled.status_code == 200, untooled.text
    assert 0 < untooled.json()["input_tokens"] < counted["input_tokens"]
    assert [model.requests for model in named.values()] == [[], []]


# --- What is refused ------------------------------------------------------------------


@pytest.mark.parametrize("name", REFUSED_BY_NAME)
async def test_what_claude_code_sends_that_isnt_done_here_is_refused_by_name_and_costs_nothing(
    gateway: Gateway, lineup: Any, db: AsyncSession, name: str
) -> None:
    """A session's title in JSON's form, an image in a tool's result, references to tools
    in one, and Anthropic's own web search: each a 400 in Anthropic's form that says
    where and what is taken instead. No model is asked, nothing is held or counted, and
    nothing is taken of the key's pace, one a minute: the request after it is answered,
    with that one token."""
    named = models(lineup)
    catalog = lineup.catalog()
    opened = await gateway.opened(
        catalog,
        plans=gateway.plans(
            catalog, key_requests_a_minute=1, session_credits=100_000, week_credits=10**6
        ),
    )

    refused = await sent(opened, recorded(name))
    after_it = (await ledger(db), await opened.session())
    answered = await opened.message()

    assert refused.status_code == 400
    assert refused.headers["content-type"] == JSON
    assert refused.json() == anthropics(REFUSED_BY_NAME[name], "invalid_request_error", of=refused)
    assert pace_headers(refused) == {}
    assert after_it == ([], (0, 0))
    assert answered.status_code == 200, answered.text
    assert pace_headers(answered) == anthropics_pace(1, 0, "2026-11-10T12:01:00Z")
    assert named["gemini-lite"].requests == []
    assert len(named["standard"].requests) == 1


@pytest.mark.parametrize("name", NAME_CLAUDES_MODELS)
async def test_a_request_that_names_one_of_claudes_models_is_the_404(
    gateway: Gateway, lineup: Any, db: AsyncSession, name: str
) -> None:
    """Without `ANTHROPIC_MODEL`, Claude Code names a model of Claude's, and so does the
    request its auto mode makes for its own check, with `ANTHROPIC_MODEL` set too. Nobody
    offers such a model here: the 404 in Anthropic's form, and no model is asked in its
    place."""
    named = models(lineup)
    opened = await gateway.opened(lineup.catalog())
    request = recorded(name)
    assert request["body"]["model"] == NAME_CLAUDES_MODELS[name]

    response = await sent(opened, request)

    assert response.status_code == 404
    assert response.json() == anthropics(the_gateway.NO_SUCH_MODEL, "not_found_error", of=response)
    assert [model.requests for model in named.values()] == [[], []]
    assert await ledger(db) == []


async def test_reasoning_claude_code_asks_of_a_model_that_cant_is_refused_and_taken_left_out(
    gateway: Gateway, lineup: Any
) -> None:
    """Claude Code asks every model to reason, `thinking` of type `adaptive`: refused for
    a model that can't, in the words of `thinking`; and the same request without
    `thinking`, as Claude Code sends it with `MAX_THINKING_TOKENS=0`, is answered, the
    model told nothing of reasoning."""
    named = models(lineup, reasons=False)
    opened = await gateway.opened(lineup.catalog())
    request = recorded("bare_first")
    without = {member: value for member, value in request["body"].items() if member != "thinking"}

    refused = await sent(opened, request)
    answered = await sent(opened, request, body=without)

    assert refused.status_code == 400
    assert refused.json() == anthropics(the_gateway.CANT_THINK, "invalid_request_error", of=refused)
    assert answered.status_code == 200, answered.text
    assert shape(events_of(answered)) == STREAMED_WORDS
    assert [asked_with.thinking for asked_with in named["standard"].requests] == [None]


# --- The files ------------------------------------------------------------------------


def test_the_folder_holds_the_files_read_here_and_nothing_of_anthropics_or_of_a_machine() -> None:
    """Every file is read by a test above, fourteen, and none is there that no test reads.
    Each was recorded from the one version, and holds no string over 160 characters in
    its body, where every text of Anthropic's was taken out, no path of the machine it was
    recorded on, and who its user is only as a stand-in, wherever the body says it: a
    recording made again can't bring any of them in unnoticed."""
    read = {*ANSWERED, COUNTED, *REFUSED_BY_NAME, *NAME_CLAUDES_MODELS}

    assert len(read) == 14
    assert {path.name for path in RECORDED.iterdir()} == {f"{name}.json" for name in read}
    for name in sorted(read):
        text = (RECORDED / f"{name}.json").read_text()
        request = json.loads(text)
        assert request["claude_code"] == VERSION, name
        assert max(map(len, strings_in(request["body"]))) <= 160, name
        assert "/Users/" not in text, name
        assert "/tmp/" not in text, name  # noqa: S108 - a text looked for, no file used
        for member, stand_in in STAND_INS.items():
            assert set(members_named(request["body"], member)) <= {stand_in}, (name, member)
