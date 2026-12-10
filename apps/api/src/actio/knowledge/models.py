"""The tables behind documents: a document an account uploaded, and its bytes, apart."""

import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import CheckConstraint, ForeignKey, Index, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from actio.core.database import Base
from actio.identity.models import User

Kind = Literal["pdf", "docx", "text"]


class Document(Base):
    """A file an account uploaded, to be answered from: what it is, never what it holds.
    It is the account's until the account deletes it, and goes with the account."""

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint("kind IN ('pdf', 'docx', 'text')", name="kind_is_known"),
        CheckConstraint("byte_count > 0", name="has_bytes"),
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
