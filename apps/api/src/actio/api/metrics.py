"""What the API answers, counted in its process, and said at `GET /metrics` (ADR 0051).

Whoever runs an installation reads here, in Prometheus's text format, what this process
has counted since it started:

- `actio_http_requests_total{method, route, status}`: every HTTP request the app answers,
  once, when its response starts. A stream is counted at its start, with the status it
  started with, however it ends. A mistake nobody caught is counted as the 500 it is
  answered with, once, when it passes here with no response begun: that 500 is sent by
  the framework's outermost middleware, outside every middleware the app adds;
- `actio_refusals_total{route, limit}`: every refusal, a 429, once more, by the limit that
  refused it, which the `Problem` it was raised as names, and its handler keeps in the
  request's scope (`problems.limit_of`). A 429 can't be made without one.

No label is ever taken from what a request sent but through these rules: `method` is one
of seven, or `other`; `route` the path of the route the request matched, as the API's
description writes it, `/v1/models/{model}`, never the request's own path, or `none` for
a request that matched no route of the API's, the framework's docs pages, a path no route
has, the redirect to a path without its last slash and the refusal of another site's
page among them; `status` the status sent, as digits; and `limit` one of the words of
`problems.Limit`. So the counts hold nothing of who asked, and a sender can't make them
grow by the paths it chooses. Nothing here writes a line of the log.

The counts are an app's own (`Counts`), made in `create_app` and kept on its state, in a
registry of their own: two apps in one process count apart, and the library's registry
for the process is never used. They are kept in the process, and start at zero with it.
They are written as families of this module's own (`CounterMetricFamily`), which carry no
moment they were made at: so no `_created` series is written, whatever the process, and
no switch of the library's for the whole process is thrown.

The one module that imports Prometheus's client library, `prometheus_client`: an
import-linter contract holds it, so that the library can be replaced by rewriting this
module alone.

The route takes no session and no key, has no limit of its own, and is no part of the
API's description. The proxy never hands it out: it sends the API `/api/*` and `/v1/*`
alone, so it is read at the API's own port.
"""

from collections.abc import Iterator

from fastapi import APIRouter, Request, Response
from fastapi.routing import APIRoute
from prometheus_client import CollectorRegistry
from prometheus_client.exposition import choose_encoder
from prometheus_client.metrics_core import CounterMetricFamily, Metric
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from actio.api.problems import Limit, limit_of

router = APIRouter()

REQUESTS = "actio_http_requests"
"""The family of the requests the app answered, which the text format writes with
`_total` after it."""
REFUSALS = "actio_refusals"
"""The family of the requests refused with a 429, written with `_total` after it too."""

METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
"""The methods a request is counted under by their own names. Any other is `OTHER`."""
OTHER = "other"
NONE = "none"
"""The route of a request that matched no route of the API's."""

_WRITTEN, MEDIA_TYPE = choose_encoder("")
"""The text format and its media type, as the library pairs them: what every scraper
reads, whatever a request's `Accept` asks for. Nothing of the request is read, so nothing
of it comes back in a header."""


class Counts:
    """What one app has counted since it was made: the requests it answered, and those
    refused with a 429. Counted in the app's own event loop, and read there."""

    def __init__(self) -> None:
        self._answered: dict[tuple[str, str, str], int] = {}
        self._refused: dict[tuple[str, Limit], int] = {}
        self._registry = CollectorRegistry()
        self._registry.register(self)

    def answered(self, method: str, route: str, status: int) -> None:
        """Count a request answered with `status`, by its method and its route, as
        `CountedRequests` reads them."""
        key = (method, route, str(status))
        self._answered[key] = self._answered.get(key, 0) + 1

    def refused(self, route: str, limit: Limit) -> None:
        """Count a request refused by `limit`, by its route."""
        key = (route, limit)
        self._refused[key] = self._refused.get(key, 0) + 1

    def collect(self) -> Iterator[Metric]:
        """The two families, as the registry asks a collector for them: each with every
        series counted so far, in order, and none for nothing counted."""
        answered = CounterMetricFamily(
            REQUESTS,
            "Requests the API answered, by method, route and status.",
            labels=("method", "route", "status"),
        )
        for labels, count in sorted(self._answered.items()):
            answered.add_metric(labels, count)
        yield answered
        refused = CounterMetricFamily(
            REFUSALS,
            "Requests refused with a 429, by route and by the limit that refused them.",
            labels=("route", "limit"),
        )
        for (route, limit), count in sorted(self._refused.items()):
            refused.add_metric((route, limit), count)
        yield refused

    def written(self) -> bytes:
        """Everything counted so far, in the text format (`MEDIA_TYPE`)."""
        return _WRITTEN(self._registry)


class CountedRequests:
    """ASGI middleware: every HTTP request is counted once in `counts`, when its response
    starts, by its method, its route and its status, and a 429 once more, by the limit
    that refused it; a mistake nobody caught that passes here before any response began,
    as the 500 it is answered with outside.

    It makes no answer of its own and changes no message: every message is handed on at
    once, as it came. Never `BaseHTTPMiddleware`, which runs the app in a task of its own
    and reads the response through a stream of its own."""

    def __init__(self, app: ASGIApp, *, counts: Counts) -> None:
        self._app = app
        self._counts = counts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started = False

        async def send_counted(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                self._counted(scope, message["status"])
            await send(message)

        try:
            await self._app(scope, receive, send_counted)
        except Exception:
            # A mistake nobody caught: the framework's outermost middleware answers it
            # 500, outside this one, when no response had begun. A response that had has
            # been counted. A cancellation is no `Exception`, and gets no answer.
            if not started:
                self._counted(scope, 500)
            raise

    def _counted(self, scope: Scope, status: int) -> None:
        route = _route_of(scope)
        self._counts.answered(_method_of(scope), route, status)
        limit = limit_of(scope)
        if limit is not None:
            self._counts.refused(route, limit)


def _method_of(scope: Scope) -> str:
    """A request's method as it is counted: one of `METHODS`, as HTTP writes it, or
    `OTHER`."""
    method: str = scope["method"]
    return method if method in METHODS else OTHER


def _route_of(scope: Scope) -> str:
    """The route a request matched, as the API's description writes its path, such as
    `/v1/models/{model}`, by the framework's note of it in the scope; `NONE` for one that
    matched no route of the API's."""
    route = scope.get("route")
    if isinstance(route, APIRoute):
        return route.path_format
    return NONE


def counts_of(request: Request) -> Counts:
    """The counts of the app that answers `request`, which `create_app` made."""
    counts: Counts = request.app.state.counts
    return counts


@router.get("/metrics", include_in_schema=False)
async def metrics(request: Request) -> Response:
    """What this process has counted since it started, in Prometheus's text format: the
    requests the API answered, and those refused with a 429, by the limit that refused
    them. Read at the API's own port: the proxy doesn't hand it out."""
    return Response(counts_of(request).written(), media_type=MEDIA_TYPE)
