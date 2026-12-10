"""Turns that answer from documents, over HTTP (ADR 0058): the documents a question
brings, attached to it, and each refusal of them, keeping nothing; the documents of a
turn's branch; what its model is shown; what the guess at its prompt counts; and the
question embedded before the turn begins, each way that fails, with no database
connection held meanwhile.

The models are scripted (`lineup`), so that a test reads what its model was asked
(`ScriptedModel.requests`). The model that embeds is the fake's, the `catalog` fixture's,
whose vector of a text is made of its words alone, through a stand-in that notes what
it is asked and can be held or made to fail (`Embedding`). A document and its passages
are made through the database, `ready` with the fake's vector of each passage, as the
job that embeds them writes it, unless a test makes one otherwise. Every text here is
made by the test, of fictional words.

The search itself, its rankings and their fusion, is `test_search.py`'s."""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Iterable, Sequence
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any, cast

import httpx
import pytest
from apps.api.tests.test_documents import NOON, an_account
from apps.api.tests.test_documents_api import until_waiting_for_a_lock
from apps.api.tests.test_search import a_document
from apps.api.tests.test_turns_api import chunk, count, used_now
from sqlalchemy import CheckConstraint, Table, delete, select
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import QueuePool

import actio.app
from actio.api import turns as turn_routes
from actio.api.problems import Problem
from actio.api.turns import (
    CANT_BE_SEARCHED,
    NO_SUCH_DOCUMENT,
    NOT_READ,
    NOT_SEARCHED_HERE,
    STILL_READ,
    TOO_MANY_PASSAGES,
    found_for,
)
from actio.catalog import Catalog, Embedder
from actio.chat import attachments, context, tree
from actio.chat import turns as turn_rules
from actio.chat.models import Attachment, Conversation, Message, Turn
from actio.chat.parts import TextPart
from actio.chat.turns import Begun
from actio.core.database import create_engine, create_session_factory
from actio.core.ids import new_id
from actio.core.rate_limit import Rate
from actio.core.resources import Resources, open_resources
from actio.core.settings import Settings
from actio.knowledge import search
from actio.knowledge.models import Document, Passage, State
from actio.knowledge.search import Found
from actio.usage.limits import held_for_prompt
from actio.usage.plans import Plans
from actio_fakellm.app import vector_of
from actio_llm import (
    Assistant,
    Finish,
    FinishReason,
    ModelNotFoundError,
    ProviderUnavailableError,
    System,
    TextDelta,
    Usage,
    User,
    prompt_tokens,
)

pytestmark = pytest.mark.anyio

PROBLEM = "application/problem+json"
PATIENCE_S = 5.0
"""How long a test waits for the app to get somewhere. It takes milliseconds; this only
keeps a broken app from hanging the run."""
DONE = Finish(FinishReason.STOP, Usage(input_tokens=5, output_tokens=4))
SECRET = "my door code is 4471"
"""What an error's text may quote: never in the log."""
DENIZ = {"email": "deniz@example.com", "password": "a long password"}

HANDBOOK = (
    ("Chain care", "Oil the chain every month with a dry lubricant."),
    ("Saddle", "The saddle clamp takes five newton metres."),
)
"""A handbook's two sections, a passage each under its heading."""
TYRES = ((None, "Pump the tyres to four bar before a long ride."),)
"""A note of one passage, under no heading."""
CHAIN = "How often do I oil the chain?"
"""A question the handbook's first section answers."""


class Embedding(Embedder):
    """The model that embeds, the fake's, as the `catalog` fixture's `Catalog.embedder`
    asks it: it notes the texts it is asked to embed, waits while it is held, then raises
    `error`, or answers the fake's vectors, cut to `length` numbers when given."""

    def __init__(
        self,
        real: Embedder,
        *,
        error: BaseException | None = None,
        held: bool = False,
        length: int | None = None,
    ) -> None:
        super().__init__(real.client, provider=real.provider, model=real.model)
        self.error = error
        self.length = length
        self.asked: list[list[str]] = []
        self.embedding = asyncio.Event()
        """Set once it has been asked."""
        self.go = asyncio.Event()
        """Lets a held call go on."""
        if not held:
            self.go.set()

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.asked.append(list(texts))
        self.embedding.set()
        await self.go.wait()
        if self.error is not None:
            raise self.error
        vectors = await super().embed(texts)
        return vectors if self.length is None else [vector[: self.length] for vector in vectors]


@pytest.fixture
def embedding(catalog: Catalog) -> Embedding:
    """The fake's model that embeds, noting what it is asked."""
    assert catalog.embedder is not None
    return Embedding(catalog.embedder)


async def a_guest(
    start_app: Any,
    settings: Settings,
    lineup: Any,
    plans: Plans,
    embedder: Embedder | None,
) -> tuple[httpx.AsyncClient, uuid.UUID]:
    """A guest's browser on an app that offers the models of `lineup`, with `embedder`
    as its model that embeds texts, and its account's id."""
    browser: httpx.AsyncClient = await start_app(
        settings, catalog=lineup.catalog(embedder=embedder), plans=plans
    )
    me = (await browser.post("/api/session/guest")).json()["id"]
    return browser, uuid.UUID(me)


@pytest.fixture
def guest(
    start_app: Any,
    settings: Settings,
    migrated: str,
    lineup: Any,
    plans_with: Any,
    embedding: Embedding,
) -> Any:
    """Call it for a guest's browser, and its account's id, on an app that offers the
    models of `lineup`, whose plans let a guest keep three documents, and whose model
    that embeds is `embedder`, the fake's unless told."""
    assert migrated

    async def make(
        embedder: Embedder | None = embedding, *, on: Settings = settings
    ) -> tuple[httpx.AsyncClient, uuid.UUID]:
        plans = plans_with(models=lineup.names, documents=3)
        return await a_guest(start_app, on, lineup, plans, embedder)

    return make


def asking(
    text: str, *, documents: Iterable[uuid.UUID] = (), after: Any = None, **more: Any
) -> dict[str, Any]:
    """The body of a request that asks `text`, under a new message id, bringing
    `documents`, if any. `after` is the answer the question follows: its id, or the
    response that streamed it."""
    if isinstance(after, httpx.Response):
        after = chunk(after, "start")["messageId"]
    message: dict[str, Any] = {"id": str(new_id()), "parts": [{"type": "text", "text": text}]}
    if documents:
        message["documents"] = [str(document) for document in documents]
    return {"message": message, "parent_id": after, **more}


class Chat:
    """One conversation, as a browser would hold it: an id of its own choosing."""

    def __init__(self, browser: httpx.AsyncClient) -> None:
        self.browser = browser
        self.id = new_id()
        self.path = f"/api/conversations/{self.id}"

    async def turn(self, body: dict[str, Any]) -> httpx.Response:
        """Ask, and wait for the whole response, for a time at most."""
        return await asyncio.wait_for(
            self.browser.post(f"{self.path}/turns", json=body), PATIENCE_S
        )

    async def ask(
        self, text: str, *, documents: Iterable[uuid.UUID] = (), after: Any = None, **more: Any
    ) -> httpx.Response:
        return await self.turn(asking(text, documents=documents, after=after, **more))


def last_said(request: Any) -> str:
    """What the last message of a model's request says: the question, and what stands
    before it."""
    last = request.messages[-1]
    assert isinstance(last, User)
    return last.content


def block(
    number: int, document: str, text: str, *, page: int | None = None, under: str | None = None
) -> str:
    """A passage's block, as the rule writes one: its opening line, its text, its end."""
    opening = f'<passage number="{number}" document="{document}"'
    if page is not None:
        opening += f' page="{page}"'
    if under is not None:
        opening += f' under="{under}"'
    return f"{opening}>\n{text}\n</passage>"


async def rows(db: AsyncSession) -> tuple[int, int, int, int]:
    """How many conversations, messages, turns and attachments the database has."""
    counted = (
        await count(db, Conversation),
        await count(db, Message),
        await count(db, Turn),
        await count(db, Attachment),
    )
    await db.commit()  # the next look starts from what the database has then
    return counted


async def attached(db: AsyncSession) -> list[tuple[uuid.UUID, uuid.UUID, uuid.UUID, int]]:
    """Every attachment: its conversation, its question, its document and its position,
    by position."""
    found = await db.execute(
        select(
            Attachment.conversation_id,
            Attachment.message_id,
            Attachment.document_id,
            Attachment.position,
        ).order_by(Attachment.message_id, Attachment.position)
    )
    await db.commit()
    return [tuple(row) for row in found]  # type: ignore[misc]


def told_of_searches(caplog: pytest.LogCaptureFixture) -> list[str]:
    """What the turns' routes logged as warnings, in order."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == "actio.api.turns" and record.levelno == logging.WARNING
    ]


# --- The attach ----------------------------------------------------------------------------


async def test_a_question_brings_documents_and_each_row_says_which_question_and_where(
    guest: Any, lineup: Any, db: AsyncSession
) -> None:
    """Two documents, in the message's order, which the model is shown passages of."""
    model = lineup.add("standard", TextDelta("An answer."), DONE)
    browser, me = await guest()
    handbook = await a_document(db, me, *HANDBOOK, name="handbook.md")
    tyres = await a_document(db, me, *TYRES, name="tyres.md")
    chat = Chat(browser)
    body = asking(CHAIN, documents=[tyres, handbook])

    answered = await chat.turn(body)

    assert answered.status_code == 200, answered.text
    question = uuid.UUID(body["message"]["id"])
    assert await attached(db) == [(chat.id, question, tyres, 0), (chat.id, question, handbook, 1)]
    shown = last_said(model.requests[0])
    assert shown.count("<passage ") == 3
    assert shown.endswith(f"</passage>\n\n{CHAIN}")


@pytest.mark.parametrize("whose", ["another account's", "nobody's"])
async def test_a_document_the_account_hasnt_got_is_not_found_and_nothing_is_kept(
    guest: Any, lineup: Any, db: AsyncSession, embedding: Embedding, whose: str
) -> None:
    """Named by its id, after one that is the account's own: nothing is kept, no
    conversation, question, turn or attachment, no credit held and no model asked. The
    question was embedded, before the turn began, and its vector is thrown away: no row
    keeps one."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    browser, me = await guest()
    mine = await a_document(db, me, *HANDBOOK)
    missing = (
        await a_document(db, await an_account(db), *TYRES)
        if whose == "another account's"
        else new_id()
    )
    passages = await count(db, Passage)

    refused = await Chat(browser).ask(CHAIN, documents=[mine, missing])

    assert (refused.status_code, refused.headers["content-type"]) == (404, PROBLEM)
    assert refused.json() == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": "No such document.",
        "document_id": str(missing),
    }
    assert NO_SUCH_DOCUMENT == "No such document."
    assert await rows(db) == (0, 0, 0, 0)
    assert await used_now(browser) == [(0, 0), (0, 0)]
    assert model.requests == []
    assert embedding.asked == [[CHAIN]]
    assert await count(db, Passage) == passages


@pytest.mark.parametrize(
    ("state", "detail"),
    [("waiting", STILL_READ), ("embedding", STILL_READ), ("failed", NOT_READ)],
)
async def test_a_document_that_isnt_ready_is_refused_by_its_state_and_nothing_is_kept(
    guest: Any, lineup: Any, db: AsyncSession, state: State, detail: str
) -> None:
    model = lineup.add("standard", TextDelta("Never."), DONE)
    browser, me = await guest()
    ready = await a_document(db, me, *HANDBOOK)
    unready = await a_document(db, me, *TYRES, state=state)

    refused = await Chat(browser).ask(CHAIN, documents=[ready, unready])

    assert (refused.status_code, refused.headers["content-type"]) == (409, PROBLEM)
    assert refused.json() == {
        "type": "about:blank",
        "title": "Conflict",
        "status": 409,
        "detail": detail,
        "document_id": str(unready),
        "document_state": state,
    }
    assert await rows(db) == (0, 0, 0, 0)
    assert await used_now(browser) == [(0, 0), (0, 0)]
    assert model.requests == []


def test_the_words_of_a_document_that_isnt_ready() -> None:
    assert STILL_READ == (
        "This document is still being read. Send the message again once it is ready."
    )
    assert NOT_READ == (
        "This document couldn't be read, so no answer can rest on it. Take it out of the message."
    )


async def test_the_first_document_in_the_messages_order_that_is_wrong_is_named(
    guest: Any, lineup: Any, db: AsyncSession
) -> None:
    lineup.add("standard", TextDelta("Never."), DONE)
    browser, me = await guest()
    ready = await a_document(db, me, *HANDBOOK)
    waiting = await a_document(db, me, *TYRES, state="waiting")
    nobodys = new_id()

    first_waiting = await Chat(browser).ask(CHAIN, documents=[ready, waiting, nobodys])
    first_nobodys = await Chat(browser).ask(CHAIN, documents=[ready, nobodys, waiting])

    assert (first_waiting.status_code, first_waiting.json()["document_id"]) == (409, str(waiting))
    assert (first_nobodys.status_code, first_nobodys.json()["document_id"]) == (404, str(nobodys))
    assert await rows(db) == (0, 0, 0, 0)


async def test_a_branch_whose_documents_have_more_passages_than_are_searched_is_refused(
    guest: Any, lineup: Any, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At five passages at the most, where the bound is 20,000: three, then two more on
    the same branch, exactly the bound, are taken, and one more is refused with both
    numbers, keeping nothing of that question. Another branch counts its own."""
    assert search.PASSAGES_AT_MOST == 20_000
    monkeypatch.setattr(search, "PASSAGES_AT_MOST", 5)
    lineup.add("standard", TextDelta("An answer."), DONE)
    browser, me = await guest()
    three = await a_document(db, me, *HANDBOOK, (None, "Ring the bell twice."))
    two = await a_document(db, me, *TYRES, (None, "Pump them again in winter."))
    one = await a_document(db, me, (None, "The bell is on the left."))
    chat = Chat(browser)
    first = await chat.ask(CHAIN, documents=[three])
    second = await chat.ask("And the tyres?", documents=[two], after=first)
    assert (first.status_code, second.status_code) == (200, 200)
    kept = await rows(db)

    refused = await chat.ask("And the bell?", documents=[one], after=second)
    elsewhere = await chat.ask("Where is the bell?", documents=[two, one])

    assert (refused.status_code, refused.headers["content-type"]) == (409, PROBLEM)
    assert refused.json() == {
        "type": "about:blank",
        "title": "Conflict",
        "status": 409,
        "detail": TOO_MANY_PASSAGES,
        "passages": 6,
        "passages_at_most": 5,
    }
    assert TOO_MANY_PASSAGES == (
        "This conversation's documents are more than can be searched for one answer. Start"
        " a new conversation for this document."
    )
    assert elsewhere.status_code == 200  # a first question beside the first: 3 passages
    conversations, messages, turns, attached_before = kept
    assert await rows(db) == (conversations, messages + 2, turns + 1, attached_before + 2)


@pytest.mark.parametrize(
    ("documents", "named"),
    [
        ([new_id() for _ in range(11)], "eleven ids"),
        ([uuid.UUID(int=7)] * 2, "one id twice"),
    ],
    ids=["eleven ids", "one id twice"],
)
async def test_more_than_ten_documents_or_one_twice_is_refused_for_its_form(
    guest: Any, lineup: Any, db: AsyncSession, documents: list[uuid.UUID], named: str
) -> None:
    """Where it is wrong, and never what was sent."""
    lineup.add("standard", TextDelta("Never."), DONE)
    browser, _ = await guest()

    refused = await Chat(browser).ask(CHAIN, documents=documents)

    assert (refused.status_code, refused.headers["content-type"]) == (422, PROBLEM), named
    assert [error["where"] for error in refused.json()["errors"]] == ["body.message.documents"]
    for document in documents:
        assert str(document) not in refused.text
    assert turn_routes.ATTACHED_AT_MOST == 10
    assert await rows(db) == (0, 0, 0, 0)


async def test_a_message_sent_twice_attaches_its_documents_once(
    guest: Any, lineup: Any, db: AsyncSession
) -> None:
    lineup.add("standard", TextDelta("An answer."), DONE)
    browser, me = await guest()
    handbook = await a_document(db, me, *HANDBOOK)
    tyres = await a_document(db, me, *TYRES)
    chat = Chat(browser)
    body = asking(CHAIN, documents=[handbook, tyres])
    assert (await chat.turn(body)).status_code == 200

    again = await chat.turn(body)

    assert (again.status_code, again.json()["detail"]) == (409, "This message was already sent.")
    assert [document for _, _, document, _ in await attached(db)] == [handbook, tyres]


async def test_a_document_deleted_while_a_question_attaches_it_is_one_not_found(
    db: AsyncSession, migrated: str
) -> None:
    """Its delete is under way in another transaction when the question looks it up: the
    lookup waits for the document's row, as Postgres says, and finds none once the delete
    is committed. Not held, the lookup would see the row still, and the attachment's own
    statement would fail at a document that is gone."""
    me = await an_account(db)
    handbook = await a_document(db, me, *HANDBOOK)
    conversation = Conversation(
        id=new_id(),
        user_id=me,
        title="Chain",
        title_by="question",
        created_at=NOON,
        last_active_at=NOON,
    )
    db.add(conversation)
    await db.flush()
    asked = new_id()
    db.add(
        Message(
            id=asked,
            conversation_id=conversation.id,
            parent_id=None,
            role="user",
            parts=[{"type": "text", "text": CHAIN}],
            created_at=NOON,
        )
    )
    await db.commit()
    engine = create_engine(migrated)
    open_session = create_session_factory(engine)
    try:
        async with open_session() as deleting, open_session() as attaching:
            question = await attaching.get(Message, asked)
            assert question is not None
            await deleting.execute(delete(Document).where(Document.id == handbook))
            attach = asyncio.create_task(
                attachments.attach(attaching, question, [handbook], branch=[question], user_id=me)
            )
            try:
                await until_waiting_for_a_lock(db, 1)
            finally:
                await deleting.commit()
            with pytest.raises(attachments.NoSuchDocumentError):
                await asyncio.wait_for(attach, PATIENCE_S)
            await attaching.rollback()
    finally:
        await engine.dispose()

    assert await attached(db) == []


async def test_the_models_check_of_a_position_is_the_databases(db: AsyncSession) -> None:
    """The migration's check, as the database has it, and the model's own, which nothing
    builds a table from and Alembic doesn't compare: a position is from 0 in both."""
    definition = await db.scalar(
        sql(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE conname = 'ck_attachments_position_from_0'"
        )
    )
    declared = [
        str(check.sqltext)
        for check in cast("Table", Attachment.__table__).constraints
        if isinstance(check, CheckConstraint)
    ]

    assert definition is not None
    assert definition.replace('"', "") == "CHECK ((position >= 0))"
    assert declared == ["position >= 0"]


async def test_a_deleted_document_takes_its_attachments_and_is_searched_no_more(
    guest: Any, lineup: Any, db: AsyncSession, embedding: Embedding, clock: Any
) -> None:
    """The conversation's next question is asked as one in a conversation without
    documents: not embedded, and shown nothing of them."""
    model = lineup.add("standard", TextDelta("An answer."), DONE)
    browser, me = await guest()
    handbook = await a_document(db, me, *HANDBOOK)
    chat = Chat(browser)
    first = await chat.ask(CHAIN, documents=[handbook])
    assert len(await attached(db)) == 1

    deleted = await browser.delete(f"/api/documents/{handbook}")
    after = await chat.ask("And the saddle?", after=first)

    assert deleted.status_code == 204
    assert await attached(db) == []
    assert after.status_code == 200
    assert model.requests[1].messages == [
        System(context.instructions(clock.now)),
        User(CHAIN),
        Assistant("An answer."),
        User("And the saddle?"),
    ]
    assert embedding.asked == [[CHAIN]]


async def test_a_deleted_conversation_takes_its_attachments_and_leaves_the_document(
    guest: Any, lineup: Any, db: AsyncSession
) -> None:
    lineup.add("standard", TextDelta("An answer."), DONE)
    browser, me = await guest()
    handbook = await a_document(db, me, *HANDBOOK)
    chat = Chat(browser)
    assert (await chat.ask(CHAIN, documents=[handbook])).status_code == 200

    deleted = await browser.delete(chat.path)

    assert deleted.status_code == 204
    assert await attached(db) == []
    assert (await browser.get(f"/api/documents/{handbook}")).json()["state"] == "ready"


async def test_a_guests_documents_are_searched_still_once_it_logs_in_to_its_account(
    guest: Any, lineup: Any, db: AsyncSession
) -> None:
    """The guest's conversation and its documents go to its account together: the
    conversation's next question is shown their passages."""
    model = lineup.add("standard", TextDelta("An answer."), DONE)
    account, _ = await guest()
    account.cookies.clear()
    assert (await account.post("/api/account", json=DENIZ)).status_code == 201
    browser, me = await guest()
    handbook = await a_document(db, me, *HANDBOOK)
    chat = Chat(browser)
    first = await chat.ask("What does the handbook say?", documents=[handbook])

    logged_in = await browser.post("/api/session", json=DENIZ)
    after = await chat.ask(CHAIN, after=first)

    assert logged_in.status_code == 200, logged_in.text
    assert after.status_code == 200, after.text
    assert "Oil the chain every month" in last_said(model.requests[1])
    owner = await db.scalar(select(Document.user_id).where(Document.id == handbook))
    assert owner == uuid.UUID((await browser.get("/api/me")).json()["id"]) != me


# --- The branch ------------------------------------------------------------------------------


async def test_a_turns_documents_are_those_of_its_branch(
    guest: Any, lineup: Any, db: AsyncSession, embedding: Embedding, clock: Any
) -> None:
    """A later question of the branch, which brings none, is shown passages of the
    document the first brought; the first question reworded, on a branch of its own
    without documents, is shown none, though the conversation has some, which has its
    question embedded; and the first question answered again is shown them again."""
    model = lineup.add("standard", TextDelta("An answer."), DONE)
    browser, me = await guest()
    handbook = await a_document(db, me, *HANDBOOK)
    chat = Chat(browser)
    body = asking("What does the handbook cover?", documents=[handbook])
    first = await chat.turn(body)

    later = await chat.ask(CHAIN, after=first)
    reworded = await chat.ask("What does the manual cover?")
    again = await chat.turn({"answer_to": body["message"]["id"]})

    assert [response.status_code for response in (first, later, reworded, again)] == [200] * 4
    told = context.instructions(clock.now)
    later_asked, reworded_asked, again_asked = model.requests[1:]
    # The earlier question goes back as it was asked, without the passages it was shown.
    assert later_asked.messages[:3] == [
        System(f"{told}\n\n{context.PASSAGES}"),
        User("What does the handbook cover?"),
        Assistant("An answer."),
    ]
    assert "Oil the chain every month" in last_said(later_asked)
    assert last_said(later_asked).endswith(f"</passage>\n\n{CHAIN}")
    assert reworded_asked.messages == [System(told), User("What does the manual cover?")]
    assert last_said(again_asked).endswith("</passage>\n\nWhat does the handbook cover?")
    assert again_asked.messages[0] == System(f"{told}\n\n{context.PASSAGES}")
    assert embedding.asked == [
        ["What does the handbook cover?"],
        [CHAIN],
        ["What does the manual cover?"],
        ["What does the handbook cover?"],
    ]
    # What is stored is the person's words.
    stored = await db.scalars(select(Message.parts).where(Message.role == "user"))
    asked = (CHAIN, "What does the handbook cover?", "What does the manual cover?")
    assert sorted(stored, key=lambda parts: parts[0]["text"]) == [
        [{"type": "text", "text": text}] for text in sorted(asked)
    ]


async def test_a_branchs_documents_are_in_the_order_they_were_attached_each_once(
    guest: Any, lineup: Any, db: AsyncSession
) -> None:
    """By their questions' order along the branch, then by where each stands in its
    question; one that two questions brought, once, where the first brought it."""
    lineup.add("standard", TextDelta("An answer."), DONE)
    browser, me = await guest()
    handbook = await a_document(db, me, *HANDBOOK)
    tyres = await a_document(db, me, *TYRES)
    bell = await a_document(db, me, (None, "The bell is on the left."))
    chat = Chat(browser)
    first = await chat.ask(CHAIN, documents=[tyres, handbook])
    second = await chat.ask("And the bell?", documents=[bell, tyres], after=first)
    assert (first.status_code, second.status_code) == (200, 200)
    conversation = await db.get(Conversation, chat.id)
    assert conversation is not None

    documents = await attachments.of_branch(db, await tree.shown_branch(db, conversation))
    await db.commit()

    assert [document.id for document in documents] == [tyres, handbook, bell]


async def test_another_accounts_conversation_has_nothing_of_it_embedded(
    guest: Any, lineup: Any, db: AsyncSession, embedding: Embedding
) -> None:
    """Whether a conversation has documents, and what a question of it says, are looked
    up with the asking account's id: named by another account, a conversation with
    documents is one without, and nothing is embedded before the turn is refused as any
    turn in a conversation that isn't the account's."""
    lineup.add("standard", TextDelta("An answer."), DONE)
    owner, me = await guest()
    handbook = await a_document(db, me, *HANDBOOK)
    chat = Chat(owner)
    body = asking(CHAIN, documents=[handbook])
    assert (await chat.turn(body)).status_code == 200
    asked = uuid.UUID(body["message"]["id"])
    stranger, them = await guest()
    theirs = Chat(stranger)
    theirs.id, theirs.path = chat.id, chat.path

    new = await theirs.ask("What does it say?")
    again = await theirs.turn({"answer_to": str(asked)})
    mine = await turn_rules.question_of(db, chat.id, asked, user_id=me)
    not_theirs = await turn_rules.question_of(db, chat.id, asked, user_id=them)
    await db.commit()

    assert (new.status_code, again.status_code) == (409, 404)
    assert embedding.asked == [[CHAIN]]
    assert mine == [TextPart(text=CHAIN)]
    assert not_theirs is None


async def test_a_question_that_begins_with_white_space_is_embedded_by_its_words(
    guest: Any, lineup: Any, db: AsyncSession, embedding: Embedding
) -> None:
    lineup.add("standard", TextDelta("An answer."), DONE)
    browser, me = await guest()
    handbook = await a_document(db, me, *HANDBOOK)

    answered = await Chat(browser).ask(" " * 2_000 + CHAIN, documents=[handbook])

    assert answered.status_code == 200
    assert embedding.asked == [[CHAIN]]


# --- What the model is shown ---------------------------------------------------------------


async def test_a_turn_with_documents_is_shown_their_passages_before_its_question(
    guest: Any, lineup: Any, db: AsyncSession, clock: Any
) -> None:
    """The instructions with the documents' paragraph, the earlier messages as they were,
    and a last message of blocks, a blank line and the question. The blocks are numbered
    from 1 in the search's order, which `test_search.py` holds, and say the document,
    the page of a PDF's passage and the heading, each where there is one."""
    model = lineup.add("standard", TextDelta("An answer."), DONE)
    browser, me = await guest()
    manual = await a_document(db, me, *HANDBOOK, name="manual.pdf", kind="pdf", pages=[3, 4])
    notes = await a_document(db, me, *TYRES, name="notes.md")
    chat = Chat(browser)
    first = await chat.ask("Name a part of the bike.", documents=[manual, notes])

    await chat.ask(CHAIN, after=first)

    asked = search.asked_with(CHAIN)
    found = await search.find(db, [manual, notes], asked=asked, vector=vector_of(asked))
    await db.commit()
    blocks = [
        block(number, passage.name, passage.text, page=passage.page, under=passage.heading)
        for number, passage in enumerate(found, start=1)
    ]
    request = model.requests[1]
    assert request.messages == [
        System(f"{context.instructions(clock.now)}\n\n{context.PASSAGES}"),
        User("Name a part of the bike."),
        Assistant("An answer."),
        User("\n\n".join(blocks) + f"\n\n{CHAIN}"),
    ]
    assert len(found) == 3
    assert blocks[0] == (
        '<passage number="1" document="manual.pdf" page="3" under="Chain care">\n'
        "Oil the chain every month with a dry lubricant.\n"
        "</passage>"
    )
    # A passage under no heading, of a document that has no pages, says neither.
    [at] = [number for number, passage in enumerate(found, start=1) if passage.document_id == notes]
    assert blocks[at - 1] == (
        f'<passage number="{at}" document="notes.md">\n'
        "Pump the tyres to four bar before a long ride.\n"
        "</passage>"
    )


async def test_a_turn_without_documents_is_asked_as_ever_and_nothing_is_embedded(
    guest: Any, lineup: Any, embedding: Embedding, clock: Any
) -> None:
    """Its instructions are today's, to the character, without the documents' paragraph,
    and its question is its own words. So is the next question's."""
    model = lineup.add("standard", TextDelta("An answer."), DONE)
    browser, _ = await guest()
    chat = Chat(browser)

    first = await chat.ask(CHAIN)
    await chat.ask("And the saddle?", after=first)

    told = context.instructions(clock.now)
    assert model.requests[0].messages == [System(told), User(CHAIN)]
    assert model.requests[1].messages[0] == System(told)
    assert "attached documents" not in told
    assert told.count("\n\n") == 2
    assert embedding.asked == []


async def test_a_name_and_a_heading_cant_end_the_opening_line(
    guest: Any, lineup: Any, db: AsyncSession
) -> None:
    """`"` becomes `'` and `<` becomes `(`, in the name and in the heading; a `>` stays,
    the path's own among them. The text is as it is stored."""
    model = lineup.add("standard", TextDelta("An answer."), DONE)
    browser, me = await guest()
    odd = await a_document(
        db, me, ('Tern "3" <new> > Chain', 'Oil it. "Then" <wipe> it.'), name='a"b<c>.md'
    )

    await Chat(browser).ask(CHAIN, documents=[odd])

    assert last_said(model.requests[0]) == (
        '<passage number="1" document="a\'b(c>.md" under="Tern \'3\' (new> > Chain">\n'
        'Oil it. "Then" <wipe> it.\n'
        "</passage>\n\n" + CHAIN
    )


# --- What the guess counts -------------------------------------------------------------------

LONG = [(None, f"Section {n}: " + "spoke nipple rim " * 60) for n in range(8)]
"""A document of eight long passages: six of them, about 1,500 tokens by Actio's guess,
more than a room of 1,000, where the question alone is less."""


async def test_a_model_whose_room_holds_the_question_and_not_its_passages_is_passed_over(
    start_app: Any,
    settings: Settings,
    migrated: str,
    lineup: Any,
    plans_with: Any,
    embedding: Embedding,
    db: AsyncSession,
    clock: Any,
) -> None:
    """The guess at the prompt counts the passages, as they stand in the messages."""
    assert migrated
    asked = lineup.add("standard", TextDelta("Never."), DONE, then=["second"], tokens_a_minute=1000)
    stand_in = lineup.add("second", TextDelta("From the stand-in."), DONE, tokens_a_minute=5000)
    plans = plans_with(models=["standard"], free_models=["second"], documents=3)
    browser, me = await a_guest(start_app, settings, lineup, plans, embedding)
    spokes = await a_document(db, me, *LONG)

    answered = await Chat(browser).ask(CHAIN, documents=[spokes])

    assert answered.status_code == 200
    assert asked.requests == []
    [request] = stand_in.requests
    alone = prompt_tokens([System(context.instructions(clock.now)), User(CHAIN)])
    assert alone < 1000 < prompt_tokens(request.messages)
    assert last_said(request).count("<passage ") == 6


async def test_the_credits_are_held_for_the_question_with_its_passages(
    guest: Any, lineup: Any, db: AsyncSession, clock: Any
) -> None:
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half"), hold, TextDelta(" an answer."), DONE)
    browser, me = await guest()
    spokes = await a_document(db, me, *LONG)

    asking_now = asyncio.create_task(Chat(browser).ask(CHAIN, documents=[spokes]))
    try:
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        during = await used_now(browser)
    finally:
        hold.set()
    assert (await asking_now).status_code == 200

    held = held_for_prompt(prompt_tokens(model.requests[0].messages)) + 512
    alone = held_for_prompt(prompt_tokens([System(context.instructions(clock.now)), User(CHAIN)]))
    assert during == [(0, held), (0, held)]
    assert held > alone + 512


# --- The question embedded ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("failing", "said"),
    [
        (
            {"error": ProviderUnavailableError(SECRET)},
            "couldn't be embedded (ProviderUnavailableError)",
        ),
        ({"error": ModelNotFoundError(SECRET)}, "couldn't be embedded (ModelNotFoundError)"),
        ({"held": True}, "couldn't be embedded (TimeoutError)"),
        ({"length": 512}, "was embedded as 512 numbers, where a passage's vector has 1024"),
    ],
    ids=["for now", "another error", "no answer in time", "another length"],
)
async def test_a_question_that_cant_be_embedded_is_refused_and_nothing_is_kept(
    guest: Any,
    lineup: Any,
    db: AsyncSession,
    catalog: Catalog,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failing: dict[str, Any],
    said: str,
) -> None:
    """Never answered without its documents: 503, nothing kept, no credit held and no
    model asked, and the attempt counted as any turn's, here the one of the hour. One
    warning, by the conversation's id and the error's kind, or the two lengths: no word
    of the question, of a passage or of the error's text. The question is given 15
    seconds, made short here."""
    assert timedelta(seconds=15) == turn_routes.SEARCHED_WITHIN
    monkeypatch.setattr(turn_routes, "SEARCHED_WITHIN", timedelta(seconds=0.05))
    model = lineup.add("standard", TextDelta("Never."), DONE)
    assert catalog.embedder is not None
    one_an_hour = settings.model_copy(update={"limit_turns_per_user": Rate.parse("1/hour")})
    browser, me = await guest(Embedding(catalog.embedder, **failing), on=one_an_hour)
    handbook = await a_document(db, me, *HANDBOOK)
    chat = Chat(browser)

    with caplog.at_level(logging.WARNING, logger="actio.api.turns"):
        refused = await chat.ask(CHAIN, documents=[handbook])
    paced = await chat.ask(CHAIN, documents=[handbook])

    assert (refused.status_code, refused.headers["content-type"]) == (503, PROBLEM)
    assert (
        refused.json()["detail"]
        == CANT_BE_SEARCHED
        == (
            "The documents of this conversation can't be searched right now. Try again in a moment."
        )
    )
    assert await rows(db) == (0, 0, 0, 0)
    assert await used_now(browser) == [(0, 0), (0, 0)]
    assert model.requests == []
    assert paced.status_code == 429
    assert told_of_searches(caplog) == [
        f"conversation {chat.id}: its question {said}, and is refused"
    ]
    for secret in (SECRET, "oil the chain", "lubricant", "handbook"):
        assert secret not in caplog.text


async def test_an_installation_with_no_model_that_embeds_refuses_a_turn_with_documents(
    guest: Any, lineup: Any, db: AsyncSession
) -> None:
    """A message that brings documents, and a question of a conversation that has some,
    made through the database, answered again: 403, nothing kept. Documents made before
    the models file stopped naming a model that embeds."""
    model = lineup.add("standard", TextDelta("Never."), DONE)
    browser, me = await guest(None)
    handbook = await a_document(db, me, *HANDBOOK)
    chat = Chat(browser)
    question = new_id()
    db.add(
        Conversation(
            id=chat.id,
            user_id=me,
            title="Chain",
            title_by="question",
            created_at=NOON,
            last_active_at=NOON,
        )
    )
    await db.flush()
    db.add(
        Message(
            id=question,
            conversation_id=chat.id,
            parent_id=None,
            role="user",
            parts=[{"type": "text", "text": CHAIN}],
            created_at=NOON,
        )
    )
    await db.flush()
    db.add(
        Attachment(conversation_id=chat.id, message_id=question, document_id=handbook, position=0)
    )
    await db.commit()

    again = await chat.turn({"answer_to": str(question)})
    bringing = await Chat(browser).ask(CHAIN, documents=[handbook])

    for refused in (again, bringing):
        assert (refused.status_code, refused.headers["content-type"]) == (403, PROBLEM)
        assert refused.json()["detail"] == NOT_SEARCHED_HERE
    assert NOT_SEARCHED_HERE == (
        "This installation can't answer from documents: it has no model that embeds texts."
    )
    assert await rows(db) == (1, 1, 0, 1)
    assert model.requests == []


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


async def test_no_connection_to_the_database_is_held_while_the_question_is_embedded(
    guest: Any,
    lineup: Any,
    db: AsyncSession,
    catalog: Catalog,
    resources_opened: list[Resources],
) -> None:
    """The look that asks whether the conversation has documents has ended its
    transaction: the pool's connections are every request's, and a model can be slow.
    The second question of a conversation with a document, held while it is embedded."""
    lineup.add("standard", TextDelta("An answer."), DONE)
    assert catalog.embedder is not None
    held = Embedding(catalog.embedder)
    browser, me = await guest(held)
    [resources] = resources_opened
    pool = resources.engine.pool
    assert isinstance(pool, QueuePool)
    handbook = await a_document(db, me, *HANDBOOK)
    chat = Chat(browser)
    first = await chat.ask("What does it cover?", documents=[handbook])
    held.embedding.clear()
    held.go.clear()

    asking_now = asyncio.create_task(chat.ask(CHAIN, after=first))
    try:
        await asyncio.wait_for(held.embedding.wait(), PATIENCE_S)
        held_meanwhile = pool.checkedout()
    finally:
        held.go.set()
    answered = await asking_now

    assert held_meanwhile == 0
    assert answered.status_code == 200


async def test_a_turn_whose_branch_has_documents_its_look_didnt_find_is_refused(
    db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A message added to the branch between the look and the conversation's lock: the
    turn has documents and no vector, and is never searched by its words alone. And a
    turn without documents finds nothing, and asks nothing."""
    conversation = Conversation(id=new_id())
    document = Document(id=new_id(), name="handbook.md", kind="text", state="ready")
    begun = Begun(conversation, Turn(id=new_id()), [], [], [document])

    with (
        caplog.at_level(logging.WARNING, logger="actio.api.turns"),
        pytest.raises(Problem) as refused,
    ):
        await found_for(db, begun, None)
    nothing = await found_for(db, Begun(conversation, Turn(id=new_id()), [], [], []), None)

    assert (refused.value.status, refused.value.detail) == (503, CANT_BE_SEARCHED)
    assert told_of_searches(caplog) == [
        f"conversation {conversation.id}: documents were attached before its turn began, its"
        " question wasn't embedded, and is refused"
    ]
    assert nothing == []


async def test_a_found_passage_is_found_through_the_search_with_what_the_turn_asks(
    db: AsyncSession,
) -> None:
    """`found_for` searches the turn's documents with its text and its vector."""
    me = await an_account(db)
    handbook = await a_document(db, me, *HANDBOOK)
    document = await db.get(Document, handbook)
    assert document is not None
    asked = search.asked_with(CHAIN)
    begun = Begun(Conversation(id=new_id()), Turn(id=new_id()), [], [], [document])

    found = await found_for(db, begun, turn_routes.Searching(asked, vector_of(asked)))

    assert [passage.heading for passage in found] == ["Chain care", "Saddle"]
    assert isinstance(found[0], Found)


# --- The API's description -------------------------------------------------------------


async def test_the_route_says_its_documents_and_their_refusals(api: httpx.AsyncClient) -> None:
    description = (await api.get("/api/openapi.json")).json()
    turn = description["paths"]["/api/conversations/{conversation_id}/turns"]["post"]
    schemas = description["components"]["schemas"]

    def said(where: dict[str, Any]) -> str:
        return " ".join(str(where["description"]).split())

    documents = schemas["NewMessage"]["properties"]["documents"]
    assert documents["maxItems"] == 10
    assert documents["items"] == {"type": "string", "format": "uuid"}
    assert "documents of yours the question brings" in said(documents)
    assert "having no model that embeds texts" in said(turn["responses"]["403"])
    assert "`document_id` names" in said(turn["responses"]["404"])
    assert "`document_state`" in said(turn["responses"]["409"])
    assert "`passages_at_most`" in said(turn["responses"]["409"])
    assert "documents can't be searched" in said(turn["responses"]["503"])
    problem = " ".join(schemas["Problem"]["description"].split())
    for member in ("`document_id`", "`document_state`", "`passages`", "`passages_at_most`"):
        assert member in problem
