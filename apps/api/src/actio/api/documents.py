"""Routes for documents.

- `POST /api/documents`: upload one, the file itself as the request's body, and its name
  in the header `Document-Name`;
- `GET /api/documents`: your documents, newest first, how many your plan lets you keep,
  and the largest file taken;
- `GET /api/documents/{document_id}`: one;
- `DELETE /api/documents/{document_id}`: delete one, and its bytes with it;
- `GET /api/documents/{document_id}/passages/{position}`: one passage of one, with its
  text as its reading cut it, which a turn's model is shown quoted (ADR 0063, ADR
  0075).

Each takes a session, a guest's included, and sees only the caller's own documents:
someone else's answers 404, like one that doesn't exist. No route gives a file's bytes
back: whoever reads them asks `documents.content_of`. The passage's route gives one
passage's text, as its reading cut it, and nothing more of the file.

An installation whose models file names no model that embeds texts (`Catalog.embedder`)
keeps no documents: an upload is refused, and the list says that none may be kept. A
document's passages without vectors would be found by their words alone, without a
word that the search is the weaker one (ADR 0057).

The upload's body is the file, as it is, never JSON or a form: the one body of the API's
that isn't a `Body`. Its type is not read: the kind is told by the bytes
(`documents.kind_of`). It is refused at `MAX_BYTES` in three places: by the proxy on the
upload's path alone, which takes less on every other, by the length the request says
here before any of it is read, and by what it sends, read piece by piece into one buffer
and never past the bound. While it is read the request holds no database connection: the
session's read has ended its transaction (`CurrentPrincipal`), and the next one begins
once the file is whole.

The name is a header, percent-encoded as UTF-8, and never the query: the server's access
line writes a request's path with its query, and so may a proxy's in front of it. See ADR
0055.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any
from urllib.parse import unquote

from fastapi import APIRouter, Header, Path, Request, Response
from starlette.requests import ClientDisconnect

from actio.api.dependencies import (
    NEEDS_A_SESSION,
    NO_SESSION,
    CurrentPrincipal,
    Database,
    Models,
    NewId,
    Now,
    Usage,
)
from actio.api.described import Described
from actio.api.problems import Problem
from actio.api.rate_limits import Limits
from actio.knowledge import documents, reading
from actio.knowledge.documents import MAX_BYTES, NAME_MAX
from actio.knowledge.models import Document, FailedFor, Kind, Passage, State
from actio.usage.plans import Plan

PATH = "/api/documents"
"""Where documents are uploaded and listed: the proxy takes a larger body at this path,
exactly, than at any other (`deploy/caddy/Caddyfile`)."""

router = APIRouter(prefix=PATH, tags=["documents"], responses=NO_SESSION)

TOO_LARGE = "This file is too large: Actio takes a document of at most 10 MB."
"""Why a file over `MAX_BYTES` isn't kept. The proxy says these very words when it
refuses one first."""

NOT_A_KIND = (
    "Actio reads PDF, Word (.docx), Markdown and plain text files. This file is none of these."
)
"""Why a file that is none of the kinds isn't kept."""

EMPTY = "This file is empty."
"""Why a file of no bytes isn't kept."""

NOT_READ_HERE = "This installation reads no documents: it has no model that embeds them."
"""Why no document is kept where the models file names no model that embeds texts."""

NAME_RULE = (
    f"A document's name is 1 to {NAME_MAX} characters, once a folder's path before it, its"
    " line breaks, its other control characters and the characters that change its"
    " direction are taken out."
)
"""Why a name isn't taken: words that never repeat it."""

NAME_SENT_MAX = 8_192
"""The longest `Document-Name` that is read, in characters as it was sent, encoded: many
times what a name of `NAME_MAX` characters takes, 12 for each at the most. A longer one
is refused before any of it is decoded: a name's refusal counts no attempt, so nothing
else paces it, and a header of a million characters took 76 ms to decode and clean
(ADR 0055, "Measured")."""

NAME_SENT = (
    "A document's name goes in the Document-Name header, percent-encoded as UTF-8, as"
    f" encodeURIComponent writes it, in {NAME_SENT_MAX:,} characters at the most."
)
"""Why a name can't be read: a header longer than `NAME_SENT_MAX`, one that holds a
character outside ASCII, or a percent-encoding that isn't UTF-8. Words that never repeat
it."""

NAMED_IN = "header.document-name"
"""Where a name that can't be read or kept is, as a refusal's `errors` say it."""

GONE = 499
"""The status of the response to a client that hung up while its file was read, as some
servers write it: no status of HTTP's own says it, and nobody reads it."""

NOT_YOURS: dict[int | str, dict[str, Any]] = {
    404: {"description": "You have no document with this id."}
}

NO_PASSAGE = "You have no document with this id, or it has no passage at this position."
"""Why a passage isn't read, in one sentence whichever it was: a document the account
hasn't got, another account's, one deleted, or one of its own with no passage there.
Nothing asks which."""

NO_PASSAGE_HERE: dict[int | str, dict[str, Any]] = {404: {"description": NO_PASSAGE}}


class DocumentOut(Described):
    """A document you uploaded: what it is, never what it holds."""

    id: uuid.UUID
    """The document's id, which `GET` and `DELETE /api/documents/{document_id}` take."""
    name: str
    """The name it was uploaded with, on one line: without a folder's path before it and
    without the characters that change the direction a text is shown in, each line break
    or other control character a space, and spaces in a row one."""
    kind: Kind
    """What kind of file it is, told by its bytes: `pdf`, `docx`, a Word file, or `text`,
    which Markdown and any other plain text in UTF-8 are."""
    byte_count: int
    """How long the file is, in bytes."""
    uploaded_at: datetime
    state: State
    """Where it is: `waiting` from its upload, until Actio has read it; then `embedding`,
    read and cut into passages, each of which is being turned into a vector, the numbers
    by which a passage is found by what it means; then `ready`, every passage with its
    vector; or `failed`, not read, or its passages not embedded, which `failed_for` says
    why. A failed document is never read again: delete it, and upload the file again, or
    another. Left alone, it is deleted once an hour has passed since its upload, as
    every document that no question brought is."""
    failed_for: FailedFor | None
    """Why a `failed` document wasn't read, and nothing for any other: `locked`, a PDF
    that needs a password to open; `unreadable`, a file that couldn't be read as its
    kind, damaged or not what it began as; `no_text`, read, and no text was found in it,
    as in a scan, whose pages are pictures; `too_long`, more than 2,000,000 characters of
    text, or more than 10,000 passages, of which nothing is kept; `too_slow`, not read
    within a minute; `error`, a fault of Actio's own, or a model that couldn't embed its
    passages, after which uploading it again may help."""

    @classmethod
    def of(cls, document: Document) -> "DocumentOut":
        return cls(
            id=document.id,
            name=document.name,
            kind=document.kind,
            byte_count=document.byte_count,
            uploaded_at=document.uploaded_at,
            state=document.state,
            failed_for=document.failed_for,
        )


class PassageOut(Described):
    """A passage of one of your documents, with its text: a part of the document's text,
    as Actio cut it when it read the file, which a turn's model is shown each of its
    lines after `> `."""

    document_id: uuid.UUID
    """The document's id."""
    position: int
    """Which of the document's passages it is, in the document's order, from 0: as a
    turn's record names a passage its model was shown."""
    page: int | None
    """The page of a PDF its first character is on, from 1; nothing for a Word file or a
    text."""
    heading: str | None
    """The headings above it, outermost first, joined by ` > `; nothing for a passage
    under none."""
    text: str
    """Its text, as it was read from the file, its white space tidied: a line break where
    the file had one, and a blank line between paragraphs. Plain text, never markdown or
    HTML made into anything: show it as it is."""

    @classmethod
    def of(cls, passage: Passage) -> "PassageOut":
        return cls(
            document_id=passage.document_id,
            position=passage.position,
            page=passage.page,
            heading=passage.heading,
            text=passage.text,
        )


class DocumentList(Described):
    documents: list[DocumentOut]
    """Your documents, newest first."""
    at_most: int
    """How many documents your plan lets you keep at once: 0 for a plan that allows
    none, and on an installation that reads no documents, having no model that embeds
    them. A document of an account that has more, as a guest's are after it logs in to
    its account, is kept all the same: only a new upload is refused."""
    bytes_at_most: int
    """The largest file taken, in bytes, the same on every plan. Check a file's length
    against it before sending it: a larger one is refused, and some browsers can't read
    the refusal of one sent whole."""


@router.post(
    "",
    status_code=201,
    response_model=DocumentOut,
    responses={
        403: {
            "description": "Your plan allows no documents; or this installation reads none,"
            " having no model that embeds them."
        },
        409: {
            "description": "You have as many documents as your plan allows, or more. Delete"
            " one first."
        },
        413: {"description": "The file is larger than `bytes_at_most` of `GET /api/documents`."},
        415: {
            "description": "The file is none of the kinds Actio reads: PDF, Word (.docx), and"
            " Markdown or other plain text in UTF-8."
        },
        401: {
            "description": "No session, or it has ended; or its account was gone by the time"
            " the file had come, as when it logged in from another tab. Nothing is kept."
        },
        422: {
            "description": "`Document-Name` is missing, is longer than 8,192 characters as it"
            " was sent, holds a character outside ASCII, or a percent-encoding that isn't"
            " UTF-8; or nothing of the name is left once it is made one line, or it is longer"
            " than 255 characters; or the file is empty. `errors` names the member that is"
            " wrong."
        },
        429: {
            "description": "Too many uploads in a short time. `Retry-After` says how long to wait."
        },
        503: {"description": "Uploads can't be counted right now, so this one is refused."},
    },
    openapi_extra={
        "requestBody": {
            "description": "The file itself, as it is, of at most 10 MB. Its type isn't read:"
            " the file's kind is told by its bytes.",
            "required": True,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def upload_document(
    request: Request,
    document_name: Annotated[
        str,
        Header(
            description="The file's name, as it is to be shown, percent-encoded as UTF-8, as"
            " `encodeURIComponent` writes it: what follows the last `/` or `\\` of it, on one"
            " line, 1 to 255 characters. A header, and never the address, so that no server's"
            " log of the addresses it was asked holds it."
        ),
    ],
    principal: CurrentPrincipal,
    db: Database,
    usage: Usage,
    limits: Limits,
    catalog: Models,
    now: Now,
    new_id: NewId,
) -> DocumentOut | Response:
    """Upload a document, a PDF, a Word file (.docx), Markdown or plain text, as the
    request's body, with its name in `Document-Name`. It is `waiting` to be read: its
    `state` says when its text has been, and when its passages are ready.

    It is kept while a conversation of yours holds it, one of whose questions brought it,
    and is deleted with the last such conversation you delete. One that no question has
    brought is deleted once an hour has passed since its upload: send it with a question
    within the hour. Until then it counts against your plan's number, as every document
    of yours does.

    In this order: 422 for a name that can't be read or kept, which counts no attempt;
    403 when your plan allows no documents, or when this installation reads none, having
    no model that embeds them, which counts none either; then the attempt is counted,
    and 429 after too many uploads in a short time, of which nothing of the file is
    read. 413 for a file over 10 MB, by the length the request says before
    any of it is read, or once more than that has come; 422 for an empty one; 415 for one
    that is none of the kinds; 409 when you have as many documents as your plan allows,
    or more; 401 when your account was gone by then. Nothing is kept then."""
    kept_as = documents.cleaned(_name_sent(document_name))
    if kept_as is None:
        raise Problem(422, NAME_RULE, errors=[{"where": NAMED_IN, "problem": NAME_RULE}])
    plan = usage.plans.plan_for(is_guest=principal.is_guest, own_plan=principal.own_plan)
    if plan.documents == 0:
        raise Problem(403, no_documents_on(plan))
    if catalog.embedder is None:
        raise Problem(403, NOT_READ_HERE)
    # Counted before any of the file is read, kept or refused, as a question is.
    await limits.upload(principal.user_id)
    if _says_too_long(request):
        raise Problem(413, TOO_LARGE)
    try:
        content = await _read(request)
    except ClientDisconnect:
        # Nobody reads this, and nothing is kept: the server sends nothing to a
        # connection that is gone.
        return Response(status_code=GONE)
    if not content:
        raise Problem(422, EMPTY, errors=[{"where": "body", "problem": EMPTY}])
    kind = documents.kind_of(content)
    if kind is None:
        raise Problem(415, NOT_A_KIND)
    try:
        kept = await documents.keep(
            db,
            user_id=principal.user_id,
            name=kept_as,
            kind=kind,
            content=content,
            at_most=plan.documents,
            document_id=new_id(),
            now=now,
        )
    except documents.TooManyDocumentsError as error:
        raise Problem(409, _too_many(error.held, error.at_most, plan.title)) from None
    except documents.AccountGoneError:
        # Its session was there when it came, and went with its account meanwhile.
        raise Problem(401, NEEDS_A_SESSION) from None
    await db.commit()
    return DocumentOut.of(kept)


@router.get("")
async def list_documents(
    principal: CurrentPrincipal, db: Database, usage: Usage, catalog: Models
) -> DocumentList:
    """Your documents, newest first, how many your plan lets you keep at once, none where
    this installation reads no documents, and the largest file taken."""
    plan = usage.plans.plan_for(is_guest=principal.is_guest, own_plan=principal.own_plan)
    found = await documents.listed(db, principal.user_id)
    return DocumentList(
        documents=[DocumentOut.of(document) for document in found],
        at_most=0 if catalog.embedder is None else plan.documents,
        bytes_at_most=MAX_BYTES,
    )


@router.get("/{document_id}", responses=NOT_YOURS)
async def get_document(
    document_id: uuid.UUID, principal: CurrentPrincipal, db: Database
) -> DocumentOut:
    """One of your documents: what it is, never what it holds."""
    found = await documents.one(db, document_id=document_id, user_id=principal.user_id)
    if found is None:
        raise Problem(404, "You have no document with this id.")
    return DocumentOut.of(found)


@router.delete("/{document_id}", status_code=204, responses=NOT_YOURS)
async def delete_document(
    document_id: uuid.UUID, principal: CurrentPrincipal, db: Database
) -> None:
    """Delete one of your documents, and the file with it. There is no way back."""
    if not await documents.delete_one(db, document_id=document_id, user_id=principal.user_id):
        raise Problem(404, "You have no document with this id.")
    await db.commit()


@router.get("/{document_id}/passages/{position}", responses=NO_PASSAGE_HERE)
async def get_passage(
    document_id: uuid.UUID,
    position: Annotated[
        int,
        # A document is cut into `PASSAGES_AT_MOST` passages at the most: no position is
        # that or more, and a number the database's integer can't hold never reaches it.
        Path(
            ge=0,
            lt=reading.PASSAGES_AT_MOST,
            description="Which of the document's passages, from 0, in the document's order:"
            " the `position` a turn's record names it by.",
        ),
    ],
    principal: CurrentPrincipal,
    db: Database,
) -> PassageOut:
    """One passage of one of your documents, with its text as Actio cut it when it read
    the file, which a turn's model is shown each of its lines after `> `: whatever state
    the document is in, once its reading has cut it into passages.
    404 for a document you haven't got, or that is gone, and for a passage it hasn't
    got, in the same words: a turn's record goes on naming a passage of a document
    deleted since, which can't be read any more."""
    found = await documents.passage(
        db, document_id=document_id, position=position, user_id=principal.user_id
    )
    if found is None:
        raise Problem(404, NO_PASSAGE)
    return PassageOut.of(found)


def no_documents_on(plan: Plan) -> str:
    """Why a plan's account can't upload a document."""
    return f'Your plan, "{plan.title}", allows no documents.'


def _name_sent(header: str) -> str:
    """The name `Document-Name` says, percent-decoded as UTF-8, strictly: 422, in words
    that never repeat it, for a header longer than `NAME_SENT_MAX`, before any of it is
    decoded, for a character outside ASCII, which no percent-encoding writes, and for a
    percent-encoding that isn't UTF-8. A `+` is a plus, as `encodeURIComponent` writes
    one."""
    if len(header) > NAME_SENT_MAX or not header.isascii():
        raise Problem(422, NAME_SENT, errors=[{"where": NAMED_IN, "problem": NAME_SENT}])
    try:
        return unquote(header, errors="strict")
    except UnicodeDecodeError:
        raise Problem(422, NAME_SENT, errors=[{"where": NAMED_IN, "problem": NAME_SENT}]) from None


def _says_too_long(request: Request) -> bool:
    """Whether the request says a body longer than `MAX_BYTES`. One that says no length,
    or one that can't be read, says nothing: what it sends is counted as it comes."""
    said = request.headers.get("content-length", "")
    return said.isdecimal() and int(said) > MAX_BYTES


async def _read(request: Request) -> bytearray:
    """The request's body, read piece by piece into one buffer, whatever length it said:
    413 at the first piece that would take it past `MAX_BYTES`, which is never added,
    and nothing of it kept. No more than the bound and a piece is read from the client."""
    content = bytearray()
    async for piece in request.stream():
        if len(content) + len(piece) > MAX_BYTES:
            raise Problem(413, TOO_LARGE)
        content += piece
    return content


def _too_many(held: int, at_most: int, title: str) -> str:
    """Why a document isn't kept: the account has as many documents as its plan allows,
    or more, since a guest's are handed to its account when it logs in, and a plan can be
    changed under documents that were kept before."""
    if held == at_most:
        return (
            f'You have {_documents(held)}, as many as your plan, "{title}", allows. Delete one'
            " to upload another."
        )
    to_delete = held - at_most + 1
    return (
        f'You have {_documents(held)}, and your plan, "{title}", allows {at_most}. Delete'
        f" {to_delete} to upload another."
    )


def _documents(count: int) -> str:
    return "1 document" if count == 1 else f"{count} documents"
