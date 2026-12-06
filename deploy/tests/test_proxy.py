"""What the proxy does, run alone in its own pinned image with the repository's Caddyfile:
beside `test_compose_policy.py`, which holds the config's text, what it answers.

Its two upstreams are one address: its own health listener, which answers every request
passed on to it 200 `ok`, as a server that is there would, or a port where nothing
listens, as for a server that is away. Each request is sent with its path as it is
written, by `http.client`, which tidies no path: the proxy is held to what it does with
a path that has dots, a doubled slash or an escape, which a client that tidied it would
never send. A body over 2 MB is refused by the length its request's head says, before
any of it is read: so where a refusal is expected the head alone is sent (`refused`),
and nothing rests on how much of a body the sockets on the way hold while nobody reads
it. Where the same body is passed on, it is sent whole: with none of it sent, or its
first part alone, such a request wasn't answered within 5 seconds, and sent whole it
was answered at once, 300 times of 300 on either path. One sent in chunks is refused
only once its upstream reads it, which the health listener never does, and none is
sent here.

The forms of the proxy's own errors on the API's routes: a body too large and a server
that is away, each in Anthropic's form on the developer gateway's messages' paths, in
OpenAI's on its other paths, told as the API tells them, and as a problem document on the
API's other routes (ADR 0034, revision of 2026-12-03; ADR 0043)."""

import http.client
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest

from actio.api import problems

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
"""A body over the 2 MB the proxy lets through to the API, which Caddy counts as two
million bytes."""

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
TOO_LARGE_ELSEWHERE = {
    "type": "about:blank",
    "title": "Content Too Large",
    "status": 413,
    "detail": (
        "This is too much to send at once: Actio takes at most 2 MB in one request."
        " Shorten the message, and send it again."
    ),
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
]
"""Paths, some of them odd, that the proxy sends to the API: the matcher that sends
`/api/*` and `/v1/*` there is Caddy's path matcher, which ignores the letters' case,
merges doubled slashes and resolves dots before it matches."""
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
"""The proxy's refusal of a body too large, in each form: its type, and its body, as text
on the messages' paths and as JSON on the others."""
AWAY_IN: dict[str, tuple[str, Any]] = {
    "messages": (JSON, AWAY_ON_THE_MESSAGES),
    "gateway": (JSON, AWAY_ON_THE_GATEWAY),
    "elsewhere": (PROBLEM, AWAY_ELSEWHERE),
}
"""The proxy's own 502 on the API's routes, in each form, as `REFUSED_IN` has its 413."""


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
    """The 2 MB are the API's routes' alone: the web app's are its own. Sent whole: a
    request that is passed on wasn't answered while only a part of its body had come."""
    answer = asked(there, "POST", path, TOO_LARGE)

    assert (answer.status, answer.body) == (200, b"ok")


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
