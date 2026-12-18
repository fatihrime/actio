"""A document's end (ADR 0060), against a real Postgres: a conversation's delete takes
the documents its questions brought that no other conversation holds, and never waits for
a document's row; the worker's job clears away, a batch a run, the documents no question's
attachment names that were uploaded an hour ago or longer. Below the API, and through it
for the conversation's delete, the plan's place it frees, and a document two conversations
hold.

A test names what it expects by counting the rows of `documents`, `document_contents`,
`passages` and `attachments` (`rows`). The job's listing, its clock and its line in the
log are `test_worker.py`'s. Every text here is made by the test, of fictional words."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from apps.api.tests.test_conversations import Talk, sent, someone, started
from apps.api.tests.test_documents import NOON, an_account
from apps.api.tests.test_documents_api import uploading
from apps.api.tests.test_search import a_document
from apps.api.tests.test_turns_documents_api import (
    CHAIN,
    DONE,
    HANDBOOK,
    Chat,
    attached,
    embedding,  # noqa: F401 - a fixture, which pytest finds by its name here
    guest,  # noqa: F401 - a fixture, which pytest finds by its name here
    last_said,
)
from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from actio.chat import attachments, conversations
from actio.chat.models import Attachment, Conversation
from actio.core.database import create_engine, create_session_factory
from actio.core.ids import new_id
from actio.knowledge.models import Document, DocumentContent, Passage, State
from actio_llm import TextDelta

pytestmark = pytest.mark.anyio

PATIENCE_S = 5.0
"""How long a test waits for the database to get somewhere. It takes milliseconds; this
only keeps a rule that waits for a row it should pass over from hanging the run."""

AN_HOUR = timedelta(hours=1)
"""How long a document no question brought is kept after its upload, as the rule says it:
written here, and not read from the code, so that a test holds the number too."""

LONG_AGO = NOON - timedelta(days=365)


async def a_file(
    db: AsyncSession,
    user_id: uuid.UUID | None,
    *,
    uploaded_at: datetime = NOON,
    state: State = "ready",
    name: str = "handbook.md",
    document_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """A document of the account `user_id`, or of none for `None`, the installation's
    knowledge base's, as an upload, its reading and its embedding
    leave one: its bytes, and two passages with their vectors, `state`, uploaded at
    `uploaded_at`, under `document_id`, or an id of its own. Committed. Its id."""
    document_id = await a_document(
        db, user_id, *HANDBOOK, name=name, state=state, document_id=document_id
    )
    await db.execute(
        update(Document).where(Document.id == document_id).values(uploaded_at=uploaded_at)
    )
    await db.execute(
        insert(DocumentContent).values(document_id=document_id, content=b"# Chain\n\nOil it.\n")
    )
    await db.commit()
    return document_id


async def brought(db: AsyncSession, user_id: uuid.UUID, *document_ids: uuid.UUID) -> Conversation:
    """A conversation of the account `user_id` whose first question brought
    `document_ids`, in their order, as a question's attach leaves them. Committed."""
    conversation = await started(db, user_id)
    question = await Talk(db, conversation).ask(CHAIN)
    db.add_all(
        Attachment(
            conversation_id=conversation.id,
            message_id=question.id,
            document_id=document_id,
            position=position,
        )
        for position, document_id in enumerate(document_ids)
    )
    await db.commit()
    return conversation


async def rows(db: AsyncSession) -> tuple[int, int, int, int]:
    """How many documents, files, passages and attachments the database has."""
    counted = (
        await count(db, Document),
        await count(db, DocumentContent),
        await count(db, Passage),
        await count(db, Attachment),
    )
    await db.commit()  # the next look starts from what the database has then
    return counted


async def count(db: AsyncSession, model: type) -> int:
    return await db.scalar(select(func.count()).select_from(model)) or 0


async def left(db: AsyncSession) -> set[uuid.UUID]:
    """The ids of the documents the database has."""
    found = set((await db.scalars(select(Document.id))).all())
    await db.commit()
    return found


def one_line(statement: str) -> str:
    return " ".join(statement.split())


# --- A conversation's delete --------------------------------------------------------------


async def test_a_conversations_delete_takes_the_document_its_question_brought(
    db: AsyncSession,
) -> None:
    """With its bytes, its passages and its attachment, in four statements: the documents
    its questions brought, read; the conversation, deleted; their rows, taken without a
    wait, by a statement of its own; and of those, the ones no attachment names,
    deleted by a second statement that asks it itself. Never one statement for both: it
    would ask its question before it took a row, and never again."""
    me = await someone(db)
    handbook = await a_file(db, me)
    conversation = await brought(db, me, handbook)
    assert await rows(db) == (1, 1, 2, 1)

    with sent(db) as statements:
        await conversations.delete(db, conversation)
    await db.commit()

    assert await rows(db) == (0, 0, 0, 0)
    assert await count(db, Conversation) == 0
    said = [one_line(statement) for statement, _ in statements]
    assert len(said) == 4, said
    assert said[0].startswith("SELECT DISTINCT attachments.document_id FROM attachments WHERE")
    assert said[1].startswith("DELETE FROM conversations WHERE")
    assert said[2].startswith("SELECT documents.id FROM documents WHERE")
    assert said[2].endswith("ORDER BY documents.id FOR UPDATE SKIP LOCKED")
    assert "attachments" not in said[2]
    assert said[3].startswith("DELETE FROM documents WHERE")
    assert "NOT (EXISTS (SELECT * FROM attachments" in said[3]


async def test_a_conversations_delete_takes_a_document_on_two_branches_and_one_brought_twice(
    db: AsyncSession,
) -> None:
    """A document brought by a first question and by its wording on a branch beside it,
    and one brought by two questions of the same branch: each read once, and both go."""
    me = await someone(db)
    chain, saddle = await a_file(db, me), await a_file(db, me, name="saddle.md")
    conversation = await started(db, me)
    talk = Talk(db, conversation)
    first = await talk.ask(CHAIN)
    next_one = await talk.ask("And the saddle?", await talk.answer("Monthly.", first))
    reworded = await talk.ask("How often must I oil the chain?")  # beside the first
    db.add_all(
        Attachment(
            conversation_id=conversation.id,
            message_id=question,
            document_id=document,
            position=position,
        )
        for question, document, position in (
            (first.id, chain, 0),
            (first.id, saddle, 1),
            (next_one.id, saddle, 0),
            (reworded.id, chain, 0),
        )
    )
    await db.commit()
    assert sorted(await attachments.brought_in(db, conversation.id)) == sorted([chain, saddle])

    await conversations.delete(db, conversation)
    await db.commit()

    assert await rows(db) == (0, 0, 0, 0)


async def test_a_conversations_delete_leaves_the_documents_its_questions_didnt_bring(
    db: AsyncSession,
) -> None:
    """The account's upload that no question has brought yet, however old, stays: the
    job clears it away by its own upload's time. So does a document of another of the
    account's conversations."""
    me = await someone(db)
    handbook, unsent, elsewhere = (
        await a_file(db, me),
        await a_file(db, me, uploaded_at=LONG_AGO, name="unsent.md"),
        await a_file(db, me, name="elsewhere.md"),
    )
    conversation = await brought(db, me, handbook)
    await brought(db, me, elsewhere)

    await conversations.delete(db, conversation)
    await db.commit()

    assert await left(db) == {unsent, elsewhere}
    assert await rows(db) == (2, 2, 4, 1)


async def test_a_conversations_delete_never_takes_another_accounts_document(
    db: AsyncSession,
) -> None:
    """An attachment of the conversation names another account's document, written here
    by hand: the schema allows it, and the attach never makes it. The attachment goes
    with the conversation, and the document stays, though nothing names it now: the
    rows are taken by the conversation's account too."""
    me, them = await someone(db), await an_account(db)
    theirs = await a_file(db, them)
    conversation = await brought(db, me, theirs)

    await conversations.delete(db, conversation)
    await db.commit()

    assert await left(db) == {theirs}
    assert await rows(db) == (1, 1, 2, 0)


async def test_a_conversations_delete_passes_over_a_document_another_transaction_holds(
    db: AsyncSession, migrated: str
) -> None:
    """A question brings the document in another conversation at that moment, and holds
    its row as the attach does, `FOR KEY SHARE`, until its transaction ends: the delete
    passes over it instead of waiting, and the conversation is gone all the same. Then,
    nothing having brought it, the job clears it once the hour since its upload is
    over, and not before."""
    me = await someone(db)
    handbook = await a_file(db, me)
    conversation = await brought(db, me, handbook)
    engine = create_engine(migrated)
    try:
        async with create_session_factory(engine)() as attaching:
            await attaching.execute(
                select(Document.id)
                .where(Document.id == handbook)
                .with_for_update(read=True, key_share=True)
            )
            try:
                # With a time limit: a delete that waited for the held row would wait
                # for ever, since the other transaction ends only after it.
                async with asyncio.timeout(PATIENCE_S):
                    await conversations.delete(db, conversation)
                    await db.commit()
            finally:
                await attaching.rollback()  # whatever happened: the row is let go
    finally:
        await engine.dispose()

    assert await count(db, Conversation) == 0
    assert await rows(db) == (1, 1, 2, 0)
    assert await attachments.clear_away(db, now=NOON + AN_HOUR - timedelta(microseconds=1)) == []
    assert await attachments.clear_away(db, now=NOON + AN_HOUR) == [handbook]
    await db.commit()
    assert await rows(db) == (0, 0, 0, 0)


async def test_a_conversation_whose_questions_brought_none_sends_nothing_to_documents(
    db: AsyncSession,
) -> None:
    """One statement more than a conversation's delete sent before, the look for the
    documents its questions brought, which finds none; and nothing to `documents`, though
    the account has one that no question brought."""
    me = await someone(db)
    unsent = await a_file(db, me)
    conversation = await brought(db, me)

    with sent(db) as statements:
        await conversations.delete(db, conversation)
    await db.commit()

    said = [one_line(statement) for statement, _ in statements]
    assert len(said) == 2, said
    assert said[0].startswith("SELECT DISTINCT attachments.document_id FROM attachments WHERE")
    assert said[1].startswith("DELETE FROM conversations WHERE")
    assert not any("documents" in statement for statement in said)
    assert await left(db) == {unsent}


async def test_of_the_rows_held_the_second_statement_deletes_none_an_attachment_names(
    db: AsyncSession,
) -> None:
    """The question that a rare race needs asked again, by itself: given the row of a
    document that an attachment names, held as the conversation's delete and the job
    hold theirs, the step that deletes deletes nothing. Of a conversation's delete, the
    test of a document another conversation holds says the same, through the route."""
    me = await someone(db)
    handbook = await a_file(db, me)
    await brought(db, me, handbook)
    await db.execute(select(Document.id).where(Document.id == handbook).with_for_update())

    assert await attachments.delete_unattached(db, [handbook]) == []
    await db.commit()

    assert await rows(db) == (1, 1, 2, 1)


# --- Through the API ----------------------------------------------------------------------


async def test_a_conversations_delete_takes_its_document_through_the_route(
    guest: Any,  # noqa: F811 - the fixture imported above
    lineup: Any,
    db: AsyncSession,
) -> None:
    """Its bytes, its passages and its attachment with it: the document is no longer
    found, nor listed."""
    lineup.add("standard", TextDelta("An answer."), DONE)
    browser, me = await guest()
    handbook = await a_file(db, me)
    chat = Chat(browser)
    assert (await chat.ask(CHAIN, documents=[handbook])).status_code == 200
    assert await rows(db) == (1, 1, 2, 1)

    deleted = await browser.delete(chat.path)

    assert deleted.status_code == 204
    found = await browser.get(f"/api/documents/{handbook}")
    assert (found.status_code, found.json()["detail"]) == (
        404,
        "You have no document with this id.",
    )
    listed = await browser.get("/api/documents")
    assert listed.json()["documents"] == []
    assert await rows(db) == (0, 0, 0, 0)


async def test_a_conversations_delete_frees_the_place_its_document_held_in_the_plan(
    guest: Any,  # noqa: F811 - the fixture imported above
    lineup: Any,
    db: AsyncSession,
) -> None:
    """At the plan's number, three, an upload is refused; once the conversation that
    brought one of the three is deleted, the next is kept."""
    lineup.add("standard", TextDelta("An answer."), DONE)
    browser, me = await guest()
    handbook = await a_file(db, me)
    for name in ("saddle.md", "tyres.md"):
        await a_file(db, me, name=name)
    assert (await uploading(browser)).status_code == 409
    chat = Chat(browser)
    assert (await chat.ask(CHAIN, documents=[handbook])).status_code == 200

    assert (await browser.delete(chat.path)).status_code == 204

    kept = await uploading(browser)
    assert kept.status_code == 201, kept.text
    assert len((await browser.get("/api/documents")).json()["documents"]) == 3


async def test_a_document_another_conversation_holds_stays_and_goes_with_that_one(
    guest: Any,  # noqa: F811 - the fixture imported above
    lineup: Any,
    db: AsyncSession,
) -> None:
    """Two conversations each brought it. The first one's delete leaves it, with the
    second one's attachment, and the second one's next question is answered from it
    still; then the second one's delete takes it."""
    model = lineup.add("standard", TextDelta("An answer."), DONE)
    browser, me = await guest()
    handbook = await a_file(db, me)
    first, second = Chat(browser), Chat(browser)
    assert (await first.ask(CHAIN, documents=[handbook])).status_code == 200
    answered = await second.ask(CHAIN, documents=[handbook])
    assert answered.status_code == 200

    assert (await browser.delete(first.path)).status_code == 204

    assert (await browser.get(f"/api/documents/{handbook}")).status_code == 200
    assert [(chat, document) for chat, _, document, _ in await attached(db)] == [
        (second.id, handbook)
    ]
    later = await second.ask("And the saddle?", after=answered)
    assert later.status_code == 200
    assert last_said(model.requests[-1]).count("<passage ") == 2
    assert await rows(db) == (1, 1, 2, 1)

    assert (await browser.delete(second.path)).status_code == 204

    assert (await browser.get(f"/api/documents/{handbook}")).status_code == 404
    assert await rows(db) == (0, 0, 0, 0)


async def test_the_api_says_how_long_a_document_is_kept(client: httpx.AsyncClient) -> None:
    """The upload's description, the conversation's delete's, and a question's
    documents'."""
    description = (await client.get("/api/openapi.json")).json()
    paths = description["paths"]

    def said(where: dict[str, Any]) -> str:
        """A description, on one line."""
        return " ".join(str(where["description"]).split())

    upload = said(paths["/api/documents"]["post"])
    assert "kept while a conversation of yours holds it" in upload
    assert "deleted with the last such conversation you delete" in upload
    assert "deleted once an hour has passed since its upload" in upload
    deleting = said(paths["/api/conversations/{conversation_id}"]["delete"])
    assert "and the documents its questions brought, unless another conversation" in deleting
    question = said(description["components"]["schemas"]["NewMessage"]["properties"]["documents"])
    assert "deleted with the last such conversation you delete" in question


# --- The job ------------------------------------------------------------------------------


@pytest.mark.parametrize("state", ["waiting", "embedding", "ready", "failed"])
async def test_the_job_clears_a_document_no_question_brought_once_an_hour_is_over(
    db: AsyncSession, state: State
) -> None:
    """Uploaded exactly an hour before the time it is given, or earlier, in any state,
    with its bytes and its passages; one uploaded a microsecond later stays."""
    me = await someone(db)
    now = NOON + timedelta(days=1)
    on_the_hour = await a_file(db, me, uploaded_at=now - AN_HOUR, state=state)
    earlier = await a_file(db, me, uploaded_at=now - AN_HOUR - timedelta(days=1), state=state)
    later = await a_file(db, me, uploaded_at=now - AN_HOUR + timedelta(microseconds=1), state=state)

    cleared = await attachments.clear_away(db, now=now)
    await db.commit()

    assert set(cleared) == {on_the_hour, earlier}
    assert await left(db) == {later}
    assert await rows(db) == (1, 1, 2, 0)


async def test_the_job_keeps_a_document_an_attachment_names_whatever_its_age(
    db: AsyncSession,
) -> None:
    me = await someone(db)
    handbook = await a_file(db, me, uploaded_at=LONG_AGO)
    await brought(db, me, handbook)

    assert await attachments.clear_away(db, now=NOON + timedelta(days=1)) == []
    await db.commit()

    assert await rows(db) == (1, 1, 2, 1)


async def test_a_run_clears_a_batch_at_most_the_oldest_first_counting_only_what_it_may_clear(
    db: AsyncSession,
) -> None:
    """With a batch of two: three documents a conversation holds, older than all the
    others, take no place in it, and the two oldest of the three that nothing brought go
    in one run, whatever the order of their ids; the newest goes in the next."""
    me = await someone(db)
    held = [await a_file(db, me, uploaded_at=NOON + timedelta(minutes=m)) for m in range(3)]
    await brought(db, me, *held)
    # The newest has the smallest id: ordered by id, it would be in the first batch.
    newest, oldest, older = [
        await a_file(
            db, me, uploaded_at=NOON + timedelta(minutes=minute), document_id=new_id(at_ms=at)
        )
        for at, minute in ((1, 6), (2, 4), (3, 5))
    ]
    now = NOON + timedelta(days=1)

    first = await attachments.clear_away(db, now=now, limit=2)
    await db.commit()

    assert set(first) == {oldest, older}
    assert await left(db) == {*held, newest}
    assert await attachments.clear_away(db, now=now, limit=2) == [newest]
    assert await attachments.clear_away(db, now=now, limit=2) == []
    await db.commit()
    assert await left(db) == set(held)


async def test_a_run_takes_its_batch_then_deletes_by_a_second_statement_that_asks_again(
    db: AsyncSession,
) -> None:
    """Two statements, as a conversation's delete ends with: the batch, taken without a
    wait by a statement of its own, which asks whether an attachment names a document so
    that its places are for what it may clear; and the delete, which asks it again
    itself, since the first asked before it held a row. A run that deleted its batch as
    it took it would pass every other test here, and lose the document of a question
    that brought it in that moment."""
    me = await someone(db)
    unsent = await a_file(db, me)

    with sent(db) as statements:
        assert await attachments.clear_away(db, now=NOON + AN_HOUR) == [unsent]
    await db.commit()

    said = [one_line(statement) for statement, _ in statements]
    assert len(said) == 2, said
    assert said[0].startswith("SELECT documents.id FROM documents WHERE documents.uploaded_at <=")
    assert "NOT (EXISTS (SELECT * FROM attachments" in said[0]
    assert "ORDER BY documents.uploaded_at, documents.id LIMIT" in said[0]
    assert said[0].endswith("FOR UPDATE OF documents SKIP LOCKED")
    assert said[1].startswith("DELETE FROM documents WHERE")
    assert "NOT (EXISTS (SELECT * FROM attachments" in said[1]


async def test_a_run_clears_a_hundred_at_the_most_by_itself(db: AsyncSession) -> None:
    """The batch the worker's job takes when nobody names another: of 101 documents that
    no question brought, a hundred go in one run, and the last in the next."""
    me = await someone(db)
    db.add_all(
        Document(
            id=new_id(),
            user_id=me,
            name="unsent.md",
            kind="text",
            byte_count=1,
            uploaded_at=NOON,
            state="ready",
            failed_for=None,
            tries=0,
        )
        for _ in range(101)
    )
    await db.commit()

    first = await attachments.clear_away(db, now=NOON + AN_HOUR)
    await db.commit()

    assert len(first) == 100
    assert await count(db, Document) == 1
    assert len(await attachments.clear_away(db, now=NOON + AN_HOUR)) == 1
    await db.commit()


async def test_a_run_skips_a_document_another_transaction_holds_and_clears_the_rest(
    db: AsyncSession, migrated: str
) -> None:
    """A question attaches one of them at that moment, holding its row as the attach
    does: the run passes over it without waiting, clears the other, and leaves the held
    one for its next run."""
    me = await someone(db)
    taken, free = await a_file(db, me), await a_file(db, me, name="free.md")
    now = NOON + AN_HOUR
    engine = create_engine(migrated)
    try:
        async with create_session_factory(engine)() as attaching:
            await attaching.execute(
                select(Document.id)
                .where(Document.id == taken)
                .with_for_update(read=True, key_share=True)
            )
            try:
                # With a time limit: a run that waited for the held row would wait for
                # ever, since the other transaction ends only after it.
                async with asyncio.timeout(PATIENCE_S):
                    cleared = await attachments.clear_away(db, now=now)
                    await db.commit()
            finally:
                await attaching.rollback()
    finally:
        await engine.dispose()

    assert cleared == [free]
    assert await left(db) == {taken}
    assert await attachments.clear_away(db, now=now) == [taken]


async def test_two_runs_at_once_clear_each_document_once(db: AsyncSession, migrated: str) -> None:
    """The second run begins while the first holds its batch, deleted and not committed:
    it takes the next batch, waiting for nothing, and neither fails."""
    me = await someone(db)
    made = {await a_file(db, me, uploaded_at=NOON + timedelta(minutes=m)) for m in range(4)}
    now = NOON + timedelta(days=1)
    engine = create_engine(migrated)
    try:
        async with create_session_factory(engine)() as beside:
            first = await attachments.clear_away(db, now=now, limit=2)
            async with asyncio.timeout(PATIENCE_S):
                second = await attachments.clear_away(beside, now=now, limit=2)
            await db.commit()
            await beside.commit()
    finally:
        await engine.dispose()

    assert (len(first), len(second)) == (2, 2)
    assert set(first) | set(second) == made
    assert await left(db) == set()


async def test_the_job_goes_by_the_time_it_is_given_never_the_databases(db: AsyncSession) -> None:
    """By the database's clock a document uploaded a month ago is long over its hour, and
    one uploaded a century ahead has none of it behind it: by the time given, the other
    way round, until the time given is an hour past both."""
    me = await someone(db)
    a_month_ago = await a_file(db, me, uploaded_at=NOON)
    ahead = datetime(2126, 11, 10, 12, 0, tzinfo=UTC)
    in_a_century = await a_file(db, me, uploaded_at=ahead, name="ahead.md")

    assert await attachments.clear_away(db, now=NOON + timedelta(minutes=59)) == []
    await db.commit()
    assert await left(db) == {a_month_ago, in_a_century}

    cleared = await attachments.clear_away(db, now=ahead + AN_HOUR)
    await db.commit()
    assert set(cleared) == {a_month_ago, in_a_century}


async def test_the_job_clears_any_accounts_a_guests_and_a_lasting_ones(db: AsyncSession) -> None:
    guests, lasting = await someone(db), await an_account(db)
    made = {await a_file(db, guests), await a_file(db, lasting)}

    cleared = await attachments.clear_away(db, now=NOON + AN_HOUR)
    await db.commit()

    assert set(cleared) == made
    assert await rows(db) == (0, 0, 0, 0)


async def test_the_job_leaves_the_installations_documents_and_clears_an_accounts(
    db: AsyncSession,
) -> None:
    """A document of no account, the knowledge base's (ADR 0080), is older than the hour
    in each of its states, and no attachment names it: it goes only with the next load.
    An account's as old goes, in a batch of one, where the knowledge base's, older by
    their ids, take no place."""
    me = await someone(db)
    knowledge = {
        await a_file(db, None, uploaded_at=LONG_AGO, state=state, name=f"{state}.md")
        for state in ("waiting", "embedding", "ready", "failed")
    }
    unsent = await a_file(db, me, uploaded_at=LONG_AGO)

    cleared = await attachments.clear_away(db, now=NOON + AN_HOUR, limit=1)
    await db.commit()

    assert cleared == [unsent]
    assert await left(db) == knowledge
    assert await attachments.clear_away(db, now=NOON + AN_HOUR) == []
