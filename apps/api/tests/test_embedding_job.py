"""The job that embeds a document's passages (`embedding.EMBED`, run by `embedding.embed`),
against a real Postgres: what is embedded of a passage, what each run does, its batch
and its tries, a document that goes or is settled between a run's steps, two runs at
once, a stop, each of the embedder's failures, an error nobody expected, and what the
log says; and through the queue.

The vectors come from a stand-in for the embedder, which the job is given, and which a
test can hold half-way: each text's vector as the fake model makes it
(`actio_fakellm.app.vector_of`). The tests of an upload embedded through the real
`Catalog.embedder`, on the fake model, are in `test_documents_api.py`. Every wait has a
time limit, so that a broken job fails its test instead of hanging the run.
"""

import asyncio
import dataclasses
import logging
import struct
import uuid
from collections.abc import AsyncIterator, Sequence
from functools import partial
from typing import Any

import pytest
from apps.api.tests.test_keys_api import until_waiting_for_a_lock
from apps.api.tests.test_reading_job import (
    NO_MODELS,
    NOON,
    PATIENCE_S,
    StandIn,
    a_document,
    made,
    queued,
    reads,
    refusing,
    state_of,
)
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import QueuePool

from actio import worker
from actio.core import jobs
from actio.core.resources import Resources, open_resources
from actio.core.settings import Settings
from actio.knowledge import embedding, reading
from actio.knowledge.embedding import EMBEDDED_AT_MOST, EmbedsTexts, as_embedded
from actio.knowledge.models import VECTOR_LENGTH, Document, Passage
from actio_fakellm.app import vector_of
from actio_llm import (
    ContextOverflowError,
    LLMError,
    ModelNotFoundError,
    ProviderError,
    ProviderUnavailableError,
    StreamInterruptedError,
    UnsupportedFeatureError,
)
from actio_llm.embedding import to_embed

pytestmark = pytest.mark.anyio


# --- What is embedded of a passage ------------------------------------------------------


def test_a_passage_under_a_heading_is_embedded_as_its_heading_a_blank_line_and_its_text() -> None:
    assert (
        as_embedded("The saddle clamp takes 5 Nm.", heading="Velora Tern 3 > Saddle")
        == "Velora Tern 3 > Saddle\n\nThe saddle clamp takes 5 Nm."
    )


def test_a_passage_under_no_heading_and_a_question_are_embedded_as_their_text_alone() -> None:
    assert as_embedded("Oil the chain every month.") == "Oil the chain every month."
    assert as_embedded("Oil the chain every month.", heading=None) == "Oil the chain every month."


def test_what_is_embedded_is_written_out_as_nfkc() -> None:
    """A ligature, a vulgar fraction and a number in parentheses, which the model's
    tokenizer writes out as several tokens each, are the characters they stand for."""
    written_out = "XII\n\nEfficient: 1⁄2 turn (1)"  # noqa: RUF001 - NFKC's fraction slash
    assert as_embedded("Eﬃcient: ½ turn ⑴", heading="Ⅻ") == written_out


def test_what_is_embedded_is_cut_at_1600_characters_once_written_out() -> None:
    """600 ligatures are 1,800 letters: the first 1,600 are embedded."""
    assert EMBEDDED_AT_MOST == 1_600
    assert as_embedded("ﬃ" * 600) == ("ffi" * 600)[:1_600]


def test_a_passage_of_ordinary_text_is_never_cut() -> None:
    """A heading of 200 characters, a blank line and a text of 1,200: 1,402."""
    heading, said = "h" * reading.HEADING_MAX, "a" * reading.PASSAGE_MAX

    assert as_embedded(said, heading=heading) == f"{heading}\n\n{said}"


WRITTEN_OUT = st.sampled_from(
    [
        "Velora",
        " ",
        "\n",
        "\n\n",
        "¨",  # a diaeresis, which NFKC writes as a space and the mark
        "̈",
        "ﬃ",
        "½",
        "⑴",
        "Ⅻ",
        "ﷺ",  # which NFKC writes out as 18 characters
        "ﷺ" * 100,
        "ﬃ" * 500,
        "word " * 90,
    ]
)
TEXTS = st.one_of(
    st.text(st.characters(codec="utf-8"), max_size=80),
    st.lists(WRITTEN_OUT, max_size=40).map("".join),
)
FOUND = st.lists(
    st.one_of(
        st.builds(reading.Block, TEXTS),
        st.builds(reading.Heading, st.integers(1, 3), TEXTS),
    ),
    max_size=8,
)


@settings(deadline=None)  # a long text is cut in a few milliseconds, more on a busy machine
@given(found=FOUND)
def test_what_is_embedded_of_any_passage_is_never_blank_nor_past_the_bound(
    found: list[reading.Heading | reading.Block],
) -> None:
    """Any passage the cut makes, under any heading: never a text the embedder refuses
    as blank, and never longer than the bound, whatever NFKC writes out."""
    for passage in reading.cut(found):
        embedded = as_embedded(passage.text, heading=passage.heading)

        assert to_embed([embedded]) == [embedded]  # the embedder's own check
        assert len(embedded) <= EMBEDDED_AT_MOST


# --- The job, run as the worker runs it, against a stand-in -----------------------------


class StandInEmbedder:
    """An embedder in the model's place: it notes the texts it was given, waits while it
    is held, then answers each text's vector as the fake model makes it, of `length`
    numbers, after `salt`, or raises `error`."""

    def __init__(
        self,
        error: BaseException | None = None,
        *,
        held: bool = False,
        length: int = VECTOR_LENGTH,
        salt: str = "",
    ) -> None:
        self.error = error
        self.length = length
        self.salt = salt
        self.asked: list[list[str]] = []
        self.embedding = asyncio.Event()
        """Set once it has been asked."""
        self.go = asyncio.Event()
        """Lets a held call go on."""
        if not held:
            self.go.set()

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.asked.append(list(texts))
        self.embedding.set()
        await self.go.wait()
        if self.error is not None:
            raise self.error
        return [vector_of(self.salt + said, self.length) for said in texts]


@pytest.fixture
async def resources(settings: Settings, migrated: str) -> AsyncIterator[Resources]:
    """What the worker's process holds open, on this test's migrated database."""
    assert settings.database_url.get_secret_value() == migrated
    async with open_resources(settings) as opened:
        yield opened


def passages(count: int) -> list[reading.Passage]:
    """`count` passages of a document's reading, each under a heading of its own."""
    return [
        reading.Passage(position, None, f"Part {position}", f"Saddle note {position}: oil it.")
        for position in range(count)
    ]


TWO = passages(2)


async def a_document_read(
    db: AsyncSession,
    resources: Resources,
    read: list[reading.Passage] = TWO,
    email: str = "deniz@example.com",
) -> uuid.UUID:
    """A document kept for a new account of `email`, and read as `read` by its reading's
    job: `embedding`, and the job that embeds its passages deferred. The job that read
    it is deleted, as a worker deletes one that succeeded. Its id."""
    document_id = await a_document(db, email)
    await reads(resources, document_id, StandIn(read))
    await db.execute(text("DELETE FROM procrastinate_jobs WHERE task_name = 'read-document'"))
    await db.commit()
    return document_id


async def embeds(
    resources: Resources, document_id: uuid.UUID, embedder: EmbedsTexts | None
) -> None:
    """One run of the job for `document_id`, as the worker runs it, with `embedder`."""
    async with asyncio.timeout(PATIENCE_S):
        await embedding.embed(resources.database, document_id, embedder=embedder)


def as_kept(vector: Sequence[float]) -> list[float]:
    """`vector` as Postgres keeps it: each number in 4 bytes."""
    packing = f"<{len(vector)}f"
    return list(struct.unpack(packing, struct.pack(packing, *vector)))


async def vectors_of(db: AsyncSession, document_id: uuid.UUID) -> list[list[float] | None]:
    """The document's passages' vectors, as the database has them now, by position, each
    as it was kept: `None` for a passage without one."""
    found = await db.execute(
        select(Passage.embedding)
        .where(Passage.document_id == document_id)
        .order_by(Passage.position)
    )
    vectors = [None if vector is None else as_kept(vector) for (vector,) in found]
    await db.commit()
    return vectors


def the_vectors(read: list[reading.Passage], salt: str = "") -> list[list[float] | None]:
    """The vectors a stand-in with `salt` gives what is embedded of `read`, as kept."""
    return [
        as_kept(vector_of(salt + as_embedded(each.text, heading=each.heading))) for each in read
    ]


def reason_of(state: str) -> str | None:
    """Why a document a test makes `state` failed: for `error`, when it did."""
    return "error" if state == "failed" else None


async def embeds_queued(migrated: str) -> list[Any]:
    """The arguments of each job in the queue that embeds a document's passages, oldest
    first."""
    return [args for name, args in await queued(migrated) if name == embedding.EMBED]


async def test_a_run_embeds_each_passage_and_the_document_is_ready(
    db: AsyncSession, resources: Resources, migrated: str
) -> None:
    """The embedder is given what is embedded of each passage, in their order; each
    vector is written to its passage, the tries are 0, and nothing is deferred."""
    document_id = await a_document_read(db, resources)
    assert await state_of(db, document_id) == ("embedding", None, 0)
    embedder = StandInEmbedder()

    await embeds(resources, document_id, embedder)

    assert embedder.asked == [
        ["Part 0\n\nSaddle note 0: oil it.", "Part 1\n\nSaddle note 1: oil it."]
    ]
    assert await vectors_of(db, document_id) == the_vectors(TWO)
    assert await state_of(db, document_id) == ("ready", None, 0)
    assert await embeds_queued(migrated) == [{"document_id": str(document_id)}]  # the reading's


async def test_a_run_embeds_64_passages_at_the_most_by_position_and_defers_itself_once(
    db: AsyncSession, resources: Resources, migrated: str
) -> None:
    """150 passages: three runs, of 64, 64 and 22. Each run that leaves passages
    without a vector defers the job once, in the transaction that writes its vectors,
    and puts the tries back to 0; the last makes the document `ready`, and defers none."""
    read = passages(150)
    document_id = await a_document_read(db, resources, read)
    asked: list[list[str]] = []

    for run in range(3):
        embedder = StandInEmbedder()
        await embeds(resources, document_id, embedder)
        asked += embedder.asked
        vectors = await vectors_of(db, document_id)
        embedded = min(150, 64 * (run + 1))
        assert vectors[:embedded] == the_vectors(read[:embedded])
        assert vectors[embedded:] == [None] * (150 - embedded)
        assert len(await embeds_queued(migrated)) == min(run + 2, 3)
        state = "ready" if embedded == 150 else "embedding"
        assert await state_of(db, document_id) == (state, None, 0)

    assert embedding.EMBEDDED_A_RUN == 64
    assert asked == [
        [as_embedded(each.text, heading=each.heading) for each in read[start:end]]
        for start, end in ((0, 64), (64, 128), (128, 150))
    ]
    assert await state_of(db, document_id) == ("ready", None, 0)


async def test_a_run_takes_its_batch_by_position_whatever_order_the_passages_were_written_in(
    db: AsyncSession, resources: Resources
) -> None:
    """The passages are written last first here, so that the table's own order is not
    their positions': the run embeds the first 64 by position all the same, each
    vector on its own passage."""
    read = passages(100)
    document_id = await a_document_read(db, resources, read[::-1])
    embedder = StandInEmbedder()

    await embeds(resources, document_id, embedder)

    assert embedder.asked == [[as_embedded(each.text, heading=each.heading) for each in read[:64]]]
    assert await vectors_of(db, document_id) == the_vectors(read[:64]) + [None] * 36


async def test_the_next_run_is_deferred_in_the_transaction_that_writes_the_vectors(
    db: AsyncSession, resources: Resources, migrated: str
) -> None:
    """Never in a savepoint, nor once the vectors are committed: here the queue refuses
    the job, by a trigger of the test's own, and the batch's vectors go with it. The
    document is `failed`, for `error`, as after any error of the writing, and never
    `embedding` with passages left and no job."""
    read = passages(100)
    document_id = await a_document_read(db, resources, read)
    await refusing(
        migrated,
        "CREATE TRIGGER refuse BEFORE INSERT ON procrastinate_jobs FOR EACH ROW"
        " WHEN (NEW.task_name = 'embed-document') EXECUTE FUNCTION refuse()",
    )

    with pytest.raises(jobs.DeferError, match="nothing today"):
        await embeds(resources, document_id, StandInEmbedder())

    assert await vectors_of(db, document_id) == [None] * 100
    assert await state_of(db, document_id) == ("failed", "error", 1)
    assert await embeds_queued(migrated) == [{"document_id": str(document_id)}]  # the reading's


async def test_a_document_gone_or_not_embedding_is_embedded_by_nobody_and_ends_it_well(
    db: AsyncSession, resources: Resources, migrated: str
) -> None:
    """As when the queue runs the job again after its run had settled it: nothing is
    asked, counted, written or deferred."""
    gone = await a_document_read(db, resources)
    await db.execute(delete(Document).where(Document.id == gone))
    await db.commit()
    settled = {
        state: await a_document_read(db, resources, email=f"{state}@example.com")
        for state in ("ready", "failed", "waiting")
    }
    for state, document_id in settled.items():
        await made(db, document_id, state=state, failed_for=reason_of(state))
    embedder = StandInEmbedder()

    for document_id in (gone, *settled.values()):
        await embeds(resources, document_id, embedder)

    assert embedder.asked == []
    assert await state_of(db, gone) is None
    for state, document_id in settled.items():
        assert await state_of(db, document_id) == (state, reason_of(state), 0)
        assert await vectors_of(db, document_id) == [None, None]
    assert len(await embeds_queued(migrated)) == 4  # the readings' alone


async def test_the_embedder_is_given_no_more_than_the_passages_without_a_vector(
    db: AsyncSession, resources: Resources
) -> None:
    """A passage that has its vector already is not embedded again."""
    read = passages(3)
    document_id = await a_document_read(db, resources, read)
    kept_before = [0.0] * (VECTOR_LENGTH - 1) + [1.0]
    await db.execute(
        update(Passage)
        .where(Passage.document_id == document_id, Passage.position == 1)
        .values(embedding=kept_before)
    )
    await db.commit()
    embedder = StandInEmbedder()

    await embeds(resources, document_id, embedder)

    assert embedder.asked == [
        [as_embedded(each.text, heading=each.heading) for each in (read[0], read[2])]
    ]
    assert await vectors_of(db, document_id) == [
        *the_vectors(read[:1]),
        kept_before,
        *the_vectors(read[2:]),
    ]
    assert await state_of(db, document_id) == ("ready", None, 0)


async def test_a_vector_written_while_the_model_worked_is_not_written_over(
    db: AsyncSession, resources: Resources
) -> None:
    """One passage of the batch gets its vector while the run's embedder is held: the
    last step writes only where a passage still has none, and that one keeps its own."""
    read = passages(3)
    document_id = await a_document_read(db, resources, read)
    written_meanwhile = [0.0] * (VECTOR_LENGTH - 1) + [1.0]
    embedder = StandInEmbedder(held=True)
    running = asyncio.create_task(embeds(resources, document_id, embedder))
    try:
        await asyncio.wait_for(embedder.embedding.wait(), PATIENCE_S)
        await db.execute(
            update(Passage)
            .where(Passage.document_id == document_id, Passage.position == 1)
            .values(embedding=written_meanwhile)
        )
        await db.commit()
    finally:
        embedder.go.set()
    await running

    assert len(embedder.asked[0]) == 3
    assert await vectors_of(db, document_id) == [
        *the_vectors(read[:1]),
        written_meanwhile,
        *the_vectors(read[2:]),
    ]
    assert await state_of(db, document_id) == ("ready", None, 0)


# --- Runs at once, again, and stopped ---------------------------------------------------


async def test_two_runs_at_once_write_one_set_of_vectors_and_leave_one_next_job(
    db: AsyncSession, resources: Resources, migrated: str
) -> None:
    """The second begins while the first's embedder is held, and ends first: it writes
    the first batch's vectors and defers the next run. The first finds them written by
    then, and writes none, and defers none."""
    read = passages(100)
    document_id = await a_document_read(db, resources, read)
    first = StandInEmbedder(held=True, salt="first ")
    second = StandInEmbedder(salt="second ")
    running = asyncio.create_task(embeds(resources, document_id, first))
    try:
        await asyncio.wait_for(first.embedding.wait(), PATIENCE_S)
        await embeds(resources, document_id, second)
    finally:
        first.go.set()
    await running

    assert first.asked == second.asked
    assert await vectors_of(db, document_id) == the_vectors(read[:64], "second ") + [None] * 36
    assert await embeds_queued(migrated) == [{"document_id": str(document_id)}] * 2
    assert await state_of(db, document_id) == ("embedding", None, 0)


async def test_two_runs_whose_last_steps_meet_leave_one_next_job(
    db: AsyncSession, resources: Resources, migrated: str
) -> None:
    """Both have embedded the first batch when the test lets them go, and the test holds
    a passage of it, so that the first of them waits in the middle of its last step, its
    vectors not written yet. The other waits for the document's row, which that step
    holds from its start: let go, it finds the batch written, writes none and defers
    none. Had it not waited there, it would have looked before the first wrote, and
    deferred a second next job."""
    read = passages(100)
    document_id = await a_document_read(db, resources, read)
    embedders = [StandInEmbedder(held=True), StandInEmbedder(held=True)]
    runs = [asyncio.create_task(embeds(resources, document_id, each)) for each in embedders]
    try:
        for each in embedders:
            await asyncio.wait_for(each.embedding.wait(), PATIENCE_S)
        await db.execute(
            select(Passage.position)
            .where(Passage.document_id == document_id, Passage.position == 0)
            .with_for_update()
        )
        for each in embedders:
            each.go.set()
        async with resources.database() as looking:
            await until_waiting_for_a_lock(looking, 2)
    finally:
        for each in embedders:
            each.go.set()
        await db.rollback()
    await asyncio.gather(*runs)

    assert await vectors_of(db, document_id) == the_vectors(read[:64]) + [None] * 36
    assert await embeds_queued(migrated) == [{"document_id": str(document_id)}] * 2
    assert await state_of(db, document_id) == ("embedding", None, 0)


async def test_a_run_that_wrote_no_vector_leaves_the_tries_as_they_are(
    db: AsyncSession, resources: Resources, migrated: str
) -> None:
    """Two runs of the first batch at once, and the next batch's run begun, its try
    counted, before the first of them ends. That one finds its batch written, writes
    none, and the count is the batch in hand's, not its to put back: put back, a batch
    that kept failing for now would have more tries than the queue runs its job, whose
    last run would leave the document `embedding` with no job."""
    read = passages(100)
    document_id = await a_document_read(db, resources, read)
    first = StandInEmbedder(held=True, salt="first ")
    following = StandInEmbedder(held=True)
    running = asyncio.create_task(embeds(resources, document_id, first))
    next_run: asyncio.Task[None] | None = None
    try:
        await asyncio.wait_for(first.embedding.wait(), PATIENCE_S)
        await embeds(resources, document_id, StandInEmbedder(salt="second "))
        next_run = asyncio.create_task(embeds(resources, document_id, following))
        await asyncio.wait_for(following.embedding.wait(), PATIENCE_S)
        assert await state_of(db, document_id) == ("embedding", None, 1)

        first.go.set()
        await running

        assert await state_of(db, document_id) == ("embedding", None, 1)
    finally:
        first.go.set()
        following.go.set()
    await next_run

    assert await vectors_of(db, document_id) == the_vectors(read[:64], "second ") + the_vectors(
        read[64:]
    )
    assert await state_of(db, document_id) == ("ready", None, 0)
    assert await embeds_queued(migrated) == [{"document_id": str(document_id)}] * 2


async def test_two_runs_at_once_of_the_last_batch_make_the_document_ready_once(
    db: AsyncSession, resources: Resources, caplog: pytest.LogCaptureFixture
) -> None:
    """The first finds the document `ready` by then, and writes nothing: the log says it
    once."""
    caplog.set_level(logging.INFO, logger="actio.knowledge.embedding")
    document_id = await a_document_read(db, resources)
    first = StandInEmbedder(held=True, salt="first ")
    running = asyncio.create_task(embeds(resources, document_id, first))
    try:
        await asyncio.wait_for(first.embedding.wait(), PATIENCE_S)
        await embeds(resources, document_id, StandInEmbedder(salt="second "))
    finally:
        first.go.set()
    await running

    assert await vectors_of(db, document_id) == the_vectors(TWO, "second ")
    assert await state_of(db, document_id) == ("ready", None, 0)
    assert [record.getMessage() for record in caplog.records] == [
        f"document {document_id} (text): embedded, 2 passages"
    ]


@pytest.mark.parametrize(
    "error",
    [ModelNotFoundError("bge-m3"), RuntimeError("a mistake of Actio's own")],
    ids=["an error of the model's", "an error nobody expected"],
)
async def test_a_run_that_fails_after_another_made_the_document_ready_leaves_it_ready(
    db: AsyncSession,
    resources: Resources,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
) -> None:
    """Two runs of the last batch at once: the second embeds it and makes the document
    `ready` while the first's embedder is held, which then fails. A run that failed
    settles only a document that is `embedding` still, and says nothing of another."""
    caplog.set_level(logging.WARNING, logger="actio.knowledge.embedding")
    document_id = await a_document_read(db, resources)
    failing = StandInEmbedder(error, held=True)
    running = asyncio.create_task(embeds(resources, document_id, failing))
    try:
        await asyncio.wait_for(failing.embedding.wait(), PATIENCE_S)
        await embeds(resources, document_id, StandInEmbedder())
    finally:
        failing.go.set()
    if isinstance(error, LLMError):
        await running
    else:
        with pytest.raises(RuntimeError):
            await running

    assert await state_of(db, document_id) == ("ready", None, 0)
    assert await vectors_of(db, document_id) == the_vectors(TWO)
    assert [r for r in caplog.records if r.name == "actio.knowledge.embedding"] == []


async def test_a_stop_while_the_passages_are_embedded_leaves_it_embedding_with_its_try_counted(
    db: AsyncSession, resources: Resources
) -> None:
    """As when the worker is told to stop: the cancellation goes out as it came, and the
    queue runs the job again from its start, which embeds the same batch."""
    document_id = await a_document_read(db, resources)
    cut_off = StandInEmbedder(held=True)
    running = asyncio.create_task(embeds(resources, document_id, cut_off))
    await asyncio.wait_for(cut_off.embedding.wait(), PATIENCE_S)

    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    assert await state_of(db, document_id) == ("embedding", None, 1)
    assert await vectors_of(db, document_id) == [None, None]
    again = StandInEmbedder()
    await embeds(resources, document_id, again)
    assert again.asked == cut_off.asked
    assert await state_of(db, document_id) == ("ready", None, 0)


async def test_no_connection_to_the_database_is_held_while_the_passages_are_embedded(
    db: AsyncSession, resources: Resources
) -> None:
    """A batch takes seconds, and the pool's connections are the requests' too, in the
    API's process."""
    document_id = await a_document_read(db, resources)
    pool = resources.engine.pool
    assert isinstance(pool, QueuePool)
    embedder = StandInEmbedder(held=True)
    running = asyncio.create_task(embeds(resources, document_id, embedder))
    try:
        await asyncio.wait_for(embedder.embedding.wait(), PATIENCE_S)
        held_meanwhile = pool.checkedout()
    finally:
        embedder.go.set()
    await running

    assert held_meanwhile == 0
    assert await state_of(db, document_id) == ("ready", None, 0)


@pytest.mark.parametrize(
    "meanwhile",
    ["deleted", "failed", "ready"],
)
async def test_a_document_deleted_or_settled_while_it_is_embedded_is_written_nothing(
    db: AsyncSession, resources: Resources, migrated: str, meanwhile: str
) -> None:
    """Deleted, or settled by another run: no vector is written, and nothing deferred."""
    document_id = await a_document_read(db, resources, passages(100))
    embedder = StandInEmbedder(held=True)
    running = asyncio.create_task(embeds(resources, document_id, embedder))
    try:
        await asyncio.wait_for(embedder.embedding.wait(), PATIENCE_S)
        if meanwhile == "deleted":
            await db.execute(delete(Document).where(Document.id == document_id))
            await db.commit()
        else:
            await made(db, document_id, state=meanwhile, failed_for=reason_of(meanwhile))
    finally:
        embedder.go.set()
    await running

    if meanwhile == "deleted":
        assert await state_of(db, document_id) is None
    else:
        assert await state_of(db, document_id) == (meanwhile, reason_of(meanwhile), 1)
        assert await vectors_of(db, document_id) == [None] * 100
    assert await embeds_queued(migrated) == [{"document_id": str(document_id)}]  # the reading's


# --- The tries ----------------------------------------------------------------------------


async def test_a_batch_whose_tries_all_began_is_failed_unembedded_by_the_run_after(
    db: AsyncSession, resources: Resources
) -> None:
    """Its third try is embedded as any, and cut off; the run after it, which finds them
    used up, is the last the queue gives, and settles it without asking the model."""
    document_id = await a_document_read(db, resources)
    await made(db, document_id, tries=embedding.TRIES_AT_MOST - 1)
    cut_off = StandInEmbedder(asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        await embeds(resources, document_id, cut_off)
    after = StandInEmbedder()

    await embeds(resources, document_id, after)

    assert len(cut_off.asked) == 1
    assert after.asked == []
    assert await state_of(db, document_id) == ("failed", "error", embedding.TRIES_AT_MOST)
    assert await vectors_of(db, document_id) == [None, None]


def test_a_batch_is_tried_no_more_times_than_the_queue_runs_its_job() -> None:
    """The queue runs a job once and `RUNS_AGAIN` times again: with a try fewer than it
    has runs, the last run always finds the tries used up, and settles the document."""
    assert embedding.TRIES_AT_MOST == 3
    assert embedding.TRIES_AT_MOST <= jobs.RUNS_AGAIN


# --- What the embedder couldn't do ------------------------------------------------------

SAID_BY_THE_SERVER = "the server said: Saddle note 0: oil it."
"""An error's text that quotes a passage, as a server's own words may: never logged."""


@pytest.mark.parametrize(
    "error",
    [
        ProviderUnavailableError(SAID_BY_THE_SERVER),
        StreamInterruptedError(SAID_BY_THE_SERVER),
        ProviderError(SAID_BY_THE_SERVER),
    ],
    ids=lambda error: type(error).__name__,
)
async def test_a_batch_not_embedded_for_now_is_tried_again_and_its_third_try_fails_it(
    db: AsyncSession, resources: Resources, caplog: pytest.LogCaptureFixture, error: LLMError
) -> None:
    """Its first and second tries raise the job's own error, without its cause, in words
    of kinds and ids; the third makes the document `failed`, for `error`, and ends well.
    Neither the error nor the log holds the server's words."""
    caplog.set_level(logging.DEBUG)
    document_id = await a_document_read(db, resources)
    raised: list[embedding.NotEmbeddedError] = []

    for tries in (1, 2):
        with pytest.raises(embedding.NotEmbeddedError) as refused:
            await embeds(resources, document_id, StandInEmbedder(error))
        raised.append(refused.value)
        assert await state_of(db, document_id) == ("embedding", None, tries)
    await embeds(resources, document_id, StandInEmbedder(error))

    kind = type(error).__name__
    assert await state_of(db, document_id) == ("failed", "error", 3)
    assert await vectors_of(db, document_id) == [None, None]
    for each in raised:
        assert str(each) == f"document {document_id}: not embedded for now ({kind})"
        assert (each.__cause__, each.__suppress_context__) == (None, True)
    said = [
        (record.levelno, record.getMessage())
        for record in caplog.records
        if record.name == "actio.knowledge.embedding"
    ]
    assert said == [
        (
            logging.WARNING,
            f"document {document_id} (text): not embedded for now ({kind}), and its job is"
            " run again",
        )
    ] * 2 + [
        (
            logging.WARNING,
            f"document {document_id} (text): not embedded (error), its model failed for now"
            f" ({kind}) at the last of its 3 tries",
        )
    ]
    assert "oil it" not in caplog.text.lower()


@pytest.mark.parametrize(
    "error",
    [
        ModelNotFoundError("bge-m3", SAID_BY_THE_SERVER),
        UnsupportedFeatureError(SAID_BY_THE_SERVER),
        ContextOverflowError(SAID_BY_THE_SERVER),
        LLMError(SAID_BY_THE_SERVER),
    ],
    ids=lambda error: type(error).__name__,
)
async def test_a_batch_the_model_wont_embed_fails_the_document_at_once(
    db: AsyncSession, resources: Resources, caplog: pytest.LogCaptureFixture, error: LLMError
) -> None:
    """A model missing from its server, one that can't embed, a request refused: no other
    try would end otherwise. The job ends well."""
    caplog.set_level(logging.DEBUG)
    document_id = await a_document_read(db, resources)

    await embeds(resources, document_id, StandInEmbedder(error))

    assert await state_of(db, document_id) == ("failed", "error", 1)
    assert await vectors_of(db, document_id) == [None, None]
    assert [
        (record.levelno, record.getMessage())
        for record in caplog.records
        if record.name == "actio.knowledge.embedding"
    ] == [
        (
            logging.WARNING,
            f"document {document_id} (text): not embedded (error), its model failed"
            f" ({type(error).__name__})",
        )
    ]
    assert "oil it" not in caplog.text.lower()


async def test_vectors_of_another_length_than_the_columns_fail_the_document_at_once(
    db: AsyncSession, resources: Resources, caplog: pytest.LogCaptureFixture
) -> None:
    """As from a models file that names another model: the line says both lengths."""
    caplog.set_level(logging.WARNING, logger="actio.knowledge.embedding")
    document_id = await a_document_read(db, resources)

    await embeds(resources, document_id, StandInEmbedder(length=512))

    assert await state_of(db, document_id) == ("failed", "error", 1)
    assert await vectors_of(db, document_id) == [None, None]
    assert [record.getMessage() for record in caplog.records] == [
        f"document {document_id} (text): not embedded (error), its model answered vectors"
        " of 512 numbers, and a passage keeps 1024"
    ]


async def test_without_a_model_that_embeds_the_document_fails_at_once(
    db: AsyncSession, resources: Resources, caplog: pytest.LogCaptureFixture
) -> None:
    """The worker's models file names none: no other try would end otherwise."""
    caplog.set_level(logging.WARNING, logger="actio.knowledge.embedding")
    document_id = await a_document_read(db, resources)

    await embeds(resources, document_id, None)

    assert await state_of(db, document_id) == ("failed", "error", 1)
    assert [record.getMessage() for record in caplog.records] == [
        f"document {document_id} (text): not embedded (error), the models file names no"
        " model that embeds"
    ]


# --- An error nobody expected -------------------------------------------------------------


async def test_an_error_of_the_embedder_nobody_expected_fails_the_document_and_goes_on(
    db: AsyncSession, resources: Resources, caplog: pytest.LogCaptureFixture
) -> None:
    """So the job fails, with its trace in the log: it is no error worth another try."""
    caplog.set_level(logging.WARNING, logger="actio.knowledge.embedding")
    document_id = await a_document_read(db, resources)
    error = RuntimeError("a mistake of Actio's own")

    with pytest.raises(RuntimeError) as raised:
        await embeds(resources, document_id, StandInEmbedder(error))

    assert raised.value is error
    assert await state_of(db, document_id) == ("failed", "error", 1)
    assert [record.getMessage() for record in caplog.records] == [
        f"document {document_id} (text): not embedded (error), RuntimeError"
    ]


async def test_an_error_writing_the_vectors_fails_the_document_and_goes_on(
    db: AsyncSession, resources: Resources, migrated: str
) -> None:
    """The last step's: here a trigger of the test's own refuses every vector."""
    document_id = await a_document_read(db, resources)
    await refusing(
        migrated,
        "CREATE TRIGGER refuse BEFORE UPDATE ON passages FOR EACH ROW EXECUTE FUNCTION refuse()",
    )

    with pytest.raises(DBAPIError, match="nothing today"):
        await embeds(resources, document_id, StandInEmbedder())

    assert await state_of(db, document_id) == ("failed", "error", 1)
    assert await vectors_of(db, document_id) == [None, None]


async def test_an_error_whose_failure_cant_be_written_either_still_goes_on(
    db: AsyncSession, resources: Resources, migrated: str, caplog: pytest.LogCaptureFixture
) -> None:
    """The database refuses to make the document `failed`: the log says so, and the
    embedder's error is the one that goes on. The document is `embedding` still, its try
    counted."""
    document_id = await a_document_read(db, resources)
    await refusing(
        migrated,
        "CREATE TRIGGER refuse BEFORE UPDATE ON documents FOR EACH ROW"
        " WHEN (NEW.state = 'failed') EXECUTE FUNCTION refuse()",
    )
    error = RuntimeError("a mistake of Actio's own")

    with pytest.raises(RuntimeError) as raised:
        await embeds(resources, document_id, StandInEmbedder(error))

    assert raised.value is error
    assert await state_of(db, document_id) == ("embedding", None, 1)
    said = [record for record in caplog.records if record.name == "actio.knowledge.embedding"]
    assert [(record.levelno, record.getMessage()) for record in said] == [
        (
            logging.ERROR,
            f"document {document_id} (text): not embedded, and its failure couldn't be written"
            " either",
        )
    ]


# --- The log --------------------------------------------------------------------------


async def test_the_log_says_how_each_ended_and_never_a_heading_or_a_word_of_the_text(
    db: AsyncSession, resources: Resources, caplog: pytest.LogCaptureFixture
) -> None:
    """One `info` line for a document `ready`, one warning for one that isn't: nothing for
    a batch that leaves passages, nor for a run that found nothing to do."""
    caplog.set_level(logging.DEBUG)
    ready, long, failed, cut_off = [
        await a_document_read(db, resources, read, f"{who}@example.com")
        for who, read in (("deniz", TWO), ("ece", passages(70)), ("rider", TWO), ("can", TWO))
    ]
    await made(db, cut_off, tries=embedding.TRIES_AT_MOST)

    await embeds(resources, ready, StandInEmbedder())
    await embeds(resources, long, StandInEmbedder())
    await embeds(resources, failed, StandInEmbedder(ModelNotFoundError("bge-m3")))
    await embeds(resources, cut_off, StandInEmbedder())
    await embeds(resources, ready, StandInEmbedder())

    said = [
        (record.levelno, record.getMessage())
        for record in caplog.records
        if record.name == "actio.knowledge.embedding"
    ]
    assert said == [
        (logging.INFO, f"document {ready} (text): embedded, 2 passages"),
        (
            logging.WARNING,
            f"document {failed} (text): not embedded (error), its model failed"
            " (ModelNotFoundError)",
        ),
        (
            logging.WARNING,
            f"document {cut_off} (text): not embedded (error), its batch's embedding began 3 times",
        ),
    ]
    everything = caplog.text.lower()
    assert "part 0" not in everything
    assert "saddle" not in everything
    assert "oil it" not in everything


# --- Through the queue ------------------------------------------------------------------


def the_embedding_job(resources: Resources, embedder: EmbedsTexts | None) -> jobs.Job:
    """The job that embeds a document's passages, as the worker lists it, with `embedder`
    in the place of its catalog's."""
    [listed] = [
        job
        for job in worker.listed(resources, NO_MODELS, clock=lambda: NOON)
        if job.name == embedding.EMBED
    ]
    return dataclasses.replace(listed, run=partial(worker.embed_document, resources, embedder))


async def test_through_the_queue_a_document_is_embedded_a_batch_a_job_and_is_ready(
    db: AsyncSession, resources: Resources, migrated: str, work_through: Any
) -> None:
    """A job deferred while a batch is embedded, here one of the test's own, is run
    before the document's next batch: the next run is deferred as its batch is written,
    after it."""
    read = passages(100)
    document_id = await a_document_read(db, resources, read)
    ran: list[str] = []

    class Noting(StandInEmbedder):
        async def embed(self, texts: Sequence[str]) -> list[list[float]]:
            ran.append(f"batch of {len(texts)}")
            return await super().embed(texts)

    async def noted() -> None:
        ran.append("another job")

    embedder = Noting(held=True)
    working = asyncio.create_task(
        work_through(the_embedding_job(resources, embedder), jobs.Job("noted", noted))
    )
    try:
        await asyncio.wait_for(embedder.embedding.wait(), PATIENCE_S)
        await jobs.defer(db, "noted")
        await db.commit()
    finally:
        embedder.go.set()
    await working

    assert ran == ["batch of 64", "another job", "batch of 36"]
    assert await state_of(db, document_id) == ("ready", None, 0)
    assert await vectors_of(db, document_id) == the_vectors(read)
    assert await queued(migrated) == []  # each succeeded, and was deleted
    assert embedding.EMBED == "embed-document"


async def test_through_the_queue_a_batch_not_embedded_for_now_is_tried_later_and_then_failed(
    db: AsyncSession, resources: Resources, queue_books: Any, work_through: Any
) -> None:
    """Put back after half a minute, then five, as its listing says; the third try fails
    the document, and the job succeeds."""
    document_id = await a_document_read(db, resources)
    failing = StandInEmbedder(ProviderUnavailableError(SAID_BY_THE_SERVER))
    job = the_embedding_job(resources, failing)

    await work_through(job)
    assert await queue_books.due() == [(embedding.EMBED, "todo", 1, 30)]
    await queue_books.wait_is_over()
    await work_through(job)
    assert await queue_books.due() == [(embedding.EMBED, "todo", 2, 300)]
    await queue_books.wait_is_over()
    await work_through(job)

    assert await queue_books.due() == []  # it succeeded, and was deleted
    assert len(failing.asked) == 3
    assert await state_of(db, document_id) == ("failed", "error", 3)
