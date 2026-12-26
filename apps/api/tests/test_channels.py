"""A channel's parts that need no channel: an answer cut into the parts a channel takes,
and into those it draws, how long a chat is waited for to fall quiet and which of its
messages are answered as one, what a turn that ended is answered with, the greeting, the
two sentences a request for a person is answered with, the number of an answer's drafts,
and the inbox, against a real Postgres, with the guest a chat is, the guests' sweep, what
is kept of a chat that asked for a person, and of one that a person has taken over, and
whether an account may take one over. The whole of it, through the app and a stand-in for
Telegram, is in `test_channels_api.py`, and what the inbox's routes read of it in
`test_handover.py`."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from apps.api.tests.test_keys_api import until_waiting_for_a_lock
from hypothesis import example, given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from actio.api.dependencies import inbox_allowed
from actio.channels import handover, inbox
from actio.channels.inbox import KEPT_FOR, Incoming, TooManyNewError, Waiting
from actio.channels.models import ChannelChat, ChannelLine, ChannelMessage
from actio.channels.replies import (
    BROKE_OFF,
    BURST_AT_MOST,
    GREETING,
    GREETING_FOR,
    HANDED_BACK,
    HELD_AT_MOST_S,
    JOINED_BY,
    NO_PERSON,
    NO_WORDS,
    PART_AT_MOST,
    PERSON_MAY,
    PERSON_READ_AT_MOST,
    QUIET_S,
    START_ANEW,
    STOPPED,
    TAKEN_OVER,
    Replies,
    Words,
    burst_of,
    cut,
    draft_number,
    greeting,
    quiet,
    quiet_left,
    said_of,
    speaks_of_a_person,
    units,
)
from actio.chat import conversations, tree, turns
from actio.chat.answering import COUNTED, EXPLANATIONS
from actio.chat.models import Conversation
from actio.chat.parts import Part, ReasoningPart, TextPart
from actio.core.database import create_engine, create_session_factory
from actio.core.ids import new_id
from actio.identity import accounts, sessions
from actio.identity.models import User

pytestmark = pytest.mark.anyio

NOON = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
CHAT = "4210734119"


# --- An answer cut into parts -------------------------------------------------------

# UTF-8 holds no half of a surrogate pair: what is cut is what can be stored.
TEXTS = st.text(st.characters(codec="utf-8") | st.sampled_from(" \n\n\t😀"), max_size=3_000)


@settings(deadline=None, max_examples=300)
@given(text=TEXTS, at_most=st.integers(min_value=4, max_value=64))
def test_a_cut_loses_nothing_but_the_white_space_at_a_cut_and_no_part_passes_the_bound(
    text: str, at_most: int
) -> None:
    """Read back in order, the parts are the text, but for the white space at each cut
    and at either end; each is within the bound, counted in UTF-16 code units, none is
    blank, and none ends or begins inside a surrogate pair."""
    parts = cut(text, at_most)

    at = 0
    body = text.strip()
    for part in parts:
        assert units(part) <= at_most
        assert part.strip() == part != ""
        assert body.startswith(part, at)
        at += len(part)
        while at < len(body) and body[at].isspace():
            at += 1
        # Each part is whole characters, so a pair is never split.
        part.encode("utf-16-le")
    assert at == len(body)


def test_an_answer_is_cut_at_its_last_empty_line_that_leaves_a_part_half_full() -> None:
    first, second = "a" * 30, "b" * 30

    assert cut(f"{first}\n\n{second}", 40) == [first, second]
    # The empty line leaves too little: the last line's end does it.
    assert cut(f"aaa\n\n{'c' * 20}\n{'d' * 20}", 40) == [f"aaa\n\n{'c' * 20}", "d" * 20]
    # No line's end: the last white space; none either: between two characters.
    assert cut(f"{'e' * 30} {'f' * 20}", 40) == ["e" * 30, "f" * 20]
    assert cut("g" * 50, 40) == ["g" * 40, "g" * 10]


def test_a_character_outside_the_basic_plane_counts_as_two() -> None:
    """As Telegram counts: an emoji is two code units, and is never cut in two."""
    assert units("😀") == 2
    assert cut("😀" * 21, 40) == ["😀" * 20, "😀"]
    assert cut("   \n\t ", 40) == []


# --- A burst of messages -----------------------------------------------------------


def a_message(text: str | None) -> Waiting:
    """A message of a chat that waits, taken in at `NOON`."""
    return Waiting(new_id(), new_id(), CHAT, "1", new_id(), text, NOON)


SINCE_NOON = st.timedeltas(min_value=timedelta(minutes=-1), max_value=timedelta(minutes=1))


@given(oldest=SINCE_NOON, newest=SINCE_NOON, now=SINCE_NOON)
@example(oldest=timedelta(0), newest=timedelta(0), now=timedelta(0))
@example(oldest=timedelta(0), newest=timedelta(seconds=7), now=timedelta(seconds=7))
@example(oldest=timedelta(0), newest=timedelta(0), now=timedelta(seconds=2.5))
@example(oldest=timedelta(0), newest=timedelta(seconds=7), now=timedelta(seconds=8))
@example(oldest=timedelta(0), newest=timedelta(0), now=timedelta(hours=-1))
def test_a_chat_is_held_back_until_its_newest_message_is_quiet_or_its_oldest_waited_enough(
    oldest: timedelta, newest: timedelta, now: timedelta
) -> None:
    """Never for a negative time, nor for longer than `QUIET_S`, also by a clock that was
    set back since; never past `HELD_AT_MOST_S` from the oldest message; and for no time
    exactly where the newest has waited `QUIET_S` or the oldest `HELD_AT_MOST_S`."""
    left = quiet_left(NOON + oldest, NOON + newest, NOON + now)

    assert 0 <= left <= QUIET_S
    held_until = oldest + timedelta(seconds=HELD_AT_MOST_S)
    assert left == 0 or now + timedelta(seconds=left) <= held_until
    waited_enough = now - newest >= timedelta(seconds=QUIET_S) or now >= held_until
    assert (left == 0) == waited_enough


def test_what_is_left_of_a_chats_wait_by_the_second() -> None:
    """2.5 s after the newest message, and 8 s after the oldest at the most."""

    def left(newest_s: float, now_s: float) -> float:
        """With an oldest message of `NOON`."""
        return quiet_left(NOON, NOON + timedelta(seconds=newest_s), NOON + timedelta(seconds=now_s))

    assert (QUIET_S, HELD_AT_MOST_S, BURST_AT_MOST) == (2.5, 8.0, 10)
    assert [left(0, 0), left(0, 1), left(1, 1), left(5, 5)] == [2.5, 1.5, 2.5, 2.5]
    assert [left(6, 6), left(7, 7), left(7, 7.75), left(7, 8)] == [2.0, 1.0, 0.25, 0]


async def test_the_wait_for_quiet_ends_when_a_message_arrives_or_its_time_is_over() -> None:
    """At once where one arrived before it began, and as one does; and, whether none did,
    once its time is over. Each says which."""
    arrived = asyncio.Event()
    assert not await quiet(arrived, 0.01)

    waiting = asyncio.create_task(quiet(arrived, 3_600))
    await asyncio.sleep(0)
    assert not waiting.done()
    arrived.set()

    assert await asyncio.wait_for(waiting, 5)
    assert await asyncio.wait_for(quiet(arrived, 3_600), 5)


MESSAGES: dict[str, list[str | None]] = {
    "unreadable": [None],
    "command": ["/start", " /new@velora_bot", "/new give me a human"],
    "person": ["Can I talk to a human?", "temsilci lütfen"],
    "question": ["My brakes squeak", "what do I do?", "Can a person of 120 kg ride it?"],
}
"""Messages of each of the four kinds one is answered as, a command with a request for a
person behind it among them."""

KIND_OF = {text: kind for kind, texts in MESSAGES.items() for text in texts}


@given(texts=st.lists(st.sampled_from(list(KIND_OF)), max_size=35))
@example(texts=["what do I do?"] * 21)
@example(texts=["/start", "/start"])
def test_the_bursts_of_any_messages_are_each_of_one_kind_and_lose_none(
    texts: list[str | None],
) -> None:
    """Taken one after the other, as a chat's task takes them, they give back every
    message once, in its order. None mixes two kinds, none is longer than
    `BURST_AT_MOST`, a command is alone, and none stops where the next message would have
    been one of it."""
    waiting = [a_message(text) for text in texts]
    left, bursts = waiting, []
    while left:
        bursts.append(burst_of(left))
        assert bursts[-1]
        left = left[len(bursts[-1]) :]

    assert [message for burst in bursts for message in burst] == waiting
    kinds = [{KIND_OF[message.text] for message in burst} for burst in bursts]
    for burst, kind in zip(bursts, kinds, strict=True):
        assert len(kind) == 1
        assert len(burst) <= (1 if kind == {"command"} else BURST_AT_MOST)
    for at in range(1, len(bursts)):
        assert (
            kinds[at - 1] != kinds[at]
            or kinds[at] == {"command"}
            or len(bursts[at - 1]) == BURST_AT_MOST
        )
    assert burst_of([]) == []


def test_the_rules_for_a_person_are_given_a_messages_first_4096_characters_alone() -> None:
    """Their time grows with a text's length, and they run in the API's process: a
    request that begins after that many characters is a question's part, and one before
    them a request, however long the text after it."""
    request = "Can I talk to a human?"
    padding = "My brakes squeak. " * 228
    early, late = a_message(f"{request} {padding}"), a_message(padding + request)
    question, asking = a_message("what do I do?"), a_message(request)

    assert PERSON_READ_AT_MOST == 4_096 < len(padding)
    assert burst_of([early, asking, question]) == [early, asking]
    assert burst_of([late, question, asking]) == [late, question]


def test_a_question_is_looked_through_for_a_person_in_its_first_4096_characters_alone() -> None:
    """The same bound, for the same reason, on what decides whether a model is told of a
    person (ADR 0090): on the question whole, however many messages it is made of."""
    padding = ("My brakes squeak. " * 228)[: PERSON_READ_AT_MOST - len("someone")]

    assert speaks_of_a_person(f"{padding}someone")
    assert not speaks_of_a_person(f"{padding} someone")
    assert not speaks_of_a_person(f"{padding}{JOINED_BY}some{JOINED_BY}someone")


# --- An answer drawn, a part a message ----------------------------------------------


class Noting:
    """A channel that takes whatever it is sent, and notes it, drawn or as it is."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def send(self, chat: str, text: str) -> None:
        assert chat == CHAT
        self.sent.append(("text", text))

    async def send_drawn(self, chat: str, markdown: str) -> None:
        assert chat == CHAT
        self.sent.append(("drawn", markdown))

    async def typing(self, chat: str, message: str) -> None:
        raise AssertionError((chat, message))

    async def send_draft(self, chat: str, number: int, markdown: str) -> None:
        raise AssertionError((chat, number, markdown))


def replies_to(sender: Noting, *, drawn_at_most: int) -> Replies:
    """The `Replies` of a channel that draws, told the longest part it is sent drawn: for
    what it sends, which asks nothing of the database, a model or a limit."""
    nothing: Any = None
    return Replies(
        sender,
        channel="telegram",
        account="8751",
        answers_for=None,
        draws=True,
        drawn_at_most=drawn_at_most,
        drafts=False,
        typing_every_s=1.0,
        database=nothing,
        catalog=nothing,
        usage=nothing,
        budgets=nothing,
        limiter=nothing,
        pace=nothing,
        runner=nothing,
        clock=lambda: NOON,
        new_id=new_id,
    )


async def test_an_answer_is_drawn_in_parts_as_long_as_its_channel_was_told_it_draws() -> None:
    """Two blocks of 9 characters each, 20 with the empty line between them: one part for a
    channel that draws 20, and two, in their order, for one that draws 19; and one that
    draws 8 is sent each as its text."""
    waiting = a_message("Name a bike part.")
    markdown = "A saddle.\n\n- a wheel"

    sent = {}
    for drawn_at_most in (20, 19, 8):
        sender = Noting()
        replies = replies_to(sender, drawn_at_most=drawn_at_most)
        assert await replies._drawn(waiting, markdown) == "sent"
        sent[drawn_at_most] = sender.sent

    assert sent == {
        20: [("drawn", markdown)],
        19: [("drawn", "A saddle."), ("drawn", "- a wheel")],
        8: [("text", "A saddle."), ("text", "- a wheel")],
    }


# --- What a turn that ended is answered with ---------------------------------------


def test_a_turn_that_ended_is_answered_as_the_page_says_it() -> None:
    """Its text alone, never its reasoning, as the model's words, which are drawn; a
    failed one with its explanation, and `COUNTED` where it cost something; a
    conversation too long, with how to start another; no words, and a turn that broke
    off, each in a sentence of Actio's own, a plain text."""
    written: list[Part] = [
        ReasoningPart(text="thinking"),
        TextPart(text="A **saddle**."),
        TextPart(text=" "),
        TextPart(text="- a wheel"),
    ]
    thought: list[Part] = [ReasoningPart(text="thinking")]
    words = Words("A **saddle**.\n\n- a wheel")

    assert said_of("completed", None, 12, written) == [words]
    assert said_of("completed", None, 12, thought) == [NO_WORDS]
    assert said_of("failed", "model_unavailable", None, []) == [
        Words(""),
        EXPLANATIONS["model_unavailable"],
    ]
    assert said_of("failed", "tool_not_offered", 7, written) == [
        words,
        f"{EXPLANATIONS['tool_not_offered']} {COUNTED}",
    ]
    assert said_of("failed", "context_overflow", None, []) == [
        Words(""),
        f"{EXPLANATIONS['context_overflow']} {START_ANEW}",
    ]
    assert said_of("interrupted", None, None, written) == [words, BROKE_OFF]


def test_a_stopped_turn_is_answered_with_what_it_wrote_alone() -> None:
    """Its text, as the model's words, with no sentence after it; and a turn stopped
    before it wrote any, that it was, in a sentence of Actio's own, a plain text."""
    written: list[Part] = [ReasoningPart(text="thinking"), TextPart(text="A **saddle**")]
    thought: list[Part] = [ReasoningPart(text="thinking"), TextPart(text=" \n")]

    assert said_of("stopped", None, 3, written) == [Words("A **saddle**")]
    assert said_of("stopped", None, None, thought) == [STOPPED]
    assert said_of("stopped", None, None, []) == [STOPPED]
    assert STOPPED == "Stopped before anything was written."


def test_the_greeting_names_whom_the_installation_answers_for_and_otherwise_is_as_it_was() -> None:
    """With a name, as it is written, braces and all, the days a chat is kept put in once
    (ADR 0081); without one, `GREETING`."""
    assert greeting("Velora Cycles") == (
        "Hello! I'm the AI assistant of Velora Cycles: write a question, and I'll reply. Send"
        " /new to start a new conversation. Your messages are kept for up to 30 days after"
        " the last one."
    )
    assert greeting("A{b}c {name}") == GREETING_FOR.replace("{name}", "A{b}c {name}")
    assert "{name}" in GREETING_FOR
    assert greeting(None) == greeting("") == GREETING


def test_a_request_for_a_person_is_answered_that_none_can_take_the_chat_over_or_one_may() -> None:
    """In the language it asked in, to the character. Where no account may open the inbox
    (ADR 0082): that the chat can't be passed on, and that the bot goes on answering. Where
    one may (ADR 0090): that the request was noted, that someone may take the chat over, of
    which it is told, and that neither a time nor a person is promised. Each is one message
    of either channel."""
    assert NO_PERSON == {
        "en": (
            "I can't pass this chat on to a person: I'm an AI assistant, and nobody else"
            " answers here. I'll go on answering your questions as well as I can."
        ),
        "tr": (
            "Bu sohbeti bir kişiye aktaramıyorum: ben bir yapay zekâ asistanıyım ve burada"
            " benden başka kimse yanıt vermiyor. Sorularınızı elimden geldiğince yanıtlamaya"
            " devam edeceğim."
        ),
    }
    assert PERSON_MAY == {
        "en": (
            "I've noted that you'd like a person. Someone may take over this chat, and you'll be"
            " told here if they do; I can't say when, or promise that anyone will. Until then,"
            " I'll go on answering your questions as well as I can."
        ),
        "tr": (
            "Bir kişiyle görüşmek istediğinizi not ettim. Birisi bu sohbeti devralabilir;"
            " devralırsa size buradan haber verilecek. Bunun ne zaman olacağını söyleyemem,"
            " birinin devralacağına da söz veremem. O zamana kadar sorularınızı elimden"
            " geldiğince yanıtlamaya devam edeceğim."
        ),
    }
    for said in (*NO_PERSON.values(), *PERSON_MAY.values()):
        assert units(said) <= PART_AT_MOST


def test_a_chat_taken_over_or_handed_back_is_told_who_answers_it_and_who_doesnt() -> None:
    """In the language it asked for a person in, to the character (ADR 0087): at the
    take-over that a person answers from here on, and not the AI; and at the hand-back that
    the AI does again, and what it wasn't shown."""
    assert TAKEN_OVER == {
        "en": (
            "A person has taken over this chat and answers you from here on. The AI"
            " assistant doesn't answer until they hand the chat back."
        ),
        "tr": (
            "Bu sohbeti bir kişi devraldı; bundan sonra size o yanıt verecek. Sohbeti geri"
            " verene kadar yapay zekâ asistanı yanıt vermeyecek."
        ),
    }
    assert HANDED_BACK == {
        "en": (
            "The person has handed this chat back: the AI assistant answers again from here"
            " on. It wasn't shown what you and the person wrote, so your next message starts"
            " a new conversation."
        ),
        "tr": (
            "Kişi bu sohbeti geri verdi: bundan sonra yine yapay zekâ asistanı yanıt verecek."
            " Asistan, o kişiyle yazdıklarınızı görmedi; bu yüzden bir sonraki mesajınız yeni"
            " bir konuşma başlatır."
        ),
    }


@given(message_id=st.uuids())
@example(message_id=uuid.UUID(int=0))
@example(message_id=uuid.UUID(int=2**53 - 1))
@example(message_id=uuid.UUID(int=2**128 - 1))
def test_a_drafts_number_is_never_0_and_the_same_for_the_same_message(
    message_id: uuid.UUID,
) -> None:
    """Telegram refuses a draft's id of 0; a number JSON carries exactly, made of the
    message's id alone, so that a restart makes the same."""
    number = draft_number(message_id)

    assert 1 <= number <= 2**53 - 1
    assert draft_number(uuid.UUID(str(message_id))) == number


# --- Taking a message in ------------------------------------------------------------


def incoming(message: str, text: str | None = "Name a bike part.", chat: str = CHAT) -> Incoming:
    return Incoming(chat=chat, message=message, text=text)


async def admitted() -> None:
    """The new chats' limit, with room."""


async def taken_in(db: AsyncSession, message: Incoming, *, now: datetime = NOON) -> uuid.UUID:
    chat_id = await inbox.take_in(
        db,
        message,
        channel="telegram",
        account="7421936508",
        now=now,
        new_id=new_id,
        admits=admitted,
    )
    await db.commit()
    return chat_id


async def guest_of(db: AsyncSession, chat_id: uuid.UUID) -> User | None:
    user_id = await db.scalar(select(ChannelChat.user_id).where(ChannelChat.id == chat_id))
    found = await db.scalar(
        select(User).where(User.id == user_id).execution_options(populate_existing=True)
    )
    await db.commit()
    return found


async def count(db: AsyncSession, table: type) -> int:
    counted = await db.scalar(select(func.count()).select_from(table)) or 0
    await db.commit()
    return counted


async def test_a_chats_first_message_makes_a_guest_kept_thirty_days_and_each_moves_that_on(
    db: AsyncSession,
) -> None:
    """A guest without a session, on the guests' plan; each message of the chat keeps it
    `KEPT_FOR` from that message, the one guest."""
    chat_id = await taken_in(db, incoming("1"))
    first = await guest_of(db, chat_id)
    assert first is not None
    first_id, first_until = first.id, first.expires_at
    later = await taken_in(db, incoming("2"), now=NOON + timedelta(days=10))
    kept = await guest_of(db, chat_id)

    assert timedelta(days=30) == KEPT_FOR
    assert later == chat_id
    assert kept is not None
    assert (first_id, first.is_guest, first.plan) == (kept.id, True, None)
    assert first_until == NOON + KEPT_FOR
    assert kept.expires_at == NOON + timedelta(days=40)
    assert await count(db, ChannelChat) == 1
    waiting, _ = await inbox.waiting_messages(db, chat_id, at_most=10)
    assert (waiting.chat, waiting.user_id, waiting.text) == (CHAT, first.id, "Name a bike part.")


async def test_a_message_delivered_twice_is_kept_once_and_its_text_made_storable(
    db: AsyncSession,
) -> None:
    chat_id = await taken_in(db, incoming("1", "A\x00B"))
    await taken_in(db, incoming("1", "A\x00B"))

    assert await count(db, ChannelMessage) == 1
    [waiting] = await inbox.waiting_messages(db, chat_id, at_most=10)
    assert waiting.text == "A\ufffdB"


@pytest.mark.parametrize("text", [None, "  \n "], ids=["a photo", "white space alone"])
async def test_a_message_without_text_waits_as_one_that_cant_be_read(
    db: AsyncSession, text: str | None
) -> None:
    chat_id = await taken_in(db, incoming("1", text))

    [waiting] = await inbox.waiting_messages(db, chat_id, at_most=10)
    assert waiting.text is None
    kind = await db.scalar(select(ChannelMessage.kind))
    assert kind == "unreadable"


async def test_a_chats_messages_wait_in_the_order_they_came_and_a_settled_one_keeps_no_text(
    db: AsyncSession,
) -> None:
    """As many as are asked for, each with its id on the channel and when it was taken in,
    and none of another chat's; several settled at once, and no other with them."""
    chat_id = await taken_in(db, incoming("2", "First"))
    await taken_in(db, incoming("1", "Second"), now=NOON + timedelta(seconds=1))
    other = await taken_in(db, incoming("2", "Another's", chat="5310948227"))
    await taken_in(db, incoming("3", "Third"), now=NOON + timedelta(seconds=2))
    first, second = await inbox.waiting_messages(db, chat_id, at_most=2)
    await inbox.settle(db, [first.id, second.id], now=NOON)
    await db.commit()
    left = await inbox.waiting_messages(db, chat_id, at_most=2)

    assert [(each.message, each.text, each.received_at) for each in (first, second, *left)] == [
        ("2", "First", NOON),
        ("1", "Second", NOON + timedelta(seconds=1)),
        ("3", "Third", NOON + timedelta(seconds=2)),
    ]
    settled = await db.execute(
        select(ChannelMessage.external_id, ChannelMessage.text, ChannelMessage.settled_at)
        .where(ChannelMessage.chat_id == chat_id)
        .order_by(ChannelMessage.arrival)
    )
    assert [tuple(row) for row in settled] == [
        ("2", None, NOON),
        ("1", None, NOON),
        ("3", "Third", None),
    ]
    waiting = await inbox.waiting_chats(db, channel="telegram", account="7421936508")
    assert waiting == sorted([chat_id, other])


async def test_a_new_chat_past_the_new_guests_limit_keeps_nothing(db: AsyncSession) -> None:
    async def refused() -> None:
        raise TooManyNewError(timedelta(minutes=2))

    with pytest.raises(TooManyNewError):
        await inbox.take_in(
            db,
            incoming("1"),
            channel="telegram",
            account="7421936508",
            now=NOON,
            new_id=new_id,
            admits=refused,
        )
    await db.rollback()

    assert (await count(db, ChannelChat), await count(db, User)) == (0, 0)


async def person_asked_at(db: AsyncSession, chat_id: uuid.UUID) -> datetime | None:
    found = await db.scalar(select(ChannelChat.person_asked_at).where(ChannelChat.id == chat_id))
    await db.commit()
    return found


async def test_a_chat_keeps_when_it_first_asked_for_a_person_and_another_chat_is_left_alone(
    db: AsyncSession,
) -> None:
    """Empty until it asks (ADR 0082); a later request keeps the first's time; another
    chat's row is as it was."""
    asking = await taken_in(db, incoming("1", "I need a real person"))
    other = await taken_in(db, incoming("1", chat="5310948227"))
    assert await person_asked_at(db, asking) is None

    await asked_for_a_person(db, asking)
    assert await person_asked_at(db, asking) == NOON
    await taken_in(db, incoming("2", "Get me a human"), now=NOON + timedelta(hours=1))
    await asked_for_a_person(db, asking)

    assert await person_asked_at(db, asking) == NOON
    assert await person_asked_at(db, other) is None


async def asked_for_a_person(db: AsyncSession, chat_id: uuid.UUID) -> list[Waiting]:
    """The chat's waiting messages, each a request for a person: kept so, and settled, as
    a burst of them is once it was answered."""
    requests = await inbox.waiting_messages(db, chat_id, at_most=BURST_AT_MOST)
    await inbox.person_asked(db, requests)
    await inbox.settle(db, [request.id for request in requests], now=requests[-1].received_at)
    await db.commit()
    return requests


async def lines_kept(db: AsyncSession) -> list[tuple[uuid.UUID, uuid.UUID, str, datetime]]:
    """Every line kept of a chat: its id, its chat's, its text and when it was written, by
    the last and then by the id."""
    found = await db.execute(
        select(
            ChannelLine.id, ChannelLine.chat_id, ChannelLine.text, ChannelLine.written_at
        ).order_by(ChannelLine.written_at, ChannelLine.id)
    )
    kept = [(each.id, each.chat_id, each.text, each.written_at) for each in found]
    await db.commit()
    return kept


async def test_each_request_for_a_person_is_kept_whole_as_a_line_of_its_chat(
    db: AsyncSession,
) -> None:
    """Under its message's id, with its whole text, past what the rules for a person are
    given of it, and when it was taken in (ADR 0086); the message itself, once settled,
    holds no text; another chat has no line."""
    long = "Get me a human. " + "My brakes squeak. " * 300
    assert len(long) > PERSON_READ_AT_MOST
    chat_id = await taken_in(db, incoming("1", "I need a real person"))
    await taken_in(db, incoming("2", long), now=NOON + timedelta(seconds=1))
    await taken_in(db, incoming("1", chat="5310948227"))

    first, second = await asked_for_a_person(db, chat_id)

    assert await lines_kept(db) == [
        (first.id, chat_id, "I need a real person", NOON),
        (second.id, chat_id, long, NOON + timedelta(seconds=1)),
    ]
    texts = await db.scalars(select(ChannelMessage.text).where(ChannelMessage.chat_id == chat_id))
    assert texts.all() == [None, None]


async def test_a_request_for_a_person_answered_again_is_one_line_still(db: AsyncSession) -> None:
    """As after a crash between keeping it and settling it: the message waits still, and
    is kept again, with one that came since."""
    chat_id = await taken_in(db, incoming("1", "I need a real person"))
    [first] = await inbox.waiting_messages(db, chat_id, at_most=10)
    await inbox.person_asked(db, [first])
    await db.commit()
    await taken_in(db, incoming("2", "Get me a human"), now=NOON + timedelta(minutes=5))

    again, second = await asked_for_a_person(db, chat_id)

    assert again == first
    assert await lines_kept(db) == [
        (first.id, chat_id, "I need a real person", NOON),
        (second.id, chat_id, "Get me a human", NOON + timedelta(minutes=5)),
    ]
    assert await person_asked_at(db, chat_id) == NOON


async def an_account(
    db: AsyncSession, email: str = "emre@example.com", *, plan: str | None = None
) -> uuid.UUID:
    """A lasting account, as one of the people who answer the chats has, put on `plan` of
    its own as `actio plan` puts one, or on none. Committed. Its id."""
    account = User(
        id=new_id(), is_guest=False, created_at=NOON, email=email, password_hash="a hash"
    )
    db.add(account)
    await db.flush()
    if plan is not None:
        await accounts.put_on_plan(db, email=email, plan=plan)
    await db.commit()
    return account.id


EVERY_PLAN = ("guest", "member", "bench", "desk")
"""The plans of a file: the guests', the accounts' and two that an account is put on."""


@pytest.mark.parametrize(
    ("guests", "own_plans", "opening", "may"),
    [
        pytest.param(0, [], EVERY_PLAN, False, id="nobody at all"),
        pytest.param(2, [], EVERY_PLAN, False, id="guests alone, their plan opening it"),
        pytest.param(1, ["bench"], ("guest", "member", "desk"), False, id="its own plan doesn't"),
        pytest.param(1, ["desk"], ("desk",), True, id="its own plan does"),
        pytest.param(1, [None], ("member",), True, id="none of its own, the accounts' does"),
        pytest.param(1, [None], ("guest", "desk"), False, id="none of its own, theirs doesn't"),
        pytest.param(1, ["gone"], ("member",), True, id="one the file hasn't, the accounts' does"),
        pytest.param(1, ["gone"], ("guest", "desk"), False, id="one the file hasn't, theirs not"),
        pytest.param(
            1, [None, "bench", "bench", "gone", "desk"], ("desk",), True, id="one of several"
        ),
    ],
)
async def test_a_chat_may_be_taken_over_where_an_account_may_open_the_inbox_as_its_routes_say(
    db: AsyncSession,
    plans_with: Any,
    guests: int,
    own_plans: list[str | None],
    opening: tuple[str, ...],
    may: bool,
) -> None:
    """By the plan each account has, of its own or the accounts', and never by a guest
    (ADR 0090): the same as `inbox_allowed`, by which the routes let one in, says of any
    of the rows, through `Plans.plan_for`."""
    plans = plans_with(
        plans={name: {"title": name.title(), "inbox": name in opening} for name in EVERY_PLAN}
    )
    for _ in range(guests):
        await sessions.new_guest(db, now=NOON, expires_at=NOON + KEPT_FOR)
    for n, own_plan in enumerate(own_plans):
        await an_account(db, f"account-{n}@example.com", plan=own_plan)

    asked = await inbox.somebody_may_take_over(db, plans)

    accounts = (await db.scalars(select(User))).all()
    let_in = [
        inbox_allowed(plans, is_guest=each.is_guest, own_plan=each.plan)[1] for each in accounts
    ]
    assert len(let_in) == guests + len(own_plans)
    assert asked is any(let_in) is may


# --- What a chat writes while a person has it -----------------------------------------


async def a_chat_that_asked(db: AsyncSession) -> uuid.UUID:
    """A chat whose one message, "1", asked for a person, and was answered so. Its id."""
    chat_id = await taken_in(db, incoming("1", "Get me a human"))
    await asked_for_a_person(db, chat_id)
    return chat_id


async def test_a_taken_chats_texts_are_kept_as_lines_and_settled_and_anothers_are_not(
    db: AsyncSession,
) -> None:
    """Whole, past what the rules for a person are given of one, under their messages' ids
    and by when each came in; settled, they hold no text. A chat nobody has, and one that
    was handed back, is left as it was."""
    long = "My brakes squeak. " * 300
    assert len(long) > PERSON_READ_AT_MOST
    chat_id = await a_chat_that_asked(db)
    await handover.take_over(db, chat_id, await an_account(db), now=NOON)
    await taken_in(db, incoming("2", long), now=NOON + timedelta(minutes=1))
    await taken_in(db, incoming("3", "/new"), now=NOON + timedelta(minutes=2))
    other = await taken_in(db, incoming("1", "Another's", chat="5310948227"))
    texts = await inbox.waiting_messages(db, chat_id, at_most=10)
    others = await inbox.waiting_messages(db, other, at_most=10)
    [request] = await lines_kept(db)

    kept = await inbox.keep_if_taken(db, texts, now=NOON + timedelta(minutes=3))
    kept_of_the_other = await inbox.keep_if_taken(db, others, now=NOON)
    await db.commit()

    assert (kept, kept_of_the_other) == (True, False)
    assert await lines_kept(db) == [
        request,
        (texts[0].id, chat_id, long, NOON + timedelta(minutes=1)),
        (texts[1].id, chat_id, "/new", NOON + timedelta(minutes=2)),
    ]
    assert await inbox.waiting_messages(db, chat_id, at_most=10) == []
    held = await db.scalars(select(ChannelMessage.text).where(ChannelMessage.chat_id == chat_id))
    assert held.all() == [None, None, None]
    assert await inbox.waiting_messages(db, other, at_most=10) == others

    await handover.hand_back(db, chat_id)
    await taken_in(db, incoming("4", "And the chain?"))
    texts = await inbox.waiting_messages(db, chat_id, at_most=10)
    assert not await inbox.keep_if_taken(db, texts, now=NOON)
    assert await inbox.waiting_messages(db, chat_id, at_most=10) == texts
    assert len(await lines_kept(db)) == 3


async def test_a_message_kept_as_a_line_already_is_settled_and_is_one_line_still(
    db: AsyncSession,
) -> None:
    """A request whose process died between keeping it and settling it, in a chat that was
    taken over since."""
    chat_id = await taken_in(db, incoming("1", "I need a real person"))
    [request] = await inbox.waiting_messages(db, chat_id, at_most=10)
    await inbox.person_asked(db, [request])
    await handover.take_over(db, chat_id, await an_account(db), now=NOON)
    await db.commit()

    assert await inbox.keep_if_taken(db, [request], now=NOON)
    await db.commit()

    assert await lines_kept(db) == [(request.id, chat_id, "I need a real person", NOON)]
    assert await inbox.waiting_messages(db, chat_id, at_most=10) == []


@pytest.mark.parametrize("behind", [True, False], ids=["with one behind it", "alone"])
async def test_a_taken_chats_message_that_was_asked_already_is_settled_and_kept_as_no_line(
    db: AsyncSession, behind: bool
) -> None:
    """A question whose answer never reached the chat, its process stopped or its channel
    away, in a chat that was taken over since: a conversation holds it, under the
    message's own id, and the chat's lines are read with that. Kept as a line too, it
    would stand there twice. What waits behind it is kept."""
    chat_id = await a_chat_that_asked(db)
    await taken_in(db, incoming("2", "Name a bike part."), now=NOON + timedelta(minutes=1))
    if behind:
        await taken_in(db, incoming("3", "And another?"), now=NOON + timedelta(minutes=2))
    asked, *waiting = await inbox.waiting_messages(db, chat_id, at_most=10)
    await turns.ask(
        db,
        user_id=asked.user_id,
        conversation_id=new_id(),
        message_id=asked.id,
        parent_id=None,
        parts=[TextPart(text="Name a bike part.")],
        model="standard",
        thinking=False,
        turn_id=new_id(),
        now=NOON + timedelta(minutes=1),
    )
    await handover.take_over(db, chat_id, await an_account(db), now=NOON + timedelta(minutes=3))
    await db.commit()
    [request] = await lines_kept(db)

    kept = await inbox.keep_if_taken(db, [asked, *waiting], now=NOON + timedelta(minutes=4))
    await db.commit()

    assert kept
    assert await lines_kept(db) == [
        request,
        *((each.id, chat_id, "And another?", NOON + timedelta(minutes=2)) for each in waiting),
    ]
    assert await inbox.waiting_messages(db, chat_id, at_most=10) == []


async def test_a_chat_holds_on_to_a_conversation_only_where_it_still_holds_the_one_read(
    db: AsyncSession,
) -> None:
    """A question is begun on the conversation its chat held when it was read, or on a new
    one where it held none, and the chat holds on to that once the question is kept. Handed
    back in between, the chat let go of its conversation and was told that its next message
    starts a new one: it is left with none."""
    chat_id = await taken_in(db, incoming("1"))
    guest = await guest_of(db, chat_id)
    assert guest is not None
    first, second = [
        (await conversations.create(db, new_id(), user_id=guest.id, now=NOON)).id for _ in range(2)
    ]

    await inbox.hold_on_to(db, chat_id, first, held=None)
    held_from_none = await inbox.conversation_of(db, chat_id)
    await inbox.hold_on_to(db, chat_id, second, held=first)
    held_from_the_first = await inbox.conversation_of(db, chat_id)
    await inbox.let_go(db, chat_id)  # as a hand-back does, while a question is begun
    await inbox.hold_on_to(db, chat_id, second, held=second)
    held_once_let_go = await inbox.conversation_of(db, chat_id)

    assert (held_from_none, held_from_the_first, held_once_let_go) == (first, second, None)


@pytest.mark.parametrize("taken", [True, False], ids=["a take-over", "a hand-back"])
async def test_a_chats_texts_wait_for_a_take_over_or_a_hand_back_under_way_and_go_by_it(
    migrated: str, taken: bool
) -> None:
    """The chat's row is held from the read of who has it to the end of the unit of work:
    one that is changing hands meanwhile has done so first, and the texts are kept for
    whoever took the chat, or left to the bot. Read past it, a text that waits as its chat
    is handed back would be kept for nobody, and one as it is taken over answered."""
    engine = create_engine(migrated)
    database = create_session_factory(engine)
    try:
        async with database() as db:
            chat_id = await a_chat_that_asked(db)
            emre = await an_account(db)
            if not taken:
                await handover.take_over(db, chat_id, emre, now=NOON)
            await taken_in(db, incoming("2", "Are you there?"))
            texts = await inbox.waiting_messages(db, chat_id, at_most=10)
            await db.commit()
        async with database() as changing, database() as keeping, database() as watching:
            if taken:
                await handover.take_over(changing, chat_id, emre, now=NOON)
            else:
                await handover.hand_back(changing, chat_id)
            asked = asyncio.create_task(inbox.keep_if_taken(keeping, texts, now=NOON))
            await until_waiting_for_a_lock(watching, 1)
            await changing.commit()
            kept = await asyncio.wait_for(asked, 5)
            await keeping.commit()

        async with database() as db:
            waiting = await inbox.waiting_messages(db, chat_id, at_most=10)
        assert (kept, waiting) == ((True, []) if taken else (False, texts))
    finally:
        await engine.dispose()


# --- The guest and the guests' sweep ------------------------------------------------


async def test_a_silent_chat_is_swept_with_everything_after_thirty_days_and_made_anew(
    db: AsyncSession,
) -> None:
    """Its guest, the chat, its messages, the line kept of a request for a person and its
    conversation go with the sweep that exists; the chat's next message makes a new chat,
    with a new guest. A guest whose time is over and that the sweep hasn't taken yet is
    taken up again."""
    chat_id = await taken_in(db, incoming("1", "I need a real person"))
    await asked_for_a_person(db, chat_id)
    assert await count(db, ChannelLine) == 1
    guest = await guest_of(db, chat_id)
    assert guest is not None
    conversation = await conversations.create(db, new_id(), user_id=guest.id, now=NOON)
    await inbox.hold_on_to(db, chat_id, conversation.id, held=None)
    await db.commit()

    later = NOON + KEPT_FOR + timedelta(minutes=1)
    taken_up = await taken_in(db, incoming("2"), now=later)
    kept = await guest_of(db, chat_id)
    assert (taken_up, kept.id if kept else None) == (chat_id, guest.id)

    swept = await sessions.delete_expired(db, now=later + KEPT_FOR)
    await db.commit()
    assert swept == (1, 0)
    assert [
        await count(db, table)
        for table in (User, ChannelChat, ChannelMessage, ChannelLine, Conversation)
    ] == [
        0,
        0,
        0,
        0,
        0,
    ]

    anew = await taken_in(db, incoming("3"), now=later + KEPT_FOR)
    made = await guest_of(db, anew)
    assert anew != chat_id
    assert made is not None
    assert made.id != guest.id


async def test_a_message_that_comes_while_the_sweep_holds_its_guest_makes_the_chat_anew(
    migrated: str,
) -> None:
    """The sweep takes its batch `FOR UPDATE SKIP LOCKED` and deletes it in the same
    transaction: the message's keeping of its guest waits for it, finds the guest gone
    once it has committed, and makes the chat anew. A sweep that comes while the message
    holds the guest skips it, and finds it kept."""
    engine = create_engine(migrated)
    database = create_session_factory(engine)
    try:
        async with database() as db:
            chat_id = await taken_in(db, incoming("1"))
        expired = NOON + KEPT_FOR + timedelta(minutes=1)
        async with database() as sweeping, database() as looking, database() as watching:
            assert await sessions.delete_expired(sweeping, now=expired) == (1, 0)
            taking = asyncio.create_task(taken_in(looking, incoming("2"), now=expired))
            await until_waiting_for_a_lock(watching, 1)
            await sweeping.commit()
            anew = await asyncio.wait_for(taking, 5)

        async with database() as db:
            assert anew != chat_id
            made = await guest_of(db, anew)
            assert made is not None
            assert made.expires_at == expired + KEPT_FOR
            assert await count(db, ChannelMessage) == 1

        # The other way round: the message holds the guest, and the sweep skips it.
        later = expired + timedelta(days=1)
        async with database() as holding, database() as db:
            await inbox.take_in(
                holding,
                incoming("3"),
                channel="telegram",
                account="7421936508",
                now=later,
                new_id=new_id,
                admits=admitted,
            )
            skipped = await sessions.delete_expired(db, now=expired + KEPT_FOR)
            await db.commit()
            await holding.commit()
            after = await sessions.delete_expired(db, now=expired + KEPT_FOR)
            await db.commit()
            kept = await guest_of(db, anew)

        assert (skipped, after) == ((0, 0), (0, 0))
        assert kept is not None
        assert kept.expires_at == later + KEPT_FOR
    finally:
        await engine.dispose()


async def test_a_new_question_follows_the_answer_its_conversation_ends_at(db: AsyncSession) -> None:
    """Or, where it ends at a question that got no answer, takes that question's place."""
    _, guest = await sessions.start_guest_session(db, now=NOON)
    begun = await turns.ask(
        db,
        user_id=guest.user_id,
        conversation_id=new_id(),
        message_id=new_id(),
        parent_id=None,
        parts=[TextPart(text="First")],
        model="standard",
        thinking=False,
        turn_id=new_id(),
        now=NOON,
    )
    await db.commit()
    conversation_id = begun.conversation.id

    unanswered = await inbox.follows(db, conversation_id)
    answer = await tree.append(
        db,
        begun.conversation,
        message_id=new_id(),
        parent_id=begun.turn.question_id,
        role="assistant",
        parts=[TextPart(text="An answer.")],
        now=NOON,
    )
    await db.commit()

    assert unanswered is None
    assert await inbox.follows(db, conversation_id) == answer.id
    assert await inbox.follows(db, new_id()) is None
