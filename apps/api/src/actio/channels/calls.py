"""How the channels' clients call their services over HTTP, Telegram's Bot API and Meta's
WhatsApp Cloud API alike: one call's transport, and an answer's body read within a bound.

A call is asked through a transport alone, never through `httpx2.AsyncClient`, which
writes each request's address in the log at the `info` level: Telegram's address holds
the bot's token (ADR 0077). So no redirect is followed, no cookie kept, and no proxy of
the environment used, as `actio.core.searching` asks its server; and each call has a
connection of its own. This module and the two clients are the channels' only modules
that import `httpx2`, which an import-linter contract holds.
"""

import ssl
from collections.abc import Callable
from functools import cache

import httpx2

type Transport = Callable[[], httpx2.AsyncBaseTransport]
"""What makes one call's transport: a test's stand-in for a service is one."""

AWAY = (httpx2.TransportError, ssl.SSLError, httpx2.DecodingError)
"""What the libraries are known to raise when a service can't be reached, its connection
breaks off, or its answer can't be unpacked."""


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


async def body_within(response: httpx2.Response, at_most: int) -> bytes | None:
    """What `response` holds, read and unpacked piece by piece: `None` at the first piece
    that would take it past `at_most` bytes, after which nothing more of it is read."""
    body = bytearray()
    async for piece in response.aiter_bytes():
        if len(body) + len(piece) > at_most:
            return None
        body += piece
    return bytes(body)
