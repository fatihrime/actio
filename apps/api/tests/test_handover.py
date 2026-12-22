"""The inbox's tables (`actio.channels.handover`), against a real Postgres and without an
app: the chats that asked for a person, what was said in one of them, and one taken over by
an account, answered in, and handed back. What a chat's messages leave in the tables, who
may read it, and what a chat is sent, is in `test_inbox_api.py`."""

import asyncio
import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any

import pytest
from apps.api.tests.test_channels import NOON, admitted, an_account
from apps.api.tests.test_keys_api import until_waiting_for_a_lock
from sqlalchemy import delete, event, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from actio.channels import handover, inbox
from actio.channels.handover import (
    LINES_AT_MOST,
    REQUEST_SHOWN_AT_MOST,
    AlreadyTakenError,
    AskedChat,
    Line,
    NoSuchChatError,
    NotTakenError,
    Place,
    TakenByAnotherError,
    ToTell,
)
from actio.channels.inbox import Incoming, Waiting
from actio.channels.models import Channel, ChannelChat, ChannelLine
from actio.chat import conversations
from actio.chat.models import Message, Role
from actio.chat.parts import Part, ReasoningPart, TextPart, to_stored
from actio.core.database import create_engine, create_session_factory
from actio.core.ids import new_id
from actio.identity.models import User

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
        # An id no stand-in for a channel gives a message, which counts them from 1.
        Incoming(chat=external_id, message="the first", text="Hello"),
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


async def taken(db: AsyncSession, chat_id: uuid.UUID, account: uuid.UUID, at: datetime) -> ToTell:
    """The chat taken over by `account` at `at`. Committed."""
    told = await handover.take_over(db, chat_id, account, now=at)
    await db.commit()
    return told


async def handed_back(db: AsyncSession, chat_id: uuid.UUID) -> ToTell:
    """The chat handed back. Committed."""
    told = await handover.hand_back(db, chat_id)
    await db.commit()
    return told


async def answered(
    db: AsyncSession,
    chat_id: uuid.UUID,
    account: uuid.UUID,
    at: datetime,
    text: str,
    *,
    line_id: uuid.UUID | None = None,
) -> Line:
    """`text` kept as what `account` answered in the chat at `at`. Committed."""
    line = await handover.keep_answer(
        db, chat_id, account, text, line_id=line_id or new_id(), at=at
    )
    await db.commit()
    return line


async def wrote_while_taken(db: AsyncSession, chat_id: uuid.UUID, at: datetime, text: str) -> None:
    """What the chat, taken over, wrote at `at`, kept as `replies` keeps it. Committed."""
    message = Waiting(new_id(), chat_id, "a chat", "a message", new_id(), text, at)
    assert await inbox.keep_if_taken(db, [message], now=at)
    await db.commit()


async def row_of(db: AsyncSession, chat_id: uuid.UUID) -> dict[str, Any]:
    """The chat's row, by its columns."""
    found = await db.execute(select(*ChannelChat.__table__.c).where(ChannelChat.id == chat_id))
    row = dict(found.mappings().one())
    await db.commit()
    return row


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
    before the others, whenever each was made or asked again, and whether or not it was
    taken over, which it says, by whom and since when; never one that didn't ask."""
    late = await a_chat(db, "1")
    first = await a_chat(db, "15550142273", channel="whatsapp", account=NUMBER)
    never = await a_chat(db, "2")
    second = await a_chat(db, "1", account=ANOTHER_BOT)
    await asked(db, late, after(hours=2), "Get me a human")
    await asked(db, second, after(hours=1), "I need a real person")
    await asked(db, first, NOON, "temsilci lütfen")
    await asked(db, first, after(hours=3), "Get me a human")
    emre = await an_account(db)
    await taken(db, second, emre, after(hours=4))

    chats, more = await handover.asked_chats(db, at_most=10)

    assert chats == [
        AskedChat(first, "whatsapp", NOON, "temsilci lütfen", None, None),
        AskedChat(second, "telegram", after(hours=1), "I need a real person", after(hours=4), emre),
        AskedChat(late, "telegram", after(hours=2), "Get me a human", None, None),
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
    """The first 200 characters of it, an emoji one of them, as the last is here, whatever
    the lines' ids; and none for a chat that asked before requests were kept, until it asks
    again."""
    long = "Get me a human" + "." * 185 + "🚲" + " My brakes squeak."
    assert len(long[:REQUEST_SHOWN_AT_MOST].encode("utf-16-le")) // 2 == 201
    chat_id = await a_chat(db, "1")
    first, second = uuid.UUID(int=2), uuid.UUID(int=1)
    await asked(db, chat_id, NOON, long, ids=iter([first]))
    await asked(db, chat_id, after(hours=1), "I need a real person", ids=iter([second]))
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
    assert (read.taken_at, read.taken_by) == (None, None)


async def test_a_taken_chats_lines_say_the_staffs_among_the_others_and_who_has_it(
    db: AsyncSession,
) -> None:
    """A question and its answer, the request, then what the person and the account that
    took the chat over wrote, each as whoever wrote it; the assistant's answer that was
    being written meanwhile where it ended."""
    chat_id = await a_chat(db, "1")
    conversation = await a_conversation(db, chat_id)
    db.add_all(
        [
            a_message(conversation, "user", NOON, "My brakes squeak."),
            a_message(conversation, "assistant", after(minutes=3), "Clean the **rims**."),
        ]
    )
    await asked(db, chat_id, after(minutes=1), "Get me a human")
    emre = await an_account(db)
    await taken(db, chat_id, emre, after(minutes=2))
    await answered(db, chat_id, emre, after(minutes=4), "Good morning, which bike is it?")
    await wrote_while_taken(db, chat_id, after(minutes=5), "A Velora City")

    read = await handover.lines_of(db, chat_id)

    assert read is not None
    assert read.lines == [
        Line(NOON, "person", "My brakes squeak."),
        Line(after(minutes=1), "person", "Get me a human"),
        Line(after(minutes=3), "assistant", "Clean the **rims**."),
        Line(after(minutes=4), "staff", "Good morning, which bike is it?"),
        Line(after(minutes=5), "person", "A Velora City"),
    ]
    assert (read.taken_at, read.taken_by) == (after(minutes=2), emre)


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


async def test_lines_of_one_moment_are_requests_questions_answers_then_the_staffs_by_their_ids(
    db: AsyncSession,
) -> None:
    chat_id = await a_chat(db, "1")
    conversation_id = await a_conversation(db, chat_id)
    ids = [uuid.UUID(int=n) for n in range(1, 9)]
    db.add_all(
        [
            a_message(conversation_id, "assistant", NOON, "Answer 2", message_id=ids[3]),
            a_message(conversation_id, "assistant", NOON, "Answer 1", message_id=ids[2]),
            a_message(conversation_id, "user", NOON, "Question 2", message_id=ids[5]),
            a_message(conversation_id, "user", NOON, "Question 1", message_id=ids[4]),
        ]
    )
    await asked(db, chat_id, NOON, "Request 2", "Request 1", ids=iter([ids[7], ids[6]]))
    emre = await an_account(db)
    await answered(db, chat_id, emre, NOON, "By hand 2", line_id=ids[1])
    await answered(db, chat_id, emre, NOON, "By hand 1", line_id=ids[0])

    assert [line.text for line in await said_in(db, chat_id)] == [
        "Request 1",
        "Request 2",
        "Question 1",
        "Question 2",
        "Answer 1",
        "Answer 2",
        "By hand 1",
        "By hand 2",
    ]


async def test_the_newest_of_200_lines_of_one_moment_is_the_staffs_whatever_its_id(
    db: AsyncSession,
) -> None:
    """The lines are cut by the order they are given in: one of the person's is left out,
    and never the staff's, which comes last."""
    chat_id = await a_chat(db, "1")
    requests = [f"Request {n}" for n in range(LINES_AT_MOST + 1)]
    ids = [uuid.UUID(int=n + 2) for n in range(len(requests))]
    await asked(db, chat_id, NOON, *requests, ids=iter(ids))
    emre = await an_account(db)
    await answered(db, chat_id, emre, NOON, "By hand", line_id=uuid.UUID(int=1))

    read = await handover.lines_of(db, chat_id)

    assert read is not None
    assert [line.text for line in read.lines] == [*requests[2:], "By hand"]
    assert read.earlier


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


# --- A chat taken over ----------------------------------------------------------------


async def test_a_chat_that_asked_is_taken_over_by_an_account_and_then_by_no_other(
    db: AsyncSession,
) -> None:
    """Since when and by whom is kept, nothing else of the chat is changed, and where it is
    and its request's language are given to whoever tells it. Refused, each told apart and
    changing nothing: an id no chat has, a chat that never asked, and one that is taken, by
    the same account or by another."""
    emre, deniz = await an_account(db), await an_account(db, "deniz@example.com")
    chat_id = await a_chat(db, "15550142273", channel="whatsapp", account=NUMBER)
    never = await a_chat(db, "2")
    await asked(db, chat_id, NOON, "Get me a human")
    before = await row_of(db, chat_id)

    told = await taken(db, chat_id, emre, after(hours=1))

    assert told == ToTell(Place("whatsapp", NUMBER, "15550142273"), "en")
    has_it = before | {"taken_at": after(hours=1), "taken_by": emre}
    assert await row_of(db, chat_id) == has_it
    for missing in (never, new_id()):
        with pytest.raises(NoSuchChatError):
            await handover.take_over(db, missing, emre, now=after(hours=2))
    for account, by_you in ((emre, True), (deniz, False)):
        with pytest.raises(AlreadyTakenError) as refused:
            await handover.take_over(db, chat_id, account, now=after(hours=2))
        assert refused.value.by_you is by_you
    await db.commit()
    assert await row_of(db, chat_id) == has_it
    assert (await row_of(db, never))["taken_at"] is None


async def test_of_two_accounts_that_take_one_chat_at_once_the_first_has_it(migrated: str) -> None:
    """The second waits for the first's unit of work to end, and is told that another
    account has the chat."""
    engine = create_engine(migrated)
    database = create_session_factory(engine)
    try:
        async with database() as db:
            emre, deniz = await an_account(db), await an_account(db, "deniz@example.com")
            chat_id = await a_chat(db, "1")
            await asked(db, chat_id, NOON, "Get me a human")
        async with database() as one, database() as other, database() as watching:
            await handover.take_over(one, chat_id, emre, now=after(hours=1))
            second = asyncio.create_task(
                handover.take_over(other, chat_id, deniz, now=after(hours=2))
            )
            await until_waiting_for_a_lock(watching, 1)
            await one.commit()
            with pytest.raises(AlreadyTakenError) as refused:
                await asyncio.wait_for(second, 5)

        assert not refused.value.by_you
        async with database() as db:
            row = await row_of(db, chat_id)
        assert (row["taken_at"], row["taken_by"]) == (after(hours=1), emre)
    finally:
        await engine.dispose()


async def test_only_the_account_that_took_a_chat_may_answer_in_it(db: AsyncSession) -> None:
    """It is given where the chat is. Refused, each told apart: an id no chat has and a
    chat that never asked, one nobody has taken, one that another account has, and one
    whose account was deleted since."""
    emre, deniz = await an_account(db), await an_account(db, "deniz@example.com")
    chat_id = await a_chat(db, "1")
    never = await a_chat(db, "2")
    await asked(db, chat_id, NOON, "Get me a human")

    with pytest.raises(NotTakenError):
        await handover.place_to_answer(db, chat_id, emre)
    await taken(db, chat_id, emre, after(hours=1))

    assert await handover.place_to_answer(db, chat_id, emre) == Place("telegram", BOT, "1")
    with pytest.raises(TakenByAnotherError):
        await handover.place_to_answer(db, chat_id, deniz)
    for missing in (never, new_id()):
        with pytest.raises(NoSuchChatError):
            await handover.place_to_answer(db, missing, emre)
    await db.execute(delete(User).where(User.id == emre))
    with pytest.raises(TakenByAnotherError):
        await handover.place_to_answer(db, chat_id, deniz)


async def test_an_answer_is_kept_as_the_staffs_line_with_who_wrote_it(db: AsyncSession) -> None:
    """Under the id and by the time it is given; and also once the chat was handed back,
    since what was sent was sent."""
    chat_id = await a_chat(db, "1")
    await asked(db, chat_id, NOON, "Get me a human")
    emre = await an_account(db)
    await taken(db, chat_id, emre, after(hours=1))
    ids = [new_id(), new_id()]

    line = await answered(db, chat_id, emre, after(hours=2), "Good morning", line_id=ids[0])
    await handed_back(db, chat_id)
    await answered(db, chat_id, emre, after(hours=3), "Goodbye", line_id=ids[1])

    assert line == Line(after(hours=2), "staff", "Good morning")
    kept = await db.execute(
        select(
            ChannelLine.id,
            ChannelLine.chat_id,
            ChannelLine.written_by,
            ChannelLine.text,
            ChannelLine.written_at,
        )
        .where(ChannelLine.by == "staff")
        .order_by(ChannelLine.written_at)
    )
    assert [tuple(each) for each in kept] == [
        (ids[0], chat_id, emre, "Good morning", after(hours=2)),
        (ids[1], chat_id, emre, "Goodbye", after(hours=3)),
    ]


async def test_any_account_hands_a_chat_back_which_has_asked_for_nobody_then(
    db: AsyncSession,
) -> None:
    """Whoever took it: who has it and since when, its mark and its conversation are
    emptied, and nothing else of its row; its lines stay, and it is in neither read.
    Refused, each told apart: a chat nobody has taken, and one that never asked, isn't
    there, or was handed back already."""
    emre = await an_account(db)
    chat_id = await a_chat(db, "1")
    conversation = await a_conversation(db, chat_id)
    await inbox.hold_on_to(db, chat_id, conversation, held=None)
    never = await a_chat(db, "2")
    await asked(db, chat_id, NOON, "bir insanla görüşmek istiyorum")
    with pytest.raises(NotTakenError):
        await handover.hand_back(db, chat_id)
    await db.commit()
    before = await row_of(db, chat_id)
    assert before["conversation_id"] == conversation
    await taken(db, chat_id, emre, after(hours=1))
    await answered(db, chat_id, emre, after(hours=2), "Günaydın")
    # The account that took it is gone, and the chat isn't: another hands it back.
    await db.execute(delete(User).where(User.id == emre))
    await db.commit()

    told = await handed_back(db, chat_id)

    assert told == ToTell(Place("telegram", BOT, "1"), "tr")
    assert await row_of(db, chat_id) == before | {
        "person_asked_at": None,
        "taken_at": None,
        "taken_by": None,
        "conversation_id": None,
    }
    kept = await db.scalars(select(ChannelLine.text).order_by(ChannelLine.written_at))
    assert kept.all() == ["bir insanla görüşmek istiyorum", "Günaydın"]
    assert await handover.asked_chats(db, at_most=10) == ([], False)
    assert await handover.lines_of(db, chat_id) is None
    for missing in (never, new_id(), chat_id):
        with pytest.raises(NoSuchChatError):
            await handover.hand_back(db, missing)


@pytest.mark.parametrize(
    ("said", "language"),
    [
        (["Get me a human", "temsilci lütfen"], "en"),
        (["bir insanla görüşmek istiyorum", "Get me a human"], "tr"),
        # As the rules read it: none is found past what they are given of a text.
        (["My brakes squeak. " * 228 + "temsilci lütfen"], "en"),
        ([], "en"),
    ],
    ids=["English first", "Turkish first", "none the rules find", "none kept"],
)
async def test_a_chat_is_told_in_the_language_of_its_first_request(
    db: AsyncSession, said: list[str], language: str
) -> None:
    """By the rules a request is recognised by, whatever was written since; English where
    they find none, or no request was kept."""
    chat_id = await a_chat(db, "1")
    await asked_before_requests_were_kept(db, chat_id, NOON)
    for n, each in enumerate(said):
        await asked(db, chat_id, after(minutes=n), each)
    emre = await an_account(db)

    at_the_take = await taken(db, chat_id, emre, after(hours=1))
    await answered(db, chat_id, emre, after(hours=2), "Günaydın")
    at_the_end = await handed_back(db, chat_id)

    assert (at_the_take.language, at_the_end.language) == (language, language)


async def test_a_chat_that_asks_again_once_handed_back_is_listed_with_its_new_request(
    db: AsyncSession,
) -> None:
    """By when it asked anew, and told in its new request's language: neither the request
    before nor what it wrote while it was taken over is its request any more, and both are
    still among its lines."""
    chat_id = await a_chat(db, "1")
    await asked(db, chat_id, NOON, "Get me a human")
    emre, deniz = await an_account(db), await an_account(db, "deniz@example.com")
    await taken(db, chat_id, emre, after(hours=1))
    await wrote_while_taken(db, chat_id, after(hours=2), "I need a real person, not you")
    await handed_back(db, chat_id)

    await asked(db, chat_id, after(hours=3), "temsilci lütfen")
    chats, _ = await handover.asked_chats(db, at_most=10)
    told = await taken(db, chat_id, deniz, after(hours=4))

    assert chats == [AskedChat(chat_id, "telegram", after(hours=3), "temsilci lütfen", None, None)]
    assert told.language == "tr"
    assert [line.text for line in await said_in(db, chat_id)] == [
        "Get me a human",
        "I need a real person, not you",
        "temsilci lütfen",
    ]


async def test_no_row_says_who_has_a_chat_nobody_took_nor_which_account_wrote_a_persons_line(
    db: AsyncSession,
) -> None:
    """Refused by the tables themselves, whatever code writes them."""
    chat_id = await a_chat(db, "1")
    await asked(db, chat_id, NOON, "Get me a human")
    emre = await an_account(db)

    with pytest.raises(IntegrityError, match="taken_by_when_taken"):
        await db.execute(update(ChannelChat).values(taken_by=emre))
    await db.rollback()
    with pytest.raises(IntegrityError, match="written_by_of_the_staff"):
        await db.execute(update(ChannelLine).values(written_by=emre))
    await db.rollback()


async def test_an_account_that_is_deleted_leaves_its_chat_taken_and_its_line_the_staffs(
    db: AsyncSession,
) -> None:
    """By nobody, either: the bot goes on answering nothing in the chat until another
    account hands it back."""
    chat_id = await a_chat(db, "1")
    await asked(db, chat_id, NOON, "Get me a human")
    emre = await an_account(db)
    await taken(db, chat_id, emre, after(hours=1))
    await answered(db, chat_id, emre, after(hours=2), "Good morning")

    await db.execute(delete(User).where(User.id == emre))
    await db.commit()

    row = await row_of(db, chat_id)
    assert (row["taken_at"], row["taken_by"]) == (after(hours=1), None)
    written = await db.execute(
        select(ChannelLine.by, ChannelLine.written_by).order_by(ChannelLine.written_at)
    )
    assert [tuple(each) for each in written] == [("person", None), ("staff", None)]
    await wrote_while_taken(db, chat_id, after(hours=3), "Are you there?")
