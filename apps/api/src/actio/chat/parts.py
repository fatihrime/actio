"""What a message is made of: a list of parts, in the order they were produced.

A person's message is text. A model's answer can start with its reasoning, then the
text of the answer. Between them may stand its calls of the chat's tools, each a part of
its own, which says how the call stands (ADR 0068): asked for, run, or not run. Sources
will be a further kind of part.

The parts are stored as JSON, each with a `type`. The names follow the AI SDK's message
parts, which the web app renders, so turning a stored message into one the web app
understands is a matter of copying. But the stored form is Actio's own, checked by the
classes below: a new version of that library can change what travels to the browser
without touching what is in the database.
"""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class TextPart(BaseModel):
    """Text for the reader: a person's message, or a model's answer."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    type: Literal["text"] = "text"
    text: str


class ReasoningPart(BaseModel):
    """What a model thought before answering. Shown apart from the answer, and never
    sent back to a model as if it had been said."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    type: Literal["reasoning"] = "reasoning"
    text: str


class _ToolPart(BaseModel):
    """A model's call of one of the chat's tools, in the shape the AI SDK keeps a call of
    a tool it wasn't told of beforehand (`dynamic-tool`): its members, and no others, in
    the library's names. Nothing else of a call is kept: not what the model was told of
    its result, nor its signature, nor the model's own id for it."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
    )

    type: Literal["dynamic-tool"] = "dynamic-tool"
    tool_call_id: str = Field(alias="toolCallId")
    """Actio's own id for the call, unique within its answer: never the model's, which a
    model may give two calls of one answer alike."""
    tool_name: str = Field(alias="toolName")
    """The tool's name as the model wrote it, cut to 64 characters: a name no tool has
    among them."""


class CallingPart(_ToolPart):
    """A call that is asked for, and hasn't been run: what an answer holds while its tool
    runs. An answer that ended as its turn recorded it holds none: a call still waiting
    then is kept as one that didn't finish. Only an answer that was given up on, its
    process gone while the tool ran, keeps one."""

    state: Literal["input-available"] = "input-available"
    input: dict[str, Any]
    """The arguments the model gave, as they were kept: an empty object for arguments
    that couldn't be."""


class CalledPart(_ToolPart):
    """A call its tool ran: with what is shown of what it gave."""

    state: Literal["output-available"] = "output-available"
    input: dict[str, Any]
    output: dict[str, Any]
    """What is shown of what the tool gave: a small JSON object, never the text its model
    was told."""


class CallFailedPart(_ToolPart):
    """A call that wasn't run, or whose tool couldn't do what was asked: with the one
    sentence that says why, to a person."""

    state: Literal["output-error"] = "output-error"
    input: dict[str, Any]
    error_text: str = Field(alias="errorText")
    """Why, in a sentence for a person: the one its model was told, or one of its own
    where that one tells the model what to do next (`ToolError.shown`, ADR 0072), or "It
    didn't finish." for a call its turn ended before."""


type ToolPart = Annotated[CallingPart | CalledPart | CallFailedPart, Field(discriminator="state")]

type Part = Annotated[TextPart | ReasoningPart | ToolPart, Field(discriminator="type")]

_PARTS: TypeAdapter[list[Part]] = TypeAdapter(list[Part])


def to_stored(parts: list[Part]) -> list[dict[str, Any]]:
    """Parts as the plain JSON that goes into the database."""
    stored: list[dict[str, Any]] = _PARTS.dump_python(parts, mode="json")
    return stored


def from_stored(stored: list[dict[str, Any]]) -> list[Part]:
    """Parts read back from the database. Raises if a row holds something unknown."""
    return _PARTS.validate_python(stored)
