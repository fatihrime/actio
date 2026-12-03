"""Nothing the API answers may be kept: every response says `Cache-Control: no-store`.

What the API answers is someone's: a conversation, what they used of their limits, their
keys. A browser kept such answers in its HTTP cache, and answered a request of a page's
from there alone; and a cache between may keep a 200 asked with a session's cookie and no
`Authorization` (RFC 9111, section 3). `no-store` is the one directive that keeps both
from storing any part of it. `no-cache` lets them store it, and only asks them to check
before they use it again (ADR 0009, revision "no answer of the API's is kept").

A response that says a `Cache-Control` of its own keeps it. The two streams say this one
themselves, from the constant here: a stream is right by itself, whoever sends it. And
one response passes outside the middleware: the 500 of an exception nobody caught, which
the framework's outermost middleware sends, and which says it itself (`problems.install`).
"""

from starlette.types import ASGIApp, Message, Receive, Scope, Send

NO_STORE = "no-store"
"""The `Cache-Control` of every response of the API's: neither the browser nor a cache
between may store any part of it."""

_NAME = b"cache-control"
_VALUE = NO_STORE.encode("latin-1")


class NoStore:
    """ASGI middleware: an HTTP response that says no `Cache-Control` of its own is given
    `no-store`, when it starts, whatever its status.

    Every message is handed on at once, a body's as it came and a start with its own
    header lines, all of them, as a list, and nothing of a body is gathered: a stream
    goes on as it is written, and ends, or hears its reader leave, as the framework's
    own response does. Never `BaseHTTPMiddleware`, which runs the app in a task of its
    own and reads the response through a stream of its own."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        async def send_unkept(message: Message) -> None:
            if message["type"] == "http.response.start":
                # Read once, into a list, which is what is handed on: ASGI lets the lines
                # be any iterable, and one that can be read only once would be empty at
                # the second reading, here or in the server.
                headers = list(message.get("headers", []))
                # The names of a header's lines are any case to HTTP, whatever ASGI asks.
                if not any(name.lower() == _NAME for name, _ in headers):
                    headers.append((_NAME, _VALUE))
                message = {**message, "headers": headers}
            await send(message)

        await self._app(scope, receive, send_unkept)
