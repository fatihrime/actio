"""The tables behind documents: a document an account uploaded, or one of the
installation's knowledge base, its bytes, apart, and the passages its text was cut into,
each with its vector and its words."""

import uuid
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import (
    CheckConstraint,
    Computed,
    Dialect,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.dialects.postgresql.base import ischema_names
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import UserDefinedType

from actio.core.database import Base
from actio.identity.models import User

Kind = Literal["pdf", "docx", "text"]

State = Literal["waiting", "embedding", "ready", "failed"]
"""Where a document is: `waiting`, kept and not read yet; `embedding`, read and cut, its
passages being embedded; `ready`, read, cut, and every passage has its vector;
`failed`, not read or not embedded, and never will be."""

FailedFor = Literal["locked", "unreadable", "no_text", "too_long", "too_slow", "error"]
"""Why a document wasn't read (`actio.knowledge.reading`): `locked`, a PDF that needs a
password; `unreadable`, a file that can't be read as its kind; `no_text`, read, and no
passage came of it; `too_long`, more text than is read, or more passages than are kept;
`too_slow`, not read within the time limit; `error`, Actio's own: its reading or the
embedding of its passages broke off too often, or failed for a reason no file causes, a
model that couldn't embed them among it (`actio.knowledge.embedding`)."""

VECTOR_LENGTH = 1_024
"""How many numbers a passage's vector holds: `bge-m3`'s, the model the shipped models
file names to embed texts (ADR 0054). The one place the number stands in the code: a
models file that names a model of another length has its documents `failed`, and going
over to one takes a migration of the column."""

WORDS = "to_tsvector('simple', translate(coalesce(heading, '') || ' ' || text, 'İIı', 'iii'))"
"""What a passage's words are made of, as Postgres makes them (`Passage.words`): its
heading and its text, by the configuration `simple`, which stems nothing and drops no
word, since a document is in any language, Turkish and English both expected. Turkish's
dotted capital İ, plain capital I and dotless ı are folded to `i` first, so that `ISI`,
`ısı`, `Isı` and `isi` are one word whatever the database's locale: its `lower` makes `İ`
and `I` an `i` and leaves `ı` (ADR 0057, "Measured")."""


class Vector(UserDefinedType[list[float]]):
    """pgvector's `vector`, of `length` numbers: a list of floats, written as pgvector's
    text, `[0.1,0.2,…]`, which psycopg sends untyped and Postgres takes as a vector, and
    read back from it. Of our own, so that no package comes in for it: pgvector's own for
    Python needs numpy. Postgres keeps each number in 4 bytes, so a vector read back is
    the one written to a float's 4 bytes, and refuses a vector of another length than
    its column's, one that holds `NaN` or an infinity, and one with a number those 4
    bytes can't hold, as `1e39`.

    Registered among the types the Postgres dialect knows by their names, so that
    reflecting a table that has one, as the check that the models and the migrations
    agree does, knows it, with its length, and warns of nothing."""

    cache_ok = True

    def __init__(self, length: int | None = None) -> None:
        self.length = length

    def get_col_spec(self, **_: Any) -> str:
        return "vector" if self.length is None else f"vector({self.length})"

    def bind_processor(self, _dialect: Dialect) -> Callable[[Sequence[float] | None], str | None]:
        def written(vector: Sequence[float] | None) -> str | None:
            if vector is None:
                return None
            return "[" + ",".join(repr(float(number)) for number in vector) + "]"

        return written

    def result_processor(
        self, _dialect: Dialect, _coltype: object
    ) -> Callable[[str | None], list[float] | None]:
        def read(said: str | None) -> list[float] | None:
            if said is None:
                return None
            return [float(number) for number in said.strip("[]").split(",")]

        return read


ischema_names["vector"] = Vector


class Document(Base):
    """A file an account uploaded, to be answered from: what it is, never what it holds.
    It is the account's until the account deletes it, or until no question's attachment
    names it any more: it goes with the last conversation that held it, or, held by
    none, once an hour has passed since its upload (ADR 0060). It goes with the account
    too.

    A document of no account is the installation's: its knowledge base, which a
    channel's chats are answered from, loaded by `actio knowledge` and replaced whole by
    the next load (`actio.knowledge.base`, ADR 0080). No account's lookup finds one,
    since each compares `user_id` with the account's, which a null never equals, and the
    worker's clearing-away leaves it."""

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint("kind IN ('pdf', 'docx', 'text')", name="kind_is_known"),
        CheckConstraint("byte_count > 0", name="has_bytes"),
        CheckConstraint(
            "state IN ('waiting', 'embedding', 'ready', 'failed')", name="state_is_known"
        ),
        CheckConstraint(
            "failed_for IN ('locked', 'unreadable', 'no_text', 'too_long', 'too_slow', 'error')",
            name="failed_for_is_known",
        ),
        CheckConstraint(
            "(state = 'failed') = (failed_for IS NOT NULL)", name="failed_for_a_reason"
        ),
        CheckConstraint("tries >= 0", name="tries_from_0"),
        # For the list of an account's documents, newest first, and the knowledge base's,
        # whose `user_id` is null.
        Index(None, "user_id", "uploaded_at", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    # The accounts' table is named through its class, not as the text "users.id": so
    # loading this module loads that one.
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey(User.id, ondelete="CASCADE"))
    """The account it is of, or nothing for one of the installation's knowledge base."""
    name: Mapped[str]
    """The file's name as it was uploaded with, made one line (`documents.cleaned`)."""
    kind: Mapped[Kind] = mapped_column(String)
    """What kind of file it is, told by its bytes (`documents.kind_of`): `pdf`, `docx` or
    `text`."""
    byte_count: Mapped[int]
    """How long the file is, in bytes: what the bytes' row holds, counted when it came."""
    uploaded_at: Mapped[datetime]
    state: Mapped[State] = mapped_column(String)
    """Where it is: `waiting` from when it is kept, then `embedding` or `failed`, which
    its reading writes once (`documents.read`), then from `embedding` `ready` or
    `failed`, which its embedding writes once (`embedding.embed`)."""
    failed_for: Mapped[FailedFor | None] = mapped_column(String)
    """Why it wasn't read, or embedded: set exactly when `state` is `failed`."""
    tries: Mapped[int] = mapped_column(server_default=text("0"))
    """How many times the step it is at began: its reading while `waiting`, the
    embedding of the batch of passages in hand while `embedding`. A step that a stop or
    a worker that died cut off counts too, and one that began `TRIES_AT_MOST` times
    ends it as `failed`. 0 again when its reading settles it, and after every batch of
    vectors written."""


class DocumentContent(Base):
    """A document's bytes, exactly as they came, in a table of their own: so that
    reading or listing documents never carries a file's bytes. One function reads them
    (`documents.content_of`). They go with their document."""

    __tablename__ = "document_contents"

    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(Document.id, ondelete="CASCADE"), primary_key=True
    )
    content: Mapped[bytes] = mapped_column(LargeBinary)
    """The file, byte for byte: `bytea`, which Postgres keeps compressed where that
    saves room, and apart from the row when it is long."""


class Passage(Base):
    """A part of a document's text, as its reading cut it (`actio.knowledge.reading`): at
    most `reading.PASSAGE_MAX` characters, under the headings above it, with its vector
    once it is embedded (`actio.knowledge.embedding`) and its words, which Postgres
    makes. They go with their document.

    No index on the vectors: a search compares every passage of the documents it is
    given, those attached on a turn's branch (`actio.knowledge.search`), found by the
    primary key's `document_id`, which is exact, and costs about 10 ms a thousand
    passages; an HNSW index made every write slower, and gave fewer rows than asked under
    a document's filter (ADR 0057). The words have a GIN index."""

    __tablename__ = "passages"
    __table_args__ = (
        CheckConstraint("position >= 0", name="position_from_0"),
        CheckConstraint("page >= 1", name="page_from_1"),
        CheckConstraint("text <> ''", name="has_text"),
        # For a search by words.
        Index(None, "words", postgresql_using="gin"),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(Document.id, ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(primary_key=True)
    """Where it stands among its document's passages, in the document's order, from 0."""
    page: Mapped[int | None]
    """The page of a PDF its first character is on, from 1. Nothing for another kind."""
    heading: Mapped[str | None]
    """The headings above it, outermost first, joined by ` > `, on one line. Nothing
    when it stands under none."""
    text: Mapped[str]
    embedding: Mapped[list[float] | None] = mapped_column(Vector(VECTOR_LENGTH), deferred=True)
    """Its vector, `VECTOR_LENGTH` numbers, of what is embedded of it
    (`embedding.as_embedded`): nothing until it is embedded. Loaded only when asked for:
    about 4 kB a passage."""
    words: Mapped[str] = mapped_column(TSVECTOR, Computed(WORDS, persisted=True), deferred=True)
    """Its heading's words and its text's, as Postgres makes them by `WORDS` whenever
    the passage is written: never written by Actio. Loaded only when asked for."""
