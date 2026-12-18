"""The installation's Telegram bot, end to end: the app polls a stand-in for Telegram at
the transport's level (`test_telegram.StandIn`), takes each private message in, answers
it with the models file's default model as a question in the page is, under the same
limits, and sends the answer back, drawn from its Markdown as a rich message, and Actio's
own sentences as plain texts. No test asks Telegram, and none sleeps through a wait: the
channels' pauses are noted, and waited out at once.

Whatever a test here does, no line of the log holds the token or a chat's id on Telegram,
at any level."""

import asyncio
import logging
import re
import threading
from collections.abc import AsyncGenerator, Callable
from typing import Any

import pytest
from apps.api.tests.test_telegram import SECRET, TOKEN, StandIn, client_of, refusal
from pydantic import SecretStr
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from valkey.asyncio import Valkey

from actio.channels import drawing, inbox, replies, telegram
from actio.channels.models import ChannelChat, ChannelMessage
from actio.channels.replies import GREETING, NEW_CONVERSATION, UNREADABLE
from actio.chat import starting, turns
from actio.chat.answering import EXPLANATIONS
from actio.chat.models import Conversation, Turn
from actio.core.budget import Budgets
from actio.core.rate_limit import Rate
from actio.core.settings import Settings
from actio.identity.models import User
from actio.usage.limits import UsageLimits
from actio_llm import (
    Assistant,
    ChatRequest,
    Finish,
    FinishReason,
    ProviderUnavailableError,
    StreamEvent,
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
    """The test's settings, with a bot's made-up token."""
    return settings.model_copy(update={"telegram_bot_token": SecretStr(TOKEN)})


@pytest.fixture(autouse=True)
def _nothing_of_telegram_in_the_log(caplog: pytest.LogCaptureFixture) -> Any:
    caplog.set_level(logging.DEBUG)
    yield
    for secret in (SECRET, str(ADA), str(BOB)):
        assert secret not in caplog.text


@pytest.fixture
def bot(start_app: Any, with_bot: Settings, stand_in: StandIn, lineup: Any) -> Callable[..., Any]:
    """Start the app with the bot, its models the `lineup`'s, on the test's settings with
    a token, or on those given; `plans` as a test needs them."""

    async def started(
        *, settings: Settings | None = None, plans: Any = None, titles: str | None = None
    ) -> Any:
        return await start_app(
            settings or with_bot,
            catalog=lineup.catalog(titles=titles),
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
    assert telegram.PAUSES_S[0] in waits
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

    def broken(markdown: str) -> list[drawing.Part]:
        raise RuntimeError(f"can't read {markdown}")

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

    def parts(markdown: str) -> list[drawing.Part]:
        threads.append(threading.current_thread())
        return cut(markdown)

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
