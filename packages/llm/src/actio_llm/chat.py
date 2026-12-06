"""The neutral chat format: what Actio asks a model, and what streams back.

Every provider adapter takes a `ChatRequest` and yields `StreamEvent`s, so the rest of
Actio never sees a provider's wire format. A stream is:

- any number of `TextDelta`, `ReasoningDelta` and `ToolCall` events, in the order the
  model produced them;
- then exactly one `Finish`, always last.

A failure raises an `LLMError` (see `actio_llm.errors`) instead of ending the stream.
Closing the stream early stops the model: wrap it in `contextlib.aclosing`.
"""

from collections.abc import AsyncGenerator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

# --- Messages ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ToolCall:
    """The model asks for a tool to be run. Part of an answer, and a stream event."""

    id: str
    name: str
    arguments: Mapping[str, Any] = field(hash=False)
    """The arguments as a parsed JSON object."""
    signature: str = ""
    """What the model's server gave with the call, to be sent back with it as it came,
    such as the Gemini API's thought signature: nothing here reads or changes it. Empty
    when the server gave none."""


@dataclass(frozen=True, slots=True)
class System:
    """Instructions that come before the conversation. A request may hold several,
    anywhere among its messages: a model's server is sent them as one, before the
    conversation (`as_sent`)."""

    content: str


@dataclass(frozen=True, slots=True)
class User:
    content: str


@dataclass(frozen=True, slots=True)
class Assistant:
    """An earlier answer of the model, sent back as history."""

    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    reasoning: str = ""
    """The thinking that led to `tool_calls`. Send it back only inside the same tool
    loop; in later turns it would just use up the context."""


@dataclass(frozen=True, slots=True)
class ToolResult:
    """What a tool returned for one `ToolCall`."""

    call_id: str
    name: str
    content: str


type Message = System | User | Assistant | ToolResult


def as_sent(messages: Sequence[Message]) -> list[Message]:
    """`messages` as a model's server is sent them: the request's instructions, every
    `System` wherever it stands, as one `System`, first, and every other message after
    it in its order, as it is. Without a `System`, the messages as they are.

    The one holds the instructions' contents in their order, each as it is, with a blank
    line between two. One of nothing but white space adds nothing beside another that
    has more, and is left out; when every one is blank, the first is the one, as it is.
    So a request with one `System` is sent it as it was written, and with it first,
    every message as it was.

    Why: a server may keep one place for instructions, as the Gemini API's
    OpenAI-compatible layer does, which reads the last of several and drops the others
    without a word; and a small model follows instructions that stand apart poorly (ADR
    0047). New messages: `messages` is left as it was."""
    instructions = [message for message in messages if isinstance(message, System)]
    if not instructions:
        return list(messages)
    said = [instruction.content for instruction in instructions if instruction.content.strip()]
    one = "\n\n".join(said) if said else instructions[0].content
    return [System(one), *(message for message in messages if not isinstance(message, System))]


# --- Request -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """A tool the model may call."""

    name: str
    description: str
    parameters: Mapping[str, Any] = field(hash=False)
    """The JSON Schema of the tool's arguments."""


@dataclass(frozen=True, slots=True)
class MustCall:
    """The model has to call a tool of the request's: the one called `tool`, or with
    `None` any of them, as it chooses."""

    tool: str | None = None


@dataclass(frozen=True, slots=True)
class ChatRequest:
    model: str
    """The model's name at the provider, such as `qwen3.5:4b`."""
    messages: Sequence[Message] = field(hash=False)
    tools: Sequence[ToolSpec] = field(default=(), hash=False)
    max_output_tokens: int | None = None
    """The most tokens the answer may have, reasoning included. `None`: the adapter's
    own bound, which is never more than the context window."""
    context_window: int | None = None
    """How many tokens the model may hold: the prompt plus the answer. `None`: the
    provider's default.

    Who enforces it depends on the provider. A local runtime that sizes the model's
    memory by it refuses a prompt that doesn't fit, and reloads the model when the size
    changes, so keep it the same for every request to a model. Other runtimes and the
    hosted providers ignore it: there it only caps the answer, and keeping the prompt
    inside it is the caller's job."""
    thinking: bool | str | None = None
    """`True` or `False` to turn reasoning on or off, or a level the model defines,
    such as `"low"`. `None`: the model's default."""
    temperature: float | None = None
    top_p: float | None = None
    seed: int | None = None
    stop: Sequence[str] = field(default=(), hash=False)
    """Strings that end the answer when the model writes them."""
    must_call: MustCall | None = None
    """That the model has to call one of `tools`, or the one it names. `None`: the
    model decides whether to call one. What a provider makes of it is its adapter's to
    say: a server whose API has no way to say it is told nothing, and its model may
    answer in words all the same."""

    def __post_init__(self) -> None:
        if not self.model:
            raise ValueError("a request needs a model")
        if not self.messages:
            raise ValueError("a request needs at least one message")
        for name in ("max_output_tokens", "context_window"):
            value = getattr(self, name)
            if value is not None and value < 1:
                raise ValueError(f"{name} must be at least 1, got {value}")
        # Never the names themselves: they are a program's own, and an error's text ends
        # up in a log.
        names = [tool.name for tool in self.tools]
        if len(set(names)) != len(names):
            raise ValueError(f"tool names must be unique, and {len(names)} tools have fewer")
        if self.must_call is not None:
            if not self.tools:
                raise ValueError("a call can be required only of a request that offers tools")
            if self.must_call.tool is not None and self.must_call.tool not in names:
                raise ValueError("the tool to call isn't one of the request's")


# --- Stream events -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TextDelta:
    """The next piece of the answer."""

    text: str


@dataclass(frozen=True, slots=True)
class ReasoningDelta:
    """The next piece of the model's thinking, which comes before its answer."""

    text: str


class FinishReason(StrEnum):
    STOP = "stop"
    """The model finished, or wrote a stop string."""
    LENGTH = "length"
    """The answer hit `max_output_tokens`, or filled the context window."""
    TOOL_CALLS = "tool_calls"
    """The model asked for tools: run them and send the results back."""
    CONTENT_FILTER = "content_filter"
    """The provider's own safety filter cut the answer."""


@dataclass(frozen=True, slots=True)
class Usage:
    """Tokens the request used, as the provider counted them."""

    input_tokens: int
    """The whole prompt, cached part included."""
    output_tokens: int
    """Everything the model generated: reasoning, answer and tool calls."""
    cached_input_tokens: int = 0
    """How many of `input_tokens` the provider served from its prompt cache."""


@dataclass(frozen=True, slots=True)
class Timings:
    """Where the time went, for providers that report it (local runtimes do)."""

    load_ms: int
    """Loading the model into memory. Large on a cold start, near zero when warm."""
    prompt_ms: int
    """Reading the prompt."""
    generation_ms: int
    """Writing the answer."""
    total_ms: int


@dataclass(frozen=True, slots=True)
class Finish:
    """The last event of every stream."""

    reason: FinishReason
    usage: Usage | None
    """`None` when the provider reported no token counts. Zeros would read as "free",
    so the caller must count the tokens itself."""
    timings: Timings | None = None
    first_piece_tokens: int | None = None
    """How many of `usage.output_tokens` the provider had counted when the first piece
    of the answer came, that piece's own tokens included: for a provider that counts on
    every piece as it writes, as the Gemini API's OpenAI-compatible layer does. A model
    that reasons before it sends anything has counted its thoughts by then. `None` when
    the first piece came with no count. As the provider said it: nothing here judges it.
    Not part of `usage`, which is what the request is charged by."""

    @property
    def tokens_per_second(self) -> float | None:
        """Generation speed, when the provider reported how long generation took."""
        if self.usage is None or self.timings is None or self.timings.generation_ms <= 0:
            return None
        return self.usage.output_tokens * 1000 / self.timings.generation_ms


type StreamEvent = TextDelta | ReasoningDelta | ToolCall | Finish


class ChatProvider(Protocol):
    """What every provider adapter offers."""

    def stream(self, request: ChatRequest) -> AsyncGenerator[StreamEvent]:
        """Send `request` and yield the model's answer as it is written."""
        ...


@runtime_checkable
class LoadsAhead(Protocol):
    """A provider whose server can be asked to load a model into memory before anything
    is asked of it, so that the first question doesn't wait for the load. Ollama's can;
    a server that speaks OpenAI's API has no such call.

    `isinstance(provider, LoadsAhead)` says whether a provider can."""

    async def load(self, model: str, *, context_window: int | None = None) -> None:
        """Have the server load `model`, as it will be asked with `context_window`, and
        return once the server says that it has."""
        ...
