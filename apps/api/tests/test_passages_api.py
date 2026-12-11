"""One passage of a document over HTTP (ADR 0063):
`GET /api/documents/{document_id}/passages/{position}`, the account's own, with its text
as it is stored, whatever state its document is in; one 404, in one sentence, for
whatever isn't found; the position held to its bound by the path itself, in the API's
form for a request that is wrong; one statement for the read; and no attempt counted.

A document and its passages are made through the database, as the job that reads a
document writes them (`a_document`). Every text here is made by the test, of fictional
words."""

import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any

import httpx
import pytest
from apps.api.tests.test_conversations import sent
from apps.api.tests.test_search import a_document
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

import actio.app
from actio.api.documents import NO_PASSAGE
from actio.core.rate_limit import Rate
from actio.core.resources import Resources, open_resources
from actio.core.settings import Settings
from actio.knowledge import documents
from actio.knowledge.models import Passage, State
from actio.knowledge.reading import PASSAGES_AT_MOST

pytestmark = pytest.mark.anyio

PROBLEM = "application/problem+json"
DENIZ = {"email": "deniz@example.com", "password": "a long password"}

HANDBOOK = (
    ("Tern 3 > Chain care", "Oil the chain every month with a dry lubricant."),
    ("Tern 3 > Saddle", "The saddle clamp takes five newton metres."),
)
"""A handbook's two sections, a passage each under its headings."""
NOTE = 'Torque "5 Nm" <exactly>, no more.\nThen check it.\n\nA second paragraph.'
"""A note's one passage, under no heading: what a page could take for markup, a line
break and a blank line, as a reading tidies them and stores them."""


@pytest.fixture
def guest(start_app: Any, settings: Settings, migrated: str) -> Any:
    """Call it for a guest's browser, and its account's id, on an app of its own on this
    test's database."""
    assert migrated == settings.database_url.get_secret_value()

    async def make() -> tuple[httpx.AsyncClient, uuid.UUID]:
        browser: httpx.AsyncClient = await start_app(settings)
        started = await browser.post("/api/session/guest")
        assert started.status_code == 201, started.text
        return browser, uuid.UUID(started.json()["id"])

    return make


def at(document_id: uuid.UUID | str, position: int | str) -> str:
    """The address of a passage."""
    return f"/api/documents/{document_id}/passages/{position}"


async def stored(db: AsyncSession, document_id: uuid.UUID) -> list[dict[str, Any]]:
    """The document's passages as their rows have them, by position: what the route is to
    answer, member for member."""
    found = await db.execute(
        select(Passage.document_id, Passage.position, Passage.page, Passage.heading, Passage.text)
        .where(Passage.document_id == document_id)
        .order_by(Passage.position)
    )
    await db.commit()
    return [
        {
            "document_id": str(row.document_id),
            "position": row.position,
            "page": row.page,
            "heading": row.heading,
            "text": row.text,
        }
        for row in found
    ]


# --- The account's own ----------------------------------------------------------------


async def test_a_passage_is_read_member_for_member_as_its_row_has_it(
    guest: Any, db: AsyncSession
) -> None:
    """A PDF's passages, each with its page and its headings, and a note's, with neither:
    each answer exactly the five members its row has, its text as it is stored, `<`, `"`,
    its line break and its blank line among it."""
    browser, me = await guest()
    manual = await a_document(db, me, *HANDBOOK, name="manual.pdf", kind="pdf", pages=[3, 4])
    note = await a_document(db, me, (None, NOTE), name="notes.md")

    read = [await browser.get(at(manual, position)) for position in (0, 1)]
    read_note = await browser.get(at(note, 0))

    assert [response.status_code for response in [*read, read_note]] == [200] * 3
    assert [response.json() for response in read] == await stored(db, manual)
    assert read[1].json() == {
        "document_id": str(manual),
        "position": 1,
        "page": 4,
        "heading": "Tern 3 > Saddle",
        "text": "The saddle clamp takes five newton metres.",
    }
    assert [read_note.json()] == await stored(db, note)
    assert read_note.json() == {
        "document_id": str(note),
        "position": 0,
        "page": None,
        "heading": None,
        "text": NOTE,
    }


async def test_a_guest_reads_its_passage_and_after_its_login_the_account_reads_the_same(
    guest: Any, db: AsyncSession
) -> None:
    """The guest's documents go to its account at its login, and their passages with
    them."""
    account, _ = await guest()
    account.cookies.clear()
    assert (await account.post("/api/account", json=DENIZ)).status_code == 201
    browser, me = await guest()
    handbook = await a_document(db, me, *HANDBOOK)
    before = await browser.get(at(handbook, 1))

    logged_in = await browser.post("/api/session", json=DENIZ)
    after = await browser.get(at(handbook, 1))

    assert before.status_code == 200, before.text
    assert logged_in.status_code == 200, logged_in.text
    assert after.status_code == 200, after.text
    assert after.json() == before.json()
    assert after.json()["text"] == "The saddle clamp takes five newton metres."


@pytest.mark.parametrize("state", ["embedding", "failed"])
async def test_a_passage_of_a_document_that_isnt_ready_is_read(
    guest: Any, db: AsyncSession, state: State
) -> None:
    """A passage that is there is its owner's to read, whatever its document's state:
    one still being embedded, and one whose embedding failed, which keeps the passages
    its reading cut."""
    browser, me = await guest()
    handbook = await a_document(db, me, *HANDBOOK, state=state)

    read = await browser.get(at(handbook, 0))

    assert read.status_code == 200, read.text
    assert read.json()["text"] == "Oil the chain every month with a dry lubricant."


async def test_reading_a_passage_counts_no_attempt(
    start_app: Any, settings: Settings, migrated: str, db: AsyncSession
) -> None:
    """With every limit on how often something is tried at one an hour, a passage is
    read as often as it is asked for. The control: the guest's session was that
    address's one of the hour."""
    assert migrated == settings.database_url.get_secret_value()
    limits = [name for name in Settings.model_fields if name.startswith("limit_")]
    once = settings.model_copy(update=dict.fromkeys(limits, Rate.parse("1/hour")))
    browser: httpx.AsyncClient = await start_app(once)
    started = await browser.post("/api/session/guest")
    assert started.status_code == 201, started.text
    handbook = await a_document(db, uuid.UUID(started.json()["id"]), *HANDBOOK)

    read = [await browser.get(at(handbook, 0)) for _ in range(4)]

    assert [response.status_code for response in read] == [200] * 4
    assert len(limits) >= 7
    browser.cookies.clear()
    assert (await browser.post("/api/session/guest")).status_code == 429


# --- What isn't found -----------------------------------------------------------------


async def test_another_accounts_passage_is_not_found_in_the_words_of_a_document_nobody_has(
    guest: Any, db: AsyncSession
) -> None:
    mine, me = await guest()
    theirs, _ = await guest()
    handbook = await a_document(db, me, *HANDBOOK)

    refused = await theirs.get(at(handbook, 0))
    nobodys = await theirs.get(at(uuid.uuid4(), 0))

    assert (refused.status_code, refused.headers["content-type"]) == (404, PROBLEM)
    assert (
        refused.json()
        == nobodys.json()
        == {
            "type": "about:blank",
            "title": "Not Found",
            "status": 404,
            "detail": NO_PASSAGE,
        }
    )
    assert NO_PASSAGE == "You have no document with this id, or it has no passage at this position."
    assert (await mine.get(at(handbook, 0))).status_code == 200


async def test_a_passage_past_the_last_of_a_waiting_document_or_of_a_deleted_one_is_not_found(
    guest: Any, db: AsyncSession
) -> None:
    """Each in the one sentence: the account's own document with no passage at that
    position, one that has none yet, being `waiting`, and one deleted, by the same request
    that was answered before its delete."""
    browser, me = await guest()
    handbook = await a_document(db, me, *HANDBOOK)
    waiting = await a_document(db, me, state="waiting")
    read = await browser.get(at(handbook, 1))

    past = await browser.get(at(handbook, 2))
    not_read_yet = await browser.get(at(waiting, 0))
    deleted = await browser.delete(f"/api/documents/{handbook}")
    gone = await browser.get(at(handbook, 1))

    assert read.status_code == 200, read.text
    assert deleted.status_code == 204
    for refused in (past, not_read_yet, gone):
        assert (refused.status_code, refused.headers["content-type"]) == (404, PROBLEM)
        assert refused.json()["detail"] == NO_PASSAGE


# --- The position's bound -------------------------------------------------------------


@pytest.mark.parametrize(
    ("position", "problem"),
    [
        ("-1", "Input should be greater than or equal to 0"),
        ("abc", "Input should be a valid integer, unable to parse string as an integer"),
        ("1.5", "Input should be a valid integer, unable to parse string as an integer"),
        (str(PASSAGES_AT_MOST), f"Input should be less than {PASSAGES_AT_MOST}"),
        ("1" * 30, f"Input should be less than {PASSAGES_AT_MOST}"),
    ],
    ids=["below 0", "a word", "a fraction", "the bound", "thirty digits"],
)
async def test_a_position_that_is_no_whole_number_below_the_bound_is_refused_for_its_form(
    guest: Any, db: AsyncSession, position: str, problem: str
) -> None:
    """Held by the path's parameter itself, before the passage's statement: in the API's
    form for a request that is wrong, naming where, and saying nothing of what was sent
    but the bound, which is the API's own. A number of thirty digits, which the
    database's integer can't hold, never reaches it."""
    browser, me = await guest()
    handbook = await a_document(db, me, *HANDBOOK)

    refused = await browser.get(at(handbook, position))

    assert (refused.status_code, refused.headers["content-type"]) == (422, PROBLEM)
    assert refused.json() == {
        "type": "about:blank",
        "title": "Unprocessable Content",
        "status": 422,
        "detail": "The request doesn't have the expected form.",
        "errors": [{"where": "path.position", "problem": problem}],
    }
    if position != str(PASSAGES_AT_MOST):
        assert position not in refused.text
    assert PASSAGES_AT_MOST == 10_000


async def test_the_last_position_a_document_may_have_is_one_it_hasnt_got_and_not_a_mistake(
    guest: Any, db: AsyncSession
) -> None:
    """9,999 is below the bound: the handbook has no passage there, which is the 404."""
    browser, me = await guest()
    handbook = await a_document(db, me, *HANDBOOK)

    refused = await browser.get(at(handbook, PASSAGES_AT_MOST - 1))

    assert refused.status_code == 404
    assert refused.json()["detail"] == NO_PASSAGE


async def test_a_document_id_that_is_no_uuid_is_refused_for_its_form(guest: Any) -> None:
    browser, _ = await guest()

    refused = await browser.get(at("velora-manual", 0))

    assert (refused.status_code, refused.headers["content-type"]) == (422, PROBLEM)
    assert [error["where"] for error in refused.json()["errors"]] == ["path.document_id"]
    assert "velora-manual" not in refused.text


# --- One statement ----------------------------------------------------------------------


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


@contextmanager
def sent_by(resources: Resources) -> Iterator[list[tuple[str, Any]]]:
    """The statements an app sends to the database meanwhile, on any of its connections,
    each with what it was sent with."""
    statements: list[tuple[str, Any]] = []

    def note(*args: Any) -> None:
        # before_cursor_execute(conn, cursor, statement, parameters, …)
        statements.append((args[2], args[3]))

    engine = resources.engine.sync_engine
    event.listen(engine, "before_cursor_execute", note)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", note)


def selected(statement: str) -> str:
    """What a `SELECT` takes: its text before its `FROM`."""
    return statement.split(" FROM ", 1)[0]


async def test_the_read_is_one_statement_beyond_the_sessions_and_never_names_a_vector_or_words(
    guest: Any, db: AsyncSession, resources_opened: list[Resources]
) -> None:
    """Over HTTP, the passage's request sends one statement more than a request that
    reads the session alone; and that one, the function's own, names the account's id
    and takes neither a passage's vector nor its words."""
    browser, me = await guest()
    [resources] = resources_opened
    handbook = await a_document(db, me, *HANDBOOK)
    assert (await browser.get("/api/me")).status_code == 200

    with sent_by(resources) as the_sessions:
        assert (await browser.get("/api/me")).status_code == 200
    with sent_by(resources) as the_passages:
        assert (await browser.get(at(handbook, 1))).status_code == 200
    with sent(db) as statements:
        found = await documents.passage(db, document_id=handbook, position=1, user_id=me)
    await db.commit()

    assert len(the_passages) == len(the_sessions) + 1
    assert found is not None
    assert found.text == "The saddle clamp takes five newton metres."
    [(statement, parameters)] = statements
    assert statement == the_passages[-1][0]
    assert selected(statement).startswith("SELECT passages.")
    assert "JOIN documents" in statement
    for column in ("embedding", "words"):
        assert column not in statement
    assert me in parameters.values()
