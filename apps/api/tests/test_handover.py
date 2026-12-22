"""What the inbox reads (`actio.channels.handover`), against a real Postgres and without an
app: the chats that asked for a person, and what was said in one of them. What a chat's
messages leave in the tables, and who may read it, is in `test_inbox_api.py`."""

import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any

import pytest
from apps.api.tests.test_channels import NOON, admitted
from sqlalchemy import event, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncSession

from actio.channels import handover, inbox
from actio.channels.handover import LINES_AT_MOST, REQUEST_SHOWN_AT_MOST, AskedChat, Line
from actio.channels.inbox import Incoming, Waiting
from actio.channels.models import Channel, ChannelChat
from actio.chat import conversations
from actio.chat.models import Message, Role
from actio.chat.parts import Part, ReasoningPart, TextPart, to_stored
from actio.core.ids import new_id

pytestmark = pytest.mark.anyio

BOT = "7421936508"
ANOTHER_BOT = "7421936599"
NUMBER = "730042118865523"


def after(**time: float) -> datetime:
    """A moment after noon."""
    return NOON + timedelta(**time)


async def a_chat(
    db: AsyncSession, external_id: str, *, channel: Channel = "telegram", account: str = BOT
) -> uuid.UUID:
    """A chat with a guest of its own, made by its first message, which is settled: what
    it wrote is what a test says of it. Committed. Its id."""
    chat_id = await inbox.take_in(
        db,
        Incoming(chat=external_id, message="1", text="Hello"),
        channel=channel,
        account=account,
        now=NOON,
        new_id=new_id,
        admits=admitted,
    )
    [first] = await inbox.waiting_messages(db, chat_id, at_most=1)
    await inbox.settle(db, [first.id], now=NOON)
    await db.commit()
    return chat_id


async def asked(
    db: AsyncSession,
    chat_id: uuid.UUID,
    at: datetime,
    *said: str,
    ids: Iterator[uuid.UUID] | None = None,
) -> None:
    """The chat asked for a person at `at`, in messages of one moment, `said`, kept as
    `replies` keeps them, under `ids` or ids of their own. Committed."""
    requests = [
        Waiting(
            id=new_id() if ids is None else next(ids),
            chat_id=chat_id,
            chat="a chat",
            message="a message",
            user_id=new_id(),
            text=text,
            received_at=at,
        )
        for text in said
    ]
    await inbox.person_asked(db, requests)
    await db.commit()


async def asked_before_requests_were_kept(
    db: AsyncSession, chat_id: uuid.UUID, at: datetime
) -> None:
    """The chat asked at `at`, and kept that alone, as migration 0028 had it."""
    await db.execute(
        update(ChannelChat).where(ChannelChat.id == chat_id).values(person_asked_at=at)
    )
    await db.commit()


async def a_conversation(db: AsyncSession, chat_id: uuid.UUID) -> uuid.UUID:
    """A conversation of the chat's guest, as its question after `/new` makes one."""
    user_id = await db.scalar(select(ChannelChat.user_id).where(ChannelChat.id == chat_id))
    assert user_id is not None
    conversation = await conversations.create(db, new_id(), user_id=user_id, now=NOON)
    await db.commit()
    return conversation.id


def a_message(
    conversation_id: uuid.UUID,
    role: Role,
    at: datetime,
    *parts: str | Part,
    message_id: uuid.UUID | None = None,
) -> Message:
    """A message of the conversation, a `str` a part of text."""
    return Message(
        id=message_id or new_id(),
        conversation_id=conversation_id,
        parent_id=None,
        role=role,
        parts=to_stored([TextPart(text=each) if isinstance(each, str) else each for each in parts]),
        created_at=at,
    )


@contextmanager
def statements() -> Iterator[list[str]]:
    """The statements every connection is asked while the block runs, but those that begin
    or end a transaction."""
    asked_of_it: list[str] = []

    def noted(*given: Any) -> None:
        asked_of_it.append(given[2])

    event.listen(Engine, "before_cursor_execute", noted)
    try:
        yield asked_of_it
    finally:
        event.remove(Engine, "before_cursor_execute", noted)


# --- The chats that asked -------------------------------------------------------------


async def test_the_chats_that_asked_are_listed_by_when_they_first_asked_whoever_they_wrote_to(
    db: AsyncSession,
) -> None:
    """Of both channels, and of two of the installation's bots; the one that asked first
    before the others, whenever each was made or asked again; never one that didn't
    ask."""
    late = await a_chat(db, "1")
    first = await a_chat(db, "15550142273", channel="whatsapp", account=NUMBER)
    never = await a_chat(db, "2")
    second = await a_chat(db, "1", account=ANOTHER_BOT)
    await asked(db, late, after(hours=2), "Get me a human")
    await asked(db, second, after(hours=1), "I need a real person")
    await asked(db, first, NOON, "temsilci lütfen")
    await asked(db, first, after(hours=3), "Get me a human")

    chats, more = await handover.asked_chats(db, at_most=10)

    assert chats == [
        AskedChat(first, "whatsapp", NOON, "temsilci lütfen"),
        AskedChat(second, "telegram", after(hours=1), "I need a real person"),
        AskedChat(late, "telegram", after(hours=2), "Get me a human"),
    ]
    assert never not in [chat.id for chat in chats]
    assert not more


async def test_chats_that_asked_at_one_moment_are_in_the_order_of_their_ids(
    db: AsyncSession,
) -> None:
    asking = [await a_chat(db, str(n)) for n in range(4)]
    for chat_id in reversed(asking):
        await asked(db, chat_id, NOON, "Get me a human")

    chats, _ = await handover.asked_chats(db, at_most=10)

    assert [chat.id for chat in chats] == sorted(asking)


async def test_a_chats_request_is_its_earliest_line_cut_between_two_characters(
    db: AsyncSession,
) -> None:
    """The first 200 characters of it, an emoji one of them, as the last is here; and
    none for a chat that asked before requests were kept, until it asks again."""
    long = "Get me a human" + "." * 185 + "🚲" + " My brakes squeak."
    assert len(long[:REQUEST_SHOWN_AT_MOST].encode("utf-16-le")) // 2 == 201
    chat_id = await a_chat(db, "1")
    await asked(db, chat_id, after(hours=1), "I need a real person")
    await asked(db, chat_id, NOON, long)
    older = await a_chat(db, "2")
    await asked_before_requests_were_kept(db, older, after(days=-1))

    before, _ = await handover.asked_chats(db, at_most=10)
    await asked(db, older, after(hours=2), "temsilci lütfen")
    since, _ = await handover.asked_chats(db, at_most=10)

    cut = "Get me a human" + "." * 185 + "🚲"
    assert [(chat.id, chat.request) for chat in before] == [(older, None), (chat_id, cut)]
    assert [(chat.id, chat.request) for chat in since] == [
        (older, "temsilci lütfen"),
        (chat_id, cut),
    ]
    assert since[0].asked_at == after(days=-1)


async def test_no_more_chats_are_listed_than_are_asked_for_and_whether_there_are_more_is_said(
    db: AsyncSession,
) -> None:
    """Those that asked first; and with one statement, however many there are."""
    asking = [await a_chat(db, str(n)) for n in range(3)]
    for n, chat_id in enumerate(asking):
        await asked(db, chat_id, after(minutes=n), "Get me a human")

    with statements() as seen:
        two, more_than_two = await handover.asked_chats(db, at_most=2)
        three, more_than_three = await handover.asked_chats(db, at_most=3)

    assert [chat.id for chat in two] == asking[:2]
    assert [chat.id for chat in three] == asking
    assert (more_than_two, more_than_three) == (True, False)
    assert len(seen) == 2


async def test_without_a_chat_that_asked_the_list_is_empty(db: AsyncSession) -> None:
    await a_chat(db, "1")

    assert await handover.asked_chats(db, at_most=10) == ([], False)


# --- What was said in one -------------------------------------------------------------


async def said_in(db: AsyncSession, chat_id: uuid.UUID) -> list[Line]:
    read = await handover.lines_of(db, chat_id)
    assert read is not None
    return read.lines


async def test_a_chats_lines_are_its_conversations_and_its_requests_by_their_time(
    db: AsyncSession,
) -> None:
    """The conversation `/new` let go of and the one after it, with a request between two
    of their messages; nothing of another chat's."""
    chat_id = await a_chat(db, "1")
    let_go, now = await a_conversation(db, chat_id), await a_conversation(db, chat_id)
    another = await a_chat(db, "2")
    db.add_all(
        [
            a_message(now, "user", after(minutes=3), "And another?"),
            a_message(now, "assistant", after(minutes=4), "A **chain**."),
            a_message(let_go, "user", NOON, "Name a bike part."),
            a_message(let_go, "assistant", after(minutes=1), "A saddle."),
            a_message(await a_conversation(db, another), "user", NOON, "Another's question"),
        ]
    )
    await asked(db, chat_id, after(minutes=2), "Get me a human")
    await asked(db, another, after(minutes=2), "Another's request")

    read = await handover.lines_of(db, chat_id)

    assert read is not None
    assert (read.id, read.channel, read.asked_at) == (chat_id, "telegram", after(minutes=2))
    assert read.lines == [
        Line(NOON, "person", "Name a bike part."),
        Line(after(minutes=1), "assistant", "A saddle."),
        Line(after(minutes=2), "person", "Get me a human"),
        Line(after(minutes=3), "person", "And another?"),
        Line(after(minutes=4), "assistant", "A **chain**."),
    ]
    assert not read.earlier


async def came_in(db: AsyncSession, external_id: str, at: datetime, *, message: str) -> uuid.UUID:
    """A message of the chat `external_id` on Telegram, taken in at `at` and settled, as
    one whose question was asked: its id, which is its question's. Committed."""
    chat_id = await inbox.take_in(
        db,
        Incoming(chat=external_id, message=message, text="Hello"),
        channel="telegram",
        account=BOT,
        now=at,
        new_id=new_id,
        admits=admitted,
    )
    [waiting] = await inbox.waiting_messages(db, chat_id, at_most=1)
    await inbox.settle(db, [waiting.id], now=at)
    await db.commit()
    return waiting.id


async def test_a_question_stands_where_its_message_came_in_not_where_its_turn_began(
    db: AsyncSession,
) -> None:
    """Its turn began once the chat had fallen quiet, seconds after it was sent: a request
    for a person sent a second after the question stands after it, and before the answer,
    which is dated by when it ended. A question whose message another chat sent, by an id
    of its own, keeps its turn's time."""
    chat_id = await a_chat(db, "1")
    conversation = await a_conversation(db, chat_id)
    sent = after(minutes=1)
    question = await came_in(db, "1", sent, message="2")
    anothers = await came_in(db, "2", NOON, message="1")
    db.add_all(
        [
            a_message(
                conversation,
                "user",
                sent + timedelta(seconds=4),
                "My brakes squeak.",
                message_id=question,
            ),
            a_message(conversation, "assistant", sent + timedelta(seconds=9), "Clean the rims."),
            a_message(
                conversation, "user", after(minutes=2), "And the chain?", message_id=anothers
            ),
        ]
    )
    await asked(db, chat_id, sent + timedelta(seconds=1), "Get me a human")

    assert await said_in(db, chat_id) == [
        Line(sent, "person", "My brakes squeak."),
        Line(sent + timedelta(seconds=1), "person", "Get me a human"),
        Line(sent + timedelta(seconds=9), "assistant", "Clean the rims."),
        Line(after(minutes=2), "person", "And the chain?"),
    ]


async def test_an_answers_text_parts_are_one_line_and_its_reasoning_is_in_none(
    db: AsyncSession,
) -> None:
    """Joined as an answer is sent, a blank part left out; and an answer that holds no
    words, its reasoning alone or white space, is no line."""
    chat_id = await a_chat(db, "1")
    await asked(db, chat_id, NOON, "Get me a human")
    conversation_id = await a_conversation(db, chat_id)
    thought = ReasoningPart(text="They want a person.")
    db.add_all(
        [
            a_message(
                conversation_id,
                "assistant",
                after(minutes=1),
                thought,
                "First.",
                " \n",
                "Then this.",
            ),
            a_message(conversation_id, "assistant", after(minutes=2), thought),
            a_message(conversation_id, "assistant", after(minutes=3), thought, " \n\t"),
            a_message(conversation_id, "assistant", after(minutes=4)),
        ]
    )
    await db.commit()

    assert await said_in(db, chat_id) == [
        Line(NOON, "person", "Get me a human"),
        Line(after(minutes=1), "assistant", "First.\n\nThen this."),
    ]


async def test_a_message_is_a_line_where_python_finds_a_character_that_isnt_white_space(
    db: AsyncSession,
) -> None:
    """Postgres is asked which messages hold words, and Python makes the line: the two
    call the same characters white space, each of them alone and all together, and no
    other that looks like one."""
    white = [chr(n) for n in range(sys.maxunicode + 1) if chr(n).isspace()]
    not_white = ["\u200b", "\ufeff", "\u2060", "\u180e", "\x1b", "\x7f", "\\", "-", "]", "u"]
    chat_id = await a_chat(db, "1")
    await asked_before_requests_were_kept(db, chat_id, NOON)
    conversation_id = await a_conversation(db, chat_id)
    db.add_all(
        a_message(conversation_id, "assistant", after(seconds=n), text)
        for n, text in enumerate([*white, "".join(white), *not_white])
    )
    await db.commit()

    assert [line.text for line in await said_in(db, chat_id)] == not_white


async def test_lines_of_one_moment_are_the_kept_ones_then_questions_then_answers_by_their_ids(
    db: AsyncSession,
) -> None:
    chat_id = await a_chat(db, "1")
    conversation_id = await a_conversation(db, chat_id)
    ids = [uuid.UUID(int=n) for n in range(1, 7)]
    db.add_all(
        [
            a_message(conversation_id, "assistant", NOON, "Answer 2", message_id=ids[1]),
            a_message(conversation_id, "assistant", NOON, "Answer 1", message_id=ids[0]),
            a_message(conversation_id, "user", NOON, "Question 2", message_id=ids[3]),
            a_message(conversation_id, "user", NOON, "Question 1", message_id=ids[2]),
        ]
    )
    await asked(db, chat_id, NOON, "Request 2", "Request 1", ids=iter([ids[5], ids[4]]))

    assert [line.text for line in await said_in(db, chat_id)] == [
        "Request 1",
        "Request 2",
        "Question 1",
        "Question 2",
        "Answer 1",
        "Answer 2",
    ]


@pytest.mark.parametrize(
    ("messages", "requests", "earlier"),
    [
        (200, 0, False),
        (201, 0, True),
        (0, 200, False),
        (0, 201, True),
        (150, 50, False),
        (150, 51, True),
        (250, 250, True),
    ],
)
async def test_a_chats_newest_200_lines_are_read_and_whether_there_are_earlier_ones_is_said(
    db: AsyncSession, messages: int, requests: int, earlier: bool
) -> None:
    """Counted over its messages and its kept lines together, wherever each stands among
    the others. An answer without words after each of the newest messages takes no line's
    place."""
    chat_id = await a_chat(db, "1")
    await asked_before_requests_were_kept(db, chat_id, NOON)
    conversation_id = await a_conversation(db, chat_id)
    said = [(after(seconds=3 * n), f"Question {n}") for n in range(messages)]
    db.add_all(a_message(conversation_id, "user", at, text) for at, text in said)
    db.add_all(
        a_message(conversation_id, "assistant", at + timedelta(seconds=1), " ")
        for at, _ in said[-20:]
    )
    for n in range(requests):
        said.append((after(seconds=3 * n + 2), f"Request {n}"))
        await asked(db, chat_id, *said[-1])
    await db.commit()

    read = await handover.lines_of(db, chat_id)

    assert read is not None
    assert [(line.at, line.text) for line in read.lines] == sorted(said)[-LINES_AT_MOST:]
    assert len(read.lines) == 200
    assert read.earlier is earlier


async def test_a_chat_that_never_asked_is_read_as_one_that_isnt_there(db: AsyncSession) -> None:
    never = await a_chat(db, "1")
    db.add(a_message(await a_conversation(db, never), "user", NOON, "Name a bike part."))
    await db.commit()

    assert await handover.lines_of(db, never) is None
    assert await handover.lines_of(db, new_id()) is None
