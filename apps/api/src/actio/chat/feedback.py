"""What is said of an answer: that it was good, or bad (ADR 0100).

Whoever has the conversation says it, a guest too, of any answer in it, on whatever branch,
shown or not. One row an answer (`Feedback`): a second opinion takes the first one's place,
and taking it back deletes the row. Nothing in the product goes by it: a conversation's
read says it again, and an installation reads its database.

A row names its answer and its conversation, and no account. So a guest's feedback is the
account's once its conversations are (`conversations.move_all`), and goes with them.

These functions never commit, and the one that writes takes the time as `now`.
"""

import uuid
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from actio.chat.models import Conversation, Feedback, Message, Rating


class NoSuchAnswerError(Exception):
    """The conversation has no answer with this id: no message of it has it, or a question
    does. An answer that is still being written is no message yet."""


async def keep(
    db: AsyncSession,
    conversation: Conversation,
    answer_id: uuid.UUID,
    rating: Rating | None,
    *,
    now: datetime,
) -> None:
    """Keep `rating` as what is said of the answer `answer_id` of `conversation`, in the
    place of whatever was said of it before, dated `now`. `None` takes that back, and
    changes nothing where nothing was said. Raises `NoSuchAnswerError`.

    The answer's row is held `FOR KEY SHARE` from the look on, as a document's is where a
    question brings it (`attachments.attach`). A conversation deleted meanwhile takes its
    messages with it: the look waits for a delete under way, and then finds no answer, and
    a delete that comes after it waits for this transaction. Looked at without holding it,
    the answer could go before its row is written, whose foreign key then fails."""
    held = await db.scalar(
        select(Message.id)
        .where(
            Message.conversation_id == conversation.id,
            Message.id == answer_id,
            Message.role == "assistant",
        )
        .with_for_update(read=True, key_share=True)
    )
    if held is None:
        raise NoSuchAnswerError
    if rating is None:
        await db.execute(delete(Feedback).where(Feedback.message_id == answer_id))
        return
    said = insert(Feedback).values(
        conversation_id=conversation.id, message_id=answer_id, rating=rating, given_at=now
    )
    await db.execute(
        said.on_conflict_do_update(
            index_elements=[Feedback.message_id],
            set_={"rating": said.excluded.rating, "given_at": said.excluded.given_at},
        )
    )


async def said_of(db: AsyncSession, answers: list[uuid.UUID]) -> dict[uuid.UUID, Rating]:
    """What was said of each of these answers, by the answer's id: one that nothing was
    said of isn't among them. One statement, however many there are, by the table's key
    alone: whose the answers are is their reader's to have asked, as a conversation's read
    has, which hands this the answers of its own branch."""
    found = await db.execute(
        select(Feedback.message_id, Feedback.rating).where(Feedback.message_id.in_(answers))
    )
    return {said.message_id: said.rating for said in found}
