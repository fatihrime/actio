"""Documents over HTTP: uploading one as the request's body, its name in a header,
listing, reading and deleting an account's documents, and each refusal of an upload, in
its order, keeping nothing.

Every file here is made by the test, of fictional words. A body the test must see read,
or not read, is sent in pieces from a generator of the test's own, which notes each piece
the app takes."""

import asyncio
import socket
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import quote, quote_plus

import httpx
import pytest
from apps.api.tests.test_cli import logging_put_back
from apps.api.tests.test_documents import other_zip
from apps.api.tests.test_embedding_job import as_kept
from apps.api.tests.test_reading_job import NOON, queued
from prometheus_client.parser import text_string_to_metric_families
from sqlalchemy import Float, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import QueuePool

import actio.app
from actio import cli, worker
from actio.api.dependencies import NEEDS_A_SESSION
from actio.api.documents import (
    EMPTY,
    NAME_RULE,
    NAME_SENT,
    NAME_SENT_MAX,
    NO_PASSAGE,
    NOT_A_KIND,
    NOT_READ_HERE,
    PATH,
    TOO_LARGE,
)
from actio.catalog import Catalog
from actio.core import jobs
from actio.core.database import create_engine, create_session_factory
from actio.core.ids import new_id
from actio.core.rate_limit import Rate
from actio.core.resources import Resources, open_resources
from actio.core.settings import Settings
from actio.knowledge import base
from actio.knowledge.documents import MAX_BYTES, READ
from actio.knowledge.embedding import EMBED, as_embedded
from actio.knowledge.models import Document, DocumentContent, Passage
from actio.knowledge.reading import PASSAGES_AT_MOST
from actio_fakellm.app import vector_of

pytestmark = pytest.mark.anyio

PROBLEM = "application/problem+json"
PATIENCE_S = 5.0
"""How long a test waits for the app to get somewhere. It takes milliseconds; this only
keeps a broken app from hanging the run."""
DENIZ = {"email": "deniz@example.com", "password": "a long password"}

PDF = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n1 0 obj << /Title (Velora Cycles) >> endobj\n"
"""The first bytes of a PDF: all that the kind is told by."""
MANUAL = b"# Velora Cycles\n\nThe saddle clamp takes 5 Nm.\n"
"""A Markdown file: text."""
UTF_16 = "Velora Cycles".encode("utf-16")
"""Text in UTF-16: none of the kinds."""


class Sent:
    """A body sent in pieces, from a generator that notes how much of it the app took:
    `pieces` of `size` bytes each. `held` makes the generator wait, after its first piece,
    until the test lets it go (`go`), having said that it waits (`reached`)."""

    def __init__(self, pieces: int, size: int = 64 * 1024, *, held: bool = False) -> None:
        self.pieces = pieces
        self.size = size
        self.taken = 0
        """How many bytes the app has taken."""
        self.held = held
        self.reached = asyncio.Event()
        self.go = asyncio.Event()

    async def body(self) -> AsyncIterator[bytes]:
        for at in range(self.pieces):
            if at == 1 and self.held:
                self.reached.set()
                await self.go.wait()
            self.taken += self.size
            yield b"a" * self.size


def tight(settings: Settings, rate: str) -> Settings:
    """These settings with uploads at `rate`, such as `"1/hour"`."""
    return settings.model_copy(update={"limit_uploads_per_user": Rate.parse(rate)})


async def rows(db: AsyncSession) -> tuple[int, int]:
    """How many documents, and how many files, the database has."""
    found = (
        await db.scalar(select(func.count()).select_from(Document)) or 0,
        await db.scalar(select(func.count()).select_from(DocumentContent)) or 0,
    )
    await db.commit()  # the next look starts from what the database has then
    return found


NAMED_IN = "header.document-name"
"""Where a refusal of a document's name says it is wrong."""


def named(name: str) -> dict[str, str]:
    """The header that says `name`, percent-encoded as UTF-8, as a page's
    `encodeURIComponent` writes it, but for the five signs that leaves as they are, which
    this encodes: the same name, once decoded."""
    return {"Document-Name": quote(name, safe="")}


def uploading(
    browser: httpx.AsyncClient,
    content: Any = MANUAL,
    name: str | None = "Velora manual.md",
    headers: dict[str, Any] | None = None,
) -> Any:
    """Upload `content` under `name` (`named`), or with no name for `None`, with
    `headers` over them, and a time limit: a broken app could wait for a body for ever."""
    sent = (named(name) if name is not None else {}) | (headers or {})
    return asyncio.wait_for(browser.post(PATH, content=content, headers=sent), PATIENCE_S)


@pytest.fixture
def uploads(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any
) -> Callable[..., Any]:
    """Call it for a guest's browser on an app whose plans let a guest and an account
    keep `documents` documents each, three unless told, at uploads of `rate`, if
    given."""
    assert migrated == settings.database_url.get_secret_value()

    async def guest(documents: int | None = 3, *, rate: str | None = None) -> httpx.AsyncClient:
        browser: httpx.AsyncClient = await start_app(
            tight(settings, rate) if rate else settings, plans=plans_with(documents=documents)
        )
        assert (await browser.post("/api/session/guest")).status_code == 201
        return browser

    return guest


# --- The main path --------------------------------------------------------------------


async def test_a_document_is_uploaded_listed_read_and_deleted(
    uploads: Any, server_ids: Any, db: AsyncSession
) -> None:
    browser = await uploads()

    made = await uploading(browser, PDF, "Velora Cycles manual.pdf")
    listed = await browser.get(PATH)
    read = await browser.get(f"{PATH}/{server_ids.number(1)}")
    deleted = await browser.delete(f"{PATH}/{server_ids.number(1)}")
    after = await browser.get(PATH)
    read_after = await browser.get(f"{PATH}/{server_ids.number(1)}")

    assert made.status_code == 201, made.text
    document = {
        "id": str(server_ids.number(1)),
        "name": "Velora Cycles manual.pdf",
        "kind": "pdf",
        "byte_count": len(PDF),
        "uploaded_at": "2026-11-10T12:00:00Z",
        "state": "waiting",
        "failed_for": None,
    }
    assert made.json() == document
    assert listed.json() == {"documents": [document], "at_most": 3, "bytes_at_most": MAX_BYTES}
    assert read.json() == document
    assert deleted.status_code == 204
    assert after.json() == {"documents": [], "at_most": 3, "bytes_at_most": MAX_BYTES}
    assert (read_after.status_code, read_after.headers["content-type"]) == (404, PROBLEM)
    assert read_after.json()["detail"] == "You have no document with this id."
    assert await rows(db) == (0, 0)


async def test_the_list_is_newest_first(uploads: Any, clock: Any) -> None:
    browser = await uploads()
    first = (await uploading(browser, name="first.md")).json()
    clock.advance(minutes=1)
    second = (await uploading(browser, name="second.md")).json()

    listed = (await browser.get(PATH)).json()

    assert [document["name"] for document in listed["documents"]] == ["second.md", "first.md"]
    assert [document["id"] for document in listed["documents"]] == [second["id"], first["id"]]


@pytest.mark.parametrize(
    ("content", "named", "sent_as", "kind"),
    [
        (PDF, "notes.txt", "text/plain", "pdf"),
        (MANUAL, "manual.pdf", "application/pdf", "text"),
        (MANUAL, "manual", "application/octet-stream", "text"),
    ],
    ids=["a PDF named as text", "text named as a PDF", "text named as nothing"],
)
async def test_the_kind_is_told_by_the_bytes_whatever_the_name_or_the_type(
    uploads: Any, content: bytes, named: str, sent_as: str, kind: str
) -> None:
    browser = await uploads()

    made = await uploading(browser, content, named, headers={"Content-Type": sent_as})

    assert made.status_code == 201, made.text
    assert (made.json()["name"], made.json()["kind"]) == (named, kind)


def the_documents_jobs(resources: Resources, catalog: Catalog) -> list[jobs.Job]:
    """The jobs that read a document and embed its passages, as the worker lists them,
    with the models of the app under test: the fake model embeds."""
    return [
        job
        for job in worker.listed(resources, catalog, clock=lambda: NOON)
        if job.name in {READ, EMBED}
    ]


async def test_an_upload_is_read_by_the_worker_and_its_document_says_so(
    uploads: Any,
    settings: Settings,
    migrated: str,
    work_through: Any,
    db: AsyncSession,
    catalog: Catalog,
) -> None:
    """Each upload defers the job that reads it, with the document's id. A worker of the
    test runs the jobs as the worker lists them, with the real reader and the app's own
    model that embeds: the Markdown file is `ready`, with its passage under its heading,
    and the file that begins as a PDF and isn't one is `failed`, `unreadable`."""
    browser = await uploads()
    manual = (await uploading(browser, MANUAL, "Velora manual.md")).json()
    broken = (await uploading(browser, PDF, "Velora broken.pdf")).json()
    assert [(made["state"], made["failed_for"]) for made in (manual, broken)] == [
        ("waiting", None)
    ] * 2
    assert await queued(migrated) == [
        (READ, {"document_id": manual["id"]}),
        (READ, {"document_id": broken["id"]}),
    ]

    async with open_resources(settings) as resources:
        await work_through(*the_documents_jobs(resources, catalog))

    read = (await browser.get(f"{PATH}/{manual['id']}")).json()
    failed = (await browser.get(f"{PATH}/{broken['id']}")).json()
    assert read == manual | {"state": "ready"}
    assert failed == broken | {"state": "failed", "failed_for": "unreadable"}
    assert (await browser.get(PATH)).json()["documents"] == [failed, read]
    found = await db.execute(
        select(Passage.position, Passage.heading, Passage.text).where(
            Passage.document_id == uuid.UUID(manual["id"])
        )
    )
    assert [tuple(row) for row in found] == [(0, "Velora Cycles", "The saddle clamp takes 5 Nm.")]
    assert await queued(migrated) == []  # each succeeded, and was deleted


SECTIONS = (
    b"# Saddle\n\nThe saddle clamp takes five newton metres.\n\n"
    b"# Chain\n\nOil the chain every month with a dry lubricant.\n\n"
    b"# Tyres\n\nPump the tyres to four bar before a long ride.\n"
)
"""A Markdown file of three sections: a passage each, under its heading."""


async def test_an_uploads_passages_are_embedded_by_the_model_and_found_by_their_meaning(
    uploads: Any,
    settings: Settings,
    work_through: Any,
    db: AsyncSession,
    catalog: Catalog,
) -> None:
    """Through the queue, with the app's own `Catalog.embedder`, the fake model, whose
    vector of a text is made of its words: each passage's vector is the fake's for what
    is embedded of it, and the passage nearest a question's vector is the one that
    shares its words."""
    browser = await uploads()
    made = (await uploading(browser, SECTIONS, "Velora care.md")).json()

    async with open_resources(settings) as resources:
        await work_through(*the_documents_jobs(resources, catalog))

    assert (await browser.get(f"{PATH}/{made['id']}")).json()["state"] == "ready"
    found = await db.execute(
        select(Passage.heading, Passage.text, Passage.embedding)
        .where(Passage.document_id == uuid.UUID(made["id"]))
        .order_by(Passage.position)
    )
    headings: list[str | None] = []
    for heading, said, vector in found:
        headings.append(heading)
        assert vector is not None
        assert as_kept(vector) == as_kept(vector_of(as_embedded(said, heading=heading)))
    assert headings == ["Saddle", "Chain", "Tyres"]
    question = vector_of(as_embedded("How tight is the saddle clamp?"))
    nearest = await db.scalars(
        select(Passage.heading)
        .where(Passage.document_id == uuid.UUID(made["id"]))
        .order_by(Passage.embedding.op("<=>", return_type=Float())(question))
    )
    assert nearest.first() == "Saddle"


async def test_an_upload_refused_defers_nothing(uploads: Any, migrated: str) -> None:
    browser = await uploads(1)
    assert (await uploading(browser)).status_code == 201

    refused = [(await uploading(browser, content)).status_code for content in (MANUAL, UTF_16, b"")]

    assert refused == [409, 415, 422]
    assert [name for name, _ in await queued(migrated)] == [READ]


async def test_the_bytes_are_kept_exactly_as_they_came(
    uploads: Any, server_ids: Any, db: AsyncSession
) -> None:
    browser = await uploads()
    content = b"\xef\xbb\xbf" + "Sele kelepçesi: 5 Nm.\r\n".encode() * 1_000

    assert (await uploading(browser, content)).status_code == 201

    kept = await db.scalar(
        select(DocumentContent.content).where(DocumentContent.document_id == server_ids.number(1))
    )
    assert kept == content


# --- The name --------------------------------------------------------------------------

NAMED = {
    "a path": ("C:\\Users\\deniz\\Velora manual.pdf", "Velora manual.pdf"),
    "a line break": ("Velora\nmanual.pdf", "Velora manual.pdf"),
    "U+0000": ("manual\x00.pdf", "manual\ufffd.pdf"),
    "255 characters": ("x" * 255, "x" * 255),
    "letters outside ASCII": (
        "Sele kelep\u00e7esi: \u0130zmir.md",
        "Sele kelep\u00e7esi: \u0130zmir.md",
    ),
    "a plus": ("a+b.md", "a+b.md"),
    "an override of the direction": ("Velora\u202efdp.exe", "Velorafdp.exe"),
}


@pytest.mark.parametrize("case", NAMED)
async def test_a_name_is_kept_as_one_line_without_its_path(uploads: Any, case: str) -> None:
    browser = await uploads()
    written, kept = NAMED[case]

    made = await uploading(browser, PDF, written)

    assert made.status_code == 201, made.text
    assert made.json()["name"] == kept


@pytest.mark.parametrize(
    "name",
    ["x" * 256, "Velora/", "\n\t ", ""],
    ids=["256 characters", "a folder", "blank", "empty"],
)
async def test_a_name_that_cant_be_kept_is_refused_in_words_that_never_repeat_it(
    uploads: Any, name: str, db: AsyncSession
) -> None:
    browser = await uploads()

    refused = await uploading(browser, PDF, name)

    assert (refused.status_code, refused.headers["content-type"]) == (422, PROBLEM)
    assert refused.json()["detail"] == NAME_RULE
    assert refused.json()["errors"] == [{"where": NAMED_IN, "problem": NAME_RULE}]
    assert NAME_RULE == (
        "A document's name is 1 to 255 characters, once a folder's path before it, its line"
        " breaks, its other control characters and the characters that change its direction"
        " are taken out."
    )
    if name.strip():
        assert name not in refused.text
    assert await rows(db) == (0, 0)


@pytest.mark.parametrize(
    "header",
    [
        "Sele kelepçesi.md".encode(),
        "manual%FF.md",
        "manual%C3.md",
        "%E2%82.md",
        "x/" * ((NAME_SENT_MAX - 2) // 2) + "abc",
    ],
    ids=[
        "UTF-8 not percent-encoded",
        "a byte no UTF-8 has",
        "a character cut short",
        "a character cut short before more",
        "a character more than the longest read",
    ],
)
async def test_a_name_that_cant_be_read_is_refused_in_words_that_never_repeat_it(
    uploads: Any, header: str | bytes, db: AsyncSession
) -> None:
    """A character outside ASCII, which no percent-encoding writes, a percent-encoding
    that isn't UTF-8, and a header of 8,193 characters, one more than is read: whatever
    it would have come to, since nothing of it is decoded. Nothing of it is guessed at."""
    browser = await uploads()

    refused = await uploading(browser, PDF, None, headers={"Document-Name": header})

    assert (refused.status_code, refused.headers["content-type"]) == (422, PROBLEM)
    assert refused.json() == {
        "type": "about:blank",
        "title": "Unprocessable Content",
        "status": 422,
        "detail": NAME_SENT,
        "errors": [{"where": NAMED_IN, "problem": NAME_SENT}],
    }
    assert NAME_SENT == (
        "A document's name goes in the Document-Name header, percent-encoded as UTF-8, as"
        " encodeURIComponent writes it, in 8,192 characters at the most."
    )
    assert await rows(db) == (0, 0)


@pytest.mark.parametrize(
    ("header", "kept"),
    [
        ("Sele%20kelep%C3%A7esi%3A%205%20Nm.md", "Sele kelepçesi: 5 Nm.md"),
        ("a+b.md", "a+b.md"),
        ("a%2Bb.md", "a+b.md"),
        ("100%.md", "100%.md"),
        ("x/" * ((NAME_SENT_MAX - 2) // 2) + "ab", "ab"),
    ],
    ids=[
        "as encodeURIComponent writes it",
        "a plus",
        "a plus encoded",
        "a lone percent sign",
        "the longest that is read, 8,192 characters",
    ],
)
async def test_a_name_is_read_from_its_header_as_utf_8_and_a_plus_is_a_plus(
    uploads: Any, header: str, kept: str
) -> None:
    browser = await uploads()

    made = await uploading(browser, PDF, None, headers={"Document-Name": header})

    assert made.status_code == 201, made.text
    assert made.json()["name"] == kept


async def test_an_upload_without_a_name_is_refused_for_its_form(uploads: Any) -> None:
    browser = await uploads()

    refused = await uploading(browser, PDF, None)

    assert refused.status_code == 422
    assert [error["where"] for error in refused.json()["errors"]] == [NAMED_IN]


ACCESS_LINE = 'POST /api/documents HTTP/1.1" '
"""What uvicorn's access line of an upload holds: its path, and no query."""


async def test_no_line_of_the_log_holds_a_documents_name(
    serve: Any,
    catalog: Catalog,
    plans_with: Any,
    settings: Settings,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Over a real server, with the API's own log config, as the `api` role sets it up,
    access lines and all, and Actio's own lines down to the finest, `debug`: an upload
    kept and three refused, and no line holds the name, as it was written or encoded
    either way. The server's access line writes a request's path with its query, so a
    name sent in the query was in it."""
    name = "Velora Cycles private notes.md"
    finest = settings.model_copy(update={"log_level": "debug"})
    with logging_put_back():
        address = await serve(
            catalog, plans=plans_with(documents=1), log_config=cli._log_config(finest)
        )
        async with httpx.AsyncClient(base_url=address) as browser:
            assert (await browser.post("/api/session/guest")).status_code == 201
            answered = [
                (await uploading(browser, content, name)).status_code
                for content in (MANUAL, MANUAL, UTF_16, b"")
            ]
        captured = capsys.readouterr()
    written = captured.out + captured.err

    assert answered == [201, 409, 415, 422]
    assert written.count(ACCESS_LINE) == 4, written
    for said in (name, quote(name, safe=""), quote_plus(name), "private notes"):
        assert said not in written


# --- What is refused, in its order, keeping nothing --------------------------------------


async def test_an_account_whose_plan_allows_none_is_refused_and_counts_no_attempt(
    uploads: Any, db: AsyncSession
) -> None:
    """A guest too may upload when its plan allows it: here the same guest, on an app
    whose plans allow none, then on one whose plans allow three, with one upload an hour.
    Nor does a name that can't be kept count."""
    refusing = await uploads(None, rate="1/hour")
    taking = await uploads(3, rate="1/hour")
    taking.cookies = refusing.cookies

    none = [await uploading(refusing, PDF) for _ in range(2)]
    unnamed = await uploading(taking, PDF, "")
    made = await uploading(taking, PDF)
    paced = await uploading(taking, PDF)

    assert [(response.status_code, response.json()["detail"]) for response in none] == [
        (403, 'Your plan, "Guest", allows no documents.')
    ] * 2
    assert unnamed.status_code == 422
    assert made.status_code == 201, made.text
    assert paced.status_code == 429
    assert (await refusing.get(PATH)).json()["at_most"] == 0
    assert await rows(db) == (1, 1)


async def test_an_installation_with_no_model_that_embeds_keeps_no_documents(
    uploads: Any, start_app: Any, settings: Settings, plans_with: Any, offer: Any, db: AsyncSession
) -> None:
    """Its models file names none: an upload is refused right after a plan that allows
    none would be, in words of its own, counting no attempt and reading nothing of the
    file, and the list says that none may be kept. Here the same guest, on an app whose
    catalog has no model that embeds, also with plans that allow none, then on one whose
    has, with one upload an hour."""
    _, without = offer()
    assert without.embedder is None
    refusing = await start_app(
        tight(settings, "1/hour"), catalog=without, plans=plans_with(documents=3)
    )
    no_plan = await start_app(tight(settings, "1/hour"), catalog=without, plans=plans_with())
    taking = await uploads(3, rate="1/hour")
    refusing.cookies = no_plan.cookies = taking.cookies
    sent = Sent(4)

    refused = [await uploading(refusing, sent.body()), await uploading(refusing, PDF)]
    by_the_plan = await uploading(no_plan, PDF)
    made = await uploading(taking, PDF)

    assert [(response.status_code, response.json()["detail"]) for response in refused] == [
        (403, NOT_READ_HERE)
    ] * 2
    assert (by_the_plan.status_code, by_the_plan.json()["detail"]) == (
        403,
        'Your plan, "Guest", allows no documents.',
    )
    assert NOT_READ_HERE == (
        "This installation reads no documents: it has no model that embeds them."
    )
    assert sent.taken == 0
    assert made.status_code == 201, made.text
    assert (await refusing.get(PATH)).json()["at_most"] == 0
    assert (await taking.get(PATH)).json()["at_most"] == 3
    assert await rows(db) == (1, 1)


async def test_past_the_pace_nothing_of_the_file_is_read_and_nothing_kept(
    uploads: Any, db: AsyncSession
) -> None:
    browser = await uploads(rate="1/hour")
    assert (await uploading(browser)).status_code == 201
    sent = Sent(4)

    refused = await uploading(browser, sent.body())

    assert (refused.status_code, refused.headers["content-type"]) == (429, PROBLEM)
    assert refused.json()["detail"] == "Too many uploads in a short time. Try again in 60 minutes."
    assert refused.headers["Retry-After"] == "3600"
    assert sent.taken == 0
    assert await rows(db) == (1, 1)


async def test_uploads_are_paced_for_each_account_on_its_own(
    uploads: Any, db: AsyncSession
) -> None:
    """One upload an hour: one account's second is refused, and another account's first,
    after it, is kept."""
    one = await uploads(rate="1/hour")
    another = await uploads(rate="1/hour")

    answered = [
        (await uploading(one)).status_code,
        (await uploading(one)).status_code,
        (await uploading(another)).status_code,
    ]

    assert answered == [201, 429, 201]
    assert await rows(db) == (2, 2)


async def test_an_account_gone_while_its_file_came_is_answered_as_no_session(
    uploads: Any, db: AsyncSession
) -> None:
    """As a guest that logged in to its account from another tab, or that the sweep
    deleted, while its body is held half-way: the 401 of a request without a session,
    and nothing kept."""
    browser = await uploads()
    me = (await browser.get("/api/me")).json()["id"]
    sent = Sent(4, held=True)

    asking = asyncio.create_task(uploading(browser, sent.body()))
    try:
        await asyncio.wait_for(sent.reached.wait(), PATIENCE_S)
        await db.execute(text("DELETE FROM users WHERE id = :id"), {"id": me})
        await db.commit()
    finally:
        sent.go.set()
    refused = await asking

    assert (refused.status_code, refused.headers["content-type"]) == (401, PROBLEM)
    assert refused.json()["detail"] == NEEDS_A_SESSION
    assert await rows(db) == (0, 0)


async def test_a_body_said_too_long_is_refused_before_any_of_it_is_read(
    uploads: Any, db: AsyncSession
) -> None:
    browser = await uploads()
    sent = Sent(4)

    refused = await uploading(browser, sent.body(), headers={"Content-Length": str(MAX_BYTES + 1)})

    assert (refused.status_code, refused.headers["content-type"]) == (413, PROBLEM)
    assert refused.json()["detail"] == TOO_LARGE
    assert sent.taken == 0
    assert await rows(db) == (0, 0)


@pytest.mark.parametrize(
    "said", [None, "1024"], ids=["no length said", "a length smaller than what is sent"]
)
async def test_a_body_past_the_bound_is_read_no_further_and_nothing_kept(
    uploads: Any, db: AsyncSession, said: str | None
) -> None:
    """Read in pieces, of 64 KiB here: the bound falls inside the 153rd, after which the
    app takes none, of the 200 sent."""
    browser = await uploads()
    sent = Sent(200)

    refused = await uploading(
        browser, sent.body(), headers={"Content-Length": said} if said else None
    )

    assert refused.status_code == 413
    assert refused.json()["detail"] == TOO_LARGE
    assert sent.taken == (MAX_BYTES // sent.size + 1) * sent.size
    assert await rows(db) == (0, 0)


async def test_a_file_of_exactly_the_bound_is_kept_and_one_byte_more_is_not(
    uploads: Any, db: AsyncSession
) -> None:
    browser = await uploads()

    largest = await uploading(browser, b"a" * MAX_BYTES, "largest.txt")
    over = await uploading(browser, b"a" * (MAX_BYTES + 1), "over.txt")

    assert largest.status_code == 201, largest.text
    assert largest.json()["byte_count"] == MAX_BYTES == 10_000_000
    assert (over.status_code, over.json()["detail"]) == (413, TOO_LARGE)
    assert TOO_LARGE == "This file is too large: Actio takes a document of at most 10 MB."
    assert await rows(db) == (1, 1)


@pytest.mark.parametrize(
    ("content", "status", "detail"),
    [
        (b"", 422, EMPTY),
        (UTF_16, 415, NOT_A_KIND),
        (b"Velora\x00Cycles", 415, NOT_A_KIND),
        (other_zip(), 415, NOT_A_KIND),
    ],
    ids=["no bytes", "UTF-16", "text that holds U+0000", "an archive that is no Word file"],
)
async def test_a_file_that_is_none_of_the_kinds_or_nothing_is_refused_and_not_kept(
    uploads: Any, db: AsyncSession, content: bytes, status: int, detail: str
) -> None:
    browser = await uploads()

    refused = await uploading(browser, content)

    assert (refused.status_code, refused.headers["content-type"]) == (status, PROBLEM)
    assert refused.json()["detail"] == detail
    assert await rows(db) == (0, 0)


async def test_the_words_of_the_kinds_and_of_no_bytes() -> None:
    assert NOT_A_KIND == (
        "Actio reads PDF, Word (.docx), Markdown and plain text files. This file is none of these."
    )
    assert EMPTY == "This file is empty."


async def test_an_account_at_its_plans_number_uploads_no_more(
    uploads: Any, db: AsyncSession
) -> None:
    browser = await uploads(2)
    assert (await uploading(browser)).status_code == 201
    assert (await uploading(browser)).status_code == 201

    refused = await uploading(browser)

    assert (refused.status_code, refused.headers["content-type"]) == (409, PROBLEM)
    assert refused.json()["detail"] == (
        'You have 2 documents, as many as your plan, "Guest", allows. Delete one to upload another.'
    )
    assert await rows(db) == (2, 2)


async def test_an_account_with_the_one_document_its_plan_allows_is_told_of_one(
    uploads: Any,
) -> None:
    browser = await uploads(1)
    assert (await uploading(browser)).status_code == 201

    refused = await uploading(browser)

    assert refused.json()["detail"] == (
        'You have 1 document, as many as your plan, "Guest", allows. Delete one to upload another.'
    )


async def until_waiting_for_a_lock(db: AsyncSession, transactions: int) -> None:
    """Until `transactions` transactions on this test's database wait for a lock another
    holds, as Postgres says. With a time limit: the test fails if they never do."""
    async with asyncio.timeout(PATIENCE_S):
        while True:
            waiting = await db.scalar(
                text(
                    "SELECT count(DISTINCT pid) FROM pg_locks WHERE NOT granted AND pid IN"
                    " (SELECT pid FROM pg_stat_activity WHERE datname = current_database())"
                )
            )
            await db.commit()  # the next look starts from what the database has then
            if waiting == transactions:
                return
            await asyncio.sleep(0.01)


async def test_two_uploads_at_once_one_short_of_the_plans_number_keep_one(
    uploads: Any, db: AsyncSession, migrated: str
) -> None:
    """Each upload counts the account's documents once it holds the account's row: the
    second counts once the first has committed, and finds its document."""
    browser = await uploads(2)
    me = (await browser.get("/api/me")).json()["id"]
    assert (await uploading(browser, name="first.md")).status_code == 201
    engine = create_engine(migrated)
    try:
        async with create_session_factory(engine)() as holder:
            await holder.execute(text("SELECT id FROM users WHERE id = :id FOR UPDATE"), {"id": me})
            asked = [
                asyncio.create_task(uploading(browser, name=name)) for name in ("a.md", "b.md")
            ]
            try:
                await until_waiting_for_a_lock(db, 2)
                assert not any(task.done() for task in asked)
            finally:
                await holder.rollback()  # whatever happened: the row is let go
            async with asyncio.timeout(PATIENCE_S):
                answered = await asyncio.gather(*asked)
    finally:
        await engine.dispose()

    assert sorted(response.status_code for response in answered) == [201, 409]
    assert await rows(db) == (2, 2)


# --- No connection while the body is read ---------------------------------------------


@pytest.fixture
def resources_opened(monkeypatch: pytest.MonkeyPatch) -> list[Resources]:
    """The resources of each app started from now on, in the order they were opened."""
    opened: list[Resources] = []

    @asynccontextmanager
    async def noting(settings: Settings) -> AsyncIterator[Resources]:
        async with open_resources(settings) as resources:
            opened.append(resources)
            yield resources

    monkeypatch.setattr(actio.app, "open_resources", noting)
    return opened


async def test_no_connection_to_the_database_is_held_while_the_body_is_read(
    uploads: Any, resources_opened: list[Resources]
) -> None:
    """A body can come slowly, and the pool's ten connections are every request's: the
    session's read has ended its transaction, and the next begins once the file is
    whole. Held after its first piece, which the app has taken."""
    browser = await uploads()
    [resources] = resources_opened
    pool = resources.engine.pool
    assert isinstance(pool, QueuePool)
    sent = Sent(4, held=True)

    asking = asyncio.create_task(uploading(browser, sent.body()))
    try:
        await asyncio.wait_for(sent.reached.wait(), PATIENCE_S)
        held_meanwhile = pool.checkedout()
        taken_meanwhile = sent.taken
    finally:
        sent.go.set()
    made = await asking

    assert (held_meanwhile, taken_meanwhile) == (0, sent.size)
    assert made.status_code == 201, made.text
    assert made.json()["byte_count"] == 4 * sent.size


# --- Whose a document is ----------------------------------------------------------------


async def test_another_accounts_document_is_not_found_not_deleted_and_not_listed(
    uploads: Any, db: AsyncSession
) -> None:
    mine = await uploads()
    theirs = await uploads()
    made = (await uploading(mine)).json()

    read = await theirs.get(f"{PATH}/{made['id']}")
    deleted = await theirs.delete(f"{PATH}/{made['id']}")
    listed = (await theirs.get(PATH)).json()

    assert (read.status_code, deleted.status_code) == (404, 404)
    assert read.json()["detail"] == deleted.json()["detail"] == "You have no document with this id."
    assert listed["documents"] == []
    assert (await mine.get(f"{PATH}/{made['id']}")).json() == made
    assert await rows(db) == (1, 1)


async def test_a_document_of_the_knowledge_base_is_found_by_no_guest_and_no_account(
    uploads: Any, db: AsyncSession
) -> None:
    """A document of no account, the installation's (ADR 0080), `ready`, with a passage:
    for a guest and for an account, not listed, and its read, its delete and its
    passage's read 404, in the words of one that isn't there; and it is there still."""
    guest = await uploads()
    account = await uploads()
    account.cookies.clear()
    assert (await account.post("/api/account", json=DENIZ)).status_code == 201
    loaded = await base.put(db, [base.File("returns.md", "text", MANUAL)], new_id=new_id, now=NOON)
    [document] = loaded.kept
    db.add(Passage(document_id=document.id, position=0, text="Returns within 30 days."))
    document.state = "ready"
    await db.commit()
    its = f"{PATH}/{document.id}"

    for browser in (guest, account):
        listed = (await browser.get(PATH)).json()
        read = await browser.get(its)
        deleted = await browser.delete(its)
        passage = await browser.get(f"{its}/passages/0")

        assert listed["documents"] == []
        assert (read.status_code, deleted.status_code, passage.status_code) == (404, 404, 404)
        assert (
            read.json()["detail"]
            == deleted.json()["detail"]
            == "You have no document with this id."
        )
        assert passage.json()["detail"] == NO_PASSAGE
    assert await rows(db) == (1, 1)


async def test_a_document_nobody_has_is_not_found(uploads: Any) -> None:
    browser = await uploads()

    assert (await browser.get(f"{PATH}/{uuid.uuid4()}")).status_code == 404
    assert (await browser.delete(f"{PATH}/{uuid.uuid4()}")).status_code == 404


async def test_a_guests_documents_are_its_accounts_after_its_login_and_still_count(
    uploads: Any,
) -> None:
    """The account has one already; the guest two, which go with it, and nothing refuses
    them: a new upload is refused then, and told how many to delete."""
    account = await uploads(2)
    account.cookies.clear()
    assert (await account.post("/api/account", json=DENIZ)).status_code == 201
    assert (await uploading(account, name="account's.md")).status_code == 201
    guest = await uploads(2)
    for name in ("one.md", "two.md"):
        assert (await uploading(guest, name=name)).status_code == 201

    logged_in = await guest.post("/api/session", json=DENIZ)
    listed = (await guest.get(PATH)).json()
    refused = await uploading(guest, name="three.md")

    assert logged_in.status_code == 200, logged_in.text
    assert sorted(document["name"] for document in listed["documents"]) == [
        "account's.md",
        "one.md",
        "two.md",
    ]
    assert listed["at_most"] == 2
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        'You have 3 documents, and your plan, "Member", allows 2. Delete 2 to upload another.',
    )


async def test_every_route_needs_a_session(client: httpx.AsyncClient) -> None:
    some = uuid.uuid4()
    asked = [
        await client.post(PATH, headers=named("a.md"), content=MANUAL),
        await client.get(PATH),
        await client.get(f"{PATH}/{some}"),
        await client.delete(f"{PATH}/{some}"),
        await client.get(f"{PATH}/{some}/passages/0"),
    ]

    assert [response.status_code for response in asked] == [401] * 5


# --- A client that hangs up -------------------------------------------------------------


def counted(text_format: str) -> dict[tuple[str, str, str], float]:
    """The requests an app's `/metrics` says it answered, by method, route and status."""
    return {
        (sample.labels["method"], sample.labels["route"], sample.labels["status"]): sample.value
        for family in text_string_to_metric_families(text_format)
        if family.name == "actio_http_requests"
        for sample in family.samples
    }


async def test_an_upload_whose_client_hangs_up_keeps_nothing_and_is_no_mistake(
    serve: Any, catalog: Catalog, plans_with: Any, db: AsyncSession
) -> None:
    """Over a real connection, closed in the middle of the body: the app answers nobody,
    as the empty 499 a server writes for it, and never the 500 of a mistake of its own."""
    address = await serve(catalog, plans=plans_with(documents=3))
    async with httpx.AsyncClient(base_url=address) as browser:
        assert (await browser.post("/api/session/guest")).status_code == 201
        [(cookie, token)] = browser.cookies.items()
        host, port = address.removeprefix("http://").split(":")
        with socket.create_connection((host, int(port)), timeout=PATIENCE_S) as connection:
            connection.sendall(
                f"POST {PATH} HTTP/1.1\r\nHost: {host}\r\nDocument-Name: half.md\r\n"
                f"Cookie: {cookie}={token}\r\nContent-Length: 5000000\r\n\r\n".encode()
                + b"a" * 100_000
            )
        async with asyncio.timeout(PATIENCE_S):
            while (said := counted((await browser.get("/metrics")).text)).get(
                ("POST", PATH, "499")
            ) is None:
                assert ("POST", PATH, "500") not in said
                await asyncio.sleep(0.01)

    assert said[("POST", PATH, "499")] == 1
    assert ("POST", PATH, "500") not in said
    assert await rows(db) == (0, 0)


# --- The API's description ------------------------------------------------------------


async def test_the_routes_and_the_body_of_an_upload_are_in_the_api_description(
    client: httpx.AsyncClient,
) -> None:
    description = (await client.get("/api/openapi.json")).json()
    paths = description["paths"]
    schemas = description["components"]["schemas"]

    def said(where: dict[str, Any]) -> str:
        """A description, on one line."""
        return " ".join(str(where["description"]).split())

    named = {
        (path, method): operation["operationId"]
        for path, methods in paths.items()
        for method, operation in methods.items()
        if path.startswith(PATH)
    }
    upload = paths[PATH]["post"]

    assert named == {
        (PATH, "post"): "upload_document",
        (PATH, "get"): "list_documents",
        (f"{PATH}/{{document_id}}", "get"): "get_document",
        (f"{PATH}/{{document_id}}", "delete"): "delete_document",
        (f"{PATH}/{{document_id}}/passages/{{position}}", "get"): "get_passage",
    }
    # The file is the body, as it is: no JSON and no form.
    assert upload["requestBody"]["required"] is True
    assert upload["requestBody"]["content"] == {
        "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
    }
    assert "told by its bytes" in said(upload["requestBody"])
    # Its name in a header, and nothing in the address, which a server's log writes.
    [name] = upload["parameters"]
    assert (name["name"], name["in"], name["required"]) == ("document-name", "header", True)
    assert "percent-encoded as UTF-8" in said(name)
    assert "on one line, 1 to 255 characters" in said(name)
    assert {"201", "401", "403", "409", "413", "415", "422", "429", "503"} == set(
        upload["responses"]
    )
    for status in ("403", "409", "413", "415", "422", "429", "503"):
        assert said(upload["responses"][status]), status
    assert "gone by the time the file had come" in said(upload["responses"]["401"])
    assert "having no model that embeds them" in said(upload["responses"]["403"])
    assert "a percent-encoding that isn't UTF-8" in said(upload["responses"]["422"])
    for path, method in ((f"{PATH}/{{document_id}}", "get"), (f"{PATH}/{{document_id}}", "delete")):
        assert said(paths[path][method]["responses"]["404"]) == "You have no document with this id."
    listed = schemas["DocumentList"]["properties"]
    assert "Check a file's length against it before sending it" in said(listed["bytes_at_most"])
    assert "0 for a plan that allows none" in said(listed["at_most"])
    assert "on an installation that reads no documents" in said(listed["at_most"])
    document = schemas["DocumentOut"]
    assert document["properties"]["kind"]["enum"] == ["pdf", "docx", "text"]
    assert document["properties"]["state"]["enum"] == ["waiting", "embedding", "ready", "failed"]
    assert "`embedding`, read and cut into passages" in said(document["properties"]["state"])
    assert [option.get("enum") for option in document["properties"]["failed_for"]["anyOf"]] == [
        ["locked", "unreadable", "no_text", "too_long", "too_slow", "error"],
        None,
    ]
    assert "delete it, and upload the file again" in said(document["properties"]["state"])
    assert "content" not in document["properties"]
    for member, about in document["properties"].items():
        if member != "uploaded_at":
            assert about.get("description"), member
    # One passage, with its text, and nothing else of the document: no vector, no words.
    passage = paths[f"{PATH}/{{document_id}}/passages/{{position}}"]["get"]
    assert said(passage["responses"]["404"]) == NO_PASSAGE
    assert passage["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/PassageOut"
    }
    position = next(found for found in passage["parameters"] if found["name"] == "position")
    assert (position["in"], position["required"]) == ("path", True)
    assert position["schema"]["minimum"] == 0
    assert position["schema"]["exclusiveMaximum"] == PASSAGES_AT_MOST
    assert "the `position` a turn's record names it by" in said(position)
    shown = schemas["PassageOut"]
    members = {"document_id", "position", "page", "heading", "text"}
    assert set(shown["properties"]) == set(shown["required"]) == members
    assert [member for member, about in shown["properties"].items() if not said(about)] == []
    assert "never markdown or HTML made into anything" in said(shown["properties"]["text"])
