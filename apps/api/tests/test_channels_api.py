"""The installation's Telegram bot, end to end: the app polls a stand-in for Telegram at
the transport's level (`test_telegram.StandIn`), takes each private message in, answers
it with the models file's default model as a question in the page is, under the same
limits, shows the answer while it is written, as drafts whose Stop stops it, and sends it
back, drawn from its Markdown as a rich message, and Actio's own sentences as plain texts;
answers a request for a person with a sentence of Actio's own, asking no model; answers
nothing in a chat a person has taken over, and keeps what it writes for them; and
answers several messages sent in a burst as one, once the chat has fallen quiet. No test
asks Telegram, and none sleeps through a wait: the channels' pauses are noted, and waited
out at once, and so are the waits for a chat to fall quiet, but where a test holds them
itself (`HeldQuiet`).

Whatever a test here does, no line of the log holds the token or a chat's id on Telegram,
at any level."""

import asyncio
import logging
import re
import threading
from collections.abc import AsyncGenerator, Callable, Sequence
from datetime import timedelta
from typing import Any

import pytest
from apps.api.tests.test_channels import admitted, an_account, lines_kept
from apps.api.tests.test_documents import NOON
from apps.api.tests.test_handover import statements
from apps.api.tests.test_keys_api import DENIZ
from apps.api.tests.test_search import a_document
from apps.api.tests.test_telegram import SECRET, TOKEN, StandIn, client_of, refusal
from apps.api.tests.test_turns_documents_api import (
    CHAIN,
    HANDBOOK,
    TYRES,
    Embedding,
    blocks_in,
    found_for_question,
    last_said,
    quoted,
    recorded_of,
)
from pydantic import SecretStr
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from valkey.asyncio import Valkey

from actio.catalog import Catalog, Embedder
from actio.channels import arrivals, drawing, handover, inbox, person, replies, telegram
from actio.channels.models import ChannelChat, ChannelMessage
from actio.channels.replies import GREETING, NEW_CONVERSATION, UNREADABLE
from actio.chat import context, conversations, starting, turns
from actio.chat.answering import EXPLANATIONS
from actio.chat.models import Conversation, Message, Turn
from actio.chat.running import TurnRunner
from actio.core.budget import Budgets
from actio.core.database import create_engine, create_session_factory
from actio.core.ids import new_id
from actio.core.rate_limit import Rate
from actio.core.settings import Settings
from actio.identity import accounts
from actio.identity.models import User
from actio.knowledge import base
from actio.usage.limits import UsageLimits
from actio.usage.models import UsageEntry
from actio_llm import (
    Assistant,
    ChatRequest,
    Finish,
    FinishReason,
    ProviderUnavailableError,
    ReasoningDelta,
    StreamEvent,
    System,
    TextDelta,
    Usage,
)
from actio_llm import (
    User as Asked,
)

# Each test's app works on a migrated database of its own.
pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("migrated")]

PATIENCE_S = 10.0

DONE = Finish(FinishReason.STOP, Usage(input_tokens=5, output_tokens=4))

ADA = 734_219_865_311
"""A chat's id on Telegram: a person's, as large as Telegram's ids come, so that it can't
stand in the log by chance."""

BOB = 734_219_865_377

DESK = {"desk": {"title": "Desk", "inbox": True}}
"""A plan beside the tests' two, `guest` and `member`, which don't open the inbox: one for
the people who answer the chats."""


async def until(done: Callable[[], bool], *, within: float = PATIENCE_S) -> None:
    """Wait until `done()` holds: the test fails after `within` seconds."""
    async with asyncio.timeout(within):
        while not done():  # noqa: ASYNC110 - what is waited for is noted by the stand-in
            await asyncio.sleep(0.01)


@pytest.fixture
def quiets() -> list[float]:
    """What each wait for a chat to fall quiet was asked for, in seconds, in order, where
    the test doesn't hold them itself (`HeldQuiet`): a list of their own, apart from the
    channels' pauses (`waits`)."""
    return []


@pytest.fixture(autouse=True)
def waits(monkeypatch: pytest.MonkeyPatch, quiets: list[float]) -> list[float]:
    """Every pause the channels make, in seconds, noted and waited out at once; every
    wait for a chat to fall quiet over at once, with nothing said to have arrived, noted
    in `quiets`; and a poll that waits a second for an update at the most: in every test
    here."""
    noted: list[float] = []

    async def noting(seconds: float) -> None:
        noted.append(seconds)
        await asyncio.sleep(0)

    async def over_at_once(arrived: asyncio.Event, seconds: float) -> bool:  # noqa: ARG001
        quiets.append(seconds)
        await asyncio.sleep(0)
        return False

    monkeypatch.setattr(replies, "pause", noting)
    monkeypatch.setattr(replies, "quiet", over_at_once)
    monkeypatch.setattr(telegram, "POLLED_FOR_S", 1)
    return noted


class HeldQuiet:
    """The wait for a chat to fall quiet, held by the test: it is over once the test says
    that its time ran out (`over`), and then every later one at once; and, as the real
    one is, as soon as a message arrives. A test whose messages are to be answered as one
    holds it until each was kept: with a wait that is over at once, whether two messages
    kept a moment apart are one burst is which coroutine runs first."""

    def __init__(self) -> None:
        self.asked: list[float] = []
        """What each wait was asked for, in seconds, in order."""
        self.over = asyncio.Event()

    async def __call__(self, arrived: asyncio.Event, seconds: float) -> bool:
        self.asked.append(seconds)
        ending = [asyncio.create_task(event.wait()) for event in (arrived, self.over)]
        try:
            await asyncio.wait(ending, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for each in ending:
                each.cancel()
        return arrived.is_set()


@pytest.fixture
def held_quiet(monkeypatch: pytest.MonkeyPatch, waits: list[float]) -> HeldQuiet:  # noqa: ARG001 - first, so that this one stands
    """The channels' waits for a chat to fall quiet, held by the test."""
    held = HeldQuiet()
    monkeypatch.setattr(replies, "quiet", held)
    return held


@pytest.fixture
def stand_in() -> StandIn:
    return StandIn()


@pytest.fixture
def with_bot(settings: Settings) -> Settings:
    """The test's settings, with a bot's made-up token, answering for nobody named,
    whatever the shell says."""
    return settings.model_copy(
        update={"telegram_bot_token": SecretStr(TOKEN), "channels_answer_for": None}
    )


def answering_for(with_bot: Settings, name: str) -> Settings:
    """The settings of a bot that answers for `name`."""
    return with_bot.model_copy(update={"channels_answer_for": name})


def chat_passages(name: str) -> str:
    """The paragraph a chat's model shown passages is told last, with `name`."""
    return context.CHAT_PASSAGES.replace("{name}", name)


@pytest.fixture(autouse=True)
def _nothing_of_telegram_in_the_log(caplog: pytest.LogCaptureFixture, logged: Any) -> Any:
    caplog.set_level(logging.DEBUG)
    yield
    said = logged()
    for secret in (SECRET, str(ADA), str(BOB)):
        assert secret not in said


@pytest.fixture
def bot(start_app: Any, with_bot: Settings, stand_in: StandIn, lineup: Any) -> Callable[..., Any]:
    """Start the app with the bot, its models the `lineup`'s, on the test's settings with
    a token, or on those given; `plans` as a test needs them; and `embedder` its model
    that embeds texts, none unless given."""

    async def started(
        *,
        settings: Settings | None = None,
        plans: Any = None,
        titles: str | None = None,
        embedder: Embedder | None = None,
    ) -> Any:
        return await start_app(
            settings or with_bot,
            catalog=lineup.catalog(titles=titles, embedder=embedder),
            plans=plans,
            telegram=client_of(stand_in),
        )

    return started


def said_by(caplog: pytest.LogCaptureFixture, module: str) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == module]


async def rows(db: AsyncSession, table: type) -> int:
    counted = await db.scalar(select(func.count()).select_from(table)) or 0
    await db.commit()
    return counted


async def waiting(db: AsyncSession) -> int:
    counted = (
        await db.scalar(
            select(func.count())
            .select_from(ChannelMessage)
            .where(ChannelMessage.settled_at.is_(None))
        )
        or 0
    )
    await db.commit()
    return counted


async def settled(db: AsyncSession) -> None:
    """Wait until no message waits: it is settled just after its answer was sent."""
    async with asyncio.timeout(PATIENCE_S):
        while await waiting(db):  # noqa: ASYNC110 - what is waited for is a row's change
            await asyncio.sleep(0.01)


def history(request: ChatRequest) -> list[Any]:
    """What a model was asked with, but its instructions."""
    return list(request.messages[1:])


async def message_ids(db: AsyncSession) -> list[Any]:
    """The ids of the messages kept, in the order they came in."""
    found = list(await db.scalars(select(ChannelMessage.id).order_by(ChannelMessage.arrival)))
    await db.commit()
    return found


async def statuses(db: AsyncSession) -> list[str]:
    """The turns' statuses, in the order they began."""
    found: list[str] = [*await db.scalars(select(Turn.status).order_by(Turn.created_at, Turn.id))]
    await db.commit()
    return found


async def texts_kept(db: AsyncSession) -> list[str | None]:
    """The text each message is kept with, in the order they came in: `None` for one that
    is settled."""
    found = list(await db.scalars(select(ChannelMessage.text).order_by(ChannelMessage.arrival)))
    await db.commit()
    return found


async def sent_in_a_burst(stand_in: StandIn, *said: str | None, chat: int = ADA) -> None:
    """Send the chat's messages a moment apart, `None` a photo, and wait until each was
    kept: the poll that confirms the last one has come."""
    for each in said:
        last = stand_in.message(chat, each)
    await until(lambda: last["update_id"] + 1 in stand_in.offsets)


def htmls_of(drafts: list[dict[str, Any]]) -> list[str]:
    """The HTML of each draft, in order."""
    return [draft["rich_message"]["html"] for draft in drafts]


# --- A message answered ---------------------------------------------------------------


async def test_a_private_message_is_answered_by_the_default_model_and_settled(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession
) -> None:
    """Asked as a question in the page is, of a guest of its own, and the answer sent
    drawn, as a rich message, which no preview is made of, with nothing plain; the bot's
    commands said once; the update confirmed once it was kept; while the turn ran, the
    chat was told an answer is being written; and no title asked for, though a model is
    named for titles, nor anything kept of the message once it was answered but its
    question."""
    model = lineup.add("standard", TextDelta("A saddle, https://example.org"), DONE)
    await bot(titles="standard")
    update = stand_in.message(ADA, "Name a bike part.")

    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await until(lambda: stand_in.offsets[-1] == update["update_id"] + 1)

    [sent] = stand_in.drawn(ADA)
    assert sent == {
        "chat_id": ADA,
        "rich_message": {"html": "<p>A saddle, https://example.org</p>"},
    }
    assert stand_in.sent() == []
    [request] = model.requests
    assert history(request) == [Asked("Name a bike part.")]
    assert stand_in.calls("setMyCommands") == 1
    assert stand_in.calls("sendChatAction") >= 1
    await settled(db)
    [turn] = (await db.scalars(select(Turn))).all()
    assert (turn.status, turn.model) == ("completed", "standard")
    guest = await db.scalar(select(User))
    assert guest is not None
    assert guest.is_guest
    kept = await db.scalar(select(ChannelMessage.text))
    assert kept is None
    jobs = await db.scalar(text("SELECT count(*) FROM procrastinate_jobs"))
    assert jobs == 0


async def test_a_chats_second_message_is_answered_with_the_first_in_its_history(
    bot: Any, stand_in: StandIn, lineup: Any
) -> None:
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    stand_in.message(ADA, "And another?")
    await until(lambda: len(stand_in.drawn(ADA)) == 2)

    assert history(model.requests[1]) == [
        Asked("Name a bike part."),
        Assistant("A saddle."),
        Asked("And another?"),
    ]


@pytest.mark.parametrize("name", [None, "Velora Cycles"], ids=["nobody named", "a name"])
async def test_a_chats_model_is_told_it_is_the_assistant_of_whom_the_installation_answers_for(
    bot: Any, stand_in: StandIn, lineup: Any, with_bot: Settings, clock: Any, name: str | None
) -> None:
    """In the place of the page's first sentence (ADR 0081), the rest as a page's turn's:
    the settings' name, or "this service" where they name nobody."""
    model = lineup.add("standard", TextDelta("Velora's assistant."), DONE)
    await bot(settings=with_bot.model_copy(update={"channels_answer_for": name}))
    stand_in.message(ADA, "Who are you?")

    await until(lambda: len(stand_in.drawn(ADA)) == 1)

    [request] = model.requests
    assert request.messages == [
        System(context.instructions(clock.now, chat=context.Chat(name))),
        Asked("Who are you?"),
    ]
    assert context.HELPFUL not in request.messages[0].content
    assert (name or context.NOBODY) in request.messages[0].content


async def test_a_chats_model_is_told_no_accounts_instructions_and_none_are_read_for_it(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, clock: Any
) -> None:
    """A chat's guest has no session to write any in, nor to choose a style in. Given both
    in the database all the same, its model is told a chat's words, to the character, and
    the turn's start never asks for either (ADR 0098, ADR 0099)."""
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)
    own = {"instructions": "Always answer in Turkish.", "style": "formal"}
    await db.execute(update(User).values(own))
    await db.commit()

    with statements() as sent:
        stand_in.message(ADA, "And another?")
        await until(lambda: len(stand_in.drawn(ADA)) == 2)
        await settled(db)

    assert model.requests[1].messages == [
        System(context.instructions(clock.now, chat=context.Chat())),
        Asked("Name a bike part."),
        Assistant("A saddle."),
        Asked("And another?"),
    ]
    assert any("FROM users" in statement or "UPDATE users" in statement for statement in sent)
    for column in ("users.instructions", "users.style"):
        assert [statement for statement in sent if column in statement] == []


OF_A_PERSON = "Is there someone at Velora who can take over this chat?"
"""A question that speaks of a person, and is no request by the rules: a model answers it."""


@pytest.mark.parametrize(
    "said",
    [(OF_A_PERSON,), ("My order is late.", OF_A_PERSON)],
    ids=["one message", "a burst whose second message does"],
)
async def test_a_question_that_speaks_of_a_person_has_its_model_told_of_one_and_the_next_not(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    clock: Any,
    held_quiet: HeldQuiet,
    said: tuple[str, ...],
) -> None:
    """`CHAT_PERSON` after who it is (ADR 0090), by the whole question, whatever number of
    messages it is made of. The chat's next question speaks of nobody, and its model is
    told what a chat's is otherwise, though the one before is in its history. Neither is a
    request: Actio says nothing itself, and the chat has asked for nobody."""
    model = lineup.add("standard", TextDelta("You can ask for one."), DONE)
    await bot()
    await sent_in_a_burst(stand_in, *said)
    held_quiet.over.set()
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    stand_in.message(ADA, "What does that one cost?")
    await until(lambda: len(stand_in.drawn(ADA)) == 2)

    questions = [history(request)[-1] for request in model.requests]
    assert questions == [Asked("\n".join(said)), Asked("What does that one cost?")]
    of_one, of_nobody = [request.messages[0] for request in model.requests]
    chat = context.Chat()
    assert of_one == System(context.instructions(clock.now, chat=chat, of_a_person=True))
    assert context.CHAT_PERSON in of_one.content
    assert of_nobody == System(context.instructions(clock.now, chat=chat))
    assert context.CHAT_PERSON not in of_nobody.content
    assert stand_in.sent(ADA) == []
    assert await persons_asked_at(db) == [None]


class ByQuestion:
    """A model that echoes each question, and holds the ones that say `hold` until `go`
    is set."""

    def __init__(self) -> None:
        self.go = asyncio.Event()
        self.requests: list[ChatRequest] = []

    async def stream(self, request: ChatRequest) -> AsyncGenerator[StreamEvent]:
        self.requests.append(request)
        last = request.messages[-1]
        assert isinstance(last, Asked)
        if "hold" in last.content:
            await self.go.wait()
        yield TextDelta(f"Echo: {last.content}")
        yield DONE


async def test_two_chats_are_answered_beside_each_other_and_one_chats_messages_in_order(
    bot: Any, stand_in: StandIn, lineup: Any
) -> None:
    """Ada's first question is held; Bob's is answered meanwhile; Ada's second waits for
    her first, and is asked with it in its history."""
    model = ByQuestion()
    lineup.offer("standard", model)
    await bot()
    stand_in.message(ADA, "hold on to this")
    await until(lambda: len(model.requests) == 1)
    stand_in.message(ADA, "And then?")
    stand_in.message(BOB, "Hi")

    await until(lambda: stand_in.htmls(BOB) == ["<p>Echo: Hi</p>"])
    assert stand_in.htmls(ADA) == []
    model.go.set()
    await until(lambda: len(stand_in.htmls(ADA)) == 2)

    assert stand_in.htmls(ADA) == ["<p>Echo: hold on to this</p>", "<p>Echo: And then?</p>"]
    assert history(model.requests[-1])[0] == Asked("hold on to this")


async def test_an_update_delivered_twice_is_answered_once(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession
) -> None:
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    await bot()
    update = stand_in.message(ADA, "Name a bike part.")
    stand_in.deliver(update)

    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await until(lambda: stand_in.offsets[-1] == update["update_id"] + 1)
    await asyncio.sleep(0.1)

    assert len(model.requests) == 1
    assert len(stand_in.drawn(ADA)) == 1
    assert await rows(db, ChannelMessage) == 1


async def test_an_update_is_confirmed_only_once_it_was_kept(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    waits: list[float],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Postgres fails the first time: the message is tried again after a pause, with no
    poll meanwhile that would confirm it, and is kept and answered, once."""
    lineup.add("standard", TextDelta("A saddle."), DONE)
    taking_in = inbox.take_in
    failed: list[bool] = []

    async def failing_once(*args: Any, **kwargs: Any) -> Any:
        if not failed:
            failed.append(True)
            raise OperationalError("INSERT", {}, ConnectionError())
        assert stand_in.offsets == [None]
        return await taking_in(*args, **kwargs)

    monkeypatch.setattr(inbox, "take_in", failing_once)
    await bot()
    update = stand_in.message(ADA, "Name a bike part.")

    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await until(lambda: stand_in.offsets[-1] == update["update_id"] + 1)

    assert failed == [True]
    assert arrivals.PAUSES_S[0] in waits
    assert await rows(db, ChannelMessage) == 1


# --- An answer drawn ----------------------------------------------------------------

MARKDOWN = (
    "# Parts\n\nA **saddle** and `a chain`, see [the shop](https://example.com/shop):\n\n"
    "- one\n- two\n\n| Part | Grams |\n|:-|-:|\n| Saddle | 250 |\n\n<u>Ada's</u> order"
)
"""An answer as a model writes one: its formatting, and a tag of its own."""


async def test_an_answers_markdown_is_sent_as_one_rich_message_of_the_writers_html(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession
) -> None:
    """The HTML is `drawing`'s, the tag the model wrote is text, and nothing goes plain."""
    lineup.add("standard", TextDelta(MARKDOWN), DONE)
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)

    assert stand_in.htmls(ADA) == [drawing.telegram_html(MARKDOWN)]
    assert stand_in.htmls(ADA) == [
        "<h1>Parts</h1><p>A <b>saddle</b> and <code>a chain</code>, see"
        ' <a href="https://example.com/shop">the shop</a>:</p><ul><li>one</li><li>two</li></ul>'
        '<table><thead><tr><th align="left">Part</th><th align="right">Grams</th></tr></thead>'
        '<tbody><tr><td align="left">Saddle</td><td align="right">250</td></tr></tbody></table>'
        "<p>&lt;u&gt;Ada's&lt;/u&gt; order</p>"
    ]
    assert stand_in.sent() == []


async def test_an_answer_the_channel_wont_draw_is_sent_as_its_markdown_with_one_line(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Telegram refuses the rich message, 400: the answer goes as its Markdown, as written,
    with no preview, and the message is settled; the log says the message's id and the
    status, and nothing of the answer."""
    lineup.add("standard", TextDelta(MARKDOWN), DONE)
    stand_in.fail("sendRichMessage", refusal(400))
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: len(stand_in.sent(ADA)) == 1)
    await settled(db)

    assert stand_in.calls("sendRichMessage") == 1
    assert stand_in.sent(ADA) == [
        {"chat_id": ADA, "text": MARKDOWN, "link_preview_options": {"is_disabled": True}}
    ]
    [line] = said_by(caplog, replies.__name__)
    assert re.fullmatch(
        r"message [0-9a-f-]{36}: the channel won't draw a part of its answer \(status 400\):"
        r" it is sent as its text",
        line,
    )
    for said in ("saddle", "Parts", "Grams", "Ada's"):
        assert said not in caplog.text


async def test_a_part_too_long_to_draw_is_sent_as_its_text_cut_into_messages(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A block longer than a rich message takes is never sent drawn: as its text, cut into
    the parts a plain message takes, with a line; the blocks around it are drawn."""
    long = "x" * (drawing.DRAWN_AT_MOST + 1)
    lineup.add("standard", TextDelta(f"**Before.**\n\n{long}\n\nAfter."), DONE)
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: len(stand_in.messages(ADA)) == 10)
    await settled(db)

    assert stand_in.messages(ADA) == [
        ("html", "<p><b>Before.</b></p>"),
        *(("text", part) for part in replies.cut(long)),
        ("html", "<p>After.</p>"),
    ]
    assert len(replies.cut(long)) == 8
    [line] = said_by(caplog, replies.__name__)
    assert line.endswith(": a part of its answer is too long to draw: it is sent as its text")


@pytest.mark.parametrize("over", [0, 1], ids=["at the bound", "a character over it"])
async def test_two_blocks_are_one_rich_message_up_to_telegrams_bound_and_two_past_it(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, over: int
) -> None:
    """`drawing.DRAWN_AT_MOST`, which the bot's `Replies` is told, whatever another
    channel's is."""
    first = "a" * 15_000
    second = "b" * (drawing.DRAWN_AT_MOST - len(first) - len("\n\n") + over)
    lineup.add("standard", TextDelta(f"{first}\n\n{second}"), DONE)
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: len(stand_in.drawn(ADA)) == 1 + over)
    await settled(db)

    paragraphs = [f"<p>{first}</p>", f"<p>{second}</p>"]
    assert stand_in.htmls(ADA) == (paragraphs if over else ["".join(paragraphs)])
    assert stand_in.sent() == []


async def test_a_failed_turn_that_wrote_words_sends_them_drawn_then_its_explanation_plain(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession
) -> None:
    """What the model wrote, drawn, then Actio's own sentence, a message of its own, plain
    and with no preview."""
    lineup.add("standard", TextDelta("A **sad**"), ProviderUnavailableError("busy"))
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: len(stand_in.messages(ADA)) == 2)
    await settled(db)

    assert stand_in.messages(ADA) == [
        ("html", "<p>A <b>sad</b></p>"),
        ("text", EXPLANATIONS["model_unavailable"]),
    ]
    assert stand_in.sent(ADA)[0]["link_preview_options"] == {"is_disabled": True}


# --- Commands and what can't be read -----------------------------------------------


async def test_start_greets_and_new_starts_a_new_conversation_and_neither_asks_a_model(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession
) -> None:
    """The greeting and the new conversation's sentence are Actio's own: plain, with no
    preview; the answers are drawn."""
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    await bot()
    for said in ("/start", "Name a bike part.", "/new@actio_test_bot", "And another?"):
        stand_in.message(ADA, said)
    await until(lambda: len(stand_in.messages(ADA)) == 4)

    assert stand_in.messages(ADA) == [
        ("text", GREETING),
        ("html", "<p>A saddle.</p>"),
        ("text", NEW_CONVERSATION),
        ("html", "<p>A saddle.</p>"),
    ]
    assert stand_in.sent(ADA)[0] == {
        "chat_id": ADA,
        "text": GREETING,
        "link_preview_options": {"is_disabled": True},
    }
    assert [history(request) for request in model.requests] == [
        [Asked("Name a bike part.")],
        [Asked("And another?")],
    ]
    assert await rows(db, Conversation) == 2
    assert "30 days" in GREETING
    assert "/new" in GREETING


async def test_start_greets_as_the_assistant_of_whom_the_installation_answers_for(
    bot: Any, stand_in: StandIn, lineup: Any, with_bot: Settings
) -> None:
    """With a name in the settings, the greeting names it (ADR 0081), plain, and asks no
    model; without one it is `GREETING`, above."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    await bot(settings=answering_for(with_bot, "Velora Cycles"))
    stand_in.message(ADA, "/start")

    await until(lambda: len(stand_in.messages(ADA)) == 1)

    assert stand_in.messages(ADA) == [("text", replies.greeting("Velora Cycles"))]
    assert replies.greeting("Velora Cycles") != GREETING
    assert model.requests == []


async def test_a_photo_is_answered_that_only_text_can_be_read(
    bot: Any, stand_in: StandIn, lineup: Any
) -> None:
    model = lineup.add("standard", TextDelta("Never."), DONE)
    await bot()
    stand_in.message(ADA)

    await until(lambda: stand_in.texts(ADA) == [UNREADABLE])
    assert model.requests == []


async def test_a_groups_message_and_a_bots_are_passed_over_and_confirmed(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession
) -> None:
    lineup.add("standard", TextDelta("A saddle."), DONE)
    await bot()
    stand_in.message(-100_200_300, "Hi all", chat_type="group")
    stand_in.message(BOB, "I am a bot", from_bot=True)
    last = stand_in.message(ADA, "Name a bike part.")

    await until(lambda: len(stand_in.drawn()) == 1)
    await until(lambda: stand_in.offsets[-1] == last["update_id"] + 1)

    assert stand_in.htmls(ADA) == ["<p>A saddle.</p>"]
    assert stand_in.sent() == []
    assert await rows(db, ChannelChat) == 1


# --- A person asked for -----------------------------------------------------------


async def persons_asked_at(db: AsyncSession) -> list[Any]:
    """When each chat first asked for a person, by the chats' ids."""
    found = list(await db.scalars(select(ChannelChat.person_asked_at).order_by(ChannelChat.id)))
    await db.commit()
    return found


ONE_MAY_OR_NONE = pytest.mark.parametrize(
    ("plan", "sentences"),
    [(None, replies.NO_PERSON), ("desk", replies.PERSON_MAY)],
    ids=["no account may take the chat over", "an account may"],
)
"""An account of the installation's on the accounts' plan, which doesn't open the inbox, or
on `DESK`'s, which does; and what a request for a person is answered with then, by its
language."""


@pytest.mark.parametrize(
    ("asked", "language"),
    [("I want to talk to a human, please.", "en"), ("BIR INSANLA GORUSMEK ISTIYORUM", "tr")],
    ids=["in English", "in Turkish, in capitals and without its letters"],
)
@ONE_MAY_OR_NONE
async def test_a_request_for_a_person_is_answered_in_its_language_and_asks_no_model(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    plans_with: Any,
    db: AsyncSession,
    with_bot: Settings,
    clock: Any,
    monkeypatch: pytest.MonkeyPatch,
    asked: str,
    language: person.Language,
    plan: str | None,
    sentences: dict[person.Language, str],
) -> None:
    """Recognised by rules (ADR 0082): Actio's own sentence, in the request's language, by
    whether an account may take the chat over (ADR 0090), sent once, plain and with no
    preview, no draft before it, and the message settled. No model is asked, no turn begun,
    nothing kept of a conversation or in the usage ledger, nothing held, and nothing counted
    against the pace: the one question an hour it allows is the next message's, answered by
    the model. The chat keeps when it asked, and what it wrote to ask as a line of its own
    (ADR 0086), which the message, settled, holds no more."""
    reserved: list[Any] = []
    reserving = UsageLimits.reserve

    async def noting(self: UsageLimits, *args: Any, **kwargs: Any) -> Any:
        reserved.append(args)
        return await reserving(self, *args, **kwargs)

    monkeypatch.setattr(UsageLimits, "reserve", noting)
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    await bot(
        settings=with_bot.model_copy(update={"limit_turns_per_user": Rate.parse("1/hour")}),
        plans=plans_with(plans=DESK),
    )
    await an_account(db, plan=plan)
    stand_in.message(ADA, asked)

    await until(lambda: len(stand_in.sent(ADA)) == 1)
    await settled(db)

    assert stand_in.sent(ADA) == [
        {
            "chat_id": ADA,
            "text": sentences[language],
            "link_preview_options": {"is_disabled": True},
        }
    ]
    assert stand_in.drawn() == []
    assert stand_in.drafts(ADA) == []
    assert model.requests == []
    assert reserved == []
    assert [await rows(db, table) for table in (Turn, Message, Conversation, UsageEntry)] == [
        0,
        0,
        0,
        0,
    ]
    assert await persons_asked_at(db) == [clock.now]
    [message] = await message_ids(db)
    line = (message, await db.scalar(select(ChannelChat.id)), asked, clock.now)
    assert await lines_kept(db) == [line]
    assert await texts_kept(db) == [None]

    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)

    assert stand_in.htmls(ADA) == ["<p>A saddle.</p>"]
    assert history(model.requests[0]) == [Asked("Name a bike part.")]
    assert await lines_kept(db) == [line]


async def test_a_second_request_for_a_person_is_answered_again_and_keeps_the_first_time(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, clock: Any
) -> None:
    """Each in its own language; the chat keeps the time of the first."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    await bot()
    first = clock.now
    stand_in.message(ADA, "I need a real person")
    await until(lambda: len(stand_in.sent(ADA)) == 1)
    await settled(db)
    clock.advance(hours=2)
    stand_in.message(ADA, "temsilci lütfen")

    await until(lambda: len(stand_in.sent(ADA)) == 2)
    await settled(db)

    assert stand_in.texts(ADA) == [replies.NO_PERSON["en"], replies.NO_PERSON["tr"]]
    assert await persons_asked_at(db) == [first]
    assert model.requests == []


async def test_what_a_request_for_a_person_is_answered_follows_the_accounts_from_one_to_the_next(
    bot: Any, stand_in: StandIn, lineup: Any, plans_with: Any, db: AsyncSession
) -> None:
    """Asked at every request, and never kept (ADR 0090): nobody has an account; one signs
    up, on the accounts' plan, which doesn't open the inbox; is put on one that does, and
    taken off it again; is put on it once more, and deleted. Each change holds from the
    chat's next request, in the same process."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    browser = await bot(plans=plans_with(plans=DESK))

    async def answered() -> str:
        """What the chat's next request is answered with."""
        already = len(stand_in.sent(ADA))
        stand_in.message(ADA, "Get me a human")
        await until(lambda: len(stand_in.sent(ADA)) > already)
        await settled(db)
        [sentence] = stand_in.texts(ADA)[already:]
        return sentence

    async def put_on(plan: str | None) -> None:
        await accounts.put_on_plan(db, email=DENIZ["email"], plan=plan)
        await db.commit()

    nobody = await answered()
    assert (await browser.post("/api/account", json=DENIZ)).status_code == 201
    signed_up = await answered()
    await put_on("desk")
    on_the_desk = await answered()
    await put_on(None)
    off_it = await answered()
    await put_on("desk")
    on_it_again = await answered()
    await db.execute(delete(User).where(User.email == DENIZ["email"]))
    await db.commit()
    deleted = await answered()

    nobody_can, someone_may = replies.NO_PERSON["en"], replies.PERSON_MAY["en"]
    assert [nobody, signed_up, on_the_desk, off_it, on_it_again, deleted] == [
        nobody_can,
        nobody_can,
        someone_may,
        nobody_can,
        someone_may,
        nobody_can,
    ]
    assert model.requests == []


async def test_after_a_request_for_a_person_the_bot_goes_on_answering_in_the_same_conversation(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, clock: Any
) -> None:
    """Nobody has taken the chat over: the question after the request is asked of the
    model, in the conversation of the question before it, with nothing of the request in
    its history; and the mark stays."""
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    await bot()
    for said in ("Name a bike part.", "Can I speak to somebody?", "And another?"):
        stand_in.message(ADA, said)

    await until(lambda: len(stand_in.messages(ADA)) == 3)
    await settled(db)

    assert stand_in.messages(ADA) == [
        ("html", "<p>A saddle.</p>"),
        ("text", replies.NO_PERSON["en"]),
        ("html", "<p>A saddle.</p>"),
    ]
    assert history(model.requests[1]) == [
        Asked("Name a bike part."),
        Assistant("A saddle."),
        Asked("And another?"),
    ]
    assert await rows(db, Conversation) == 1
    assert await persons_asked_at(db) == [clock.now]


async def test_new_keeps_the_mark_and_stays_a_command_whatever_follows_it(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, clock: Any
) -> None:
    """`/new` lets go of the conversation and leaves the mark as it was, though it is
    followed by a request for a person."""
    lineup.add("standard", TextDelta("Never."), DONE)
    await bot()
    for said in ("Get me a human", "/new give me a human"):
        stand_in.message(ADA, said)

    await until(lambda: len(stand_in.sent(ADA)) == 2)
    await settled(db)

    assert stand_in.texts(ADA) == [replies.NO_PERSON["en"], NEW_CONVERSATION]
    assert await persons_asked_at(db) == [clock.now]


async def test_a_message_that_only_mentions_a_person_is_a_question_and_leaves_the_mark_empty(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession
) -> None:
    model = lineup.add("standard", TextDelta("Up to 120 kg."), DONE)
    await bot()
    stand_in.message(ADA, "Can a person of 120 kg ride this bike?")

    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)

    assert history(model.requests[0]) == [Asked("Can a person of 120 kg ride this bike?")]
    assert stand_in.sent(ADA) == []
    assert await persons_asked_at(db) == [None]


async def test_a_question_a_command_and_a_photo_keep_no_line(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession
) -> None:
    """A question is its conversation's, and the others are nobody's request: also a
    command that a request follows, and a question that mentions a person."""
    lineup.add("standard", TextDelta("A saddle."), DONE)
    await bot()
    said = (
        "/start",
        "Can a person of 120 kg ride this bike?",
        None,
        "/new",
        "Name a bike part.",
        "/new give me a human",
    )
    for each in said:
        stand_in.message(ADA, each)

    await until(lambda: len(stand_in.messages(ADA)) == len(said))
    await settled(db)

    assert await rows(db, ChannelMessage) == len(said)
    assert await lines_kept(db) == []


async def test_a_request_kept_by_a_process_that_died_is_answered_and_is_one_line_still(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, clock: Any
) -> None:
    """The process kept the request as a line, and died before the message was settled:
    it waits, and the next start answers it, and keeps it again."""
    lineup.add("standard", TextDelta("Never."), DONE)
    asked_at = clock.now
    await kept_before(db, asked_at, "Get me a human")
    chat_id = await db.scalar(select(ChannelChat.id))
    assert chat_id is not None
    [request] = await inbox.waiting_messages(db, chat_id, at_most=10)
    await inbox.person_asked(db, [request])
    await db.commit()
    clock.advance(minutes=10)
    await bot()

    await until(lambda: len(stand_in.sent(ADA)) == 1)
    await settled(db)

    assert stand_in.texts(ADA) == [replies.NO_PERSON["en"]]
    assert await lines_kept(db) == [(request.id, chat_id, "Get me a human", asked_at)]
    assert await persons_asked_at(db) == [asked_at]


@ONE_MAY_OR_NONE
async def test_a_request_for_a_person_is_one_line_with_the_chats_id_of_actios_alone(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    plans_with: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
    plan: str | None,
    sentences: dict[person.Language, str],
) -> None:
    """At `info`, whichever sentence it is answered with; the message's text in no line at
    any level, and the chat's id on Telegram neither, which the fixture of every test here
    holds."""
    lineup.add("standard", TextDelta("Never."), DONE)
    await bot(plans=plans_with(plans=DESK))
    await an_account(db, plan=plan)
    stand_in.message(ADA, "Please connect me with a staff member.")

    await until(lambda: len(stand_in.sent(ADA)) == 1)
    await settled(db)

    assert stand_in.texts(ADA) == [sentences["en"]]
    chat_id = await db.scalar(select(ChannelChat.id))
    [record] = [record for record in caplog.records if record.name == replies.__name__]
    assert (record.levelno, record.getMessage()) == (
        logging.INFO,
        f"chat {chat_id}: a person was asked for",
    )
    for said in ("Please connect me with a staff member.", "staff member"):
        assert said not in caplog.text


# --- A chat a person has taken over ----------------------------------------------------


async def taken_over(db: AsyncSession, now: Any) -> Any:
    """Ada's chat, which asked for a person, taken over at `now` by an account of the
    installation's, as the inbox's route leaves it but for its wake. Its id."""
    chat_id = await db.scalar(select(ChannelChat.id))
    assert chat_id is not None
    await handover.take_over(db, chat_id, await an_account(db), now=now)
    await db.commit()
    return chat_id


async def taken_before(db: AsyncSession, now: Any) -> Any:
    """Ada's chat as a process that stopped left it: with a conversation, in which it
    asked for a person at `now` and was told that none could take it over, and taken over
    since. Its id."""
    chat_id = await inbox.take_in(
        db,
        inbox.Incoming(chat=str(ADA), message="a request", text="Get me a human"),
        channel="telegram",
        account=TOKEN.partition(":")[0],
        now=now,
        new_id=new_id,
        admits=admitted,
    )
    requests = await inbox.waiting_messages(db, chat_id, at_most=1)
    await inbox.person_asked(db, requests)
    await inbox.settle(db, [requests[0].id], now=now)
    conversation = await conversations.create(db, new_id(), user_id=requests[0].user_id, now=now)
    await inbox.hold_on_to(db, chat_id, conversation.id, held=None)
    await db.commit()
    return await taken_over(db, now)


def kept_for_a_person(caplog: pytest.LogCaptureFixture) -> list[tuple[int, str]]:
    """The lines that say how many messages of a taken chat were kept, each with its
    level."""
    return [
        (record.levelno, record.getMessage())
        for record in caplog.records
        if record.name == replies.__name__ and "taken it over" in record.getMessage()
    ]


@pytest.mark.parametrize(
    ("said", "counts"),
    [
        (("My brakes squeak",), [1]),
        (("/start",), [1]),
        (("/new",), [1]),
        (("temsilci lütfen",), [1]),
        (("Are you there?", "/new", "Can I speak to somebody?", "My brakes squeak"), [4]),
        (tuple(f"Question {n}" for n in range(12)), [10, 2]),
    ],
    ids=["a question", "a start", "a new", "a request for a person", "several", "twelve"],
)
async def test_what_a_taken_chat_writes_is_kept_for_whoever_took_it_and_never_answered(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    clock: Any,
    quiets: list[float],
    caplog: pytest.LogCaptureFixture,
    said: tuple[str, ...],
    counts: list[int],
) -> None:
    """A question, a command and a request for a person alike (ADR 0087): each a line of
    the chat, by when it came in, and settled, its text emptied. No model is asked, no
    turn begun, nothing sent or shown, and the chat isn't waited for to fall quiet; when
    it asked, and the conversation it is in, stay as they were. One line at `info` for
    each read of the chat, with a count, and no text in any."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    chat_id = await taken_before(db, clock.now)
    asked = select(ChannelChat.person_asked_at, ChannelChat.conversation_id)
    before = (await db.execute(asked)).one()
    [request] = await lines_kept(db)
    clock.advance(minutes=1)
    await kept_before(db, clock.now, *said)
    await bot()

    await settled(db)
    await until(lambda: len(kept_for_a_person(caplog)) == len(counts))

    _, *ids = await message_ids(db)
    written = [(message, chat_id, each, clock.now) for message, each in zip(ids, said, strict=True)]
    assert await lines_kept(db) == [request, *sorted(written)]
    assert await texts_kept(db) == [None] * (len(said) + 1)
    assert model.requests == []
    assert [await rows(db, table) for table in (Turn, Message, UsageEntry)] == [0, 0, 0]
    assert stand_in.messages(ADA, drafts=True) == []
    assert stand_in.calls("sendChatAction") == 0
    assert quiets == []
    assert (await db.execute(asked)).one() == before
    assert kept_for_a_person(caplog) == [
        (
            logging.INFO,
            f"chat {chat_id}: a person has taken it over: {count} of its messages kept for them",
        )
        for count in counts
    ]
    for each in said:
        assert each not in caplog.text


@pytest.mark.parametrize(
    "said",
    [("This is it", None, "Can you see it?"), (None, "This is it", "Can you see it?")],
    ids=["between two texts", "before them"],
)
async def test_a_photo_in_a_taken_chat_is_answered_so_and_the_texts_around_it_are_kept(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    clock: Any,
    said: tuple[str | None, ...],
) -> None:
    """Whoever has the chat, only text can be read, and nobody in the inbox could see the
    photo: it is answered as ever, and is no line."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    await taken_before(db, clock.now)
    clock.advance(minutes=1)
    await kept_before(db, clock.now, *said)
    await bot()

    await settled(db)

    assert stand_in.messages(ADA, drafts=True) == [("text", UNREADABLE)]
    assert {line for _, _, line, _ in await lines_kept(db)} == {
        "Get me a human",
        "This is it",
        "Can you see it?",
    }
    assert model.requests == []


async def test_what_a_taken_chat_writes_is_counted_against_no_pace(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, clock: Any, with_bot: Settings
) -> None:
    """One question an hour, and the chat wrote two while a person had it: the one after
    the hand-back is the first that counts, and is answered."""
    lineup.add("standard", TextDelta("A saddle."), DONE)
    await bot(settings=with_bot.model_copy(update={"limit_turns_per_user": Rate.parse("1/hour")}))
    await sent_in_a_burst(stand_in, "Get me a human")
    await settled(db)
    chat_id = await taken_over(db, clock.now)
    for said in ("My brakes squeak", "And the chain?"):
        await sent_in_a_burst(stand_in, said)
        await settled(db)
    await handover.hand_back(db, chat_id)
    await db.commit()

    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: len(stand_in.messages(ADA)) == 2)

    assert stand_in.messages(ADA) == [
        ("text", replies.NO_PERSON["en"]),
        ("html", "<p>A saddle.</p>"),
    ]


async def test_an_answer_being_written_as_its_chat_is_taken_over_is_sent_and_no_other_is_begun(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, clock: Any
) -> None:
    """The turn ends as it would have. What the chat wrote meanwhile is read once it has,
    and is whoever took the chat's."""
    model = ByQuestion()
    lineup.offer("standard", model)
    await bot()
    await sent_in_a_burst(stand_in, "Get me a human")
    await settled(db)
    stand_in.message(ADA, "hold on to this")
    await until(lambda: len(model.requests) == 1)
    await taken_over(db, clock.now)
    clock.advance(seconds=1)
    await sent_in_a_burst(stand_in, "And then?")
    model.go.set()

    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)

    assert stand_in.messages(ADA) == [
        ("text", replies.NO_PERSON["en"]),
        ("html", "<p>Echo: hold on to this</p>"),
    ]
    assert len(model.requests) == 1
    assert await statuses(db) == ["completed"]
    assert [line for _, _, line, _ in await lines_kept(db)] == ["Get me a human", "And then?"]


async def test_a_chat_taken_over_while_a_turn_its_process_left_is_waited_for_is_asked_no_more(
    open_app: Any,
    with_bot: Settings,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    clock: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A turn its process left `running` is waited for until it may be given up on, a
    minute in which the chat is taken over, after it was read as nobody's: the question is
    asked no second time, and nothing is sent. It is settled, and kept as no line, since
    its conversation holds it."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("A sad"), hold, TextDelta("dle."), DONE)
    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        await sent_in_a_burst(stand_in, "Get me a human")
        await settled(db)
        stand_in.message(ADA, "Name a bike part.")
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    # As a process that was killed leaves it: still running, and silent since.
    await db.execute(
        update(Turn).values(
            status="running",
            finished_at=None,
            answer_id=None,
            alive_at=clock.now - turns.STALE_AFTER,
        )
    )
    await db.commit()
    hold.set()
    waited_for, taken = asyncio.Event(), asyncio.Event()

    async def held_while_taken(seconds: float) -> None:
        if seconds == turns.STALE_AFTER.total_seconds():
            waited_for.set()
            await taken.wait()
        await asyncio.sleep(0)

    monkeypatch.setattr(replies, "pause", held_while_taken)

    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        await asyncio.wait_for(waited_for.wait(), PATIENCE_S)
        await taken_over(db, clock.now)
        taken.set()
        await settled(db)

    assert len(model.requests) == 1
    assert stand_in.messages(ADA) == [("text", replies.NO_PERSON["en"])]
    assert await statuses(db) == ["interrupted"]
    assert [line for _, _, line, _ in await lines_kept(db)] == ["Get me a human"]


async def test_a_chat_handed_back_while_its_question_is_begun_holds_on_to_no_conversation(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    clock: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A question is begun in the conversation its chat held when it was read. Taken over
    and handed back before that question is kept, the chat was told that its next message
    starts a new conversation: the question is answered where it was begun, and the chat
    doesn't hold on to that conversation again."""
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await sent_in_a_burst(stand_in, "Get me a human")
    await settled(db)
    holding_on = inbox.hold_on_to
    handed_back: list[Any] = []

    async def handed_back_first(*args: Any, **kwargs: Any) -> None:
        if not handed_back:
            handed_back.append(await taken_over(db, clock.now))
            await handover.hand_back(db, handed_back[0])
            await db.commit()
        await holding_on(*args, **kwargs)

    monkeypatch.setattr(inbox, "hold_on_to", handed_back_first)

    stand_in.message(ADA, "And another?")
    await until(lambda: len(stand_in.drawn(ADA)) == 2)
    await settled(db)
    stand_in.message(ADA, "And a third?")
    await until(lambda: len(stand_in.drawn(ADA)) == 3)
    await settled(db)

    assert len(handed_back) == 1
    assert [history(request)[-1] for request in model.requests[:2]] == [
        Asked("Name a bike part."),
        Asked("And another?"),
    ]
    assert len(history(model.requests[1])) == 3
    assert history(model.requests[2]) == [Asked("And a third?")]
    assert await rows(db, Conversation) == 2


async def test_once_handed_back_the_bot_answers_in_a_new_conversation_and_a_request_marks_anew(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, clock: Any
) -> None:
    """The next question's model is shown nothing of the conversation before, nor of what
    was written while a person had the chat; and the chat, which has asked for nobody since,
    asks again, is told in that request's language that none can take it over, and is
    marked with that request's time."""
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await sent_in_a_burst(stand_in, "Get me a human")
    await settled(db)
    chat_id = await taken_over(db, clock.now)
    await sent_in_a_burst(stand_in, "Are you there?")
    await settled(db)
    await handover.hand_back(db, chat_id)
    await db.commit()

    clock.advance(hours=1)
    stand_in.message(ADA, "And another?")
    await until(lambda: len(stand_in.drawn(ADA)) == 2)
    await settled(db)

    assert [history(request) for request in model.requests] == [
        [Asked("Name a bike part.")],
        [Asked("And another?")],
    ]
    assert await rows(db, Conversation) == 2
    assert await persons_asked_at(db) == [None]
    clock.advance(hours=1)
    stand_in.message(ADA, "temsilci lütfen")
    await until(lambda: len(stand_in.sent(ADA)) == 2)
    await settled(db)
    assert stand_in.texts(ADA) == [replies.NO_PERSON["en"], replies.NO_PERSON["tr"]]
    assert await persons_asked_at(db) == [clock.now]


# --- Refusals and failures --------------------------------------------------------


async def test_a_question_past_the_usage_limit_is_answered_in_the_pages_words(
    bot: Any, stand_in: StandIn, lineup: Any, plans_with: Any, db: AsyncSession
) -> None:
    """Actio's own sentence: plain, with no preview."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    await bot(plans=plans_with(guest=(1, 10)))
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: len(stand_in.sent(ADA)) == 1)
    assert stand_in.sent(ADA) == [
        {
            "chat_id": ADA,
            "text": "This message alone needs more than your plan allows in a session.",
            "link_preview_options": {"is_disabled": True},
        }
    ]
    assert stand_in.drawn() == []
    assert model.requests == []
    assert await rows(db, Turn) == 0
    assert await waiting(db) == 0


async def test_a_question_past_the_pace_is_answered_in_the_pages_words(
    bot: Any, stand_in: StandIn, lineup: Any, with_bot: Settings, held_quiet: HeldQuiet
) -> None:
    """One question an hour. Three messages sent a moment apart are one question, counted
    once (ADR 0085), and answered; the message after them is the second."""
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    await bot(settings=with_bot.model_copy(update={"limit_turns_per_user": Rate.parse("1/hour")}))
    await sent_in_a_burst(stand_in, "Name a bike part.", "And another?", "And a third?")
    held_quiet.over.set()
    await until(lambda: len(stand_in.messages(ADA)) == 1)
    stand_in.message(ADA, "And one more?")

    await until(lambda: len(stand_in.messages(ADA)) == 2)
    assert stand_in.messages(ADA) == [
        ("html", "<p>A saddle.</p>"),
        ("text", starting.too_fast(3600)),
    ]
    [request] = model.requests
    assert history(request) == [Asked("Name a bike part.\nAnd another?\nAnd a third?")]
    assert starting.too_fast(3600) == "Too many messages in a short time. Try again in 60 minutes."


async def test_a_question_no_model_can_answer_is_answered_in_the_pages_words(
    bot: Any, stand_in: StandIn, lineup: Any
) -> None:
    lineup.add("standard", TextDelta("Never."), DONE, state="missing")
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: stand_in.texts(ADA) == [starting.NOT_READY["missing"]])


async def test_a_question_no_model_has_budget_for_is_answered_in_the_pages_words(
    bot: Any, stand_in: StandIn, lineup: Any, settings: Settings, clock: Any
) -> None:
    lineup.add("standard", TextDelta("Never."), DONE, budget={"requests_a_day": 10})
    budget = lineup.catalog().get("standard").budget
    async with Valkey.from_url(settings.valkey_url.get_secret_value()) as valkey:
        budgets = Budgets(valkey, prefix=f"{settings.valkey_prefix}:b")
        await budgets.add(*((bucket, bucket.size) for bucket in budget.buckets), now=clock.now)
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: len(stand_in.sent(ADA)) == 1)
    # Ten a day, nine of them kept: one comes back every 160 minutes.
    assert stand_in.texts(ADA) == [starting.no_budget("Standard", 9_600)]
    assert starting.no_budget("Standard", 9_600) == (
        "Standard can't take this message right now: this installation has reached a limit"
        " of its models' providers. Try again in 3 hours."
    )


async def test_a_failed_turn_is_answered_with_its_explanation(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession
) -> None:
    """It wrote nothing: its explanation alone, plain, with no preview."""
    lineup.add("standard", ProviderUnavailableError("busy"))
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: stand_in.texts(ADA) == [EXPLANATIONS["model_unavailable"]])
    await settled(db)
    assert stand_in.sent(ADA)[0]["link_preview_options"] == {"is_disabled": True}
    assert stand_in.drawn() == []


async def test_too_many_new_chats_are_told_so_once_and_nothing_of_them_is_kept(
    bot: Any, stand_in: StandIn, lineup: Any, with_bot: Settings, db: AsyncSession
) -> None:
    """The channel's limit of new chats: Bob's is the second in an hour where one is
    allowed; he is told once, and his second message is passed over quietly."""
    lineup.add("standard", TextDelta("A saddle."), DONE)
    once = with_bot.model_copy(update={"limit_guests_per_channel": Rate.parse("1/hour")})
    await bot(settings=once)
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    stand_in.message(BOB, "Hi")
    last = stand_in.message(BOB, "Hello?")

    await until(lambda: stand_in.offsets[-1] == last["update_id"] + 1)
    assert stand_in.texts(BOB) == [inbox.too_many_new(3600)]
    assert await rows(db, ChannelChat) == 1


async def test_a_channels_new_chats_and_an_addresss_new_guests_are_limited_apart(
    bot: Any, stand_in: StandIn, lineup: Any, start_app: Any, with_bot: Settings
) -> None:
    """Each by its own number: with the one guest an hour of a visitor's address used up,
    the bot still takes its two new chats; and once it refuses a third, a visitor from
    another address still becomes a guest."""
    lineup.add("standard", TextDelta("Never."), DONE)
    carol = 734_219_865_399
    settings = with_bot.model_copy(
        update={
            "limit_guests_per_address": Rate.parse("1/hour"),
            "limit_guests_per_channel": Rate.parse("2/hour"),
        }
    )
    visitor = await bot(settings=settings)
    without_the_bot = settings.model_copy(update={"telegram_bot_token": None})
    elsewhere = await start_app(without_the_bot, address="198.51.100.20")
    first = await visitor.post("/api/session/guest")
    visitor.cookies.clear()
    second = await visitor.post("/api/session/guest")

    chats = (ADA, BOB, carol)
    for chat in chats:
        stand_in.message(chat, "/start")
    await until(lambda: all(len(stand_in.texts(chat)) == 1 for chat in chats))

    assert [first.status_code, second.status_code] == [201, 429]
    assert stand_in.texts(ADA) == stand_in.texts(BOB) == [GREETING]
    assert stand_in.texts(carol) == [inbox.too_many_new(1800)]
    assert (await elsewhere.post("/api/session/guest")).status_code == 201


# --- Answered from the knowledge base ---------------------------------------------------

CARE = "velora-care-guide.md"
"""The name of a document of the knowledge base: in no line of the log."""


@pytest.fixture
def embedding(catalog: Catalog) -> Embedding:
    """The fake's model that embeds, noting what it is asked."""
    assert catalog.embedder is not None
    return Embedding(catalog.embedder)


async def shown_on_its_row(db: AsyncSession) -> list[Any]:
    """The passages each turn's model was shown, as its row keeps them, in the order the
    turns began: `None` for a turn shown none."""
    found = list(await db.scalars(select(Turn.passages).order_by(Turn.created_at, Turn.id)))
    await db.commit()
    return found


async def test_a_question_is_shown_the_passages_of_the_knowledge_base_found_for_it(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    embedding: Embedding,
    clock: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A `ready` document of no account, the installation's (ADR 0080): the question is
    embedded, searched there as a turn with documents is, and its model shown the
    passages found in the question's message, as blocks before its words, told
    `CHAT_PASSAGES` as its instructions' last paragraph (ADR 0081), and shown no outline;
    the turn's row says the passages shown; and the answer is sent as ever. No line of
    the log, at any level, holds a word of the question, of a passage or of the
    document's name."""
    model = lineup.add("standard", TextDelta("Oil it monthly."), DONE)
    care = await a_document(db, None, *HANDBOOK, name=CARE)
    found = await found_for_question(db, [care], CHAIN)
    await bot(embedder=embedding)

    stand_in.message(ADA, CHAIN)
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)

    [request] = model.requests
    told = context.instructions(clock.now, passages=True, chat=context.Chat())
    assert request.messages[0] == System(told)
    assert request.messages[0].content.endswith(f"\n\n{chat_passages(context.NOBODY)}")
    assert last_said(request) == f"{context.shown(found)}\n\n{CHAIN}"
    assert [passage.heading for passage in found] == ["Chain care", "Saddle"]
    assert "<outline" not in last_said(request)
    assert embedding.asked == [[CHAIN]]
    assert await shown_on_its_row(db) == [recorded_of(found)]
    assert stand_in.htmls(ADA) == ["<p>Oil it monthly.</p>"]
    for word in (CHAIN, "How often", "lubricant", "newton", CARE, "velora-care"):
        assert word not in caplog.text, word


async def test_a_question_shown_passages_is_told_they_are_the_help_pages_of_whom_it_answers_for(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    embedding: Embedding,
    with_bot: Settings,
    clock: Any,
) -> None:
    """The chat's instructions with the settings' name, in both places (ADR 0081), and
    nothing of the page's paragraph; the question's message still the blocks, then the
    question."""
    model = lineup.add("standard", TextDelta("Oil it monthly."), DONE)
    care = await a_document(db, None, *HANDBOOK, name=CARE)
    found = await found_for_question(db, [care], CHAIN)
    await bot(settings=answering_for(with_bot, "Velora Cycles"), embedder=embedding)

    stand_in.message(ADA, CHAIN)
    await until(lambda: len(stand_in.drawn(ADA)) == 1)

    [request] = model.requests
    told = context.instructions(clock.now, passages=True, chat=context.Chat("Velora Cycles"))
    assert request.messages[0] == System(told)
    assert request.messages[0].content.endswith(f"\n\n{chat_passages('Velora Cycles')}")
    assert context.PASSAGES not in request.messages[0].content
    assert last_said(request) == f"{context.shown(found)}\n\n{CHAIN}"


async def test_a_chats_second_question_is_searched_with_the_first_too(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, embedding: Embedding
) -> None:
    """As a question that follows others on its branch is: its own words, and those of
    the question before it, in the embedder's one request."""
    lineup.add("standard", TextDelta("Monthly."), DONE)
    await a_document(db, None, *HANDBOOK, name=CARE)
    await bot(embedder=embedding)

    stand_in.message(ADA, CHAIN)
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    stand_in.message(ADA, "And the saddle?")
    await until(lambda: len(stand_in.drawn(ADA)) == 2)

    assert embedding.asked == [[CHAIN], ["And the saddle?", f"And the saddle?\n\n{CHAIN}"]]


async def test_a_document_of_the_knowledge_base_that_isnt_ready_gives_no_passage(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, embedding: Embedding
) -> None:
    """Only the `ready` ones are searched: one being read, one being embedded and one
    that failed, each with passages, are shown none."""
    model = lineup.add("standard", TextDelta("Monthly."), DONE)
    await a_document(db, None, *TYRES, name="tyres.md")
    for state in ("waiting", "embedding", "failed"):
        await a_document(db, None, *HANDBOOK, name=f"{state}.md", state=state)
    await bot(embedder=embedding)

    stand_in.message(ADA, CHAIN)
    await until(lambda: len(stand_in.drawn(ADA)) == 1)

    [request] = model.requests
    assert blocks_in(last_said(request)) == [(1, "tyres.md", None, None, quoted(TYRES[0][1]))]


@pytest.mark.parametrize("held", ["none", "none ready"])
async def test_without_a_ready_document_a_question_is_asked_as_ever_and_nothing_embedded(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    embedding: Embedding,
    clock: Any,
    held: str,
) -> None:
    """A knowledge base that holds nothing, or nothing `ready`: the request is a chat's
    without passages, to the character, and the turn's row shows nothing."""
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    if held == "none ready":
        await a_document(db, None, *HANDBOOK, name=CARE, state="waiting")
    await bot(embedder=embedding)

    stand_in.message(ADA, CHAIN)
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)

    [request] = model.requests
    told = context.instructions(clock.now, chat=context.Chat())
    assert request.messages == [System(told), Asked(CHAIN)]
    assert embedding.asked == []
    assert await shown_on_its_row(db) == [None]


async def test_a_knowledge_base_without_a_model_that_embeds_is_answered_that_it_cant_be(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession
) -> None:
    """The models file names none: the chat is told so, in the page's words, and the
    message settled, with no turn and no model asked."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    await a_document(db, None, *HANDBOOK, name=CARE)
    await bot()

    stand_in.message(ADA, CHAIN)
    await until(lambda: stand_in.texts(ADA) == [starting.NOT_SEARCHED_HERE])
    await settled(db)

    assert model.requests == []
    assert await rows(db, Turn) == 0


@pytest.mark.parametrize(
    "failing",
    [{"error": ProviderUnavailableError("busy")}, {"held": True}],
    ids=["the embedder fails", "the embedder is slower than its time"],
)
async def test_a_question_that_cant_be_looked_up_is_told_so_and_nothing_is_held(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    catalog: Catalog,
    monkeypatch: pytest.MonkeyPatch,
    failing: dict[str, Any],
) -> None:
    """Never answered without the knowledge base: the chat is sent `CANT_BE_LOOKED_UP`,
    plain, since a chat has no documents of its own that `CANT_BE_SEARCHED` would speak
    of; the message is settled, no turn is left, and no credit was held. The question is
    given 15 seconds, made short here."""
    monkeypatch.setattr(starting, "SEARCHED_WITHIN", timedelta(seconds=0.05))
    reserved: list[Any] = []
    reserving = UsageLimits.reserve

    async def noting(self: UsageLimits, *args: Any, **kwargs: Any) -> Any:
        reserved.append(args)
        return await reserving(self, *args, **kwargs)

    monkeypatch.setattr(UsageLimits, "reserve", noting)
    model = lineup.add("standard", TextDelta("Never."), DONE)
    await a_document(db, None, *HANDBOOK, name=CARE)
    assert catalog.embedder is not None
    await bot(embedder=Embedding(catalog.embedder, **failing))

    stand_in.message(ADA, CHAIN)
    await until(lambda: stand_in.texts(ADA) == [starting.CANT_BE_LOOKED_UP])
    await settled(db)

    assert starting.CANT_BE_LOOKED_UP == (
        "What you asked can't be looked up right now. Try again in a moment."
    )
    assert stand_in.sent(ADA)[0]["link_preview_options"] == {"is_disabled": True}
    assert model.requests == []
    assert await rows(db, Turn) == 0
    assert reserved == []


class Replacing(Embedding):
    """The fake's model that embeds, which replaces the knowledge base first, with a file
    of its own, as a load at that moment would: the ids the turn's look read are gone by
    its search."""

    def __init__(self, real: Embedder, database_url: str) -> None:
        super().__init__(real)
        self.database_url = database_url

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        engine = create_engine(self.database_url)
        try:
            async with create_session_factory(engine)() as db:
                warranty = base.File("warranty.md", "text", b"# Warranty\n\nFive years.\n")
                await base.put(db, [warranty], new_id=new_id, now=NOON)
                await db.commit()
        finally:
            await engine.dispose()
        return await super().embed(texts)


async def test_the_knowledge_base_replaced_while_a_question_is_embedded_shows_none_of_it(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    catalog: Catalog,
    migrated: str,
    clock: Any,
) -> None:
    """Between the turn's look and its search: the documents it read are gone, and the
    one kept in their place is still to be read. The question is answered without
    passages, as one with none found, and with no error."""
    model = lineup.add("standard", TextDelta("Monthly."), DONE)
    await a_document(db, None, *HANDBOOK, name=CARE)
    assert catalog.embedder is not None
    replacing = Replacing(catalog.embedder, migrated)
    await bot(embedder=replacing)

    stand_in.message(ADA, CHAIN)
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)

    [request] = model.requests
    told = context.instructions(clock.now, chat=context.Chat())
    assert request.messages == [System(told), Asked(CHAIN)]
    assert replacing.asked == [[CHAIN]]
    assert stand_in.htmls(ADA) == ["<p>Monthly.</p>"]
    assert await statuses(db) == ["completed"]
    assert await shown_on_its_row(db) == [None]
    assert [held.name for held in await base.held(db)] == ["warranty.md"]


# --- Sending fails -------------------------------------------------------------------


async def test_an_answer_to_a_person_who_blocked_the_bot_is_settled_with_a_line(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """Its rich message refused with 403: no plain text is tried after it."""
    lineup.add("standard", TextDelta("A saddle."), DONE)
    stand_in.fail("sendRichMessage", refusal(403))
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: stand_in.calls("sendRichMessage") == 1)
    await until(lambda: bool(said_by(caplog, replies.__name__)))
    assert await waiting(db) == 0
    [line] = said_by(caplog, replies.__name__)
    assert line.endswith(": the channel refused its answer (status 403): it is settled")
    assert stand_in.calls("sendMessage") == 0


async def test_a_send_told_to_wait_waits_and_sends_again(
    bot: Any, stand_in: StandIn, lineup: Any, waits: list[float]
) -> None:
    """Drawn again, as it was first."""
    lineup.add("standard", TextDelta("A saddle."), DONE)
    stand_in.fail("sendRichMessage", refusal(429, retry_after=5))
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: stand_in.calls("sendRichMessage") == 2)
    assert 5.0 in waits
    assert stand_in.htmls(ADA) == ["<p>A saddle.</p>", "<p>A saddle.</p>"]
    assert stand_in.sent() == []


async def test_a_sentence_of_actios_own_told_to_wait_waits_and_is_sent_again(
    bot: Any, stand_in: StandIn, lineup: Any, waits: list[float], db: AsyncSession
) -> None:
    """A plain text, as any is sent: the greeting."""
    lineup.add("standard", TextDelta("Never."), DONE)
    stand_in.fail("sendMessage", refusal(429, retry_after=5))
    await bot()
    stand_in.message(ADA, "/start")

    await until(lambda: stand_in.calls("sendMessage") == 2)
    await settled(db)
    assert 5.0 in waits
    assert stand_in.texts(ADA) == [replies.GREETING, replies.GREETING]


async def test_a_sentence_of_actios_own_whose_sends_all_fail_waits(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    plans_with: Any,
    waits: list[float],
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A refusal's sentence that Telegram can't be sent for now, through every pause: its
    message waits, unsettled, with the line that says so."""
    lineup.add("standard", TextDelta("Never."), DONE)
    tries = len(replies.AGAIN_AFTER_S) + 1
    stand_in.fail("sendMessage", *[refusal(500)] * tries)
    await bot(plans=plans_with(guest=(1, 10)))
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: bool(said_by(caplog, replies.__name__)))
    assert stand_in.calls("sendMessage") == tries
    assert waits[-len(replies.AGAIN_AFTER_S) :] == list(replies.AGAIN_AFTER_S)
    assert await waiting(db) == 1
    [line] = said_by(caplog, replies.__name__)
    assert ": its answer couldn't be sent for now: it waits" in line


async def test_a_sentence_of_actios_own_that_is_refused_settles_its_message_with_a_line(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    plans_with: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A person who blocked the bot is told nothing, a refusal's sentence neither."""
    lineup.add("standard", TextDelta("Never."), DONE)
    stand_in.fail("sendMessage", refusal(403))
    await bot(plans=plans_with(guest=(1, 10)))
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: bool(said_by(caplog, replies.__name__)))
    assert stand_in.calls("sendMessage") == 1
    assert await waiting(db) == 0
    [line] = said_by(caplog, replies.__name__)
    assert line.endswith(": the channel refused its answer (status 403): it is settled")


async def test_the_text_an_answer_goes_as_when_it_isnt_drawn_is_sent_as_any_text_is(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    waits: list[float],
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Telegram won't draw the answer, then says to wait for its text, then refuses it: the
    text is waited for and sent again, and the refusal settles the message, the words that
    follow it never sent."""
    lineup.add("standard", TextDelta("A **sad**"), ProviderUnavailableError("busy"))
    stand_in.fail("sendRichMessage", refusal(400))
    stand_in.fail("sendMessage", refusal(429, retry_after=7), refusal(403))
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: len(said_by(caplog, replies.__name__)) == 2)
    assert 7.0 in waits
    assert stand_in.messages(ADA) == [
        ("html", "<p>A <b>sad</b></p>"),
        ("text", "A **sad**"),
        ("text", "A **sad**"),
    ]
    assert await waiting(db) == 0
    assert said_by(caplog, replies.__name__)[1].endswith(
        ": the channel refused its answer (status 403): it is settled"
    )


async def test_an_answer_nested_deeper_than_is_read_goes_as_its_text_and_nothing_is_lost(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A list ten deep: the parser would leave out its innermost item, and Telegram take
    the rest, measured. Telegram is asked for no rich message; the answer arrives as the
    model wrote it, every item, with a line."""
    deep = "\n".join("  " * level + f"- item{level}" for level in range(10))
    lineup.add("standard", TextDelta(deep), DONE)
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: len(stand_in.sent(ADA)) == 1)
    await settled(db)

    assert stand_in.calls("sendRichMessage") == 0
    assert stand_in.texts(ADA) == [deep]
    [line] = said_by(caplog, replies.__name__)
    assert line.endswith(
        ": the channel won't draw a part of its answer (not written): it is sent as its text"
    )


async def test_an_answer_that_cant_be_cut_goes_as_its_text_and_holds_up_nobody(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A mistake of the reader's while the answer is cut: the words go as their text and
    the message is settled, where it would else wait for good with every message behind
    it; the log says the error's kind and its line, never its text."""

    def broken(markdown: str, at_most: int) -> list[drawing.Part]:
        raise RuntimeError(f"can't read {markdown} within {at_most}")

    monkeypatch.setattr(drawing, "parts", broken)
    lineup.add("standard", TextDelta("A **saddle**."), DONE)
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: len(stand_in.sent(ADA)) == 1)
    await settled(db)

    assert stand_in.texts(ADA) == ["A **saddle**."]
    assert stand_in.drawn() == []
    [line] = said_by(caplog, replies.__name__)
    assert re.fullmatch(
        r"message [0-9a-f-]{36}: its answer couldn't be cut to be drawn, on an error nobody"
        r" expected: RuntimeError at test_channels_api\.py:\d+: it is sent as its text",
        line,
    )
    assert "saddle" not in caplog.text


async def test_an_answer_whose_tables_are_too_large_to_read_goes_whole_as_its_text(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """The parser would fill its short rows up to 100 columns each, 10,100 cells of 500
    characters: it isn't read at all, Telegram is asked for no rich message, and the
    answer arrives as the model wrote it, with a line."""
    table = "\n".join(["|a" * 100 + "|", "|-" * 100 + "|", *["a"] * 100])
    assert drawing.cells_at_most(table) > drawing.CELLS_AT_MOST
    lineup.add("standard", TextDelta(f"Before.\n\n{table}\n\nAfter."), DONE)
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: len(stand_in.sent(ADA)) == 1)
    await settled(db)

    assert stand_in.calls("sendRichMessage") == 0
    assert stand_in.texts(ADA) == [f"Before.\n\n{table}\n\nAfter."]
    [line] = said_by(caplog, replies.__name__)
    assert line.endswith(": its answer isn't read to be drawn (long): it is sent as its text")


async def test_an_answer_the_parser_cant_read_goes_as_its_text_and_holds_up_nobody(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A table in a quotation that the answer ends after, at a `>` alone: the parser raises
    an error of its own reading it. The answer arrives as the model wrote it, its message
    is settled, and the chat's next message is answered."""
    unreadable = "> Part|Grams\n> -|-\n>"
    with pytest.raises(drawing.NotDrawnError, match=r"^unread$"):
        drawing.parts(unreadable)
    lineup.add("standard", TextDelta(unreadable), DONE)
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    stand_in.message(ADA, "/start")

    await until(lambda: len(stand_in.sent(ADA)) == 2)
    await settled(db)

    assert stand_in.calls("sendRichMessage") == 0
    assert stand_in.texts(ADA) == [unreadable, replies.GREETING]
    [line] = said_by(caplog, replies.__name__)
    assert line.endswith(": its answer isn't read to be drawn (unread): it is sent as its text")
    assert "Grams" not in caplog.text


async def test_an_answer_is_cut_in_a_thread_of_its_own(
    bot: Any, stand_in: StandIn, lineup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reading a long answer takes long enough, measured, to hold up every answer the
    process is writing: it isn't read in the loop's thread."""
    threads: list[threading.Thread] = []
    cut = drawing.parts

    def parts(markdown: str, at_most: int) -> list[drawing.Part]:
        threads.append(threading.current_thread())
        return cut(markdown, at_most)

    monkeypatch.setattr(drawing, "parts", parts)
    lineup.add("standard", TextDelta("A **saddle**."), DONE)
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    assert stand_in.htmls(ADA) == ["<p>A <b>saddle</b>.</p>"]
    assert len(threads) == 1
    assert threads[0] is not threading.current_thread()


async def test_a_message_that_comes_while_the_one_before_is_given_up_on_takes_both_up(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every send of the first answer fails, through the last pause, in which a second
    message comes: it is the chat's next message, so both are answered, with no third."""
    lineup.offer("standard", ByQuestion())
    last_pause, over = asyncio.Event(), asyncio.Event()

    async def pausing(seconds: float) -> None:
        if seconds == replies.AGAIN_AFTER_S[-1] and not over.is_set():
            last_pause.set()
            await over.wait()

    monkeypatch.setattr(replies, "pause", pausing)
    tries = len(replies.AGAIN_AFTER_S) + 1
    stand_in.fail("sendRichMessage", *[refusal(500)] * tries)
    await bot()
    stand_in.message(ADA, "One")
    await asyncio.wait_for(last_pause.wait(), PATIENCE_S)
    second = stand_in.message(ADA, "Two")
    await until(lambda: stand_in.offsets[-1] == second["update_id"] + 1)
    over.set()

    await until(lambda: stand_in.calls("sendRichMessage") == tries + 2)
    assert stand_in.htmls(ADA)[-2:] == ["<p>Echo: One</p>", "<p>Echo: Two</p>"]
    await settled(db)


async def test_the_credits_of_a_question_that_couldnt_be_kept_are_given_back(
    bot: Any, stand_in: StandIn, lineup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Postgres goes away once the question's credits are held, before it is committed:
    they are given back, and the question is asked again, and answered."""
    lineup.add("standard", TextDelta("A saddle."), DONE)
    holding_on, releasing = inbox.hold_on_to, UsageLimits.release
    failed: list[bool] = []
    released: list[Any] = []

    async def failing_once(*args: Any, **kwargs: Any) -> None:
        if not failed:
            failed.append(True)
            raise OperationalError("UPDATE", {}, ConnectionError())
        await holding_on(*args, **kwargs)

    async def noting(self: UsageLimits, reserved: Any, **kwargs: Any) -> Any:
        released.append(reserved)
        return await releasing(self, reserved, **kwargs)

    monkeypatch.setattr(inbox, "hold_on_to", failing_once)
    monkeypatch.setattr(UsageLimits, "release", noting)
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: stand_in.htmls(ADA) == ["<p>A saddle.</p>"])
    assert failed == [True]
    assert len(released) == 1


# --- Polling fails ---------------------------------------------------------------


async def test_a_message_that_breaks_is_passed_over_and_holds_up_nobody(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An error of Actio's own in taking one message in, said in a line that quotes
    nothing: the next one is answered."""
    lineup.offer("standard", ByQuestion())
    taking_in = inbox.take_in

    async def breaking(db: AsyncSession, incoming: inbox.Incoming, **kwargs: Any) -> Any:
        if incoming.text == "Break":
            raise ValueError(incoming.text)
        return await taking_in(db, incoming, **kwargs)

    monkeypatch.setattr(inbox, "take_in", breaking)
    await bot()
    stand_in.message(ADA, "Break")
    stand_in.message(ADA, "Go on")

    await until(lambda: stand_in.htmls(ADA) == ["<p>Echo: Go on</p>"])
    [line] = [said for said in said_by(caplog, telegram.__name__) if "passed over" in said]
    assert "ValueError at test_channels_api.py" in line
    assert "Break" not in line


async def test_another_poller_is_said_once_and_asked_again_after_half_a_minute(
    bot: Any, stand_in: StandIn, lineup: Any, waits: list[float], caplog: pytest.LogCaptureFixture
) -> None:
    lineup.add("standard", TextDelta("A saddle."), DONE)
    stand_in.fail("getUpdates", refusal(409), refusal(409))
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: stand_in.htmls(ADA) == ["<p>A saddle.</p>"])
    assert waits.count(30.0) == 2
    lines = [line for line in said_by(caplog, telegram.__name__) if "another program" in line]
    assert len(lines) == 1


async def test_a_refused_token_ends_the_polling_with_a_line_that_names_its_variable(
    bot: Any, stand_in: StandIn, lineup: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """And the API stays up."""
    lineup.add("standard", TextDelta("Never."), DONE)
    stand_in.fail("getUpdates", refusal(401))
    browser = await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(
        lambda: any(
            "ACTIO_TELEGRAM_BOT_TOKEN" in line for line in said_by(caplog, telegram.__name__)
        )
    )
    await asyncio.sleep(0.1)
    assert stand_in.calls("getUpdates") == 1
    assert stand_in.sent() == stand_in.drawn() == []
    assert (await browser.get("/api/healthz")).status_code == 200
    [record] = [
        r for r in caplog.records if r.name == telegram.__name__ and r.levelno == logging.ERROR
    ]
    assert "refused" in record.getMessage()


async def test_telegram_away_is_said_when_it_begins_and_when_it_is_over(
    bot: Any, stand_in: StandIn, lineup: Any, waits: list[float], caplog: pytest.LogCaptureFixture
) -> None:
    import httpx2

    lineup.add("standard", TextDelta("A saddle."), DONE)
    stand_in.fail("getUpdates", httpx2.ConnectError("away"), httpx2.ConnectError("away"))
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: stand_in.htmls(ADA) == ["<p>A saddle.</p>"])
    assert waits[:2] == [1.0, 2.0]
    lines = said_by(caplog, telegram.__name__)
    assert len([line for line in lines if "can't be fetched" in line]) == 1
    assert len([line for line in lines if "fetched again" in line]) == 1


async def test_an_app_without_a_token_polls_nothing(
    start_app: Any, settings: Settings, stand_in: StandIn, lineup: Any
) -> None:
    lineup.add("standard", TextDelta("Never."), DONE)
    browser = await start_app(settings, catalog=lineup.catalog(), telegram=client_of(stand_in))
    stand_in.message(ADA, "Name a bike part.")

    assert (await browser.get("/api/healthz")).status_code == 200
    await asyncio.sleep(0.2)
    assert stand_in.asked == []


# --- An answer shown while it is written ---------------------------------------------


async def test_an_answer_is_shown_as_a_draft_while_it_is_written_then_sent_whole(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession
) -> None:
    """After its first piece, before the turn ends: a draft of that piece's HTML, with the
    Stop button, whose press leaves its text in the chat; then the message of the whole,
    after every draft. Every draft of one answer under one number, made of its message's
    id, never 0, and a second question's under another."""
    first, second = asyncio.Event(), asyncio.Event()
    model = lineup.add(
        "standard",
        TextDelta("A saddle"),
        first,
        TextDelta(" and a chain."),
        DONE,
        later=[[TextDelta("A bell"), second, TextDelta("."), DONE]],
    )
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    await until(lambda: len(stand_in.drafts(ADA)) == 1)

    assert stand_in.drawn() == []
    [asked] = await message_ids(db)
    assert stand_in.drafts(ADA) == [
        {
            "chat_id": ADA,
            "draft_id": replies.draft_number(asked),
            "rich_message": {"html": "<p>A saddle</p>"},
            "can_stop": True,
            "keep_on_stop": True,
        }
    ]
    first.set()
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)
    stand_in.message(ADA, "And another?")
    await until(lambda: "<p>A bell</p>" in htmls_of(stand_in.drafts(ADA)))
    second.set()
    await until(lambda: len(stand_in.drawn(ADA)) == 2)
    await settled(db)

    shown = stand_in.messages(ADA, drafts=True)
    end = shown.index(("html", "<p>A saddle and a chain.</p>"))
    assert shown[0] == ("draft", "<p>A saddle</p>")
    assert {kind for kind, _ in shown[:end]} == {"draft"}
    assert shown[end + 1] == ("draft", "<p>A bell</p>")
    assert {kind for kind, _ in shown[end + 1 : -1]} == {"draft"}
    assert shown[-1] == ("html", "<p>A bell.</p>")
    _, again = await message_ids(db)
    numbers = [draft["draft_id"] for draft in stand_in.drafts(ADA)]
    assert numbers == [replies.draft_number(asked)] * end + [replies.draft_number(again)] * (
        len(shown) - end - 2
    )
    assert replies.draft_number(asked) != replies.draft_number(again)
    assert 0 not in numbers


async def test_an_answer_that_another_model_writes_is_shown_and_sent_as_any_and_recorded_so(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession
) -> None:
    """The default model's server is away, and the model that stands in for it answers: a
    draft of its words, then the message, and nothing of who wrote them or why, which the
    turn's record alone says."""
    hold = asyncio.Event()
    lineup.add("standard", state="unreachable", then=["second"])
    model = lineup.add("second", TextDelta("A saddle"), hold, TextDelta("."), DONE)
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    await until(lambda: len(stand_in.drafts(ADA)) == 1)
    hold.set()
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)

    assert htmls_of(stand_in.drafts(ADA))[0] == "<p>A saddle</p>"
    assert stand_in.htmls(ADA) == ["<p>A saddle.</p>"]
    assert stand_in.sent() == []
    [turn] = (await db.scalars(select(Turn))).all()
    assert (turn.status, turn.model, turn.answered_by, turn.passed_over) == (
        "completed",
        "standard",
        "second",
        "unreachable",
    )


async def test_the_reasoning_a_model_writes_is_in_no_draft(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession
) -> None:
    """Its text parts alone, joined as the message that follows joins them: the last
    draft is the message's beginning."""
    hold = asyncio.Event()
    model = lineup.add(
        "standard",
        ReasoningDelta("I weigh a saddle"),
        TextDelta("A saddle"),
        ReasoningDelta("And a chain?"),
        TextDelta("A chain"),
        hold,
        DONE,
    )
    await bot()
    stand_in.message(ADA, "Name two bike parts.")
    await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    whole = "<p>A saddle</p><p>A chain</p>"
    await until(lambda: whole in htmls_of(stand_in.drafts(ADA)))
    hold.set()
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)

    assert stand_in.htmls(ADA) == [whole]
    assert htmls_of(stand_in.drafts(ADA))[-1] == whole
    for html in htmls_of(stand_in.drafts(ADA)):
        assert "weigh" not in html
        assert "?" not in html


async def test_between_two_drafts_the_pause_is_a_second_and_longer_past_a_long_text(
    bot: Any, stand_in: StandIn, lineup: Any, waits: list[float]
) -> None:
    """`DRAFT_EVERY_S`, through the channels' pause; past `DRAFT_PACED_FROM` characters,
    longer in proportion to the text, which each draft draws whole again."""
    first, second, third = asyncio.Event(), asyncio.Event(), asyncio.Event()
    lineup.add(
        "standard",
        TextDelta("A saddle"),
        first,
        TextDelta(" " + "x" * 7_991),
        second,
        TextDelta("y" * 4_000),
        third,
        DONE,
    )
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: len(stand_in.drafts(ADA)) == 1)
    await until(lambda: len(waits) == 1)
    first.set()
    await until(lambda: len(stand_in.drafts(ADA)) == 2)
    await until(lambda: len(waits) == 2)
    second.set()
    await until(lambda: len(stand_in.drafts(ADA)) == 3)
    await until(lambda: len(waits) == 3)
    third.set()
    await until(lambda: len(stand_in.drawn(ADA)) == 1)

    assert (replies.DRAFT_EVERY_S, replies.DRAFT_PACED_FROM) == (1.0, 4_000)
    # The second draft's text is 8,000 characters, the third's 12,000: twice the pause,
    # and three times.
    assert waits == [1.0, 2.0, 3.0]


async def test_a_draft_told_to_wait_is_waited_for_and_the_next_is_of_the_newer_text(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, waits: list[float]
) -> None:
    """Telegram's seconds, through the channels' pause: the draft it refused isn't sent
    again, and the message arrives whole."""
    first, second = asyncio.Event(), asyncio.Event()
    lineup.add("standard", TextDelta("A saddle"), first, TextDelta(" and a chain"), second, DONE)
    stand_in.fail("sendRichMessageDraft", refusal(429, retry_after=5))
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: 5.0 in waits)
    first.set()
    await until(lambda: len(stand_in.drafts(ADA)) == 2)
    second.set()
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)

    assert htmls_of(stand_in.drafts(ADA)) == ["<p>A saddle</p>", "<p>A saddle and a chain</p>"]
    assert stand_in.htmls(ADA) == ["<p>A saddle and a chain</p>"]


@pytest.mark.parametrize(
    "failure", [refusal(500), refusal(400)], ids=["a failing server", "one it won't draw"]
)
async def test_a_draft_that_fails_is_let_go_and_the_next_is_tried_at_its_time(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, failure: Any
) -> None:
    """Nothing of the turn or of its message changes: the next draft is of the newer text,
    and the message arrives whole, drawn."""
    first, second = asyncio.Event(), asyncio.Event()
    lineup.add("standard", TextDelta("A saddle"), first, TextDelta(" and a chain"), second, DONE)
    stand_in.fail("sendRichMessageDraft", failure)
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: stand_in.calls("sendRichMessageDraft") == 1)
    first.set()
    await until(lambda: stand_in.calls("sendRichMessageDraft") == 2)
    second.set()
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)

    assert htmls_of(stand_in.drafts(ADA)) == ["<p>A saddle</p>", "<p>A saddle and a chain</p>"]
    assert stand_in.htmls(ADA) == ["<p>A saddle and a chain</p>"]
    assert stand_in.sent() == []


async def test_after_a_refused_draft_no_more_are_asked_for_that_answer(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession
) -> None:
    """403, as from a person who blocked the bot: the answer goes on unshown, and its
    message is sent as ever."""
    first, second, wrote = asyncio.Event(), asyncio.Event(), asyncio.Event()
    lineup.add(
        "standard",
        TextDelta("A saddle"),
        first,
        TextDelta(" and a chain"),
        wrote.set,
        second,
        DONE,
    )
    stand_in.fail("sendRichMessageDraft", refusal(403))
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: stand_in.calls("sendRichMessageDraft") == 1)
    first.set()
    await asyncio.wait_for(wrote.wait(), PATIENCE_S)
    # Time for a draft of the newer text, which must not come.
    await asyncio.sleep(0.1)
    second.set()
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)

    assert stand_in.calls("sendRichMessageDraft") == 1
    assert stand_in.htmls(ADA) == ["<p>A saddle and a chain</p>"]


@pytest.mark.parametrize(
    "unwritten",
    [lambda: drawing.NotDrawnError("deep"), lambda: RuntimeError("can't write a saddle")],
    ids=["words it won't write", "a mistake of its own"],
)
async def test_words_the_writer_wont_write_end_the_drafts_of_their_answer(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    unwritten: Any,
) -> None:
    """The same text, longer, would be read again each second for nothing, and a mistake
    of the writer's said in the log each time: the writer is asked once for the answer's
    drafts, and once more for its message, which goes as its text."""
    first, second, wrote = asyncio.Event(), asyncio.Event(), asyncio.Event()
    lineup.add(
        "standard",
        TextDelta("A saddle"),
        first,
        TextDelta(" and a chain"),
        wrote.set,
        second,
        DONE,
    )
    asked: list[str] = []

    def refusing(markdown: str) -> str:
        asked.append(markdown)
        raise unwritten()

    monkeypatch.setattr(drawing, "telegram_html", refusing)
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: len(asked) == 1)
    first.set()
    await asyncio.wait_for(wrote.wait(), PATIENCE_S)
    # Time for a draft of the newer text, which must not be written.
    await asyncio.sleep(0.1)
    assert asked == ["A saddle"]
    second.set()
    await until(lambda: stand_in.texts(ADA) == ["A saddle and a chain"])
    await settled(db)

    assert asked == ["A saddle", "A saddle and a chain"]
    assert stand_in.calls("sendRichMessageDraft") == 0
    mistakes = [line for line in said_by(caplog, telegram.__name__) if "nobody expected" in line]
    assert len(mistakes) == (2 if isinstance(unwritten(), RuntimeError) else 0)


async def test_a_mistake_in_the_drafts_ends_them_with_one_line_and_the_answer_arrives(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An error nobody expected, where a draft is sent: it reaches neither the turn nor the
    chat's task, and the log says its kind and its line, never its text."""
    hold = asyncio.Event()
    lineup.add("standard", TextDelta("A saddle"), hold, TextDelta("."), DONE)
    asked: list[str] = []

    async def broken(*given: Any) -> None:
        asked.append(given[-1])
        # The chat's id on the channel, the draft's number and the text: none is said.
        raise RuntimeError(f"can't show {given[1:]}")

    monkeypatch.setattr(telegram._Sender, "send_draft", broken)
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: len(asked) == 1)
    hold.set()
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)

    assert stand_in.htmls(ADA) == ["<p>A saddle.</p>"]
    assert await statuses(db) == ["completed"]
    [asked_of] = await message_ids(db)
    [line] = said_by(caplog, replies.__name__)
    assert re.fullmatch(
        rf"message {asked_of}: its answer's drafts ended on an error nobody expected:"
        r" RuntimeError at test_channels_api\.py:\d+",
        line,
    )
    assert "can't show" not in caplog.text


async def test_a_drafts_call_that_never_answers_holds_up_neither_the_turn_nor_its_message(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession
) -> None:
    """The drafts are ended as the turn is recorded, before anything of the answer is sent:
    well before the call's own time would be over."""
    assert telegram.CALLED_WITHIN_S > PATIENCE_S
    hold = asyncio.Event()
    lineup.add("standard", TextDelta("A saddle"), hold, TextDelta("."), DONE)
    stand_in.hold("sendRichMessageDraft")
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: stand_in.calls("sendRichMessageDraft") == 1)
    hold.set()

    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)
    assert stand_in.htmls(ADA) == ["<p>A saddle.</p>"]
    assert await statuses(db) == ["completed"]


async def test_a_text_longer_than_a_message_is_drawn_of_is_no_longer_shown(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession
) -> None:
    """Past `drawing.DRAWN_AT_MOST` characters, no draft is asked; the answer arrives, a
    part a message."""
    first, second, wrote = asyncio.Event(), asyncio.Event(), asyncio.Event()
    long = "x" * drawing.DRAWN_AT_MOST
    lineup.add(
        "standard", TextDelta("A saddle.\n\n"), first, TextDelta(long), wrote.set, second, DONE
    )
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: len(stand_in.drafts(ADA)) == 1)
    first.set()
    await asyncio.wait_for(wrote.wait(), PATIENCE_S)
    # Time for a draft of the longer text, which must not come.
    await asyncio.sleep(0.1)
    second.set()
    await until(lambda: len(stand_in.drawn(ADA)) == 2)
    await settled(db)

    assert htmls_of(stand_in.drafts(ADA)) == ["<p>A saddle.</p>"]
    assert stand_in.messages(ADA) == [("html", "<p>A saddle.</p>"), ("html", f"<p>{long}</p>")]


# --- A person's Stop --------------------------------------------------------------------


async def test_a_stop_of_the_drafts_chat_and_number_stops_the_turn_and_sends_what_it_wrote(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """Recorded `stopped`, as the page's Stop records a turn; what it had written sent as
    one rich message, with no sentence after it, and the message settled; the Stop's update
    confirmed; and one line in the log, of the message's id, never of the chat or the
    text."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("A **saddle**"), hold, TextDelta(" never."), DONE)
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    await until(lambda: len(stand_in.drafts(ADA)) == 1)
    [draft] = stand_in.drafts(ADA)

    stop = stand_in.stop(ADA, draft["draft_id"])
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)
    await until(lambda: stand_in.offsets[-1] == stop["update_id"] + 1)

    assert stand_in.htmls(ADA) == ["<p>A <b>saddle</b></p>"]
    assert stand_in.sent() == []
    assert len(stand_in.drafts(ADA)) == 1
    assert await statuses(db) == ["stopped"]
    [asked] = await message_ids(db)
    [line] = [record for record in caplog.records if record.name == replies.__name__]
    assert (line.levelno, line.getMessage()) == (
        logging.INFO,
        f"message {asked}: the Stop of its answer was taken",
    )
    assert "saddle" not in caplog.text


async def test_no_draft_is_asked_once_the_stop_was_taken(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Telegram still takes a draft under a stopped number, measured: the bot itself
    writes no more. Here the turn's halt is held back, and its model writes on after the
    Stop was taken: nothing more is shown, and what it wrote by its halt is the message."""
    first, more, wrote = asyncio.Event(), asyncio.Event(), asyncio.Event()
    lineup.add(
        "standard",
        TextDelta("A saddle"),
        first,
        TextDelta(" and a chain"),
        wrote.set,
        more,
        DONE,
    )
    stopping, may_stop = TurnRunner.stop, asyncio.Event()

    async def held_back(self: TurnRunner, turn_id: Any) -> bool:
        await may_stop.wait()
        return await stopping(self, turn_id)

    monkeypatch.setattr(TurnRunner, "stop", held_back)
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: len(stand_in.drafts(ADA)) == 1)
    stop = stand_in.stop(ADA, stand_in.drafts(ADA)[0]["draft_id"])
    await until(lambda: stand_in.offsets[-1] == stop["update_id"] + 1)
    first.set()
    await asyncio.wait_for(wrote.wait(), PATIENCE_S)
    # Time for a draft of the newer text, which must not come.
    await asyncio.sleep(0.1)
    may_stop.set()
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)

    assert htmls_of(stand_in.drafts(ADA)) == ["<p>A saddle</p>"]
    assert stand_in.htmls(ADA) == ["<p>A saddle and a chain</p>"]
    assert await statuses(db) == ["stopped"]


async def test_a_stop_before_any_word_is_answered_that_it_was_stopped(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession
) -> None:
    """In a sentence of Actio's own, plain: nothing was shown, and nothing is drawn."""
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("Never."), DONE)
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    [asked] = await message_ids(db)
    stand_in.stop(ADA, replies.draft_number(asked))

    await until(lambda: stand_in.texts(ADA) == [replies.STOPPED])
    await settled(db)
    assert stand_in.drawn() == []
    assert stand_in.drafts(ADA) == []
    assert await statuses(db) == ["stopped"]


async def test_a_stop_of_another_number_or_of_another_chat_stops_nothing(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A Stop stops only the answer of the chat it came from, under the number that chat's
    draft was written with: one of another number, one of another chat with the right
    number, and one of a group under that chat's id stop nothing, and the answer is
    written to its end."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("A saddle"), hold, TextDelta("."), DONE)
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    await until(lambda: len(stand_in.drafts(ADA)) == 1)
    number = stand_in.drafts(ADA)[0]["draft_id"]
    stand_in.stop(ADA, number + 1)
    stand_in.stop(BOB, number)
    last = stand_in.stop(ADA, number, chat_type="group")
    await until(lambda: stand_in.offsets[-1] == last["update_id"] + 1)
    hold.set()

    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)
    assert stand_in.htmls(ADA) == ["<p>A saddle.</p>"]
    assert await statuses(db) == ["completed"]
    assert said_by(caplog, replies.__name__) == []


async def test_a_stop_after_its_answer_ended_does_nothing_and_the_next_question_is_answered(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    lineup.add("standard", TextDelta("A saddle."), DONE)
    await bot()
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)
    [asked] = await message_ids(db)
    stand_in.stop(ADA, replies.draft_number(asked))
    stand_in.message(ADA, "And another?")

    await until(lambda: len(stand_in.drawn(ADA)) == 2)
    await settled(db)
    assert stand_in.htmls(ADA) == ["<p>A saddle.</p>", "<p>A saddle.</p>"]
    assert await statuses(db) == ["completed", "completed"]
    assert said_by(caplog, replies.__name__) == []


async def test_a_stop_still_being_taken_at_the_shutdown_is_ended_with_it(
    open_app: Any,
    with_bot: Settings,
    stand_in: StandIn,
    lineup: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`Replies.ended` leaves no task of a Stop: one whose runner never answers is given
    `LAST_SENDS_S` with the chats' tasks, and ended."""
    monkeypatch.setattr(replies, "LAST_SENDS_S", 0.05)
    never, hold = asyncio.Event(), asyncio.Event()

    async def never_answering(*_: Any) -> bool:
        await never.wait()
        return False

    def stops() -> list[str]:
        return [
            task.get_name() for task in asyncio.all_tasks() if task.get_name().startswith("stop-")
        ]

    monkeypatch.setattr(TurnRunner, "stop", never_answering)
    lineup.add("standard", TextDelta("A saddle"), hold, TextDelta("."), DONE)
    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        stand_in.message(ADA, "Name a bike part.")
        await until(lambda: len(stand_in.drafts(ADA)) == 1)
        stop = stand_in.stop(ADA, stand_in.drafts(ADA)[0]["draft_id"])
        await until(lambda: stand_in.offsets[-1] == stop["update_id"] + 1)
        assert len(stops()) == 1
    hold.set()

    assert stops() == []


async def test_a_stopped_answer_never_sent_is_sent_at_the_next_start_with_what_it_wrote(
    open_app: Any,
    with_bot: Settings,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A crash between the stopped turn's end and its send: the next start answers from
    its record, with what it wrote, drawn, and no sentence after it; the model isn't asked
    again."""
    monkeypatch.setattr(replies, "LAST_SENDS_S", 0.05)
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("A **saddle**"), hold, TextDelta(" never."), DONE)
    sending = stand_in.hold("sendRichMessage")
    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        stand_in.message(ADA, "Name a bike part.")
        await until(lambda: len(stand_in.drafts(ADA)) == 1)
        stand_in.stop(ADA, stand_in.drafts(ADA)[0]["draft_id"])
        await until(lambda: stand_in.calls("sendRichMessage") == 1)
    assert await waiting(db) == 1
    assert await statuses(db) == ["stopped"]
    del stand_in.holding["sendRichMessage"]
    sending.set()

    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        await until(lambda: stand_in.calls("sendRichMessage") == 2)
        await settled(db)

    assert stand_in.htmls(ADA) == ["<p>A <b>saddle</b></p>", "<p>A <b>saddle</b></p>"]
    assert stand_in.sent() == []
    assert len(model.requests) == 1


# --- A stop, and a crash --------------------------------------------------------------


async def test_an_answer_stopped_by_a_shutdown_is_asked_again_at_the_next_start(
    open_app: Any,
    with_bot: Settings,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
) -> None:
    """The turn is interrupted, nothing is sent, and the message waits; the next start
    asks its question once more, and sends that answer."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("A sad"), hold, TextDelta("dle."), DONE)
    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        stand_in.message(ADA, "Name a bike part.")
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    assert stand_in.sent() == stand_in.drawn() == []
    assert await waiting(db) == 1
    hold.set()

    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        await until(lambda: len(stand_in.drawn(ADA)) == 1)

    assert stand_in.htmls(ADA) == ["<p>A saddle.</p>"]
    statuses = (await db.scalars(select(Turn.status).order_by(Turn.created_at, Turn.id))).all()
    assert list(statuses) == ["interrupted", "completed"]
    assert await waiting(db) == 0


async def test_a_question_asked_again_at_the_next_start_is_searched_in_the_knowledge_base_too(
    open_app: Any,
    with_bot: Settings,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    embedding: Embedding,
    clock: Any,
) -> None:
    """A question that is there already, answered once more (`starting.AnswerAgain`):
    embedded and shown the knowledge base's passages as it was the first time (ADR
    0080), never refused for having no documents of its own, and told as a chat's what
    the installation answers for and what the passages are (ADR 0081)."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Oil it"), hold, TextDelta(" monthly."), DONE)
    care = await a_document(db, None, *HANDBOOK, name=CARE)
    found = await found_for_question(db, [care], CHAIN)
    catalog = lineup.catalog(embedder=embedding)
    velora = answering_for(with_bot, "Velora Cycles")
    async with open_app(velora, catalog=catalog, telegram=client_of(stand_in)):
        stand_in.message(ADA, CHAIN)
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    assert await waiting(db) == 1
    hold.set()

    async with open_app(velora, catalog=catalog, telegram=client_of(stand_in)):
        await until(lambda: len(stand_in.drawn(ADA)) == 1)

    assert stand_in.htmls(ADA) == ["<p>Oil it monthly.</p>"]
    assert stand_in.sent() == []
    assert embedding.asked == [[CHAIN], [CHAIN]]
    first, again = model.requests
    assert last_said(again) == last_said(first) == f"{context.shown(found)}\n\n{CHAIN}"
    told = context.instructions(clock.now, passages=True, chat=context.Chat("Velora Cycles"))
    assert again.messages[0] == first.messages[0] == System(told)
    assert await shown_on_its_row(db) == [recorded_of(found), recorded_of(found)]


async def test_a_question_that_speaks_of_a_person_asked_again_is_asked_as_it_was(
    open_app: Any, with_bot: Settings, stand_in: StandIn, lineup: Any, clock: Any
) -> None:
    """Its model is told of a person at the next start as it was the first time (ADR
    0090)."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("You can"), hold, TextDelta(" ask."), DONE)
    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        stand_in.message(ADA, OF_A_PERSON)
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    hold.set()

    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        await until(lambda: len(stand_in.drawn(ADA)) == 1)

    told = context.instructions(clock.now, chat=context.Chat(), of_a_person=True)
    assert [request.messages for request in model.requests] == [
        [System(told), Asked(OF_A_PERSON)]
    ] * 2


async def test_an_answer_recorded_and_never_sent_is_sent_at_the_next_start(
    open_app: Any,
    with_bot: Settings,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A crash between the turn's end and the send: the answer is sent from the record,
    drawn, and the model isn't asked again."""
    monkeypatch.setattr(replies, "LAST_SENDS_S", 0.05)
    model = lineup.add("standard", TextDelta("A **saddle**."), DONE)
    sending = stand_in.hold("sendRichMessage")
    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        stand_in.message(ADA, "Name a bike part.")
        await until(lambda: stand_in.calls("sendRichMessage") == 1)
    assert await waiting(db) == 1
    del stand_in.holding["sendRichMessage"]
    sending.set()

    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        await until(lambda: stand_in.calls("sendRichMessage") == 2)
        await settled(db)

    assert stand_in.htmls(ADA) == ["<p>A <b>saddle</b>.</p>", "<p>A <b>saddle</b>.</p>"]
    assert stand_in.sent() == []
    assert len(model.requests) == 1


async def test_a_question_whose_process_died_is_given_up_on_and_asked_again_once(
    open_app: Any,
    with_bot: Settings,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    clock: Any,
    waits: list[float],
) -> None:
    """A turn its process left `running`: the next start waits until it may be given up
    on, gives up on it, and asks its question once more. The person sent it once: at a
    pace of one an hour it is asked again all the same."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("A sad"), hold, TextDelta("dle."), DONE)
    once = with_bot.model_copy(update={"limit_turns_per_user": Rate.parse("1/hour")})
    async with open_app(once, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        stand_in.message(ADA, "Name a bike part.")
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    # As a process that was killed leaves it: still running, and silent since.
    await db.execute(
        update(Turn).values(
            status="running",
            finished_at=None,
            answer_id=None,
            alive_at=clock.now - turns.STALE_AFTER,
        )
    )
    await db.commit()
    hold.set()

    async with open_app(once, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        await until(lambda: len(stand_in.drawn(ADA)) == 1)
        await settled(db)

    assert stand_in.htmls(ADA) == ["<p>A saddle.</p>"]
    assert waits.count(turns.STALE_AFTER.total_seconds()) == 1
    statuses = (await db.scalars(select(Turn.status).order_by(Turn.created_at, Turn.id))).all()
    assert list(statuses) == ["interrupted", "completed"]


async def test_an_update_delivered_again_after_a_restart_is_not_asked_again(
    open_app: Any,
    with_bot: Settings,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A crash between a message's commit and the poll that confirms it: Telegram
    delivers it again to the next start, which keeps it once, as nothing to say a line
    of, and answers what follows."""
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        first = stand_in.message(ADA, "Name a bike part.")
        await until(lambda: len(stand_in.drawn(ADA)) == 1)
        await settled(db)
    stand_in.held = [first]
    last = stand_in.message(ADA, "And another?")

    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        await until(lambda: len(stand_in.drawn(ADA)) == 2)
        await until(lambda: stand_in.offsets[-1] == last["update_id"] + 1)

    assert len(model.requests) == 2
    assert await rows(db, ChannelMessage) == 2
    # Nor is it passed over as one that breaks, which would hide a message not kept once.
    assert said_by(caplog, telegram.__name__) == []


# --- A burst answered as one ------------------------------------------------------------

BURST = ("My brakes squeak", "since it rained", "what do I do?")
"""One thought as a person may write it, in three messages."""

AS_ONE = "My brakes squeak\nsince it rained\nwhat do I do?"
"""The one question they make."""


async def kept_before(db: AsyncSession, now: Any, *said: str | None) -> None:
    """Ada's messages, kept and waiting, as ones taken in before the app started leave
    them."""
    for n, each in enumerate(said, 1):
        await inbox.take_in(
            db,
            inbox.Incoming(chat=str(ADA), message=f"before-{n}", text=each),
            channel="telegram",
            account=TOKEN.partition(":")[0],
            now=now,
            new_id=new_id,
            admits=admitted,
        )
    await db.commit()


def said_as_one(caplog: pytest.LogCaptureFixture) -> list[tuple[int, str]]:
    """The lines that say how many messages were answered as one, each with its level."""
    return [
        (record.levelno, record.getMessage())
        for record in caplog.records
        if record.name == replies.__name__ and "as one" in record.getMessage()
    ]


def as_one(first: Any, count: int) -> tuple[int, str]:
    """The line of `count` messages answered as one, the first of them `first`, whole."""
    return (
        logging.INFO,
        f"message {first}: the first of {count} messages of its chat that are answered as one",
    )


async def test_three_messages_of_one_poll_are_one_question_with_one_turn_and_one_answer(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    held_quiet: HeldQuiet,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The model is asked their texts, a line's end between, in one message under the
    first one's id (ADR 0085); one answer is sent; all three are settled, and keep no
    text. One line says so, at `info`, by the first one's id and a count: no line holds a
    text of theirs."""
    model = lineup.add("standard", TextDelta("Clean the discs."), DONE)
    updates = [stand_in.message(ADA, said) for said in BURST]
    await bot()
    await until(lambda: updates[-1]["update_id"] + 1 in stand_in.offsets)
    held_quiet.over.set()

    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)

    [request] = model.requests
    assert history(request) == [Asked(AS_ONE)]
    assert stand_in.messages(ADA) == [("html", "<p>Clean the discs.</p>")]
    first, *_ = await message_ids(db)
    questions = await db.execute(select(Message.id, Message.parts).where(Message.role == "user"))
    assert [tuple(question) for question in questions] == [
        (first, [{"type": "text", "text": AS_ONE}])
    ]
    assert [await rows(db, table) for table in (Turn, ChannelMessage)] == [1, 3]
    assert await texts_kept(db) == [None, None, None]
    assert said_as_one(caplog) == [as_one(first, 3)]
    for said in BURST:
        assert said not in caplog.text


async def test_each_message_moves_the_wait_on_and_the_oldest_is_held_8_seconds_at_the_most(
    bot: Any, stand_in: StandIn, lineup: Any, clock: Any, held_quiet: HeldQuiet
) -> None:
    """2.5 s after the first; again after one that comes a second later; and after one that
    comes 7 s after the first, the one second that is left of the 8. Meanwhile nothing is
    asked of a model, and nothing is shown in the chat."""
    model = lineup.add("standard", TextDelta("Clean the discs."), DONE)
    await bot()
    stand_in.message(ADA, BURST[0])
    await until(lambda: len(held_quiet.asked) == 1)
    clock.advance(seconds=1)
    stand_in.message(ADA, BURST[1])
    await until(lambda: len(held_quiet.asked) == 2)
    clock.advance(seconds=6)
    stand_in.message(ADA, BURST[2])
    await until(lambda: len(held_quiet.asked) == 3)

    assert held_quiet.asked == [2.5, 2.5, 1.0]
    assert model.requests == []
    assert stand_in.calls("sendChatAction") == 0
    assert stand_in.messages(ADA, drafts=True) == []
    held_quiet.over.set()
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    assert [history(request) for request in model.requests] == [[Asked(AS_ONE)]]


async def test_a_message_kept_between_the_read_and_the_wait_ends_that_wait_at_once(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    held_quiet: HeldQuiet,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The chat's task has read one message, and a second is kept before it begins to
    wait: the wait, whose time doesn't run out here, is over all the same, and the chat is
    read again. Missed, the second would wait out the first one's time, and be asked
    without it."""
    model = lineup.add("standard", TextDelta("Clean the discs."), DONE)
    reading = inbox.waiting_messages
    read: list[int] = []

    async def then_another_is_kept(*args: Any, **kwargs: Any) -> Any:
        found = await reading(*args, **kwargs)
        read.append(len(found))
        if len(read) == 1:
            await sent_in_a_burst(stand_in, "what do I do?")
        return found

    monkeypatch.setattr(inbox, "waiting_messages", then_another_is_kept)
    await bot()
    stand_in.message(ADA, "My brakes squeak")
    await until(lambda: len(held_quiet.asked) == 2)

    assert read == [1, 2]
    held_quiet.over.set()
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    assert [history(request) for request in model.requests] == [
        [Asked("My brakes squeak\nwhat do I do?")]
    ]


async def test_a_message_kept_while_its_chat_was_read_and_found_empty_is_answered_all_the_same(
    bot: Any, stand_in: StandIn, lineup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Once its answer was sent, the chat's task reads the chat again and finds nothing;
    a message is kept before that read returns, whose wake starts no task, since the chat
    has one. The task reads once more: ended there, it would leave the message waiting
    until the chat's next one, or the next start."""
    lineup.offer("standard", ByQuestion())
    reading = inbox.waiting_messages
    found_nothing: list[bool] = []

    async def then_another_is_kept(*args: Any, **kwargs: Any) -> Any:
        found = await reading(*args, **kwargs)
        if not found and not found_nothing:
            found_nothing.append(True)
            await sent_in_a_burst(stand_in, "And another?")
        return found

    monkeypatch.setattr(inbox, "waiting_messages", then_another_is_kept)
    await bot()
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: len(stand_in.drawn(ADA)) == 2)
    assert found_nothing == [True]
    assert stand_in.htmls(ADA) == ["<p>Echo: Name a bike part.</p>", "<p>Echo: And another?</p>"]


@pytest.mark.parametrize(
    ("waited_s", "asked"), [(0, [2.5]), (1, [1.5]), (2.5, []), (3_600, [])], ids=str
)
async def test_messages_that_waited_through_a_restart_are_held_back_for_what_is_left_alone(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    clock: Any,
    quiets: list[float],
    waited_s: float,
    asked: list[float],
) -> None:
    """By when each was taken in: once the newest has waited 2.5 s, they are asked as one
    with no wait at all."""
    await kept_before(db, clock.now, *BURST)
    clock.advance(seconds=waited_s)
    model = lineup.add("standard", TextDelta("Clean the discs."), DONE)
    await bot()

    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)

    assert quiets == asked
    assert [history(request) for request in model.requests] == [[Asked(AS_ONE)]]


async def test_messages_that_come_while_an_answer_is_written_are_the_next_question_at_once(
    bot: Any, stand_in: StandIn, lineup: Any, clock: Any, quiets: list[float]
) -> None:
    """They join nothing of the question being answered: once it is, they are one question
    of their own, with it in its history, and waited long enough meanwhile."""
    model = ByQuestion()
    lineup.offer("standard", model)
    await bot()
    stand_in.message(ADA, "hold on to this")
    await until(lambda: len(model.requests) == 1)
    await sent_in_a_burst(stand_in, "And then?", "what do I do?")
    clock.advance(seconds=3)
    model.go.set()

    await until(lambda: len(stand_in.drawn(ADA)) == 2)

    assert [history(request) for request in model.requests] == [
        [Asked("hold on to this")],
        [
            Asked("hold on to this"),
            Assistant("Echo: hold on to this"),
            Asked("And then?\nwhat do I do?"),
        ],
    ]
    # The first one's own wait, and none for the two.
    assert quiets == [2.5]


async def test_ten_questions_that_wait_are_asked_as_one_at_once_and_the_eleventh_is_the_next(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    clock: Any,
    quiets: list[float],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """As many as are answered as one: no other is waited for, though all came just now.
    The one behind them is a question of its own, with a wait of its own."""
    said = ["hold on to 1", *(f"And {n}?" for n in range(2, 12))]
    await kept_before(db, clock.now, *said)
    model = ByQuestion()
    lineup.offer("standard", model)
    await bot()

    await until(lambda: len(model.requests) == 1)
    assert quiets == []
    model.go.set()
    await until(lambda: len(stand_in.drawn(ADA)) == 2)
    await settled(db)

    assert [history(request)[-1] for request in model.requests] == [
        Asked("\n".join(said[:10])),
        Asked("And 11?"),
    ]
    assert quiets == [2.5]
    assert said_as_one(caplog) == [as_one((await message_ids(db))[0], 10)]


async def test_nine_questions_that_wait_are_held_back_for_a_tenth(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, clock: Any, quiets: list[float]
) -> None:
    await kept_before(db, clock.now, *BURST, *BURST, *BURST)
    model = lineup.add("standard", TextDelta("Clean the discs."), DONE)
    await bot()

    await until(lambda: len(stand_in.drawn(ADA)) == 1)

    assert quiets == [2.5]
    assert history(model.requests[0]) == [Asked("\n".join([AS_ONE] * 3))]


async def test_a_start_that_waits_alone_is_greeted_with_no_wait(
    bot: Any, stand_in: StandIn, lineup: Any, quiets: list[float]
) -> None:
    """A command is answered alone: no message is waited for."""
    lineup.add("standard", TextDelta("Never."), DONE)
    await bot()
    stand_in.message(ADA, "/start")

    await until(lambda: stand_in.texts(ADA) == [GREETING])
    assert quiets == []


async def test_a_question_new_and_a_question_that_wait_together_are_three_answers_in_order(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, clock: Any
) -> None:
    """A command joins nothing, and nothing is joined over it: the second question is in
    a new conversation."""
    await kept_before(db, clock.now, "Name a bike part.", "/new", "And another?")
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    await bot()

    await until(lambda: len(stand_in.messages(ADA)) == 3)
    await settled(db)

    assert stand_in.messages(ADA) == [
        ("html", "<p>A saddle.</p>"),
        ("text", NEW_CONVERSATION),
        ("html", "<p>A saddle.</p>"),
    ]
    assert [history(request) for request in model.requests] == [
        [Asked("Name a bike part.")],
        [Asked("And another?")],
    ]
    assert await rows(db, Conversation) == 2


async def test_a_question_and_a_request_for_a_person_that_wait_together_are_two_answers(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, clock: Any
) -> None:
    """Each message is read by the rules for a person by itself: the question is asked
    without the request."""
    await kept_before(db, clock.now, *BURST, "Can I speak to somebody?")
    model = lineup.add("standard", TextDelta("Clean the discs."), DONE)
    await bot()

    await until(lambda: len(stand_in.messages(ADA)) == 2)
    await settled(db)

    assert stand_in.messages(ADA) == [
        ("html", "<p>Clean the discs.</p>"),
        ("text", replies.NO_PERSON["en"]),
    ]
    assert [history(request) for request in model.requests] == [[Asked(AS_ONE)]]


@ONE_MAY_OR_NONE
async def test_two_requests_for_a_person_are_answered_once_and_the_mark_is_the_firsts_time(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    plans_with: Any,
    db: AsyncSession,
    clock: Any,
    held_quiet: HeldQuiet,
    caplog: pytest.LogCaptureFixture,
    plan: str | None,
    sentences: dict[person.Language, str],
) -> None:
    """In the first one's language, with the sentence that holds; the chat keeps when the
    first came, not when it was answered, and each of the two as a line, by when it came;
    and the request is said in the log once."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    await bot(plans=plans_with(plans=DESK))
    await an_account(db, plan=plan)
    first = clock.now
    stand_in.message(ADA, "I need a real person")
    await until(lambda: len(held_quiet.asked) == 1)
    clock.advance(seconds=1)
    second = clock.now
    stand_in.message(ADA, "temsilci lütfen")
    await until(lambda: len(held_quiet.asked) == 2)
    clock.advance(seconds=2)
    held_quiet.over.set()

    await until(lambda: len(stand_in.sent(ADA)) == 1)
    await settled(db)

    assert stand_in.texts(ADA) == [sentences["en"]]
    assert await persons_asked_at(db) == [first]
    chat_id = await db.scalar(select(ChannelChat.id))
    one, other = await message_ids(db)
    assert await lines_kept(db) == [
        (one, chat_id, "I need a real person", first),
        (other, chat_id, "temsilci lütfen", second),
    ]
    assert model.requests == []
    asked_for = [line for line in said_by(caplog, replies.__name__) if "a person was" in line]
    assert len(asked_for) == 1


@pytest.mark.parametrize(
    ("said", "answered"),
    [
        pytest.param((None, None, None), UNREADABLE, id="photos"),
        pytest.param(
            ("I need a real person", "Get me a human", "temsilci lütfen"),
            replies.NO_PERSON["en"],
            id="requests for a person",
        ),
        pytest.param(
            BURST,
            "This message alone needs more than your plan allows in a session.",
            id="questions past the usage limit",
        ),
    ],
)
async def test_a_burst_no_turn_is_begun_for_is_answered_once_and_settled_together_after_it(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    clock: Any,
    plans_with: Any,
    caplog: pytest.LogCaptureFixture,
    said: tuple[str | None, ...],
    answered: str,
) -> None:
    """One sentence for all three, which wait with their texts until it was sent; then
    none waits, and one line says that they were answered as one."""
    await kept_before(db, clock.now, *said)
    model = lineup.add("standard", TextDelta("Never."), DONE)
    sending = stand_in.hold("sendMessage")
    await bot(plans=plans_with(guest=(1, 10)))

    await until(lambda: stand_in.calls("sendMessage") == 1)
    assert await waiting(db) == 3
    assert await texts_kept(db) == list(said)
    assert said_as_one(caplog) == []
    sending.set()
    await settled(db)
    await until(lambda: bool(said_as_one(caplog)))

    assert stand_in.texts(ADA) == [answered]
    assert model.requests == []
    assert await rows(db, Turn) == 0
    assert said_as_one(caplog) == [as_one((await message_ids(db))[0], 3)]
    for each in said:
        assert each is None or each not in caplog.text


async def test_a_burst_past_the_pace_is_told_so_once_and_all_of_it_is_settled(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    with_bot: Settings,
    held_quiet: HeldQuiet,
) -> None:
    """One question an hour, and it was asked: the three after it are refused with one
    sentence, and no model is asked them."""
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    await bot(settings=with_bot.model_copy(update={"limit_turns_per_user": Rate.parse("1/hour")}))
    held_quiet.over.set()
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)
    held_quiet.over.clear()
    await sent_in_a_burst(stand_in, *BURST)
    held_quiet.over.set()

    await until(lambda: len(stand_in.sent(ADA)) == 1)
    await settled(db)

    assert stand_in.texts(ADA) == [starting.too_fast(3600)]
    assert [history(request) for request in model.requests] == [[Asked("Name a bike part.")]]


async def test_a_burst_whose_one_sentence_cant_be_sent_for_now_waits_whole_with_its_texts(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    clock: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Every send of the sentence fails, through every pause: no turn was begun, so none
    of the three is settled, each keeps its text, and no line says that they were answered
    as one. The chat's next message has them answered, once, and is a question of its
    own; and each of the three, looked at twice, is one line of the chat's."""
    requests = ("I need a real person", "Get me a human", "temsilci lütfen")
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    tries = len(replies.AGAIN_AFTER_S) + 1
    stand_in.fail("sendMessage", *[refusal(500)] * tries)
    await kept_before(db, clock.now, *requests)
    await bot()

    await until(lambda: any("it waits" in line for line in said_by(caplog, replies.__name__)))
    assert stand_in.calls("sendMessage") == tries
    assert await texts_kept(db) == list(requests)
    assert await waiting(db) == 3
    assert said_as_one(caplog) == []
    stand_in.message(ADA, "Name a bike part.")

    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)
    assert stand_in.texts(ADA) == [replies.NO_PERSON["en"]] * (tries + 1)
    assert stand_in.htmls(ADA) == ["<p>A saddle.</p>"]
    assert [history(request) for request in model.requests] == [[Asked("Name a bike part.")]]
    assert said_as_one(caplog) == [as_one((await message_ids(db))[0], 3)]
    assert sorted(line[2] for line in await lines_kept(db)) == sorted(requests)


async def test_a_request_past_the_characters_the_rules_are_given_is_a_part_of_its_question(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, clock: Any
) -> None:
    """A message is told to be a question, and answered as one, by one reading of its first
    4,096 characters: with the question that waits behind it, it is one question. Read
    whole where it is answered, it would be a request for a person there, and the question
    behind it would be settled with that sentence, unasked."""
    late = "My brakes squeak. " * 228 + "Can I talk to a human?"
    await kept_before(db, clock.now, late, "what do I do?")
    model = lineup.add("standard", TextDelta("Clean the discs."), DONE)
    await bot()

    await until(lambda: len(stand_in.messages(ADA)) == 1)
    await settled(db)

    assert stand_in.messages(ADA) == [("html", "<p>Clean the discs.</p>")]
    assert [history(request) for request in model.requests] == [[Asked(f"{late}\nwhat do I do?")]]


async def test_a_begin_told_to_stop_settles_none_of_a_burst_and_the_next_start_asks_it_whole(
    open_app: Any,
    with_bot: Settings,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    clock: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The process is told to stop once the turn of a burst was begun and before it is
    committed: nothing of it is kept, each message waits with its text, and the next start
    asks them as one."""
    model = lineup.add("standard", TextDelta("Clean the discs."), DONE)
    beginning, stopping = starting.begin, replies.Replies.stop
    begun, stopped = asyncio.Event(), asyncio.Event()

    async def held_until_the_stop(*args: Any, **kwargs: Any) -> Any:
        started = await beginning(*args, **kwargs)
        begun.set()
        await stopped.wait()
        return started

    def noted(self: replies.Replies) -> None:
        stopping(self)
        stopped.set()

    monkeypatch.setattr(starting, "begin", held_until_the_stop)
    monkeypatch.setattr(replies.Replies, "stop", noted)
    await kept_before(db, clock.now, *BURST)
    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        await asyncio.wait_for(begun.wait(), PATIENCE_S)

    assert await texts_kept(db) == list(BURST)
    assert await waiting(db) == 3
    assert [await rows(db, table) for table in (Turn, Message)] == [0, 0]
    assert model.requests == []
    assert stand_in.messages(ADA) == []

    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        await until(lambda: len(stand_in.drawn(ADA)) == 1)
        await settled(db)
    assert [history(request) for request in model.requests] == [[Asked(AS_ONE)]]


async def test_a_burst_whose_begin_fails_on_postgres_is_asked_whole_after_a_pause(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    clock: Any,
    waits: list[float],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Postgres goes away in the transaction that begins its turn, as the messages after
    the first are settled in it: none is, and all are one question at the next try."""
    model = lineup.add("standard", TextDelta("Clean the discs."), DONE)
    settling = inbox.settle
    kept: list[list[str | None]] = []

    async def failing_once(session: AsyncSession, ids: Any, **kwargs: Any) -> None:
        await settling(session, ids, **kwargs)
        if not kept:
            kept.append(await texts_kept(db))
            raise OperationalError("UPDATE", {}, ConnectionError())

    monkeypatch.setattr(inbox, "settle", failing_once)
    await kept_before(db, clock.now, *BURST)
    await bot()

    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)

    # What another connection sees while the begin isn't committed.
    assert kept == [list(BURST)]
    assert replies.AGAIN_AFTER_S[0] in waits
    assert [history(request) for request in model.requests] == [[Asked(AS_ONE)]]


async def test_the_others_are_settled_with_the_begin_and_the_record_answers_the_first_once(
    open_app: Any,
    with_bot: Settings,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    clock: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """While its answer is written, only the first message waits, the question holding the
    others' text. The process ends before the answer was sent: the next start sends it
    from the record, once, and asks no model again."""
    monkeypatch.setattr(replies, "LAST_SENDS_S", 0.05)
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Clean the discs"), hold, TextDelta("."), DONE)
    sending = stand_in.hold("sendRichMessage")
    await kept_before(db, clock.now, *BURST)
    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        assert await texts_kept(db) == [BURST[0], None, None]
        assert await waiting(db) == 1
        hold.set()
        await until(lambda: stand_in.calls("sendRichMessage") == 1)
    assert await waiting(db) == 1
    del stand_in.holding["sendRichMessage"]
    sending.set()

    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        await until(lambda: stand_in.calls("sendRichMessage") == 2)
        await settled(db)

    assert stand_in.htmls(ADA) == ["<p>Clean the discs.</p>"] * 2
    assert stand_in.sent() == []
    assert [history(request) for request in model.requests] == [[Asked(AS_ONE)]]


async def test_a_first_message_asked_alone_is_answered_from_its_record_and_the_others_are_next(
    open_app: Any,
    with_bot: Settings,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    clock: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The process ended before it sent the first one's answer, and two more came: they
    were no part of its question. The record's answer settles the first alone, the two keep
    their texts, and they are asked next, as one."""
    monkeypatch.setattr(replies, "LAST_SENDS_S", 0.05)
    model = ByQuestion()
    lineup.offer("standard", model)
    sending = stand_in.hold("sendRichMessage")
    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        stand_in.message(ADA, "One")
        await until(lambda: stand_in.calls("sendRichMessage") == 1)
    await kept_before(db, clock.now, "Two", "Three")

    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        await until(lambda: stand_in.calls("sendRichMessage") == 2)
        assert await texts_kept(db) == ["One", "Two", "Three"]
        assert len(model.requests) == 1
        del stand_in.holding["sendRichMessage"]
        sending.set()
        await until(lambda: stand_in.calls("sendRichMessage") == 3)
        await settled(db)

    assert stand_in.htmls(ADA) == [
        "<p>Echo: One</p>",
        "<p>Echo: One</p>",
        "<p>Echo: Two\nThree</p>",
    ]
    assert history(model.requests[1]) == [
        Asked("One"),
        Assistant("Echo: One"),
        Asked("Two\nThree"),
    ]
    assert len(model.requests) == 2


async def test_a_burst_whose_answer_cant_be_sent_for_now_is_sent_from_its_record_at_the_next(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    clock: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Every send fails, through every pause: the first message waits alone. The chat's
    next message has the answer sent from its record, the others not asked again, and is
    asked as a question of its own."""
    model = ByQuestion()
    lineup.offer("standard", model)
    tries = len(replies.AGAIN_AFTER_S) + 1
    stand_in.fail("sendRichMessage", *[refusal(500)] * tries)
    await kept_before(db, clock.now, "One", "Two")
    await bot()
    await until(lambda: any("it waits" in line for line in said_by(caplog, replies.__name__)))
    assert await texts_kept(db) == ["One", None]
    stand_in.message(ADA, "Three")

    await until(lambda: stand_in.calls("sendRichMessage") == tries + 2)
    await settled(db)

    assert stand_in.htmls(ADA)[-2:] == ["<p>Echo: One\nTwo</p>", "<p>Echo: Three</p>"]
    assert [history(request)[-1] for request in model.requests] == [
        Asked("One\nTwo"),
        Asked("Three"),
    ]


async def test_postgres_away_as_a_burst_is_read_is_tried_again_after_a_pause(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    clock: Any,
    waits: list[float],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = lineup.add("standard", TextDelta("Clean the discs."), DONE)
    reading = inbox.waiting_messages
    failed: list[bool] = []

    async def failing_once(*args: Any, **kwargs: Any) -> Any:
        if not failed:
            failed.append(True)
            raise OperationalError("SELECT", {}, ConnectionError())
        return await reading(*args, **kwargs)

    monkeypatch.setattr(inbox, "waiting_messages", failing_once)
    await kept_before(db, clock.now, *BURST)
    await bot()

    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    assert failed == [True]
    assert replies.AGAIN_AFTER_S[0] in waits
    assert [history(request) for request in model.requests] == [[Asked(AS_ONE)]]


async def test_a_bursts_drafts_are_under_its_first_messages_number_whose_stop_stops_its_turn(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, clock: Any
) -> None:
    """One answer, one number, the question's; stopped, what it wrote is the one message,
    and nothing of the burst is left waiting or is asked again."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Clean the **discs**"), hold, TextDelta("."), DONE)
    await kept_before(db, clock.now, *BURST)
    await bot()
    await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    await until(lambda: len(stand_in.drafts(ADA)) == 1)
    first, *_ = await message_ids(db)
    assert stand_in.drafts(ADA)[0]["draft_id"] == replies.draft_number(first)
    stand_in.stop(ADA, replies.draft_number(first))

    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    await settled(db)

    assert stand_in.messages(ADA) == [("html", "<p>Clean the <b>discs</b></p>")]
    assert await statuses(db) == ["stopped"]
    assert len(model.requests) == 1


async def test_told_to_stop_while_a_chat_is_waited_for_its_task_ends_and_begins_nothing(
    open_app: Any,
    with_bot: Settings,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    held_quiet: HeldQuiet,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The stop ends the wait: here the chats' tasks are given an hour to end, and the
    shutdown takes none of it. Nothing is asked or sent, and the message waits for the next
    start, which answers it."""
    monkeypatch.setattr(replies, "LAST_SENDS_S", 3_600.0)
    model = lineup.add("standard", TextDelta("Clean the discs."), DONE)

    def chats() -> list[str]:
        return [
            task.get_name() for task in asyncio.all_tasks() if task.get_name().startswith("chat-")
        ]

    async with asyncio.timeout(PATIENCE_S):
        async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
            stand_in.message(ADA, "My brakes squeak")
            await until(lambda: len(held_quiet.asked) == 1)
            assert len(chats()) == 1

    assert chats() == []
    assert model.requests == []
    assert stand_in.messages(ADA, drafts=True) == []
    assert await texts_kept(db) == ["My brakes squeak"]
    held_quiet.over.set()

    async with open_app(with_bot, catalog=lineup.catalog(), telegram=client_of(stand_in)):
        await until(lambda: len(stand_in.drawn(ADA)) == 1)
        await settled(db)
    assert [history(request) for request in model.requests] == [[Asked("My brakes squeak")]]


async def test_a_chat_that_is_waited_for_holds_up_no_other(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    held_quiet: HeldQuiet,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ada's wait is held; Bob's question, sent after hers, is answered meanwhile."""
    lineup.offer("standard", ByQuestion())

    async def the_first_alone(arrived: asyncio.Event, seconds: float) -> bool:
        return not held_quiet.asked and await held_quiet(arrived, seconds)

    monkeypatch.setattr(replies, "quiet", the_first_alone)
    await bot()
    stand_in.message(ADA, "My brakes squeak")
    await until(lambda: len(held_quiet.asked) == 1)
    stand_in.message(BOB, "Hi")

    await until(lambda: stand_in.htmls(BOB) == ["<p>Echo: Hi</p>"])
    assert stand_in.messages(ADA) == []
    held_quiet.over.set()
    await until(lambda: stand_in.htmls(ADA) == ["<p>Echo: My brakes squeak</p>"])
