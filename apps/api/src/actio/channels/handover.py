"""What the inbox reads, where a person of the installation finds the chats that asked for
one (ADR 0086): those chats, the one that asked first before the others (`asked_chats`),
and what was said in one of them (`lines_of`).

It only reads: nothing of a chat is taken over, sent or changed by it. A chat that never
asked for a person is in neither read. Taking a message in, and keeping a request for a
person, are `actio.channels.inbox`'s, whatever its name says.

What was said in a chat stands in two places: the messages of its guest's conversations,
which are its questions and their answers, and the chat's own lines, its requests for a
person, which no conversation holds (`ChannelLine`). Neither read gives a chat's id on its
channel, which on WhatsApp is a person's phone number, nor the installation's account
there.

These functions read tables, never commit, read no clock and write nothing to the log.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from operator import itemgetter
from typing import Any, Literal

from sqlalchemy import and_, cast, func, select
from sqlalchemy.dialects.postgresql import JSONPATH
from sqlalchemy.ext.asyncio import AsyncSession

from actio.channels.models import Channel, ChannelChat, ChannelLine, ChannelMessage
from actio.channels.replies import words_of
from actio.chat.models import Conversation, Message
from actio.chat.parts import TextPart, from_stored

REQUEST_SHOWN_AT_MOST = 200
"""How many characters of a chat's request the list of chats says: enough to tell one
from another. Its lines have it whole."""

LINES_AT_MOST = 200
"""How many of a chat's lines are read, its newest."""

By = Literal["person", "assistant"]
"""Who wrote a line: whoever writes to the installation, or its model."""

SAYS_SOMETHING = (
    '$[*] ? (@.type == "text" && @.text like_regex "[^'
    r"\u0009-\u000D\u001C-\u0020\u0085\u00A0\u1680\u2000-\u200A\u2028\u2029\u202F\u205F\u3000"
    ']")'
)
"""Where a message's parts hold any words, as Postgres is asked it: a part of text with a
character that isn't white space, each of Python's own named, so that a message is read
exactly where `words_of` leaves something of it. A message without words that was read and
left out afterwards would have taken the place of an older one that has some."""


@dataclass(frozen=True, slots=True)
class AskedChat:
    """A chat that asked for a person, as the list of them says it."""

    id: uuid.UUID
    channel: Channel
    asked_at: datetime
    """When it first asked."""
    request: str | None
    """The beginning of its earliest line, `REQUEST_SHOWN_AT_MOST` characters at the most:
    `None` for a chat that has none, since it asked before they were kept."""


@dataclass(frozen=True, slots=True)
class Line:
    """What one side wrote in a chat."""

    at: datetime
    by: By
    text: str


@dataclass(frozen=True, slots=True)
class ChatLines:
    """What was said in a chat that asked for a person."""

    id: uuid.UUID
    channel: Channel
    asked_at: datetime
    lines: list[Line]
    """Its newest lines, `LINES_AT_MOST` at the most, in the order of their time."""
    earlier: bool
    """Whether it has lines before those."""


async def asked_chats(db: AsyncSession, *, at_most: int) -> tuple[list[AskedChat], bool]:
    """The chats that asked for a person, on every channel and of every account of the
    installation's there, the one that asked first before the others, the first `at_most`
    of them; and whether there are more. One statement, however many they are, which cuts
    each request itself: a text on WhatsApp may have 2,000,000 characters."""
    request = (
        select(func.left(ChannelLine.text, REQUEST_SHOWN_AT_MOST))
        .where(ChannelLine.chat_id == ChannelChat.id)
        .order_by(ChannelLine.written_at, ChannelLine.id)
        .limit(1)
        .scalar_subquery()
    )
    found = (
        await db.execute(
            select(
                ChannelChat.id,
                ChannelChat.channel,
                ChannelChat.person_asked_at,
                request.label("request"),
            )
            .where(ChannelChat.person_asked_at.is_not(None))
            .order_by(ChannelChat.person_asked_at, ChannelChat.id)
            .limit(at_most + 1)
        )
    ).all()
    chats = [
        AskedChat(each.id, each.channel, each.person_asked_at, each.request)
        for each in found[:at_most]
    ]
    return chats, len(found) > at_most


async def lines_of(db: AsyncSession, chat_id: uuid.UUID) -> ChatLines | None:
    """What was said in the chat `chat_id`: its newest `LINES_AT_MOST` lines, in the order
    of their time, and whether it has lines before them. `None` for an id no chat has, and
    for a chat that never asked for a person.

    Its lines are every message of every conversation of its guest's, those `/new` let go
    of among them, a question as the person's and an answer as the assistant's, by its
    text alone, joined as it is sent (`replies.words_of`), never its reasoning, and none
    that holds no words; and every line kept of the chat, the person's. Of one moment, a
    kept line comes first, then a question, then an answer, then the smaller id, so that
    the order is the same at every read.

    A question is dated by when its message came in, the first of its burst's
    (`ChannelMessage.received_at`, whose row has the question's id), as a kept line is,
    and never by when its turn began, which is the wait for the chat to fall quiet later
    at the least: a request for a person sent a second after a question would stand
    before it. An answer is dated by its own message, which is when it ended.

    The messages are one statement's and the kept lines another's, each the newest of its
    own table, one more than are given. Nothing is compared across the two: what is
    written between them is in this read or in the next, and no line of this one is wrong
    for it. So nothing is held still, as a conversation read with its turns is
    (`conversations.hold_still`)."""
    chat = (
        await db.execute(
            select(ChannelChat.channel, ChannelChat.person_asked_at, ChannelChat.user_id).where(
                ChannelChat.id == chat_id, ChannelChat.person_asked_at.is_not(None)
            )
        )
    ).one_or_none()
    if chat is None:
        return None
    # A question's own row of the chat's messages, which no answer has.
    came_in = and_(ChannelMessage.id == Message.id, ChannelMessage.chat_id == chat_id)
    at = func.coalesce(ChannelMessage.received_at, Message.created_at).label("at")
    messages = await db.execute(
        select(Message.id, Message.role, Message.parts, at)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .outerjoin(ChannelMessage, came_in)
        .where(
            Conversation.user_id == chat.user_id,
            func.jsonb_path_exists(Message.parts, cast(SAYS_SOMETHING, JSONPATH)),
        )
        .order_by(at.desc(), (Message.role == "assistant").desc(), Message.id.desc())
        .limit(LINES_AT_MOST + 1)
    )
    kept = await db.execute(
        select(ChannelLine.id, ChannelLine.text, ChannelLine.written_at)
        .where(ChannelLine.chat_id == chat_id)
        .order_by(ChannelLine.written_at.desc(), ChannelLine.id.desc())
        .limit(LINES_AT_MOST + 1)
    )
    # Each line after what it is ordered by: its time, its place among those of one time,
    # and its id.
    found = [
        ((each.written_at, 0, each.id), Line(each.written_at, "person", each.text)) for each in kept
    ]
    for each in messages:
        place, by = _PLACES[each.role]
        line = Line(each.at, by, _text_of(each.parts))
        found.append(((each.at, place, each.id), line))
    found.sort(key=itemgetter(0))
    lines = [line for _, line in found]
    return ChatLines(
        id=chat_id,
        channel=chat.channel,
        asked_at=chat.person_asked_at,
        lines=lines[-LINES_AT_MOST:],
        earlier=len(lines) > LINES_AT_MOST,
    )


_PLACES: dict[str, tuple[int, By]] = {"user": (1, "person"), "assistant": (2, "assistant")}
"""For each role of a message, its place among the lines of one time, after a kept line's,
0, and who wrote it."""


def _text_of(parts: list[dict[str, Any]]) -> str:
    """The words of a message, by its parts as they are stored: its text alone, as an
    answer is sent."""
    return words_of(part.text for part in from_stored(parts) if isinstance(part, TextPart))
