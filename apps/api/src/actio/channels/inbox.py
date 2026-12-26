"""Taking a message in from a channel, and what is kept of it until it is answered.

A chat on a channel is a guest account of its own, on the guests' plan, made with the
chat's first message, without a session: nobody logs in to it (ADR 0077). Each message
of the chat moves its end `KEPT_FOR` ahead again, so that a chat that falls silent is
deleted by the guests' sweep that exists (`sessions.delete_expired`), with its
conversations and its rows, and nothing else has to delete it.

A message is taken in, in one transaction, before its channel is told it was had: the
chat found or made, its guest kept, and the message inserted once, whatever number of
times the channel delivers it (`take_in`). Its id is its question's message's id too,
where it is the first of a burst answered as one (ADR 0085), or alone. It then waits, in
the order it came in, until it is settled (`waiting_messages`, `settle`): once its answer
was sent, or, where the question of a message before it holds its text, with that
question's turn.

A chat that asks for a person keeps when it first did (`person_asked`, ADR 0082), which
a later request leaves as it was, and each request whole, as a line of the chat, since no
question holds its text once it is settled. While a person of the installation has taken
the chat over, every text it writes is kept so, and settled, unanswered
(`keep_if_taken`, ADR 0087). The inbox reads the mark and the lines, and is where a chat
is taken over and handed back (`actio.channels.handover`, ADR 0086). What a request is
answered with goes by whether any account may open it (`somebody_may_take_over`, ADR
0090).

Of the guests' sweep: `take_in` holds the guest's row while it keeps it
(`sessions.keep_guest`), and the sweep takes its batch `FOR UPDATE SKIP LOCKED` and
deletes it in the same transaction. A sweep that holds the row first is waited for, and
then the guest, and its chat with it, are gone: the chat is made anew, with a new guest.
One that comes while the row is held skips it, and finds it kept for `KEPT_FOR` after.

These functions change rows but never commit, and take the time as `now`, or with the
messages they are given.
"""

import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import not_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from actio.channels.models import Channel, ChannelChat, ChannelLine, ChannelMessage
from actio.chat.models import Conversation, Message
from actio.core.text import in_words, storable
from actio.identity import sessions
from actio.identity.models import User
from actio.usage.plans import Plans

KEPT_FOR = timedelta(days=30)
"""How long a chat's guest, and all it has, is kept after the chat's last message."""


def too_many_new(seconds: int) -> str:
    """What a person whose chat is new is told when the new chats' limit refuses it,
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
    """The message's id, and its question's, where it is the first of its burst."""
    chat_id: uuid.UUID
    chat: str
    """The chat's id on the channel, where the answer is sent."""
    message: str
    """The message's id on the channel, by which a channel may be told it is answered."""
    user_id: uuid.UUID
    """The guest the chat is."""
    text: str | None
    """What was written: `None` for a message that can't be read."""
    received_at: datetime
    """When it was taken in, by the clock its chat's task is given too: how long its chat
    has been quiet goes by it."""


class TooManyNewError(Exception):
    """A new chat was refused by the new chats' limit: nothing of it is kept."""

    def __init__(self, wait: timedelta) -> None:
        super().__init__(wait)
        self.wait = wait
        """How long until the limit takes one again."""


type Admits = Callable[[], Awaitable[None]]
"""What counts a new chat against the new chats' limit, and raises `TooManyNewError`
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


async def waiting_messages(db: AsyncSession, chat_id: uuid.UUID, *, at_most: int) -> list[Waiting]:
    """The chat's messages that wait, in the order they came in, the first `at_most` of
    them: none when none does."""
    found = await db.execute(
        select(
            ChannelMessage.id,
            ChannelMessage.text,
            ChannelMessage.received_at,
            ChannelMessage.external_id.label("message"),
            ChannelChat.external_id.label("chat"),
            ChannelChat.user_id,
        )
        .join(ChannelChat, ChannelChat.id == ChannelMessage.chat_id)
        .where(ChannelMessage.chat_id == chat_id, ChannelMessage.settled_at.is_(None))
        .order_by(ChannelMessage.arrival)
        .limit(at_most)
    )
    return [
        Waiting(
            each.id, chat_id, each.chat, each.message, each.user_id, each.text, each.received_at
        )
        for each in found
    ]


async def settle(db: AsyncSession, message_ids: Sequence[uuid.UUID], *, now: datetime) -> None:
    """The messages are answered, let go of, or part of a question that holds their text:
    they wait no longer, and keep no text. All in one statement."""
    await db.execute(
        update(ChannelMessage)
        .where(ChannelMessage.id.in_(message_ids), ChannelMessage.settled_at.is_(None))
        .values(settled_at=now, text=None)
    )


async def conversation_of(db: AsyncSession, chat_id: uuid.UUID) -> uuid.UUID | None:
    """The conversation the chat's next question goes to: `None` for a new one."""
    found: uuid.UUID | None = await db.scalar(
        select(ChannelChat.conversation_id).where(ChannelChat.id == chat_id)
    )
    return found


async def hold_on_to(
    db: AsyncSession, chat_id: uuid.UUID, conversation_id: uuid.UUID, *, held: uuid.UUID | None
) -> None:
    """The chat's next questions go to `conversation_id`, where the chat still holds
    `held`, the conversation, or none, that was read for the question now begun
    (`conversation_of`). Where it holds another, the chat was handed back while that
    question was begun, which let go of its conversation (`handover.hand_back`): it is
    left with none, so that its next question starts a new one, as the chat was told
    (ADR 0087)."""
    await db.execute(
        update(ChannelChat)
        .where(ChannelChat.id == chat_id, ChannelChat.conversation_id.is_not_distinct_from(held))
        .values(conversation_id=conversation_id)
    )


async def let_go(db: AsyncSession, chat_id: uuid.UUID) -> None:
    """The chat's next question starts a new conversation. The one before is kept, as
    long as its guest is."""
    await db.execute(
        update(ChannelChat).where(ChannelChat.id == chat_id).values(conversation_id=None)
    )


async def person_asked(db: AsyncSession, requests: Sequence[Waiting]) -> None:
    """A chat asked for a person, in each of `requests`, its messages in the order they
    came in: when the first of them was taken in, which may be a while before it is
    answered (ADR 0085), is kept as the time the chat first did, unless it has one, so
    that a later request keeps the first's; and each is kept as a line of the chat, its
    text whole, once, however often it is answered (ADR 0086)."""
    first = requests[0]
    await db.execute(
        update(ChannelChat)
        .where(ChannelChat.id == first.chat_id, ChannelChat.person_asked_at.is_(None))
        .values(person_asked_at=first.received_at)
    )
    await _keep_as_lines(db, requests)


async def somebody_may_take_over(db: AsyncSession, plans: Plans) -> bool:
    """Whether an account exists that may open the inbox, where a chat that asked for a
    person is taken over: what a request is answered with goes by it (ADR 0090). By the
    plan each account is on, as `Plans.plan_for` says it, the one of its own or the
    accounts', so exactly as the inbox's routes let one in; and never by a guest,
    whatever the guests' plan says. It says nothing of whether anybody looks there.

    One statement, which gives each plan of an account's own once, and that some have
    none. It reads past every guest's row, with no index for it: a request is rare."""
    own_plans = await db.scalars(select(User.plan).where(not_(User.is_guest)).distinct())
    return any(plans.plan_for(is_guest=False, own_plan=own_plan).inbox for own_plan in own_plans)


async def keep_if_taken(db: AsyncSession, texts: Sequence[Waiting], *, now: datetime) -> bool:
    """Where the chat of `texts`, waiting messages of one chat that each hold a text, is
    taken over by a person of the installation: each kept as a line of the chat, its text
    whole, for whoever took it, and settled, so that nothing answers it (ADR 0087).
    Whether it was: `False` where nobody has the chat, or it is gone, and nothing is
    changed.

    One that was asked already, whose answer never reached the chat, a stop of the process
    or a channel that was away between, is its question's message, under its own id, in a
    conversation the chat's lines are read with: it is settled, and kept as no line, where
    it would stand twice.

    The chat's row is held until the unit of work ends, so that a take-over and a
    hand-back, each a change of that row, come wholly before this or wholly after it."""
    taken_at = await db.scalar(
        select(ChannelChat.taken_at).where(ChannelChat.id == texts[0].chat_id).with_for_update()
    )
    if taken_at is None:
        return False
    ids = [message.id for message in texts]
    asked = set(await db.scalars(select(Message.id).where(Message.id.in_(ids))))
    lines = [message for message in texts if message.id not in asked]
    if lines:
        await _keep_as_lines(db, lines)
    await settle(db, ids, now=now)
    return True


async def _keep_as_lines(db: AsyncSession, texts: Sequence[Waiting]) -> None:
    """Each of `texts`, messages that hold a text, as a line of its chat, the person's,
    by when it was taken in: once, however often it is kept."""
    await db.execute(
        insert(ChannelLine)
        .values(
            [
                {
                    "id": message.id,
                    "chat_id": message.chat_id,
                    "by": "person",
                    "text": message.text,
                    "written_at": message.received_at,
                }
                for message in texts
            ]
        )
        # Answered again, after a crash before it was settled, or a send that failed.
        .on_conflict_do_nothing(index_elements=[ChannelLine.id])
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
