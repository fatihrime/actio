"""OpenAI's form, written in one place: what a program sends and reads under `/v1/`, the
developer gateway, as `ui_stream` is the one place for what a browser reads of a turn.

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

The official SDKs choose the class of the exception they raise by the status alone, and
read `message`, `type`, `param` and `code` from the `error` member: OpenAI's Python SDK in
the API's tests, its JavaScript one end to end. A stream's error has no status, and each
raises its `APIError` for it, with the same four. Which responses get this form is
`actio.api.problems`'s to say, from the request's path: whoever raises an error raises a
`Problem`, under `/v1/` as anywhere (ADR 0034).
"""

import json
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from fastapi.responses import JSONResponse
from pydantic import Discriminator, Field, Tag, model_validator
from pydantic_core import PydanticCustomError

from actio.api.body import Body
from actio.api.described import Described
from actio.chat.answering import Kind
from actio.chat.parts import Part, ReasoningPart, TextPart
from actio_llm import Assistant, Message, System, User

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
    no member is to blame, or the body as a whole is: none at all, no JSON, or no
    object."""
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


def _branch(sent: Any) -> str | None:
    """Which form a member that is a string or a list was sent in: `text`, `list`, or
    neither, which is one mistake, said in words of this API's own, and not one for each
    form it could have had."""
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
        _branch,
        custom_error_type="content_type",
        custom_error_message="Input should be a string, or a list of parts",
    ),
]

Stop = Annotated[
    Annotated[str, Tag("text")]
    | Annotated[list[str], Field(min_length=1, max_length=4), Tag("list")],
    Discriminator(
        _branch,
        custom_error_type="stop_type",
        custom_error_message="Input should be a string, or a list of 1 to 4 strings",
    ),
]


class ChatCompletionRequestMessage(Described):
    """A message of the conversation, in the form OpenAI's API takes one. Any member
    beside these, such as `name`, is passed over."""

    role: str
    """`system` or `developer`, the instructions, which are one and the same here; `user`,
    what the person asks; or `assistant`, an earlier answer. Any other role is refused,
    `tool` and `function` among them: no tools are offered to a model here yet."""
    content: Content | None = None
    """What the message says: a string, or a list of parts of type `text`, whose texts
    are joined by a line break. Every message here needs it, an earlier answer too."""
    tool_calls: list[Any] | None = None
    """Of an earlier answer: refused unless it is empty, since no tools are offered to a
    model here yet."""
    function_call: dict[str, Any] | None = None
    """Of an earlier answer: refused, since no tools are offered to a model here yet."""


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

    model: str
    """The name of the model to ask, as `GET /v1/models` lists it, such as `standard`.
    When it can't answer before its first word, a model asked in its place does, and the
    answer's `model` names that one. The request costs what a request to the model
    named costs, whoever answers."""
    messages: list[ChatCompletionRequestMessage] = Field(min_length=1)
    """The conversation so far, oldest first, at least one message. The model is shown
    them as they are, in this order, and nothing else: no instructions are added."""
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
    tools: list[Any] | None = None
    """Refused unless it is empty: no tools are offered to a model here yet."""
    functions: list[Any] | None = None
    """Refused unless it is empty: no tools are offered to a model here yet."""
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
    program then reads: several answers, a call of a tool, an answer in JSON's form, the
    chance of each token, or audio; and a message that isn't text, or that answers or
    makes a call of a tool."""
    if request.n is not None and request.n != 1:
        return Refused("n", "One answer is written for a request here: leave `n` out, or send 1.")
    if request.tools:
        return Refused("tools", _no_tools("leave `tools` out, or send an empty list"))
    if request.functions:
        return Refused("functions", _no_tools("leave `functions` out, or send an empty list"))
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
    for number, message in enumerate(request.messages):
        if (found := _refused_in(message, f"messages[{number}]")) is not None:
            return found
    return None


def _refused_in(message: ChatCompletionRequestMessage, at: str) -> Refused | None:
    """What of `message`, at `at` in its request, is refused, if anything."""
    if message.role not in ROLES:
        return Refused(
            f"{at}.role",
            "A message's role here is `system`, `developer`, `user` or `assistant`: no tools"
            " are offered to a model yet, so no tool's result is taken either.",
        )
    if message.role == "assistant" and message.tool_calls:
        return Refused(f"{at}.tool_calls", CALLED_A_TOOL.format(member="tool_calls"))
    if message.role == "assistant" and message.function_call is not None:
        return Refused(f"{at}.function_call", CALLED_A_TOOL.format(member="function_call"))
    if message.content is None:
        return Refused(
            f"{at}.content",
            "A message here needs its words: send its `content`, as a string or a list of"
            " parts of type `text`.",
        )
    if not isinstance(message.content, str) and any(
        part.type != "text" for part in message.content
    ):
        return Refused(
            f"{at}.content",
            "Only text is taken in a message here: send its `content` as a string, or as a"
            " list of parts of type `text`.",
        )
    return None


def _no_tools(instead: str) -> str:
    return f"Tools aren't offered to a model here yet: {instead}."


CALLED_A_TOOL = (
    "Tools aren't offered to a model here yet, so an earlier answer that called one isn't"
    " taken either: leave its `{member}` out, and send its words as its `content`."
)


def messages_of(request: ChatCompletionRequest) -> list[Message]:
    """The messages of a request that nothing in was refused (`refused`), in the neutral
    format, in the order sent, and nothing added: each with its text, a list's parts
    joined by a line break."""
    made: list[Message] = []
    for message in request.messages:
        content = message.content
        if isinstance(content, str):
            text = content
        else:
            text = "\n".join(part.text or "" for part in content or ())
        made.append(ROLES.get(message.role, User)(text))
    return made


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


type CompletionFinishReason = Literal["stop", "length", "content_filter"]

FINISH_REASONS: dict[str, CompletionFinishReason] = {
    "stop": "stop",
    "length": "length",
    "content_filter": "content_filter",
    # OpenAI's API has one word for an answer that was cut, whichever limit cut it.
    "context_window": "length",
    "time_limit": "length",
}
"""Why the model stopped, in OpenAI's words, by the words an ending is recorded with.
Any other is `stop`: no tool is offered, so no answer ends by calling one."""


class ChatCompletionMessage(Described):
    """The answer, as OpenAI's API gives one."""

    role: Literal["assistant"]
    """Always `assistant`."""
    content: str
    """The model's words: an empty string when it wrote none."""
    reasoning: str = Field(default="", exclude_if=lambda reasoning: not reasoning)
    """What the model thought before it answered, when it did: left out when it thought
    nothing."""


class ChatCompletionChoice(Described):
    """The one answer."""

    index: int
    """Always 0."""
    message: ChatCompletionMessage
    logprobs: None
    """Always `null`: the chance of each token isn't given here."""
    finish_reason: CompletionFinishReason
    """Why the model stopped: `stop` when it finished, `length` when the answer was cut,
    at its longest, at the end of the model's window or at its server's time for a
    whole answer, and `content_filter` when its provider's filter cut it."""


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
) -> ChatCompletion:
    """The whole answer to the request called `request_id`, which came at `created`:
    what the model called `model` wrote, `parts`, why it stopped, and the tokens
    `counted` for it."""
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
                message=ChatCompletionMessage(role="assistant", content=words, reasoning=thought),
                logprobs=None,
                finish_reason=_finish_reason(finish_reason),
            )
        ],
        usage=counted,
    )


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


# --- A chat completion, streamed ------------------------------------------------------


STREAM_MEDIA_TYPE = "text/event-stream"
"""What a streamed answer is sent as: server-sent events, in UTF-8."""

STREAM_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",  # asks a proxy in between to pass each event on at once
}

DONE = b"data: [DONE]\n\n"
"""A stream's last event, once its answer is whole and recorded."""


class ChatCompletionChunkDelta(Described):
    """What a chunk adds to the answer. A member it doesn't add is left out: the first
    chunk has `role` and an empty `content`, a piece of the answer `content` or
    `reasoning`, and the last chunk nothing."""

    role: Literal["assistant"] | None = None
    """Always `assistant`, in the first chunk alone."""
    content: str | None = None
    """The next of the model's words."""
    reasoning: str | None = None
    """The next of what the model thinks before it answers, when it was asked to
    reason, and does."""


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
    it finished, `length` when the answer was cut, at its longest, at the end of the
    model's window or at its server's time for a whole answer, and `content_filter`
    when its provider's filter cut it."""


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
model, so the framework would leave it out: `actio.api.problems.describe` puts it there,
beside OpenAI's error, which no route answers with either."""


@dataclass(frozen=True, slots=True)
class Stream:
    """The events of one streamed answer, each a chunk with the request's own id, the
    moment it came, and the name of the model that writes it."""

    request_id: uuid.UUID
    created: datetime
    model: str
    with_usage: bool
    """Whether the request asked for the tokens counted (`with_usage`): then every chunk
    says `usage`."""

    def begun(self) -> bytes:
        """The first chunk: the role, and no words yet."""
        return self._chunk(ChatCompletionChunkDelta(role="assistant", content=""))

    def piece(self, kind: Kind, text: str) -> bytes:
        """The chunk of one piece of the answer: a thought's, or the words'."""
        if kind == "reasoning":
            return self._chunk(ChatCompletionChunkDelta(reasoning=text))
        return self._chunk(ChatCompletionChunkDelta(content=text))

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
    `null` when the place is the body itself: none at all, no JSON, or no object.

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
