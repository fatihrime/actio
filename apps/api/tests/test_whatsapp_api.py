"""The installation's WhatsApp number, end to end: Meta's verification of the webhook's
address, and a delivery signed with the Meta app's secret, through the app, each message
kept before it is answered 200, and answered with the models file's default model as a
question in the page is, under the same limits, by a text sent to a stand-in for Meta at
the transport's level (`test_whatsapp.StandIn`), with a read receipt and the typing
indicator while it is written. No test asks Meta, and none sleeps through a wait: the
channels' pauses, and their waits for a chat to fall quiet, are noted, and waited out at
once (`test_channels_api.waits`), but where a test holds the latter (`held_quiet`).

Whatever a test here does, no line of the app's log holds the token, the app's secret,
the verify token, a challenge, a person's id or phone number, or a message's id on
WhatsApp, at any level."""

import asyncio
import json
import logging
import os
import re
import signal
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
import pytest
from apps.api.tests.test_channels import admitted, an_account, lines_kept
from apps.api.tests.test_channels_api import (
    AS_ONE,
    BURST,
    DESK,
    DONE,
    OF_A_PERSON,
    PATIENCE_S,
    ByQuestion,
    HeldQuiet,
    as_one,
    held_quiet,  # noqa: F401 - a fixture, which pytest finds by its name here
    history,
    message_ids,
    quiets,  # noqa: F401 - as `held_quiet`: `waits` asks for it
    rows,
    said_as_one,
    said_by,
    settled,
    statuses,
    texts_kept,
    until,
    waiting,
    waits,  # noqa: F401 - as `held_quiet`
)
from apps.api.tests.test_documents_api import Sent
from apps.api.tests.test_inbox_api import sign_up
from apps.api.tests.test_telegram import TOKEN as TELEGRAM_TOKEN
from apps.api.tests.test_telegram import StandIn as TelegramStandIn
from apps.api.tests.test_telegram import client_of as telegram_client_of
from apps.api.tests.test_whatsapp import (
    BLOCKED,
    FOUR,
    NUMBER,
    OUT_OF_REACH,
    PASSED_OVER,
    PHONE,
    SECRET,
    STAND_IN,
    TOKEN,
    USER,
    VERIFY,
    StandIn,
    client_of,
    delivery,
    meta_error,
    not_allowed,
    signature,
    text_message,
)
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

import actio.app
from actio.api.whatsapp import NOT_NOW, NOT_SIGNED, OFF, PATH, TOO_LARGE
from actio.channels import drawing, inbox, replies, whatsapp
from actio.channels.arrivals import Arrivals
from actio.channels.inbox import Incoming
from actio.channels.models import ChannelChat, ChannelMessage
from actio.channels.replies import (
    HANDED_BACK,
    NEW_CONVERSATION,
    NO_PERSON,
    PERSON_MAY,
    TAKEN_OVER,
    UNREADABLE,
    Replies,
)
from actio.channels.whatsapp import (
    BODY_AT_MOST,
    PAUSED_FOR_S,
    SIGNATURE,
    VARIABLES,
    WhatsApp,
    WhatsAppNumber,
)
from actio.chat import context
from actio.chat.answering import EXPLANATIONS
from actio.chat.models import Conversation, Message, Turn
from actio.core.ids import new_id
from actio.core.rate_limit import Rate
from actio.core.settings import Settings
from actio.identity.models import User
from actio_llm import ProviderUnavailableError, System, TextDelta
from actio_llm import User as Asked

# Each test's app works on a migrated database of its own.
pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("migrated")]

BOB = "TR.88112233445566778899"
"""Another person's made-up business-scoped user id."""

FROM_BOB: dict[str, Any] = {"user_id": BOB, "phone": None}
"""Bob's ids, as his messages hold them: he keeps his number to himself, so his chat is
his user id, and a text to him goes as `recipient`."""

CHALLENGE = "challenge-7351-of-the-stand-in"
"""What Meta's verification sends, made up: in no line of the log."""

VERIFIED = {"hub.mode": "subscribe", "hub.challenge": CHALLENGE, "hub.verify_token": VERIFY}
"""Meta's verification of the webhook's address, with the installation's verify token."""


def records_of_the_app(caplog: pytest.LogCaptureFixture) -> str:
    """Every line the app wrote while the test ran, at every level, with its trace where
    it has one: all but the test's own client's, which writes the addresses it asks, a
    verification's query among them."""
    return "\n".join(
        caplog.handler.format(record) for record in caplog.records if record.name != "httpx"
    )


@pytest.fixture(autouse=True)
def _nothing_of_whatsapp_in_the_log(caplog: pytest.LogCaptureFixture, logged: Any) -> Any:
    """In no line of the test's set-up, its call or its teardown, but the lines of the
    test's own client, as `records_of_the_app` leaves them out."""
    caplog.set_level(logging.DEBUG)
    yield
    said = logged(but=["httpx"])
    for secret in (TOKEN, SECRET, VERIFY, CHALLENGE, USER, BOB, PHONE, "wamid."):
        assert secret not in said


@pytest.fixture
def meta() -> StandIn:
    return StandIn()


@pytest.fixture
def quiet(lineup: Any) -> Any:
    """The default model, for a test whose app has to offer one: it says what nobody
    reads."""
    return lineup.add("standard", TextDelta("Never."), DONE)


@pytest.fixture
def with_number(settings: Settings) -> Settings:
    """The test's settings, with a WhatsApp number's four, made up, answering for nobody
    named, no address in Meta's place and no Telegram bot, whatever the shell says."""
    return settings.model_copy(
        update={
            **FOUR,
            "channels_answer_for": None,
            "telegram_bot_token": None,
            "whatsapp_api_url": None,
        }
    )


@pytest.fixture
def number(start_app: Any, with_number: Settings, meta: StandIn, lineup: Any) -> Callable[..., Any]:
    """Start the app with the number, its models the `lineup`'s, on the test's settings
    with the four, or on those given; `plans` as a test needs them; and a Telegram bot's
    client where `telegram` is given."""

    async def started(
        *,
        settings: Settings | None = None,
        plans: Any = None,
        telegram: TelegramStandIn | None = None,
    ) -> httpx.AsyncClient:
        browser: httpx.AsyncClient = await start_app(
            settings or with_number,
            catalog=lineup.catalog(),
            plans=plans,
            whatsapp=client_of(meta),
            telegram=None if telegram is None else telegram_client_of(telegram),
        )
        return browser

    return started


def body_of(payload: dict[str, Any] | bytes) -> bytes:
    return payload if isinstance(payload, bytes) else json.dumps(payload).encode()


async def deliver(
    browser: httpx.AsyncClient,
    payload: dict[str, Any] | bytes,
    *,
    signed_with: str = SECRET,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    """Deliver `payload` as Meta does, signed with `signed_with`, the app's secret unless
    another is given."""
    body = body_of(payload)
    return await browser.post(
        PATH,
        content=body,
        headers={
            "Content-Type": "application/json",
            SIGNATURE: signature(body, signed_with),
            **(headers or {}),
        },
    )


def lines_of(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    """The channel's lines at `level`, in order."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == whatsapp.__name__ and record.levelno == level
    ]


def for_another_number(count: int) -> str:
    """The channel's line of a delivery's `count` messages for another number."""
    return (
        f"whatsapp: {count} of a delivery's messages weren't for the number whose id is in"
        " ACTIO_WHATSAPP_PHONE_NUMBER_ID: they were passed over, as every message is while"
        " that setting is wrong"
    )


def passed_over(count: int) -> str:
    """The channel's line of a delivery's `count` messages of the number's passed over."""
    return (
        f"whatsapp: {count} of a delivery's messages were passed over: a group's, one no"
        " person waits to have answered, or one without an id that can be taken"
    )


async def held_anywhere(db: AsyncSession, said: str) -> list[str]:
    """The tables any of whose rows holds `said`, written as text."""
    tables = list(
        await db.scalars(
            text(
                "SELECT table_name FROM information_schema.tables"
                " WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'"
            )
        )
    )
    found = [
        table
        for table in tables
        if await db.scalar(
            text(f'SELECT count(*) FROM "{table}" AS t WHERE t::text LIKE :like'),  # noqa: S608 - the database's own names
            {"like": f"%{said}%"},
        )
    ]
    await db.commit()
    return found


async def kept_before(db: AsyncSession, now: Any, *, said: str = "Name a bike part.") -> None:
    """A message of the number's, kept and waiting, as one taken in before the app
    started leaves it."""
    await inbox.take_in(
        db,
        Incoming(chat=USER, message="wamid.before", text=said),
        channel="whatsapp",
        account=NUMBER,
        now=now,
        new_id=new_id,
        admits=admitted,
    )
    await db.commit()


# --- Meta's verification of the address ---------------------------------------------


@pytest.mark.usefixtures("quiet")
async def test_metas_verification_is_answered_its_challenge_as_it_came_as_plain_text(
    number: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """With the installation's verify token and the mode Meta sends: one line, at `info`,
    that says neither."""
    browser = await number()

    answered = await browser.get(PATH, params=VERIFIED)

    assert answered.status_code == 200
    assert answered.text == CHALLENGE
    assert answered.headers["content-type"].startswith("text/plain")
    assert lines_of(caplog, logging.INFO) == ["whatsapp: the webhook's address was verified"]


@pytest.mark.parametrize(
    "asked",
    [
        VERIFIED | {"hub.verify_token": "a-guess"},
        {name: value for name, value in VERIFIED.items() if name != "hub.verify_token"},
        VERIFIED | {"hub.mode": "unsubscribe"},
        {name: value for name, value in VERIFIED.items() if name != "hub.challenge"},
        {},
    ],
    ids=["a wrong token", "no token", "another mode", "no challenge", "nothing"],
)
@pytest.mark.usefixtures("quiet")
async def test_a_verification_that_isnt_metas_is_refused_with_neither_token_nor_challenge(
    number: Any, caplog: pytest.LogCaptureFixture, asked: dict[str, str]
) -> None:
    """403, a problem document, which repeats nothing that was sent; one line, a warning,
    that says neither."""
    browser = await number()

    answered = await browser.get(PATH, params=asked)

    assert answered.status_code == 403
    assert answered.headers["content-type"] == "application/problem+json"
    for sent in (VERIFY, CHALLENGE, "a-guess"):
        assert sent not in answered.text
    assert lines_of(caplog, logging.WARNING) == [
        "whatsapp: a verification of the webhook's address was refused"
    ]


# --- The channel off ------------------------------------------------------------------

UNSET = {
    "none of the four": list(FOUR),
    **{f"no {name.removeprefix('whatsapp_')}": [name] for name in FOUR},
}
"""Which of the four settings are left unset, by what that leaves."""


@pytest.mark.parametrize("unset", list(UNSET.values()), ids=list(UNSET))
async def test_without_all_four_settings_the_webhook_is_404_and_nothing_is_taken_up(
    start_app: Any,
    settings: Settings,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    clock: Any,
    caplog: pytest.LogCaptureFixture,
    unset: list[str],
) -> None:
    """The API starts, and is healthy; the verification and a delivery are 404; a
    message that waited from before isn't answered, and Meta is asked nothing. With some
    of the four, one line at `error` names exactly the variables missing."""
    await kept_before(db, clock.now)
    model = lineup.add("standard", TextDelta("Never."), DONE)
    some = settings.model_copy(
        update={name: None if name in unset else value for name, value in FOUR.items()}
    )
    browser = await start_app(some, catalog=lineup.catalog(), whatsapp=client_of(meta))

    verified = await browser.get(PATH, params=VERIFIED)
    delivered = await deliver(browser, delivery(text_message("Hi", message_id="wamid.one")))
    await asyncio.sleep(0.2)

    assert (await browser.get("/api/healthz")).status_code == 200
    assert (verified.status_code, delivered.status_code) == (404, 404)
    assert delivered.json()["detail"] == OFF
    assert meta.asked == []
    assert model.requests == []
    assert await rows(db, ChannelMessage) == 1
    missing = [VARIABLES[name] for name in FOUR if name in unset]
    expected = [] if len(unset) == len(FOUR) else [f"these are unset: {', '.join(missing)}"]
    assert [line.rpartition(", and ")[2] for line in lines_of(caplog, logging.ERROR)] == expected


# --- The address in Meta's place --------------------------------------------------------

IN_METAS_PLACE = (
    "whatsapp: ACTIO_WHATSAPP_API_URL is set: the number's texts and read receipts go to the"
    " address there, and not to Meta"
)
"""The line an app with the channel on says at its start where the settings name an
address in Meta's place."""


@pytest.mark.parametrize("api", [None, STAND_IN], ids=["meta's", "a stand-in's"])
@pytest.mark.usefixtures("quiet")
async def test_an_address_in_metas_place_is_said_once_at_the_start_by_its_variable_alone(
    number: Any, with_number: Settings, caplog: pytest.LogCaptureFixture, api: str | None
) -> None:
    """With the channel on: one warning, which names the variable and never the address,
    a real number leaving it unset (ADR 0083, revision "the Graph API's address is a
    setting"); and none where the client asks Meta."""
    browser = await number(settings=with_number.model_copy(update={"whatsapp_api_url": api}))

    verified = await browser.get(PATH, params=VERIFIED)

    assert verified.status_code == 200
    assert lines_of(caplog, logging.WARNING) == ([] if api is None else [IN_METAS_PLACE])
    assert "host.docker.internal" not in records_of_the_app(caplog)


async def test_an_address_in_metas_place_alone_turns_nothing_on_and_says_nothing(
    start_app: Any,
    settings: Settings,
    meta: StandIn,
    lineup: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """It is none of the four: the webhook answers 404, as with none of them, no line
    names a setting missing, and none says where texts would go."""
    lineup.add("standard", TextDelta("Never."), DONE)
    alone = settings.model_copy(update={"whatsapp_api_url": STAND_IN})
    browser = await start_app(alone, catalog=lineup.catalog(), whatsapp=client_of(meta))

    verified = await browser.get(PATH, params=VERIFIED)
    delivered = await deliver(browser, delivery(text_message("Hi", message_id="wamid.one")))

    assert (verified.status_code, delivered.status_code) == (404, 404)
    assert lines_of(caplog, logging.ERROR) == []
    assert lines_of(caplog, logging.WARNING) == []
    assert meta.asked == []


@pytest.mark.parametrize(
    ("api", "asked_at"),
    [(None, "https://graph.facebook.com"), (STAND_IN, STAND_IN)],
    ids=["meta's", "a stand-in's"],
)
async def test_the_apps_own_client_asks_at_the_address_the_settings_name_or_at_metas(
    start_app: Any,
    with_number: Settings,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    api: str | None,
    asked_at: str,
) -> None:
    """The client the app makes when no test hands it one, as it is made but for its
    transport, which reaches the stand-in, so that no network is asked: its text and its
    read receipts go to the settings' address, or to Meta's without one."""
    lineup.add("standard", TextDelta("A saddle."), DONE)

    def reaching_the_stand_in(token: str, phone_number_id: str, **given: Any) -> WhatsApp:
        return WhatsApp(token, phone_number_id, transport=lambda: meta, **given)

    monkeypatch.setattr(actio.app, "WhatsApp", reaching_the_stand_in)
    browser = await start_app(
        with_number.model_copy(update={"whatsapp_api_url": api}), catalog=lineup.catalog()
    )

    await deliver(browser, delivery(text_message("Name a bike part.", message_id="wamid.1")))
    await until(lambda: len(meta.texts()) == 1)
    await settled(db)

    assert meta.texts(PHONE) == ["A saddle."]
    assert meta.receipts()
    assert set(meta.addresses) == {f"{asked_at}/v27.0/{NUMBER}/messages"}


# --- A delivery's signature, and its bound ----------------------------------------------

UNSIGNED: dict[str, Callable[[bytes], dict[str, str]]] = {
    "a body a byte different": lambda body: {SIGNATURE: signature(body + b" ")},
    "another secret": lambda body: {SIGNATURE: signature(body, "another-app-secret")},
    "sha1": lambda body: {SIGNATURE: "sha1=" + signature(body).removeprefix("sha256=")[:40]},
    "an upper-case prefix": lambda body: {
        SIGNATURE: "SHA256=" + signature(body).removeprefix("sha256=")
    },
    "an empty header": lambda _: {SIGNATURE: ""},
    "a header of 10,000 characters": lambda _: {SIGNATURE: "sha256=" + "a" * 9_993},
    "no header": lambda _: {},
}
"""Each way a delivery's signature doesn't fit, by the headers it is sent with."""


@pytest.mark.parametrize("headers_of", list(UNSIGNED.values()), ids=list(UNSIGNED))
async def test_a_delivery_whose_signature_doesnt_fit_is_403_and_nothing_is_kept_or_asked(
    number: Any,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
    headers_of: Callable[[bytes], dict[str, str]],
) -> None:
    """With one warning that says so alone."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    browser = await number()
    body = body_of(delivery(text_message("Name a bike part.", message_id="wamid.one")))

    refused = await browser.post(
        PATH, content=body, headers={"Content-Type": "application/json", **headers_of(body)}
    )
    await asyncio.sleep(0.1)

    assert refused.status_code == 403
    assert refused.json()["detail"] == NOT_SIGNED
    assert await rows(db, ChannelMessage) == await rows(db, ChannelChat) == 0
    assert model.requests == []
    assert meta.asked == []
    assert lines_of(caplog, logging.WARNING) == [
        "whatsapp: a delivery's signature didn't fit: it is refused"
    ]


@pytest.mark.usefixtures("quiet")
async def test_nothing_of_a_delivery_is_parsed_or_read_before_its_signature_fits(
    number: Any, db: AsyncSession, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A body that would raise in the reader, unsigned, raises nothing: 403; and a body
    that is no JSON, unsigned, is 403 too, where signed it would be passed over with a
    200."""
    read: list[object] = []

    def reading(payload: object, phone_number_id: str) -> Any:
        read.append(payload)
        raise AssertionError(phone_number_id)

    monkeypatch.setattr(whatsapp, "read", reading)
    browser = await number()
    body = body_of(delivery(text_message("Name a bike part.", message_id="wamid.one")))

    refused = await browser.post(PATH, content=body, headers={SIGNATURE: signature(b"{}")})
    not_json = await browser.post(PATH, content=b"not json", headers={SIGNATURE: signature(b"{}")})

    assert (refused.status_code, not_json.status_code) == (403, 403)
    assert read == []
    assert await rows(db, ChannelMessage) == 0
    assert lines_of(caplog, logging.ERROR) == []


@pytest.mark.parametrize(
    "said", [None, "1024"], ids=["no length said", "a length smaller than what is sent"]
)
@pytest.mark.usefixtures("quiet")
async def test_a_delivery_past_the_bound_is_read_no_further_and_nothing_kept(
    number: Any, db: AsyncSession, said: str | None
) -> None:
    """Read piece by piece from the request's stream, never whole: of 40 pieces of 128 KiB
    sent, the bound falls inside the 16th, after which the app takes none."""
    browser = await number()
    sent = Sent(40, 128 * 1024)
    headers = {SIGNATURE: signature(b"{}")} | ({"Content-Length": said} if said else {})

    refused = await browser.post(PATH, content=sent.body(), headers=headers)

    assert (refused.status_code, refused.json()["detail"]) == (413, TOO_LARGE)
    assert sent.taken == (BODY_AT_MOST // sent.size + 1) * sent.size < sent.pieces * sent.size
    assert await rows(db, ChannelMessage) == 0


@pytest.mark.usefixtures("quiet")
async def test_a_delivery_one_byte_over_the_bound_is_413_and_one_at_it_is_taken(
    number: Any, db: AsyncSession
) -> None:
    """By the length it says, and with no length, sent in pieces, once it passes the
    bound: nothing is kept. A delivery of exactly the bound is read, and signed."""
    browser = await number()
    head = body_of(delivery(text_message("Name a bike part.", message_id="wamid.one")))
    at_the_bound = head + b" " * (BODY_AT_MOST - len(head))
    over = at_the_bound + b" "

    async def in_pieces() -> AsyncIterator[bytes]:
        for at in range(0, len(over), 65_536):
            yield over[at : at + 65_536]

    said_more = await browser.post(
        PATH,
        content=b"{}",
        headers={"Content-Length": str(BODY_AT_MOST + 1), SIGNATURE: signature(b"{}")},
    )
    by_its_length = await browser.post(PATH, content=over, headers={SIGNATURE: signature(over)})
    sent_in_pieces = await browser.post(
        PATH, content=in_pieces(), headers={SIGNATURE: signature(over)}
    )
    assert await rows(db, ChannelMessage) == 0
    taken = await browser.post(
        PATH, content=at_the_bound, headers={SIGNATURE: signature(at_the_bound)}
    )

    assert by_its_length.request.headers["content-length"] == str(BODY_AT_MOST + 1)
    assert "content-length" not in sent_in_pieces.request.headers
    # Refused by the length it said, before its two bytes were read and found signed.
    assert said_more.status_code == 413
    assert (by_its_length.status_code, sent_in_pieces.status_code) == (413, 413)
    assert by_its_length.json()["detail"] == sent_in_pieces.json()["detail"] == TOO_LARGE
    assert taken.status_code == 200
    assert await rows(db, ChannelMessage) == 1


@pytest.mark.parametrize(
    "headers",
    [{"Origin": "https://evil.example"}, {"Sec-Fetch-Site": "cross-site"}],
    ids=["another site's origin", "a cross-site fetch"],
)
@pytest.mark.usefixtures("quiet")
async def test_a_delivery_a_page_of_another_site_sent_is_refused_before_the_route(
    number: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture, headers: dict[str, str]
) -> None:
    """Meta's servers send neither header, and pass (every other test here); a browser
    sends one, and is refused 403 before the route reads anything."""
    browser = await number()

    refused = await deliver(
        browser, delivery(text_message("Hi", message_id="wamid.one")), headers=headers
    )

    assert refused.status_code == 403
    assert "page on another site" in refused.json()["detail"]
    assert await rows(db, ChannelMessage) == 0
    assert lines_of(caplog, logging.WARNING) == []


@pytest.mark.parametrize("body", [b"not json", b"[1, 2]", b'"a text"', b"{" * 5_000])
@pytest.mark.usefixtures("quiet")
async def test_a_signed_body_that_isnt_a_json_object_is_answered_200_with_a_line(
    number: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture, body: bytes
) -> None:
    """Meta signed it: refused, it would be delivered again, and again."""
    browser = await number()

    answered = await deliver(browser, body)

    assert (answered.status_code, answered.json()) == (200, {})
    assert await rows(db, ChannelMessage) == 0
    assert lines_of(caplog, logging.WARNING) == [
        "whatsapp: a delivery that isn't a JSON object was passed over"
    ]


# --- A text answered ----------------------------------------------------------------


async def test_a_text_from_a_person_with_both_ids_is_answered_to_the_phone_number_in_marks(
    number: Any, meta: StandIn, lineup: Any, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kept before the answer, an empty JSON object; asked as a question in the page is,
    of a guest of its own; marked read with the typing indicator by its id while the
    model writes; and answered with one text, the model's Markdown written in WhatsApp's
    own marks (ADR 0084), with no preview of its link, to the phone number as `to` and no
    `recipient`, which a test number takes, where it refused the user id as `recipient`
    (ADR 0083, revision of 2026-12-20), and no draft asked for. The chat is keyed by the
    phone number, and the user id the delivery held too is in no row."""
    drafts: list[Any] = []

    async def draft(*asked: Any) -> None:
        drafts.append(asked)

    monkeypatch.setattr(whatsapp._Sender, "send_draft", draft)
    hold = asyncio.Event()
    model = lineup.add(
        "standard", TextDelta("A **saddle**,"), hold, TextDelta(" see https://example.org"), DONE
    )
    browser = await number()

    answered = await deliver(
        browser, delivery(text_message("Name a bike part.", message_id="wamid.one"))
    )
    await until(lambda: meta.receipts() == ["wamid.one"])
    hold.set()
    await until(lambda: len(meta.texts()) == 1)
    await settled(db)

    assert (answered.status_code, answered.json()) == (200, {})
    assert meta.asked == [
        {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": "wamid.one",
            "typing_indicator": {"type": "text"},
        },
        {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": PHONE,
            "type": "text",
            "text": {"preview_url": False, "body": "A *saddle*, see https://example.org"},
        },
    ]
    [request] = model.requests
    assert history(request) == [Asked("Name a bike part.")]
    chat = await db.scalar(select(ChannelChat))
    assert chat is not None
    assert (chat.channel, chat.account, chat.external_id) == ("whatsapp", NUMBER, PHONE)
    guest = await db.scalar(select(User).where(User.id == chat.user_id))
    assert guest is not None
    assert guest.is_guest
    assert await statuses(db) == ["completed"]
    assert drafts == []
    assert await held_anywhere(db, USER) == []
    assert await held_anywhere(db, PHONE) == ["channel_chats"]


@pytest.mark.parametrize("ascii_only", [True, False], ids=["escaped", "as it is"])
async def test_a_delivery_is_checked_on_its_bytes_as_they_came_escaped_or_not(
    number: Any, meta: StandIn, lineup: Any, db: AsyncSession, ascii_only: bool
) -> None:
    """Meta's payload may escape a character outside ASCII as `\\uXXXX`, or not, and
    writes no space between members: each is signed as it was sent, and taken in. A
    check of the parse written out again would refuse both."""
    lineup.add("standard", TextDelta("Evet, kırmızısı var."), DONE)
    browser = await number()
    payload = delivery(text_message("Kırmızısı var mı? Çok güzel!", message_id="wamid.one"))
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=ascii_only).encode()
    assert body != json.dumps(json.loads(body)).encode()

    answered = await deliver(browser, body)
    await until(lambda: len(meta.texts()) == 1)
    await settled(db)

    assert answered.status_code == 200
    assert meta.texts(PHONE) == ["Evet, kırmızısı var."]


async def test_a_text_from_a_person_with_a_phone_number_alone_is_answered_to_it(
    number: Any, meta: StandIn, lineup: Any, db: AsyncSession
) -> None:
    """As `to`, with no `recipient`: the chat is keyed by the number."""
    lineup.add("standard", TextDelta("A saddle."), DONE)
    browser = await number()

    await deliver(
        browser, delivery(text_message("Name a bike part.", message_id="wamid.one", user_id=None))
    )
    await until(lambda: len(meta.texts()) == 1)
    await settled(db)

    [sent] = [payload for payload in meta.asked if payload.get("type") == "text"]
    assert sent == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": PHONE,
        "type": "text",
        "text": {"preview_url": False, "body": "A saddle."},
    }
    assert await db.scalar(select(ChannelChat.external_id)) == PHONE


async def test_a_text_from_a_person_with_a_user_id_alone_is_answered_to_it(
    number: Any, meta: StandIn, lineup: Any, db: AsyncSession
) -> None:
    """As `recipient`, with no `to`, as for a person with a username who keeps their
    number to themselves: the chat is keyed by the user id."""
    lineup.add("standard", TextDelta("A saddle."), DONE)
    browser = await number()

    await deliver(
        browser, delivery(text_message("Name a bike part.", message_id="wamid.one", phone=None))
    )
    await until(lambda: len(meta.texts()) == 1)
    await settled(db)

    [sent] = [payload for payload in meta.asked if payload.get("type") == "text"]
    assert sent == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "recipient": USER,
        "type": "text",
        "text": {"preview_url": False, "body": "A saddle."},
    }
    assert await db.scalar(select(ChannelChat.external_id)) == USER


@pytest.mark.parametrize("second", ["both ids", "the phone number alone"])
async def test_two_deliveries_of_one_person_are_one_chat(
    number: Any, meta: StandIn, lineup: Any, db: AsyncSession, second: str
) -> None:
    """The second with both ids again, or with the phone number alone: one chat, kept
    under the phone number, one guest and one conversation, and both answered to it."""
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    browser = await number()

    await deliver(browser, delivery(text_message("Name a bike part.", message_id="wamid.1")))
    await until(lambda: len(meta.texts()) == 1)
    user_id = USER if second == "both ids" else None
    await deliver(
        browser,
        delivery(text_message("And another?", message_id="wamid.2", user_id=user_id)),
    )
    await until(lambda: len(meta.texts()) == 2)
    await settled(db)

    assert meta.texts(PHONE) == ["A saddle.", "A saddle."]
    assert list(await db.scalars(select(ChannelChat.external_id))) == [PHONE]
    assert [await rows(db, table) for table in (User, Conversation)] == [1, 1]
    assert history(model.requests[-1])[0] == Asked("Name a bike part.")


# --- An answer in WhatsApp's marks ------------------------------------------------------


@pytest.mark.parametrize("over", [0, 1], ids=["at the bound", "a character over it"])
async def test_an_answer_longer_than_a_part_arrives_as_two_texts_cut_between_its_blocks(
    number: Any, meta: StandIn, lineup: Any, db: AsyncSession, over: int
) -> None:
    """Each in WhatsApp's marks, in their order, and within a text's 4,096 code units; one
    of `whatsapp.DRAWN_AT_MOST` characters, which the number's `Replies` is told, is one
    text still."""
    listed = f"**Parts.** {'a' * 2_000}:\n\n- a saddle"
    closing = "**Closing.** "
    closing += "b" * (whatsapp.DRAWN_AT_MOST - len(f"{listed}\n\n{closing}") + over)
    lineup.add("standard", TextDelta(f"{listed}\n\n{closing}"), DONE)
    browser = await number()

    await deliver(browser, delivery(text_message("Name a bike part.", message_id="wamid.one")))
    await until(lambda: len(meta.texts()) == 1 + over)
    await settled(db)

    written = [each.replace("**", "*") for each in (listed, closing)]
    assert meta.texts(PHONE) == (written if over else ["\n\n".join(written)])
    assert all(replies.units(body) <= replies.PART_AT_MOST for body in meta.texts())


def not_drawn(caplog: pytest.LogCaptureFixture) -> list[str]:
    """`replies`' lines of what wasn't drawn, each without its message's id."""
    return [
        re.sub(r"^message [0-9a-f-]{36}: ", "", line) for line in said_by(caplog, replies.__name__)
    ]


NOT_WRITTEN = "the channel won't draw a part of its answer (not written): it is sent as its text"
"""`replies`' line of a part whose sender made no text of it."""


async def test_a_block_longer_than_a_part_arrives_as_its_markdown_cut_into_texts(
    number: Any, meta: StandIn, lineup: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A long list is one block, never cut inside to be drawn: it goes as the model wrote
    it, by the plain texts' rule, at its lines' ends, with one line in the log, and the
    blocks around it in WhatsApp's marks."""
    listed = "\n".join(f"* **part {n}** of the bike" for n in range(1, 201))
    assert len(listed) > replies.PART_AT_MOST
    lineup.add("standard", TextDelta(f"**Before.**\n\n{listed}\n\n**After.**"), DONE)
    browser = await number()

    await deliver(browser, delivery(text_message("Name the parts.", message_id="wamid.one")))
    await until(lambda: "*After.*" in meta.texts())
    await settled(db)

    [before, *texts, after] = meta.texts(PHONE)
    assert (before, after) == ("*Before.*", "*After.*")
    assert texts == replies.cut(listed)
    assert "\n".join(texts) == listed
    assert not_drawn(caplog) == ["a part of its answer is too long to draw: it is sent as its text"]


@pytest.mark.parametrize(
    "markdown",
    [
        pytest.param(f"**Saddles:** {'😀' * 3_000}", id="longer in code units than a text"),
        pytest.param("# a\n" * 870, id="written longer than its Markdown"),
        pytest.param("#", id="an empty heading, written blank"),
        pytest.param("```\n```", id="an empty code block, written blank"),
        pytest.param(
            "\n".join("  " * level + f"- saddle{level}" for level in range(10)),
            id="a list ten deep, which isn't written",
        ),
    ],
)
async def test_a_part_that_makes_no_text_arrives_as_its_markdown_and_meta_is_asked_nothing_for_it(
    number: Any,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
    markdown: str,
) -> None:
    """Meta would refuse a blank text, or one past its bound, and the message would be
    settled with nothing sent: none is asked of it, and the part goes as the model wrote it,
    cut by the plain texts' rule, with one line in the log, which says nothing of it."""
    assert len(markdown) <= whatsapp.DRAWN_AT_MOST
    lineup.add("standard", TextDelta(markdown), DONE)
    browser = await number()

    await deliver(browser, delivery(text_message("Name a bike part.", message_id="wamid.one")))
    await until(lambda: len(meta.texts()) == len(replies.cut(markdown)))
    await settled(db)

    assert meta.texts(PHONE) == replies.cut(markdown)
    assert all(body.strip() for body in meta.texts())
    assert all(replies.units(body) <= 4_096 for body in meta.texts())
    assert not_drawn(caplog) == [NOT_WRITTEN]
    assert lines_of(caplog, logging.WARNING) == []
    assert "addle" not in records_of_the_app(caplog)


async def test_a_mistake_of_the_writers_is_one_warning_and_the_answer_arrives_as_its_markdown(
    number: Any,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An error nobody expected: its kind and its line, never its text, at the log's every
    level, and the chat's next message is answered, where it would else wait for good."""

    def broken(markdown: str) -> str:
        raise RuntimeError(f"can't write {markdown}")

    monkeypatch.setattr(drawing, "whatsapp_text", broken)
    markdown = "A **saddle**, see [the shop](https://example.com/shop)."
    lineup.add("standard", TextDelta(markdown), DONE)
    browser = await number()

    await deliver(browser, delivery(text_message("Name a bike part.", message_id="wamid.1")))
    await deliver(browser, delivery(text_message("/new", message_id="wamid.2")))
    await until(lambda: len(meta.texts()) == 2)
    await settled(db)

    assert meta.texts(PHONE) == [markdown, NEW_CONVERSATION]
    [line] = lines_of(caplog, logging.WARNING)
    assert re.fullmatch(
        r"whatsapp: an answer couldn't be written in WhatsApp's marks, on an error nobody"
        r" expected: RuntimeError at test_whatsapp_api\.py:\d+",
        line,
    )
    assert not_drawn(caplog) == [NOT_WRITTEN]
    for words in ("saddle", "the shop", "example.com"):
        assert words not in records_of_the_app(caplog)


async def test_actios_own_sentences_arrive_as_they_are_and_never_through_the_writer(
    number: Any,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The greeting, `/new`'s answer, a request for a person's, and a failed turn's
    explanation, a text of its own after the model's words, which alone are written."""
    written: list[str] = []
    write = drawing.whatsapp_text

    def noting(markdown: str) -> str:
        written.append(markdown)
        return write(markdown)

    monkeypatch.setattr(drawing, "whatsapp_text", noting)
    lineup.add("standard", TextDelta("A **sad**"), ProviderUnavailableError("busy"))
    browser = await number()

    asked = ["/start", "/new", "Can I talk to a human?", "Name a bike part."]
    messages = [text_message(said, message_id=f"wamid.{n}") for n, said in enumerate(asked)]
    await deliver(browser, delivery(*messages))
    await until(lambda: len(meta.texts()) == 5)
    await settled(db)

    assert meta.texts(PHONE) == [
        replies.GREETING,
        NEW_CONVERSATION,
        NO_PERSON["en"],
        "A *sad*",
        EXPLANATIONS["model_unavailable"],
    ]
    assert written == ["A **sad**"]


async def test_a_number_told_that_it_doesnt_draw_sends_the_words_as_the_model_wrote_them(
    number: Any,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """As it did before ADR 0084, and would again: where its `Replies` is told so, `draws`,
    the words go by the plain texts' rule, their Markdown not even read, and no line in the
    log says so."""
    read: list[Any] = []

    def plain(*given: Any, **told: Any) -> Replies:
        return Replies(*given, **(told | {"draws": False}))

    def drawn(*asked: Any) -> Any:
        read.append(asked)
        raise AssertionError(asked)

    monkeypatch.setattr(whatsapp, "Replies", plain)
    monkeypatch.setattr(drawing, "parts", drawn)
    monkeypatch.setattr(drawing, "whatsapp_text", drawn)
    first, second = f"**{'a' * 3_000}**", "b" * 3_000
    lineup.add("standard", TextDelta(f"{first}\n\n{second}"), DONE)
    browser = await number()

    await deliver(browser, delivery(text_message("Name a bike part.", message_id="wamid.one")))
    await until(lambda: len(meta.texts()) == 2)
    await settled(db)

    assert meta.texts(PHONE) == [first, second]
    assert read == []
    assert said_by(caplog, replies.__name__) == []


# --- What is shown and kept of it ----------------------------------------------------


async def test_the_typing_indicator_is_asked_again_every_twenty_seconds_while_it_writes(
    number: Any, meta: StandIn, lineup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """WhatsApp's indicator is gone after 25 seconds; here every 50 ms, by the number's
    own pace, which its `Replies` is told: within a second, Telegram's 4 s would ask
    once."""
    assert whatsapp.TYPING_EVERY_S == 20.0
    monkeypatch.setattr(whatsapp, "TYPING_EVERY_S", 0.05)
    hold = asyncio.Event()
    lineup.add("standard", TextDelta("A saddle."), hold, DONE)
    browser = await number()

    await deliver(browser, delivery(text_message("Name a bike part.", message_id="wamid.one")))
    await until(lambda: len(meta.receipts()) >= 3, within=1.0)
    hold.set()
    await until(lambda: len(meta.texts()) == 1)

    assert set(meta.receipts()) == {"wamid.one"}


@pytest.mark.parametrize("at_once", [False, True], ids=["one after the other", "at once"])
async def test_a_delivery_delivered_twice_is_one_row_one_turn_one_answer(
    number: Any,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
    at_once: bool,
) -> None:
    """As Meta delivers one again that it thinks failed, and may deliver two at once: of
    a new chat, which neither breaks on."""
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    browser = await number()
    payload = delivery(text_message("Name a bike part.", message_id="wamid.one"))

    if at_once:
        first, second = await asyncio.gather(deliver(browser, payload), deliver(browser, payload))
    else:
        first = await deliver(browser, payload)
        await until(lambda: len(meta.texts()) == 1)
        second = await deliver(browser, payload)
    await until(lambda: len(meta.texts()) == 1)
    await settled(db)
    await asyncio.sleep(0.1)

    assert (first.status_code, second.status_code) == (200, 200)
    assert len(model.requests) == 1
    assert meta.texts(PHONE) == ["A saddle."]
    assert [await rows(db, table) for table in (ChannelChat, ChannelMessage, Turn)] == [1, 1, 1]
    assert lines_of(caplog, logging.ERROR) == []


async def test_two_messages_of_a_new_chat_delivered_at_once_are_both_kept_in_one_chat(
    number: Any,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    held_quiet: HeldQuiet,  # noqa: F811 - the fixture imported above
) -> None:
    """A new person's first two messages, each a delivery of its own, at once: the first
    is held where its chat is about to be made, once it has looked for the chat and found
    none, and the second comes, its signature checked, and goes as far as it can. Taken in
    one delivery at a time, the second waits for the first: one chat, both messages kept
    in their order, both 200, and answered as one (ADR 0085). Were they taken in together,
    the second would make the chat first, and the first break on the chat's key, its
    message lost."""
    model = ByQuestion()
    lineup.offer("standard", model)
    held, reached = asyncio.Event(), asyncio.Event()
    admitting = Arrivals._admits

    async def admits_after_the_first_is_let_go(self: Arrivals) -> None:
        if not reached.is_set():
            reached.set()
            await held.wait()
        await admitting(self)

    signing = WhatsAppNumber.signed
    signed: list[bool] = []

    def noting(self: WhatsAppNumber, body: bytes, header: str | None) -> bool:
        signed.append(signing(self, body, header))
        return signed[-1]

    monkeypatch.setattr(Arrivals, "_admits", admits_after_the_first_is_let_go)
    monkeypatch.setattr(WhatsAppNumber, "signed", noting)
    browser = await number()

    first = asyncio.create_task(
        deliver(browser, delivery(text_message("One", message_id="wamid.1")))
    )
    await asyncio.wait_for(reached.wait(), PATIENCE_S)
    second = asyncio.create_task(
        deliver(browser, delivery(text_message("Two", message_id="wamid.2")))
    )
    await until(lambda: len(signed) == 2)
    # As far as it can go: taken in by itself, it would have kept its message by now.
    await asyncio.wait({second}, timeout=0.5)
    held.set()
    answered = await asyncio.wait_for(asyncio.gather(first, second), PATIENCE_S)
    held_quiet.over.set()
    await until(lambda: len(meta.texts(PHONE)) == 1)
    await settled(db)

    assert [response.status_code for response in answered] == [200, 200]
    assert signed == [True, True]
    assert await rows(db, ChannelChat) == 1
    kept = list(
        await db.scalars(select(ChannelMessage.external_id).order_by(ChannelMessage.arrival))
    )
    assert kept == ["wamid.1", "wamid.2"]
    assert [history(request) for request in model.requests] == [[Asked("One\nTwo")]]
    # A line's end in a paragraph is a space, as it is in the page (ADR 0084).
    assert meta.texts(PHONE) == ["Echo: One Two"]
    assert lines_of(caplog, logging.ERROR) == []


async def test_a_refused_new_chats_notice_holds_up_no_other_delivery(
    number: Any,
    meta: StandIn,
    lineup: Any,
    with_number: Settings,
    db: AsyncSession,
) -> None:
    """The channel's limit of new chats refuses Bob's, and Meta is slow to take what he is
    told: meanwhile a message of a known chat is delivered, taken in and answered 200, and
    answered. Bob's delivery is answered 200 once he was told."""
    lineup.add("standard", TextDelta("A saddle."), DONE)
    browser = await number(
        settings=with_number.model_copy(update={"limit_guests_per_channel": Rate.parse("1/hour")})
    )
    await deliver(browser, delivery(text_message("Name a bike part.", message_id="wamid.1")))
    await until(lambda: len(meta.texts(PHONE)) == 1)
    slow = meta.hold(to=BOB)

    refused = asyncio.create_task(
        deliver(browser, delivery(text_message("Hi", message_id="wamid.2", **FROM_BOB)))
    )
    await until(lambda: len(meta.texts(BOB)) == 1)
    known = await asyncio.wait_for(
        deliver(browser, delivery(text_message("And another?", message_id="wamid.3"))),
        PATIENCE_S,
    )
    await until(lambda: len(meta.texts(PHONE)) == 2)

    assert known.status_code == 200
    assert not refused.done()
    assert await rows(db, ChannelMessage) == 2
    slow.set()
    assert (await asyncio.wait_for(refused, PATIENCE_S)).status_code == 200
    assert meta.texts(BOB) == [inbox.too_many_new(3600)]


async def test_a_deliverys_messages_of_two_chats_are_each_kept_in_order_and_answered_beside(
    number: Any,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    held_quiet: HeldQuiet,  # noqa: F811 - the fixture imported above
) -> None:
    """Ada's two messages are one question, in their order (ADR 0085), whose answer is
    held; Bob's, the last of the delivery, is no part of it, and is answered meanwhile."""
    model = ByQuestion()
    lineup.offer("standard", model)
    browser = await number()

    await deliver(
        browser,
        delivery(
            text_message("hold on to this", message_id="wamid.1"),
            text_message("And then?", message_id="wamid.2"),
            text_message("Hi", message_id="wamid.3", **FROM_BOB),
        ),
    )
    held_quiet.over.set()
    await until(lambda: meta.texts(BOB) == ["Echo: Hi"])
    assert meta.texts(PHONE) == []
    model.go.set()
    await until(lambda: len(meta.texts(PHONE)) == 1)

    assert meta.texts(PHONE) == ["Echo: hold on to this And then?"]
    assert sorted(history(request)[0].content for request in model.requests) == [
        "Hi",
        "hold on to this\nAnd then?",
    ]
    kept = list(
        await db.scalars(select(ChannelMessage.external_id).order_by(ChannelMessage.arrival))
    )
    assert kept == ["wamid.1", "wamid.2", "wamid.3"]


@pytest.mark.parametrize(
    ("payload", "elsewhere", "passed"), list(PASSED_OVER.values()), ids=list(PASSED_OVER)
)
async def test_what_no_person_waits_to_have_answered_is_answered_200_and_nothing_kept(
    number: Any,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
    payload: dict[str, Any],
    elsewhere: int,
    passed: int,
) -> None:
    """With one line where it is a message of the `messages` field, its count: at
    `warning` for another number's, at `info` for the number's passed over; and none for
    another field's, another object's, or a status."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    browser = await number()

    answered = await deliver(browser, payload)
    await asyncio.sleep(0.1)

    assert (answered.status_code, answered.json()) == (200, {})
    assert await rows(db, ChannelChat) == await rows(db, ChannelMessage) == 0
    assert model.requests == []
    assert meta.asked == []
    assert lines_of(caplog, logging.WARNING) == ([for_another_number(1)] if elsewhere else [])
    assert lines_of(caplog, logging.INFO) == ([passed_over(1)] if passed else [])


async def test_messages_for_another_number_are_one_warning_with_their_count_and_the_variable(
    number: Any, meta: StandIn, lineup: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """Two messages of a change for another number, and one of a change whose metadata
    can't be read, beside the number's own text, which is kept and answered: one line at
    `warning`, three, which names the number's variable, since with a wrong id in it every
    delivery is passed over and nothing is ever sent; and none at `info`."""
    lineup.add("standard", TextDelta("A saddle."), DONE)
    browser = await number()
    elsewhere = delivery(
        text_message("Hi", message_id="wamid.1"),
        text_message("Hi again", message_id="wamid.2"),
        number="730042118865524",
    )
    unreadable = delivery(text_message("Hi", message_id="wamid.3"))
    del unreadable["entry"][0]["changes"][0]["value"]["metadata"]
    mine = delivery(text_message("Name a bike part.", message_id="wamid.4"))

    answered = await deliver(
        browser,
        {
            "object": "whatsapp_business_account",
            "entry": [*elsewhere["entry"], *unreadable["entry"], *mine["entry"]],
        },
    )
    await until(lambda: len(meta.texts()) == 1)
    await settled(db)

    assert answered.status_code == 200
    assert meta.texts(PHONE) == ["A saddle."]
    assert await rows(db, ChannelMessage) == 1
    assert lines_of(caplog, logging.WARNING) == [for_another_number(3)]
    assert lines_of(caplog, logging.INFO) == []


async def test_the_numbers_messages_passed_over_are_one_info_line_with_their_count(
    number: Any, meta: StandIn, lineup: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A reaction, a group's message, one without an id of its own and one whose phone
    number can't be taken, beside a text, which is kept and answered: one line at `info`,
    four; and none at `warning`."""
    lineup.add("standard", TextDelta("A saddle."), DONE)
    browser = await number()
    without_an_id = {
        key: value for key, value in text_message("Hi", message_id="x").items() if key != "id"
    }

    answered = await deliver(
        browser,
        delivery(
            text_message(None, message_id="wamid.1", kind="reaction"),
            text_message("Hi all", message_id="wamid.2", group_id="G.1"),
            without_an_id,
            text_message("Hi", message_id="wamid.3", phone="1555 0142273"),
            text_message("Name a bike part.", message_id="wamid.4"),
        ),
    )
    await until(lambda: len(meta.texts()) == 1)
    await settled(db)

    assert answered.status_code == 200
    assert meta.texts(PHONE) == ["A saddle."]
    assert await rows(db, ChannelMessage) == 1
    assert lines_of(caplog, logging.INFO) == [passed_over(4)]
    assert lines_of(caplog, logging.WARNING) == []


@pytest.mark.parametrize("held", ["statuses alone", "messages all kept"])
async def test_a_delivery_of_statuses_alone_or_of_messages_all_kept_says_neither_line(
    number: Any,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
    held: str,
) -> None:
    """A status that a message was delivered, and one that it was read; or two texts, of
    a person with both ids and of one with a user id alone, each kept and answered: the
    channel says nothing at `info` or at `warning`."""
    lineup.add("standard", TextDelta("A saddle."), DONE)
    browser = await number()
    payload = (
        delivery(
            statuses=[
                {"id": "wamid.sent-1", "status": "delivered", "recipient_id": PHONE},
                {"id": "wamid.sent-1", "status": "read", "recipient_id": PHONE},
            ]
        )
        if held == "statuses alone"
        else delivery(
            text_message("Name a bike part.", message_id="wamid.1"),
            text_message("Hi", message_id="wamid.2", **FROM_BOB),
        )
    )
    texts = 0 if held == "statuses alone" else 2

    answered = await deliver(browser, payload)
    await until(lambda: len(meta.texts()) == texts)
    await settled(db)
    await asyncio.sleep(0.1)

    assert answered.status_code == 200
    assert await rows(db, ChannelMessage) == texts
    assert lines_of(caplog, logging.INFO) == lines_of(caplog, logging.WARNING) == []


@pytest.mark.usefixtures("quiet")
async def test_a_message_meta_couldnt_deliver_is_one_line_with_its_code_alone(
    number: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A `failed` status: Meta's code, a number, or `unknown`; nothing of the status is
    kept, and nothing of its error's words is said."""
    browser = await number()
    statuses: list[dict[str, Any]] = [
        {
            "id": "wamid.sent-1",
            "status": "failed",
            "recipient_id": PHONE,
            "errors": [{"code": 131047, "title": "Re-engagement", "message": f"{PHONE} is late"}],
        },
        {"id": "wamid.sent-2", "status": "failed", "recipient_id": PHONE},
    ]

    answered = await deliver(browser, delivery(statuses=statuses))

    assert answered.status_code == 200
    assert lines_of(caplog, logging.WARNING) == [
        "whatsapp: a message wasn't delivered (code 131047)",
        "whatsapp: a message wasn't delivered (code unknown)",
    ]
    assert "Re-engagement" not in records_of_the_app(caplog)
    assert await rows(db, ChannelMessage) == 0


async def test_a_picture_is_answered_that_only_text_can_be_read(
    number: Any, meta: StandIn, lineup: Any, db: AsyncSession
) -> None:
    model = lineup.add("standard", TextDelta("Never."), DONE)
    browser = await number()

    await deliver(browser, delivery(text_message(None, message_id="wamid.one", kind="image")))
    await until(lambda: meta.texts(PHONE) == [UNREADABLE])
    await settled(db)

    assert model.requests == []


@pytest.mark.parametrize(
    ("plan", "sentence"),
    [(None, NO_PERSON["en"]), ("desk", PERSON_MAY["en"])],
    ids=["no account may take the chat over", "an account may"],
)
async def test_a_request_for_a_person_is_answered_by_whether_an_account_may_take_the_chat_over(
    number: Any,
    meta: StandIn,
    lineup: Any,
    plans_with: Any,
    db: AsyncSession,
    clock: Any,
    plan: str | None,
    sentence: str,
) -> None:
    """By `replies`' rules, as in a Telegram chat: no model asked, and what was written
    kept as a line of the chat."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    browser = await number(plans=plans_with(plans=DESK))
    await an_account(db, plan=plan)

    await deliver(
        browser, delivery(text_message("I want to talk to a human, please.", message_id="wamid.1"))
    )
    await until(lambda: len(meta.texts(PHONE)) == 1)
    await settled(db)

    assert meta.texts(PHONE) == [sentence]
    assert model.requests == []
    [message] = await message_ids(db)
    chat_id = await db.scalar(select(ChannelChat.id))
    assert await lines_kept(db) == [
        (message, chat_id, "I want to talk to a human, please.", clock.now)
    ]


async def test_a_question_that_speaks_of_a_person_has_its_model_told_of_one(
    number: Any, meta: StandIn, lineup: Any, clock: Any
) -> None:
    """As in a Telegram chat (ADR 0090): no request by the rules, it is a model's to
    answer, which is told what to do when a person is wanted."""
    model = lineup.add("standard", TextDelta("You can ask for one."), DONE)
    browser = await number()

    await deliver(browser, delivery(text_message(OF_A_PERSON, message_id="wamid.1")))
    await until(lambda: len(meta.texts(PHONE)) == 1)

    assert meta.texts(PHONE) == ["You can ask for one."]
    [request] = model.requests
    assert request.messages == [
        System(context.instructions(clock.now, chat=context.Chat(), of_a_person=True)),
        Asked(OF_A_PERSON),
    ]


async def test_a_chat_taken_over_is_told_answered_and_handed_back_by_texts_to_the_phone_number(
    number: Any, meta: StandIn, quiet: Any, plans_with: Any, db: AsyncSession
) -> None:
    """Through the inbox's routes, as a Telegram chat is (ADR 0087), the number's id at Meta
    being the installation's account there: each sentence and the answer a text, no read
    receipt for what the chat writes meanwhile, which no model is asked; and a text Meta
    refuses, the 24 hours since the person's last message over, is said so and kept
    nowhere."""
    browser = await number(plans=plans_with(plans=DESK))
    await sign_up(browser, db, plan="desk")
    await deliver(browser, delivery(text_message("temsilci lütfen", message_id="wamid.1")))
    await until(lambda: len(meta.texts(PHONE)) == 1)
    await settled(db)
    chat = f"/api/inbox/{await db.scalar(select(ChannelChat.id))}"

    taken = await browser.post(f"{chat}/take-over")
    await deliver(browser, delivery(text_message("Orada mısınız?", message_id="wamid.2")))
    await settled(db)
    answered = await browser.post(f"{chat}/lines", json={"text": "Günaydın, *buradayım*."})
    meta.fail("text", meta_error(400, 131047))
    late = await browser.post(f"{chat}/lines", json={"text": "Hâlâ orada mısınız?"})
    lines = (await browser.get(chat)).json()["lines"]
    handed = await browser.post(f"{chat}/hand-back")

    assert [each.status_code for each in (taken, answered, late, handed)] == [200, 201, 409, 200]
    assert (taken.json()["told"], handed.json()["told"]) == (True, True)
    assert meta.texts() == [
        PERSON_MAY["tr"],
        TAKEN_OVER["tr"],
        "Günaydın, *buradayım*.",
        "Hâlâ orada mısınız?",
        HANDED_BACK["tr"],
    ]
    assert meta.texts(PHONE) == meta.texts()
    assert {(line["by"], line["text"]) for line in lines} == {
        ("person", "temsilci lütfen"),
        ("person", "Orada mısınız?"),
        ("staff", "Günaydın, *buradayım*."),
    }
    assert meta.receipts() == []
    assert quiet.requests == []


async def test_new_starts_a_new_conversation_in_a_whatsapp_chat(
    number: Any, meta: StandIn, lineup: Any, db: AsyncSession
) -> None:
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    browser = await number()

    def answered(count: int) -> Callable[[], bool]:
        return lambda: len(meta.texts(PHONE)) == count

    for n, said in enumerate(("Name a bike part.", "/new", "And another?")):
        await deliver(browser, delivery(text_message(said, message_id=f"wamid.{n}")))
        await until(answered(n + 1))
    await settled(db)

    assert meta.texts(PHONE) == ["A saddle.", NEW_CONVERSATION, "A saddle."]
    assert [history(request) for request in model.requests] == [
        [Asked("Name a bike part.")],
        [Asked("And another?")],
    ]
    assert await rows(db, Conversation) == 2


async def test_three_messages_of_one_delivery_are_one_question_answered_once(
    number: Any,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
    held_quiet: HeldQuiet,  # noqa: F811 - the fixture imported above
) -> None:
    """As on Telegram, by the same code (ADR 0085): the model asked their texts, a line's
    end between, one text sent, all three settled, and one line that says so. While the
    model writes, the newest is marked read, with the typing indicator: Meta marks those
    before it read with it, as its documentation says. Before that, while the chat is
    waited for, nothing is asked of Meta."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Clean the discs"), hold, TextDelta("."), DONE)
    browser = await number()

    await deliver(
        browser,
        delivery(*(text_message(said, message_id=f"wamid.{n}") for n, said in enumerate(BURST, 1))),
    )
    await until(lambda: bool(held_quiet.asked))
    assert meta.asked == []
    held_quiet.over.set()
    await until(lambda: meta.receipts() == ["wamid.3"])
    assert await texts_kept(db) == [BURST[0], None, None]
    hold.set()
    await until(lambda: len(meta.texts()) == 1)
    await settled(db)

    assert [history(request) for request in model.requests] == [[Asked(AS_ONE)]]
    assert meta.texts(PHONE) == ["Clean the discs."]
    assert meta.receipts() == ["wamid.3"]
    first, *_ = await message_ids(db)
    questions = await db.execute(select(Message.id, Message.parts).where(Message.role == "user"))
    assert [tuple(question) for question in questions] == [
        (first, [{"type": "text", "text": AS_ONE}])
    ]
    assert [await rows(db, table) for table in (Turn, ChannelMessage)] == [1, 3]
    assert await texts_kept(db) == [None, None, None]
    assert said_as_one(caplog) == [as_one(first, 3)]
    for said in BURST:
        assert said not in records_of_the_app(caplog)


async def test_a_burst_whose_answer_a_stop_cut_short_is_asked_again_whole_at_the_next_start(
    open_app: Any,
    with_number: Settings,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    held_quiet: HeldQuiet,  # noqa: F811 - the fixture imported above
) -> None:
    """The app shuts down while its model writes. Only the first of the three messages
    waits, and the question it leads to holds the text of all: the next start asks it
    whole, once more, and settles the first with its answer."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Clean the"), hold, TextDelta(" discs."), DONE)
    async with open_app(with_number, catalog=lineup.catalog(), whatsapp=client_of(meta)) as browser:
        messages = [text_message(said, message_id=f"wamid.{n}") for n, said in enumerate(BURST)]
        await deliver(browser, delivery(*messages))
        held_quiet.over.set()
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    assert meta.texts() == []
    assert await texts_kept(db) == [BURST[0], None, None]
    hold.set()

    async with open_app(with_number, catalog=lineup.catalog(), whatsapp=client_of(meta)):
        await until(lambda: len(meta.texts()) == 1)
        await settled(db)

    assert meta.texts(PHONE) == ["Clean the discs."]
    assert [history(request) for request in model.requests] == [[Asked(AS_ONE)]] * 2
    assert await statuses(db) == ["interrupted", "completed"]


# --- What can't be kept, and what can't be sent -----------------------------------------


async def test_a_delivery_that_meets_the_database_away_is_503_and_kept_once_when_delivered_again(
    number: Any,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Its second message meets Postgres away: 503, a problem document, so that Meta
    delivers it again, and nothing waits and retries inside the request. Its first,
    kept before, stays kept; delivered again, each is one row, and answered once."""
    model = ByQuestion()
    lineup.offer("standard", model)
    taking_in = inbox.take_in
    failed: list[bool] = []

    async def failing_once(db: AsyncSession, incoming: Incoming, **kwargs: Any) -> Any:
        if incoming.message == "wamid.2" and not failed:
            failed.append(True)
            raise OperationalError("INSERT", {}, ConnectionError())
        return await taking_in(db, incoming, **kwargs)

    monkeypatch.setattr(inbox, "take_in", failing_once)
    browser = await number()
    payload = delivery(
        text_message("One", message_id="wamid.1"),
        text_message("Two", message_id="wamid.2", **FROM_BOB),
    )

    refused = await deliver(browser, payload)
    assert (refused.status_code, refused.json()["detail"]) == (503, NOT_NOW)
    assert refused.headers["content-type"] == "application/problem+json"
    assert await rows(db, ChannelMessage) == 1
    again = await deliver(browser, payload)
    await until(lambda: len(meta.texts()) == 2)
    await settled(db)
    await asyncio.sleep(0.1)

    assert again.status_code == 200
    assert (meta.texts(PHONE), meta.texts(BOB)) == (["Echo: One"], ["Echo: Two"])
    assert len(model.requests) == 2
    assert await rows(db, ChannelMessage) == 2
    assert lines_of(caplog, logging.WARNING) == [
        "whatsapp: a delivery can't be taken in (OperationalError): it is refused for now,"
        " and Meta delivers it again"
    ]


@pytest.mark.usefixtures("meta")
async def test_long_deliveries_that_are_being_kept_hold_no_other_long_body_up(
    number: Any, lineup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two long bodies are parsed at once (`BodiesAtOnce` in `actio.api.body`), and a
    delivery is through with that before it is kept, which can wait for Meta: a third
    long body is read meanwhile."""
    lineup.offer("standard", ByQuestion())
    taking_in = inbox.take_in
    kept = asyncio.Event()

    async def once_told(*args: Any, **kwargs: Any) -> Any:
        await kept.wait()
        return await taking_in(*args, **kwargs)

    monkeypatch.setattr(inbox, "take_in", once_told)
    browser = await number()
    long = "a" * 40_000
    delivered = [
        asyncio.create_task(deliver(browser, delivery(text_message(long, message_id=each))))
        for each in ("wamid.1", "wamid.2")
    ]
    try:
        await asyncio.sleep(0.1)
        async with asyncio.timeout(5):
            other = await browser.post("/api/session", json={"email": long, "password": long})
    finally:
        kept.set()
        answered = await asyncio.gather(*delivered)

    assert other.status_code == 422
    assert [each.status_code for each in answered] == [200, 200]


async def test_a_message_that_breaks_is_passed_over_and_the_others_are_taken_in(
    number: Any,
    meta: StandIn,
    lineup: Any,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An error of Actio's own in taking one message in, said in a line that quotes
    nothing: 200, since it would break at each delivery, and the next one is answered."""
    lineup.offer("standard", ByQuestion())
    taking_in = inbox.take_in

    async def breaking(db: AsyncSession, incoming: Incoming, **kwargs: Any) -> Any:
        if incoming.text == "Break":
            raise ValueError(incoming.text)
        return await taking_in(db, incoming, **kwargs)

    monkeypatch.setattr(inbox, "take_in", breaking)
    browser = await number()

    answered = await deliver(
        browser,
        delivery(
            text_message("Break", message_id="wamid.1"),
            text_message("Go on", message_id="wamid.2"),
        ),
    )
    await until(lambda: meta.texts(PHONE) == ["Echo: Go on"])

    assert answered.status_code == 200
    [line] = lines_of(caplog, logging.ERROR)
    assert re.fullmatch(
        r"whatsapp: a message couldn't be taken in, on an error nobody expected: ValueError at"
        r" test_whatsapp_api\.py:\d+: it is passed over",
        line,
    )
    assert "Break" not in records_of_the_app(caplog)


@pytest.mark.usefixtures("quiet")
async def test_a_delivery_the_reader_breaks_on_is_passed_over_with_200_and_a_line(
    number: Any, db: AsyncSession, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(_payload: object, phone_number_id: str) -> Any:
        raise KeyError(phone_number_id)

    monkeypatch.setattr(whatsapp, "read", broken)
    browser = await number()

    answered = await deliver(browser, delivery(text_message("Hi", message_id="wamid.1")))

    assert answered.status_code == 200
    [line] = lines_of(caplog, logging.ERROR)
    assert line.startswith(
        "whatsapp: a delivery couldn't be read, on an error nobody expected: KeyError at "
    )
    assert await rows(db, ChannelMessage) == 0


async def test_a_send_too_fast_waits_six_seconds_and_is_sent_again(
    number: Any,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    waits: list[float],  # noqa: F811 - the fixture imported above
) -> None:
    """Meta names no wait: `PAUSED_FOR_S`, through the channels' one pause."""
    lineup.add("standard", TextDelta("A saddle."), DONE)
    meta.fail("text", meta_error(400, 130429))
    browser = await number()

    await deliver(browser, delivery(text_message("Name a bike part.", message_id="wamid.1")))
    await until(lambda: len(meta.texts()) == 2)
    await settled(db)

    assert PAUSED_FOR_S in waits
    assert meta.texts(PHONE) == ["A saddle.", "A saddle."]


async def test_a_send_meta_fails_is_tried_again_after_a_pause(
    number: Any,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    waits: list[float],  # noqa: F811 - the fixture imported above
) -> None:
    lineup.add("standard", TextDelta("A saddle."), DONE)
    meta.fail("text", (503, b"<html>Service Unavailable</html>"), meta_error(500, 131000))
    browser = await number()

    await deliver(browser, delivery(text_message("Name a bike part.", message_id="wamid.1")))
    await until(lambda: len(meta.texts()) == 3)
    await settled(db)

    assert waits[:2] == list(replies.AGAIN_AFTER_S[:2])


@pytest.mark.parametrize(
    ("answer", "code"),
    [(BLOCKED, 200), (OUT_OF_REACH, 100)],
    ids=["the account blocked", "the number out of the token's reach"],
)
async def test_a_send_meta_doesnt_allow_leaves_its_message_waiting_with_one_error_line(
    number: Any,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
    answer: tuple[int, Any],
    code: int,
) -> None:
    """Meta's own answers of 2026-12-18, to a blocked account and to a number its token
    can't reach, which says nothing of the message, at each try and through every pause:
    the message waits for its chat's next message or the next start, since one settled
    while the account is blocked would be lost. One line at `error`, said once, that names
    the variables and Meta's code, never its words."""
    lineup.add("standard", TextDelta("A saddle."), DONE)
    tries = len(replies.AGAIN_AFTER_S) + 1
    meta.fail("text", *[answer] * tries)
    browser = await number()

    await deliver(browser, delivery(text_message("Name a bike part.", message_id="wamid.1")))
    await until(lambda: any("it waits" in line for line in said_by(caplog, replies.__name__)))

    assert len(meta.texts()) == tries
    assert await waiting(db) == 1
    assert lines_of(caplog, logging.ERROR) == [not_allowed("a text", code)]
    for words in ("blocked", "Unsupported", f"'{NUMBER}'"):
        assert words not in records_of_the_app(caplog)


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (meta_error(400, 131047, f"The 24 hours of {PHONE} are over"), 131047),
        (meta_error(400, 100, "(#100) Invalid parameter"), 100),
    ],
    ids=["the 24 hours over", "a parameter refused"],
)
async def test_a_send_meta_refuses_settles_its_message_with_the_status_and_metas_code(
    number: Any,
    meta: StandIn,
    lineup: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
    answer: tuple[int, Any],
    code: int,
) -> None:
    """The 24 hours since the person's last message over, or a parameter Meta won't take,
    an `OAuthException` of code 100 and not the number out of reach: `replies`' line says
    the status, the client's Meta's code."""
    lineup.add("standard", TextDelta("A saddle."), DONE)
    meta.fail("text", answer)
    browser = await number()

    await deliver(browser, delivery(text_message("Name a bike part.", message_id="wamid.1")))
    await until(lambda: bool(said_by(caplog, replies.__name__)))
    await settled(db)

    assert len(meta.texts()) == 1
    [line] = said_by(caplog, replies.__name__)
    assert line.endswith(": the channel refused its answer (status 400): it is settled")
    assert lines_of(caplog, logging.WARNING) == [f"whatsapp: Meta refused a text (code {code})"]


# --- The new chats' limit, a start, and Telegram beside --------------------------------


async def test_the_new_guests_limit_counts_whatsapps_new_chats_apart_from_telegrams(
    number: Any,
    meta: StandIn,
    lineup: Any,
    with_number: Settings,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Under the channel's own name: Bob's chat is WhatsApp's second in an hour where one
    is allowed, told once, and nothing of it kept; a new Telegram chat is still taken."""
    lineup.add("standard", TextDelta("A saddle."), DONE)
    telegram = TelegramStandIn()
    once = with_number.model_copy(
        update={
            "limit_guests_per_channel": Rate.parse("1/hour"),
            "telegram_bot_token": SecretStr(TELEGRAM_TOKEN),
        }
    )
    browser = await number(settings=once, telegram=telegram)

    await deliver(browser, delivery(text_message("Name a bike part.", message_id="wamid.1")))
    await until(lambda: len(meta.texts(PHONE)) == 1)
    refused = [
        await deliver(browser, delivery(text_message("Hi", message_id=f"wamid.{n}", **FROM_BOB)))
        for n in (2, 3)
    ]
    telegram.message(734_219_865_311, "Name a bike part.")
    await until(lambda: len(telegram.drawn(734_219_865_311)) == 1)

    assert [answered.status_code for answered in refused] == [200, 200]
    assert meta.texts(BOB) == [inbox.too_many_new(3600)]
    # Said under the channel's own name, by its own logger, each time it is refused.
    said = "whatsapp: a new chat was refused for the new chats' limit, for about 3600 s"
    assert lines_of(caplog, logging.INFO).count(said) == 2
    chats = list(await db.execute(select(ChannelChat.channel, ChannelChat.external_id)))
    assert sorted(tuple(chat) for chat in chats) == [
        ("telegram", "734219865311"),
        ("whatsapp", PHONE),
    ]


async def test_a_telegram_chat_and_a_whatsapp_chat_of_one_id_are_two_chats_and_two_guests(
    number: Any, meta: StandIn, lineup: Any, with_number: Settings, db: AsyncSession
) -> None:
    """A WhatsApp number of the same digits as a Telegram chat's id: each channel's own
    chat, conversation and guest."""
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    telegram = TelegramStandIn()
    browser = await number(
        settings=with_number.model_copy(update={"telegram_bot_token": SecretStr(TELEGRAM_TOKEN)}),
        telegram=telegram,
    )

    await deliver(
        browser,
        delivery(
            text_message(
                "Name a bike part.", message_id="wamid.1", user_id=None, phone="734219865311"
            )
        ),
    )
    telegram.message(734_219_865_311, "And another?")
    await until(lambda: len(meta.texts("734219865311")) == 1)
    await until(lambda: len(telegram.drawn(734_219_865_311)) == 1)
    await settled(db)

    chats = list(await db.execute(select(ChannelChat.channel, ChannelChat.user_id)))
    assert sorted(channel for channel, _ in chats) == ["telegram", "whatsapp"]
    assert len({user_id for _, user_id in chats}) == 2
    assert await rows(db, User) == 2
    assert await rows(db, Conversation) == 2
    assert [history(request) for request in model.requests] in (
        [[Asked("Name a bike part.")], [Asked("And another?")]],
        [[Asked("And another?")], [Asked("Name a bike part.")]],
    )


async def test_a_message_whose_answer_a_stop_cut_short_is_answered_at_the_next_start(
    open_app: Any, with_number: Settings, meta: StandIn, lineup: Any, db: AsyncSession
) -> None:
    """The app shuts down while its model writes: its turn is interrupted, nothing is
    sent, and the message waits; the next start answers it, with no delivery."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("A sad"), hold, TextDelta("dle."), DONE)
    async with open_app(with_number, catalog=lineup.catalog(), whatsapp=client_of(meta)) as browser:
        await deliver(browser, delivery(text_message("Name a bike part.", message_id="wamid.1")))
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    assert meta.texts() == []
    assert await waiting(db) == 1
    hold.set()

    async with open_app(with_number, catalog=lineup.catalog(), whatsapp=client_of(meta)):
        await until(lambda: len(meta.texts()) == 1)
        await settled(db)

    assert meta.texts(PHONE) == ["A saddle."]
    assert await statuses(db) == ["interrupted", "completed"]


async def test_told_to_stop_the_process_the_number_begins_no_turn_for_what_is_delivered_then(
    open_app: Any, with_number: Settings, meta: StandIn, lineup: Any, db: AsyncSession
) -> None:
    """At the stop signal, as Docker sends it, while the web server still answers: a
    delivery that comes then is kept and answered 200, so that Meta needn't send it again,
    and no model is asked: it waits for the next start, as a Telegram message would."""
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    handled: list[int] = []
    # The app hands the signal on to whoever handled it before: without a handler of the
    # test's own, that would end the test run.
    before = signal.signal(signal.SIGTERM, lambda received, _: handled.append(received))
    try:
        async with open_app(
            with_number, catalog=lineup.catalog(), whatsapp=client_of(meta)
        ) as browser:
            os.kill(os.getpid(), signal.SIGTERM)
            await until(lambda: bool(handled))
            await asyncio.sleep(0)  # the note the signal left for the loop is read
            taken = await deliver(
                browser, delivery(text_message("Name a bike part.", message_id="wamid.1"))
            )
            await asyncio.sleep(0.2)  # time in which a turn would have begun
            asked = list(model.requests)
    finally:
        signal.signal(signal.SIGTERM, before)

    assert handled == [signal.SIGTERM]
    assert taken.status_code == 200
    assert asked == []
    assert meta.texts() == []
    assert await waiting(db) == 1
    assert (await db.scalars(select(Turn))).all() == []


async def test_a_message_kept_before_a_start_is_answered_after_it_with_no_delivery(
    number: Any, meta: StandIn, lineup: Any, db: AsyncSession, clock: Any
) -> None:
    await kept_before(db, clock.now)
    lineup.add("standard", TextDelta("A saddle."), DONE)

    await number()
    await until(lambda: len(meta.texts()) == 1)
    await settled(db)

    assert meta.texts(USER) == ["A saddle."]
    assert meta.receipts()[0] == "wamid.before"


# --- The log ------------------------------------------------------------------------


async def test_the_log_holds_nothing_of_a_person_a_message_or_a_secret_at_any_level(
    number: Any, meta: StandIn, lineup: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """A verification, refused and answered; a delivery unsigned; a delivery's messages for
    another number, and the number's passed over, each counted in a line; texts of a
    person with both ids, of one with a user id alone and of ones with a phone number
    alone, answered; a status that failed; and each kind of a send's failure, too fast,
    away, the account blocked and refused, each with Meta's words that quote the person:
    the app's lines, at every level, hold no phone number, person's id, message's id of
    WhatsApp's, token, secret, verify token, challenge, text, type, or Meta's words."""
    lineup.add("standard", TextDelta("Our reply to Ada."), DONE)
    browser = await number()
    quoting = f"Message to {PHONE} of {USER}"
    tries = len(replies.AGAIN_AFTER_S) + 1
    # One chat a failure, one after the other: each the sends it fails, and the texts asked.
    failing = [
        ([meta_error(400, 130429, quoting)], 2),
        ([meta_error(500, 131000, quoting)], 2),
        ([meta_error(400, 200, quoting)] * tries, tries),
        ([meta_error(400, 131047, quoting)], 1),
        ([], 1),
    ]
    said = [f"Ada's question number {n}" for n in range(len(failing))]

    def asked(count: int) -> Callable[[], bool]:
        return lambda: len(meta.texts()) == count

    await browser.get(PATH, params=VERIFIED | {"hub.verify_token": "a-guess"})
    await browser.get(PATH, params=VERIFIED)
    await browser.post(PATH, content=b"{}", headers={SIGNATURE: signature(b"{}", "a-guess")})
    await deliver(
        browser,
        delivery(
            text_message("Ada's question elsewhere", message_id="wamid.elsewhere"),
            number="730042118865524",
        ),
    )
    await deliver(
        browser,
        delivery(
            text_message(None, message_id="wamid.reaction", kind="reaction"),
            text_message("Ada's question unsent", message_id="wamid.unsent", phone=f"{PHONE} "),
        ),
    )
    texts = 0
    for n, (failures, sends) in enumerate(failing):
        meta.fail("text", *failures)
        user_id, phone = {0: (USER, PHONE), 1: (USER, None)}.get(n, (None, f"1555014{n:04d}"))
        await deliver(
            browser,
            delivery(
                text_message(
                    said[n], message_id=f"wamid.question-{n}", user_id=user_id, phone=phone
                ),
                statuses=[
                    {
                        "id": f"wamid.sent-{n}",
                        "status": "failed",
                        "recipient_id": PHONE,
                        "errors": [{"code": 131026, "message": quoting}],
                    }
                ],
            ),
        )
        texts += sends
        await until(asked(texts))
    await until(lambda: len(said_by(caplog, replies.__name__)) == 2)

    logged = records_of_the_app(caplog)
    assert "whatsapp: Meta refused a text (code 131047)" in logged
    assert not_allowed("a text", 200) in logged
    assert "whatsapp: a message wasn't delivered (code 131026)" in logged
    assert for_another_number(1) in logged
    assert passed_over(2) in logged
    for secret in (PHONE, USER, "wamid.", TOKEN, SECRET, VERIFY, CHALLENGE, "a-guess", quoting):
        assert secret not in logged
    for words in [*said, "Our reply to Ada.", "Ada Lovelace", "Ada's question", "reaction"]:
        assert words not in logged
    assert not re.search(r"1555014\d{4}", logged)
