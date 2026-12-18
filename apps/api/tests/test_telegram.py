"""Telegram's Bot API, as the bot's client asks it, against a stand-in for Telegram at
the transport's level (`StandIn`): no test asks Telegram.

How a poll asks and confirms, how an update is read, how a text is sent, and what each of
Telegram's failures is taken for; and that the token, which is in every address, is in no
error's text and no line of the log, at any level. The stand-in is the end-to-end tests'
too (`test_channels_api.py`).
"""

import asyncio
import copy
import json
import logging
from collections import defaultdict
from contextlib import suppress
from typing import Any

import httpx2
import pytest

from actio.channels import telegram
from actio.channels.inbox import Incoming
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
    `timeout`. It records every call, and what is sent. A test tells it what to answer a
    method's next calls instead (`fail`), or to hold a method's answers until it sets
    their event (`hold`). An address that names another token is a 404, as Telegram's."""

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
        if method == "sendMessage":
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
def _no_token_in_the_log(caplog: pytest.LogCaptureFixture) -> Any:
    """Whatever a test of this file does, no line of the log holds the token, or its
    secret, at any level."""
    caplog.set_level(logging.DEBUG)
    yield
    assert SECRET not in caplog.text


# --- A poll -------------------------------------------------------------------------


async def test_a_poll_asks_for_messages_alone_and_confirms_by_an_offset(stand_in: StandIn) -> None:
    """A hundred at the most, for as long as the poll waits; what comes is the updates
    from the offset on, and the offset confirms each one before it."""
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
        {"timeout": 1, "limit": 100, "allowed_updates": ["message"]},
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


# --- What a failure is taken for ----------------------------------------------------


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
async def test_each_failure_is_a_kind_whose_text_says_nothing_of_the_address(
    stand_in: StandIn, failure: Failure, why: Why, retry_after: int | None
) -> None:
    """Its text is its kind alone, and nothing is chained to it: the libraries' errors
    may quote the address, which holds the token."""
    stand_in.fail("sendMessage", failure)

    with pytest.raises(TelegramError) as raised:
        await client_of(stand_in).send("4210734119", "An answer.")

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
