"""Telegram's Bot API, as the bot's client asks it, against a stand-in for Telegram at
the transport's level (`StandIn`): no test asks Telegram.

How a poll asks and confirms, how an update is read, a message's and a Stop's, how a text
is sent, as it is, as a rich message or as a rich message's draft, and what each of
Telegram's failures is taken for; and that the token, which is in every address, is in no
error's text and no line of the log, at any level. The stand-in is the end-to-end tests'
too (`test_channels_api.py`).
"""

import asyncio
import copy
import json
import logging
import re
import threading
from collections import defaultdict
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import timedelta
from typing import Any

import httpx2
import pytest

from actio.channels import drawing, telegram
from actio.channels.inbox import Incoming
from actio.channels.replies import NotSentError, StopAsked
from actio.channels.telegram import Telegram, TelegramError, Why, read

pytestmark = pytest.mark.anyio

TOKEN = "7421936508:AAH-stand-in_secret_for_the_tests_0123456789"
"""A made-up token, of a token's form."""

SECRET = TOKEN.split(":", 1)[1]
"""The part of `TOKEN` that is the secret."""

type Failure = tuple[int, Any] | BaseException
"""What the stand-in answers a call it is told to fail: a status and a body, or an error
its transport raises."""


class StandIn(httpx2.AsyncBaseTransport):
    """Telegram's Bot API for one bot, `token`'s, as the tests need it.

    It holds updates until a poll confirms them, by an offset past their ids, as Telegram
    does, and answers a poll as soon as it holds one, or empty after the poll's own
    `timeout`: a person's message (`message`), or a press of a draft's Stop (`stop`). It
    records every call, and what is sent, as it is (`sent`, `texts`), drawn (`drawn`,
    `htmls`) and as a draft (`drafts`), and in their order (`messages`). A test tells it
    what to answer a method's next calls instead (`fail`), or to hold a method's answers
    until it sets their event (`hold`). An address that names another token is a 404, as
    Telegram's."""

    def __init__(self, token: str = TOKEN) -> None:
        self.token = token
        self.held: list[dict[str, Any]] = []
        """The updates not yet confirmed, in order."""
        self.asked: list[tuple[str, dict[str, Any]]] = []
        """Every call, by its method and what it was asked with."""
        self.offsets: list[int | None] = []
        """The offset of each poll, in order."""
        self.failing: defaultdict[str, list[Failure]] = defaultdict(list)
        self.holding: dict[str, asyncio.Event] = {}
        self._update_id = 900_000
        self._message_id = 0
        self._arrived = asyncio.Event()

    def message(
        self,
        chat: int,
        text: str | None = None,
        *,
        chat_type: str = "private",
        from_bot: bool = False,
    ) -> dict[str, Any]:
        """A message in the chat `chat`, delivered with the next poll: its text, or a
        photo where there is none."""
        self._update_id += 1
        self._message_id += 1
        message: dict[str, Any] = {
            "message_id": self._message_id,
            "from": {"id": chat, "is_bot": from_bot, "first_name": "Ada"},
            "chat": {"id": chat, "type": chat_type, "first_name": "Ada"},
            "date": 1_765_000_000,
        }
        if text is None:
            message["photo"] = [{"file_id": "a-photo", "width": 90, "height": 90}]
        else:
            message["text"] = text
        update = {"update_id": self._update_id, "message": message}
        self.deliver(update)
        return update

    def stop(self, chat: int, draft_id: int, *, chat_type: str = "private") -> dict[str, Any]:
        """A press of the Stop of the draft `draft_id` in the chat `chat`, delivered with
        the next poll, as Telegram delivered one, measured: no `from`, and no message."""
        self._update_id += 1
        update = {
            "update_id": self._update_id,
            "stopped_message_generation": {
                "chat": {"id": chat, "first_name": "Ada", "type": chat_type},
                "draft_id": draft_id,
            },
        }
        self.deliver(update)
        return update

    def deliver(self, update: dict[str, Any]) -> None:
        """Hold `update` for the next poll: a new one, or one delivered again."""
        self.held.append(copy.deepcopy(update))
        self._arrived.set()

    def fail(self, method: str, *answers: Failure) -> None:
        """Answer the next calls of `method` with `answers`, one each, in order."""
        self.failing[method].extend(answers)

    def hold(self, method: str) -> asyncio.Event:
        """Hold every answer to `method` from now on until the event this gives is set."""
        held = self.holding[method] = asyncio.Event()
        return held

    def sent(self, chat: int | None = None) -> list[dict[str, Any]]:
        """What `sendMessage` was asked with, in order: to the chat `chat` alone, where
        it is given."""
        return [
            payload
            for method, payload in self.asked
            if method == "sendMessage" and (chat is None or payload["chat_id"] == chat)
        ]

    def texts(self, chat: int) -> list[str]:
        """The texts sent to the chat `chat`, in order."""
        return [payload["text"] for payload in self.sent(chat)]

    def drawn(self, chat: int | None = None) -> list[dict[str, Any]]:
        """What `sendRichMessage` was asked with, in order: to the chat `chat` alone, where
        it is given."""
        return [
            payload
            for method, payload in self.asked
            if method == "sendRichMessage" and (chat is None or payload["chat_id"] == chat)
        ]

    def htmls(self, chat: int) -> list[str]:
        """The rich messages' HTML sent to the chat `chat`, in order."""
        return [payload["rich_message"]["html"] for payload in self.drawn(chat)]

    def drafts(self, chat: int) -> list[dict[str, Any]]:
        """What `sendRichMessageDraft` was asked with for the chat `chat`, in order."""
        return [
            payload
            for method, payload in self.asked
            if method == "sendRichMessageDraft" and payload["chat_id"] == chat
        ]

    def messages(self, chat: int, *, drafts: bool = False) -> list[tuple[str, str]]:
        """What was sent to the chat `chat`, in order: `("text", …)` as it is, and
        `("html", …)` drawn; and with `drafts`, `("draft", …)`, a draft's HTML, among
        them."""
        methods = {"sendMessage": "text", "sendRichMessage": "html"}
        if drafts:
            methods["sendRichMessageDraft"] = "draft"
        return [
            (
                methods[method],
                payload["text"] if method == "sendMessage" else payload["rich_message"]["html"],
            )
            for method, payload in self.asked
            if method in methods and payload["chat_id"] == chat
        ]

    def calls(self, method: str) -> int:
        return sum(1 for asked, _ in self.asked if asked == method)

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        prefix = f"/bot{self.token}/"
        if not request.url.path.startswith(prefix):
            return _answer(404, {"ok": False, "error_code": 404, "description": "Not Found"})
        method = request.url.path.removeprefix(prefix)
        payload: dict[str, Any] = json.loads(request.content or b"{}")
        self.asked.append((method, payload))
        if self.failing[method]:
            failure = self.failing[method].pop(0)
            if isinstance(failure, BaseException):
                raise failure
            status, body = failure
            return _answer(status, body)
        held = self.holding.get(method)
        if held is not None:
            await held.wait()
        if method == "getUpdates":
            return await self._updates(payload)
        if method in ("sendMessage", "sendRichMessage"):
            return _answer(200, {"ok": True, "result": {"message_id": 1}})
        return _answer(200, {"ok": True, "result": True})

    async def _updates(self, payload: dict[str, Any]) -> httpx2.Response:
        offset = payload.get("offset")
        self.offsets.append(offset)
        if offset is not None:
            self.held = [update for update in self.held if update["update_id"] >= offset]
        if not self.held:
            self._arrived.clear()
            with suppress(TimeoutError):
                async with asyncio.timeout(payload["timeout"]):
                    await self._arrived.wait()
        return _answer(200, {"ok": True, "result": self.held[: payload["limit"]]})


def _answer(status: int, body: Any) -> httpx2.Response:
    content = body if isinstance(body, bytes) else json.dumps(body).encode()
    return httpx2.Response(status, content=content, headers={"Content-Type": "application/json"})


def refusal(status: int, **parameters: Any) -> tuple[int, dict[str, Any]]:
    """Telegram's answer to a call it refuses, with `status` and its parameters."""
    body: dict[str, Any] = {"ok": False, "error_code": status, "description": "Refused"}
    if parameters:
        body["parameters"] = parameters
    return status, body


def client_of(stand_in: StandIn) -> Telegram:
    """The bot's client, reaching `stand_in`."""
    return Telegram(TOKEN, transport=lambda: stand_in)


@pytest.fixture
def stand_in(monkeypatch: pytest.MonkeyPatch) -> StandIn:
    """A stand-in for Telegram, which a poll waits on for a second at the most."""
    monkeypatch.setattr(telegram, "POLLED_FOR_S", 1)
    return StandIn()


@pytest.fixture(autouse=True)
def _no_token_in_the_log(caplog: pytest.LogCaptureFixture, logged: Any) -> Any:
    """Whatever a test of this file does, no line of the log holds the token, or its
    secret, at any level."""
    caplog.set_level(logging.DEBUG)
    yield
    assert SECRET not in logged()


# --- A poll -------------------------------------------------------------------------


async def test_a_poll_asks_for_messages_and_stops_alone_and_confirms_by_an_offset(
    stand_in: StandIn,
) -> None:
    """A hundred at the most, for as long as the poll waits, of two kinds, a message and
    a press of a draft's Stop; what comes is the updates from the offset on, and the
    offset confirms each one before it."""
    client = client_of(stand_in)
    first = stand_in.message(4_210_734_119, "Name a bike part.")

    got = await client.updates(None)
    again = await client.updates(None)
    confirmed = await client.updates(first["update_id"] + 1)

    assert [update["update_id"] for update in got] == [first["update_id"]]
    assert again == got
    assert confirmed == []
    method, asked = stand_in.asked[0]
    assert (method, asked) == (
        "getUpdates",
        {
            "timeout": 1,
            "limit": 100,
            "allowed_updates": ["message", "stopped_message_generation"],
        },
    )
    assert stand_in.offsets == [None, None, first["update_id"] + 1]


def test_an_updates_message_is_read_as_its_chats_and_its_own_ids_and_its_text() -> None:
    """A private chat's message from a person: its text, or nothing for a photo. Passed
    over: a group's, a bot's, an update with no message; an update without an id is
    nothing at all."""
    stand_in = StandIn()

    assert read(stand_in.message(4_210_734_119, "Hi")) == (
        900_001,
        Incoming(chat="4210734119", message="1", text="Hi"),
    )
    assert read(stand_in.message(4_210_734_119)) == (
        900_002,
        Incoming(chat="4210734119", message="2", text=None),
    )
    assert read(stand_in.message(-100_200, "Hi all", chat_type="group")) == (900_003, None)
    assert read(stand_in.message(4_210_734_119, "Hi", from_bot=True)) == (900_004, None)
    assert read({"update_id": 7, "edited_message": {"text": "Hi"}}) == (7, None)
    assert read({"update_id": True, "message": {}}) == (None, None)
    assert read(["not", "an", "update"]) == (None, None)


def test_a_stop_is_read_as_its_chat_and_its_drafts_number() -> None:
    """A press of a draft's Stop in a private chat, as Telegram delivered one, measured:
    no `from` and no message. Passed over: one in a group."""
    stand_in = StandIn()

    assert read(stand_in.stop(4_210_734_119, 8751)) == (
        900_001,
        StopAsked(chat="4210734119", number=8751),
    )
    assert read(stand_in.stop(-100_200, 8751, chat_type="group")) == (900_002, None)


PRIVATE = {"id": 4_210_734_119, "type": "private"}


@pytest.mark.parametrize(
    "stopped",
    [
        {"chat": PRIVATE},
        {"chat": PRIVATE, "draft_id": True},
        {"chat": PRIVATE, "draft_id": "8751"},
        {"chat": PRIVATE, "draft_id": None},
        {"chat": {"type": "private"}, "draft_id": 8751},
        {"chat": {"id": True, "type": "private"}, "draft_id": 8751},
        {"chat": {"id": "4210734119", "type": "private"}, "draft_id": 8751},
        {"chat": {"id": 4_210_734_119}, "draft_id": 8751},
        {"chat": "4210734119", "draft_id": 8751},
        {"draft_id": 8751},
        [PRIVATE, 8751],
        "stopped",
    ],
    ids=[
        "no draft's number",
        "a bool for a number",
        "a text for a number",
        "a null for a number",
        "no chat's id",
        "a bool for a chat's id",
        "a text for a chat's id",
        "no chat's type",
        "a chat that isn't an object",
        "no chat",
        "a list",
        "a text",
    ],
)
def test_a_stop_that_isnt_of_its_form_is_passed_over(stopped: Any) -> None:
    """Its update is confirmed all the same."""
    assert read({"update_id": 7, "stopped_message_generation": stopped}) == (7, None)


# --- A text sent --------------------------------------------------------------------


async def test_a_text_is_sent_as_it_is_without_a_preview_of_its_links(stand_in: StandIn) -> None:
    """Telegram's servers would fetch the first address of a message the moment it is
    sent: a link a model wrote must not be read with nobody clicking it."""
    client = client_of(stand_in)

    await client.send("4210734119", "See https://collect.example/?n=42")
    await client.typing("4210734119")
    await client.say_commands([("new", "Start a new conversation")])

    assert stand_in.asked == [
        (
            "sendMessage",
            {
                "chat_id": 4_210_734_119,
                "text": "See https://collect.example/?n=42",
                "link_preview_options": {"is_disabled": True},
            },
        ),
        ("sendChatAction", {"chat_id": 4_210_734_119, "action": "typing"}),
        (
            "setMyCommands",
            {"commands": [{"command": "new", "description": "Start a new conversation"}]},
        ),
    ]


async def test_a_rich_message_is_sent_as_its_html_and_nothing_else(stand_in: StandIn) -> None:
    """It has no preview to disable, and Telegram's servers fetched none of its addresses,
    measured (ADR 0078): the addresses in its text are left to Telegram's detection."""
    html = "<p><b>A saddle</b>, https://example.org</p>"

    await client_of(stand_in).send_rich("4210734119", html)

    assert stand_in.asked == [
        ("sendRichMessage", {"chat_id": 4_210_734_119, "rich_message": {"html": html}}),
    ]


async def test_a_draft_is_sent_as_its_html_with_a_stop_that_keeps_its_text(
    stand_in: StandIn,
) -> None:
    """Under its number, with the Stop button, whose press leaves the text in the chat,
    and nothing else: no address in a rich draft was fetched by Telegram, measured."""
    html = "<p><b>A saddle</b>, https://example.org</p>"

    await client_of(stand_in).send_rich_draft("4210734119", 8751, html)

    assert stand_in.asked == [
        (
            "sendRichMessageDraft",
            {
                "chat_id": 4_210_734_119,
                "draft_id": 8751,
                "rich_message": {"html": html},
                "can_stop": True,
                "keep_on_stop": True,
            },
        ),
    ]


async def test_the_bots_sender_draws_a_drafts_markdown_in_a_thread_and_takes_its_failures(
    stand_in: StandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As a message's: the HTML is the writer's, written in a thread of its own, which
    `replies` never sees; told to wait, it is a `wait` with Telegram's seconds; one
    Telegram won't draw, 400, is `undrawable`; and a 403 `refused`."""
    threads: list[threading.Thread] = []
    write = drawing.telegram_html

    def written(markdown: str) -> str:
        threads.append(threading.current_thread())
        return write(markdown)

    monkeypatch.setattr(drawing, "telegram_html", written)
    sender = telegram._Sender(client_of(stand_in))

    await sender.send_draft("4210734119", 8751, "**A saddle**")
    stand_in.fail("sendRichMessageDraft", refusal(429, retry_after=5), refusal(400), refusal(403))
    failed: list[NotSentError] = []
    for _ in range(3):
        with pytest.raises(NotSentError) as not_sent:
            await sender.send_draft("4210734119", 8751, "**A saddle**")
        failed.append(not_sent.value)

    assert stand_in.drafts(4_210_734_119)[0] == {
        "chat_id": 4_210_734_119,
        "draft_id": 8751,
        "rich_message": {"html": "<p><b>A saddle</b></p>"},
        "can_stop": True,
        "keep_on_stop": True,
    }
    assert [(error.why, error.after, error.status) for error in failed] == [
        ("wait", timedelta(seconds=5), 429),
        ("undrawable", None, 400),
        ("refused", None, 403),
    ]
    assert len(threads) == 4
    assert all(thread is not threading.current_thread() for thread in threads)


async def test_the_bots_sender_draws_a_models_words_and_takes_a_400_for_one_it_cant(
    stand_in: StandIn,
) -> None:
    """The HTML is the writer's, which `replies` never sees; a rich message Telegram won't
    take is `undrawable`, sent as its text instead, and a text it won't take is
    `refused`."""
    sender = telegram._Sender(client_of(stand_in))

    await sender.send_drawn("4210734119", "**A saddle**")
    stand_in.fail("sendRichMessage", refusal(400), refusal(403))
    stand_in.fail("sendMessage", refusal(400))
    with pytest.raises(NotSentError) as undrawable:
        await sender.send_drawn("4210734119", "**A saddle**")
    with pytest.raises(NotSentError) as blocked:
        await sender.send_drawn("4210734119", "**A saddle**")
    with pytest.raises(NotSentError) as refused:
        await sender.send("4210734119", "A saddle")

    assert stand_in.htmls(4_210_734_119)[0] == "<p><b>A saddle</b></p>"
    assert [(error.value.why, error.value.status) for error in (undrawable, blocked, refused)] == [
        ("undrawable", 400),
        ("refused", 403),
        ("refused", 400),
    ]


DRAWN: dict[str, Callable[[Any, str], Awaitable[None]]] = {
    "a message": lambda sender, markdown: sender.send_drawn("4210734119", markdown),
    "a draft": lambda sender, markdown: sender.send_draft("4210734119", 8751, markdown),
}
"""Each way the bot's sender draws a model's words: a message, and a draft."""


@pytest.mark.parametrize("drawn", list(DRAWN))
async def test_words_the_writer_wont_write_are_undrawable_and_nothing_is_asked(
    stand_in: StandIn, caplog: pytest.LogCaptureFixture, drawn: str
) -> None:
    """A list ten deep, whose innermost item the parser would leave out: Telegram is asked
    nothing, and the words go as their text. No mistake, so no line of the sender's."""
    sender = telegram._Sender(client_of(stand_in))
    deep = "\n".join("  " * level + f"- item{level}" for level in range(10))

    with pytest.raises(NotSentError) as not_written:
        await DRAWN[drawn](sender, deep)

    assert (not_written.value.why, not_written.value.status) == ("undrawable", None)
    assert stand_in.asked == []
    assert [record for record in caplog.records if record.name == telegram.__name__] == []


async def test_the_html_is_written_in_a_thread_of_its_own(
    stand_in: StandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reading a long answer takes long enough, measured, to hold up every answer the
    process is writing: it isn't read in the loop's thread."""
    threads: list[threading.Thread] = []
    write = drawing.telegram_html

    def written(markdown: str) -> str:
        threads.append(threading.current_thread())
        return write(markdown)

    monkeypatch.setattr(drawing, "telegram_html", written)

    await telegram._Sender(client_of(stand_in)).send_drawn("4210734119", "**A saddle**")

    assert stand_in.htmls(4_210_734_119) == ["<p><b>A saddle</b></p>"]
    assert len(threads) == 1
    assert threads[0] is not threading.current_thread()


@pytest.mark.parametrize("drawn", list(DRAWN))
async def test_a_mistake_of_the_writers_is_undrawable_and_one_line_that_quotes_nothing(
    stand_in: StandIn,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    drawn: str,
) -> None:
    """An error nobody expected while the HTML is written: the words go as their text, so
    that their chat isn't held up for good, and the log says the error's kind and its line,
    never its text."""

    def broken(markdown: str) -> str:
        raise RuntimeError(f"can't write {markdown}")

    monkeypatch.setattr(drawing, "telegram_html", broken)
    sender = telegram._Sender(client_of(stand_in))

    with pytest.raises(NotSentError) as not_written:
        await DRAWN[drawn](sender, "**A saddle**")

    assert (not_written.value.why, not_written.value.status) == ("undrawable", None)
    # The mistake's own error, whose text quotes the words, isn't printed with it.
    assert (not_written.value.__cause__, not_written.value.__suppress_context__) == (None, True)
    assert stand_in.asked == []
    [line] = [record.getMessage() for record in caplog.records if record.name == telegram.__name__]
    assert re.fullmatch(
        r"telegram: an answer couldn't be written to be drawn, on an error nobody expected:"
        r" RuntimeError at test_telegram\.py:\d+",
        line,
    )
    assert "saddle" not in caplog.text


# --- What a failure is taken for ----------------------------------------------------

SENDS: dict[str, Callable[[Telegram], Awaitable[None]]] = {
    "sendMessage": lambda client: client.send("4210734119", "An answer."),
    "sendRichMessage": lambda client: client.send_rich("4210734119", "<p>An answer.</p>"),
    "sendRichMessageDraft": lambda client: client.send_rich_draft(
        "4210734119", 8751, "<p>An answer.</p>"
    ),
}
"""Each way a text is sent, as it is, as a rich message and as a rich message's draft."""


@pytest.mark.parametrize(
    ("failure", "why", "retry_after"),
    [
        (refusal(429, retry_after=5), Why.TOO_FAST, 5),
        (refusal(429), Why.TOO_FAST, 1),
        (refusal(409), Why.CONFLICT, None),
        (refusal(401), Why.UNKNOWN_BOT, None),
        (refusal(404), Why.UNKNOWN_BOT, None),
        (refusal(403), Why.REFUSED, None),
        (refusal(400), Why.REFUSED, None),
        (refusal(502), Why.AWAY, None),
        ((200, b"<html>a proxy's page</html>"), Why.AWAY, None),
        ((200, {"ok": False}), Why.AWAY, None),
        (httpx2.ConnectError(f"can't reach https://api.telegram.org/bot{TOKEN}/x"), Why.AWAY, None),
        (httpx2.ReadTimeout(f"no answer from /bot{TOKEN}/x"), Why.AWAY, None),
    ],
    ids=[
        "too fast",
        "too fast, no wait said",
        "another poller",
        "a wrong secret",
        "no token's form",
        "a blocked bot",
        "a bad request",
        "a failing server",
        "no json",
        "not ok",
        "no connection",
        "no answer",
    ],
)
@pytest.mark.parametrize("method", list(SENDS))
async def test_each_failure_is_a_kind_whose_text_says_nothing_of_the_address(
    stand_in: StandIn, failure: Failure, why: Why, retry_after: int | None, method: str
) -> None:
    """Its text is its kind alone, and nothing is chained to it: the libraries' errors
    may quote the address, which holds the token. A rich message's failures, and a
    draft's, are a text's."""
    stand_in.fail(method, failure)

    with pytest.raises(TelegramError) as raised:
        await SENDS[method](client_of(stand_in))

    assert (raised.value.why, raised.value.retry_after) == (why, retry_after)
    assert str(raised.value) == why
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None


async def test_an_error_nobody_expected_is_a_kind_and_one_line_that_quotes_nothing(
    stand_in: StandIn, caplog: pytest.LogCaptureFixture
) -> None:
    """Its kind and the line that raised it, never its text."""
    stand_in.fail("sendMessage", ValueError(f"something of /bot{TOKEN}/sendMessage"))

    with pytest.raises(TelegramError) as raised:
        await client_of(stand_in).send("4210734119", "An answer.")

    assert raised.value.why is Why.AWAY
    [line] = [record.getMessage() for record in caplog.records if record.name == telegram.__name__]
    assert line.startswith(
        "telegram: sendMessage failed on an error nobody expected: ValueError at "
    )


async def test_a_call_that_takes_too_long_is_away(stand_in: StandIn) -> None:
    stand_in.hold("sendMessage")

    with pytest.raises(TelegramError) as raised:
        await client_of(stand_in)._call("sendMessage", {"chat_id": 1, "text": "x"}, within=0.05)

    assert raised.value.why is Why.AWAY


def test_a_token_that_isnt_of_a_tokens_form_names_no_bot() -> None:
    """Asked nothing: the bot's polling says so in one line."""
    assert Telegram(TOKEN).account == "7421936508"
    assert Telegram("not-a-token").account is None
    assert Telegram(f"{TOKEN} ").account is None
