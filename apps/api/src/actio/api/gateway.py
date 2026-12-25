"""The developer gateway: routes under `/v1`, in the form OpenAI's API has, for a program
that carries an API key (ADR 0034), and on `/v1/messages` and below it in the form
Anthropic's has (ADR 0043), and at `/v1/responses` in that of OpenAI's Responses API
(ADR 0052).

- `GET /v1/models`: every model on offer;
- `GET /v1/models/{model}`: one of them, by all that follows in the path: an id with a
  slash in it is one id, and a model nobody offers;
- `POST /v1/messages/count_tokens`: how many tokens a request's messages are, by Actio's
  own guess, in Anthropic's form;
- `POST /v1/chat/completions`: an answer to the request's messages, whole (ADR 0035), or
  as it is written (ADR 0036);
- `POST /v1/messages`: an answer to the request's messages, in Anthropic's form, asked as
  a chat completion is, whole (ADR 0044), or as it is written (ADR 0045);
- `POST /v1/responses`: an answer to the request's `input`, in the form of OpenAI's
  Responses API, asked and streamed as a chat completion is (ADR 0052).

Each takes a key, any key that works, and no session: a session's cookie is not looked
at (`CurrentKey`). A model is named by its name in the models file, and the two lists and
the count are the catalog's alone: no model's server is asked, and nothing is waited
for. Whether a model can answer right now is `GET /api/models`'s to say. Every error
here is OpenAI's, and on the messages' paths Anthropic's, made from the `Problem`
raised, wherever it was raised (`actio.api.problems`). The two lists and the count are
counted against no rate limit: a route that refuses whoever has no key that works is not
one that anyone can call (ADR 0033). The count costs nothing, and takes nothing of what
a key may ask. A chat completion, a message and a response count against their key's own
pace, when the plan of the key's account says one (ADR 0039), and against what their key
has under way at once, when the plan says how many it may (ADR 0040): one bucket and one
set for all three, so that a key has its plan's numbers once, whichever form it speaks.
Each request here is named by one id before any route (`RequestId`, ADR 0050): the one
its answer's header says, every line of the log about it, its row of the ledger and its
place under way, and its answer's `id`, after `chatcmpl-`, `msg_` or `resp_`.

A chat completion, a message and a response are asked by one body (`_ask`), each from
what its form read of the request, in neutral terms (`_Wanted`), and with the few words of
its form that a refusal on the way says (`_Said`): no line of the order is written twice,
and each route answers what came of it in its own form, whole, or as a stream, which all
three send by one order (`_Asked.answered_as`, `_streamed`), each in the events of its form
(`_Form`). A request is asked as a turn is
(`actio.chat.starting.begin`), in its order, before a model is asked: the key's pace,
where a turn's start asks the chat's, and the
place it takes among what its key has under way; then the model's chain by what is
known of it, the room, the providers' budgets, a provider's own wait and the breakers,
by the one rule (`Chain.asked_with`); then the credits, held for the key's account at
the asked model's price, whoever answers. A refusal on the way leaves nothing behind but
the token of the key's pace, which every request takes once its model is found: a place
taken is back before the refusal leaves, and a request that runs gives its place back
once it is recorded, before its answer's end leaves. It runs in the app's `TurnRunner`,
as a `request`, so that a shutdown ends it as it ends a turn, and the route waits for
it: a program that hangs up stops its model, since nobody else can read the answer.
Nothing of it is stored but what it cost: its row of the usage ledger, which names its
key, and the same added to what its key has spent (`actio.chat.relay`, ADR 0041). The
log says which key asked, once the request is past its key's own limits. Not passed, on
purpose: the chat's rate limit, a person's pace, and the plan's answers at once, counted
from turns' rows.

Where the plan of a key's account states a pace, every answer from the request's token
on says what the take left of the key's bucket, in the three headers of its form
(`_Said.paced`, ADR 0048): the pace's own 429, every later refusal and failure, a whole
answer and a stream, which sends them at its start. Written once, here in the order both
forms share: `_ask` puts them on every problem it raises past the take, and `_Asked` on
the answer, whole or streamed, and on the problem its outcome is. Nothing before the
take says them, nor the 503 of a limiter that couldn't count.

Every answer from the hold on the account's credits on says each window of the account's
plan as it stands when its headers are written, and, where the request had ended with
its record by then, what it was counted for, in headers of Actio's own, the same on every
route that answers (`actio.api.usage.usage_headers`, ADR 0049): the usage limit's own refusal, by a
read at the request's moment, nothing held for it, in `_reserve`; and the answer, whole
or streamed, and the problem its outcome is, by a read once its outcome or its first
piece is in (`_ask`), which `_Asked` holds and puts on beside the pace's. One read of
the counters, which writes nothing and never fails an answer: one it can't make says
no window. A stream that has begun says no cost, its headers leaving before it is known.
Nothing before the hold says them, nor the 503 of usage counters away, the 499 nobody
reads, for which nothing is read, or the 500 of a mistake nobody caught.

A streamed answer's response begins with the model's first piece (ADR 0036), in either
form (ADR 0045). Until then everything is as for a whole answer: a model that failed, a
shutdown, a row of the ledger that couldn't be written and a mistake of Actio's own are
answered with their status, and a hang-up stops the model. From then on the relay hands
each piece on as it comes, never waiting for the program, and the pieces wait in the
process for the response to send them (`_Pieces`); what goes wrong is the stream's last
event, and how the answer ended is said only once the request is recorded. When the
response is over, however that came about, its model is stopped (`_Streaming`): a
program that hung up in the middle has its model stopped there, as before its first
piece. What differs by form is how each event is written, and that is the form's own:
OpenAI's chunks in `openai_format` (`Stream`), Anthropic's events in `anthropic_format`
(`MessageStream`), and the Responses API's events in `responses_format`
(`ResponseStream`, ADR 0052).

A program may offer its own tools to the model (ADR 0037), in every form (ADR 0046, ADR
0052):
they are passed on, and the model's calls of them are its answer's, whole, or each in a
chunk, a block or an item of its own in a stream, which a call begins as a piece does. Nothing
here runs a tool. Tools offered to a model when no ready model of its chain can call any
are refused, at the place where reasoning asked of a model that can't is, in the words
of the request's form (`_Said`). A call that `tool_choice` requires is passed
on to the model's server, and its answer held to it in the relay, which hands nothing on
before the call: so a stream begins with it, and an answer without it fails, 502, as a
status, having given nothing. What its model wrote is counted all the same, as it is
for an answer its model's server refused for its use of tools, and for a call by a model
that was offered no tools, the model's failure, since whoever sends the request can
bring each about: the error says so, and tells an SDK not to try it again by itself
(`_failed`).
"""

import asyncio
import logging
import math
import uuid
from collections.abc import (
    AsyncIterator,
    Callable,
    Coroutine,
    Iterable,
    Iterator,
    Mapping,
    Sequence,
)
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from fastapi import APIRouter, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.types import Receive, Scope, Send

from actio.api import anthropic_format, openai_format, responses_format
from actio.api.anthropic_format import (
    AnthropicCountTokensRequest,
    AnthropicCreateMessageRequest,
    AnthropicMessageResponse,
    AnthropicTokensCount,
    AnthropicUsage,
)
from actio.api.catalog import not_ready
from actio.api.dependencies import (
    NO_KEY,
    AppResources,
    Clock,
    CurrentKey,
    Database,
    KeyUse,
    Models,
    Now,
    RequestId,
    Runner,
    Usage,
)
from actio.api.openai_format import (
    ChatCompletion,
    ChatCompletionRequest,
    CompletionUsage,
    OpenAIModel,
    OpenAIModelList,
)
from actio.api.problems import Problem
from actio.api.rate_limits import (
    AWAY,
    CHAT_COMPLETIONS,
    MESSAGES,
    RESPONSES,
    Limits,
    Noun,
    RateLimits,
    TooFast,
)
from actio.api.responses_format import (
    OpenAIResponse,
    OpenAIResponseCreateRequest,
    OpenAIResponseUsage,
)
from actio.api.usage import UNAVAILABLE, usage_headers
from actio.catalog import Asked, Catalog, ModelStatus, OfferedModel, Spent
from actio.chat import answering, relay
from actio.chat.answering import Asking, Halt, Used
from actio.chat.relay import Handed, Relayed, UnderWay
from actio.chat.running import TurnRunner
from actio.core.at_once import AtOnce, AtOnceUnavailableError, Place
from actio.core.budget import Budgets, BudgetsUnavailableError
from actio.core.rate_limit import Left
from actio.core.resources import Resources
from actio.core.text import in_words
from actio.identity.keys import KeyHolder
from actio.usage.limits import (
    Account,
    LimitReachedError,
    Reserved,
    UsageLimits,
    UsageUnavailableError,
)
from actio_llm import (
    ChatRequest,
    Message,
    MustCall,
    ToolSpec,
    prompt_tokens,
    signature_tokens,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["gateway"])

NO_SUCH_MODEL = "No model is called that. GET /v1/models lists them."

NOT_OFFERED: dict[int | str, dict[str, Any]] = {
    404: {"description": "No model is called that. `code` says `model_not_found`."}
}

USAGE_SAID = (
    "Headers of Actio's own, the same for a chat completion, a message and a response, say "
    "the usage "
    "of the key's account, each window of its plan as it stands when the answer's headers "
    "are written: `x-usage-session-limit`, the credits a session allows; "
    "`x-usage-session-remaining`, how many a new request could still hold; and "
    "`x-usage-session-reset`, the moment the session starts over, in RFC 3339, such as "
    "`2026-12-06T20:04:05Z`, left out while no session is open; the same for the week, "
    "`x-usage-week-limit`, `x-usage-week-remaining` and `x-usage-week-reset`; none for a "
    "window the plan doesn't have. And `x-usage-cost`, the credits this request was "
    "counted for, once it has ended. A stream says the windows at its start, with what is "
    "held for its answer, and no cost: its last events say its tokens, a chat "
    "completion's when it is asked with `stream_options.include_usage`. Every refusal and "
    "failure after the credits are held says the windows too, and a failure says its cost "
    "where what it used was recorded, 0 when it cost nothing."
)
"""What the 200 of a chat completion, of a message and of a response says of the usage
headers."""

USAGE_SAID_AT_ITS_LIMIT = (
    "The windows' headers say where each stands, nothing held for this request: "
    "`x-usage-session-limit`, `x-usage-session-remaining` and `x-usage-session-reset`, "
    "and `x-usage-week-limit`, `x-usage-week-remaining` and `x-usage-week-reset`."
)
"""What the 429 of a chat completion, of a message and of a response says of the usage
headers at a usage limit."""

CANT_REASON = (
    'This model can\'t reason before it answers: leave `reasoning_effort` out, or send "none".'
)

CANT_THINK = (
    "`thinking`: This model can't reason before it answers: leave `thinking` out, or send its"
    ' type as "disabled".'
)
"""The same refusal on the messages' paths, whose error has no member for the place: its
words say it."""

CANT_REASON_IN_A_RESPONSE = (
    "This model can't reason before it answers: leave `reasoning` out, or send its `effort`"
    ' as "none".'
)
"""The same refusal at `POST /v1/responses`, which asks for reasoning by its `reasoning`'s
`effort`."""

CANT_CALL = "This model can't call tools: leave `tools` out, or ask another model."
"""For a request that offers tools when no ready model of its model's chain can call
any (`ModelStatus.tools`)."""

CANT_CALL_TOOLS = f"`tools`: {CANT_CALL}"
"""The same refusal on the messages' paths, whose error has no member for the place: its
words say it."""

NOT_CALLED = (
    "The model didn't call a tool, as the request's `tool_choice` requires. Try again, or"
    ' send `tool_choice` as "auto".'
)
"""For a request whose answer doesn't hold the call its `tool_choice` requires."""

NOT_CALLED_IN_A_MESSAGE = (
    "The model didn't call a tool, as the request's `tool_choice` requires. Try again, or"
    ' send `tool_choice` as {"type": "auto"}.'
)
"""The same failure on the messages' paths, which says `tool_choice` as a message's
request writes it."""

COUNTED = "What the model wrote was counted against this key's account."
"""Said after a failure's own words when the request was counted all the same: a call
required and not made, an answer its model's server refused for its use of tools, or a
call by a model that was offered no tools, which whoever sends the request can bring
about (`relay.relay`)."""

STOPPING = "This server is stopping, and the answer wasn't finished. Try again in a moment."
"""For the 503 of a request a shutdown ended before its model had finished."""

GONE = 499
"""The status of the response to a program that hung up, as some servers write it: no
status of HTTP's own says it."""

SDKS_WAIT_AT_MOST_S = 120
"""The longest refusal for now an SDK of OpenAI's waits out by itself: longer, and its
429 says `x-should-retry: false` too, so that none tries it again before its wait is
over and is refused again. The larger of the two SDKs' own, read in their sources on
2026-11-30: the Python SDK 3.46.0 waits out a `Retry-After` of up to its
`MAX_RETRY_AFTER_DELAY`, 120 s (`openai/_constants.py`), and doesn't try a longer one
again; the JavaScript SDK 7.65.0 waits out one of up to 60 s, and tries a longer one
twice more after its own short pauses. Both obey `x-should-retry: false`. At 60, a
program of the Python SDK's would no longer wait out a refusal of 61 to 120 s, and
have it answered.

On the messages' paths the same rule holds, and matters more: Anthropic's SDKs wait out
any `Retry-After` by themselves, with no bound of their own, as read in their sources
on 2026-12-04, the Python SDK 2.17.0 up to 4,294,967 s (`anthropic/_base_client.py`,
`_calculate_retry_timeout`) and the JavaScript SDK 1.16.0 up to 2^31-1 ms
(`client.js`), and both obey `x-should-retry: false`. Each closes the refused response
and then waits, so the program's call doesn't return until the wait is over. Past this,
a program of theirs is told not to wait a long refusal out, and to try again later
itself."""


@dataclass(frozen=True, slots=True)
class _Failed:
    """How the route answers a request whose model failed."""

    status: int
    code: str | None = None
    param: str | None = None


TOO_LONG_FOR_ITS_MODEL = "context_overflow"
"""The code a request whose conversation its model's server found too long is stored
under (`answering.code_for`)."""

TOO_LONG = "These messages are too long for the model. Send fewer, or shorter ones."
"""For a chat completion's request, and a message's, whose `messages` are too long for
the model."""

TOO_LONG_AS_INPUT = "This `input` is too long for the model. Send a shorter one."
"""The same failure at `POST /v1/responses`, whose request holds its conversation in
`input`, a string or a list of items."""

FAILED = {
    "model_unavailable": _Failed(503),
    "model_missing": _Failed(503),
    "model_too_slow": _Failed(504),
    "answer_interrupted": _Failed(502),
    "model_error": _Failed(502),
    "model_refused": _Failed(400),
    TOO_LONG_FOR_ITS_MODEL: _Failed(400, code="context_length_exceeded"),
    relay.TOOL_NOT_CALLED: _Failed(502, param="tool_choice"),
}
"""A model that failed, by the code its failure is stored under (`answering.code_for`),
as the route answers it. A call required and not made is said in its form's own words,
which name `tool_choice` as the form writes it (`_Said.not_called`), and a conversation
too long for the model in its form's own too, which name the member that holds it, as
its `param` in a form that has a place for one (`_Said.too_long`)."""


@dataclass(frozen=True, slots=True)
class _Wanted:
    """What a request of the gateway's asks of its model, as its form read it, in neutral
    terms: a chat completion's, a message's and a response's alike, so that the order a
    request is asked in is written once (`_ask`)."""

    model: str
    """The name of the model asked, as the request wrote it."""
    messages: list[Message]
    tools: tuple[ToolSpec, ...] = ()
    """The tools the models are shown: none for none."""
    thinking: bool = False
    """Whether the request asks its model to reason before it answers."""
    most_written: int | None = None
    """The most tokens the request lets its answer have. `None`: as many as the model and
    the usage limits allow."""
    temperature: float | None = None
    top_p: float | None = None
    seed: int | None = None
    stop: tuple[str, ...] = ()
    must_call: MustCall | None = None
    """The call of a tool its answer has to hold, of any tool or of the one named."""
    one_call: bool = False
    """Whether its answer holds one call of a tool at most."""
    streams: bool = False
    """Whether its answer is read as it is written."""


@dataclass(frozen=True, slots=True)
class _Said:
    """The words of the shared order's refusals and failures that differ by the form a
    request was asked in: what its requests are called, by the pace and by the number
    under way; the refusals of reasoning asked of a model that can't, and of tools
    offered to models that can't call them, which name the form's member; a call
    required and not made, which names `tool_choice` as the form writes it; and a
    conversation too long for the model, which names the member that holds it. And the
    headers its answers say the key's pace in. Nothing else of the order differs."""

    called: Noun
    cant_reason: str
    cant_reason_param: str | None
    """The member the refusal of reasoning names as its `param`, in a form that has a
    place for one."""
    cant_call: str
    cant_call_param: str | None
    """The member the refusal of tools names as its `param`, in a form that has a place
    for one."""
    not_called: str
    """The words of the 502 of an answer without the call its request requires
    (`relay.TOOL_NOT_CALLED`)."""
    too_long: str
    """The words of the 400 of a conversation too long for the model
    (`TOO_LONG_FOR_ITS_MODEL`)."""
    too_long_param: str | None
    """The member that failure names as its `param`, the one that holds the conversation,
    in a form that has a place for one."""
    paced: Callable[[Left], dict[str, str]]
    """What a request's take left of its key's pace, in the headers of the form, by its
    own names: written in the form's own module."""


AS_A_CHAT_COMPLETION = _Said(
    CHAT_COMPLETIONS,
    CANT_REASON,
    "reasoning_effort",
    CANT_CALL,
    "tools",
    NOT_CALLED,
    TOO_LONG,
    "messages",
    openai_format.rate_limit_headers,
)
"""`POST /v1/chat/completions`, in OpenAI's form."""

AS_A_MESSAGE = _Said(
    MESSAGES,
    CANT_THINK,
    None,
    CANT_CALL_TOOLS,
    None,
    NOT_CALLED_IN_A_MESSAGE,
    TOO_LONG,
    None,
    anthropic_format.rate_limit_headers,
)
"""`POST /v1/messages`, in Anthropic's form, whose error says the place in its words."""

AS_A_RESPONSE = _Said(
    RESPONSES,
    CANT_REASON_IN_A_RESPONSE,
    "reasoning.effort",
    CANT_CALL,
    "tools",
    NOT_CALLED,
    TOO_LONG_AS_INPUT,
    "input",
    openai_format.rate_limit_headers,
)
"""`POST /v1/responses`, in the form of OpenAI's Responses API, whose errors and pace are
OpenAI's, whose `tool_choice` is written as a chat completion's word is, and whose
conversation is its `input`."""


@router.get("/v1/models", responses=NO_KEY)
async def list_gateway_models(_: CurrentKey, catalog: Models) -> OpenAIModelList:
    """Every model on offer, in the form OpenAI's API lists its own, by the names to ask
    for them by, in the order `GET /api/models` lists them in. Whether each can answer
    right now isn't said here: `GET /api/models` says it."""
    return openai_format.model_list(offered.name for offered in catalog)


# The rest of the path, slashes and all: an SDK sends `openai/gpt-oss-20b` as one id, and
# a parameter that ended at a slash left it to the framework's own 404, which names no
# model and has no `code`.
@router.get("/v1/models/{model:path}", responses={**NO_KEY, **NOT_OFFERED})
async def get_gateway_model(model: str, _: CurrentKey, catalog: Models) -> OpenAIModel:
    """One model on offer, by the name to ask for it by, in the form OpenAI's API gives
    one. 404 for a model nobody offers."""
    # By its name as it is: `catalog.get` takes no name at all for the default model's,
    # and nothing comes after `/v1/models/` in a path that ends there.
    if model not in {offered.name for offered in catalog}:
        # Not repeated: a path's text has no bound.
        raise Problem(404, NO_SUCH_MODEL, code="model_not_found")
    return openai_format.model(model)


@router.post(
    "/v1/messages/count_tokens",
    responses={
        400: {
            "description": "The body isn't of the expected form, or holds what isn't taken "
            "here: a `thread`, since no conversation is kept between requests; a tool of "
            "another type than `custom`, such as one of Anthropic's own, "
            "two tools of one name, or a `tool_choice` of another type, or that requires a "
            "call no tool of the request can be; a block that isn't text in `system` or in "
            "a tool's result; a block a message of its role doesn't hold, such as an image, "
            "a document, a call of a tool in a `user` message or a tool's result in an "
            "earlier answer; a tool's result after text, or of no call an earlier answer "
            "made; a role other than `user`, `assistant` and `system`; or messages that are "
            "blank instructions alone. The error's `message` says where, as the request "
            "wrote it."
        },
        **NO_KEY,
        404: {"description": "No model is called that."},
        503: {"description": "The server is taking in too much at once."},
    },
)
async def count_message_tokens(
    body: AnthropicCountTokensRequest, _: CurrentKey, catalog: Models
) -> AnthropicTokensCount:
    """How many tokens a request's messages, instructions and tools are to the model
    named, in the form Anthropic's API says it: by Actio's own guess, the one by which
    the model's room, its provider's budget and the credits held for a request go, and
    not a count of the model's own tokenizer, which may say another number.

    No model is asked, nothing is waited for, and nothing is counted: it costs nothing,
    and takes nothing of how often, or how much at once, the key may ask. The request is
    read as a message's is: its text, an earlier answer's calls of tools and their
    results, and the tools the model is shown, none with a `tool_choice` of type `none`.
    What a message refuses by name is refused, a `thread` among it, since no conversation
    is kept between requests; what an earlier answer's model thought is passed over, as
    is every member of the request beside `model`, `messages`, `system`, `tools`,
    `tool_choice` and `thread`, and the headers `anthropic-version` and
    `anthropic-beta`."""
    if (refused := anthropic_format.refused(body)) is not None:
        raise Problem(400, refused)
    # By its name as it is, as a chat completion's: never the default model's.
    if body.model not in {offered.name for offered in catalog}:
        raise Problem(404, NO_SUCH_MODEL)
    offered = catalog.get(body.model)
    messages = anthropic_format.messages_of(body)
    # The very guess a chat completion's is, made by the same two functions, of the
    # messages and the tools the model is shown, and read as the model named would read
    # the request: the number a message's stream says at its start.
    return anthropic_format.tokens_count(
        offered.reads(
            prompt_tokens(messages, anthropic_format.tools_of(body)), signature_tokens(messages)
        )
    )


@router.post(
    "/v1/chat/completions",
    response_model=ChatCompletion,
    responses={
        200: {
            "description": "The answer: whole, as a chat completion; or, asked with "
            "`stream: true`, as it is written, in server-sent events, each a chunk of it on "
            "a `data:` line, and `data: [DONE]` once it is whole and counted. A stream "
            "begins with the model's first piece. What goes wrong after that is its last "
            "event, OpenAI's error, with nothing after it. Where the plan of the key's "
            "account sets a pace, three headers say what this request left of it, as "
            "OpenAI's API says a pace of requests: `x-ratelimit-limit-requests`, how many "
            "a minute; `x-ratelimit-remaining-requests`, how many more may be asked right "
            "away; and `x-ratelimit-reset-requests`, how long from this request until that "
            "many may again, such as `1s` or `1m0s`. Every refusal and failure after the "
            "pace is counted says them too. " + USAGE_SAID,
            "content": {
                openai_format.STREAM_MEDIA_TYPE: {"schema": {"$ref": openai_format.CHUNK_SCHEMA}}
            },
        },
        400: {
            "description": "The body isn't of the expected form, or holds a member that "
            "isn't taken here, such as `n` other than 1, or a tool that isn't a function: "
            "`param` names where, as the request wrote it. Or two tools have one name, or "
            "`tool_choice` requires a call that no tool of the request can be, or a tool's "
            "result answers no call before it. Or reasoning is asked of a model that can't "
            "reason, or tools are offered to a model that can't call them, or the model's "
            "server refused the request, or the messages are too long for the model, which "
            "`code` says as `context_length_exceeded`."
        },
        **NO_KEY,
        **NOT_OFFERED,
        429: {
            "description": "This key asks faster than the plan of its account allows, in "
            "chat completions a minute, its messages and responses counted with them: `code` "
            "says `rate_limit_exceeded`, `Retry-After` how long to wait, in seconds and a "
            "minute at most, `retry-after-ms` the same in milliseconds, and "
            "`x-ratelimit-remaining-requests` 0. "
            "Or this key has as many chat completions under way as the plan of its account "
            "allows at once, its messages and responses counted with them: `code` says "
            "`rate_limit_exceeded`, and there is no `Retry-After`, since nobody knows when "
            "an answer ends: one more can be asked once one is answered. Or the usage limit "
            "of the key's account is reached: `code` says `insufficient_quota`, "
            "`x-should-retry` says `false`, and `Retry-After` how long until it starts over, "
            "unless the request alone needs more than the plan allows. "
            + USAGE_SAID_AT_ITS_LIMIT
            + " Or no model that "
            "could answer can take the request right now, the installation having reached "
            "the limits of its models' providers: `code` says `rate_limit_exceeded`, and "
            "`Retry-After` how long to wait; when that is longer than two minutes, "
            "`x-should-retry` says `false` too, so that an SDK doesn't try it again by "
            "itself before then."
        },
        502: {
            "description": "The model's answer broke off, or its server failed, or the "
            "model called a tool though none was offered to it. Or the model didn't call a "
            "tool as `tool_choice` requires: `param` says `tool_choice`, and nothing of that "
            "answer was given, so a stream never began. What the model wrote for such an "
            "answer is counted all the same, as it is for one its server refused for what "
            "the model did with the request's tools, and for one in which it called a tool "
            "though none was offered to it, and the message then says so. For a call not "
            "made, and for an answer that was counted, `x-should-retry` says `false`, so "
            "that an SDK doesn't try it again by itself: each try would be counted again."
        },
        503: {
            "description": "The model can't answer right now, nor can any model asked in "
            "its place. Or the key's pace, its chat completions under way or the account's "
            "usage can't be counted right now, or this server is stopping, and the answer "
            "wasn't finished. Or the server is taking in too much at once."
        },
        504: {"description": "The model took too long, and wrote no answer."},
    },
)
async def create_chat_completion(
    body: ChatCompletionRequest,
    key: CurrentKey,
    request: Request,
    response: Response,
    db: Database,
    catalog: Models,
    limits: Limits,
    usage: Usage,
    runner: Runner,
    resources: AppResources,
    clock: Clock,
    now: Now,
    request_id: RequestId,
) -> ChatCompletion | Response:
    """An answer to the request's messages, in the form OpenAI's API gives a chat
    completion: whole, or with `stream: true` as it is written, as OpenAI's API streams
    one.

    The model may call the tools the request offers: the answer holds the calls, and the
    program runs each tool itself, and sends its result back in its next request, after
    the answer that called it. Nothing here runs a tool. With a call required by
    `tool_choice`, nothing of the answer is given before the call, streamed or not, and
    an answer without it isn't given at all, and is counted all the same for what the
    model wrote, as an answer its model's server refused for its use of tools is, and one
    in which the model called a tool though none was offered to it.

    When the model can't answer before its first word, a model asked in its place does,
    as `GET /api/models` lists them (`then`): the answer's `model` names the model that
    wrote it. The request costs what a request to the model named costs, whoever
    answers, and its credits are counted for the key's account, as the usage limits of
    its plan allow: the answer says how much is left of each, in the `x-usage-*` headers,
    and what the request cost, `x-usage-cost`, as a message's does, and so do its
    refusals and failures once its credits are held; `GET /api/usage` says it to the
    account's browser. Its messages and its answer are kept nowhere.

    One key may ask for N chat completions a minute and no more, when the plan of its
    account says N: N at once, and then one more every 60/N seconds. A request past them
    is refused, with `Retry-After`, and asks nothing of a model. And one key may have M
    chat completions under way at once and no more, when the plan says M: one more is
    refused, without `Retry-After`, since nobody knows when an answer ends, and asks
    nothing of a model. A request's place is given back once it is answered, before its
    answer, or its stream's last chunk, is sent. A key's messages, `POST /v1/messages`,
    and its responses, `POST /v1/responses`, are counted with its chat completions, for
    both. Where the plan sets a pace, the
    answer says what the request left of it, in OpenAI's `x-ratelimit-*-requests`
    headers, and so does a refusal or a failure once the pace is counted; its own refusal
    says the wait in milliseconds too, `retry-after-ms`.

    A stream begins with the model's first piece: until then, a refusal or a model that
    failed is answered with its status, as for a whole answer. With
    `stream_options.include_usage`, one more chunk after the last says the tokens
    counted.

    A program that closes the connection before the answer is whole stops the model:
    what it was sent to read, and what it had written, are counted all the same."""
    if (refused := openai_format.refused(body)) is not None:
        raise Problem(400, refused.message, param=refused.param)
    # The tools the models are shown: none when `tool_choice` says "none".
    tools = openai_format.tools_of(body)
    asked = await _ask(
        _Wanted(
            model=body.model,
            messages=openai_format.messages_of(body),
            tools=tools,
            thinking=openai_format.thinks(body),
            most_written=openai_format.most_written(body),
            temperature=body.temperature,
            top_p=body.top_p,
            seed=body.seed,
            stop=openai_format.stops(body),
            # Of any tool, or of the one named: passed on, and the answer held to it
            # either way.
            must_call=openai_format.must_call(body) if tools else None,
            one_call=openai_format.one_call(body),
            streams=openai_format.streams(body),
        ),
        AS_A_CHAT_COMPLETION,
        key=key,
        receive=request.receive,
        db=db,
        catalog=catalog,
        limits=limits,
        usage=usage,
        runner=runner,
        resources=resources,
        clock=clock,
        now=now,
        request_id=request_id,
    )
    # As its stream, from its first piece on, or as the 499 of a program that hung up;
    # otherwise whole, here, with the headers `response` is given.
    relayed = asked.answered_as(_as_chunks(asked.request_id, now, body), runner, response)
    if isinstance(relayed, Response):
        return relayed
    ending = relayed.ending
    return openai_format.completion(
        asked.request_id,
        created=now,
        model=ending.answered_by or body.model,
        parts=ending.parts,
        finish_reason=ending.finish_reason,
        counted=_counted(relayed.counted),
        calls=relayed.calls,
    )


@router.post(
    "/v1/messages",
    response_model=AnthropicMessageResponse,
    responses={
        200: {
            "description": "The answer: whole, as a message; or, asked with `stream: true`, "
            "as it is written, in server-sent events, as Anthropic's API streams a message, "
            "each an `event:` line that names its type and a `data:` line: "
            "`message_start`, then for each block a `content_block_start`, a "
            "`content_block_delta` for each piece, or for a call of a tool one with all of "
            "its input, and a `content_block_stop`, then `message_delta` and "
            "`message_stop` once the message is whole and counted. A stream begins with "
            "the model's first piece, or call. What goes wrong after that is its last "
            "event, an `error`, with nothing after it. Where the plan of the key's account "
            "sets a pace, three headers say what this request left of it, as Anthropic's "
            "API says a pace of requests: `anthropic-ratelimit-requests-limit`, how many a "
            "minute; `anthropic-ratelimit-requests-remaining`, how many more may be asked "
            "right away; and `anthropic-ratelimit-requests-reset`, the moment that many may "
            "again, in RFC 3339, such as `2026-12-06T15:04:05Z`. Every refusal and failure "
            "after the pace is counted says them too. " + USAGE_SAID,
            "content": {
                openai_format.STREAM_MEDIA_TYPE: {"schema": {"$ref": anthropic_format.EVENT_SCHEMA}}
            },
        },
        400: {
            "description": "The body isn't of the expected form, or holds what isn't taken "
            "here: a `thread`, since no conversation is kept between requests; a tool of "
            "another type than `custom`, such as one of Anthropic's own, "
            "two tools of one name, or a `tool_choice` of another type, or that requires a "
            "call no tool of the request can be; an answer in JSON's form "
            "(`output_config.format`); a block that isn't text in `system` or in a tool's "
            "result; a block a message of its role doesn't hold, such as an image, a "
            "document, a call of a tool in a `user` message or a tool's result in an "
            "earlier answer; a tool's result after text, or of no call an earlier answer "
            "made; a role other than `user`, `assistant` and `system`; or messages that are "
            "blank instructions alone. The error's `message` says where, as the request "
            "wrote it. Or `thinking` asks a model that "
            "can't reason to, or tools are offered to a model that can't call them, or the "
            "model's server refused the request, or the messages are too long for the model."
        },
        **NO_KEY,
        404: {"description": "No model is called that."},
        429: {
            "description": "This key asks faster than the plan of its account allows, in "
            "messages a minute, its chat completions and responses counted with them: "
            "`Retry-After` says how long to wait, in seconds and a minute at most, "
            "`retry-after-ms` the same in milliseconds, and "
            "`anthropic-ratelimit-requests-remaining` 0. Or this key has as many messages, "
            "chat completions and responses under way as the plan of its account allows at "
            "once: there is no "
            "`Retry-After`, since nobody knows when an answer ends, and one more can be "
            "asked once one is answered. Or the usage limit of the key's account is "
            "reached: `x-should-retry` says `false`, and `Retry-After` how long until it "
            "starts over, unless the request alone needs more than the plan allows. "
            + USAGE_SAID_AT_ITS_LIMIT
            + " Or no model that could answer can take the request right now, the installation "
            "having reached the limits of its models' providers: `Retry-After` says how "
            "long to wait; when that is longer than two minutes, `x-should-retry` says "
            "`false` too, so that an SDK doesn't wait it out by itself."
        },
        502: {
            "description": "The model's answer broke off, or its server failed, or the "
            "model called a tool though none was offered to it. Or the model didn't call a "
            "tool as `tool_choice` requires, which the error's `message` says: nothing of "
            "that answer was given, so a stream never began. What the model wrote for such "
            "an answer is counted all the same, as it is for one its server refused for "
            "what the model did with the request's tools, and for one in which it called a "
            "tool though none was offered to it, and the message then says so. For a call "
            "not made, and for an answer that was counted, `x-should-retry` says `false`, "
            "so that an SDK doesn't try it again by itself: each try would be counted again."
        },
        503: {
            "description": "The model can't answer right now, nor can any model asked in "
            "its place. Or the key's pace, what it has under way or the account's usage "
            "can't be counted right now, or this server is stopping, and the answer wasn't "
            "finished. Or the server is taking in too much at once."
        },
        504: {"description": "The model took too long, and wrote no answer."},
    },
)
async def create_message(
    body: AnthropicCreateMessageRequest,
    key: CurrentKey,
    request: Request,
    response: Response,
    db: Database,
    catalog: Models,
    limits: Limits,
    usage: Usage,
    runner: Runner,
    resources: AppResources,
    clock: Clock,
    now: Now,
    request_id: RequestId,
) -> AnthropicMessageResponse | Response:
    """An answer to the request's messages, in the form Anthropic's Messages API gives a
    message: a block for each part of what the model wrote, in its order, what it
    thought and its words, and one for each call of a tool it made; whole, or with
    `stream: true` as it is written, as Anthropic's API streams one. It is asked as a
    chat completion is, with the same limits, refusals and failures, which say
    themselves in Anthropic's form.

    The model may call the tools the request offers: the answer holds the calls, as
    blocks of type `tool_use`, and says `tool_use` as why it stopped; the program runs
    each tool itself, and sends its result back in its next request, after the answer
    that called it, as a block of type `tool_result`. Nothing here runs a tool. With a
    call required by `tool_choice`, nothing of the answer is given before the call,
    streamed or not, and an answer without it isn't given at all, and is counted all the
    same for what the model wrote, as an answer its model's server refused for its use
    of tools is, and one in which the model called a tool though none was offered to
    it. No conversation is kept between requests: each holds every message, and one
    with a `thread` is refused, as an SDK's tool runner sends unless it is created with
    its `thread` as false.

    When the model can't answer before its first word, a model asked in its place does,
    as `GET /api/models` lists them (`then`): the answer's `model` names the model that
    wrote it. The request costs what a request to the model named costs, whoever
    answers, and its credits are counted for the key's account, as the usage limits of
    its plan allow: the answer says how much is left of each, in the `x-usage-*`
    headers, and what the request cost, `x-usage-cost`, by the names a chat completion's
    says them in, and so do its refusals and failures once its credits are held;
    `GET /api/usage` says it to the account's browser. Its messages and its answer are
    kept nowhere.

    A key's messages, its chat completions and its responses are counted together. One
    key may ask for
    N of them a minute and no more, when the plan of its account says N: N at once, and
    then one more every 60/N seconds. A request past them is refused, with
    `Retry-After`, and asks nothing of a model. And one key may have M of them under way
    at once and no more, when the plan says M: one more is refused, without
    `Retry-After`, since nobody knows when an answer ends, and asks nothing of a model. A
    request's place is given back once it is answered, before its answer, or its
    stream's `message_delta`, is sent. Where the plan sets a pace, the answer says what
    the request left of it, in Anthropic's `anthropic-ratelimit-requests-*` headers, and
    so does a refusal or a failure once the pace is counted; its own refusal says the
    wait in milliseconds too, `retry-after-ms`.

    `max_tokens` may be left out, which leaves the answer as long as the model and the
    usage limits allow. `thinking` asks the model to reason, or not, and nothing else of
    it is passed on.

    A stream begins with the model's first piece, or call: until then, a refusal or a
    model that failed is answered with its status, as for a whole answer. Its first
    event, `message_start`, says what the model that writes the answer reads by Actio's
    guess, the number `POST /v1/messages/count_tokens` answers, since nothing is counted
    yet; `message_delta` says what was counted, once the answer is whole. A call of a
    tool is a block of its own, its input whole in one `input_json_delta`.

    A program that closes the connection before the answer is whole stops the model:
    what it was sent to read, and what it had written, are counted all the same."""
    if (refused := anthropic_format.refused(body)) is not None:
        raise Problem(400, refused)
    # The tools the models are shown: none when `tool_choice` is of type "none".
    tools = anthropic_format.tools_of(body)
    asked = await _ask(
        _Wanted(
            model=body.model,
            messages=anthropic_format.messages_of(body),
            tools=tools,
            thinking=anthropic_format.thinks(body),
            most_written=body.max_tokens,
            temperature=body.temperature,
            top_p=body.top_p,
            stop=anthropic_format.stops(body),
            # Of any tool, or of the one named: passed on, and the answer held to it
            # either way, as a chat completion's.
            must_call=anthropic_format.must_call(body) if tools else None,
            one_call=anthropic_format.one_call(body),
            streams=anthropic_format.streams(body),
        ),
        AS_A_MESSAGE,
        key=key,
        receive=request.receive,
        db=db,
        catalog=catalog,
        limits=limits,
        usage=usage,
        runner=runner,
        resources=resources,
        clock=clock,
        now=now,
        request_id=request_id,
    )
    # As its stream, from its first piece on, or as the 499 of a program that hung up, as
    # for a chat completion; otherwise whole, here, with the headers `response` is given.
    relayed = asked.answered_as(_as_events(asked, catalog), runner, response)
    if isinstance(relayed, Response):
        return relayed
    ending = relayed.ending
    return anthropic_format.message(
        asked.request_id,
        model=ending.answered_by or body.model,
        parts=ending.parts,
        finish_reason=ending.finish_reason,
        counted=_counted_as_anthropics(relayed.counted),
        calls=relayed.calls,
    )


@router.post(
    "/v1/responses",
    response_model=OpenAIResponse,
    responses={
        200: {
            "description": "The answer: whole, as a response; or, asked with `stream: true`, "
            "as it is written, in server-sent events, as OpenAI's Responses API streams a "
            "response, each an `event:` line that names its type and a `data:` line whose "
            "`sequence_number` counts the events from 0: `response.created` and "
            "`response.in_progress`, then for each item of the answer "
            "`response.output_item.added`, a delta for each piece, or for a call of a "
            "function one with all of its arguments, and `response.output_item.done`, then "
            "`response.completed`, or `response.incomplete` for an answer that was cut, "
            "once the response is whole and counted. A stream begins with the model's "
            "first piece, or call. What goes wrong after that is its last event, "
            "`response.failed`, with nothing after it. Where the plan of the key's account "
            "sets a pace, three headers say what this request left of it, as OpenAI's API "
            "says a pace of requests: `x-ratelimit-limit-requests`, how many a minute; "
            "`x-ratelimit-remaining-requests`, how many more may be asked right away; and "
            "`x-ratelimit-reset-requests`, how long from this request until that many may "
            "again, such as `1s` or `1m0s`. Every refusal and failure after the pace is "
            "counted says them too. " + USAGE_SAID,
            "content": {
                openai_format.STREAM_MEDIA_TYPE: {"schema": {"$ref": responses_format.EVENT_SCHEMA}}
            },
        },
        400: {
            "description": "The body isn't of the expected form, or holds what isn't taken "
            "here: `previous_response_id`, `conversation` or `prompt`, since nothing is "
            "kept between requests, or `background` as `true`; a tool that isn't a "
            "function, such as one of OpenAI's own, two tools of one name, or a "
            "`tool_choice` of another form, or that requires a call no tool of the request "
            "can be; an answer in JSON's form (`text.format`); an item of `input` of "
            "another type, a role other than `user`, `assistant`, `system` and "
            "`developer`, a part that isn't text, or a function's result of no call before "
            "it; or an `input` of thoughts alone. `param` names where, as the request "
            "wrote it. Or reasoning is asked of a model that can't reason, or tools are "
            "offered to a model that can't call them, or the model's server refused the "
            "request, or the conversation is too long for the model, which `code` says as "
            "`context_length_exceeded`."
        },
        **NO_KEY,
        **NOT_OFFERED,
        429: {
            "description": "This key asks faster than the plan of its account allows, in "
            "responses a minute, its chat completions and messages counted with them: "
            "`code` says `rate_limit_exceeded`, `Retry-After` how long to wait, in seconds "
            "and a minute at most, `retry-after-ms` the same in milliseconds, and "
            "`x-ratelimit-remaining-requests` 0. Or this key has as many responses, chat "
            "completions and messages under way as the plan of its account allows at once: "
            "`code` says `rate_limit_exceeded`, and there is no `Retry-After`, since "
            "nobody knows when an answer ends: one more can be asked once one is answered. "
            "Or the usage limit of the key's account is reached: `code` says "
            "`insufficient_quota`, `x-should-retry` says `false`, and `Retry-After` how "
            "long until it starts over, unless the request alone needs more than the plan "
            "allows. "
            + USAGE_SAID_AT_ITS_LIMIT
            + " Or no model that could answer can take the request right now, the "
            "installation having reached the limits of its models' providers: `code` says "
            "`rate_limit_exceeded`, and `Retry-After` how long to wait; when that is longer "
            "than two minutes, `x-should-retry` says `false` too, so that an SDK doesn't "
            "try it again by itself before then."
        },
        502: {
            "description": "The model's answer broke off, or its server failed, or the "
            "model called a function though none was offered to it. Or the model didn't "
            "call a function as `tool_choice` requires: `param` says `tool_choice`, and "
            "nothing of that answer was given, so a stream never began. What the model "
            "wrote for such an answer is counted all the same, as it is for one its server "
            "refused for what the model did with the request's tools, and for one in which "
            "it called a function though none was offered to it, and the message then says "
            "so. For a call not made, and for an answer that was counted, `x-should-retry` "
            "says `false`, so that an SDK doesn't try it again by itself: each try would be "
            "counted again."
        },
        503: {
            "description": "The model can't answer right now, nor can any model asked in "
            "its place. Or the key's pace, what it has under way or the account's usage "
            "can't be counted right now, or this server is stopping, and the answer wasn't "
            "finished. Or the server is taking in too much at once."
        },
        504: {"description": "The model took too long, and wrote no answer."},
    },
)
async def create_response(
    body: OpenAIResponseCreateRequest,
    key: CurrentKey,
    request: Request,
    response: Response,
    db: Database,
    catalog: Models,
    limits: Limits,
    usage: Usage,
    runner: Runner,
    resources: AppResources,
    clock: Clock,
    now: Now,
    request_id: RequestId,
) -> OpenAIResponse | Response:
    """An answer to the request's `input`, in the form OpenAI's Responses API gives a
    response: an item for each part of what the model wrote, in its order, what it
    thought and its words, and one for each call of a function it made; whole, or with
    `stream: true` as it is written, as OpenAI's Responses API streams one. It is asked as
    a chat completion is, with the same limits, refusals and failures, in OpenAI's form.

    Nothing is kept between requests: each holds the whole conversation in its `input`,
    an earlier answer's items among it as the answer gave them, and a request that counts
    on something kept, `previous_response_id`, `conversation` or `prompt`, is refused.
    `store` and every member this route doesn't take are passed over, whatever they say.

    The model may call the functions the request offers: the answer holds the calls, as
    items of type `function_call`, and the program runs each function itself, and sends
    its result back in its next request, after the answer's items, as an item of type
    `function_call_output`. Nothing here runs a tool: a tool that isn't a function is
    refused. With a call required by `tool_choice`, nothing of the answer is given before
    the call, streamed or not, and an answer without it isn't given at all, and is counted
    all the same for what the model wrote, as an answer its model's server refused for
    its use of tools is, and one in which the model called a function though none was
    offered to it.

    When the model can't answer before its first word, a model asked in its place does,
    as `GET /api/models` lists them (`then`): the answer's `model` names the model that
    wrote it. The request costs what a request to the model named costs, whoever
    answers, and its credits are counted for the key's account, as the usage limits of
    its plan allow: the answer says how much is left of each, in the `x-usage-*` headers,
    and what the request cost, `x-usage-cost`, as a chat completion's does, and so do its
    refusals and failures once its credits are held; `GET /api/usage` says it to the
    account's browser. Its `input` and its answer are kept nowhere.

    A key's responses, its chat completions and its messages are counted together. One
    key may ask for N of them a minute and no more, when the plan of its account says N:
    N at once, and then one more every 60/N seconds. A request past them is refused, with
    `Retry-After`, and asks nothing of a model. And one key may have M of them under way
    at once and no more, when the plan says M: one more is refused, without
    `Retry-After`, since nobody knows when an answer ends, and asks nothing of a model. A
    request's place is given back once it is answered, before its answer, or its
    stream's last event, is sent. Where the plan sets a pace, the answer says what the
    request left of it, in OpenAI's `x-ratelimit-*-requests` headers, and so does a
    refusal or a failure once the pace is counted; its own refusal says the wait in
    milliseconds too, `retry-after-ms`.

    An answer cut at its longest, or by its provider's filter, is `incomplete`, and its
    `incomplete_details` says why. A stream begins with the model's first piece, or call:
    until then, a refusal or a model that failed is answered with its status, as for a
    whole answer. Its last event, `response.completed` or `response.incomplete`, has the
    response whole, with the tokens counted.

    A program that closes the connection before the answer is whole stops the model:
    what it was sent to read, and what it had written, are counted all the same."""
    if (refused := responses_format.refused(body)) is not None:
        raise Problem(400, refused.message, param=refused.param)
    # The tools the models are shown: none when `tool_choice` says "none".
    tools = responses_format.tools_of(body)
    asked = await _ask(
        _Wanted(
            model=body.model,
            messages=responses_format.messages_of(body),
            tools=tools,
            thinking=responses_format.thinks(body),
            most_written=responses_format.most_written(body),
            temperature=body.temperature,
            top_p=body.top_p,
            # Of any function, or of the one named: passed on, and the answer held to it
            # either way, as a chat completion's.
            must_call=responses_format.must_call(body) if tools else None,
            one_call=responses_format.one_call(body),
            streams=responses_format.streams(body),
        ),
        AS_A_RESPONSE,
        key=key,
        receive=request.receive,
        db=db,
        catalog=catalog,
        limits=limits,
        usage=usage,
        runner=runner,
        resources=resources,
        clock=clock,
        now=now,
        request_id=request_id,
    )
    # As its stream, from its first piece on, or as the 499 of a program that hung up, as
    # for a chat completion; otherwise whole, here, with the headers `response` is given.
    relayed = asked.answered_as(_as_response_events(asked.request_id, now, body), runner, response)
    if isinstance(relayed, Response):
        return relayed
    ending = relayed.ending
    return responses_format.response(
        asked.request_id,
        created=now,
        model=ending.answered_by or body.model,
        parts=ending.parts,
        finish_reason=ending.finish_reason,
        counted=_counted_as_a_response(relayed.counted),
        calls=relayed.calls,
        request=body,
    )


class _Pieces:
    """The pieces of a streamed answer, and its calls of tools, on their way from the
    relay to the response that sends them: they wait in the process, in the order they
    came, without a bound but the answer's longest. The relay hands each on as it comes
    and never waits (`hand_on`): a program that reads slowly, or stops reading without
    hanging up, holds no model, no place at a gate and no record."""

    def __init__(self) -> None:
        self._waiting: asyncio.Queue[Handed | None] = asyncio.Queue()
        self.begun: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        """Done once the first piece, or call, is handed on."""

    def hand_on(self, piece: Handed) -> None:
        """One more piece, or call, as the relay hands it on."""
        self._waiting.put_nowait(piece)
        if not self.begun.done():
            self.begun.set_result(None)

    def end(self) -> None:
        """No piece comes after this one: the request is over, and its outcome is in."""
        self._waiting.put_nowait(None)

    async def next(self) -> Handed | None:
        """The next piece, or call, once it has come, or `None` once the request is
        over."""
        return await self._waiting.get()


class _Writing(Protocol):
    """The events of one streamed answer, in a form of the gateway's, once the model that
    writes it is known: what the order a stream is sent in (`_streamed`) asks of the
    form's own writer. A chat completion's is `openai_format.Stream`, a message's
    `anthropic_format.MessageStream`, a response's `responses_format.ResponseStream`."""

    def begun(self) -> bytes:
        """The stream's first event."""
        ...

    def handed(self, handed: Handed) -> Iterable[bytes]:
        """The events of one piece, or call, as it was handed on."""
        ...

    def ended(
        self, finish_reason: str | None, *, read: int, from_cache: int, written: int
    ) -> Iterable[bytes]:
        """The stream's last events, once its request is recorded as completed: why the
        model stopped, from the words its ending is recorded with, and the tokens its row
        of the ledger counts (`_tokens`)."""
        ...


@dataclass(frozen=True, slots=True)
class _Form:
    """How one request's answer is streamed in a form of the gateway's: what the order a
    stream is sent in (`_streamed`) needs of the form, whose module writes its events
    (`_as_chunks`, `_as_events`, `_as_response_events`)."""

    writing: Callable[[str], _Writing]
    """The events of the answer, once the model that writes it is known, by its name."""
    failed: Callable[[Problem], bytes]
    """The stream's last event, for what went wrong once it had begun: the error the
    whole answer would have been given, in the form's words for it."""


@dataclass(frozen=True, slots=True)
class _Asked:
    """A request the shared order asked, once the first of three came: its outcome, its
    first piece handed on, or its program's hang-up (`_ask`). Each route answers it in
    its own form, as a stream or whole (`answered_as`)."""

    request_id: uuid.UUID
    outcome: asyncio.Future[Relayed]
    pieces: _Pieces | None
    """For a request that is streamed: its pieces, on their way to the response."""
    gone: bool
    """Whether its program hung up, and its model was stopped."""
    model: str
    """The name of the model asked, as the request wrote it."""
    tokens: int
    """Actio's guess at the prompt, as every model reads it (`prompt_tokens`)."""
    signatures: int
    """Actio's guess at the thoughts' signatures its earlier calls carry, which a model
    that is sent them reads too (`signature_tokens`)."""
    said: _Said
    """The words of the form it was asked in, which its failures are said in."""
    paced: Mapping[str, str]
    """What its take left of its key's pace, in the headers of its form: none where the
    plan states no pace."""
    used: Mapping[str, str]
    """Its account's windows as they stood once its outcome, or its first piece, was in,
    and what it cost where it had ended with its record by then, in the gateway's own
    headers (`usage_headers`): none for a program that hung up, and no window when the
    counters couldn't be read."""

    def reads(self, model: OfferedModel) -> int:
        """How many tokens the request is to `model`, by the two guesses it was asked by
        (`OfferedModel.reads`)."""
        return model.reads(self.tokens, self.signatures)

    def answered_as(self, form: _Form, runner: TurnRunner, whole: Response) -> Relayed | Response:
        """How the request is answered, by the one order every form shares: as a stream
        in `form` once its first piece, or call, was handed on and its program is still
        there; the empty 499 when its program hung up; as a stream all the same when it
        was streamed and completed without a piece; and otherwise the request, completed,
        for its route to answer whole in its own form, with the headers `whole`, the
        route's own response, is given here. Raised as a problem, as `answered` raises
        it. A stream, a whole answer and a problem each say what the request's take left
        of its key's pace (`paced`), and its account's usage (`used`); the 499, which
        nobody reads, doesn't."""
        if (pieces := self.streaming()) is not None:
            # From its first piece on, the answer is a stream, and whatever goes wrong is
            # its last event: the walk moves on to a model in another's place only before
            # then.
            return _stream(pieces, self, form, runner)
        with _saying({**self.paced, **self.used}):
            relayed = self.answered()
        if relayed is None:
            # Nobody reads this: the program has hung up, and the server sends nothing,
            # nor writes its access line, to a connection that is gone. Its model was
            # stopped, and what it had written is counted.
            return Response(status_code=GONE)
        if self.pieces is not None:
            # An answer that completed without a piece is a stream all the same.
            return _stream(self.pieces, self, form, runner)
        whole.headers.update(self.paced)
        whole.headers.update(self.used)
        return relayed

    def streaming(self) -> _Pieces | None:
        """The request's pieces, when its answer is a stream from here on: its first
        piece, or call, has been handed on, and its program is still there to read it."""
        if self.pieces is not None and self.pieces.begun.done() and not self.gone:
            return self.pieces
        return None

    def answered(self) -> Relayed | None:
        """The request, once it ended, when it completed: `None` when its program hung
        up, whose answer nobody reads. Raised as a problem: a model that failed, a
        shutdown, a row that couldn't be written, a cancellation from outside; and a
        mistake of Actio's own as it came, also when the program hung up."""
        relayed = _relayed(self.outcome)
        if self.gone:
            return None
        return _answered(relayed, self.said)


async def _ask(
    wanted: _Wanted,
    said: _Said,
    *,
    key: KeyUse,
    receive: Receive,
    db: AsyncSession,
    catalog: Catalog,
    limits: RateLimits,
    usage: UsageLimits,
    runner: TurnRunner,
    resources: Resources,
    clock: Callable[[], datetime],
    now: datetime,
    request_id: uuid.UUID,
) -> _Asked:
    """Ask the models for what a request of the gateway's `wanted`, as a turn is asked,
    in `starting.begin`'s order, whichever form it was asked in, and wait for the first of
    these: its outcome, its first piece handed on, for a request that is streamed, or its
    program's hang-up, heard through `receive`, which stops its model. A refusal on the
    way is raised as a `Problem`, in words of the form's where they name it (`said`), and
    leaves nothing behind but the token of the key's pace, which every request takes once
    its model is found: a place taken is back before the refusal leaves. From the take
    on, a refusal says what the take left of the key's pace, in the headers of the form
    (`_Said.paced`), as the request's answer will (`_Asked.paced`). From the hold on the
    account's credits on, the usage limit's refusal says the account's windows as they
    stand, and the request's answer says them as they stand once the first of the three
    came, with what it cost where it had ended (`_Asked.used`), read once here: never for
    a program that hung up.

    The model by its name as it is, never the default model's; the key's own pace; the
    request's place among what its key has under way, by `request_id`, the id the request
    was named by as it came in; the line that says which key asked; the model's chain by
    what is known of it, and none ready; reasoning, and tools, asked of models that
    can't; Actio's guess at the prompt; the look at the
    budgets, a provider's own wait, the breakers and the one rule, and the refusal for
    now; the credits held; the request's session committed; the models' requests; and the
    request handed to the runner, which runs it in `_asked`."""
    # By its name as it is, as `GET /v1/models/{model}`: never the default model's.
    if wanted.model not in {offered.name for offered in catalog}:
        raise Problem(404, NO_SUCH_MODEL, code="model_not_found")
    offered = catalog.get(wanted.model)
    # The key's own pace, where a turn's start asks the chat's: after what costs nothing
    # to refuse, and before anything that asks another service, or holds something. (Its
    # route has made the neutral messages of the body by then, one more pass over a text
    # that was read and checked already.) From here on the
    # request has taken its token, however it ends. One bucket for a key's chat
    # completions, its messages and its responses: a key has its plan's pace once,
    # whichever it asks.
    # What the take left of the bucket goes on every answer from here: a refusal below,
    # and the request's answer (`_Asked`).
    paced = await _take_a_token(limits, key, said)
    # Right after the pace, so that a request refused for its pace asks nothing of the
    # count, and before anything that costs more than the refusal. By the request's id,
    # made as it came in, before any route (`actio.api.request_ids`): the one its answer's
    # header says, whichever way it ends, and every line of the log below.
    with _saying(paced):
        under_way = await _take_a_place(resources.at_once, key, request_id, now, said.called)
    # Which key asked, once it is past its key's own limits, whose refusals say nothing:
    # so every later line of the request's has one before it that names its key, also
    # when it fails and leaves no row. Ids and the model's name alone, never the key's
    # name or prefix, which a person wrote or which is part of the key.
    logger.info(
        "request %s: asked with the API key %s, of account %s, for model %s",
        request_id,
        key.holder.key_id,
        key.holder.user_id,
        offered.name,
    )
    # From here until the runner has the work, whatever leaves the route gives the place
    # back before its response leaves: from then on the relay gives it back.
    try:
        # The model, and those that stand in for it, by what is known, as a turn's start:
        # a program waits for this too, and the walk moves on when an old `ready` was wrong.
        chain = await catalog.chain_as_known(offered.name, now=now)
        if not chain.ready:
            raise not_ready(offered.name, chain.status.state)
        # Whether reasoning can be asked for is the first ready one's to say, as for a turn.
        if wanted.thinking and not chain.ready[0][1].thinking:
            raise Problem(400, said.cant_reason, param=said.cant_reason_param)
        # One that can't call the tools, among others that can, is asked as any: its
        # server refuses, and the walk moves on.
        tools = wanted.tools
        if tools and not any(status.tools for _, status in chain.ready):
            raise Problem(400, said.cant_call, param=said.cant_call_param)
        messages = wanted.messages
        # Actio's guess at the prompt, made once, as every model reads it: the tools shown
        # to the model are read with the messages. And apart, the thoughts' signatures the
        # earlier calls are sent back with, which a model that is sent them alone reads.
        # By the two, each model's room is held against the request as it is sent it, its
        # budget looked at and taken by that, and the credits held by the largest of them.
        tokens = prompt_tokens(messages, tools)
        signatures = signature_tokens(messages)
        # As a turn's start does, in its order: the look, a provider's own wait, the
        # breakers, and the one rule.
        try:
            spent = await chain.look(resources.budgets, tokens, signatures=signatures, now=now)
            unread = None
        except BudgetsUnavailableError as error:
            spent, unread = {}, type(error.__cause__).__name__
        spent = chain.with_own_waits(spent, now)
        failing = chain.failing(now)
        asked = chain.asked_with(tokens, spent, failing, signatures=signatures)
        if asked.refused is not None:
            # Before the credits are touched: nothing of the request is left behind. A
            # look that couldn't be had is said first, as `_say_how_asked` says it.
            if unread is not None:
                _say_unread(request_id, unread)
            logger.warning(
                "request %s: no model has budget left for the request, which is refused for"
                " about %d s: %s",
                request_id,
                asked.refused.seconds,
                asked.waits(),
            )
            raise _no_budget(asked.refused)
        # The credits are held for the asked model, at its price, whoever answers, and for no
        # longer an answer than the request asks for; for a prompt as large as any model
        # asked reads it, so that the hold doesn't come out short whoever answers.
        reserved = await _reserve(
            usage,
            db,
            key.holder,
            request_id,
            offered,
            max(model.reads(tokens, signatures) for model, _ in asked.models),
            wanted.most_written,
            now,
        )
        # Nothing was written, and the connection goes back: none is held while the model
        # writes.
        try:
            await db.commit()
        except Exception:
            await usage.release(reserved, now=now)  # the request never started
            raise
        _say_how_asked(request_id, chain.passed_over, asked, tokens, signatures, unread)
        asking = [
            Asking(
                model,
                ChatRequest(
                    model=model.model,
                    messages=messages,
                    tools=tools,
                    must_call=wanted.must_call,
                    # No more than was held for the asked model, whoever answers.
                    max_output_tokens=min(model.max_output_tokens, reserved.max_output_tokens),
                    context_window=model.context_window,
                    # Each by its own status: one that can't reason must not be told anything.
                    thinking=wanted.thinking if status.thinking else None,
                    temperature=wanted.temperature,
                    top_p=wanted.top_p,
                    seed=wanted.seed,
                    stop=wanted.stop,
                ),
            )
            for model, status in asked.models
        ]
        outcome: asyncio.Future[Relayed] = asyncio.get_running_loop().create_future()
        pieces = _Pieces() if wanted.streams else None
        runner.start(
            request_id,
            _asked(
                outcome,
                asking,
                model=offered.name,
                account=key.holder.user_id,
                request_id=request_id,
                open_session=resources.database,
                clock=clock,
                usage=usage,
                reserved=reserved,
                budgets=resources.budgets,
                tokens=tokens,
                signatures=signatures,
                pieces=pieces,
                one_call=wanted.one_call,
                under_way=under_way,
            ),
            kind="request",
        )
    except BaseException as error:
        # Refused, or anything else, before the runner had the work. A refusal says what
        # the take left of the key's pace, beside its own headers.
        if isinstance(error, Problem):
            _said_beside(error, paced)
        if under_way is not None:
            await relay.give_back(under_way, request_id)
        raise
    gone = await _answered_or_gone(
        outcome, receive, runner, request_id, begun=None if pieces is None else pieces.begun
    )
    # The account's windows as they stand now that the outcome, or the first piece, is in,
    # and what the request cost where it has ended: said on every way out from here,
    # beside the pace's. Nobody reads the 499 of a program that hung up: nothing is read
    # for it. No database connection is held now: the session was committed above.
    used = {} if gone else await _usage_now(usage, key.holder, outcome, pieces, clock())
    return _Asked(
        request_id,
        outcome,
        pieces,
        gone,
        model=offered.name,
        tokens=tokens,
        signatures=signatures,
        said=said,
        paced=paced,
        used=used,
    )


async def _take_a_token(limits: RateLimits, key: KeyUse, said: _Said) -> Mapping[str, str]:
    """Take the request's token of its key's pace (`RateLimits.chat_completion`), and say
    what the take left of the key's bucket, in the headers of the request's form
    (`_Said.paced`): none where the plan states no pace, which asks nothing of Valkey. A
    request refused for its pace is told the same of the bucket as it stands, none of it
    left, beside its `Retry-After` and `retry-after-ms`; the 503 of a limiter that
    couldn't count knows nothing of the bucket, and says none of it."""
    try:
        left = await limits.chat_completion(key, called=said.called)
    except TooFast as refused:
        _said_beside(refused, said.paced(refused.left))
        raise
    return {} if left is None else said.paced(left)


@contextmanager
def _saying(said: Mapping[str, str]) -> Iterator[None]:
    """Give every problem raised inside the headers `said`, beside its own: what the
    request's take left of its key's pace, which every refusal and failure after the take
    says, and, once its outcome is in, its account's usage."""
    try:
        yield
    except Problem as problem:
        _said_beside(problem, said)
        raise


def _said_beside(problem: Problem, said: Mapping[str, str]) -> None:
    """Give `problem` the headers `said` beside its own, which stay as they were: put in
    a new dict, never into its own, which may outlive its request."""
    if said:
        problem.headers = {**(problem.headers or {}), **said}


def _account(holder: KeyHolder) -> Account:
    """The account a key's request is counted for, as the usage limits know it: never a
    guest's, since a key on a guest's row is nobody's (`keys.recognize`)."""
    return Account(holder.user_id, is_guest=False, own_plan=holder.own_plan)


async def _usage_now(
    usage: UsageLimits,
    holder: KeyHolder,
    outcome: asyncio.Future[Relayed],
    pieces: _Pieces | None,
    now: datetime,
) -> dict[str, str]:
    """What a request's answer says of its account's usage, once its outcome, or its
    first piece, is in (`usage_headers`): each window of the plan as it stands at `now`,
    by one read that writes nothing and never raises, none when it can't be made; and
    what the request was counted for, where it had ended with its record (`_cost`)."""
    return usage_headers(
        await usage.windows(_account(holder), now=now), cost=_cost(outcome, pieces)
    )


def _cost(outcome: asyncio.Future[Relayed], pieces: _Pieces | None) -> int | None:
    """What a request was counted for, as its answer says it: its record's credits, 0 for
    one that wrote nothing to the ledger, a model that failed and a shutdown that left a
    record among them. `None` for a stream that has begun, whose headers leave before its
    cost is known, and for an outcome that is no record: a row that couldn't be written,
    a cancellation, or a mistake of Actio's own."""
    if pieces is not None and pieces.begun.done():
        return None
    if not outcome.done() or outcome.cancelled() or outcome.exception() is not None:
        return None
    return outcome.result().credits or 0


def _tokens(counted: Used | None) -> tuple[int, int, int]:
    """The tokens of a request's row of the ledger: read, of those read from the cache,
    no more than was read, as the row has it, and written. Zeros when nothing was
    counted."""
    if counted is None:
        return 0, 0, 0
    read = counted.input_tokens
    return read, min(counted.cached_input_tokens, read), counted.output_tokens


def _counted(counted: Used | None) -> CompletionUsage:
    """The tokens of a request's row of the ledger, as a chat completion says them."""
    read, from_cache, written = _tokens(counted)
    return openai_format.usage(
        prompt_tokens=read, cached_tokens=from_cache, completion_tokens=written
    )


def _counted_as_anthropics(counted: Used | None) -> AnthropicUsage:
    """The tokens of a request's row of the ledger, as a message says them."""
    read, from_cache, written = _tokens(counted)
    return anthropic_format.usage(read=read, from_cache=from_cache, written=written)


def _counted_as_a_response(counted: Used | None) -> OpenAIResponseUsage:
    """The tokens of a request's row of the ledger, as a response says them."""
    read, from_cache, written = _tokens(counted)
    return responses_format.usage(read=read, from_cache=from_cache, written=written)


def _as_chunks(request_id: uuid.UUID, created: datetime, body: ChatCompletionRequest) -> _Form:
    """A chat completion's stream, in OpenAI's form: chunks, each with the request's own
    id, the moment it came and the model that writes it, and its usage when the request
    asked for it (`openai_format.Stream`)."""
    with_usage = openai_format.with_usage(body)
    return _Form(
        writing=lambda model: openai_format.Stream(request_id, created, model, with_usage),
        failed=lambda problem: openai_format.error_event(
            problem.status, problem.detail, code=problem.code, param=problem.param
        ),
    )


def _as_events(asked: _Asked, catalog: Catalog) -> _Form:
    """A message's stream, in Anthropic's form (`anthropic_format.MessageStream`): its
    first event says what the model that writes it reads of the request, by the guesses
    it was asked by, as `POST /v1/messages/count_tokens` says it."""
    return _Form(
        writing=lambda model: anthropic_format.MessageStream(
            asked.request_id, model, reads=asked.reads(catalog.get(model))
        ),
        failed=lambda problem: anthropic_format.error_event(problem.status, problem.detail),
    )


def _as_response_events(
    request_id: uuid.UUID, created: datetime, body: OpenAIResponseCreateRequest
) -> _Form:
    """A response's stream, in the events of OpenAI's Responses API
    (`responses_format.ResponseStream`): every event counts on from the one before it, so
    the form keeps the writer it made, and a failure is that writer's last event, with the
    items that had ended. A failure comes only once a writer was made (`_streamed`): were
    it to come before, it would be the first event of a writer for the model asked."""
    made: list[responses_format.ResponseStream] = []

    def writing(model: str) -> _Writing:
        stream = responses_format.ResponseStream(request_id, created, model, request=body)
        made.append(stream)
        return stream

    def failed(problem: Problem) -> bytes:
        stream = (
            made[-1]
            if made
            else responses_format.ResponseStream(request_id, created, body.model, request=body)
        )
        return stream.failed(problem.detail, code=problem.code)

    return _Form(writing=writing, failed=failed)


def describe_streams(document: dict[str, Any]) -> None:
    """Make an OpenAPI `document` say what the gateway streams, in place: a chunk of a
    chat completion, any event of a message, and any event of a response, with what each
    is made of. No route answers with one as its model, so the framework leaves them out,
    and the routes' 200 name them under the streams' media type
    (`openai_format.CHUNK_SCHEMA`, `anthropic_format.EVENT_SCHEMA`,
    `responses_format.EVENT_SCHEMA`). Given to `problems.install`, which runs it once the
    description is built."""
    schemas = document.setdefault("components", {}).setdefault("schemas", {})
    _, defined = TypeAdapter.json_schemas(
        [
            ("chunk", "serialization", TypeAdapter(openai_format.ChatCompletionChunk)),
            ("event", "serialization", TypeAdapter(anthropic_format.AnthropicStreamEvent)),
            (
                "response event",
                "serialization",
                TypeAdapter(responses_format.OpenAIResponseStreamEvent),
            ),
        ],
        ref_template="#/components/schemas/{model}",
    )
    for name, schema in defined["$defs"].items():
        # A part a route's own model has too, such as a usage, is the framework's
        # already, and stays as it wrote it.
        schemas.setdefault(name, schema)


def _stream(pieces: _Pieces, asked: _Asked, form: _Form, runner: TurnRunner) -> StreamingResponse:
    """The response that streams the request's answer in `form`, as its pieces come, and
    says at its start what the request's take left of its key's pace, and its account's
    usage."""
    return _Streaming(
        _streamed(pieces, asked.outcome, form, asked=asked.model, said=asked.said),
        runner=runner,
        request_id=asked.request_id,
        outcome=asked.outcome,
        paced=asked.paced,
        used=asked.used,
    )


class _Streaming(StreamingResponse):
    """A response that streams an answer as its model writes it, in any form. Once it
    is over, its model is stopped (`TurnRunner.stop`), which stops nothing once the
    request has ended, and a mistake of Actio's own is said in the log, once: however it
    came to be over, whether the stream was read to its end, its program hung up in the
    middle, or the program was gone before anything could be sent, so that the stream
    was never read at all.

    That is done here and never by the stream: once its program has hung up, every wait
    there is cut again."""

    def __init__(
        self,
        content: AsyncIterator[bytes],
        *,
        runner: TurnRunner,
        request_id: uuid.UUID,
        outcome: asyncio.Future[Relayed],
        paced: Mapping[str, str],
        used: Mapping[str, str],
    ) -> None:
        super().__init__(
            content,
            media_type=openai_format.STREAM_MEDIA_TYPE,
            # And what the request's take left of its key's pace, in its form's names, and
            # its account's usage, in the gateway's own.
            headers={**openai_format.STREAM_HEADERS, **paced, **used},
        )
        self._runner = runner
        self._request_id = request_id
        self._outcome = outcome

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            # Nobody else can read the answer: its model is stopped, and what it was sent to
            # read and had written is counted. The request is recorded once this returns.
            await self._runner.stop(self._request_id)
            _said_if_a_mistake(self._outcome, self._request_id)


def _said_if_a_mistake(outcome: asyncio.Future[Relayed], request_id: uuid.UUID) -> None:
    """Say in the log, with its trace, a mistake of Actio's own that ended a streamed
    request: its stream ended with an error event, which carries no trace. The route
    raised none, and the runner says nothing of it."""
    if not outcome.done() or outcome.cancelled():
        return
    error = outcome.exception()
    if error is not None and not isinstance(error, relay.NotRecordedError):
        logger.error(
            "request %s: something went wrong while its answer was streamed",
            request_id,
            exc_info=error,
        )


async def _streamed(
    pieces: _Pieces, outcome: asyncio.Future[Relayed], form: _Form, *, asked: str, said: _Said
) -> AsyncIterator[bytes]:
    """The request's answer as a stream, in `form`, by one order for every form: its
    first event with the first piece, or call, the events of each piece and each call as
    it comes, then, once the request is recorded, its last events; or, when it didn't
    complete, the error its answer would have been given whole, in the words of its form
    (`said`), and nothing after it. The model is the one that writes the answer, or else
    `asked`."""
    writing: _Writing | None = None
    while (handed := await pieces.next()) is not None:
        if writing is None:
            writing = form.writing(handed.model)
            yield writing.begun()
        for event in writing.handed(handed):
            yield event
    # Every piece is in, and the request is recorded: how it ended can be said now, and
    # never before.
    try:
        relayed = _answered(_relayed(outcome), said)
    except Problem as problem:
        yield form.failed(problem)
        return
    except Exception:  # noqa: BLE001 - said in the log once the response is over
        yield form.failed(Problem(500, answering.EXPLANATIONS["internal_error"]))
        return
    ending = relayed.ending
    if writing is None:
        writing = form.writing(ending.answered_by or asked)
        yield writing.begun()
    read, from_cache, written = _tokens(relayed.counted)
    for event in writing.ended(
        ending.finish_reason, read=read, from_cache=from_cache, written=written
    ):
        yield event


def _asked(
    outcome: asyncio.Future[Relayed],
    asking: Sequence[Asking],
    *,
    model: str,
    account: uuid.UUID,
    request_id: uuid.UUID,
    open_session: async_sessionmaker[AsyncSession],
    clock: Callable[[], datetime],
    usage: UsageLimits,
    reserved: Reserved,
    budgets: Budgets,
    tokens: int,
    signatures: int = 0,
    pieces: _Pieces | None = None,
    one_call: bool = False,
    under_way: UnderWay | None = None,
) -> Callable[[Halt], Coroutine[Any, Any, None]]:
    """The work the runner runs for the request: its models asked through `relay`, and
    how that ended handed to `outcome`, a mistake of Actio's own too, which the route
    raises, once, or says in a stream's last event. A cancellation from outside cancels
    `outcome`. `tokens` and `signatures` are the guesses at the prompt and at its
    earlier calls' signatures, which the relay gives each model as it is sent them. A
    streamed request's pieces, and calls, are handed to `pieces` as they come, and their
    end once the outcome is in. `one_call`: the answer holds one call of a tool at most.
    `under_way`, the request's place among what its key has under way, is the relay's to
    renew, and to give back before the outcome is handed on."""

    async def work(halt: Halt) -> None:
        try:
            relayed = await relay.relay(
                asking,
                model=model,
                account=account,
                request_id=request_id,
                open_session=open_session,
                clock=clock,
                usage=usage,
                reserved=reserved,
                budgets=budgets,
                tokens=tokens,
                signatures=signatures,
                halt=halt,
                emit=None if pieces is None else pieces.hand_on,
                one_call=one_call,
                under_way=under_way,
            )
        except Exception as error:  # noqa: BLE001 - handed to the route, which raises it
            # Raised by the route, and logged there with its trace: not by the runner too.
            outcome.set_exception(error)
        else:
            outcome.set_result(relayed)
        finally:
            if not outcome.done():
                outcome.cancel()
            if pieces is not None:
                # After the outcome: a stream says how its request ended once it is in.
                pieces.end()

    return work


async def _answered_or_gone(
    outcome: asyncio.Future[Relayed],
    receive: Receive,
    runner: TurnRunner,
    request_id: uuid.UUID,
    *,
    begun: asyncio.Future[None] | None = None,
) -> bool:
    """Wait for the first of these: the request's outcome, its first piece handed on
    (`begun`), for a request that is streamed, or its program's hang-up. After a hang-up,
    its model is stopped, and the request recorded, before this returns. Says whether the
    program hung up. Leaves no task behind, however it ends."""
    watching = asyncio.create_task(_hang_up(receive), name=f"hang-up-{request_id}")
    either: set[asyncio.Future[Any]] = {outcome, watching}
    if begun is not None:
        either.add(begun)
    try:
        await asyncio.wait(either, return_when=asyncio.FIRST_COMPLETED)
        if outcome.done() or (begun is not None and begun.done()):
            return False
        # Nobody else can read the answer: its model is stopped, and what it was sent to
        # read and had written is counted.
        await runner.stop(request_id)
        return True
    finally:
        watching.cancel()
        await asyncio.wait({watching})


async def _hang_up(receive: Receive) -> None:
    """Return once the program has hung up. The request's body has been read by then, so
    nothing else comes but that."""
    while (await receive())["type"] != "http.disconnect":
        pass


def _relayed(outcome: asyncio.Future[Relayed]) -> Relayed:
    """How the request ended, once it has: or as a problem when it couldn't be recorded,
    or was cancelled from outside, and a mistake of Actio's own as it came."""
    if outcome.cancelled():
        raise Problem(503, STOPPING)
    if isinstance(outcome.exception(), relay.NotRecordedError):
        raise Problem(503, UNAVAILABLE)
    return outcome.result()


def _answered(relayed: Relayed, said: _Said) -> Relayed:
    """A request that completed, or the problem it is answered with: its model's
    failure, in the words of its form (`said`), or a shutdown."""
    ending = relayed.ending
    if ending.status == "failed":
        raise _failed(ending.error, said, counted=relayed.credits is not None)
    if ending.status != "completed":
        raise Problem(503, STOPPING)
    return relayed


def _failed(code: str | None, said: _Said, *, counted: bool = False) -> Problem:
    """The error a request whose model failed with `code` is answered with (`FAILED`), a
    call required and not made, and a conversation too long for the model, in the words
    of the form it was asked in (`said`), the second with the member that holds the
    conversation in that form as its `param`.

    One that was `counted` all the same says so after its own words (`COUNTED`). It, and
    a call required and not made whether or not it was counted, carries
    `x-should-retry: false`, as the usage limit's refusal does: an SDK tries a 502 twice
    more by itself, and each try would be counted again. Whether to pay for another is
    the program's to decide. A stream that has begun has no headers left to set, and is
    tried again by no SDK."""
    failed = FAILED.get(code or "", FAILED["model_error"])
    param = failed.param
    if code == relay.TOOL_NOT_CALLED:
        words = said.not_called
    elif code == TOO_LONG_FOR_ITS_MODEL:
        words, param = said.too_long, said.too_long_param
    else:
        words = answering.EXPLANATIONS[code or "model_error"]
    if counted:
        words = f"{words} {COUNTED}"
    headers = {"x-should-retry": "false"} if counted or code == relay.TOOL_NOT_CALLED else None
    return Problem(failed.status, words, headers=headers, code=failed.code, param=param)


async def _take_a_place(
    at_once: AtOnce, key: KeyUse, request_id: uuid.UUID, now: datetime, called: Noun
) -> UnderWay | None:
    """Take the request's place among the chat completions, messages and responses its
    key has under way, by the request's id, when the plan of the key's account says how
    many it may have at once, or say as a problem why it can't run: one too many, in the
    words of what its form calls a request (`called`), or Valkey away. One set for all: a key has
    its plan's number once, whichever form it speaks. By the key's id, never its account,
    its name or its prefix: each key of an account has the whole number. A plan that says
    none asks nothing of Valkey, and the request has no place.

    The lease lasts as long as the hold on the credits, and is renewed with it
    (`relay.HELD_FOR`): a process that dies leaves the place to run out."""
    at_most = key.plan.key_answers_at_once
    if at_most is None:
        return None
    place = Place("completions-key", str(key.holder.key_id), str(request_id))
    try:
        taken = await at_once.take(place, at_most=at_most, held_for=relay.HELD_FOR, now=now)
    except AtOnceUnavailableError as error:
        # Its kind, and no key: an outage is not the moment the number is off.
        logger.warning(
            "answers at once: Valkey is unreachable (%s)", type(error.__cause__).__name__
        )
        # In the rate limiter's words, as for the key's pace.
        raise Problem(503, AWAY) from None
    if not taken:
        # Nothing in the log: a program can bring it about at will.
        raise _too_many_at_once(key.plan.title, at_most, called)
    return UnderWay(at_once, place)


def _too_many_at_once(title: str, at_most: int, called: Noun) -> Problem:
    """The 429 for a request one too many among those its key has under way: `code` the
    status's, `rate_limit_exceeded`, and neither `Retry-After` nor `x-should-retry`.
    Nobody knows when an answer ends, as a turn's refusal at its plan's answers at once
    says no wait either: an SDK tries again after its own pause."""
    wait = "Wait for it to finish." if at_most == 1 else "Wait for one to finish."
    return Problem(
        429,
        f"This key asks for more {called.many} at once than the plan of its account,"
        f' "{title}", allows: {at_most}. {wait}',
        limit="key_at_once",
    )


def _no_budget(refused: Spent) -> Problem:
    """The 429 for a request that is refused for now (`Asked.refused`): some ready models
    have room for it, and none of those has budget left for it; or none has room for
    it, and every ready one's provider said to wait. `Retry-After` says how long until
    one has, and an SDK waits it out by itself, up to `SDKS_WAIT_AT_MOST_S`;
    a longer wait carries `x-should-retry: false` too, which the SDKs heed. `code` is
    the status's, `rate_limit_exceeded`."""
    seconds = refused.seconds
    headers = {"Retry-After": str(seconds)}
    if seconds > SDKS_WAIT_AT_MOST_S:
        headers["x-should-retry"] = "false"
    return Problem(
        429,
        "This model can't take this request right now: this installation has reached a limit"
        f" of its models' providers. Try again in {in_words(seconds)}.",
        headers=headers,
        limit="providers_budget",
    )


async def _reserve(
    usage: UsageLimits,
    db: AsyncSession,
    holder: KeyHolder,
    request_id: uuid.UUID,
    offered: OfferedModel,
    prompt: int,
    asked_at_most: int | None,
    now: datetime,
) -> Reserved:
    """Hold the credits the request may cost its key's account, or say as a problem why
    it can't run: for `offered`, the model the request asks, at its price, for a prompt
    of about `prompt` tokens and an answer of no more than its longest, nor than the
    request asked for. The hold lasts as long as a turn's, and is renewed while the
    request runs (`relay.HELD_FOR`). The reservation names the key, which the request's
    row of the ledger names, and whose sums its cost is added to (ADR 0041). A refusal
    for the usage limit says the account's windows as they stand at `now`, beside its own
    headers (`usage_headers`, ADR 0049), nothing held for it, and no cost."""
    longest = offered.max_output_tokens
    account = _account(holder)
    try:
        return await usage.reserve(
            db,
            account,
            request_id,
            key_id=holder.key_id,
            model=offered.name,
            prompt_tokens=prompt,
            max_output_tokens=longest if asked_at_most is None else min(longest, asked_at_most),
            hold_for=relay.HELD_FOR,
            now=now,
        )
    except UsageUnavailableError:
        raise Problem(503, UNAVAILABLE) from None
    except LimitReachedError as reached:
        refused = _limit_reached(reached, now)
        _said_beside(refused, usage_headers(await usage.windows(account, now=now), cost=None))
        raise refused from None


def _limit_reached(reached: LimitReachedError, now: datetime) -> Problem:
    """The 429 for a request that doesn't fit the usage limits of its key's account:
    `insufficient_quota`, and `x-should-retry: false`, which OpenAI's SDKs heed: the
    account's allowance is its owner's to mind, and trying again before it starts over
    is refused again. `Retry-After` says when it does, unless the request alone needs
    more than the plan allows."""
    window = reached.window  # `session` or `week`: the word reads as it is
    headers = {"x-should-retry": "false"}
    if reached.resets_at is None:
        return Problem(
            429,
            f"This request alone needs more than the plan of this key's account allows in a"
            f" {window}.",
            headers=headers,
            code="insufficient_quota",
            limit="usage",
        )
    seconds = max(1, math.ceil((reached.resets_at - now).total_seconds()))
    return Problem(
        429,
        f"The usage limit of this key's account is reached for this {window}. It resets in"
        f" {in_words(seconds)}.",
        headers={**headers, "Retry-After": str(seconds)},
        code="insufficient_quota",
        limit="usage",
    )


def _say_how_asked(
    request_id: uuid.UUID,
    passed_over: Sequence[tuple[OfferedModel, ModelStatus]],
    asked: Asked,
    tokens: int,
    signatures: int,
    unread: str | None,
) -> None:
    """Say in the log, as a turn's start does, which models are passed over, and why,
    which are asked after the others, and a look at the budgets that couldn't be had:
    names and numbers alone, never a word of the messages. A model passed over for its
    room is said with the request as it is sent it, `tokens` and, for a model that is
    sent them, `signatures` (`OfferedModel.reads`)."""
    for passed, status in passed_over:
        logger.warning(
            "request %s: model %s is %s, and is passed over", request_id, passed.name, status.state
        )
    for passed in asked.too_small:
        logger.warning(
            "request %s: model %s has room for %d tokens, and the request is about %d: it is"
            " passed over",
            request_id,
            passed.name,
            passed.room,
            passed.reads(tokens, signatures),
        )
    if unread is not None:
        _say_unread(request_id, unread)
    for passed, short in asked.spent:
        logger.warning(
            "request %s: model %s has no budget left for the request for about %d s (%s): it"
            " is asked after those that have",
            request_id,
            passed.name,
            short.seconds,
            short.limit,
        )
    for passed, said in asked.failing:
        if said.wait is None:
            logger.warning(
                "request %s: model %s is failing, and it is asked after models that aren't"
                " while one request tries it",
                request_id,
                passed.name,
            )
        else:
            logger.warning(
                "request %s: model %s is failing, and for about %d s more it is asked after"
                " models that aren't",
                request_id,
                passed.name,
                said.seconds,
            )


def _say_unread(request_id: uuid.UUID, unread: str) -> None:
    """Say in the log that the look at the budgets couldn't be had, by the error's kind,
    `unread`: so nobody was asked last, and nobody refused, for Actio's own count. A
    provider's own wait was read all the same."""
    logger.warning(
        "request %s: the models' budgets couldn't be read (%s), and by Actio's own count"
        " each is taken to have some left",
        request_id,
        unread,
    )
