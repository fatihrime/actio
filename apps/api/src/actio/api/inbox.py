"""Routes for the inbox: the chats of the installation's channels that asked for a person,
for whoever answers them (ADR 0086).

- `GET /api/inbox`: those chats, the one that asked first before the others;
- `GET /api/inbox/{chat_id}`: what was said in one of them, its newest lines.

Each takes the session of an account whose plan includes the inbox (`InboxReader`), asked
at every request: 403 for any other, a guest among them. Such an account reads every such
chat, of every channel, and no other chat: one that never asked for a person answers 404,
as one that doesn't exist does. Both only read, `actio.channels.handover`'s two reads, and
neither says a chat's id on its channel, which on WhatsApp is a person's phone number, a
person's name, or the installation's account there. The log says who read which chat, by
Actio's own ids, and never what was said.
"""

import logging
import uuid
from datetime import datetime

from fastapi import APIRouter

from actio.api.dependencies import NO_INBOX, NO_SESSION, Database, InboxReader
from actio.api.described import Described
from actio.api.problems import Problem
from actio.channels import handover
from actio.channels.handover import AskedChat, By, ChatLines, Line
from actio.channels.models import Channel

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/inbox", tags=["inbox"], responses={**NO_SESSION, **NO_INBOX})

LISTED_AT_MOST = 100
"""How many chats the list says at the most, those that asked first."""

NO_SUCH_CHAT = "No chat with this id has asked for a person."
"""Why a chat isn't read: none has the id, or the one that has it never asked."""


class InboxChat(Described):
    """A chat that asked for a person."""

    id: uuid.UUID
    """The chat's id in this installation, which `GET /api/inbox/{chat_id}` reads it by,
    and not its id on its channel."""
    channel: Channel
    """The service the chat is on: `telegram` or `whatsapp`."""
    asked_at: datetime
    """When it first asked for a person. It keeps this time when it asks again."""
    request: str | None
    """The beginning of what it wrote to ask, 200 characters at the most: of the first
    request that was kept. Empty for a chat that asked before requests were kept, and not
    since."""

    @classmethod
    def of(cls, chat: AskedChat) -> "InboxChat":
        return cls(id=chat.id, channel=chat.channel, asked_at=chat.asked_at, request=chat.request)


class Inbox(Described):
    chats: list[InboxChat]
    """The chats that asked for a person, the one that asked first before the others, 100
    at the most."""
    more: bool
    """Whether more chats asked than `chats` lists: they asked later than those."""


class InboxLine(Described):
    """What one side wrote in a chat."""

    at: datetime
    """When it was written, as this installation knows it: a question, and a request for
    a person, when it came in, a question of several messages when the first of them did;
    and an answer when it ended. The lines are in the order of these times."""
    by: By
    """`person` for whoever writes to the installation, `assistant` for the model that
    answers."""
    text: str
    """What was written, whole. An answer is in the Markdown its model wrote, without its
    reasoning."""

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
    """When it first asked for a person."""
    lines: list[InboxLine]
    """What was said, the chat's newest 200 lines at the most: its questions, their
    answers and its requests for a person. What the installation itself says in a chat,
    such as the answer to a request for a person, isn't among them."""
    earlier: bool
    """Whether the chat has lines before those."""

    @classmethod
    def of(cls, chat: ChatLines) -> "InboxChatLines":
        return cls(
            id=chat.id,
            channel=chat.channel,
            asked_at=chat.asked_at,
            lines=[InboxLine.of(line) for line in chat.lines],
            earlier=chat.earlier,
        )


@router.get("")
async def get_inbox(_: InboxReader, db: Database) -> Inbox:
    """The chats of the installation's channels that asked for a person, the one that
    asked first before the others, for an account whose plan includes the inbox: every
    such chat, whoever's it is."""
    chats, more = await handover.asked_chats(db, at_most=LISTED_AT_MOST)
    return Inbox(chats=[InboxChat.of(chat) for chat in chats], more=more)


@router.get(
    "/{chat_id}",
    responses={404: {"description": "No chat has this id, or it never asked for a person."}},
)
async def get_inbox_chat(chat_id: uuid.UUID, reader: InboxReader, db: Database) -> InboxChatLines:
    """What was said in one of the chats that asked for a person, its newest lines, the
    request included. Reading it changes nothing in the chat, and tells the chat nothing."""
    found = await handover.lines_of(db, chat_id)
    if found is None:
        raise Problem(404, NO_SUCH_CHAT)
    logger.info("inbox: account %s read chat %s", reader.user_id, found.id)
    return InboxChatLines.of(found)
