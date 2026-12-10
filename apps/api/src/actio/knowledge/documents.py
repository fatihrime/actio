"""Documents: what kind a file is, its name, and keeping, listing, reading and deleting
one, each an account's own.

A file's kind is told by its bytes alone (`kind_of`), never by its name or by what its
sender said it was: a sniff, which chooses who reads the file later. Whether a PDF
opens is that reading's to say: nothing here opens or parses a file, and nothing makes a
second copy of it that lasts. Its name is what its sender wrote, made one line
(`cleaned`), since a later step shows it to a model as a passage's source. Nothing here
writes a name into the log.

A document's row says what it is; its bytes are a row of their own, which nothing but
`content_of` reads, so that a list never carries a file. How many documents an account
may keep is its plan's to say, which the caller asks: `keep` counts them under the
account's row, so that two uploads of one account are counted one after the other.

Every lookup takes the id of the account that is asking, and finds only what belongs to
it: someone else's document and one that doesn't exist look the same. Like the rest of
the domain modules, these functions never commit, and take the time as `now`.
"""

import codecs
import re
import unicodedata
import uuid
from datetime import datetime

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from actio.core.text import storable
from actio.identity.models import User
from actio.knowledge.models import Document, DocumentContent, Kind

MAX_BYTES = 10_000_000
"""The largest file an installation takes, in bytes: 10 MB, as the proxy counts `10MB`,
which refuses a larger body on the upload's path before the API sees it
(`deploy/caddy/Caddyfile`)."""

NAME_MAX = 255
"""The longest name a document may have, in characters, once it is cleaned."""

PDF_WITHIN = 1_024
"""How far into a file a PDF's header, `%PDF-`, may begin and end: where PDF readers
look for it."""

CHECKED_BY = 64 * 1024
"""How many bytes of a file are checked as UTF-8 at a time, so that a file is never held
twice, as its bytes and as its text."""

_PDF = b"%PDF-"
_ZIP = b"PK\x03\x04"
_DOCX_HOLDS = (b"[Content_Types].xml", b"word/document.xml")
"""The names a Word file's archive holds, which a ZIP writes uncompressed."""

_PATH = re.compile(r"[/\\]")

_BIDI = re.compile(f"[{chr(0x202A)}-{chr(0x202E)}{chr(0x2066)}-{chr(0x2069)}]")
"""The characters that change the direction text is shown in, U+202A to U+202E and
U+2066 to U+2069, embeddings, overrides and isolates: `Velora`, U+202E and `fdp.exe` are
shown as `Veloraexe.pdf`. Unicode's other format characters stay, the joiners among them,
which belong to names in some scripts."""


class AccountGoneError(Exception):
    """The account a document was to be kept for is gone: a guest logged in to its
    account from another tab, or the sweep deleted it, while its file came."""


class TooManyDocumentsError(Exception):
    """The account has as many documents as it may keep, or more."""

    def __init__(self, held: int, at_most: int) -> None:
        super().__init__(f"{held} documents, and {at_most} at most")
        self.held = held
        """How many documents the account has."""
        self.at_most = at_most
        """How many it may keep."""


def kind_of(content: bytes | bytearray) -> Kind | None:
    """What kind of file `content` is, by its bytes alone, or `None` for any other and
    for no bytes at all:

    - `pdf`: `%PDF-` begins and ends within the first `PDF_WITHIN` bytes;
    - `docx`: a ZIP's first bytes, and somewhere in it the names `[Content_Types].xml`
      and `word/document.xml`: a search of the bytes, which hold an archive's names
      uncompressed, never an archive opened, which would build an object for each entry
      of a hostile one;
    - `text`: the whole is UTF-8, a byte-order mark allowed, and holds no U+0000, whose
      one byte, 0, UTF-8 writes for nothing else. Checked `CHECKED_BY` bytes at a time,
      a character cut by the edge of one taken up by the next, never as the whole text:
      the file isn't held twice. Markdown is text, and so is a CSV or a source file.

    Asked in that order, so that a text that starts as a PDF does is a PDF. Whether the
    file is whole, or opens, is for whoever reads it."""
    if not content:
        return None
    if _PDF in content[:PDF_WITHIN]:
        return "pdf"
    if content.startswith(_ZIP) and all(name in content for name in _DOCX_HOLDS):
        return "docx"
    if b"\x00" in content or not _is_utf8(content):
        return None
    return "text"


def _is_utf8(content: bytes | bytearray) -> bool:
    """Whether `content` is UTF-8 whole, read `CHECKED_BY` bytes at a time: what each
    gives is dropped at once."""
    decoder = codecs.getincrementaldecoder("utf-8")()
    seen = memoryview(content)
    try:
        for at in range(0, len(seen), CHECKED_BY):
            decoder.decode(seen[at : at + CHECKED_BY])
        decoder.decode(b"", final=True)  # a character the last bytes began and didn't end
    except UnicodeDecodeError:
        return False
    return True


def cleaned(name: str) -> str | None:
    """`name`, as its sender wrote it, made a name that can be kept and shown on one
    line, or `None` when nothing of it is left, or more than `NAME_MAX` characters:

    - made storable (`actio.core.text.storable`), a U+0000 becoming U+FFFD;
    - only what follows its last `/` or `\\`: a folder's path is no part of a name;
    - every character that changes the direction text is shown in taken out (`_BIDI`);
    - every control character, a line break among them, made a space;
    - runs of white space made one space, a line or a paragraph separator among them,
      and the spaces around it taken away."""
    kept = _BIDI.sub("", _PATH.split(storable(name))[-1])
    spaced = "".join(" " if unicodedata.category(c) == "Cc" else c for c in kept)
    one_line = " ".join(spaced.split())
    return one_line if 0 < len(one_line) <= NAME_MAX else None


async def keep(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    name: str,
    kind: Kind,
    content: bytes | bytearray,
    at_most: int,
    document_id: uuid.UUID,
    now: datetime,
) -> Document:
    """Keep the file `content`, of the kind `kind`, under `name` for the account
    `user_id`, which may keep `at_most` documents. Returns the document's row. Raises
    `TooManyDocumentsError` when the account has `at_most` documents already, or more,
    and `AccountGoneError` when the account isn't there: nothing is kept then.

    The account's row is held until the transaction ends, before its documents are
    counted: two uploads of one account are counted one after the other, and the second
    sees the first. Held `FOR NO KEY UPDATE`, never `FOR UPDATE`: a new conversation of
    the same account checks that its account is there with `FOR KEY SHARE`, which the
    first doesn't make wait, for as long as a large file takes to be written."""
    held_row = await db.scalar(
        select(User.id).where(User.id == user_id).with_for_update(key_share=True)
    )
    if held_row is None:
        raise AccountGoneError
    held = await db.scalar(
        select(func.count()).select_from(Document).where(Document.user_id == user_id)
    )
    if (held or 0) >= at_most:
        raise TooManyDocumentsError(held or 0, at_most)
    document = Document(
        id=document_id,
        user_id=user_id,
        name=name,
        kind=kind,
        byte_count=len(content),
        uploaded_at=now,
    )
    db.add(document)
    await db.flush()  # the document first: its bytes' row points at it
    # A statement of its own, never an object of the session's: the session would hold
    # the file for as long as it lives.
    await db.execute(insert(DocumentContent).values(document_id=document_id, content=content))
    return document


async def listed(db: AsyncSession, user_id: uuid.UUID) -> list[Document]:
    """The account's documents, newest first, without their bytes. Two uploaded at one
    moment are in the order of their ids, the larger first."""
    found = await db.scalars(
        select(Document)
        .where(Document.user_id == user_id)
        .order_by(Document.uploaded_at.desc(), Document.id.desc())
    )
    return list(found.all())


async def one(db: AsyncSession, *, document_id: uuid.UUID, user_id: uuid.UUID) -> Document | None:
    """The document, if it exists and belongs to `user_id`, without its bytes."""
    return await db.scalar(
        select(Document).where(Document.id == document_id, Document.user_id == user_id)
    )


async def delete_one(db: AsyncSession, *, document_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    """Delete the account's document `document_id`, and its bytes with it. Whether the
    account had such a document: another account's is left alone, as one that isn't
    there."""
    deleted = await db.scalar(
        delete(Document)
        .where(Document.id == document_id, Document.user_id == user_id)
        .returning(Document.id)
    )
    return deleted is not None


async def content_of(db: AsyncSession, document_id: uuid.UUID) -> bytes | None:
    """The bytes of the document `document_id`, exactly as they came, or `None` when no
    document has that id. The one place they are read: whoever reads a document's
    content, the worker, asks here, by the id it was given."""
    return await db.scalar(
        select(DocumentContent.content).where(DocumentContent.document_id == document_id)
    )


async def move_all(db: AsyncSession, *, from_user: uuid.UUID, to_user: uuid.UUID) -> None:
    """Hand every document of one account to another: a guest's, to the account the
    guest turned out to have. Nothing is refused for the number the account may keep,
    which refuses only a new upload."""
    await db.execute(update(Document).where(Document.user_id == from_user).values(user_id=to_user))
