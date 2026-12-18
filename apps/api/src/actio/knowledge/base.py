"""The installation's knowledge base (ADR 0080): documents that belong to no account,
which a channel's chats are answered from.

A document of no account, `Document.user_id` null, is the installation's. It is kept,
read, cut into passages and embedded exactly as an uploaded one is, by the jobs that
exist (`documents.READ`, then `embedding.EMBED`), and it counts against no plan. One
command loads them, `actio knowledge`, which reads a folder's files and has `put`
replace the knowledge base with them: `put` is the one writer of these documents.

No account reaches one: every lookup of an account's documents compares `user_id` with
the account's, which a null never equals (`actio.knowledge.documents`,
`actio.chat.attachments`), and the worker's clearing-away of the documents no question
brought takes only an account's (`attachments.clear_away`). A channel's turn searches
the `ready` ones beside its branch's (`searched`, `actio.chat.starting`); a turn of the
page never does.

These functions never commit, and read no clock: the time and the ids come in.
"""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import BigInteger, delete, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from actio.knowledge import documents
from actio.knowledge.models import Document, FailedFor, Kind, Passage, State

FILES_AT_MOST = 100
"""The most files the knowledge base holds, each `documents.MAX_BYTES` at the most: what
its caller refuses past, before anything is changed. A plan's `documents` is 100 at the
most too (`usage.plans.MAX_DOCUMENTS`)."""

BYTES_AT_MOST = 100_000_000
"""The most bytes the knowledge base's files are together, ten files of the longest a
document may be: what its caller refuses past too. A load holds every file at once, in
the command's memory and in one transaction, and the API's container, which the command
runs in under `make up`, has 512 MB (`compose.yaml`)."""

PUT_ONE_AT_A_TIME = 5_080_080_080
"""The key of the advisory lock `put` takes, until its transaction ends: two loads at
once go one after the other, the second replacing what the first kept, never both kept
beside each other. Positive, and not the migrations' key (`actio.migrations.env`): an
account's admissions take the negative keys (`actio.chat.turns`)."""


@dataclass(frozen=True, slots=True)
class File:
    """A file to keep in the knowledge base: its name, as `documents.cleaned` made it,
    its kind, as `documents.kind_of` told it, and its bytes."""

    name: str
    kind: Kind
    content: bytes


@dataclass(frozen=True, slots=True)
class Loaded:
    """What `put` did: how many documents the knowledge base had before, all deleted, and
    the documents it keeps now, in the order of the files given."""

    before: int
    kept: tuple[Document, ...]


@dataclass(frozen=True, slots=True)
class Held:
    """A document of the knowledge base, as `held` reads it: its id, its name and kind,
    where its reading is and why it failed, and how many passages it has."""

    id: uuid.UUID
    name: str
    kind: Kind
    state: State
    failed_for: FailedFor | None
    passages: int


async def put(
    db: AsyncSession,
    files: Sequence[File],
    *,
    new_id: Callable[[], uuid.UUID],
    now: datetime,
) -> Loaded:
    """Replace the knowledge base with `files`, in the caller's transaction: every
    document of no account deleted, its bytes and passages with it, by the database's
    cascade; then each file kept as a document of no account, `waiting`, with its bytes'
    row, uploaded at `now`, under an id of `new_id`'s, and the job that reads it deferred
    (`documents.write`). With no files, the knowledge base is emptied.

    Under an advisory lock of its own (`PUT_ONE_AT_A_TIME`), taken first and held until
    the transaction ends: a second `put` waits for the first's commit, and then deletes
    what it kept. How many files, and which, is its caller's to have checked: it asserts
    nothing of an account, and counts against no plan. A reading or an embedding of a
    document it deletes finds it gone, and ends well."""
    await db.execute(select(func.pg_advisory_xact_lock(literal(PUT_ONE_AT_A_TIME, BigInteger))))
    deleted = await db.scalars(
        delete(Document).where(Document.user_id.is_(None)).returning(Document.id)
    )
    before = len(deleted.all())
    kept = [
        await documents.write(
            db,
            user_id=None,
            name=file.name,
            kind=file.kind,
            content=file.content,
            document_id=new_id(),
            now=now,
        )
        for file in files
    ]
    return Loaded(before, tuple(kept))


async def held(db: AsyncSession) -> list[Held]:
    """The knowledge base's documents, by name, then by id, each with how many passages
    it has: one statement, which reads neither their bytes nor a passage's text, vector
    or words."""
    found = await db.execute(
        select(
            Document.id,
            Document.name,
            Document.kind,
            Document.state,
            Document.failed_for,
            func.count(Passage.position),
        )
        .select_from(Document)
        .outerjoin(Passage, Passage.document_id == Document.id)
        .where(Document.user_id.is_(None))
        .group_by(Document.id)
        .order_by(Document.name, Document.id)
    )
    return [
        Held(document_id, name, kind, state, failed_for, passages)
        for document_id, name, kind, state, failed_for, passages in found
    ]


async def searched(db: AsyncSession) -> list[uuid.UUID]:
    """The ids of the knowledge base's documents that are `ready`, by name, then by id:
    those a channel's turn searches. One statement."""
    found = await db.scalars(
        select(Document.id)
        .where(Document.user_id.is_(None), Document.state == "ready")
        .order_by(Document.name, Document.id)
    )
    return list(found.all())
