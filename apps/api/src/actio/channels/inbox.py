"""Taking a message in from a channel, and what is kept of it until it is answered.

A chat on a channel is a guest account of its own, on the guests' plan, made with the
chat's first message, without a session: nobody logs in to it (ADR 0077). Each message
of the chat moves its end `KEPT_FOR` ahead again, so that a chat that falls silent is
deleted by the guests' sweep that exists (`sessions.delete_expired`), with its
conversations and its rows, and nothing else has to delete it.

A message is taken in, in one transaction, before its channel is told it was had: the
chat found or made, its guest kept, and the message inserted once, whatever number of
times the channel delivers it (`take_in`). Its id is its question's message's id too.
It then waits, in the order it came in, until it is answered and settled
(`next_waiting`, `settle`).

A chat that asks for a person keeps when it first did (`person_asked`, ADR 0082), which
a later request leaves as it was; nothing reads it yet.

Of the guests' sweep: `take_in` holds the guest's row while it keeps it
(`sessions.keep_guest`), and the sweep takes its batch `FOR UPDATE SKIP LOCKED` and
deletes it in the same transaction. A sweep that holds the row first is waited for, and
then the guest, and its chat with it, are gone: the chat is made anew, with a new guest.
One that comes while the row is held skips it, and finds it kept for `KEPT_FOR` after.

These functions change rows but never commit, and take the time as `now`.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from actio.channels.models import Channel, ChannelChat, ChannelMessage
from actio.chat.models import Conversation, Message
from actio.core.text import in_words, storable
from actio.identity import sessions

KEPT_FOR = timedelta(days=30)
"""How long a chat's guest, and all it has, is kept after the chat's last message."""


def too_many_new(seconds: int) -> str:
    """What a person whose chat is new is told when the new guests' limit refuses it,
    `seconds` before it takes one again: nothing of the message is kept."""
    return f"Too many new people are writing right now. Try again in {in_words(seconds)}."


@dataclass(frozen=True, slots=True)
class Incoming:
    """A message as a channel delivered it, in no channel's own form."""

    chat: str
    """The chat's id on the channel."""
    message: str
    """The message's id there: one in its chat."""
    text: str | None
    """What was written, for a text: `None` for anything else, which can't be read."""


@dataclass(frozen=True, slots=True)
class Waiting:
    """A message that waits to be answered, with what answering it needs."""

    id: uuid.UUID
    """The message's id, and its question's."""
    chat_id: uuid.UUID
    chat: str
    """The chat's id on the channel, where the answer is sent."""
    message: str
    """The message's id on the channel, by which a channel may be told it is answered."""
    user_id: uuid.UUID
    """The guest the chat is."""
    text: str | None
    """What was written: `None` for a message that can't be read."""


class TooManyNewError(Exception):
    """A new chat was refused by the new guests' limit: nothing of it is kept."""

    def __init__(self, wait: timedelta) -> None:
        super().__init__(wait)
        self.wait = wait
        """How long until the limit takes one again."""


type Admits = Callable[[], Awaitable[None]]
"""What counts a new chat against the new guests' limit, and raises `TooManyNewError`
past it."""


async def take_in(
    db: AsyncSession,
    incoming: Incoming,
    *,
    channel: Channel,
    account: str,
    now: datetime,
    new_id: Callable[[], uuid.UUID],
    admits: Admits,
) -> uuid.UUID:
    """Keep `incoming`, a message to the installation's `account` on `channel`, as a
    message of its chat that waits, unless it was kept already: the chat's id.

    A chat that is known has its guest kept for `KEPT_FOR` from `now`. One that isn't,
    or whose guest the sweep took meanwhile, is made, with a new guest, once `admits`
    has counted it. A message whose text is nothing but white space can't be read, as
    one without text."""
    known = (
        await db.execute(
            select(ChannelChat.id, ChannelChat.user_id).where(
                ChannelChat.channel == channel,
                ChannelChat.account == account,
                ChannelChat.external_id == incoming.chat,
            )
        )
    ).one_or_none()
    if known is not None and await sessions.keep_guest(db, known.user_id, until=now + KEPT_FOR):
        chat_id: uuid.UUID = known.id
    else:
        await admits()
        guest = await sessions.new_guest(db, now=now, expires_at=now + KEPT_FOR)
        chat_id = new_id()
        await db.execute(
            insert(ChannelChat).values(
                id=chat_id,
                channel=channel,
                account=account,
                external_id=incoming.chat,
                user_id=guest.id,
                created_at=now,
            )
        )
    readable = incoming.text is not None and bool(incoming.text.strip())
    await db.execute(
        insert(ChannelMessage)
        .values(
            id=new_id(),
            chat_id=chat_id,
            external_id=incoming.message,
            kind="text" if readable else "unreadable",
            text=storable(incoming.text) if readable and incoming.text is not None else None,
            received_at=now,
        )
        # Delivered again: kept once.
        .on_conflict_do_nothing(index_elements=[ChannelMessage.chat_id, ChannelMessage.external_id])
    )
    return chat_id


async def waiting_chats(db: AsyncSession, *, channel: Channel, account: str) -> list[uuid.UUID]:
    """The chats of `account` on `channel` that have a message waiting, each once."""
    found = await db.scalars(
        select(ChannelChat.id)
        .where(
            ChannelChat.channel == channel,
            ChannelChat.account == account,
            select(ChannelMessage.id)
            .where(ChannelMessage.chat_id == ChannelChat.id, ChannelMessage.settled_at.is_(None))
            .exists(),
        )
        .order_by(ChannelChat.id)
    )
    return list(found)


async def next_waiting(db: AsyncSession, chat_id: uuid.UUID) -> Waiting | None:
    """The chat's first message that waits, by the order they came in: `None` when none
    does."""
    found = (
        await db.execute(
            select(
                ChannelMessage.id,
                ChannelMessage.text,
                ChannelMessage.external_id.label("message"),
                ChannelChat.external_id.label("chat"),
                ChannelChat.user_id,
            )
            .join(ChannelChat, ChannelChat.id == ChannelMessage.chat_id)
            .where(ChannelMessage.chat_id == chat_id, ChannelMessage.settled_at.is_(None))
            .order_by(ChannelMessage.arrival)
            .limit(1)
        )
    ).one_or_none()
    if found is None:
        return None
    return Waiting(found.id, chat_id, found.chat, found.message, found.user_id, found.text)


async def settle(db: AsyncSession, message_id: uuid.UUID, *, now: datetime) -> None:
    """The message is answered, or let go of: it waits no longer, and keeps no text."""
    await db.execute(
        update(ChannelMessage)
        .where(ChannelMessage.id == message_id, ChannelMessage.settled_at.is_(None))
        .values(settled_at=now, text=None)
    )


async def conversation_of(db: AsyncSession, chat_id: uuid.UUID) -> uuid.UUID | None:
    """The conversation the chat's next question goes to: `None` for a new one."""
    found: uuid.UUID | None = await db.scalar(
        select(ChannelChat.conversation_id).where(ChannelChat.id == chat_id)
    )
    return found


async def hold_on_to(db: AsyncSession, chat_id: uuid.UUID, conversation_id: uuid.UUID) -> None:
    """The chat's next questions go to `conversation_id`."""
    await db.execute(
        update(ChannelChat).where(ChannelChat.id == chat_id).values(conversation_id=conversation_id)
    )


async def let_go(db: AsyncSession, chat_id: uuid.UUID) -> None:
    """The chat's next question starts a new conversation. The one before is kept, as
    long as its guest is."""
    await db.execute(
        update(ChannelChat).where(ChannelChat.id == chat_id).values(conversation_id=None)
    )


async def person_asked(db: AsyncSession, chat_id: uuid.UUID, *, now: datetime) -> None:
    """The chat asked for a person, at `now`: kept as the time it first did, so that a
    later request keeps the first's."""
    await db.execute(
        update(ChannelChat)
        .where(ChannelChat.id == chat_id, ChannelChat.person_asked_at.is_(None))
        .values(person_asked_at=now)
    )


async def follows(db: AsyncSession, conversation_id: uuid.UUID) -> uuid.UUID | None:
    """The message a new question of the conversation follows: the answer its shown
    branch ends at; or, where it ends at a question that got no answer, that question's
    parent, so that the new one takes its place. `None` for a conversation with no
    message, and for one whose first question got no answer."""
    leaf = await db.scalar(
        select(Conversation.current_leaf_id).where(Conversation.id == conversation_id)
    )
    if leaf is None:
        return None
    last = (
        await db.execute(select(Message.role, Message.parent_id).where(Message.id == leaf))
    ).one_or_none()
    if last is None:
        return None
    if last.role == "assistant":
        return leaf
    parent: uuid.UUID | None = last.parent_id
    return parent
