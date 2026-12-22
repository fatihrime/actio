"""WhatsApp's own, below the app: a delivery's signature, Meta's verification of the
webhook's address, what a delivery holds, the four settings and the address in Meta's
place, and the Cloud API's client, against a stand-in for Meta at the transport's level
(`StandIn`): no test asks Meta.

How a text and a read receipt are sent, and what each of Meta's failures is taken for;
and that the token, the app's secret and the verify token are in no error's text and no
line of the log, at any level. The stand-in is the app's tests' too
(`test_whatsapp_api.py`). Meta's forms are as read in its documentation on 2026-12-18
and 19, and those of a delivery, a text, a failed status and a read receipt as seen
against Meta's own service on 2026-12-20: every person, number and id here is made up.
"""

import asyncio
import copy
import hashlib
import hmac
import json
import logging
import re
import threading
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any, get_args

import httpx2
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import SecretStr
from sqlalchemy import CheckConstraint

from actio.channels import drawing, whatsapp
from actio.channels.inbox import Incoming
from actio.channels.models import Channel, ChannelChat
from actio.channels.replies import PART_AT_MOST, NotSentError, units
from actio.channels.whatsapp import (
    BODY_AT_MOST,
    MESSAGE_ID_AT_MOST,
    PAUSED_FOR_S,
    SETTING,
    VERSION,
    Delivery,
    WhatsApp,
    WhatsAppError,
    Why,
    challenge,
    read,
    setup_of,
    signed,
)
from actio.core.settings import Settings

pytestmark = pytest.mark.anyio

TOKEN = "EAAG-a-made-up-access-token-for-the-tests-0123456789"
"""A made-up access token."""

NUMBER = "730042118865523"
"""A made-up id of the installation's number at Meta."""

SECRET = "a-made-up-app-secret-4f1c9e"
"""A made-up secret of the Meta app, which signs a delivery."""

VERIFY = "a-made-up-verify-token-9d2e71"
"""A made-up verify token, which the installation gives Meta."""

USER = "TR.73004211886552397104"
"""A person's made-up business-scoped user id."""

PHONE = "15550142273"
"""A person's made-up phone number, of the range kept for fiction."""

BLOCKED = (
    400,
    {
        "error": {
            "message": "API access blocked.",
            "type": "OAuthException",
            "code": 200,
            "error_subcode": 5258005,
        }
    },
)
"""What Meta answered the maintainer's token on 2026-12-18, the one answer to the
installation's own account seen: 400, and code 200, a permission's."""

OUT_OF_REACH = (
    400,
    {
        "error": {
            "message": f"Unsupported post request. Object with ID '{NUMBER}' does not exist,"
            " cannot be loaded due to missing permissions, or does not support this"
            " operation. Please read the Graph API documentation",
            "type": "GraphMethodException",
            "code": 100,
            "error_subcode": 33,
            "fbtrace_id": "Ab1",
        }
    },
)
"""What Meta answered on 2026-12-18 for a number's id it can't reach, seen: 400, code 100,
the code of a parameter refused, but of the type that says the number itself can't be
used, its id quoted in the words."""

type Failure = tuple[int, Any] | BaseException
"""What the stand-in answers a call it is told to fail: a status and a body, its bytes or
its JSON, or an error its transport raises."""


def signature(body: bytes, secret: str = SECRET) -> str:
    """`X-Hub-Signature-256` of `body`, as Meta writes it."""
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def text_message(
    text: str | None,
    *,
    message_id: str,
    user_id: str | None = USER,
    phone: str | None = PHONE,
    kind: str = "text",
    **more: Any,
) -> dict[str, Any]:
    """A person's message as Meta delivers it: a text, or of another `kind` without one;
    from a person with a business-scoped user id, a phone number, or both, as given, both
    unless told otherwise, as every message seen on 2026-12-20 had them."""
    message: dict[str, Any] = {"id": message_id, "timestamp": "1765000000", "type": kind}
    if phone is not None:
        message["from"] = phone
    if user_id is not None:
        message["from_user_id"] = user_id
    if kind == "text":
        message["text"] = {"body": text}
    return message | more


def delivery(
    *messages: dict[str, Any],
    statuses: list[dict[str, Any]] | None = None,
    number: str = NUMBER,
    field: str = "messages",
) -> dict[str, Any]:
    """A delivery of Meta's for the number `number`: `messages`, of people, and `statuses`
    of messages sent, each person named in `contacts` as Meta names them, by their name
    too."""
    value: dict[str, Any] = {
        "messaging_product": "whatsapp",
        "metadata": {"display_phone_number": "15550100001", "phone_number_id": number},
    }
    if messages:
        value["contacts"] = [{"profile": {"name": "Ada Lovelace"}, "wa_id": PHONE, "user_id": USER}]
        value["messages"] = list(messages)
    if statuses is not None:
        value["statuses"] = statuses
    return {
        "object": "whatsapp_business_account",
        "entry": [{"id": "102290129340398", "changes": [{"value": value, "field": field}]}],
    }


class StandIn(httpx2.AsyncBaseTransport):
    """Meta's Cloud API for one number, `number`, with the token `token`, as the tests
    need it: `POST /{VERSION}/{number}/messages`, a text or a read receipt.

    It records what it was asked, in order (`asked`), at which address each request was
    asked (`addresses`), the texts by their chat (`texts`) and the read receipts
    (`receipts`). A test tells it what to answer the next texts, or
    the next read receipts, instead (`fail`), or to hold every answer, or every text to
    one chat, until it sets their event (`hold`). Another address, or another token, is a
    401 with the code of a token refused, as Meta answered a made-up one on 2026-12-18."""

    def __init__(self, token: str = TOKEN, number: str = NUMBER) -> None:
        self.token = token
        self.number = number
        self.asked: list[dict[str, Any]] = []
        """Every call, by what it was asked with."""
        self.addresses: list[str] = []
        """Every request's address, whole, in order, another's included."""
        self.failing: defaultdict[str, list[Failure]] = defaultdict(list)
        self.held: asyncio.Event | None = None
        self.held_for: str | None = None
        self._sent = 0

    def fail(self, what: str, *answers: Failure) -> None:
        """Answer the next `what`, `text` or `read`, with `answers`, one each, in order."""
        self.failing[what].extend(answers)

    def hold(self, to: str | None = None) -> asyncio.Event:
        """Hold every answer from now on, or every text to the chat `to` alone where it is
        given, until the event this gives is set."""
        self.held, self.held_for = asyncio.Event(), to
        return self.held

    def texts(self, chat: str | None = None) -> list[str]:
        """The texts sent, to the chat `chat` alone where it is given, in order."""
        return [
            payload["text"]["body"]
            for payload in self.asked
            if payload.get("type") == "text"
            and (chat is None or chat in (payload.get("to"), payload.get("recipient")))
        ]

    def receipts(self) -> list[str]:
        """The messages' ids read receipts were asked for, in order."""
        return [payload["message_id"] for payload in self.asked if payload.get("status") == "read"]

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        self.addresses.append(str(request.url))
        if request.url.path != f"/{VERSION}/{self.number}/messages" or request.headers.get(
            "authorization"
        ) != (f"Bearer {self.token}"):
            return _answer(
                401,
                {
                    "error": {
                        "message": "Invalid OAuth access token",
                        "type": "OAuthException",
                        "code": 190,
                    }
                },
            )
        payload: dict[str, Any] = json.loads(request.content)
        self.asked.append(copy.deepcopy(payload))
        what = "read" if payload.get("status") == "read" else "text"
        if self.failing[what]:
            failure = self.failing[what].pop(0)
            if isinstance(failure, BaseException):
                raise failure
            return _answer(*failure)
        to = payload.get("to") or payload.get("recipient")
        if self.held is not None and self.held_for in (None, to):
            await self.held.wait()
        if what == "read":
            return _answer(200, {"success": True})
        self._sent += 1
        return _answer(
            200,
            {
                "messaging_product": "whatsapp",
                "contacts": [{"input": to}],
                "messages": [{"id": f"wamid.sent-by-the-stand-in-{self._sent}"}],
            },
        )


def _answer(status: int, body: Any) -> httpx2.Response:
    content = body if isinstance(body, bytes) else json.dumps(body).encode()
    return httpx2.Response(status, content=content, headers={"Content-Type": "application/json"})


def meta_error(status: int, code: Any, message: str = "Something of Meta's") -> tuple[int, Any]:
    """Meta's answer to a call it refuses, with `status` and its error's `code`."""
    return status, {
        "error": {"message": message, "type": "OAuthException", "code": code, "fbtrace_id": "Ab1"}
    }


def client_of(stand_in: StandIn) -> WhatsApp:
    """The number's client, reaching `stand_in`."""
    return WhatsApp(TOKEN, NUMBER, transport=lambda: stand_in)


@pytest.fixture(autouse=True)
def _no_secret_in_the_log(caplog: pytest.LogCaptureFixture, logged: Any) -> Any:
    """Whatever a test of this file does, no line of the log holds the token, the app's
    secret, the verify token, a person's id or their phone number, at any level."""
    caplog.set_level(logging.DEBUG)
    yield
    said = logged()
    for secret in (TOKEN, SECRET, VERIFY, USER, PHONE):
        assert secret not in said


def said_by_the_channel(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """The lines of `actio.channels.whatsapp`, in order."""
    return [record for record in caplog.records if record.name == whatsapp.__name__]


# --- A delivery's signature ---------------------------------------------------------


def test_a_signature_is_of_the_bytes_as_they_came_escaped_or_not() -> None:
    """Meta signs the payload as it sent it, which may escape a character outside ASCII
    as `\\uXXXX`: the same text, escaped and not, each signed as it was sent, passes. One
    parse writes either of the two out again, so a check of a parse written out would
    refuse the other's signature."""
    escaped = b'{"text":{"body":"\\u00e4\\u00f6\\u00e5 \\u00e7ok g\\u00fczel"}}'
    plain = '{"text":{"body":"äöå çok güzel"}}'.encode()
    parsed = json.loads(escaped)

    assert signed(SECRET, escaped, signature(escaped))
    assert signed(SECRET, plain, signature(plain))
    assert not signed(SECRET, escaped, signature(plain))
    assert not signed(SECRET, plain, signature(escaped))
    assert json.loads(plain) == parsed
    assert json.dumps(parsed, separators=(",", ":")).encode() == escaped
    assert json.dumps(parsed, separators=(",", ":"), ensure_ascii=False).encode() == plain


def test_a_signatures_digits_are_taken_in_either_case() -> None:
    body = b'{"object":"whatsapp_business_account"}'
    digits = signature(body).removeprefix("sha256=")

    assert signed(SECRET, body, f"sha256={digits.upper()}")
    assert signed(SECRET, body, f"sha256={digits.lower()}")


BODY = b'{"object":"whatsapp_business_account","entry":[]}'

UNSIGNED = {
    "a body a byte different": signature(BODY + b" "),
    "another secret": signature(BODY, "another-app-secret"),
    "sha1": "sha1=" + hmac.new(SECRET.encode(), BODY, hashlib.sha1).hexdigest(),
    "an upper-case prefix": "SHA256=" + signature(BODY).removeprefix("sha256="),
    "an empty header": "",
    "a header of 10,000 characters": "sha256=" + "a" * 9_993,
    "63 digits": signature(BODY)[:-1],
    "a space after": signature(BODY) + " ",
    "no header": None,
}
"""Each header that isn't `BODY`'s signature, by what is wrong with it."""


@pytest.mark.parametrize("header", list(UNSIGNED.values()), ids=list(UNSIGNED))
def test_a_signature_that_doesnt_fit_is_refused(header: str | None) -> None:
    assert signed(SECRET, BODY, signature(BODY))
    assert not signed(SECRET, BODY, header)


JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=8),
    lambda inner: (
        st.lists(inner, max_size=4)
        | st.dictionaries(
            st.sampled_from(
                ["from", "from_user_id", "id", "type", "text", "body", "group_id", "errors", "code"]
            )
            | st.text(max_size=6),
            inner,
            max_size=5,
        )
    ),
    max_leaves=16,
)
"""Any JSON value, its objects' members often named as a delivery's."""

MESSAGE = st.fixed_dictionaries(
    {},
    optional={
        "from": st.sampled_from([PHONE, "1555 0142273"]) | JSON,
        "from_user_id": st.sampled_from([USER, "TR 7300"]) | JSON,
        "id": st.just("wamid.1") | JSON,
        "type": st.sampled_from(["text", "image", "reaction"]) | JSON,
        "text": st.just({"body": "Hi"}) | JSON,
        "group_id": JSON,
    },
)
"""A message's form, with any JSON value at each place in it, or none: often one that is
read, often one that is passed over."""

SHAPED = st.fixed_dictionaries(
    {
        "object": st.just("whatsapp_business_account") | JSON,
        "entry": st.lists(
            st.fixed_dictionaries(
                {
                    "changes": st.lists(
                        st.fixed_dictionaries(
                            {
                                "field": st.just("messages") | JSON,
                                "value": st.fixed_dictionaries(
                                    {
                                        "metadata": st.sampled_from(
                                            [
                                                {"phone_number_id": NUMBER},
                                                {"phone_number_id": "730042118865524"},
                                            ]
                                        )
                                        | JSON,
                                        "messages": st.lists(MESSAGE | JSON, max_size=3) | JSON,
                                        "statuses": st.lists(
                                            st.fixed_dictionaries(
                                                {"status": st.just("failed") | JSON, "errors": JSON}
                                            )
                                            | JSON,
                                            max_size=2,
                                        ),
                                    }
                                )
                                | JSON,
                            }
                        ),
                        max_size=2,
                    )
                    | JSON
                }
            ),
            max_size=2,
        )
        | JSON,
    }
)
"""A delivery's form, with any JSON value at each place in it."""


@settings(max_examples=300, deadline=None)
@given(payload=SHAPED | JSON)
def test_reading_any_json_value_raises_nothing(payload: Any) -> None:
    """What is read is `Incoming`, each of the form a chat's and a message's ids are
    taken in."""
    found = read(payload, NUMBER)

    assert isinstance(found, Delivery)
    for incoming in found.messages:
        assert re.fullmatch(r"[A-Za-z0-9.+_-]{1,200}", incoming.chat)
        assert isinstance(incoming.message, str)
        assert incoming.text is None or isinstance(incoming.text, str)
    assert all(code is None or type(code) is int for code in found.undelivered)


def message_objects(payload: Any) -> tuple[int, int]:
    """How many message objects `payload` holds in changes of the `messages` field, the
    number `NUMBER`'s and those of any other or of none, counted plainly, apart from the
    reader."""
    mine = others = 0
    if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
        return mine, others
    entries = payload.get("entry")
    for entry in entries if isinstance(entries, list) else []:
        changes = entry.get("changes") if isinstance(entry, dict) else None
        for change in changes if isinstance(changes, list) else []:
            value = change.get("value") if isinstance(change, dict) else None
            if not isinstance(value, dict) or change.get("field") != "messages":
                continue
            listed = value.get("messages")
            count = (
                len([m for m in listed if isinstance(m, dict)]) if isinstance(listed, list) else 0
            )
            metadata = value.get("metadata")
            if isinstance(metadata, dict) and metadata.get("phone_number_id") == NUMBER:
                mine += count
            else:
                others += count
    return mine, others


@settings(max_examples=300, deadline=None)
@given(payload=SHAPED | JSON)
def test_every_message_of_a_messages_change_is_read_or_counted_once(payload: Any) -> None:
    """Whatever the payload: those of another number, or of none that can be read, are
    counted as such, and each of the number's is either read or counted as passed over,
    so that the log can say what a delivery held that nothing was done with."""
    mine, others = message_objects(payload)

    found = read(payload, NUMBER)

    assert found.for_another_number == others
    assert len(found.messages) + found.passed_over == mine


HEX = "0123456789abcdefABCDEF"


@given(body=st.binary(max_size=200), data=st.data())
def test_checking_any_header_and_any_body_raises_nothing(body: bytes, data: st.DataObject) -> None:
    """And answers by the rule, for any header and for the body's own signature, its
    digits in any mix of cases, after a prefix of any case: `sha256=` in lower case, then
    the right 64 digits in either case."""
    digits = signature(body).removeprefix("sha256=")
    header = data.draw(
        st.none()
        | st.text()
        | st.builds(lambda written: f"sha256={written}", st.text(HEX, max_size=80))
        | st.builds(
            lambda prefix, upper: (
                prefix
                + "".join(d.upper() if up else d for d, up in zip(digits, upper, strict=True))
            ),
            st.sampled_from(["sha256=", "SHA256=", "Sha256=", "sha256= ", "sha256", ""]),
            st.lists(st.booleans(), min_size=64, max_size=64),
        ),
        label="header",
    )

    assert signed(SECRET, body, header) == (
        header is not None
        and header.startswith("sha256=")
        and len(header) == len("sha256=") + 64
        and header.removeprefix("sha256=").lower() == digits
    )


# --- Meta's verification of the address ---------------------------------------------


def test_a_verification_with_the_verify_token_is_answered_its_challenge_as_it_came() -> None:
    asked = {"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "1158 201+444"}

    assert challenge(asked, VERIFY) == "1158 201+444"


@pytest.mark.parametrize(
    "asked",
    [
        {"hub.mode": "subscribe", "hub.verify_token": "a-guess", "hub.challenge": "1158201444"},
        {"hub.mode": "subscribe", "hub.verify_token": VERIFY[:-1], "hub.challenge": "1158201444"},
        {"hub.mode": "subscribe", "hub.challenge": "1158201444"},
        {"hub.mode": "unsubscribe", "hub.verify_token": VERIFY, "hub.challenge": "1158201444"},
        {"hub.verify_token": VERIFY, "hub.challenge": "1158201444"},
        {"hub.mode": "subscribe", "hub.verify_token": VERIFY},
        {"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": ""},
        {"hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "1158201444"},
        {},
    ],
    ids=[
        "another token",
        "a token a character short",
        "no token",
        "another mode",
        "no mode",
        "no challenge",
        "an empty challenge",
        "an empty token",
        "nothing",
    ],
)
def test_a_verification_without_the_verify_token_or_the_mode_or_a_challenge_is_refused(
    asked: dict[str, str],
) -> None:
    assert challenge(asked, VERIFY) is None


# --- What a delivery holds ------------------------------------------------------------


def test_a_text_is_read_as_its_senders_phone_number_else_user_id_and_its_own_id_and_text() -> None:
    """By the phone number where Meta gives one, though it gives the user id too, as every
    message seen on 2026-12-20 had both: a test number takes a text to the phone number,
    and refused one to the user id. By the phone number where there is no user id; and by
    the user id where `from` is missing or no text, as for a person with a username who
    keeps their number to themselves. Beside a phone number that is taken, the user id is
    never looked at: one of another form, or that is no text, keeps the message."""
    with_both = text_message("Does it come in red?", message_id="wamid.one")
    phone_alone = text_message("And in blue?", message_id="wamid.two", user_id=None)
    user_id_alone = text_message("And in green?", message_id="wamid.three", phone=None)
    from_no_text = text_message("And in grey?", message_id="wamid.four") | {"from": 15550142273}
    odd_user_id = text_message("And in black?", message_id="wamid.five", user_id="TR 7300")
    user_id_no_text = text_message("And in white?", message_id="wamid.six") | {"from_user_id": 7}

    assert read(
        delivery(with_both, phone_alone, user_id_alone, from_no_text, odd_user_id, user_id_no_text),
        NUMBER,
    ) == Delivery(
        (
            Incoming(chat=PHONE, message="wamid.one", text="Does it come in red?"),
            Incoming(chat=PHONE, message="wamid.two", text="And in blue?"),
            Incoming(chat=USER, message="wamid.three", text="And in green?"),
            Incoming(chat=USER, message="wamid.four", text="And in grey?"),
            Incoming(chat=PHONE, message="wamid.five", text="And in black?"),
            Incoming(chat=PHONE, message="wamid.six", text="And in white?"),
        ),
        (),
        for_another_number=0,
        passed_over=0,
    )


def test_a_deliverys_messages_are_read_in_the_order_they_stand_across_its_changes() -> None:
    first, second = (
        delivery(text_message(f"Question {n}", message_id=f"wamid.{n}", user_id=f"TR.{n}"))
        for n in (1, 2)
    )
    both = {"object": first["object"], "entry": [*first["entry"], *second["entry"]]}

    assert [incoming.message for incoming in read(both, NUMBER).messages] == ["wamid.1", "wamid.2"]


@pytest.mark.parametrize("kind", ["image", "audio", "sticker", "location", "unsupported"])
def test_a_message_of_another_type_is_one_that_cant_be_read(kind: str) -> None:
    """It is answered that only text can be read, as Telegram's photo is."""
    message = text_message(None, message_id="wamid.one", kind=kind)

    assert read(delivery(message), NUMBER).messages == (
        Incoming(chat=PHONE, message="wamid.one", text=None),
    )


PASSED_OVER: dict[str, tuple[dict[str, Any], int, int]] = {
    "another number's": (
        delivery(text_message("Hi", message_id="wamid.1"), number="730042118865524"),
        1,
        0,
    ),
    "another field's": (
        delivery(text_message("Hi", message_id="wamid.1"), field="statuses"),
        0,
        0,
    ),
    "a reaction": (delivery(text_message(None, message_id="wamid.1", kind="reaction")), 0, 1),
    "an edit": (delivery(text_message(None, message_id="wamid.1", kind="edit")), 0, 1),
    "a revoke": (delivery(text_message(None, message_id="wamid.1", kind="revoke")), 0, 1),
    "a system notice": (delivery(text_message(None, message_id="wamid.1", kind="system")), 0, 1),
    "a group's": (delivery(text_message("Hi all", message_id="wamid.1", group_id="G.1")), 0, 1),
    "one with no id": (
        delivery(
            {key: value for key, value in text_message("Hi", message_id="x").items() if key != "id"}
        ),
        0,
        1,
    ),
    "one whose id isn't a text": (
        delivery(text_message("Hi", message_id="x") | {"id": 7}),
        0,
        1,
    ),
    "one whose id is longer than 1,000": (
        delivery(text_message("Hi", message_id="w" * (MESSAGE_ID_AT_MOST + 1))),
        0,
        1,
    ),
    "one whose id holds a line's end": (
        delivery(text_message("Hi", message_id="wamid.1\nwamid.2")),
        0,
        1,
    ),
    "one with no sender": (
        delivery(text_message("Hi", message_id="wamid.1", user_id=None, phone=None)),
        0,
        1,
    ),
    "one whose sender's ids aren't texts": (
        delivery(
            text_message("Hi", message_id="wamid.1") | {"from_user_id": 7, "from": 15550142273}
        ),
        0,
        1,
    ),
    "one whose phone number holds a space, beside a user id": (
        delivery(text_message("Hi", message_id="wamid.1", phone="1555 0142273")),
        0,
        1,
    ),
    "one whose phone number is longer than 200, beside a user id": (
        delivery(text_message("Hi", message_id="wamid.1", phone="1" * 201)),
        0,
        1,
    ),
    "one whose user id alone holds a space": (
        delivery(text_message("Hi", message_id="wamid.1", user_id="TR.7300 4211", phone=None)),
        0,
        1,
    ),
    "one whose user id alone holds a slash": (
        delivery(text_message("Hi", message_id="wamid.1", user_id="TR/73004211", phone=None)),
        0,
        1,
    ),
    "one whose user id alone is longer than 200": (
        delivery(text_message("Hi", message_id="wamid.1", user_id="TR." + "7" * 198, phone=None)),
        0,
        1,
    ),
    "another object's": (
        delivery(text_message("Hi", message_id="wamid.1")) | {"object": "page"},
        0,
        0,
    ),
    "a status that was read": (
        delivery(statuses=[{"id": "wamid.sent", "status": "read", "recipient_id": PHONE}]),
        0,
        0,
    ),
}
"""Each delivery that holds nothing to take in, by what it holds, with how many of its
messages `read` counts as for another number, and as the number's passed over."""


@pytest.mark.parametrize(
    ("payload", "elsewhere", "passed_over"), list(PASSED_OVER.values()), ids=list(PASSED_OVER)
)
def test_what_no_person_waits_to_have_answered_is_passed_over_and_counted(
    payload: dict[str, Any], elsewhere: int, passed_over: int
) -> None:
    """Counted where it is a message of a change of the `messages` field: as for another
    number, or as the number's passed over. Another field's, another object's and a
    status are no such message."""
    assert read(payload, NUMBER) == Delivery(
        (), (), for_another_number=elsewhere, passed_over=passed_over
    )


def test_a_sender_whose_phone_number_isnt_of_its_form_isnt_taken_by_their_user_id() -> None:
    """`from` where it is a text decides: a message whose number can't be taken is passed
    over, and counted, never kept in a chat of the user id apart from the person's
    others."""
    message = text_message("Hi", message_id="wamid.1", phone="1555 0142273")

    assert read(delivery(message), NUMBER) == Delivery((), (), for_another_number=0, passed_over=1)


def test_messages_for_another_number_or_for_none_are_counted_apart_from_the_numbers() -> None:
    """Two messages of a change for another number, and one of a change whose metadata
    can't be read, are three for another number; of the number's change, a text is read
    and a reaction is counted as passed over. Another number's failed status is no code of
    the number's."""
    elsewhere = delivery(
        text_message("Hi", message_id="wamid.1"),
        text_message("Hi again", message_id="wamid.2"),
        statuses=[{"id": "wamid.sent", "status": "failed", "errors": [{"code": 131026}]}],
        number="730042118865524",
    )
    unreadable = delivery(text_message("Hi", message_id="wamid.3"))
    unreadable["entry"][0]["changes"][0]["value"]["metadata"] = NUMBER
    mine = delivery(
        text_message("Does it come in red?", message_id="wamid.4"),
        text_message(None, message_id="wamid.5", kind="reaction"),
    )
    held = {
        "object": "whatsapp_business_account",
        "entry": [*elsewhere["entry"], *unreadable["entry"], *mine["entry"]],
    }

    assert read(held, NUMBER) == Delivery(
        (Incoming(chat=PHONE, message="wamid.4", text="Does it come in red?"),),
        (),
        for_another_number=3,
        passed_over=1,
    )


def test_a_sender_of_200_characters_is_taken() -> None:
    """A phone number, and a user id where there is none."""
    longest_user_id, longest_phone = "TR." + "7" * 197, "1" * 200
    by_user_id = text_message("Hi", message_id="wamid.1", user_id=longest_user_id, phone=None)
    by_phone = text_message("Hi", message_id="wamid.2", phone=longest_phone)

    assert [
        incoming.chat for incoming in read(delivery(by_user_id, by_phone), NUMBER).messages
    ] == [longest_user_id, longest_phone]


def test_a_message_whose_id_is_1000_characters_is_taken() -> None:
    longest = "w" * MESSAGE_ID_AT_MOST
    message = text_message("Hi", message_id=longest)

    assert MESSAGE_ID_AT_MOST == 1_000
    assert [incoming.message for incoming in read(delivery(message), NUMBER).messages] == [longest]


def test_only_a_text_has_a_text_whatever_else_a_message_holds() -> None:
    """A picture that came with a `text` member of a text's form can't be read either: the
    type decides, and nothing of another type is put to a model."""
    picture = text_message(None, message_id="wamid.1", kind="image") | {
        "text": {"body": "Read this."}
    }

    assert read(delivery(picture), NUMBER).messages == (
        Incoming(chat=PHONE, message="wamid.1", text=None),
    )


def test_the_tables_check_names_the_channels_there_are_and_no_other() -> None:
    """The model's check of a chat's channel is the list `Channel` is: migration 0029
    made the database's the same, which `test_schema.py` holds, and nothing else compares
    a check's text."""
    [check] = [
        constraint
        for constraint in ChannelChat.metadata.tables[ChannelChat.__tablename__].constraints
        if isinstance(constraint, CheckConstraint)
        and constraint.name == "ck_channel_chats_channel_is_known"
    ]
    channels = ", ".join(f"'{channel}'" for channel in get_args(Channel))

    assert get_args(Channel) == ("telegram", "whatsapp")
    assert str(check.sqltext) == f"channel IN ({channels})"


def test_a_failed_status_is_read_as_metas_code_alone() -> None:
    """Of a message sent: Meta's error code, a whole number, or nothing where it is none."""
    statuses: list[dict[str, Any]] = [
        {
            "id": "wamid.sent-1",
            "status": "failed",
            "timestamp": "1751142888",
            "recipient_id": PHONE,
            "errors": [{"code": 131047, "title": "Re-engagement message", "message": PHONE}],
        },
        {"id": "wamid.sent-2", "status": "failed", "errors": [{"code": True}]},
        {"id": "wamid.sent-3", "status": "failed"},
        {"id": "wamid.sent-4", "status": "delivered", "recipient_id": PHONE},
    ]

    assert read(delivery(statuses=statuses), NUMBER) == Delivery(
        (), (131047, None, None), for_another_number=0, passed_over=0
    )


# --- The four settings ---------------------------------------------------------------

FOUR = {
    "whatsapp_access_token": SecretStr(TOKEN),
    "whatsapp_phone_number_id": NUMBER,
    "whatsapp_app_secret": SecretStr(SECRET),
    "whatsapp_verify_token": SecretStr(VERIFY),
}
"""The four settings of the channel, made up."""


def with_settings(**given: Any) -> Settings:
    """Settings with `given`, and no address in Meta's place unless `given` names one,
    whatever the shell says."""
    return Settings(
        database_url=SecretStr("postgresql://actio:unused@127.0.0.1:1/actio"),
        valkey_url=SecretStr("valkey://127.0.0.1:1/0"),
        **{"whatsapp_api_url": None, **given},
    )


def test_the_channel_is_set_up_with_all_four_of_its_settings(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Its client asking Meta, which says nothing."""
    setup = setup_of(with_settings(**FOUR))

    assert setup is not None
    assert (setup.access_token, setup.phone_number_id, setup.app_secret, setup.verify_token) == (
        SecretStr(TOKEN),
        NUMBER,
        SecretStr(SECRET),
        SecretStr(VERIFY),
    )
    assert setup.api == whatsapp.API == "https://graph.facebook.com"
    assert TOKEN not in repr(setup)
    assert said_by_the_channel(caplog) == []


STAND_IN = "http://host.docker.internal:8098"
"""An address a stand-in for Meta listens at, as the guide's `make up` gives it."""


def test_with_an_address_in_metas_place_the_channel_asks_there_and_says_so_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """At `warning`, by the variable alone, never the address: a real number leaves it
    unset (ADR 0083, revision "the Graph API's address is a setting")."""
    setup = setup_of(with_settings(**FOUR, whatsapp_api_url=STAND_IN))

    assert setup is not None
    assert setup.api == STAND_IN
    [record] = said_by_the_channel(caplog)
    assert (record.levelno, record.getMessage()) == (
        logging.WARNING,
        "whatsapp: ACTIO_WHATSAPP_API_URL is set: the number's texts and read receipts go to"
        " the address there, and not to Meta",
    )
    assert whatsapp.API_VARIABLE == "ACTIO_WHATSAPP_API_URL"
    assert "host.docker.internal" not in caplog.text


def test_an_address_in_metas_place_alone_turns_nothing_on_and_says_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """It is no setting of the four: never named among those missing."""
    assert setup_of(with_settings(whatsapp_api_url=STAND_IN)) is None
    assert said_by_the_channel(caplog) == []


def test_without_any_of_its_settings_the_channel_is_off_and_says_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert setup_of(with_settings()) is None
    assert said_by_the_channel(caplog) == []


@pytest.mark.parametrize("missing", list(FOUR))
def test_with_three_of_its_settings_the_channel_is_off_with_a_line_that_names_the_fourth(
    caplog: pytest.LogCaptureFixture, missing: str
) -> None:
    """At `error`, by its variable, and never a value."""
    three = {name: value for name, value in FOUR.items() if name != missing}

    assert setup_of(with_settings(**three)) is None

    [record] = said_by_the_channel(caplog)
    assert (record.levelno, record.getMessage()) == (
        logging.ERROR,
        "whatsapp: the channel is off: it needs all four of its settings, and these are unset:"
        f" {whatsapp.VARIABLES[missing]}",
    )
    assert NUMBER not in caplog.text


def test_with_two_of_its_settings_the_line_names_both_that_are_missing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """And never the address in Meta's place, which is none of the four."""
    given = {"whatsapp_phone_number_id": NUMBER, "whatsapp_verify_token": SecretStr(VERIFY)}

    assert setup_of(with_settings(**given, whatsapp_api_url=STAND_IN)) is None

    [line] = [record.getMessage() for record in said_by_the_channel(caplog)]
    assert line.endswith(": ACTIO_WHATSAPP_ACCESS_TOKEN, ACTIO_WHATSAPP_APP_SECRET")


# --- A text, and a read receipt, sent ---------------------------------------------------


async def test_a_text_to_a_user_id_goes_to_the_recipient_and_to_a_phone_number_to_it() -> None:
    """Never both: Meta takes `to` where both are given. With no preview of a link in it,
    to the number's address, with the token as a bearer's."""
    stand_in = StandIn()
    client = client_of(stand_in)

    await client.send(USER, "See https://collect.example/?n=42")
    await client.send(PHONE, "A saddle.")

    assert stand_in.asked == [
        {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "recipient": USER,
            "type": "text",
            "text": {"preview_url": False, "body": "See https://collect.example/?n=42"},
        },
        {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": PHONE,
            "type": "text",
            "text": {"preview_url": False, "body": "A saddle."},
        },
    ]


async def test_a_read_receipt_names_the_message_and_asks_for_the_typing_indicator() -> None:
    stand_in = StandIn()

    await client_of(stand_in).typing(USER, "wamid.HBgLMTY1MDM4Nzk0MzkVAgASGBQzQTRB")

    assert stand_in.asked == [
        {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": "wamid.HBgLMTY1MDM4Nzk0MzkVAgASGBQzQTRB",
            "typing_indicator": {"type": "text"},
        }
    ]


async def test_a_call_is_asked_at_the_numbers_address_with_the_token_as_a_bearers() -> None:
    """Another token, as the stand-in's own, is Meta's 401 with the code of a token
    refused: the message waits for an account that works."""
    with pytest.raises(WhatsAppError) as refused:
        await WhatsApp("EAAG-another-token", NUMBER, transport=StandIn).send(USER, "Hi")
    with pytest.raises(WhatsAppError) as elsewhere:
        await WhatsApp(TOKEN, "730042118865524", transport=StandIn).send(USER, "Hi")

    assert (refused.value.why, refused.value.status, refused.value.code) == (
        Why.NOT_ALLOWED,
        401,
        190,
    )
    assert elsewhere.value.why is Why.NOT_ALLOWED


async def test_a_call_is_asked_at_metas_address_or_at_the_one_the_client_is_given() -> None:
    """Meta's Graph API without one, to the character; and a stand-in's in its place, the
    path the same (ADR 0083, revision "the Graph API's address is a setting")."""
    at_meta, elsewhere = StandIn(), StandIn()

    await client_of(at_meta).send(PHONE, "A saddle.")
    await client_of(at_meta).typing(PHONE, "wamid.one")
    given = WhatsApp(TOKEN, NUMBER, api=STAND_IN, transport=lambda: elsewhere)
    await given.send(PHONE, "A saddle.")
    await given.typing(PHONE, "wamid.one")

    assert at_meta.addresses == [f"https://graph.facebook.com/v27.0/{NUMBER}/messages"] * 2
    assert elsewhere.addresses == [f"http://host.docker.internal:8098/v27.0/{NUMBER}/messages"] * 2


# --- What a failure is taken for ----------------------------------------------------

FAILURES: dict[str, tuple[Failure, Why, int | None]] = {
    "the account blocked, as seen": (BLOCKED, Why.NOT_ALLOWED, 200),
    "a token refused": (meta_error(401, 190), Why.NOT_ALLOWED, 190),
    "a permission's code": (meta_error(403, 10), Why.NOT_ALLOWED, 10),
    "the account restricted": (meta_error(400, 131031), Why.NOT_ALLOWED, 131031),
    "a number not registered": (meta_error(400, 133010), Why.NOT_ALLOWED, 133010),
    "401 with no code": ((401, b"<html>no</html>"), Why.NOT_ALLOWED, None),
    "403 with no code": ((403, {"error": "denied"}), Why.NOT_ALLOWED, None),
    "429": ((429, b""), Why.TOO_FAST, None),
    "the throughput's code": (meta_error(400, 130429), Why.TOO_FAST, 130429),
    "one chat's pace": (meta_error(400, 131056), Why.TOO_FAST, 131056),
    "the 24 hours over": (meta_error(400, 131047), Why.REFUSED, 131047),
    "can't be delivered": (meta_error(400, 131026), Why.REFUSED, 131026),
    "a parameter": (meta_error(400, 100), Why.REFUSED, 100),
    "the number out of reach, as seen": (OUT_OF_REACH, Why.NOT_ALLOWED, 100),
    "the number out of reach, of another code": (
        (400, {"error": {"type": "GraphMethodException", "code": 131047}}),
        Why.NOT_ALLOWED,
        131047,
    ),
    "the number out of reach, with no code": (
        (404, {"error": {"type": "GraphMethodException"}}),
        Why.NOT_ALLOWED,
        None,
    ),
    "the number out of reach, too fast": (
        (400, {"error": {"type": "GraphMethodException", "code": 130429}}),
        Why.TOO_FAST,
        130429,
    ),
    "a type that isn't a text": ((400, {"error": {"type": 7, "code": 100}}), Why.REFUSED, 100),
    "a code of Meta's own failure": (meta_error(400, 131000), Why.AWAY, 131000),
    "a 5xx": ((502, b"<html>a proxy's page</html>"), Why.AWAY, None),
    "a 5xx with a refusal's code": (meta_error(500, 131047), Why.AWAY, 131047),
    "no json": ((200, b"<html>a proxy's page</html>"), Why.AWAY, None),
    "a 400 with no json": ((400, b"<html>a proxy's page</html>"), Why.AWAY, None),
    "a code that is true": (meta_error(400, True), Why.AWAY, None),
    "a code that is a text": (meta_error(400, "131047"), Why.AWAY, None),
    "an answer too long": ((200, b" " * (whatsapp.BYTES_AT_MOST + 1)), Why.AWAY, None),
    "an error in a 200": (meta_error(200, 131047), Why.AWAY, 131047),
    "no connection": (httpx2.ConnectError(f"can't reach with Bearer {TOKEN}"), Why.AWAY, None),
    "no answer": (httpx2.ReadTimeout(f"no answer to Bearer {TOKEN}"), Why.AWAY, None),
}
"""Each answer of Meta's, or of something in between, and what it is taken for, with the
code it is said with."""

SENDS: dict[str, tuple[str, Callable[[WhatsApp], Awaitable[None]]]] = {
    "a text": ("text", lambda client: client.send(USER, "An answer.")),
    "a read receipt": ("read", lambda client: client.typing(USER, "wamid.one")),
}


@pytest.mark.parametrize(("failure", "why", "code"), list(FAILURES.values()), ids=list(FAILURES))
@pytest.mark.parametrize("sent", list(SENDS))
async def test_each_failure_is_a_kind_whose_text_says_nothing_of_metas(
    failure: Failure, why: Why, code: int | None, sent: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Told by Meta's code first, by the status where no code can be read. Its text is its
    kind alone, and nothing is chained to it: Meta's error's text may quote a number, and
    the libraries' errors the request; the log says neither."""
    stand_in = StandIn()
    what, send = SENDS[sent]
    stand_in.fail(what, failure)

    with pytest.raises(WhatsAppError) as raised:
        await send(client_of(stand_in))

    assert (raised.value.why, raised.value.code) == (why, code)
    assert str(raised.value) == why
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None
    assert "Something of Meta's" not in caplog.text


def not_allowed(what: str, code: int) -> str:
    """The client's line of a refusal of the token, the account or the number."""
    return (
        f"whatsapp: Meta refused {what} for the access token, {SETTING}, its account or the"
        f" number, ACTIO_WHATSAPP_PHONE_NUMBER_ID (code {code}): the messages wait, and this"
        " is said again once Meta has taken the number's calls"
    )


@pytest.mark.parametrize(("answer", "code"), [(BLOCKED, 200), (OUT_OF_REACH, 100)])
async def test_a_refused_account_is_one_error_line_that_names_the_variables_and_the_code(
    caplog: pytest.LogCaptureFixture, answer: tuple[int, Any], code: int
) -> None:
    """Meta's own answers of 2026-12-18, the blocked account's and the number's out of
    reach: the message waits, since one settled while the account is blocked would be
    lost. The line says Meta's code, never its words, which quote the number's id."""
    stand_in = StandIn()
    stand_in.fail("text", answer)

    with pytest.raises(WhatsAppError):
        await client_of(stand_in).send(USER, "An answer.")

    [record] = said_by_the_channel(caplog)
    assert (record.levelno, record.getMessage()) == (logging.ERROR, not_allowed("a text", code))
    for words in ("blocked", "Unsupported", f"'{NUMBER}'"):
        assert words not in caplog.text


async def test_a_refused_account_is_said_once_until_meta_takes_a_call_again(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """In the manner of Telegram's lines said once: seven refused calls, texts and read
    receipts alike, are one line at `error`; a call taken is one at `info`, said once;
    and the next refusal is the `error` line again."""
    stand_in = StandIn()
    client = client_of(stand_in)
    stand_in.fail("text", *[BLOCKED] * 5)
    stand_in.fail("read", BLOCKED, BLOCKED, BLOCKED)

    for _ in range(5):
        with pytest.raises(WhatsAppError):
            await client.send(USER, "An answer.")
    for _ in range(2):
        with pytest.raises(WhatsAppError):
            await client.typing(USER, "wamid.one")
    refused_seven = [
        (record.levelno, record.getMessage()) for record in said_by_the_channel(caplog)
    ]
    await client.send(USER, "An answer.")
    await client.send(USER, "Another.")
    with pytest.raises(WhatsAppError):
        await client.typing(USER, "wamid.two")

    assert refused_seven == [(logging.ERROR, not_allowed("a text", 200))]
    assert [(record.levelno, record.getMessage()) for record in said_by_the_channel(caplog)] == [
        (logging.ERROR, not_allowed("a text", 200)),
        (logging.INFO, "whatsapp: Meta takes the number's calls again"),
        (logging.ERROR, not_allowed("a read receipt", 200)),
    ]


async def test_a_refusal_is_one_line_with_metas_code_alone_at_each_call(
    caplog: pytest.LogCaptureFixture,
) -> None:
    stand_in = StandIn()
    stand_in.fail("text", *[meta_error(400, 131047, f"The 24 hours of {PHONE} are over")] * 2)

    for _ in range(2):
        with pytest.raises(WhatsAppError):
            await client_of(stand_in).send(USER, "An answer.")

    assert [(record.levelno, record.getMessage()) for record in said_by_the_channel(caplog)] == [
        (logging.WARNING, "whatsapp: Meta refused a text (code 131047)")
    ] * 2


@pytest.mark.parametrize(
    "failure",
    [(429, b""), meta_error(500, 1), (200, b"not json"), httpx2.ConnectError("away")],
    ids=["too fast", "away by its code", "no json", "no connection"],
)
async def test_a_failure_that_isnt_a_refusal_says_nothing(
    failure: Failure, caplog: pytest.LogCaptureFixture
) -> None:
    stand_in = StandIn()
    stand_in.fail("text", failure)

    with pytest.raises(WhatsAppError):
        await client_of(stand_in).send(USER, "An answer.")

    assert said_by_the_channel(caplog) == []


async def test_an_error_nobody_expected_is_away_and_one_line_that_quotes_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Its kind and the line that raised it, never its text."""
    stand_in = StandIn()
    stand_in.fail("text", ValueError(f"something of Bearer {TOKEN}"))

    with pytest.raises(WhatsAppError) as raised:
        await client_of(stand_in).send(USER, "An answer.")

    assert raised.value.why is Why.AWAY
    [line] = [record.getMessage() for record in said_by_the_channel(caplog)]
    assert re.fullmatch(
        r"whatsapp: a text failed on an error nobody expected: ValueError at test_whatsapp\.py:\d+",
        line,
    )


async def test_a_call_that_takes_too_long_is_away(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(whatsapp, "CALLED_WITHIN_S", 0.05)
    stand_in = StandIn()
    stand_in.hold()

    with pytest.raises(WhatsAppError) as raised:
        await client_of(stand_in).send(USER, "An answer.")

    assert raised.value.why is Why.AWAY


# --- What `replies` is told ----------------------------------------------------------


@pytest.mark.parametrize(
    ("failure", "why", "after"),
    [
        (meta_error(400, 130429), "wait", timedelta(seconds=PAUSED_FOR_S)),
        ((429, b""), "wait", timedelta(seconds=PAUSED_FOR_S)),
        (meta_error(400, 131047), "refused", None),
        (BLOCKED, "for_now", None),
        ((503, b""), "for_now", None),
    ],
    ids=["a rate limit's code", "429", "refused", "not allowed", "away"],
)
async def test_the_numbers_sender_takes_each_kind_as_replies_does(
    failure: tuple[int, Any], why: str, after: timedelta | None
) -> None:
    """Too fast waits `PAUSED_FOR_S`, 6 s, since Meta names no wait; refused settles the
    message; not allowed and away leave it waiting. With the status, for the log. A text in
    WhatsApp's marks fails as a plain one does."""
    stand_in = StandIn()
    sender = whatsapp._Sender(client_of(stand_in))
    stand_in.fail("text", failure, failure)
    stand_in.fail("read", failure)

    with pytest.raises(NotSentError) as text:
        await sender.send(USER, "An answer.")
    with pytest.raises(NotSentError) as drawn:
        await sender.send_drawn(USER, "An **answer**.")
    with pytest.raises(NotSentError) as receipt:
        await sender.typing(USER, "wamid.one")

    assert PAUSED_FOR_S == 6.0
    for not_sent in (text.value, drawn.value, receipt.value):
        assert (not_sent.why, not_sent.after, not_sent.status) == (why, after, failure[0])


async def test_the_numbers_sender_writes_a_models_words_in_whatsapps_marks_and_shows_no_draft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The text is the writer's (`drawing.whatsapp_text`), written in a thread of its own,
    which `replies` never sees; a text of Actio's own is sent as it is. No draft is asked of
    it, its `Replies` being told so: were one, it would be refused, which ends an answer's
    drafts."""
    threads: list[threading.Thread] = []
    write = drawing.whatsapp_text

    def written(markdown: str) -> str:
        threads.append(threading.current_thread())
        return write(markdown)

    monkeypatch.setattr(drawing, "whatsapp_text", written)
    stand_in = StandIn()
    sender = whatsapp._Sender(client_of(stand_in))

    await sender.send_drawn(PHONE, "# Parts\n\nA **saddle**")
    await sender.send(PHONE, "A **saddle**")
    with pytest.raises(NotSentError) as draft:
        await sender.send_draft(PHONE, 8751, "A **sad")

    assert stand_in.texts(PHONE) == ["*Parts*\n\nA *saddle*", "A **saddle**"]
    assert len(threads) == 1
    assert threads[0] is not threading.current_thread()
    assert draft.value.why == "refused"
    assert BODY_AT_MOST == 2_000_000


@pytest.mark.parametrize(
    "markdown",
    [
        pytest.param("#", id="an empty heading, written blank"),
        pytest.param("```\n\n```", id="an empty code block, written blank"),
        pytest.param("a" * (PART_AT_MOST + 1), id="longer than a text takes"),
        pytest.param("😀" * (PART_AT_MOST // 2 + 1), id="longer in code units alone"),
        pytest.param("# a\n" * 820, id="longer than a text, of a shorter Markdown"),
        pytest.param(
            "\n".join("  " * level + f"- item{level}" for level in range(10)),
            id="a list ten deep, which isn't written",
        ),
    ],
)
async def test_what_the_writer_makes_no_text_of_is_undrawable_and_nothing_is_asked_of_meta(
    caplog: pytest.LogCaptureFixture, markdown: str
) -> None:
    """Meta would refuse a blank body, and one over its bound, and the refusal would settle
    the message with the rest of its answer unsent: the words go as their Markdown instead.
    No mistake, so no line of the sender's."""
    stand_in = StandIn()

    with pytest.raises(NotSentError) as not_written:
        await whatsapp._Sender(client_of(stand_in)).send_drawn(PHONE, markdown)

    assert (not_written.value.why, not_written.value.status) == ("undrawable", None)
    # Nothing is chained to it: raised past the handlers, or with the writer's own error
    # kept out of what is printed of it.
    assert not_written.value.__cause__ is None
    assert not_written.value.__context__ is None or not_written.value.__suppress_context__
    assert stand_in.asked == []
    assert said_by_the_channel(caplog) == []


@pytest.mark.parametrize("character", ["a", "😀"], ids=["a letter", "an emoji"])
async def test_a_text_as_long_as_whatsapp_takes_is_sent(character: str) -> None:
    """4,096 UTF-16 code units, an emoji two of them: the plain texts' bound."""
    stand_in = StandIn()
    text = character * (PART_AT_MOST // units(character))

    await whatsapp._Sender(client_of(stand_in)).send_drawn(PHONE, text)

    assert units(text) == PART_AT_MOST == 4_096
    assert stand_in.texts(PHONE) == [text]


async def test_a_mistake_of_the_writers_is_undrawable_and_one_line_that_quotes_nothing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """An error nobody expected while the text is written: the words go as their Markdown,
    so that their chat isn't held up for good, and the log says the error's kind and its
    line, never its text."""

    def broken(markdown: str) -> str:
        raise RuntimeError(f"can't write {markdown}")

    monkeypatch.setattr(drawing, "whatsapp_text", broken)
    stand_in = StandIn()

    with pytest.raises(NotSentError) as not_written:
        await whatsapp._Sender(client_of(stand_in)).send_drawn(PHONE, "**A saddle**")

    assert (not_written.value.why, not_written.value.status) == ("undrawable", None)
    # The mistake's own error, whose text quotes the words, isn't printed with it.
    assert (not_written.value.__cause__, not_written.value.__suppress_context__) == (None, True)
    assert stand_in.asked == []
    [record] = said_by_the_channel(caplog)
    assert record.levelno == logging.WARNING
    assert re.fullmatch(
        r"whatsapp: an answer couldn't be written in WhatsApp's marks, on an error nobody"
        r" expected: RuntimeError at test_whatsapp\.py:\d+",
        record.getMessage(),
    )
    assert "saddle" not in caplog.text


def test_a_part_is_under_a_texts_bound_with_room_for_what_the_writing_adds() -> None:
    assert whatsapp.DRAWN_AT_MOST == 3_500 < PART_AT_MOST
