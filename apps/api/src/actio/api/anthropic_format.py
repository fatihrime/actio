"""Anthropic's form, written in one place: what a program that speaks Anthropic's Messages
API sends and reads on the developer gateway's messages' paths, `/v1/messages` and every
path below it, as `openai_format` is the one place for OpenAI's, which the rest of `/v1/`
has (ADR 0043).

An error, with the status and the headers the error had:

    {"type": "error",
     "error": {"type": "not_found_error",
               "message": "No model is called that. GET /v1/models lists them."}}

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
- **no `request_id`,** which Anthropic's own servers say beside the error, and no
  `request-id` header: nothing here names a refused request by an id, and a made-up one
  would read as a fact.

A request's model, its messages and its instructions, `system`, as Anthropic's API takes
them, text alone, read once for both requests of the paths (`AnthropicRequest`): the
count of its tokens (`AnthropicCountTokensRequest`) and a message asked whole
(`AnthropicCreateMessageRequest`, ADR 0044). A member is taken, refused by name, or
passed over, as a chat completion's are (`openai_format`). A block of an earlier answer
that holds what its model thought is passed over, whatever it says: what a model thought
isn't sent back to it. How many tokens they are, by Actio's own guess (`tokens_count`):

    {"input_tokens": 42}

And the answer of `POST /v1/messages`, whole (`message`), one block for each part of
what the model wrote, in its order:

    {"id": "msg_…", "type": "message", "role": "assistant", "model": "standard",
     "content": [{"type": "thinking", "thinking": "…", "signature": ""},
                 {"type": "text", "text": "…"}],
     "stop_reason": "end_turn", "stop_sequence": null,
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

What goes wrong once a stream has begun is its last event, the error a whole answer
would have been given, and nothing follows it: no `content_block_stop`, no
`message_delta`, no `message_stop`:

    event: error
    data: {"type":"error","error":{"type":"api_error","message":"…"}}

Which responses get this form is `actio.api.problems`'s to say, from the request's path:
whoever raises an error raises a `Problem`, here as anywhere.
"""

import json
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Annotated, Any, Literal, Self

from fastapi.responses import JSONResponse
from pydantic import Discriminator, Field, Tag, model_validator
from pydantic_core import PydanticCustomError

from actio.api.body import Body
from actio.api.described import Described
from actio.api.openai_format import string_or_list
from actio.chat.answering import Kind
from actio.chat.parts import Part, ReasoningPart
from actio.chat.relay import Handed, Piece
from actio_llm import Assistant, Message, System, User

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
    such as `WWW-Authenticate` on a 401 and `Allow` on a 405."""

    type: Literal["error"]
    """Always `error`."""
    error: AnthropicError


def error_body(status: int, message: str) -> AnthropicErrorResponse:
    """An error of this status, in Anthropic's form."""
    return AnthropicErrorResponse(
        type="error", error=AnthropicError(type=error_type(status), message=message)
    )


def error_response(
    status: int, message: str, *, headers: Mapping[str, str] | None = None
) -> JSONResponse:
    """An error of this status, in Anthropic's form, with these headers (`error_body`)."""
    return JSONResponse(
        error_body(status, message).model_dump(), status_code=status, headers=headers
    )


# --- A request's messages -------------------------------------------------------------


class AnthropicContentBlock(Described):
    """A block of a message's content, or of the instructions, as Anthropic's API takes
    one. Any member beside these, such as `cache_control` or `citations`, is passed
    over."""

    type: str
    """`text`. In an earlier answer, a block of type `thinking` or `redacted_thinking` is
    passed over too, whatever it holds: what a model thought isn't sent back to it. Any
    other block, such as an image, a document, a call of a tool or its result, is
    refused: only text is taken here."""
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


class AnthropicMessage(Described):
    """A message of the conversation, in the form Anthropic's API takes one. Any member
    beside these is passed over."""

    role: str
    """`user`, what the person asks, or `assistant`, an earlier answer. Any other role is
    refused: the instructions are `system`, beside the messages."""
    content: AnthropicContent
    """What the message says: a string, or a list of blocks of type `text`, whose texts
    are joined by a line break."""


class AnthropicRequest(Body):
    """What both requests of the messages' paths hold, read the same way for each: the
    model, the conversation's messages and its instructions."""

    model: str
    """The name of the model, as `GET /v1/models` lists it, such as `standard`."""
    messages: list[AnthropicMessage] = Field(min_length=1)
    """The conversation so far, oldest first, at least one message: taken as they are,
    in this order, and nothing added."""
    system: AnthropicContent | None = None
    """The instructions: a string, or a list of blocks of type `text`, whose texts are
    joined by a line break. Left out, or nothing but blank space: none."""

    def refused_of_its_own(self) -> str | None:
        """What of the request's own members is refused by name, in words that say where
        and what is taken instead, or `None`: asked before its instructions and its
        messages are (`refused`)."""
        return None


class AnthropicCountTokensRequest(AnthropicRequest):
    """A request's messages and instructions, whose tokens are to be counted, in the form
    Anthropic's API takes them. Any member beside these, known to Anthropic's API or not,
    such as `thinking`, `tool_choice`, `metadata` or `output_config`, is passed over,
    whatever it says."""

    tools: list[Any] | None = None
    """Refused unless it is empty: the tokens of tools aren't counted here."""

    def refused_of_its_own(self) -> str | None:
        """Tools that aren't none, which aren't counted here."""
        return _at("tools", TOOLS) if self.tools else None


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
    Anthropic's API or not, such as `tool_choice`, `top_k`, `metadata` or
    `service_tier`, is passed over, whatever it says."""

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
    tools: list[Any] | None = None
    """Refused unless it is empty: a model isn't offered tools here."""
    output_config: AnthropicOutputConfig | None = None
    """What form the answer is to have: its `format` is refused, unless it is `null`, and
    anything else of it is passed over."""

    def refused_of_its_own(self) -> str | None:
        """Tools that aren't none, and an answer in JSON's form."""
        if self.tools:
            return _at("tools", NO_TOOLS)
        if self.output_config is not None and self.output_config.format is not None:
            return _at("output_config.format", JSON_FORM)
        return None


ROLES: dict[str, Callable[[str], Message]] = {"user": User, "assistant": Assistant}
"""The roles a message may have here, each with what it is in the neutral format."""

THOUGHTS = frozenset({"thinking", "redacted_thinking"})
"""The blocks of an earlier answer that hold what its model thought: passed over."""

TOOLS = "The tokens of tools aren't counted here: leave `tools` out, or send it empty."

NO_TOOLS = (
    "A model isn't offered tools at `/v1/messages`: leave `tools` out, or send it empty."
    " `POST /v1/chat/completions` takes them."
)

JSON_FORM = (
    "An answer is written as text here, never in JSON's form: leave `output_config.format` out."
)

NOT_TEXT_IN_SYSTEM = (
    "Only text is taken in the instructions here: send `system` as a string, or as a list"
    " of blocks of type `text`."
)

ROLE = (
    "A message's role here is `user` or `assistant`: send the instructions as `system`,"
    " beside `messages`."
)

NOT_TEXT = (
    "Only text is taken in a message here: send its `content` as a string, or as a list of"
    " blocks of type `text`."
)


def refused(request: AnthropicRequest) -> str | None:
    """Why `request` is refused, in words that say where and what is taken instead, or
    `None`: the first of its members refused by name, its own before its messages'. Its
    own are each request's (`AnthropicRequest.refused_of_its_own`); then a block that
    isn't text, in the instructions or in a message, but what an earlier answer's model
    thought, which is passed over; and a role other than `user` and `assistant`. Never
    what was sent."""
    if (own := request.refused_of_its_own()) is not None:
        return own
    if isinstance(request.system, list):
        for number, block in enumerate(request.system):
            if block.type != "text":
                return _at(f"system[{number}].type", NOT_TEXT_IN_SYSTEM)
    for number, message in enumerate(request.messages):
        if message.role not in ROLES:
            return _at(f"messages[{number}].role", ROLE)
        if isinstance(message.content, list):
            for place, block in enumerate(message.content):
                if not _taken(block, message.role):
                    return _at(f"messages[{number}].content[{place}].type", NOT_TEXT)
    return None


def _at(place: str, said: str) -> str:
    """What is refused at `place`, as the request wrote it: Anthropic's error has no
    member of its own for it."""
    return f"`{place}`: {said}"


def _taken(block: AnthropicContentBlock, role: str) -> bool:
    """Whether a block of a message of this role is taken: text, or what an earlier
    answer's model thought, which is passed over."""
    return block.type == "text" or (role == "assistant" and block.type in THOUGHTS)


def messages_of(request: AnthropicRequest) -> list[Message]:
    """The messages of a request that nothing in was refused (`refused`), in the neutral
    format: the instructions first, as they were sent, unless they hold nothing but blank
    space, as two empty blocks do, which are no instructions; and then each message in
    the order sent, and nothing added, each with its text, a list's text blocks joined by
    a line break, and what an earlier answer's model thought left out."""
    made: list[Message] = []
    instructions = _text_of(request.system)
    if instructions.strip():
        made.append(System(instructions))
    # A role that isn't one of these was refused: none is taken for another here.
    made.extend(ROLES[message.role](_text_of(message.content)) for message in request.messages)
    return made


def _text_of(content: str | list[AnthropicContentBlock] | None) -> str:
    """The text of a message's content, or of the instructions: a string as it is, and a
    list's blocks of text joined by a line break."""
    if isinstance(content, str):
        return content
    return "\n".join(block.text or "" for block in content or () if block.type == "text")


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
    """How many tokens a request's messages and instructions are, in the form Anthropic's
    API says it."""

    input_tokens: int
    """About how many tokens the messages and the instructions are to the model named,
    with what its template adds around them, by Actio's own guess: the guess the model's
    room, its provider's budget and the credits held for a request go by. Not a count of
    the model's own tokenizer, which may say another number."""


def tokens_count(tokens: int) -> AnthropicTokensCount:
    """What a request whose messages and instructions are `tokens` is said to be."""
    return AnthropicTokensCount(input_tokens=tokens)


# --- A message, whole -----------------------------------------------------------------


type AnthropicStopReason = Literal[
    "end_turn", "max_tokens", "model_context_window_exceeded", "refusal"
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
"""Why the model stopped, in Anthropic's words, by the words an ending is recorded with.
Any other is `end_turn`. No model's server says which stop sequence ended its answer, so
an answer that stopped at one is `end_turn` too, and never `stop_sequence`. And an
answer here holds no call of a tool, so one whose server says that it stopped to call
one, `tool_calls`, is `end_turn` as well, and never `tool_use`: a program that read that
word would look for a call that isn't there."""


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


AnthropicContentBlockOut = Annotated[
    AnthropicTextBlock | AnthropicThinkingBlock, Field(discriminator="type")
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
    thought, of type `thinking`, and its words, of type `text`. Empty when it wrote
    nothing."""
    stop_reason: AnthropicStopReason
    """Why the model stopped: `end_turn` when it finished, at a stop sequence too;
    `max_tokens` when the answer was cut, at its longest or at its server's time for a
    whole answer; `model_context_window_exceeded` at the end of the model's window; and
    `refusal` when its provider's filter cut it. Never `tool_use`: the answer holds no
    call of a tool."""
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
) -> AnthropicMessageResponse:
    """The whole answer to the request called `request_id`: what the model called `model`
    wrote, `parts`, each a block of its own in its order, why it stopped, from the words
    its ending is recorded with (`STOP_REASONS`), and the tokens `counted` for it."""
    return AnthropicMessageResponse(
        id=f"msg_{request_id}",
        type="message",
        role="assistant",
        model=model,
        content=[_block(part) for part in parts],
        stop_reason=_stop_reason(finish_reason),
        stop_sequence=None,
        usage=counted,
    )


def _stop_reason(finish_reason: str | None) -> AnthropicStopReason:
    """Why the model stopped, in Anthropic's words, from the words its ending is recorded
    with (`STOP_REASONS`): for a whole answer and a stream alike."""
    return STOP_REASONS.get(finish_reason or "", "end_turn")


def _block(part: Part) -> AnthropicTextBlock | AnthropicThinkingBlock:
    """A part of what the model wrote, as a block of the answer's content: a thought, with
    no signature, or words."""
    if isinstance(part, ReasoningPart):
        return AnthropicThinkingBlock(type="thinking", thinking=part.text, signature="")
    return AnthropicTextBlock(type="text", text=part.text)


# --- A message, streamed --------------------------------------------------------------


class AnthropicStartUsage(Described):
    """What a streamed message says of its tokens at its start, where nothing is counted
    yet: Actio's guess at what its model reads, and nothing else. `message_delta` says
    what was counted, once the answer is whole, and replaces all four."""

    input_tokens: int
    """About how many tokens the model that writes the answer reads, by Actio's own
    guess: the number `POST /v1/messages/count_tokens` answers for the same messages and
    instructions, and the same model. Not a count: `message_delta` says what was
    counted."""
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
    thought or its words, as the whole answer has a block for each. The block before it,
    if there is one, has stopped."""

    type: Literal["content_block_start"]
    """Always `content_block_start`."""
    index: int
    """The block's place in the message's content, from 0, in the order the blocks
    begin."""
    content_block: AnthropicContentBlockOut
    """The block, with nothing in it yet: of type `thinking`, its `thinking` and its
    `signature` empty, or of type `text`, its `text` empty. What it holds comes in the
    events after it, and a thought's signature stays empty."""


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


AnthropicBlockDelta = Annotated[
    AnthropicThinkingDelta | AnthropicTextDelta, Field(discriminator="type")
]


class AnthropicContentBlockDeltaEvent(Described):
    """One more piece of the block that is open, as the model wrote it."""

    type: Literal["content_block_delta"]
    """Always `content_block_delta`."""
    index: int
    """The place of the block the piece belongs to."""
    delta: AnthropicBlockDelta
    """The piece."""


class AnthropicContentBlockStopEvent(Described):
    """A block is whole: a piece of the other kind comes next, or the answer has
    ended."""

    type: Literal["content_block_stop"]
    """Always `content_block_stop`."""
    index: int
    """The place of the block that stopped."""


class AnthropicMessageDelta(Described):
    """How a streamed message ended, as the whole message says it."""

    stop_reason: AnthropicStopReason
    """Why the model stopped, as the whole message says it: `end_turn` when it finished,
    at a stop sequence too; `max_tokens` when the answer was cut, at its longest or at its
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
    | AnthropicErrorResponse
)
"""The events of a streamed message: the six of an answer, and the error that ends one
that went wrong once it had begun, whose body is the error's of a whole answer."""

type AnthropicStreamEvent = Annotated[
    AnthropicEvent,
    Field(
        discriminator="type",
        description="One event of a streamed message, as Anthropic's API streams one: the"
        " JSON of its `data:` line, whose `type` names the event, as the `event:` line"
        " before it does. `message_start` comes with the model's first piece; then, for"
        " each block of the answer, `content_block_start`, a `content_block_delta` for each"
        " piece and `content_block_stop`; then `message_delta` and `message_stop`, once the"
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
    stops when a piece of the other kind comes, before that one's block begins, or when
    the answer has ended. So the stream's blocks are the whole answer's, one for each of
    its parts (`message`)."""

    def __init__(self, request_id: uuid.UUID, model: str, *, reads: int) -> None:
        self._request_id = request_id
        self._model = model
        self._reads = reads
        self._blocks = 0
        """How many blocks have begun: the next one's place."""
        self._open: Kind | None = None
        """The kind of the block that is open, the last to begin, or `None` before the
        first."""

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
        block's begin; then the piece. A call of a tool has no event here yet: no request
        of these offers a model tools, and the relay fails a model that calls one before
        it is handed on."""
        match handed:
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
        is open, why the model stopped, from the words its ending is recorded with, and
        the tokens counted, of the `read`, those `from_cache` apart, and those `written`
        (`usage`); and the message's stop."""
        if self._open is not None:
            yield self._stopped()
        yield event(
            AnthropicMessageDeltaEvent(
                type="message_delta",
                delta=AnthropicMessageDelta(
                    stop_reason=_stop_reason(finish_reason), stop_sequence=None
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
    would have been given whole, with this status (`error_body`), which the event itself
    has no place for."""
    return event(error_body(status, message))
