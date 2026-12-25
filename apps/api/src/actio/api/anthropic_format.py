"""Anthropic's form, written in one place: what a program that speaks Anthropic's Messages
API sends and reads on the developer gateway's messages' paths, `/v1/messages` and every
path below it, as `openai_format` is the one place for OpenAI's, which the rest of `/v1/`
has (ADR 0043).

An error, with the status and the headers the error had:

    {"type": "error",
     "error": {"type": "not_found_error",
               "message": "No model is called that. GET /v1/models lists them."},
     "request_id": "01900000-0000-7000-8000-000000000002"}

- **its `type` goes by its status alone** (`error_type`). Anthropic's documentation names
  `invalid_request_error` for a 400, `authentication_error` for a 401, `permission_error`
  for a 403, `not_found_error` for a 404, `request_too_large` for a 413,
  `rate_limit_error` for a 429, `api_error` for a 500, `timeout_error` for a 504 and
  `overloaded_error` for a 529. A 503 is `overloaded_error` here too, this installation's
  own choice: the documentation names no kind for it, and what a 503 of Actio's means,
  that it can't right now and may in a moment, is what that kind says. Any other status
  from 500 up is `api_error`, and every other `invalid_request_error`;
- **its `message` is the error's words, and nothing else of the error is said:**
  Anthropic's error has no place for a code, the member to blame, or anything more. A
  body that isn't of the expected form, and a member refused by name, say where in their
  words, as the request wrote it, such as `messages[0].content`;
- **its `request_id` is the request's id,** as Anthropic's own servers say it beside the
  error: the one every answer on these paths says in its `request-id` header
  (`REQUEST_ID`), and the server's log names the request by (ADR 0050). A stream's
  `error` event says none, as Anthropic's API streams one: the stream's header says it.

A request's model, its messages, its instructions, `system` and the messages of the role
`system` among the others (ADR 0047), and the program's tools with its `tool_choice`, as
Anthropic's API takes them, read once for both requests of the paths
(`AnthropicRequest`): the count of its tokens (`AnthropicCountTokensRequest`) and a
message (`AnthropicCreateMessageRequest`, ADR 0044). A member is taken, refused by name,
or passed over, as a chat completion's are (`openai_format`). A block of an earlier
answer that holds what its model thought is passed over, whatever it says: what a model
thought isn't sent back to it. How many tokens they are, by Actio's own guess
(`tokens_count`):

    {"input_tokens": 42}

The program's tools are a chat completion's, in Anthropic's form (ADR 0046): passed on
to the model, run by none here, by the rules `openai_format` and `actio.chat.relay` hold
them to. An earlier answer's calls are its blocks of type `tool_use`, and their results
the blocks of type `tool_result` that open a `user` message after it; a tool's schema
and a call's input are JSON passed on as it came, by the chat completion's rule
(`openai_format.Schema`), and a call's thought's signature travels in the member a chat
completion's call has it in (ADR 0038).

And the answer of `POST /v1/messages`, whole (`message`), one block for each part of
what the model wrote, in its order, and then one for each call of a tool it made:

    {"id": "msg_…", "type": "message", "role": "assistant", "model": "standard",
     "content": [{"type": "thinking", "thinking": "…", "signature": ""},
                 {"type": "text", "text": "…"},
                 {"type": "tool_use", "id": "call_1", "name": "get_weather",
                  "input": {"city": "Izmir"}}],
     "stop_reason": "tool_use", "stop_sequence": null,
     "usage": {"input_tokens": 12, "output_tokens": 5,
               "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}

The same answer streamed, with `stream: true` (`MessageStream`, ADR 0045): server-sent
events, each an `event:` line that names its type and a `data:` line of compact JSON
whose `type` says the same, as Anthropic's API streams a message, and both of its SDKs
read it. `message_start` with the model's first piece, the message with nothing in it
yet, and Actio's guess at what its model reads; a block for each run of pieces of one
kind, the blocks of the whole answer, each a `content_block_start`, a
`content_block_delta` for each piece and a `content_block_stop`; then, once the request
is recorded, `message_delta`, why the model stopped and what was counted, and
`message_stop`:

    event: message_start
    data: {"type":"message_start","message":{"id":"msg_…","type":"message","role":"assistant","model":"standard","content":[],"stop_reason":null,"stop_sequence":null,"usage":{"input_tokens":12,"output_tokens":0,"cache_creation_input_tokens":0,"cache_read_input_tokens":0}}}

    event: content_block_start
    data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}

    event: content_block_delta
    data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"…"}}

    event: content_block_stop
    data: {"type":"content_block_stop","index":0}

    event: message_delta
    data: {"type":"message_delta","delta":{"stop_reason":"end_turn","stop_sequence":null},"usage":{"input_tokens":12,"output_tokens":5,"cache_creation_input_tokens":0,"cache_read_input_tokens":0}}

    event: message_stop
    data: {"type":"message_stop"}

A call of a tool is a block of its own, of three events, begun at the next place once the
block before it has stopped: its start, with its input empty, one delta with all of the
input as JSON's text, and its stop. A call comes whole here, never in fragments:

    event: content_block_start
    data: {"type":"content_block_start","index":1,"content_block":{"type":"tool_use","id":"call_1","name":"get_weather","input":{}}}

    event: content_block_delta
    data: {"type":"content_block_delta","index":1,"delta":{"type":"input_json_delta","partial_json":"{\"city\":\"Izmir\"}"}}

    event: content_block_stop
    data: {"type":"content_block_stop","index":1}

What goes wrong once a stream has begun is its last event, the error a whole answer
would have been given, and nothing follows it: no `content_block_stop`, no
`message_delta`, no `message_stop`:

    event: error
    data: {"type":"error","error":{"type":"api_error","message":"…"}}

Which responses get this form is `actio.api.problems`'s to say, from the request's path:
whoever raises an error raises a `Problem`, here as anywhere.

Where the plan of a key's account states a pace, a message's answers from its take on say
what the take left of the key's bucket, in the three headers Anthropic's API says a pace
of requests in, the moment its bucket is full again in RFC 3339 (`rate_limit_headers`,
ADR 0048):

    anthropic-ratelimit-requests-limit: 60
    anthropic-ratelimit-requests-remaining: 59
    anthropic-ratelimit-requests-reset: 2026-12-06T15:04:05Z
"""

import json
import uuid
from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal, Self

from fastapi.responses import JSONResponse
from pydantic import Discriminator, Field, Tag, model_validator
from pydantic_core import PydanticCustomError

from actio.api.body import Body
from actio.api.described import Described
from actio.api.openai_format import (
    GATEWAY_VALUES_AT_MOST,
    TOOL_NAME,
    ChatCompletionRequestToolCallExtraContent,
    ChatCompletionToolCallExtraContent,
    Schema,
    arguments_text,
    extra_of,
    signature_of,
    string_or_list,
)
from actio.chat.answering import Kind
from actio.chat.parts import Part, ReasoningPart, TextPart
from actio.chat.relay import Called, Handed, Piece
from actio.core.rate_limit import Left
from actio_llm import (
    Assistant,
    Message,
    MustCall,
    System,
    ToolCall,
    ToolResult,
    ToolSpec,
    User,
)

TYPES = {
    401: "authentication_error",
    403: "permission_error",
    404: "not_found_error",
    413: "request_too_large",
    429: "rate_limit_error",
    # This installation's own choice for a 503, which Anthropic's documentation names no
    # kind for: it can't right now, and may in a moment, as an overloaded server.
    503: "overloaded_error",
    504: "timeout_error",
    529: "overloaded_error",
}
"""An error's `type` by its status, where it is neither of the two below."""

API_ERROR = "api_error"
"""The `type` of any other status from 500 up."""

INVALID_REQUEST = "invalid_request_error"
"""The `type` of every other status."""


def error_type(status: int) -> str:
    """The `type` of an error of this status."""
    if status in TYPES:
        return TYPES[status]
    return API_ERROR if status >= 500 else INVALID_REQUEST


class AnthropicError(Described):
    """What went wrong, as Anthropic's API says it."""

    type: str
    """What kind of error it is, by its status alone: `authentication_error` for a 401,
    `permission_error` for a 403, `not_found_error` for a 404, `request_too_large` for a
    413, `rate_limit_error` for a 429, `overloaded_error` for a 503 or a 529,
    `timeout_error` for a 504, `api_error` for any other status from 500 up, and
    `invalid_request_error` for every other status."""
    message: str
    """What happened, in words a person can act on. For a body that isn't of the
    expected form, and for a member that is refused, they say where, as the request
    wrote it, such as `messages[0].content`."""


class AnthropicErrorResponse(Described):
    """An error on `/v1/messages` and every path below it, in the form Anthropic's API
    answers one, which its SDKs read. It carries the status and the headers of the error,
    such as `WWW-Authenticate` on a 401 and `Allow` on a 405, and `request-id`, which
    names the request, as every answer on these paths does."""

    type: Literal["error"]
    """Always `error`."""
    error: AnthropicError
    request_id: str
    """The id of the request this answers, as its `request-id` header says it: the one
    the server's log names the request by, to give to whoever looks into what
    happened."""


class AnthropicErrorEvent(Described):
    """What went wrong once a stream had begun, as its last event: the error the answer
    would have been given whole, with the status it would have had, but for the
    request's id, which the stream's `request-id` header says."""

    type: Literal["error"]
    """Always `error`."""
    error: AnthropicError


REQUEST_ID = "request-id"
"""The header every answer on the messages' paths names its request in, by the id the
server's log names it by, as Anthropic's API names its own, and both of its SDKs read
(ADR 0050)."""


def _error(status: int, message: str) -> AnthropicError:
    """What went wrong, with this status."""
    return AnthropicError(type=error_type(status), message=message)


def error_body(status: int, message: str, *, request_id: uuid.UUID) -> AnthropicErrorResponse:
    """An error of this status, in Anthropic's form, as a status answers it: with the id
    of the request it answers."""
    return AnthropicErrorResponse(
        type="error", error=_error(status, message), request_id=str(request_id)
    )


def error_response(
    status: int,
    message: str,
    *,
    request_id: uuid.UUID,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    """An error of this status, in Anthropic's form, with the request's id and these
    headers (`error_body`)."""
    return JSONResponse(
        error_body(status, message, request_id=request_id).model_dump(),
        status_code=status,
        headers=headers,
    )


# --- A key's pace, in an answer's headers ---------------------------------------------


def rate_limit_headers(left: Left) -> dict[str, str]:
    """What a request's take left of its key's pace, in the three headers Anthropic's API
    says a pace of requests in: the plan's number, the whole tokens left, none at a
    refusal, and the moment the bucket is full again (`reset_at`). No headers of tokens:
    nothing here is counted in tokens a minute (ADR 0048)."""
    return {
        "anthropic-ratelimit-requests-limit": str(left.size),
        "anthropic-ratelimit-requests-remaining": str(left.tokens),
        "anthropic-ratelimit-requests-reset": reset_at(left.full_at),
    }


def reset_at(moment: datetime) -> str:
    """When a bucket is full again, as Anthropic's `anthropic-ratelimit-*-reset` headers
    say it: RFC 3339, in UTC, ending in `Z`, at whole seconds, rounded up, so that it is
    never earlier than the moment itself: `2026-12-06T15:04:05Z`. And, in either form,
    when a window of the account's usage starts over (`actio.api.usage.usage_headers`):
    one writer of the moment for both."""
    whole = moment.astimezone(UTC)
    if whole.microsecond:
        whole = whole.replace(microsecond=0) + timedelta(seconds=1)
    return whole.strftime("%Y-%m-%dT%H:%M:%SZ")


# --- A request's messages -------------------------------------------------------------


class AnthropicContentBlock(Described):
    """A block of the instructions, or of a tool's result, as Anthropic's API takes one;
    and a block of a message of any type but a call of a tool and its result. Any member
    beside these, such as `cache_control` or `citations`, is passed over."""

    type: str
    """`text`. In an earlier answer, a block of type `thinking` or `redacted_thinking` is
    passed over too, whatever it holds: what a model thought isn't sent back to it. Any
    other block, such as an image or a document, is refused: in the instructions and in a
    tool's result only text is taken here, and in a message text, an earlier answer's
    calls of tools and their results."""
    text: str | None = None
    """What a block of type `text` says."""

    @model_validator(mode="after")
    def _says_something(self) -> Self:
        if self.type == "text" and self.text is None:
            raise PydanticCustomError("text_missing", "A block of type `text` needs its `text`")
        return self


AnthropicContent = Annotated[
    Annotated[str, Tag("text")] | Annotated[list[AnthropicContentBlock], Tag("list")],
    Discriminator(
        string_or_list,
        custom_error_type="content_type",
        custom_error_message="Input should be a string, or a list of blocks",
    ),
]


class AnthropicRequestToolUseBlock(Described):
    """A call of a tool in an earlier answer, as the answer gave it, which goes back to
    the model with the answer. Any member beside these, such as `caller` or
    `cache_control`, is passed over."""

    type: Literal["tool_use"]
    """Always `tool_use`."""
    id: str = Field(min_length=1)
    """The call's id, as the answer gave it: the result of the call names it as its
    `tool_use_id`."""
    name: str = Field(min_length=1)
    """The name of the tool called."""
    input: Schema
    """What it was called with, as the answer gave it: an object, 100 objects and lists
    inside each other at the most, itself included."""
    extra_content: ChatCompletionRequestToolCallExtraContent | None = None
    """What the answer gave beside the call, such as the thought's signature the model's
    server gave with it: send it back as it came. It goes on with the call to a model
    whose server wants it back. Left out, or `null`: nothing."""


class AnthropicRequestToolResultBlock(Described):
    """The result of a call of a tool that an earlier answer made, as the program sends it
    back, in a `user` message, before any text there. Any member beside these, such as
    `is_error` or `cache_control`, is passed over: the result's text is all the model is
    told."""

    type: Literal["tool_result"]
    """Always `tool_result`."""
    tool_use_id: str = Field(min_length=1)
    """The `id` of the call it is the result of, a block of type `tool_use` of an earlier
    answer in the request."""
    content: AnthropicContent | None = None
    """What the tool gave: a string, or a list of blocks of type `text`, whose texts are
    joined by a line break. Left out, `null` or empty: an empty result."""


def _kind_of(sent: Any) -> Any:
    """The `type` of a block, or of a tool, as it was sent, or as it was taken."""
    return sent.get("type") if isinstance(sent, dict) else getattr(sent, "type", None)


def _block_kind(sent: Any) -> str:
    """Which kind of block of a message `sent` is, by its `type`: a call of a tool, a
    tool's result, or any other, which its `type` alone says whether is taken. Each tag
    is words with a space, never a member's name a request could send: the framework
    says the tag in the place of a mistake, and `openai_format.what_is_wrong` leaves it
    out only when the request has no member of that name."""
    match _kind_of(sent):
        case "tool_use":
            return "a call"
        case "tool_result":
            return "a result"
        case _:
            return "a block"


AnthropicMessageBlock = Annotated[
    Annotated[AnthropicRequestToolUseBlock, Tag("a call")]
    | Annotated[AnthropicRequestToolResultBlock, Tag("a result")]
    | Annotated[AnthropicContentBlock, Tag("a block")],
    Discriminator(_block_kind),
]
"""A block of a message: of a call or a result, its members' form is checked, and one it
lacks is the form's mistake; of any other type, it is read as a block of the
instructions is, by its `type`, and its `text`, which only a block of text needs, so
that it is refused by name, never for a member it lacks."""

AnthropicMessageContent = Annotated[
    Annotated[str, Tag("text")] | Annotated[list[AnthropicMessageBlock], Tag("list")],
    Discriminator(
        string_or_list,
        custom_error_type="content_type",
        custom_error_message="Input should be a string, or a list of blocks",
    ),
]


class AnthropicMessage(Described):
    """A message of the conversation, in the form Anthropic's API takes one. Any member
    beside these is passed over."""

    role: str
    """`user`, what the person asks; `assistant`, an earlier answer; or `system`,
    instructions, which may stand anywhere among the messages. The model is sent every
    instruction of the request as one, before the conversation: the request's `system`
    first, then these, in their order. Any other role is refused."""
    content: AnthropicMessageContent
    """What the message says: a string, or a list of blocks of type `text`, whose texts
    are joined by a line break. An earlier answer's list holds its calls of tools too, of
    type `tool_use`, and what its model thought, which is passed over; and a `user`
    message's the results of those calls, of type `tool_result`, before any text. A
    `system` message's holds text alone, and one of nothing but blank space is no
    instruction."""


class AnthropicTool(Described):
    """A tool the program offers the model: the program runs it when the model calls it,
    and sends its result back in its next request. Nothing here runs a tool. Any member
    beside these, such as `cache_control`, `strict`, `input_examples` or
    `defer_loading`, is passed over: nothing here holds the input a model calls it with
    to its schema."""

    type: Literal["custom"] | None = None
    """`custom`, or left out: a tool the program runs. Any other type is refused, such as
    one of Anthropic's own tools, which its servers run or define: nothing here runs a
    tool."""
    name: str = Field(pattern=TOOL_NAME)
    """The name the model calls it by: 1 to 64 letters, digits, `_` and `-`. No two tools
    of a request may have the same."""
    description: str | None = None
    """What it does, which the model chooses by. Left out: nothing."""
    input_schema: Schema | None = None
    """The JSON Schema of its input, passed on to the model's server as it was sent: what
    that server makes of a schema it doesn't take is its own refusal. 100 objects and
    lists inside each other at the most, itself included. Left out, or `null`: it takes
    no input."""


class AnthropicOtherTool(Described):
    """A tool of another type than the program's own, such as one of Anthropic's, which
    its servers run or define: refused, whatever else it holds."""

    type: str
    """Any type but `custom`: refused."""


def _tool_kind(sent: Any) -> str:
    """Which kind of tool `sent` is, by its `type`: the program's own, of type `custom`
    or with none, or another, which is refused by name whatever else it holds. Its tags
    are words with a space, as a block's kind's are (`_block_kind`): `custom` would be
    taken for the member OpenAI's form of a tool has, `{"type": "custom", "custom":
    {…}}`, in the place of a mistake."""
    return "a tool of the program's" if _kind_of(sent) in (None, "custom") else "another tool"


AnthropicToolOffered = Annotated[
    Annotated[AnthropicTool, Tag("a tool of the program's")]
    | Annotated[AnthropicOtherTool, Tag("another tool")],
    Discriminator(_tool_kind),
]


class AnthropicToolChoice(Described):
    """Whether the model calls a tool, and how many calls its answer may hold. Any member
    beside these is passed over."""

    type: str
    """`auto`: the model decides. `any`: it has to call one of the request's tools.
    `tool`: it has to call the one `name` names, and a call of any other is dropped.
    `none`: it is shown no tools at all. Any other type is refused. With a call required,
    nothing of the answer is given before that call comes, streamed or not: what the
    model thought and wrote before it comes with it. An answer without it isn't given at
    all: the request fails, 502, streamed too, and what the model wrote is counted all
    the same, which the error says. A model whose server can't be told this may answer
    in words all the same."""
    name: str | None = None
    """Of a choice of type `tool`: the name of the tool the model has to call, one of the
    request's `tools`."""
    disable_parallel_tool_use: bool | None = None
    """`true`: the answer holds one call at most, the model's first, and those after it
    are dropped. `false`, or left out: as many as the model makes. The model's server
    isn't told."""


class AnthropicRequest(Body):
    """What both requests of the messages' paths hold, read the same way for each: the
    model, the conversation's messages, its instructions, and the tools the model may
    call."""

    values_at_most = GATEWAY_VALUES_AT_MOST

    model: str
    """The name of the model, as `GET /v1/models` lists it, such as `standard`."""
    messages: list[AnthropicMessage] = Field(min_length=1)
    """The conversation so far, oldest first, at least one message: taken in this order,
    and nothing added. A message of the role `system` is an instruction, wherever it
    stands: the model is sent the request's instructions as one, before the
    conversation."""
    system: AnthropicContent | None = None
    """Instructions: a string, or a list of blocks of type `text`, whose texts are joined
    by a line break. Left out, or nothing but blank space: none. The model is sent them
    first, and any message of the role `system` joined after them."""
    tools: list[AnthropicToolOffered] | None = Field(default=None, max_length=128)
    """The tools the model may call, 128 at the most, each one the program runs itself:
    the answer holds the calls, as blocks of type `tool_use`, and the program sends each
    result back in its next request, as a block of type `tool_result` in a `user`
    message. Nothing here runs a tool. The tools the model is shown are counted with the
    messages. Empty, or left out: none."""
    tool_choice: AnthropicToolChoice | None = None
    """Whether the model calls a tool, and how many calls its answer may hold. Left out:
    as the model decides, as many as it makes."""
    thread: Any = None
    """Refused unless it is `null`, or left out: no conversation is kept here between
    requests, so each request holds every message of its conversation. An SDK's tool
    runner keeps its conversation on the server unless it is told not to: created with
    its `thread` as false, it sends every message with each request."""

    def refused_of_its_own(self) -> str | None:
        """What of the request's own members is refused by name, in words that say where
        and what is taken instead, or `None`: asked after its `thread`, its tools and its
        `tool_choice`, and before its instructions and its messages (`refused`)."""
        return None


class AnthropicCountTokensRequest(AnthropicRequest):
    """A request's messages, instructions and tools, whose tokens are to be counted, in
    the form Anthropic's API takes them. Any member beside these, known to Anthropic's
    API or not, such as `thinking`, `metadata` or `output_config`, is passed over,
    whatever it says."""


class AnthropicThinking(Described):
    """Whether the model reasons before it answers. Any member beside `type`, such as
    `budget_tokens` or `display`, is passed over: a model is told only whether to
    reason."""

    type: Literal["enabled", "adaptive", "between_tools", "disabled"]
    """`disabled`: the model doesn't reason. Any other: it reasons as it does, and what it
    thought is the answer's first block, of type `thinking`."""


class AnthropicOutputConfig(Described):
    """What form the answer is to have. Any member beside `format`, such as `effort`, is
    passed over."""

    format: Any = None
    """Refused unless it is `null`, or left out: an answer is written as text here, in
    whatever form the model gives it, and never held to a form of JSON's."""


class AnthropicCreateMessageRequest(AnthropicRequest):
    """A request for an answer to a conversation's messages, whole or as it is written,
    in the form Anthropic's Messages API takes one. Any member beside these, known to
    Anthropic's API or not, such as `top_k`, `metadata` or `service_tier`, is passed
    over, whatever it says."""

    max_tokens: int | None = Field(default=None, ge=1)
    """The most tokens the answer may have, its thought included: never more than the
    model's own longest answer, nor than the usage limits of the key's account leave room
    for. Left out: as many as those allow."""
    stop_sequences: list[str] | None = Field(default=None, max_length=4)
    """Up to 4 strings at which the answer ends: none of them is in it, and the answer
    doesn't say which one ended it. Empty, or left out: none."""
    temperature: float | None = Field(default=None, ge=0, le=1)
    """How freely the model chooses its words, from 0 to 1. Left out: the model's own
    default."""
    top_p: float | None = Field(default=None, ge=0, le=1)
    """Of the words the model may choose next, the most likely that together have this
    share of the chance, from 0 to 1. Left out: the model's own default."""
    thinking: AnthropicThinking | None = None
    """Whether the model reasons before it answers: of a type other than `disabled`, as
    the model reasons; `disabled`, or left out, not at all. Refused for a model that
    can't reason."""
    stream: bool | None = None
    """`true`: the answer comes as it is written, in server-sent events, as Anthropic's
    API streams a message, from the model's first piece on. `false`, or left out: the
    answer comes whole."""
    output_config: AnthropicOutputConfig | None = None
    """What form the answer is to have: its `format` is refused, unless it is `null`, and
    anything else of it is passed over."""

    def refused_of_its_own(self) -> str | None:
        """An answer in JSON's form."""
        if self.output_config is not None and self.output_config.format is not None:
            return _at("output_config.format", JSON_FORM)
        return None


ROLES = frozenset({"user", "assistant", "system"})
"""The roles a message may have here: `system` for instructions among the messages."""

THOUGHTS = frozenset({"thinking", "redacted_thinking"})
"""The blocks of an earlier answer that hold what its model thought: passed over."""

TAKEN: dict[str, frozenset[str]] = {
    "user": frozenset({"text", "tool_result"}),
    "assistant": frozenset({"text", "tool_use", *THOUGHTS}),
    "system": frozenset({"text"}),
}
"""The types of the blocks a message of each role may hold."""

NO_THREAD = (
    "No conversation is kept here between requests: leave `thread` out, and send every"
    " message of the conversation with each request. An SDK's tool runner does so when it"
    " is created with its `thread` as false."
)
"""For a request that asks the server to hold its conversation, or to go on from one it
holds, as Anthropic's API does for a `thread`: both of its SDKs' tool runners ask so
unless they are told not to, and send the messages since the last answer alone."""

OTHER_TOOL = (
    "Only a tool the program runs is offered to a model here, of type `custom` or with no"
    " type: Anthropic's own tools, which its servers run or define, aren't."
)

SAME_NAME = "Two tools of this request have the same name: give each a name of its own."

CHOICE_TYPE = (
    "A `tool_choice` here is of type `auto`, `any`, `none`, or `tool` with the `name` of"
    " one of the request's tools."
)

CHOICE_UNNAMED = (
    "A `tool_choice` of type `tool` names the tool the model has to call: send its"
    " `name`, one of the request's tools."
)

NO_TOOL_TO_CALL = (
    "The request offers no tool, so none can be required: send its `tools`, or leave"
    " `tool_choice` out."
)

NOT_OFFERED = (
    "`tool_choice` names a tool that `tools` doesn't offer: name one of them, by its `name`."
)

JSON_FORM = (
    "An answer is written as text here, never in JSON's form: leave `output_config.format` out."
)

NOT_TEXT_IN_SYSTEM = (
    "Only text is taken in the instructions here: send `system` as a string, or as a list"
    " of blocks of type `text`."
)

ROLE = "A message's role here is `user`, `assistant`, or `system` for instructions."

NOTHING_SAID = (
    "The messages hold nothing but blank instructions, which are none: send a message"
    " that says something, such as a `user` message with what is asked."
)
"""For a request that leaves nothing to ask a model with: every one of its messages a
`system` message of nothing but blank space, and no instructions in `system` either."""

NOT_TAKEN = {
    "user": (
        "A `user` message here holds blocks of type `text`, and of type `tool_result` for"
        " the result of an earlier answer's call: send its `content` as a string, or as a"
        " list of such blocks."
    ),
    "assistant": (
        "An earlier answer here holds blocks of type `text`, of type `tool_use` for its"
        " calls of tools, and of type `thinking` or `redacted_thinking`, which are passed"
        " over: send its `content` as a string, or as a list of such blocks."
    ),
    "system": (
        "A `system` message here holds blocks of type `text` alone: send its `content` as a"
        " string, or as a list of such blocks."
    ),
}
"""For a block a message of each role doesn't hold: an image, a document, a call of a
tool in a `user` message, a result in an earlier answer, anything but text in a `system`
message, or a block of any other type."""

RESULT_AFTER_TEXT = (
    "A tool's result comes before any text in its message: send the blocks of type"
    " `tool_result` first, then the words."
)

UNANSWERED = (
    "A tool's result is the result of a call that an earlier answer in the request made:"
    " its `tool_use_id` is the `id` of no block of type `tool_use` before it."
)

NOT_TEXT_IN_RESULT = (
    "Only text is taken in a tool's result here: send its `content` as a string, or as a"
    " list of blocks of type `text`."
)

type Block = AnthropicContentBlock | AnthropicRequestToolUseBlock | AnthropicRequestToolResultBlock


def refused(request: AnthropicRequest) -> str | None:
    """Why `request` is refused, in words that say where and what is taken instead, or
    `None`: the first of its members refused by name, a `thread` before anything, since
    a request that counts on a conversation kept here holds only part of it; then its
    tools' and its `tool_choice`'s, then each request's own
    (`AnthropicRequest.refused_of_its_own`), then a block of the instructions that isn't
    text, then a message's (`_refused_in`), and last, messages that are blank
    instructions alone, with none in `system`: no neutral message would be left of them
    (`messages_of`), and a model is asked with one at the least. Never what was sent: a
    name, an id or a text."""
    if request.thread is not None:
        return _at("thread", NO_THREAD)
    if (found := _refused_tools(request)) is not None:
        return found
    if (found := _refused_choice(request)) is not None:
        return found
    if (own := request.refused_of_its_own()) is not None:
        return own
    if isinstance(request.system, list):
        for number, block in enumerate(request.system):
            if block.type != "text":
                return _at(f"system[{number}].type", NOT_TEXT_IN_SYSTEM)
    called: set[str] = set()  # the ids of the calls the earlier answers so far made
    for number, message in enumerate(request.messages):
        if (found := _refused_in(message, f"messages[{number}]", called)) is not None:
            return found
        if message.role == "assistant":
            called.update(call.id for call in _calls_in(message.content))
    if not _text_of(request.system).strip() and all(
        message.role == "system" and not _text_of(message.content).strip()
        for message in request.messages
    ):
        return _at("messages", NOTHING_SAID)
    return None


def _at(place: str, said: str) -> str:
    """What is refused at `place`, as the request wrote it: Anthropic's error has no
    member of its own for it."""
    return f"`{place}`: {said}"


def _refused_tools(request: AnthropicRequest) -> str | None:
    """The first of the request's tools that is refused by name, if any: one of another
    type than the program's own, whatever else it holds, or one whose name an earlier
    tool has."""
    named: set[str] = set()
    for number, tool in enumerate(request.tools or ()):
        if not isinstance(tool, AnthropicTool):
            return _at(f"tools[{number}].type", OTHER_TOOL)
        if tool.name in named:
            return _at(f"tools[{number}].name", SAME_NAME)
        named.add(tool.name)
    return None


def _refused_choice(request: AnthropicRequest) -> str | None:
    """Why the request's `tool_choice` is refused, if it is: a type that isn't taken
    here, a tool to call that it doesn't name, or a call required that no tool of the
    request can be. Never the name it sent."""
    choice = request.tool_choice
    if choice is None:
        return None
    if choice.type not in ("auto", "any", "tool", "none"):
        return _at("tool_choice.type", CHOICE_TYPE)
    if choice.type == "tool" and not choice.name:
        return _at("tool_choice.name", CHOICE_UNNAMED)
    if choice.type in ("any", "tool") and not request.tools:
        return _at("tool_choice", NO_TOOL_TO_CALL)
    names = {tool.name for tool in request.tools or () if isinstance(tool, AnthropicTool)}
    if choice.type == "tool" and choice.name not in names:
        return _at("tool_choice.name", NOT_OFFERED)
    return None


def _refused_in(message: AnthropicMessage, at: str, called: set[str]) -> str | None:
    """What of `message`, at `at` in its request, is refused, if anything: a role other
    than `user`, `assistant` and `system`; a block that a message of its role doesn't
    hold, anything but text in a `system` message among them; and of a tool's result,
    one after a block of text, one whose `tool_use_id` is the id of no call before it,
    and a block in it that isn't text. `called`: the ids of the calls that the earlier
    answers before it made."""
    if message.role not in ROLES:
        return _at(f"{at}.role", ROLE)
    if isinstance(message.content, str):
        return None
    worded = False  # whether a block of text came before
    for place, block in enumerate(message.content):
        where = f"{at}.content[{place}]"
        if block.type not in TAKEN[message.role]:
            return _at(f"{where}.type", NOT_TAKEN[message.role])
        if isinstance(block, AnthropicRequestToolResultBlock):
            # Anthropic's API takes the results first, and words between an answer's
            # calls and their results are what models' servers refuse.
            if worded:
                return _at(f"{where}.type", RESULT_AFTER_TEXT)
            if block.tool_use_id not in called:
                return _at(f"{where}.tool_use_id", UNANSWERED)
            for inner, part in enumerate(_blocks_of(block.content)):
                if part.type != "text":
                    return _at(f"{where}.content[{inner}].type", NOT_TEXT_IN_RESULT)
        worded = worded or block.type == "text"
    return None


def _blocks_of(content: str | list[AnthropicContentBlock] | None) -> list[AnthropicContentBlock]:
    """The blocks of a content that may be a string, or nothing: none for either."""
    return content if isinstance(content, list) else []


def _calls_in(content: str | Sequence[Block]) -> tuple[ToolCall, ...]:
    """The calls of tools an earlier answer's content made, in their order, in the
    neutral format: each with its input as it was taken, and the signature it came back
    with, as it came, by a chat completion's rule (`openai_format.signature_of`)."""
    if isinstance(content, str):
        return ()
    return tuple(
        ToolCall(block.id, block.name, block.input, signature_of(block.extra_content))
        for block in content
        if isinstance(block, AnthropicRequestToolUseBlock)
    )


def messages_of(request: AnthropicRequest) -> list[Message]:
    """The messages of a request that nothing in was refused (`refused`), in the neutral
    format: the instructions first, as they were sent, unless they hold nothing but blank
    space, as two empty blocks do, which are no instructions; and then each message in
    the order sent, and nothing added. A `system` message is a `System` of its text at
    its place, a list's text blocks joined by a line break, and none when it holds
    nothing but blank space: a model's client sends them all as one, before the
    conversation (ADR 0047). An earlier answer is an `Assistant` with its text, a list's
    text blocks joined by a line break, what its model thought left out, and its calls of
    tools in their order (`_calls_in`). A `user` message is first a `ToolResult` for each
    of its results, in their order, named by the tool of the latest call before it of its
    id; and then, when it holds a block of text, or holds no result at all, a `User` of
    its text."""
    made: list[Message] = []
    instructions = _text_of(request.system)
    if instructions.strip():
        made.append(System(instructions))
    called: dict[str, str] = {}  # each call's id, and the name of the tool it called
    for message in request.messages:
        content = message.content
        if message.role == "system":
            if (said := _text_of(content)).strip():
                made.append(System(said))
            continue
        if message.role == "assistant":
            calls = _calls_in(content)
            called.update((call.id, call.name) for call in calls)
            made.append(Assistant(_text_of(content), tool_calls=calls))
            continue
        # A role that isn't one of the three was refused: none is taken for another here.
        if isinstance(content, str):
            made.append(User(content))
            continue
        results = [block for block in content if isinstance(block, AnthropicRequestToolResultBlock)]
        made.extend(
            ToolResult(
                result.tool_use_id, called.get(result.tool_use_id, ""), _text_of(result.content)
            )
            for result in results
        )
        if not results or any(block.type == "text" for block in content):
            made.append(User(_text_of(content)))
    return made


def _text_of(content: str | Sequence[Block] | None) -> str:
    """The text of a message's content, of the instructions or of a tool's result: a
    string as it is, and a list's blocks of text joined by a line break."""
    if isinstance(content, str):
        return content
    return "\n".join(
        block.text or ""
        for block in content or ()
        if isinstance(block, AnthropicContentBlock) and block.type == "text"
    )


def tools_of(request: AnthropicRequest) -> tuple[ToolSpec, ...]:
    """The tools a request that nothing in was refused (`refused`) offers its model, in
    the neutral format, in the order sent: none when it offers none, or its
    `tool_choice` is of type `none`, which shows the model none at all, as a chat
    completion's "none" does. Each with its description, empty for none, and its schema
    as it was taken, or one of no input for none."""
    if request.tool_choice is not None and request.tool_choice.type == "none":
        return ()
    return tuple(
        ToolSpec(
            tool.name,
            tool.description or "",
            {"type": "object", "properties": {}}
            if tool.input_schema is None
            else tool.input_schema,
        )
        for tool in request.tools or ()
        if isinstance(tool, AnthropicTool)
    )


def must_call(request: AnthropicRequest) -> MustCall | None:
    """The call of a tool that a request requires of its model, by its `tool_choice`: of
    any tool, `any`, or of the one it names, `tool`. `None`: the model decides, or calls
    none."""
    choice = request.tool_choice
    if choice is None:
        return None
    if choice.type == "any":
        return MustCall()
    if choice.type == "tool" and choice.name:
        return MustCall(choice.name)
    return None


def one_call(request: AnthropicRequest) -> bool:
    """Whether the request's answer holds one call of a tool at most: when its
    `tool_choice` says `disable_parallel_tool_use` is `true`."""
    choice = request.tool_choice
    return choice is not None and choice.disable_parallel_tool_use is True


def thinks(request: AnthropicCreateMessageRequest) -> bool:
    """Whether the request asks its model to reason before it answers: by any type of
    `thinking` but `disabled`."""
    return request.thinking is not None and request.thinking.type != "disabled"


def stops(request: AnthropicCreateMessageRequest) -> tuple[str, ...]:
    """The strings at which the request's answer ends."""
    return tuple(request.stop_sequences or ())


def streams(request: AnthropicCreateMessageRequest) -> bool:
    """Whether the request asks for its answer as it is written."""
    return request.stream is True


# --- How many tokens they are ---------------------------------------------------------


class AnthropicTokensCount(Described):
    """How many tokens a request's messages, its instructions and the tools its model is
    shown are, in the form Anthropic's API says it."""

    input_tokens: int
    """About how many tokens the messages, the instructions and the tools the model is
    shown are to the model named, with what its template adds around them, by Actio's own
    guess: the guess the model's room, its provider's budget and the credits held for a
    request go by. Not a count of the model's own tokenizer, which may say another
    number."""


def tokens_count(tokens: int) -> AnthropicTokensCount:
    """What a request whose messages, instructions and tools are `tokens` is said to be."""
    return AnthropicTokensCount(input_tokens=tokens)


# --- A message, whole -----------------------------------------------------------------


type AnthropicStopReason = Literal[
    "end_turn", "max_tokens", "model_context_window_exceeded", "refusal", "tool_use"
]

STOP_REASONS: dict[str, AnthropicStopReason] = {
    "stop": "end_turn",
    "length": "max_tokens",
    "context_window": "model_context_window_exceeded",
    # Anthropic's API has no word for an answer its server's time cut: it was cut, and
    # reached the most it could be.
    "time_limit": "max_tokens",
    "content_filter": "refusal",
}
"""Why the model stopped, in Anthropic's words, by the words an ending is recorded with,
for an answer that holds no call of a tool. Any other is `end_turn`. No model's server
says which stop sequence ended its answer, so an answer that stopped at one is
`end_turn` too, and never `stop_sequence`. And one whose server says that its model
stopped to call a tool, `tool_calls`, though it holds no call, is `end_turn` as well,
never `tool_use`: a program that read that word would look for a call that isn't
there."""

ENDED_BY_ITSELF = frozenset({"stop", "tool_calls"})
"""The words an answer that its model ended, and no limit cut, is recorded with: one that
holds a call of a tool is `tool_use` then, whichever its server said (`_stop_reason`)."""


class AnthropicTextBlock(Described):
    """A block of the model's words."""

    type: Literal["text"]
    """Always `text`."""
    text: str
    """What the model wrote."""


class AnthropicThinkingBlock(Described):
    """A block of what the model thought before it wrote its words."""

    type: Literal["thinking"]
    """Always `thinking`."""
    thinking: str
    """What the model thought."""
    signature: str
    """Always empty: no signature of a thought is given here. Sent back in a later
    request, the block is passed over, whatever it holds."""


class AnthropicToolUseBlock(Described):
    """A call of one of the request's tools. The program runs the tool, and sends back its
    result in its next request, as a block of type `tool_result` whose `tool_use_id` is
    this call's `id`, in a `user` message after this answer, which it sends back with
    this block among its `content`."""

    type: Literal["tool_use"]
    """Always `tool_use`."""
    id: str
    """The call's id, as the model's server gave it, or `call_1` and on when it gave
    none."""
    name: str
    """The name of the tool called, as the request's `tools` named it."""
    input: dict[str, Any]
    """What the model called it with: an object. Nothing here holds it to the tool's
    `input_schema`: the program checks it before it runs the tool. In a stream,
    `content_block_start` says it empty, and the block's one `content_block_delta` says
    it whole."""
    extra_content: ChatCompletionToolCallExtraContent | None = Field(
        default=None, exclude_if=lambda extra: extra is None
    )
    """What the model's server gave with the call, such as the signature of the model's
    thought that the Gemini API gives: send it back with the call, as it came, in the
    next request. Left out when it gave nothing."""


AnthropicContentBlockOut = Annotated[
    AnthropicTextBlock | AnthropicThinkingBlock | AnthropicToolUseBlock,
    Field(discriminator="type"),
]


class AnthropicUsage(Described):
    """The tokens counted for the request, which its account's usage was counted by: the
    model's server's own count where it gave one that can be right, otherwise Actio's
    guess, and zeros when nothing was counted. The three members of what was read
    together are all of it."""

    input_tokens: int
    """The tokens read that its server didn't read from its cache: the messages, the
    instructions, and what the model's template adds to them, but those of
    `cache_read_input_tokens`."""
    output_tokens: int
    """The tokens written: the answer, and the thought before it."""
    cache_creation_input_tokens: int
    """Always 0: nothing here writes to a cache on a request's behalf."""
    cache_read_input_tokens: int
    """The tokens read that its server read again from its cache."""


class AnthropicMessageResponse(Described):
    """A whole answer, as Anthropic's Messages API gives a message."""

    id: str
    """The request's own id, after `msg_`. Its row of the usage ledger is kept under
    it."""
    type: Literal["message"]
    """Always `message`."""
    role: Literal["assistant"]
    """Always `assistant`."""
    model: str
    """The name of the model that wrote the answer, as `GET /v1/models` lists it: the one
    asked, or one asked in its place."""
    content: list[AnthropicContentBlockOut]
    """What the model wrote, a block for each part of it, in the order written: what it
    thought, of type `thinking`, and its words, of type `text`; and after them a block of
    type `tool_use` for each call of the request's tools it made, in the order made.
    Empty when it wrote nothing."""
    stop_reason: AnthropicStopReason
    """Why the model stopped: `tool_use` when it finished with a call of a tool among its
    blocks; `end_turn` when it finished without one, at a stop sequence too; `max_tokens`
    when the answer was cut, at its longest or at its server's time for a whole answer;
    `model_context_window_exceeded` at the end of the model's window; and `refusal` when
    its provider's filter cut it. An answer that was cut says so, with the calls it
    holds."""
    stop_sequence: None
    """Always `null`: no model's server says which stop sequence ended its answer, so an
    answer that stopped at one says `end_turn`."""
    usage: AnthropicUsage


def usage(*, read: int, from_cache: int, written: int) -> AnthropicUsage:
    """The tokens counted for a request, as Anthropic's API says them: of the `read`,
    those `from_cache` apart, so that the members of what was read add up to it; and
    those `written`."""
    return AnthropicUsage(
        input_tokens=read - from_cache,
        output_tokens=written,
        cache_creation_input_tokens=0,
        cache_read_input_tokens=from_cache,
    )


def message(
    request_id: uuid.UUID,
    *,
    model: str,
    parts: Sequence[Part],
    finish_reason: str | None,
    counted: AnthropicUsage,
    calls: Sequence[ToolCall] = (),
) -> AnthropicMessageResponse:
    """The whole answer to the request called `request_id`: what the model called `model`
    wrote, `parts`, each a block of its own in its order, and after them the `calls` of
    tools it made, a block each in the order made; why it stopped, from the words its
    ending is recorded with and whether it holds a call (`_stop_reason`); and the tokens
    `counted` for it."""
    return AnthropicMessageResponse(
        id=f"msg_{request_id}",
        type="message",
        role="assistant",
        model=model,
        content=[
            # A request's answer holds no part of a call of the chat's tools: its calls
            # are its program's, below.
            *(_block(part) for part in parts if isinstance(part, TextPart | ReasoningPart)),
            *(_called(call, dict(call.arguments)) for call in calls),
        ],
        stop_reason=_stop_reason(finish_reason, called=bool(calls)),
        stop_sequence=None,
        usage=counted,
    )


def _stop_reason(finish_reason: str | None, *, called: bool) -> AnthropicStopReason:
    """Why the model stopped, in Anthropic's words, from the words its ending is recorded
    with, for a whole answer and a stream alike: `tool_use` for an answer that holds a
    call of a tool, when its model ended it (`ENDED_BY_ITSELF`), never by its server's
    word alone, since a program runs the tools it finds by that word, and none beside
    `end_turn`; otherwise by `STOP_REASONS`, so that an answer cut with a call in it says
    that it was cut."""
    if called and finish_reason in ENDED_BY_ITSELF:
        return "tool_use"
    return STOP_REASONS.get(finish_reason or "", "end_turn")


def _block(part: TextPart | ReasoningPart) -> AnthropicTextBlock | AnthropicThinkingBlock:
    """A part of what the model wrote, as a block of the answer's content: a thought, with
    no signature, or words."""
    if isinstance(part, ReasoningPart):
        return AnthropicThinkingBlock(type="thinking", thinking=part.text, signature="")
    return AnthropicTextBlock(type="text", text=part.text)


def _called(call: ToolCall, given: dict[str, Any]) -> AnthropicToolUseBlock:
    """A call of a tool, as a block of the answer's content, with `given` as its input:
    the call's arguments in a whole answer, and nothing in the event that begins its
    block in a stream. Its id as the model's server gave it, made storable, never one of
    Anthropic's own; and the signature its server gave with it, in the member a chat
    completion's call says it in, by that one rule (`openai_format.extra_of`)."""
    return AnthropicToolUseBlock(
        type="tool_use", id=call.id, name=call.name, input=given, extra_content=extra_of(call)
    )


# --- A message, streamed --------------------------------------------------------------


class AnthropicStartUsage(Described):
    """What a streamed message says of its tokens at its start, where nothing is counted
    yet: Actio's guess at what its model reads, and nothing else. `message_delta` says
    what was counted, once the answer is whole, and replaces all four."""

    input_tokens: int
    """About how many tokens the model that writes the answer reads, by Actio's own
    guess: the number `POST /v1/messages/count_tokens` answers for the same messages,
    instructions and tools, and the same model. Not a count: `message_delta` says what
    was counted."""
    output_tokens: int
    """Always 0: nothing is written yet."""
    cache_creation_input_tokens: int
    """Always 0: nothing here writes to a cache on a request's behalf."""
    cache_read_input_tokens: int
    """Always 0 here: what its server read from its cache is said in `message_delta`."""


class AnthropicMessageBegun(Described):
    """A streamed message as its first event says it: who writes it, and nothing written
    yet. The events after it add the blocks, why the model stopped and what was
    counted."""

    id: str
    """The request's own id, after `msg_`. Its row of the usage ledger is kept under
    it."""
    type: Literal["message"]
    """Always `message`."""
    role: Literal["assistant"]
    """Always `assistant`."""
    model: str
    """The name of the model that writes the answer, as `GET /v1/models` lists it: the one
    asked, or one asked in its place."""
    content: list[AnthropicContentBlockOut]
    """Always empty: each block comes in the events after this one."""
    stop_reason: None
    """Always `null`: `message_delta` says why the model stopped."""
    stop_sequence: None
    """Always `null`."""
    usage: AnthropicStartUsage
    """What the model reads, by Actio's guess: nothing is counted yet."""


class AnthropicMessageStartEvent(Described):
    """A stream's first event, with the model's first piece: the message, with nothing in
    it yet."""

    type: Literal["message_start"]
    """Always `message_start`."""
    message: AnthropicMessageBegun
    """The message as it begins."""


class AnthropicContentBlockStartEvent(Described):
    """A block of the answer begins: a run of the model's pieces of one kind, what it
    thought or its words, as the whole answer has a block for each; or a call of a tool.
    The block before it, if there is one, has stopped."""

    type: Literal["content_block_start"]
    """Always `content_block_start`."""
    index: int
    """The block's place in the message's content, from 0, in the order the blocks
    begin."""
    content_block: AnthropicContentBlockOut
    """The block, with nothing in it yet: of type `thinking`, its `thinking` and its
    `signature` empty, or of type `text`, its `text` empty, or of type `tool_use`, its
    id, its name and the signature its model's server gave with it, if any, and its
    `input` empty. What it holds comes in the events after it, and a thought's signature
    stays empty."""


class AnthropicThinkingDelta(Described):
    """The next piece of what the model thinks, in a block of type `thinking`."""

    type: Literal["thinking_delta"]
    """Always `thinking_delta`."""
    thinking: str
    """The next of what the model thinks."""


class AnthropicTextDelta(Described):
    """The next piece of the model's words, in a block of type `text`."""

    type: Literal["text_delta"]
    """Always `text_delta`."""
    text: str
    """The next of the model's words."""


class AnthropicInputJsonDelta(Described):
    """The input of a call of a tool, in its block of type `tool_use`: all of it, in one
    piece."""

    type: Literal["input_json_delta"]
    """Always `input_json_delta`."""
    partial_json: str
    """What the model called the tool with, as JSON's compact text of an object, its
    characters as they are: whole, since a call comes whole here, never in fragments,
    and `{}` for nothing."""


AnthropicBlockDelta = Annotated[
    AnthropicThinkingDelta | AnthropicTextDelta | AnthropicInputJsonDelta,
    Field(discriminator="type"),
]


class AnthropicContentBlockDeltaEvent(Described):
    """One more piece of the block that is open, as the model wrote it; or, of a call of a
    tool, all of its input."""

    type: Literal["content_block_delta"]
    """Always `content_block_delta`."""
    index: int
    """The place of the block the piece belongs to."""
    delta: AnthropicBlockDelta
    """The piece."""


class AnthropicContentBlockStopEvent(Described):
    """A block is whole: a piece of the other kind, or a call of a tool, comes next, or
    the answer has ended. A call's block stops right after its input."""

    type: Literal["content_block_stop"]
    """Always `content_block_stop`."""
    index: int
    """The place of the block that stopped."""


class AnthropicMessageDelta(Described):
    """How a streamed message ended, as the whole message says it."""

    stop_reason: AnthropicStopReason
    """Why the model stopped, as the whole message says it: `tool_use` when it finished
    with a call of a tool among its blocks; `end_turn` when it finished without one, at a
    stop sequence too; `max_tokens` when the answer was cut, at its longest or at its
    server's time for a whole answer; `model_context_window_exceeded` at the end of the
    model's window; and `refusal` when its provider's filter cut it."""
    stop_sequence: None
    """Always `null`: no model's server says which stop sequence ended its answer."""


class AnthropicMessageDeltaEvent(Described):
    """The answer is whole, and counted: why the model stopped, and the tokens counted.
    Said only once the request's cost is recorded."""

    type: Literal["message_delta"]
    """Always `message_delta`."""
    delta: AnthropicMessageDelta
    """Why the model stopped, which `message_start` said as `null`."""
    usage: AnthropicUsage
    """The tokens counted for the request, as the whole message says them: all four, in
    place of what `message_start` said."""


class AnthropicMessageStopEvent(Described):
    """A stream's last event, once the message is whole and counted."""

    type: Literal["message_stop"]
    """Always `message_stop`."""


AnthropicEvent = (
    AnthropicMessageStartEvent
    | AnthropicContentBlockStartEvent
    | AnthropicContentBlockDeltaEvent
    | AnthropicContentBlockStopEvent
    | AnthropicMessageDeltaEvent
    | AnthropicMessageStopEvent
    | AnthropicErrorEvent
)
"""The events of a streamed message: the six of an answer, and the error that ends one
that went wrong once it had begun, the error's of a whole answer without the request's
id."""

type AnthropicStreamEvent = Annotated[
    AnthropicEvent,
    Field(
        discriminator="type",
        description="One event of a streamed message, as Anthropic's API streams one: the"
        " JSON of its `data:` line, whose `type` names the event, as the `event:` line"
        " before it does. `message_start` comes with the model's first piece; then, for"
        " each block of the answer, `content_block_start`, a `content_block_delta` for each"
        " piece, or of a call of a tool one with all of its input, and"
        " `content_block_stop`; then `message_delta` and `message_stop`, once the"
        " answer is whole and counted. What goes wrong once the stream has begun is its"
        " last event, `error`, and nothing comes after it.",
    ),
]
"""Any event of a streamed message, by its `type`, as the API's description says it."""

EVENT_SCHEMA = "#/components/schemas/AnthropicStreamEvent"
"""Where the API's description has the schema of a streamed message's events. No route
answers with one as its model, so the framework would leave it out:
`actio.api.gateway.describe_streams` puts it there."""


def _begun_block(kind: Kind) -> AnthropicTextBlock | AnthropicThinkingBlock:
    """The block a run of pieces of this kind begins, with nothing in it yet."""
    if kind == "reasoning":
        return AnthropicThinkingBlock(type="thinking", thinking="", signature="")
    return AnthropicTextBlock(type="text", text="")


def _delta(kind: Kind, text: str) -> AnthropicThinkingDelta | AnthropicTextDelta:
    """A piece of this kind, as the open block's next."""
    if kind == "reasoning":
        return AnthropicThinkingDelta(type="thinking_delta", thinking=text)
    return AnthropicTextDelta(type="text_delta", text=text)


class MessageStream:
    """The events of one streamed message, written by the model called `model`, and of the
    request called `request_id`, whose model reads `reads` tokens by Actio's guess. A
    block is a run of pieces of one kind: it begins with the first piece of its kind, and
    stops when a piece of the other kind, or a call of a tool, comes, before that one's
    block begins, or when the answer has ended. So the stream's blocks of pieces are the
    whole answer's, one for each of its parts (`message`). A call of a tool is a block of
    its own, begun, said whole and stopped at once, in the order it was handed on."""

    def __init__(self, request_id: uuid.UUID, model: str, *, reads: int) -> None:
        self._request_id = request_id
        self._model = model
        self._reads = reads
        self._blocks = 0
        """How many blocks have begun: the next one's place."""
        self._open: Kind | None = None
        """The kind of the block of pieces that is open, the last to begin, or `None`
        before the first, and after a call's."""
        self._called = False
        """Whether a call of a tool was handed on: the answer holds one."""

    def begun(self) -> bytes:
        """The first event: the message, with nothing in it yet, and what its model reads,
        by guess."""
        return event(
            AnthropicMessageStartEvent(
                type="message_start",
                message=AnthropicMessageBegun(
                    id=f"msg_{self._request_id}",
                    type="message",
                    role="assistant",
                    model=self._model,
                    content=[],
                    stop_reason=None,
                    stop_sequence=None,
                    usage=AnthropicStartUsage(
                        input_tokens=self._reads,
                        output_tokens=0,
                        cache_creation_input_tokens=0,
                        cache_read_input_tokens=0,
                    ),
                ),
            )
        )

    def handed(self, handed: Handed) -> Iterator[bytes]:
        """The events of one piece of the answer, as it was handed on: when it is the
        first of a run of its kind, the open block's stop, if one is open, and its own
        block's begin; then the piece. Or of one call of a tool: the open block's stop, if
        one is open, and the call's block, its begin with its input empty, its input whole
        as JSON's text, by the rule a chat completion's `arguments` are written by
        (`openai_format.arguments_text`), and its stop."""
        match handed:
            case Called(call=call):
                if self._open is not None:
                    yield self._stopped()
                    self._open = None
                yield event(
                    AnthropicContentBlockStartEvent(
                        type="content_block_start",
                        index=self._blocks,
                        content_block=_called(call, {}),
                    )
                )
                yield event(
                    AnthropicContentBlockDeltaEvent(
                        type="content_block_delta",
                        index=self._blocks,
                        delta=AnthropicInputJsonDelta(
                            type="input_json_delta", partial_json=arguments_text(call)
                        ),
                    )
                )
                yield event(
                    AnthropicContentBlockStopEvent(type="content_block_stop", index=self._blocks)
                )
                self._blocks += 1
                self._called = True
            case Piece(kind=kind, text=text):
                if kind != self._open:
                    if self._open is not None:
                        yield self._stopped()
                    yield event(
                        AnthropicContentBlockStartEvent(
                            type="content_block_start",
                            index=self._blocks,
                            content_block=_begun_block(kind),
                        )
                    )
                    self._open = kind
                    self._blocks += 1
                yield event(
                    AnthropicContentBlockDeltaEvent(
                        type="content_block_delta",
                        index=self._blocks - 1,
                        delta=_delta(kind, text),
                    )
                )

    def ended(
        self, finish_reason: str | None, *, read: int, from_cache: int, written: int
    ) -> Iterator[bytes]:
        """The last events, once the request is recorded: the open block's stop, if one
        is open, why the model stopped, from the words its ending is recorded with and
        whether a call was handed on, as the whole message says it (`_stop_reason`), and
        the tokens counted, of the `read`, those `from_cache` apart, and those `written`
        (`usage`); and the message's stop."""
        if self._open is not None:
            yield self._stopped()
        yield event(
            AnthropicMessageDeltaEvent(
                type="message_delta",
                delta=AnthropicMessageDelta(
                    stop_reason=_stop_reason(finish_reason, called=self._called),
                    stop_sequence=None,
                ),
                usage=usage(read=read, from_cache=from_cache, written=written),
            )
        )
        yield event(AnthropicMessageStopEvent(type="message_stop"))

    def _stopped(self) -> bytes:
        """The open block's stop."""
        return event(
            AnthropicContentBlockStopEvent(type="content_block_stop", index=self._blocks - 1)
        )


def event(made: AnthropicEvent) -> bytes:
    """One event of a streamed message, as a server-sent event: an `event:` line with its
    type, a `data:` line of compact JSON, its text as it is, and an empty line. A line
    break inside a text is escaped by JSON, so an event's data is always one line. Both
    of Anthropic's SDKs skip an event without its `event:` line."""
    data = json.dumps(made.model_dump(mode="json"), separators=(",", ":"), ensure_ascii=False)
    return f"event: {made.type}\ndata: {data}\n\n".encode()


def error_event(status: int, message: str) -> bytes:
    """What went wrong once a stream had begun, as its last event: the error the answer
    would have been given whole, with this status, which the event itself has no place
    for, and without the request's id, as Anthropic's API streams one: the stream's
    `request-id` header says it."""
    return event(AnthropicErrorEvent(type="error", error=_error(status, message)))
