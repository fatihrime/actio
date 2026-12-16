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
"""

import asyncio
import logging
import math
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import aclosing, suppress
from dataclasses import dataclass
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
from actio.api.rate_limits import Limits, in_words
from actio.api.usage import UNAVAILABLE
from actio.catalog import Embedder, OfferedModel, Spent, UnknownModelError
from actio.chat import answering, attachments, context, tree, turns
from actio.chat.answering import Ended, Halt
from actio.chat.events import EventsLostError, EventsUnavailableError, TurnEvents
from actio.chat.parts import TextPart
from actio.chat.readers import Reader, TooManyReadersError
from actio.chat.turns import Begun
from actio.core.budget import Budgets, BudgetsUnavailableError
from actio.identity.sessions import Principal
from actio.knowledge import search
from actio.knowledge.models import VECTOR_LENGTH
from actio.usage.limits import (
    Account,
    LimitReachedError,
    Reserved,
    UsageLimits,
    UsageUnavailableError,
)
from actio_llm import ChatRequest, LLMError, prompt_tokens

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

SEARCHED_WITHIN = timedelta(seconds=15)
"""How long a turn's question is given to be embedded, before the turn is refused. Its
own, shorter than its provider's time for the model that embeds, 90 s unless the models
file says otherwise: a person waits for it. A question of 16 tokens took 48 ms on the
development machine (ADR 0057, "Measured"); a question that follows others is embedded
with its second text in the same request, which took 47 ms with a second text of 169
characters, and 122 ms with one of 1,600, the most (ADR 0058, revision "a question that
follows others is searched with them too")."""

NOT_SEARCHED_HERE = (
    "This installation can't answer from documents: it has no model that embeds texts."
)
"""For the 403 of a turn that has documents where the models file names no model that
embeds texts: its question can't be embedded, and the turn would answer without them."""

CANT_BE_SEARCHED = (
    "The documents of this conversation can't be searched right now. Try again in a moment."
)
"""For the 503 of a turn that has documents and whose question couldn't be embedded: it
is refused, never answered without them."""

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
            " now, and it isn't answered without them."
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
    wrote the answer.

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
    try:
        offered = catalog.get(body.model)
    except UnknownModelError:
        raise Problem(422, f"No model is called {body.model!r}. See GET /api/models.") from None
    await limits.turn(principal.user_id)
    # The model, and those that stand in for it: one that isn't ready is passed over. By
    # what is known, without waiting while a model of the chain is ready by it: a person
    # waits for this, and the walk moves on when a `ready` that was old is wrong.
    chain = await catalog.chain_as_known(offered.name, now=now)
    if not chain.ready:
        raise not_ready(offered.name, chain.status.state)
    # Whether the turn can ask for reasoning is the first ready one's to say. It is asked
    # first, unless the request is larger than its room while another has room, when it
    # is passed over, or its budget has nothing left for the request while another's has,
    # when it is asked last (below). Neither changes what the turn may ask.
    if body.thinking and not chain.ready[0][1].thinking:
        raise Problem(422, "This model can't reason before it answers.", model=offered.name)

    plan = usage.plans.plan_for(is_guest=principal.is_guest, own_plan=principal.own_plan)
    # Whether the turn has documents, by what is known before it begins, holding nothing,
    # and the words its search asks with; then the transaction is ended, so that no
    # database connection is held while they are embedded: the pool's connections are
    # every request's.
    words = await _words_searched(db, body, conversation_id, principal.user_id)
    await db.commit()
    searching = None
    if words is not None:
        if catalog.embedder is None:
            raise Problem(403, NOT_SEARCHED_HERE)
        searching = await _embedded(catalog.embedder, words, conversation_id)
    begun = await _begin(
        db, body, conversation_id, principal.user_id, offered, new_id(), now, plan.answers_at_once
    )
    found = await found_for(db, begun, searching)
    # Before the passages, an outline of each of the turn's documents, its headings, in
    # the order they were attached: one statement, for a turn shown passages alone (ADR
    # 0058, revision "an outline of each document stands before its passages"). Read
    # before the turn's row is changed, below: after it, the session would write the row
    # for this statement, and once more when the transaction ends.
    outlines = (
        await search.outlines(db, [document.id for document in begun.documents]) if found else []
    )
    # Where each passage its model is shown came from, on the turn's row, said from the
    # stream's first chunk on (ADR 0059).
    turns.show(begun.turn, found)
    messages = context.for_model(begun.history, now=now, found=found, outlines=outlines)
    # Actio's guess at the prompt: what the credits are held by, what each model's room
    # is held against, and what a request is first counted as in a model's budget.
    tokens = prompt_tokens(messages)
    # The chat's tools, offered to each ready model that can call them, when the request
    # asks and the turn is shown no passages (ADR 0068): those models are told so, and
    # the others are asked as without them. Where the chain has both, the guess is the
    # larger of the two readings.
    offering = body.tools and bool(toolbox) and not found
    told_of_tools = context.for_model(begun.history, now=now, tools=True) if offering else messages
    if offering and any(status.tools for _, status in chain.ready):
        tokens = max(tokens, prompt_tokens(told_of_tools, toolbox.specs))
    # What the providers' plans have left for the request, for each ready model that has
    # a budget (ADR 0030). A look that can't be had refuses nothing by itself, and has
    # nobody asked last for a budget's count: the log says so below, with the turn's id,
    # or with the conversation's when the turn is refused for now all the same.
    try:
        spent = await chain.look(resources.budgets, tokens, now=now)
        unread = None
    except BudgetsUnavailableError as error:
        spent, unread = {}, type(error.__cause__).__name__
    # And each ready model whose provider said to wait, until that is over: it has no
    # budget left meanwhile, whatever the look said, or whether it could be had.
    spent = chain.with_own_waits(spent, now)
    # Which ready models keep failing, by their breakers, now (ADR 0031): decided here
    # once, and never again while the turn runs.
    failing = chain.failing(now)
    # Who is asked, in which order: a ready model whose room is smaller than the guess is
    # passed over while another has room, and one that has no budget left for the
    # request, by the look or by its provider's word, is asked after those that have
    # some. When no model with room has budget, the turn is refused for now; when none
    # has room, a guess never refuses a turn: when none has budget either, only a
    # provider's word has a model asked last, or the turn refused when every one's
    # provider said to wait. Within each of those, one that keeps failing is asked after
    # those that don't, which refuses nothing.
    asked = chain.asked_with(tokens, spent, failing)
    if asked.refused is not None:
        # Before anything is committed or held: nothing of the turn is left behind, and
        # the credits are never touched. By the conversation's id: the turn's row is
        # rolled back. Names and numbers alone. A look that couldn't be had is said
        # first, as it is below for a turn that runs.
        if unread is not None:
            logger.warning(
                "conversation %s: the models' budgets couldn't be read (%s), and by Actio's"
                " own count each is taken to have some left",
                conversation_id,
                unread,
            )
        logger.warning(
            "conversation %s: no model has budget left for the request, which is refused"
            " for about %d s: %s",
            conversation_id,
            asked.refused.seconds,
            asked.waits(),
        )
        raise _no_budget(offered, asked.refused)
    # Before anything is committed: a turn that is refused here leaves nothing behind.
    # The credits are held for the asked model, at its price, whoever answers.
    reserved = await _reserve(usage, db, principal, begun, offered, tokens, now)
    turn = begun.turn
    turn.capped_by_usage = reserved.capped
    answer_id = new_id()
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
        await usage.release(reserved, now=now)
        raise Problem(503, CANT_BE_READ) from None
    try:
        await db.commit()
    except Exception:
        await usage.release(reserved, now=now)  # the turn never started
        await events.discard(turn.id)
        raise

    for passed, status in chain.passed_over:
        logger.warning(
            "turn %s: model %s is %s, and is passed over", turn.id, passed.name, status.state
        )
    for passed in asked.too_small:
        # Numbers alone: never a word of the question.
        logger.warning(
            "turn %s: model %s has room for %d tokens, and the request is about %d: it is"
            " passed over",
            turn.id,
            passed.name,
            passed.room,
            tokens,
        )
    if unread is not None:
        logger.warning(
            "turn %s: the models' budgets couldn't be read (%s), and by Actio's own count each"
            " is taken to have some left",
            turn.id,
            unread,
        )
    for passed, short in asked.spent:
        logger.warning(
            "turn %s: model %s has no budget left for the request for about %d s (%s): it is"
            " asked after those that have",
            turn.id,
            passed.name,
            short.seconds,
            short.limit,
        )
    for passed, said in asked.failing:
        if said.wait is None:
            logger.warning(
                "turn %s: model %s is failing, and it is asked after models that aren't while"
                " one request tries it",
                turn.id,
                passed.name,
            )
        else:
            logger.warning(
                "turn %s: model %s is failing, and for about %d s more it is asked after models"
                " that aren't",
                turn.id,
                passed.name,
                said.seconds,
            )
    asking = [
        answering.Asking(
            model,
            ChatRequest(
                model=model.model,
                messages=told_of_tools if offering and status.tools else messages,
                tools=toolbox.specs if offering and status.tools else (),
                # No more than was held for the asked model, whoever answers.
                max_output_tokens=min(model.max_output_tokens, reserved.max_output_tokens),
                context_window=model.context_window,
                # A model that reasons by default must be told not to. One that can't
                # reason must not be told anything: its server refuses the setting.
                thinking=body.thinking if status.thinking else None,
            ),
        )
        for model, status in asked.models
    ]
    # What a later request of the turn needs, when its model calls a tool: the tools,
    # and whose credits it holds, for the asked model's longest answer, under an id of
    # the route's maker; and what each of its calls is handed beside its request's
    # messages, the addresses the branch's earlier answers' tools gave (ADR 0074).
    tooled = (
        answering.Tooled(
            toolbox,
            Account(principal.user_id, is_guest=principal.is_guest, own_plan=principal.own_plan),
            offered.max_output_tokens,
            new_id,
            context.earlier_addresses(begun.history),
        )
        if offering
        else None
    )
    runner.start(
        turn.id,
        lambda halt: _write(
            begun,
            asking,
            answer_id,
            resources.database,
            clock,
            usage,
            reserved,
            _Outlet(events, turn.id),
            halt,
            account=principal.user_id,
            budgets=resources.budgets,
            tokens=tokens,
            ask_for_title=catalog.titles is not None,
            tooled=tooled,
        ),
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
    """Stop a turn that is being written. What it had written is kept, and counted.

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


async def _begin(
    db: AsyncSession,
    body: TurnRequest,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    offered: OfferedModel,
    turn_id: uuid.UUID,
    now: datetime,
    answers_at_once: int | None,
) -> Begun:
    """Start the turn, or say as a problem why it can't start."""
    shared: dict[str, Any] = {
        "user_id": user_id,
        "conversation_id": conversation_id,
        "model": offered.name,
        "thinking": body.thinking,
        "turn_id": turn_id,
        "now": now,
        "answers_at_once": answers_at_once,
    }
    try:
        if body.message is not None:
            return await turns.ask(
                db,
                message_id=body.message.id,
                parent_id=body.parent_id,
                parts=list(body.message.parts),
                documents=body.message.documents,
                **shared,
            )
        assert body.answer_to is not None  # noqa: S101 - the request model requires one of the two
        return await turns.answer_again(db, question_id=body.answer_to, **shared)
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


@dataclass(frozen=True, slots=True)
class Searching:
    """What a turn's search asks with, each text with its vector: the question's own
    (`search.asked_with`), and for a question that follows others on its branch, the
    question with those before it (`search.asked_after`), `None` for one that follows
    none."""

    asked: search.Sought
    after: search.Sought | None = None


async def _words_searched(
    db: AsyncSession, body: TurnRequest, conversation_id: uuid.UUID, user_id: uuid.UUID
) -> list[str] | None:
    """The question's words, then those of the questions of its branch before it, newest
    first, `turns.QUESTIONS_BEFORE` at the most, when the turn has documents by what is
    known before it begins, holding nothing; else `None`. It has when the message brings
    some, or when the conversation, the account's own, has a document attached on any
    branch, one statement. Then, for a new question that follows an answer, the questions
    up from that answer are read, two statements; for a question answered again, the
    question and those up from it, and a question that isn't there, or isn't a question,
    is `None`, and `_begin` says so. All by the account's id: of another account's
    conversation nothing is read."""
    # What is read here is what the branch holds when the turn begins: a message's
    # parent never changes, and a message is never changed once written. So nothing is
    # looked at again once the conversation is held.
    if body.message is not None:
        if not body.message.documents and not await attachments.attached_in(
            db, conversation_id, user_id=user_id
        ):
            return None
        before = (
            []
            if body.parent_id is None
            else await turns.questions_up_from(
                db,
                conversation_id,
                body.parent_id,
                user_id=user_id,
                at_most=turns.QUESTIONS_BEFORE,
            )
        )
        return [context.asked_in(body.message.parts)] + [
            context.asked_in(question.parts) for question in before
        ]
    assert body.answer_to is not None  # noqa: S101 - the request model requires one of the two
    if not await attachments.attached_in(db, conversation_id, user_id=user_id):
        return None
    up = await turns.questions_up_from(
        db, conversation_id, body.answer_to, user_id=user_id, at_most=turns.QUESTIONS_BEFORE + 1
    )
    if not up or up[0].id != body.answer_to:
        return None
    return [context.asked_in(question.parts) for question in up]


async def _embedded(
    embedder: Embedder, words: Sequence[str], conversation_id: uuid.UUID
) -> Searching:
    """What a search asks with of `words`, the question's and those of the questions
    before it, newest first, each text with its vector, which `embedder` makes: the
    question's own (`search.asked_with`), and the question with those before it
    (`search.asked_after`) unless there is no such text, both in one request, given
    `SEARCHED_WITHIN` of its own. Its model's error, the time over, another number of
    vectors than texts, or a vector of another length than a passage's, is the 503 of
    `CANT_BE_SEARCHED`, with one warning, the conversation's id and the error's kind or
    the two numbers: never the error's text, which a server may write the question into,
    nor a question."""
    question, *before = words
    texts = [search.asked_with(question)]
    after = search.asked_after(question, before)
    if after is not None:
        texts.append(after)
    try:
        async with asyncio.timeout(SEARCHED_WITHIN.total_seconds()):
            vectors = await embedder.embed(texts)
    except (LLMError, TimeoutError) as error:
        logger.warning(
            "conversation %s: its question couldn't be embedded (%s), and is refused",
            conversation_id,
            type(error).__name__,
        )
        raise Problem(503, CANT_BE_SEARCHED) from None
    if len(vectors) != len(texts):
        logger.warning(
            "conversation %s: its question was embedded as %d vectors, where %d texts were"
            " sent, and is refused",
            conversation_id,
            len(vectors),
            len(texts),
        )
        raise Problem(503, CANT_BE_SEARCHED)
    for vector in vectors:
        if len(vector) != VECTOR_LENGTH:
            logger.warning(
                "conversation %s: its question was embedded as %d numbers, where a"
                " passage's vector has %d, and is refused",
                conversation_id,
                len(vector),
                VECTOR_LENGTH,
            )
            raise Problem(503, CANT_BE_SEARCHED)
    return Searching(
        search.Sought(texts[0], vectors[0]),
        None if after is None else search.Sought(after, vectors[1]),
    )


async def found_for(
    db: AsyncSession, begun: Begun, searching: Searching | None
) -> list[search.Found]:
    """The passages of the turn's documents found for its question, by what its search
    asks with, `searching`, the question's own text and for a question that follows
    others the second one too: none for a turn whose branch has no documents. A turn that
    turns out to have documents and no vector, its look having found none before they
    were attached meanwhile, is refused, the 503 of `CANT_BE_SEARCHED`: never searched by
    its words alone, and never embedded while its conversation is held."""
    if not begun.documents:
        return []
    if searching is None:
        logger.warning(
            "conversation %s: documents were attached before its turn began, its question"
            " wasn't embedded, and is refused",
            begun.conversation.id,
        )
        raise Problem(503, CANT_BE_SEARCHED)
    return await search.find(
        db,
        [document.id for document in begun.documents],
        asked=searching.asked,
        after=searching.after,
    )


def _too_many_answers(running: int, at_once: int) -> Problem:
    """The 429 for a turn that would be one more answer than the plan allows at once.
    No `Retry-After`: nobody knows when an answer ends. `at_once` is the plan's limit."""
    if running == 1:
        said = (
            "An answer is already being written for you, and your plan allows one at a "
            "time. Wait for it to finish, or stop it."
        )
    else:
        share = "as many as" if running == at_once else "more than"
        said = (
            f"{running} answers are already being written for you, {share} your plan "
            "allows at once. Wait for one to finish, or stop one."
        )
    return Problem(429, said, limit="answers_at_once", at_once=at_once)


def _no_budget(offered: OfferedModel, refused: Spent) -> Problem:
    """The 429 for a turn that is refused for now (`Asked.refused`): some ready models
    of the chain of `offered`, the model asked, have room for it, and none of those has
    budget left for it, by the look or by its provider's own wait; or none has room for
    it, and every ready one's provider said to wait. It says how long until one has, by
    what refused it, and the model asked, as the 503 names it: in its words by its
    title, and as `model` by its name. Another model on offer may answer at once. No
    `window`: it is no usage limit of the account's, and the provider's limit stays in
    the log."""
    seconds = refused.seconds
    return Problem(
        429,
        f"{offered.title} can't take this message right now: this installation has reached"
        f" a limit of its models' providers. Try again in {in_words(seconds)}.",
        headers={"Retry-After": str(seconds)},
        limit="providers_budget",
        retry_after=seconds,
        model=offered.name,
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


async def _reserve(
    usage: UsageLimits,
    db: AsyncSession,
    principal: Principal,
    begun: Begun,
    offered: OfferedModel,
    prompt: int,
    now: datetime,
) -> Reserved:
    """Hold the credits the turn may cost, or say as a problem why it can't run: for
    `offered`, the model the turn asks, at its price and up to its longest answer, for
    a prompt of about `prompt` tokens.

    The hold lasts as long as a turn may stay `running`: one that outlives it is given
    up on, and gets nothing counted.
    """
    try:
        return await usage.reserve(
            db,
            Account(principal.user_id, is_guest=principal.is_guest, own_plan=principal.own_plan),
            begun.turn.id,
            key_id=None,  # a session asked: a turn names no API key
            model=offered.name,
            prompt_tokens=prompt,
            max_output_tokens=offered.max_output_tokens,
            hold_for=turns.STALE_AFTER,
            now=now,
        )
    except UsageUnavailableError:
        raise Problem(503, UNAVAILABLE) from None
    except LimitReachedError as reached:
        raise _limit_reached(reached, now) from None


def _limit_reached(reached: LimitReachedError, now: datetime) -> Problem:
    """The 429 for a turn that doesn't fit: which window is full, and when it starts
    over. The words are for a person; the members beside them are for a page that
    wants to count down, or to offer a model that costs nothing."""
    window = reached.window  # `session` or `week`: the word reads as it is
    if reached.resets_at is None:
        return Problem(
            429,
            f"This message alone needs more than your plan allows in a {window}.",
            limit="usage",
            window=window,
            resets_at=None,
            alternatives=reached.alternatives,
        )
    seconds = max(1, math.ceil((reached.resets_at - now).total_seconds()))
    return Problem(
        429,
        f"You've reached your usage limit for this {window}. It resets in {in_words(seconds)}.",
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
    answer_id: uuid.UUID,
    about: TurnOut,
    created_at: datetime,
    *,
    written: bool = True,
) -> dict[str, Any]:
    """An answer's metadata, in the shape a message has in GET /api/conversations/{id}.
    A turn that wrote nothing adds no version to the question's answers."""
    versions = [*begun.earlier_answers, answer_id] if written else begun.earlier_answers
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
    begun: Begun,
    asking: Sequence[answering.Asking],
    answer_id: uuid.UUID,
    open_session: async_sessionmaker[AsyncSession],
    clock: Callable[[], datetime],
    usage: UsageLimits,
    reserved: Reserved,
    out: _Outlet,
    halt: Halt,
    *,
    account: uuid.UUID,
    budgets: Budgets,
    tokens: int,
    ask_for_title: bool,
    tooled: answering.Tooled | None = None,
) -> None:
    """The turn itself: ask the models of `asking`, the one it names and those that
    stand in for it, that are ready, and send what the one that answers writes as
    chunks, from `start-step` to `[DONE]`. `start` was sent when the stream was opened.
    At a model's gate, the turn waits as the answer of `account`, the account that asked
    it. What each request to a model takes of its budget is counted in `budgets`, from
    `tokens`, the guess at the prompt. `ask_for_title`: a model is named for titles, and
    the conversation's first turn that completes asks it for one (`turns.finish`).
    `tooled`: what the turn needs to run the tools its model calls, and to ask it again.

    This runs in a task of its own (`actio.chat.running`), whoever reads."""
    turn = begun.turn
    running = TurnOut.of(turn, answer=None)
    await out.send({"type": "start-step"})

    async def emit(step: answering.Step) -> None:
        for chunk in ui_stream.for_step(step):
            await out.send(chunk)

    try:
        ended = await answering.answer(
            asking,
            model=turn.model,
            account=account,
            conversation_id=turn.conversation_id,
            turn_id=turn.id,
            answer_id=answer_id,
            open_session=open_session,
            clock=clock,
            usage=usage,
            reserved=reserved,
            budgets=budgets,
            tokens=tokens,
            emit=emit,
            halt=halt,
            on_beat=out.keep,
            ask_for_title=ask_for_title,
            tooled=tooled,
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
    about = _metadata(
        begun, answer_id, _ended(running, ended), ended.at, written=bool(ended.ending.parts)
    )
    if ended.ending.status == "failed":
        # A failed turn that was counted all the same, as one whose model called a tool,
        # can be the first to pass a share of a window, as any counted turn: said first.
        for warning in ended.warnings:
            await out.send(ui_stream.usage_warning(warning.bucket, warning.percent))
        # The details first: the chunk after them ends the stream for the reader.
        await out.send({"type": "message-metadata", "messageMetadata": about})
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
            "finished_at": ended.at,
        }
    )
