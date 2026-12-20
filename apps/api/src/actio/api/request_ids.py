"""A request under `/v1/` is named by one id, made as it comes in (ADR 0050).

Whoever has an answer of the developer gateway can find its request in the server's log.
Every answer under `/v1/` says its request's id in a header, in its form's own name:
`request-id` on the messages' paths, which Anthropic's SDKs read, and `x-request-id` on
the rest of `/v1/`, which OpenAI's SDKs read (`problems.request_id_header`). An error on
the messages' paths says it in its body too (`problems.error_response`). uvicorn's
access line of the request ends with it, ` request <id>`, and every line of Actio's own
about the request says it, `request <id>: …`. It is the gateway's one id of a
request: its row of the ledger is under it, its place among its key's under way is held
by it, and its answer's `id` ends with it.

It is made here, before anything of the app runs, so that a request the framework
refuses by itself, or a key's refusal, is named too; and by the maker a route is given
by `NewId`, so that a test knows it beforehand. It is kept in the request's scope
(`problems.keep_request_id`), where a route reads it (`RequestId`), and so does the
handler of a mistake nobody caught, whose 500 is sent outside every middleware the app
adds and says the header itself. Never taken from the request: a program's own
`x-request-id` or `request-id` is neither read nor said back. No request outside the
gateway is named.

For the log, it is set in a context variable, for every HTTP request, to its id or to
none, and never set back: uvicorn writes its access line in the request's own task when
the response starts, which for that 500 is after this middleware's call has ended, and
a filter on its access handler reads the variable there (`InAccessLine`, named in
`cli._log_config`). To none too, for a request that has no id, since a request's task
doesn't always start with nothing set: on asyncio's own loop, once a request's body is
over uvicorn's 64 kB, the server pauses reading and resumes it from inside that request's
task, and every later request on the kept connection starts with what that task had set
(seen, ADR 0050; not on uvloop). And requests share a task in a test's process.

uvicorn's access line writes a request's path with its query. A second filter on its
access handler writes the path alone at the WhatsApp webhook's (`QueryLeftOut`), whose
verification's query holds the installation's verify token and Meta's challenge (ADR
0083); every other path's line is as uvicorn writes it.
"""

import logging
import uuid
from collections.abc import Callable
from contextvars import ContextVar
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from actio.api import problems
from actio.api.dependencies import get_new_id

_IN_THE_LOG: ContextVar[uuid.UUID | None] = ContextVar("actio_request_id", default=None)
"""The id of the HTTP request this task answers, for uvicorn's access line: none for a
request that has no id."""


class NamedRequests:
    """ASGI middleware: an HTTP request on the gateway is named by a new id, kept in its
    scope, and said in the header of its form when its response starts, in one line,
    whatever its status; and every HTTP request's id, or none, is set for the log.

    Every message is handed on at once, a body's as it came and a start with all of its
    own header lines, read once, as a list, and nothing of a body is gathered: a stream
    goes on as it is written, and ends, or hears its reader leave, as the framework's
    own response does. Never `BaseHTTPMiddleware`, which runs the app in a task of its
    own and reads the response through a stream of its own."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        # The path as the error's form is chosen by: the header's name and the form can
        # never disagree.
        named_in = problems.request_id_header(problems.path_of(scope))
        if named_in is None:
            # Not left as it was found: it may hold the id of the request before this
            # one on the connection, whose access line this one's would then end with.
            _IN_THE_LOG.set(None)
            await self._app(scope, receive, send)
            return
        request_id = _maker(scope["app"])()
        problems.keep_request_id(scope, request_id)
        _IN_THE_LOG.set(request_id)
        # As the log writes it: the UUID in lower case, with its hyphens.
        line = (named_in.encode("latin-1"), str(request_id).encode("latin-1"))

        async def send_named(message: Message) -> None:
            if message["type"] == "http.response.start":
                # Read once, into a list, which is what is handed on: ASGI lets the lines
                # be any iterable, and one that can be read only once would be empty at
                # the second reading, here or in the server.
                message = {**message, "headers": [*message.get("headers", []), line]}
            await send(message)

        await self._app(scope, receive, send_named)


def _maker(app: Any) -> Callable[[], uuid.UUID]:
    """The maker of ids `app` gives its routes by `NewId`: its override of `get_new_id`,
    looked up at each request, since a test sets it once the app is made; else
    `get_new_id`'s own."""
    given: Callable[[], Callable[[], uuid.UUID]] = app.dependency_overrides.get(
        get_new_id, get_new_id
    )
    return given()


class InAccessLine(logging.Filter):
    """For uvicorn's access handler: gives each of its records the field `request`, which
    its access line ends with, ` request <id>` for a request that was named by an id, the
    one its answer's header says, and nothing for any other, which leaves uvicorn's own
    line as uvicorn writes it. Filters nothing out."""

    def filter(self, record: logging.LogRecord) -> bool:
        request_id = _IN_THE_LOG.get()
        record.__dict__["request"] = "" if request_id is None else f" request {request_id}"
        return True


QUERY_LEFT_OUT_AT = frozenset({"/api/channels/whatsapp/webhook", "/api/channels/whatsapp/webhook/"})
"""The paths whose access line is written without its query: the WhatsApp webhook's,
`actio.api.whatsapp.PATH`, whose verification's query holds the installation's verify
token and Meta's challenge (ADR 0083), and the same with a last `/`, which the framework
answers by a redirect, the query in its line too. Written here and not imported, so that
the access handler's filter loads no channel: a test holds the two the same."""


class QueryLeftOut(logging.Filter):
    """For uvicorn's access handler: the line of a request at one of `QUERY_LEFT_OUT_AT` is
    written with its path alone, without its query, and every other's as uvicorn writes
    it. A record's arguments are uvicorn's, `(client_addr, method, full_path,
    http_version, status_code)`, the path as uvicorn quotes it: one whose arguments aren't
    of that form is passed as it is. Filters nothing out, and raises nothing."""

    def filter(self, record: logging.LogRecord) -> bool:
        written = record.args
        if isinstance(written, tuple) and len(written) == 5 and isinstance(written[2], str):
            path, mark, _ = written[2].partition("?")
            if mark and path in QUERY_LEFT_OUT_AT:
                record.args = (*written[:2], path, *written[3:])
        return True
