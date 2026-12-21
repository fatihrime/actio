"""A stand-in for Meta on this machine, to try the WhatsApp channel of a running stack
without Meta: `make whatsapp-stand-in` (ADR 0083, revision "the Graph API's address is a
setting").

A person types a line; the stand-in delivers it to the stack's webhook as a text from a
made-up person, signed as Meta signs a delivery; and it takes the texts and read
receipts the API then sends the number, and prints them. It asks nothing of Meta. It is
Meta's side, written apart from the product: it imports nothing of Actio, and makes its
own signature and its own JSON. Its tests hold the two to each other.

What it reads, from the environment alone (`make whatsapp-stand-in` adds what .env
holds, the shell's own values first): WHATSAPP_APP_SECRET, the key it signs with;
WHATSAPP_PHONE_NUMBER_ID, the number it stands for; WHATSAPP_VERIFY_TOKEN, for Meta's
verification of the webhook's address; WHATSAPP_API_URL, for the guard below; and
ACTIO_HTTP_PORT, for the default webhook. Never the access token. One of the first three
unset or blank is one line that names those missing, never a value, and status 2.

The guard, before it listens or asks anything: it starts only where WHATSAPP_API_URL
names its own port. Without that setting the stack answers the made-up person through
Meta, with the access token .env holds, which may be a real number's: a send to Meta
that must never happen. The host isn't compared: the API's container reaches this
machine as host.docker.internal under `make up`, and a native API as 127.0.0.1 under
`make dev`. It is the environment's setting that is read, .env's, not the running
stack's: a stack that wasn't started again since the line was put there still answers
through Meta, which nothing here can see, and the line at the start says so.

At its start it listens, then asks the webhook Meta's verification, with a challenge it
makes up, and says what came of it in one line: it goes on only where the webhook
answered 200 with the challenge, the channel on there, and ends with status 1 otherwise.

A line typed is one delivery of one text, in the form Meta delivered three on
2026-12-20: its body JSON with every character outside ASCII escaped as `\\uXXXX`, as
Meta's documentation says a payload is, signed with the app's secret in both of the
headers Meta sends, SHA-256's and SHA-1's. A blank line delivers nothing. What the
webhook answers is said only where it isn't 200, and the stand-in goes on.

What it takes is the number's messages, `POST /{version}/{its number's id}/messages`
with a bearer's token that isn't empty, a JSON object of BODY_AT_MOST bytes at the most:
a text, printed as it was sent, nothing drawn or cut, and only a control character
written as its code (`shown`), and answered in the form Meta's documentation gives, of
which the 200 and its contact's two members were seen on 2026-12-20; and a read receipt,
one line, answered as Meta's documentation says. Anything else is refused as Meta refuses
it, with one line. It sends no status, no picture and no group's message, and checks no
token's worth.

It never prints the token it was sent, the app's secret or the verify token, in any line.
The end of its input (Ctrl-D, or a pipe that closes) delivers no more and leaves it
printing what arrives; Ctrl-C ends it.

Exit status: 0 once it was ended, 1 when the webhook's verification didn't pass or the
port can't be listened on, 2 for a setting missing, the guard, and arguments that can't
be read.

Usage: whatsapp_stand_in.py [--port PORT] [--host HOST] [--webhook URL] [--from NUMBER]
"""

import argparse
import hashlib
import hmac
import http.server
import json
import os
import re
import secrets
import string
import sys
import threading
import time
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, TextIO, cast
from urllib.parse import urlsplit

import httpx2

PORT = 8098
"""The port it listens on unless told otherwise, the one WHATSAPP_API_URL names."""

HOST = "127.0.0.1"
"""Where it listens unless told otherwise: whoever reaches the port reads the replies."""

PERSON = "15550142273"
"""The made-up person who writes unless told otherwise, of the numbers kept for
fiction."""

WEBHOOK_PATH = "/api/channels/whatsapp/webhook"
"""The webhook's path under the stack's address."""

STACK_PORT = "8080"
"""The stack's port where ACTIO_HTTP_PORT names none, as compose.yaml has it."""

BODY_AT_MOST = 1_000_000
"""The largest body of the API's that is read, in bytes: a text is 4,096 characters at
the most."""

ASKED_WITHIN_S = 10.0
"""How long the webhook is given to answer a verification or a delivery, whole."""

CONNECTED_WITHIN_S = 5.0
"""How long the connection to the webhook is given to be taken."""

REQUIRED = ("WHATSAPP_APP_SECRET", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_VERIFY_TOKEN")
"""The settings it can't stand in for Meta without, by their names in .env."""

ADDRESS = "WHATSAPP_API_URL"
"""The setting that sends the stack's texts here in the place of Meta's, by its name in
.env."""

SIGNATURE = "X-Hub-Signature-256"
"""The header of a delivery's signature: `sha256=` and the HMAC-SHA256 of its body, in
hexadecimal digits, as Meta wrote it in each delivery seen on 2026-12-20."""

OLD_SIGNATURE = "X-Hub-Signature"
"""The header Meta sends beside it, `sha1=` and the HMAC-SHA1 of the same body, as seen on
2026-12-20, which the product doesn't read."""

USER_AGENT = "facebookexternalua"
"""Who Meta's deliveries said they came from, as seen on 2026-12-20."""

NAME = "Mira Standin"
"""The made-up person's name, as Meta names a person in a delivery."""

ACCOUNT = "1055501000000001"
"""The WhatsApp Business account a delivery is of, made up: 16 digits, as seen."""

DISPLAYED = "15550100001"
"""The number as a delivery displays it, made up: 11 digits, as seen."""

MESSAGE_ID_LENGTH = 62
"""A message's id, in characters, `wamid.` among them, as seen on 2026-12-20."""

CHARACTERS = string.ascii_letters + string.digits
"""What a made-up id is made of."""

type MadeUp = Callable[[int], str]
"""What makes up so many characters of an id: the tests' own makes the same each run."""


def made_up(length: int) -> str:
    """`length` characters of `CHARACTERS`, chosen at random."""
    return "".join(secrets.choice(CHARACTERS) for _ in range(length))


class Lines:
    """What the stand-in prints, a block at a time and whole, from any thread: what the
    stack sends comes while a person types."""

    def __init__(self, out: TextIO) -> None:
        self._out = out
        self._lock = threading.Lock()

    def __call__(self, text: str) -> None:
        with self._lock:
            self._out.write(f"{text}\n")
            self._out.flush()


# --- What it delivers -----------------------------------------------------------------


def user_id_of(person: str) -> str:
    """The made-up person's business-scoped user id, of the form seen on 2026-12-20, two
    capitals, a period and 16 digits: made of their number, so that each person has their
    own."""
    return f"US.{person.zfill(16)}"


def delivery_of(
    text: str, *, person: str, number: str, now: Callable[[], float], made_up: MadeUp
) -> bytes:
    """The body of Meta's delivery of `text`, written by `person` to the number `number`,
    in the form Meta delivered three on 2026-12-20, each with both of the person's ids and
    their name: JSON with every character outside ASCII escaped, as Meta's documentation
    of 2026-12-18 says a payload is."""
    user_id = user_id_of(person)
    message = {
        "from": person,
        "from_user_id": user_id,
        "id": "wamid." + made_up(MESSAGE_ID_LENGTH - len("wamid.")),
        "timestamp": str(int(now())),
        "text": {"body": text},
        "type": "text",
    }
    value = {
        "messaging_product": "whatsapp",
        "metadata": {"display_phone_number": DISPLAYED, "phone_number_id": number},
        "contacts": [{"profile": {"name": NAME}, "wa_id": person, "user_id": user_id}],
        "messages": [message],
    }
    payload = {
        "object": "whatsapp_business_account",
        "entry": [{"id": ACCOUNT, "changes": [{"value": value, "field": "messages"}]}],
    }
    return json.dumps(payload, ensure_ascii=True).encode("ascii")


def headers_of(body: bytes, secret: str) -> dict[str, str]:
    """The headers a delivery of `body` is sent with, signed with the app's `secret` as
    Meta signs one: both signatures, of the bytes as they are sent."""
    key = secret.encode("utf-8", "surrogatepass")
    return {
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
        SIGNATURE: "sha256=" + hmac.new(key, body, hashlib.sha256).hexdigest(),
        OLD_SIGNATURE: "sha1=" + hmac.new(key, body, hashlib.sha1).hexdigest(),
    }


def verified(client: httpx2.Client, webhook: str, verify_token: str, challenge: str) -> str | None:
    """What came of Meta's verification of the webhook's address, asked with
    `verify_token` and `challenge`: `None` where the webhook answered 200 with the
    challenge, the channel on there, and else the line that says why it didn't pass. As
    Meta's own verification was answered on 2026-12-20."""
    asked = {"hub.mode": "subscribe", "hub.verify_token": verify_token, "hub.challenge": challenge}
    try:
        response = client.get(webhook, params=asked)
    except httpx2.TimeoutException:
        return (
            f"The webhook didn't answer Meta's verification within {ASKED_WITHIN_S:g} s: is"
            " the stack running at that address?"
        )
    # Its kind alone, never its text, which may hold the address with the verify token.
    except httpx2.TransportError:
        return f"Nothing answered at {webhook}: is the stack running at that address?"
    if response.status_code == 200 and response.text == challenge:
        return None
    if response.status_code == 404:
        return (
            "The webhook answered 404: the WhatsApp channel is off there. Put its four"
            " settings in .env, and start the stack again."
        )
    if response.status_code == 403:
        return (
            "The webhook refused Meta's verification (403): WHATSAPP_VERIFY_TOKEN isn't the"
            " stack's. Was the stack started again since .env changed?"
        )
    if response.status_code == 200:
        return (
            "The webhook answered Meta's verification 200, but not with its challenge: is"
            " that address the stack's webhook?"
        )
    return f"The webhook answered Meta's verification {response.status_code}."


def delivered(client: httpx2.Client, webhook: str, body: bytes, secret: str) -> str | None:
    """Deliver `body` to the webhook, signed with the app's `secret`: `None` where it was
    answered 200, and else the line that says what it was answered."""
    try:
        response = client.post(webhook, content=body, headers=headers_of(body, secret))
    except httpx2.TimeoutException:
        return f"The webhook didn't answer the delivery within {ASKED_WITHIN_S:g} s."
    except httpx2.TransportError:
        return "Nothing answered at the webhook: is the stack still running?"
    if response.status_code == 200:
        return None
    if response.status_code == 403:
        return (
            "The webhook refused the delivery (403): its signature didn't fit. Is"
            " WHATSAPP_APP_SECRET the stack's?"
        )
    if response.status_code == 503:
        return "The webhook can't take the delivery in for now (503): type it again in a moment."
    return f"The webhook answered the delivery {response.status_code}."


# --- What it takes --------------------------------------------------------------------

_MESSAGES = re.compile(r"/v[0-9]{1,3}\.[0-9]{1,3}/([^/?#]+)/messages")
"""The path of a number's messages, of any version of the Graph API, with the number's id."""

_LENGTH = re.compile(r"[0-9]{1,9}")
"""A body's length, as a header says it."""


def shown(text: str, *, kept: str = "\n\t") -> str:
    """`text` as it is printed: as it was sent, but that each control character, those in
    `kept` apart, a line break and a tab, is written as its code, `\\x1b`. What a model
    wrote is printed in a terminal, which an escape sequence would steer."""
    return "".join(
        character
        if character in kept or unicodedata.category(character) != "Cc"
        else f"\\x{ord(character):02x}"
        for character in text
    )


def _out_of_reach(made_up: MadeUp) -> dict[str, Any]:
    """Meta's answer for a call with no token, or for a number's id it doesn't know: 400,
    its type, code and subcode as Meta answered one on 2026-12-18. The message is not the
    one seen, which quoted the id that was asked."""
    return {
        "error": {
            "message": "Unsupported post request. Object does not exist, cannot be loaded due"
            " to missing permissions, or does not support this operation.",
            "type": "GraphMethodException",
            "code": 100,
            "error_subcode": 33,
            "fbtrace_id": made_up(27),
        }
    }


def _refused(made_up: MadeUp) -> dict[str, Any]:
    """Meta's answer for a parameter refused, as read in its documentation on 2026-12-18:
    400."""
    return {
        "error": {
            "message": "(#100) Invalid parameter",
            "type": "OAuthException",
            "code": 100,
            "fbtrace_id": made_up(27),
        }
    }


@dataclass(frozen=True)
class Taken:
    """What a request of the API's is answered, and what is printed of it."""

    status: int
    answer: dict[str, Any]
    said: str


def taken(
    method: str,
    path: str,
    authorization: str | None,
    body: bytes | None,
    *,
    number: str,
    person: str,
    made_up: MadeUp,
) -> Taken:
    """What a request is answered, and the line it is printed as: of the number's
    messages, `POST` at `path` with a bearer's token in `authorization`, a text or a read
    receipt in `body`, its bytes or `None` where they weren't read. The token is never
    said."""
    found = _MESSAGES.fullmatch(urlsplit(path).path)
    if method != "POST" or found is None:
        return Taken(
            400, _out_of_reach(made_up), "-- Refused a request of another path or method (400)."
        )
    if found[1] != number:
        return Taken(400, _out_of_reach(made_up), "-- Refused a call for another number (400).")
    scheme, _, token = (authorization or "").partition(" ")
    if scheme != "Bearer" or not token.strip():
        return Taken(400, _out_of_reach(made_up), "-- Refused a call without a token (400).")
    if body is None:
        return Taken(
            400, _refused(made_up), "-- Refused a body without its length, or too long (400)."
        )
    try:
        asked = json.loads(body)
    except (ValueError, RecursionError):
        asked = None
    if not isinstance(asked, dict):
        return Taken(400, _refused(made_up), "-- Refused a call that isn't a JSON object (400).")
    content = asked.get("text")
    words = content.get("body") if isinstance(content, dict) else None
    to, recipient = asked.get("to"), asked.get("recipient")
    if asked.get("type") == "text" and isinstance(words, str):
        if isinstance(to, str):
            contact = {"input": to, "wa_id": to}
        elif isinstance(recipient, str):
            # As read: a send to a user id names it so, and has no `wa_id`.
            contact = {"input": recipient, "user_id": recipient}
        else:
            return Taken(400, _refused(made_up), "-- Refused a text to nobody (400).")
        whom = contact["input"]
        heading = (
            "-- A text:"
            if whom in (person, user_id_of(person))
            else f"-- A text to {shown(whom, kept='')}:"
        )
        sent = {
            "messaging_product": "whatsapp",
            "contacts": [contact],
            "messages": [{"id": "wamid." + made_up(MESSAGE_ID_LENGTH - len("wamid."))}],
        }
        return Taken(200, sent, f"{heading}\n{shown(words)}")
    if asked.get("status") == "read" and isinstance(asked.get("message_id"), str):
        typing = ", and an answer is being written" if "typing_indicator" in asked else ""
        return Taken(200, {"success": True}, f"-- The message was read{typing}.")
    return Taken(
        400, _refused(made_up), "-- Refused a call that is neither a text nor a receipt (400)."
    )


class Meta(http.server.ThreadingHTTPServer):
    """The number's messages, as Meta's Cloud API takes them, listening at `address`: what
    the API sends is printed by `say` and answered as Meta answers (`taken`)."""

    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        *,
        number: str,
        person: str,
        say: Callable[[str], None],
        made_up: MadeUp,
    ) -> None:
        super().__init__(address, _Handler)
        self.number = number
        self.person = person
        self.say = say
        self.made_up = made_up


class _Handler(http.server.BaseHTTPRequestHandler):
    """One request of the API's, answered and said; any method is answered."""

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - the base's name
        """Nothing: the stand-in's own lines say what it took."""

    def _answer(self) -> None:
        meta = cast(Meta, self.server)
        found = taken(
            self.command,
            self.path,
            self.headers.get("Authorization"),
            self._body() if self.command == "POST" else b"",
            number=meta.number,
            person=meta.person,
            made_up=meta.made_up,
        )
        meta.say(found.said)
        content = json.dumps(found.answer).encode()
        self.send_response(found.status)
        self.send_header("Content-Type", "application/json; charset=UTF-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def _body(self) -> bytes | None:
        """The request's body, by the length it says, where that is `BODY_AT_MOST` bytes at
        the most: `None` otherwise, read no further. The connection is closed after each
        answer."""
        length = self.headers.get("Content-Length")
        if length is None or _LENGTH.fullmatch(length) is None or int(length) > BODY_AT_MOST:
            return None
        return self.rfile.read(int(length))

    def do_POST(self) -> None:
        self._answer()

    def do_GET(self) -> None:
        self._answer()

    def do_PUT(self) -> None:
        self._answer()

    def do_PATCH(self) -> None:
        self._answer()

    def do_DELETE(self) -> None:
        self._answer()

    def do_OPTIONS(self) -> None:
        self._answer()

    def do_HEAD(self) -> None:
        self._answer()


# --- The run --------------------------------------------------------------------------


@dataclass(frozen=True)
class Options:
    """What the command line asks."""

    port: int
    host: str
    webhook: str
    person: str


def port_number(given: str) -> int:
    """A port to listen on: 0 lets the system choose one."""
    if not re.fullmatch(r"[0-9]{1,5}", given) or int(given) > 65535:
        raise argparse.ArgumentTypeError(f"{given!r} is no port: 0 to 65535")
    return int(given)


def webhook_address(given: str) -> str:
    """The webhook's address, at `http://` or `https://`."""
    parts = urlsplit(given)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise argparse.ArgumentTypeError(f"{given!r} is no address of a webhook: http://…")
    return given


def phone_number(given: str) -> str:
    """A made-up person's phone number: digits, 15 at the most."""
    if not re.fullmatch(r"[0-9]{1,15}", given):
        raise argparse.ArgumentTypeError(f"{given!r} is no phone number: 1 to 15 digits")
    return given


def chosen(arguments: Sequence[str], environ: Mapping[str, str]) -> Options:
    """What the arguments ask. argparse ends the process with status 2 for arguments it
    can't read."""
    stack = environ.get("ACTIO_HTTP_PORT", "").strip() or STACK_PORT
    parser = argparse.ArgumentParser(
        prog="whatsapp_stand_in.py",
        description=(
            "Stands in for Meta's WhatsApp Cloud API on this machine, to try the WhatsApp\n"
            "channel of a running stack without Meta: it asks nothing of Meta. A line typed\n"
            "is delivered to the stack's webhook as a text from a made-up person, signed\n"
            "with WHATSAPP_APP_SECRET as Meta signs a delivery; the texts and read receipts\n"
            "the API then sends the number come here in the place of Meta, and are printed."
        ),
        epilog=(
            "It reads WHATSAPP_APP_SECRET, WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_VERIFY_TOKEN\n"
            f"and {ADDRESS} from the environment, to which make whatsapp-stand-in adds\n"
            "what .env holds, and never the access token. It starts only where\n"
            f"{ADDRESS} names its port: without that, the stack would answer through\n"
            "Meta, with the access token in .env. For make up and make dev, in .env:\n"
            f"  {ADDRESS}=http://host.docker.internal:{PORT}\n"
            f"  {ADDRESS}=http://127.0.0.1:{PORT}\n\n"
            "examples:\n"
            "  make whatsapp-stand-in\n"
            '  make whatsapp-stand-in args="--from 15550142274"\n\n'
            "Ctrl-D ends the typing, and leaves what arrives printed; Ctrl-C ends it.\n"
            "Exit status: 0 once ended, 1 when the webhook's verification didn't pass or\n"
            "the port can't be listened on, 2 for a setting missing, for that address, and\n"
            "for arguments that can't be read."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--port",
        type=port_number,
        default=PORT,
        help=f"the port to listen on, the one {ADDRESS} names (default {PORT})",
    )
    parser.add_argument(
        "--host",
        default=HOST,
        help=f"where to listen: whoever reaches the port reads the replies (default {HOST})",
    )
    parser.add_argument(
        "--webhook",
        type=webhook_address,
        default=f"http://127.0.0.1:{stack}{WEBHOOK_PATH}",
        metavar="URL",
        help="the stack's webhook (default by ACTIO_HTTP_PORT, or else 8080)",
    )
    parser.add_argument(
        "--from",
        dest="person",
        type=phone_number,
        default=PERSON,
        metavar="NUMBER",
        help=f"the made-up person who writes, a second one a second chat (default {PERSON})",
    )
    parsed = parser.parse_args(arguments)
    return Options(port=parsed.port, host=parsed.host, webhook=parsed.webhook, person=parsed.person)


def missing(environ: Mapping[str, str]) -> list[str]:
    """The settings of `REQUIRED` that `environ` has unset or blank."""
    return [name for name in REQUIRED if not environ.get(name, "").strip()]


def port_of(address: str) -> int | None:
    """The port `address` names, or else its scheme's: `None` where it names none that
    can be read."""
    try:
        parts = urlsplit(address.strip())
        port = parts.port
    except ValueError:
        return None
    return port if port is not None else {"http": 80, "https": 443}.get(parts.scheme)


def unguarded(environ: Mapping[str, str], port: int) -> str | None:
    """Why the stand-in may not start, by `ADDRESS` in `environ`: the line that says it,
    or `None` where that names its `port`."""
    address = environ.get(ADDRESS, "")
    if not address.strip():
        why = (
            f"{ADDRESS} is unset: without it the stack answers through Meta, with the access"
            " token in .env."
        )
    elif port_of(address) != port:
        why = (
            f"{ADDRESS} names another port than this stand-in's, {port}: what the stack"
            " sends wouldn't come here."
        )
    else:
        return None
    return (
        f"{why} Put {ADDRESS}=http://host.docker.internal:{port} in .env for make up, or"
        f" {ADDRESS}=http://127.0.0.1:{port} for make dev, and start the stack again."
    )


def _forever() -> None:
    """Wait until Ctrl-C."""
    threading.Event().wait()


def _nothing(_address: tuple[str, int]) -> None:
    """Hear nothing of where it listens."""


def run(
    arguments: Sequence[str],
    environ: Mapping[str, str],
    lines: Iterable[str],
    out: TextIO,
    *,
    transport: httpx2.BaseTransport | None = None,
    now: Callable[[], float] = time.time,
    made_up: MadeUp = made_up,
    listening: Callable[[tuple[str, int]], None] = _nothing,
    wait: Callable[[], None] = _forever,
) -> int:
    """Stand in for Meta, with the settings in `environ`: deliver each of `lines`, typed,
    to the webhook, print what the API sends to `out`, and return the exit status. The
    webhook is asked through `transport`, or over the network where it is `None`; the
    time is read from `now`, and ids made up by `made_up`. `listening` is told the address
    listened at, and `wait` is what is done once the lines are over, until Ctrl-C."""
    options = chosen(arguments, environ)
    say = Lines(out)
    absent = missing(environ)
    if absent:
        say(f"Set these in .env, made up as docs/guides/whatsapp.md says: {', '.join(absent)}")
        return 2
    refusal = unguarded(environ, options.port)
    if refusal is not None:
        say(refusal)
        return 2
    secret, verify_token = environ["WHATSAPP_APP_SECRET"], environ["WHATSAPP_VERIFY_TOKEN"]
    number = environ["WHATSAPP_PHONE_NUMBER_ID"].strip()
    try:
        meta = Meta(
            (options.host, options.port),
            number=number,
            person=options.person,
            say=say,
            made_up=made_up,
        )
    except OSError as error:
        say(f"Can't listen on {options.host}:{options.port}: {error.strerror or 'refused'}.")
        return 1
    serving = threading.Thread(
        target=meta.serve_forever, kwargs={"poll_interval": 0.05}, name="meta", daemon=True
    )
    serving.start()
    host, port = options.host, meta.server_port
    try:
        listening((host, port))
        say(
            f"Meta's stand-in listens on {host}:{port}, as the number whose id is {number};"
            f" you write as {options.person}."
        )
        timeout = httpx2.Timeout(ASKED_WITHIN_S, connect=CONNECTED_WITHIN_S)
        with httpx2.Client(
            transport=transport, timeout=timeout, follow_redirects=False, trust_env=False
        ) as client:
            failed = verified(client, options.webhook, verify_token, made_up(16))
            if failed is not None:
                say(failed)
                return 1
            say(
                "The webhook answered Meta's verification: the WhatsApp channel is on. If the"
                f" stack wasn't started again since {ADDRESS} was put in .env, it still"
                " answers through Meta: its log says at its start when the address is set."
                " Type a message and press Enter; Ctrl-D ends the typing, and Ctrl-C ends"
                " this."
            )
            for line in lines:
                text = line.removesuffix("\n").removesuffix("\r")
                if not text.strip():
                    continue
                body = delivery_of(
                    text, person=options.person, number=number, now=now, made_up=made_up
                )
                answered = delivered(client, options.webhook, body, secret)
                if answered is not None:
                    say(answered)
        say(
            "The typing ended: nothing more is delivered, and what the stack sends is still"
            " printed. Ctrl-C ends this."
        )
        wait()
    except KeyboardInterrupt:
        say("Ended.")
    finally:
        meta.shutdown()
        meta.server_close()
        serving.join(timeout=ASKED_WITHIN_S)
    return 0


def main(arguments: Sequence[str]) -> int:
    return run(arguments, os.environ, sys.stdin, sys.stdout)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
