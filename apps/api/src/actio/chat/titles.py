"""A conversation's title: its first question's first line, until a model writes one.

A new conversation is named after the first line of its first question (`title_from`).
When the models file names a model for titles (`Catalog.titles`), the first of its turns
that completes asks for a better one: it defers the job `WRITE_TITLE`, in the
transaction that records it (`actio.chat.turns.finish`). The worker runs `write`, which
asks that model for a title of a few words, from the first question alone, and writes it
over the first line, unless a person has renamed the conversation meanwhile. When that
model can't answer, those that stand in for it are asked in its place, as for a turn,
and as for a turn a model whose failure may be gone in a moment is asked once more
first, one whose room is too small for the request is passed over while another's
isn't, one whose budget has nothing left for it, or whose provider said to wait, is
asked after those that have some, and one that keeps failing is asked after those that
don't. What a title's request takes of a model's budget counts as a turn's does, and so
does what its tries say of whether a model keeps failing, or of its provider's wait.

Who named a conversation is on its row (`Conversation.title_by`): `question`, `model`,
or `person`. Only `write` makes a `question` a `model`, and nothing writes over a
`person`: a title someone chose stays.

A title the model couldn't give for now, because its server didn't answer, failed or was
too busy, or because no model with room for the request had budget left for it, is
asked for again later, up to three times more (`NotWrittenError`, `ASKED_AGAIN_AFTER`).
One it won't give, because it refused the request or wrote nothing to make a title of,
is not: the conversation keeps its first line.

For a moment after a model was asked, a title is on its way (`on_its_way`). The list of
conversations says so, and a page that reads it reads it again until it no longer does.

A title costs the account nothing: nothing is held for it, and the usage ledger doesn't
hear of it. It is one small call per conversation, bounded by `QUESTION_CHARS` and
`TITLE_TOKENS`, and it comes only after a turn that passed the limits itself.

What people wrote stays out of the log: neither the question nor the title is said in
it, at any level. Ids only.
"""

import asyncio
import logging
import re
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing
from datetime import datetime, timedelta
from functools import partial

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from actio.catalog import Catalog, OfferedModel, asked_through
from actio.chat import tree
from actio.chat.models import Conversation
from actio.chat.parts import Part, TextPart, from_stored
from actio.core.budget import Budgets, BudgetsUnavailableError
from actio_llm import (
    FOR_NOW,
    ChatRequest,
    Finish,
    Link,
    LLMError,
    StreamEvent,
    StreamInterruptedError,
    TextDelta,
    User,
    Walk,
    prompt_tokens,
)

logger = logging.getLogger(__name__)

WRITE_TITLE = "write-title"
"""The job that asks a model for a conversation's title, and writes it: deferred once
for a conversation, by the first of its turns that completes."""

TITLE_LENGTH = 60
"""A title is cut at a word to about this many characters: a first question's first
line, and what a model wrote, alike."""

QUESTION_CHARS = 1000
"""How much of the first question a model is shown, at most, to name its conversation
after."""

TITLE_TOKENS = 24
"""The most a model may write for a title, in tokens. Measured with the instructions
below, a model wrote 2 to 13."""

WRITTEN_WITHIN_S = 30.0
"""How long a title may take: the wait for the model's server, and the model's answer,
together. Past it, the conversation keeps its first line, and its title is asked for
again later (`ASKED_AGAIN_AFTER`)."""

ASKED_AGAIN_AFTER = (timedelta(seconds=30), timedelta(minutes=2), timedelta(minutes=10))
"""How long the job waits before it asks the model again, after a try that the model
couldn't answer for now (`NotWrittenError`): before the second try, the third and the
fourth. After the fourth, the conversation keeps its first line for good. A run that a
stop cut off, or that a worker died in, counts as a try: the queue has one count for
every time it runs a job again (`actio.core.jobs.RUNS_AGAIN`).

30 seconds for a server that restarted or hiccuped: a try itself takes up to
`WRITTEN_WITHIN_S`, so behind a busy server the second starts about a minute after the
first. 2 minutes for a long answer at a server that writes one at a time, or a model
being loaded. 10 minutes for a server that was away for a while, or a provider's limit."""

ON_ITS_WAY_FOR = timedelta(seconds=15)
"""How long after a model was asked for a title the title is said to be on its way, while
none has come. A title took about half a second, measured (ADR 0025). One that takes
longer, as behind a long answer at a server that writes one at a time, or one that comes
at a later try (`ASKED_AGAIN_AFTER`), shows whenever the list is next read."""

INSTRUCTIONS = (
    "Write a title for the conversation that starts with the message below: at most six "
    "words, in the language of the message, without quotation marks and without a full "
    "stop. Answer with the title only. Do not answer the message."
)
"""What a model is told, in one message of the person's: these instructions, then the
first question, quoted (`_asking`).

The question is quoted, never the model's own message to answer. Measured on a small
local model with reasoning off (ADR 0025): shown the question as a message of its own,
after these instructions, it named easy questions well, and answered those that carry
an instruction of their own, or did what they said: "Answer in three short sentences",
"Reply with the translation only", "say BANANA". With the question quoted after the
instructions it wrote a title for every one of them, in the question's language.
"""

READ_CHARS = 400
"""How much of what a model wrote is looked at for a title, at most. It was asked for six
words, and given room for `TITLE_TOKENS`: a server that lets it write on doesn't get all
of it read."""

_QUOTES = "\"'“”„‟‘’‚‛«»‹›「」『』"  # noqa: RUF001 - they are quotation marks, on purpose
"""The quotation marks a model may put around a title, in the languages it writes."""

_APOSTROPHES = "'’"  # noqa: RUF001 - both are apostrophes, on purpose
"""The quotation marks that also stand inside a word, as in `What's`."""

_UNPRINTABLE = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]")
"""What no title holds: control characters, which a database's text can't all take, and
halves of a character that was cut in two."""

_FENCE = re.compile(r"^(?:```|~~~)\S*$")
"""A line that opens or closes a block of code, which holds no title."""

_BEFORE = re.compile(r"^(?:[#*_`+-]+|\d+[.)])\s+")
"""Markdown before a title: a heading's `#`, or a list's `*`, `-`, `+` or `1.`."""

_AROUND = re.compile(r"^([*_`]+)((?:(?!\1).)+)\1$")
"""Markdown around a title, and nowhere inside it: `**…**`, `_…_`, `` `…` ``."""

_NAMED = re.compile(r"^([*_`]*)title\s*(?::\s*\1|\1\s*:)\s*", re.IGNORECASE)
"""A title that says it is one: `Title: …`, `**Title:** …`, or `**Title**: …`."""


class NotWrittenError(Exception):
    """A title the model couldn't give for now: its server doesn't answer, failed or was
    too busy, its answer broke off, the title took longer than `WRITTEN_WITHIN_S`, or no
    model with room for the request had budget left for it. Worth another try, later:
    the worker lists the job with it, and `ASKED_AGAIN_AFTER`, whose waits are its own
    and don't follow a budget's.

    Its text holds the conversation's id and the kind of trouble, never a word of the
    question, the title or the model's error: the queue writes its trace in the log when
    the last try fails. It is raised without its cause, for the same reason."""


def title_from(parts: list[Part]) -> str | None:
    """A title for a conversation, from its first question: its first line, cut at a
    word when it is long. `None` if the question has no text to take one from."""
    text = "".join(part.text for part in parts if isinstance(part, TextPart)).strip()
    first_line = " ".join(text.split("\n", 1)[0].split())
    if not first_line:
        return None
    return cut(first_line)


def on_its_way(conversation: Conversation, *, now: datetime) -> bool:
    """Whether the conversation's title is on its way: a model was asked for it less
    than `ON_ITS_WAY_FOR` ago, and the conversation is still named after its first
    question. So the list is worth reading again shortly.

    Not before the first answer, nor where no model is named for titles: no model was
    asked. Not once the model's title is written, nor once a person named the
    conversation. And not after `ON_ITS_WAY_FOR`, whatever became of the job: one that
    ended without a title, or waits to ask the model again, is said to be on its way
    until then, since nothing records that it did. A title that comes at a later try
    isn't said to be on its way, and shows when the list is next read.

    Nor when the model was asked more than that long after `now`, as a clock that was
    set back makes it look: a page would otherwise look again for as long as the clock
    was set back."""
    return (
        conversation.title_by == "question"
        and conversation.title_asked_at is not None
        and abs(now - conversation.title_asked_at) < ON_ITS_WAY_FOR
    )


def cut(title: str) -> str:
    """`title`, cut at a word to about `TITLE_LENGTH` characters when it is longer, with
    `…` to say so. Written here only."""
    if len(title) <= TITLE_LENGTH:
        return title
    kept = title[:TITLE_LENGTH].rsplit(" ", 1)[0] or title[:TITLE_LENGTH]
    return kept.rstrip(" ,;:.") + "…"


def _asking(question: str) -> str:
    """The one message a model is sent for a title: the instructions, then the question
    between two marks, as something to name and not to answer."""
    return f"{INSTRUCTIONS}\n\n<message>\n{question}\n</message>"


def tidy(written: str) -> str | None:
    """A title from what a model wrote for one: its first line that has words, without
    the quotation marks around it, markdown around or before it, a `Title:` before it or
    a full stop after it, with its spaces collapsed, and cut as a first line is (`cut`).
    `None` when nothing is left. Only the first `READ_CHARS` characters are looked at."""
    for line in written[:READ_CHARS].splitlines():
        title = _tidied(line)
        if title is not None:
            return title
    return None


def _tidied(line: str) -> str | None:
    if _FENCE.match(line.strip()):
        return None
    line = _UNPRINTABLE.sub(" ", line)
    before = None
    while line != before:  # until nothing more comes off: they may be nested
        before = line
        line = line.strip()
        line = _BEFORE.sub("", line)
        line = _AROUND.sub(r"\2", line)
        line = _NAMED.sub("", line)
        if len(line) >= 2 and line[0] in _QUOTES and line[-1] in _QUOTES:
            inside = line[1:-1]
            # Marks that open again inside aren't around the title: `"A" and "B"`. An
            # apostrophe inside is no such mark.
            if line[0] in _APOSTROPHES or line[0] not in inside:
                line = inside
        line = line.rstrip(".。")
    title = " ".join(line.split())
    if not any(character.isalnum() for character in title):
        return None
    return cut(title)


async def write(
    open_session: async_sessionmaker[AsyncSession],
    catalog: Catalog,
    conversation_id: uuid.UUID,
    *,
    now: datetime,
    budgets: Budgets,
    clock: Callable[[], datetime],
) -> None:
    """Ask the model the catalog names for titles to name the conversation, and write
    what it says, unless someone has named the conversation meanwhile. The job
    `WRITE_TITLE` runs this. It reads and writes in transactions of its own, from
    `open_session`, and holds no connection to the database while the model writes.
    `now` is when the job began; what a request to a model takes of its budget is
    counted in `budgets`, under the keys a turn counts under, each by `clock` when it
    happens (ADR 0030).

    It is safe to repeat, and to run beside itself. A conversation that is gone, or no
    longer named by its first question, is left as it is, and the model isn't asked.
    The same is asked again under the lock of the conversation's row before the title is
    written, so that a rename made while the model writes is kept, and of two runs at
    once, the second leaves the first one's title.

    What goes wrong with the model leaves the first line, and the log says what, with the
    conversation's id. When the model couldn't give a title for now, this then raises
    `NotWrittenError`, and the queue runs the job again later, from its start: its server
    doesn't answer, failed or was too busy, its answer broke off, it took longer than
    `WRITTEN_WITHIN_S`, or no model with room for the request had budget left for it.
    When it won't give one, the job ends well, since it would be the same the next time:
    it is missing from its server, the provider refused the request, or it wrote nothing
    to make a title of. The job ends well too when the provider refused the model's
    answer for its use of tools (`actio_llm.ToolUseFailedError`): another try might end
    otherwise, but that failure says nothing of the provider and is none of `FOR_NOW`,
    and a title's request offers no tools. A cancellation is passed on, as ever: it is
    how a stop cuts the job off, and the queue runs it again.
    """
    if catalog.titles is None:
        logger.warning(
            "conversation %s: no model is named for titles, and it keeps its first line",
            conversation_id,
        )
        return
    found = await _first_question(open_session, conversation_id)
    if found is None:
        return
    question, account = found
    written = await _ask(
        catalog,
        catalog.get(catalog.titles),
        question,
        conversation_id,
        account=account,
        now=now,
        budgets=budgets,
        clock=clock,
    )
    if written is None:
        return
    title = tidy(written)
    if title is None:
        logger.warning(
            "conversation %s: its model wrote nothing to make a title of, and it keeps its"
            " first line",
            conversation_id,
        )
        return
    async with open_session() as db:
        conversation = await db.scalar(
            select(Conversation)
            .where(Conversation.id == conversation_id)
            .with_for_update()
            .execution_options(populate_existing=True)  # as it is now, not as it was read
        )
        if conversation is None or conversation.title_by != "question":
            return
        # Its last activity stays as it was: the list keeps its order.
        conversation.title = title
        conversation.title_by = "model"
        await db.commit()


async def _first_question(
    open_session: async_sessionmaker[AsyncSession], conversation_id: uuid.UUID
) -> tuple[str, uuid.UUID] | None:
    """The text of the conversation's first question, as the branch it shows begins,
    without the space around it, cut to `QUESTION_CHARS`, and the id of the account the
    conversation belongs to. `None` when there is nothing to name: the conversation is
    gone, someone or something named it already, or its first question has no text."""
    async with open_session() as db:
        conversation = await db.get(Conversation, conversation_id)
        if conversation is None or conversation.title_by != "question":
            return None
        account = conversation.user_id
        branch = await tree.shown_branch(db, conversation)
    if not branch:
        return None
    first = from_stored(branch[0].parts)
    # Before the cut: a question that begins with a page of empty lines has words too.
    text = "".join(part.text for part in first if isinstance(part, TextPart)).strip()
    if not text:
        return None
    return text[:QUESTION_CHARS], account


async def _ask(
    catalog: Catalog,
    offered: OfferedModel,
    question: str,
    conversation_id: uuid.UUID,
    *,
    account: uuid.UUID,
    now: datetime,
    budgets: Budgets,
    clock: Callable[[], datetime],
) -> str | None:
    """What the model wrote for a title: its text, never its reasoning. `None` when it
    won't give one: it is missing from its server, the provider refused the request, or
    the provider refused the model's answer for its use of tools.
    Raises `NotWrittenError` when it couldn't for now: its server doesn't answer, it
    failed in a way that may be gone at a later try (`actio_llm.FOR_NOW`), it took
    longer than `WRITTEN_WITHIN_S`, or no model with room for the request had budget
    left for it. Either way the log says which first.

    A model's status is `unreachable` whenever its server didn't say whether it has the
    model: when it doesn't answer, and also when it answers that question with an error,
    whatever the error. The status doesn't say which, so each is asked again.

    The model is asked as a turn asks it, with those that stand in for it after it, in
    order, when it can't answer before its first word (`actio_llm.Walk`, ADR 0028): each
    with a request of its own, behind its own gate, each asked once more first after a
    connection that failed at once, or a server that asked to wait two seconds at most,
    and all of it inside `WRITTEN_WITHIN_S`, the pause before a second try too. When all
    of them failed, the walk's error decides, by the rule of `FOR_NOW`. When one asked
    in its place answered, the log says which, as a turn's does, whatever it wrote.

    A request is shaped as a turn's is, where the two meet: the model's own context
    window, since a local server reloads its model when that changes, and reasoning off,
    for a model that can reason. A model whose server writes only so many answers at
    once waits at its gate, as an answer does, as the answer of `account`, the account
    the conversation belongs to; keeps its place there through a second try; and gives
    it back once its last try's stream is closed: before the next model's gate is waited
    at.

    A model that isn't ready is not asked, as a turn doesn't ask one. What it can do
    isn't known then, and one that reasons unless it is told not to would spend a
    title's few tokens on reasoning. When none of them is ready, the title is asked for
    again later if one of them is `unreachable`, and not when all are `missing`. A ready
    model whose room is smaller than the request, by Actio's guess at it, is passed over
    while another of them has room, as for a turn (`Chain.asked_with`): the log says it,
    with the two numbers. One whose budget has nothing left for the request, by one look
    at their budgets in `budgets`, or whose provider said to wait, until that is over
    (`Chain.with_own_waits`), is asked after those that have some: the log says it,
    with the wait and the limit in the way. When none of those with room has any, none
    is asked, the log names each with its wait, and the title is asked for again later,
    by the job's own waits. When none has room nor budget, only a provider's own wait
    has a model asked last, and none asked when every one's provider said to wait. A
    look that can't be had refuses nothing by itself, and has nobody asked last for a
    budget's count, and the log says that too. A 429 a title's model answers with is
    noted for the turns of the same catalog, as a turn's is, and so is an answer that
    ends such a wait. What each request takes of a model's budget is counted there, as a
    turn's is. Within each of those groups, a model whose breaker says it keeps failing
    is asked after those that don't, and the log says each that this moved, as a turn's
    does; it refuses nothing. Each try of a model is recorded in its breaker, as a
    turn's is (`actio.catalog.asked_through`, ADR 0031)."""
    try:
        async with asyncio.timeout(WRITTEN_WITHIN_S):
            chain = await catalog.chain_status(offered.name, now=now)
            if not chain.ready:
                said = (
                    f"its model is {chain.status.state}"
                    if len(chain.models) == 1
                    else "none of its models is ready"
                )
                logger.warning("conversation %s: no title, %s", conversation_id, said)
                if any(status.state == "unreachable" for _, status in chain.models):
                    # Its server may answer at a later try.
                    raise NotWrittenError(f"conversation {conversation_id}: no title, {said}")
                return None
            for passed, status in chain.passed_over:
                logger.warning(
                    "conversation %s: model %s is %s, and is passed over",
                    conversation_id,
                    passed.name,
                    status.state,
                )
            messages = [User(_asking(question))]
            # As for a turn: a ready model whose room is smaller than the guess at the
            # request is passed over while another has room, and one that has no budget
            # left for it, by the look or by its provider's word, is asked after those
            # that have some. When no model with room has budget, none is asked, and the
            # title is asked for again later; when none has room nor budget, only a
            # provider's word has a model asked last, or none asked when every one's
            # provider said to wait.
            tokens = prompt_tokens(messages)
            try:
                spent = await chain.look(budgets, tokens, now=now)
                unread = None
            except BudgetsUnavailableError as error:
                spent, unread = {}, type(error.__cause__).__name__
            spent = chain.with_own_waits(spent, now)
            # As for a turn: within each of those, one that keeps failing is asked after
            # those that don't, by their breakers now, and that refuses nothing.
            asked = chain.asked_with(tokens, spent, chain.failing(now))
            for passed in asked.too_small:
                logger.warning(
                    "conversation %s: model %s has room for %d tokens, and the request is"
                    " about %d: it is passed over",
                    conversation_id,
                    passed.name,
                    passed.room,
                    tokens,
                )
            if unread is not None:
                logger.warning(
                    "conversation %s: the models' budgets couldn't be read (%s), and by"
                    " Actio's own count each is taken to have some left",
                    conversation_id,
                    unread,
                )
            if asked.refused is not None:
                # Names and numbers alone. The job's own waits decide when it is asked
                # for again, not the budget's, nor the provider's.
                said = f"no title, no model has budget left for the request: {asked.waits()}"
                logger.warning("conversation %s: %s", conversation_id, said)
                raise NotWrittenError(f"conversation {conversation_id}: {said}")
            for passed, short in asked.spent:
                logger.warning(
                    "conversation %s: model %s has no budget left for the request for about"
                    " %d s (%s): it is asked after those that have",
                    conversation_id,
                    passed.name,
                    short.seconds,
                    short.limit,
                )
            for passed, failing in asked.failing:
                if failing.wait is None:
                    logger.warning(
                        "conversation %s: model %s is failing, and it is asked after models"
                        " that aren't while one request tries it",
                        conversation_id,
                        passed.name,
                    )
                else:
                    logger.warning(
                        "conversation %s: model %s is failing, and for about %d s more it is"
                        " asked after models that aren't",
                        conversation_id,
                        passed.name,
                        failing.seconds,
                    )
            walk = Walk(
                [
                    Link(
                        model.name,
                        asked_through(model, budgets, tokens, clock),
                        ChatRequest(
                            model=model.model,
                            messages=messages,
                            max_output_tokens=TITLE_TOKENS,
                            context_window=model.context_window,
                            # As for a turn with thinking off: one that can't reason must
                            # not be told.
                            thinking=False if status.thinking else None,
                        ),
                        None if model.gate is None else model.gate.passing(account),
                    )
                    for model, status in asked.models
                ],
                on_failed=partial(_passed_over, conversation_id, several=len(asked.models) > 1),
                on_again=partial(_asked_again, conversation_id),
            )
            async with aclosing(walk.stream()) as events:
                written = await _text_of(events)
            if walk.answered is not None and walk.answered.name != offered.name:
                # In the words of a turn's line. Not "wrote the title": what it wrote
                # may be nothing to make a title of, and the line after this says so.
                logger.warning(
                    "conversation %s: model %s answered in place of %s",
                    conversation_id,
                    walk.answered.name,
                    offered.name,
                )
            return written
    except LLMError as error:
        said = f"no title, its model failed ({type(error).__name__})"
        logger.warning("conversation %s: %s", conversation_id, said)
        if isinstance(error, FOR_NOW):
            # Without its cause: the model's error may quote the question.
            raise NotWrittenError(f"conversation {conversation_id}: {said}") from None
    except TimeoutError:
        said = f"no title, its model took longer than {WRITTEN_WITHIN_S:g} s"
        logger.warning("conversation %s: %s", conversation_id, said)
        raise NotWrittenError(f"conversation {conversation_id}: {said}") from None
    return None


def _passed_over(
    conversation_id: uuid.UUID,
    failed: Link,
    error: LLMError,
    later: Link | None,
    *,
    several: bool,
) -> None:
    """Say in the log that a model failed before its first word, and which is asked
    next: its error's kind, never its text, which may quote the question. A title asked
    of one model says nothing here: the line that says why it has no title says it."""
    kind = type(error).__name__
    if later is not None:
        logger.warning(
            "conversation %s: model %s failed (%s), and %s is asked next",
            conversation_id,
            failed.name,
            kind,
            later.name,
        )
    elif several:
        logger.warning(
            "conversation %s: model %s failed (%s), and no other is left to ask",
            conversation_id,
            failed.name,
            kind,
        )


def _asked_again(conversation_id: uuid.UUID, failed: Link, error: LLMError, pause: float) -> None:
    """Say in the log that a model failed before its first word, and is asked once more,
    after how long: its error's kind, never its text, which may quote the question. Said
    for a title asked of one model too: no other line says it."""
    kind = type(error).__name__
    if pause:
        logger.warning(
            "conversation %s: model %s failed (%s), and is asked once more after %g s",
            conversation_id,
            failed.name,
            kind,
            pause,
        )
    else:
        logger.warning(
            "conversation %s: model %s failed (%s), and is asked once more",
            conversation_id,
            failed.name,
            kind,
        )


async def _text_of(events: AsyncIterator[StreamEvent]) -> str:
    """The text of a model's answer, once it has finished. Its reasoning is no part of
    a title."""
    pieces: list[str] = []
    async for event in events:
        if isinstance(event, TextDelta):
            pieces.append(event.text)
        elif isinstance(event, Finish):
            return "".join(pieces)
    raise StreamInterruptedError("the model's answer ended without saying why")
