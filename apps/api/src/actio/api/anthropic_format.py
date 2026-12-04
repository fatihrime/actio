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

A request's messages and its instructions, `system`, as Anthropic's API takes them
(`AnthropicCountTokensRequest`), text alone: a member is taken, refused by name, or passed
over, as a chat completion's are (`openai_format`). A block of an earlier answer that
holds what its model thought is passed over, whatever it says: what a model thought isn't
sent back to it. And how many tokens they are, by Actio's own guess (`tokens_count`):

    {"input_tokens": 42}

Which responses get this form is `actio.api.problems`'s to say, from the request's path:
whoever raises an error raises a `Problem`, here as anywhere.
"""

from collections.abc import Callable, Mapping
from typing import Annotated, Any, Literal, Self

from fastapi.responses import JSONResponse
from pydantic import Discriminator, Field, Tag, model_validator
from pydantic_core import PydanticCustomError

from actio.api.body import Body
from actio.api.described import Described
from actio.api.openai_format import string_or_list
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


class AnthropicCountTokensRequest(Body):
    """A request's messages and instructions, whose tokens are to be counted, in the form
    Anthropic's API takes them. Any member beside these, known to Anthropic's API or not,
    such as `thinking`, `tool_choice`, `metadata` or `output_config`, is passed over,
    whatever it says."""

    model: str
    """The name of the model to count them for, as `GET /v1/models` lists it, such as
    `standard`."""
    messages: list[AnthropicMessage] = Field(min_length=1)
    """The conversation so far, oldest first, at least one message: counted as they are,
    in this order, and nothing added."""
    system: AnthropicContent | None = None
    """The instructions: a string, or a list of blocks of type `text`, whose texts are
    joined by a line break. Left out, or nothing but blank space: none."""
    tools: list[Any] | None = None
    """Refused unless it is empty: the tokens of tools aren't counted here."""


ROLES: dict[str, Callable[[str], Message]] = {"user": User, "assistant": Assistant}
"""The roles a message may have here, each with what it is in the neutral format."""

THOUGHTS = frozenset({"thinking", "redacted_thinking"})
"""The blocks of an earlier answer that hold what its model thought: passed over."""

TOOLS = "The tokens of tools aren't counted here: leave `tools` out, or send it empty."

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


def refused(request: AnthropicCountTokensRequest) -> str | None:
    """Why `request` is refused, in words that say where and what is taken instead, or
    `None`: the first of its members refused by name, its own before its messages'. Tools
    that aren't none, which aren't counted here; a block that isn't text, in the
    instructions or in a message, but what an earlier answer's model thought, which is
    passed over; and a role other than `user` and `assistant`. Never what was sent."""
    if request.tools:
        return _at("tools", TOOLS)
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


def messages_of(request: AnthropicCountTokensRequest) -> list[Message]:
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
