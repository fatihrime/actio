"""The job that reads a document (`documents.READ`, run by `documents.read`), against a
real Postgres: what each run does, its tries, a document that goes or is settled while
it is read, two runs at once, a stop, an error nobody expected, and what the log says.
A document read is `embedding`, and the job that embeds its passages is deferred: that
job's own tests are in `test_embedding_job.py`.

The file is read by a stand-in for the child, which the job is given, and which a test
can hold half-way: none of these starts a process, but the tests that run the job as the
worker lists it, through the queue (`work_through`), with the real reader. Every wait
has a time limit, so that a broken job fails its test instead of hanging the run.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, LiteralString

import psycopg
import pytest
from apps.api.tests.test_documents import an_account
from sqlalchemy import delete, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import QueuePool

from actio import worker
from actio.catalog import Catalog
from actio.core import jobs
from actio.core.ids import new_id
from actio.core.resources import Resources, open_resources
from actio.core.settings import Settings
from actio.knowledge import documents, embedding, reading
from actio.knowledge.models import Document, FailedFor, Kind, Passage

pytestmark = pytest.mark.anyio

NOON = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
PATIENCE_S = 10.0
"""How long a test waits for the job to get somewhere. It takes milliseconds, or a second
with the real reader; this only keeps a broken job from hanging the run."""

NO_MODELS = Catalog({}, default="standard", thinking={})
"""The models of a worker whose jobs, in these tests, ask none."""

NAME = "Velora private notes.md"
CONTENT = b"# Saddle\n\nThe saddle clamp takes five newton metres.\n"
READ = [
    reading.Passage(0, None, "Saddle", "The saddle clamp takes five newton metres."),
    reading.Passage(1, 2, None, "Oil the chain every month."),
]
"""What a stand-in reads of a document: the words of the first are the file's."""


class StandIn:
    """A reader in the child's place: it notes what it was given, waits while it is held,
    then answers `answer`, passages, or an error it raises."""

    def __init__(self, answer: list[reading.Passage] | BaseException, *, held: bool = False):
        self.answer = answer
        self.asked: list[tuple[bytes, Kind, str]] = []
        self.reading = asyncio.Event()
        """Set once it has been asked."""
        self.go = asyncio.Event()
        """Lets a held reading go on."""
        if not held:
            self.go.set()

    async def __call__(self, content: bytes, *, kind: Kind, name: str) -> list[reading.Passage]:
        self.asked.append((content, kind, name))
        self.reading.set()
        await self.go.wait()
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


@pytest.fixture
async def resources(settings: Settings, migrated: str) -> AsyncIterator[Resources]:
    """What the worker's process holds open, on this test's migrated database."""
    assert settings.database_url.get_secret_value() == migrated
    async with open_resources(settings) as opened:
        yield opened


async def a_document(db: AsyncSession, email: str = "deniz@example.com") -> uuid.UUID:
    """A text kept for a new account of `email`, `waiting` to be read, and its job
    deferred. Its id."""
    document = await documents.keep(
        db,
        user_id=await an_account(db, email),
        name=NAME,
        kind="text",
        content=CONTENT,
        at_most=10,
        document_id=new_id(),
        now=NOON,
    )
    await db.commit()
    return document.id


async def reads(resources: Resources, document_id: uuid.UUID, reader: StandIn) -> None:
    """One run of the job for `document_id`, as the worker runs it, with `reader`."""
    async with asyncio.timeout(PATIENCE_S):
        await documents.read(resources.database, document_id, reader=reader)


async def state_of(db: AsyncSession, document_id: uuid.UUID) -> tuple[Any, ...] | None:
    """The document's state, why it failed, and its tries, as the database has them now;
    `None` when it is gone."""
    found = await db.execute(
        select(Document.state, Document.failed_for, Document.tries).where(
            Document.id == document_id
        )
    )
    row = found.one_or_none()
    await db.commit()  # the next look starts from what the database has then
    return None if row is None else tuple(row)


async def passages_of(db: AsyncSession, document_id: uuid.UUID) -> list[tuple[Any, ...]]:
    """The document's passages, as the database has them now, in their order."""
    found = await db.execute(
        select(Passage.position, Passage.page, Passage.heading, Passage.text)
        .where(Passage.document_id == document_id)
        .order_by(Passage.position)
    )
    rows = [tuple(row) for row in found]
    await db.commit()
    return rows


async def made(db: AsyncSession, document_id: uuid.UUID, **values: Any) -> None:
    """The document's row, with these `values`."""
    await db.execute(update(Document).where(Document.id == document_id).values(**values))
    await db.commit()


def as_written(passages: list[reading.Passage]) -> list[tuple[Any, ...]]:
    return [(each.position, each.page, each.heading, each.text) for each in passages]


# --- What a run does ------------------------------------------------------------------


async def test_a_document_read_is_embedding_with_its_passages_and_the_job_that_embeds_them(
    db: AsyncSession, resources: Resources, migrated: str
) -> None:
    """The reader is given its bytes, kind and name. Its tries are back to 0, since from
    now on they count the embedding's, and the job that embeds its passages is deferred
    with its id alone, behind the one that read it, which a worker would have deleted."""
    document_id = await a_document(db)
    reader = StandIn(READ)

    await reads(resources, document_id, reader)

    assert reader.asked == [(CONTENT, "text", NAME)]
    assert await state_of(db, document_id) == ("embedding", None, 0)
    assert await passages_of(db, document_id) == as_written(READ)
    assert await queued(migrated) == [
        (documents.READ, {"document_id": str(document_id)}),
        (embedding.EMBED, {"document_id": str(document_id)}),
    ]


async def test_the_job_that_embeds_is_deferred_in_the_readings_own_transaction(
    db: AsyncSession, resources: Resources, migrated: str
) -> None:
    """Never in a savepoint: here the queue refuses that job, by a trigger of the
    test's own, and the passages go with it. The document is `failed`, for `error`, as
    after any error of the writing, and never `embedding` without its job."""
    document_id = await a_document(db)
    await refusing(
        migrated,
        "CREATE TRIGGER refuse BEFORE INSERT ON procrastinate_jobs FOR EACH ROW"
        " WHEN (NEW.task_name = 'embed-document') EXECUTE FUNCTION refuse()",
    )

    with pytest.raises(jobs.DeferError, match="nothing today"):
        await reads(resources, document_id, StandIn(READ))

    assert await state_of(db, document_id) == ("failed", "error", 1)
    assert await passages_of(db, document_id) == []
    assert [name for name, _ in await queued(migrated)] == [documents.READ]


async def test_a_reading_that_gives_no_passage_is_failed_for_no_text(
    db: AsyncSession, resources: Resources, migrated: str
) -> None:
    """Nothing to embed, nor to answer from: no job is deferred for it."""
    document_id = await a_document(db)

    await reads(resources, document_id, StandIn([]))

    assert await state_of(db, document_id) == ("failed", "no_text", 1)
    assert [name for name, _ in await queued(migrated)] == [documents.READ]


@pytest.mark.parametrize("reason", ["locked", "unreadable", "no_text", "too_long", "too_slow"])
async def test_a_document_not_read_is_failed_with_its_reason_and_no_passage(
    db: AsyncSession, resources: Resources, reason: FailedFor
) -> None:
    document_id = await a_document(db)

    await reads(resources, document_id, StandIn(reading.NotReadError(reason)))

    assert await state_of(db, document_id) == ("failed", reason, 1)
    assert await passages_of(db, document_id) == []


async def test_a_document_gone_before_its_run_is_read_by_nobody_and_ends_it_well(
    db: AsyncSession, resources: Resources
) -> None:
    document_id = await a_document(db)
    await db.execute(delete(Document).where(Document.id == document_id))
    await db.commit()
    reader = StandIn(READ)

    await reads(resources, document_id, reader)

    assert reader.asked == []
    assert await state_of(db, document_id) is None


@pytest.mark.parametrize(
    ("state", "failed_for"),
    [("embedding", None), ("ready", None), ("failed", "locked")],
    ids=["embedding", "ready", "failed"],
)
async def test_a_document_settled_already_is_left_as_it_is(
    db: AsyncSession, resources: Resources, state: str, failed_for: str | None
) -> None:
    """As when the queue runs the job again after its run had settled it, or a second
    run that was late: nothing is read, nothing counted, nothing written."""
    document_id = await a_document(db)
    await made(db, document_id, state=state, failed_for=failed_for, tries=1)
    reader = StandIn(READ)

    await reads(resources, document_id, reader)

    assert reader.asked == []
    assert await state_of(db, document_id) == (state, failed_for, 1)
    assert await passages_of(db, document_id) == []


async def test_a_document_whose_readings_all_began_is_failed_unread_by_the_run_after(
    db: AsyncSession, resources: Resources
) -> None:
    """Its third try is read as any; the run after it, which finds them used up, is the
    last the queue gives, and settles it without reading."""
    document_id = await a_document(db)
    await made(db, document_id, tries=documents.TRIES_AT_MOST - 1)
    cut_off = StandIn(asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        await reads(resources, document_id, cut_off)
    after = StandIn(READ)

    await reads(resources, document_id, after)

    assert len(cut_off.asked) == 1
    assert after.asked == []
    assert await state_of(db, document_id) == ("failed", "error", documents.TRIES_AT_MOST)
    assert await passages_of(db, document_id) == []


def test_a_document_is_tried_no_more_times_than_the_queue_runs_its_job() -> None:
    """The queue runs a job once and `RUNS_AGAIN` times again: with a try fewer than it
    has runs, the last run always finds the tries used up, and settles the document."""
    assert documents.TRIES_AT_MOST == 3
    assert documents.TRIES_AT_MOST <= jobs.RUNS_AGAIN


async def test_a_document_deleted_while_it_is_read_is_written_nothing_and_no_error(
    db: AsyncSession, resources: Resources
) -> None:
    document_id = await a_document(db)
    reader = StandIn(READ, held=True)
    running = asyncio.create_task(reads(resources, document_id, reader))
    try:
        await asyncio.wait_for(reader.reading.wait(), PATIENCE_S)
        await db.execute(delete(Document).where(Document.id == document_id))
        await db.commit()
    finally:
        reader.go.set()
    await running

    assert await state_of(db, document_id) is None
    assert await passages_of(db, document_id) == []


async def test_two_runs_at_once_leave_one_set_of_passages_and_no_error(
    db: AsyncSession, resources: Resources, migrated: str
) -> None:
    """The second begins while the first's reader is held, and ends first. The first
    finds the document read by then, and writes nothing, and defers nothing. Both tries
    were counted, and the second's ending put them back to 0."""
    document_id = await a_document(db)
    first = StandIn(READ, held=True)
    second = StandIn([reading.Passage(0, None, None, "Velora's second reading.")])
    running = asyncio.create_task(reads(resources, document_id, first))
    try:
        await asyncio.wait_for(first.reading.wait(), PATIENCE_S)
        await reads(resources, document_id, second)
    finally:
        first.go.set()
    await running

    assert await state_of(db, document_id) == ("embedding", None, 0)
    assert await passages_of(db, document_id) == [(0, None, None, "Velora's second reading.")]
    assert [name for name, _ in await queued(migrated)] == [documents.READ, embedding.EMBED]


async def test_a_stop_while_the_file_is_read_leaves_it_waiting_with_its_try_counted(
    db: AsyncSession, resources: Resources
) -> None:
    """As when the worker is told to stop: the cancellation goes out as it came, and the
    queue runs the job again, which reads it."""
    document_id = await a_document(db)
    reader = StandIn(READ, held=True)
    running = asyncio.create_task(reads(resources, document_id, reader))
    await asyncio.wait_for(reader.reading.wait(), PATIENCE_S)

    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    assert await state_of(db, document_id) == ("waiting", None, 1)
    await reads(resources, document_id, StandIn(READ))
    assert await state_of(db, document_id) == ("embedding", None, 0)


async def test_no_connection_to_the_database_is_held_while_the_file_is_read(
    db: AsyncSession, resources: Resources
) -> None:
    """A file can take a minute, and the pool's connections are the requests' too, in
    the API's process."""
    document_id = await a_document(db)
    pool = resources.engine.pool
    assert isinstance(pool, QueuePool)
    reader = StandIn(READ, held=True)
    running = asyncio.create_task(reads(resources, document_id, reader))
    try:
        await asyncio.wait_for(reader.reading.wait(), PATIENCE_S)
        held_meanwhile = pool.checkedout()
    finally:
        reader.go.set()
    await running

    assert held_meanwhile == 0
    assert await state_of(db, document_id) == ("embedding", None, 0)


# --- An error nobody expected ----------------------------------------------------------


async def refusing(database_url: str, trigger: LiteralString) -> None:
    """A trigger of the test's own on this database, `trigger`, which raises where it
    runs."""
    async with await psycopg.AsyncConnection.connect(database_url) as connection:
        await connection.execute(
            "CREATE FUNCTION refuse() RETURNS trigger LANGUAGE plpgsql"
            " AS $$ BEGIN RAISE EXCEPTION 'nothing today'; END $$"
        )
        await connection.execute(trigger)


async def test_an_error_of_the_reader_fails_the_document_and_goes_on_as_it_was(
    db: AsyncSession, resources: Resources, caplog: pytest.LogCaptureFixture
) -> None:
    """So the job fails, with its trace in the log: no error of it is worth another try."""
    caplog.set_level(logging.WARNING, logger="actio.knowledge.documents")
    document_id = await a_document(db)
    error = RuntimeError("a mistake of Actio's own")

    with pytest.raises(RuntimeError) as raised:
        await reads(resources, document_id, StandIn(error))

    assert raised.value is error
    assert await state_of(db, document_id) == ("failed", "error", 1)
    assert [
        record.getMessage()
        for record in caplog.records
        if record.name == "actio.knowledge.documents"
    ] == [f"document {document_id} (text): not read (error), RuntimeError"]


async def test_an_error_writing_the_passages_fails_the_document_and_goes_on(
    db: AsyncSession, resources: Resources, migrated: str
) -> None:
    """The third step's: here a trigger of the test's own refuses every passage."""
    document_id = await a_document(db)
    await refusing(
        migrated,
        "CREATE TRIGGER refuse BEFORE INSERT ON passages FOR EACH ROW EXECUTE FUNCTION refuse()",
    )

    with pytest.raises(DBAPIError, match="nothing today"):
        await reads(resources, document_id, StandIn(READ))

    assert await state_of(db, document_id) == ("failed", "error", 1)
    assert await passages_of(db, document_id) == []


async def test_an_error_whose_failure_cant_be_written_either_still_goes_on(
    db: AsyncSession, resources: Resources, migrated: str, caplog: pytest.LogCaptureFixture
) -> None:
    """The database refuses to make the document `failed`: the log says so, and the
    reader's error is the one that goes on. The document waits, its try counted."""
    document_id = await a_document(db)
    await refusing(
        migrated,
        "CREATE TRIGGER refuse BEFORE UPDATE ON documents FOR EACH ROW"
        " WHEN (NEW.state = 'failed') EXECUTE FUNCTION refuse()",
    )
    error = RuntimeError("a mistake of Actio's own")

    with pytest.raises(RuntimeError) as raised:
        await reads(resources, document_id, StandIn(error))

    assert raised.value is error
    assert await state_of(db, document_id) == ("waiting", None, 1)
    said = [record for record in caplog.records if record.name == "actio.knowledge.documents"]
    assert [(record.levelno, record.getMessage()) for record in said] == [
        (
            logging.ERROR,
            f"document {document_id} (text): not read, and its failure couldn't be written either",
        )
    ]


# --- The log --------------------------------------------------------------------------


async def test_the_log_says_how_each_ended_and_never_a_name_or_a_word_of_the_text(
    db: AsyncSession, resources: Resources, caplog: pytest.LogCaptureFixture
) -> None:
    """One line an ending: a document read, one that isn't, and one whose readings were
    all cut off. Nothing for a run that found nothing to do."""
    caplog.set_level(logging.DEBUG)
    read, failed, cut_off = [
        await a_document(db, f"{who}@example.com") for who in ("deniz", "ece", "rider")
    ]
    await made(db, cut_off, tries=documents.TRIES_AT_MOST)

    await reads(resources, read, StandIn(READ))
    await reads(resources, failed, StandIn(reading.NotReadError("no_text")))
    await reads(resources, cut_off, StandIn(READ))
    await reads(resources, read, StandIn(READ))

    said = [
        (record.levelno, record.getMessage())
        for record in caplog.records
        if record.name == "actio.knowledge.documents"
    ]
    assert said == [
        (logging.INFO, f"document {read} (text): read, 2 passages"),
        (logging.WARNING, f"document {failed} (text): not read (no_text)"),
        (
            logging.WARNING,
            f"document {cut_off} (text): not read (error), its reading was cut off 3 times",
        ),
    ]
    everything = caplog.text.lower()
    assert "private notes" not in everything
    assert "saddle" not in everything
    assert "chain" not in everything


# --- Through the queue, with the real reader -------------------------------------------


def the_reading_job(resources: Resources) -> jobs.Job:
    """The job that reads a document, as the worker lists it."""
    [reading_job] = [
        job
        for job in worker.listed(resources, NO_MODELS, clock=lambda: NOON)
        if job.name == documents.READ
    ]
    return reading_job


async def queued(database_url: str) -> list[tuple[str, Any]]:
    """The jobs in the queue as another connection sees them, oldest first: each one's
    name and arguments. One that succeeded is deleted."""
    async with await psycopg.AsyncConnection.connect(database_url) as connection:
        cursor = await connection.execute(
            "SELECT task_name, args FROM procrastinate_jobs ORDER BY id"
        )
        return [(name, args) for name, args in await cursor.fetchall()]


async def test_a_document_kept_is_read_by_the_worker_through_the_real_child(
    db: AsyncSession, resources: Resources, migrated: str, work_through: Any
) -> None:
    """Its job is deferred where it is kept, by the name the worker lists, with its id.
    It succeeds, and is deleted, and the job that embeds the passages waits behind it,
    for a worker that lists that one too."""
    document_id = await a_document(db)
    assert await queued(migrated) == [(documents.READ, {"document_id": str(document_id)})]

    await work_through(the_reading_job(resources))

    assert await state_of(db, document_id) == ("embedding", None, 0)
    assert await passages_of(db, document_id) == [
        (0, None, "Saddle", "The saddle clamp takes five newton metres.")
    ]
    assert await queued(migrated) == [(embedding.EMBED, {"document_id": str(document_id)})]
    assert documents.READ == "read-document"


async def test_through_the_queue_a_document_whose_readings_were_all_cut_off_is_failed(
    db: AsyncSession, resources: Resources, migrated: str, work_through: Any
) -> None:
    """And its job succeeds: the document says why it wasn't read."""
    document_id = await a_document(db)
    await made(db, document_id, tries=documents.TRIES_AT_MOST)

    await work_through(the_reading_job(resources))

    assert await state_of(db, document_id) == ("failed", "error", documents.TRIES_AT_MOST)
    assert await queued(migrated) == []
