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

Which responses get this form is `actio.api.problems`'s to say, from the request's path:
whoever raises an error raises a `Problem`, here as anywhere.
"""

import uuid
from collections.abc import Callable, Mapping, Sequence
from typing import Annotated, Any, Literal, Self

from fastapi.responses import JSONResponse
from pydantic import Discriminator, Field, Tag, model_validator
from pydantic_core import PydanticCustomError

from actio.api.body import Body
from actio.api.described import Described
from actio.api.openai_format import string_or_list
from actio.chat.parts import Part, ReasoningPart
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
    """A request for an answer to a conversation's messages, whole, in the form
    Anthropic's Messages API takes one. Any member beside these, known to Anthropic's API
    or not, such as `tool_choice`, `top_k`, `metadata` or `service_tier`, is passed over,
    whatever it says."""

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
    """`false`, or left out: the answer comes whole. Refused when `true`: an answer isn't
    streamed here."""
    tools: list[Any] | None = None
    """Refused unless it is empty: a model isn't offered tools here."""
    output_config: AnthropicOutputConfig | None = None
    """What form the answer is to have: its `format` is refused, unless it is `null`, and
    anything else of it is passed over."""

    def refused_of_its_own(self) -> str | None:
        """An answer streamed, tools that aren't none, and an answer in JSON's form."""
        if self.stream:
            return _at("stream", STREAM)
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

STREAM = "An answer isn't streamed here: leave `stream` out, or send false."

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
        stop_reason=STOP_REASONS.get(finish_reason or "", "end_turn"),
        stop_sequence=None,
        usage=counted,
    )


def _block(part: Part) -> AnthropicTextBlock | AnthropicThinkingBlock:
    """A part of what the model wrote, as a block of the answer's content: a thought, with
    no signature, or words."""
    if isinstance(part, ReasoningPart):
        return AnthropicThinkingBlock(type="thinking", thinking=part.text, signature="")
    return AnthropicTextBlock(type="text", text=part.text)
