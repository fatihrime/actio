"""A document's passages turned into vectors: what is embedded of a passage, and the job
that embeds them, a batch a run (ADR 0057).

Once a document is read and cut, its reading makes it `embedding`, and defers the job
`EMBED` in the same transaction (`actio.knowledge.documents.read`). The worker runs
`embed`, which embeds the next `EMBEDDED_A_RUN` passages that have no vector, by their
position, with the model the models file names (`Catalog.embedder`, ADR 0054), writes
their vectors, and while passages are left defers the job again: so each run ends in
seconds, and a job deferred meanwhile, a conversation's title or another document's
reading, is taken before the document's next batch, since the worker runs one job at a
time and takes the older first. Once every passage has its vector, the document is
`ready`.

What is embedded of a passage is one function's to say (`as_embedded`), through which a
question is to go too: its heading's path, a blank line and its text, written out as
Unicode's form NFKC and cut to `EMBEDDED_AT_MOST` characters.

It passes no gate, and nothing of it yields to the answers being written: one worker
embeds one batch at a time, and an answer written beside a batch is slower (ADR 0054).

Nothing of a passage is logged, nor an error's text, which a model's server may write a
passage into: ids, kinds and counts alone.
"""

import logging
import unicodedata
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol, cast

from sqlalchemy import Table, bindparam, exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from actio.core import jobs
from actio.knowledge.models import VECTOR_LENGTH, Document, Kind, Passage, Vector
from actio_llm import FOR_NOW, LLMError

logger = logging.getLogger(__name__)

EMBED = "embed-document"
"""The job that embeds a batch of a document's passages, and defers itself again while
passages are left: deferred first where its reading settles the document, with the
document's id."""

EMBEDDED_A_RUN = 64
"""How many passages one run of the job embeds at the most. The worker runs one job at a
time, and a document's embedding takes minutes: on the development machine's stack, 136
s for one of 1,502 passages, of 1.7 million characters, and 273 s for one of 9,999 short
ones. 64 passages of 1,200 characters took about 5 s there, so a title or another
document's reading, deferred meanwhile, waits about that long behind a document's
embedding, where it would wait minutes: a title asked for beside one was written 3.6 s
after its answer's end, and 0.2 to 0.4 s after it alone (ADR 0057, "Measured")."""

EMBEDDED_AT_MOST = 1_600
"""The most characters of a passage, or of a question, that are embedded: what NFKC
wrote of it is cut there. `bge-m3` takes 2,048 tokens a text, and Ollama, told not to
cut, refuses a longer one. A passage of ordinary text, 1,402 characters at the most with
its heading, is never cut; characters the model's tokenizer writes out as several, as
ligatures, vulgar fractions and parenthesized numbers, were refused before NFKC wrote
them out, and written out and cut here, every kind tried was taken, 1,603 tokens at the
most (ADR 0057, "Measured")."""

TRIES_AT_MOST = 3
"""How many times the embedding of one batch of a document's passages may begin: one
that a stop or a worker that died cut off counts too, and so does one whose model
couldn't embed for now. The run that finds them used up makes the document `failed`,
for `error`, without embedding anything. At most `jobs.RUNS_AGAIN`: the queue runs a job
once and that many times again, so its last run finds the tries used up."""

EMBEDDED_AGAIN_AFTER = (timedelta(seconds=30), timedelta(minutes=5))
"""How long the job waits before it is run again, after a try whose model couldn't embed
for now (`NotEmbeddedError`): 30 seconds before the second try, for a server that
restarted or hiccuped, and 5 minutes before the third, for one that was away for a
while. The third such try fails the document, and the job ends well."""


class NotEmbeddedError(Exception):
    """A batch of a document's passages its model couldn't embed for now: its server is
    away, too busy or failing (`actio_llm.FOR_NOW`). Worth another try, later: the worker
    lists the job with it, and `EMBEDDED_AGAIN_AFTER`.

    Its text holds the document's id and the error's kind, never a word of a passage or
    of the model's error: the queue writes its trace in the log when the last try fails.
    It is raised without its cause, for the same reason."""


class EmbedsTexts(Protocol):
    """What turns texts into vectors: `Catalog.embedder`, or a test's stand-in. Raises
    an `LLMError` of the model's client when it can't."""

    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


def as_embedded(text: str, *, heading: str | None = None) -> str:
    """What is embedded of a passage of `text` under `heading`, its headings' path, or of
    a question, which has none: the heading, a blank line and the text, or the text alone,
    written out as Unicode's form NFKC and cut to `EMBEDDED_AT_MOST` characters.

    NFKC writes a character that the model's tokenizer would write out as several, such
    as a ligature, a vulgar fraction or a number in parentheses, as the characters it
    stands for, so that the cut counts what the model reads. A passage never becomes a
    text the embedder refuses as blank: no character is written out by NFKC as white
    space alone, and a passage begins with one that isn't white space."""
    whole = text if heading is None else f"{heading}\n\n{text}"
    return unicodedata.normalize("NFKC", whole)[:EMBEDDED_AT_MOST]


@dataclass(frozen=True, slots=True)
class _Taken:
    """What the first step of a run took: the document's kind, how many times the
    embedding of its batch has begun, this one counted, and the batch, each passage's
    position, heading and text, by position."""

    kind: Kind
    tries: int
    batch: list[tuple[int, str | None, str]]


async def embed(
    open_session: async_sessionmaker[AsyncSession],
    document_id: uuid.UUID,
    *,
    embedder: EmbedsTexts | None,
) -> None:
    """Embed the next batch of the document's passages, and write their vectors: the job
    `EMBED` runs this, in transactions of its own from `open_session`, in three steps:

    1. the document's row, held: one that is gone, or no longer `embedding`, ends this,
       nothing done; one whose batch's embedding began `TRIES_AT_MOST` times already is
       made `failed`, for `error`, without anything embedded. Else the try is counted,
       and the next `EMBEDDED_A_RUN` passages without a vector are read, by position;
    2. holding no database connection, `embedder` embeds what is embedded of each
       (`as_embedded`);
    3. the row, held again: gone meanwhile, or no longer `embedding`, nothing is written.
       Else each vector is written to its passage, only where the passage still has
       none, and then with no passage left without a vector the document is `ready`;
       else, when this run wrote a vector, the tries go back to 0 and the job is
       deferred again, in this transaction. A run that wrote none defers none, and
       leaves the tries as they are: another run wrote them, and deferred.

    So it is safe to repeat, and to run beside itself: a run cut off is run again from
    its start and embeds the same batch, and two runs at once write one set of vectors,
    leave one next job, and make the document `ready` once. A cancellation, as when the
    worker is told to stop, goes out as it came, the document `embedding` with its try
    counted, and the queue runs the job again.

    What the model couldn't do, by its error's kind (`actio_llm.errors`): one of
    `FOR_NOW`, its server away, too busy or failing, raises `NotEmbeddedError` on the
    batch's first and second try, and the queue runs the job again later, and on the
    third makes the document `failed`, for `error`, and ends well: no fourth run is
    waited for only to say so. Any other, a model missing from its server, one that
    can't embed, a request refused, makes it `failed` at once, and so do vectors of
    another length than `VECTOR_LENGTH`, and `embedder` `None`, the models file naming
    no model that embeds: no other try would end otherwise. An error nobody expected, in
    the second step or the third, makes the document `failed`, for `error`, in a
    transaction of its own, and is raised on as it was, so that the job fails with its
    trace in the log; if even that can't be written, the first error goes on all the
    same. One in the first step, the database away at the run's first statement, fails
    the job as it is, and the document stays `embedding`.

    The batch is taken by a plain read, never `FOR UPDATE SKIP LOCKED`, as the jobs
    that work through rows in batches take theirs: no lock may be held while the model
    works, and the document's row, held in the last step, puts two runs' writes one
    after the other.

    The log has one `info` line when the document is `ready`, with how many passages,
    and one warning for each failed try or ending, with the document's id, its kind and
    the error's kind or the lengths: never a heading, a word of a text, nor an error's
    text."""
    taken = await _taken(open_session, document_id)
    if taken is None:
        return
    kind = taken.kind
    vectors: list[list[float]] = []
    failed: LLMError | str | None = None
    try:
        if embedder is None:
            failed = "the models file names no model that embeds"
        elif taken.batch:  # none, when every passage has its vector: `ready` below
            texts = [as_embedded(text, heading=heading) for _, heading, text in taken.batch]
            vectors = await embedder.embed(texts)
            wrong = next((len(vector) for vector in vectors if len(vector) != VECTOR_LENGTH), None)
            if wrong is not None:
                failed = (
                    f"its model answered vectors of {wrong} numbers, and a passage keeps"
                    f" {VECTOR_LENGTH}"
                )
    except LLMError as error:
        failed = error
    except Exception as error:
        await _failed_by(open_session, document_id, kind, error)
        raise
    if isinstance(failed, LLMError):
        said = type(failed).__name__
        if isinstance(failed, FOR_NOW) and taken.tries < TRIES_AT_MOST:
            logger.warning(
                "document %s (%s): not embedded for now (%s), and its job is run again",
                document_id,
                kind,
                said,
            )
            # Without its cause: a server's words may quote a passage.
            raise NotEmbeddedError(
                f"document {document_id}: not embedded for now ({said})"
            ) from None
        failed = (
            f"its model failed for now ({said}) at the last of its {taken.tries} tries"
            if isinstance(failed, FOR_NOW)
            else f"its model failed ({said})"
        )
    try:
        if failed is None:
            ready_with = await _written(open_session, document_id, taken.batch, vectors)
        else:
            ready_with = None
            if await _failed(open_session, document_id):
                logger.warning(
                    "document %s (%s): not embedded (error), %s", document_id, kind, failed
                )
    except Exception as error:
        await _failed_by(open_session, document_id, kind, error)
        raise
    if ready_with is not None:
        logger.info("document %s (%s): embedded, %d passages", document_id, kind, ready_with)


async def _held(db: AsyncSession, document_id: uuid.UUID) -> Document | None:
    """The document's row, held until the transaction ends, or `None` when it is gone.
    Held `FOR NO KEY UPDATE`, as its reading holds it: two runs of its job wait for each
    other, and nothing that points at it does."""
    return await db.scalar(
        select(Document).where(Document.id == document_id).with_for_update(key_share=True)
    )


async def _taken(
    open_session: async_sessionmaker[AsyncSession], document_id: uuid.UUID
) -> _Taken | None:
    """The first step of `embed`: the batch to embed, its try counted and committed, or
    `None` when nothing is to be embedded now."""
    async with open_session() as db:
        document = await _held(db, document_id)
        if document is None or document.state != "embedding":
            return None
        if document.tries >= TRIES_AT_MOST:
            document.state, document.failed_for = "failed", "error"
            await db.commit()
            logger.warning(
                "document %s (%s): not embedded (error), its batch's embedding began %d times",
                document_id,
                document.kind,
                document.tries,
            )
            return None
        document.tries += 1
        # Position, heading and text alone: never a vector, of 4 kB each.
        found = await db.execute(
            select(Passage.position, Passage.heading, Passage.text)
            .where(Passage.document_id == document_id, Passage.embedding.is_(None))
            .order_by(Passage.position)
            .limit(EMBEDDED_A_RUN)
        )
        batch = [(position, heading, text) for position, heading, text in found]
        taken = _Taken(kind=document.kind, tries=document.tries, batch=batch)
        await db.commit()
    return taken


_PASSAGES = cast("Table", Passage.__table__)
"""The passages' table, which the vectors are written into with one statement for the
batch: the ORM refuses one with a condition beyond the primary key."""

_WRITE_ONE = (
    update(_PASSAGES)
    .where(
        _PASSAGES.c.document_id == bindparam("document", type_=_PASSAGES.c.document_id.type),
        _PASSAGES.c.position == bindparam("at", type_=_PASSAGES.c.position.type),
    )
    .values(embedding=bindparam("vector", type_=Vector(VECTOR_LENGTH)))
)
"""A passage's vector, written to its place. Which passages still have none is the last
step's to look up first, under the document's row (`_written`): this asks nothing."""


async def _written(
    open_session: async_sessionmaker[AsyncSession],
    document_id: uuid.UUID,
    batch: Sequence[tuple[int, str | None, str]],
    vectors: Sequence[Sequence[float]],
) -> int | None:
    """The last step of `embed`: the vectors written, each to its passage of `batch` that
    still has none, and the document `ready` with no passage left without a vector, or
    else, when a vector was written, the tries back to 0 and the job deferred again. How
    many passages the document has, when this made it `ready`; else `None`, and nothing
    is written when the document is gone, or no longer `embedding`."""
    async with open_session() as db:
        document = await _held(db, document_id)
        if document is None or document.state != "embedding":
            return None
        # Under the document's row, which another run's last step waits for: what this
        # finds without a vector, no other run writes before this one commits.
        without = set(
            await db.scalars(
                select(Passage.position).where(
                    Passage.document_id == document_id,
                    Passage.position.in_([position for position, _, _ in batch]),
                    Passage.embedding.is_(None),
                )
            )
        )
        if without:
            await db.execute(
                _WRITE_ONE,
                [
                    {"document": document_id, "at": position, "vector": vector}
                    for (position, _, _), vector in zip(batch, vectors, strict=True)
                    if position in without
                ],
            )
        left = await db.scalar(
            select(exists().where(Passage.document_id == document_id, Passage.embedding.is_(None)))
        )
        ready_with = None
        if not left:
            document.state, document.tries = "ready", 0
            ready_with = await db.scalar(
                select(func.count()).select_from(Passage).where(Passage.document_id == document_id)
            )
        elif without:
            # Only a run that wrote: the tries are the batch in hand's, which a run that
            # found its own batch written by another may not put back. Put back by it,
            # a batch that keeps failing for now would have more tries than the queue
            # runs its job, whose last run would leave the document `embedding`.
            document.tries = 0
            await jobs.defer(db, EMBED, document_id=str(document_id))
        await db.commit()
    return ready_with


async def _failed(open_session: async_sessionmaker[AsyncSession], document_id: uuid.UUID) -> bool:
    """The document `failed`, for `error`, unless it is gone, or no longer `embedding`.
    Whether it was written."""
    async with open_session() as db:
        document = await _held(db, document_id)
        if document is None or document.state != "embedding":
            return False
        document.state, document.failed_for = "failed", "error"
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
        written = await _failed(open_session, document_id)
    except Exception:
        logger.exception(
            "document %s (%s): not embedded, and its failure couldn't be written either",
            document_id,
            kind,
        )
        return
    if written:
        logger.warning(
            "document %s (%s): not embedded (error), %s", document_id, kind, type(error).__name__
        )
