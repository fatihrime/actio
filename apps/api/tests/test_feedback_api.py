"""What is said of an answer, that it was good or bad, over HTTP (ADR 0100): kept, written
over and taken back through `PUT /api/conversations/{id}/messages/{id}/feedback`, of which
answers and by whom, and said again by a conversation's read.

The messages are put into the database through `actio.chat`, as those of
`test_conversations_api.py` are, whose helpers these tests use, and what is kept is read
from the table itself. That every stream says it of a new answer, as nothing, the recorded
streams hold (`test_turn_fixtures.py`), and the table and its migration `test_schema.py`."""

import asyncio
import uuid
from typing import Any

import httpx
import pytest
from apps.api.tests.test_conversations_api import (
    DENIZ,
    PATIENCE_S,
    PROBLEM,
    BikeParts,
    guest,
    later,
    said,
    started,
)
from apps.api.tests.test_handover import statements
from apps.api.tests.test_keys import until_one_waits_for_a_lock
from apps.api.tests.test_turns_api import Chat, asking, chunk
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from actio.chat.models import Conversation, Feedback, Message
from actio.core.database import create_engine, create_session_factory
from actio.core.ids import new_id
from actio.core.settings import Settings
from actio_llm import Finish, FinishReason, TextDelta, Usage

pytestmark = pytest.mark.anyio

NO_ANSWER = "This conversation has no such answer."


def path_of(conversation: Conversation | uuid.UUID, answer: Message | uuid.UUID) -> str:
    """Where what is said of `answer` is put, named under `conversation`."""
    conversation_id = conversation if isinstance(conversation, uuid.UUID) else conversation.id
    answer_id = answer if isinstance(answer, uuid.UUID) else answer.id
    return f"/api/conversations/{conversation_id}/messages/{answer_id}/feedback"


async def rate(browser: httpx.AsyncClient, path: str, rating: str | None) -> None:
    """Say it, and hear that it is kept."""
    response = await browser.put(path, json={"rating": rating})
    assert response.status_code == 200, response.text
    assert response.json() == {"rating": rating}


async def kept(db: AsyncSession) -> dict[uuid.UUID, str]:
    """What the table holds now: the rating of each answer it has a row of."""
    found = await db.execute(select(Feedback.message_id, Feedback.rating))
    await db.commit()  # the next look starts from what the database has then
    return {row.message_id: row.rating for row in found}


async def read_of(
    browser: httpx.AsyncClient, conversation: Conversation | uuid.UUID
) -> list[str | None]:
    """What the conversation's read says was said of each message of the branch shown."""
    conversation_id = conversation if isinstance(conversation, uuid.UUID) else conversation.id
    response = await browser.get(f"/api/conversations/{conversation_id}")
    assert response.status_code == 200, response.text
    return ratings(response.json())


def ratings(conversation: dict[str, Any]) -> list[str | None]:
    return [message["metadata"]["feedback"] for message in conversation["messages"]]


# --- Said, written over, and taken back -------------------------------------------------


async def test_what_is_said_of_an_answer_is_kept_and_the_conversation_says_it(
    api: httpx.AsyncClient, db: AsyncSession, clock: Any
) -> None:
    """With the moment of the request that said it, and of the question, nothing."""
    bike = await BikeParts.of(db, await guest(api))
    before = await read_of(api, bike.conversation)
    clock.advance(minutes=7)

    await rate(api, path_of(bike.conversation, bike.chain), "good")

    [row] = (await db.scalars(select(Feedback))).all()
    assert (row.conversation_id, row.message_id) == (bike.conversation.id, bike.chain.id)
    assert (row.rating, row.given_at) == ("good", clock.now)
    assert before == [None, None]
    assert await read_of(api, bike.conversation) == [None, "good"]


async def test_a_second_opinion_takes_the_first_ones_place_and_is_dated_anew(
    api: httpx.AsyncClient, db: AsyncSession, clock: Any
) -> None:
    bike = await BikeParts.of(db, await guest(api))
    path = path_of(bike.conversation, bike.chain)
    await rate(api, path, "good")
    clock.advance(minutes=7)

    await rate(api, path, "bad")

    [row] = (await db.scalars(select(Feedback))).all()
    assert (row.rating, row.given_at) == ("bad", clock.now)
    assert await read_of(api, bike.conversation) == [None, "bad"]


async def test_what_was_said_is_taken_back_and_taken_back_again_nothing_changes(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    """That of the one answer alone. The row is gone: nothing says that there was one."""
    bike = await BikeParts.of(db, await guest(api))
    path = path_of(bike.conversation, bike.chain)
    await rate(api, path_of(bike.conversation, bike.sit), "bad")
    await rate(api, path, "good")

    await rate(api, path, None)
    once = (await kept(db), await read_of(api, bike.conversation))
    await rate(api, path, None)

    assert once == ({bike.sit.id: "bad"}, [None, None])
    assert (await kept(db), await read_of(api, bike.conversation)) == once


@pytest.mark.parametrize(
    "body",
    [{}, {"rating": "great"}, {"rating": ""}, {"rating": "Good"}, {"rating": True}],
    ids=["left out", "another word", "empty", "in another case", "no word"],
)
async def test_a_body_that_says_neither_is_refused_and_changes_nothing(
    api: httpx.AsyncClient, db: AsyncSession, body: dict[str, Any]
) -> None:
    """One without the member too: it would else read as a taking back."""
    bike = await BikeParts.of(db, await guest(api))
    path = path_of(bike.conversation, bike.chain)
    await rate(api, path, "good")

    response = await api.put(path, json=body)

    assert (response.status_code, response.headers["content-type"]) == (422, PROBLEM)
    assert [error["where"] for error in response.json()["errors"]] == ["body.rating"]
    assert await kept(db) == {bike.chain.id: "good"}


# --- Of which answers -------------------------------------------------------------------


async def test_each_answer_has_its_own_on_whatever_branch_and_the_read_says_the_ones_shown(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    """Said of an answer on a branch that isn't shown, it is there once that is, which the
    answer of `PUT …/branch` says as the read after it does."""
    bike = await BikeParts.of(db, await guest(api))
    await rate(api, path_of(bike.conversation, bike.saddle), "good")
    await rate(api, path_of(bike.conversation, bike.sit), "bad")
    of_the_chain = await read_of(api, bike.conversation)

    shown = await api.put(
        f"/api/conversations/{bike.conversation.id}/branch",
        json={"message_id": str(bike.saddle.id)},
    )

    assert of_the_chain == [None, None]  # the question, and an answer nothing was said of
    assert shown.status_code == 200
    # Name a bike part. The saddle. Why that one? You sit on it.
    assert ratings(shown.json()) == [None, "good", None, "bad"]
    assert await read_of(api, bike.conversation) == [None, "good", None, "bad"]


async def test_an_answer_that_is_being_written_is_none_yet_and_can_be_spoken_of_once_it_is_stored(
    scripted: Any, db: AsyncSession, server_ids: Any
) -> None:
    """By the id its stream says from its first chunk on. What was said of another answer
    of the conversation is taken meanwhile."""
    writing = asyncio.Event()
    done = Finish(FinishReason.STOP, Usage(input_tokens=10, output_tokens=5))
    model, browser = await scripted(TextDelta("The saddle."), done)
    chat = Chat(browser)
    first = await chat.ask("Name a bike part.")
    earlier = uuid.UUID(chunk(first, "start")["messageId"])
    model.script = [TextDelta("You "), writing, TextDelta("sit on it."), done]
    asked = asyncio.create_task(chat.turn(asking("Why that one?", after=first)))
    try:
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        answer_id = server_ids.made[-1]
        too_soon = await browser.put(path_of(chat.id, answer_id), json={"rating": "good"})
        await rate(browser, path_of(chat.id, earlier), "bad")
        while_written = await kept(db)
    finally:
        writing.set()
    async with asyncio.timeout(PATIENCE_S):
        response = await asked

    assert chunk(response, "start")["messageId"] == str(answer_id)
    assert (too_soon.status_code, too_soon.json()["detail"]) == (404, NO_ANSWER)
    assert while_written == {earlier: "bad"}
    await rate(browser, path_of(chat.id, answer_id), "good")
    assert await read_of(browser, chat.id) == [None, "bad", None, "good"]


# --- Whose it is, and what it can be said of ----------------------------------------------


async def test_without_a_session_nothing_is_said_of_anything(
    start_app: Any, settings: Settings, db: AsyncSession
) -> None:
    owner, nobody = await start_app(settings), await start_app(settings)
    bike = await BikeParts.of(db, await guest(owner))

    response = await nobody.put(path_of(bike.conversation, bike.chain), json={"rating": "good"})

    assert (response.status_code, response.headers["content-type"]) == (401, PROBLEM)
    assert await kept(db) == {}


@pytest.mark.parametrize("rating", ["bad", None], ids=["said", "taken back"])
async def test_an_answer_of_another_accounts_conversation_looks_like_none_and_is_left_as_it_was(
    start_app: Any, settings: Settings, db: AsyncSession, rating: str | None
) -> None:
    """By its own conversation, and by one of the asker's own."""
    owner, stranger = await start_app(settings), await start_app(settings)
    theirs = await BikeParts.of(db, await guest(owner))
    own = await BikeParts.of(db, await guest(stranger))
    await rate(owner, path_of(theirs.conversation, theirs.chain), "good")

    by_theirs = await stranger.put(
        path_of(theirs.conversation, theirs.chain), json={"rating": rating}
    )
    by_none = await stranger.put(path_of(new_id(), theirs.chain), json={"rating": rating})
    by_its_own = await stranger.put(
        path_of(own.conversation, theirs.chain), json={"rating": rating}
    )

    assert by_theirs.status_code == by_none.status_code == by_its_own.status_code == 404
    assert by_theirs.json() == by_none.json()
    assert by_theirs.json()["detail"] == "No such conversation."
    assert by_its_own.json()["detail"] == NO_ANSWER
    assert await kept(db) == {theirs.chain.id: "good"}


@pytest.mark.parametrize("rating", ["bad", None], ids=["said", "taken back"])
async def test_an_answer_of_another_conversation_of_the_same_account_is_none_of_this_one(
    api: httpx.AsyncClient, db: AsyncSession, rating: str | None
) -> None:
    me = await guest(api)
    bike, other = await BikeParts.of(db, me), await BikeParts.of(db, me)
    await rate(api, path_of(other.conversation, other.chain), "good")

    response = await api.put(path_of(bike.conversation, other.chain), json={"rating": rating})

    assert (response.status_code, response.json()["detail"]) == (404, NO_ANSWER)
    assert await kept(db) == {other.chain.id: "good"}


@pytest.mark.parametrize("which", ["a question", "no message"])
async def test_a_question_is_no_answer(
    api: httpx.AsyncClient, db: AsyncSession, which: str
) -> None:
    bike = await BikeParts.of(db, await guest(api))
    named = bike.question.id if which == "a question" else new_id()

    response = await api.put(path_of(bike.conversation, named), json={"rating": "good"})

    assert (response.status_code, response.headers["content-type"]) == (404, PROBLEM)
    assert response.json()["detail"] == NO_ANSWER
    assert await kept(db) == {}


# --- What becomes of it -------------------------------------------------------------------


async def test_a_guest_that_signs_up_keeps_what_it_said(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    bike = await BikeParts.of(db, await guest(api))
    await rate(api, path_of(bike.conversation, bike.chain), "good")

    assert (await api.post("/api/account", json=DENIZ)).status_code == 201

    assert await read_of(api, bike.conversation) == [None, "good"]


async def test_a_guest_that_logs_in_brings_what_it_said_along_with_its_conversations(
    start_app: Any, settings: Settings, db: AsyncSession
) -> None:
    """The guest is deleted, and its conversations are the account's: read in another
    browser of the account's too, whose own is as it was."""
    at_home, at_work = await start_app(settings), await start_app(settings)
    account = uuid.UUID((await at_home.post("/api/account", json=DENIZ)).json()["id"])
    old = await BikeParts.of(db, account)
    await rate(at_home, path_of(old.conversation, old.chain), "bad")
    as_guest = await BikeParts.of(db, await guest(at_work))
    await rate(at_work, path_of(as_guest.conversation, as_guest.chain), "good")

    assert (await at_work.post("/api/session", json=DENIZ)).status_code == 200

    for browser in (at_work, at_home):
        assert await read_of(browser, as_guest.conversation) == [None, "good"]
        assert await read_of(browser, old.conversation) == [None, "bad"]


async def test_a_deleted_conversation_takes_what_was_said_in_it_with_it(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    """On every branch, and no other conversation's."""
    me = await guest(api)
    bike, other = await BikeParts.of(db, me), await BikeParts.of(db, me)
    for answer in (bike.saddle, bike.chain):
        await rate(api, path_of(bike.conversation, answer), "bad")
    await rate(api, path_of(other.conversation, other.chain), "good")

    assert (await api.delete(f"/api/conversations/{bike.conversation.id}")).status_code == 204

    assert await kept(db) == {other.chain.id: "good"}


@pytest.mark.parametrize("rating", ["good", None], ids=["said", "taken back"])
async def test_an_answer_whose_conversation_is_deleted_in_that_moment_is_none(
    api: httpx.AsyncClient, db: AsyncSession, migrated: str, rating: str | None
) -> None:
    """The delete isn't committed when the request comes, which finds the conversation
    still: its look at the answer waits for the delete, and then finds none. A look that
    held nothing would find the answer, whose row's foreign key would then fail, a 500."""
    bike = await BikeParts.of(db, await guest(api))
    path = path_of(bike.conversation, bike.chain)
    engine = create_engine(migrated)
    try:
        async with create_session_factory(engine)() as deleting:
            await deleting.execute(
                delete(Conversation).where(Conversation.id == bike.conversation.id)
            )
            asked = asyncio.create_task(api.put(path, json={"rating": rating}))
            try:
                await until_one_waits_for_a_lock(db)
                waited = not asked.done()
                await deleting.commit()
                async with asyncio.timeout(PATIENCE_S):
                    response = await asked
            finally:
                asked.cancel()  # whatever happened: nothing is left waiting
                await deleting.rollback()
    finally:
        await engine.dispose()

    assert waited
    assert (response.status_code, response.json()["detail"]) == (404, NO_ANSWER)
    assert await kept(db) == {}


# --- What the read costs, and what the description says -------------------------------------


async def test_a_read_asks_for_all_that_was_said_on_its_branch_in_one_statement(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    """Whatever the branch's length, and it asks for nothing more besides."""
    me = await guest(api)
    conversations = [await started(db, me) for _ in range(2)]
    for conversation, exchanges in zip(conversations, (1, 12), strict=True):
        last: Message | None = None
        for index in range(exchanges):
            question = await said(db, conversation, "user", "And?", last, at=later(2 * index))
            last = await said(
                db, conversation, "assistant", "So.", question, at=later(2 * index + 1)
            )
            await rate(api, path_of(conversation, last), "good" if index % 2 else "bad")

    asked = []
    for conversation in conversations:
        with statements() as sent:
            said_there = await read_of(api, conversation)
        assert said_there[1::2] == ["good" if i % 2 else "bad" for i in range(len(said_there) // 2)]
        asked.append(sent)

    short, long = asked
    assert [sum("FROM feedback" in statement for statement in sent) for sent in asked] == [1, 1]
    assert len(short) == len(long)


async def test_the_route_is_described_with_what_it_takes_and_answers(
    api: httpx.AsyncClient,
) -> None:
    """The rating can't be left out, and may be `null`, both ways. The read's own member
    says nothing by default."""
    description = (await api.get("/api/openapi.json")).json()
    schemas = description["components"]["schemas"]
    path = "/api/conversations/{conversation_id}/messages/{message_id}/feedback"
    assert set(description["paths"][path]) == {"put"}
    put = description["paths"][path]["put"]

    assert put["operationId"] == "give_feedback"
    assert set(put["responses"]) == {"200", "401", "404", "422"}
    assert put["responses"]["404"]["description"] == (
        "No such conversation, or no such answer in it."
    )
    taken = put["requestBody"]["content"]["application/json"]["schema"]
    answered = put["responses"]["200"]["content"]["application/json"]["schema"]
    for named in (taken, answered):
        schema = schemas[named["$ref"].removeprefix("#/components/schemas/")]
        assert schema["required"] == ["rating"]
        rating = schema["properties"]["rating"]
        assert rating["anyOf"] == [{"type": "string", "enum": ["good", "bad"]}, {"type": "null"}]
        assert rating["description"]
    assert "feedback" not in schemas["MessageMetadata"].get("required", [])
    assert schemas["MessageMetadata"]["properties"]["feedback"]["description"]
