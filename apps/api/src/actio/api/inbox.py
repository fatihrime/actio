"""Routes for the inbox: the chats of the installation's channels that asked for a person,
for whoever answers them (ADR 0086, ADR 0087).

- `GET /api/inbox`: those chats, the one that asked first before the others;
- `GET /api/inbox/{chat_id}`: what was said in one of them, its newest lines;
- `POST /api/inbox/{chat_id}/take-over`: take one over, so that the bot answers nothing
  in it;
- `POST /api/inbox/{chat_id}/lines`: answer in one you have taken over;
- `POST /api/inbox/{chat_id}/hand-back`: hand one back to the bot.

Each takes the session of an account whose plan includes the inbox (`InboxReader`), asked
at every request: 403 for any other, a guest among them. Such an account reads every such
chat, of every channel, and may take over any of them that nobody has; and no other chat:
one that never asked for a person, or hasn't since it was handed back, answers 404, as one
that doesn't exist does. Only the account that took a chat over answers in it, and any
account of the inbox hands it back. The rules are `actio.channels.handover`'s.

What is sent to a chat goes through the channel that runs in the app for it (`Channels`),
once, and never while a connection to the database is held: an answer is kept only once
the channel has taken it, and a take-over and a hand-back hold whether or not the chat
could be told of them.

No answer says a chat's id on its channel, which on WhatsApp is a person's phone number, a
person's name, the installation's account there, or another account's id. The log says who
read, took over, answered in and handed back which chat, by Actio's own ids, and never
what was said.
"""

import logging
import uuid
from datetime import datetime

from fastapi import APIRouter
from pydantic import field_validator

from actio.api.body import Body
from actio.api.dependencies import (
    NO_INBOX,
    NO_SESSION,
    Channels,
    Clock,
    Database,
    InboxReader,
    NewId,
    Now,
)
from actio.api.described import Described
from actio.api.problems import Problem
from actio.channels import handover, person
from actio.channels.handover import AskedChat, By, ChatLines, Line, ToTell
from actio.channels.models import Channel
from actio.channels.replies import (
    HANDED_BACK,
    PART_AT_MOST,
    TAKEN_OVER,
    NotSentError,
    Replies,
    units,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/inbox", tags=["inbox"], responses={**NO_SESSION, **NO_INBOX})

LISTED_AT_MOST = 100
"""How many chats the list says at the most, those that asked first."""

NO_SUCH_CHAT = "No chat with this id has asked for a person."
"""Why a chat isn't read, taken over, answered or handed back: none has the id, or the one
that has it never asked, or hasn't since it was handed back."""

TAKEN_BY_YOU = "You have taken this chat over already."
TAKEN_BY_ANOTHER = "Another account has taken this chat over."
"""Why a chat isn't taken over, or, the second, why it isn't answered in."""

TAKE_IT_FIRST = "Take this chat over before you answer in it."

NOT_TAKEN = "This chat isn't taken over."
"""Why a chat isn't handed back."""

NOT_CONNECTED = (
    "This chat's channel isn't connected to this installation now, so nothing can be sent to it."
)
"""Why a chat isn't taken over, or answered in: its channel is off, or runs with another
account of the installation's than the one the chat was held with."""

REFUSED = (
    "The channel refused the message, and it wasn't sent. On Telegram the person may have"
    " blocked the bot; on WhatsApp a message is taken only within 24 hours of the person's"
    " last one."
)
NOT_SENT_FOR_NOW = "The message couldn't be sent for now. Try again in a moment."

NOT_THERE = {
    "description": "No chat has this id, or it never asked for a person, or hasn't since it was"
    " handed back."
}
"""For the description of a route that takes a chat's id: its 404."""


class InboxChat(Described):
    """A chat that asked for a person."""

    id: uuid.UUID
    """The chat's id in this installation, which `GET /api/inbox/{chat_id}` reads it by,
    and not its id on its channel."""
    channel: Channel
    """The service the chat is on: `telegram` or `whatsapp`."""
    asked_at: datetime
    """When it first asked for a person, since it was last handed back where it ever was.
    It keeps this time when it asks again."""
    request: str | None
    """The beginning of what it wrote to ask then, 200 characters at the most. Empty for a
    chat that asked before requests were kept, and not since."""
    taken_at: datetime | None
    """When somebody took the chat over, since when the AI assistant answers nothing in
    it. Empty while nobody has it."""
    taken_by_you: bool
    """Whether it was you who took it over: only then can you answer in it. Anyone who may
    open the inbox can hand it back."""

    @classmethod
    def of(cls, chat: AskedChat, *, reader: uuid.UUID) -> "InboxChat":
        return cls(
            id=chat.id,
            channel=chat.channel,
            asked_at=chat.asked_at,
            request=chat.request,
            taken_at=chat.taken_at,
            taken_by_you=chat.taken_by == reader,
        )


class Inbox(Described):
    chats: list[InboxChat]
    """The chats that asked for a person, taken over or not, the one that asked first
    before the others, 100 at the most. One that was handed back is among them again once
    it asks again."""
    more: bool
    """Whether more chats asked than `chats` lists: they asked later than those."""


class InboxLine(Described):
    """What one side wrote in a chat."""

    at: datetime
    """When it was written, as this installation knows it: what the person wrote, when it
    came in, a question of several messages when the first of them did; the assistant's
    answer when it ended; and an answer of the installation's own people when it had been
    sent. The lines are in the order of these times."""
    by: By
    """`person` for whoever writes to the installation, `assistant` for the model that
    answers, and `staff` for one of the installation's own people, who had taken the chat
    over: which of them isn't said."""
    text: str
    """What was written, whole. The assistant's answer is in the Markdown its model wrote,
    without its reasoning."""

    @classmethod
    def of(cls, line: Line) -> "InboxLine":
        return cls(at=line.at, by=line.by, text=line.text)


class InboxChatLines(Described):
    """A chat that asked for a person, with what was said in it."""

    id: uuid.UUID
    """The chat's id in this installation, as `GET /api/inbox` says it."""
    channel: Channel
    """The service the chat is on: `telegram` or `whatsapp`."""
    asked_at: datetime
    """When it first asked for a person, as `GET /api/inbox` says it."""
    lines: list[InboxLine]
    """What was said, the chat's newest 200 lines at the most: its questions, their
    answers, its requests for a person, and what it and whoever took it over wrote
    meanwhile. What the installation itself says in a chat, such as the answer to a
    request for a person, isn't among them."""
    earlier: bool
    """Whether the chat has lines before those."""
    taken_at: datetime | None
    """When somebody took the chat over. Empty while nobody has it."""
    taken_by_you: bool
    """Whether it was you who took it over."""

    @classmethod
    def of(cls, chat: ChatLines, *, reader: uuid.UUID) -> "InboxChatLines":
        return cls(
            id=chat.id,
            channel=chat.channel,
            asked_at=chat.asked_at,
            lines=[InboxLine.of(line) for line in chat.lines],
            earlier=chat.earlier,
            taken_at=chat.taken_at,
            taken_by_you=chat.taken_by == reader,
        )


class TakenOver(Described):
    """A chat you have taken over."""

    taken_at: datetime
    """When you took it over."""
    told: bool
    """Whether the chat could be told that a person answers in it from now on. It is
    yours either way."""


class HandedBack(Described):
    """A chat that was handed back to the AI assistant."""

    told: bool
    """Whether the chat could be told that the assistant answers in it again. It is handed
    back either way."""


class InboxAnswer(Body):
    """What to answer in a chat you have taken over."""

    text: str
    """What to send, as one message of the chat's channel, as it is written: plain text,
    without the white space at its ends, of 4,096 UTF-16 code units at the most, in which
    an emoji is two or more."""

    @field_validator("text")
    @classmethod
    def _is_one_message(cls, text: str) -> str:
        text = text.strip()
        if not text:
            raise ValueError("an answer needs some text")
        if units(text) > PART_AT_MOST:
            raise ValueError(f"an answer has at most {PART_AT_MOST} UTF-16 code units")
        return text


@router.get("")
async def get_inbox(reader: InboxReader, db: Database) -> Inbox:
    """The chats of the installation's channels that asked for a person, the one that
    asked first before the others, for an account whose plan includes the inbox: every
    such chat, whoever's it is."""
    chats, more = await handover.asked_chats(db, at_most=LISTED_AT_MOST)
    return Inbox(chats=[InboxChat.of(chat, reader=reader.user_id) for chat in chats], more=more)


@router.get("/{chat_id}", responses={404: NOT_THERE})
async def get_inbox_chat(chat_id: uuid.UUID, reader: InboxReader, db: Database) -> InboxChatLines:
    """What was said in one of the chats that asked for a person, its newest lines, the
    request included. Reading it changes nothing in the chat, and tells the chat nothing."""
    found = await handover.lines_of(db, chat_id)
    if found is None:
        raise Problem(404, NO_SUCH_CHAT)
    logger.info("inbox: account %s read chat %s", reader.user_id, found.id)
    return InboxChatLines.of(found, reader=reader.user_id)


@router.post(
    "/{chat_id}/take-over",
    responses={
        404: NOT_THERE,
        409: {
            "description": "You have taken this chat over already, or another account has;"
            " or its channel isn't connected to this installation now. Nothing is changed."
        },
    },
)
async def take_chat_over(
    chat_id: uuid.UUID, reader: InboxReader, db: Database, channels: Channels, now: Now
) -> TakenOver:
    """Take over a chat that asked for a person, one that nobody has. From now on the AI
    assistant answers nothing in it: what the person writes is kept for the inbox, and you
    answer it with `POST /api/inbox/{chat_id}/lines`, until somebody hands the chat back.
    An answer the assistant was writing just then is still sent.

    The chat is told, once, in the language it asked in, that a person answers from here
    on. Where that can't be sent the chat is yours all the same, and `told` is false."""
    try:
        taken = await handover.take_over(db, chat_id, reader.user_id, now=now)
    except handover.NoSuchChatError:
        raise Problem(404, NO_SUCH_CHAT) from None
    except handover.AlreadyTakenError as error:
        raise Problem(409, TAKEN_BY_YOU if error.by_you else TAKEN_BY_ANOTHER) from None
    replies = channels.get((taken.place.channel, taken.place.account))
    if replies is None:
        raise Problem(409, NOT_CONNECTED)  # nothing is committed: nobody has taken it
    await db.commit()
    logger.info("inbox: account %s took chat %s over", reader.user_id, chat_id)
    # What waits to be answered is read again at once, and kept for whoever took the chat.
    replies.wake(chat_id)
    return TakenOver(taken_at=now, told=await _told(replies, chat_id, taken, TAKEN_OVER))


@router.post(
    "/{chat_id}/lines",
    status_code=201,
    responses={
        404: NOT_THERE,
        409: {
            "description": "Nobody has taken this chat over, or another account has; or its"
            " channel isn't connected to this installation now; or the channel refused the"
            " message, as Telegram does where the person blocked the bot, and WhatsApp once"
            " 24 hours have passed since the person's last message. Nothing is sent or kept."
        },
        503: {
            "description": "The message couldn't be sent for now, or the channel said to wait."
            " Nothing is kept: send it again in a moment."
        },
    },
)
async def answer_in_chat(
    chat_id: uuid.UUID,
    body: InboxAnswer,
    reader: InboxReader,
    db: Database,
    channels: Channels,
    clock: Clock,
    new_id: NewId,
) -> InboxLine:
    """Answer in a chat you have taken over: the text is sent to the person, as one
    message, once, and kept as a line of the chat only once its channel has taken it. The
    line is the answer. Asked twice, it is sent twice."""
    try:
        place = await handover.place_to_answer(db, chat_id, reader.user_id)
    except handover.NoSuchChatError:
        raise Problem(404, NO_SUCH_CHAT) from None
    except handover.NotTakenError:
        raise Problem(409, TAKE_IT_FIRST) from None
    except handover.TakenByAnotherError:
        raise Problem(409, TAKEN_BY_ANOTHER) from None
    replies = channels.get((place.channel, place.account))
    if replies is None:
        raise Problem(409, NOT_CONNECTED)
    # Ends the read: no connection to the database is held while the channel is asked,
    # which can take as long as a call of its is given.
    await db.commit()
    try:
        await replies.say(place.chat, body.text)
    except NotSentError as error:
        if error.why in ("refused", "undrawable"):
            raise Problem(409, REFUSED) from None
        raise Problem(503, NOT_SENT_FOR_NOW) from None
    line = await handover.keep_answer(
        db, chat_id, reader.user_id, body.text, line_id=new_id(), at=clock()
    )
    await db.commit()
    logger.info("inbox: account %s answered in chat %s", reader.user_id, chat_id)
    return InboxLine.of(line)


@router.post(
    "/{chat_id}/hand-back",
    responses={404: NOT_THERE, 409: {"description": "Nobody has taken this chat over."}},
)
async def hand_chat_back(
    chat_id: uuid.UUID, reader: InboxReader, db: Database, channels: Channels
) -> HandedBack:
    """Hand a chat that was taken over back to the AI assistant, whoever took it over. It
    answers the chat's next messages, in a new conversation: it isn't shown what the
    person and whoever answered them wrote meanwhile. The chat leaves the inbox, and is
    there again once it asks for a person again.

    The chat is told, once, in the language it had asked in. Where that can't be sent the
    chat is handed back all the same, and `told` is false."""
    try:
        handed = await handover.hand_back(db, chat_id)
    except handover.NoSuchChatError:
        raise Problem(404, NO_SUCH_CHAT) from None
    except handover.NotTakenError:
        raise Problem(409, NOT_TAKEN) from None
    await db.commit()
    logger.info("inbox: account %s handed chat %s back", reader.user_id, chat_id)
    replies = channels.get((handed.place.channel, handed.place.account))
    return HandedBack(told=await _told(replies, chat_id, handed, HANDED_BACK))


async def _told(
    replies: Replies | None,
    chat_id: uuid.UUID,
    to: ToTell,
    sentences: dict[person.Language, str],
) -> bool:
    """Tell the chat who answers in it from now on, the one of `sentences` in its
    language, once, through its channel's `replies`, or `None` where it isn't connected:
    whether it was sent. Where it wasn't, one line says so, by the chat's id of Actio's
    and the kind of the failure alone."""
    why = "not_connected"
    if replies is not None:
        try:
            await replies.say(to.place.chat, sentences[to.language])
        except NotSentError as error:
            why = error.why
        else:
            return True
    logger.warning("inbox: chat %s couldn't be told who answers in it now (%s)", chat_id, why)
    return False
