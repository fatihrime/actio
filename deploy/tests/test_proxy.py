"""What the proxy does, run alone in its own pinned image with the repository's Caddyfile:
beside `test_compose_policy.py`, which holds the config's text, what it answers.

Its two upstreams are one address: its own health listener, which answers every request
passed on to it 200 `ok`, as a server that is there would, or a port where nothing
listens, as for a server that is away. Each request is sent with its path as it is
written, by `http.client`, which tidies no path: the proxy is held to what it does with
a path that has dots, a doubled slash or an escape, which a client that tidied it would
never send. A body over its bound is refused by the length its request's head says, before
any of it is read: so where a refusal is expected the head alone is sent (`refused`),
and nothing rests on how much of a body the sockets on the way hold while nobody reads
it. Where the same body is passed on, it is sent whole: with none of it sent, or its
first part alone, such a request wasn't answered within 5 seconds, and sent whole it
was answered at once, 300 times of 300 on either path. One sent in chunks is refused
only once its upstream reads it, which the health listener never does: so a body sent
in chunks goes to a proxy whose upstream is a server that reads every body whole
(`reading`), a second Caddy in the proxy's container, of the test's own (`READER`).

The forms of the proxy's own errors on the API's routes: a body too large and a server
that is away, each in Anthropic's form on the developer gateway's messages' paths, in
OpenAI's on its other paths, told as the API tells them, and as a problem document on the
API's other routes (ADR 0034, revision of 2026-12-03; ADR 0043). And the three bounds of a
body: a document's upload, 10 MB at its path alone, refused in the API's own words for
it, which every other spelling of that path doesn't share (ADR 0055); 2 MB where the API
takes long ones, and 32 KB everywhere else (ADR 0023, revision of 2026-12-24). And the
address the API is told a client by, with and without another proxy in front (ADR 0011,
revision of 2026-12-24). And a request that is slow to arrive, which is cut off, where an
answer that takes as long isn't, by a proxy whose time limits are short ones
(`impatient`; ADR 0005, revision of 2026-12-24)."""

import contextlib
import http.client
import json
import re
import socket
import time
from collections.abc import Iterator
from dataclasses import dataclass
from ipaddress import ip_address
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest

from actio.api import documents, problems, whatsapp
from actio.knowledge.documents import MAX_BYTES

ROOT = Path(__file__).resolve().parents[2]
CADDYFILE = ROOT / "deploy" / "caddy" / "Caddyfile"
THERE = "127.0.0.1:2020"
"""The proxy's own health listener, in its container: a server that answers every request
200 `ok`, without reading its body."""
AWAY = "127.0.0.1:9"
"""A port in the proxy's container where nothing listens: a server that is away."""
PATIENCE_S = 10.0
"""How long a request is given. The proxy answers in milliseconds; this only keeps a
broken one from hanging the run."""
TOO_LARGE = b"a" * 2_200_000
"""A body over the 2 MB the proxy lets through to the API where it takes long ones, which
Caddy counts as two million bytes."""

JSON = "application/json"
PROBLEM = problems.MEDIA_TYPE
TOO_LARGE_ON_THE_GATEWAY = {
    "error": {
        "message": "This is too much to send at once: Actio takes at most 2 MB in one request.",
        "type": "invalid_request_error",
        "param": None,
        "code": None,
    }
}
TOO_LARGE_A_QUESTION = {
    "type": "about:blank",
    "title": "Content Too Large",
    "status": 413,
    "detail": (
        "This is too much to send at once: Actio takes at most 2 MB in one request."
        " Shorten the message, and send it again."
    ),
}
"""Where the API takes long bodies beside the gateway: a question's path, and the WhatsApp
webhook's."""
TOO_LARGE_ELSEWHERE = {
    "type": "about:blank",
    "title": "Content Too Large",
    "status": 413,
    "detail": "This is too much to send at once: Actio takes at most 32 KB in this request.",
}
AWAY_ON_THE_GATEWAY = {
    "error": {
        "message": "The server isn't answering right now. Try again in a moment.",
        "type": "server_error",
        "param": None,
        "code": None,
    }
}
AWAY_ELSEWHERE = {
    "type": "about:blank",
    "title": "Bad Gateway",
    "status": 502,
    "detail": "The server isn't answering right now. Try again in a moment.",
}
TOO_LARGE_ON_THE_MESSAGES = (
    b'{"type":"error","error":{"type":"request_too_large","message":"This is too much to send'
    b' at once: Actio takes at most 2 MB in one request."}}'
)
"""On the gateway's messages' paths, Anthropic's error, by its text."""
AWAY_ON_THE_MESSAGES = (
    b'{"type":"error","error":{"type":"api_error","message":"The server isn\'t answering right'
    b' now. Try again in a moment."}}'
)
LATE_ON_THE_GATEWAY = {
    "error": {
        "message": "This request took too long to arrive. Send it again.",
        "type": "server_error",
        "param": None,
        "code": None,
    }
}
LATE_ELSEWHERE = {
    "type": "about:blank",
    "title": "Gateway Timeout",
    "status": 504,
    "detail": "This request took too long to arrive. Send it again.",
}
LATE_ON_THE_MESSAGES = (
    b'{"type":"error","error":{"type":"timeout_error","message":"This request took too long'
    b' to arrive. Send it again."}}'
)

TO_THE_API = [
    "/v1/x",
    "/api/x",
    "/V1/x",
    "//v1/x",
    "/v1//x",
    "/%761/x",
    "/v1%2Fx",
    "/x/../v1/x",
    "/v1/../api/x",
    "/./v1/x",
    "/api/../v1/x",
    "/v1/",
    "/v1/x?a=/v1/",
    "/API/x",
    "/v1/%00",
    # The gateway's messages' paths, and paths that look like them.
    "/v1/messages",
    "/v1/messages/",
    "/v1/messages/count_tokens",
    "/v1/messages/count_tokens?a=/v1/models",
    "/v1/messagesx",
    "/v1/Messages/count_tokens",
    "/V1/messages",
    "/v1//messages",
    "//v1/messages",
    "/v1/%6Dessages/count_tokens",
    "/v1/messages%2Fcount_tokens",
    "/v1%2Fmessages",
    "/x/../v1/messages",
    "/v1/messages/../models",
    "/v1/models/../messages",
    # Paths that look like a document's upload, a question's or the WhatsApp webhook's, and
    # aren't one as the API's server hands them to the app: each takes a short body.
    "/api/documents/",
    "/API/documents",
    "/api//documents",
    "/api/x/../documents",
    "/api/documents/abc",
    "/api/documents%2F",
    "/api/conversations/abc/turns/",
    "/API/conversations/abc/turns",
    "/api//conversations/abc/turns",
    "/api/conversations//turns",
    "/api/conversations/abc/def/turns",
    "/api/conversations/abc%2Fdef/turns",
    "/api/conversations/abc/turns/def/stream",
    "/api/channels/whatsapp/webhook/",
    "/api/channels/WhatsApp/webhook",
]
"""Paths, some of them odd, that the proxy sends to the API: the matcher that sends
`/api/*` and `/v1/*` there is Caddy's path matcher, which ignores the letters' case,
merges doubled slashes and resolves dots before it matches. None takes a long body but the
gateway's."""
TO_THE_WEB_APP = [
    "/v10/x",
    "/v1",
    # The API's own counts, which the proxy never hands out (ADR 0051), as a client may
    # spell the path.
    "/metrics",
    "/Metrics",
    "//metrics",
    "/metrics/",
    "/%6Detrics",
    "/api/../metrics",
    "/v1/../metrics",
]
"""Paths beside the API's that look like its own, and the API's counts at `/metrics`,
which are read at its own port: the web app's."""

REFUSED_IN: dict[str, tuple[str, Any]] = {
    "messages": (JSON, TOO_LARGE_ON_THE_MESSAGES),
    "gateway": (JSON, TOO_LARGE_ON_THE_GATEWAY),
    "elsewhere": (PROBLEM, TOO_LARGE_ELSEWHERE),
}
"""The proxy's refusal of a body too large at `TO_THE_API`, in each form: its type, and its
body, as text on the messages' paths and as JSON on the others."""
AWAY_IN: dict[str, tuple[str, Any]] = {
    "messages": (JSON, AWAY_ON_THE_MESSAGES),
    "gateway": (JSON, AWAY_ON_THE_GATEWAY),
    "elsewhere": (PROBLEM, AWAY_ELSEWHERE),
}
"""The proxy's own 502 on the API's routes, in each form, as `REFUSED_IN` has its 413."""
LATE_IN: dict[str, tuple[str, Any]] = {
    "messages": (JSON, LATE_ON_THE_MESSAGES),
    "gateway": (JSON, LATE_ON_THE_GATEWAY),
    "elsewhere": (PROBLEM, LATE_ELSEWHERE),
}
"""The proxy's own 504 on the API's routes, in each form, as `REFUSED_IN` has its 413."""

TOO_LARGE_A_DOCUMENT = {
    "type": "about:blank",
    "title": "Content Too Large",
    "status": 413,
    "detail": documents.TOO_LARGE,
}
"""The proxy's refusal of a document over its bound, at the upload's path: the API's own
words for it, as a problem document."""
UPLOADS = [documents.PATH, "/api/%64ocuments", f"{documents.PATH}?a=/api/other"]
"""The upload's path, as a client may write it, a query after it among them, which no
upload sends: each is the route's own path once the API's server hands it to the app."""
SOME_MB = 3_000_000
"""More than every other path takes, less than a document may be."""
LONG: dict[str, tuple[str, Any]] = {
    "/api/conversations/abc/turns": (PROBLEM, TOO_LARGE_A_QUESTION),
    "/api/conversations/a%62c/%74urns?a=/api/other": (PROBLEM, TOO_LARGE_A_QUESTION),
    whatsapp.PATH: (PROBLEM, TOO_LARGE_A_QUESTION),
    "/v1/chat/completions": (JSON, TOO_LARGE_ON_THE_GATEWAY),
    "/v1/messages": (JSON, TOO_LARGE_ON_THE_MESSAGES),
}
"""Paths where the API takes long bodies, 2 MB, and the refusal of a longer one there."""
SHORT = 32_000
"""What every other path of the API's takes, in bytes: 32 KB, as Caddy counts them."""

READER = """\
{
	admin off
	auto_https off
}

http://127.0.0.1:9000 {
	bind 127.0.0.1
	header Was-Told "{header.X-Forwarded-For}"
	handle /api/lasting {
		reverse_proxy 127.0.0.1:9001 {
			flush_interval -1
		}
	}
	@read expression `{http.request.body}.size() >= 0`
	respond @read "read" 200
}
"""
"""A server of the test's own, run in the proxy's container beside the proxy, that reads
every body it is sent whole, by the placeholder of a request's body, and answers 200
`read`: in the API's place, where a body sent in chunks has to be read for the proxy to
count it. Its answer's `Was-Told` is the `X-Forwarded-For` the proxy sent it. At
`/api/lasting` it passes on the answer of `LASTING`."""
READING = "127.0.0.1:9000"
LASTING = r"""
while read -r line && [ "${line%?}" ]; do
	case $line in Content-Length:*) length=$(echo "${line#*: }" | tr -d '\r') ;; esac
done
head -c "${length:-0}" > /dev/null
printf 'HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n'
for n in 1 2 3 4 5; do printf 'data: %s\n\n' "$n"; sleep 0.5; done
"""
"""What answers one connection behind `READER`, a shell's script run by the image's own
`nc`, since Caddy has no slow answer of its own: it reads a request to its end, and
answers it with five events, one every half second, as a turn's stream goes on after its
question was read."""
SHORTER = {"read_header 10s": "read_header 1s", "read_body 2m": "read_body 1s"}
"""The proxy's two time limits, as the Caddyfile writes them, and what a test waits for in
the place of each. `test_compose_policy.py` holds the Caddyfile to its own."""


@dataclass(frozen=True)
class Answer:
    status: int
    headers: http.client.HTTPMessage
    body: bytes


def asked(address: str, method: str, path: str, body: bytes | None = None) -> Answer:
    """What the proxy at `address` answers `method` at `path`, sent as it is written,
    with `body`, which says its length, read whole. The connection is closed however it
    ended."""
    host, port = address.rsplit(":", 1)
    connection = http.client.HTTPConnection(host, int(port), timeout=PATIENCE_S)
    try:
        connection.request(method, path, body=body)
        response = connection.getresponse()
        return Answer(response.status, response.headers, response.read())
    finally:
        connection.close()


def refused(address: str, path: str, length: int) -> Answer:
    """What the proxy at `address` answers a POST at `path` whose head says a body of
    `length` bytes, of which none is sent: the proxy refuses a body too large by its
    length, without reading it. One that it didn't refuse so would never be answered,
    and fails the test at its time limit."""
    host, port = address.rsplit(":", 1)
    connection = http.client.HTTPConnection(host, int(port), timeout=PATIENCE_S)
    try:
        connection.putrequest("POST", path)
        connection.putheader("Content-Length", str(length))
        connection.endheaders()
        response = connection.getresponse()
        return Answer(response.status, response.headers, response.read())
    finally:
        connection.close()


def in_chunks(address: str, path: str, length: int) -> Answer:
    """What the proxy at `address` answers a POST at `path` of `length` bytes, sent in
    chunks of 64 KiB, with no length said. The connection is closed however it ended."""

    def pieces() -> Iterator[bytes]:
        left = length
        while left:
            piece = min(left, 64 * 1024)
            left -= piece
            yield b"a" * piece

    host, port = address.rsplit(":", 1)
    connection = http.client.HTTPConnection(host, int(port), timeout=PATIENCE_S)
    try:
        connection.request("POST", path, body=pieces(), encode_chunked=True)
        response = connection.getresponse()
        return Answer(response.status, response.headers, response.read())
    finally:
        connection.close()


def as_the_app_reads_it(path: str) -> str:
    """A path as the API's server hands it to the app: its query left off, and
    percent-decoded, and nothing else tidied (uvicorn: `urllib.parse.unquote`)."""
    return unquote(path.partition("?")[0])


def form_of(path: str) -> str:
    """The form the API answers an error in at `path`, by its own rules, asked of the path
    as its server hands it to the app: `messages`, Anthropic's; `gateway`, OpenAI's; or
    `elsewhere`, a problem document."""
    read = as_the_app_reads_it(path)
    if problems.on_the_messages(read):
        return "messages"
    return "gateway" if problems.on_the_gateway(read) else "elsewhere"


def said_as(form: str, answer: Answer, expected: tuple[str, Any]) -> None:
    """Hold an error of the proxy's to `expected`, its type and its body: on the messages'
    paths its body's text, and on the others its JSON."""
    media_type, body = expected
    assert answer.headers["Content-Type"] == media_type
    if form == "messages":
        assert answer.body == body
    else:
        assert json.loads(answer.body) == body


def the_proxys_image() -> str:
    """The image the proxy's own is built from, with its digest: the one `FROM` line of
    its Dockerfile, never a second pin."""
    dockerfile = (ROOT / "deploy" / "caddy" / "Dockerfile").read_text()
    [image] = re.findall(r"^FROM\s+(\S+)", dockerfile, flags=re.MULTILINE)
    return str(image)


def listening(address: str) -> None:
    """Raise until the proxy at `address` answers a request, whatever it answers."""
    asked(address, "GET", "/")


def the_proxy(throwaway_container: Any, upstream: str) -> Any:
    """The proxy, its pinned image with the tree's Caddyfile mounted in the place its own
    image copies it to, both its upstreams at `upstream`: in `with`, which gives its
    address."""
    return throwaway_container(
        "The proxy",
        8080,
        "--env",
        f"ACTIO_API_UPSTREAM={upstream}",
        "--env",
        f"ACTIO_WEB_UPSTREAM={upstream}",
        "--volume",
        f"{CADDYFILE}:/etc/caddy/Caddyfile:ro",
        the_proxys_image(),
        "caddy",
        "run",
        "--config",
        "/etc/caddy/Caddyfile",
        "--adapter",
        "caddyfile",
        answers=listening,
        not_yet=(OSError, http.client.HTTPException),
    )


@pytest.fixture(scope="module")
def there(throwaway_container: Any) -> Iterator[str]:
    """The address of a proxy whose server is there."""
    with the_proxy(throwaway_container, THERE) as address:
        yield address


@pytest.fixture(scope="module")
def away(throwaway_container: Any) -> Iterator[str]:
    """The address of a proxy whose server is away."""
    with the_proxy(throwaway_container, AWAY) as address:
        yield address


def read_through(address: str) -> None:
    """Raise until the proxy at `address` passes a body on to its server that reads it,
    which takes a moment longer to start than the proxy."""
    answer = asked(address, "POST", "/api/ready", b"ready")
    if (answer.status, answer.body) != (200, b"read"):
        raise ConnectionError(f"the reader isn't there yet: {answer.status}")


def before_the_reader(throwaway_container: Any, trusted: str, caddyfile: Path = CADDYFILE) -> Any:
    """The proxy, its pinned image with the tree's Caddyfile, or the one at `caddyfile`, as
    `the_proxy` runs it, told `trusted` as `ACTIO_TRUSTED_PROXIES`, and its server,
    `READER`, with the one behind that, `LASTING`, started beside it in the same
    container: in `with`, which gives the proxy's address."""
    return throwaway_container(
        "The proxy, before a server that reads",
        8080,
        "--env",
        f"ACTIO_API_UPSTREAM={READING}",
        "--env",
        f"ACTIO_WEB_UPSTREAM={READING}",
        "--env",
        f"ACTIO_TRUSTED_PROXIES={trusted}",
        "--env",
        f"READER={READER}",
        "--env",
        f"LASTING={LASTING}",
        "--volume",
        f"{caddyfile}:/etc/caddy/Caddyfile:ro",
        the_proxys_image(),
        "sh",
        "-c",
        'printf "%s" "$READER" > /tmp/reader && printf "%s" "$LASTING" > /tmp/lasting'
        " && { nc -lk -p 9001 -e sh /tmp/lasting & }"
        " && { caddy run --config /tmp/reader --adapter caddyfile & }"
        " && exec caddy run --config /etc/caddy/Caddyfile --adapter caddyfile",
        answers=read_through,
        not_yet=(OSError, http.client.HTTPException),
    )


@pytest.fixture(scope="module")
def reading(throwaway_container: Any) -> Iterator[str]:
    """The address of a proxy whose server reads every body it is sent whole (`READER`),
    and that no proxy is named to, as `compose.yaml` runs it by default."""
    with before_the_reader(throwaway_container, trusted="") as address:
        yield address


@pytest.fixture(scope="module")
def behind_a_proxy(throwaway_container: Any) -> Iterator[str]:
    """The same, told to take the word of a proxy on this machine, `private_ranges`: which
    the tests are, asking it from outside its container."""
    with before_the_reader(throwaway_container, trusted="private_ranges") as address:
        yield address


@pytest.fixture(scope="module")
def impatient(throwaway_container: Any, tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """The address of the same proxy as `reading`, its Caddyfile the tree's but for its two
    time limits, each a short one (`SHORTER`): nobody waits two minutes in a test."""
    written = CADDYFILE.read_text()
    for limit, shorter in SHORTER.items():
        assert written.count(limit) == 1, f"the Caddyfile says {limit!r}, once"
        written = written.replace(limit, shorter)
    caddyfile = tmp_path_factory.mktemp("impatient") / "Caddyfile"
    caddyfile.write_text(written)
    with before_the_reader(throwaway_container, trusted="", caddyfile=caddyfile) as address:
        yield address


# --- A body too large -----------------------------------------------------------------


@pytest.mark.parametrize("path", TO_THE_API)
def test_a_body_too_large_is_refused_in_the_form_the_api_gives_its_path(
    there: str, path: str
) -> None:
    """Anthropic's error exactly where the API answers in Anthropic's form, and OpenAI's
    exactly where it answers in OpenAI's, by its own rules for the path it is handed
    (`problems.on_the_messages`, then `problems.on_the_gateway`), and a problem document
    everywhere else: never by how Caddy's path matcher reads a path."""
    form = form_of(path)

    answer = refused(there, path, len(TOO_LARGE))

    assert answer.status == 413
    said_as(form, answer, REFUSED_IN[form])


@pytest.mark.parametrize("path", TO_THE_WEB_APP)
def test_the_same_body_beside_the_apis_routes_is_passed_on(there: str, path: str) -> None:
    """The bounds are the API's routes' alone: the web app's are its own. Sent whole: a
    request that is passed on wasn't answered while only a part of its body had come."""
    answer = asked(there, "POST", path, TOO_LARGE)

    assert (answer.status, answer.body) == (200, b"ok")


def sent(address: str, path: str, length: int, way: str) -> Answer:
    """What the proxy at `address`, whose server reads, answers a body of `length` bytes
    at `path`, `in chunks` or with its length said."""
    if way == "in chunks":
        return in_chunks(address, path, length)
    return asked(address, "POST", path, b"a" * length)


@pytest.mark.parametrize("way", ["its length said", "in chunks"])
def test_a_path_that_takes_no_long_body_takes_32_kb_and_not_a_byte_more(
    reading: str, way: str
) -> None:
    taken = sent(reading, "/api/other", SHORT, way)
    refusal = sent(reading, "/api/other", SHORT + 1, way)

    assert (taken.status, taken.body) == (200, b"read")
    assert refusal.status == 413
    said_as("elsewhere", refusal, (PROBLEM, TOO_LARGE_ELSEWHERE))


@pytest.mark.parametrize("way", ["its length said", "in chunks"])
@pytest.mark.parametrize("path", LONG)
def test_a_question_a_delivery_and_a_gateways_request_of_1_9_mb_are_passed_on(
    reading: str, path: str, way: str
) -> None:
    answer = sent(reading, path, 1_900_000, way)

    assert (answer.status, answer.body) == (200, b"read")


@pytest.mark.parametrize("path", LONG)
def test_a_body_over_2_mb_is_refused_where_long_ones_are_taken_in_the_words_of_its_path(
    there: str, path: str
) -> None:
    answer = refused(there, path, 2_000_001)

    assert answer.status == 413
    said_as(form_of(path), answer, LONG[path])


# --- A document's upload ----------------------------------------------------------------


def test_each_spelling_of_the_upload_is_the_routes_path_as_the_api_reads_it() -> None:
    """So the tests below hold the proxy to the API's own path: the upload's spellings
    are the route's path as the app is handed them, and the odd paths above aren't."""
    assert {as_the_app_reads_it(path) for path in UPLOADS} == {documents.PATH}
    assert documents.PATH not in {as_the_app_reads_it(path) for path in TO_THE_API}


@pytest.mark.parametrize("path", UPLOADS)
def test_a_document_larger_than_2_mb_is_passed_on_at_the_uploads_path(
    reading: str, path: str
) -> None:
    """Sent whole, with its length said."""
    answer = asked(reading, "POST", path, b"a" * SOME_MB)

    assert (answer.status, answer.body) == (200, b"read")


@pytest.mark.parametrize("way", ["its length said", "in chunks"])
def test_a_document_of_exactly_the_bound_is_passed_on(reading: str, way: str) -> None:
    if way == "in chunks":
        answer = in_chunks(reading, documents.PATH, MAX_BYTES)
    else:
        answer = asked(reading, "POST", documents.PATH, b"a" * MAX_BYTES)

    assert (answer.status, answer.body) == (200, b"read")


@pytest.mark.parametrize("path", UPLOADS)
def test_a_document_a_byte_over_the_bound_is_refused_by_its_length_in_the_apis_words(
    there: str, path: str
) -> None:
    """Before any of it is read: its head alone is sent."""
    answer = refused(there, path, MAX_BYTES + 1)

    assert answer.status == 413
    said_as("elsewhere", answer, (PROBLEM, TOO_LARGE_A_DOCUMENT))


def test_a_document_a_byte_over_the_bound_sent_in_chunks_is_refused_in_the_apis_words(
    reading: str,
) -> None:
    """Once its server has read the bound, and the byte after it."""
    answer = in_chunks(reading, documents.PATH, MAX_BYTES + 1)

    assert answer.status == 413
    said_as("elsewhere", answer, (PROBLEM, TOO_LARGE_A_DOCUMENT))


@pytest.mark.parametrize(
    "path", ["/api/other", "/v1/chat/completions", "/api/documents/", "/api/documents%2F"]
)
def test_the_same_document_elsewhere_meets_the_bound_of_its_path(there: str, path: str) -> None:
    """By its length, in the form the API gives the path, and never the upload's words."""
    form = form_of(path)

    answer = refused(there, path, SOME_MB)

    assert answer.status == 413
    said_as(form, answer, REFUSED_IN[form])


def test_a_question_a_byte_over_2_mb_sent_in_chunks_is_refused(reading: str) -> None:
    answer = in_chunks(reading, "/api/conversations/abc/turns", 2_000_001)

    assert answer.status == 413
    said_as("elsewhere", answer, (PROBLEM, TOO_LARGE_A_QUESTION))


def test_a_question_of_2_mb_sent_in_chunks_is_passed_on(reading: str) -> None:
    """So the refusal above is of its one byte more."""
    answer = in_chunks(reading, "/api/conversations/abc/turns", 2_000_000)

    assert (answer.status, answer.body) == (200, b"read")


# --- A server that is away ------------------------------------------------------------


AWAY_ASKED: list[tuple[str, str, str | None]] = [
    ("GET", "/v1/models", "gateway"),
    ("POST", "/v1/chat/completions", "gateway"),
    ("POST", "/v1/messages/count_tokens", "messages"),
    ("POST", "/v1/messages", "messages"),
    ("GET", "/api/models", "elsewhere"),
    ("GET", "/V1/models", "elsewhere"),  # the API's, and not the gateway's
    ("GET", "/", None),
    ("GET", "/chat", None),
    # A page's path, by the matcher that sends the API its routes, which resolves the
    # dots, though its text starts as the gateway's paths do, and its messages' too.
    ("GET", "/v1/../chat", None),
    ("GET", "/v1/messages/../../chat", None),
]
"""Requests, and the form the proxy answers each in while its server is away (`AWAY_IN`),
or no body, on a page's path."""
SMALL = b'{"model": "standard", "messages": []}'
"""A body that the proxy passes on."""


@pytest.mark.parametrize(
    ("method", "path", "said"), AWAY_ASKED, ids=[f"{m} {p}" for m, p, _ in AWAY_ASKED]
)
def test_a_server_that_is_away_is_the_proxys_502_in_the_form_of_the_requests_surface(
    away: str, method: str, path: str, said: str | None
) -> None:
    """On the API's routes in the API's own forms, and a page's path as before, with no
    body. None says when to try again: an SDK tries a 502 twice more by itself."""
    answer = asked(away, method, path, SMALL if method == "POST" else None)

    assert answer.status == 502
    if said is None:
        assert answer.body == b""
        assert answer.headers["Content-Type"] is None
    else:
        said_as(said, answer, AWAY_IN[said])
    assert answer.headers["Retry-After"] is None
    assert answer.headers["x-should-retry"] is None


@pytest.mark.parametrize("path", TO_THE_API)
def test_a_server_that_is_away_is_answered_in_the_form_the_api_gives_its_path(
    away: str, path: str
) -> None:
    """As the refusal of a body too large is: by the API's own rules for the path it is
    handed, never by how Caddy's path matcher reads a path."""
    form = form_of(path)

    answer = asked(away, "GET", path)

    assert answer.status == 502
    said_as(form, answer, AWAY_IN[form])


def test_the_odd_paths_meet_each_of_the_apis_three_forms() -> None:
    """So the two tests above, path by path, hold the proxy to each form."""
    assert {form_of(path) for path in TO_THE_API} == {"messages", "gateway", "elsewhere"}


@pytest.mark.parametrize(
    ("method", "path"),
    [(m, p) for m, p, _ in AWAY_ASKED],
    ids=[f"{m} {p}" for m, p, _ in AWAY_ASKED],
)
def test_the_same_requests_to_a_server_that_is_there_are_passed_on(
    there: str, method: str, path: str
) -> None:
    """So the 502s above are the server's being away."""
    answer = asked(there, method, path, SMALL if method == "POST" else None)

    assert (answer.status, answer.body) == (200, b"ok")


# --- A request that is slow to arrive ---------------------------------------------------


CUT_OFF_AT = list(dict.fromkeys([*TO_THE_API, *LONG, documents.PATH]))
"""The paths the API is sent, the ones that take a long body among them, each once."""
A_PAGE = "/chat"
TIMES = 3
"""How often each is asked, since what the proxy answers is one of two."""


@pytest.fixture(scope="module")
def cut_off(impatient: str) -> dict[str, list[Answer]]:
    """What the impatient proxy answers a POST whose head says 100 bytes, of which ten
    come and no more, at each of `CUT_OFF_AT` and at a page's path, `TIMES` times. All are
    sent before the first answer is read, so that together they take the one second that a
    request has."""
    host, port = impatient.rsplit(":", 1)
    unfinished = []
    answers: dict[str, list[Answer]] = {}
    try:
        for path in [*CUT_OFF_AT, A_PAGE] * TIMES:
            connection = http.client.HTTPConnection(host, int(port), timeout=PATIENCE_S)
            unfinished.append((path, connection))
            connection.putrequest("POST", path)
            connection.putheader("Content-Length", "100")
            connection.endheaders(b"a" * 10)
        for path, connection in unfinished:
            response = connection.getresponse()
            answer = Answer(response.status, response.headers, response.read())
            answers.setdefault(path, []).append(answer)
    finally:
        for _, connection in unfinished:
            connection.close()
    return answers


@pytest.mark.parametrize("path", CUT_OFF_AT)
def test_a_body_never_finished_is_the_proxys_504_in_the_form_the_api_gives_its_path(
    cut_off: dict[str, list[Answer]], path: str
) -> None:
    """About one in four is a 499 without a word in its place, as if the client had gone:
    the proxy's to choose (the Caddyfile, at its 504)."""
    for answer in cut_off[path]:
        if answer.status == 499:
            assert answer.body == b""
        else:
            assert answer.status == 504
            said_as(form_of(path), answer, LATE_IN[form_of(path)])


@pytest.mark.parametrize("form", LATE_IN)
def test_each_form_of_the_504_is_said_somewhere(
    cut_off: dict[str, list[Answer]], form: str
) -> None:
    """So that the test above can't pass by the 499 alone, which fifteen requests or more
    in one form all get less than once in a thousand million runs."""
    statuses = [
        each.status for path in CUT_OFF_AT if form_of(path) == form for each in cut_off[path]
    ]

    assert len(statuses) >= 15
    assert 504 in statuses


def test_a_body_never_finished_on_its_way_to_a_page_is_cut_off_without_a_word(
    cut_off: dict[str, list[Answer]],
) -> None:
    """The forms are the API's routes' alone, as the 502's are: a page's path gets what the
    proxy says by itself, either of the two."""
    assert {answer.status for answer in cut_off[A_PAGE]} <= {499, 504}
    assert {answer.body for answer in cut_off[A_PAGE]} == {b""}


def test_a_body_that_drips_on_is_cut_off_all_the_same(impatient: str) -> None:
    """The limit is on the whole of a request, and doesn't start again with each byte: a
    body of which nothing more comes Caddy ends by itself after a minute, one that goes on
    a byte at a time it never did."""
    host, port = impatient.rsplit(":", 1)
    began = time.monotonic()
    with socket.create_connection((host, int(port)), timeout=PATIENCE_S) as connection:
        connection.sendall(b"POST /api/x HTTP/1.1\r\nHost: actio\r\nContent-Length: 1000\r\n\r\n")
        with contextlib.suppress(ConnectionError):  # the proxy closed it
            while time.monotonic() - began < PATIENCE_S:
                connection.sendall(b"a")
                time.sleep(0.1)

    assert time.monotonic() - began < PATIENCE_S


def test_a_header_over_what_the_proxys_memory_counts_with_is_refused(impatient: str) -> None:
    """Its container's memory is what its connections take at the most (`compose.yaml`),
    each with as long a header as Caddy takes, by a default of its own: an upgrade that
    takes longer ones has to be counted with."""
    host, port = impatient.rsplit(":", 1)
    connection = http.client.HTTPConnection(host, int(port), timeout=PATIENCE_S)
    try:
        connection.request("GET", "/api/x", headers={"X-Long": "a" * 40_000})
        assert connection.getresponse().status == 431
    finally:
        connection.close()


def test_a_header_never_finished_ends_its_connection(impatient: str) -> None:
    """The proxy closes it: the connection is read to its end, with nothing more sent, and
    one still open after `PATIENCE_S` fails the test."""
    host, port = impatient.rsplit(":", 1)
    with socket.create_connection((host, int(port)), timeout=PATIENCE_S) as connection:
        connection.sendall(b"GET /api/x HTTP/1.1\r\nHost: actio")
        while connection.recv(1024):
            pass


def test_an_answer_that_lasts_longer_than_a_request_may_take_to_arrive_comes_whole(
    impatient: str,
) -> None:
    """The time limit is on what a client sends, and never on what it is answered: a turn's
    stream goes on for as long as its answer is written."""
    began = time.monotonic()
    answer = asked(impatient, "POST", "/api/lasting", b"{}")

    assert time.monotonic() - began > 2  # seconds: a request has one here (`SHORTER`)
    assert answer.status == 200
    assert answer.body == b"".join(b"data: %d\n\n" % n for n in range(1, 6))


# --- The address the API is told a client by --------------------------------------------


def told(address: str, *forwarded: str) -> str:
    """The `X-Forwarded-For` that the proxy at `address` sends the API for a request that
    came with each of `forwarded` as a line of that header."""
    host, port = address.rsplit(":", 1)
    connection = http.client.HTTPConnection(host, int(port), timeout=PATIENCE_S)
    try:
        connection.putrequest("GET", "/api/x")
        for line in forwarded:
            connection.putheader("X-Forwarded-For", line)
        connection.endheaders()
        response = connection.getresponse()
        assert (response.status, response.read()) == (200, b"read")
        return str(response.headers["Was-Told"])
    finally:
        connection.close()


@pytest.mark.parametrize(
    "forwarded", ["203.0.113.7", "6.6.6.6, 203.0.113.7", "6.6.6.6, 203.0.113.7, 10.1.1.1", "junk"]
)
def test_with_no_proxy_named_the_api_is_told_the_connections_address_whatever_a_client_sends(
    reading: str, forwarded: str
) -> None:
    connections_own = told(reading)

    assert ip_address(connections_own).is_private  # Docker's own, one address and no list
    assert told(reading, forwarded) == connections_own


@pytest.mark.parametrize(
    ("forwarded", "client"),
    [
        (["203.0.113.7"], "203.0.113.7"),
        (["6.6.6.6, 203.0.113.7"], "203.0.113.7"),  # a client's lie, then the proxy's word
        (["6.6.6.6", "203.0.113.7"], "203.0.113.7"),  # the same, the proxy's a line of its own
        (["6.6.6.6, 203.0.113.7, 10.1.1.1"], "203.0.113.7"),  # two proxies
        (["6.6.6.6, 2001:db8::7"], "2001:db8::7"),
    ],
)
def test_behind_a_proxy_it_names_the_api_is_told_the_one_address_that_proxy_wrote(
    behind_a_proxy: str, forwarded: list[str], client: str
) -> None:
    """The last address that isn't a trusted proxy's own, and never one before it, which
    the client may have written."""
    assert told(behind_a_proxy, *forwarded) == client


def test_behind_a_proxy_that_writes_no_address_the_api_is_told_the_proxys(
    behind_a_proxy: str,
) -> None:
    connections_own = told(behind_a_proxy)

    assert ip_address(connections_own).is_private
    assert told(behind_a_proxy, "junk") == connections_own
