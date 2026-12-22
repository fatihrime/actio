"""The inbox, where a person of the installation finds the chats that asked for one, and
takes one over (ADR 0086, ADR 0087).

It reads those chats, the one that asked first before the others (`asked_chats`), and
what was said in one of them (`lines_of`). And it changes who has one: an account takes a
chat over (`take_over`), and what it answers in the chat, sent by its caller, is kept as a
line of it (`place_to_answer`, `keep_answer`), until an account hands the chat back
(`hand_back`). While a chat is taken the bot answers nothing in it, and what it writes is
kept as lines too, by `actio.channels.inbox`, whatever that name says: it takes messages
in, and keeps a request for a person.

A chat that never asked for a person is in neither read, and can't be taken over; and one
that was handed back is such a chat until it asks again.

What was said in a chat stands in two places: the messages of its guest's conversations,
which are its questions and their answers, and the chat's own lines, which no conversation
holds and no model is shown (`ChannelLine`): its requests for a person, what it wrote while
it was taken over, and what the installation's own people answered. Neither read gives a
chat's id on its channel, which on WhatsApp is a person's phone number, nor the
installation's account there: `Place` says the two, to whoever sends to the chat.

These functions read and change tables, never commit, read no clock and write nothing to
the log.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from operator import itemgetter
from typing import Any, Literal

from sqlalchemy import ScalarSelect, and_, cast, func, select, update
from sqlalchemy.dialects.postgresql import JSONPATH
from sqlalchemy.ext.asyncio import AsyncSession

from actio.channels import person
from actio.channels.models import Channel, ChannelChat, ChannelLine, ChannelMessage
from actio.channels.replies import PERSON_READ_AT_MOST, asks_for_a_person, words_of
from actio.chat.models import Conversation, Message
from actio.chat.parts import TextPart, from_stored

REQUEST_SHOWN_AT_MOST = 200
"""How many characters of a chat's request the list of chats says: enough to tell one
from another. Its lines have it whole."""

LINES_AT_MOST = 200
"""How many of a chat's lines are read, its newest."""

By = Literal["person", "assistant", "staff"]
"""Who wrote a line: whoever writes to the installation, its model, or one of its own
people."""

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
    """When it first asked, since it was last handed back."""
    request: str | None
    """The beginning of what it wrote to ask then, `REQUEST_SHOWN_AT_MOST` characters at
    the most: `None` for a chat that asked before requests were kept, and not since."""
    taken_at: datetime | None
    """When it was taken over: `None` while nobody has it."""
    taken_by: uuid.UUID | None
    """The account that took it over: `None` too where that was deleted since."""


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
    taken_at: datetime | None
    taken_by: uuid.UUID | None
    """As `AskedChat`'s."""


@dataclass(frozen=True, slots=True)
class Place:
    """Where a chat is, which a text is sent to it by, and no answer of the API's and no
    line of the log says."""

    channel: Channel
    account: str
    """The installation's account on the channel, which the chat is held with."""
    chat: str
    """The chat's id there."""


@dataclass(frozen=True, slots=True)
class ToTell:
    """A chat that was taken over, or handed back, and is to be told so."""

    place: Place
    language: person.Language
    """The language it asked for a person in, by the rules a request is recognised by:
    English where no request of its is kept."""


class NoSuchChatError(Exception):
    """No chat has the id, or the one that has it never asked for a person, or hasn't
    since it was handed back."""


class AlreadyTakenError(Exception):
    """The chat is taken over already."""

    def __init__(self, *, by_you: bool) -> None:
        super().__init__(by_you)
        self.by_you = by_you
        """Whether by the very account that asks."""


class NotTakenError(Exception):
    """Nobody has taken the chat over."""


class TakenByAnotherError(Exception):
    """Another account than the one that asks took the chat over."""


# --- Reading --------------------------------------------------------------------------


def _request(at_most: int) -> ScalarSelect[str]:
    """For a statement that reads `ChannelChat`: the first `at_most` characters of what a
    chat wrote to ask for a person, cut in the database, since a text on WhatsApp may have
    2,000,000. It is the earliest of the person's lines since the chat asked, whose time
    is the first request's own: an earlier line is of a request before the chat was last
    handed back, or was written while it was taken over then. Null where none is kept."""
    return (
        select(func.left(ChannelLine.text, at_most))
        .where(
            ChannelLine.chat_id == ChannelChat.id,
            ChannelLine.by == "person",
            ChannelLine.written_at >= ChannelChat.person_asked_at,
        )
        .order_by(ChannelLine.written_at, ChannelLine.id)
        .limit(1)
        .scalar_subquery()
    )


async def asked_chats(db: AsyncSession, *, at_most: int) -> tuple[list[AskedChat], bool]:
    """The chats that asked for a person, on every channel and of every account of the
    installation's there, the one that asked first before the others, the first `at_most`
    of them, taken over or not; and whether there are more. One statement, however many
    they are, which cuts each request itself."""
    found = (
        await db.execute(
            select(
                ChannelChat.id,
                ChannelChat.channel,
                ChannelChat.person_asked_at,
                _request(REQUEST_SHOWN_AT_MOST).label("request"),
                ChannelChat.taken_at,
                ChannelChat.taken_by,
            )
            .where(ChannelChat.person_asked_at.is_not(None))
            .order_by(ChannelChat.person_asked_at, ChannelChat.id)
            .limit(at_most + 1)
        )
    ).all()
    chats = [
        AskedChat(
            id=each.id,
            channel=each.channel,
            asked_at=each.person_asked_at,
            request=each.request,
            taken_at=each.taken_at,
            taken_by=each.taken_by,
        )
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
    that holds no words; and every line kept of the chat, the person's or the staff's. Of
    one moment, a kept line of the person's comes first, then a question, then an answer,
    then a line of the staff's, then the smaller id, so that the order is the same at
    every read.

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
            select(
                ChannelChat.channel,
                ChannelChat.person_asked_at,
                ChannelChat.user_id,
                ChannelChat.taken_at,
                ChannelChat.taken_by,
            ).where(ChannelChat.id == chat_id, ChannelChat.person_asked_at.is_not(None))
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
        select(ChannelLine.id, ChannelLine.by, ChannelLine.text, ChannelLine.written_at)
        .where(ChannelLine.chat_id == chat_id)
        .order_by(
            ChannelLine.written_at.desc(), (ChannelLine.by == "staff").desc(), ChannelLine.id.desc()
        )
        .limit(LINES_AT_MOST + 1)
    )
    # Each line after what it is ordered by: its time, its place among those of one time,
    # and its id.
    found = [
        (
            (each.written_at, 3 if each.by == "staff" else 0, each.id),
            Line(each.written_at, each.by, each.text),
        )
        for each in kept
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
        taken_at=chat.taken_at,
        taken_by=chat.taken_by,
    )


_PLACES: dict[str, tuple[int, By]] = {"user": (1, "person"), "assistant": (2, "assistant")}
"""For each role of a message, its place among the lines of one time, after a kept line of
the person's, 0, and before one of the staff's, 3, and who wrote it."""


def _text_of(parts: list[dict[str, Any]]) -> str:
    """The words of a message, by its parts as they are stored: its text alone, as an
    answer is sent."""
    return words_of(part.text for part in from_stored(parts) if isinstance(part, TextPart))


# --- Taking a chat over, answering in it, handing it back -------------------------------


async def take_over(
    db: AsyncSession, chat_id: uuid.UUID, account_id: uuid.UUID, *, now: datetime
) -> ToTell:
    """The account `account_id` takes the chat `chat_id` over at `now`: the bot answers
    nothing in it from its next read of the chat on. Raises `NoSuchChatError`, and
    `AlreadyTakenError` for a chat that is taken, by this account or another. Of two
    accounts that take one chat at once, the first has it: the row is held from the read
    to the end of the unit of work."""
    chat = await _held(db, chat_id)
    if chat.taken_at is not None:
        raise AlreadyTakenError(by_you=chat.taken_by == account_id)
    await db.execute(
        update(ChannelChat)
        .where(ChannelChat.id == chat_id)
        .values(taken_at=now, taken_by=account_id)
    )
    return _to_tell(chat)


async def place_to_answer(db: AsyncSession, chat_id: uuid.UUID, account_id: uuid.UUID) -> Place:
    """Where the chat `chat_id` is, for the account `account_id`, which has taken it over,
    to answer in it. Raises `NoSuchChatError`; `NotTakenError` for a chat nobody has taken
    over; and `TakenByAnotherError` for one that isn't this account's, one whose account
    was deleted among them. Nothing is held: the chat may be handed back while the answer
    is sent, which is kept all the same (`keep_answer`)."""
    chat = (
        await db.execute(
            select(
                ChannelChat.channel,
                ChannelChat.account,
                ChannelChat.external_id,
                ChannelChat.taken_at,
                ChannelChat.taken_by,
            ).where(ChannelChat.id == chat_id, ChannelChat.person_asked_at.is_not(None))
        )
    ).one_or_none()
    if chat is None:
        raise NoSuchChatError
    if chat.taken_at is None:
        raise NotTakenError
    if chat.taken_by != account_id:
        raise TakenByAnotherError
    return Place(chat.channel, chat.account, chat.external_id)


async def keep_answer(
    db: AsyncSession,
    chat_id: uuid.UUID,
    account_id: uuid.UUID,
    text: str,
    *,
    line_id: uuid.UUID,
    at: datetime,
) -> Line:
    """Keep `text`, what the account `account_id` answered in the chat `chat_id`, which
    was sent at `at`, as a line of the chat, the staff's: also where the chat was handed
    back since, or taken by another, since it was sent."""
    db.add(
        ChannelLine(
            id=line_id,
            chat_id=chat_id,
            by="staff",
            written_by=account_id,
            text=text,
            written_at=at,
        )
    )
    await db.flush()
    return Line(at, "staff", text)


async def hand_back(db: AsyncSession, chat_id: uuid.UUID) -> ToTell:
    """Hand the chat `chat_id` back to the bot, whichever account took it over: whoever
    did may be away, or gone. The chat has asked for nobody then, so that it is in the
    inbox no more until it asks again; and its next question starts a new conversation, as
    after `/new` (`inbox.let_go`), since its model was shown nothing of what the person
    and the staff wrote. All in one statement. Raises `NoSuchChatError`, and
    `NotTakenError` for a chat nobody has taken over."""
    chat = await _held(db, chat_id)
    if chat.taken_at is None:
        raise NotTakenError
    await db.execute(
        update(ChannelChat)
        .where(ChannelChat.id == chat_id)
        .values(taken_at=None, taken_by=None, person_asked_at=None, conversation_id=None)
    )
    return _to_tell(chat)


async def _held(db: AsyncSession, chat_id: uuid.UUID) -> Any:
    """The chat `chat_id`, which asked for a person: where it is, who has it, and its
    request, as much of it as the rules for one read, before anything of the row is
    changed. Its row is held until the unit of work ends. Raises `NoSuchChatError`."""
    chat = (
        await db.execute(
            select(
                ChannelChat.channel,
                ChannelChat.account,
                ChannelChat.external_id,
                ChannelChat.taken_at,
                ChannelChat.taken_by,
                _request(PERSON_READ_AT_MOST).label("request"),
            )
            .where(ChannelChat.id == chat_id, ChannelChat.person_asked_at.is_not(None))
            .with_for_update()
        )
    ).one_or_none()
    if chat is None:
        raise NoSuchChatError
    return chat


def _to_tell(chat: Any) -> ToTell:
    """Where `chat`, as `_held` read it, is, and the language it is told in: its
    request's, by the rules, and English where none is kept, or the rules find none."""
    language = None if chat.request is None else asks_for_a_person(chat.request)
    return ToTell(Place(chat.channel, chat.account, chat.external_id), language or "en")
