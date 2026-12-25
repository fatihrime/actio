"""The webhook of the installation's WhatsApp number, which Meta's servers call (ADR 0083).

- `GET /api/channels/whatsapp/webhook`: Meta's verification of the address, answered with
  the challenge it sent, where the verify token it sent back is the installation's;
- `POST /api/channels/whatsapp/webhook`: a delivery of what people sent the number,
  signed with the Meta app's secret, each message kept before it is answered 200.

Both answer 404 where the channel is off, its four settings not all set. Neither takes a
session, an API key or a limit (`Limits`): whoever calls is known by the signature alone,
a limit by address would be met by Meta's own servers, which deliver many chats from few
addresses, and a wrong signature is no guess at a password: one made up fits once in
2**256.

A delivery's body is no `Body`, the second of the API's beside a document's upload: its
signature is of its bytes exactly as they came, so it is read as they come, piece by
piece and never past `whatsapp.BODY_AT_MOST`, refused by the length it says before any of
it is read, and parsed as JSON only once its signature fits. It is read before the
signature can be checked: whoever finds the address can have that much read, and no
more. Whatever is WhatsApp's own, these routes ask `actio.channels.whatsapp`.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.requests import ClientDisconnect

from actio.api.body import taken_in
from actio.api.documents import GONE
from actio.api.problems import Problem
from actio.channels.whatsapp import BODY_AT_MOST, SIGNATURE, NotNowError, WhatsAppNumber

PATH = "/api/channels/whatsapp/webhook"
"""The webhook's address, under the installation's public one."""

router = APIRouter(prefix=PATH, tags=["channels"])

OFF = "This installation has no WhatsApp number."
"""Why the webhook answers 404: the channel's four settings aren't all set."""

NOT_VERIFIED = "This verification doesn't have the installation's verify token."
"""Why a verification is answered 403, whatever was wrong with it."""

NOT_SIGNED = "This delivery isn't signed with the Meta app's secret."
"""Why a delivery is answered 403: its signature missing, malformed, or not its own."""

TOO_LARGE = f"A delivery is taken of {BODY_AT_MOST:,} bytes at the most."
"""Why a delivery is answered 413."""

NOT_NOW = "This delivery can't be taken in right now: deliver it again."
"""Why a delivery is answered 503, Postgres or Valkey away."""

OFF_HERE: dict[int | str, dict[str, Any]] = {
    404: {"description": "This installation has no WhatsApp number: the channel is off."}
}


def _number(request: Request) -> WhatsAppNumber:
    """The installation's WhatsApp number, which the app makes where its four settings are
    set: 404 where it doesn't."""
    number: WhatsAppNumber | None = request.app.state.whatsapp
    if number is None:
        raise Problem(404, OFF)
    return number


Number = Annotated[WhatsAppNumber, Depends(_number)]


@router.get(
    "",
    response_class=PlainTextResponse,
    responses={
        **OFF_HERE,
        200: {"description": "The challenge Meta sent, as it came, as plain text."},
        403: {
            "description": "`hub.mode` isn't `subscribe`, `hub.verify_token` isn't the"
            " installation's, or a parameter is missing."
        },
    },
    openapi_extra={
        "parameters": [
            {
                "name": name,
                "in": "query",
                "required": False,
                "schema": {"type": "string"},
                "description": said,
            }
            for name, said in (
                ("hub.mode", "`subscribe`."),
                ("hub.challenge", "A text Meta made up, which the answer gives back."),
                ("hub.verify_token", "The verify token the installation made up."),
            )
        ]
    },
)
async def verify_whatsapp_webhook(request: Request, number: Number) -> PlainTextResponse:
    """Meta's servers call this to verify the webhook's address, when it is set or changed
    in the Meta app. It answers the challenge they sent, as it came, where the verify
    token they sent back is the installation's, and 403 otherwise."""
    found = number.verified(request.query_params)
    if found is None:
        raise Problem(403, NOT_VERIFIED)
    return PlainTextResponse(found)


@router.post(
    "",
    responses={
        **OFF_HERE,
        200: {
            "description": "The delivery was taken in: an empty JSON object.",
            "content": {"application/json": {"schema": {"type": "object"}}},
        },
        403: {
            "description": "`X-Hub-Signature-256` is missing, isn't `sha256=` and 64"
            " hexadecimal digits, or isn't the body's signature with the Meta app's secret."
            " Nothing is kept."
        },
        413: {
            "description": f"The body is longer than {BODY_AT_MOST:,} bytes, by the length it"
            " says or once more than that has come. Nothing is kept."
        },
        503: {
            "description": "A message can't be kept right now, or the server is taking in"
            " too much at once: deliver it again. What was kept of it before isn't kept"
            " twice."
        },
    },
    openapi_extra={
        "requestBody": {
            "description": "A delivery of Meta's, as its servers send it, JSON signed in"
            " `X-Hub-Signature-256`.",
            "required": True,
            "content": {"application/json": {"schema": {"type": "object"}}},
        }
    },
)
async def take_whatsapp_delivery(request: Request, number: Number) -> Response:
    """Meta's servers call this with what people sent the installation's WhatsApp number,
    signed with the Meta app's secret. Each message is kept before the answer, an empty
    JSON object, and answered later, in its chat; anything else in it, or a body that
    isn't a JSON object, is passed over, and answered the same."""
    if _says_too_long(request):
        raise Problem(413, TOO_LARGE)
    try:
        body = await _read(request)
    except ClientDisconnect:
        # Nobody reads this, and nothing is kept: Meta delivers it again.
        return Response(status_code=GONE)
    if not number.signed(body, request.headers.get(SIGNATURE)):
        raise Problem(403, NOT_SIGNED)
    # It is parsed first thing, and then kept, which can wait for Meta.
    taken_in()
    try:
        await number.take_in(body)
    except NotNowError:
        raise Problem(503, NOT_NOW) from None
    return JSONResponse({})


def _says_too_long(request: Request) -> bool:
    """Whether the request says a body longer than `BODY_AT_MOST`. One that says no
    length, or one that can't be read, says nothing: what it sends is counted as it
    comes."""
    said = request.headers.get("content-length", "")
    return said.isdecimal() and int(said) > BODY_AT_MOST


async def _read(request: Request) -> bytes:
    """The request's body, its bytes as they came, read piece by piece into one buffer,
    whatever length it said: 413 at the first piece that would take it past
    `BODY_AT_MOST`, which is never added. No more than the bound and a piece is read."""
    body = bytearray()
    async for piece in request.stream():
        if len(body) + len(piece) > BODY_AT_MOST:
            raise Problem(413, TOO_LARGE)
        body += piece
    return bytes(body)
