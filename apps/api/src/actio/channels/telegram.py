"""Telegram's own: its Bot API's client, how the bot's updates are fetched and read, and
how a text is sent, as it is or drawn, and an answer shown as a draft while it is written
(ADR 0077, ADR 0078, ADR 0079).

A method of the Bot API is a `POST` of JSON to `https://api.telegram.org/bot<token>/<method>`.
**The token is in the address**, and whoever has it is the bot: so an address is never
written in the log, in an error's text or in a trace. A call is asked through a transport
alone, never through `httpx2.AsyncClient`, which writes each request's address in the log
at the `info` level, as `actio.core.searching` asks its server: no redirect followed, no
cookie kept, no proxy of the environment used. Each call has a connection of its own.
Whatever ends a call but a cancellation is a `TelegramError` of a kind (`Why`), whose
text is its kind alone, with nothing chained to it; an error nobody expected is one line
in the log, its kind and the line that raised it.

The bot's messages are fetched by a long poll (`getUpdates`), which answers as soon as
there is something, or empty after `POLLED_FOR_S`. Each update is taken in, in its own
transaction, before the next call confirms it, by an offset past its id
(`actio.channels.inbox`): while Postgres or Valkey is away it is tried again, after a
pause that grows, and nothing behind it is confirmed. A person's press of a draft's Stop
in a private chat (`stopped_message_generation`) is handed to `replies`, kept nowhere, and
confirmed whatever came of it. Passed over, and confirmed, is anything else that isn't a
message in a private chat from a person, and a message that breaks on an error of
Actio's own. Only one program may poll with a token: another one's call is
answered 409, said in the log the first time, and asked again after `CONFLICT_PAUSE_S`. A
token Telegram refuses ends the polling until the next start. Whatever goes wrong with
Telegram, the API stays up.
"""

import asyncio
import json
import logging
import math
import re
import ssl
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import suppress
from datetime import datetime, timedelta
from enum import StrEnum
from functools import cache
from typing import Any

import httpx2

from actio.catalog import Catalog
from actio.channels import drawing, inbox, replies
from actio.channels.inbox import Incoming
from actio.channels.models import Channel
from actio.channels.replies import DATABASE_AWAY, NotSentError, Replies, StopAsked, raised
from actio.chat.running import TurnRunner
from actio.core.rate_limit import GUESTS_ADDRESS, LimiterUnavailableError, Take
from actio.core.resources import Resources
from actio.core.settings import Settings
from actio.usage.limits import UsageLimits

logger = logging.getLogger(__name__)

CHANNEL: Channel = "telegram"

API = "https://api.telegram.org"
"""Where the Bot API is."""

SETTING = "ACTIO_TELEGRAM_BOT_TOKEN"
"""The variable the token is in, which the log names when Telegram refuses it."""

POLLED_FOR_S = 50
"""How long one poll waits for an update before it is answered empty: 50 s worked."""

CALLED_WITHIN_S = 15.0
"""How long a call is given, whole, beside a poll's own wait."""

CONNECTED_WITHIN_S = 5.0
"""How long the connection to Telegram is given to be taken."""

BYTES_AT_MOST = 8_000_000
"""The largest answer read: a poll's hundred updates of 4,096 characters each are well
under it."""

UPDATES_AT_MOST = 100
"""How many updates one poll asks for at most: Telegram's own most."""

PAUSES_S = (1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 60.0)
"""The pauses before Telegram, or the database, is asked again after a failure: growing,
and the last for as long as it lasts."""

CONFLICT_PAUSE_S = 30.0
"""How long before polling again, after another program's poll took the bot's messages."""

COMMANDS = (("new", "Start a new conversation"),)
"""What the bot's menu offers, told to Telegram once at each start. `/start` is the
button Telegram itself shows a new chat."""

_TOKEN = re.compile(r"([0-9]+):[A-Za-z0-9_-]+")
"""A token's form: the bot's id, a colon, and its secret."""

_HEADERS = {"Accept": "application/json"}

_AWAY = (httpx2.TransportError, ssl.SSLError, httpx2.DecodingError)
"""What the libraries are known to raise when Telegram can't be reached, its connection
breaks off, or its answer can't be unpacked."""

_FOR_NOW = (*DATABASE_AWAY, LimiterUnavailableError)
"""What keeps an update from being taken in for now: Postgres or Valkey away."""


class Why(StrEnum):
    """What ended a call that gave nothing."""

    AWAY = "away"
    """Telegram couldn't be reached, didn't answer in time, failed (5xx), or answered
    something that isn't its answer."""
    TOO_FAST = "too_fast"
    """429: too many messages, or drafts, in a chat, for `TelegramError.retry_after`
    seconds."""
    CONFLICT = "conflict"
    """409: another program polls with the token, or a webhook is set on the bot."""
    UNKNOWN_BOT = "unknown_bot"
    """401, a token whose secret is wrong, or 404, a text that is no token's: Telegram
    knows no such bot."""
    REFUSED = "refused"
    """Any other 4xx: 403 from a person who blocked the bot, 400 for a request it won't
    take."""


class TelegramError(Exception):
    """A call that gave nothing, and why. Its text is the kind alone."""

    def __init__(
        self, why: Why, *, status: int | None = None, retry_after: int | None = None
    ) -> None:
        super().__init__(why)
        self.why = why
        self.status = status
        """The HTTP status Telegram answered, where it answered one."""
        self.retry_after = retry_after
        """For `TOO_FAST`: how long to wait, in seconds."""


type Transport = Callable[[], httpx2.AsyncBaseTransport]
"""What makes one call's transport: a test's stand-in for Telegram is one."""


@cache
def trusted() -> ssl.SSLContext:
    """The TLS context of the authorities this machine trusts, never those an
    environment's variable names (`SSL_CERT_FILE`, `SSL_CERT_DIR`): made once in a
    process, at its first call, as `actio.core.searching` makes its own."""
    return httpx2.create_ssl_context(trust_env=False)


def direct() -> httpx2.AsyncBaseTransport:
    """One call's transport: over HTTP/1.1, through no proxy, with the authorities this
    machine trusts, connecting once and keeping no connection after its answer."""
    return httpx2.AsyncHTTPTransport(
        verify=trusted(),
        http1=True,
        http2=False,
        retries=0,
        limits=httpx2.Limits(max_connections=1, max_keepalive_connections=0),
    )


class Telegram:
    """The Bot API, for the bot whose token is `token`. `transport` is where a test
    reaches a stand-in of its own."""

    def __init__(self, token: str, *, transport: Transport = direct) -> None:
        self._token = token
        self._transport = transport
        form = _TOKEN.fullmatch(token)
        self.account: str | None = None if form is None else form[1]
        """The bot's id, the part of its token before the colon, which is no secret:
        `None` for a token that isn't of a token's form, which is asked nothing."""

    async def updates(self, offset: int | None) -> list[Any]:
        """The updates from `offset` on, which confirms every one before it: as soon as
        there is one, or none after `POLLED_FOR_S`. Two kinds of update: a message, and a
        person's press of a draft's Stop."""
        asked: dict[str, Any] = {
            "timeout": POLLED_FOR_S,
            "limit": UPDATES_AT_MOST,
            "allowed_updates": ["message", "stopped_message_generation"],
        }
        if offset is not None:
            asked["offset"] = offset
        found = await self._call("getUpdates", asked, within=POLLED_FOR_S + CALLED_WITHIN_S)
        if not isinstance(found, list):
            raise TelegramError(Why.AWAY)
        return found

    async def send(self, chat: str, text: str) -> None:
        """Send `text` to the chat `chat`, without a preview of a link in it: Telegram's
        servers would fetch the first address of a message the moment it is sent, so a
        link a model wrote could carry something out with nobody clicking it (ADR 0074's
        reasoning)."""
        await self._call(
            "sendMessage",
            {"chat_id": int(chat), "text": text, "link_preview_options": {"is_disabled": True}},
        )

    async def send_rich(self, chat: str, html: str) -> None:
        """Send `html`, of the tags Telegram draws, to the chat `chat` as a rich message,
        and nothing else: such a message has no preview, and none of its addresses was
        fetched by Telegram's servers, as measured, an address Telegram finds in its text
        among them (ADR 0078)."""
        await self._call("sendRichMessage", {"chat_id": int(chat), "rich_message": {"html": html}})

    async def send_rich_draft(self, chat: str, draft_id: int, html: str) -> None:
        """Show `html` in the chat `chat` as the draft `draft_id` of a rich message, with
        a Stop button, and nothing else: drafts under one id are shown as one text that
        grows, for 30 seconds or until the bot's next message. A press of the button is
        an update that names the chat and `draft_id` (`read`), and leaves the text in the
        chat until then. No address in a rich draft was fetched by Telegram, measured (ADR
        0079)."""
        await self._call(
            "sendRichMessageDraft",
            {
                "chat_id": int(chat),
                "draft_id": draft_id,
                "rich_message": {"html": html},
                "can_stop": True,
                "keep_on_stop": True,
            },
        )

    async def typing(self, chat: str) -> None:
        """Show in the chat that the bot is writing, for 5 seconds or less."""
        await self._call("sendChatAction", {"chat_id": int(chat), "action": "typing"})

    async def say_commands(self, commands: Sequence[tuple[str, str]]) -> None:
        """Tell Telegram the commands the bot's menu offers."""
        await self._call(
            "setMyCommands",
            {"commands": [{"command": name, "description": said} for name, said in commands]},
        )

    async def _call(
        self, method: str, asked: dict[str, Any], *, within: float = CALLED_WITHIN_S
    ) -> Any:
        """What `method` answered, asked with `asked`: its `result`. Raises
        `TelegramError`, and no other error but a cancellation."""
        try:
            async with asyncio.timeout(within):
                status, answer = await self._asked(method, asked, within)
        except TimeoutError:
            why = Why.AWAY
        except _AWAY:
            why = Why.AWAY
        # Every other error too: a call ends in its answer or in a kind. The log is told
        # its kind and where it was raised, never its text, which may hold the address
        # and with it the token.
        except Exception as error:  # noqa: BLE001 - the reason is the comment above
            logger.warning(
                "telegram: %s failed on an error nobody expected: %s", method, raised(error)
            )
            why = Why.AWAY
        else:
            return _result_of(status, answer)
        # Raised here, past the handlers, so that nothing is chained to it.
        raise TelegramError(why)

    async def _asked(self, method: str, asked: dict[str, Any], within: float) -> tuple[int, Any]:
        request = httpx2.Request(
            "POST",
            f"{API}/bot{self._token}/{method}",
            json=asked,
            headers=_HEADERS,
            extensions={"timeout": httpx2.Timeout(within, connect=CONNECTED_WITHIN_S).as_dict()},
        )
        async with self._transport() as transport:
            response = await transport.handle_async_request(request)
            try:
                body = await _body(response)
            finally:
                await response.aclose()
        try:
            answer = json.loads(body)
        except (ValueError, RecursionError):
            answer = None
        return response.status_code, answer


def _result_of(status: int, answer: Any) -> Any:
    """The `result` of an answer that is `ok`; else the kind of its failure, raised."""
    if status == 200 and isinstance(answer, dict) and answer.get("ok") is True:
        return answer.get("result")
    if status == 429:
        parameters = answer.get("parameters") if isinstance(answer, dict) else None
        wait = parameters.get("retry_after") if isinstance(parameters, dict) else None
        whole = wait if isinstance(wait, int) and not isinstance(wait, bool) and wait > 0 else 1
        raise TelegramError(Why.TOO_FAST, status=status, retry_after=whole)
    if status == 409:
        raise TelegramError(Why.CONFLICT, status=status)
    if status in (401, 404):
        raise TelegramError(Why.UNKNOWN_BOT, status=status)
    if 400 <= status < 500:
        raise TelegramError(Why.REFUSED, status=status)
    raise TelegramError(Why.AWAY, status=status)


async def _body(response: httpx2.Response) -> bytes:
    """What `response` holds, read and unpacked within `BYTES_AT_MOST`."""
    body = bytearray()
    async for piece in response.aiter_bytes():
        if len(body) + len(piece) > BYTES_AT_MOST:
            raise TelegramError(Why.AWAY)
        body += piece
    return bytes(body)


def _whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def read(update: object) -> tuple[int | None, Incoming | StopAsked | None]:
    """An update's id, and what it brings: a message in a private chat from a person,
    its text or nothing for anything else; a person's press of a draft's Stop in a
    private chat, its chat and the draft's number; or `None`, passed over, for every
    other update and message. An update without an id is `(None, None)`."""
    if not isinstance(update, dict) or not _whole(update.get("update_id")):
        return None, None
    update_id: int = update["update_id"]
    message = update.get("message")
    if not isinstance(message, dict):
        return update_id, _stop(update.get("stopped_message_generation"))
    chat, sender = message.get("chat"), message.get("from")
    if not isinstance(chat, dict) or chat.get("type") != "private" or not _whole(chat.get("id")):
        return update_id, None
    if not isinstance(sender, dict) or sender.get("is_bot") is not False:
        return update_id, None
    if not _whole(message.get("message_id")):
        return update_id, None
    text = message.get("text")
    return update_id, Incoming(
        chat=str(chat["id"]),
        message=str(message["message_id"]),
        text=text if isinstance(text, str) else None,
    )


def _stop(stopped: object) -> StopAsked | None:
    """A press of a draft's Stop (`stopped_message_generation`): in a private chat whose
    id is a whole number, of a draft whose number is one, never a `bool`; `None` for
    anything else."""
    if not isinstance(stopped, dict):
        return None
    chat = stopped.get("chat")
    if not isinstance(chat, dict) or chat.get("type") != "private" or not _whole(chat.get("id")):
        return None
    if not _whole(stopped.get("draft_id")):
        return None
    number: int = stopped["draft_id"]
    return StopAsked(chat=str(chat["id"]), number=number)


class _Sender:
    """How `replies` sends a text through the bot, its failures in no channel's form: a
    model's words drawn as the HTML `actio.channels.drawing` writes of them, in a message
    or a draft, which `replies` never sees."""

    def __init__(self, client: Telegram) -> None:
        self._client = client

    async def send(self, chat: str, text: str) -> None:
        try:
            await self._client.send(chat, text)
        except TelegramError as error:
            raise _not_sent(error) from None

    async def send_drawn(self, chat: str, markdown: str) -> None:
        html = await _html(markdown)
        try:
            await self._client.send_rich(chat, html)
        except TelegramError as error:
            raise _not_sent(error, drawn=True) from None

    async def typing(self, chat: str) -> None:
        try:
            await self._client.typing(chat)
        except TelegramError as error:
            raise _not_sent(error) from None

    async def send_draft(self, chat: str, number: int, markdown: str) -> None:
        html = await _html(markdown)
        try:
            await self._client.send_rich_draft(chat, number, html)
        except TelegramError as error:
            raise _not_sent(error, drawn=True) from None


async def _html(markdown: str) -> str:
    """`markdown` written as the HTML of a rich message, by `drawing.telegram_html`, for a
    message or a draft alike. Raises `NotSentError`, `undrawable`, for words it won't
    write."""
    try:
        # In a thread: reading a long answer can take a quarter of a second, measured.
        return await asyncio.to_thread(drawing.telegram_html, markdown)
    except drawing.NotDrawnError:
        raise NotSentError("undrawable") from None
    # A mistake of the reader's or the writer's: the words go as their text, so that an
    # answer that can't be written doesn't hold up its chat for good. Its kind and its
    # line, never its text.
    except Exception as error:  # noqa: BLE001 - the reason is the comment above
        logger.warning(
            "telegram: an answer couldn't be written to be drawn, on an error nobody expected: %s",
            raised(error),
        )
        raise NotSentError("undrawable") from None


UNDRAWABLE = 400
"""The status of a rich message Telegram won't draw, whose words may be sent as their text:
too many blocks, too deep, too many columns, too long, or nothing to show."""


def _not_sent(error: TelegramError, *, drawn: bool = False) -> NotSentError:
    """`error` as `replies` takes it: a wait, a refusal, a rich message that isn't drawn,
    or a failure for now, a refused token's among them, so that the message waits for a
    start with a token that works."""
    if error.why is Why.TOO_FAST:
        return NotSentError("wait", after=timedelta(seconds=error.retry_after or 1), status=429)
    if error.why is Why.REFUSED and drawn and error.status == UNDRAWABLE:
        return NotSentError("undrawable", status=error.status)
    if error.why is Why.REFUSED:
        return NotSentError("refused", status=error.status)
    return NotSentError("for_now", status=error.status)


def _pauses() -> Iterator[float]:
    """`PAUSES_S`, the last for as long as it is asked for."""
    yield from PAUSES_S
    while True:
        yield PAUSES_S[-1]


class TelegramBot:
    """The installation's Telegram bot, run in the API's process, where the gate in front
    of a model's server is and the runner that halts turns at a stop (ADR 0077).

    `start` polls in a task of its own, and returns at once: the API starts without
    waiting for Telegram. `stop`, at the stop signal, ends the polling at once, its
    request dropped, and begins no new turn; the running ones have the runner's grace.
    `ended`, at the shutdown, waits for that, while the database is still open."""

    def __init__(
        self,
        client: Telegram,
        *,
        settings: Settings,
        resources: Resources,
        catalog: Catalog,
        usage: UsageLimits,
        runner: TurnRunner,
        clock: Callable[[], datetime],
        new_id: Callable[[], uuid.UUID],
    ) -> None:
        self._client = client
        self._account = client.account or ""
        self._database = resources.database
        self._limiter = resources.limiter
        self._new_guests = settings.limit_guests_per_address
        self._clock = clock
        self._new_id = new_id
        self._replies = Replies(
            _Sender(client),
            channel=CHANNEL,
            account=self._account,
            answers_for=settings.channels_answer_for,
            database=resources.database,
            catalog=catalog,
            usage=usage,
            budgets=resources.budgets,
            limiter=resources.limiter,
            pace=settings.limit_turns_per_user,
            runner=runner,
            clock=clock,
            new_id=new_id,
        )
        self._polling: asyncio.Task[None] | None = None
        self._told: dict[str, datetime] = {}
        """The new chats told of the new guests' limit, each until the wait it was told:
        told once."""

    def start(self) -> None:
        self._polling = asyncio.create_task(self._poll(), name="telegram")

    def stop(self) -> None:
        self._replies.stop()
        if self._polling is not None:
            self._polling.cancel()

    async def ended(self) -> None:
        self.stop()
        if self._polling is not None:
            await asyncio.gather(self._polling, return_exceptions=True)
        await self._replies.ended()

    async def _poll(self) -> None:
        while True:
            try:
                await self._polled()
            # The API stays up, whatever goes wrong, and so does the bot: the kind and the
            # line, never a text.
            except Exception as error:  # noqa: BLE001 - the reason is the comment above
                logger.error(
                    "telegram: polling broke on an error nobody expected: %s: it begins again"
                    " in %d s",
                    raised(error),
                    PAUSES_S[-1],
                )
                await replies.pause(PAUSES_S[-1])
            else:
                return  # the token is refused: nothing more is asked with it

    async def _polled(self) -> None:
        if self._client.account is None:
            self._token_refused()
            return
        try:
            await self._client.say_commands(COMMANDS)
        except TelegramError as error:
            logger.warning("telegram: the bot's commands couldn't be set (%s)", error.why)
        await self._take_up()
        offset: int | None = None
        pauses = _pauses()
        away = conflicted = False
        while True:
            try:
                updates = await self._client.updates(offset)
            except TelegramError as error:
                if error.why is Why.UNKNOWN_BOT:
                    self._token_refused()
                    return
                if error.why is Why.CONFLICT:
                    if not conflicted:
                        conflicted = True
                        logger.warning(
                            "telegram: another program asks for this bot's messages, or a"
                            " webhook is set on it: Telegram answers only the newest of"
                            " them, so one process of one installation may poll with a"
                            " token. Asked again every %d s",
                            CONFLICT_PAUSE_S,
                        )
                    await replies.pause(CONFLICT_PAUSE_S)
                    continue
                if error.why is Why.TOO_FAST:
                    await replies.pause(float(error.retry_after or 1))
                    continue
                if not away:
                    away = True
                    logger.warning(
                        "telegram: the bot's messages can't be fetched (%s, status %s): asked"
                        " again after a growing pause",
                        error.why,
                        error.status,
                    )
                await replies.pause(next(pauses))
                continue
            if away:
                away = False
                logger.info("telegram: the bot's messages are fetched again")
                # An answer whose sends all failed meanwhile waits: it needn't wait for its
                # chat's next message.
                await self._take_up()
            pauses = _pauses()
            for update in updates:
                update_id, brought = read(update)
                if update_id is None:
                    continue
                if isinstance(brought, StopAsked):
                    # Of the moment: kept nowhere, and confirmed whatever came of it.
                    self._replies.stop_answer(brought.chat, brought.number)
                elif brought is not None:
                    await self._take_in(brought)
                # Only now, its message kept or refused, may the next poll confirm it.
                offset = update_id + 1

    def _token_refused(self) -> None:
        logger.error(
            "telegram: the bot's token, %s, is refused, or isn't one: nothing is polled until"
            " the API starts again",
            SETTING,
        )

    async def _take_up(self) -> None:
        """The chats with waiting messages, taken up once Postgres answers."""
        pauses = _pauses()
        while True:
            try:
                await self._replies.take_up()
            except _FOR_NOW as error:
                logger.warning(
                    "telegram: the waiting messages can't be read (%s): read again after a pause",
                    type(error).__name__,
                )
                await replies.pause(next(pauses))
            else:
                return

    async def _take_in(self, incoming: Incoming) -> None:
        """Keep the message, and wake its chat: tried until Postgres and Valkey answer,
        after a pause that grows, said when it begins and when it is over. Its update is
        confirmed only after this returns, so one a stop cuts short comes again. A message
        that breaks on an error of Actio's own is passed over, with a line that says so:
        it would break each time, and hold up everyone behind it."""
        pauses = _pauses()
        away = False
        while True:
            try:
                await self._kept(incoming)
            except _FOR_NOW as error:
                if not away:
                    away = True
                    logger.warning(
                        "telegram: a message can't be taken in (%s): tried again after a"
                        " growing pause, those behind it waiting",
                        type(error).__name__,
                    )
                await replies.pause(next(pauses))
                continue
            except Exception as error:  # noqa: BLE001 - the docstring says why
                logger.error(
                    "telegram: a message couldn't be taken in, on an error nobody expected:"
                    " %s: it is passed over",
                    raised(error),
                )
                return
            if away:
                logger.info("telegram: messages are taken in again")
                await self._take_up()  # as after Telegram was away
            return

    async def _kept(self, incoming: Incoming) -> None:
        """Keep the message in a transaction of its own, and wake its chat; or tell a new
        chat that the new guests' limit refused it. Raises `_FOR_NOW`'s errors."""
        now = self._clock()
        try:
            async with self._database() as db:
                chat_id = await inbox.take_in(
                    db,
                    incoming,
                    channel=CHANNEL,
                    account=self._account,
                    now=now,
                    new_id=self._new_id,
                    admits=self._admits,
                )
                await db.commit()
        except inbox.TooManyNewError as refused:
            await self._tell_too_many(incoming.chat, refused.wait, now)
        else:
            self._replies.wake(chat_id)

    async def _admits(self) -> None:
        """Count a new chat as a new guest, under the channel's name: raise
        `TooManyNewError` past the limit."""
        charged = await self._limiter.charge(
            Take(GUESTS_ADDRESS, CHANNEL, self._new_guests), now=self._clock()
        )
        if charged.wait:
            raise inbox.TooManyNewError(charged.wait)

    async def _tell_too_many(self, chat: str, wait: timedelta, now: datetime) -> None:
        """Tell a new chat the new guests' limit refused it, once while that lasts: a
        failed send of it is let go."""
        self._told = {told: until for told, until in self._told.items() if until > now}
        seconds = max(1, math.ceil(wait.total_seconds()))
        logger.info(
            "telegram: a new chat was refused for the new guests' limit, for about %d s", seconds
        )
        if chat in self._told:
            return
        self._told[chat] = now + wait
        with suppress(TelegramError):
            await self._client.send(chat, inbox.too_many_new(seconds))
