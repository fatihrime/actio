"""Following a model's answer as it streams, running the tools it calls, and making sure
the turn gets recorded.

`answer` asks a model and hands on what it writes, as `Step`s: a part of the answer
opens, grows, closes; a call of a tool is asked for, and answered or not; the model is
asked again; before each request, at a model's gate, how many answers it waits behind;
and, before the first piece of an answer that another model than the turn's writes, which
one does, and why. It returns `Ended`, after the turn was written to the database, or was
found given up on or deleted meanwhile (`Ended.recorded`). Whatever happens on the way,
the turn doesn't stay `running`:

- the model finishes, with no call of a tool: `completed`, with the whole answer;
- the model is still writing when its server's time for a whole answer is over
  (`actio_llm.TookTooLongError`): `completed` too, with what it had written, and the
  reason `time_limit`, counted by guess. With nothing written in that request, the turn
  is `failed`, as `model_too_slow`: at its first request the models that stand in were
  asked already, and at a later one none stands in;
- the model fails: `failed`, with a short code for what went wrong, and whatever it
  had written until then;
- a model asked without tools calls one: `failed` too, with a code of its own,
  `tool_not_offered`, whether its provider refused the answer for it
  (`actio_llm.ToolUseFailedError`) or its client handed the call over
  (`ToolNotOfferedError`). A question's words alone can bring it about, so what the
  model wrote is counted all the same, by guess (`used`'s `counted_though_failed`);
- the turn is halted (`Halt`): `stopped`, when whoever asked stopped it, or
  `interrupted`, when the process is shutting down. Either way with what had arrived.
  Halting closes the connection to the model, which stops generating, and cancels a tool
  that runs.

**A turn whose request asks for tools** offers the chat's tools (`actio.chat.tools`) to
the models of its chain that can call them, and the turn is a loop (ADR 0068). One
*request* is one asking of a model. After a request's `Finish`, if its model called
tools in it, each call is run, in the order made, one after another, at most
`CALLS_AT_ONCE` of them, each given `RUN_FOR_AT_MOST` and what its model was given in
that request, by the messages it was asked with and the addresses its branch's earlier
answers' tools gave (`actio.chat.given.Given`, ADR 0074), which `read_page` reads an
address by; then the model is asked again,
with that request's messages, an `Assistant` of what it wrote in it, its calls as they
came, signatures included, and one `ToolResult` for each call, by the model's own id
and name. And so on until a request ends with no call, `STEPS_AT_MOST` requests at the
most: the last is asked without tools, and told so, by its instructions' last paragraph
(`context.NO_MORE_TOOLS`) and by a line after the last result (`LAST_CALL`), and a call
in it fails the turn as `too_many_steps`. The first request walks the chain; every
later one asks the model that
answered the first, alone, through its gate and its counted client again, asked once
more for a failure that may be gone in a moment, as a walk of one link does: no model
stands in in the middle of a loop, and its failure is the turn's. A call is a part of the
answer (`actio.chat.parts`), said when its event comes and when it has run; what a tool
gave or raised is what its model is told, made storable and cut at `TOLD_AT_MOST`, and
a call that wasn't run tells it why: a tool the chat hasn't got, arguments that can't be
kept, one call too many, a tool too slow, a tool that failed. The call's part keeps, and
the stream says, why in the words a person is shown, which say nothing of what a
sentence tells the model to do next (ADR 0072). A call still waiting when the turn ends
is `output-error`, "It didn't finish.", in what is kept and in what is streamed. Its
provider's refusal of an answer for its use of tools, where the request offered them,
fails the turn as `tool_call_failed`; the usage limit reached before a later request, as
`usage_limit`: both counted all the same.

What the calls of a request gave is fitted to what its model's room has left before the
next request is made (`_fitted`, ADR 0068, revision of 2026-12-14): `ANSWER_ROOM` is kept
for the answer, and what stands before the results, by the request before's own count,
or else by Actio's guess at the next request without them; of what is left the results
may take `ROOM_BY_GUESS`, by Actio's guess at each. A short one is told whole; the longer
ones share the rest, each one cut ending in `ROOM_CUT`, and one given too little is told
`NO_ROOM` in its place. A guess never refuses a request: the model is asked again
whatever the room. Either cut of a result, at `TOLD_AT_MOST` or to its share, leaves
every block of what a site wrote closed, and the line after them told (`_closed`, ADR
0073).

However it ends, a turn that got some of the model's answer says when the first piece
came, by the clock it is given: what the person waited for the first word, from the
moment they asked, the wait at the gate below included (`Ending.first_word_at`). And it
says which model wrote that answer (`Ending.answered_by`). A completed one of one
request says too how many of its tokens the model's server had counted by that first
piece, where the server counts as it writes and the count can be right
(`Ending.first_word_tokens`): a model that reasons before it sends anything has counted
its thoughts by then, and how fast it wrote after its first piece is told from what came
after (ADR 0015, revision "how fast a model wrote is counted from its first piece on").
Its counts and its times are those of its last request, which finished: what the window
held when the answer ended. Of one of several requests it says too what its first
request read, where that count can be right (`Ending.first_input_tokens`): what the
conversation takes of the window after it is reckoned from that, since the calls and
what they gave don't go back with the next question.

Nobody has to be listening. A turn runs apart from the request that started it
(`actio.chat.running`), and a reader who leaves ends nothing. So while a turn runs, it
says every few seconds that it is alive, saves what it has written so far, and renews
the holds on its credits: see `_beat`.

A model's server that writes only so many answers at once has a gate in front of it
(`actio.catalog.Gate`). A turn waits there, running like any other, and the model is
asked only once the turn has passed: so the client's patience for the first word starts
when the server is free. It waits as the answer of the account that asked it, and a
place that comes free goes to the account that has had the least (ADR 0023, revision
"a place that comes free goes to the account that has had the least"). While it waits,
it hands on how many answers have to end before it starts, as the gate tells it, and
then that its turn has come (`Waits`, ADR 0023, revision "a turn says that it waits,
and behind how many answers"). The turn gives its place back as soon as the model's
stream is closed, however it ended, and waits again for each later request.

A turn asks the model it names, and when that one can't answer, the models that stand in
for it, one after the other, each behind its own gate (`actio.catalog.Catalog.chain`):
but only before the first word, or thought, was handed on (`actio_llm.Walk`, ADR 0028).
A model whose failure may be gone in a moment, a connection that failed at once or a
server that asked to wait two seconds at most, is asked once more first, keeping its
place at its gate (ADR 0028, revision of 2026-11-25). A model that failed gives its
place at its gate back before the next one's is waited at. Whoever answers, the turn is
the asked model's: its name, and the credits held at its price. Its record names the
model that answered all the same, whichever ending it is recorded with (ADR 0028,
revision "a turn says which model answered, and the page says so"), and, where that is
another than the one asked, says why that one didn't write the answer
(`Ending.passed_over`): its own failure, where it was tried before the one that answered,
and otherwise why it wasn't asked first. Whoever reads along is told both from that
model's first piece on (`StandsIn`, ADR 0028, revision "a turn says why its model didn't
answer, and the page says so from the stand-in's first piece on"). The log says which
model was asked once more, which failed and was passed over, and which answered in
another's place, never what an error said.

A model whose provider's plan limits what this installation sends to it has a budget,
and what each request to it takes is counted there, a second try's too, without ever
failing the answer (`actio.catalog.counted`, ADR 0030). And each try of a model is
recorded in its breaker, which says whether it keeps failing, and a wait its provider
names is noted, which counts as its budget spent until it is over: the order the turn
asks its models in was decided from those when it started
(`actio.catalog.asked_through`, ADR 0030, ADR 0031).

Recording a turn also settles what it cost. Credits were held for its first request
before it started, and are held for each later one before it is asked
(`actio.usage.limits`). What each request used goes into the usage ledger, a row each,
in the transaction that records the turn's outcome, and only then are the counters
told: see `_record`.

Nothing here knows about HTTP, or about the format a browser reads: `actio.api.turns`
turns the steps into that.
"""

import asyncio
import logging
import math
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from fractions import Fraction
from functools import partial
from typing import Any, Literal

import anyio
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from actio.catalog import Gate, OfferedModel, Sent, asked_through
from actio.chat import context, turns
from actio.chat.given import Given
from actio.chat.parts import (
    CalledPart,
    CallFailedPart,
    CallingPart,
    Part,
    ReasoningPart,
    TextPart,
)
from actio.chat.tools import WRITTEN_BY_A_SITE, Tool, Toolbox, ToolError
from actio.chat.turns import Ending
from actio.core import blocks
from actio.core.budget import Budgets
from actio.core.text import storable, storable_json
from actio.usage.limits import (
    Account,
    LimitReachedError,
    Reserved,
    UsageLimits,
    UsageUnavailableError,
    can_be_recorded,
)
from actio_llm import (
    Assistant,
    ChatRequest,
    ContextOverflowError,
    Finish,
    FinishReason,
    Link,
    LLMError,
    Message,
    ModelNotFoundError,
    ProviderError,
    ProviderUnavailableError,
    ReasoningDelta,
    RequestRejectedError,
    StreamEvent,
    StreamInterruptedError,
    TextDelta,
    Timings,
    TookTooLongError,
    ToolCall,
    ToolResult,
    ToolSpec,
    ToolUseFailedError,
    Usage,
    Walk,
    call_tokens,
    prompt_tokens,
    signature_tokens,
    tokens_in,
)
from actio_quota import UsageWarning

logger = logging.getLogger(__name__)

type Kind = Literal["reasoning", "text"]

TOOL_NOT_OFFERED = "tool_not_offered"
"""The code a turn fails with when a model asked without tools called one: its provider
refused the answer for it (`actio_llm.ToolUseFailedError`), or its client handed the
call over (`ToolNotOfferedError`). A turn's alone, decided in `answer`: `code_for` never
gives it, so that a request of the developer gateway's, which may offer tools, answers
both as `model_error`, in that code's words (ADR 0037, revisions of 2026-12-03). A
question's words alone can bring it about: what the model wrote for it is counted all
the same, as it is for that request."""

TOOL_CALL_FAILED = "tool_call_failed"
"""The code a turn fails with when its request offered the chat's tools, and its model's
provider refused the answer for its use of them (`actio_llm.ToolUseFailedError`), as
Groq's refuses a call its tool's schema doesn't take. Counted all the same."""

TOO_MANY_STEPS = "too_many_steps"
"""The code a turn fails with when its model called a tool in its last request
(`STEPS_AT_MOST`), which is asked without tools, or its provider refused that request's
answer for its use of tools. Counted all the same."""

USAGE_LIMIT = "usage_limit"
"""The code a turn fails with when the credits for one of its later requests don't fit
what its account's plan has left (`actio.usage.limits.LimitReachedError`). Counted all
the same: its requests before ran."""

EXPLANATIONS = {
    "model_unavailable": "The model's server can't be reached, or is too busy. Try again in a moment.",
    "model_missing": "The model isn't on its server.",
    "context_overflow": (
        "This conversation has become too long for the model. "
        "Start a new one, or ask again in fewer words."
    ),
    "model_refused": "The model's server refused the request.",
    "answer_interrupted": (
        "The answer broke off: nothing more of it came from the model's server. "
        "Try again in a moment."
    ),
    "model_too_slow": "The model took too long, and wrote no answer.",
    "model_error": "The model's server failed.",
    TOOL_NOT_OFFERED: (
        "The model tried to use a tool, such as a web search, which it wasn't offered for this"
        " answer. Try again, or ask in other words."
    ),
    TOOL_CALL_FAILED: (
        "The model tried to use a tool, and its server refused the call. "
        "Try again, or ask in other words."
    ),
    TOO_MANY_STEPS: (
        "The model kept using tools and didn't get to an answer. Try again, or ask in other words."
    ),
    USAGE_LIMIT: "You reached your usage limit while this answer was being written.",
    "internal_error": "Something went wrong while the answer was being written.",
}
"""What went wrong in a failed turn: the code that is stored, and what to tell a person."""

COUNTED = "What the model wrote was counted against your usage."
"""Said after a failed turn's explanation when the turn was counted all the same, and
cost credits: a turn whose model called a tool it wasn't offered and wrote something
(`TOOL_NOT_OFFERED`), and one of the chat's tools that failed so (`TOOL_CALL_FAILED`,
`TOO_MANY_STEPS`, `USAGE_LIMIT`). Not of a model that costs nothing, whose turn is
counted for no credits: nothing was taken from the usage."""

STEPS_AT_MOST = 5
"""How many requests a turn asks of its model at the most: the last of them is asked
without tools, and told so (`LAST_CALL`, `context.NO_MORE_TOOLS`), so that the model
has to answer in words (ADR 0068)."""

CALLS_AT_ONCE = 4
"""How many calls of one request are run at the most: a later one is not, and its
model is told so (`TOO_MANY_AT_ONCE`)."""

RUN_FOR_AT_MOST = timedelta(seconds=20)
"""How long a tool is given to run. After that it is cancelled, and its model is told
`TOO_SLOW`."""

TOLD_AT_MOST = 8_000
"""How many characters of what a tool gave its model is told at the most: a longer
result is cut there, and a last line says so (`CUT`). A result of blocks cut there may
pass it by the closing line of the block the cut fell in, and by the line after its last
block, `tools.WRITTEN_BY_A_SITE` with its blank line, where the cut took that line
(`_told`): a block is never left open, nor a site's words without the line."""

NAMED_AT_MOST = 64
"""How many characters of a tool's name, as a model wrote it, a call's part keeps."""

NO_SUCH_TOOL = "No tool is called that here."
"""What a model is told of a call of a tool the chat hasn't got."""

UNREADABLE = "The call's arguments couldn't be read."
"""What a model is told of a call whose arguments can't be kept (`storable_json`)."""

TOO_MANY_AT_ONCE = (
    f"Too many calls at once: this one wasn't run. Call at most {CALLS_AT_ONCE} tools at a time."
)
"""What a model is told of a call after the first `CALLS_AT_ONCE` of one request."""

TOO_MANY_AT_ONCE_SHOWN = "Too many calls at once: this one wasn't run."
"""What a person is shown of the same call: `TOO_MANY_AT_ONCE` without the words that tell
the model how to call (ADR 0072). Every other sentence of a call that wasn't run is shown
as it is told."""

TOO_SLOW = "The tool took too long, and was stopped."
"""What a model is told of a call whose tool ran past `RUN_FOR_AT_MOST`."""

TOOL_FAILED = "The tool failed."
"""What a model is told of a call whose tool raised anything but its own `ToolError`."""

UNFINISHED = "It didn't finish."
"""What a call's part says when its turn ended before the call was run, or while it ran."""

CUT = "[The result was longer, and was cut here.]"
"""The last line of what a model is told of a result longer than `TOLD_AT_MOST`."""

ANSWER_ROOM = 1_024
"""How many tokens of its model's room a later request keeps free for its answer, when
what the calls before it gave is fitted to the room (`_room_for_results`): or a quarter of
the room, where that is less. Of the shipped model's answers after a tool's result, 215
with reasoning off, the median was 80 tokens, the ninth tenth 219 and the longest 610;
with reasoning on, of 7, the longest was 285 (ADR 0068, revision of 2026-12-14)."""

ROOM_BY_GUESS = Fraction(4, 5)
"""What share of the room that is left for them, the answer's kept, the results of a
request's calls may take together by Actio's guess at each one's text
(`actio_llm.tokens_in`): a fifth is kept back for how far the guess is from a server's
count. Over 135 later requests of the shipped model, after pages in English, Turkish and
Japanese, its server's count grew by 0.80 to 1.20 times what the guess grew by, the
median 0.92: 1.20 for a page of python.org, 1.13 to 1.15 for Turkish Wikipedia's."""

TOLD_AT_LEAST = 100
"""A result of this many tokens or fewer, by Actio's guess, is told whole whatever the
room: so a tool's sentence, the time, and each sentence of a call that wasn't run always
reach the model. And a longer one is told a part of itself only from a share of the room
this large: given less, it is told `NO_ROOM`."""

ROOM_CUT = (
    "[The rest of this result was left out: this conversation has no room left for it. If"
    " what was asked isn't in the part above, say that it wasn't read.]"
)
"""The last line of a result cut to its share of the room, after a blank line. Measured
on the shipped model with four pages in English read in one request, each cut to its
share and two made-up codes planted in each, one near its start and one near its end: 3
of 3 answers named the four first codes, said of each closing one that it wasn't read,
and made none up; with four in Turkish, the one answer of three that read the pages did
the same (ADR 0068, revision of 2026-12-14)."""

NO_ROOM = (
    "Nothing of this result could be told: this conversation is too long, and has no room"
    " left for it. Don't guess at what it would have said. Tell the person that there is no"
    " room left here, and to ask again in a new conversation."
)
"""What a model is told in the place of a result whose share of the room is less than
`TOLD_AT_LEAST`, whole. Measured on the shipped model with a page asked for after a long
conversation: 8 of 8 answers said that the conversation has no room and to start a new
one, and none guessed. With a first wording, "This result was left out: this
conversation has no room left for it. Say that it couldn't be read here, and that a new
conversation would have room.", 7 of 12 said so, 2 guessed at what the page held and 3
refused in other words (ADR 0068, revision of 2026-12-14)."""

LAST_CALL = (
    "[This was the last call of a tool in this turn. No more can be made, whatever a result"
    " above says about calling again. Answer now, in words, from what the tools gave: say"
    " what you found and what you couldn't find.]"
)
"""The last line of what a model is told of the last call of a turn's fourth request,
after a blank line: the request that follows is the turn's last (`STEPS_AT_MOST`), and
offers no tools. With the paragraph its instructions then end with
(`actio.chat.context.NO_MORE_TOOLS`), the two as they were measured: change one only
with such a measurement (ADR 0068, revision "a turn's last request is told that it is
the last").

Measured by asking that last request alone, after four requests of turns that three
cloud models had made of the chat's three tools, 16 such turns. A call there, or an
answer with no words, fails the turn or leaves it empty: as the request was before, the
Gemini API's Flash-Lite did so in 7 of 14, Groq's `gpt-oss-20b` in 4 of 10, its
`gpt-oss-120b`, reasoning, in 3 of 3, and the shipped model in 2 of 31; told the
paragraph and this line, in 3 of 24, 1 of 8, 0 of 4 and 0 of 31. "Whatever a result
above says" is for a page's own last line, which says how to read on: of the four
turns whose results held one, told the paragraph and a line without those words,
Flash-Lite called or wrote nothing in 4 of 8 and the 20b in 2 of 4; told this line, in
3 of 12 and 1 of 8, and the 120b in 0 of 4. And "from what the tools gave" stands where
a first line said "from what you have": told that one alone, the shipped model left its
results for what it knows in 3 of 16 answers."""


class ToolNotOfferedError(ProviderError):
    """The model's client handed over a call of a tool, and the model was offered none:
    a turn's model asked without tools, and a request of the developer gateway's may offer
    none, by its model's own request. Its model's failure, which `answer` and
    `actio.chat.relay` each raise where they read the model's events, with the words
    `Answer.take` says it in. `tokens` is Actio's guess at the call, as it came
    (`actio_llm.call_tokens`), which is what is counted of it, as a call the gateway drops
    is. Nothing else of the call is kept, so one whose arguments JSON can't write, or that
    can't be stored, fails nothing more.

    A turn fails for it with a code of its own (`TOOL_NOT_OFFERED`), and a gateway's
    request as `model_error` (`code_for`): each is counted for what its model wrote."""

    def __init__(self, call: ToolCall) -> None:
        super().__init__("the model asked for a tool, and none was offered to it")
        self.tokens = call_tokens(call)
        """Actio's guess at the call, its name and its arguments' text."""


class TooManyStepsError(ProviderError):
    """The model called a tool in a turn's last request (`STEPS_AT_MOST`), which is asked
    without tools: its failure, `TOO_MANY_STEPS`, raised where the call comes, and counted
    as `ToolNotOfferedError` is, by the call's guess (`tokens`) and nothing else of it."""

    def __init__(self, call: ToolCall) -> None:
        super().__init__("the model asked for a tool in its last request, which offers none")
        self.tokens = call_tokens(call)
        """Actio's guess at the call, its name and its arguments' text."""


def code_for(error: LLMError) -> str:
    """The code a model call's failure is stored under. Never `TOOL_NOT_OFFERED`, which
    a turn decides itself: a provider's refusal for its use of tools, and a call by a
    model offered none, are `model_error` here, as the developer gateway answers them."""
    match error:
        case ContextOverflowError():
            return "context_overflow"
        case ModelNotFoundError():
            return "model_missing"
        case RequestRejectedError():
            return "model_refused"
        case ProviderUnavailableError():
            return "model_unavailable"
        case TookTooLongError():
            return "model_too_slow"
        case StreamInterruptedError():
            return "answer_interrupted"
        case _:
            return "model_error"


def reason_for(finish: Finish, usage: Usage | None, *, context_window: int | None) -> str:
    """The reason a completed turn is recorded with, from the model's last event, the
    counts the turn keeps (`usage`) and the window its request went out with.

    A model's server says `length` for two limits: the one on a single answer's size,
    and the end of the context window. Only the counts tell them apart. At its own
    limit an answer has written what it was allowed, far from the window's end; at the
    window's end what was read and written together is the window. So `length` with
    the two counts together at the window, or past it as a server that counts oddly
    may say, is `context_window`. Otherwise the model's own reason, `length` too when
    the server counted nothing. See ADR 0014, revision "a turn says which limit its
    answer reached"."""
    reason = finish.reason
    if (
        reason is FinishReason.LENGTH
        and usage is not None
        and context_window is not None
        and usage.input_tokens + usage.output_tokens >= context_window
    ):
        return "context_window"
    return reason.value


# --- What an answer does, step by step ------------------------------------------------


@dataclass(frozen=True, slots=True)
class Opened:
    """A new part of the answer begins: reasoning, or text."""

    kind: Kind
    number: int
    """The part's place in the answer, from 0, across all its requests."""


@dataclass(frozen=True, slots=True)
class Wrote:
    """The next piece of the part that is open."""

    kind: Kind
    number: int
    text: str


@dataclass(frozen=True, slots=True)
class Closed:
    """The open part is complete."""

    kind: Kind
    number: int


@dataclass(frozen=True, slots=True)
class Waits:
    """The turn waits at a model's gate, and `behind` answers have to end before it
    starts. 0: its turn has come. Only a turn that waited says it, at each gate it waited
    at, for each request."""

    behind: int


@dataclass(frozen=True, slots=True)
class StandsIn:
    """A model asked in the place of the turn's has begun to answer: said once, before
    what it wrote first, and only in a turn that another model than its own answers. Both
    members are what the turn is recorded with. The route reads it, to say them in the
    turn's stream while the answer arrives (`actio.api.turns`); a channel takes it for
    nothing, as it does every step but the words (`actio.channels.replies`)."""

    answered_by: str
    """That model's name in the catalog."""
    passed_over: str | None
    """Why the turn's own model doesn't answer (`Ending.passed_over`)."""


@dataclass(frozen=True, slots=True)
class CallAsked:
    """The model called a tool: a part of the answer of its own, which waits to be run."""

    id: str
    """Actio's own id for the call's part, unique within the answer."""
    name: str
    """The tool's name as the model wrote it, made storable and cut (`NAMED_AT_MOST`)."""
    input: dict[str, Any] = field(hash=False)
    """Its arguments, made storable, or an empty object for arguments that can't be."""


@dataclass(frozen=True, slots=True)
class CallAnswered:
    """A call's tool ran: `output` is what is shown of what it gave."""

    id: str
    output: dict[str, Any] = field(hash=False)


@dataclass(frozen=True, slots=True)
class CallFailed:
    """A call wasn't run, or its tool couldn't do what was asked: `said` says why, in the
    words a person is shown, which may be fewer than its model was told (ADR 0072)."""

    id: str
    said: str


@dataclass(frozen=True, slots=True)
class AskedAgain:
    """The request before is over, and the model is asked again with what its calls
    gave."""


@dataclass(frozen=True, slots=True)
class Ended:
    """The turn is over, and its outcome was written, or found to have no place."""

    ending: Ending
    """How the turn ended, as its process saw it."""
    at: datetime
    """When it was recorded: the turn's `finished_at`, and its answer's `created_at`."""
    recorded: turns.Recorded
    """What became of the outcome (`turns.finish`). `recorded`: `ending` is the turn's
    record. `left`: the turn had been given up on meanwhile, and its record is what
    giving up wrote, not `ending`. `gone`: its conversation was deleted meanwhile, and
    nothing of it is left to record anything in."""
    credits: int | None = None
    """What the turn cost its account, every request of it together. `None`: nothing,
    and nothing was written to the usage ledger."""
    warnings: tuple[UsageWarning, ...] = ()
    """The shares of a usage window, such as 75 percent of the session, that this turn
    was the first to pass."""
    answer_id: uuid.UUID | None = None
    """The id its answer is kept under, which isn't the one its readers were told when a
    message took that one meanwhile (`turns.finish`). `None`: no answer was written."""


type Written = Opened | Wrote | Closed
"""What an answer's text does: a part opens, grows, closes."""

type Called = CallAsked | CallAnswered | CallFailed
"""What a call of a tool does: it is asked for, then answered or not."""

type Step = Written | Waits | StandsIn | Called | AskedAgain
"""What a turn hands on to its readers, in order."""


@dataclass(slots=True)
class _Pieces:
    """A part of reasoning or text that is being written, by its pieces."""

    kind: Kind
    number: int
    pieces: list[str] = field(default_factory=list)


type _Entry = _Pieces | CallingPart | CalledPart | CallFailedPart


class Answer:
    """Collects a model's answer while it streams, and says what each event adds.

    Pieces of the same kind that follow each other are one part. When the kind changes,
    the open part closes and a new one opens: reasoning first, then the text, as most
    models write; or back and forth, as some do. A call of a tool closes the open part,
    and is a part of its own (`call`), which its run changes (`answered`, `failed`). The
    answer goes on across a turn's requests: `next_request` begins another, whose parts
    are numbered after the others.
    """

    def __init__(self) -> None:
        self._parts: list[_Entry] = []
        self._writing: _Pieces | None = None
        """The part that is open."""
        self._begun = 0
        """Where the request under way began, among the parts."""
        self.finish: Finish | None = None
        """The model's last event in the request under way, once it has come."""

    def take(self, event: StreamEvent) -> list[Written]:
        """Add one event from the model, and return the steps it amounts to. A call of
        a tool is no event of this: whoever reads the model's events takes it first."""
        match event:
            case TextDelta(text=text):
                return self._write("text", text)
            case ReasoningDelta(text=text):
                return self._write("reasoning", text)
            case Finish():
                self.finish = event
                return self.close()
            case _:
                raise ProviderError("the model asked for a tool, and none was offered to it")

    def close(self) -> list[Written]:
        """Close the open part, if there is one."""
        if self._writing is None:
            return []
        closed = Closed(self._writing.kind, self._writing.number)
        self._writing = None
        return [closed]

    def call(self, name: str, given: dict[str, Any]) -> list[Step]:
        """Add a call of a tool, called `name` with `given`, both as they are kept: the
        open part closes first. Returns the steps it amounts to, the call's last, which
        names its part by Actio's own id, made of its place."""
        steps: list[Step] = [*self.close()]
        number = len(self._parts)
        part = CallingPart(tool_call_id=f"call-{number}", tool_name=name, input=given)
        self._parts.append(part)
        steps.append(CallAsked(part.tool_call_id, name, given))
        return steps

    def answered(self, call_id: str, output: dict[str, Any]) -> CallAnswered:
        """The call `call_id` was run: `output` is what is shown of what its tool gave."""
        place, part = self._calling(call_id)
        self._parts[place] = CalledPart(
            tool_call_id=call_id, tool_name=part.tool_name, input=part.input, output=output
        )
        return CallAnswered(call_id, output)

    def failed(self, call_id: str, said: str) -> CallFailed:
        """The call `call_id` wasn't run, or its tool couldn't do what was asked: `said`
        says why, in the words a person is shown, which the part keeps."""
        place, part = self._calling(call_id)
        self._parts[place] = CallFailedPart(
            tool_call_id=call_id, tool_name=part.tool_name, input=part.input, error_text=said
        )
        return CallFailed(call_id, said)

    def unfinished(self) -> list[CallFailed]:
        """Each call that is still waiting to be run, or running, ended as one that
        didn't finish (`UNFINISHED`): for a turn that ends."""
        waiting = [entry for entry in self._parts if isinstance(entry, CallingPart)]
        return [self.failed(part.tool_call_id, UNFINISHED) for part in waiting]

    def next_request(self) -> None:
        """Begin the answer's next request: its parts come after those of the ones
        before, and it has no last event yet."""
        self.close()
        self.finish = None
        self._begun = len(self._parts)

    @property
    def parts(self) -> list[Part]:
        """What has been written so far, as the parts of a message."""
        made: list[Part] = []
        for entry in self._parts:
            if isinstance(entry, _Pieces):
                text = "".join(entry.pieces)
                made.append(
                    TextPart(text=text) if entry.kind == "text" else ReasoningPart(text=text)
                )
            else:
                made.append(entry)
        return made

    @property
    def written(self) -> list[Part]:
        """The parts of the request under way."""
        return self.parts[self._begun :]

    def _calling(self, call_id: str) -> tuple[int, CallingPart]:
        """The place and the part of a call that waits to be run, by its id."""
        for place, entry in enumerate(self._parts):
            if isinstance(entry, CallingPart) and entry.tool_call_id == call_id:
                return place, entry
        raise KeyError(call_id)

    def _write(self, kind: Kind, text: str) -> list[Written]:
        if not text:
            return []
        # Before a reader is shown it: what is streamed is what is stored. A character
        # that can't be stored would keep the whole answer from being recorded.
        text = storable(text)
        steps: list[Written] = []
        if self._writing is None or self._writing.kind != kind:
            steps += self.close()
            self._writing = _Pieces(kind, len(self._parts))
            self._parts.append(self._writing)
            steps.append(Opened(kind, self._writing.number))
        self._writing.pieces.append(text)
        steps.append(Wrote(kind, self._writing.number, text))
        return steps


# --- Running a turn -------------------------------------------------------------------


class Halt:
    """The way to end one turn before its model has finished.

    Two things end a turn early: whoever asked stops it, or the process that writes it
    is shutting down. Either calls the turn's `Halt`, from any task. The model's stream
    is closed at whatever it was waiting for, or the tool that runs is cancelled, and
    the turn is recorded with what had arrived: as `stopped`, or as `interrupted`.
    """

    def __init__(self) -> None:
        self.scope = anyio.CancelScope()
        """What a halt cancels: `answer` waits for the model, and for a tool, inside it."""
        self.reason: Literal["stopped", "interrupted"] | None = None
        """Why the turn was halted, once it was."""

    def __call__(self, reason: Literal["stopped", "interrupted"]) -> None:
        """Halt the turn. The first reason given is the one recorded: a turn that was
        stopped stays stopped when the process shuts down a moment later."""
        if self.reason is None:
            self.reason = reason
            self.scope.cancel()


@dataclass(frozen=True, slots=True)
class Asking:
    """A model a turn asks, and the request it is asked with: with the model's own name
    on its server, window and limits, and the chat's tools when it is offered them."""

    offered: OfferedModel
    request: ChatRequest


@dataclass(frozen=True, slots=True)
class Tooled:
    """What a turn whose models may be offered the chat's tools needs to run their calls
    and to ask its model again (ADR 0068)."""

    toolbox: Toolbox
    """The tools on offer, which a call is run by, by its name."""
    account: Account
    """Whose credits each later request holds, by the account's plan."""
    longest: int
    """The asked model's longest answer: what each later request holds credits for."""
    new_id: Callable[[], uuid.UUID]
    """Where each later request's reservation takes its id: the maker the turn was begun
    with (`actio.chat.starting`), a route's, so that a test knows it."""
    earlier: tuple[str, ...]
    """The addresses the earlier answers of the turn's branch keep of their calls
    (`actio.chat.context.earlier_addresses`): what its model was given beside each request's
    messages, which nothing of a call goes back in (ADR 0074)."""


@dataclass(slots=True)
class _Request:
    """One request of a turn, and what it is counted by when the turn ends."""

    reserved: Reserved
    """The credits held for it, at its own guess at its prompt."""
    begun: int
    """Where its parts begin among the answer's."""
    calls: list[ToolCall] = field(default_factory=list)
    """The model's calls in it, as they came."""
    finish: Finish | None = None
    """Its model's last event, once it came."""
    kept: Usage | None = None
    """What its model's server counted of it, said with its last event, unless that
    can't be right (`believed`): judged once, when that event came, so that a count that
    can't be right is said in the log once. What the next request's results are fitted
    by (`_room_for_results`), what a turn of several requests' figure of the window is
    reckoned from (`Ending.first_input_tokens`), and what it is counted by when the turn
    ends (`_counted_as`). `None` before that event, and where it said no count, or one
    that can't be right."""
    dropped_tokens: int = 0
    """The guess at a call its model made that is no part of the answer: a call by a model
    asked without tools, or in the turn's last request."""
    sent: Sent = field(default_factory=Sent)
    """The model it is with, once one was asked: what it costs when it is stopped before
    its model wrote anything goes by it (`used`)."""


async def answer(
    chain: Sequence[Asking],
    *,
    model: str,
    account: uuid.UUID,
    conversation_id: uuid.UUID,
    turn_id: uuid.UUID,
    answer_id: uuid.UUID,
    open_session: async_sessionmaker[AsyncSession],
    clock: Callable[[], datetime],
    usage: UsageLimits,
    reserved: Reserved,
    budgets: Budgets,
    tokens: int,
    emit: Callable[[Step], Awaitable[None]],
    halt: Halt,
    on_beat: Callable[[], Awaitable[None]] | None = None,
    ask_for_title: bool = False,
    tooled: Tooled | None = None,
    passed_over: str | None = None,
) -> Ended:
    """Ask the models of `chain`, in order, until one answers, hand its answer to `emit`
    step by step, run the tools it calls and ask it again, and record the turn at the
    end.

    `chain` holds the models that can be asked now: the one the turn names, `model`,
    when it is ready, and those that stand in for it, each with its own request, which
    offers the chat's tools to a model that is offered them. A later one is asked only
    when the one before it failed before anything of its answer was handed on, and was
    asked once more first when its failure could be gone in a moment. When every one of
    them failed, the turn records the error `actio_llm.Walk` raises.

    `passed_over` says why `model` isn't the first of `chain`, by the turn's start
    (`actio.catalog.why_not_first`), and `None` when it is. Where another model answers,
    the turn's record says why its own didn't (`Ending.passed_over`), and so does the
    step that model's answer begins with (`StandsIn`): `passed_over`, or, where `model`
    was tried here too and failed before its first word, the code of that failure
    (`code_for`), whatever had held it back.

    When the model that answered was offered tools, in its request, and calls them
    (`tooled`, whose toolbox runs them): after the request's `Finish` each call is run,
    with what its model was given in the request, `tooled.earlier` among it, and the
    model is asked again, alone, with what they gave, fitted to what its room has
    left (`_fitted`), until a request ends without a call, `STEPS_AT_MOST` requests at
    the most, the last without tools, its instructions ending with
    `context.NO_MORE_TOOLS` and its last result with `LAST_CALL`, for which the results
    are fitted to that much less. Each later request holds credits of its own before
    it is asked (`Tooled`), under an id from `tooled.new_id`, at its own guess at its
    prompt as that model reads it, which its budget is counted by too, and goes out with
    the room for its answer that its hold gives. A model asked without tools that calls
    one fails the turn (`TOOL_NOT_OFFERED`), as without `tooled`.

    Each model is asked through a client that records each try of it in its breaker,
    notes a wait its provider names, and, for a model that has a budget, counts in
    `budgets` what each of its requests takes, from `tokens`, the guess at the prompt
    that the turn was started with, and for a later request from its own, each by
    `clock` (`actio.catalog.asked_through`, ADR 0030, ADR 0031).

    The turn was started before (`turns.ask`), and `reserved` holds the credits its first
    request may cost. This writes its outcome, and what each request used, in a
    transaction of its own, from `open_session`. It returns once that is done: whoever is
    told that the turn has ended can rely on the answer being stored, and counted.
    `ask_for_title`, that a model is named for titles, goes to `turns.finish` with it.

    When a model's server is busy with other answers, the turn first waits at its gate,
    saying all the while that it is alive: as the answer of `account`, the id of the
    account that asked it, at the gate of each model it asks, for each request.
    Meanwhile it hands on, as `Waits`, how many answers have to end before it starts,
    each time that changes, and `Waits(0)` once its turn has come: only at a gate it
    waited at.

    `halt` ends it early: while it waits for a gate, for its model or for a tool. A step
    that has come is handed on whole. `on_beat` is called with every beat, after the
    turn has said that it is alive: for whatever else has to be kept while the turn
    runs. Neither it nor `emit` may raise.
    """
    collected = Answer()
    ending: Ending | None = None
    # When the first piece of the answer was taken: noted once, before it is handed on.
    first_word: datetime | None = None
    # Whether the model's failure is one a question's words can bring about, and the turn
    # is counted all the same (`used`).
    counted_though_failed = False
    # Every request asked, the first one's credits held where the turn was begun
    # (`actio.chat.starting`), and each later one's here: the beat renews each hold, and
    # the record counts each request.
    asked = [_Request(reserved, begun=0)]
    holds = [reserved]
    # The model that answered: the link of the first request's walk that handed something
    # on, and then the link of each later request.
    answering: Link | None = None
    # The request a walk's failure is of when nothing was handed on: the chain's last
    # model's, whose failure the walk raises when no other is in `FOR_NOW`, and a later
    # request's own.
    failing: ChatRequest = chain[-1].request
    by_name = {asking.offered.name: asking for asking in chain}
    # Why the turn's own model doesn't write the answer, where another does: what held it
    # back at the start, until it is tried here itself and fails.
    why = passed_over

    def on_failed(failed: Link, error: LLMError, later: Link | None) -> None:
        # Of the first request's walk, the one the turn's own model may be tried in. That
        # failure happened last, and is why, whatever had held the model back before. It
        # is settled before another model answers: a walk never goes back to a model.
        nonlocal why
        if failed.name == model:
            why = code_for(error)
        _passed_over(turn_id, failed, error, later, several=len(chain) > 1)

    # Each model is asked only once the turn has passed its gate, and gives its place
    # back as soon as its last try's stream is closed: before the next one's gate is
    # waited at.
    walk = Walk(
        [
            Link(
                asking.offered.name,
                asked_through(asking.offered, budgets, tokens, clock, asked[0].sent),
                asking.request,
                _through(asking.offered.gate, account, turn_id, clock, emit),
            )
            for asking in chain
        ],
        on_failed=on_failed,
        on_again=partial(_asked_again, turn_id),
    )
    beats = asyncio.create_task(
        _beat(open_session, turn_id, answer_id, collected, clock, usage, holds, on_beat)
    )
    refused: Ending | None = None

    async def hand_on(steps: Sequence[Step]) -> None:
        # Only waiting can be halted. A step that has come is handed on whole, so what
        # readers were shown is what gets stored.
        for step in steps:
            with anyio.CancelScope(shield=True):
                await emit(step)

    try:
        with halt.scope:
            while True:
                request = asked[-1]
                async with aclosing(walk.stream()) as events:
                    async for event in events:
                        # When this event was taken, where something is handed on before
                        # its own steps: a first word's moment is its event's, and never
                        # that of what its readers were written first.
                        taken: datetime | None = None
                        if walk.answered is not None:
                            begins = answering is None
                            answering = walk.answered
                            if begins and answering.name != model:
                                # Before anything the model wrote: whoever reads along
                                # knows whose answer arrives from its first piece on.
                                taken = clock()
                                await hand_on([StandsIn(answering.name, why)])
                        if isinstance(event, ToolCall):
                            offering = tooled is not None and _offers_tools(walk, failing)
                            if not offering and len(asked) == STEPS_AT_MOST:
                                raise TooManyStepsError(event)
                            if not offering:
                                # Asked without tools: a call is its model's failure, of a
                                # kind of its own, which the turn counts by the call's guess.
                                raise ToolNotOfferedError(event)
                            request.calls.append(event)
                            await hand_on(collected.call(*_kept_call(event)))
                            continue
                        steps = collected.take(event)
                        if collected.finish is not None:
                            # Its last event has come: the request has finished, whatever
                            # comes while its stream is closed, a halt among it.
                            request.finish = collected.finish
                            # Its count, judged once: one that can't be right is said once.
                            request.kept = believed(
                                request.finish.usage,
                                collected.written,
                                request.reserved,
                                f"turn {turn_id}",
                                calls=request.calls,
                            )
                        if first_word is None and any(isinstance(step, Wrote) for step in steps):
                            first_word = clock() if taken is None else taken
                        await hand_on(steps)
                if request.finish is None or not request.calls:
                    break  # answered; or a stream that ended without its last event: below
                assert tooled is not None  # noqa: S101 - a call is kept only when tools were offered
                assert answering is not None  # noqa: S101 - a call is something handed on
                # What the model was given in the request it made its calls in: the
                # messages of the link that answered, never the next request's, and what
                # the branch's earlier turns' tools gave.
                given = Given.in_messages(answering.request.messages, earlier=tooled.earlier)
                results = await _run_calls(
                    request, collected, tooled.toolbox, given, clock, turn_id, hand_on
                )
                # The model that answered, asked again, alone, with what its calls gave,
                # fitted to what its room has left.
                offered = by_name[answering.name].offered
                # The turn's last request offers no tools, and is told so twice: by its
                # instructions' last paragraph, and by a line after the last result.
                closes = len(asked) + 1 == STEPS_AT_MOST
                tools = () if closes else answering.request.tools
                earlier = answering.request.messages
                before: list[Message] = [
                    *(context.told_no_more(earlier) if closes else earlier),
                    _wrote(collected.written, request.calls),
                ]
                room = _room_for_results(offered, request.kept, before, tools)
                if closes:
                    fitted = _told_it_was_the_last(
                        _fit(results, max(0, room - tokens_in(f"\n\n{LAST_CALL}")), turn_id)
                    )
                else:
                    fitted = _fit(results, room, turn_id)
                messages: list[Message] = [*before, *fitted]
                guess = offered.reads(prompt_tokens(messages, tools), signature_tokens(messages))
                held = await _held_again(open_session, usage, tooled, model, guess, clock, turn_id)
                if not isinstance(held, Reserved):
                    refused = Ending(
                        "failed", collected.parts, error=held, first_word_at=first_word
                    )
                    counted_though_failed = held == USAGE_LIMIT
                    break
                holds.append(held)
                asked.append(_Request(held, begun=len(collected.parts)))
                collected.next_request()
                await hand_on([AskedAgain()])
                failing = replace(
                    answering.request,
                    messages=messages,
                    tools=tools,
                    # No more than its own hold, as the first request.
                    max_output_tokens=min(offered.max_output_tokens, held.max_output_tokens),
                )
                walk = Walk(
                    [
                        Link(
                            offered.name,
                            asked_through(offered, budgets, guess, clock, asked[-1].sent),
                            failing,
                            _through(offered.gate, account, turn_id, clock, emit),
                        )
                    ],
                    on_failed=partial(_passed_over, turn_id, several=False),
                    on_again=partial(_asked_again, turn_id),
                )
        last = asked[-1]
        if refused is not None:
            ending = refused
        elif last.finish is not None and not last.calls:
            # A request that finished without a call is the answer, though the turn was
            # halted while its stream was closed: a stop after the last word stops nothing.
            kept = last.kept
            ending = Ending(
                "completed",
                collected.parts,
                finish_reason=reason_for(
                    last.finish,
                    kept,
                    # The window of the request that was answered: a stand-in's is its own.
                    context_window=None if answering is None else answering.request.context_window,
                ),
                usage=kept,
                timings=_kept(last.finish.timings, turn_id),
                # Of a turn that asked again, whose counts are its last request's, which
                # read the calls and what they gave: what the window's figure is of.
                first_input_tokens=_first_read(asked),
                first_word_at=first_word,
                # Of its first piece, which a turn of several requests had in its first:
                # what its server had counted then says nothing of its last request.
                first_word_tokens=_first_word_tokens(
                    last.finish.first_piece_tokens, kept, first_word, turn_id
                )
                if len(asked) == 1
                else None,
            )
        elif halt.reason is not None:
            closing: list[Step] = [*collected.close(), *collected.unfinished()]
            ending = Ending(halt.reason, collected.parts, first_word_at=first_word)
            await hand_on(closing)
        else:
            raise StreamInterruptedError("the model's answer ended without saying why")
    except LLMError as error:
        request = asked[-1]
        wrote = bool(collected.written) or bool(request.calls)
        if isinstance(error, TookTooLongError) and wrote:
            # Its model was still writing when its server's time for a whole answer was
            # over: an answer that reached a limit, as one at its longest does, and is
            # paid for, by guess, since a stream that is closed sends no count. Never a
            # failure, which costs nothing: anyone can ask for a long answer on purpose.
            logger.warning(
                "turn %s: model %s was still writing when its server's time for an answer "
                "was over, and the answer stops here",
                turn_id,
                model if answering is None else answering.name,
            )
            closing = [*collected.close(), *collected.unfinished()]
            ending = Ending(
                "completed", collected.parts, finish_reason="time_limit", first_word_at=first_word
            )
        else:
            # A model that called a tool, or whose provider refused its answer for it: the
            # turn's own codes, decided here and never by `code_for`, which the gateway
            # answers by too. All of them a question's words can bring about.
            failed_as, counted_though_failed = _failed_as(
                error, walk, failing, last=len(asked) == STEPS_AT_MOST
            )
            if isinstance(error, ToolNotOfferedError | TooManyStepsError):
                request.dropped_tokens = error.tokens
            # Its kind, never its text: that can quote what the model had written, or
            # what its server said of the request (ADR 0008, revision of 2026-11-23).
            logger.warning(
                "turn %s: the model failed (%s), recorded as %s",
                turn_id,
                type(error).__name__,
                failed_as,
            )
            closing = [*collected.close(), *collected.unfinished()]
            ending = Ending("failed", collected.parts, error=failed_as, first_word_at=first_word)
        await hand_on(closing)
    except Exception:
        collected.unfinished()
        ending = Ending("failed", collected.parts, error="internal_error", first_word_at=first_word)
        raise
    except BaseException:
        # Cancelled from outside, without a `Halt`: the process is going down faster
        # than it could say so.
        collected.unfinished()
        ending = Ending("interrupted", collected.parts, first_word_at=first_word)
        raise
    finally:
        beats.cancel()
        answered_by = None if answering is None else answering.name
        in_its_place = answered_by is not None and answered_by != model
        if in_its_place:
            logger.warning("turn %s: model %s answered in place of %s", turn_id, answered_by, model)
        if ending is not None:
            # Whatever ended it, its record names the model whose answer it holds: the
            # one that handed something on, if one did. And where that isn't the turn's
            # own, why that one didn't write it.
            # And, of a turn that asked again, whether its last request's hold left its
            # answer less room: the request its reason for stopping is of.
            ending = replace(
                ending,
                answered_by=answered_by,
                passed_over=why if in_its_place else None,
                capped_by_usage=asked[-1].reserved.capped if len(asked) > 1 else None,
            )
            # Shielded: if this task is being cancelled, an unshielded write would be
            # cancelled with it, leaving the turn `running`.
            finished = clock()
            with anyio.CancelScope(shield=True):
                await asyncio.wait({beats})  # so that no beat is written after the outcome
                recorded, kept_as, credits, warnings = await _record(
                    open_session,
                    conversation_id,
                    turn_id,
                    ending,
                    answer_id,
                    finished,
                    usage,
                    _counted_as(asked, collected.parts, ending),
                    ask_for_title=ask_for_title,
                    counted_though_failed=counted_though_failed,
                )
    return Ended(ending, finished, recorded, credits, warnings, kept_as)


def _offers_tools(walk: Walk, failing: ChatRequest) -> bool:
    """Whether the request a call, or a refusal, came in offered tools: the request of
    the model that answered, or, when nothing was handed on, `failing`, the request the
    walk's failure is of."""
    request = walk.answered.request if walk.answered is not None else failing
    return bool(request.tools)


def _failed_as(
    error: LLMError, walk: Walk, failing: ChatRequest, *, last: bool
) -> tuple[str, bool]:
    """The code a turn's model's failure is recorded under, and whether the turn is
    counted all the same: a call or a refusal for its use of tools, which a question's
    words alone can bring about. Every other failure is `code_for`'s, and free.

    - a call where none was offered: `TOOL_NOT_OFFERED`; in the turn's last request,
      which offers none, `TOO_MANY_STEPS`;
    - its provider's refusal for its use of tools, where its request offered them:
      `TOOL_CALL_FAILED`; in the last request, `TOO_MANY_STEPS`; where the turn offered
      none, `TOOL_NOT_OFFERED`."""
    if isinstance(error, TooManyStepsError):
        return TOO_MANY_STEPS, True
    if isinstance(error, ToolNotOfferedError):
        return TOOL_NOT_OFFERED, True
    if isinstance(error, ToolUseFailedError):
        if last:
            return TOO_MANY_STEPS, True
        if _offers_tools(walk, failing):
            return TOOL_CALL_FAILED, True
        return TOOL_NOT_OFFERED, True
    return code_for(error), False


def _kept_call(call: ToolCall) -> tuple[str, dict[str, Any]]:
    """What a call's part keeps of it: the tool's name as the model wrote it, made
    storable and cut at `NAMED_AT_MOST`, and its arguments made storable, or an empty
    object when they can't be (`storable_json`)."""
    return storable(call.name)[:NAMED_AT_MOST], _readable(call) or {}


def _readable(call: ToolCall) -> dict[str, Any] | None:
    """A call's arguments, made storable at every level, or `None` when they can't be: a
    number JSON's text can't write, or more levels than are looked through."""
    try:
        made: dict[str, Any] = storable_json(dict(call.arguments))
    except ValueError:  # a `TooDeepError` too
        return None
    return made


def _sent_back(call: ToolCall) -> ToolCall:
    """A call as it goes back to its model, in the next request's messages: as it came,
    its id, its name and its signature, made storable, so that the request can be
    written, and its arguments too, or none where they can't be."""
    return ToolCall(
        storable(call.id), storable(call.name), _readable(call) or {}, storable(call.signature)
    )


def _wrote(written: Sequence[Part], calls: Sequence[ToolCall]) -> Assistant:
    """What a model wrote in a request, as it goes back to it in the next: its words, its
    calls as they came and its reasoning."""
    text = "".join(part.text for part in written if isinstance(part, TextPart))
    thought = "".join(part.text for part in written if isinstance(part, ReasoningPart))
    return Assistant(text, tuple(_sent_back(call) for call in calls), thought)


async def _run_calls(
    request: _Request,
    collected: Answer,
    toolbox: Toolbox,
    given: Given,
    clock: Callable[[], datetime],
    turn_id: uuid.UUID,
    hand_on: Callable[[Sequence[Step]], Awaitable[None]],
) -> list[ToolResult]:
    """Run the calls of `request`, in the order made, one after another, each with what
    its model was `given` in that request, made once of the messages it was asked with
    and the addresses earlier turns' tools gave, and say how each ended, in its part and
    to the readers, in the words a person is shown. Returns what the model is told of
    each, by its own id and name, in that order: for a call that wasn't run, the same
    sentence, but for one too many (`TOO_MANY_AT_ONCE`, shown as
    `TOO_MANY_AT_ONCE_SHOWN`). Each tool's run can be halted: the call stays waiting, and
    the turn ends."""
    numbers = [
        part.tool_call_id
        for part in collected.written
        if isinstance(part, CallingPart | CalledPart | CallFailedPart)
    ]
    results: list[ToolResult] = []
    for place, (call, call_id) in enumerate(zip(request.calls, numbers, strict=True)):
        arguments = _readable(call)
        tool = toolbox.get(call.name)
        step: CallAnswered | CallFailed
        if place >= CALLS_AT_ONCE:
            told, step = TOO_MANY_AT_ONCE, collected.failed(call_id, TOO_MANY_AT_ONCE_SHOWN)
        elif arguments is None:
            told, step = UNREADABLE, collected.failed(call_id, UNREADABLE)
        elif tool is None:
            told, step = NO_SUCH_TOOL, collected.failed(call_id, NO_SUCH_TOOL)
        else:
            told, step = await _run(tool, arguments, given, call_id, collected, clock, turn_id)
        await hand_on([step])
        sent = _sent_back(call)
        results.append(ToolResult(sent.id, sent.name, told))
    return results


async def _run(
    tool: Tool,
    arguments: dict[str, Any],
    given: Given,
    call_id: str,
    collected: Answer,
    clock: Callable[[], datetime],
    turn_id: uuid.UUID,
) -> tuple[str, CallAnswered | CallFailed]:
    """Run one call's tool with its arguments and what its model was `given`, given
    `RUN_FOR_AT_MOST`, at the moment it starts, and say how it ended in the call's part:
    what its model is told, and the step. A tool's own error tells the model what it says
    (`ToolError.said`), and the part keeps, and the step streams, what a person is shown
    of it (`ToolError.shown`), each made storable and cut as a result is. A cancellation,
    a halt's among them, passes through as it came."""
    try:
        with anyio.move_on_after(RUN_FOR_AT_MOST.total_seconds()) as timed:
            ran = await tool.run(arguments, now=clock(), given=given)
        if timed.cancelled_caught:
            return TOO_SLOW, collected.failed(call_id, TOO_SLOW)
        told = _told(ran.told)
        shown: dict[str, Any] = storable_json(dict(ran.shown))
    except ToolError as error:
        return _told(error.said), collected.failed(call_id, _told(error.shown))
    # Whatever else a tool raises is its failure, which the model is told of: never a
    # mistake that ends the turn.
    except Exception as error:  # noqa: BLE001
        # Actio's own name for the tool, and the error's kind: never its text.
        logger.warning(
            "turn %s: tool %s failed (%s), and its model is told so",
            turn_id,
            tool.spec.name,
            type(error).__name__,
        )
        return TOOL_FAILED, collected.failed(call_id, TOOL_FAILED)
    return told, collected.answered(call_id, shown)


def _told(text: str) -> str:
    """What a model is told of a result: made storable, and cut at `TOLD_AT_MOST`
    characters, those kept with every block closed and the line after a result's blocks
    (`_closed`), with a last line that says so (`CUT`)."""
    text = storable(text)
    if len(text) <= TOLD_AT_MOST:
        return text
    return f"{_closed(text[:TOLD_AT_MOST])}\n{CUT}"


_CLOSING = re.compile(rf"^</(?:{'|'.join(blocks.BLOCKS)})>$", re.MULTILINE)
"""A block's closing line (`actio.core.blocks.block`). No text inside a block holds one
(`blocks.enclosable`)."""

_CLOSING_AT_MOST = max(tokens_in(f"\n</{name}>") for name in blocks.BLOCKS)
"""Actio's guess at the longest closing line of a block, with its line break: what
`blocks.closed` may add to what a cut kept."""


def _closed(kept: str) -> str:
    """The first characters a cut kept of a result, as its model is told them: every
    block closed (`blocks.closed`), so that the cut's own line, and `LAST_CALL` after it,
    never read as a site's words. And a result of blocks keeps the line after them: where
    the characters, once closed, hold a block and don't hold `WRITTEN_BY_A_SITE` whole
    after their last closing line, whatever stands after that line is taken off, so that
    half a line of Actio's own is never told, and a blank line and the line are added.
    It is looked for after the last closing line alone: a page's own text may hold the
    same words, which don't count. The line is what keeps the shipped model from
    following a page's orders, and four pages read in one request are each cut to their
    share of the room: it must not be the first thing a cut takes (ADR 0073)."""
    kept = blocks.closed(kept)
    closings = [closing.end() for closing in _CLOSING.finditer(kept)]
    if not closings or WRITTEN_BY_A_SITE in kept[closings[-1] :]:
        return kept
    return f"{kept[: closings[-1]]}\n\n{WRITTEN_BY_A_SITE}"


def _room_for_results(
    offered: OfferedModel,
    kept: Usage | None,
    before: Sequence[Message],
    tools: Sequence[ToolSpec],
) -> int:
    """How many tokens, by Actio's guess, the results of a request's calls may take
    together in the next request to `offered`, the model that answered: `ROOM_BY_GUESS`
    of what is left of its room (`OfferedModel.room`) once `ANSWER_ROOM` is kept for the
    answer, or a quarter of the room where that is less, and what the next request holds
    before them; in whole tokens, and none where nothing or less is left.

    What it holds before them is what the request before read and wrote together, by its
    server's count, `kept`, where its last event came with one that can be right: the
    server's own count holds what Actio's guess misses most, the tools' descriptions as
    the model's template writes them. Otherwise Actio's guess at the next request
    without them: `before`, its messages before them, the last of which is what the
    model wrote, with `tools`, those it offers, as `offered` reads it."""
    answer = min(ANSWER_ROOM, offered.room // 4)
    if kept is not None:
        holds = kept.input_tokens + kept.output_tokens
    else:
        holds = offered.reads(prompt_tokens(before, tools), signature_tokens(before))
    return max(0, math.floor((offered.room - answer - holds) * ROOM_BY_GUESS))


def _fit(results: Sequence[ToolResult], room: int, turn_id: uuid.UUID) -> list[ToolResult]:
    """What a request's calls gave, fitted to `room` (`_fitted`), with a warning when
    anything was cut or left out: numbers alone, never a word of a result."""
    fitted = _fitted(results, room)
    changed = [after for before, after in zip(results, fitted, strict=True) if after != before]
    left_out = sum(1 for after in changed if after.content == NO_ROOM)
    if changed:
        logger.warning(
            "turn %s: the results of %d calls were fitted to the %d tokens its model's room"
            " had left for them: %d cut, %d left out",
            turn_id,
            len(results),
            room,
            len(changed) - left_out,
            left_out,
        )
    return fitted


def _told_it_was_the_last(results: Sequence[ToolResult]) -> list[ToolResult]:
    """`results`, fitted, as the turn's last request is told them: the last of them ends
    with `LAST_CALL`, after a blank line, whatever it holds, a result cut or left out
    among it; the others as they are. What a call's part keeps doesn't change."""
    *others, last = results
    return [*others, replace(last, content=f"{last.content}\n\n{LAST_CALL}")]


def _fitted(results: Sequence[ToolResult], room: int) -> list[ToolResult]:
    """`results`, each as its model is told it in the next request, fitted to `room`
    tokens by Actio's guess at each one's text (`actio_llm.tokens_in`), in the calls'
    order and each by its call's id and name: the longer ones that are told take no more
    than the room the short ones leave. The short ones, and each `NO_ROOM`, are told
    whatever the room, so that all of them together can pass it. Pure: it awaits nothing,
    and raises nothing.

    - **All of them within `room`:** each as it is.
    - **A short one,** `TOLD_AT_LEAST` tokens or fewer, is told whole whatever the room,
      and taken off what the longer ones may share.
    - **The longer ones share what is left, equally,** the smallest first: each in turn
      gets the lesser of its own size and an equal part of what is still left among
      those not yet given, in the calls' order where two are alike, so that what one
      doesn't need goes to those that need more. One whose share is its whole size is
      told whole.
    - **One cut** is its first characters, the most whose guess is within its share less
      the guess at `ROOM_CUT`, and at what closing its blocks adds, every block closed
      and the line after its blocks kept (`_closed`), a blank line and `ROOM_CUT`
      (`_cut`).
    - **One whose share is under `TOLD_AT_LEAST`** is told nothing of itself: `NO_ROOM`,
      whole.

    Whatever the room, none, or less than none, there is one result a call: a guess
    never refuses a request, and where its server then does, the turn fails as any whose
    request was too large."""
    sizes = [tokens_in(result.content) for result in results]
    if sum(sizes) <= room:
        return list(results)
    longer = [at for at, size in enumerate(sizes) if size > TOLD_AT_LEAST]
    left = room - sum(size for size in sizes if size <= TOLD_AT_LEAST)
    shares: dict[int, int] = {}
    # A stable sort: two alike stay in the calls' order.
    for given, at in enumerate(sorted(longer, key=lambda at: sizes[at])):
        shares[at] = min(sizes[at], max(left, 0) // (len(longer) - given))
        left -= shares[at]
    fitted: list[ToolResult] = []
    for at, result in enumerate(results):
        share = shares.get(at, sizes[at])
        if share == sizes[at]:
            fitted.append(result)
        elif share < TOLD_AT_LEAST:
            fitted.append(replace(result, content=NO_ROOM))
        else:
            fitted.append(replace(result, content=_cut(result.content, share)))
    return fitted


def _cut(text: str, share: int) -> str:
    """`text` cut to `share` tokens by Actio's guess: its first characters, the most whose
    guess is within `share` less the guess at `ROOM_CUT`, then, as its model is told them
    (`_closed`), a blank line and `ROOM_CUT`. For a result of blocks, less the guess at
    the longest closing line with its line break and at `WRITTEN_BY_A_SITE` with its
    blank line too, which `_closed` may add: so that neither takes the result past its
    share. A result without a block is cut as before them, to the character. Found by
    halving, since the guess never shrinks as a text grows: as a page's cut is found
    (`actio.chat.tools`), by bounds of its own."""
    within = share - tokens_in(ROOM_CUT)
    if _CLOSING.search(text):
        within -= _CLOSING_AT_MOST + tokens_in(f"\n\n{WRITTEN_BY_A_SITE}")
    kept, past = 0, len(text)
    while past - kept > 1:
        middle = (kept + past) // 2
        if tokens_in(text[:middle]) <= within:
            kept = middle
        else:
            past = middle
    return f"{_closed(text[:kept])}\n\n{ROOM_CUT}"


def _first_read(asked: Sequence[_Request]) -> int | None:
    """What the first of a turn's requests read, by its server's count where that can be
    right, for a turn that asked its model again (`Ending.first_input_tokens`): `None`
    for a turn of one request, and where its first count wasn't kept."""
    first = asked[0].kept
    if len(asked) == 1 or first is None:
        return None
    return first.input_tokens


async def _held_again(
    open_session: async_sessionmaker[AsyncSession],
    usage: UsageLimits,
    tooled: Tooled,
    model: str,
    guess: int,
    clock: Callable[[], datetime],
    turn_id: uuid.UUID,
) -> Reserved | str:
    """The credits held for a turn's next request, under an id of their own, for the
    asked model, `model`, at its price, up to its longest answer, for a prompt of about
    `guess` tokens; or, when they can't be, the code the turn fails with: `USAGE_LIMIT`
    when they don't fit what the plan has left, and `internal_error` when Valkey doesn't
    answer, with a warning. Shielded: holding is no waiting a halt ends. The session is
    read only when the account's counters have to be rebuilt from the ledger."""
    try:
        with anyio.CancelScope(shield=True):
            async with open_session() as db:
                held = await usage.reserve(
                    db,
                    tooled.account,
                    tooled.new_id(),
                    key_id=None,  # a session asked: a turn names no API key
                    model=model,
                    prompt_tokens=guess,
                    max_output_tokens=tooled.longest,
                    hold_for=turns.STALE_AFTER,
                    now=clock(),
                )
    except LimitReachedError:
        return USAGE_LIMIT
    except UsageUnavailableError:
        logger.warning(
            "turn %s: the credits for its model's next request couldn't be held, Valkey"
            " not answering, and it ends here",
            turn_id,
        )
        return "internal_error"
    return held


@asynccontextmanager
async def _through(
    gate: Gate | None,
    account: uuid.UUID,
    turn_id: uuid.UUID,
    clock: Callable[[], datetime],
    emit: Callable[[Step], Awaitable[None]],
) -> AsyncIterator[None]:
    """Wait until the model's server has room for the answer, as `account`'s, and keep
    its place there until the end of the block. Without a gate, the server is asked at
    once.

    While it waits, it hands on to `emit` how many answers have to end before it starts,
    as the gate tells it (`_Told`), and once it has passed, `Waits(0)`, if it handed on
    a number: before its model is asked. A turn that passed at once hands on nothing, and
    one that was stopped, or ended by a shutdown, while it waited hands on no 0. Either
    way nothing of it is handed on after the block has begun, or it has left.

    A turn that had to wait says so in the log, with how long: whether it got its turn,
    or was stopped, or ended by a shutdown, while it waited."""
    if gate is None:
        yield
        return
    came = clock() if gate.full else None
    told = _Told(emit, turn_id)
    passed = False
    try:
        async with gate.passing(account, told.placed):
            passed = True
            if came is not None:
                _waited(turn_id, came, clock)
            # Only waiting can be halted: a step that has come is handed on whole.
            with anyio.CancelScope(shield=True):
                if await told.over():
                    await emit(Waits(0))
            yield
    finally:
        if not passed:
            if came is not None:
                _waited(turn_id, came, clock, ", and didn't get its turn")
            with anyio.CancelScope(shield=True):
                await told.over()


class _Told:
    """What the gate tells a turn that waits there, handed on to its readers, in order.

    The gate tells it in a step that awaits nothing (`placed`), and a step is handed on
    by awaiting `emit`. So a task of the turn's own, started by the first number, hands
    them on, one at a time: each the newest number noted by then, so a number that a
    newer one overtook before it could be handed on is skipped. A turn that passes at
    once is told nothing, and starts no task."""

    def __init__(self, emit: Callable[[Step], Awaitable[None]], turn_id: uuid.UUID) -> None:
        self._emit = emit
        self._name = f"waits-{turn_id}"
        self._newest: int | None = None
        """The number noted and not handed on yet."""
        self._noted = asyncio.Event()
        self._over = False
        self._said = False
        """Whether a number was handed on."""
        self._task: asyncio.Task[None] | None = None

    def placed(self, behind: int) -> None:
        """What the gate says: `behind` answers have to end before this one starts.
        Awaits nothing. The gate says nothing once the turn has passed or left its
        line, which is before `over`."""
        self._newest = behind
        self._noted.set()
        if self._task is None:
            self._task = asyncio.create_task(self._hand_on(), name=self._name)

    async def _hand_on(self) -> None:
        while not self._over:
            if self._newest is None:
                self._noted.clear()
                await self._noted.wait()
                continue
            behind, self._newest = self._newest, None
            await self._emit(Waits(behind))
            self._said = True

    async def over(self) -> bool:
        """Hand on nothing more: a number noted and not handed on yet is dropped, since
        the task looks at this before each number, and the step under way, if one is,
        is waited for, never cut off. Returns whether a number was handed on. Awaited
        under a shield where the turn may be halted."""
        self._over = True
        self._noted.set()
        if self._task is None:
            return False
        # Waited for, not awaited: a cancellation of the turn's task must not reach it.
        await asyncio.wait({self._task})
        # `emit` doesn't raise. If it did, it is raised here, as it is from `answer`.
        self._task.result()
        return self._said


def _passed_over(
    turn_id: uuid.UUID, failed: Link, error: LLMError, later: Link | None, *, several: bool
) -> None:
    """Say in the log that a model failed before the first word, and which is asked
    next. Its error's kind, never its text: that can quote the question, or name the
    account at its provider (ADR 0027). A turn of one model says nothing here: the line
    that records its failure says it."""
    kind = type(error).__name__
    if later is not None:
        logger.warning(
            "turn %s: model %s failed (%s), and %s is asked next",
            turn_id,
            failed.name,
            kind,
            later.name,
        )
    elif several:
        logger.warning(
            "turn %s: model %s failed (%s), and no other is left to ask", turn_id, failed.name, kind
        )


def _asked_again(turn_id: uuid.UUID, failed: Link, error: LLMError, pause: float) -> None:
    """Say in the log that a model failed before the first word, and is asked once more,
    after how long. Its error's kind, never its text, as for `_passed_over`. Said for a
    turn of one model too: no other line says it."""
    kind = type(error).__name__
    if pause:
        logger.warning(
            "turn %s: model %s failed (%s), and is asked once more after %g s",
            turn_id,
            failed.name,
            kind,
            pause,
        )
    else:
        logger.warning(
            "turn %s: model %s failed (%s), and is asked once more", turn_id, failed.name, kind
        )


def _waited(
    turn_id: uuid.UUID, came: datetime, clock: Callable[[], datetime], how: str = ""
) -> None:
    # A warning, as the other lines of this module are: only warnings and errors reach
    # the log as the web server sets it up. Answers that wait are worth seeing there.
    waited = (clock() - came).total_seconds()
    logger.warning("turn %s: waited %.1f s for the model's server%s", turn_id, waited, how)


async def _beat(
    open_session: async_sessionmaker[AsyncSession],
    turn_id: uuid.UUID,
    answer_id: uuid.UUID,
    collected: Answer,
    clock: Callable[[], datetime],
    usage: UsageLimits,
    holds: list[Reserved],
    on_beat: Callable[[], Awaitable[None]] | None,
) -> None:
    """Say every `turns.BEAT` that the turn is alive, for as long as it runs.

    Three things would otherwise run out under a long answer, each on purpose, because
    each must not outlast a process that died:

    - the turn itself, which is given up on when it has been silent (`turns.STALE_AFTER`);
    - the holds on its credits, one for each request asked so far (`UsageLimits.extend`):
      `holds`, which grows as the turn asks again;
    - whatever `on_beat` keeps: what the turn streams.

    With the same statement that says it is alive, the turn saves what `collected` holds
    by then, as its draft, under `answer_id`: what a process that dies leaves as its
    answer, a call that waits for its tool among it. Nothing while the model has written
    nothing.

    A beat that fails is tried again at the next: one or two may be missed.
    """
    while True:
        await asyncio.sleep(turns.BEAT.total_seconds())
        now = clock()
        written = collected.parts
        draft = turns.Draft(answer_id=answer_id, parts=written) if written else None
        try:
            async with open_session() as db:
                await turns.still_alive(db, turn_id, now=now, draft=draft)
                await db.commit()
        except (SQLAlchemyError, OSError) as error:
            logger.warning(
                "turn %s: couldn't say that it is alive (%s)", turn_id, type(error).__name__
            )
        for held in list(holds):
            await usage.extend(held, hold_for=turns.STALE_AFTER, now=now)
        if on_beat is not None:
            await on_beat()


def _costs_nothing(ending: Ending, *, counted_though_failed: bool = False) -> bool:
    """Whether a turn, or a gateway's request, that ended this way is free whatever it
    wrote: one that a shutdown interrupted, always, and one that failed, unless it is told
    that its failure is one whoever asked can bring about (`counted_though_failed`): a
    turn whose model called a tool, or whose provider refused its answer for it, or that
    reached its usage limit between two requests, or a gateway's request that failed for
    its use of tools. The others are the model's, its server's or Actio's own."""
    if ending.status == "interrupted":
        return True
    return ending.status == "failed" and not counted_though_failed


@dataclass(frozen=True, slots=True)
class Used:
    """The tokens to count for a turn's request, or for a request of the developer
    gateway's (`actio.chat.relay`): what goes into its row of the usage ledger."""

    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    estimated: bool
    """Whether they are Actio's guess, because the provider reported none."""


def _written_tokens(written: Sequence[Part]) -> int:
    """Actio's guess at what a model wrote of `written`: its reasoning and its words. A
    call's part is no text: a call is counted as it came (`call_tokens`)."""
    return sum(
        tokens_in(part.text) for part in written if isinstance(part, TextPart | ReasoningPart)
    )


def believed(
    reported: Usage | None,
    written: Sequence[Part],
    reserved: Reserved,
    whose: str,
    *,
    calls: Sequence[ToolCall] = (),
    dropped_tokens: int = 0,
) -> Usage | None:
    """What the model's server counted for a turn's request, or for a gateway's request,
    unless that can't be right. Then nothing, as if the server had counted nothing: it
    keeps no count, and is counted by guess (`used`). The log says what the server
    reported, in the line of `whose`: `turn <id>`, or `request <id>`.

    A count can't be right when it can't be recorded at all, as a negative one can't,
    or one beyond what a row holds (`can_be_recorded`); or when it says that nothing was
    written, beside an answer that has words: one that Actio's own guess counts tokens
    in, or that holds `calls`, the calls of tools the request was answered with, or
    beside calls its request dropped, of which it is told their guess alone,
    `dropped_tokens` (`actio.chat.relay`). Such counts are someone else's mistake, and
    must not keep an answer that was written from being recorded. Whether a count that
    passes is true, nothing here can tell: it is taken as it is. A turn's request is told
    of its calls of the chat's tools, and of none dropped.
    """
    if reported is None:
        return None
    possible = can_be_recorded(
        reserved.price,
        input_tokens=reported.input_tokens,
        output_tokens=reported.output_tokens,
        cached_input_tokens=reported.cached_input_tokens,
    )
    # By the guess that would count the turn instead: an answer of nothing but line
    # breaks has no tokens by it, and would then cost nothing at all. A call always has,
    # kept or dropped.
    has_words = _written_tokens(written) > 0 or bool(calls) or dropped_tokens > 0
    if possible and (reported.output_tokens > 0 or not has_words):
        return reported
    logger.warning(
        "%s: its model's server reported counts that can't be right (read %d, %d of "
        "that from its cache, wrote %d); it is counted by guess",
        whose,
        reported.input_tokens,
        reported.cached_input_tokens,
        reported.output_tokens,
    )
    return None


_LONGEST_MS = 2**31 - 1
"""The longest time that a turn's record holds, in milliseconds: its columns are 32-bit
integers. Some 24 days."""


def _kept(reported: Timings | None, turn_id: uuid.UUID) -> Timings | None:
    """What the model's server said of where the time went, unless a turn's record can't
    hold it: a negative time, or one longer than `_LONGEST_MS`. Then nothing, with a
    line in the log. Like a count that can't be right, it must not keep the answer from
    being recorded."""
    if reported is None:
        return None
    times = (reported.load_ms, reported.prompt_ms, reported.generation_ms, reported.total_ms)
    if all(0 <= time <= _LONGEST_MS for time in times):
        return reported
    logger.warning(
        "turn %s: its model's server reported times that can't be right (%d ms to load, %d to "
        "read, %d to write, %d in all); none is kept",
        turn_id,
        *times,
    )
    return None


def _first_word_tokens(
    reported: int | None, kept: Usage | None, first_word: datetime | None, turn_id: uuid.UUID
) -> int | None:
    """How many of the answer's tokens its model's server had counted when the first
    piece came (`Finish.first_piece_tokens`), kept only beside a count the turn keeps
    (`kept`, what `believed` left), and only when it can be right: from 0 to all the
    tokens the answer has, `kept.output_tokens`, which `believed` holds to what a row
    takes. Otherwise nothing. A count that was said and can't be right is a line in the
    log, of the two numbers alone: like a time that can't be right, it must not keep the
    answer from being recorded. Beside a count that wasn't believed, or none, it says
    nothing more: the count's own line has said it. And nothing for an answer whose
    first piece never came (`first_word`), which no server's client says one of."""
    if reported is None or kept is None or first_word is None:
        return None
    if 0 <= reported <= kept.output_tokens:
        return reported
    logger.warning(
        "turn %s: its model's server reported a count at the first piece that can't be right "
        "(%d of an answer of %d); none is kept",
        turn_id,
        reported,
        kept.output_tokens,
    )
    return None


def used(
    ending: Ending,
    reserved: Reserved,
    *,
    calls: Sequence[ToolCall] = (),
    dropped_tokens: int = 0,
    prompt_tokens: int | None = None,
    asked: bool = False,
    counted_though_failed: bool = False,
) -> Used | None:
    """What to count for a turn's request that ended this way, or a gateway's request,
    which may have been answered with `calls` of tools beside its parts, and whose model
    may have made calls that its request dropped, or a call though it was offered no
    tools, of which it is told their guess alone, `dropped_tokens`. `prompt_tokens` is
    the guess at the prompt to count by guess, and the reservation's when left out
    (`Reserved.prompt_tokens`): a gateway's request gives the prompt as the model that
    answered, or was asked when it was stopped, was sent it, with the thoughts'
    signatures of its earlier calls when that model is sent them, and without them
    otherwise (`OfferedModel.reads`); a turn's request was held at its own. `asked`:
    whether it was with a model's server when it ended (`actio.catalog.Sent`). `None`:
    nothing.

    - **A failed turn costs nothing,** and neither does one that a shutdown
      interrupted. The fault was the model's, its server's, or Actio's own.
    - **But a failure whoever asked can bring about is counted all the same,** when
      told so (`counted_though_failed`): of a gateway's request, a call of a tool
      required and not made, an answer its model's server refused for its use of
      tools, or a call by a model that was offered no tools (`actio.chat.relay`); and
      of a turn, its model's call of a tool it wasn't offered, its provider's refusal
      for its use of tools, a call in its last request, or its usage limit reached
      before a later request (`TOOL_NOT_OFFERED`, `TOOL_CALL_FAILED`, `TOO_MANY_STEPS`,
      `USAGE_LIMIT`), which a question's words alone can bring about. What its model
      wrote is counted as the same answer would have been, had it been given, by the
      rules below: by its count when it holds one, and otherwise by guess. It is counted
      for what its model wrote, so one whose model wrote nothing costs nothing: by its
      server's count, when that says nothing was written and nothing was kept or
      dropped, the reading alone; and without a count, when nothing was kept or
      dropped. A shutdown is never counted, whatever it is told.
    - **A provider's count is taken as it is.** One that couldn't be right was dropped
      when the turn ended (`believed`), and never gets here.
    - **Without one, what was written is counted by guess,** with the guess at the
      prompt that was made before the request was asked, or `prompt_tokens`: its parts,
      each call kept as its name and its arguments' text are (`call_tokens`), and the
      calls dropped, counted by the same rule as they were dropped, so that an answer
      that is a call alone, kept or dropped, is never free. That is every stopped turn: a
      stream that is closed never sends its count. So stopping an answer at its last
      word doesn't make it free.
    - **A request that wrote nothing, and has no count, costs nothing.** A turn's request
      is told of its calls of the chat's tools, and of a dropped one only for a call its
      model's client handed over where none was offered, by its guess alone
      (`ToolNotOfferedError.tokens`, `TooManyStepsError.tokens`).
    - **But one its reader stopped once a model was asked costs its prompt,** by guess:
      the model may have read all of it, and its provider counts the request. Free, a
      question asked and stopped again and again would take a model from everybody, and
      never meet a limit. One stopped before that, as while it waits at a gate, or for a
      stand-in once its model failed, costs nothing (ADR 0020, revision of 2026-12-24).
    """
    if _costs_nothing(ending, counted_though_failed=counted_though_failed):
        return None
    written = _written_tokens(ending.parts)
    written += sum(call_tokens(call) for call in calls)
    written += dropped_tokens
    if ending.usage is not None:
        counted = ending.usage
        if ending.status == "failed" and counted.output_tokens == 0 and written == 0:
            return None  # its model wrote nothing, by its server's own count: it only read
        return Used(counted.input_tokens, counted.cached_input_tokens, counted.output_tokens, False)
    if written == 0 and not (asked and ending.status == "stopped"):
        return None
    read = reserved.prompt_tokens if prompt_tokens is None else prompt_tokens
    return Used(read, 0, written, estimated=True)


@dataclass(frozen=True, slots=True)
class _Counting:
    """One request of a turn, as it is counted: its hold, how it ended, its calls, the
    guess at a call that is no part of the answer, and whether it was with a model's
    server when it ended."""

    reserved: Reserved
    ending: Ending
    calls: tuple[ToolCall, ...]
    dropped_tokens: int
    asked: bool


def _counted_as(
    asked: Sequence[_Request], parts: Sequence[Part], ending: Ending
) -> list[_Counting]:
    """Each request of a turn that ended as `ending`, as it is counted: one that
    finished, by what its server counted of it, if that can be right (`_Request.kept`,
    judged when its last event came), and otherwise by guess, as a completed answer is;
    one that didn't, the last, as the turn ended. Each with its own parts, its calls and
    its hold."""
    counting: list[_Counting] = []
    for number, request in enumerate(asked):
        end = asked[number + 1].begun if number + 1 < len(asked) else len(parts)
        written = list(parts[request.begun : end])
        if request.finish is None:
            each = Ending(ending.status, written, error=ending.error)
        elif number == len(asked) - 1 and ending.status == "completed":
            each = replace(ending, parts=written)  # its count is the turn's own
        else:
            each = Ending("completed", written, usage=request.kept)
        counting.append(
            _Counting(
                request.reserved,
                each,
                tuple(request.calls),
                request.dropped_tokens,
                asked=request.sent.to is not None,
            )
        )
    return counting


async def _record(
    open_session: async_sessionmaker[AsyncSession],
    conversation_id: uuid.UUID,
    turn_id: uuid.UUID,
    ending: Ending,
    answer_id: uuid.UUID,
    now: datetime,
    usage: UsageLimits,
    requests: Sequence[_Counting],
    *,
    ask_for_title: bool = False,
    counted_though_failed: bool = False,
) -> tuple[turns.Recorded, uuid.UUID | None, int | None, tuple[UsageWarning, ...]]:
    """Write how the turn ended, and what each of its `requests` used, in one
    transaction, with the job that asks for the conversation's title when it is due
    (`turns.finish`). Then tell the counters, and once they were told, note that they
    were, in a transaction of its own. Returns what became of the outcome and the id its
    answer is kept under, as `turns.finish` says them, what the turn cost, every request
    together, and the warnings the counters gave, each once.

    A turn that costs nothing, interrupted, or failed and not counted all the same,
    costs nothing for any of its requests. Otherwise each request is counted as a turn
    of one request is (`used`), a row of the ledger each under its own reservation, and
    a request that used nothing is released. A turn that failed is counted only when
    `counted_though_failed` says its failure is one a question's words can bring about,
    and the log says so, once its rows are written.

    In that order, because the counters can be lost and are then rebuilt from the
    ledger: what they have counted must be in the ledger already. What they weren't
    told, the worker tells them later: the ledger's rows are still noted as not counted.
    """
    free = _costs_nothing(ending, counted_though_failed=counted_though_failed)
    counts = [
        (
            request,
            None
            if free
            else used(
                request.ending,
                request.reserved,
                calls=request.calls,
                dropped_tokens=request.dropped_tokens,
                asked=request.asked,
                counted_though_failed=counted_though_failed,
            ),
        )
        for request in requests
    ]
    charged: list[tuple[_Counting, Used, int]] = []
    credits = None
    try:
        async with open_session() as db:
            for request, counted in counts:
                if counted is not None:
                    cost = usage.record(
                        db,
                        request.reserved,
                        input_tokens=counted.input_tokens,
                        cached_input_tokens=counted.cached_input_tokens,
                        output_tokens=counted.output_tokens,
                        estimated=counted.estimated,
                        now=now,
                    )
                    charged.append((request, counted, cost))
            if charged:
                credits = sum(cost for _, _, cost in charged)
            recorded, kept_as = await turns.finish(
                db,
                conversation_id,
                turn_id,
                ending,
                answer_id=answer_id,
                now=now,
                credits=credits,
                ask_for_title=ask_for_title,
            )
            if recorded == "left":
                # The turn was given up on while it was still being written, and its
                # answer isn't kept. An answer nobody gets isn't paid for either.
                logger.warning("turn %s: it ended after it had been given up on", turn_id)
                await db.rollback()
                credits = None
                charged = []
            else:
                await db.commit()
    except (SQLAlchemyError, OSError) as error:
        # The turn stays `running` and is given up on later, as `interrupted`. Nothing
        # of it was written, so nothing is counted for it either.
        logger.error(
            "turn %s: its outcome couldn't be recorded (%s)", turn_id, type(error).__name__
        )
        for request in requests:
            await usage.release(request.reserved, now=now)
        raise
    kept = {request.reserved.id for request, _, _ in charged}
    for request in requests:
        if request.reserved.id not in kept:
            await usage.release(request.reserved, now=now)
    if credits is None:
        return recorded, kept_as, None, ()
    if ending.status == "failed":  # counted: its rows are written
        # Once its rows are written, and after the line that says how it failed: numbers
        # alone, a line for each request.
        for _, counted, _ in charged:
            logger.warning(
                "turn %s: what its model wrote is counted all the same (read %d, wrote %d, %s)",
                turn_id,
                counted.input_tokens,
                counted.output_tokens,
                "by guess" if counted.estimated else "by its server's count",
            )
    warnings: list[UsageWarning] = []
    told: list[Reserved] = []
    for request, _, cost in charged:
        said = await usage.settle(request.reserved, cost, now=now)
        if said is None:
            continue  # the counters weren't told: `settle` said so in the log
        told.append(request.reserved)
        warnings += [warning for warning in said if warning not in warnings]
    if told:
        await _counted(open_session, turn_id, usage, told)
    return recorded, kept_as, credits, tuple(warnings)


async def _counted(
    open_session: async_sessionmaker[AsyncSession],
    turn_id: uuid.UUID,
    usage: UsageLimits,
    told: Sequence[Reserved],
) -> None:
    """Note that the counters were told of what the turn's requests used, each of
    `told`.

    A note that can't be written fails nothing: the turn is recorded, and counted. The
    worker finds its ledger rows still noted as not counted, settles them again, is told
    that they were settled already, and takes the notes away."""
    try:
        async with open_session() as db:
            for reserved in told:
                await usage.counted(db, reserved)
            await db.commit()
    except (SQLAlchemyError, OSError) as error:
        logger.warning(
            "turn %s: couldn't note that its usage was counted (%s)",
            turn_id,
            type(error).__name__,
        )
