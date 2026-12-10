"""The tables behind documents: a document an account uploaded, its bytes, apart, and
the passages its text was cut into."""

import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import CheckConstraint, ForeignKey, Index, LargeBinary, String, text
from sqlalchemy.orm import Mapped, mapped_column

from actio.core.database import Base
from actio.identity.models import User

Kind = Literal["pdf", "docx", "text"]

State = Literal["waiting", "ready", "failed"]
"""Where a document's reading is: `waiting`, kept and not read yet; `ready`, read, and
its passages are there; `failed`, not read, and never will be."""

FailedFor = Literal["locked", "unreadable", "no_text", "too_long", "too_slow", "error"]
"""Why a document wasn't read (`actio.knowledge.reading`): `locked`, a PDF that needs a
password; `unreadable`, a file that can't be read as its kind; `no_text`, read, and no
passage came of it; `too_long`, more text than is read, or more passages than are kept;
`too_slow`, not read within the time limit; `error`, Actio's own: its reading broke off
too often, or failed for a reason no file causes."""


class Document(Base):
    """A file an account uploaded, to be answered from: what it is, never what it holds.
    It is the account's until the account deletes it, and goes with the account."""

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint("kind IN ('pdf', 'docx', 'text')", name="kind_is_known"),
        CheckConstraint("byte_count > 0", name="has_bytes"),
        CheckConstraint("state IN ('waiting', 'ready', 'failed')", name="state_is_known"),
        CheckConstraint(
            "failed_for IN ('locked', 'unreadable', 'no_text', 'too_long', 'too_slow', 'error')",
            name="failed_for_is_known",
        ),
        CheckConstraint(
            "(state = 'failed') = (failed_for IS NOT NULL)", name="failed_for_a_reason"
        ),
        CheckConstraint("tries >= 0", name="tries_from_0"),
        # For the list of an account's documents, newest first.
        Index(None, "user_id", "uploaded_at", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    # The accounts' table is named through its class, not as the text "users.id": so
    # loading this module loads that one.
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey(User.id, ondelete="CASCADE"))
    name: Mapped[str]
    """The file's name as it was uploaded with, made one line (`documents.cleaned`)."""
    kind: Mapped[Kind] = mapped_column(String)
    """What kind of file it is, told by its bytes (`documents.kind_of`): `pdf`, `docx` or
    `text`."""
    byte_count: Mapped[int]
    """How long the file is, in bytes: what the bytes' row holds, counted when it came."""
    uploaded_at: Mapped[datetime]
    state: Mapped[State] = mapped_column(String)
    """Where its reading is: `waiting` from when it is kept, then `ready` or `failed`,
    which the worker writes once (`documents.read`)."""
    failed_for: Mapped[FailedFor | None] = mapped_column(String)
    """Why it wasn't read: set exactly when `state` is `failed`."""
    tries: Mapped[int] = mapped_column(server_default=text("0"))
    """How many times a reading of it began: a reading that a stop or a worker that died
    cut off counts too, and one that began `documents.TRIES_AT_MOST` times ends it as
    `failed`."""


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
    most `reading.PASSAGE_MAX` characters, under the headings above it. They go with
    their document."""

    __tablename__ = "passages"
    __table_args__ = (
        CheckConstraint("position >= 0", name="position_from_0"),
        CheckConstraint("page >= 1", name="page_from_1"),
        CheckConstraint("text <> ''", name="has_text"),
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
