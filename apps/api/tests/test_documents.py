"""Documents below the API, against a real Postgres: a file's kind told by its bytes, its
name made one line, and keeping, counting, listing, reading, deleting and handing over
an account's documents, and none of the installation's knowledge base. Every file here
is made by the test, of fictional words."""

import asyncio
import io
import re
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from typing import Any, cast, get_args

import psycopg
import pytest
from sqlalchemy import CheckConstraint, Table, func, insert, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from actio.chat import conversations
from actio.core import jobs
from actio.core.database import create_engine, create_session_factory
from actio.core.ids import new_id
from actio.identity import sessions
from actio.identity.models import User
from actio.identity.sessions import GUEST_LIFETIME
from actio.knowledge import base, documents
from actio.knowledge.documents import CHECKED_BY, MAX_BYTES, NAME_MAX, PDF_WITHIN
from actio.knowledge.models import Document, DocumentContent, FailedFor, Kind, Passage, State

pytestmark = pytest.mark.anyio

NOON = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
PATIENCE_S = 5.0
"""How long a test waits for the database to get somewhere. It takes milliseconds; this
only keeps a broken rule from hanging the test run."""

MANUAL = b"Velora Cycles: the saddle clamp takes 5 Nm.\n"


def docx() -> bytes:
    """A Word file's archive, as a word processor writes one: its entries compressed, and
    their names, which an archive never compresses, among them the two a Word file
    holds."""
    written = io.BytesIO()
    with zipfile.ZipFile(written, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>" * 40)
        archive.writestr("_rels/.rels", "<Relationships/>")
        archive.writestr("word/document.xml", "<w:document>Velora Cycles</w:document>" * 40)
    return written.getvalue()


def other_zip() -> bytes:
    """An archive that holds neither of a Word file's names, as an OpenDocument text
    does."""
    written = io.BytesIO()
    with zipfile.ZipFile(written, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        archive.writestr("content.xml", "<office:document-content/>")
    return written.getvalue()


def a_zip_holding(*names: str) -> bytes:
    """An archive of these entries, each compressed."""
    written = io.BytesIO()
    with zipfile.ZipFile(written, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in names:
            archive.writestr(name, "<Velora/>" * 40)
    return written.getvalue()


TEXT_ACROSS = b"a" * (CHECKED_BY - 1) + "ç".encode()
"""Text whose last character, of two bytes, is cut by the edge of the first bytes checked
at a time: the next ones take it up."""


NOT_TEXT = b"\xff"
"""A byte no UTF-8 has: what a PDF's header is put after, so that a file it is no header
of is no text either."""

KINDS: dict[str, tuple[bytes, Kind | None]] = {
    "a PDF's header at byte 0": (b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n1 0 obj", "pdf"),
    "a PDF's header at byte 1,019, which ends it at the 1,024th": (
        NOT_TEXT * 1_019 + b"%PDF-1.4",
        "pdf",
    ),
    "a PDF's header at byte 1,020, which ends it at the 1,025th": (
        NOT_TEXT * 1_020 + b"%PDF-1.4",
        None,
    ),
    "a PDF's header at byte 1,024": (NOT_TEXT * 1_024 + b"%PDF-1.4", None),
    "a text that begins as a PDF does": (b"%PDF- is how a PDF begins.", "pdf"),
    "a Word file": (docx(), "docx"),
    "an archive that is no Word file": (other_zip(), None),
    "a spreadsheet's archive, which holds the first name alone": (
        a_zip_holding("[Content_Types].xml", "xl/workbook.xml"),
        None,
    ),
    "an archive that holds the second name alone": (
        a_zip_holding("word/document.xml", "word/styles.xml"),
        None,
    ),
    "a Word file's names without an archive's first bytes": (
        b"[Content_Types].xml word/document.xml\x00",
        None,
    ),
    "plain text": (MANUAL, "text"),
    "Markdown": (b"# Velora Cycles\n\n- **Saddle clamp:** 5 Nm\n", "text"),
    "text after a byte-order mark": (b"\xef\xbb\xbf" + MANUAL, "text"),
    "text in other scripts": ("Selle: 5 Nm. Sele kelepçesi: 5 Nm.".encode(), "text"),
    "text in UTF-16": (MANUAL.decode().encode("utf-16"), None),
    "text in Latin-1": ("Sele kelepçesi".encode("latin-1"), None),
    "half of a surrogate pair, as UTF-8 never writes one": (b"a\xed\xa0\x80b", None),
    "text that holds U+0000": (b"Velora\x00Cycles", None),
    "text with a character cut by the edge of the bytes checked at a time": (
        TEXT_ACROSS,
        "text",
    ),
    "text that ends half-way through a character": (TEXT_ACROSS[:-1], None),
    "text with a byte no UTF-8 has past the first bytes checked": (
        b"a" * CHECKED_BY * 2 + b"\xff" + b"a" * 10,
        None,
    ),
    "text that holds U+0000 past the first bytes checked": (
        b"a" * CHECKED_BY * 2 + b"\x00",
        None,
    ),
    "no bytes": (b"", None),
}


@pytest.mark.parametrize("case", KINDS)
def test_a_files_kind_is_told_by_its_bytes(case: str) -> None:
    """A PDF's header within the first 1,024 bytes, where PDF readers look for it, and
    after bytes no text has, so that a header past them makes the file nothing."""
    content, kind = KINDS[case]

    assert PDF_WITHIN == 1_024
    assert documents.kind_of(content) == kind


NAMES: dict[str, tuple[str, str | None]] = {
    "a plain name": ("Velora Cycles manual.pdf", "Velora Cycles manual.pdf"),
    "a path written with slashes": ("/home/deniz/Velora/notes.md", "notes.md"),
    "a path written with backslashes": (
        "C:\\Users\\deniz\\Velora manual.docx",
        "Velora manual.docx",
    ),
    "both": ("a/b\\c/torque.txt", "torque.txt"),
    "a line break": ("Velora\nmanual.pdf", "Velora manual.pdf"),
    "a carriage return and a tab": ("Velora\r\n\tmanual.pdf", "Velora manual.pdf"),
    "a line separator": ("Velora\u2028manual.pdf", "Velora manual.pdf"),
    "a next line, of the C1 controls": ("Velora\x85manual.pdf", "Velora manual.pdf"),
    "a bell": ("Velora\x07manual.pdf", "Velora manual.pdf"),
    "spaces in a row and around it": ("  Velora    manual .pdf  ", "Velora manual .pdf"),
    "U+0000": ("manual\x00.pdf", "manual\ufffd.pdf"),
    "half of a surrogate pair": ("manual\ud83d.pdf", "manual\ufffd.pdf"),
    "255 characters": ("x" * NAME_MAX, "x" * NAME_MAX),
    "255 characters after a long path": ("folder/" * 100 + "y" * NAME_MAX, "y" * NAME_MAX),
    "256 characters": ("x" * (NAME_MAX + 1), None),
    "nothing": ("", None),
    "spaces alone": ("   ", None),
    "control characters alone": ("\n\t\x07", None),
    "a folder alone": ("Velora/", None),
    "a path whose last part is spaces": ("Velora/  ", None),
    # What changes the direction a name is shown in: shown as "Veloraexe.pdf" otherwise.
    # Written by their numbers, so that no such character is in this file.
    "a right-to-left override": (f"Velora{chr(0x202E)}fdp.exe", "Velorafdp.exe"),
    "the first embedding and the last isolate": (
        f"{chr(0x202A)}Velora{chr(0x2069)}.md",
        "Velora.md",
    ),
    "the first isolate and the end of an override": (
        f"{chr(0x2066)}Velora{chr(0x202C)}.md",
        "Velora.md",
    ),
    "direction's characters alone": (f"{chr(0x202E)}{chr(0x2067)}", None),
    # Other format characters stay: a joiner belongs to names in some scripts.
    "a zero-width joiner": (f"Velora{chr(0x200D)}manual.md", f"Velora{chr(0x200D)}manual.md"),
    "a zero-width non-joiner": (f"Velora{chr(0x200C)}manual.md", f"Velora{chr(0x200C)}manual.md"),
}


@pytest.mark.parametrize("case", NAMES)
def test_a_name_is_kept_as_one_line_without_its_path(case: str) -> None:
    written, kept = NAMES[case]

    assert documents.cleaned(written) == kept


# --- Kept, counted, listed, read and deleted ------------------------------------------


async def an_account(db: AsyncSession, email: str = "deniz@example.com") -> uuid.UUID:
    user = User(id=new_id(), is_guest=False, created_at=NOON, email=email, password_hash="a hash")
    db.add(user)
    await db.flush()
    return user.id


async def kept(
    db: AsyncSession,
    user_id: uuid.UUID,
    content: bytes = MANUAL,
    *,
    name: str = "manual.txt",
    at_most: int = 10,
    now: datetime = NOON,
    document_id: uuid.UUID | None = None,
) -> Document:
    return await documents.keep(
        db,
        user_id=user_id,
        name=name,
        kind="text",
        content=content,
        at_most=at_most,
        document_id=document_id or new_id(),
        now=now,
    )


async def rows(db: AsyncSession) -> tuple[int, int]:
    """How many documents, and how many files, the database has."""
    found = (
        await db.scalar(select(func.count()).select_from(Document)) or 0,
        await db.scalar(select(func.count()).select_from(DocumentContent)) or 0,
    )
    await db.commit()  # the next look starts from what the database has then
    return found


async def test_a_document_is_kept_with_its_bytes_apart(db: AsyncSession) -> None:
    deniz = await an_account(db)
    every_byte = bytes(range(256)) * 4

    document = await kept(db, deniz, every_byte, name="Velora torque.txt")
    await db.commit()

    assert (document.user_id, document.name, document.kind) == (deniz, "Velora torque.txt", "text")
    assert (document.byte_count, document.uploaded_at) == (1_024, NOON)
    assert await documents.content_of(db, document.id) == every_byte
    assert await rows(db) == (1, 1)


async def test_the_bytes_of_no_document_are_none(db: AsyncSession) -> None:
    assert await documents.content_of(db, new_id()) is None


async def test_an_account_keeps_at_most_as_many_documents_as_it_is_told(db: AsyncSession) -> None:
    """And nothing of a refused one is kept: neither its row nor its bytes."""
    deniz = await an_account(db)
    await kept(db, deniz, at_most=2)
    await kept(db, deniz, at_most=2)

    with pytest.raises(documents.TooManyDocumentsError) as refused:
        await kept(db, deniz, at_most=2)
    with pytest.raises(documents.TooManyDocumentsError) as fewer:
        await kept(db, deniz, at_most=1)  # as after its plan was changed
    await db.commit()

    assert (refused.value.held, refused.value.at_most) == (2, 2)
    assert (fewer.value.held, fewer.value.at_most) == (2, 1)
    assert await rows(db) == (2, 2)


async def test_another_accounts_documents_dont_count_against_an_account(db: AsyncSession) -> None:
    deniz = await an_account(db)
    ece = await an_account(db, "ece@example.com")
    await kept(db, ece, at_most=2)
    await kept(db, ece, at_most=2)

    await kept(db, deniz, at_most=1)

    assert [len(await documents.listed(db, who)) for who in (deniz, ece)] == [1, 2]


async def test_an_accounts_documents_are_its_own_and_newest_first(db: AsyncSession) -> None:
    """Newest by when each was uploaded: here the older one is written last. Two of one
    moment are in the order of their ids, the larger first."""
    deniz = await an_account(db)
    ece = await an_account(db, "ece@example.com")
    first, second = sorted((new_id(), new_id()))
    later = await kept(db, deniz, name="later.txt", now=NOON + timedelta(minutes=5))
    same_small = await kept(db, deniz, name="small.txt", document_id=first)
    same_large = await kept(db, deniz, name="large.txt", document_id=second)
    await kept(db, ece, name="ece's.txt")
    await db.commit()

    listed = await documents.listed(db, deniz)

    assert [document.id for document in listed] == [later.id, same_large.id, same_small.id]


async def test_a_document_is_found_by_its_account_alone(db: AsyncSession) -> None:
    deniz = await an_account(db)
    ece = await an_account(db, "ece@example.com")
    document = await kept(db, deniz)
    await db.commit()

    assert await documents.one(db, document_id=document.id, user_id=deniz) == document
    assert await documents.one(db, document_id=document.id, user_id=ece) is None
    assert await documents.one(db, document_id=new_id(), user_id=deniz) is None


async def test_deleting_takes_the_bytes_along_and_only_the_accounts_own(db: AsyncSession) -> None:
    deniz = await an_account(db)
    ece = await an_account(db, "ece@example.com")
    mine = await kept(db, deniz)
    theirs = await kept(db, ece)
    await db.commit()

    assert not await documents.delete_one(db, document_id=theirs.id, user_id=deniz)
    assert await documents.delete_one(db, document_id=mine.id, user_id=deniz)
    assert not await documents.delete_one(db, document_id=mine.id, user_id=deniz)
    await db.commit()

    assert await documents.content_of(db, mine.id) is None
    assert await documents.content_of(db, theirs.id) == MANUAL
    assert await rows(db) == (1, 1)


async def test_a_guests_documents_are_handed_to_its_account_whatever_it_may_keep(
    db: AsyncSession,
) -> None:
    """The count refuses a new upload alone."""
    _, guest = await sessions.start_guest_session(db, now=NOON)
    deniz = await an_account(db)
    await kept(db, deniz, at_most=1)
    await kept(db, guest.user_id, at_most=3)
    await kept(db, guest.user_id, at_most=3)

    ece = await an_account(db, "ece@example.com")
    theirs = await kept(db, ece)

    await documents.move_all(db, from_user=guest.user_id, to_user=deniz)
    await db.commit()

    assert len(await documents.listed(db, deniz)) == 3
    assert await documents.listed(db, guest.user_id) == []
    # The guest's alone: a third account's stays its own.
    assert [document.id for document in await documents.listed(db, ece)] == [theirs.id]
    with pytest.raises(documents.TooManyDocumentsError):
        await kept(db, deniz, at_most=1)


async def test_an_account_that_is_gone_keeps_nothing(db: AsyncSession) -> None:
    """As a guest that logged in from another tab, or that the sweep deleted, while its
    file came: no row to hold, and nothing written."""
    with pytest.raises(documents.AccountGoneError):
        await kept(db, new_id())
    await db.rollback()

    assert await rows(db) == (0, 0)


async def test_a_guest_that_ran_out_takes_its_documents_and_their_bytes_along(
    db: AsyncSession,
) -> None:
    """The sweep of expired guests, on the migrated database: the database deletes what
    points at the guest, and what points at that."""
    _, gone = await sessions.start_guest_session(db, now=NOON)
    _, stays = await sessions.start_guest_session(db, now=NOON + timedelta(hours=1))
    await kept(db, gone.user_id)
    await kept(db, gone.user_id)
    left = await kept(db, stays.user_id)
    await db.commit()

    assert await sessions.delete_expired(db, now=NOON + GUEST_LIFETIME) == (1, 0)
    await db.commit()

    assert await rows(db) == (1, 1)
    assert [document.id for document in await documents.listed(db, stays.user_id)] == [left.id]


async def test_a_deleted_account_takes_its_documents_and_their_bytes_along(
    db: AsyncSession,
) -> None:
    deniz = await an_account(db)
    await kept(db, deniz)
    await db.commit()

    await db.execute(text("DELETE FROM users WHERE id = :id"), {"id": deniz})
    await db.commit()

    assert await rows(db) == (0, 0)


async def test_the_database_takes_the_three_kinds_and_no_other(db: AsyncSession) -> None:
    """Its check, as Postgres keeps it, names exactly the kinds the code tells: a list
    wider by any word fails here, and a word the test below doesn't try."""
    definition = await db.scalar(
        text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE conname = 'ck_documents_kind_is_known'"
        )
    )

    assert definition is not None
    assert re.findall(r"'(\w+)'", definition) == list(get_args(Kind))


@pytest.mark.parametrize(
    ("column", "value", "constraint"),
    [("kind", "exe", "ck_documents_kind_is_known"), ("byte_count", 0, "ck_documents_has_bytes")],
)
async def test_the_database_holds_a_documents_kind_and_its_length(
    db: AsyncSession, column: str, value: object, constraint: str
) -> None:
    deniz = await an_account(db)
    await db.commit()
    row = {"kind": "text", "byte_count": 1} | {column: value}

    with pytest.raises(IntegrityError, match=constraint):
        await db.execute(
            text(
                "INSERT INTO documents (id, user_id, name, kind, byte_count, uploaded_at, state)"
                " VALUES (:id, :user_id, 'manual.txt', :kind, :byte_count, :now, 'waiting')"
            ),
            {"id": new_id(), "user_id": deniz, "now": NOON, **row},
        )


@pytest.mark.parametrize(
    ("literal", "constraint"),
    [(State, "ck_documents_state_is_known"), (FailedFor, "ck_documents_failed_for_is_known")],
    ids=["states", "reasons"],
)
async def test_the_database_takes_the_states_and_the_reasons_the_code_names_and_no_other(
    db: AsyncSession, literal: object, constraint: str
) -> None:
    """The migration's check, as the database has it, and the model's own, which nothing
    builds a table from and Alembic doesn't compare: both name the code's words."""
    definition = await db.scalar(
        text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :name"),
        {"name": constraint},
    )
    declared = [
        str(check.sqltext)
        for check in cast("Table", Document.__table__).constraints
        if isinstance(check, CheckConstraint) and constraint.endswith(str(check.name))
    ]

    assert definition is not None
    assert re.findall(r"'(\w+)'", definition) == list(get_args(literal))
    assert [re.findall(r"'(\w+)'", check) for check in declared] == [list(get_args(literal))]


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ({"state": "reading"}, "ck_documents_state_is_known"),
        ({"state": "failed", "failed_for": "boredom"}, "ck_documents_failed_for_is_known"),
        ({"state": "failed"}, "ck_documents_failed_for_a_reason"),
        ({"state": "ready", "failed_for": "locked"}, "ck_documents_failed_for_a_reason"),
        ({"state": "waiting", "failed_for": "error"}, "ck_documents_failed_for_a_reason"),
        ({"state": "embedding", "failed_for": "error"}, "ck_documents_failed_for_a_reason"),
        ({"tries": -1}, "ck_documents_tries_from_0"),
    ],
    ids=[
        "a state nobody has",
        "a reason nobody has",
        "failed for no reason",
        "ready for a reason",
        "waiting for a reason",
        "embedding for a reason",
        "tries below 0",
    ],
)
async def test_the_database_holds_a_documents_state_its_reason_and_its_tries(
    db: AsyncSession, values: dict[str, object], constraint: str
) -> None:
    document = await kept(db, await an_account(db))
    await db.commit()

    with pytest.raises(IntegrityError, match=constraint):
        await db.execute(update(Document).where(Document.id == document.id).values(**values))


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ({"position": -1}, "ck_passages_position_from_0"),
        ({"page": 0}, "ck_passages_page_from_1"),
        ({"text": ""}, "ck_passages_has_text"),
    ],
    ids=["a position below 0", "a page 0", "no text"],
)
async def test_the_database_holds_a_passages_position_its_page_and_its_text(
    db: AsyncSession, values: dict[str, object], constraint: str
) -> None:
    document = await kept(db, await an_account(db))
    await db.commit()
    passage = {"document_id": document.id, "position": 0, "page": 1, "text": "Velora"}

    with pytest.raises(IntegrityError, match=constraint):
        await db.execute(insert(Passage).values(passage | values))


# --- Read later --------------------------------------------------------------------------


async def queued(migrated: str) -> list[tuple[str, Any]]:
    """The jobs in the queue as another connection sees them, oldest first: each one's
    name and arguments."""
    async with await psycopg.AsyncConnection.connect(migrated) as connection:
        cursor = await connection.execute(
            "SELECT task_name, args FROM procrastinate_jobs ORDER BY id"
        )
        return [(name, args) for name, args in await cursor.fetchall()]


async def test_a_document_kept_waits_to_be_read_and_the_job_that_reads_it_is_deferred(
    db: AsyncSession, migrated: str
) -> None:
    """In the same transaction: by the name the worker lists, with the document's id, and
    nothing else, since the queue writes a job's arguments in its log."""
    document = await kept(db, await an_account(db), name="Velora private notes.md")
    assert await queued(migrated) == []  # not before it is committed
    await db.commit()

    assert (document.state, document.failed_for, document.tries) == ("waiting", None, 0)
    assert await queued(migrated) == [("read-document", {"document_id": str(document.id)})]
    assert documents.READ == "read-document"


async def test_a_document_whose_job_the_queue_refuses_is_not_kept(
    db: AsyncSession, migrated: str
) -> None:
    """Never in a savepoint: a document nothing would read is no document. The queue
    refuses here by a trigger of the test's own, as when the database is lost in that
    moment."""
    deniz = await an_account(db)
    await db.commit()
    async with await psycopg.AsyncConnection.connect(migrated) as connection:
        await connection.execute(
            "CREATE FUNCTION refuse_every_job() RETURNS trigger LANGUAGE plpgsql"
            " AS $$ BEGIN RAISE EXCEPTION 'no jobs today'; END $$"
        )
        await connection.execute(
            "CREATE TRIGGER refuse_every_job BEFORE INSERT ON procrastinate_jobs"
            " FOR EACH ROW EXECUTE FUNCTION refuse_every_job()"
        )

    with pytest.raises(jobs.DeferError, match="no jobs today"):
        await kept(db, deniz)
    await db.rollback()

    assert await rows(db) == (0, 0)


async def passages_written(db: AsyncSession, document_id: uuid.UUID, *texts: str) -> None:
    """These passages of the document, as its reading writes them."""
    await db.execute(
        insert(Passage),
        [
            {"document_id": document_id, "position": position, "text": said}
            for position, said in enumerate(texts)
        ],
    )
    await db.commit()


async def passages_of(db: AsyncSession, document_id: uuid.UUID) -> list[str]:
    found = await db.scalars(
        select(Passage.text).where(Passage.document_id == document_id).order_by(Passage.position)
    )
    texts = list(found.all())
    await db.commit()
    return texts


async def test_deleting_a_document_deletes_its_passages_and_no_others(db: AsyncSession) -> None:
    deniz = await an_account(db)
    mine, other = await kept(db, deniz), await kept(db, deniz)
    await db.commit()
    await passages_written(db, mine.id, "Velora", "Cycles")
    await passages_written(db, other.id, "Saddle")

    assert await documents.delete_one(db, document_id=mine.id, user_id=deniz)
    await db.commit()

    assert await passages_of(db, mine.id) == []
    assert await passages_of(db, other.id) == ["Saddle"]


async def test_a_guests_documents_keep_their_passages_at_its_login(db: AsyncSession) -> None:
    _, guest = await sessions.start_guest_session(db, now=NOON)
    deniz = await an_account(db)
    document = await kept(db, guest.user_id)
    await db.commit()
    await passages_written(db, document.id, "Velora", "Cycles")

    await documents.move_all(db, from_user=guest.user_id, to_user=deniz)
    await db.commit()

    assert await passages_of(db, document.id) == ["Velora", "Cycles"]


async def test_the_largest_file_is_kept_whole(db: AsyncSession) -> None:
    deniz = await an_account(db)
    largest = b"Velora " * (MAX_BYTES // 7) + b"x" * (MAX_BYTES % 7)

    document = await kept(db, deniz, largest)
    await db.commit()

    assert document.byte_count == MAX_BYTES
    assert await documents.content_of(db, document.id) == largest


# --- The installation's knowledge base, which no account reaches --------------------------


async def of_the_knowledge_base(db: AsyncSession) -> uuid.UUID:
    """A document of no account, as the knowledge base keeps it (ADR 0080), with two
    passages. Committed. Its id."""
    loaded = await base.put(db, [base.File("returns.md", "text", MANUAL)], new_id=new_id, now=NOON)
    await db.commit()
    [document] = loaded.kept
    await passages_written(db, document.id, "Velora", "Cycles")
    return document.id


async def test_no_account_finds_reads_deletes_lists_or_counts_a_document_of_no_account(
    db: AsyncSession,
) -> None:
    """A guest's and a lasting account's lookups each compare the account's id, which
    the knowledge base's null never equals: the document is found, read and deleted by
    none, listed for none, and counted against none, an account of one document's
    keeping its own; and it is there still, with its bytes and passages."""
    _, guest = await sessions.start_guest_session(db, now=NOON)
    deniz = await an_account(db)
    installations = await of_the_knowledge_base(db)

    for who in (guest.user_id, deniz):
        assert await documents.one(db, document_id=installations, user_id=who) is None
        assert (
            await documents.passage(db, document_id=installations, position=0, user_id=who) is None
        )
        assert not await documents.delete_one(db, document_id=installations, user_id=who)
        assert await documents.listed(db, who) == []
        await kept(db, who, at_most=1)
    await db.commit()

    assert await documents.content_of(db, installations) == MANUAL
    assert await passages_of(db, installations) == ["Velora", "Cycles"]


async def test_a_guests_login_hands_over_no_document_of_no_account(db: AsyncSession) -> None:
    _, guest = await sessions.start_guest_session(db, now=NOON)
    deniz = await an_account(db)
    guests = await kept(db, guest.user_id)
    await db.commit()
    installations = await of_the_knowledge_base(db)

    await documents.move_all(db, from_user=guest.user_id, to_user=deniz)
    await db.commit()

    assert [document.id for document in await documents.listed(db, deniz)] == [guests.id]
    still = await db.scalar(select(Document.user_id).where(Document.id == installations))
    assert still is None
    assert await db.scalar(select(func.count()).select_from(Document)) == 2


# --- The account's row, held while it is counted --------------------------------------


async def test_an_upload_under_way_holds_another_of_the_account_and_no_new_conversation(
    db: AsyncSession, migrated: str
) -> None:
    """Its transaction holds the account's row `FOR NO KEY UPDATE`: a second upload of
    the same account waits to count, and a new conversation of the same account, whose
    check of its account takes `FOR KEY SHARE`, doesn't wait. Each other transaction is
    told to give up on a lock after a second, so that a wait shows as an error."""
    deniz = await an_account(db)
    await db.commit()
    engine = create_engine(migrated)
    sessions_of = create_session_factory(engine)
    try:
        async with sessions_of() as first, sessions_of() as second, sessions_of() as third:
            await kept(first, deniz)  # not committed: the row stays held
            await second.execute(text("SET LOCAL lock_timeout = '1s'"))
            await third.execute(text("SET LOCAL lock_timeout = '1s'"))

            async with asyncio.timeout(PATIENCE_S):
                await conversations.create(third, new_id(), user_id=deniz, now=NOON)
                await third.commit()
                with pytest.raises(DBAPIError, match="lock timeout"):
                    await kept(second, deniz)
            await first.rollback()
    finally:
        await engine.dispose()
