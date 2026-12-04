"""Errors in one format for each surface: RFC 9457 problem details, as
``application/problem+json``; under `/v1/` OpenAI's error (`actio.api.openai_format`); and
on `/v1/messages` and every path below it Anthropic's (`actio.api.anthropic_format`).

Every error of the API's own routes has the same shape, whoever raised it:

    {"type": "about:blank", "title": "Unauthorized", "status": 401,
     "detail": "This needs a session. Start one with POST /api/session/guest."}

- `title` names the kind of problem, and is the same every time it happens;
- `detail` says what happened this time, in words a person can act on;
- extra members carry what a program needs, such as `errors` for an invalid request.

But under `/v1/`, the developer gateway, where programs that speak OpenAI's API ask:
there the same error is OpenAI's, with the same status and headers, its `detail` as its
`message`, and the `code` and the `param` its raiser gave (`Problem`). Its extra members
have no place there, and are left out. A body that isn't of the expected form is a 400
there, as OpenAI's API answers one, with the place of the first thing wrong as `param`,
where it is a 422 problem document everywhere else (ADR 0035).

And on the gateway's messages' paths, `/v1/messages` and every path below it, where
programs that speak Anthropic's Messages API ask: there the same error is Anthropic's,
with the same status and headers, its `detail` as its `message`. Its code, its param and
its extra members have no place there, and are left out. A body that isn't of the
expected form is a 400 there too, in the words OpenAI's says it in, which name the place
of the first thing wrong (ADR 0043).

The form is chosen here, where the response is made, from the request's path
(`on_the_messages`, then `on_the_gateway`), never where the error is raised: so code
raises a `Problem` whatever the route, and a route nobody thought of can't answer a
program in the wrong form (ADR 0034).

A mistake of the API's own, an exception nobody caught, is a 500 in the same form, in
words of its own (`NOT_CAUGHT`), which say nothing of the exception: its text may quote
what people wrote. The exception goes on out of the app after its response, so the
server logs it with its trace, once, as before (ADR 0034, revision of 2026-12-03).

The API's description of itself (OpenAPI) says the same: :func:`install` gives every
error response the `Problem` schema, or under `/v1/` OpenAI's error, and on the messages'
paths Anthropic's, where the framework would describe a body this API never sends.
"""

from collections.abc import Callable
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ConfigDict
from pydantic.json_schema import models_json_schema
from starlette.exceptions import HTTPException

from actio.api import anthropic_format, openai_format
from actio.api.described import Described
from actio.api.no_store import NO_STORE

MEDIA_TYPE = "application/problem+json"

GATEWAY = "/v1/"
"""Where the developer gateway is: every path that starts with this, and no other, such
as `/v1/models` and not `/v10/models`. Its errors are OpenAI's, but on its messages'
paths (`MESSAGES`), where they are Anthropic's."""

MESSAGES = "/v1/messages"
"""Where the gateway's messages are, as Anthropic's Messages API has them: this path, and
every path below it, such as `/v1/messages/count_tokens`, and no other, such as
`/v1/messagesx`. Their errors are Anthropic's."""


def on_the_gateway(path: str) -> bool:
    """Whether a request's path is on the developer gateway, whose errors are OpenAI's,
    but on its messages' paths, where they are Anthropic's (`on_the_messages`), or else
    on the API's own surface, whose errors are problem documents."""
    return path.startswith(GATEWAY)


def on_the_messages(path: str) -> bool:
    """Whether a request's path is among the gateway's messages' paths, whose errors are
    Anthropic's: asked before `on_the_gateway`, which is true of them too."""
    return path == MESSAGES or path.startswith(f"{MESSAGES}/")


class ProblemDocument(Described):
    """An error, as RFC 9457 problem details. Every error this API answers looks like
    this, but under `/v1/`, where it is OpenAI's (`OpenAIErrorResponse`), and on
    `/v1/messages` and below it, where it is Anthropic's (`AnthropicErrorResponse`). Some
    carry more members: `errors` (422: what is wrong with the request, and where; and 403, a
    password that is wrong, by the member that holds it),
    `retry_after` (429: seconds to wait), `window`, `resets_at` and `alternatives`
    (429: the usage limit that is reached, when it starts over, and the
    models that cost nothing), `at_once` (429: how many answers the plan allows to be
    written at once), `model` and `model_status` (503: the model that can't answer),
    `model` alone (429: the model asked, when no model that could answer can take the
    message right now), `turn_id` and `turn_status` (409: the turn in the way)."""

    model_config = ConfigDict(title="Problem", extra="allow")

    type: str
    """Always `about:blank`: the status says what kind of problem it is."""
    title: str
    """The status in words, such as `Not Found`."""
    status: int
    detail: str
    """What happened this time, in words a person can act on."""


class Problem(Exception):  # noqa: N818 - "problem" is RFC 9457's own word for it
    """An error to send to the client as it is, in the form of the request's surface.

    `headers` go out with it on every surface. `code` is a word a program can tell the
    error by, such as `model_not_found`, and `param` the member of the request the error
    is about, as the request wrote it, such as `stream`: only OpenAI's error says them,
    and a problem document and Anthropic's error never show either. `extra` members are
    a problem document's alone: neither error of the gateway's has a place for them, and
    under `/v1/` they are left out."""

    def __init__(
        self,
        status: int,
        detail: str,
        *,
        headers: dict[str, str] | None = None,
        code: str | None = None,
        param: str | None = None,
        **extra: Any,
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.headers = headers
        self.code = code
        self.param = param
        self.extra = extra


def problem_response(
    status: int, detail: str, *, headers: dict[str, str] | None = None, **extra: Any
) -> JSONResponse:
    body = {
        "type": "about:blank",  # RFC 9457: no more specific type than the status itself
        "title": HTTPStatus(status).phrase,
        "status": status,
        "detail": detail,
        **extra,
    }
    return JSONResponse(body, status_code=status, media_type=MEDIA_TYPE, headers=headers)


def error_response(
    request: Request,
    status: int,
    detail: str,
    *,
    headers: dict[str, str] | None = None,
    code: str | None = None,
    param: str | None = None,
    **extra: Any,
) -> JSONResponse:
    """The error, in the form of the request's surface: Anthropic's on the messages'
    paths, with its words alone; OpenAI's under the rest of `/v1/`, without the extra
    members; and a problem document, without the code and the param, everywhere
    else."""
    path = request.url.path
    if on_the_messages(path):
        return anthropic_format.error_response(status, detail, headers=headers)
    if on_the_gateway(path):
        return openai_format.error_response(status, detail, code=code, param=param, headers=headers)
    return problem_response(status, detail, headers=headers, **extra)


INVALID = "The request doesn't have the expected form. `errors` lists what is wrong, and where."

NOT_CAUGHT = "Something went wrong on the server. Its log says what happened."
"""What a mistake of the API's own is answered with, an exception nobody caught: words
for the people a page shows them to, which say nothing of the exception, its text or its
kind."""


def describe(document: dict[str, Any]) -> None:
    """Make an OpenAPI `document` say what errors really look like, in place.

    - Every 4xx and 5xx response that names no body of its own gets the `Problem` schema,
      or on the gateway's paths OpenAI's error, and on its messages' paths Anthropic's.
    - The framework's description of a 422, a body this API never sends, is replaced. On
      the gateway's paths, its messages' among them, it is taken out: there a body that
      isn't of the expected form is answered 400, which a route that takes one lists
      itself, and a path's text is never refused, so none answers 422.
    - The gateway's two errors, which no route names as its model, are among the
      schemas: OpenAI's, and Anthropic's.
    """
    schemas = document.setdefault("components", {}).setdefault("schemas", {})
    schemas["Problem"] = ProblemDocument.model_json_schema()
    content = {MEDIA_TYPE: {"schema": {"$ref": "#/components/schemas/Problem"}}}
    refs, defined = models_json_schema(
        [
            (openai_format.OpenAIErrorResponse, "serialization"),
            (anthropic_format.AnthropicErrorResponse, "serialization"),
        ],
        ref_template="#/components/schemas/{model}",
    )
    gateway_schema = refs[(openai_format.OpenAIErrorResponse, "serialization")]
    messages_schema = refs[(anthropic_format.AnthropicErrorResponse, "serialization")]
    for name, schema in defined["$defs"].items():
        schemas.setdefault(name, schema)
    gateway_content = {"application/json": {"schema": gateway_schema}}
    messages_content = {"application/json": {"schema": messages_schema}}
    for path, operations in document.get("paths", {}).items():
        on_gateway = on_the_gateway(path)
        if on_the_messages(path):
            errors_content = messages_content
        else:
            errors_content = gateway_content if on_gateway else content
        for operation in operations.values():
            if not isinstance(operation, dict):
                continue
            responses = operation.get("responses", {})
            for status, response in list(responses.items()):
                if status == "422" and "HTTPValidationError" in str(response.get("content")):
                    if on_gateway:
                        del responses[status]
                    else:
                        response.update(description=INVALID, content=content)
                elif status[0] in "45" and "content" not in response:
                    response["content"] = errors_content
    schemas.pop("HTTPValidationError", None)
    schemas.pop("ValidationError", None)


def install(app: FastAPI, *, also: Callable[[dict[str, Any]], None] | None = None) -> None:
    """Make every error `app` returns a problem document, or OpenAI's error on the
    gateway's paths and Anthropic's on its messages', a mistake of its own nobody caught
    among them, and its description say so. `also` says in the description, once it is
    built, after the errors, what no route names as its model and isn't an error, such
    as what the gateway streams: this module knows nothing of it."""
    describe_routes = app.openapi

    def openapi() -> dict[str, Any]:
        described = app.openapi_schema is not None
        document = describe_routes()  # builds the description once, then keeps it
        if not described:
            describe(document)
            if also is not None:
                also(document)
        return document

    app.openapi = openapi  # type: ignore[method-assign]

    @app.exception_handler(Problem)
    async def raised_here(request: Request, problem: Problem) -> JSONResponse:
        return error_response(
            request,
            problem.status,
            problem.detail,
            headers=problem.headers,
            code=problem.code,
            param=problem.param,
            **problem.extra,
        )

    @app.exception_handler(HTTPException)
    async def raised_by_the_framework(request: Request, error: HTTPException) -> JSONResponse:
        # Such as a 404 for a path no route matches, or a 405 for its method.
        return error_response(
            request, error.status_code, str(error.detail), headers=dict(error.headers or {})
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
        # Where it is wrong and how, never what was sent: deep inside a body that can
        # still hold a character no response can carry (`actio.api.body`). Under `/v1/`
        # OpenAI's own status for it, 400, with the place of the first thing wrong as
        # `param`, which its SDKs read (ADR 0035); on the messages' paths the same 400 and
        # the same words in Anthropic's form, which has no place for `param`: the words
        # name the place (ADR 0043); a problem document everywhere else.
        if on_the_messages(request.url.path):
            said, _ = openai_format.what_is_wrong(error.errors(), error.body)
            return anthropic_format.error_response(400, said)
        if on_the_gateway(request.url.path):
            said, param = openai_format.what_is_wrong(error.errors(), error.body)
            return openai_format.error_response(400, said, param=param)
        errors = [
            {"where": ".".join(str(part) for part in issue["loc"]), "problem": issue["msg"]}
            for issue in error.errors()
        ]
        return problem_response(422, "The request doesn't have the expected form.", errors=errors)

    @app.exception_handler(Exception)
    async def not_caught(request: Request, _mistake: Exception) -> JSONResponse:
        # A mistake of the API's own. The framework's outermost middleware calls this for
        # every one, and sends what it returns only while no response has begun: one that
        # has is left as it is. So nothing is done here but making the answer. The
        # middleware raises the exception again afterwards, so the server logs it with
        # its trace, once, as it always did: no line of the log here, which would say it
        # twice. Nothing of the exception is said, its text or its kind: its text may
        # quote what people wrote. Never a cancellation, which is no `Exception`. It says
        # `no-store` itself: it is sent outside every middleware the app adds, the one
        # that says it of every other response among them (`actio.api.no_store`).
        return error_response(request, 500, NOT_CAUGHT, headers={"Cache-Control": NO_STORE})
