"""OpenAI's form, written in one place: what a program sends and reads under `/v1/`, the
developer gateway, as `ui_stream` is the one place for what a browser reads of a turn.
The gateway's messages' paths, `/v1/messages` and below it, are Anthropic's
(`anthropic_format`), and a response's request and answer, at `/v1/responses`, are those
of OpenAI's Responses API (`responses_format`), whose errors are this module's.

A model, and the list of them, as OpenAI's API lists its own:

    {"object": "list",
     "data": [{"id": "standard", "object": "model", "created": 0, "owned_by": "actio"}]}

A chat completion, the whole answer to a request's messages, in the members OpenAI's
published specification requires (ADR 0035):

    {"id": "chatcmpl-…", "object": "chat.completion", "created": 1795867200,
     "model": "standard",
     "choices": [{"index": 0, "message": {"role": "assistant", "content": "…"},
                  "logprobs": null, "finish_reason": "stop"}],
     "usage": {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17,
               "prompt_tokens_details": {"cached_tokens": 0}}}

The same answer streamed, with `stream: true` (ADR 0036): server-sent events, each a chunk
of it on one `data:` line, every chunk with the same `id`, `created` and `model`, and
`data: [DONE]` last. The first says the role, then one comes for each piece the model
writes, a thought as `reasoning` and words as `content`, and the last says why it
stopped:

    data: {"id":"chatcmpl-…","object":"chat.completion.chunk","created":1795867200,"model":"standard","choices":[{"index":0,"delta":{"role":"assistant","content":""},"logprobs":null,"finish_reason":null}]}

    data: {"id":"chatcmpl-…",…,"choices":[{"index":0,"delta":{"content":"…"},"logprobs":null,"finish_reason":null}]}

    data: {"id":"chatcmpl-…",…,"choices":[{"index":0,"delta":{},"logprobs":null,"finish_reason":"stop"}]}

    data: [DONE]

A model offered the request's tools may call them (ADR 0037): a whole answer's message
holds the calls, as `tool_calls`, and a stream says each in a chunk of its own, whole,
its arguments JSON's compact text, and the last chunk's reason is `tool_calls`:

    data: {"id":"chatcmpl-…",…,"choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"id":"call_1","type":"function","function":{"name":"get_weather","arguments":"{\"city\":\"Izmir\"}"}}]},"logprobs":null,"finish_reason":null}]}

A call whose model's server gave a thought's signature with it, as the Gemini API's do,
says it after its function, as the Gemini API's own layer does, whole or streamed, and
the request that sends the call back is taken with it there (ADR 0038):

    "extra_content": {"google": {"thought_signature": "…"}}

With `stream_options.include_usage`, every chunk has `usage`, `null`, and one more after
the last, with no choice, has the tokens counted. What goes wrong once a stream has
begun is its last event, OpenAI's error, and nothing follows it, `[DONE]` neither:

    data: {"error":{"message":"…","type":"server_error","param":null,"code":null}}

An error, with the four members of OpenAI's published `Error`, every one of them there
each time, as its specification requires:

    {"error": {"message": "No model is called that. GET /v1/models lists them.",
               "type": "invalid_request_error", "param": null, "code": "model_not_found"}}

- **a model is named by its name in the models file,** the name a request asks for it
  by, and never by its name on its provider's server (ADR 0013);
- **a request's members are taken, refused by name, or passed over** (`ChatCompletionRequest`):
  a member is refused when the answer wouldn't hold what the program then reads, such
  as several answers; one this installation has no use for, known to OpenAI's API or
  not, is passed over, as the servers that speak OpenAI's API do;
- **a program's tools are passed on, and nothing here runs one** (`tools_of`): a tool's
  schema, and an earlier call's arguments, are JSON passed on as it came, made storable
  at every level where it is taken, and refused, as the place of its form, when JSON's
  text couldn't write it again, or it holds more than `NESTED_AT_MOST` levels;
- **an error's `type` goes by its status alone** (`error_type`). OpenAI's guide to its
  error codes names `invalid_request_error`, `rate_limit_error` and
  `service_unavailable_error`; `server_error`, for any other 5xx, is this installation's
  own word, which the guide doesn't name;
- **its `code` is what the error's raiser gave,** and where it gave none, `invalid_api_key`
  for a 401, which under `/v1/` is always the key's, and `rate_limit_exceeded` for a
  429; otherwise `null`;
- **its `param` is the member of the request that is wrong,** as the request wrote it,
  such as `messages[0].content`, where the error's raiser named one, and a body that
  isn't of the expected form names the place of the first thing wrong in it
  (`what_is_wrong`); otherwise `null`.

Where the plan of a key's account states a pace, a chat completion's answers from its
take on say what the take left of the key's bucket, in the three headers OpenAI's API
says a pace of requests in (`rate_limit_headers`, ADR 0048):

    x-ratelimit-limit-requests: 60
    x-ratelimit-remaining-requests: 59
    x-ratelimit-reset-requests: 1s

The official SDKs choose the class of the exception they raise by the status alone, and
read `message`, `type`, `param` and `code` from the `error` member: OpenAI's Python SDK in
the API's tests, its JavaScript one end to end. A stream's error has no status, and each
raises its `APIError` for it, with the same four. Which responses get this form is
`actio.api.problems`'s to say, from the request's path: whoever raises an error raises a
`Problem`, under `/v1/` as anywhere (ADR 0034), and on the messages' paths it leaves in
Anthropic's form instead (ADR 0043).
"""

import json
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal, Self

from fastapi.responses import JSONResponse
from pydantic import (
    AfterValidator,
    BeforeValidator,
    Discriminator,
    Field,
    Tag,
    WithJsonSchema,
    model_validator,
)
from pydantic_core import PydanticCustomError

from actio.api.body import Body
from actio.api.described import Described
from actio.api.no_store import NO_STORE
from actio.chat.answering import Kind
from actio.chat.parts import Part, ReasoningPart, TextPart
from actio.chat.relay import Called, Handed, Piece
from actio.core.rate_limit import Left
from actio.core.text import NESTED_AT_MOST, TooDeepError, storable_json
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

TYPES = {429: "rate_limit_error", 503: "service_unavailable_error"}
"""An error's `type` by its status, where it is neither of the two below."""

SERVER_ERROR = "server_error"
"""The `type` of any other 5xx: this installation's own word."""

INVALID_REQUEST = "invalid_request_error"
"""The `type` of every other status."""

CODES = {401: "invalid_api_key", 429: "rate_limit_exceeded"}
"""An error's `code` by its status, where its raiser gave none: under `/v1/` a 401 is
always the key's, and a 429 a limit on how often requests are taken. Any other status
has none then. A usage limit, which is a 429 too, gives its own."""

CREATED = 0
"""What a model's `created` says: Actio keeps no moment at which a model was made, and a
made-up one would read as a fact."""

OWNED_BY = "actio"


def error_type(status: int) -> str:
    """The `type` of an error of this status."""
    if status in TYPES:
        return TYPES[status]
    return SERVER_ERROR if status >= 500 else INVALID_REQUEST


class OpenAIError(Described):
    """What went wrong, as OpenAI's API says it."""

    message: str
    """What happened, in words a person can act on."""
    type: str
    """What kind of error it is, by its status alone: `rate_limit_error` for a 429,
    `service_unavailable_error` for a 503, `server_error` for any other status from 500
    up, and `invalid_request_error` for every other status."""
    param: str | None
    """The member of the request that is wrong, as the request wrote it, such as
    `messages[0].content`: for a body that isn't of the expected form, the place of the
    first thing wrong in it, and for a member that is refused, that member. `null` when
    no member is to blame, or the body as a whole is: none at all, no JSON, no
    object, or one of too many values."""
    code: str | None
    """A word a program can tell the error by, where there is one: `invalid_api_key` for
    any 401, a key missing, not known, or one of two different keys; `model_not_found`
    for a model nobody offers; `insufficient_quota` for a usage limit of the key's
    account that is reached; `rate_limit_exceeded` for any other 429; and
    `context_length_exceeded` for messages too long for the model. Otherwise `null`."""


class OpenAIErrorResponse(Described):
    """An error under `/v1`, in the form OpenAI's API answers one, which its SDKs read.
    It carries the status and the headers of the error, such as `WWW-Authenticate` on
    a 401 and `Allow` on a 405."""

    error: OpenAIError


class OpenAIModel(Described):
    """A model on offer, in the form OpenAI's API lists one."""

    id: str
    """The name to ask for it by, such as `standard`: its name here, which stays the same
    when what runs behind it changes. Never its name on the server that runs it."""
    object: Literal["model"]
    """Always `model`."""
    created: int
    """Always 0: no moment is kept at which a model was made. Where OpenAI's API says
    one, it is a Unix time, in seconds."""
    owned_by: str
    """Always `actio`."""


class OpenAIModelList(Described):
    """Every model on offer, in the form OpenAI's API lists its own."""

    object: Literal["list"]
    """Always `list`."""
    data: list[OpenAIModel]
    """Every model on offer, in the order `GET /api/models` lists them in, whichever plan
    the key's account is on."""


def model(name: str) -> OpenAIModel:
    """The model called `name` in the models file."""
    return OpenAIModel(id=name, object="model", created=CREATED, owned_by=OWNED_BY)


def model_list(names: Iterable[str]) -> OpenAIModelList:
    """The models called `names` in the models file, in that order."""
    return OpenAIModelList(object="list", data=[model(name) for name in names])


# --- A chat completion: the request ---------------------------------------------------


def string_or_list(sent: Any) -> str | None:
    """Which form a member that is a string or a list was sent in: `text`, `list`, or
    neither, which is one mistake, said in words of this API's own, and not one for each
    form it could have had. Anthropic's form takes a message's content so too
    (`actio.api.anthropic_format`)."""
    if isinstance(sent, str):
        return "text"
    if isinstance(sent, list):
        return "list"
    return None


class ChatCompletionContentPart(Described):
    """A part of a message's content. Any member beside these is passed over."""

    type: str
    """`text`. Any other part, such as an image, audio, a file or a refusal, is refused:
    only text is taken here."""
    text: str | None = None
    """What a part of type `text` says."""

    @model_validator(mode="after")
    def _says_something(self) -> Self:
        if self.type == "text" and self.text is None:
            raise PydanticCustomError("text_missing", "A part of type `text` needs its `text`")
        return self


Content = Annotated[
    Annotated[str, Tag("text")] | Annotated[list[ChatCompletionContentPart], Tag("list")],
    Discriminator(
        string_or_list,
        custom_error_type="content_type",
        custom_error_message="Input should be a string, or a list of parts",
    ),
]

Stop = Annotated[
    Annotated[str, Tag("text")]
    | Annotated[list[str], Field(min_length=1, max_length=4), Tag("list")],
    Discriminator(
        string_or_list,
        custom_error_type="stop_type",
        custom_error_message="Input should be a string, or a list of 1 to 4 strings",
    ),
]


def _passed_on(sent: dict[str, Any]) -> dict[str, Any]:
    """JSON that is passed on as it came, a tool's schema or an earlier call's arguments,
    as it is taken: made storable at every level, below where `Body` looks too; or
    refused as the place of its form, when JSON's text couldn't write it again to the
    model's server, or it holds more than `NESTED_AT_MOST` levels."""
    try:
        taken: dict[str, Any] = storable_json(sent)
    except TooDeepError:
        raise PydanticCustomError(
            "json_depth",
            "Input should hold {most} objects and lists inside each other at the most",
            {"most": NESTED_AT_MOST},
        ) from None
    except ValueError:
        raise PydanticCustomError(
            "json_number", "Input should hold JSON's numbers alone, never NaN or Infinity"
        ) from None
    return taken


def _arguments(sent: Any) -> Any:
    """An earlier call's `arguments`, as JSON's text of an object, read as that object:
    `{}` for empty text, as the model's client reads a call. Made storable after this,
    as a schema is: JSON inside a string, whose escapes `Body` saw as plain text."""
    if not isinstance(sent, str):
        raise PydanticCustomError("string_type", "Input should be a valid string")
    if not sent:
        return {}
    try:
        read = json.loads(sent)
    except (ValueError, RecursionError):
        read = None
    if not isinstance(read, dict):
        raise PydanticCustomError(
            "arguments", "Input should be JSON's text of an object, or empty for none"
        )
    return read


Schema = Annotated[dict[str, Any], AfterValidator(_passed_on)]

Arguments = Annotated[
    dict[str, Any],
    BeforeValidator(_arguments),
    AfterValidator(_passed_on),
    WithJsonSchema({"type": "string"}),
]
"""Sent as JSON's text, and taken as the object it writes."""

TOOL_NAME = r"^[A-Za-z0-9_-]{1,64}$"
"""A tool's name, as OpenAI's API takes one: 1 to 64 letters, digits, `_` and `-`."""

GATEWAY_VALUES_AT_MOST = 50_000
"""How many values a program's request may hold, in any of the gateway's forms
(`Body.values_at_most`): 2 MB, the longest body, at 40 bytes a value. The coding agents'
recorded requests of over 10 KB have 46 or more, and the most values of any is 667."""


class ChatCompletionToolFunction(Described):
    """A function the model may call, as the program describes it to the model. Any
    member beside these, `strict` among them, is passed over: nothing here holds the
    arguments a model calls it with to its schema."""

    name: str = Field(pattern=TOOL_NAME)
    """The name the model calls it by: 1 to 64 letters, digits, `_` and `-`. No two tools
    of a request may have the same."""
    description: str | None = None
    """What it does, which the model chooses by. Left out: nothing."""
    parameters: Schema | None = None
    """The JSON Schema of its arguments, passed on to the model's server as it was sent:
    what that server makes of a schema it doesn't take is its own refusal. 100 objects
    and lists inside each other at the most, itself included. Left out, or `null`: it
    takes no arguments."""


class ChatCompletionTool(Described):
    """A tool the program offers the model: the program runs it when the model calls it,
    and sends back the result in its next request. Nothing here runs a tool. Any member
    beside these is passed over."""

    type: str
    """`function`. Any other, such as `custom`, is refused: only functions are offered to
    a model here."""
    function: ChatCompletionToolFunction | None = None
    """The function, which a tool of type `function` needs."""

    @model_validator(mode="after")
    def _has_its_function(self) -> Self:
        if self.type == "function" and self.function is None:
            raise PydanticCustomError(
                "function_missing", "A tool of type `function` needs its `function`"
            )
        return self


class ChatCompletionNamedToolChoiceFunction(Described):
    """The tool the model has to call."""

    name: str
    """Its name, as `tools` names it."""


class ChatCompletionNamedToolChoice(Described):
    """One of the request's tools, which the model has to call. Any member beside these
    is passed over."""

    type: str
    """`function`. Any other, such as `allowed_tools` or `custom`, is refused."""
    function: ChatCompletionNamedToolChoiceFunction | None = None
    """The tool, by its name, which a choice of type `function` needs."""

    @model_validator(mode="after")
    def _has_its_function(self) -> Self:
        if self.type == "function" and self.function is None:
            raise PydanticCustomError(
                "function_missing", "A choice of type `function` needs its `function`"
            )
        return self


def _choice(sent: Any) -> str | None:
    """Which form `tool_choice` was sent in: a word, an object that names a tool, or
    neither, which is one mistake, said in words of this API's own."""
    if isinstance(sent, str):
        return "word"
    if isinstance(sent, dict):
        return "named"
    return None


ToolChoice = Annotated[
    Annotated[Literal["auto", "none", "required"], Tag("word")]
    | Annotated[ChatCompletionNamedToolChoice, Tag("named")],
    Discriminator(
        _choice,
        custom_error_type="tool_choice_type",
        custom_error_message='Input should be "auto", "none", "required", or an object that'
        " names a tool",
    ),
]


class ChatCompletionRequestToolCallFunction(Described):
    """The function an earlier answer called, and what with."""

    name: str = Field(min_length=1)
    """Its name."""
    arguments: Arguments
    """What it was called with, as the answer gave it: JSON's text of an object, 100
    objects and lists inside each other at the most, itself included, or an empty string
    for nothing."""


class ChatCompletionRequestToolCallGoogle(Described):
    """What an earlier answer gave beside a call under `google`, as the Gemini API's own
    layer gives it. Any member beside this one is passed over."""

    thought_signature: str | None = None
    """What the model's server gave with the call, as the answer gave it. It goes on
    with the call, as it came, to a model whose server wants it back, and to no other.
    Left out, `null` or empty: none."""


class ChatCompletionRequestToolCallExtraContent(Described):
    """What an earlier answer gave beside a call, as it gave it. Any member beside this
    one is passed over."""

    google: ChatCompletionRequestToolCallGoogle | None = None
    """What the model's server gave with the call, as the answer gave it. Left out, or
    `null`: nothing."""


class ChatCompletionRequestToolCall(Described):
    """A call of a tool in an earlier answer, as the answer gave it. Any member beside
    these is passed over."""

    id: str = Field(min_length=1)
    """The call's id, as the answer gave it: the result of the call names it as its
    `tool_call_id`."""
    type: str
    """`function`. Any other is refused."""
    function: ChatCompletionRequestToolCallFunction | None = None
    """The function called, which a call of type `function` needs."""
    extra_content: ChatCompletionRequestToolCallExtraContent | None = None
    """What the answer gave beside the call, such as the thought's signature the
    model's server gave with it: send it back as it came. It goes on with the call to a
    model whose server wants it back. Left out, or `null`: nothing."""

    @model_validator(mode="after")
    def _has_its_function(self) -> Self:
        if self.type == "function" and self.function is None:
            raise PydanticCustomError(
                "function_missing", "A call of type `function` needs its `function`"
            )
        return self


class ChatCompletionRequestMessage(Described):
    """A message of the conversation, in the form OpenAI's API takes one. Any member
    beside these, such as `name`, or an earlier answer's `reasoning`, is passed over."""

    role: str
    """`system` or `developer`, the instructions, which are one and the same here; `user`,
    what the person asks; `assistant`, an earlier answer; or `tool`, the result of a call
    of a tool that an earlier answer made. Any other role is refused, `function` among
    them: a tool's result is sent with the role `tool`."""
    content: Content | None = None
    """What the message says: a string, or a list of parts of type `text`, whose texts
    are joined by a line break. Every message here needs it, a tool's result too, but an
    earlier answer that called tools."""
    tool_calls: list[ChatCompletionRequestToolCall] | None = None
    """Of an earlier answer: the calls of tools it made, in its order. In any other
    message what it says is passed over, and its form is checked all the same."""
    tool_call_id: str | None = None
    """Of a tool's result: the `id` of the call it is the result of, which an earlier
    answer in the request made. In any other message what it says is passed over, and
    its form is checked all the same."""
    function_call: dict[str, Any] | None = None
    """Of an earlier answer: refused, as OpenAI's older form of a call. Send its call in
    `tool_calls`."""


class ChatCompletionResponseFormat(Described):
    """The form an answer is to have. Any member beside `type`, such as a schema, is
    passed over."""

    type: str
    """`text`. Any other, such as `json_object` or `json_schema`, is refused: an answer is
    written as text here, in whatever form the model gives it."""


type ReasoningEffort = Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"]


class ChatCompletionStreamOptions(Described):
    """What a streamed answer says beside the answer. Any member beside this one is
    passed over."""

    include_usage: bool | None = None
    """`true`: every chunk has `usage`, `null`, and one more chunk after the last, with
    no choice, has the tokens counted for the request. `false`, or left out: no chunk
    has `usage`."""


class ChatCompletionRequest(Body):
    """A request for an answer to some messages, whole or streamed, in the form OpenAI's
    API takes one. Any member beside these, known to OpenAI's API or not, such as
    `user`, `metadata`, `store`, `service_tier`, the penalties or `logit_bias`, is
    passed over, whatever it says."""

    values_at_most = GATEWAY_VALUES_AT_MOST

    model: str
    """The name of the model to ask, as `GET /v1/models` lists it, such as `standard`.
    When it can't answer before its first word, a model asked in its place does, and the
    answer's `model` names that one. The request costs what a request to the model
    named costs, whoever answers."""
    messages: list[ChatCompletionRequestMessage] = Field(min_length=1)
    """The conversation so far, oldest first, at least one message. The model is shown
    them in this order, and nothing else: no instructions are added. Its instructions,
    the messages of the role `system` or `developer`, wherever they stand, are shown it
    as one, before the conversation."""
    max_completion_tokens: int | None = Field(default=None, ge=1)
    """The most tokens the answer may have, its reasoning included: never more than the
    model's own longest answer, nor than the usage limits of the key's account leave
    room for. Left out: as many as those allow."""
    max_tokens: int | None = Field(default=None, ge=1)
    """The older name of `max_completion_tokens`, which counts when both are sent."""
    temperature: float | None = Field(default=None, ge=0, le=2)
    """How freely the model chooses its words, from 0 to 2. Left out: the model's own
    default."""
    top_p: float | None = Field(default=None, ge=0, le=1)
    """Of the words the model may choose next, the most likely that together have this
    share of the chance, from 0 to 1. Left out: the model's own default."""
    seed: int | None = None
    """For a model that can, the same answer to the same request each time."""
    stop: Stop | None = None
    """A string, or 1 to 4 strings, at which the answer ends: none of them is in it."""
    reasoning_effort: ReasoningEffort | None = None
    """Whether the model reasons before it answers: `none`, or left out, for not at all,
    and any other level for as the model reasons. The level itself isn't passed on: a
    model that can reason is told only whether to. Refused for a model that can't."""
    stream: bool | None = None
    """`true`: the answer comes as it is written, as server-sent events, each a chunk of
    it, and `data: [DONE]` once it is whole. The events begin with the model's first
    piece: until then a refusal, or a model that failed, is answered with its status,
    as for a whole answer, and after it what goes wrong is the last event, an `error`,
    with no `[DONE]` after it. `false`, or left out: the answer comes whole."""
    stream_options: ChatCompletionStreamOptions | None = None
    """For a streamed answer, what it says beside the answer. What it says is passed over
    when `stream` isn't `true`; its form is checked either way."""
    n: int | None = None
    """1, or left out: one answer. Any other number is refused."""
    tools: list[ChatCompletionTool] | None = Field(default=None, max_length=128)
    """The tools the model may call, 128 at most, each a function the program runs
    itself: the answer holds the calls, and the program sends each result back in its
    next request, as a message of role `tool`. Nothing here runs a tool. Empty, or left
    out: none."""
    tool_choice: ToolChoice | None = None
    """Whether the model calls a tool: `auto`, or left out, as it chooses; `none`, never,
    and the tools aren't shown to it at all; `required`, it has to call one; or
    `{"type": "function", "function": {"name": …}}`, it has to call that one, and a call
    of any other is dropped. With a call required, nothing of the answer is given before
    that call comes, streamed or not: what the model thought and wrote before it comes
    with it. An answer without it isn't given at all: the request fails, 502, with
    `param` `tool_choice`, streamed too, and what the model wrote is counted all the
    same, which the error says. A model whose server can't be told this may answer in
    words all the same."""
    parallel_tool_calls: bool | None = None
    """`false`: the answer holds one call at most, the model's first, and those after it
    are dropped. `true`, or left out: as many as the model makes. The model's server isn't
    told."""
    functions: list[Any] | None = None
    """OpenAI's older form of `tools`: refused unless it is empty. Send them as
    `tools`."""
    response_format: ChatCompletionResponseFormat | None = None
    """Of type `text`, or left out. Any other type is refused."""
    logprobs: bool | None = None
    """`false`, or left out. Refused when `true`: the chance of each token isn't given
    here."""
    modalities: list[str] | None = None
    """`["text"]`, or left out. Anything else is refused: answers here are text alone."""
    audio: dict[str, Any] | None = None
    """Refused, but for `null`: answers here are text alone."""


@dataclass(frozen=True, slots=True)
class Refused:
    """A member of a request that is refused by name: where it is, as the request wrote
    it, and what isn't done, with what to send instead."""

    param: str
    message: str


ROLES: dict[str, Callable[[str], Message]] = {
    "system": System,
    "developer": System,
    "user": User,
    "assistant": Assistant,
}
"""The roles a message may have here, each with what it is in the neutral format."""


def refused(request: ChatCompletionRequest) -> Refused | None:
    """The first member of `request` that is refused by name, the request's own before
    its messages', or `None`. A member is refused when the answer wouldn't hold what the
    program then reads: several answers, a tool other than a function, an answer in
    JSON's form, the chance of each token, or audio; when it can't be done as asked: two
    tools of one name, or a call required of a tool that isn't offered; and a message
    that isn't text, a call that isn't of a function, or a tool's result that answers no
    call before it. OpenAI's older forms of a tool and of its call are refused, with what
    to send instead."""
    if request.n is not None and request.n != 1:
        return Refused("n", "One answer is written for a request here: leave `n` out, or send 1.")
    if (found := _refused_tools(request)) is not None:
        return found
    if request.functions:
        return Refused(
            "functions",
            "`functions` is OpenAI's older form of tools, and isn't taken here: send them"
            ' as `tools`, each of type "function".',
        )
    if (found := _refused_choice(request)) is not None:
        return found
    if request.response_format is not None and request.response_format.type != "text":
        return Refused(
            "response_format",
            "An answer is written as text here, never in JSON's form: leave `response_format`"
            ' out, or send its type as "text".',
        )
    if request.logprobs:
        return Refused(
            "logprobs",
            "The chance of each token isn't given here: leave `logprobs` out, or send false.",
        )
    if request.modalities is not None and any(kind != "text" for kind in request.modalities):
        return Refused(
            "modalities",
            'Answers here are text alone: leave `modalities` out, or send ["text"].',
        )
    if request.audio is not None:
        return Refused("audio", "Answers here are text alone, never audio: leave `audio` out.")
    called: set[str] = set()  # the ids of the calls the messages so far made
    for number, message in enumerate(request.messages):
        if (found := _refused_in(message, f"messages[{number}]", called)) is not None:
            return found
        if message.role == "assistant":
            called.update(call.id for call in message.tool_calls or ())
    return None


SAME_NAME = "Two tools of this request have the same name: give each a name of its own."
"""For two tools of one name: a response's request is refused in these words too
(`actio.api.responses_format`)."""

NO_TOOL_TO_CALL = (
    "The request offers no tool, so none can be required: send its `tools`, or leave"
    " `tool_choice` out."
)
"""For a call required of a request that offers no tool: a response's request is refused
in these words too (`actio.api.responses_format`)."""


def _refused_tools(request: ChatCompletionRequest) -> Refused | None:
    """The first of the request's tools that is refused by name, if any: one that isn't a
    function, or one whose name an earlier tool has."""
    named: set[str] = set()
    for number, tool in enumerate(request.tools or ()):
        function = tool.function
        if tool.type != "function" or function is None:  # the form needs a function's
            return Refused(
                f"tools[{number}].type",
                'Only functions are offered to a model here: send each tool of type "function",'
                " with its `function`.",
            )
        if function.name in named:
            return Refused(f"tools[{number}].function.name", SAME_NAME)
        named.add(function.name)
    return None


def _refused_choice(request: ChatCompletionRequest) -> Refused | None:
    """Why the request's `tool_choice` is refused, if it is: a form of OpenAI's that isn't
    taken here, or a call required that no tool of the request can be. Never the name it
    sent."""
    choice = request.tool_choice
    if choice is None or choice in ("auto", "none"):
        return None
    if isinstance(choice, ChatCompletionNamedToolChoice) and (
        choice.type != "function" or choice.function is None
    ):
        return Refused(
            "tool_choice",
            'A `tool_choice` here is "auto", "none", "required", or one of the request\'s tools'
            ' by its name: {"type": "function", "function": {"name": …}}.',
        )
    if not request.tools:
        return Refused("tool_choice", NO_TOOL_TO_CALL)
    required = must_call(request)
    if required is not None and required.tool is not None and required.tool not in _names(request):
        return Refused(
            "tool_choice",
            "`tool_choice` names a tool that `tools` doesn't offer: name one of them, by its"
            " `function.name`.",
        )
    return None


def _names(request: ChatCompletionRequest) -> set[str]:
    """The names of the request's tools."""
    return {tool.function.name for tool in request.tools or () if tool.function is not None}


ROLE = (
    "A message's role here is `system`, `developer`, `user`, `assistant`, or `tool` for a"
    " tool's result."
)

FUNCTION_ROLE = (
    "The role `function` is OpenAI's older form of a tool's result, and isn't taken here:"
    " send the result with the role `tool`, and the `id` of its call as its `tool_call_id`."
)


def _refused_in(message: ChatCompletionRequestMessage, at: str, called: set[str]) -> Refused | None:
    """What of `message`, at `at` in its request, is refused, if anything. `called`: the
    ids of the calls that the messages before it made."""
    if message.role == "function":
        return Refused(f"{at}.role", FUNCTION_ROLE)
    if message.role not in ROLES and message.role != "tool":
        return Refused(f"{at}.role", ROLE)
    calls = (message.tool_calls or []) if message.role == "assistant" else []
    for number, call in enumerate(calls):
        if call.type != "function" or call.function is None:  # the form needs a function's
            return Refused(
                f"{at}.tool_calls[{number}].type",
                "Only calls of functions are taken in an earlier answer here: send each call"
                ' of type "function", with its `function`.',
            )
    if message.role == "assistant" and message.function_call is not None:
        return Refused(
            f"{at}.function_call",
            "`function_call` is OpenAI's older form of an earlier answer's call, and isn't"
            " taken here: send the call in its `tool_calls`.",
        )
    if message.content is None and not calls:
        return Refused(
            f"{at}.content",
            "A message here needs its words: send its `content`, as a string or a list of"
            " parts of type `text`.",
        )
    if isinstance(message.content, list) and any(part.type != "text" for part in message.content):
        return Refused(
            f"{at}.content",
            "Only text is taken in a message here: send its `content` as a string, or as a"
            " list of parts of type `text`.",
        )
    if message.role == "tool" and not message.tool_call_id:
        return Refused(
            f"{at}.tool_call_id",
            "A tool's result needs the `id` of the call it is the result of, as its"
            " `tool_call_id`.",
        )
    if message.role == "tool" and message.tool_call_id not in called:
        return Refused(
            f"{at}.tool_call_id",
            "A tool's result is the result of a call that an earlier answer in the request"
            " made: its `tool_call_id` is the `id` of no call before it.",
        )
    return None


def messages_of(request: ChatCompletionRequest) -> list[Message]:
    """The messages of a request that nothing in was refused (`refused`), in the neutral
    format, in the order sent, and nothing added: each with its text, a list's parts
    joined by a line break; an earlier answer with its calls of tools, each with its
    arguments as it was taken, and the signature it came back with, as it came; and a
    tool's result with the name of the tool its call called, the latest call before it
    of its id."""
    made: list[Message] = []
    called: dict[str, str] = {}  # each call's id, and the name of the tool it called
    for message in request.messages:
        content = message.content
        if isinstance(content, str):
            text = content
        else:
            text = "\n".join(part.text or "" for part in content or ())
        if message.role == "tool":
            call_id = message.tool_call_id or ""
            made.append(ToolResult(call_id, called.get(call_id, ""), text))
        elif message.role == "assistant" and message.tool_calls:
            calls = tuple(
                ToolCall(
                    call.id, function.name, function.arguments, signature_of(call.extra_content)
                )
                for call in message.tool_calls
                if (function := call.function) is not None
            )
            called.update((call.id, call.name) for call in calls)
            made.append(Assistant(text, tool_calls=calls))
        else:
            made.append(ROLES.get(message.role, User)(text))
    return made


def signature_of(extra: ChatCompletionRequestToolCallExtraContent | None) -> str:
    """The signature an earlier answer gave beside a call, `extra`, as the request sends
    it back: empty for none. Nothing looks into it, or asks which model made it: one its
    model's server can't read is that server's refusal. It is storable already, and isn't
    made so again: `Body` did, inside seven objects and lists, well within the sixteen
    levels it looks through. A message's earlier call takes it by this one rule too
    (`actio.api.anthropic_format`)."""
    google = None if extra is None else extra.google
    return (google.thought_signature or "") if google is not None else ""


def tools_of(request: ChatCompletionRequest) -> tuple[ToolSpec, ...]:
    """The tools a request that nothing in was refused (`refused`) offers its model, in
    the neutral format, in the order sent: none when it offers none, or its `tool_choice`
    says "none", which shows the model none at all. Each with its description, empty
    for none, and its schema as it was taken, or one of no arguments for none."""
    if request.tool_choice == "none":
        return ()
    return tuple(
        ToolSpec(
            function.name,
            function.description or "",
            {"type": "object", "properties": {}}
            if function.parameters is None
            else function.parameters,
        )
        for tool in request.tools or ()
        if (function := tool.function) is not None
    )


def must_call(request: ChatCompletionRequest) -> MustCall | None:
    """The call of a tool that a request requires of its model, by its `tool_choice`: of
    any tool, `required`, or of the one it names. `None`: the model decides, or calls
    none."""
    choice = request.tool_choice
    if choice == "required":
        return MustCall()
    if isinstance(choice, ChatCompletionNamedToolChoice) and choice.function is not None:
        return MustCall(choice.function.name)
    return None


def one_call(request: ChatCompletionRequest) -> bool:
    """Whether the request's answer holds one call of a tool at most: when it says
    `parallel_tool_calls` is `false`."""
    return request.parallel_tool_calls is False


def thinks(request: ChatCompletionRequest) -> bool:
    """Whether the request asks its model to reason before it answers: at any level but
    `none`."""
    return request.reasoning_effort not in (None, "none")


def most_written(request: ChatCompletionRequest) -> int | None:
    """The most tokens the request lets its answer have: `max_completion_tokens`, or
    else its older name. `None`: as many as the model and the usage limits allow."""
    if request.max_completion_tokens is not None:
        return request.max_completion_tokens
    return request.max_tokens


def stops(request: ChatCompletionRequest) -> tuple[str, ...]:
    """The strings at which the request's answer ends."""
    if request.stop is None:
        return ()
    if isinstance(request.stop, str):
        return (request.stop,)
    return tuple(request.stop)


def streams(request: ChatCompletionRequest) -> bool:
    """Whether the request asks for its answer as it is written."""
    return request.stream is True


def with_usage(request: ChatCompletionRequest) -> bool:
    """Whether a streamed answer is to say the tokens counted for it: only when its
    request asks for them. Asked of a request that is streamed: a whole answer says them
    always."""
    options = request.stream_options
    return options is not None and options.include_usage is True


# --- A chat completion: the answer ----------------------------------------------------


type CompletionFinishReason = Literal["stop", "length", "tool_calls", "content_filter"]

FINISH_REASONS: dict[str, CompletionFinishReason] = {
    "stop": "stop",
    "length": "length",
    "tool_calls": "tool_calls",
    "content_filter": "content_filter",
    # OpenAI's API has one word for an answer that was cut, whichever limit cut it.
    "context_window": "length",
    "time_limit": "length",
}
"""Why the model stopped, in OpenAI's words, by the words an ending is recorded with.
Any other is `stop`."""


class ChatCompletionToolCallFunction(Described):
    """The function a model called, and what with."""

    name: str
    """Its name, as the request's `tools` named it."""
    arguments: str
    """What the model called it with: JSON's text of an object, compact, written here
    from what the model gave, never in the model's own spacing. Nothing here holds it to
    the tool's `parameters`: the program checks it before it runs the tool."""


class ChatCompletionToolCallGoogle(Described):
    """What the model's server gave with a call under `google`, as the Gemini API's own
    layer gives it."""

    thought_signature: str
    """The signature of the model's thought, as its server gave it with the call: send it
    back with the call, as it came, in the next request, and the model goes on from the
    thought it holds."""


class ChatCompletionToolCallExtraContent(Described):
    """What the model's server gave with a call beside it, in the member the Gemini API's
    own layer gives it in."""

    google: ChatCompletionToolCallGoogle
    """What the Gemini API's server gave with the call."""


def extra_of(call: ToolCall) -> ChatCompletionToolCallExtraContent | None:
    """What a call is said with beside it: the signature its model's server gave with it,
    or nothing when it gave none. A message's call is said with it by this one rule too
    (`actio.api.anthropic_format`)."""
    if not call.signature:
        return None
    return ChatCompletionToolCallExtraContent(
        google=ChatCompletionToolCallGoogle(thought_signature=call.signature)
    )


class ChatCompletionMessageToolCall(Described):
    """A call of one of the request's tools. The program runs the tool, and sends its
    result back in its next request, as a message of role `tool` whose `tool_call_id` is
    this call's `id`, after this answer, sent back as a message of role `assistant` with
    its `tool_calls`."""

    id: str
    """The call's id, as the model's server gave it, or `call_1` and on when it gave
    none."""
    type: Literal["function"]
    """Always `function`."""
    function: ChatCompletionToolCallFunction
    """The function called, and what with."""
    extra_content: ChatCompletionToolCallExtraContent | None = Field(
        default=None, exclude_if=lambda extra: extra is None
    )
    """What the model's server gave with the call, such as the signature of the model's
    thought that the Gemini API gives: send it back with the call, as it came, in the
    next request. Left out when it gave nothing."""


class ChatCompletionMessage(Described):
    """The answer, as OpenAI's API gives one."""

    role: Literal["assistant"]
    """Always `assistant`."""
    content: str
    """The model's words: an empty string when it wrote none."""
    reasoning: str = Field(default="", exclude_if=lambda reasoning: not reasoning)
    """What the model thought before it answered, when it did: left out when it thought
    nothing."""
    tool_calls: list[ChatCompletionMessageToolCall] = Field(
        default_factory=list, exclude_if=lambda calls: not calls
    )
    """The calls of the request's tools that the model made, in the order it made them:
    left out when it made none."""


class ChatCompletionChoice(Described):
    """The one answer."""

    index: int
    """Always 0."""
    message: ChatCompletionMessage
    logprobs: None
    """Always `null`: the chance of each token isn't given here."""
    finish_reason: CompletionFinishReason
    """Why the model stopped: `stop` when it finished, `tool_calls` when it called tools,
    `length` when the answer was cut, at its longest, at the end of the model's window
    or at its server's time for a whole answer, and `content_filter` when its
    provider's filter cut it."""


class PromptTokensDetails(Described):
    cached_tokens: int
    """How many of the tokens read its server read again from its cache."""


class CompletionUsage(Described):
    """The tokens counted for the request, which its account's usage was counted by: the
    model's server's own count where it gave one that can be right, otherwise Actio's
    guess, and zeros when nothing was counted."""

    prompt_tokens: int
    """The tokens read: the messages, and what the model's template adds to them."""
    completion_tokens: int
    """The tokens written: the answer, and the reasoning before it."""
    total_tokens: int
    """The two together."""
    prompt_tokens_details: PromptTokensDetails


class ChatCompletion(Described):
    """A whole answer, as OpenAI's API gives a chat completion."""

    id: str
    """The request's own id, after `chatcmpl-`. Its row of the usage ledger is kept
    under it."""
    object: Literal["chat.completion"]
    """Always `chat.completion`."""
    created: int
    """When the request came, as a Unix time, in seconds."""
    model: str
    """The name of the model that wrote the answer, as `GET /v1/models` lists it: the
    one asked, or one asked in its place."""
    choices: list[ChatCompletionChoice]
    """The one answer."""
    usage: CompletionUsage


def usage(*, prompt_tokens: int, cached_tokens: int, completion_tokens: int) -> CompletionUsage:
    """The tokens counted for a request: read, of those read from the cache, and
    written."""
    return CompletionUsage(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
        prompt_tokens_details=PromptTokensDetails(cached_tokens=cached_tokens),
    )


def completion(
    request_id: uuid.UUID,
    *,
    created: datetime,
    model: str,
    parts: Sequence[Part],
    finish_reason: str | None,
    counted: CompletionUsage,
    calls: Sequence[ToolCall] = (),
) -> ChatCompletion:
    """The whole answer to the request called `request_id`, which came at `created`:
    what the model called `model` wrote, `parts`, and the `calls` of tools it made, why
    it stopped, and the tokens `counted` for it."""
    words = "".join(part.text for part in parts if isinstance(part, TextPart))
    thought = "".join(part.text for part in parts if isinstance(part, ReasoningPart))
    return ChatCompletion(
        id=f"chatcmpl-{request_id}",
        object="chat.completion",
        created=int(created.timestamp()),
        model=model,
        choices=[
            ChatCompletionChoice(
                index=0,
                message=ChatCompletionMessage(
                    role="assistant",
                    content=words,
                    reasoning=thought,
                    tool_calls=[
                        ChatCompletionMessageToolCall(
                            id=call.id,
                            type="function",
                            function=_function_of(call),
                            extra_content=extra_of(call),
                        )
                        for call in calls
                    ],
                ),
                logprobs=None,
                finish_reason=_finish_reason(finish_reason),
            )
        ],
        usage=counted,
    )


def _function_of(call: ToolCall) -> ChatCompletionToolCallFunction:
    """The function a call called, with its arguments as JSON's compact text
    (`arguments_text`)."""
    return ChatCompletionToolCallFunction(name=call.name, arguments=arguments_text(call))


def arguments_text(call: ToolCall) -> str:
    """A call's arguments as JSON's compact text, their characters as they are, `{}` for
    none: one rule for a chat completion's `arguments` and a message's `input_json_delta`
    (`actio.api.anthropic_format`). They were made storable, and their numbers JSON's own,
    where the call came in (`actio.chat.relay`): the text is strict JSON."""
    return json.dumps(call.arguments, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _finish_reason(recorded: str | None) -> CompletionFinishReason:
    """Why the model stopped, in OpenAI's words, from the words its ending is recorded
    with (`FINISH_REASONS`)."""
    return FINISH_REASONS.get(recorded or "", "stop")


def error_body(
    status: int, message: str, *, code: str | None = None, param: str | None = None
) -> OpenAIErrorResponse:
    """An error of this status, in OpenAI's form: its `code`, or for a status that has
    one when none is given, that status's (`CODES`), and the member of the request it is
    about, `param`, when one is. The same for the body of a response and for the last
    event of a stream."""
    return OpenAIErrorResponse(
        error=OpenAIError(
            message=message,
            type=error_type(status),
            param=param,
            code=code if code is not None else CODES.get(status),
        )
    )


def error_response(
    status: int,
    message: str,
    *,
    code: str | None = None,
    param: str | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    """An error of this status, in OpenAI's form, with these headers (`error_body`)."""
    body = error_body(status, message, code=code, param=param)
    return JSONResponse(body.model_dump(), status_code=status, headers=headers)


REQUEST_ID = "x-request-id"
"""The header every answer on the gateway's paths but its messages' names its request in,
by the id the server's log names it by: the one both of OpenAI's SDKs read a request's id
from (ADR 0050). Its error has no member for it."""


# --- A key's pace, in an answer's headers ---------------------------------------------


def rate_limit_headers(left: Left) -> dict[str, str]:
    """What a request's take left of its key's pace, in the three headers OpenAI's API
    says a pace of requests in: the plan's number, the whole tokens left, none at a
    refusal, and how long from the take until the bucket is full again (`reset_after`).
    No headers of tokens: nothing here is counted in tokens a minute (ADR 0048)."""
    return {
        "x-ratelimit-limit-requests": str(left.size),
        "x-ratelimit-remaining-requests": str(left.tokens),
        "x-ratelimit-reset-requests": reset_after(left.until_full),
    }


def reset_after(until: timedelta) -> str:
    """How long until a bucket is full again, as OpenAI's `x-ratelimit-reset-*` headers
    say it, in Go's notation for a duration, at whole milliseconds: `250ms` under a
    second; from a second on, seconds with up to three decimals and no trailing zero,
    `1s`, `1.5s`, `59.999s`, after minutes from a minute on, `1m0s`, and after hours from
    an hour on, `1h0m0s`; and `0s` for none."""
    whole_ms = until // timedelta(milliseconds=1)
    if whole_ms == 0:
        return "0s"
    if whole_ms < 1_000:
        return f"{whole_ms}ms"
    hours, rest = divmod(whole_ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, rest = divmod(rest, 1_000)
    said = f"{seconds}.{rest:03d}".rstrip("0").rstrip(".") + "s"
    if hours:
        return f"{hours}h{minutes}m{said}"
    if minutes:
        return f"{minutes}m{said}"
    return said


# --- A chat completion, streamed ------------------------------------------------------


STREAM_MEDIA_TYPE = "text/event-stream"
"""What a streamed answer is sent as: server-sent events, in UTF-8."""

STREAM_HEADERS = {
    "Cache-Control": NO_STORE,  # nothing may keep it, whoever sends it (`actio.api.no_store`)
    "X-Accel-Buffering": "no",  # asks a proxy in between to pass each event on at once
}

DONE = b"data: [DONE]\n\n"
"""A stream's last event, once its answer is whole and recorded."""


class ChatCompletionChunkToolCall(Described):
    """A call of one of the request's tools, whole, in a chunk of its own: never in
    fragments, so each chunk of a call has all of it."""

    index: int
    """Its place among the answer's calls, from 0, in the order they came."""
    id: str
    """The call's id, as the model's server gave it, or `call_1` and on when it gave
    none."""
    type: Literal["function"]
    """Always `function`."""
    function: ChatCompletionToolCallFunction
    """The function called, and what with."""
    extra_content: ChatCompletionToolCallExtraContent | None = Field(
        default=None, exclude_if=lambda extra: extra is None
    )
    """What the model's server gave with the call, such as the signature of the model's
    thought that the Gemini API gives: send it back with the call, as it came, in the
    next request. Left out when it gave nothing."""


class ChatCompletionChunkDelta(Described):
    """What a chunk adds to the answer. A member it doesn't add is left out: the first
    chunk has `role` and an empty `content`, a piece of the answer `content` or
    `reasoning`, a call of a tool `tool_calls`, and the last chunk nothing."""

    role: Literal["assistant"] | None = None
    """Always `assistant`, in the first chunk alone."""
    content: str | None = None
    """The next of the model's words."""
    reasoning: str | None = None
    """The next of what the model thinks before it answers, when it was asked to
    reason, and does."""
    tool_calls: list[ChatCompletionChunkToolCall] | None = None
    """The next call of a tool, whole: one a chunk."""


class ChatCompletionChunkChoice(Described):
    """The one answer, as a chunk adds to it."""

    index: int
    """Always 0."""
    delta: ChatCompletionChunkDelta
    """What this chunk adds to the answer."""
    logprobs: None
    """Always `null`: the chance of each token isn't given here."""
    finish_reason: CompletionFinishReason | None
    """`null` in every chunk but the last, which says why the model stopped: `stop` when
    it finished, `tool_calls` when it called tools, `length` when the answer was cut, at
    its longest, at the end of the model's window or at its server's time for a whole
    answer, and `content_filter` when its provider's filter cut it."""


class ChatCompletionChunk(Described):
    """A chunk of a streamed answer, as OpenAI's API streams a chat completion: one
    server-sent event of the stream, on a `data:` line. The stream ends with
    `data: [DONE]` once the answer is whole; or, once it has begun, with an event that
    is OpenAI's error, when something went wrong, and nothing after that."""

    id: str
    """The request's own id, after `chatcmpl-`, the same in every chunk. Its row of the
    usage ledger is kept under it."""
    object: Literal["chat.completion.chunk"]
    """Always `chat.completion.chunk`."""
    created: int
    """When the request came, as a Unix time, in seconds: the same in every chunk."""
    model: str
    """The name of the model that writes the answer, as `GET /v1/models` lists it: the
    one asked, or one asked in its place. The same in every chunk."""
    choices: list[ChatCompletionChunkChoice]
    """The one answer, as this chunk adds to it. Empty in the chunk that says the tokens
    counted, after the last."""
    usage: CompletionUsage | None = None
    """Only when the request asked for it (`stream_options.include_usage`): `null` in
    every chunk but one more after the last, which has the tokens counted for the
    request. Left out otherwise."""


CHUNK_SCHEMA = "#/components/schemas/ChatCompletionChunk"
"""Where the API's description has a chunk's schema. No route answers with a chunk as its
model, so the framework would leave it out: `actio.api.gateway.describe_streams` puts it
there, beside a streamed message's events."""


@dataclass(slots=True)
class Stream:
    """The events of one streamed answer, each a chunk with the request's own id, the
    moment it came, and the name of the model that writes it."""

    request_id: uuid.UUID
    created: datetime
    model: str
    with_usage: bool
    """Whether the request asked for the tokens counted (`with_usage`): then every chunk
    says `usage`."""
    calls: int = field(default=0, init=False)
    """How many calls of tools were handed on: the next one's place among them."""

    def begun(self) -> bytes:
        """The first chunk: the role, and no words yet."""
        return self._chunk(ChatCompletionChunkDelta(role="assistant", content=""))

    def handed(self, handed: Handed) -> Iterator[bytes]:
        """The chunk of one piece of the answer, or of one call of a tool, as it was
        handed on: each call has its place among the calls, from 0."""
        match handed:
            case Called(call=call):
                yield self.called(self.calls, call)
                self.calls += 1
            case Piece(kind=kind, text=text):
                yield self.piece(kind, text)

    def ended(
        self, finish_reason: str | None, *, read: int, from_cache: int, written: int
    ) -> Iterator[bytes]:
        """The last events, once the request is recorded: the last chunk, why the model
        stopped, from the words its ending is recorded with; for a request that asked for
        them, the tokens counted, of the `read`, those `from_cache`, and those `written`
        (`usage`); and `[DONE]`."""
        yield self.finished(finish_reason)
        if self.with_usage:
            yield self.counted(
                usage(prompt_tokens=read, cached_tokens=from_cache, completion_tokens=written)
            )
        yield DONE

    def piece(self, kind: Kind, text: str) -> bytes:
        """The chunk of one piece of the answer: a thought's, or the words'."""
        if kind == "reasoning":
            return self._chunk(ChatCompletionChunkDelta(reasoning=text))
        return self._chunk(ChatCompletionChunkDelta(content=text))

    def called(self, index: int, call: ToolCall) -> bytes:
        """The chunk of one call of a tool, whole, the answer's `index`-th from 0."""
        made = ChatCompletionChunkToolCall(
            index=index,
            id=call.id,
            type="function",
            function=_function_of(call),
            extra_content=extra_of(call),
        )
        return self._chunk(ChatCompletionChunkDelta(tool_calls=[made]))

    def finished(self, finish_reason: str | None) -> bytes:
        """The last chunk: why the model stopped, from the words its ending is recorded
        with, and nothing more of the answer."""
        return self._chunk(ChatCompletionChunkDelta(), finish_reason=_finish_reason(finish_reason))

    def counted(self, tokens: CompletionUsage) -> bytes:
        """The chunk after the last, for a request that asked for it: no choice, and the
        tokens counted."""
        return event(self._made([], tokens))

    def _chunk(
        self,
        delta: ChatCompletionChunkDelta,
        *,
        finish_reason: CompletionFinishReason | None = None,
    ) -> bytes:
        choice = ChatCompletionChunkChoice(
            index=0, delta=delta, logprobs=None, finish_reason=finish_reason
        )
        return event(self._made([choice], None))

    def _made(
        self, choices: list[ChatCompletionChunkChoice], tokens: CompletionUsage | None
    ) -> ChatCompletionChunk:
        made = ChatCompletionChunk(
            id=f"chatcmpl-{self.request_id}",
            object="chat.completion.chunk",
            created=int(self.created.timestamp()),
            model=self.model,
            choices=choices,
        )
        if self.with_usage:
            # Set, and so said, `null` as well: a member that isn't set is left out.
            made.usage = tokens
        return made


def event(chunk: ChatCompletionChunk | OpenAIErrorResponse) -> bytes:
    """One chunk, or an error, as a server-sent event: one `data:` line of compact JSON,
    its text as it is, and an empty line. A line break inside a text is escaped by JSON,
    so a chunk is always one line. A member of a chunk that wasn't set is left out."""
    sent = chunk.model_dump(mode="json", exclude_unset=True)
    return (
        b"data: " + json.dumps(sent, separators=(",", ":"), ensure_ascii=False).encode() + b"\n\n"
    )


def error_event(
    status: int, message: str, *, code: str | None = None, param: str | None = None
) -> bytes:
    """What went wrong once a stream had begun, as its last event: the error the answer
    would have been given whole, with this status (`error_body`), which the event
    itself has no place for."""
    return event(error_body(status, message, code=code, param=param))


# --- A body that isn't of the expected form -------------------------------------------


def what_is_wrong(errors: Sequence[Mapping[str, Any]], sent: Any) -> tuple[str, str | None]:
    """What to say of a body that isn't of the expected form, and the place to name as
    `param`: the first thing wrong, where it is as the request wrote it, and how many more
    there are. `errors` are the framework's, in its order, each with its `loc`, `type` and
    `msg`; `sent` is the body as it was read, the JSON or its text.

    Never what was sent: only the names of the members this API knows, the places of
    items in a list, and the words the framework has for each kind of mistake. `param` is
    `null` when the place is the body itself: none at all, no JSON, no object, or one of
    too many values. The same words are Anthropic's form's on its paths, whose error has
    no place for `param` and says the place in them alone (`actio.api.problems`).

    Every mistake is taken to be in the body: no route under `/v1/` takes a query, or a
    header of its own, that can be refused for its form. A route that takes one says
    here first where such a mistake is."""
    if not errors:
        return "The request doesn't have the expected form.", None
    first = errors[0]
    param = _place(first["loc"], sent, missing=first["type"] == "missing")
    where = "its body" if param is None else f"`{param}`"
    said = f"The request doesn't have the expected form: {where}: {str(first['msg']).rstrip('.')}."
    more = len(errors) - 1
    if more == 1:
        said += " One more thing is wrong in it too."
    elif more > 1:
        said += f" {more} more things are wrong in it too."
    return said, param


def _place(loc: Sequence[str | int], sent: Any, *, missing: bool) -> str | None:
    """Where a mistake at `loc` is, as the request wrote it, such as
    `messages[0].content`: `loc` after its first part, which says where in the request,
    the body here, followed through `sent` as far as it goes. A name that isn't the
    request's own, such as that of a branch of a union, is left out, and so is a number
    where there is no list: an offset in a text that is no JSON. The last name, of a
    member that is `missing`, is kept, since the request doesn't have it."""
    at = sent
    found: list[str | int] = []
    rest = list(loc[1:])
    for number, part in enumerate(rest):
        if isinstance(at, dict) and isinstance(part, str):
            if part in at:
                found.append(part)
                at = at[part]
            elif missing and number == len(rest) - 1:
                found.append(part)
        elif isinstance(at, list) and isinstance(part, int) and 0 <= part < len(at):
            found.append(part)
            at = at[part]
    written = ""
    for part in found:
        if isinstance(part, int):
            written += f"[{part}]"
        else:
            written += f".{part}" if written else part
    return written or None
