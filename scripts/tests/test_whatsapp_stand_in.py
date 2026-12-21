"""`make whatsapp-stand-in` stands in for Meta on this machine: it delivers a typed line
to the stack's webhook as Meta delivers a text, signed as Meta signs one, and prints the
texts and read receipts the API sends the number.

`scripts/whatsapp_stand_in.py` is Meta's side, written apart from the product, and
imports nothing of it: these tests hold the two to each other. What it delivers is read
by the product's own reader, `actio.channels.whatsapp.read`, and its signature checked by
the product's `signed`; and the product's own client, with its real transport, sends a
text and a read receipt to it over a real socket. The webhook is a small server of the
tests' own, on 127.0.0.1, which records what it is asked: no test asks Meta, nor the
stack. Every server and every run these tests start listens on a port the system gives
on 127.0.0.1, is given a time limit, and leaves nothing listening.

Every value here is made up, and no output of any run holds the app's secret, the verify
token or the token the client sent, which are looked for in everything printed.
"""

import asyncio
import hashlib
import hmac
import http.server
import io
import json
import re
import socket
import threading
from collections.abc import Callable, Coroutine, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from scripts import whatsapp_stand_in
from scripts.whatsapp_stand_in import (
    ADDRESS,
    BODY_AT_MOST,
    PERSON,
    PORT,
    REQUIRED,
    WEBHOOK_PATH,
    Lines,
    Meta,
    delivery_of,
    headers_of,
    made_up,
    run,
    shown,
)

from actio.channels.inbox import Incoming
from actio.channels.whatsapp import Delivery, WhatsApp, WhatsAppError, Why, read, signed

ROOT = Path(__file__).resolve().parents[2]

PATIENCE_S = 10.0
"""How long a run, a server's thread or a call of the client is given."""

SECRET = "a-made-up-app-secret-of-the-stand-in-7c3e91"
VERIFY = "a-made-up-verify-token-of-the-stand-in-51a9d0"
TOKEN = "EAAG-a-made-up-access-token-the-client-sends-3f8b27"
NUMBER = "730042118865523"
"""The number's made-up id at Meta."""

SETTINGS = {
    "WHATSAPP_APP_SECRET": SECRET,
    "WHATSAPP_PHONE_NUMBER_ID": NUMBER,
    "WHATSAPP_VERIFY_TOKEN": VERIFY,
    "WHATSAPP_ACCESS_TOKEN": TOKEN,
    ADDRESS: "http://127.0.0.1:0",
}
"""What .env holds for the stand-in, its address at port 0, where the tests' runs listen
(`--port 0`): a port the system gives. The access token is there, as in a real .env, and
never read."""

REPLY = "A **saddle**, of course.\n\n* the *Velora* one\n* 🚲 or none"
"""An answer as a model writes it: Markdown, line breaks and an emoji."""


def same(length: int) -> str:
    """A made-up id that is the same at each run."""
    return "x" * length


@pytest.fixture
def out() -> io.StringIO:
    """Where a test's runs, and its stand-ins, print."""
    return io.StringIO()


@pytest.fixture(autouse=True)
def _nothing_secret_printed(out: io.StringIO, capsys: pytest.CaptureFixture[str]) -> Iterator[None]:
    yield
    printed = out.getvalue() + "".join(capsys.readouterr())
    for secret in (SECRET, VERIFY, TOKEN):
        assert secret not in printed


# --- The webhook, as the tests need it -----------------------------------------------


@dataclass(frozen=True)
class Asked:
    """A request the webhook was asked."""

    method: str
    path: str
    query: dict[str, list[str]]
    headers: dict[str, str]
    body: bytes


@dataclass
class Webhook:
    """The stack's webhook: Meta's verification answered with its challenge, 404, 403 or
    another text (`verification`), each delivery with the next status of `deliveries`, or
    200, and every request recorded (`asked`)."""

    verification: str = "challenge"
    deliveries: list[int] = field(default_factory=list)
    asked: list[Asked] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def posts(self) -> list[Asked]:
        return [each for each in self.asked if each.method == "POST"]

    def answer(self, handler: http.server.BaseHTTPRequestHandler) -> tuple[int, bytes]:
        parts = urlsplit(handler.path)
        length = int(handler.headers.get("Content-Length", "0"))
        asked = Asked(
            handler.command,
            parts.path,
            parse_qs(parts.query),
            dict(handler.headers.items()),
            handler.rfile.read(length),
        )
        with self.lock:
            self.asked.append(asked)
            if handler.command == "POST":
                return (self.deliveries.pop(0) if self.deliveries else 200), b"{}"
        if self.verification == "challenge":
            return 200, asked.query["hub.challenge"][0].encode()
        if self.verification == "other":
            return 200, b"not the challenge"
        return int(self.verification), b'{"detail": "no"}'


@contextmanager
def serving(server: http.server.ThreadingHTTPServer) -> Iterator[None]:
    """`server`, served in a thread until the block ends, then closed: nothing is left
    listening, and its thread has ended."""
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
    thread.start()
    try:
        yield
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=PATIENCE_S)
        assert not thread.is_alive()


@contextmanager
def served(webhook: Webhook) -> Iterator[str]:
    """The webhook, on 127.0.0.1 at a port the system gives, by its address."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - the base's name
            pass

        def reply(self) -> None:
            status, body = webhook.answer(self)
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            self.reply()

        def do_POST(self) -> None:
            self.reply()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    with serving(server):
        yield f"http://127.0.0.1:{server.server_port}{WEBHOOK_PATH}"


def ran(
    arguments: list[str],
    environ: Mapping[str, str],
    typed: Iterable[str],
    out: io.StringIO,
    **given: Any,
) -> int:
    """`run`, in a thread of its own given `PATIENCE_S`, its time read from a clock that
    stands still, its ids made up the same each time, and once the typing is over waiting
    for nothing, unless told otherwise: its exit status."""
    ended: list[int] = []
    raised: list[BaseException] = []

    def running() -> None:
        try:
            ended.append(
                run(
                    arguments,
                    environ,
                    typed,
                    out,
                    **({"now": lambda: 1766232000.25, "wait": lambda: None} | given),
                )
            )
        except BaseException as error:  # noqa: BLE001 - handed to the test's own thread
            raised.append(error)

    thread = threading.Thread(target=running, daemon=True)
    thread.start()
    thread.join(timeout=PATIENCE_S)
    assert not thread.is_alive(), "the run didn't end in time"
    if raised:
        # A Ctrl-C the run let out would end pytest's whole run, and fail no test by name.
        assert not isinstance(raised[0], KeyboardInterrupt), "the run let a Ctrl-C out"
        raise raised[0]
    [status] = ended
    return status


def asked[T](call: Coroutine[Any, Any, T]) -> T:
    """`call`, awaited within `PATIENCE_S`."""

    async def within() -> T:
        async with asyncio.timeout(PATIENCE_S):
            return await call

    return asyncio.run(within())


def listening_nowhere(port: int) -> bool:
    """Whether nothing listens at `port` of 127.0.0.1."""
    try:
        socket.create_connection(("127.0.0.1", port), timeout=PATIENCE_S).close()
    except ConnectionRefusedError:
        return True
    return False


# --- What a typed line becomes ----------------------------------------------------------

SEEN: dict[str, Any] = {
    "object": "whatsapp_business_account",
    "entry": [
        {
            "id": "1000000000000001",
            "changes": [
                {
                    "value": {
                        "messaging_product": "whatsapp",
                        "metadata": {
                            "display_phone_number": "15550100002",
                            "phone_number_id": "1000000000000003",
                        },
                        "contacts": [
                            {
                                "profile": {"name": "A made-up name"},
                                "wa_id": "155501000004",
                                "user_id": "TR.1000000000000005",
                            }
                        ],
                        "messages": [
                            {
                                "from": "155501000004",
                                "from_user_id": "TR.1000000000000005",
                                "id": "wamid." + "x" * 56,
                                "timestamp": "1766232000",
                                "text": {"body": "A made-up text"},
                                "type": "text",
                            }
                        ],
                    },
                    "field": "messages",
                }
            ],
        }
    ],
}
"""A delivery of a text, in the form Meta delivered three on 2026-12-20, its values made
up."""


def shape(value: Any) -> Any:
    """`value`'s members, down to the kind of each value."""
    if isinstance(value, dict):
        return {name: shape(each) for name, each in value.items()}
    if isinstance(value, list):
        return [shape(each) for each in value]
    return type(value).__name__


def test_a_typed_text_is_delivered_as_one_message_the_product_reads() -> None:
    """The chat the person's number, the text the typed one, nothing passed over or for
    another number; the members those Meta delivered, each value of the form seen."""
    body = delivery_of(
        "Name a bike part.", person=PERSON, number=NUMBER, now=lambda: 1766232000.75, made_up=same
    )
    payload = json.loads(body)

    assert read(payload, NUMBER) == Delivery(
        (Incoming(chat=PERSON, message="wamid." + "x" * 56, text="Name a bike part."),),
        (),
        for_another_number=0,
        passed_over=0,
    )
    assert shape(payload) == shape(SEEN)
    [entry] = payload["entry"]
    [change] = entry["changes"]
    [contact] = change["value"]["contacts"]
    [message] = change["value"]["messages"]
    assert re.fullmatch(r"[0-9]{16}", entry["id"])
    assert re.fullmatch(r"[0-9]{11}", change["value"]["metadata"]["display_phone_number"])
    assert (contact["wa_id"], message["from"]) == (PERSON, PERSON)
    assert re.fullmatch(r"[A-Z]{2}\.[0-9]{16}", message["from_user_id"])
    assert contact["user_id"] == message["from_user_id"]
    assert (len(message["id"]), message["timestamp"]) == (62, "1766232000")


def test_another_person_is_another_chat_of_their_own_ids() -> None:
    bodies = [
        delivery_of("Hi", person=person, number=NUMBER, now=lambda: 0.0, made_up=same)
        for person in (PERSON, "15550142274")
    ]
    [ours, theirs] = [read(json.loads(body), NUMBER).messages[0] for body in bodies]
    [our_id, their_id] = [
        json.loads(body)["entry"][0]["changes"][0]["value"]["messages"][0]["from_user_id"]
        for body in bodies
    ]

    assert (ours.chat, theirs.chat) == (PERSON, "15550142274")
    assert our_id != their_id


def test_its_signature_passes_the_products_check_with_the_secret_and_not_with_another() -> None:
    """Both of the headers Meta sends, of the bytes as they are sent; and what Meta's
    deliveries said of themselves."""
    body = delivery_of("Hi", person=PERSON, number=NUMBER, now=lambda: 0.0, made_up=same)
    headers = headers_of(body, SECRET)

    assert signed(SECRET, body, headers["X-Hub-Signature-256"])
    assert not signed("another-app-secret", body, headers["X-Hub-Signature-256"])
    assert headers["X-Hub-Signature"] == (
        "sha1=" + hmac.new(SECRET.encode(), body, hashlib.sha1).hexdigest()
    )
    assert (headers["Content-Type"], headers["User-Agent"]) == (
        "application/json",
        "facebookexternalua",
    )


def test_a_text_outside_ascii_is_delivered_as_ascii_bytes_and_read_back_as_typed() -> None:
    """Escaped as `\\uXXXX`, as Meta's documentation says a payload is, and signed so."""
    typed = "Gidonu değiştirebilir miyim? İyi günler 🚲"
    body = delivery_of(typed, person=PERSON, number=NUMBER, now=lambda: 0.0, made_up=same)

    assert body.isascii()
    assert b"de\\u011fi\\u015ftirebilir" in body
    assert b"\\ud83d\\udeb2" in body
    assert read(json.loads(body), NUMBER).messages[0].text == typed
    assert signed(SECRET, body, headers_of(body, SECRET)["X-Hub-Signature-256"])


# --- What it takes, from the product's own client ----------------------------------------


@contextmanager
def standing_in(out: io.StringIO) -> Iterator[str]:
    """The stand-in's server alone, for the number `NUMBER`, on 127.0.0.1 at a port the
    system gives, by the address the product's client is given."""
    meta = Meta(("127.0.0.1", 0), number=NUMBER, person=PERSON, say=Lines(out), made_up=made_up)
    with serving(meta):
        yield f"http://127.0.0.1:{meta.server_port}"


def test_the_products_client_sends_a_text_and_a_read_receipt_to_it_over_a_real_socket(
    out: io.StringIO,
) -> None:
    """Its real transport, at the address it is given: neither raises, and the text is
    printed exactly as it was sent, to whom where it isn't the person of the run."""
    with standing_in(out) as api:
        client = WhatsApp(TOKEN, NUMBER, api=api)
        asked(client.typing(PERSON, "wamid." + "y" * 56))
        asked(client.send(PERSON, REPLY))
        asked(client.send("15550142274", "Another."))

    assert out.getvalue() == (
        "-- The message was read, and an answer is being written.\n"
        f"-- A text:\n{REPLY}\n"
        "-- A text to 15550142274:\nAnother.\n"
    )


def test_a_control_character_in_a_text_is_printed_as_its_code_and_nothing_else_is_changed(
    out: io.StringIO,
) -> None:
    """What a model wrote is printed in a terminal: an escape sequence, a carriage return
    and a C1 control stand as their codes, in the text and in whom it is to, while a line
    break, a tab, an emoji and the marks stay as they were sent."""
    steering = "A\x1b]52;c;Zm9v\x07 *bold*\r\n\tand \x9b31m🚲 ~so~"
    with standing_in(out) as api:
        client = WhatsApp(TOKEN, NUMBER, api=api)
        asked(client.send("1555\x1b[2J\n0142274", steering))
        asked(client.send(PERSON, "  two spaces before, a line break after \n"))

    assert out.getvalue() == (
        "-- A text to 1555\\x1b[2J\\x0a0142274:\n"
        "A\\x1b]52;c;Zm9v\\x07 *bold*\\x0d\n\tand \\x9b31m🚲 ~so~\n"
        "-- A text:\n"
        "  two spaces before, a line break after \n\n"
    )
    assert shown(REPLY) == REPLY


def test_the_products_client_is_refused_for_another_number_and_for_a_body_of_neither(
    out: io.StringIO,
) -> None:
    """As Meta refuses them: another number's id is the number out of the token's reach,
    and a body that is neither a text nor a read receipt a parameter refused, code 100."""
    picture = {"messaging_product": "whatsapp", "type": "image"}
    with standing_in(out) as api:
        client = WhatsApp(TOKEN, NUMBER, api=api)
        with pytest.raises(WhatsAppError) as elsewhere:
            asked(WhatsApp(TOKEN, "730042118865524", api=api).send(PERSON, "Hi"))
        with pytest.raises(WhatsAppError) as neither:
            asked(client._call("a picture", picture))

    assert (elsewhere.value.why, elsewhere.value.status) == (Why.NOT_ALLOWED, 400)
    assert (neither.value.why, neither.value.code) == (Why.REFUSED, 100)
    assert out.getvalue().splitlines() == [
        "-- Refused a call for another number (400).",
        "-- Refused a call that is neither a text nor a receipt (400).",
    ]


@pytest.mark.parametrize(
    ("method", "path", "headers"),
    [
        ("POST", f"/v27.0/{NUMBER}/messages", {}),
        ("POST", f"/v27.0/{NUMBER}/messages", {"Authorization": "Bearer"}),
        ("POST", f"/v27.0/{NUMBER}/messages", {"Authorization": f"Basic {TOKEN}"}),
        ("GET", f"/v27.0/{NUMBER}/messages", {"Authorization": f"Bearer {TOKEN}"}),
        ("POST", f"/v27.0/{NUMBER}/photos", {"Authorization": f"Bearer {TOKEN}"}),
    ],
    ids=["no token", "an empty token", "another scheme", "another method", "another path"],
)
def test_a_call_without_a_token_or_of_another_kind_is_meta_s_refusal_of_an_unknown_object(
    out: io.StringIO, method: str, path: str, headers: dict[str, str]
) -> None:
    """Asked raw: 400, of type `GraphMethodException`, code 100 and subcode 33, as Meta
    answered a call with no token on 2026-12-18; one line each."""
    text = {"messaging_product": "whatsapp", "to": PERSON, "type": "text", "text": {"body": "Hi"}}
    with standing_in(out) as api:
        answered = httpx2.request(
            method, api + path, json=text, headers=headers, timeout=PATIENCE_S
        )

    error = answered.json()["error"]
    assert answered.status_code == 400
    assert (error["type"], error["code"], error["error_subcode"]) == (
        "GraphMethodException",
        100,
        33,
    )
    assert len(out.getvalue().splitlines()) == 1


def test_a_text_and_a_read_receipt_are_answered_in_metas_forms(out: io.StringIO) -> None:
    """Asked raw, since the product's client takes any 200 that is an object: a text to a
    phone number names it as `input` and `wa_id`, as Meta answered one on 2026-12-20, and
    one to a user id as `input` and `user_id`, with no `wa_id`, each with a message's id of
    its own; a read receipt is answered `{"success": true}`, both as read in Meta's
    documentation."""
    headers = {"Authorization": f"Bearer {TOKEN}"}
    text = {"messaging_product": "whatsapp", "type": "text", "text": {"body": "Hi"}}
    receipt = {"messaging_product": "whatsapp", "status": "read", "message_id": "wamid.x"}
    with standing_in(out) as api:
        url = f"{api}/v27.0/{NUMBER}/messages"

        def answer(body: dict[str, Any]) -> Any:
            answered = httpx2.post(url, json=body, headers=headers, timeout=PATIENCE_S)
            assert answered.status_code == 200
            return answered.json()

        by_number = answer(text | {"to": PERSON})
        by_user_id = answer(text | {"recipient": "US.0000015550142273"})
        read_so = answer(receipt)

    ids = [each["messages"][0].pop("id") for each in (by_number, by_user_id)]
    assert by_number == {
        "messaging_product": "whatsapp",
        "contacts": [{"input": PERSON, "wa_id": PERSON}],
        "messages": [{}],
    }
    assert by_user_id == {
        "messaging_product": "whatsapp",
        "contacts": [{"input": "US.0000015550142273", "user_id": "US.0000015550142273"}],
        "messages": [{}],
    }
    assert all(re.fullmatch(r"wamid\.[A-Za-z0-9]{56}", each) for each in ids)
    assert len(set(ids)) == 2
    assert read_so == {"success": True}


def test_a_body_past_its_bound_is_refused_unread(out: io.StringIO) -> None:
    """By the length it says, before a byte of it is read."""
    with standing_in(out) as api:
        port = urlsplit(api).port
        assert port is not None
        with socket.create_connection(("127.0.0.1", port), timeout=PATIENCE_S) as connection:
            connection.sendall(
                f"POST /v27.0/{NUMBER}/messages HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                f"Authorization: Bearer {TOKEN}\r\nContent-Type: application/json\r\n"
                f"Content-Length: {BODY_AT_MOST + 1}\r\n\r\n".encode()
            )
            answer = b""
            while piece := connection.recv(65_536):
                answer += piece

    head, _, body = answer.partition(b"\r\n\r\n")
    assert head.split(b" ")[1] == b"400"
    assert json.loads(body)["error"]["type"] == "OAuthException"
    assert out.getvalue() == "-- Refused a body without its length, or too long (400).\n"


# --- A run ---------------------------------------------------------------------------


class Watched(Mapping[str, str]):
    """An environment that notes each name it is asked for, and whether it was gone
    through whole."""

    def __init__(self, given: Mapping[str, str]) -> None:
        self._given = dict(given)
        self.read: list[str] = []

    def __getitem__(self, name: str) -> str:
        self.read.append(name)
        return self._given[name]

    def __iter__(self) -> Iterator[str]:
        self.read.append("every name")
        return iter(self._given)

    def __len__(self) -> int:
        return len(self._given)


def test_a_run_delivers_what_is_typed_and_prints_what_the_api_sends_back(out: io.StringIO) -> None:
    """Meta's verification first, then one delivery a line typed, a blank one none, each
    to the webhook's path, signed with the app's secret in both headers, of the bytes sent;
    the product's client sends to where it listens; it never reads the access token; and
    once it is ended nothing listens there."""
    webhook = Webhook()
    where: list[tuple[str, int]] = []
    environ = Watched(SETTINGS)

    def the_api_answers() -> None:
        [(host, port)] = where
        client = WhatsApp(TOKEN, NUMBER, api=f"http://{host}:{port}")
        asked(client.typing(PERSON, webhook_message_id(webhook)))
        asked(client.send(PERSON, REPLY))

    with served(webhook) as url:
        status = ran(
            ["--port", "0", "--webhook", url],
            environ,
            ["\n", "   \n", "Name a bike part.\n", "\r\n", "Danke schön!\r\n"],
            out,
            listening=where.append,
            wait=the_api_answers,
        )

    [(_, port)] = where
    [verification, first, second] = webhook.asked
    assert status == 0
    assert (verification.method, verification.path) == ("GET", WEBHOOK_PATH)
    assert verification.query["hub.mode"] == ["subscribe"]
    assert verification.query["hub.verify_token"] == [VERIFY]
    for delivery, typed in ((first, "Name a bike part."), (second, "Danke schön!")):
        assert (delivery.method, delivery.path) == ("POST", WEBHOOK_PATH)
        assert delivery.headers["X-Hub-Signature-256"] == (
            "sha256=" + hmac.new(SECRET.encode(), delivery.body, hashlib.sha256).hexdigest()
        )
        assert delivery.headers["X-Hub-Signature"] == (
            "sha1=" + hmac.new(SECRET.encode(), delivery.body, hashlib.sha1).hexdigest()
        )
        assert delivery.headers["User-Agent"] == "facebookexternalua"
        assert delivery.headers["Content-Type"] == "application/json"
        assert read(json.loads(delivery.body), NUMBER).messages[0].text == typed
    assert out.getvalue().splitlines()[1:] == [
        "The webhook answered Meta's verification: the WhatsApp channel is on. If the stack"
        " wasn't started again since WHATSAPP_API_URL was put in .env, it still answers"
        " through Meta: its log says at its start when the address is set. Type a message"
        " and press Enter; Ctrl-D ends the typing, and Ctrl-C ends this.",
        "The typing ended: nothing more is delivered, and what the stack sends is still"
        " printed. Ctrl-C ends this.",
        "-- The message was read, and an answer is being written.",
        "-- A text:",
        *REPLY.splitlines(),
    ]
    assert out.getvalue().startswith(f"Meta's stand-in listens on 127.0.0.1:{port}")
    assert "WHATSAPP_ACCESS_TOKEN" not in environ.read
    assert "every name" not in environ.read
    assert listening_nowhere(port)


def webhook_message_id(webhook: Webhook) -> str:
    """The id of the last message delivered to `webhook`."""
    payload = json.loads(webhook.posts()[-1].body)
    message_id: str = payload["entry"][0]["changes"][0]["value"]["messages"][0]["id"]
    return message_id


@pytest.mark.parametrize(
    ("status", "said"),
    [
        (403, "The webhook refused the delivery (403): its signature didn't fit. Is"),
        (503, "The webhook can't take the delivery in for now (503)"),
        (500, "The webhook answered the delivery 500."),
    ],
    ids=["403", "503", "another"],
)
def test_a_delivery_not_answered_200_is_said_and_the_next_one_delivered(
    out: io.StringIO, status: int, said: str
) -> None:
    webhook = Webhook(deliveries=[status])

    with served(webhook) as url:
        ended = ran(["--port", "0", "--webhook", url], SETTINGS, ["One\n", "Two\n"], out)

    assert ended == 0
    assert [read(json.loads(each.body), NUMBER).messages[0].text for each in webhook.posts()] == [
        "One",
        "Two",
    ]
    assert [line for line in out.getvalue().splitlines() if line.startswith(said)] != []
    assert len([line for line in out.getvalue().splitlines() if "delivery" in line]) == 1


def test_a_delivery_nothing_answers_is_said_and_it_goes_on(out: io.StringIO) -> None:
    """The webhook gone after its verification."""
    deliveries: list[httpx2.Request] = []

    def answering(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET":
            return httpx2.Response(200, text=request.url.params["hub.challenge"])
        deliveries.append(request)
        raise httpx2.ConnectError("nothing listens")

    status = ran(
        ["--port", "0", "--webhook", f"http://127.0.0.1:1{WEBHOOK_PATH}"],
        SETTINGS,
        ["One\n", "Two\n"],
        out,
        transport=httpx2.MockTransport(answering),
    )

    assert status == 0
    assert len(deliveries) == 2
    lines = out.getvalue().splitlines()
    assert lines.count("Nothing answered at the webhook: is the stack still running?") == 2


VERIFICATIONS = {
    "404": ("404", "The webhook answered 404: the WhatsApp channel is off there."),
    "403": ("403", "The webhook refused Meta's verification (403): WHATSAPP_VERIFY_TOKEN"),
    "200 with another text": ("other", "The webhook answered Meta's verification 200, but not"),
    "another status": ("500", "The webhook answered Meta's verification 500."),
}
"""Each of the webhook's answers to Meta's verification but its challenge, by the line it
is said in."""


@pytest.mark.parametrize(
    ("verification", "said"), list(VERIFICATIONS.values()), ids=list(VERIFICATIONS)
)
def test_a_verification_without_its_challenge_ends_the_run_with_its_line_and_status_1(
    out: io.StringIO, verification: str, said: str
) -> None:
    """And nothing typed is delivered."""
    webhook = Webhook(verification=verification)

    with served(webhook) as url:
        status = ran(["--port", "0", "--webhook", url], SETTINGS, ["Hi\n"], out)

    assert status == 1
    assert out.getvalue().splitlines()[-1].startswith(said)
    assert [each.method for each in webhook.asked] == ["GET"]


def test_a_verification_nothing_answers_ends_the_run_with_its_line_and_status_1(
    out: io.StringIO,
) -> None:
    """At a port the system gave and that was let go at once, where nothing listens: on
    macOS a port bound and not listened on doesn't refuse a connection, but lets it wait."""
    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        port = held.getsockname()[1]
    webhook = f"http://127.0.0.1:{port}{WEBHOOK_PATH}"

    status = ran(["--port", "0", "--webhook", webhook], SETTINGS, ["Hi\n"], out)

    assert status == 1
    assert out.getvalue().splitlines()[-1] == (
        f"Nothing answered at {webhook}: is the stack running at that address?"
    )


def failing_at_any(request: httpx2.Request) -> httpx2.Response:
    raise AssertionError(f"asked {request.method} {request.url.path}")


@pytest.mark.parametrize(
    "address",
    [None, "", "  ", "http://127.0.0.1:9000", "http://host.docker.internal", "http://[::1"],
    ids=["unset", "empty", "blank", "another port", "no port", "no address"],
)
def test_without_its_port_in_the_address_it_ends_before_it_listens_or_asks(
    out: io.StringIO, monkeypatch: pytest.MonkeyPatch, address: str | None
) -> None:
    """Status 2, and one line that names the variable and the lines to put in .env:
    without the address the stack would answer through Meta, with the access token .env
    holds, and with another port what it sends wouldn't come here."""

    def listened(*_: Any, **__: Any) -> Meta:
        raise AssertionError("it listened")

    monkeypatch.setattr(whatsapp_stand_in, "Meta", listened)
    environ = {name: value for name, value in SETTINGS.items() if name != ADDRESS}
    if address is not None:
        environ[ADDRESS] = address

    status = ran([], environ, ["Hi\n"], out, transport=httpx2.MockTransport(failing_at_any))

    [line] = out.getvalue().splitlines()
    assert status == 2
    assert line.startswith("WHATSAPP_API_URL ")
    unset = address is None or not address.strip()
    assert ("is unset: without it the stack answers through Meta" in line) == unset
    assert ("what the stack sends wouldn't come here" in line) == (not unset)
    assert f"WHATSAPP_API_URL=http://host.docker.internal:{PORT} in .env for make up" in line
    assert f"WHATSAPP_API_URL=http://127.0.0.1:{PORT} for make dev" in line


@pytest.mark.parametrize("host", ["127.0.0.1", "host.docker.internal", "localhost"])
def test_with_its_port_in_the_address_it_starts_whichever_the_host(
    out: io.StringIO, host: str
) -> None:
    webhook = Webhook()

    with served(webhook) as url:
        status = ran(
            ["--port", "0", "--webhook", url], SETTINGS | {ADDRESS: f"http://{host}:0/"}, [], out
        )

    assert status == 0
    assert [each.method for each in webhook.asked] == ["GET"]


@pytest.mark.parametrize("name", REQUIRED)
@pytest.mark.parametrize("value", [None, "", " \t"], ids=["unset", "empty", "blank"])
def test_a_setting_missing_ends_it_with_its_name_and_status_2(
    out: io.StringIO, monkeypatch: pytest.MonkeyPatch, name: str, value: str | None
) -> None:
    """Before it listens or asks, and never a value."""

    def listened(*_: Any, **__: Any) -> Meta:
        raise AssertionError("it listened")

    monkeypatch.setattr(whatsapp_stand_in, "Meta", listened)
    environ = {each: given for each, given in SETTINGS.items() if each != name}
    if value is not None:
        environ[name] = value

    status = ran([], environ, [], out, transport=httpx2.MockTransport(failing_at_any))

    assert status == 2
    assert out.getvalue() == (
        f"Set these in .env, made up as docs/guides/whatsapp.md says: {name}\n"
    )


def test_every_setting_missing_is_named_in_one_line(out: io.StringIO) -> None:
    status = ran([], {}, [], out, transport=httpx2.MockTransport(failing_at_any))

    assert status == 2
    assert out.getvalue().splitlines() == [
        "Set these in .env, made up as docs/guides/whatsapp.md says: WHATSAPP_APP_SECRET,"
        " WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_VERIFY_TOKEN"
    ]


def interrupted() -> None:
    raise KeyboardInterrupt


def typed_then_interrupted() -> Iterator[str]:
    yield "Hi\n"
    raise KeyboardInterrupt


@pytest.mark.parametrize(
    "ended_by",
    [{"wait": interrupted}, {"typed": typed_then_interrupted}],
    ids=["while it waits", "while it reads"],
)
def test_ctrl_c_ends_it_with_status_0_and_leaves_nothing_listening(
    out: io.StringIO, ended_by: dict[str, Callable[[], Any]]
) -> None:
    webhook = Webhook()
    where: list[tuple[str, int]] = []
    typed = ended_by["typed"]() if "typed" in ended_by else []
    waiting = {"wait": ended_by["wait"]} if "wait" in ended_by else {}

    with served(webhook) as url:
        status = ran(
            ["--port", "0", "--webhook", url],
            SETTINGS,
            typed,
            out,
            listening=where.append,
            **waiting,
        )

    [(_, port)] = where
    assert status == 0
    assert out.getvalue().splitlines()[-1] == "Ended."
    assert listening_nowhere(port)


def test_its_help_says_what_it_is_and_that_it_asks_nothing_of_meta(
    capsys: pytest.CaptureFixture[str], out: io.StringIO
) -> None:
    with pytest.raises(SystemExit) as ended:
        run(["--help"], {}, [], out)

    shown = capsys.readouterr().out
    assert ended.value.code == 0
    assert "Stands in for Meta's WhatsApp Cloud API on this machine" in shown
    assert "it asks nothing of Meta." in shown
    assert out.getvalue() == ""


# --- The guide ------------------------------------------------------------------------


def test_the_guide_and_env_example_name_its_port_and_a_target_of_the_makefile() -> None:
    """The two lines of `WHATSAPP_API_URL`, for `make up` and for `make dev`, at the
    module's port; and the target that runs it."""
    guide = (ROOT / "docs" / "guides" / "whatsapp.md").read_text()
    example = (ROOT / ".env.example").read_text()
    makefile = (ROOT / "Makefile").read_text()
    address = r"WHATSAPP_API_URL=http://(host\.docker\.internal|127\.0\.0\.1):([0-9]+)"
    found = re.findall(address, guide)
    [recipe] = re.findall(r"^whatsapp-stand-in:.*\n\t(.+)$", makefile, re.M)

    assert {host for host, _ in found} == {"host.docker.internal", "127.0.0.1"}
    assert {port for _, port in found} == {str(PORT)}
    assert re.findall(address, example) == [("host.docker.internal", str(PORT))]
    assert set(re.findall(r"make (whatsapp-[a-z-]+)", guide)) == {"whatsapp-stand-in"}
    assert "uv run python scripts/whatsapp_stand_in.py $(args)" in recipe
