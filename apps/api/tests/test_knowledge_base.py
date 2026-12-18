"""The installation's knowledge base (`actio.knowledge.base`, ADR 0080), against a real
Postgres: documents of no account, kept by `put`, which replaces whatever the knowledge
base held, read and embedded by the jobs that read and embed any document, and listed and
searched by `held` and `searched`. That no account reaches one is held where each lookup
is tested: `test_documents.py`, `test_documents_api.py`, `test_turns_documents_api.py`
and `test_documents_end.py`; the command that loads it is `test_cli.py`'s, and a
channel's turn that searches it `test_channels_api.py`'s.

Every file here is made by the test, of fictional words about Velora Cycles."""

import asyncio
import importlib.resources
import re
import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest
from apps.api.tests.test_conversations import sent
from apps.api.tests.test_documents import NOON, an_account, kept
from apps.api.tests.test_documents_api import the_documents_jobs, until_waiting_for_a_lock
from apps.api.tests.test_reading_job import queued
from apps.api.tests.test_search import a_document
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from actio.catalog import Catalog
from actio.core.database import create_engine, create_session_factory
from actio.core.ids import new_id
from actio.core.resources import open_resources
from actio.core.settings import Settings
from actio.knowledge import base, documents
from actio.knowledge.models import Document, DocumentContent, Passage

pytestmark = pytest.mark.anyio

PATIENCE_S = 5.0
"""How long a test waits for the database to get somewhere. It takes milliseconds; this
only keeps a broken rule from hanging the test run."""

RETURNS = b"# Returns\n\nA Velora bicycle may be returned within 30 days of its delivery.\n"
SHIPPING = (
    b"# Shipping\n\nVelora ships within two working days.\n\n"
    b"# Customs\n\nAn order outside the union may owe customs at its delivery.\n"
)
WARRANTY = b"# Warranty\n\nA Velora frame is under warranty for five years.\n"


def a_file(name: str, content: bytes) -> base.File:
    """A file as the command hands it over: its name, its kind, told by its bytes, and
    its bytes."""
    kind = documents.kind_of(content)
    assert kind is not None
    return base.File(name, kind, content)


async def put(db: AsyncSession, *files: base.File, now: datetime = NOON) -> base.Loaded:
    """`base.put` of `files`, committed."""
    loaded = await base.put(db, files, new_id=new_id, now=now)
    await db.commit()
    return loaded


async def count(db: AsyncSession, model: type) -> int:
    counted = await db.scalar(select(func.count()).select_from(model)) or 0
    await db.commit()  # the next look starts from what the database has then
    return counted


async def rows_of_no_account(db: AsyncSession) -> tuple[int, int, int]:
    """How many documents of no account the database has, and how many files and
    passages they have."""
    of_none = Document.user_id.is_(None)
    counted = (
        await db.scalar(select(func.count()).select_from(Document).where(of_none)) or 0,
        await db.scalar(
            select(func.count()).select_from(DocumentContent).join(Document).where(of_none)
        )
        or 0,
        await db.scalar(select(func.count()).select_from(Passage).join(Document).where(of_none))
        or 0,
    )
    await db.commit()
    return counted


async def passages_written(db: AsyncSession, document_id: uuid.UUID, count: int) -> None:
    """`count` passages of the document, as its reading writes them, and the document
    `ready`, as though they were embedded."""
    db.add_all(
        Passage(document_id=document_id, position=position, text=f"Velora passage {position}.")
        for position in range(count)
    )
    await db.execute(update(Document).where(Document.id == document_id).values(state="ready"))
    await db.commit()


# --- Kept ---------------------------------------------------------------------------------


async def test_a_file_is_kept_as_a_document_of_no_account_waiting_and_its_reading_deferred(
    db: AsyncSession, migrated: str
) -> None:
    """Each file, in the order given, by its name and kind, its bytes byte for byte, at
    the time given, and the job that reads it deferred with its id alone; the knowledge
    base held none before."""
    later = NOON + timedelta(days=3)

    loaded = await put(
        db, a_file("returns.md", RETURNS), a_file("shipping.md", SHIPPING), now=later
    )

    assert loaded.before == 0
    assert [(each.name, each.kind) for each in loaded.kept] == [
        ("returns.md", "text"),
        ("shipping.md", "text"),
    ]
    for each in loaded.kept:
        assert (each.user_id, each.state, each.failed_for, each.tries) == (None, "waiting", None, 0)
        assert each.uploaded_at == later
    assert [await documents.content_of(db, each.id) for each in loaded.kept] == [
        RETURNS,
        SHIPPING,
    ]
    assert await queued(migrated) == [
        (documents.READ, {"document_id": str(each.id)}) for each in loaded.kept
    ]


async def test_worked_through_each_document_is_read_and_embedded_and_ready(
    db: AsyncSession, settings: Settings, catalog: Catalog, work_through: Any
) -> None:
    """By the jobs that read and embed any document, as the worker lists them, with the
    real reader and the tests' model that embeds: as an upload is."""
    loaded = await put(db, a_file("returns.md", RETURNS), a_file("shipping.md", SHIPPING))

    async with open_resources(settings) as resources:
        await work_through(*the_documents_jobs(resources, catalog))

    states = await db.execute(
        select(Document.name, Document.state).where(Document.user_id.is_(None))
    )
    assert sorted(tuple(row) for row in states) == [
        ("returns.md", "ready"),
        ("shipping.md", "ready"),
    ]
    embedded = await db.execute(
        select(Passage.document_id, Passage.heading, Passage.embedding.is_not(None)).order_by(
            Passage.document_id, Passage.position
        )
    )
    returns, shipping = (each.id for each in loaded.kept)
    assert sorted(tuple(row) for row in embedded) == sorted(
        [
            (returns, "Returns", True),
            (shipping, "Shipping", True),
            (shipping, "Customs", True),
        ]
    )


# --- Replaced -----------------------------------------------------------------------------


async def test_a_second_put_replaces_the_first_and_leaves_every_accounts_documents(
    db: AsyncSession,
) -> None:
    """The earlier documents gone with their bytes and passages; an account's document,
    with its own, untouched; and how many there were, said."""
    deniz = await an_account(db)
    own = await kept(db, deniz, name="Deniz's notes.md")
    await db.commit()
    await passages_written(db, own.id, 2)
    first = await put(db, a_file("returns.md", RETURNS), a_file("shipping.md", SHIPPING))
    for each in first.kept:
        await passages_written(db, each.id, 3)
    assert await rows_of_no_account(db) == (2, 2, 6)

    second = await put(db, a_file("warranty.md", WARRANTY))

    assert second.before == 2
    assert [each.name for each in second.kept] == ["warranty.md"]
    assert await rows_of_no_account(db) == (1, 1, 0)
    for each in first.kept:
        assert await db.get(Document, each.id) is None
        assert await documents.content_of(db, each.id) is None
    assert await documents.one(db, document_id=own.id, user_id=deniz) is not None
    assert await documents.content_of(db, own.id) is not None
    assert await count(db, Passage) == 2


async def test_a_put_of_no_files_empties_the_knowledge_base(db: AsyncSession) -> None:
    await put(db, a_file("returns.md", RETURNS), a_file("shipping.md", SHIPPING))

    emptied = await put(db)
    again = await put(db)

    assert (emptied.before, emptied.kept) == (2, ())
    assert (again.before, again.kept) == (0, ())
    assert await rows_of_no_account(db) == (0, 0, 0)


async def test_two_puts_at_once_go_one_after_the_other(db: AsyncSession, migrated: str) -> None:
    """The second waits at the lock until the first commits, then replaces what the first
    kept: the knowledge base is never both loads beside each other."""
    engine = create_engine(migrated)
    try:
        sessions = create_session_factory(engine)
        async with sessions() as first, sessions() as second:
            await base.put(first, [a_file("returns.md", RETURNS)], new_id=new_id, now=NOON)
            waiting = asyncio.create_task(
                base.put(second, [a_file("warranty.md", WARRANTY)], new_id=new_id, now=NOON)
            )
            await until_waiting_for_a_lock(db, 1)
            assert not waiting.done()
            await first.commit()
            async with asyncio.timeout(PATIENCE_S):
                loaded = await waiting
            await second.commit()
    finally:
        await engine.dispose()

    assert loaded.before == 1
    assert [each.name for each in await base.held(db)] == ["warranty.md"]


def test_the_lock_of_a_put_is_none_other_takes() -> None:
    """Not the migrations' key, read from their file, which runs the migrations when it
    is imported, and positive: an account's admissions take the negative ones
    (`actio.chat.turns`)."""
    env = importlib.resources.files("actio.migrations").joinpath("env.py").read_text()
    [migrations] = re.findall(r"^MIGRATION_LOCK = ([\d_]+)$", env, re.M)

    assert int(migrations) != base.PUT_ONE_AT_A_TIME
    assert 0 < base.PUT_ONE_AT_A_TIME < 2**63


# --- Listed and searched ------------------------------------------------------------------


async def test_held_says_each_document_with_its_passages_by_name_then_id(
    db: AsyncSession,
) -> None:
    """Two of one name in the order of their ids, a document that has no passage with 0,
    a failed one with its reason, and no account's document among them."""
    deniz = await an_account(db)
    await a_document(db, deniz, ("Saddle", "The saddle clamp takes five newton metres."))
    small, large = sorted((new_id(), new_id()))
    await a_document(
        db, None, (None, "Ships in two days."), (None, "Customs"), name="b.md", document_id=large
    )
    await a_document(db, None, (None, "Returns within 30 days."), name="b.md", document_id=small)
    waiting = await a_document(db, None, name="c.md", state="waiting")
    failed = await a_document(db, None, name="a.md", state="failed")

    held = await base.held(db)

    assert held == [
        base.Held(failed, "a.md", "text", "failed", "error", 0),
        base.Held(small, "b.md", "text", "ready", None, 1),
        base.Held(large, "b.md", "text", "ready", None, 2),
        base.Held(waiting, "c.md", "text", "waiting", None, 0),
    ]


async def test_searched_are_the_ready_ones_by_name_then_id(db: AsyncSession) -> None:
    deniz = await an_account(db)
    await a_document(db, deniz, (None, "Deniz's own."), name="a.md")
    small, large, largest = sorted((new_id(), new_id(), new_id()))
    await a_document(db, None, (None, "Ships."), name="b.md", document_id=large)
    await a_document(db, None, (None, "Returns."), name="b.md", document_id=small)
    # First by its name, and last by its id.
    await a_document(db, None, (None, "Assembly."), name="a-first.md", document_id=largest)
    await a_document(db, None, (None, "Frames."), name="a.md", state="embedding")
    await a_document(db, None, name="c.md", state="waiting")
    await a_document(db, None, name="d.md", state="failed")
    later = await a_document(db, None, (None, "Warranty."), name="e.md")

    assert await base.searched(db) == [largest, small, large, later]


async def test_an_empty_knowledge_base_is_none_held_and_none_searched(db: AsyncSession) -> None:
    deniz = await an_account(db)
    await a_document(db, deniz, (None, "Deniz's own."))

    assert await base.held(db) == []
    assert await base.searched(db) == []


async def test_each_read_is_one_statement(db: AsyncSession) -> None:
    """Whatever the number of documents: `held` and `searched` one statement each, and
    `held` names neither the bytes nor a passage's vector or words."""
    for name in ("a.md", "b.md", "c.md"):
        await a_document(db, None, (None, "Velora."), (None, "Cycles."), name=name)

    with sent(db) as listing:
        await base.held(db)
    with sent(db) as searching:
        await base.searched(db)

    assert len(listing) == 1
    assert len(searching) == 1
    assert "document_contents" not in listing[0][0]
    assert "embedding" not in listing[0][0]
    assert "words" not in listing[0][0]
