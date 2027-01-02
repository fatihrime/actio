"""Routes for reading and organizing conversations.

- `GET /api/conversations`: the caller's conversations, most recently active first;
- `POST /api/conversations/search`: those that hold the words it is asked for, in a
  message or in their title (ADR 0097);
- `GET /api/conversations/{id}`: one conversation, with the messages of the branch
  that is shown;
- `PATCH /api/conversations/{id}`: rename it;
- `PUT /api/conversations/{id}/branch`: show another branch;
- `PUT /api/conversations/{id}/messages/{id}/feedback`: say of an answer that it was good
  or bad, or take that back (ADR 0100);
- `DELETE /api/conversations/{id}`: delete it, with its messages, and the documents its
  questions brought that no other conversation holds (ADR 0060).

Every route needs a session, a guest's included, and sees only the caller's own
conversations: someone else's answers 404, like one that doesn't exist.

A conversation is read with the models on offer, each by its id and title, so that the
page can name the model that wrote each answer from the read alone (ADR 0032, revision
"a conversation's read names the models on offer, and an answer's line names its model
from the first draw"). They are the models file's, as the catalog holds it: no model's
server is asked, and the read waits for none. Whether a model can answer now is
`GET /api/models`'s to say.

A question says the documents it brought, and a turn's record says where each passage
its model was shown came from, never its text (ADR 0059): the record from the turn's own
row, and the documents of the whole branch in one statement. An answer says what was said
of it, that of the whole branch in one statement too (ADR 0100).

A search is a `POST`, its words in its body: the server's access line writes a request's
address with its query, and what a person searches for is what people wrote. It changes
nothing.

Messages are added by turns, which have their own routes.
"""

import base64
import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import Field, StringConstraints

from actio.api.body import Body
from actio.api.dependencies import NO_SESSION, CurrentPrincipal, Database, Models, Now, Runner
from actio.api.described import Described
from actio.api.documents import DocumentOut
from actio.api.problems import Problem
from actio.chat import attachments, context, conversations, feedback, history, titles, tree, turns
from actio.chat.conversations import TITLE_MAX, Cursor
from actio.chat.history import EXCERPT_CHARS, MARKED_AT_MOST, QUERY_MAX
from actio.chat.models import Conversation, Message, Rating, Role, Turn, TurnStatus
from actio.chat.parts import Part, from_stored
from actio.knowledge.models import Document, Kind

router = APIRouter(prefix="/api/conversations", tags=["conversations"], responses=NO_SESSION)

PAGE_DEFAULT, PAGE_MAX = 30, 100
CURSOR_MAX = 200

NOT_YOURS: dict[int | str, dict[str, Any]] = {
    404: {"description": "No such conversation, or it isn't yours."}
}
NO_SUCH: dict[int | str, dict[str, Any]] = {
    404: {"description": "No such conversation, or no such message in it."}
}
NO_SUCH_ANSWER: dict[int | str, dict[str, Any]] = {
    404: {"description": "No such conversation, or no such answer in it."}
}


class ConversationSummary(Described):
    id: uuid.UUID
    """The conversation's id, which its other routes name it by."""
    title: str | None
    """Empty until the conversation is named."""
    title_pending: bool
    """Whether a model was asked for the conversation's title a moment ago, and none has
    come yet: the list is worth reading again shortly. False again after 15 seconds at
    most, whatever became of the title."""
    created_at: datetime
    """When the conversation began."""
    last_active_at: datetime
    """When a message was last added. The list is ordered by it."""

    @classmethod
    def of(cls, conversation: Conversation, *, now: datetime) -> "ConversationSummary":
        return cls(
            id=conversation.id,
            title=conversation.title,
            title_pending=titles.on_its_way(conversation, now=now),
            created_at=conversation.created_at,
            last_active_at=conversation.last_active_at,
        )


class ConversationList(Described):
    items: list[ConversationSummary]
    next_cursor: str | None
    """Pass it back as `cursor` for the next page. Empty on the last page."""


class TextPiece(Described):
    """A piece of a text that a search found, in the text's own letters."""

    text: str
    """What stands there. Never empty."""
    found: bool
    """Whether it is what was searched for: the letters that a word of the search is, at
    the start of a word, whatever their case. Two pieces side by side differ in it."""

    @classmethod
    def of(cls, pieces: Sequence[history.Piece]) -> "list[TextPiece]":
        return [cls(text=piece.text, found=piece.found) for piece in pieces]


class FoundMessage(Described):
    """The newest message of a conversation that holds every word of a search."""

    id: uuid.UUID
    """The message's id, which `PUT …/branch` shows its branch by: the message may be on
    one that isn't shown."""
    role: Role
    """Who wrote it: `user`, a question, or `assistant`, an answer."""
    created_at: datetime
    """When it was written."""
    excerpt: Annotated[
        list[TextPiece],
        Field(
            description=f"A part of its text, {EXCERPT_CHARS} characters at the most, around "
            "the first word that was found, in pieces to be put side by side: every run of "
            "white space one space, and `…` at an end where the text goes on. The text's "
            "beginning, with nothing marked, where the words stand far into a long message. "
            f"Of a search of more than {MARKED_AT_MOST} words, the {MARKED_AT_MOST} longest "
            "are marked, here and in a title."
        ),
    ]


class FoundConversation(ConversationSummary):
    """A conversation that a search found, by its title, by a message, or by both."""

    title_found: list[TextPiece]
    """The whole title in pieces, to be put side by side, where it holds every word of the
    search. Empty where it doesn't."""
    message: FoundMessage | None
    """The newest message that holds every word of the search, on whatever branch. Empty
    where the title alone holds them."""

    @classmethod
    def found(cls, found: history.Found, *, now: datetime) -> "FoundConversation":
        message = found.message
        return cls(
            **dict(ConversationSummary.of(found.conversation, now=now)),
            title_found=TextPiece.of(found.title_found),
            message=None
            if message is None
            else FoundMessage(
                id=message.id,
                role=message.role,
                created_at=message.created_at,
                excerpt=TextPiece.of(message.excerpt),
            ),
        )


class FoundConversations(Described):
    items: list[FoundConversation]
    """The conversations found, the one a message was last added to first, as in the list
    of them. Empty when nothing holds the words, and for a search of no word, as `?!`."""
    next_cursor: str | None
    """Pass it back as `cursor`, with the same `query`, for the next page. Empty on the
    last page."""


class ShownPassage(Described):
    """A passage of a document that a turn's model was shown before the question: where
    it is from, never its text."""

    number: int
    """The number the model was shown it under, from 1, which its answer names it by in
    square brackets, as `[1]`. Each turn numbers its passages anew."""
    document_id: uuid.UUID
    """The document's id, as `GET /api/documents` lists it. The document may have been
    deleted since: then nothing answers to it any more."""
    document_name: str
    """The document's name when the turn began."""
    document_kind: Kind
    """What kind of file the document is: `pdf`, `docx` or `text`."""
    position: int
    """Which of the document's passages it is, from 0, in the order of its text."""
    page: int | None
    """The page of a PDF it begins on, from 1. Empty for the other kinds."""
    heading: str | None
    """The headings above it in its document, outermost first, joined by ` > `. Empty for
    a passage under none."""

    @classmethod
    def of(cls, shown: turns.Shown) -> "ShownPassage":
        return cls(
            number=shown.number,
            document_id=shown.document_id,
            document_name=shown.document_name,
            document_kind=shown.document_kind,
            position=shown.position,
            page=shown.page,
            heading=shown.heading,
        )


class TurnOut(Described):
    """One attempt to answer a question: which model was asked, and how it ended."""

    id: uuid.UUID
    model: str
    """The model that was asked, by its `id` in `GET /api/models`. The turn is its own
    whoever answered, and costs what a question to it costs."""
    answered_by: str | None
    """The model that answered, by its `id` in `GET /api/models`: the one that was
    asked, or one asked in its place (`then`) because that one couldn't answer before
    its first word. A model that ended its answer without writing a word has answered
    too. Empty while the turn runs, but in the turn's stream, which names a model that
    answers in the asked one's place from that model's first piece on; when no model
    answered, because every one failed before its first word, or the turn was stopped or
    interrupted while it waited; for a turn that was given up on; and for turns recorded
    before this was kept."""
    passed_over: str | None
    """Why the model that was asked didn't write the answer, when `answered_by` names
    another. Where the question was never sent to it, what kept it back: `unreachable`,
    its server didn't answer; `missing`, its server answered, but hadn't got it; `room`,
    it had less room than the question and the conversation before it needed, and a model
    asked in its place had enough; `limit`, it had nothing left of what its provider lets
    this installation send it, so that another was asked before it; `failing`, it kept
    failing, so that one that didn't was asked before it. Where the question was sent to
    it and it failed before its first word, that failure's code, as `error` has them for
    a failed turn, whatever had kept it back before: `model_unavailable`,
    `model_missing`, `context_overflow`, `model_refused`, `answer_interrupted`,
    `model_too_slow` or `model_error`. Empty whenever `answered_by` is empty or names the
    model that was asked, and for turns recorded before this was kept."""
    thinking: bool
    """Whether the model was asked to reason before answering."""
    status: TurnStatus
    """`running` while the answer is written. Then `completed`; `stopped`, because
    whoever asked stopped it; `failed`, because the model did; or `interrupted`, because
    the server that was writing it was restarted, or stopped answering."""
    finish_reason: str | None
    """Why the answer of a completed turn ended. `stop`: the model had finished.
    `length`: it ran into the limit on a single answer's size. `context_window`: the
    conversation and the answer together filled the model's context window. A model's
    server that doesn't count what it read and wrote says `length` for both limits, and
    so do turns recorded before the two were told apart. `time_limit`: the model was
    still writing when its server's time for a whole answer was over, and the answer
    stops there. A provider may give other reasons, such as `content_filter`."""
    error: str | None
    """For a failed turn, what went wrong, as a code: `model_unavailable`,
    `model_missing`, `context_overflow`, `model_refused`, `answer_interrupted`,
    `model_too_slow`, `model_error`, `tool_not_offered`, `tool_call_failed`,
    `too_many_steps`, `usage_limit`, `internal_error`. `model_too_slow`: its server's
    time for a whole answer was over before the model had written anything.
    `tool_not_offered`: the model tried to use a tool, such as a web search, which the
    chat doesn't have, or didn't offer it. `tool_call_failed`: the model tried to use one
    of the chat's tools, and its server refused the call. `too_many_steps`: the model
    kept using tools and didn't get to an answer. `usage_limit`: the usage limit was
    reached before the model could be asked again after a tool. What the model wrote for
    any of these four is counted all the same, as `credits` says."""
    input_tokens: int | None
    """What the model read, by its server's count: of the last time it was asked, for an
    answer of the chat's tools that asked it several times."""
    cached_input_tokens: int | None
    output_tokens: int | None
    """What the model wrote, by its server's count: of the last time it was asked, as
    `input_tokens`."""
    context_tokens: int | None
    """About how many tokens of the context window of the model that answered,
    `answered_by`, the conversation takes after this turn: what the model was shown, and
    the words it answered with. What it only thought isn't kept for the next question,
    and isn't counted: where it thought and then answered, the words' share of what it
    wrote is a guess, by characters. For an answer that used the chat's tools, it is
    what the model was shown the first time it was asked, and the words it answered
    with: its calls of tools and what they gave aren't kept for the next question, and
    aren't counted. Where the model's server said no count of that first time that can
    be right, and for such answers recorded before this was kept, it is of the last time
    the model was asked, their calls and what they gave among it. Empty while the turn
    runs, and when the model's server counted nothing, as for a stopped or failed turn,
    or one whose answer was cut at its time."""
    load_ms: int | None
    prompt_ms: int | None
    generation_ms: int | None
    credits: int | None
    """What the turn cost you, in credits, every time its model was asked together: see
    `GET /api/usage`. `0` for a model that costs nothing. Empty while it runs, and when
    nothing was counted for it: a turn that failed, but for one whose model tried to use
    a tool (`tool_not_offered`, `tool_call_failed`, `too_many_steps`) or that reached the
    usage limit after a tool (`usage_limit`), a turn that was interrupted, or one that
    wrote nothing and whose model's server counted nothing. But a turn stopped before its
    first word, once its model was asked, costs what the model was sent to read."""
    capped_by_usage: bool
    """Whether a usage limit left the answer less room than the model allows. With the
    `finish_reason` `length`, that is why the answer was cut. For an answer that used
    the chat's tools, once it has ended: of the last time the model was asked, as
    `finish_reason` is."""
    started_at: datetime
    first_word_at: datetime | None
    """When the first piece of the answer came, its reasoning included, by the server's
    clock. From `started_at`, that is how long the first word took: the wait for the
    model's server included. Empty while the turn runs, when the model wrote nothing,
    and for a turn that was given up on."""
    first_word_tokens: int | None
    """How many of `output_tokens` the model's server had counted when the first piece
    of the answer came, that piece's included, for a server that counts as it writes. A
    server that reasons before it sends anything has counted its thoughts by then. How
    fast the model wrote after `first_word_at` is `output_tokens` less this, over the
    time from `first_word_at` to `finished_at`. Never more than `output_tokens`. Empty
    while the turn runs, when the server said no count with its first piece, or one
    that can't be right, wherever `output_tokens` is empty, wherever `first_word_at` is
    empty, for an answer of the chat's tools that asked the model more than once, and
    for turns recorded before this was kept: for those, how fast the model wrote can't
    be told this way."""
    finished_at: datetime | None
    passages: list[ShownPassage]
    """The passages of documents the model was shown before the question, in the order
    it was shown them, each with the number its answer names it by: where each is from,
    never its text. Said from the turn's start on, and kept however the turn ended. They
    were found among the documents the questions of its branch brought, and stay as they
    were when a document is deleted. Empty for a turn shown none: one whose branch
    brought no document, and turns recorded before this was kept."""

    @classmethod
    def of(cls, turn: Turn, *, answer: Sequence[Part] | None) -> "TurnOut":
        """The turn as it is recorded. `answer` is what it wrote, as the parts of its
        answer, or `None` when it wrote nothing, or nothing yet: how much of the window
        its conversation takes after it follows from that (`context.tokens_after`). The
        passages its model was shown are read from its row (`turns.shown_to`)."""
        return cls(
            id=turn.id,
            model=turn.model,
            answered_by=turn.answered_by,
            passed_over=turn.passed_over,
            thinking=turn.thinking,
            status=turn.status,
            finish_reason=turn.finish_reason,
            error=turn.error,
            input_tokens=turn.input_tokens,
            cached_input_tokens=turn.cached_input_tokens,
            output_tokens=turn.output_tokens,
            context_tokens=context.tokens_after(
                answer or (),
                input_tokens=turn.input_tokens,
                output_tokens=turn.output_tokens,
                first_input_tokens=turn.first_input_tokens,
            ),
            load_ms=turn.load_ms,
            prompt_ms=turn.prompt_ms,
            generation_ms=turn.generation_ms,
            credits=turn.credits,
            capped_by_usage=turn.capped_by_usage,
            started_at=turn.created_at,
            first_word_at=turn.first_word_at,
            first_word_tokens=turn.first_word_tokens,
            finished_at=turn.finished_at,
            passages=[ShownPassage.of(shown) for shown in turns.shown_to(turn)],
        )


class MessageMetadata(Described):
    parent_id: uuid.UUID | None
    """The message this one follows. Empty for a first message."""
    created_at: datetime
    versions: list[uuid.UUID]
    """Every version of this message, oldest first, itself included: the messages
    that follow the same one. Show another with `PUT …/branch`."""
    turn: TurnOut | None = None
    """For an answer: the turn that wrote it."""
    documents: list[DocumentOut] = Field(default_factory=list)
    """For a question: the documents of yours it brought, in the order it named them, as
    `GET /api/documents/{document_id}` says each. Empty for an answer, and for a question
    that brought none: a later question of the branch says none, though its answer was
    written from the documents an earlier one brought. A document deleted is no longer
    among them."""
    feedback: Rating | None = None
    """For an answer: what you said of it, `good` or `bad`, with `PUT …/feedback`. Empty
    for an answer you said nothing of, and for a question."""


class MessageOut(Described):
    """A message, in the shape the web app's chat library reads: `id`, `role`, `parts`,
    and everything of Actio's own under `metadata`."""

    id: uuid.UUID
    role: Role
    parts: list[Part]
    metadata: MessageMetadata


class ModelTitle(Described):
    """A model on offer, by its name and its title."""

    id: str
    """The name to ask for it by, such as `standard`: its `id` in `GET /api/models`."""
    title: str
    """Its name for people, as `GET /api/models` gives it."""


class ConversationOut(ConversationSummary):
    current_leaf_id: uuid.UUID | None
    """The last message of the branch that is shown."""
    messages: list[MessageOut]
    """That branch, from its first message to its last."""
    unanswered: TurnOut | None
    """When the branch ends with a question: the last turn that tried to answer it. It
    says whether an answer is still being written, or why none came. Otherwise empty."""
    earlier_answers: list[uuid.UUID]
    """When the branch ends with a question: the answers that question has already, by
    their ids, oldest first. None of them is shown, since the branch ends at the
    question: `PUT …/branch` with one of them shows it. Otherwise empty."""
    models: list[ModelTitle]
    """The models on offer, in the order `GET /api/models` lists them: each by the `id`
    that a turn's `model` and `answered_by` name it by, and its title. Here so that the
    conversation can be shown from this answer alone, with the model that wrote each
    answer. Whether a model can answer right now is for `GET /api/models` to say."""


class ConversationSearch(Body):
    query: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=QUERY_MAX)
    ]
    """The words to search for, in any order, whatever their case. A word is letters and
    digits, and every sign parts words, here and in what is searched: `3.14` is the words
    `3` and `14`. A conversation is found when one of its messages, a question or an answer,
    or its title holds all of them, each as a word or as the beginning of one: `ref pol`
    finds "refund policy", and `array` finds `np.array`. Words that stand apart, one in each
    of two messages, find nothing."""
    limit: Annotated[int, Field(ge=1, le=PAGE_MAX)] = PAGE_DEFAULT
    """How many conversations a page has, at the most."""
    cursor: Annotated[str, StringConstraints(max_length=CURSOR_MAX)] | None = None
    """Where to go on: the `next_cursor` of the page before. Leave it out for the first
    page."""


class Rename(Body):
    title: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=TITLE_MAX)
    ]


class ShowBranch(Body):
    message_id: uuid.UUID = Field(description="Any message of the branch to show.")


class GiveFeedback(Body):
    rating: Rating | None
    """What you say of the answer: `good` or `bad`. `null` takes back what you said of it.
    It can't be left out."""


class FeedbackOut(Described):
    """What is said of an answer."""

    rating: Rating | None
    """`good` or `bad`, as it is kept now. `null`: nothing is said of the answer."""


async def get_own_conversation(
    conversation_id: uuid.UUID, principal: CurrentPrincipal, db: Database
) -> Conversation:
    """The conversation in the path, if it is the caller's. Otherwise 404."""
    conversation = await conversations.get(db, conversation_id, user_id=principal.user_id)
    if conversation is None:
        raise Problem(404, "No such conversation.")
    return conversation


OwnConversation = Annotated[Conversation, Depends(get_own_conversation)]


@router.get("")
async def list_conversations(
    principal: CurrentPrincipal,
    db: Database,
    now: Now,
    limit: Annotated[int, Query(ge=1, le=PAGE_MAX)] = PAGE_DEFAULT,
    cursor: Annotated[str | None, Query(max_length=CURSOR_MAX)] = None,
) -> ConversationList:
    """Your conversations, most recently active first, a page at a time. While a
    conversation's title is on its way, its `title_pending` says so."""
    page, more = await conversations.list_page(
        db,
        user_id=principal.user_id,
        limit=limit,
        after=_read_cursor(cursor) if cursor is not None else None,
    )
    return ConversationList(
        items=[ConversationSummary.of(conversation, now=now) for conversation in page],
        next_cursor=_write_cursor(more) if more is not None else None,
    )


@router.post("/search")
async def search_conversations(
    body: ConversationSearch, principal: CurrentPrincipal, db: Database, now: Now
) -> FoundConversations:
    """Search your conversations by the words of their messages and of their titles, a
    page at a time, in the list's order. Every message is searched, on every branch, shown
    or not; what a model thought before it answered, and what it asked of a tool, is not.
    Each conversation comes with an excerpt of the newest message that was found in it.
    Changes nothing: the words go in the body so that they stand in no address."""
    page, more = await history.find(
        db,
        user_id=principal.user_id,
        asked=body.query,
        limit=body.limit,
        after=_read_cursor(body.cursor) if body.cursor is not None else None,
    )
    return FoundConversations(
        items=[FoundConversation.found(found, now=now) for found in page],
        next_cursor=_write_cursor(more) if more is not None else None,
    )


@router.get("/{conversation_id}", responses=NOT_YOURS)
async def get_conversation(
    conversation: OwnConversation, db: Database, catalog: Models, now: Now
) -> ConversationOut:
    """One conversation, with the messages of the branch that is shown."""
    return await _with_messages(db, conversation, catalog, now)


@router.patch("/{conversation_id}", responses=NOT_YOURS)
async def rename_conversation(
    body: Rename, conversation: OwnConversation, db: Database, now: Now
) -> ConversationSummary:
    """Give the conversation a title. Its place in the list doesn't change."""
    conversations.rename(conversation, body.title)
    await db.commit()
    return ConversationSummary.of(conversation, now=now)


@router.put("/{conversation_id}/branch", responses=NO_SUCH)
async def show_branch(
    body: ShowBranch, conversation: OwnConversation, db: Database, catalog: Models, now: Now
) -> ConversationOut:
    """Show the branch that passes through a message: another version of a question,
    or of an answer, and what followed it. Where that branch forks again further down,
    the newest version is shown."""
    try:
        await tree.show_branch_through(db, conversation, body.message_id)
    except tree.NoSuchMessageError:
        raise Problem(404, "This conversation has no such message.") from None
    await db.commit()
    return await _with_messages(db, conversation, catalog, now)


@router.put("/{conversation_id}/messages/{message_id}/feedback", responses=NO_SUCH_ANSWER)
async def give_feedback(
    message_id: uuid.UUID,
    body: GiveFeedback,
    conversation: OwnConversation,
    db: Database,
    now: Now,
) -> FeedbackOut:
    """Say of an answer that it was good or bad, and answer with what is kept.

    Any answer of the conversation, on whatever branch, shown or not. One opinion an
    answer: another one takes its place, and `null` takes it back, also where there was
    none. The conversation says it with the answer, as its `feedback`, whenever it is read.
    404 for a question, and for an answer that is still being written. 422 for another
    word, or for a body without `rating`, and nothing changes."""
    try:
        await feedback.keep(db, conversation, message_id, body.rating, now=now)
    except feedback.NoSuchAnswerError:
        raise Problem(404, "This conversation has no such answer.") from None
    await db.commit()
    return FeedbackOut(rating=body.rating)


@router.delete("/{conversation_id}", status_code=204, responses=NOT_YOURS)
async def delete_conversation(conversation: OwnConversation, db: Database, runner: Runner) -> None:
    """Delete the conversation and every message in it, on every branch, and the
    documents its questions brought, unless another conversation of yours holds them.
    There is no way back.

    A question that brings one of those documents in another conversation at that very
    moment either keeps it, or finds it gone and is answered 404, as for a document that
    isn't there. A document in use at that moment that then stays with no conversation
    holding it is deleted later instead, once an hour has passed since its upload,
    unless a question has brought it by then. An answer that is being written in the
    conversation is stopped first: nobody could read it. What it had used until then is
    counted, as for any answer that is stopped."""
    writing = await turns.running_in(db, conversation)
    if writing is not None:
        await db.commit()  # the turn records itself, in a transaction of its own
        await runner.stop(writing)
    await conversations.delete(db, conversation)
    await db.commit()


async def _with_messages(
    db: Database, conversation: Conversation, catalog: Models, now: datetime
) -> ConversationOut:
    # A turn whose server died still says `running`. Looking is when that is noticed.
    await turns.give_up_on_stale(db, conversation.id, now=now)
    await db.commit()
    # From here to the end nothing may change underneath: see `hold_still`.
    if not await conversations.hold_still(db, conversation):
        raise Problem(404, "No such conversation.")
    branch = await tree.shown_branch(db, conversation)
    versions = await tree.versions(db, conversation, branch)
    # The documents each question brought: one statement, whatever the branch's length.
    brought = await attachments.by_message(db, branch)
    answers = [message.id for message in branch if message.role == "assistant"]
    wrote = await turns.that_wrote(db, conversation, answers)
    # What was said of each answer: one statement too.
    said = await feedback.said_of(db, answers)
    unanswered = None
    earlier_answers: list[uuid.UUID] = []
    if branch and branch[-1].role == "user":
        unanswered = await turns.latest_for(db, conversation, branch[-1].id)
        # A question asked again stands at the end until its new answer is stored, and
        # stays there when none comes: the answers it had are on no branch that is shown.
        earlier_answers = await tree.answers_to(db, conversation, branch[-1].id)
    return ConversationOut(
        id=conversation.id,
        title=conversation.title,
        title_pending=titles.on_its_way(conversation, now=now),
        created_at=conversation.created_at,
        last_active_at=conversation.last_active_at,
        current_leaf_id=conversation.current_leaf_id,
        messages=[
            _message(
                message,
                versions[message.id],
                wrote.get(message.id),
                brought.get(message.id),
                said.get(message.id),
            )
            for message in branch
        ],
        # A turn that wrote an answer put it after the question, at the end of the branch
        # (`tree.append`): one that leaves the question at the end wrote none.
        unanswered=TurnOut.of(unanswered, answer=None) if unanswered else None,
        earlier_answers=earlier_answers,
        # The models file's, as the catalog holds it: no server is asked, and nothing
        # is waited for. A model is on offer whether or not it can answer now.
        models=[ModelTitle(id=offered.name, title=offered.title) for offered in catalog],
    )


def _message(
    message: Message,
    versions: list[uuid.UUID],
    turn: Turn | None,
    documents: Sequence[Document] | None,
    rating: Rating | None,
) -> MessageOut:
    parts = from_stored(message.parts)  # once: the message's turn reads them too
    return MessageOut(
        id=message.id,
        role=message.role,
        parts=parts,
        metadata=MessageMetadata(
            parent_id=message.parent_id,
            created_at=message.created_at,
            versions=versions,
            turn=TurnOut.of(turn, answer=parts) if turn else None,
            documents=[DocumentOut.of(document) for document in documents or ()],
            feedback=rating,
        ),
    )


# --- The list's cursor, and a search's ------------------------------------------------
# Opaque to clients: the place where a page ended, as text that survives a URL.


def _write_cursor(cursor: Cursor) -> str:
    plain = f"{cursor.last_active_at.isoformat()}|{cursor.id}"
    return base64.urlsafe_b64encode(plain.encode()).decode().rstrip("=")


def _read_cursor(text: str) -> Cursor:
    try:
        plain = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)).decode()
        moment, _, conversation_id = plain.partition("|")
        cursor = Cursor(datetime.fromisoformat(moment), uuid.UUID(conversation_id))
        if cursor.last_active_at.tzinfo is None:
            raise ValueError("a moment without its time zone")
    except ValueError:  # also what bad base64 and bad UTF-8 raise
        raise Problem(422, "This cursor didn't come from this API.") from None
    return cursor
