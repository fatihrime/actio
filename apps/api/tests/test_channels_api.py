"""The installation's Telegram bot, end to end: the app polls a stand-in for Telegram at
the transport's level (`test_telegram.StandIn`), takes each private message in, answers
it with the models file's default model as a question in the page is, under the same
limits, shows the answer while it is written, as drafts whose Stop stops it, and sends it
back, drawn from its Markdown as a rich message, and Actio's own sentences as plain texts;
and answers a request for a person with a sentence of Actio's own, asking no model. No
test asks Telegram, and none sleeps through a wait: the channels' pauses are noted, and
waited out at once.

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
from apps.api.tests.test_documents import NOON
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
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from valkey.asyncio import Valkey

from actio.catalog import Catalog, Embedder
from actio.channels import arrivals, drawing, inbox, person, replies, telegram
from actio.channels.models import ChannelChat, ChannelMessage
from actio.channels.replies import GREETING, NEW_CONVERSATION, UNREADABLE
from actio.chat import context, starting, turns
from actio.chat.answering import EXPLANATIONS
from actio.chat.models import Conversation, Message, Turn
from actio.chat.running import TurnRunner
from actio.core.budget import Budgets
from actio.core.database import create_engine, create_session_factory
from actio.core.ids import new_id
from actio.core.rate_limit import Rate
from actio.core.settings import Settings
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


async def until(done: Callable[[], bool], *, within: float = PATIENCE_S) -> None:
    """Wait until `done()` holds: the test fails after `within` seconds."""
    async with asyncio.timeout(within):
        while not done():  # noqa: ASYNC110 - what is waited for is noted by the stand-in
            await asyncio.sleep(0.01)


@pytest.fixture(autouse=True)
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Every pause the channels make, in seconds, noted and waited out at once; and a
    poll that waits a second for an update at the most: in every test here."""
    noted: list[float] = []

    async def noting(seconds: float) -> None:
        noted.append(seconds)
        await asyncio.sleep(0)

    monkeypatch.setattr(replies, "pause", noting)
    monkeypatch.setattr(telegram, "POLLED_FOR_S", 1)
    return noted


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
def _nothing_of_telegram_in_the_log(caplog: pytest.LogCaptureFixture) -> Any:
    caplog.set_level(logging.DEBUG)
    yield
    for secret in (SECRET, str(ADA), str(BOB)):
        assert secret not in caplog.text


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


@pytest.mark.parametrize(
    ("asked", "language"),
    [("I want to talk to a human, please.", "en"), ("BIR INSANLA GORUSMEK ISTIYORUM", "tr")],
    ids=["in English", "in Turkish, in capitals and without its letters"],
)
async def test_a_request_for_a_person_is_answered_in_its_language_and_asks_no_model(
    bot: Any,
    stand_in: StandIn,
    lineup: Any,
    db: AsyncSession,
    with_bot: Settings,
    clock: Any,
    monkeypatch: pytest.MonkeyPatch,
    asked: str,
    language: person.Language,
) -> None:
    """Recognised by rules (ADR 0082): Actio's own sentence, in the request's language,
    plain and with no preview, no draft before it, and the message settled. No model is
    asked, no turn begun, nothing kept of a conversation or in the usage ledger, nothing
    held, and nothing counted against the pace: the one question an hour it allows is the
    next message's, answered by the model. The chat keeps when it asked."""
    reserved: list[Any] = []
    reserving = UsageLimits.reserve

    async def noting(self: UsageLimits, *args: Any, **kwargs: Any) -> Any:
        reserved.append(args)
        return await reserving(self, *args, **kwargs)

    monkeypatch.setattr(UsageLimits, "reserve", noting)
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    await bot(settings=with_bot.model_copy(update={"limit_turns_per_user": Rate.parse("1/hour")}))
    stand_in.message(ADA, asked)

    await until(lambda: len(stand_in.sent(ADA)) == 1)
    await settled(db)

    assert stand_in.sent(ADA) == [
        {
            "chat_id": ADA,
            "text": replies.NO_PERSON[language],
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

    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: len(stand_in.drawn(ADA)) == 1)

    assert stand_in.htmls(ADA) == ["<p>A saddle.</p>"]
    assert history(model.requests[0]) == [Asked("Name a bike part.")]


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


async def test_after_a_request_for_a_person_the_bot_goes_on_answering_in_the_same_conversation(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, clock: Any
) -> None:
    """Nobody can take the chat over yet: the question after the request is asked of the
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


async def test_a_request_for_a_person_is_one_line_with_the_chats_id_of_actios_alone(
    bot: Any, stand_in: StandIn, lineup: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """At `info`; the message's text in no line at any level, and the chat's id on
    Telegram neither, which the fixture of every test here holds."""
    lineup.add("standard", TextDelta("Never."), DONE)
    await bot()
    stand_in.message(ADA, "Please connect me with a staff member.")

    await until(lambda: len(stand_in.sent(ADA)) == 1)
    await settled(db)

    chat_id = await db.scalar(select(ChannelChat.id))
    [record] = [record for record in caplog.records if record.name == replies.__name__]
    assert (record.levelno, record.getMessage()) == (
        logging.INFO,
        f"chat {chat_id}: a person was asked for",
    )
    for said in ("Please connect me with a staff member.", "staff member"):
        assert said not in caplog.text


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
    bot: Any, stand_in: StandIn, lineup: Any, with_bot: Settings
) -> None:
    lineup.add("standard", TextDelta("A saddle."), DONE)
    await bot(settings=with_bot.model_copy(update={"limit_turns_per_user": Rate.parse("1/hour")}))
    stand_in.message(ADA, "Name a bike part.")
    stand_in.message(ADA, "And another?")

    await until(lambda: len(stand_in.messages(ADA)) == 2)
    assert stand_in.messages(ADA) == [
        ("html", "<p>A saddle.</p>"),
        ("text", starting.too_fast(3600)),
    ]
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
    """The new guests' limit, under the channel's name: Bob's chat is the second in an
    hour where one is allowed; he is told once, and his second message is passed over
    quietly."""
    lineup.add("standard", TextDelta("A saddle."), DONE)
    once = with_bot.model_copy(update={"limit_guests_per_address": Rate.parse("1/hour")})
    await bot(settings=once)
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    stand_in.message(BOB, "Hi")
    last = stand_in.message(BOB, "Hello?")

    await until(lambda: stand_in.offsets[-1] == last["update_id"] + 1)
    assert stand_in.texts(BOB) == [inbox.too_many_new(3600)]
    assert await rows(db, ChannelChat) == 1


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
