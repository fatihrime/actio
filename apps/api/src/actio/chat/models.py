"""The tables behind conversations: the conversations, their messages, the turns in
which a model answered, the documents a question brought, and what was said of an
answer."""

import uuid
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from actio.core.database import Base
from actio.identity.models import User
from actio.knowledge.models import Document

Role = Literal["user", "assistant"]
TurnStatus = Literal["running", "completed", "stopped", "failed", "interrupted"]
TitleBy = Literal["question", "model", "person"]
Rating = Literal["good", "bad"]
"""What can be said of an answer (`Feedback`). The database holds the same two words
(`rating_is_known`): another one needs a migration."""

FOLDED, FOLDED_TO = "İIı-_/@<&.+~", "iii         "
"""What Postgres's `translate` makes of a text before its words are made, character for
character: of a message's (`WORDS`), a title's and a search's (`actio.chat.history`).

Turkish's dotted capital İ, plain capital I and dotless ı are one letter, `i`, whatever
the database's locale, as in a passage's words (`actio.knowledge.models.WORDS`).

And nine signs are a space, so that a word is letters and digits, and every sign parts
words: these are the ASCII signs that Postgres's parser would keep inside a word, or read
more behind. It begins to read an address, a path, a tag, a comment or a hyphenated word
at each of the first five, and begins again behind it when it was none: the words of a
question of 100,000 characters, `a_` over and over, took it 51 s, and take 27 ms so, and
at `a@1` over and over it gave up, so that the question couldn't have been stored. It
makes no word of what it takes for a tag or an entity, `Saddle` in `List<Saddle>` and
`clamp` in `&clamp;`. And with a full stop, a plus sign or a tilde left it makes one word
of `np.array`, of `+90` and of `~5`, which `array`, `90` and `5` don't begin (ADR 0097,
"Measured")."""

TEXTS = """jsonb_path_query_array(parts, '$[*] ? (@.type == "text").text')"""
"""The texts of a message's `text` parts, as Postgres takes them from its `parts`, in
their order: an array of strings. Never its reasoning, a call of a tool, or a name of the
stored JSON. What is searched of a message, and what its excerpt is cut from."""

WORDS = (
    f"strip(jsonb_to_tsvector('simple', translate({TEXTS}::text, '{FOLDED}', '{FOLDED_TO}')"
    """::jsonb, '["string"]'))"""
)
"""What a message's words are made of, as Postgres makes them (`Message.words`): its
texts, folded as JSON and read back as JSON, so that what is folded is strings alone and
an escape such as `\\n` is never read as a word's letters, each string by the
configuration `simple`, which stems nothing and drops no word, and without the words'
positions, which nothing reads: no phrase is searched, and nothing is ranked."""


class Conversation(Base):
    """One conversation, belonging to one account.

    Its messages form a tree, because a message can be written again: editing a
    question, or asking for another answer, starts a new branch beside the old one.
    `current_leaf_id` says which branch is shown: the one that ends at that message.
    """

    __tablename__ = "conversations"
    __table_args__ = (
        # The shown branch must end in this conversation, not in someone else's.
        ForeignKeyConstraint(
            ["id", "current_leaf_id"],
            ["messages.conversation_id", "messages.id"],
            use_alter=True,  # the two tables point at each other: this one is added last
        ),
        # For the list of an account's conversations, most recently active first.
        Index(None, "user_id", "last_active_at", "id"),
        CheckConstraint("title_by IN ('question', 'model', 'person')", name="title_by_is_known"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    # The accounts' table is named through its class, not as the text "users.id": so
    # loading this module loads that one, and a process that only handles conversations
    # still knows the table they point at.
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(User.id, ondelete="CASCADE"))
    title: Mapped[str | None]
    """Empty until someone, or something, names the conversation."""
    title_by: Mapped[TitleBy] = mapped_column(String)
    """Who named the conversation: `question`, its title is still its first question's
    first line, or empty, and a model may replace it; `model`, a model wrote it
    (`actio.chat.titles`); `person`, someone renamed it, and nothing writes over it."""
    title_asked_at: Mapped[datetime | None]
    """When a model was asked for the title. Empty: never."""
    current_leaf_id: Mapped[uuid.UUID | None]
    """The last message of the branch that is shown. Empty while there are no messages."""
    created_at: Mapped[datetime]
    last_active_at: Mapped[datetime]
    """When a message was last added. Renaming a conversation doesn't change it, so
    the list keeps its order."""


class Message(Base):
    """One message: what a person asked, or what a model answered.

    `parent_id` is the message it follows. A first message has none. Messages with the
    same parent are alternatives to each other: versions of a question, or of an answer.
    """

    __tablename__ = "messages"
    __table_args__ = (
        # What the two rules below point at: a message, named together with its conversation.
        UniqueConstraint("conversation_id", "id"),
        # A message follows a message of the same conversation.
        ForeignKeyConstraint(
            ["conversation_id", "parent_id"],
            ["messages.conversation_id", "messages.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("role IN ('user', 'assistant')", name="role_is_known"),
        # For finding the messages that follow one.
        Index(None, "conversation_id", "parent_id"),
    )
    # Or every message stored has its words sent back: SQLAlchemy asks for what Postgres
    # computed with the insert, a deferred column's value too.
    __mapper_args__ = {"eager_defaults": False}  # noqa: RUF012 - SQLAlchemy reads it

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE")
    )
    parent_id: Mapped[uuid.UUID | None]
    role: Mapped[Role] = mapped_column(String)
    """Who wrote it: a person (`user`) or a model (`assistant`)."""
    parts: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    """What the message is made of, in order: see `actio.chat.parts`."""
    created_at: Mapped[datetime]
    words: Mapped[str] = mapped_column(TSVECTOR, Computed(WORDS, persisted=True), deferred=True)
    """The words of its texts, as Postgres makes them by `WORDS` whenever the message is
    written: never written by Actio. For the search of an account's conversations
    (`actio.chat.history`), which reads them of every message of the account until its
    page is full: no index has them (ADR 0097). Loaded only when asked for."""


class Turn(Base):
    """One attempt to answer a question: which model was asked, and how it ended.

    A question can be answered more than once, so it can have several turns. A turn
    that produced something points at the answer it wrote. One that failed before the
    model said anything has no answer: the question stays, to be asked again.
    """

    __tablename__ = "turns"
    __table_args__ = (
        # The question and the answer are messages of the turn's own conversation.
        ForeignKeyConstraint(
            ["conversation_id", "question_id"],
            ["messages.conversation_id", "messages.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["conversation_id", "answer_id"],
            ["messages.conversation_id", "messages.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "status IN ('running', 'completed', 'stopped', 'failed', 'interrupted')",
            name="status_is_known",
        ),
        CheckConstraint("(status = 'running') = (finished_at IS NULL)", name="running_or_finished"),
        CheckConstraint("status = 'running' OR draft IS NULL", name="draft_only_while_running"),
        # One answer is written at a time in a conversation, whatever code starts a turn.
        Index(
            "uq_turns_conversation_id_running",
            "conversation_id",
            unique=True,
            postgresql_where=text("status = 'running'"),
        ),
        Index(None, "conversation_id", "question_id"),
        Index(None, "conversation_id", "answer_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE")
    )
    question_id: Mapped[uuid.UUID]
    answer_id: Mapped[uuid.UUID | None]
    model: Mapped[str]
    """The model's name in the catalog, such as `standard`, as it was asked for."""
    answered_by: Mapped[str | None]
    """The name in the catalog of the model that wrote the turn's answer: the one asked,
    or one asked in its place (ADR 0028). Written with the turn's outcome. Empty while
    the turn runs, when no model handed anything on, for a turn that was given up on,
    whose process said nothing of it, and for the turns recorded before it was kept."""
    passed_over: Mapped[str | None]
    """Why the model asked didn't write the answer, where `answered_by` names another
    (ADR 0028), as a short code: `unreachable`, `missing`, `room`, `limit` or `failing`,
    what kept it from being asked first, or the code of its own failure where it was
    tried and failed before its first word, as `error` has them: see
    `actio.chat.answering`. Written with the turn's outcome. Empty wherever `answered_by`
    is empty or names the model asked, and for the turns recorded before it was kept."""
    thinking: Mapped[bool]
    """Whether the model was asked to reason before answering."""
    status: Mapped[TurnStatus] = mapped_column(String)
    """`running` while the answer is written. Then how it ended: `completed`; `stopped`,
    because whoever asked stopped it; `failed`, because the model did; or `interrupted`,
    because the process that was writing it shut down, or is gone."""
    finish_reason: Mapped[str | None]
    """Why the model stopped writing, for a completed turn: `stop`, `length`, …"""
    error: Mapped[str | None]
    """What went wrong, for a failed turn, as a short code: see `actio.chat.answering`."""
    input_tokens: Mapped[int | None]
    cached_input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    """Token counts as the provider reported them. Empty when it reported none: a turn
    that was stopped, or failed, usually has none. Empty too when what it reported
    couldn't be right (`actio.chat.answering`)."""
    first_input_tokens: Mapped[int | None]
    """What the turn's first request read, by its model's server's count, for a turn
    that asked its model again after a call of a tool (ADR 0068), whose counts above are
    its last request's: written with the turn's outcome, beside them, for a completed
    turn whose first request's count can be right (`actio.chat.answering`). What the
    conversation takes of the window after it is reckoned from this
    (`actio.chat.context.tokens_after`): the last request read the calls and what they
    gave, which don't go back with the next question. Empty while the turn runs, for a
    turn of one request, for one whose answer was cut at its time, for every other
    ending, for a turn that was given up on, and for the turns recorded before it was
    kept."""
    load_ms: Mapped[int | None]
    prompt_ms: Mapped[int | None]
    generation_ms: Mapped[int | None]
    """Where the time went, for providers that say: loading the model, reading the
    prompt, writing the answer."""
    credits: Mapped[int | None] = mapped_column(BigInteger)
    """What the turn cost its account, as the usage ledger has it: 0 for a model that
    costs nothing. Empty when nothing was counted for the turn: it failed, but where its
    model called a tool (`answering.TOOL_NOT_OFFERED`), or was interrupted, or it wrote
    nothing and its model's server counted nothing, but where it was stopped once a model
    was asked (`answering.used`)."""
    capped_by_usage: Mapped[bool] = mapped_column(server_default=false())
    """Whether the answer was given less room than the model allows, because a usage
    limit was near. With the finish reason `length`, that is why it was cut."""
    created_at: Mapped[datetime]
    alive_at: Mapped[datetime]
    """When the process that writes the answer last said it was still at it: every few
    seconds while the turn runs. A running turn that has been silent for too long is
    taken for dead: see `actio.chat.turns.STALE_AFTER`."""
    draft: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    """What the answer holds so far, saved with each beat, and the id its readers were
    told it has: see `actio.chat.turns.Draft`. Empty until something is written, and once
    the turn has ended. A turn whose process died is given up on with it as its answer."""
    first_word_at: Mapped[datetime | None]
    """When the first piece of the model's answer came, its reasoning included, by the
    clock of the process that wrote the turn: written with the turn's outcome. Empty
    while the turn runs, when the model wrote nothing, and for a turn that was given up
    on, whose process said nothing of it."""
    first_word_tokens: Mapped[int | None]
    """How many of `output_tokens` the model's server had counted when the first piece
    of the answer came, that piece's included, for a server that counts as it writes:
    written with the turn's outcome, for a completed turn whose count is kept, and only
    when it can be right (`actio.chat.answering`). Empty while the turn runs, when the
    server said no count with its first piece, wherever `first_word_at` is empty, and
    for the turns recorded before it was kept."""
    finished_at: Mapped[datetime | None]
    passages: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB(none_as_null=True))
    """Where each passage of a document its model was shown came from, in the order
    shown, never its text: see `actio.chat.turns.Shown`. Written when the turn begins,
    and never again: no ending touches it. Empty for a turn shown none, and for the turns
    recorded before it was kept. A record of what was shown: no key points at a document
    from it, and a document deleted leaves it as it is."""


class Attachment(Base):
    """A document a question brought (ADR 0058): the question, by its conversation and
    its id, the document, and where it stands among those the question brought. A turn
    answers from the documents attached to any message of its branch, the question's
    own included, and from none beside it.

    It goes with its message, and so with its conversation, and with its document. Of a
    search, nothing else is kept but where each passage shown came from, on the turn's
    row (`Turn.passages`, ADR 0059): no vector of a question, and no passage's text."""

    __tablename__ = "attachments"
    __table_args__ = (
        # The question is a message of the conversation named beside it.
        ForeignKeyConstraint(
            ["conversation_id", "message_id"],
            ["messages.conversation_id", "messages.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("position >= 0", name="position_from_0"),
        # For a document's delete, which takes its attachments, and for the
        # conversations that hold a document.
        Index(None, "document_id"),
        # For the look before a turn: whether a conversation has any.
        Index(None, "conversation_id"),
    )

    conversation_id: Mapped[uuid.UUID]
    message_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    """The question that brought the document."""
    # The documents' table is named through its class, not as the text "documents.id":
    # so loading this module loads that one.
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(Document.id, ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int]
    """Where the document stands among those its question brought, in the question's
    order, from 0."""


class Feedback(Base):
    """What was said of an answer, that it was good or bad (ADR 0100): one row an answer,
    which a second opinion writes over, and none for an answer nothing is said of. Written
    and read through `actio.chat.feedback` alone.

    It names the answer and its conversation, and no account: the conversation says whose
    it is, so what a guest said is its account's once the conversation is. It goes with its
    answer, and so with its conversation."""

    __tablename__ = "feedback"
    __table_args__ = (
        # The answer is a message of the conversation named beside it.
        ForeignKeyConstraint(
            ["conversation_id", "message_id"],
            ["messages.conversation_id", "messages.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("rating IN ('good', 'bad')", name="rating_is_known"),
    )

    conversation_id: Mapped[uuid.UUID]
    message_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    """The answer it is said of. The database holds that it is a message of the
    conversation, and `actio.chat.feedback` that it is no question."""
    rating: Mapped[Rating] = mapped_column(String)
    """`good` or `bad`."""
    given_at: Mapped[datetime]
    """When it was last said: a second opinion dates the row anew."""
