"""OpenAI's Responses API, written in one place: what a program that speaks it sends and
reads at `POST /v1/responses`, the developer gateway's third form (ADR 0052), as
`openai_format` is the one place for a chat completion's and `anthropic_format` for a
message's. Its errors are OpenAI's, as on every path under `/v1/` but the messages'
(`openai_format`).

A request's model, its `input`, a string or a list of items, its `instructions`, and the
program's tools with its `tool_choice`, read into the neutral terms the other two forms
are read into (`OpenAIResponseCreateRequest`). A member is taken, refused by name, or
passed over, as a chat completion's are: refused when it counts on something kept here
between requests, which nothing is, or asks for what the answer wouldn't hold, a tool
the gateway would have to run, or an answer in JSON's form (`refused`). An earlier
answer is a run of an assistant's items, its words and its calls of functions, what its
model thought passed over among them; a function's result names its call by its
`call_id`. The program's tools are a chat completion's, by its rules
(`openai_format.Schema`, `TOOL_NAME`, ADR 0037), each flat, as this API writes one, and a
call's thought's signature travels in the member a chat completion's call has it in
(ADR 0038).

The answer, whole (`response`), an item of `output` for each part of what the model
wrote, in its order, what it thought and its words, and after them one for each call of
a function it made:

    {"id": "resp_…", "object": "response", "created_at": 1796630400,
     "status": "completed", "error": null, "incomplete_details": null,
     "model": "standard",
     "output": [{"id": "rs_…_0", "type": "reasoning", "summary": [],
                 "content": [{"type": "reasoning_text", "text": "…"}]},
                {"id": "msg_…_1", "type": "message", "status": "completed",
                 "role": "assistant",
                 "content": [{"type": "output_text", "text": "…", "annotations": []}]},
                {"id": "fc_…_2", "type": "function_call", "status": "completed",
                 "call_id": "call_1", "name": "get_weather",
                 "arguments": "{\\"city\\":\\"Izmir\\"}"}],
     "parallel_tool_calls": true, "tool_choice": "auto", "tools": [],
     "usage": {"input_tokens": 12,
               "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
               "output_tokens": 5, "output_tokens_details": {"reasoning_tokens": 0},
               "total_tokens": 17}}

An answer cut at its longest, or by its provider's filter, is `incomplete`, which its
`incomplete_details` says why, and so does its last item when that is a message.

The same answer streamed, with `stream: true` (`ResponseStream`): server-sent events,
each an `event:` line that names its type and a `data:` line of compact JSON whose `type`
says the same and whose `sequence_number` counts the stream's events from 0, as OpenAI's
API streams a response, and its SDKs and Codex read it. `response.created` and
`response.in_progress` with the model's first piece; an item for each run of pieces of
one kind, its `response.output_item.added`, its part's `response.content_part.added`, a
delta for each piece, and once it ends its text's `done`, its part's and its own; a call
of a function an item of its own, its arguments whole in one delta; then, once the
request is recorded, `response.completed`, or `response.incomplete`, with the response
whole:

    event: response.output_text.delta
    data: {"type":"response.output_text.delta","sequence_number":4,"item_id":"msg_…_0","output_index":0,"content_index":0,"delta":"…","logprobs":[]}

What goes wrong once a stream has begun is its last event, `response.failed`, with the
items that had ended, and nothing follows it: never an event of type `error`, which
Codex passes over.
"""

import json
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import Discriminator, Field, Tag, model_validator
from pydantic_core import PydanticCustomError

from actio.api.body import Body
from actio.api.described import Described
from actio.api.openai_format import (
    GATEWAY_VALUES_AT_MOST,
    NO_TOOL_TO_CALL,
    ROLES,
    SAME_NAME,
    TOOL_NAME,
    Arguments,
    ChatCompletionRequestToolCallExtraContent,
    ChatCompletionToolCallExtraContent,
    ReasoningEffort,
    Refused,
    Schema,
    arguments_text,
    extra_of,
    signature_of,
    string_or_list,
)
from actio.chat.answering import Kind
from actio.chat.parts import Part, ReasoningPart, TextPart
from actio.chat.relay import Called, Handed, Piece
from actio_llm import Assistant, Message, MustCall, System, ToolCall, ToolResult, ToolSpec, User

# --- A response: the request ----------------------------------------------------------

TEXT_PARTS = frozenset({"input_text", "output_text"})
"""The parts of a message's content that are text, either in a message of any role."""

RESULT_PARTS = frozenset({"input_text"})
"""The parts of a function's result that are text."""


class OpenAIResponseInputPart(Described):
    """A part of a message's content, or of a function's result. Any member beside these,
    such as `annotations` or `logprobs`, is passed over."""

    type: str
    """`input_text`, or in a message `output_text` too, whatever its role. Any other part,
    such as an image or a file, is refused: only text is taken here."""
    text: str | None = None
    """What a part of text says."""

    @model_validator(mode="after")
    def _says_something(self) -> Self:
        if self.type in TEXT_PARTS and self.text is None:
            raise PydanticCustomError("text_missing", "A part of text needs its `text`")
        return self


OpenAIResponseContent = Annotated[
    Annotated[str, Tag("text")] | Annotated[list[OpenAIResponseInputPart], Tag("list")],
    Discriminator(
        string_or_list,
        custom_error_type="content_type",
        custom_error_message="Input should be a string, or a list of parts",
    ),
]


class OpenAIResponseInputMessage(Described):
    """A message of the conversation: what the person asks, an earlier answer's words, or
    instructions. Any member beside these, such as `id`, `status` or `phase`, is passed
    over."""

    type: Literal["message"] | None = None
    """`message`, or left out."""
    role: str
    """`user`, what the person asks; `assistant`, an earlier answer's words; or `system`
    or `developer`, instructions, which are one and the same here. Any other role is
    refused. The model is sent every instruction of the request as one, before the
    conversation: `instructions` first, then these, in their order."""
    content: OpenAIResponseContent
    """What the message says: a string, or a list of parts of type `input_text` or
    `output_text`, whose texts are joined by a line break."""


class OpenAIResponseInputFunctionCall(Described):
    """A call of a function that an earlier answer made, as the answer gave it, which goes
    back to the model with the answer. Any member beside these, such as `id`, `status` or
    `namespace`, is passed over."""

    type: Literal["function_call"]
    """Always `function_call`."""
    call_id: str = Field(min_length=1)
    """The call's id, as the answer gave it: the function's result names it as its
    `call_id`."""
    name: str = Field(min_length=1)
    """The name of the function called."""
    arguments: Arguments
    """What it was called with, as the answer gave it: JSON's text of an object, 100
    objects and lists inside each other at the most, itself included, or an empty string
    for nothing."""
    extra_content: ChatCompletionRequestToolCallExtraContent | None = None
    """What the answer gave beside the call, such as the thought's signature the model's
    server gave with it: send it back as it came. It goes on with the call to a model
    whose server wants it back. Left out, or `null`: nothing."""


class OpenAIResponseInputFunctionCallOutput(Described):
    """The result of a call of a function that an earlier item made, as the program sends
    it back. Any member beside these, such as `id` or `status`, is passed over: the
    result's text is all the model is told."""

    type: Literal["function_call_output"]
    """Always `function_call_output`."""
    call_id: str | None = None
    """The `call_id` of the call it is the result of, an earlier item of type
    `function_call`."""
    output: OpenAIResponseContent
    """What the function gave: a string, or a list of parts of type `input_text`, whose
    texts are joined by a line break."""


class OpenAIResponseInputReasoning(Described):
    """What an earlier answer's model thought: passed over, whatever it holds, since what a
    model thought isn't sent back to it."""

    type: Literal["reasoning"]
    """Always `reasoning`."""


class OpenAIResponseInputOther(Described):
    """An item of any other type, such as a call of one of OpenAI's own tools, or a
    reference to an item kept on a server: refused, whatever else it holds."""

    type: str
    """Any type but the four taken: refused."""


def _kind_of(sent: Any) -> Any:
    """The `type` of an item, or of a tool, as it was sent, or as it was taken."""
    return sent.get("type") if isinstance(sent, dict) else getattr(sent, "type", None)


def _item_kind(sent: Any) -> str:
    """Which kind of item of `input` `sent` is, by its `type`: a message, which may have
    none, a call, a result, a thought, or another, which its `type` alone says is refused.
    Each tag is words with a space, never a member's name a request could send: the
    framework says the tag in the place of a mistake, and `openai_format.what_is_wrong`
    leaves it out only when the request has no member of that name."""
    match _kind_of(sent):
        case None | "message":
            return "a message"
        case "function_call":
            return "a call"
        case "function_call_output":
            return "a result"
        case "reasoning":
            return "a thought"
        case _:
            return "another item"


OpenAIResponseInputItem = Annotated[
    Annotated[OpenAIResponseInputMessage, Tag("a message")]
    | Annotated[OpenAIResponseInputFunctionCall, Tag("a call")]
    | Annotated[OpenAIResponseInputFunctionCallOutput, Tag("a result")]
    | Annotated[OpenAIResponseInputReasoning, Tag("a thought")]
    | Annotated[OpenAIResponseInputOther, Tag("another item")],
    Discriminator(_item_kind),
]
"""An item of `input`: of the four kinds taken, its members' form is checked, and one it
lacks is the form's mistake; of any other type, it is read by its `type` alone, so that
it is refused by name, never for a member it lacks."""

OpenAIResponseInput = Annotated[
    Annotated[str, Tag("text")]
    | Annotated[list[OpenAIResponseInputItem], Field(min_length=1), Tag("list")],
    Discriminator(
        string_or_list,
        custom_error_type="input_type",
        custom_error_message="Input should be a string, or a list of items",
    ),
]


class OpenAIResponseFunctionTool(Described):
    """A function the program offers the model: the program runs it when the model calls
    it, and sends its result back in its next request. Nothing here runs a function. Any
    member beside these is passed over."""

    type: Literal["function"]
    """Always `function`."""
    name: str = Field(pattern=TOOL_NAME)
    """The name the model calls it by: 1 to 64 letters, digits, `_` and `-`. No two tools
    of a request may have the same."""
    description: str | None = None
    """What it does, which the model chooses by. Left out: nothing."""
    parameters: Schema | None = None
    """The JSON Schema of its arguments, passed on to the model's server as it was sent:
    what that server makes of a schema it doesn't take is its own refusal. 100 objects and
    lists inside each other at the most, itself included. Left out, or `null`: it takes no
    arguments."""
    strict: bool | None = None
    """Passed over: nothing here holds the arguments a model calls it with to its
    schema."""


class OpenAIResponseOtherTool(Described):
    """A tool of another type than a function, such as one of OpenAI's own, which its
    servers run, or a group of tools: refused, whatever else it holds."""

    type: str
    """Any type but `function`: refused."""


def _tool_kind(sent: Any) -> str:
    """Which kind of tool `sent` is, by its `type`: a function, or another, which is
    refused by name whatever else it holds. Its tags are words with a space, as an item's
    kind's are (`_item_kind`)."""
    return "a function" if _kind_of(sent) == "function" else "another tool"


OpenAIResponseTool = Annotated[
    Annotated[OpenAIResponseFunctionTool, Tag("a function")]
    | Annotated[OpenAIResponseOtherTool, Tag("another tool")],
    Discriminator(_tool_kind),
]


class OpenAIResponseNamedToolChoice(Described):
    """One of the request's functions, which the model has to call. Any member beside
    these is passed over."""

    type: str
    """`function`. Any other, such as one of OpenAI's own tools, is refused."""
    name: str | None = None
    """The name of the function the model has to call, one of the request's `tools`."""


def _choice_kind(sent: Any) -> str | None:
    """Which form `tool_choice` was sent in: a word, an object that names a function, or
    neither, which is one mistake, said in words of this API's own."""
    if isinstance(sent, str):
        return "a word"
    if isinstance(sent, dict):
        return "an object"
    return None


OpenAIResponseToolChoice = Annotated[
    Annotated[str, Tag("a word")] | Annotated[OpenAIResponseNamedToolChoice, Tag("an object")],
    Discriminator(
        _choice_kind,
        custom_error_type="tool_choice_type",
        custom_error_message='Input should be "auto", "none", "required", or an object that'
        " names a function",
    ),
]


class OpenAIResponseReasoning(Described):
    """Whether the model reasons before it answers. Any member beside `effort`, such as
    `summary`, is passed over: a model is told only whether to reason."""

    effort: ReasoningEffort | None = None
    """`none`, or left out, for not at all, and any other level for as the model reasons.
    The level itself isn't passed on. Refused for a model that can't reason."""


class OpenAIResponseTextFormat(Described):
    """The form an answer is to have. Any member beside `type`, such as a schema, is
    passed over."""

    type: str
    """`text`. Any other, such as `json_schema` or `json_object`, is refused: an answer is
    written as text here, in whatever form the model gives it."""


class OpenAIResponseTextConfig(Described):
    """What an answer's text is to be. Any member beside `format`, such as `verbosity`, is
    passed over."""

    format: OpenAIResponseTextFormat | None = None
    """Of type `text`, or left out. Any other type is refused."""


class OpenAIResponseCreateRequest(Body):
    """A request for an answer to a conversation, whole or as it is written, in the form
    OpenAI's Responses API takes one. Any member beside these, known to OpenAI's API or
    not, such as `store`, `include`, `metadata`, `prompt_cache_key`, `truncation` or
    `service_tier`, is passed over, whatever it says: nothing is kept here."""

    values_at_most = GATEWAY_VALUES_AT_MOST

    model: str
    """The name of the model to ask, as `GET /v1/models` lists it, such as `standard`.
    When it can't answer before its first word, a model asked in its place does, and the
    answer's `model` names that one. The request costs what a request to the model named
    costs, whoever answers."""
    input: OpenAIResponseInput
    """The conversation so far: a string, which is one message of the role `user`; or a
    list of at least one item, oldest first, taken in this order, and nothing added.
    Each item is a message, of type `message` or with none; an earlier answer's call of a
    function, `function_call`; a function's result, `function_call_output`; or what an
    earlier answer's model thought, `reasoning`, which is passed over. Any other item is
    refused. An earlier answer is its items in a row, its words, then its calls, and
    after them the result of each call."""
    instructions: str | None = None
    """Instructions, which the model is sent first, before any message of the role `system`
    or `developer`. Left out, or nothing but blank space: none."""
    tools: list[OpenAIResponseTool] | None = Field(default=None, max_length=128)
    """The tools the model may call, 128 at the most, each a function the program runs
    itself, of type `function` with its `name`: the answer holds the calls, and the
    program sends each result back in its next request, as an item of type
    `function_call_output`. Nothing here runs a tool: any other type of tool is refused.
    Empty, or left out: none."""
    tool_choice: OpenAIResponseToolChoice | None = None
    """Whether the model calls a function: `auto`, or left out, as it chooses; `none`,
    never, and the tools aren't shown to it at all; `required`, it has to call one; or
    `{"type": "function", "name": …}`, it has to call that one, and a call of any other is
    dropped. With a call required, nothing of the answer is given before that call comes,
    streamed or not: what the model thought and wrote before it comes with it. An answer
    without it isn't given at all: the request fails, 502, with `param` `tool_choice`,
    streamed too, and what the model wrote is counted all the same, which the error says.
    A model whose server can't be told this may answer in words all the same."""
    parallel_tool_calls: bool | None = None
    """`false`: the answer holds one call at most, the model's first, and those after it
    are dropped. `true`, or left out: as many as the model makes. The model's server
    isn't told."""
    reasoning: OpenAIResponseReasoning | None = None
    """Whether the model reasons before it answers, by its `effort`. Left out, or `null`:
    not at all."""
    max_output_tokens: int | None = Field(default=None, ge=1)
    """The most tokens the answer may have, its reasoning included: never more than the
    model's own longest answer, nor than the usage limits of the key's account leave
    room for. Left out: as many as those allow."""
    temperature: float | None = Field(default=None, ge=0, le=2)
    """How freely the model chooses its words, from 0 to 2. Left out: the model's own
    default."""
    top_p: float | None = Field(default=None, ge=0, le=1)
    """Of the words the model may choose next, the most likely that together have this
    share of the chance, from 0 to 1. Left out: the model's own default."""
    stream: bool | None = None
    """`true`: the answer comes as it is written, in server-sent events, as OpenAI's API
    streams a response, from the model's first piece on. `false`, or left out: the answer
    comes whole."""
    text: OpenAIResponseTextConfig | None = None
    """What the answer's text is to be: its `format` is refused unless it is of type
    `text`, and anything else of it is passed over."""
    previous_response_id: Any = None
    """Refused unless it is `null`, or left out: no response is kept here, so none can be
    gone on from. Send the whole conversation in `input` with each request."""
    conversation: Any = None
    """Refused unless it is `null`, or left out: no conversation is kept here. Send the
    whole conversation in `input` with each request."""
    prompt: Any = None
    """Refused unless it is `null`, or left out: no prompt is kept here. Send its text as
    `instructions`."""
    background: bool | None = None
    """Refused when `true`: a response is written while its request waits for it here.
    `false`, or left out: as here."""


NOTHING_KEPT = (
    "No response is kept here, so none can be gone on from: leave `previous_response_id`"
    " out, and send the whole conversation in `input` with each request."
)
"""For a request that asks to go on from a response a server kept, as OpenAI's API keeps
one: nothing is kept here, and a request that counts on one holds only part of its
conversation."""

NO_CONVERSATION = (
    "No conversation is kept here: leave `conversation` out, and send the whole"
    " conversation in `input` with each request."
)

NO_PROMPT = "No prompt is kept here: leave `prompt` out, and send its text as `instructions`."

NOT_IN_THE_BACKGROUND = (
    "A response is written while its request waits here, never in the background: leave"
    " `background` out, or send false."
)

OTHER_TOOL = (
    "Only functions the program runs itself are offered to a model here, never a tool of"
    ' OpenAI\'s own or a group of tools: send each tool of type "function", with its `name`.'
)

CHOICE_FORM = (
    'A `tool_choice` here is "auto", "none", "required", or one of the request\'s tools by'
    ' its name: {"type": "function", "name": …}.'
)

NOT_OFFERED = (
    "`tool_choice` names a tool that `tools` doesn't offer: name one of them, by its `name`."
)
"""A chat completion's words for a call required of a tool no tool of the request is, but
for the member that names it, which this form writes `name`."""

JSON_FORM = (
    "An answer is written as text here, never in JSON's form: leave `text.format` out, or"
    ' send its type as "text".'
)

OTHER_ITEM = (
    "An item of `input` here is a message, an earlier answer's call of a function"
    " (`function_call`), a function's result (`function_call_output`), or what an earlier"
    " answer's model thought (`reasoning`), which is passed over."
)

ROLE = "A message's role here is `user`, `assistant`, `system` or `developer`."

NOT_TEXT = (
    "Only text is taken in a message here: send its `content` as a string, or as a list of"
    " parts of type `input_text` or `output_text`."
)

UNANSWERED = (
    "A function's result is the result of a call that an earlier item of `input` made: its"
    " `call_id` is the `call_id` of no call before it."
)

NOT_TEXT_IN_RESULT = (
    "Only text is taken as a function's result here: send its `output` as a string, or as"
    " a list of parts of type `input_text`."
)

NOTHING_TO_ANSWER = (
    "`input` holds nothing to answer: send a message, as a string or as an item with its `role`."
)
"""For a request whose `input` holds what earlier answers' models thought alone, and no
instructions either: no neutral message would be left of it, and a model is asked with
one at the least."""

type _Item = (
    OpenAIResponseInputMessage
    | OpenAIResponseInputFunctionCall
    | OpenAIResponseInputFunctionCallOutput
    | OpenAIResponseInputReasoning
    | OpenAIResponseInputOther
)


def refused(request: OpenAIResponseCreateRequest) -> Refused | None:
    """The first member of `request` that is refused by name, or `None`: what counts on
    something kept here between requests, `previous_response_id`, `conversation` and
    `prompt` that aren't `null`, and `background` that is `true`; then its tools, a tool
    that isn't a function, or one whose name an earlier tool has; then its `tool_choice`;
    then an answer in JSON's form; then each item of `input` in its order (`_refused_in`);
    and last, an `input` of thoughts alone with no instructions, of which no neutral
    message would be left (`messages_of`). Never what was sent: a name, an id or a
    text."""
    if request.previous_response_id is not None:
        return Refused("previous_response_id", NOTHING_KEPT)
    if request.conversation is not None:
        return Refused("conversation", NO_CONVERSATION)
    if request.prompt is not None:
        return Refused("prompt", NO_PROMPT)
    if request.background is True:
        return Refused("background", NOT_IN_THE_BACKGROUND)
    if (found := _refused_tools(request)) is not None:
        return found
    if (found := _refused_choice(request)) is not None:
        return found
    form = request.text.format if request.text is not None else None
    if form is not None and form.type != "text":
        return Refused("text.format", JSON_FORM)
    if isinstance(request.input, str):
        return None
    called: set[str] = set()  # the `call_id`s of the calls the items so far made
    for number, item in enumerate(request.input):
        if (found := _refused_in(item, f"input[{number}]", called)) is not None:
            return found
        if isinstance(item, OpenAIResponseInputFunctionCall):
            called.add(item.call_id)
    if not _instructions_of(request) and all(
        isinstance(item, OpenAIResponseInputReasoning) for item in request.input
    ):
        return Refused("input", NOTHING_TO_ANSWER)
    return None


def _refused_tools(request: OpenAIResponseCreateRequest) -> Refused | None:
    """The first of the request's tools that is refused by name, if any: one that isn't a
    function, whatever else it holds, or one whose name an earlier tool has."""
    named: set[str] = set()
    for number, tool in enumerate(request.tools or ()):
        if not isinstance(tool, OpenAIResponseFunctionTool):
            return Refused(f"tools[{number}].type", OTHER_TOOL)
        if tool.name in named:
            return Refused(f"tools[{number}].name", SAME_NAME)
        named.add(tool.name)
    return None


def _refused_choice(request: OpenAIResponseCreateRequest) -> Refused | None:
    """Why the request's `tool_choice` is refused, if it is: a form that isn't taken here,
    a function to call that it doesn't name, or a call required that no tool of the
    request can be. Never the name it sent."""
    choice = request.tool_choice
    if choice is None or choice in ("auto", "none"):
        return None
    if choice != "required" and (
        not isinstance(choice, OpenAIResponseNamedToolChoice)
        or choice.type != "function"
        or not choice.name
    ):
        return Refused("tool_choice", CHOICE_FORM)
    if not request.tools:
        return Refused("tool_choice", NO_TOOL_TO_CALL)
    required = must_call(request)
    if required is not None and required.tool is not None and required.tool not in _names(request):
        return Refused("tool_choice", NOT_OFFERED)
    return None


def _names(request: OpenAIResponseCreateRequest) -> set[str]:
    """The names of the request's functions."""
    return {tool.name for tool in _functions(request)}


def _functions(request: OpenAIResponseCreateRequest) -> list[OpenAIResponseFunctionTool]:
    """The request's tools that are functions, in their order: all of them, in a request
    that nothing in was refused."""
    return [tool for tool in request.tools or () if isinstance(tool, OpenAIResponseFunctionTool)]


def _refused_in(item: _Item, at: str, called: set[str]) -> Refused | None:
    """What of `item`, at `at` in its request, is refused, if anything: an item of a type
    not taken here; of a message, a role other than the four, then a part that isn't
    text; of a function's result, a `call_id` of no call before it, then a part that isn't
    text. `called`: the `call_id`s of the calls the items before it made."""
    match item:
        case OpenAIResponseInputOther():
            return Refused(f"{at}.type", OTHER_ITEM)
        case OpenAIResponseInputMessage(role=role, content=content):
            if role not in ROLES:
                return Refused(f"{at}.role", ROLE)
            if isinstance(content, list) and any(part.type not in TEXT_PARTS for part in content):
                return Refused(f"{at}.content", NOT_TEXT)
        case OpenAIResponseInputFunctionCallOutput(call_id=call_id, output=output):
            if call_id is None or call_id not in called:
                return Refused(f"{at}.call_id", UNANSWERED)
            if isinstance(output, list) and any(part.type not in RESULT_PARTS for part in output):
                return Refused(f"{at}.output", NOT_TEXT_IN_RESULT)
        case _:
            pass
    return None


def _instructions_of(request: OpenAIResponseCreateRequest) -> str:
    """The request's instructions, none when they hold nothing but blank space."""
    instructions = request.instructions or ""
    return instructions if instructions.strip() else ""


def _text_of(content: str | Sequence[OpenAIResponseInputPart]) -> str:
    """The text of a message's content, or of a function's result: a string as it is, and
    a list's parts joined by a line break."""
    if isinstance(content, str):
        return content
    return "\n".join(part.text or "" for part in content)


def messages_of(request: OpenAIResponseCreateRequest) -> list[Message]:
    """The messages of a request that nothing in was refused (`refused`), in the neutral
    format: its instructions first, as they were sent, unless they hold nothing but blank
    space; then a string's one `User`, or each item of `input` in its order, and nothing
    added. A message is its role's neutral message, `system` and `developer` a `System` at
    its place, which a model's client joins with the instructions (ADR 0047), a list's
    texts joined by a line break. An earlier answer is a run of an assistant's items: a
    call joins the `Assistant` before it when nothing but thoughts stands between that
    message, or that answer's earlier calls, and the call, and otherwise begins an
    `Assistant` of no words; each with its arguments as they were taken, and the
    signature it came back with, as it came, by a chat completion's rule
    (`openai_format.signature_of`). An assistant's words after a call of the same
    answer, none of its results between, as a stream hands them on, are that answer's
    too, joined to its words by a line break, so that the results of an answer's calls
    come right after it, which a model's server may require; an assistant's message
    after one without calls is an `Assistant` of its own, as it was sent. A function's
    result is a `ToolResult` named by the latest call of its `call_id` before it. What a
    model thought is passed over, and breaks no run."""
    made: list[Message] = []
    if instructions := _instructions_of(request):
        made.append(System(instructions))
    if isinstance(request.input, str):
        made.append(User(request.input))
        return made
    called: dict[str, str] = {}  # each call's id, and the name of the function it called
    answer: int | None = None  # the place in `made` of the answer a call would join
    for item in request.input:
        match item:
            case OpenAIResponseInputMessage(role=role, content=content):
                text = _text_of(content)
                before = None if answer is None else made[answer]
                if (
                    role == "assistant"
                    and answer is not None
                    and isinstance(before, Assistant)
                    and before.tool_calls
                ):
                    # Words after a call of the same answer, as a stream hands them on:
                    # the answer's still, so that its calls' results come right after it.
                    said = "\n".join(words for words in (before.content, text) if words)
                    made[answer] = replace(before, content=said)
                else:
                    made.append(ROLES.get(role, User)(text))
                    answer = len(made) - 1 if role == "assistant" else None
            case OpenAIResponseInputFunctionCall():
                call = ToolCall(
                    item.call_id, item.name, item.arguments, signature_of(item.extra_content)
                )
                called[call.id] = call.name
                joined = None if answer is None else made[answer]
                if isinstance(joined, Assistant) and answer is not None:
                    made[answer] = replace(joined, tool_calls=(*joined.tool_calls, call))
                else:
                    made.append(Assistant("", tool_calls=(call,)))
                    answer = len(made) - 1
            case OpenAIResponseInputFunctionCallOutput(call_id=call_id, output=output):
                made.append(
                    ToolResult(call_id or "", called.get(call_id or "", ""), _text_of(output))
                )
                answer = None
            case _:
                # What a model thought, passed over, which breaks no run; any other item
                # was refused.
                pass
    return made


def tools_of(request: OpenAIResponseCreateRequest) -> tuple[ToolSpec, ...]:
    """The tools a request that nothing in was refused (`refused`) offers its model, in
    the neutral format, in the order sent: none when it offers none, or its `tool_choice`
    says "none", which shows the model none at all, as a chat completion's does. Each with
    its description, empty for none, and its schema as it was taken, or one of no
    arguments for none."""
    if request.tool_choice == "none":
        return ()
    return tuple(
        ToolSpec(
            tool.name,
            tool.description or "",
            {"type": "object", "properties": {}} if tool.parameters is None else tool.parameters,
        )
        for tool in _functions(request)
    )


def must_call(request: OpenAIResponseCreateRequest) -> MustCall | None:
    """The call of a function that a request requires of its model, by its
    `tool_choice`: of any, `required`, or of the one it names. `None`: the model decides,
    or calls none."""
    choice = request.tool_choice
    if choice == "required":
        return MustCall()
    if isinstance(choice, OpenAIResponseNamedToolChoice) and choice.name:
        return MustCall(choice.name)
    return None


def one_call(request: OpenAIResponseCreateRequest) -> bool:
    """Whether the request's answer holds one call of a function at most: when it says
    `parallel_tool_calls` is `false`."""
    return request.parallel_tool_calls is False


def thinks(request: OpenAIResponseCreateRequest) -> bool:
    """Whether the request asks its model to reason before it answers: by its
    `reasoning`'s `effort`, at any level but `none`."""
    return request.reasoning is not None and request.reasoning.effort not in (None, "none")


def most_written(request: OpenAIResponseCreateRequest) -> int | None:
    """The most tokens the request lets its answer have. `None`: as many as the model and
    the usage limits allow."""
    return request.max_output_tokens


def streams(request: OpenAIResponseCreateRequest) -> bool:
    """Whether the request asks for its answer as it is written."""
    return request.stream is True


# --- A response: the answer -----------------------------------------------------------


class OpenAIResponseOutputText(Described):
    """The model's words, as the one part of a message."""

    type: Literal["output_text"]
    """Always `output_text`."""
    text: str
    """What the model wrote."""
    annotations: list[Any]
    """Always empty: nothing here cites a source."""


class OpenAIResponseReasoningText(Described):
    """What the model thought, as the one part of a thought."""

    type: Literal["reasoning_text"]
    """Always `reasoning_text`."""
    text: str
    """What the model thought."""


class OpenAIResponseOutputMessage(Described):
    """A run of the model's words."""

    id: str
    """The item's id: `msg_`, the request's own id, `_` and the item's place in `output`,
    from 0."""
    type: Literal["message"]
    """Always `message`."""
    status: Literal["in_progress", "completed", "incomplete"]
    """`completed`; `incomplete` when the answer was cut while this was its last item;
    and `in_progress` in a stream's event that begins it."""
    role: Literal["assistant"]
    """Always `assistant`."""
    content: list[OpenAIResponseOutputText]
    """The words, as one part; empty in a stream's event that begins it."""


class OpenAIResponseReasoningItem(Described):
    """A run of what the model thought before it wrote its words. Sent back in a later
    request, it is passed over, whatever it holds."""

    id: str
    """The item's id: `rs_`, the request's own id, `_` and the item's place in `output`,
    from 0."""
    type: Literal["reasoning"]
    """Always `reasoning`."""
    summary: list[Any]
    """Always empty: no summary of a thought is written here."""
    content: list[OpenAIResponseReasoningText]
    """The thought, as one part; empty in a stream's event that begins it."""


class OpenAIResponseFunctionToolCall(Described):
    """A call of one of the request's functions. The program runs the function, and sends
    its result back in its next request, as an item of type `function_call_output` whose
    `call_id` is this call's `call_id`, after this answer's items, which it sends back
    with this one among them."""

    id: str
    """The item's id: `fc_`, the request's own id, `_` and the item's place in `output`,
    from 0."""
    type: Literal["function_call"]
    """Always `function_call`."""
    status: Literal["in_progress", "completed"]
    """`completed`; and `in_progress` in a stream's event that begins it."""
    call_id: str
    """The call's id, as the model's server gave it, or `call_1` and on when it gave
    none."""
    name: str
    """The name of the function called, as the request's `tools` named it."""
    arguments: str
    """What the model called it with: JSON's text of an object, compact, written here
    from what the model gave, never in the model's own spacing. Nothing here holds it to
    the function's `parameters`: the program checks it before it runs the function. Empty
    in a stream's event that begins it."""
    extra_content: ChatCompletionToolCallExtraContent | None = Field(
        default=None, exclude_if=lambda extra: extra is None
    )
    """What the model's server gave with the call, such as the signature of the model's
    thought that the Gemini API gives: send it back with the call, as it came, in the
    next request. Left out when it gave nothing."""


OpenAIResponseOutputItem = Annotated[
    OpenAIResponseReasoningItem | OpenAIResponseOutputMessage | OpenAIResponseFunctionToolCall,
    Field(discriminator="type"),
]


class OpenAIResponseInputTokensDetails(Described):
    """Of the tokens read, those of a cache."""

    cached_tokens: int
    """How many of the tokens read its server read again from its cache."""
    cache_write_tokens: int
    """Always 0: nothing here writes to a cache on a request's behalf."""


class OpenAIResponseOutputTokensDetails(Described):
    """Of the tokens written, those of a thought."""

    reasoning_tokens: int
    """Always 0: what the model thought isn't counted apart here, and is among
    `output_tokens`."""


class OpenAIResponseUsage(Described):
    """The tokens counted for the request, which its account's usage was counted by: the
    model's server's own count where it gave one that can be right, otherwise Actio's
    guess, and zeros when nothing was counted."""

    input_tokens: int
    """The tokens read: the instructions, the input, and what the model's template adds
    to them."""
    input_tokens_details: OpenAIResponseInputTokensDetails
    """Of the tokens read, those of a cache."""
    output_tokens: int
    """The tokens written: the answer, and what the model thought before it."""
    output_tokens_details: OpenAIResponseOutputTokensDetails
    """Of the tokens written, those of a thought, which aren't counted apart."""
    total_tokens: int
    """The two together."""


class OpenAIResponseIncompleteDetails(Described):
    """Why an answer is incomplete."""

    reason: Literal["max_output_tokens", "content_filter"]
    """`max_output_tokens` when it was cut, at its longest, at the end of the model's
    window or at its server's time for a whole answer; `content_filter` when its
    provider's filter cut it."""


class OpenAIResponseError(Described):
    """What went wrong once a stream had begun."""

    code: str
    """`context_length_exceeded` for a conversation too long for the model, and
    `server_error` for anything else."""
    message: str
    """What happened, in words a person can act on: those the same failure has as a
    status."""


class OpenAIResponseToolChoiceFunction(Described):
    """The function the model had to call."""

    type: Literal["function"]
    """Always `function`."""
    name: str
    """Its name, as the request's `tools` named it."""


class OpenAIResponse(Described):
    """A whole answer, as OpenAI's Responses API gives a response, or as it stands in a
    stream's event. It is kept nowhere: a later request sends the whole conversation
    again."""

    id: str
    """The request's own id, after `resp_`. Its row of the usage ledger is kept under
    it."""
    object: Literal["response"]
    """Always `response`."""
    created_at: int
    """When the request came, as a Unix time, in seconds."""
    status: Literal["completed", "incomplete", "in_progress", "failed"]
    """`completed` when the model finished, by itself or with a call of a function;
    `incomplete` when the answer was cut, which `incomplete_details` says why; and in a
    stream, `in_progress` until it has ended, and `failed` when something went wrong
    after it had begun."""
    error: OpenAIResponseError | None
    """What went wrong, in a stream's `response.failed`: `null` otherwise."""
    incomplete_details: OpenAIResponseIncompleteDetails | None
    """Why the answer is incomplete: `null` for any other."""
    model: str
    """The name of the model that wrote the answer, as `GET /v1/models` lists it: the one
    asked, or one asked in its place."""
    output: list[OpenAIResponseOutputItem]
    """What the model wrote, an item for each part of it, in the order written: what it
    thought, of type `reasoning`, and its words, of type `message`; and after them an
    item of type `function_call` for each call of the request's functions it made, in
    the order made. Empty when it wrote nothing. In a stream, the items in the order
    they began."""
    parallel_tool_calls: bool
    """As the request said it: `false` for one call at most, and otherwise `true`."""
    tool_choice: Literal["auto", "none", "required"] | OpenAIResponseToolChoiceFunction
    """As the request said it, and `auto` when it said none."""
    tools: list[OpenAIResponseFunctionTool]
    """The functions the request offered, as they were taken, also when its `tool_choice`
    showed the model none."""
    usage: OpenAIResponseUsage | None
    """The tokens counted for the request: `null` in a stream's event until the request
    is recorded, and in `response.failed`."""


INCOMPLETE: dict[str, Literal["max_output_tokens", "content_filter"]] = {
    "length": "max_output_tokens",
    "context_window": "max_output_tokens",
    "time_limit": "max_output_tokens",
    "content_filter": "content_filter",
}
"""Why an answer is incomplete, in OpenAI's words, by the words its ending is recorded
with: an answer that was cut, whichever limit cut it, or its provider's filter. Any other
ending, `stop` and `tool_calls` among them, is `completed`."""

SERVER_ERROR = "server_error"
"""The `code` of what went wrong once a stream had begun, where the failure has none of
its own."""

type _Status = Literal["completed", "incomplete", "in_progress", "failed"]


def usage(*, read: int, from_cache: int, written: int) -> OpenAIResponseUsage:
    """The tokens counted for a request: `read`, of which `from_cache`, and `written`."""
    return OpenAIResponseUsage(
        input_tokens=read,
        input_tokens_details=OpenAIResponseInputTokensDetails(
            cached_tokens=from_cache, cache_write_tokens=0
        ),
        output_tokens=written,
        output_tokens_details=OpenAIResponseOutputTokensDetails(reasoning_tokens=0),
        total_tokens=read + written,
    )


def _ended(
    finish_reason: str | None,
) -> tuple[_Status, OpenAIResponseIncompleteDetails | None]:
    """How an answer ended, from the words its ending is recorded with (`INCOMPLETE`):
    its status, and why it is incomplete when it is."""
    reason = INCOMPLETE.get(finish_reason or "")
    if reason is None:
        return "completed", None
    return "incomplete", OpenAIResponseIncompleteDetails(reason=reason)


def _item_id(prefix: str, request_id: uuid.UUID, index: int) -> str:
    """An item's id, by one rule for a whole answer and a stream: its kind's `prefix`,
    the request's own id, and its place in `output`."""
    return f"{prefix}_{request_id}_{index}"


type _ItemStatus = Literal["in_progress", "completed", "incomplete"]


def _words(
    request_id: uuid.UUID, index: int, text: str | None, status: _ItemStatus
) -> OpenAIResponseOutputMessage:
    """A message of the model's words, at `index`, `status`: `None` for its text before
    any came."""
    return OpenAIResponseOutputMessage(
        id=_item_id("msg", request_id, index),
        type="message",
        status=status,
        role="assistant",
        content=[]
        if text is None
        else [OpenAIResponseOutputText(type="output_text", text=text, annotations=[])],
    )


def _thought(request_id: uuid.UUID, index: int, text: str | None) -> OpenAIResponseReasoningItem:
    """A thought of the model's, at `index`: `None` for its text before any came."""
    return OpenAIResponseReasoningItem(
        id=_item_id("rs", request_id, index),
        type="reasoning",
        summary=[],
        content=[]
        if text is None
        else [OpenAIResponseReasoningText(type="reasoning_text", text=text)],
    )


def _call(
    request_id: uuid.UUID, index: int, call: ToolCall, *, whole: bool
) -> OpenAIResponseFunctionToolCall:
    """A call of a function, at `index`: `whole`, with its arguments, by the rule a chat
    completion's are written by (`openai_format.arguments_text`), or as a stream's event
    begins it, with none yet. Its `call_id` as the model's server gave it, never
    rewritten; and the signature its server gave with it, in the member a chat
    completion's call says it in (`openai_format.extra_of`)."""
    return OpenAIResponseFunctionToolCall(
        id=_item_id("fc", request_id, index),
        type="function_call",
        status="completed" if whole else "in_progress",
        call_id=call.id,
        name=call.name,
        arguments=arguments_text(call) if whole else "",
        extra_content=extra_of(call),
    )


def _cut_short(output: list[Any], status: _Status) -> list[Any]:
    """`output`, its last item, when that is a message, `incomplete` in an incomplete
    answer: the whole answer's rule, which a stream's last item ends by too
    (`ResponseStream.ended`)."""
    if status == "incomplete" and output and isinstance(output[-1], OpenAIResponseOutputMessage):
        output = [*output[:-1], output[-1].model_copy(update={"status": "incomplete"})]
    return output


@dataclass(frozen=True, slots=True)
class _Answering:
    """What a response says of the request it answers, whole or streamed."""

    request_id: uuid.UUID
    created: datetime
    model: str
    """The name of the model that writes the answer."""
    request: OpenAIResponseCreateRequest

    def response(
        self,
        status: _Status,
        output: list[Any],
        counted: OpenAIResponseUsage | None,
        *,
        incomplete: OpenAIResponseIncompleteDetails | None = None,
        error: OpenAIResponseError | None = None,
    ) -> OpenAIResponse:
        """The response as it stands: the request's `parallel_tool_calls`, `tool_choice`
        and functions, as it said them."""
        choice = self.request.tool_choice
        return OpenAIResponse(
            id=f"resp_{self.request_id}",
            object="response",
            created_at=int(self.created.timestamp()),
            status=status,
            error=error,
            incomplete_details=incomplete,
            model=self.model,
            output=output,
            parallel_tool_calls=self.request.parallel_tool_calls is not False,
            tool_choice=OpenAIResponseToolChoiceFunction(type="function", name=choice.name or "")
            if isinstance(choice, OpenAIResponseNamedToolChoice)
            else _word(choice),
            tools=_functions(self.request),
            usage=counted,
        )


def _word(choice: str | None) -> Literal["auto", "none", "required"]:
    """A `tool_choice` sent as a word, as a response says it: `auto` for none."""
    match choice:
        case "none":
            return "none"
        case "required":
            return "required"
        case _:
            return "auto"


def response(
    request_id: uuid.UUID,
    *,
    created: datetime,
    model: str,
    parts: Sequence[Part],
    finish_reason: str | None,
    counted: OpenAIResponseUsage,
    calls: Sequence[ToolCall] = (),
    request: OpenAIResponseCreateRequest,
) -> OpenAIResponse:
    """The whole answer to `request`, called `request_id`, which came at `created`: what
    the model called `model` wrote, `parts`, an item each in its order, and after them the
    `calls` of functions it made, an item each in the order made; how it ended, from the
    words its ending is recorded with (`INCOMPLETE`); and the tokens `counted` for it."""
    status, incomplete = _ended(finish_reason)
    output: list[Any] = [
        _thought(request_id, index, part.text)
        if isinstance(part, ReasoningPart)
        else _words(request_id, index, part.text, "completed")
        for index, part in enumerate(parts)
        # A request's answer holds no part of a call of the chat's tools: its calls are
        # its program's, below.
        if isinstance(part, TextPart | ReasoningPart)
    ]
    output.extend(
        _call(request_id, len(parts) + number, call, whole=True)
        for number, call in enumerate(calls)
    )
    return _Answering(request_id, created, model, request).response(
        status, _cut_short(output, status), counted, incomplete=incomplete
    )


# --- A response, streamed -------------------------------------------------------------


class OpenAIResponseLifecycleEvent(Described):
    """The response as it stands: at the stream's start, twice, and as its last event."""

    type: Literal[
        "response.created",
        "response.in_progress",
        "response.completed",
        "response.incomplete",
        "response.failed",
    ]
    """`response.created`, then `response.in_progress`, with the model's first piece,
    the response with nothing in it yet; last, once the request is recorded,
    `response.completed`, or `response.incomplete` for an answer that was cut, with the
    response whole; or `response.failed`, when something went wrong once the stream had
    begun, with the items that had ended and what went wrong, and nothing after it."""
    sequence_number: int
    """The event's place in the stream, from 0."""
    response: OpenAIResponse
    """The response as it stands."""


class OpenAIResponseOutputItemEvent(Described):
    """An item of the answer begins, or has ended: a run of the model's pieces of one
    kind, what it thought or its words, as the whole answer has an item for each; or a
    call of a function. An item ends before the next one begins."""

    type: Literal["response.output_item.added", "response.output_item.done"]
    """`response.output_item.added` when the item begins, with nothing in it yet, and
    `response.output_item.done` when it has ended, whole."""
    sequence_number: int
    """The event's place in the stream, from 0."""
    output_index: int
    """The item's place in the response's `output`, from 0, in the order the items
    begin."""
    item: OpenAIResponseOutputItem
    """The item, as it stands."""


OpenAIResponsePart = Annotated[
    OpenAIResponseOutputText | OpenAIResponseReasoningText, Field(discriminator="type")
]


class OpenAIResponseContentPartEvent(Described):
    """The one part of an item of words, or of a thought, begins, or is whole."""

    type: Literal["response.content_part.added", "response.content_part.done"]
    """`response.content_part.added` right after its item begins, the part empty, and
    `response.content_part.done` when the item ends, the part whole."""
    sequence_number: int
    """The event's place in the stream, from 0."""
    item_id: str
    """The id of the item the part is of."""
    output_index: int
    """The place of the item the part is of."""
    content_index: int
    """The part's place in its item: always 0."""
    part: OpenAIResponsePart
    """The part, as it stands."""


class OpenAIResponseTextDeltaEvent(Described):
    """The next piece of the model's words, in the item of words that is open."""

    type: Literal["response.output_text.delta"]
    """Always `response.output_text.delta`."""
    sequence_number: int
    """The event's place in the stream, from 0."""
    item_id: str
    """The id of the item the piece is of."""
    output_index: int
    """The place of the item the piece is of."""
    content_index: int
    """The place of the part the piece is of: always 0."""
    delta: str
    """The next of the model's words."""
    logprobs: list[Any]
    """Always empty: the chance of each token isn't given here."""


class OpenAIResponseTextDoneEvent(Described):
    """The words of an item, whole, once it ends."""

    type: Literal["response.output_text.done"]
    """Always `response.output_text.done`."""
    sequence_number: int
    """The event's place in the stream, from 0."""
    item_id: str
    """The id of the item."""
    output_index: int
    """The place of the item."""
    content_index: int
    """The place of the part: always 0."""
    text: str
    """The item's words, whole: its pieces joined."""
    logprobs: list[Any]
    """Always empty: the chance of each token isn't given here."""


class OpenAIResponseReasoningTextDeltaEvent(Described):
    """The next piece of what the model thinks, in the thought that is open."""

    type: Literal["response.reasoning_text.delta"]
    """Always `response.reasoning_text.delta`."""
    sequence_number: int
    """The event's place in the stream, from 0."""
    item_id: str
    """The id of the item the piece is of."""
    output_index: int
    """The place of the item the piece is of."""
    content_index: int
    """The place of the part the piece is of: always 0."""
    delta: str
    """The next of what the model thinks."""


class OpenAIResponseReasoningTextDoneEvent(Described):
    """What the model thought in an item, whole, once it ends."""

    type: Literal["response.reasoning_text.done"]
    """Always `response.reasoning_text.done`."""
    sequence_number: int
    """The event's place in the stream, from 0."""
    item_id: str
    """The id of the item."""
    output_index: int
    """The place of the item."""
    content_index: int
    """The place of the part: always 0."""
    text: str
    """The item's thought, whole: its pieces joined."""


class OpenAIResponseFunctionCallArgumentsDeltaEvent(Described):
    """The arguments of a call of a function, in its item: all of them, in one piece."""

    type: Literal["response.function_call_arguments.delta"]
    """Always `response.function_call_arguments.delta`."""
    sequence_number: int
    """The event's place in the stream, from 0."""
    item_id: str
    """The id of the call's item."""
    output_index: int
    """The place of the call's item."""
    delta: str
    """What the model called the function with, as JSON's compact text of an object,
    whole, since a call comes whole here, never in fragments, and `{}` for nothing."""


class OpenAIResponseFunctionCallArgumentsDoneEvent(Described):
    """The arguments of a call of a function, whole, right before its item ends."""

    type: Literal["response.function_call_arguments.done"]
    """Always `response.function_call_arguments.done`."""
    sequence_number: int
    """The event's place in the stream, from 0."""
    item_id: str
    """The id of the call's item."""
    output_index: int
    """The place of the call's item."""
    arguments: str
    """What the model called the function with, as JSON's compact text of an object."""


OpenAIResponseEvent = (
    OpenAIResponseLifecycleEvent
    | OpenAIResponseOutputItemEvent
    | OpenAIResponseContentPartEvent
    | OpenAIResponseTextDeltaEvent
    | OpenAIResponseTextDoneEvent
    | OpenAIResponseReasoningTextDeltaEvent
    | OpenAIResponseReasoningTextDoneEvent
    | OpenAIResponseFunctionCallArgumentsDeltaEvent
    | OpenAIResponseFunctionCallArgumentsDoneEvent
)
"""The events of a streamed response: those of the response, of its items, of their
parts, and of the pieces and arguments in them."""

type OpenAIResponseStreamEvent = Annotated[
    OpenAIResponseEvent,
    Field(
        discriminator="type",
        description="One event of a streamed response, as OpenAI's Responses API streams"
        " one: the JSON of its `data:` line, whose `type` names the event, as the `event:`"
        " line before it does, and whose `sequence_number` counts the stream's events from"
        " 0. `response.created` and `response.in_progress` come with the model's first"
        " piece; then, for each item of the answer, `response.output_item.added`, for"
        " words or a thought its part's `response.content_part.added`, a delta for each"
        " piece, and once it ends its text's `done`, `response.content_part.done` and"
        " `response.output_item.done`, or for a call of a function one delta with all of"
        " its arguments, `response.function_call_arguments.done` and"
        " `response.output_item.done`; then `response.completed`, or"
        " `response.incomplete` for an answer that was cut, once the answer is whole and"
        " counted. What goes wrong once the stream has begun is its last event,"
        " `response.failed`, and nothing comes after it.",
    ),
]
"""Any event of a streamed response, by its `type`, as the API's description says it."""

EVENT_SCHEMA = "#/components/schemas/OpenAIResponseStreamEvent"
"""Where the API's description has the schema of a streamed response's events. No route
answers with one as its model, so the framework would leave it out:
`actio.api.gateway.describe_streams` puts it there."""


@dataclass(slots=True)
class _Open:
    """The item of pieces that is open: its kind, its place, and its pieces so far."""

    kind: Kind
    index: int
    pieces: list[str] = field(default_factory=list)


class ResponseStream:
    """The events of one streamed response to `request`, called `request_id`, which came
    at `created`, written by the model called `model`. An item is a run of pieces of one
    kind: it begins with the first piece of its kind, and ends when a piece of the other
    kind, or a call of a function, comes, before that one's item begins, or when the
    answer has ended. So the stream's items of pieces are the whole answer's, one for each
    of its parts (`response`). A call of a function is an item of its own, begun, said
    whole and ended at once, in the order it was handed on. Every event counts on from
    the one before it, a failure's too (`failed`)."""

    def __init__(
        self,
        request_id: uuid.UUID,
        created: datetime,
        model: str,
        *,
        request: OpenAIResponseCreateRequest,
    ) -> None:
        self._asked = _Answering(request_id, created, model, request)
        self._request_id = request_id
        self._sequence = 0
        """The next event's place in the stream."""
        self._items: list[Any] = []
        """The items that have ended, in the order begun."""
        self._begun = 0
        """How many items have begun: the next one's place."""
        self._open: _Open | None = None
        """The item of pieces that is open, or `None`."""

    def begun(self) -> bytes:
        """The first two events: the response, with nothing in it yet."""
        begun = self._asked.response("in_progress", [], None)
        return self._lifecycle("response.created", begun) + self._lifecycle(
            "response.in_progress", begun
        )

    def handed(self, handed: Handed) -> Iterator[bytes]:
        """The events of one piece of the answer, as it was handed on: when it is the
        first of a run of its kind, the open item's end, if one is open, and its own
        item's begin, with its part's; then the piece. Or of one call of a function: the
        open item's end, if one is open, and the call's item, its begin with its arguments
        empty, its arguments whole in one delta and in their `done`, and its end."""
        match handed:
            case Called(call=call):
                yield from self._close("completed")
                index = self._begun
                self._begun += 1
                whole = _call(self._request_id, index, call, whole=True)
                yield self._item_event(
                    "response.output_item.added",
                    index,
                    _call(self._request_id, index, call, whole=False),
                )
                yield event(
                    OpenAIResponseFunctionCallArgumentsDeltaEvent(
                        type="response.function_call_arguments.delta",
                        sequence_number=self._next(),
                        item_id=whole.id,
                        output_index=index,
                        delta=whole.arguments,
                    )
                )
                yield event(
                    OpenAIResponseFunctionCallArgumentsDoneEvent(
                        type="response.function_call_arguments.done",
                        sequence_number=self._next(),
                        item_id=whole.id,
                        output_index=index,
                        arguments=whole.arguments,
                    )
                )
                yield self._item_event("response.output_item.done", index, whole)
                self._items.append(whole)
            case Piece(kind=kind, text=text):
                opened = self._open
                if opened is None or opened.kind != kind:
                    yield from self._close("completed")
                    # The item, empty, and its one part, empty.
                    opened = self._open = _Open(kind, self._begun)
                    self._begun += 1
                    yield self._item_event(
                        "response.output_item.added", opened.index, self._item(opened, None)
                    )
                    yield self._part_event("response.content_part.added", opened, "")
                opened.pieces.append(text)
                yield self._delta(opened, text)

    def ended(
        self, finish_reason: str | None, *, read: int, from_cache: int, written: int
    ) -> Iterator[bytes]:
        """The last events, once the request is recorded: the open item's end, if one is
        open, a message `incomplete` when the answer was cut, by the whole answer's rule;
        and the response whole, `response.completed`, or `response.incomplete` for an
        answer that was cut, with how it ended, from the words its ending is recorded with,
        and the tokens counted, of the `read`, those `from_cache`, and those `written`."""
        status, incomplete = _ended(finish_reason)
        yield from self._close("incomplete" if status == "incomplete" else "completed")
        whole = self._asked.response(
            status,
            list(self._items),
            usage(read=read, from_cache=from_cache, written=written),
            incomplete=incomplete,
        )
        if status == "incomplete":
            yield self._lifecycle("response.incomplete", whole)
        else:
            yield self._lifecycle("response.completed", whole)

    def failed(self, message: str, *, code: str | None) -> bytes:
        """What went wrong once the stream had begun, as its last event: the response,
        `failed`, with the items that had ended, none for the open one, no tokens counted,
        and the failure's words, `message`, and its `code`, or `server_error` for none."""
        error = OpenAIResponseError(code=SERVER_ERROR if code is None else code, message=message)
        failed = self._asked.response("failed", list(self._items), None, error=error)
        return self._lifecycle("response.failed", failed)

    def _close(self, status: Literal["completed", "incomplete"]) -> Iterator[bytes]:
        """The events that end the open item, if one is open: its text whole, its part
        whole, and the item whole, a message `status`."""
        opened = self._open
        if opened is None:
            return
        self._open = None
        text = "".join(opened.pieces)
        item_id = self._item(opened, None).id
        if opened.kind == "reasoning":
            yield event(
                OpenAIResponseReasoningTextDoneEvent(
                    type="response.reasoning_text.done",
                    sequence_number=self._next(),
                    item_id=item_id,
                    output_index=opened.index,
                    content_index=0,
                    text=text,
                )
            )
        else:
            yield event(
                OpenAIResponseTextDoneEvent(
                    type="response.output_text.done",
                    sequence_number=self._next(),
                    item_id=item_id,
                    output_index=opened.index,
                    content_index=0,
                    text=text,
                    logprobs=[],
                )
            )
        yield self._part_event("response.content_part.done", opened, text)
        whole = self._item(opened, text, status)
        yield self._item_event("response.output_item.done", opened.index, whole)
        self._items.append(whole)

    def _item(
        self,
        opened: _Open,
        text: str | None,
        status: Literal["completed", "incomplete"] = "completed",
    ) -> OpenAIResponseOutputMessage | OpenAIResponseReasoningItem:
        """The item of the run `opened`: with `text`, whole, or `None` as it begins."""
        if opened.kind == "reasoning":
            return _thought(self._request_id, opened.index, text)
        return _words(
            self._request_id, opened.index, text, "in_progress" if text is None else status
        )

    def _delta(self, opened: _Open, text: str) -> bytes:
        """One piece of the open item."""
        item_id = self._item(opened, None).id
        if opened.kind == "reasoning":
            return event(
                OpenAIResponseReasoningTextDeltaEvent(
                    type="response.reasoning_text.delta",
                    sequence_number=self._next(),
                    item_id=item_id,
                    output_index=opened.index,
                    content_index=0,
                    delta=text,
                )
            )
        return event(
            OpenAIResponseTextDeltaEvent(
                type="response.output_text.delta",
                sequence_number=self._next(),
                item_id=item_id,
                output_index=opened.index,
                content_index=0,
                delta=text,
                logprobs=[],
            )
        )

    def _part_event(
        self,
        kind: Literal["response.content_part.added", "response.content_part.done"],
        opened: _Open,
        text: str,
    ) -> bytes:
        """The one part of the item `opened`, with `text`."""
        part: OpenAIResponseOutputText | OpenAIResponseReasoningText = (
            OpenAIResponseReasoningText(type="reasoning_text", text=text)
            if opened.kind == "reasoning"
            else OpenAIResponseOutputText(type="output_text", text=text, annotations=[])
        )
        return event(
            OpenAIResponseContentPartEvent(
                type=kind,
                sequence_number=self._next(),
                item_id=self._item(opened, None).id,
                output_index=opened.index,
                content_index=0,
                part=part,
            )
        )

    def _item_event(
        self,
        kind: Literal["response.output_item.added", "response.output_item.done"],
        index: int,
        item: Any,
    ) -> bytes:
        return event(
            OpenAIResponseOutputItemEvent(
                type=kind, sequence_number=self._next(), output_index=index, item=item
            )
        )

    def _lifecycle(
        self,
        kind: Literal[
            "response.created",
            "response.in_progress",
            "response.completed",
            "response.incomplete",
            "response.failed",
        ],
        made: OpenAIResponse,
    ) -> bytes:
        return event(
            OpenAIResponseLifecycleEvent(type=kind, sequence_number=self._next(), response=made)
        )

    def _next(self) -> int:
        """The next event's place in the stream, taken."""
        taken = self._sequence
        self._sequence += 1
        return taken


def event(made: OpenAIResponseEvent) -> bytes:
    """One event of a streamed response, as a server-sent event: an `event:` line with
    its type, a `data:` line of compact JSON, its text as it is, and an empty line. A line
    break inside a text is escaped by JSON, so an event's data is always one line."""
    data = json.dumps(made.model_dump(mode="json"), separators=(",", ":"), ensure_ascii=False)
    return f"event: {made.type}\ndata: {data}\n\n".encode()
