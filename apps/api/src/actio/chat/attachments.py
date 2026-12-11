"""Documents a question brings, and those a turn answers from (ADR 0058).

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

These functions never commit.
"""

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from actio.chat.models import Attachment, Conversation, Message
from actio.knowledge import search
from actio.knowledge.models import Document, State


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
