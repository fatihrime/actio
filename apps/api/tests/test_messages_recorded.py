"""Anthropic's form as the gateway writes it, held against answers of Anthropic's own
API (ADR 0045).

The files in `fixtures/gateway/anthropic/` are answers of Anthropic's Messages API,
recorded once, on 2026-12-04, from `claude-haiku-5-5` at its API version `2026-10-21`,
each as the bytes its server sent: a short answer streamed (`words.sse`), the same asked
whole (`whole.json`), an answer with its thought shown (`thought.sse`), one cut at
`max_tokens` (`cut_off.sse`), one ended at a stop sequence (`stop_sequence.sse`), one
that calls a tool, words and then the call (`tool_call.sse`), and the refusal of a model
that doesn't exist, asked for as a stream (`not_found.json`). Nothing of them was changed
but what names the account that asked: a message's id, a request's and a call's are
stand-ins, and so is the thought's signature; and the two bodies end with a line break,
which their server didn't send. No test asks Anthropic's servers, and no command records
these again: they are what the API sent that day.

The gateway's own recorded messages, in `fixtures/gateway/`, which
`test_gateway_fixtures.py` compares with what the route answers, are held against them
here, so that what the gateway writes can't drift from what Anthropic's API sends
without a test saying so:

- a streamed message has the real stream's events, in the real stream's order, but for
  the two kinds the gateway never sends (`REAL_ALONE`), a call's among them since the
  step that offers tools (ADR 0046);
- every member the gateway writes, in an event, a whole message or an error, is one the
  real answer of that kind has, with a value of the same JSON type: nothing of the
  gateway's own invention is in Anthropic's form, but the one member it lists
  (`OURS_ALONE`), which a call's block carries when its model's server gave a thought's
  signature with it. Below a call's `input` nothing is compared, on either side: what a
  call is made with is the model's;
- and what the real answers have that the gateway's don't is the list here, member by
  member, which the decision record states.
"""

import json
import re
import uuid
from pathlib import Path
from typing import Any

import pytest

from actio.api import anthropic_format

OURS = Path(__file__).parent / "fixtures" / "gateway"
REAL = OURS / "anthropic"

MESSAGE_STREAMS = "message*.sse"
"""The gateway's recorded streams of messages, as `test_gateway_fixtures.py` names them."""

REAL_STREAMS = ["words.sse", "thought.sse", "cut_off.sse", "stop_sequence.sse", "tool_call.sse"]

STAND_IN = "01" + "A" * 22
"""What stands in the recorded answers for the rest of an id, after its prefix."""

SIGNATURE_STAND_IN = "c2lnbmF0dXJl"
"""What stands in them for a thought's signature."""

REAL_ALONE = {"ping", "content_block_delta:signature_delta"}
"""The kinds of event Anthropic's stream has and the gateway's never: the line that
keeps a silent connection open, and the signature of a thought."""

OURS_ALONE = {
    ".extra_content": {"object"},
    ".extra_content.google": {"object"},
    ".extra_content.google.thought_signature": {"string"},
}
"""The one member of the gateway's own, below a call's block, that Anthropic's form
doesn't have: the signature its model's server gave with the call, in the member a chat
completion's call has it in (ADR 0038, ADR 0046)."""

type Event = tuple[str, dict[str, Any]]
type Members = dict[str, set[str]]


def events_of(path: Path) -> list[Event]:
    """A recorded stream's events, each by the name on its `event:` line and the JSON of
    its `data:` line: two lines an event, an empty line after each, and nothing else."""
    blocks = path.read_text().split("\n\n")
    assert blocks[-1] == "", path.name
    made = []
    for block in blocks[:-1]:
        named, data = block.split("\n")
        assert named.startswith("event: "), block
        assert data.startswith("data: "), block
        made.append((named.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return made


def kind(name: str, data: dict[str, Any]) -> str:
    """What kind of event it is: its name, and for a block's start and a block's delta
    what the block or the delta is, since each has members of its own."""
    if name == "content_block_delta":
        return f"{name}:{data['delta']['type']}"
    if name == "content_block_start":
        return f"{name}:{data['content_block']['type']}"
    return name


def order(events: list[Event]) -> list[str]:
    """The kinds of a stream's events in their order, a run of one block's deltas of one
    kind said once, since how many pieces an answer came in is the model's: every other
    event is said each time it comes, so that one sent twice is seen."""
    made: list[str] = []
    for name, data in events:
        one = kind(name, data)
        if name == "content_block_delta" and made and made[-1] == one:
            continue
        made.append(one)
    return made


JSON_TYPES = {
    type(None): "null",
    bool: "boolean",
    int: "number",
    float: "number",
    str: "string",
    list: "array",
    dict: "object",
}


def members(value: Any, at: str = "") -> Members:
    """Every member of a JSON value, by its path, with the JSON types found there: a
    list's members all at one path. Nothing below a call's `input`: what a call is made
    with is the model's, on either side."""
    found = {at or ".": {JSON_TYPES[type(value)]}}
    if at.endswith(".input"):
        return found
    inner: list[tuple[str, Any]] = []
    if isinstance(value, dict):
        inner = [(f"{at}.{name}", part) for name, part in value.items()]
    elif isinstance(value, list):
        inner = [(f"{at}[]", part) for part in value]
    for path, part in inner:
        for below, types in members(part, path).items():
            found.setdefault(below, set()).update(types)
    return found


def together(*several: Members) -> Members:
    """The members of several values, each path's types together."""
    made: Members = {}
    for one in several:
        for path, types in one.items():
            made.setdefault(path, set()).update(types)
    return made


def members_by_kind(streams: list[list[Event]]) -> dict[str, Members]:
    """The members of several streams' events, each kind's together."""
    made: dict[str, Members] = {}
    for events in streams:
        for name, data in events:
            made[kind(name, data)] = together(made.get(kind(name, data), {}), members(data))
    return made


def foreign(ours: Members, real: Members) -> Members:
    """The members of ours that the real one doesn't have, or has with no such type."""
    return {
        path: types for path, types in ours.items() if path not in real or not types <= real[path]
    }


def alone(real: Members, ours: Members) -> list[str]:
    """The members the real one has and ours doesn't, in order."""
    return sorted(set(real) - set(ours))


def body_of(path: Path) -> Any:
    return json.loads(path.read_text())


REAL_EVENTS = members_by_kind([events_of(REAL / name) for name in REAL_STREAMS])
OUR_STREAMS = sorted(OURS.glob(MESSAGE_STREAMS))
OUR_EVENTS = members_by_kind([events_of(path) for path in OUR_STREAMS])


def test_the_recorded_answers_of_anthropics_name_nobody() -> None:
    """What names the account that asked is a stand-in in every recorded answer: each
    id, of a message or a request, and the thought's signature, and no long text that
    could be a key or a signature is left. A file recorded again without being tidied
    fails here."""
    recorded = sorted(REAL.iterdir())

    assert [path.name for path in recorded] == sorted(
        [*REAL_STREAMS, "whole.json", "not_found.json"]
    )
    for path in recorded:
        text = path.read_text()
        ids = re.findall(r"\b(?:msg|req|toolu|org)_[0-9A-Za-z_-]+", text)
        assert ids, path.name
        assert {one.split("_", 1)[1] for one in ids} == {STAND_IN}, path.name
        assert "sk-ant" not in text, path.name
        assert re.findall(r"[A-Za-z0-9+/=_-]{64,}", text) == [], path.name
    signatures = [
        data["delta"]["signature"]
        for name, data in events_of(REAL / "thought.sse")
        if kind(name, data) == "content_block_delta:signature_delta"
    ]
    assert signatures == [SIGNATURE_STAND_IN]


@pytest.mark.parametrize("name", REAL_STREAMS)
def test_anthropics_own_stream_says_every_counter_at_its_end(name: str) -> None:
    """What the gateway's stream rests on (ADR 0045): Anthropic's own `message_delta`
    says all four counters of the tokens, and of those read the number its
    `message_start` said already. So a program on a current SDK ends with the counters
    of the stream's end, where the gateway says what was counted, and one that reads
    what was read at the start finds a number there, where the gateway says its
    guess."""
    events = dict(events_of(REAL / name))
    begun, ended = events["message_start"]["message"]["usage"], events["message_delta"]["usage"]

    assert set(anthropic_format.AnthropicUsage.model_fields) <= set(ended)
    assert begun["input_tokens"] == ended["input_tokens"] > 0
    assert 0 < begun["output_tokens"] <= ended["output_tokens"]


@pytest.mark.parametrize(
    ("ours", "real"),
    [
        ("message.sse", "words.sse"),
        ("message_stood_in.sse", "words.sse"),
        ("message_thought.sse", "thought.sse"),
        ("message_cut_off.sse", "cut_off.sse"),
        ("message_called.sse", "tool_call.sse"),
    ],
)
def test_a_streamed_message_has_anthropics_events_in_anthropics_order(ours: str, real: str) -> None:
    """The gateway's stream of an answer of words, by the model asked and by one that
    stood in for it, of a thought and words, of an answer cut at its longest, and of
    words and a call of a tool, is the real stream of such an answer, event for event in
    its order, each run of a block's deltas taken as one, once the two kinds the gateway
    never sends are taken out of the real one. A call's input comes in one delta here,
    where the real stream's comes in several, the first of them empty."""
    theirs = [
        (name, data) for name, data in events_of(REAL / real) if kind(name, data) not in REAL_ALONE
    ]

    assert order(events_of(OURS / ours)) == order(theirs)
    assert len(order(theirs)) < len(order(events_of(REAL / real)))  # it had some to take out


def test_a_streamed_call_ends_as_anthropics_stream_of_a_call_ends() -> None:
    """With `tool_use` as why its model stopped, which a program runs the calls it found
    by; and with its input, all of it, the JSON the real stream's deltas make together."""
    real, ours = events_of(REAL / "tool_call.sse"), events_of(OURS / "message_called.sse")

    def ended(events: list[Event]) -> str:
        return str(dict(events)["message_delta"]["delta"]["stop_reason"])

    def inputs(events: list[Event]) -> list[str]:
        return [
            data["delta"]["partial_json"]
            for name, data in events
            if kind(name, data) == "content_block_delta:input_json_delta"
        ]

    assert ended(real) == ended(ours) == "tool_use"
    assert json.loads("".join(inputs(real))) == {"city": "Paris"}
    assert inputs(real)[0] == ""
    assert inputs(ours) == ['{"city":"Izmir"}']


def test_every_member_of_a_streamed_message_is_one_anthropics_stream_has() -> None:
    """Each event of each recorded stream of the gateway's, by the folder's listing, so
    that one recorded later is held too: its kind is one the real streams have, and
    every member of it, at any depth above a call's input, is a member of the real
    events of that kind, with a value of a JSON type found there; but the one member of
    the gateway's own, on a signed call's block, and no other. An `error` event, which
    no real stream recorded here ends with, is held to the body of the real refusal, the
    same error as a status, which has the request's id beside it, where the event
    doesn't (below)."""
    refusal = members(body_of(REAL / "not_found.json"))
    found: dict[str, Members] = {}

    assert {path.name for path in OUR_STREAMS} >= {"message.sse", "message_broke_off.sse"}
    for path in OUR_STREAMS:
        for name, data in events_of(path):
            if name == "error":
                assert foreign(members(data), refusal) == {}, path.name
                continue
            assert kind(name, data) in REAL_EVENTS, (path.name, name)
            beside = foreign(members(data), REAL_EVENTS[kind(name, data)])
            if beside:
                found[kind(name, data)] = together(found.get(kind(name, data), {}), beside)

    assert found == {
        "content_block_start:tool_use": {
            f".content_block{path}": types for path, types in OURS_ALONE.items()
        }
    }


def test_what_anthropics_stream_has_and_a_streamed_message_does_not() -> None:
    """The whole of the difference, as the decision record states it: two kinds of
    event, and, in the kinds both have, these members of the real one. A member the
    gateway begins to say, or stops saying, changes this list on purpose."""
    assert set(REAL_EVENTS) - set(OUR_EVENTS) == REAL_ALONE
    assert set(OUR_EVENTS) - set(REAL_EVENTS) == {"error"}
    missing = {
        name: alone(REAL_EVENTS[name], OUR_EVENTS[name])
        for name in REAL_EVENTS
        if name in OUR_EVENTS
    }
    assert {name: paths for name, paths in missing.items() if paths} == {
        "message_start": [
            ".message.container",
            ".message.diagnostics",
            ".message.stop_details",
            ".message.usage.cache_creation",
            ".message.usage.cache_creation.ephemeral_1h_input_tokens",
            ".message.usage.cache_creation.ephemeral_5m_input_tokens",
            ".message.usage.inference_geo",
            ".message.usage.service_tier",
            ".message.usage.speed",
        ],
        "content_block_start:tool_use": [".content_block.caller", ".content_block.caller.type"],
        "message_delta": [
            ".delta.container",
            ".delta.stop_details",
            ".usage.output_tokens_details",
            ".usage.output_tokens_details.thinking_tokens",
        ],
    }


def test_anthropics_stream_names_the_stop_sequence_which_a_streamed_message_never_does() -> None:
    """Known, and left (ADR 0044): the real answer that ended at a stop sequence says so,
    and which; the gateway's `message_delta` has `stop_sequence` there, always `null`."""
    real = dict(events_of(REAL / "stop_sequence.sse"))["message_delta"]["delta"]
    ours = [
        data["delta"]
        for path in OUR_STREAMS
        for name, data in events_of(path)
        if name == "message_delta"
    ]

    assert (real["stop_reason"], real["stop_sequence"]) == ("stop_sequence", "three")
    assert ours
    assert {delta["stop_sequence"] for delta in ours} == {None}
    assert "stop_sequence" not in {delta["stop_reason"] for delta in ours}


def real_whole_message() -> Members:
    """The members of a whole message of Anthropic's, with every kind of block the
    gateway writes in it: the real one recorded whole holds words alone, so a thought's
    block, and a call's, are the blocks the real streams begin them with, a call's above
    its `input`, whose members are the model's."""
    begun = {
        kind(name, data): data["content_block"]
        for stream in ("thought.sse", "tool_call.sse")
        for name, data in events_of(REAL / stream)
        if name == "content_block_start"
    }
    blocks = [begun["content_block_start:thinking"], begun["content_block_start:tool_use"]]
    return together(members(body_of(REAL / "whole.json")), members({"content": blocks}))


WHOLE_MESSAGES = [
    "message.json",
    "message_thought.json",
    "message_called.json",
    "message_called_signed.json",
]
"""The gateway's recorded whole messages, as `test_gateway_fixtures.py` names them."""


@pytest.mark.parametrize("ours", WHOLE_MESSAGES)
def test_every_member_of_a_whole_message_is_one_anthropics_message_has(ours: str) -> None:
    """A whole message of the gateway's, as recorded: every member of it, above a call's
    input, is one the real whole message has, with a value of the same JSON type, but
    the one member of the gateway's own, on a signed call's block, and no other."""
    beside = foreign(members(body_of(OURS / ours)), real_whole_message())

    if ours == "message_called_signed.json":
        assert beside == {f".content[]{path}": types for path, types in OURS_ALONE.items()}
    else:
        assert beside == {}


def test_what_anthropics_whole_message_has_and_the_gateways_do_not() -> None:
    """The whole of the difference, the gateway's recorded whole messages together: a
    member the gateway begins to say, or stops saying, changes this list on purpose."""
    ours = together(*(members(body_of(OURS / name)) for name in WHOLE_MESSAGES))

    assert {path.name for path in OURS.glob("message*.json")} == set(WHOLE_MESSAGES)
    assert alone(real_whole_message(), ours) == [
        ".container",
        ".content[].caller",
        ".content[].caller.type",
        ".diagnostics",
        ".stop_details",
        ".usage.cache_creation",
        ".usage.cache_creation.ephemeral_1h_input_tokens",
        ".usage.cache_creation.ephemeral_5m_input_tokens",
        ".usage.inference_geo",
        ".usage.output_tokens_details",
        ".usage.output_tokens_details.thinking_tokens",
        ".usage.service_tier",
        ".usage.speed",
    ]


def test_an_error_as_a_status_answers_it_is_anthropics_error_with_the_requests_id() -> None:
    """The gateway's error for a model nobody offers, a 404, as a status answers it, is
    the real one's but for its words: every member the real one has, each of the same
    JSON type, the request's id among them (ADR 0050), and none beside; and the same
    `type` for the status."""
    real = body_of(REAL / "not_found.json")
    ours = anthropic_format.error_body(
        404, "No model is called that.", request_id=uuid.uuid4()
    ).model_dump(mode="json")

    assert foreign(members(ours), members(real)) == {}
    assert alone(members(real), members(ours)) == []
    assert (ours["type"], ours["error"]["type"]) == (real["type"], real["error"]["type"])


def test_a_streamed_messages_error_event_says_no_requests_id() -> None:
    """As Anthropic's documentation shows a stream's `error` event: its `type` and its
    `error` alone, the request's id being the stream's header's to say (ADR 0050). Every
    such event of the gateway's recorded streams, by the folder's listing."""
    errors = [
        (path.name, data)
        for path in OUR_STREAMS
        for name, data in events_of(path)
        if name == "error"
    ]

    assert {name for name, _ in errors} >= {"message_broke_off.sse", "message_stopping.sse"}
    for name, data in errors:
        assert set(data) == {"type", "error"}, name
        assert set(data["error"]) == {"type", "message"}, name
