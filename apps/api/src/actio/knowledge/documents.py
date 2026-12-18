"""Documents: what kind a file is, its name, and keeping, listing, reading and deleting
one, each an account's own, one passage of one, and the job that reads what one holds.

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

A document kept is `waiting`, and `keep` defers the job that reads it, `READ`, in the
same transaction. The worker runs `read`, which has the file read in a process of its
own (`actio.knowledge.reading`) and writes its passages, `embedding`, with the job that
embeds them deferred (`actio.knowledge.embedding`), or why it wasn't read, `failed`:
once, whatever runs it again or beside it.

Every lookup takes the id of the account that is asking, and finds only what belongs to
it: someone else's document and one that doesn't exist look the same, and so does one
of no account, the installation's knowledge base's (`actio.knowledge.base`), whose null
account no account's id equals. Like the rest of
the domain modules, these functions never commit, and take the time as `now`: all but
`read`, the job's, which works in transactions of its own, and dates nothing.
"""

import codecs
import logging
import re
import unicodedata
import uuid
from collections.abc import Awaitable, Sequence
from datetime import datetime
from typing import Protocol

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from actio.core import jobs
from actio.core.text import storable
from actio.identity.models import User
from actio.knowledge import embedding, reading
from actio.knowledge.models import Document, DocumentContent, FailedFor, Kind, Passage

logger = logging.getLogger(__name__)

READ = "read-document"
"""The job that reads a document and cuts its text into passages: deferred once for a
document, where it is kept, with the document's id."""

TRIES_AT_MOST = 3
"""How many readings of one document may begin: one that a stop or a worker that died
cut off counts too. The run that finds them used up makes the document `failed`, for
`error`, without reading it. At most `jobs.RUNS_AGAIN`: the queue runs a job once and
that many times again, so its last run finds the tries used up, and a document never
waits for ever."""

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
    `user_id`, which may keep `at_most` documents, `waiting` to be read, and defer the job
    that reads it, `READ`, with its id. Returns the document's row. Raises
    `TooManyDocumentsError` when the account has `at_most` documents already, or more,
    and `AccountGoneError` when the account isn't there: nothing is kept then.

    The job is deferred in the transaction itself, never in a savepoint: a job the queue
    refuses raises `jobs.DeferError`, as any failed statement does, and the document
    isn't kept, since nothing would read it.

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
    return await write(
        db, user_id=user_id, name=name, kind=kind, content=content, document_id=document_id, now=now
    )


async def write(
    db: AsyncSession,
    *,
    user_id: uuid.UUID | None,
    name: str,
    kind: Kind,
    content: bytes | bytearray,
    document_id: uuid.UUID,
    now: datetime,
) -> Document:
    """Write the document's two rows, its own, `waiting`, of the account `user_id` or of
    none, the installation's, and its bytes', and defer the job that reads it, `READ`,
    with its id, in the caller's transaction, never in a savepoint. Returns the
    document's row. What `keep` does once it has counted the account's documents, and
    `actio.knowledge.base.put` for the knowledge base's: it checks nothing itself."""
    document = Document(
        id=document_id,
        user_id=user_id,
        name=name,
        kind=kind,
        byte_count=len(content),
        uploaded_at=now,
        state="waiting",
        failed_for=None,
        tries=0,
    )
    db.add(document)
    await db.flush()  # the document first: its bytes' row points at it
    # A statement of its own, never an object of the session's: the session would hold
    # the file for as long as it lives.
    await db.execute(insert(DocumentContent).values(document_id=document_id, content=content))
    await jobs.defer(db, READ, document_id=str(document_id))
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


async def passage(
    db: AsyncSession, *, document_id: uuid.UUID, position: int, user_id: uuid.UUID
) -> Passage | None:
    """The passage at `position` of the document `document_id`, if the document exists,
    belongs to `user_id` and has a passage there, whatever state it is in: one statement,
    the passage joined with its document, by the account's id in the statement itself.
    Never its vector or its words, which a read that doesn't name them doesn't load.
    `None` says no more than that there is none: whether the document is another
    account's, gone, or has no passage there is never asked."""
    return await db.scalar(
        select(Passage)
        .join(Document, Document.id == Passage.document_id)
        .where(
            Passage.document_id == document_id,
            Passage.position == position,
            Document.user_id == user_id,
        )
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


class Reader(Protocol):
    """What reads a document's file: `reading.read`, or a test's stand-in. Raises
    `reading.NotReadError` when it isn't read."""

    def __call__(
        self, content: bytes, *, kind: Kind, name: str
    ) -> Awaitable[list[reading.Passage]]: ...


async def read(
    open_session: async_sessionmaker[AsyncSession],
    document_id: uuid.UUID,
    *,
    reader: Reader = reading.read,
) -> None:
    """Read the document `document_id`, and write its passages, `embedding`, with the job
    that embeds them, or why it wasn't read, `failed`. The job `READ` runs this, in
    transactions of its own from `open_session`, in three steps:

    1. the document's row, held: one that is gone, or no longer `waiting`, ends this,
       nothing done; one whose readings began `TRIES_AT_MOST` times already is made
       `failed`, for `error`, without being read. Else the try is counted, and its bytes
       read (`content_of`);
    2. holding no database connection, `reader` reads the file;
    3. the row, held again: gone meanwhile, deleted or with its guest swept, or no longer
       `waiting`, as when another run ended beside this one, nothing is written. Else
       its passages are, the document is `embedding`, its tries back to 0, and the job
       that embeds them, `embedding.EMBED`, is deferred, in this transaction, never in a
       savepoint; or it is `failed` with the reason, `no_text` for a reading that gave
       no passage.

    So it is safe to repeat, and to run beside itself: a document is settled once, and
    has one set of passages. A cancellation, as when the worker is told to stop, goes
    out as it came, the document `waiting` with its try counted, and the queue runs the
    job again. An error nobody expected, in the second step or the third, makes the
    document `failed`, for `error`, in a transaction of its own, and is raised on as it
    was, so that the job fails with its trace in the log; if even that can't be written,
    the first error goes on all the same.

    The log has one line for each ending, `info` for a document read and `warning` for
    one that isn't, with its id, its kind, and how many passages or why: never its name,
    nor a word of its text."""
    taken = await _taken(open_session, document_id)
    if taken is None:
        return
    content, kind, name = taken
    try:
        failed_for: FailedFor | None = None
        try:
            passages = await reader(content, kind=kind, name=name)
        except reading.NotReadError as error:
            passages, failed_for = [], error.reason
        if not passages and failed_for is None:  # nothing to embed, nor to answer from
            failed_for = "no_text"
        written = await _settled(open_session, document_id, passages, failed_for)
    except Exception as error:
        await _failed_by(open_session, document_id, kind, error)
        raise
    if not written:
        return
    if failed_for is None:
        logger.info("document %s (%s): read, %d passages", document_id, kind, len(passages))
    else:
        logger.warning("document %s (%s): not read (%s)", document_id, kind, failed_for)


async def _held(db: AsyncSession, document_id: uuid.UUID) -> Document | None:
    """The document's row, held until the transaction ends, or `None` when it is gone.
    Held `FOR NO KEY UPDATE`, as a change of its columns but its id holds it: two runs
    of its job wait for each other, and nothing that points at it does."""
    return await db.scalar(
        select(Document).where(Document.id == document_id).with_for_update(key_share=True)
    )


async def _taken(
    open_session: async_sessionmaker[AsyncSession], document_id: uuid.UUID
) -> tuple[bytes, Kind, str] | None:
    """The first step of `read`: the document's bytes, kind and name, its try counted
    and committed, or `None` when it isn't to be read now."""
    async with open_session() as db:
        document = await _held(db, document_id)
        if document is None or document.state != "waiting":
            return None
        if document.tries >= TRIES_AT_MOST:
            document.state, document.failed_for = "failed", "error"
            await db.commit()
            logger.warning(
                "document %s (%s): not read (error), its reading was cut off %d times",
                document_id,
                document.kind,
                document.tries,
            )
            return None
        content = await content_of(db, document_id)
        if content is None:  # its bytes go with it, and it is held
            return None
        document.tries += 1
        kind, name = document.kind, document.name
        await db.commit()
    return content, kind, name


async def _settled(
    open_session: async_sessionmaker[AsyncSession],
    document_id: uuid.UUID,
    passages: Sequence[reading.Passage],
    failed_for: FailedFor | None,
) -> bool:
    """The last step of `read`: `passages` written, the document `embedding`, its tries
    back to 0, and the job that embeds them deferred; or, with `failed_for`, `failed`.
    Whether it was written: not when the document is gone, or no longer `waiting`."""
    async with open_session() as db:
        document = await _held(db, document_id)
        if document is None or document.state != "waiting":
            return False
        if failed_for is None:
            # From now on `tries` counts the embedding's tries, a batch at a time.
            document.state, document.tries = "embedding", 0
            await db.execute(
                insert(Passage),
                [
                    {
                        "document_id": document_id,
                        "position": passage.position,
                        "page": passage.page,
                        "heading": passage.heading,
                        "text": passage.text,
                    }
                    for passage in passages
                ],
            )
            # Never in a savepoint: a document whose passages nothing would embed is
            # never `embedding`.
            await jobs.defer(db, embedding.EMBED, document_id=str(document_id))
        else:
            document.state, document.failed_for = "failed", failed_for
        await db.commit()
    return True


async def _failed_by(
    open_session: async_sessionmaker[AsyncSession],
    document_id: uuid.UUID,
    kind: Kind,
    error: Exception,
) -> None:
    """Make the document `failed`, for `error`, after `error`, which nobody expected, and
    say so: by its kind alone. When even that can't be written, the log says it, with
    its trace, and nothing else is done."""
    try:
        written = await _settled(open_session, document_id, [], "error")
    except Exception:
        logger.exception(
            "document %s (%s): not read, and its failure couldn't be written either",
            document_id,
            kind,
        )
        return
    if written:
        logger.warning(
            "document %s (%s): not read (error), %s", document_id, kind, type(error).__name__
        )
