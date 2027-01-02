"""The routes that put a question to a model, and let its answer be read and stopped.

`POST /api/conversations/{id}/turns` does one of two things:

- with `message`: adds a new question to the conversation, and answers it. The first
  question creates the conversation, under the id in the path. Rewording an earlier
  question is the same request, with the `parent_id` of the message it should follow;
- with `answer_to`: answers a question that is already there once more.

What goes wrong before a model is asked is an ordinary error: 403, 404, 409, 422, 429,
503. Once the turn has started the answer is `200`, and everything else, the model's own
failures included, comes in the stream (`actio.api.ui_stream`).

A new question may bring documents of the account's (`message.documents`), which are
attached to it. A turn answers from the documents attached on its branch (ADR 0058):
before the turn begins, its question is embedded, and for a question that follows
others on its branch, the question with the three before it too, in one request,
holding no database connection, and the passages of those documents are searched for
both (`actio.knowledge.search`), which the model is shown before the question
(`actio.chat.context`), after an outline of each document, its headings. The turn's
record says where each passage came from, from the stream's first chunk on (ADR 0059). A
turn whose question can't be embedded is refused, never answered without its documents.

A request may ask for the chat's tools (`tools`, ADR 0068): the models of its chain
that can call them are offered them, and told so, unless the turn is shown passages; the
others are asked as without them. The guess at the prompt is then the larger of the two
readings. The turn runs the tools its model calls, and asks it again (`answering`).

The turn runs apart from that request (`actio.chat.running`). The request only reads
along: what the turn writes goes to a stream of events that is kept while it runs
(`actio.chat.events`), and the response follows that stream. Whoever leaves ends
nothing, and can come back:

- `GET /api/conversations/{id}/turns/{turn_id}/stream` reads along again, from the
  answer's first event;
- `POST /api/conversations/{id}/turns/{turn_id}/cancel` stops the turn.

A turn costs credits, and an account has only so many per session and per week
(`actio.usage`). Before a model is asked, the most the turn can cost is held. A turn
that doesn't fit is answered 429, with the moment the limit starts over, and nothing of
it is stored: the question was never asked.

An account's plan may also say how many answers it may have being written at once. A
turn that would be one more is answered 429 as well, before anything is kept or held.
And an account has only so many readers open (`actio.chat.readers`): joining a turn
beyond them is answered 429. The reader of the request that starts a turn is never
refused, and counts.

The models' providers, too, take only so much from the installation in a minute and a
day, which Actio counts (`actio.catalog`, ADR 0030). When some ready models
have room for a turn's request and none of those has budget left for it, the turn is
answered 429 with how long to wait, before anything is kept or held: the question was
never asked. When no model has room for it, Actio's count refuses nothing, and it is
answered so only when every ready model's provider said to wait.

The conversation's and the question's ids are chosen by whoever sends them, as a
browser does before it has heard from the server. The question's id also makes a
repeated request harmless: the same message is never asked twice.

What a turn's start does between its pace and its stream, from the model's chain to the
credits held, is written once below the routes, for whoever begins turns
(`actio.chat.starting`, ADR 0022, revision of 2026-12-17). The route keeps what is
HTTP's: the request, its pace, the problem each refusal is answered with, the stream's
first chunk and its opening, the commit, and the readers.
"""

import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import aclosing, suppress
from datetime import datetime, timedelta
from typing import Any, Self

from fastapi import APIRouter, Response
from fastapi.responses import StreamingResponse
from pydantic import ConfigDict, Field, field_validator, model_validator
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.types import Receive, Scope, Send

from actio.api import ui_stream
from actio.api.body import Body
from actio.api.catalog import not_ready
from actio.api.conversations import MessageMetadata, OwnConversation, TurnOut
from actio.api.dependencies import (
    NO_SESSION,
    AppResources,
    Clock,
    CurrentPrincipal,
    Database,
    Events,
    Models,
    NewId,
    Now,
    Readers,
    Runner,
    Tools,
    Usage,
)
from actio.api.described import Described
from actio.api.problems import Problem
from actio.api.rate_limits import Limits
from actio.api.usage import UNAVAILABLE
from actio.catalog import Catalog, UnknownModelError
from actio.chat import answering, attachments, context, starting, tree, turns
from actio.chat.answering import Ended, Halt
from actio.chat.events import EventsLostError, EventsUnavailableError, TurnEvents
from actio.chat.parts import TextPart
from actio.chat.readers import Reader, TooManyReadersError
from actio.chat.tools import Toolbox
from actio.chat.turns import Begun
from actio.core.budget import Budgets
from actio.identity.sessions import Principal
from actio.usage.limits import Account, LimitReachedError, UsageLimits, UsageUnavailableError

logger = logging.getLogger(__name__)
router = APIRouter(tags=["conversations"], responses=NO_SESSION)

MAX_QUESTION_CHARS = 100_000
"""The longest question accepted, in characters. Far more than a small model can read;
it is a bound on what gets stored, not a promise that a model will take it."""

KEEP_ALIVE_AFTER = timedelta(seconds=15)
"""How long a reader hears nothing before it is sent a line that says the connection is
alive. A model that is being loaded can be silent for a minute, and a proxy on the way
may close a connection that is."""

CANT_BE_READ = "Answers can't be written right now. Try again in a moment."
"""For the 503 when Valkey doesn't take what a turn streams: an answer nobody could
read along with isn't started."""

ATTACHED_AT_MOST = 10
"""How many documents one question may bring."""

NO_SUCH_DOCUMENT = "No such document."
"""For the 404 of a question that brings a document the account hasn't got."""

STILL_READ = "This document is still being read. Send the message again once it is ready."
"""For the 409 of a question that brings a document that is `waiting` or `embedding`."""

NOT_READ = (
    "This document couldn't be read, so no answer can rest on it. Take it out of the message."
)
"""For the 409 of a question that brings a document that `failed`."""

TOO_MANY_PASSAGES = (
    "This conversation's documents are more than can be searched for one answer. Start a"
    " new conversation for this document."
)
"""For the 409 of a question whose branch's documents, with those it brings, have more
passages than one answer is searched among (`search.PASSAGES_AT_MOST`)."""

NO_SUCH_TURN: dict[int | str, dict[str, Any]] = {
    404: {"description": "No such conversation, or no such turn in it."}
}


# A part of a turn's request, not a body itself: `TurnRequest` is the `Body` that is
# looked through, and this with it.
class NewMessage(Described):
    """A question, as its sender made it."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    """Chosen by the sender. Sending the same message again doesn't ask twice."""
    parts: list[TextPart] = Field(min_length=1, max_length=16)
    documents: list[uuid.UUID] = Field(default_factory=list, max_length=ATTACHED_AT_MOST)
    """The ids of documents of yours the question brings, from `GET /api/documents`, at
    most 10, each once and each `ready`. The answer to it is found in their passages and
    in those of the documents earlier questions of its branch brought, and so are the
    answers to the later questions of the branch. A document is kept while a
    conversation of yours holds it, and deleted with the last such conversation you
    delete. Left out: none."""

    @field_validator("documents")
    @classmethod
    def _each_once(cls, documents: list[uuid.UUID]) -> list[uuid.UUID]:
        if len(set(documents)) != len(documents):
            raise ValueError("a message names each document once")
        return documents

    @model_validator(mode="after")
    def _says_something(self) -> Self:
        length = sum(len(part.text) for part in self.parts)
        if not any(part.text.strip() for part in self.parts):
            raise ValueError("a message needs some text")
        if length > MAX_QUESTION_CHARS:
            raise ValueError(f"a message has at most {MAX_QUESTION_CHARS} characters")
        return self


class TurnRequest(Body):
    model_config = ConfigDict(extra="forbid")

    message: NewMessage | None = None
    """A new question to add and answer."""
    parent_id: uuid.UUID | None = None
    """With `message`: the answer it follows. Left out for a first question."""
    answer_to: uuid.UUID | None = None
    """Instead of `message`: a question that is already there, to answer again."""
    model: str | None = Field(default=None, max_length=32)
    """A model's `id` from `GET /api/models`. Left out: the default one."""
    thinking: bool = False
    """Ask the model to reason before it answers, if it can."""
    tools: bool = False
    """Let the model use the chat's tools for this answer, if it can. Today there are two,
    and a third where the installation has a web search: one tells the current date and
    time in a time zone, one reads the web page at an address and gives the model a part
    of its text, the first unless the model looks for a word or reads on, and one
    searches the web and gives the model the first results, each with its title, address
    and an excerpt. The model calls a tool when it chooses to; the server runs it, and
    asks the model again with what it gave: the model is asked five times in one answer
    at the most, the last time without tools. Each call is a part of the answer, and each
    time the model is asked costs credits, as a question does. A model that can't call
    tools is asked without them, and so is every model of an answer shown passages of
    documents. Asking for tools makes the question longer to the model, by the tools'
    descriptions, whether or not it calls one. Left out: no tools."""

    @model_validator(mode="after")
    def _asks_or_answers_again(self) -> Self:
        if (self.message is None) == (self.answer_to is None):
            raise ValueError(
                "send `message`, to ask something, or `answer_to`, to have a question "
                "answered again: one of the two"
            )
        if self.answer_to is not None and self.parent_id is not None:
            raise ValueError("`parent_id` goes with `message`")
        return self


@router.post(
    "/api/conversations/{conversation_id}/turns",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "The answer, as the AI SDK's UI message stream, version 1.",
            "content": {ui_stream.MEDIA_TYPE: {}},
        },
        403: {
            "description": "This installation can't answer from documents, having no model"
            " that embeds texts, and the message brings documents, or the conversation has"
            " some. Nothing is kept."
        },
        404: {
            "description": "No such conversation, or no such message in it; or no document"
            " of yours that the message brings, which `document_id` names. Nothing is kept."
        },
        409: {
            "description": "The message was sent before, or an answer is still being"
            " written. Or a document the message brings isn't ready, still being read or"
            " never to be read: `document_id` names it and `document_state` says where it"
            " is. Or the documents of the message's branch, with those it brings, have more"
            " passages than one answer is searched among: `passages` says how many they"
            " have, and `passages_at_most` how many at the most. Nothing is kept."
        },
        429: {
            "description": "Too many messages in a short time, or a usage limit is "
            "reached, or no model that could answer can take the message right now, the "
            "installation having reached the limits of its models' providers: "
            "`Retry-After` says how long to wait. For a usage limit, `window` names the "
            "one that is full, `resets_at` says when it starts over, and `alternatives` "
            "lists the models that cost nothing; for the providers' limits, `model` names "
            "the model asked. Or as many answers are being written as the plan allows at "
            "once, which `at_once` says: nobody knows when one ends, so there is no "
            "`Retry-After`."
        },
        503: {
            "description": "The model can't answer right now, nor can any model asked "
            "in its place: `model_status` says why the model itself can't. Or messages, "
            "or usage, can't be counted right now, or an answer couldn't be read along "
            "with. Or the conversation's documents can't be searched for the message right"
            " now, and it isn't answered without them. Or the server is taking in too much"
            " at once."
        },
    },
)
async def start_turn(
    conversation_id: uuid.UUID,
    body: TurnRequest,
    principal: CurrentPrincipal,
    db: Database,
    catalog: Models,
    limits: Limits,
    usage: Usage,
    events: Events,
    runner: Runner,
    readers: Readers,
    resources: AppResources,
    clock: Clock,
    now: Now,
    new_id: NewId,
    toolbox: Tools,
) -> StreamingResponse:
    """Ask a model something, and stream its answer.

    When the model can't answer before its first word, a model asked in its place does,
    as `GET /api/models` lists them (`then`). The turn is the asked model's all the
    same, and costs what a question to it costs: its `answered_by` says which model
    wrote the answer, and its `passed_over` why the model asked didn't. The stream says
    both from that model's first piece on.

    The answer is written whether or not this response is read to its end. To stop it,
    cancel the turn: closing the connection doesn't.

    A question may bring documents of yours (`documents`). The answer to it, and to
    every later question of its branch, is then written from passages of the documents
    the branch's questions brought, found for each question by its meaning and by its
    words, which the model is shown before the question. Before those passages it is
    also shown an outline of each of the documents that has headings, its headings,
    unless the outlines are too long together. A question that follows others on its
    branch is searched for with the three questions before it too, so that one that
    doesn't name its subject finds what they named. The turn's `passages` say which
    passages, from the stream's first event on. A question answered again is searched
    for in the documents of its branch, with the questions before it.

    With `tools`, the model may call the chat's tools, which the server runs: each call
    streams as a part of the answer, and the model goes on with what it gave."""
    # A model nobody offers is the request's own mistake, refused before its attempt is
    # counted: the turn's start looks it up again, by the same name.
    try:
        catalog.get(body.model)
    except UnknownModelError:
        raise Problem(422, f"No model is called {body.model!r}. See GET /api/models.") from None
    await limits.turn(principal.user_id)
    started = await _begun(
        db,
        body,
        conversation_id,
        principal,
        catalog,
        usage,
        resources.budgets,
        toolbox,
        new_id,
        now,
    )
    begun, answer_id = started.begun, started.answer_id
    turn = begun.turn
    # The stream begins before the turn does, with the turn as it starts. So whoever
    # finds a turn running also finds a stream to follow.
    start = {
        "type": "start",
        "messageId": str(answer_id),
        "messageMetadata": _metadata(
            begun, answer_id, TurnOut.of(turn, answer=None), turn.created_at
        ),
    }
    try:
        await events.open(turn.id, ui_stream.event(start))
    except EventsUnavailableError:
        await usage.release(started.reserved, now=now)
        raise Problem(503, CANT_BE_READ) from None
    try:
        await db.commit()
    except Exception:
        await usage.release(started.reserved, now=now)  # the turn never started
        await events.discard(turn.id)
        raise

    started.say_how_asked()
    runner.start(
        turn.id,
        lambda halt: _write(started, resources.database, clock, _Outlet(events, turn.id), halt),
    )
    # The turn has started: its own reader is part of it, however many the account has.
    return _following(events, turn.id, readers.start(principal.user_id))


@router.get(
    # `OwnConversation` takes the conversation's id from the path.
    "/api/conversations/{conversation_id}/turns/{turn_id}/stream",  # noqa: FAST003
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "The answer that is being written, from its beginning, in "
            "the same format as the turn's own response.",
            "content": {ui_stream.MEDIA_TYPE: {}},
        },
        204: {
            "description": "Nothing is being written: the turn has ended. Read the "
            "conversation for what it left."
        },
        **NO_SUCH_TURN,
        429: {
            "description": "The account already has six readers open, or more: "
            "responses that read along with a turn. Those of the requests that started "
            "the turns count, and are never refused."
        },
    },
)
async def follow_turn(
    turn_id: uuid.UUID,
    conversation: OwnConversation,
    principal: CurrentPrincipal,
    db: Database,
    events: Events,
    readers: Readers,
    now: Now,
) -> Response:
    """Read along with a turn that is being written: after a reload, after a lost
    connection, or from another window.

    The stream starts at the answer's first event, whenever it is joined, so that it
    can be read by itself."""
    await turns.give_up_on_stale(db, conversation.id, now=now)
    turn = await turns.get(db, conversation, turn_id)
    # Nothing more is read from the database: the connection isn't kept while the
    # answer streams.
    await db.commit()
    if turn is None:
        raise Problem(404, "This conversation has no such turn.")
    if turn.status != "running":
        return Response(status_code=204)
    try:
        reader = readers.join(principal.user_id)
    except TooManyReadersError as error:
        raise Problem(
            429, _too_many_readers(error.reading, error.at_once), limit="readers"
        ) from None
    return _following(events, turn.id, reader)


@router.post(
    "/api/conversations/{conversation_id}/turns/{turn_id}/cancel",  # noqa: FAST003 - as above
    responses=NO_SUCH_TURN,
)
async def cancel_turn(
    turn_id: uuid.UUID, conversation: OwnConversation, db: Database, runner: Runner, now: Now
) -> TurnOut:
    """Stop a turn that is being written. What it had written is kept, and counted, with
    what its model was sent to read: that also when nothing was written yet, once the
    model was asked.

    Answers once the turn is recorded, with the turn as it is then: `stopped`. A turn
    that had ended already is left as it ended, and answered the same way. So is one
    that this server can't stop, because the process that was writing it is gone: it
    says `running` until it is given up on, a minute after it was last heard from."""
    if await turns.get(db, conversation, turn_id) is None:
        raise Problem(404, "This conversation has no such turn.")
    await db.commit()  # the turn records itself, in a transaction of its own
    if not await runner.stop(turn_id):
        await turns.give_up_on_stale(db, conversation.id, now=now)
    turn = await turns.get(db, conversation, turn_id)
    answer = await turns.answer_of(db, turn) if turn is not None else None
    await db.commit()
    if turn is None:  # the conversation was deleted meanwhile
        raise Problem(404, "This conversation has no such turn.")
    return TurnOut.of(turn, answer=answer)


async def _begun(
    db: AsyncSession,
    body: TurnRequest,
    conversation_id: uuid.UUID,
    principal: Principal,
    catalog: Catalog,
    usage: UsageLimits,
    budgets: Budgets,
    toolbox: Toolbox,
    new_id: Callable[[], uuid.UUID],
    now: datetime,
) -> starting.Started:
    """Begin the turn the request asks for (`starting.begin`), or say as a problem why it
    can't begin. Nothing of it is committed."""
    question: starting.NewQuestion | starting.AnswerAgain
    if body.message is not None:
        question = starting.NewQuestion(
            body.message.id, body.message.parts, body.parent_id, body.message.documents
        )
    else:
        assert body.answer_to is not None  # noqa: S101 - the request model requires one of the two
        question = starting.AnswerAgain(body.answer_to)
    try:
        return await starting.begin(
            db,
            Account(principal.user_id, is_guest=principal.is_guest, own_plan=principal.own_plan),
            conversation_id,
            question,
            model=body.model,
            thinking=body.thinking,
            tools=body.tools,
            now=now,
            catalog=catalog,
            usage=usage,
            budgets=budgets,
            toolbox=toolbox,
            new_id=new_id,
        )
    except starting.NoModelReadyError as error:
        raise not_ready(error.model, error.state) from None
    except starting.CantReasonError as error:
        raise Problem(
            422, "This model can't reason before it answers.", model=error.model
        ) from None
    except starting.NotSearchedHereError:
        raise Problem(403, starting.NOT_SEARCHED_HERE) from None
    except starting.CantBeSearchedError:
        raise Problem(503, starting.CANT_BE_SEARCHED) from None
    except attachments.NoSuchDocumentError as error:
        raise Problem(404, NO_SUCH_DOCUMENT, document_id=str(error.document_id)) from None
    except attachments.NotReadyError as error:
        raise Problem(
            409,
            NOT_READ if error.state == "failed" else STILL_READ,
            document_id=str(error.document_id),
            document_state=error.state,
        ) from None
    except attachments.TooManyPassagesError as error:
        raise Problem(
            409, TOO_MANY_PASSAGES, passages=error.passages, passages_at_most=error.at_most
        ) from None
    except turns.NoSuchConversationError:
        raise Problem(404, "No such conversation.") from None
    except tree.NoSuchMessageError:
        raise Problem(404, "This conversation has no such message.") from None
    except tree.OutOfTurnError:
        raise Problem(
            409,
            "Questions and answers take turns: a question follows an answer, "
            "and only a question can be answered.",
        ) from None
    except turns.StillAnsweringError as error:
        raise Problem(
            409, "This conversation is still being answered.", turn_id=str(error.turn_id)
        ) from None
    except turns.AlreadyAskedError as error:
        if error.turn is None:
            raise Problem(409, "This message was already sent.") from None
        raise Problem(
            409,
            "This message was already sent.",
            turn_id=str(error.turn.id),
            turn_status=error.turn.status,
        ) from None
    except turns.IdTakenError:
        raise Problem(409, "This id is already in use. Choose another.") from None
    except turns.TooManyAnswersError as error:
        raise _too_many_answers(error.running, error.at_once) from None
    except starting.NoBudgetError as error:
        raise _no_budget(error) from None
    except UsageUnavailableError:
        raise Problem(503, UNAVAILABLE) from None
    except LimitReachedError as reached:
        raise _limit_reached(reached, now) from None


def _too_many_answers(running: int, at_once: int) -> Problem:
    """The 429 for a turn that would be one more answer than the plan allows at once.
    No `Retry-After`: nobody knows when an answer ends. `at_once` is the plan's limit."""
    return Problem(
        429, starting.too_many_answers(running, at_once), limit="answers_at_once", at_once=at_once
    )


def _no_budget(refused: starting.NoBudgetError) -> Problem:
    """The 429 for a turn that is refused for now (`starting.NoBudgetError`): some ready
    models of the asked model's chain have room for it, and none of those has budget left
    for it, by the look or by its provider's own wait; or none has room for it, and every
    ready one's provider said to wait. It says how long until one has, by what refused
    it, and the model asked, as the 503 names it: in its words by its title, and as
    `model` by its name. Another model on offer may answer at once. No `window`: it is no
    usage limit of the account's, and the provider's limit stays in the log."""
    seconds = refused.seconds
    return Problem(
        429,
        starting.no_budget(refused.title, seconds),
        headers={"Retry-After": str(seconds)},
        limit="providers_budget",
        retry_after=seconds,
        model=refused.model,
    )


def _too_many_readers(reading: int, at_once: int) -> str:
    """Why a join is refused: the account has as many readers open as it may, or more,
    since the reader of a turn just started is never refused."""
    to_close = reading - at_once + 1
    return (
        f"You already have {reading} windows or tabs reading answers as they are "
        f"written, and an account may have {at_once} at once. Close "
        f"{'one' if to_close == 1 else to_close} of them, and try again."
    )


def _limit_reached(reached: LimitReachedError, now: datetime) -> Problem:
    """The 429 for a turn that doesn't fit: which window is full, and when it starts
    over. The words are for a person, the same wherever a turn is begun
    (`starting.limit_reached`); the members beside them are for a page that wants to
    count down, or to offer a model that costs nothing."""
    window = reached.window  # `session` or `week`: the word reads as it is
    said = starting.limit_reached(reached, now)
    if reached.resets_at is None:
        return Problem(
            429,
            said,
            limit="usage",
            window=window,
            resets_at=None,
            alternatives=reached.alternatives,
        )
    seconds = starting.resets_in(reached.resets_at, now)
    return Problem(
        429,
        said,
        headers={"Retry-After": str(seconds)},
        limit="usage",
        retry_after=seconds,
        window=window,
        # Written as every other moment in this API is: in UTC, ending in `Z`.
        resets_at=reached.resets_at.isoformat().replace("+00:00", "Z"),
        alternatives=reached.alternatives,
    )


def _metadata(
    begun: Begun,
    answer_id: uuid.UUID | None,
    about: TurnOut,
    created_at: datetime,
) -> dict[str, Any]:
    """An answer's metadata, in the shape a message has in GET /api/conversations/{id}.
    A turn that wrote nothing, whose `answer_id` is `None`, adds no version to the
    question's answers."""
    versions = begun.earlier_answers if answer_id is None else [*begun.earlier_answers, answer_id]
    return MessageMetadata(
        parent_id=begun.turn.question_id, created_at=created_at, versions=versions, turn=about
    ).model_dump(mode="json")


class _Outlet:
    """Where a turn's chunks go: its stream of events, for as long as there is one.

    A turn doesn't depend on being read. When Valkey doesn't take a chunk, or the
    stream is gone, this stops sending and the turn runs on: its answer is recorded
    all the same. A stream with a hole in it would be worse than none, so what is left
    of it is deleted, and whoever was following is told that it was lost.
    """

    def __init__(self, events: TurnEvents, turn_id: uuid.UUID) -> None:
        self._events = events
        self._turn_id = turn_id
        self._open = True

    async def send(self, chunk: Mapping[str, Any]) -> None:
        if self._open:
            await self._put(self._events.append(self._turn_id, ui_stream.event(chunk)))

    async def end(self) -> None:
        """Send the stream's last line. Its readers stop there."""
        if self._open:
            await self._put(self._events.close(self._turn_id, ui_stream.DONE))

    async def keep(self) -> None:
        """Keep the stream while the turn runs: called with each of its beats."""
        if self._open:
            # If that fails, the next chunk finds out whether the stream is still there.
            with suppress(EventsUnavailableError):
                await self._events.keep(self._turn_id)

    async def _put(self, putting: Awaitable[bool]) -> None:
        try:
            taken = await putting
        except EventsUnavailableError:
            taken = False
        if not taken:
            self._open = False
            logger.warning(
                "turn %s: what it streams can't be kept any more; it runs on unread", self._turn_id
            )
            await self._events.discard(self._turn_id)


async def _write(
    started: starting.Started,
    open_session: async_sessionmaker[AsyncSession],
    clock: Callable[[], datetime],
    out: _Outlet,
    halt: Halt,
) -> None:
    """The turn itself, `started`, once it is committed: ask its models, the one it names
    and those that stand in for it, that are ready, and send what the one that answers
    writes as chunks, from `start-step` to `[DONE]` (`Started.answer`). `start` was sent
    when the stream was opened. Where a model that stands in answers, the answer's
    metadata is sent again before its first piece, saying which one and why.

    This runs in a task of its own (`actio.chat.running`), whoever reads."""
    begun = started.begun
    turn = begun.turn
    running = TurnOut.of(turn, answer=None)
    await out.send({"type": "start-step"})

    async def emit(step: answering.Step) -> None:
        nonlocal running
        if isinstance(step, answering.StandsIn):
            # The turn as it runs says who answers from here on, in the answer's metadata
            # as `start` said it: said again, since nobody knew it then. The turn's row
            # says it with its outcome.
            running = running.model_copy(
                update={"answered_by": step.answered_by, "passed_over": step.passed_over}
            )
            about = _metadata(begun, started.answer_id, running, turn.created_at)
            await out.send(ui_stream.metadata(about))
            return
        for chunk in ui_stream.for_step(step):
            await out.send(chunk)

    try:
        ended = await started.answer(
            emit=emit, halt=halt, clock=clock, open_session=open_session, on_beat=out.keep
        )
    except Exception:
        # Something of Actio's own failed. Readers are told, and read the conversation.
        await out.send({"type": "error", "errorText": answering.EXPLANATIONS["internal_error"]})
        await out.end()
        raise
    if ended.recorded != "recorded":
        # Its outcome wasn't recorded: the turn had been given up on meanwhile, or is
        # gone with its conversation. The stream says nothing of an ending that isn't
        # the record's. Readers are told, and read the conversation.
        lost = ui_stream.GIVEN_UP if ended.recorded == "left" else ui_stream.GONE
        await out.send({"type": "error", "errorText": lost})
        await out.end()
        return
    # By the id the answer is kept under: a message may have taken the one `start` named.
    about = _metadata(begun, ended.answer_id, _ended(running, ended), ended.at)
    if ended.ending.status == "failed":
        # A failed turn that was counted all the same, as one whose model called a tool,
        # can be the first to pass a share of a window, as any counted turn: said first.
        for warning in ended.warnings:
            await out.send(ui_stream.usage_warning(warning.bucket, warning.percent))
        # The details first: the chunk after them ends the stream for the reader.
        await out.send(ui_stream.metadata(about))
        explanation = answering.EXPLANATIONS[ended.ending.error or "internal_error"]
        if ended.credits:
            # Counted, and it cost something. A model that costs nothing is counted too,
            # for no credits: nothing was taken from the usage, so nothing is said of it.
            explanation = f"{explanation} {answering.COUNTED}"
        await out.send({"type": "error", "errorText": explanation})
    else:
        for warning in ended.warnings:
            await out.send(ui_stream.usage_warning(warning.bucket, warning.percent))
        await out.send({"type": "finish-step"})
        reason = ui_stream.FINISH_REASONS.get(ended.ending.finish_reason or "", "other")
        await out.send({"type": "finish", "finishReason": reason, "messageMetadata": about})
    await out.end()


def _following(events: TurnEvents, turn_id: uuid.UUID, reader: Reader) -> StreamingResponse:
    """The response that reads along with a turn, as `reader`."""
    return _Reading(reader, _read(events, turn_id))


class _Reading(StreamingResponse):
    """A response that reads along with a turn. Its reader counts against its account
    until the response is over, however that came about: the stream ended, the client
    left, something failed, or the client was gone before anything could be sent, and
    the stream was never read at all."""

    def __init__(self, reader: Reader, content: AsyncIterator[bytes]) -> None:
        super().__init__(content, media_type=ui_stream.MEDIA_TYPE, headers=ui_stream.HEADERS)
        self._reader = reader

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._reader.leave()


async def _read(events: TurnEvents, turn_id: uuid.UUID) -> AsyncIterator[bytes]:
    """What a turn has streamed, and goes on to stream, as server-sent events: from
    `start` to `[DONE]`, whenever the reading began."""
    silent = timedelta(0)
    try:
        # Closed with this response: a reader who leaves stops asking Valkey at once.
        async with aclosing(events.follow(turn_id)) as following:
            async for event in following:
                if event is not None:
                    silent = timedelta(0)
                    yield event
                    continue
                silent += events.tick
                if silent >= KEEP_ALIVE_AFTER:
                    silent = timedelta(0)
                    yield ui_stream.KEEP_ALIVE
    except (EventsLostError, EventsUnavailableError) as error:
        # The turn may be running on. Its reader can't tell from here, and is told so.
        logger.warning("turn %s: a reader lost its stream (%s)", turn_id, type(error).__name__)
        yield ui_stream.event({"type": "error", "errorText": ui_stream.LOST})
        yield ui_stream.DONE


def _ended(running: TurnOut, ended: Ended) -> TurnOut:
    """The turn as it was recorded, without reading it back. Its answer is what it
    wrote, which is what was stored."""
    ending = ended.ending
    usage, timings = ending.usage, ending.timings
    input_tokens = usage.input_tokens if usage else None
    output_tokens = usage.output_tokens if usage else None
    return running.model_copy(
        update={
            "status": ending.status,
            "finish_reason": ending.finish_reason,
            "error": ending.error,
            "input_tokens": input_tokens,
            "cached_input_tokens": usage.cached_input_tokens if usage else None,
            "output_tokens": output_tokens,
            "context_tokens": context.tokens_after(
                ending.parts,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                first_input_tokens=ending.first_input_tokens,
            ),
            "load_ms": timings.load_ms if timings else None,
            "prompt_ms": timings.prompt_ms if timings else None,
            "generation_ms": timings.generation_ms if timings else None,
            "credits": ended.credits,
            # Of its last request's hold, for a turn that asked its model again.
            "capped_by_usage": running.capped_by_usage
            if ending.capped_by_usage is None
            else ending.capped_by_usage,
            "first_word_at": ending.first_word_at,
            "first_word_tokens": ending.first_word_tokens,
            "answered_by": ending.answered_by,
            "passed_over": ending.passed_over,
            "finished_at": ended.at,
        }
    )
