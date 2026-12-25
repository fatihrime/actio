"""WhatsApp's own: a delivery of Meta's WhatsApp Business Platform, the Cloud API, to the
installation's webhook, checked and read, and a text sent to a chat, a model's in
WhatsApp's own marks (ADR 0084), with the read receipt that shows that an answer is being
written (ADR 0083).

Meta delivers the messages people send the installation's number to an address of the
installation's, the webhook, and is never polled. It verifies the address first, by a
`GET` that sends back the token the installation made up (`challenge`), then `POST`s each
delivery, signed with the Meta app's secret (`signed`). Nothing of a delivery is parsed,
kept or answered before its signature fits, which is checked on its bytes exactly as
they came. Its messages are read (`read`), and each is kept in a transaction of its own
and its chat woken (`actio.channels.arrivals`), before the route answers 200: a delivery
that isn't answered 200 is delivered again, and a message kept twice is one row. Postgres
or Valkey away, the delivery is refused for now (`NotNowError`), and Meta delivers it
again.

A person is named by their phone number where the message gives one, and else by their
business-scoped user id: that is the chat's id, sent to as `to` or as `recipient`, and in
no line of the log. A test number writes only to the phone numbers on its list of
recipients, and refused a text sent to a user id, as seen on 2026-12-20 (ADR 0083,
revision of that day). A message of a group, a reaction, a system notice, and a person's
change or deletion of a message are passed over; any other type but a text can't be read,
and is answered so. What a delivery passes over, of the number's and for another number,
is counted in the log, in counts alone.

A text, and a read receipt, are a `POST` of JSON to the number's messages,
`{API}/{VERSION}/{phone_number_id}/messages`, the token in `Authorization: Bearer`,
through a transport alone, a connection of its own each (`actio.channels.calls`): at
Meta's Graph API, `API`, unless the settings name another address in its place, a
stand-in for Meta (`whatsapp_api_url`, said at the start). Whatever ends a call but a cancellation is a
`WhatsAppError` of a kind (`Why`), told by Meta's error code first and by the status where
no code can be read, whose text is the kind alone, with nothing chained to it; an error
nobody expected is one line, its kind and the line that raised it.

The log says ids of Actio's, kinds, statuses and Meta's error codes alone: never a text, a
name, a phone number or a person's id, the token, the app's secret, the verify token, a
challenge, a message's id on WhatsApp, or the text of Meta's error, which may quote a
number. The web server's access line of a verification, whose query holds the verify
token and the challenge, is written without its query (`actio.api.request_ids`).

What this rests on of Meta's was read in its documentation on 2026-12-18 and 19. The
verification of the address, a delivery's form and its signature, a text sent with `to`
and with `recipient`, a failed status and the read receipt were seen against Meta's own
service on 2026-12-20, with a test number, and the rest wasn't: each fact is said where it
is used, as seen or as read.
"""

import asyncio
import hashlib
import hmac
import json
import logging
import re
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

import httpx2
from pydantic import SecretStr

from actio.catalog import Catalog
from actio.channels import arrivals, calls, drawing
from actio.channels.arrivals import Arrivals, Refused
from actio.channels.calls import Transport, direct
from actio.channels.inbox import Incoming
from actio.channels.models import Channel
from actio.channels.replies import PART_AT_MOST, NotSentError, Replies, raised, units
from actio.chat.running import TurnRunner
from actio.core.resources import Resources
from actio.core.settings import Settings
from actio.usage.limits import UsageLimits

logger = logging.getLogger(__name__)

CHANNEL: Channel = "whatsapp"

API = "https://graph.facebook.com"
"""Where Meta's Graph API is, the Cloud API's among it: where a text and a read receipt
are asked, unless the settings name another address in its place (`Setup.api`)."""

VERSION = "v27.0"
"""The Graph API's version asked: its newest, of 2026-11-04, which Meta's examples for
WhatsApp use, and a version works for two years at least, as read in Meta's documentation
on 2026-12-18. Its texts and read receipts were answered on 2026-12-20, as seen."""

VARIABLES = {
    "whatsapp_access_token": "ACTIO_WHATSAPP_ACCESS_TOKEN",
    "whatsapp_phone_number_id": "ACTIO_WHATSAPP_PHONE_NUMBER_ID",
    "whatsapp_app_secret": "ACTIO_WHATSAPP_APP_SECRET",
    "whatsapp_verify_token": "ACTIO_WHATSAPP_VERIFY_TOKEN",
}
"""The channel's four settings, each by the variable it is read from: the channel is on
only where all four are set."""

SETTING = VARIABLES["whatsapp_access_token"]
"""The variable the access token is in, which the log names when Meta refuses it."""

API_VARIABLE = "ACTIO_WHATSAPP_API_URL"
"""The variable of the address a text and a read receipt are asked at in the place of
Meta's (`whatsapp_api_url`): no setting of the four, which alone turns nothing on, and is
never named among those missing."""

SIGNATURE = "X-Hub-Signature-256"
"""The header a delivery's signature is in: `sha256=` and the HMAC-SHA256 of the body,
with the app's secret as the key, in hexadecimal digits, as read in Meta's documentation
on 2026-12-18. Each of five real deliveries had it, as seen on 2026-12-20, and also
`X-Hub-Signature`, the SHA-1 one, which is not read."""

BODY_AT_MOST = 2_000_000
"""The largest delivery taken, in bytes: the proxy's bound at the webhook's path, which it
refuses past first, though a delivery can be up to 3 MB, as read in Meta's documentation
on 2026-12-18."""

DRAWN_AT_MOST = 3_500
"""The longest part of an answer written as one text in WhatsApp's marks, in characters of
its Markdown: under the 4,096 a text takes (`PART_AT_MOST`), with room for what the writing
adds, a list's numbers and the spaces before its lines, a quotation's marks, a code
block's, an address said after its link's text, and a second code unit for each character
outside the Basic Multilingual Plane, an emoji's. A part written longer than a text all the
same goes as its Markdown (`_written`)."""

TYPING_EVERY_S = 20.0
"""How often WhatsApp is told that an answer is being written: its typing indicator is
gone after 25 seconds, or once the answer is sent, as read in Meta's documentation on
2026-12-18."""

PAUSED_FOR_S = 6.0
"""How long a send Meta found too fast waits before it is sent again: Meta names no wait,
and one chat takes a message every 6 seconds, with bursts, as read in its documentation
on 2026-12-18."""

CALLED_WITHIN_S = 15.0
"""How long a call is given, whole."""

CONNECTED_WITHIN_S = 5.0
"""How long the connection to Meta is given to be taken."""

BYTES_AT_MOST = 100_000
"""The largest answer of Meta's read: a send's, or a read receipt's, is a few hundred
bytes."""

MESSAGE_ID_AT_MOST = 1_000
"""The longest id of a message that is taken, in characters: Meta's are a few dozen, 62
as seen on 2026-12-20."""

PASSED_OVER = frozenset({"reaction", "system", "edit", "revoke"})
"""The types of a delivered message that no person waits to have answered, which are
passed over: a reaction to a message, a notice of WhatsApp's, a person's change of a
message they sent and its deletion, as read in Meta's documentation on 2026-12-18."""

_ID = re.compile(r"[A-Za-z0-9.+_-]{1,200}")
"""A person's id that is taken: a phone number, or a business-scoped user id, two letters
of a country, a period, and up to 128 letters and digits, a parent one with a second
period, as read in Meta's documentation on 2026-12-18; as seen on 2026-12-20, a phone
number of 12 digits, and a user id of two capitals, a period and 16 digits. It goes into
a request and a row."""

_SIGNED = re.compile(r"sha256=([0-9A-Fa-f]{64})")
"""A signature's form, `sha256=` in lower case alone, its digits in either case."""

_TOO_FAST = frozenset({4, 80007, 130429, 131056})
"""Meta's codes of a call too fast: the app's, the account's, the number's throughput, and
one chat's pace. Meta's codes here and below are as read in its documentation on
2026-12-18."""

_NOT_ALLOWED = frozenset({0, 10, 190, 368, 131005, 131031, 133010, *range(200, 300)})
"""Meta's codes of a token, a permission or an account refused, and of a number that isn't
registered."""

_AWAY = frozenset({1, 2, 131000, 131016})
"""Meta's codes of a failure of its own, to be tried later."""

NUMBER_OUT_OF_REACH = "GraphMethodException"
"""The `type` of Meta's error for a number's id it doesn't know, or that the token has no
access to, whatever its code: 400, code 100 and subcode 33, "Object with ID … does not
exist, cannot be loaded due to missing permissions, or does not support this operation",
as Meta answered on 2026-12-18 a call with no token. Nothing about the message: it waits,
as for a token refused."""


class Why(StrEnum):
    """What ended a call that gave nothing, as read in Meta's documentation on 2026-12-18,
    which says to tell an error by its code rather than its status."""

    AWAY = "away"
    """Meta couldn't be reached, didn't answer in time, failed (a 5xx, or a code of its
    own failure), or answered something that isn't its answer."""
    TOO_FAST = "too_fast"
    """429, or a code of a rate limit: Meta names no wait, so a send waits
    `PAUSED_FOR_S`."""
    NOT_ALLOWED = "not_allowed"
    """The token, a permission or the account refused, or the number out of the token's
    reach: a code of those, Meta's error of type `NUMBER_OUT_OF_REACH` whatever its code,
    or a 401 or a 403 with no code. The message waits, since one settled while the account
    is blocked would be lost."""
    REFUSED = "refused"
    """Any other 4xx with a code: the 24 hours since the person's last message over, a
    number that isn't on WhatsApp, a recipient a test number may not write to, 400 and
    code 131030 as seen on 2026-12-20."""


class WhatsAppError(Exception):
    """A call that gave nothing, and why. Its text is the kind alone."""

    def __init__(self, why: Why, *, status: int | None = None, code: int | None = None) -> None:
        super().__init__(why)
        self.why = why
        self.status = status
        """The HTTP status Meta answered, where it answered one."""
        self.code = code
        """Meta's error code, where its answer had one that is a whole number."""


class NotNowError(Exception):
    """A delivery that can't be taken in for now, Postgres or Valkey away, which Meta is
    to deliver again: what was kept of it before stays kept, and is one row when it comes
    again."""


@dataclass(frozen=True, slots=True)
class Setup:
    """The channel's four settings, all set, and where its client asks."""

    access_token: SecretStr
    phone_number_id: str
    app_secret: SecretStr
    verify_token: SecretStr
    api: str
    """Where a text and a read receipt are asked: the address the settings name in the
    place of Meta's, or else Meta's, `API`."""


def setup_of(settings: Settings) -> Setup | None:
    """The channel's four settings, where `settings` has all four: `None` otherwise, and
    where it has some and not all, one line at `error` that names the variables missing,
    and never a value. The API starts either way. Where it has all four and an address
    in the place of Meta's (`whatsapp_api_url`), one line at `warning` says that the
    number's texts and read receipts go there, by its variable, never the address: a real
    number leaves it unset. The address alone turns nothing on, and says nothing."""
    token, number = settings.whatsapp_access_token, settings.whatsapp_phone_number_id
    secret, verify = settings.whatsapp_app_secret, settings.whatsapp_verify_token
    if token is not None and number is not None and secret is not None and verify is not None:
        api = settings.whatsapp_api_url
        if api is not None:
            logger.warning(
                "whatsapp: %s is set: the number's texts and read receipts go to the address"
                " there, and not to Meta",
                API_VARIABLE,
            )
        return Setup(token, number, secret, verify, api=API if api is None else api)
    missing = [variable for name, variable in VARIABLES.items() if getattr(settings, name) is None]
    if len(missing) < len(VARIABLES):
        logger.error(
            "whatsapp: the channel is off: it needs all four of its settings, and these are"
            " unset: %s",
            ", ".join(missing),
        )
    return None


# --- The webhook: its verification, a delivery's signature, and what it holds -----------


def challenge(query: Mapping[str, str], verify_token: str) -> str | None:
    """What Meta's verification of the webhook's address is answered with, the value of
    `hub.challenge` as it came, where `hub.mode` is `subscribe` and `hub.verify_token` is
    `verify_token`, compared in constant time; `None`, a refusal, for anything else, a
    parameter missing or empty among it. As read in Meta's documentation on 2026-12-18,
    and Meta's own verification was answered so on 2026-12-20, as seen. Never raises."""
    mode, token = query.get("hub.mode"), query.get("hub.verify_token")
    found = query.get("hub.challenge")
    if mode != "subscribe" or not token or not found:
        return None
    if not hmac.compare_digest(_bytes(token), _bytes(verify_token)):
        return None
    return found


def signed(secret: str, body: bytes, header: str | None) -> bool:
    """Whether `header`, a delivery's `X-Hub-Signature-256`, is the HMAC-SHA256 of `body`,
    its bytes exactly as they came, with `secret` as the key: `sha256=` in lower case,
    then 64 hexadecimal digits in either case, compared as bytes in constant time. As read
    in Meta's documentation on 2026-12-18: the signature is of the payload as sent, which
    escapes a character outside ASCII as `\\uXXXX`, so a parse written out again would
    differ. It fitted five real deliveries, as seen on 2026-12-20, none of which held a
    character outside ASCII: that it is of escaped bytes is still as read. Never
    raises."""
    if header is None:
        return False
    found = _SIGNED.fullmatch(header)
    if found is None:
        return False
    made = hmac.new(_bytes(secret), body, hashlib.sha256).digest()
    return hmac.compare_digest(made, bytes.fromhex(found[1]))


def _bytes(text: str) -> bytes:
    """`text` in UTF-8, a lone surrogate among it as its code point: never raises."""
    return text.encode("utf-8", "surrogatepass")


@dataclass(frozen=True, slots=True)
class Delivery:
    """What a delivery holds for the installation's number, in no channel's own form."""

    messages: tuple[Incoming, ...]
    """Its messages, in their order."""
    undelivered: tuple[int | None, ...]
    """Meta's error code of each message of the number's that it says wasn't delivered,
    a `failed` status: `None` where it gave none that is a whole number."""
    for_another_number: int
    """How many of its messages were in a change for another number than the
    installation's, or for none that can be read: an app may be subscribed for several,
    and with a wrong id in the setting every message is one of these."""
    passed_over: int
    """How many of its messages for the installation's number were passed over: a
    group's, one of a type no person waits to have answered, and one without a sender's
    id or an id of its own that can be taken."""


def read(payload: object, phone_number_id: str) -> Delivery:
    """What a delivery, `payload`, holds for the number `phone_number_id`, in the form
    read in Meta's documentation on 2026-12-18, and seen on 2026-12-20: each message as
    `Incoming`, its chat the sender's phone number, `from`, where it is a string, else
    their business-scoped user id, `from_user_id`, where that is, its message the
    message's id, and its text a text's body, or `None` for any other type; and the code
    of each status that says a message wasn't delivered. Passed over, and counted, each
    message of a change of the `messages` field: of a change for another number, or with
    no number that can be read (`for_another_number`); and of the number's, one of a
    group, one of a type no person waits to have answered (`PASSED_OVER`), and one without
    a sender's id that is 1 to 200 of `[A-Za-z0-9.+_-]` or without an id of its own
    (`passed_over`). So every message object of such a change is read or counted, once.
    Passed over, silently: a payload of another `object`, a change of another `field`,
    and every other status. Never raises."""
    messages: list[Incoming] = []
    undelivered: list[int | None] = []
    for_another_number = passed_over = 0
    if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
        return Delivery((), (), for_another_number=0, passed_over=0)
    for entry in _objects(payload.get("entry")):
        for change in _objects(entry.get("changes")):
            value = change.get("value")
            if change.get("field") != "messages" or not isinstance(value, dict):
                continue
            metadata = value.get("metadata")
            # An app may be subscribed for several numbers.
            if not isinstance(metadata, dict) or metadata.get("phone_number_id") != phone_number_id:
                for_another_number += len(_objects(value.get("messages")))
                continue
            for message in _objects(value.get("messages")):
                incoming = _incoming(message)
                if incoming is None:
                    passed_over += 1
                else:
                    messages.append(incoming)
            undelivered.extend(
                _code_of(status)
                for status in _objects(value.get("statuses"))
                if status.get("status") == "failed"
            )
    return Delivery(
        tuple(messages),
        tuple(undelivered),
        for_another_number=for_another_number,
        passed_over=passed_over,
    )


def _objects(found: object) -> list[dict[str, Any]]:
    """The objects in `found`, where it is a list; none otherwise."""
    if not isinstance(found, list):
        return []
    return [each for each in found if isinstance(each, dict)]


def _incoming(message: dict[str, Any]) -> Incoming | None:
    """A delivered message as `read` takes it: `None` for one passed over. Its chat is the
    phone number where `from` is a string, the id a text is sent to with `to`, which a test
    number takes, and else the user id where `from_user_id` is one: a `from` that isn't of
    a person's id's form passes the message over, and is never taken by the user id
    instead, so that a message whose number can't be taken isn't kept in a chat apart from
    the person's others."""
    kind = message.get("type")
    if "group_id" in message or (isinstance(kind, str) and kind in PASSED_OVER):
        return None
    phone, user_id = message.get("from"), message.get("from_user_id")
    chat = phone if isinstance(phone, str) else user_id if isinstance(user_id, str) else None
    if chat is None or _ID.fullmatch(chat) is None:
        return None
    message_id = message.get("id")
    if not isinstance(message_id, str) or not 0 < len(message_id) <= MESSAGE_ID_AT_MOST:
        return None
    if not message_id.isprintable():
        return None
    text = None
    if kind == "text":
        content = message.get("text")
        body = content.get("body") if isinstance(content, dict) else None
        text = body if isinstance(body, str) else None
    return Incoming(chat=chat, message=message_id, text=text)


def _code_of(status: dict[str, Any]) -> int | None:
    """Meta's error code of a status that says a message wasn't delivered: its first
    error's, where it is a whole number, as seen on 2026-12-20."""
    [first, *_] = _objects(status.get("errors")) or [{}]
    code = first.get("code")
    return code if _whole(code) else None


def _whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


# --- The client -------------------------------------------------------------------------


class WhatsApp:
    """The Cloud API, for the number `phone_number_id`, with the access token `token`,
    asked at `api`, Meta's Graph API unless the settings name a stand-in in its place.
    `transport` is where a test reaches a stand-in of its own.

    A refusal of the token, the account or the number (`NOT_ALLOWED`) is said once, at
    `error`, at the first, and not again until Meta has taken a call of the number's,
    which is said once, at `info`: while it lasts every call is refused, a message's
    tries and its read receipts every 20 s among them. Any other refusal is one line a
    call."""

    def __init__(
        self,
        token: str,
        phone_number_id: str,
        *,
        api: str = API,
        transport: Transport = direct,
    ) -> None:
        self._token = token
        self._api = api
        self._transport = transport
        self.account = phone_number_id
        """The number's id at Meta, which is no secret, and is the chats' `account`."""
        self._not_allowed = False
        """Whether Meta's last word on the number's calls was that it allows none."""

    async def send(self, chat: str, text: str) -> None:
        """Send `text` to the chat `chat`: to a business-scoped user id, which holds a
        period, as `recipient`, with no `to`, and to a phone number as `to`, with no
        `recipient`, as read in Meta's documentation on 2026-12-18, which says `to` wins
        where both are given. As seen on 2026-12-20, a test number took a text to the phone
        number as `to`, and refused the same text to the user id as `recipient`, code
        131030 (`Why.REFUSED`): so a chat is the phone number where Meta gives one
        (`read`). No preview of a link in it is asked for (`preview_url`), so that no link
        a model wrote is fetched on anyone's behalf (ADR 0074's reasoning). Accepted is not
        delivered: Meta may say later that it wasn't (`read`), as it did on 2026-12-20 of
        the texts it took, code 131031, the account locked."""
        to = {"recipient": chat} if "." in chat else {"to": chat}
        await self._call(
            "a text",
            {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                **to,
                "type": "text",
                "text": {"preview_url": False, "body": text},
            },
        )

    async def typing(self, chat: str, message: str) -> None:  # noqa: ARG002 - by its message
        """Mark the message `message`, by its id on WhatsApp, read, which marks the chat's
        earlier ones read too, and show the person the typing indicator, until the answer
        is sent or 25 seconds have passed, as read in Meta's documentation on
        2026-12-18. The person's ticks turned blue and the indicator showed, as seen on
        2026-12-20."""
        await self._call(
            "a read receipt",
            {
                "messaging_product": "whatsapp",
                "status": "read",
                "message_id": message,
                "typing_indicator": {"type": "text"},
            },
        )

    async def _call(self, what: str, asked: dict[str, Any]) -> None:
        """Ask for `what`, with `asked`. Raises `WhatsAppError`, and no other error but a
        cancellation."""
        status: int | None = None
        code: int | None = None
        try:
            async with asyncio.timeout(CALLED_WITHIN_S):
                answered, answer = await self._asked(asked)
        except TimeoutError:
            why = Why.AWAY
        except calls.AWAY:
            why = Why.AWAY
        # Every other error too: a call ends in its answer or in a kind. The log is told
        # its kind and where it was raised, never its text, which may hold the token.
        except Exception as error:  # noqa: BLE001 - the reason is the comment above
            logger.warning(
                "whatsapp: %s failed on an error nobody expected: %s", what, raised(error)
            )
            why = Why.AWAY
        else:
            found, code = _kind_of(answered, answer)
            if found is None:
                if self._not_allowed:
                    self._not_allowed = False
                    logger.info("whatsapp: Meta takes the number's calls again")
                return
            why, status = found, answered
            self._say(what, why, code)
        # Raised here, past the handlers, so that nothing is chained to it.
        raise WhatsAppError(why, status=status, code=code)

    def _say(self, what: str, why: Why, code: int | None) -> None:
        """The client's line of a refusal, Meta's code, a number alone, never its text: of
        the token, the account or the number, once until Meta takes a call again; of
        anything else, at each."""
        said = "unknown" if code is None else code
        if why is Why.NOT_ALLOWED and not self._not_allowed:
            self._not_allowed = True
            logger.error(
                "whatsapp: Meta refused %s for the access token, %s, its account or the"
                " number, %s (code %s): the messages wait, and this is said again once Meta"
                " has taken the number's calls",
                what,
                SETTING,
                VARIABLES["whatsapp_phone_number_id"],
                said,
            )
        elif why is Why.REFUSED:
            logger.warning("whatsapp: Meta refused %s (code %s)", what, said)

    async def _asked(self, asked: dict[str, Any]) -> tuple[int, Any]:
        request = httpx2.Request(
            "POST",
            f"{self._api}/{VERSION}/{self.account}/messages",
            json=asked,
            headers={"Accept": "application/json", "Authorization": f"Bearer {self._token}"},
            extensions={
                "timeout": httpx2.Timeout(CALLED_WITHIN_S, connect=CONNECTED_WITHIN_S).as_dict()
            },
        )
        async with self._transport() as transport:
            response = await transport.handle_async_request(request)
            try:
                body = await calls.body_within(response, BYTES_AT_MOST)
            finally:
                await response.aclose()
        try:
            # An answer too long to be Meta's is none of its answers.
            answer = None if body is None else json.loads(body)
        except (ValueError, RecursionError):
            answer = None
        return response.status_code, answer


def _kind_of(status: int, answer: Any) -> tuple[Why | None, int | None]:
    """What an answer was: `None`, its call done, or the kind of its failure; and Meta's
    error code where it had one. Told by the code first, as Meta's documentation of
    2026-12-18 says to, and by the status where no code can be read."""
    error = answer.get("error") if isinstance(answer, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    if not _whole(code):
        code = None
    if status == 200 and isinstance(answer, dict) and error is None:
        return None, None
    if code in _TOO_FAST:
        return Why.TOO_FAST, code
    # The number's id unknown, or out of the token's reach, whatever its code: the
    # message is none of it. An `OAuthException` of code 100 is a parameter refused.
    if isinstance(error, dict) and error.get("type") == NUMBER_OUT_OF_REACH:
        return Why.NOT_ALLOWED, code
    if code in _NOT_ALLOWED:
        return Why.NOT_ALLOWED, code
    if code in _AWAY:
        return Why.AWAY, code
    if status == 429:
        return Why.TOO_FAST, code
    if status in (401, 403) and code is None:
        return Why.NOT_ALLOWED, code
    if 400 <= status < 500 and code is not None:
        return Why.REFUSED, code
    return Why.AWAY, code


class _Sender:
    """How `replies` sends a text through the number, its failures in no channel's form: a
    model's words written in WhatsApp's marks by `actio.channels.drawing`, which `replies`
    never sees. The number shows no draft: its `Replies` is told so, and asks for none."""

    def __init__(self, client: WhatsApp) -> None:
        self._client = client

    async def send(self, chat: str, text: str) -> None:
        try:
            await self._client.send(chat, text)
        except WhatsAppError as error:
            raise _not_sent(error) from None

    async def send_drawn(self, chat: str, markdown: str) -> None:
        """Send `markdown` as one text, in WhatsApp's marks (`_written`), by `send`: its
        failures are a plain text's, a refusal among them."""
        await self.send(chat, await _written(markdown))

    async def typing(self, chat: str, message: str) -> None:
        try:
            await self._client.typing(chat, message)
        except WhatsAppError as error:
            raise _not_sent(error) from None

    async def send_draft(self, chat: str, number: int, markdown: str) -> None:  # noqa: ARG002 - never asked
        """Never asked: WhatsApp shows no draft, and a refusal ends the drafts, were it."""
        raise NotSentError("refused")


async def _written(markdown: str) -> str:
    """`markdown` written in WhatsApp's marks, by `drawing.whatsapp_text`, as a text Meta
    takes. Raises `NotSentError`, `undrawable`, with nothing asked of Meta, for words the
    writer won't write, and for what it wrote of them that is no such text: blank, as of
    an empty heading alone, or longer than `PART_AT_MOST`. Meta would refuse either, and a
    refusal settles the message with the rest of its answer unsent."""
    try:
        # In a thread: reading a long answer can take a quarter of a second, measured.
        text = await asyncio.to_thread(drawing.whatsapp_text, markdown)
    except drawing.NotDrawnError:
        raise NotSentError("undrawable") from None
    # A mistake of the reader's or the writer's: the words go as their Markdown, so that an
    # answer that can't be written doesn't hold up its chat for good. Its kind and its
    # line, never its text.
    except Exception as error:  # noqa: BLE001 - the reason is the comment above
        logger.warning(
            "whatsapp: an answer couldn't be written in WhatsApp's marks, on an error nobody"
            " expected: %s",
            raised(error),
        )
        raise NotSentError("undrawable") from None
    if not text.strip() or units(text) > PART_AT_MOST:
        raise NotSentError("undrawable")
    return text


def _not_sent(error: WhatsAppError) -> NotSentError:
    """`error` as `replies` takes it: a wait of `PAUSED_FOR_S`, a refusal, or a failure for
    now, a refused token's or account's among them, so that the message waits for an
    account that works."""
    if error.why is Why.TOO_FAST:
        return NotSentError("wait", after=timedelta(seconds=PAUSED_FOR_S), status=error.status)
    if error.why is Why.REFUSED:
        return NotSentError("refused", status=error.status)
    return NotSentError("for_now", status=error.status)


# --- The number ----------------------------------------------------------------------


class WhatsAppNumber:
    """The installation's WhatsApp number, whose chats the API's process answers, where
    the gate in front of a model's server is and the runner that halts turns at a stop, as
    its Telegram bot's are (ADR 0083, ADR 0077).

    What the webhook's route asks of it: whether a verification is answered
    (`verified`), whether a delivery is signed (`signed`), and the taking in of one
    (`take_in`). `start` takes up the chats with a waiting message in a task of its own,
    and returns at once: the API starts without waiting for it. `stop`, at the stop
    signal, begins no new turn; the running ones have the runner's grace. `ended`, at the
    shutdown, waits for that, while the database is still open."""

    def __init__(
        self,
        client: WhatsApp,
        *,
        setup: Setup,
        settings: Settings,
        resources: Resources,
        catalog: Catalog,
        usage: UsageLimits,
        runner: TurnRunner,
        clock: Callable[[], datetime],
        new_id: Callable[[], uuid.UUID],
    ) -> None:
        self._client = client
        self._app_secret = setup.app_secret
        self._verify_token = setup.verify_token
        sender = _Sender(client)
        self._replies = Replies(
            sender,
            channel=CHANNEL,
            account=client.account,
            answers_for=settings.channels_answer_for,
            # Texts in WhatsApp's own marks, no draft, and the typing indicator, which
            # WhatsApp shows for 25 seconds or less.
            draws=True,
            drawn_at_most=DRAWN_AT_MOST,
            drafts=False,
            typing_every_s=TYPING_EVERY_S,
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
        self._arrivals = Arrivals(
            self._replies,
            sender,
            channel=CHANNEL,
            account=client.account,
            database=resources.database,
            limiter=resources.limiter,
            new_guests=settings.limit_guests_per_address,
            clock=clock,
            new_id=new_id,
        )
        self._taking_up: asyncio.Task[None] | None = None
        self._one_at_a_time = asyncio.Lock()
        """Held while a delivery's messages are kept: Meta may deliver several at once, and
        two that each make the same new chat would break on the chat's key, one message
        lost. A delivery is taken in one at a time in the process, as Telegram's poll takes
        its updates; no call to Meta is made while it is held."""

    @property
    def replies(self) -> Replies:
        """What answers the number's chats, through which whoever takes one over sends to
        it too (`replies.Connected`)."""
        return self._replies

    def start(self) -> None:
        self._taking_up = asyncio.create_task(self._arrivals.take_up(), name="whatsapp")

    def stop(self) -> None:
        self._replies.stop()
        if self._taking_up is not None:
            self._taking_up.cancel()

    async def ended(self) -> None:
        self.stop()
        if self._taking_up is not None:
            await asyncio.gather(self._taking_up, return_exceptions=True)
        await self._replies.ended()

    def verified(self, query: Mapping[str, str]) -> str | None:
        """What Meta's verification of the webhook's address, asked with `query`, is
        answered with (`challenge`): `None` for a refusal. One line either way, which
        holds neither the token nor the challenge."""
        found = challenge(query, self._verify_token.get_secret_value())
        if found is None:
            logger.warning("whatsapp: a verification of the webhook's address was refused")
        else:
            logger.info("whatsapp: the webhook's address was verified")
        return found

    def signed(self, body: bytes, header: str | None) -> bool:
        """Whether a delivery, `body` with its signature's `header`, is signed with the
        app's secret (`signed`): one line where it isn't."""
        if signed(self._app_secret.get_secret_value(), body, header):
            return True
        logger.warning("whatsapp: a delivery's signature didn't fit: it is refused")
        return False

    async def take_in(self, body: bytes) -> None:
        """Take a signed delivery in: each message it holds for the number kept, in its
        order, in a transaction of its own, and its chat woken, one delivery at a time; a
        new chat past the new guests' limit told so once, nothing of it kept, once the next
        delivery may be taken in, so that no call to Meta holds that up; and a status
        that says a message wasn't delivered one line, with Meta's code. Its messages for
        another number are one line at `warning`, their count, which names the number's
        variable, since with a wrong id there every message is passed over and nothing is
        ever sent; and the number's that `read` passed over are one line at `info`, their
        count: each where it isn't zero, and neither says anything of the payload. A body
        that isn't a JSON object, and a message that breaks on an error of Actio's own, are
        passed over with a line: Meta would deliver them again, and they would break each
        time. Raises `NotNowError` while Postgres or Valkey is away."""
        try:
            payload = json.loads(body)
        except (ValueError, RecursionError):
            payload = None
        if not isinstance(payload, dict):
            logger.warning("whatsapp: a delivery that isn't a JSON object was passed over")
            return
        try:
            delivery = read(payload, self._client.account)
        # `read` raises nothing, by a property test: were it to, Meta would deliver it again
        # and again. Its kind and its line, never what it held.
        except Exception as error:  # noqa: BLE001 - the reason is the comment above
            logger.error(
                "whatsapp: a delivery couldn't be read, on an error nobody expected: %s: it"
                " is passed over",
                raised(error),
            )
            return
        if delivery.for_another_number:
            logger.warning(
                "whatsapp: %d of a delivery's messages weren't for the number whose id is in"
                " %s: they were passed over, as every message is while that setting is wrong",
                delivery.for_another_number,
                VARIABLES["whatsapp_phone_number_id"],
            )
        if delivery.passed_over:
            logger.info(
                "whatsapp: %d of a delivery's messages were passed over: a group's, one no"
                " person waits to have answered, or one without an id that can be taken",
                delivery.passed_over,
            )
        for code in delivery.undelivered:
            logger.warning(
                "whatsapp: a message wasn't delivered (code %s)",
                "unknown" if code is None else code,
            )
        refused: list[Refused] = []
        try:
            async with self._one_at_a_time:
                for incoming in delivery.messages:
                    try:
                        told = await self._arrivals.kept(incoming)
                    except arrivals.FOR_NOW as error:
                        logger.warning(
                            "whatsapp: a delivery can't be taken in (%s): it is refused for"
                            " now, and Meta delivers it again",
                            type(error).__name__,
                        )
                        raise NotNowError from None
                    except Exception as error:  # noqa: BLE001 - the docstring says why
                        logger.error(
                            "whatsapp: a message couldn't be taken in, on an error nobody"
                            " expected: %s: it is passed over",
                            raised(error),
                        )
                    else:
                        if told is not None:
                            refused.append(told)
        finally:
            # Once the next delivery may be taken in: no call to Meta holds it up.
            for told in refused:
                await self._arrivals.tell(told)
