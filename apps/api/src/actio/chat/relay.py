"""Following a model's answer for a request that has no turn's row: a request of the
developer gateway's, a chat completion, a message or a response, whose program waits for
the whole answer, or reads it as it is written (ADR 0035, ADR 0036, ADR 0044, ADR 0052).

`relay` asks the models of a chain as a turn asks them (`actio.chat.answering`): in
order, each through the client that counts what it takes of its model's budget and
records each try in its breaker (`actio.catalog.asked_through`), each behind its own
gate, as the answer of the account that asked, and the next one only when the one
before it failed before anything was handed on (`actio_llm.Walk`). Nobody is told how
many answers it waits behind at a gate: the log says how long it waited, as a turn's
does. While it runs, the hold on its credits is renewed, every `RENEWED_EVERY` for
`HELD_FOR`, as a turn's is with each beat: a process that dies stops renewing it, and
the credits come back soon after. So is the place it holds among the chat completions
and messages its key has under way at once, when the plan of the key's account says how
many (`UnderWay`, ADR 0040), by the same task: and the place is given back once the
request is recorded, however it ended, a mistake of Actio's own that left no ending to
record among it, after the renewing is over, and before this returns.

A request whose program reads the answer as it is written is given each piece of it as
it comes, a thought's or the words', with the model that writes it (`Piece`), and each
call of a tool, whole (`Called`), by a function that is called and never awaited:
whoever reads them, and however slowly, holds neither the model's stream, nor the hold,
nor the record.

A request may offer its program's tools to the model, in its requests to the models
(`ChatRequest.tools`), and the model may call them (ADR 0037). Nothing here runs a tool:
a call is collected, made storable where it comes in, and handed on, as a piece is, and
the answer holds it (`Relayed.calls`). A call by a model that was offered no tools is
its failure, `model_error`, raised here where the call comes, as a turn raises it
(`answering.ToolNotOfferedError`), and counted (below): a turn asked without the chat's
tools fails for it with a code of its own (ADR 0037, revisions of 2026-12-03). A request that takes
one call at most (`one_call`) keeps the model's first, and drops the others, which the
log counts. And a request that requires a call (`ChatRequest.must_call`) is held to it
here, whoever answered and whatever its
server made of it. With a tool named, a call of any other is dropped, and counted in
the log. A call dropped, of either kind, is counted by guess as it is dropped, its name
and its arguments' text (`actio_llm.call_tokens`), into what the model wrote, as a call
kept is: nothing else of it is kept, and it is never made storable, handed on or
returned. Nothing is handed on before the first call that is kept: the pieces before it
wait here, in their order, and go on with it, before it; from then on everything goes
on as it comes. An answer that ends without such a call is a failure of its own,
`TOOL_NOT_CALLED`, of which nothing was handed on: an answer that failed for want of its
call gave its program nothing. So is an answer the model's server refused for its use
of tools (`actio_llm.ToolUseFailedError`) before a call was kept, as Groq's refuses one
that didn't call as required: its server held it to the call, as this module does.
Where no call was required, or one was kept already, that refusal is the model's
failure as any other.

These three failures, a call required and not made, an answer refused for its use of
tools, and a call by a model that was offered no tools, are the ones whoever sends the
request can bring about: so what the model wrote for such a request is counted all the
same, as the same answer would have been had it been given, a call by a model offered
none by its guess, as a call dropped is, and only nothing written costs nothing
(`used`'s `counted_though_failed`). Every other failure is the model's, its server's or
Actio's own, and costs nothing.

It ends as a turn does, by the same rules, each written once in `answering` and called
from both (`Answer`, `code_for`, `reason_for`, `believed`, `used`):

- **the model finishes:** `completed`, counted by the provider's count, or by guess
  when it gave none, or one that can't be right; or `failed`, `TOOL_NOT_CALLED`, when a
  call was required and isn't there, counted all the same by the same rule;
- **the model's server refuses the answer for its use of tools** where a call was
  required and none was kept: `failed`, `TOOL_NOT_CALLED`, counted by guess; and where
  none was required, or the call was kept, `failed` as the model's failure below, but
  counted by guess all the same;
- **the model is still writing at its server's time** for a whole answer
  (`actio_llm.TookTooLongError`) and has written something, words or a call, kept or
  dropped: `completed`, with the reason `time_limit`, counted by guess, held to a call
  required as any completed answer is, and so `failed`, `TOOL_NOT_CALLED`, counted by
  guess, without it, as an answer of dropped calls alone always is;
- **the model fails:** `failed`, with the code a turn's failure is stored under
  (`code_for`), which costs nothing. Not where a turn's model called a tool, which the
  turn decides itself (`answering.TOOL_NOT_OFFERED`): here a provider's refusal for its
  use of tools is said above, and a call by a model offered none is `model_error`,
  counted by guess all the same, the call by its guess: the answer is left at the call,
  before any count of its server's could come;
- **halted** (`Halt`): `stopped`, when its program hung up, with its prompt and what was
  written counted by guess, once a model was asked; `interrupted`, when the process is
  shutting down, which costs nothing. A cancellation from outside is `interrupted` too.

Then it records what the request cost, under a shield, as a turn's record does it: its
row of the usage ledger in a transaction of its own, under the request's own id, which
is its reservation's, naming the API key that asked, and in the same transaction the
same credits added to what that key has spent (`keys.spent`, ADR 0041), so that both are
committed or neither; then the counters are told (`settle`); then, once they were, the
note that they weren't is taken away, in a transaction of its own that fails nothing.
A request that used nothing is released instead, and adds nothing to its key. Nothing
else of it is stored: neither its messages nor its answer. A row, or a key's sums, that
can't be written is `NotRecordedError`, once the hold is given back: an answer never
leaves uncounted.

The log says what a turn's says, in a request's line, `request <id>`: a model asked once
more, failed and passed over, answered in another's place, still writing at its
server's time, how the request ended when its model failed, and that its program hung
up; and how many calls were dropped, an answer without the call it required, and that a
failed request is counted all the same, with the tokens counted. Names of models, kinds
and numbers alone: never an error's text, nor a word of the messages or of the answer,
nor a tool's name or an argument.

Nothing here knows of HTTP, or of OpenAI's form or Anthropic's: `actio.api.gateway`
asks, and answers in either.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial

import anyio
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from actio.catalog import Gate, Sent, asked_through
from actio.chat.answering import (
    Answer,
    Asking,
    Halt,
    Kind,
    ToolNotOfferedError,
    Used,
    Written,
    Wrote,
    believed,
    code_for,
    reason_for,
    used,
)
from actio.chat.turns import Ending
from actio.core.at_once import AtOnce, AtOnceUnavailableError, Place
from actio.core.budget import Budgets
from actio.core.text import storable, storable_json
from actio.identity import keys
from actio.usage.limits import Reserved, UsageLimits
from actio_llm import (
    Link,
    LLMError,
    MustCall,
    ProviderError,
    StreamInterruptedError,
    TookTooLongError,
    ToolCall,
    ToolUseFailedError,
    Walk,
    call_tokens,
)

logger = logging.getLogger(__name__)

HELD_FOR = timedelta(seconds=60)
"""How long the hold on a request's credits lasts, from when it is made or last renewed:
as long as a turn's (`turns.STALE_AFTER`)."""

RENEWED_EVERY = timedelta(seconds=15)
"""How often the hold is renewed while the request runs: as often as a turn beats
(`turns.BEAT`), so that three renewals can be missed before it runs out."""


TOOL_NOT_CALLED = "tool_not_called"
"""The code a request fails with when its model's answer doesn't hold the call of a tool
that the request requires (`ChatRequest.must_call`): no call at all, or a call of a tool
other than the one named. An answer that completed, or was cut at its server's time; and
one its model's server refused for its use of tools before a call was kept
(`actio_llm.ToolUseFailedError`), which never completed. Whoever sends the request can
bring it about: what the model wrote for it is counted all the same."""


class NotRecordedError(Exception):
    """What a request used couldn't be written to the usage ledger, and its hold was
    given back. Its answer isn't to be given: an answer never leaves uncounted."""


@dataclass(frozen=True, slots=True)
class Relayed:
    """How a request ended, and what it cost."""

    ending: Ending
    """How it ended, with what the model wrote, and the model that wrote it
    (`Ending.answered_by`)."""
    at: datetime
    """When it was recorded."""
    credits: int | None
    """What it cost its account. `None`: nothing, and nothing was written to the usage
    ledger."""
    counted: Used | None
    """The tokens its row of the ledger counts. `None`: nothing was counted."""
    calls: tuple[ToolCall, ...] = ()
    """The model's calls of the tools its request offered, in the order it made them,
    each made storable: its id, its name, its arguments and the signature its server
    gave with it. Empty when it called none."""


@dataclass(frozen=True, slots=True)
class Piece:
    """A piece of a request's answer, as it comes: never an empty one."""

    kind: Kind
    """`reasoning`, of what the model thinks, or `text`, of its words."""
    text: str
    """As it is stored: made storable (`Answer`)."""
    model: str
    """The name of the model that writes the answer: the one asked, or one that stood in
    for it."""


@dataclass(frozen=True, slots=True)
class Called:
    """A call of a tool by the model, as it comes: whole, never in fragments."""

    call: ToolCall
    """Made storable, as `Relayed.calls` holds it."""
    model: str
    """The name of the model that writes the answer, as a `Piece` says it."""


type Handed = Piece | Called
"""What a request whose program reads its answer as it is written is handed, in order."""


@dataclass(frozen=True, slots=True)
class UnderWay:
    """The place a request holds among the chat completions, messages and responses its
    key has under way at once (ADR 0040), taken before it was started, and where it is
    counted."""

    at_once: AtOnce
    place: Place


async def relay(
    chain: Sequence[Asking],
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
    halt: Halt,
    emit: Callable[[Handed], None] | None = None,
    one_call: bool = False,
    under_way: UnderWay | None = None,
) -> Relayed:
    """Ask the models of `chain`, in order, until one answers, collect its answer, and
    record what the request cost once it is over.

    `chain` holds the models that can be asked now: the one the request names, `model`,
    when it is ready, and those that stand in for it, each with its own request. What
    each request to a model takes of its budget is counted in `budgets`, each by
    `clock`, from the guess at the prompt that the request was admitted with, as that
    model is sent it (`OfferedModel.reads`): `tokens`, what every model reads, and
    `signatures`, the guess at the thoughts' signatures of its earlier calls, for a model
    that is sent them. A request counted by guess is counted with the prompt as the
    model that answered, or was asked when it was stopped, was sent it. At a model's
    gate, the request waits as the answer of `account`, the id of the account whose key
    asked. `reserved` holds the credits it may cost, under `request_id`.

    `halt` ends it early: `stopped`, when its program hung up, or `interrupted`, at a
    shutdown. Returns once what it cost is recorded. Raises `NotRecordedError` when that
    couldn't be, and a mistake of Actio's own as it came, once the request is recorded
    as failed, which costs nothing; or, when the mistake was raised while an ending was
    being made, and so left none to record, once the hold on its credits is given back.

    A model offered tools, by its own request's `tools`, may call them: each call is
    made storable and kept, in the order made, and handed on as it comes. A call by a
    model offered none fails the request, `model_error`, as it fails a turn
    (`ToolNotOfferedError`). `one_call`: the answer holds the model's first call at
    most, and those after it are dropped. A request that
    requires a call (`ChatRequest.must_call`) drops a call of any tool but the one it
    names, if it names one. A call dropped is counted by guess as it is dropped, in what
    the model wrote, and nothing else of it is kept. A request that requires a call
    hands nothing on before the first call it keeps, and then the pieces that waited for
    it, in their order, before it; and fails, `TOOL_NOT_CALLED`, when its answer
    completes without one, or when its model's server refuses the answer for its use of
    tools (`ToolUseFailedError`) before one was kept. Such a failure, that refusal of
    any request, and a call by a model offered none are their sender's to bring about:
    what the model wrote is counted all the same, by the count its answer finished
    with, or by guess, the calls dropped in it and a call by a model offered none each
    by its guess, and nothing written costs nothing.

    `emit`, for a request whose program reads the answer as it is written, is called
    with each piece of it, in order, and once: what the answer's parts are made of; and
    with each call kept, among them (`Called`), each as it comes, or once the call
    required has. It is never awaited, and may not raise. Left out, nothing is handed
    on.

    `under_way`, the place the request has taken among what its key has under way, is
    renewed with the hold, at the same moments, and given back once the request is
    recorded, or couldn't be, however it ended, and only once the renewing is over: before
    this returns or raises, also when a mistake of Actio's own leaves no ending to
    record. Neither ever raises: Valkey away, a place that
    can't be renewed or given back runs out by itself, with a warning. Left out, nothing
    is renewed or given back but the hold."""
    collected = Answer()
    calls: list[ToolCall] = []
    dropped = 0  # calls after the first, of a request that takes one at most
    others = 0  # calls of other tools than the one the request requires
    # The guess at every call dropped, of either kind, and at a call by a model offered
    # none, which is never kept either (`call_tokens`).
    dropped_tokens = 0
    waiting: list[Piece] = []  # what isn't handed on before the call required comes
    ending: Ending | None = None
    # Whether the request failed in a way its sender can bring about, and is counted all
    # the same (`used`): a call required and not made, an answer refused for its tools, or
    # a call by a model offered none.
    counted_though_failed = False
    # The request as each model is sent it, by Actio's guess: with the signatures, for a
    # model that is sent them.
    reads = {asking.offered.name: asking.offered.reads(tokens, signatures) for asking in chain}
    sent = Sent()  # the model it is with, for what it costs when its program hangs up
    # Each model is asked only once the request has passed its gate, and gives its place
    # back as soon as its last try's stream is closed: before the next one's gate is
    # waited at.
    walk = Walk(
        [
            Link(
                asking.offered.name,
                asked_through(asking.offered, budgets, reads[asking.offered.name], clock, sent),
                asking.request,
                _through(asking.offered.gate, account, request_id, clock),
            )
            for asking in chain
        ],
        on_failed=partial(_passed_over, request_id, several=len(chain) > 1),
        on_again=partial(_asked_again, request_id),
    )
    holding = asyncio.create_task(
        _hold(usage, reserved, clock, under_way, request_id), name=f"hold-{request_id}"
    )
    try:
        # Only waiting, for a gate or for a model, can be halted.
        with halt.scope:
            async with aclosing(walk.stream()) as events:
                async for event in events:
                    # Whatever hands something on has the walk name who answered by
                    # then: a piece with words in it, or a call.
                    answered = walk.answered
                    writer = model if answered is None else answered.name
                    required = None if answered is None else answered.request.must_call
                    if isinstance(event, ToolCall) and _offered_tools(answered):
                        # A call dropped is counted by guess, as it came, and nothing else
                        # of it is looked at, or kept: it is never made storable, so one
                        # whose arguments JSON can't write fails nothing.
                        if _of_another_tool(event, required):
                            others += 1
                            dropped_tokens += call_tokens(event)
                            continue
                        if one_call and calls:
                            dropped += 1
                            dropped_tokens += call_tokens(event)
                            continue
                        call = _taken(event)
                        calls.append(call)
                        if emit is not None:
                            # What waited for the call required goes on first, as it came.
                            for piece in waiting:
                                emit(piece)
                            waiting.clear()
                            emit(Called(call, writer))
                        continue
                    if isinstance(event, ToolCall):
                        # Offered none: its model's failure, as a turn's is, counted by the
                        # call's guess alone. Nothing else of it is looked at, kept or made
                        # storable.
                        raise ToolNotOfferedError(event)
                    steps = collected.take(event)
                    if emit is None:
                        continue
                    if required is not None and not calls:
                        waiting += _pieces(steps, writer)  # until the call required comes
                    else:
                        for piece in _pieces(steps, writer):
                            emit(piece)
        if collected.finish is not None:
            # The window of the request that was answered: a stand-in's is its own.
            answered = walk.answered
            # How it failed is said before what its count is taken for.
            not_called = _without_the_call(answered, calls, request_id)
            kept = believed(
                collected.finish.usage,
                collected.parts,
                reserved,
                f"request {request_id}",
                calls=calls,
                dropped_tokens=dropped_tokens,
            )
            if not_called:
                # Counted all the same, as the answer would have been had it been given.
                ending = Ending("failed", collected.parts, error=TOOL_NOT_CALLED, usage=kept)
                counted_though_failed = True
            else:
                ending = Ending(
                    "completed",
                    collected.parts,
                    finish_reason=reason_for(
                        collected.finish,
                        kept,
                        context_window=None
                        if answered is None
                        else answered.request.context_window,
                    ),
                    usage=kept,
                )
        elif halt.reason is not None:
            ending = Ending(halt.reason, collected.parts)
        else:
            raise StreamInterruptedError("the model's answer ended without saying why")
    except LLMError as error:
        if isinstance(error, TookTooLongError) and (collected.parts or calls or dropped_tokens):
            # As for a turn: an answer that reached a limit, paid for by guess. A call
            # dropped was written too: alone, a tool was named and no call kept, and the
            # request is held to the call below.
            logger.warning(
                "request %s: model %s was still writing when its server's time for an answer"
                " was over, and the answer stops here",
                request_id,
                model if walk.answered is None else walk.answered.name,
            )
            if _without_the_call(walk.answered, calls, request_id):
                ending = Ending("failed", collected.parts, error=TOOL_NOT_CALLED)
                counted_though_failed = True  # by guess, as the cut answer would have been
            else:
                ending = Ending("completed", collected.parts, finish_reason="time_limit")
        elif isinstance(error, ToolUseFailedError) and not calls and _requires_a_call(walk, chain):
            # The model's server held the answer to the call itself, and refused it: the
            # same as an answer that ends without it here, and nothing was handed on.
            logger.warning(
                "request %s: the model's server refused an answer with no call of the tool its"
                " request requires (%s), and it is answered as %s",
                request_id,
                type(error).__name__,
                TOOL_NOT_CALLED,
            )
            ending = Ending("failed", collected.parts, error=TOOL_NOT_CALLED)
            counted_though_failed = True  # by guess: a refused answer has no count
        else:
            # Its kind, never its text: that can quote the messages, or what the model
            # had written.
            failed_as = code_for(error)
            logger.warning(
                "request %s: the model failed (%s), and it is answered as %s",
                request_id,
                type(error).__name__,
                failed_as,
            )
            ending = Ending("failed", collected.parts, error=failed_as)
            # A refusal for its use of tools, whatever its request required, and a call by a
            # model offered none are their sender's to bring about: counted by guess all the
            # same, the call by its guess, as a call dropped is. Any other failure is free.
            counted_though_failed = isinstance(error, ToolUseFailedError | ToolNotOfferedError)
            if isinstance(error, ToolNotOfferedError):
                dropped_tokens += error.tokens
    except Exception:
        ending = Ending("failed", collected.parts, error="internal_error")
        raise
    except BaseException:
        # Cancelled from outside, without a `Halt`.
        ending = Ending("interrupted", collected.parts)
        raise
    finally:
        holding.cancel()
        if walk.answered is not None and walk.answered.name != model:
            logger.warning(
                "request %s: model %s answered in place of %s",
                request_id,
                walk.answered.name,
                model,
            )
        # How many, never what: a call's name and arguments are its program's.
        if others:
            logger.warning(
                "request %s: dropped %d of the model's calls, of other tools than the one its"
                " request requires",
                request_id,
                others,
            )
        if dropped:
            logger.warning(
                "request %s: dropped %d of the model's calls, after the first: its request"
                " takes one at most",
                request_id,
                dropped,
            )
        if ending is not None:
            ending = replace(
                ending, answered_by=None if walk.answered is None else walk.answered.name
            )
            if ending.status == "stopped":
                logger.warning(
                    "request %s: its program hung up, and its model was stopped", request_id
                )
            finished = clock()
        # Shielded: if this task is being cancelled, an unshielded write would be
        # cancelled with it, and what was written would go uncounted.
        with anyio.CancelScope(shield=True):
            await asyncio.wait({holding})  # so that no hold is renewed after the record
            try:
                if ending is not None:
                    # The model that answered, or that was asked when it was stopped.
                    whose = sent.to if walk.answered is None else walk.answered.name
                    credits, counted = await _record(
                        open_session,
                        request_id,
                        ending,
                        finished,
                        usage,
                        reserved,
                        calls,
                        dropped_tokens=dropped_tokens,
                        # By guess, the prompt as that model was sent it. With none, nothing
                        # was written, and nothing is guessed.
                        prompt_tokens=None if whose is None else reads[whose],
                        asked=sent.to is not None,
                        counted_though_failed=counted_though_failed,
                    )
                else:
                    # A mistake raised while an ending was being made: nothing is
                    # recorded, and nothing stays held for it until the hold runs out.
                    await usage.release(reserved, now=clock())
            finally:
                # Once nothing renews it, and before the answer leaves: a program that
                # asks again the moment it has its answer has its place back. Whatever
                # leaves the relay, a mistake raised while an ending was being made
                # among it, which leaves none to record.
                if under_way is not None:
                    await give_back(under_way, request_id)
    return Relayed(ending, finished, credits, counted, tuple(calls))


def _pieces(steps: list[Written], writer: str) -> list[Piece]:
    """The pieces an event added to the answer, as written by the model called `writer`:
    a part's opening and closing are no pieces."""
    return [Piece(step.kind, step.text, writer) for step in steps if isinstance(step, Wrote)]


def _offered_tools(answered: Link | None) -> bool:
    """Whether the model that answers was offered tools, in its own request: then a call
    of one is the answer's, and otherwise its model's failure."""
    return answered is not None and bool(answered.request.tools)


def _of_another_tool(call: ToolCall, required: MustCall | None) -> bool:
    """Whether `call` is of another tool than the one its request requires by name: such
    a call is dropped, as it came."""
    return required is not None and required.tool is not None and call.name != required.tool


def _taken(call: ToolCall) -> ToolCall:
    """A call of a tool as the model made it, made storable where it comes in: its id,
    its name, its arguments at every level, the names of their members too, and the
    signature its server gave with it, kept with it to be handed on. Arguments that
    JSON's text can't write again, such as `NaN`, or of more than `NESTED_AT_MOST`
    levels, are the model's failure: an answer written with them would be none."""
    try:
        arguments = storable_json(dict(call.arguments))
    except ValueError:  # a `TooDeepError` too
        raise ProviderError(
            "the model called a tool with arguments that can't be passed on as JSON"
        ) from None
    return ToolCall(storable(call.id), storable(call.name), arguments, storable(call.signature))


def _requires_a_call(walk: Walk, chain: Sequence[Asking]) -> bool:
    """Whether the request a model's failure was written for requires a call of a tool:
    the request of the model that answered, or, when nothing was handed on, of the
    chain's last model, whose failure the walk raises when no other one is in
    `FOR_NOW`."""
    request = walk.answered.request if walk.answered is not None else chain[-1].request
    return request.must_call is not None


def _without_the_call(answered: Link | None, calls: list[ToolCall], request_id: uuid.UUID) -> bool:
    """Whether an answer that ended lacks the call of a tool its request requires
    (`ChatRequest.must_call`), and the request fails for it. A call of another tool than
    the one named was dropped as it came, so any call kept is one that was required. The
    log says so, by the request's id alone."""
    required: MustCall | None = None if answered is None else answered.request.must_call
    if required is None or calls:
        return False
    logger.warning(
        "request %s: the model's answer holds no call of the tool its request requires, and"
        " it is answered as %s",
        request_id,
        TOOL_NOT_CALLED,
    )
    return True


@asynccontextmanager
async def _through(
    gate: Gate | None, account: uuid.UUID, request_id: uuid.UUID, clock: Callable[[], datetime]
) -> AsyncIterator[None]:
    """Wait until the model's server has room for the answer, as `account`'s, and keep
    its place there until the end of the block. Without a gate, the server is asked at
    once. A request that had to wait says so in the log, with how long, whether it got
    its turn or not."""
    if gate is None:
        yield
        return
    came = clock() if gate.full else None
    passed = False
    try:
        async with gate.passing(account):
            passed = True
            if came is not None:
                _waited(request_id, came, clock)
            yield
    finally:
        if not passed and came is not None:
            _waited(request_id, came, clock, ", and didn't get its turn")


async def _hold(
    usage: UsageLimits,
    reserved: Reserved,
    clock: Callable[[], datetime],
    under_way: UnderWay | None,
    request_id: uuid.UUID,
) -> None:
    """Renew the hold on the request's credits every `RENEWED_EVERY`, for `HELD_FOR`, for
    as long as it runs, and its place among what its key has under way, if it holds one,
    at the same moment. A renewal that fails runs out by itself (`UsageLimits.extend`),
    and so does a place that can't be renewed, until the next renewal that gets through
    adds it again: neither keeps the other from being renewed."""
    while True:
        await asyncio.sleep(RENEWED_EVERY.total_seconds())
        now = clock()
        await usage.extend(reserved, hold_for=HELD_FOR, now=now)
        if under_way is not None:
            await _kept(under_way, request_id, now)


async def _kept(under_way: UnderWay, request_id: uuid.UUID, now: datetime) -> None:
    """Renew the request's place among what its key has under way, for `HELD_FOR` from
    `now`, adding it again if Valkey lost it. Doesn't raise: Valkey away, the log says
    so, by the error's kind."""
    try:
        await under_way.at_once.keep(under_way.place, held_for=HELD_FOR, now=now)
    except AtOnceUnavailableError as error:
        logger.warning(
            "request %s: its place among its key's chat completions under way couldn't be"
            " renewed (%s)",
            request_id,
            type(error.__cause__).__name__,
        )


async def give_back(under_way: UnderWay, request_id: uuid.UUID) -> None:
    """Give back the request's place among what its key has under way, under a shield,
    so that a cancellation waits for it. Doesn't raise: a place that can't be given back,
    Valkey away, runs out by itself, `HELD_FOR` after it was last renewed, and the log
    says so, by the error's kind."""
    with anyio.CancelScope(shield=True):
        try:
            await under_way.at_once.give_back(under_way.place)
        except AtOnceUnavailableError as error:
            logger.warning(
                "request %s: its place among its key's chat completions under way couldn't"
                " be given back (%s), and runs out by itself",
                request_id,
                type(error.__cause__).__name__,
            )


def _passed_over(
    request_id: uuid.UUID, failed: Link, error: LLMError, later: Link | None, *, several: bool
) -> None:
    """Say in the log that a model failed before the first word, and which is asked
    next: its error's kind, never its text. A request of one model says nothing here:
    the line that says how it ended says it."""
    kind = type(error).__name__
    if later is not None:
        logger.warning(
            "request %s: model %s failed (%s), and %s is asked next",
            request_id,
            failed.name,
            kind,
            later.name,
        )
    elif several:
        logger.warning(
            "request %s: model %s failed (%s), and no other is left to ask",
            request_id,
            failed.name,
            kind,
        )


def _asked_again(request_id: uuid.UUID, failed: Link, error: LLMError, pause: float) -> None:
    """Say in the log that a model failed before the first word, and is asked once more,
    after how long: its error's kind, never its text."""
    kind = type(error).__name__
    if pause:
        logger.warning(
            "request %s: model %s failed (%s), and is asked once more after %g s",
            request_id,
            failed.name,
            kind,
            pause,
        )
    else:
        logger.warning(
            "request %s: model %s failed (%s), and is asked once more",
            request_id,
            failed.name,
            kind,
        )


def _waited(
    request_id: uuid.UUID, came: datetime, clock: Callable[[], datetime], how: str = ""
) -> None:
    waited = (clock() - came).total_seconds()
    logger.warning("request %s: waited %.1f s for the model's server%s", request_id, waited, how)


async def _record(
    open_session: async_sessionmaker[AsyncSession],
    request_id: uuid.UUID,
    ending: Ending,
    now: datetime,
    usage: UsageLimits,
    reserved: Reserved,
    calls: list[ToolCall],
    *,
    dropped_tokens: int = 0,
    prompt_tokens: int | None = None,
    asked: bool = False,
    counted_though_failed: bool = False,
) -> tuple[int | None, Used | None]:
    """Write what the request used to the usage ledger, and add what it cost to what its
    key has spent, in one transaction of its own; then tell the counters, and once they
    were told, note that they were, in a transaction of its own. A request that used
    nothing is released instead, and adds nothing to its key. Returns what it cost, and
    the tokens counted: by guess, its answer's `calls` too, and the calls it dropped,
    `dropped_tokens`, with `prompt_tokens` read, or the reservation's guess when left
    out. A request that failed is counted only when `counted_though_failed` says its
    sender can bring the failure about (`used`), and the log says so. `asked`: whether it
    was with a model's server when it ended, for one its program hung up on.

    In that order, because the counters can be lost and are then rebuilt from the ledger,
    as for a turn (`answering`): what the counters weren't told, the worker tells them
    later, by the note that stays."""
    counts = used(
        ending,
        reserved,
        calls=calls,
        dropped_tokens=dropped_tokens,
        prompt_tokens=prompt_tokens,
        asked=asked,
        counted_though_failed=counted_though_failed,
    )
    if counts is None:
        await usage.release(reserved, now=now)
        return None, None
    try:
        async with open_session() as db:
            credits = usage.record(
                db,
                reserved,
                input_tokens=counts.input_tokens,
                cached_input_tokens=counts.cached_input_tokens,
                output_tokens=counts.output_tokens,
                estimated=counts.estimated,
                now=now,
            )
            if reserved.key_id is not None:
                # With the row that names the key, in its transaction: both are
                # committed, or neither, and the key's sums are its rows'.
                await keys.spent(db, key_id=reserved.key_id, credits=credits)
            await db.commit()
    except (SQLAlchemyError, OSError) as error:
        logger.error(
            "request %s: what it used couldn't be recorded (%s)", request_id, type(error).__name__
        )
        await usage.release(reserved, now=now)
        raise NotRecordedError(f"request {request_id}: what it used couldn't be recorded") from None
    if ending.status == "failed":
        # Once its row is written, and after the line that says how it failed: numbers
        # alone.
        logger.warning(
            "request %s: what its model wrote is counted all the same (read %d, wrote %d, %s)",
            request_id,
            counts.input_tokens,
            counts.output_tokens,
            "by guess" if counts.estimated else "by its server's count",
        )
    if await usage.settle(reserved, credits, now=now) is not None:
        await _counted(open_session, request_id, usage, reserved)
    return credits, counts


async def _counted(
    open_session: async_sessionmaker[AsyncSession],
    request_id: uuid.UUID,
    usage: UsageLimits,
    reserved: Reserved,
) -> None:
    """Note that the counters were told of what the request used. A note that can't be
    written fails nothing: the worker settles the row again later, and takes it away."""
    try:
        async with open_session() as db:
            await usage.counted(db, reserved)
            await db.commit()
    except (SQLAlchemyError, OSError) as error:
        logger.warning(
            "request %s: couldn't note that its usage was counted (%s)",
            request_id,
            type(error).__name__,
        )
