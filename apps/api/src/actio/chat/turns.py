"""Turns: starting one, and recording how it ended.

A turn is one attempt to answer a question. Starting it writes everything that must
exist before a model is asked anything, in one transaction:

- the conversation, if this is its first question;
- the question, unless an existing one is being answered again, with the documents it
  brings attached to it (`actio.chat.attachments`);
- the turn itself, marked `running`.

So a question never exists without the turn that is answering it. A turn answers from
the documents attached on its branch, which it is begun with, and keeps where each
passage its model is shown of them came from (`show`, `Shown`). Finishing a turn
writes the answer, if the model produced anything, and how the turn ended. The first
turn of a conversation that completes also asks a model for the conversation's title,
when a model is named for that (`actio.chat.titles`).

One turn runs at a time in a conversation. While it runs, the process that writes its
answer says every few seconds that it is still at it, and saves what the answer holds so
far, its draft (`still_alive`). A turn whose process died would otherwise block its
conversation for ever, so one that has been silent for too long is given up on, as
`interrupted`, with its draft as its answer: the next time someone looks at its
conversation (`give_up_on_stale`), and by the worker, which goes through the turns of
every conversation, those nobody looks at too (`give_up_on_stale_everywhere`).

An account may also have only so many answers being written at once, in all its
conversations together, when its plan says so: see `being_written`. A turn that would
be one too many is refused before anything of it is kept.

These functions never commit, and take the time as `now`.
"""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from sqlalchemy import BigInteger, ColumnElement, and_, func, literal, not_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from actio.chat import attachments, context, conversations, titles, tree
from actio.chat.models import Conversation, Message, Turn
from actio.chat.parts import Part, from_stored
from actio.core import jobs
from actio.core.ids import new_id
from actio.knowledge.models import Document, Kind
from actio.knowledge.search import Found
from actio_llm import Timings, Usage

logger = logging.getLogger(__name__)

BEAT = timedelta(seconds=15)
"""How often a running turn says that it is alive, and saves its draft."""

STALE_AFTER = timedelta(seconds=60)
"""A running turn that hasn't said it is alive for this long is taken for dead. Four
beats: a process that is only slow, or a database that was away for a moment, misses
one or two. It is also how long the credits held for a turn stay held without being
renewed, and how long what it streams is kept."""

STALE_BATCH = 500
"""How many stale turns one run of `give_up_on_stale_everywhere` gives up on at most."""

QUESTIONS_BEFORE = 3
"""How many of the questions of its branch before it a question is searched with, the
newest first, besides its own words (`questions_up_from`, `search.asked_after`). Measured
on two made-up handbooks of 244 passages each, every section with 29 near twins (ADR
0058, revision "a question that follows others is searched with them too"): with the one
before, a second follow-up in a row had its section among the six shown 0.11 and 0.13
of the time, no better than with none, 0.13 and 0.18; with three, a third in a row had
0.53 and 0.78, and a first follow-up 0.78 and 0.85. More was not measured, and each
further question may be about something else: a second follow-up whose third question
before was about another model fell from 0.74 and 0.81, with two, to 0.46 and 0.67."""

_UNIQUE_VIOLATION = "23505"  # Postgres's code for "this value is already taken"


class NoSuchConversationError(Exception):
    """The account has no conversation with this id."""


class StillAnsweringError(Exception):
    """The conversation already has a turn that is running."""

    def __init__(self, turn_id: uuid.UUID) -> None:
        super().__init__(str(turn_id))
        self.turn_id = turn_id


class TooManyAnswersError(Exception):
    """The account has as many answers being written as its plan allows at once."""

    def __init__(self, running: int, at_once: int) -> None:
        super().__init__(f"{running} of {at_once}")
        self.running = running
        """How many are being written."""
        self.at_once = at_once
        """How many the plan allows at once."""


class AlreadyAskedError(Exception):
    """This very message was sent before: the request is a repeat, not a new question."""

    def __init__(self, turn: Turn | None) -> None:
        super().__init__()
        self.turn = turn
        """The last turn that answered it, or tried to."""


class IdTakenError(Exception):
    """The id chosen for a new conversation or a new message belongs to something else."""


type Recorded = Literal["recorded", "left", "gone"]
"""What became of a turn's outcome when it was written: see `finish`."""


@dataclass(frozen=True, slots=True)
class Begun:
    """A turn that has started, and what a model needs to answer it."""

    conversation: Conversation
    turn: Turn
    history: list[Message]
    """The branch that ends at the question, first message first: what the model is
    shown. Nothing from the branches beside it."""
    earlier_answers: list[uuid.UUID]
    """The answers the question already has, oldest first."""
    documents: list[Document]
    """The documents attached to the messages of `history`, the question's own included,
    in the order they were attached, each once: what the turn answers from. Empty for a
    turn whose branch has none."""


@dataclass(frozen=True, slots=True)
class Question:
    """A question of a conversation, by its id, and its parts as it was asked."""

    id: uuid.UUID
    parts: list[Part]


@dataclass(frozen=True, slots=True)
class Ending:
    """How a turn ended, and what it produced."""

    status: Literal["completed", "stopped", "failed", "interrupted"]
    """`stopped`: whoever asked stopped it. `interrupted`: the process that wrote it was
    shutting down."""
    parts: list[Part] = field(default_factory=list)
    """What the model wrote, whole or not. Empty when it wrote nothing."""
    finish_reason: str | None = None
    error: str | None = None
    usage: Usage | None = None
    timings: Timings | None = None
    first_input_tokens: int | None = None
    """For a turn that asked its model again after a call of a tool (ADR 0068), whose
    `usage` is its last request's: what its first request read, by its model's server's
    count, which what the conversation takes of the window is reckoned from
    (`actio.chat.context.tokens_after`). `None` for a turn of one request, for one whose
    first request's count can't be right or wasn't said (`actio.chat.answering`), for
    every ending but `completed` with its model's last event, and for a turn that is
    given up on, as for `first_word_at`."""
    first_word_at: datetime | None = None
    """When the first piece of the answer came, its reasoning included. `None` when the
    model wrote nothing, and for a turn that is given up on: its process said nothing of
    it."""
    first_word_tokens: int | None = None
    """How many of `usage.output_tokens` the model's server had counted when the first
    piece of the answer came, that piece's included, for a server that counts as it
    writes: with what it thought unseen before it. `None` when the server said no count
    with its first piece, or one that can't be right (`actio.chat.answering`), for every
    ending but `completed` with a count the turn keeps, and for a turn that is given up
    on, as for `first_word_at`."""
    answered_by: str | None = None
    """The name of the model that wrote the answer: the one asked, or one asked in its
    place. `None` when no model handed anything on, and for a turn that is given up on,
    as for `first_word_at`."""
    passed_over: str | None = None
    """Why the turn's own model didn't write the answer: set exactly when `answered_by`
    is set and names another model, and `None` otherwise. Where that model was tried in
    this turn and failed before its first word, the code of that failure
    (`actio.chat.answering.code_for`); otherwise why it wasn't asked first, by the turn's
    start (`actio.catalog.why_not_first`): `unreachable`, `missing`, `room`, `limit` or
    `failing`. A turn's alone: a request of the developer gateway's says none."""
    capped_by_usage: bool | None = None
    """For a turn that asked its model again after a call of a tool (ADR 0068): whether
    the credits held for its last request left that request's answer less room than was
    asked for, which the turn's record then says in the place of what its first hold
    said, since its reason for stopping is that request's. `None` for a turn of one
    request, and for one that is given up on: the record keeps what it said when the
    turn began."""


class Draft(BaseModel):
    """What a running turn's answer holds so far, saved on the turn's row with each beat
    (`still_alive`), as one JSON object. A turn whose process died is given up on with
    it as its answer.

    Read and written through this class only, which checks its shape both ways. The
    parts are in their stored form (`actio.chat.parts`)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    answer_id: uuid.UUID
    """The id the answer's message will have, unless a message takes it by then: the one
    the turn's stream has named to its readers."""
    parts: list[Part]
    """What the model had written by the beat, reasoning and text, and its calls of the
    chat's tools as they stood then: one whose tool was running, as asked for."""


class Shown(BaseModel):
    """Where a passage a turn's model was shown came from, never its text (ADR 0059). A
    turn's `passages` are a JSON list of these, in the order shown, written when the turn
    begins (`show`) and never again.

    Read and written through this class only, which checks their shape both ways. A
    record of what was shown: the document's id and its name as they were when the turn
    began, which stay when the document is deleted."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    number: int = Field(ge=1)
    """The number the model was shown it under (`context.numbered`), which its answer
    names it by, as `[1]`."""
    document_id: uuid.UUID
    document_name: str
    """As it is stored: not as a block's opening line writes it."""
    document_kind: Kind
    position: int = Field(ge=0)
    """Which of its document's passages it is, from 0."""
    page: int | None = Field(ge=1)
    """The page of a PDF it begins on. `None` for the other kinds."""
    heading: str | None
    """The headings above it, outermost first, joined by ` > `. `None` under none."""


_SHOWN = TypeAdapter(list[Shown])
"""A turn's `passages`, as the column holds them."""


def show(turn: Turn, found: Sequence[Found]) -> None:
    """Keep on `turn`, a turn that has just begun, where each passage of `found` came
    from, numbered as its model is shown them (`context.numbered`), in their order: never
    their text. A turn shown none keeps nothing. Called once, when the turn begins: no
    ending touches what it keeps, so a turn stopped, failed, interrupted or given up on
    says it still."""
    if not found:
        return
    turn.passages = _SHOWN.dump_python(
        [
            Shown(
                number=number,
                document_id=passage.document_id,
                document_name=passage.name,
                document_kind=passage.kind,
                position=passage.position,
                page=passage.page,
                heading=passage.heading,
            )
            for number, passage in context.numbered(found)
        ],
        mode="json",
    )


def shown_to(turn: Turn) -> list[Shown]:
    """Where each passage `turn`'s model was shown came from, in the order shown: none
    for a turn shown none. A record this code can't read, written by another version of
    it, says none either, and the log says so, by the turn's id alone: it never fails a
    read of the conversation."""
    if turn.passages is None:
        return []
    try:
        return _SHOWN.validate_python(turn.passages)
    except ValidationError:
        # Not the error itself: it quotes the record, a document's name and its headings
        # among it, and what people wrote stays out of the log.
        logger.warning(
            "turn %s: what its model was shown couldn't be read, and none is said", turn.id
        )
        return []


async def ask(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    parent_id: uuid.UUID | None,
    parts: list[Part],
    model: str,
    thinking: bool,
    turn_id: uuid.UUID,
    now: datetime,
    answers_at_once: int | None = None,
    documents: Sequence[uuid.UUID] = (),
) -> Begun:
    """Add a question to a conversation and start the turn that answers it.

    The conversation and the question get the ids their sender chose. A conversation
    that doesn't exist yet is created by its first question, one with no `parent_id`.
    The documents the question brings, `documents`, the account's own, are attached to
    it, in their order (`attachments.attach`).

    Raises `AlreadyAskedError` when this message was sent before, so that sending a
    request twice never asks twice, nor attaches anything again. Raises
    `TooManyAnswersError` when the account already has `answers_at_once` answers being
    written, the most its plan allows; `None`: the plan has no such limit. Raises what
    `attachments.attach` raises for a document that can't be attached.
    """
    conversation = await conversations.get(db, conversation_id, user_id=user_id, to_change=True)
    if conversation is None:
        if parent_id is not None:
            raise NoSuchConversationError
        conversation = await _create(db, conversation_id, user_id=user_id, parts=parts, now=now)
    else:
        # Before the message's id is looked up: a stale turn is given up on with its
        # draft as its answer, which is a message too, and may have the very id this
        # one comes under.
        await give_up_on_stale(db, conversation.id, now=now)
    earlier = await db.get(Message, message_id)
    if earlier is not None:
        if earlier.conversation_id == conversation.id and earlier.role == "user":
            raise AlreadyAskedError(await latest_for(db, conversation, earlier.id))
        raise IdTakenError
    await _require_free(db, conversation)
    await _require_room(db, user_id, answers_at_once, now=now)
    question = await tree.append(
        db,
        conversation,
        message_id=message_id,
        parent_id=parent_id,
        role="user",
        parts=parts,
        now=now,
    )
    return await _begin(
        db, conversation, question, model, thinking, turn_id, now, attaching=documents
    )


async def answer_again(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    question_id: uuid.UUID,
    model: str,
    thinking: bool,
    turn_id: uuid.UUID,
    now: datetime,
    answers_at_once: int | None = None,
) -> Begun:
    """Start a turn that answers an existing question once more.

    The new answer will stand beside the earlier ones, as another version. Meanwhile
    the conversation shows the branch that ends at the question. `answers_at_once` is
    as for `ask`. It brings no document: it answers from those of the question's branch.
    """
    conversation = await conversations.get(db, conversation_id, user_id=user_id, to_change=True)
    if conversation is None:
        raise NoSuchConversationError
    question = await db.scalar(
        select(Message).where(Message.conversation_id == conversation.id, Message.id == question_id)
    )
    if question is None:
        raise tree.NoSuchMessageError
    if question.role != "user":
        raise tree.OutOfTurnError
    await give_up_on_stale(db, conversation.id, now=now)
    await _require_free(db, conversation)
    await _require_room(db, user_id, answers_at_once, now=now)
    conversation.current_leaf_id = question.id
    conversation.last_active_at = now
    return await _begin(db, conversation, question, model, thinking, turn_id, now)


async def finish(
    db: AsyncSession,
    conversation_id: uuid.UUID,
    turn_id: uuid.UUID,
    ending: Ending,
    *,
    answer_id: uuid.UUID,
    now: datetime,
    credits: int | None = None,
    ask_for_title: bool = False,
) -> tuple[Recorded, uuid.UUID | None]:
    """Record how a turn ended, and write its answer if the model produced anything.

    The answer is written under `answer_id`, the id its readers were told, unless a
    message has it already: whoever sends a message chooses its id, so a reader can give
    one that very id while the answer is written. Then the answer is written under an id
    made here, and the log says so: it was read, so it is kept, and paid for, as any.

    `credits` is what the turn cost its account, when it cost something: the same
    number the usage ledger gets, in the same transaction.

    `ask_for_title` says that a model is named for titles. Then a turn that completed
    asks it for the conversation's title, if it is the conversation's first to have
    done so and nobody has named the conversation: see `_ask_for_title`.

    Says what became of it:

    - `recorded`: the turn has its outcome now;
    - `left`: the turn was no longer `running`, because it was given up on. It is left
      as it is: its conversation may have moved on since, and an answer that turns up
      after all is not slipped in behind everyone's back;
    - `gone`: its conversation was deleted meanwhile, and the turn with it.

    And beside it the id the answer was written under, `None` when none was written.
    """
    # The conversation first, then the turn: the same order in which a new turn takes
    # them, so the two can't wait for each other.
    conversation = await _hold(db, conversation_id)
    if conversation is None:
        return "gone", None
    turn = await db.scalar(
        select(Turn)
        .where(Turn.id == turn_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if turn is None:
        return "gone", None
    if turn.status != "running":
        return "left", None
    try:
        async with db.begin_nested():  # an answer that can't be written undoes only itself
            await _end(
                db, conversation, turn, ending, answer_id=answer_id, now=now, credits=credits
            )
    except IntegrityError as error:
        if getattr(error.orig, "sqlstate", None) != _UNIQUE_VIOLATION:
            raise
        logger.warning(
            "turn %s: a message already has its answer's id, and the answer is kept under another",
            turn_id,
        )
        # As they are in the database, after what was undone: both are still held.
        await db.refresh(conversation)
        await db.refresh(turn)
        answer_id = new_id()
        await _end(db, conversation, turn, ending, answer_id=answer_id, now=now, credits=credits)
    if ask_for_title and ending.status == "completed":
        await _ask_for_title(db, conversation, now=now)
    return "recorded", answer_id if ending.parts else None


async def _ask_for_title(db: AsyncSession, conversation: Conversation, *, now: datetime) -> None:
    """Defer the job that asks a model for the conversation's title, in this
    transaction, and note when: once for a conversation, and only while it is named
    after its first question. A conversation someone renamed is never asked for one.

    A title must never keep a turn from being recorded. The job is deferred in a
    savepoint of its own, so that one the queue refuses takes only itself back. The log
    says so, and the conversation keeps its first line, with nothing noted: its next
    turn that completes asks again."""
    if conversation.title_by != "question" or conversation.title_asked_at is not None:
        return
    try:
        async with db.begin_nested():
            await jobs.defer(db, titles.WRITE_TITLE, conversation_id=str(conversation.id))
    except jobs.DeferError as error:
        logger.warning(
            "conversation %s: its title couldn't be asked for, and it keeps its first line (%s)",
            conversation.id,
            error,
        )
        return
    conversation.title_asked_at = now
    await db.flush()


async def still_alive(
    db: AsyncSession, turn_id: uuid.UUID, *, now: datetime, draft: Draft | None = None
) -> None:
    """Say that a running turn is still being written, and save what its answer holds
    so far: `draft`, or `None` while nothing is written. Whoever writes the turn calls
    this every `BEAT`, so that nobody gives up on it, and so that a process that dies
    leaves its answer as it was at its last beat. One statement does both."""
    stored = None if draft is None else draft.model_dump(mode="json")
    await db.execute(
        update(Turn)
        .where(Turn.id == turn_id, Turn.status == "running")
        .values(alive_at=now, draft=stored)
    )


async def give_up_on_stale(db: AsyncSession, conversation_id: uuid.UUID, *, now: datetime) -> None:
    """Mark the conversation's turn as `interrupted` if it is stale: running, and it
    hasn't said so for `STALE_AFTER`. The process that was writing it is gone, and its
    draft becomes its answer.

    Every read of a conversation calls this. So it first looks, holding nothing and
    changing nothing, whether there is a stale turn at all. Only then does it take the
    conversation's row and the turn's, and wait for them if it has to: whoever holds
    them is about to be done."""
    stale = await db.scalar(
        select(Turn.id).where(Turn.conversation_id == conversation_id, _stale(now))
    )
    if stale is None:
        return
    # The conversation first, then the turn, as `ask` and `finish` take them. Then the
    # question again: the turn may have said that it is alive, or ended, meanwhile.
    conversation = await _hold(db, conversation_id)
    if conversation is None:
        return
    turn = await db.scalar(
        select(Turn)
        .where(Turn.id == stale, _stale(now))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if turn is not None:
        await _give_up(db, conversation, turn, now=now)


async def give_up_on_stale_everywhere(
    db: AsyncSession, *, now: datetime, limit: int = STALE_BATCH
) -> list[uuid.UUID]:
    """Mark stale turns as `interrupted`, in every conversation, as `give_up_on_stale`
    does for one: those in conversations nobody looks at too. Returns their ids.

    It works in batches of `limit`, the longest silent first, and never waits for a
    row's lock. It skips a turn another transaction holds, and a turn whose conversation
    another transaction holds: someone reads it, asks in it, or the turn is being
    recorded at that moment by a process that was only slow, and keeps what it is
    given. A turn skipped is left for the next run. Any number of runs can go at once.

    One wait is left, for no row it takes: an answer it keeps is written under the id
    the draft names, and if another transaction is adding a message under that id at
    that moment, the insert waits for it to end, and then finds the id taken.
    """
    # The batch is taken and held by a statement of its own. As the subquery of an
    # update, as it once was, it grew past `limit`: the plan read it once for each turn
    # it looked at, and each time skipped the turns the update had changed already.
    held = await db.scalars(
        select(Turn)
        .where(_stale(now))
        .order_by(Turn.alive_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    batch = list(held.all())
    if not batch:
        return []
    # Then their conversations, which giving up on a turn changes. Everyone else takes a
    # conversation first, then its turn. The worker holds the turns already: if it waited
    # for a conversation, it could be waiting for someone who waits for one of its turns.
    # It takes neither by waiting, so it is never part of such a circle.
    free = await db.scalars(
        select(Conversation)
        .where(Conversation.id.in_([turn.conversation_id for turn in batch]))
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    taken = {conversation.id: conversation for conversation in free.all()}
    given_up: list[uuid.UUID] = []
    for turn in batch:
        conversation = taken.get(turn.conversation_id)
        if conversation is not None:
            await _give_up(db, conversation, turn, now=now)
            given_up.append(turn.id)
    return given_up


async def being_written(db: AsyncSession, user_id: uuid.UUID, *, now: datetime) -> int:
    """How many answers the account has being written, in all its conversations.

    A turn counts while it is `running` and was heard from within `STALE_AFTER`: every
    running turn that the rule for giving up on turns (`_stale`) leaves out. So a turn
    whose process died stops counting a minute after it was last heard from, whether or
    not anyone has given up on it. A turn that waits for its model's server is running,
    and counts."""
    found = await db.scalar(
        select(func.count())
        .select_from(Turn)
        .join(Conversation, Turn.conversation_id == Conversation.id)
        .where(Conversation.user_id == user_id, Turn.status == "running", not_(_stale(now)))
    )
    return found or 0


async def get(db: AsyncSession, conversation: Conversation, turn_id: uuid.UUID) -> Turn | None:
    """The conversation's turn with this id, as the database has it now."""
    found: Turn | None = await db.scalar(
        select(Turn)
        .where(Turn.conversation_id == conversation.id, Turn.id == turn_id)
        .execution_options(populate_existing=True)
    )
    return found


async def answer_of(db: AsyncSession, turn: Turn) -> list[Part] | None:
    """What the turn wrote, as the parts of its answer: `None` when it wrote nothing."""
    if turn.answer_id is None:
        return None
    stored: list[dict[str, Any]] | None = await db.scalar(
        select(Message.parts).where(Message.id == turn.answer_id)
    )
    return None if stored is None else from_stored(stored)


async def questions_up_from(
    db: AsyncSession,
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    *,
    user_id: uuid.UUID,
    at_most: int,
) -> list[Question]:
    """The questions on the way up from the message `message_id` of the conversation
    `conversation_id`, the account `user_id`'s own: the message itself first when it is a
    question, then each question above it on its branch, newest first, `at_most` at the
    most. Empty when the account has no such message there. Holding nothing: for what a
    turn's search asks with, before the turn begins (ADR 0058, revision "a question that
    follows others is searched with them too").

    Two statements, the second only when a question is found. The first reads the id,
    the parent's id and the role of each of the conversation's messages, once each, by
    the conversation's id and the account's in the statement itself, and the walk up is
    made here: never by a query that joins each message to its parent inside the
    database, which the planner may run by reading the conversation again at every step
    (`tree.branch_to`). The second reads the parts of the questions found, by their ids.
    Never the parts of every message: a long conversation's are read whole under its
    lock a moment later, when the turn begins (`ask`, `answer_again`)."""
    found = await db.execute(
        select(Message.id, Message.parent_id, Message.role)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Message.conversation_id == conversation_id, Conversation.user_id == user_id)
    )
    above = {message: (parent, role) for message, parent, role in found}
    questions: list[uuid.UUID] = []
    at: uuid.UUID | None = message_id
    while at is not None and at in above and len(questions) < at_most:
        parent, role = above[at]
        if role == "user":
            questions.append(at)
        at = parent
    if not questions:
        return []
    read = await db.execute(select(Message.id, Message.parts).where(Message.id.in_(questions)))
    parts: dict[uuid.UUID, list[dict[str, Any]]] = dict(read.all())
    # A question gone between the two statements, with its conversation, is left out.
    return [
        Question(question, from_stored(parts[question]))
        for question in questions
        if question in parts
    ]


async def running_in(db: AsyncSession, conversation: Conversation) -> uuid.UUID | None:
    """The turn that is being written in this conversation, if one is."""
    found: uuid.UUID | None = await db.scalar(
        select(Turn.id).where(Turn.conversation_id == conversation.id, Turn.status == "running")
    )
    return found


async def that_wrote(
    db: AsyncSession, conversation: Conversation, answers: list[uuid.UUID]
) -> dict[uuid.UUID, Turn]:
    """For each of these answers, the turn that wrote it."""
    found = await db.scalars(
        select(Turn).where(Turn.conversation_id == conversation.id, Turn.answer_id.in_(answers))
    )
    return {turn.answer_id: turn for turn in found if turn.answer_id is not None}


async def latest_for(
    db: AsyncSession, conversation: Conversation, question_id: uuid.UUID
) -> Turn | None:
    """The most recent turn that answered this question, or tried to."""
    found: Turn | None = await db.scalar(
        select(Turn)
        .where(Turn.conversation_id == conversation.id, Turn.question_id == question_id)
        .order_by(Turn.created_at.desc(), Turn.id.desc())
        .limit(1)
    )
    return found


async def _create(
    db: AsyncSession,
    conversation_id: uuid.UUID,
    *,
    user_id: uuid.UUID,
    parts: list[Part],
    now: datetime,
) -> Conversation:
    try:
        async with db.begin_nested():  # a taken id undoes only this attempt
            conversation = await conversations.create(db, conversation_id, user_id=user_id, now=now)
    except IntegrityError as error:
        if getattr(error.orig, "sqlstate", None) == _UNIQUE_VIOLATION:
            raise IdTakenError from error
        raise
    conversation.title = titles.title_from(parts)  # until a model writes a better one
    return conversation


def _stale(now: datetime) -> ColumnElement[bool]:
    """The rule by which a turn is taken for dead at `now`: it is `running`, and hasn't
    said that it is alive for `STALE_AFTER`. Written here only."""
    return and_(Turn.status == "running", Turn.alive_at <= now - STALE_AFTER)


async def _hold(db: AsyncSession, conversation_id: uuid.UUID) -> Conversation | None:
    """Lock the conversation's row until the transaction ends, to write in it, and read
    it as it is then. `None` if it is gone."""
    found: Conversation | None = await db.scalar(
        select(Conversation)
        .where(Conversation.id == conversation_id)
        .with_for_update()
        .execution_options(populate_existing=True)  # what this session holds may be old
    )
    return found


async def _give_up(
    db: AsyncSession, conversation: Conversation, turn: Turn, *, now: datetime
) -> None:
    """Give up on a stale turn, whose row and whose conversation's row the caller holds:
    it becomes `interrupted`, ended at `now`, with its draft as its answer, if it has
    one. Whoever gives up on turns does it through this.

    The answer is dated at the turn's last beat, when the draft was saved, and so is the
    conversation's last activity: not at the moment someone, or the worker, noticed. It
    costs nothing, as any interrupted turn.

    A draft that can't be kept never keeps its turn from being given up on. The id its
    answer was to have may be taken: readers are told that id while the answer is
    written, and whoever sends a message chooses the message's id. Then the turn is
    given up on without an answer, and the log says so."""
    draft = _draft_of(turn)
    if draft is not None:
        turn_id = turn.id
        try:
            async with db.begin_nested():  # an answer that can't be written undoes only itself
                await _end(
                    db,
                    conversation,
                    turn,
                    Ending("interrupted", draft.parts),
                    answer_id=draft.answer_id,
                    now=now,
                    answered_at=turn.alive_at,
                )
            return
        except IntegrityError as error:
            if getattr(error.orig, "sqlstate", None) != _UNIQUE_VIOLATION:
                raise
            logger.warning(
                "turn %s: its draft couldn't be kept, a message already has its answer's id",
                turn_id,
            )
            # As they are in the database, after what was undone: both are still held.
            await db.refresh(conversation)
            await db.refresh(turn)
    await _end(db, conversation, turn, Ending("interrupted"), answer_id=None, now=now)


def _draft_of(turn: Turn) -> Draft | None:
    """The turn's draft. `None` when it has none, or one this code can't read, written
    by another version of it: then the turn is given up on without it, and the log says
    so. Anything else that goes wrong is raised."""
    if turn.draft is None:
        return None
    try:
        return Draft.model_validate(turn.draft)
    except ValidationError:
        # Not the error itself: it quotes what the model wrote, and people's words stay
        # out of the log.
        logger.warning("turn %s: its draft couldn't be read, and nothing of it is kept", turn.id)
        return None


async def _end(
    db: AsyncSession,
    conversation: Conversation,
    turn: Turn,
    ending: Ending,
    *,
    answer_id: uuid.UUID | None,
    now: datetime,
    answered_at: datetime | None = None,
    credits: int | None = None,
) -> None:
    """Write how a running turn ended, whose row and whose conversation's row the
    caller holds, and its answer if it has one. Every ending is written through this:
    `finish`, and giving up.

    The answer is a message under `answer_id`, shown by the conversation, and dated
    `answered_at`, or `now` when that isn't given. The turn ends at `now`, with its
    counts and what its first request read, the moment its first word came, what its
    model's server had counted by then, the model that wrote its answer, and why that
    isn't the one asked where it is another, if the ending has them. Its draft is emptied
    in the statement that writes the outcome."""
    if ending.parts:
        assert answer_id is not None  # noqa: S101 - whoever has parts has their message's id
        await tree.append(
            db,
            conversation,
            message_id=answer_id,
            parent_id=turn.question_id,
            role="assistant",
            parts=ending.parts,
            now=now if answered_at is None else answered_at,
        )
        turn.answer_id = answer_id
    turn.status = ending.status
    turn.finish_reason = ending.finish_reason
    turn.error = ending.error
    if ending.usage is not None:
        turn.input_tokens = ending.usage.input_tokens
        turn.cached_input_tokens = ending.usage.cached_input_tokens
        turn.output_tokens = ending.usage.output_tokens
    turn.first_input_tokens = ending.first_input_tokens
    if ending.timings is not None:
        turn.load_ms = ending.timings.load_ms
        turn.prompt_ms = ending.timings.prompt_ms
        turn.generation_ms = ending.timings.generation_ms
    turn.first_word_at = ending.first_word_at
    turn.first_word_tokens = ending.first_word_tokens
    turn.answered_by = ending.answered_by
    turn.passed_over = ending.passed_over
    if ending.capped_by_usage is not None:
        turn.capped_by_usage = ending.capped_by_usage
    turn.credits = credits
    turn.draft = None
    turn.finished_at = now
    await db.flush()


async def _require_free(db: AsyncSession, conversation: Conversation) -> None:
    """Raise `StillAnsweringError` if a turn is running in the conversation. Whoever
    asks has given up on a stale one before this (`give_up_on_stale`)."""
    running = await running_in(db, conversation)
    if running is not None:
        raise StillAnsweringError(running)


async def _require_room(
    db: AsyncSession, user_id: uuid.UUID, at_once: int | None, *, now: datetime
) -> None:
    """Refuse a turn that would be one more answer than the account may have being
    written at once.

    Two questions of one account that arrive together would each count the same turns,
    and both pass: a turn that is being started is in no count until its transaction is
    committed. So the account's admissions take a lock first, and hold it until the
    transaction ends: they are counted one after the other. Other accounts take other
    locks, and never wait for this one.
    """
    if at_once is None:
        return
    key = literal(_admissions_of(user_id), BigInteger)
    await db.execute(select(func.pg_advisory_xact_lock(key)))
    running = await being_written(db, user_id, now=now)
    if running >= at_once:
        raise TooManyAnswersError(running, at_once)


def _admissions_of(user_id: uuid.UUID) -> int:
    """The key of the advisory lock that an account's admissions take: the last 64 bits
    of its id, as Postgres's signed `bigint`. In the ids Actio makes they are random,
    and the bits that mark the id's variant make them negative: never the key of the
    migrations' lock (`actio.migrations.env`), which is positive."""
    return int.from_bytes(user_id.bytes[8:], signed=True)


async def _begin(
    db: AsyncSession,
    conversation: Conversation,
    question: Message,
    model: str,
    thinking: bool,
    turn_id: uuid.UUID,
    now: datetime,
    *,
    attaching: Sequence[uuid.UUID] = (),
) -> Begun:
    """Start the turn that answers `question`, a question of `conversation`, attaching
    to it first the documents of `attaching`, which a new question brings."""
    history = await tree.branch_to(db, conversation, question.id)
    if attaching:
        documents = await attachments.attach(
            db, question, attaching, branch=history, user_id=conversation.user_id
        )
    else:
        documents = await attachments.of_branch(db, history)
    earlier_answers = await tree.answers_to(db, conversation, question.id)
    turn = Turn(
        id=turn_id,
        conversation_id=conversation.id,
        question_id=question.id,
        model=model,
        thinking=thinking,
        status="running",
        created_at=now,
        alive_at=now,
    )
    db.add(turn)
    await db.flush()
    return Begun(conversation, turn, history, earlier_answers, documents)
