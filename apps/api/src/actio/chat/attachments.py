"""Documents a question brings, those a turn answers from (ADR 0058), and when a document
goes (ADR 0060).

A new question names the documents it brings, and each is attached to it: a row of
`attachments`, in the question's order. A turn's documents are those attached to any
message of its branch, the question's own included, and none of the branches beside
it: a later question of the branch is answered from them too, and a question answered
again from those of its own branch. A conversation's read says the documents each
question of the branch it shows brought (`by_message`, ADR 0059).

A document is attached only when it is the account's own and `ready`, and only while the
branch's documents together have no more passages than one answer is searched among
(`search.PASSAGES_AT_MOST`). What isn't is refused, and nothing is kept: the caller's
transaction is rolled back.

A document goes when no attachment names it any more (ADR 0060): with the last
conversation that holds it, whose delete takes the documents its questions brought that
no other conversation holds (`brought_in`, then `let_go`); or, no question having brought
it, by the worker's job, once `KEPT_UNSENT_FOR` has passed since its upload
(`clear_away`). Neither ever waits for a document's row: a row another transaction holds
is passed over, and left to the job's next run. This module is the one that knows both
attachments and documents: `actio.knowledge` knows nothing of conversations.

These functions never commit, and the one that goes by the time takes it as `now`.
"""

import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta

from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from actio.chat.models import Attachment, Conversation, Message
from actio.knowledge import search
from actio.knowledge.models import Document, State

KEPT_UNSENT_FOR = timedelta(hours=1)
"""How long a document that no question brought is kept after its upload, whatever its
state, before the worker's job clears it away (`clear_away`). A file is uploaded before
its question is written, and has to be read and embedded first: the largest document was
`ready` 4.6 minutes after its upload on the development machine (ADR 0057). Meanwhile an
upload nobody sends holds a place of its plan's `documents`, which counts every document
of the account, sent or not."""

CLEARED_A_RUN = 100
"""How many documents one run of the worker's job clears away at the most, as many as
the guests' sweep deletes a run: a document's delete, its bytes and passages with it,
took 1 to 78 ms, and 34 to 47 ms for the largest a document can be (ADR 0060,
"Measured"). What is left goes in the next run."""


class NoSuchDocumentError(Exception):
    """The account has no document with this id: none has it, or another account's does."""

    def __init__(self, document_id: uuid.UUID) -> None:
        super().__init__(str(document_id))
        self.document_id = document_id


class NotReadyError(Exception):
    """A document the question brings isn't `ready`: it is still being read or embedded,
    or it failed."""

    def __init__(self, document_id: uuid.UUID, state: State) -> None:
        super().__init__(f"{document_id} is {state}")
        self.document_id = document_id
        self.state = state
        """Where the document is: `waiting`, `embedding` or `failed`."""


class TooManyPassagesError(Exception):
    """The branch's documents, with those the question brings, have more passages than
    one answer is searched among."""

    def __init__(self, passages: int, at_most: int) -> None:
        super().__init__(f"{passages} passages, and {at_most} at most")
        self.passages = passages
        """How many passages the branch's documents have together."""
        self.at_most = at_most
        """How many one answer is searched among at the most."""


async def attach(
    db: AsyncSession,
    question: Message,
    document_ids: Sequence[uuid.UUID],
    *,
    branch: Sequence[Message],
    user_id: uuid.UUID,
) -> list[Document]:
    """Attach the documents `document_ids` to `question`, a new question that ends
    `branch`, in their order, each the account `user_id`'s own: the branch's documents
    then, as `of_branch` says them.

    Each document is looked up by its id and the account's, its row held `FOR KEY SHARE`
    until the transaction ends: a document deleted meanwhile is one not found, never a
    failed statement, and one deleted after waits for this transaction. Raises, for the
    first document in the question's order that is wrong, `NoSuchDocumentError` for one
    the account hasn't got, and `NotReadyError` for one that isn't `ready`; then
    `TooManyPassagesError` when the branch's documents, these counted, have more than
    `search.PASSAGES_AT_MOST` passages."""
    held = await db.scalars(
        select(Document)
        .where(Document.id.in_(document_ids), Document.user_id == user_id)
        .with_for_update(read=True, key_share=True)
    )
    found = {document.id: document for document in held}
    for document_id in document_ids:
        document = found.get(document_id)
        if document is None:
            raise NoSuchDocumentError(document_id)
        if document.state != "ready":
            raise NotReadyError(document_id, document.state)
    db.add_all(
        Attachment(
            conversation_id=question.conversation_id,
            message_id=question.id,
            document_id=document_id,
            position=position,
        )
        for position, document_id in enumerate(document_ids)
    )
    await db.flush()
    documents = await of_branch(db, branch)
    passages = await search.passages_in(db, [document.id for document in documents])
    if passages > search.PASSAGES_AT_MOST:
        raise TooManyPassagesError(passages, search.PASSAGES_AT_MOST)
    return documents


async def of_branch(db: AsyncSession, branch: Sequence[Message]) -> list[Document]:
    """The documents attached to the messages of `branch`, a conversation's branch from
    its first message down, in the order they were attached, by their messages' order
    and then by where each stands among its message's: each once, where it was first
    attached. One statement, `by_message`'s."""
    brought = await by_message(db, branch)
    documents: dict[uuid.UUID, Document] = {}
    for message in branch:
        for document in brought.get(message.id, ()):
            documents.setdefault(document.id, document)
    return list(documents.values())


async def by_message(
    db: AsyncSession, branch: Sequence[Message]
) -> dict[uuid.UUID, list[Document]]:
    """The documents each message of `branch`, messages of one conversation, brought,
    in the message's order (`Attachment.position`), by the message's id: a message that
    brought none isn't among them. One statement whatever the branch's length, by the
    attachments' conversation and the messages' ids, none for no messages. A document
    deleted is no longer among them: its attachments went with it."""
    if not branch:
        return {}
    found = await db.execute(
        select(Attachment.message_id, Attachment.position, Document)
        .join(Document, Document.id == Attachment.document_id)
        .where(
            Attachment.conversation_id == branch[0].conversation_id,
            Attachment.message_id.in_([message.id for message in branch]),
        )
    )
    brought: dict[uuid.UUID, list[Document]] = {}
    for message_id, _, document in sorted(found.all(), key=lambda row: row[1]):
        brought.setdefault(message_id, []).append(document)
    return brought


async def attached_in(db: AsyncSession, conversation_id: uuid.UUID, *, user_id: uuid.UUID) -> bool:
    """Whether the conversation `conversation_id`, the account `user_id`'s own, has a
    document attached to any of its messages, on any branch. One statement, by the
    conversation's id, holding nothing."""
    found = await db.scalar(
        select(Attachment.message_id)
        .join(Conversation, Conversation.id == Attachment.conversation_id)
        .where(Attachment.conversation_id == conversation_id, Conversation.user_id == user_id)
        .limit(1)
    )
    return found is not None


async def brought_in(db: AsyncSession, conversation_id: uuid.UUID) -> list[uuid.UUID]:
    """The ids of the documents the questions of the conversation `conversation_id`
    brought, on every branch, each once. One statement, by the attachments'
    conversation, holding nothing: what a conversation's delete may take with it
    (`let_go`), read before the conversation and its attachments go."""
    found = await db.scalars(
        select(Attachment.document_id)
        .where(Attachment.conversation_id == conversation_id)
        .distinct()
    )
    return list(found.all())


async def let_go(
    db: AsyncSession, document_ids: Sequence[uuid.UUID], *, user_id: uuid.UUID
) -> list[uuid.UUID]:
    """Delete, of the documents `document_ids` of the account `user_id`, those that no
    attachment names: once a conversation is deleted, the documents its questions
    brought (`brought_in`) that no other conversation holds. Their bytes and passages go
    with them. The ids deleted; nothing is sent for no ids.

    First their rows are taken, by their ids and the account's, in the order of their
    ids, `FOR UPDATE SKIP LOCKED`, by a statement of its own; then `delete_unattached`
    deletes, of those taken, the ones no attachment names, and so a document another
    conversation holds stays. Another account's is never taken, whatever an attachment
    names. A row another transaction holds is passed over, never waited for: a question
    attaching the document in another conversation, the document's own delete, or a job
    of its. Left unattached, it is the worker's job's (`clear_away`).

    Never a wait: by now the caller has deleted its conversation, and with it its
    attachments, and a document's own delete that holds the document's row waits for
    those attachments, its cascade's, so that a wait here would be a deadlock. The
    caller holds the conversation first, then documents, as `turns.ask` takes them."""
    if not document_ids:
        return []
    taken = await db.scalars(
        select(Document.id)
        .where(Document.id.in_(document_ids), Document.user_id == user_id)
        .order_by(Document.id)
        .with_for_update(skip_locked=True)
    )
    return await delete_unattached(db, list(taken.all()))


async def clear_away(
    db: AsyncSession, *, now: datetime, limit: int = CLEARED_A_RUN
) -> list[uuid.UUID]:
    """Delete a batch of the documents that no attachment names and that were uploaded
    `KEPT_UNSENT_FOR` before `now`, or earlier, any account's and in any state, with
    their bytes and passages: a file uploaded and never sent, a `failed` one nobody
    deleted, and one a conversation's delete passed over (`let_go`). Never one of no
    account, the installation's knowledge base's (ADR 0080). The ids deleted.

    `limit` at the most, the oldest first, then by their ids. The batch is taken by a
    statement of its own, which asks itself whether an attachment names a document, so
    that the limit counts only documents it may clear, and holds their rows
    `FOR UPDATE SKIP LOCKED`, skipping a row another transaction holds instead of waiting
    for it; then `delete_unattached` deletes them, asking again. Never the batch as a
    subquery of the delete: a plan that reads it again for each row goes past the limit.
    What is skipped or left is the next run's: any number of runs can go at once."""
    taken = await db.scalars(
        select(Document.id)
        .where(
            Document.uploaded_at <= now - KEPT_UNSENT_FOR,
            # An account's: the installation's knowledge base, of no account, goes only
            # with the next load (`actio.knowledge.base`), and no question brings it.
            Document.user_id.is_not(None),
            ~exists().where(Attachment.document_id == Document.id),
        )
        .order_by(Document.uploaded_at, Document.id)
        .limit(limit)
        .with_for_update(skip_locked=True, of=Document)
    )
    return await delete_unattached(db, list(taken.all()))


async def delete_unattached(db: AsyncSession, held: Sequence[uuid.UUID]) -> list[uuid.UUID]:
    """Delete, of the documents `held`, whose rows this transaction holds already, those
    that no attachment names, with their bytes and passages. The ids deleted; nothing is
    sent for no ids.

    A statement of its own, after the one that took the rows, which asks of each row
    itself whether an attachment names it: Postgres asks a statement's question as of
    that statement's start, and never again for a row that was only held meanwhile. Asked
    only in the statement that takes the rows, or in one that waits for them, it would
    miss an attachment that a question committed in that moment, and delete the document
    the question had just brought, its new attachment with it (ADR 0060, "Measured")."""
    if not held:
        return []
    deleted = await db.scalars(
        delete(Document)
        .where(Document.id.in_(held), ~exists().where(Attachment.document_id == Document.id))
        .returning(Document.id)
    )
    return list(deleted.all())
