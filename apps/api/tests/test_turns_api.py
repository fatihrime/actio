"""Turns over HTTP: a question goes in, the answer streams back, and both are kept.

The model is fakellm, in process. It echoes the question, and directives in the question
script the rest: `[[think: …]]` reasons first, `[[fail: 503]]` fails, `[[drop: 2]]`
breaks off after two words. Where a test needs to see what the model was sent, or to
hold an answer half-way, a `ScriptedModel` stands in instead.

A response here is read after it is complete. What happens when the reader leaves in
the middle is in `test_turns_live.py`, which runs a real server.
"""

import asyncio
import json
import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from actio.chat import context, turns
from actio.chat.models import Conversation, Message, Turn
from actio.chat.parts import TextPart
from actio.core.ids import new_id
from actio.core.rate_limit import Rate
from actio.core.settings import Settings
from actio.usage.models import UsageEntry
from actio_llm import (
    Assistant,
    ContextOverflowError,
    Finish,
    FinishReason,
    ModelNotFoundError,
    ProviderError,
    ReasoningDelta,
    RequestRejectedError,
    TextDelta,
    TookTooLongError,
    ToolCall,
    ToolUseFailedError,
    Usage,
    User,
    call_tokens,
    prompt_tokens,
    tokens_in,
)

pytestmark = pytest.mark.anyio

PROBLEM = "application/problem+json"
PATIENCE_S = 5.0
"""How long a request that has to be refused at once is waited for."""
# What a model is told before the conversation, on the test clock's day. Its wording is
# pinned in test_answering.py; here it only has to come first.
TODAY = context.for_model([], now=datetime(2026, 11, 10, 12, tzinfo=UTC))[0]
TOOL = "tool_not_offered"
"""The code of a turn whose model called a tool, which a turn that doesn't ask for tools
never offers."""
NO_TOOLS = (
    "The model tried to use a tool, such as a web search, which it wasn't offered for this"
    " answer. Try again, or ask in other words."
)
"""What a turn's stream says of it."""
COUNTED = "What the model wrote was counted against your usage."
"""What the stream of a failed turn says after that, when it was counted all the same."""
SECRET = "my door code is 4471"
"""What an error's text, or a call of a tool, may hold: never in the log or the stream."""


# --- Helpers --------------------------------------------------------------------------


def chunks(response: httpx.Response) -> list[Any]:
    """The chunks of a streamed answer, in order. The last one is the text `[DONE]`."""
    events = [event for event in response.text.split("\n\n") if event]
    assert all(event.startswith("data: ") for event in events), response.text
    payloads = [event.removeprefix("data: ") for event in events]
    return [payload if payload == "[DONE]" else json.loads(payload) for payload in payloads]


def kinds(response: httpx.Response) -> list[str]:
    return [chunk if isinstance(chunk, str) else chunk["type"] for chunk in chunks(response)]


def said(response: httpx.Response, kind: str = "text") -> str:
    """The text of an answer's stream, or its reasoning."""
    return "".join(c["delta"] for c in chunks(response)[:-1] if c["type"] == f"{kind}-delta")


def chunk(response: httpx.Response, kind: str) -> dict[str, Any]:
    [found] = [c for c in chunks(response)[:-1] if c["type"] == kind]
    return found  # type: ignore[no-any-return]


def asking(text: str, *, after: Any = None, **more: Any) -> dict[str, Any]:
    """The body of a request that asks `text`, under a new message id. `after` is the
    answer the question follows: its id, or the response that streamed it."""
    if isinstance(after, httpx.Response):
        after = chunk(after, "start")["messageId"]
    message = {"id": str(new_id()), "parts": [{"type": "text", "text": text}]}
    return {"message": message, "parent_id": after, **more}


async def guest(client: httpx.AsyncClient) -> uuid.UUID:
    return uuid.UUID((await client.post("/api/session/guest")).json()["id"])


class Chat:
    """One conversation, as a browser would hold it: an id of its own choosing."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client
        self.id = new_id()
        self.path = f"/api/conversations/{self.id}"

    async def turn(self, body: dict[str, Any]) -> httpx.Response:
        return await self.client.post(f"{self.path}/turns", json=body)

    async def ask(self, text: str, **more: Any) -> httpx.Response:
        return await self.turn(asking(text, **more))

    async def read(self) -> dict[str, Any]:
        response = await self.client.get(self.path)
        assert response.status_code == 200, response.text
        return response.json()  # type: ignore[no-any-return]

    async def texts(self) -> list[str]:
        return ["".join(p["text"] for p in m["parts"]) for m in (await self.read())["messages"]]


@pytest.fixture
async def chat(api: httpx.AsyncClient) -> Chat:
    """A guest's browser, about to start a conversation."""
    await guest(api)
    return Chat(api)


async def count(db: AsyncSession, model: type) -> int:
    return await db.scalar(select(func.count()).select_from(model)) or 0


# --- The answer, as a stream ----------------------------------------------------------


async def test_a_question_is_answered_as_a_stream(chat: Chat, server_ids: Any) -> None:
    question = asking("hello there")

    response = await chat.turn(question)

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/event-stream; charset=utf-8"
    assert response.headers["x-vercel-ai-ui-message-stream"] == "v1"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-accel-buffering"] == "no"
    assert kinds(response) == [
        "start",
        "start-step",
        "text-start",
        "text-delta",
        "text-delta",
        "text-delta",
        "text-end",
        "finish-step",
        "finish",
        "[DONE]",
    ]
    assert said(response) == "Echo: hello there"
    turn_id, answer_id = (str(made) for made in server_ids.made)
    start, finish = chunk(response, "start"), chunk(response, "finish")
    assert start["messageId"] == answer_id
    assert start["messageMetadata"]["parent_id"] == question["message"]["id"]
    assert start["messageMetadata"]["versions"] == [answer_id]
    assert start["messageMetadata"]["turn"]["id"] == turn_id
    assert start["messageMetadata"]["turn"]["status"] == "running"
    assert finish["finishReason"] == "stop"
    assert finish["messageMetadata"]["turn"] == {
        "id": turn_id,
        "model": "standard",
        # The model asked wrote the answer itself: none stood in for it, and there is
        # nothing to say of why it didn't.
        "answered_by": "standard",
        "passed_over": None,
        "thinking": False,
        "status": "completed",
        "finish_reason": "stop",
        "error": None,
        # The fake model counts words: the instructions', and the question's two.
        "input_tokens": len(TODAY.content.split()) + 2,
        "cached_input_tokens": 0,
        "output_tokens": 3,
        # It thought nothing: all of its answer goes back with the next question.
        "context_tokens": len(TODAY.content.split()) + 2 + 3,
        "load_ms": None,
        "prompt_ms": None,
        "generation_ms": None,
        # A credit a token here, read or written: see `plans_with` in conftest.py.
        "credits": len(TODAY.content.split()) + 2 + 3,
        "capped_by_usage": False,
        "started_at": "2026-11-10T12:00:00Z",
        # The test's clock stands still: every moment of the turn is the same one.
        "first_word_at": "2026-11-10T12:00:00Z",
        # The fake model counts at the end alone: nothing by its first piece.
        "first_word_tokens": None,
        "finished_at": "2026-11-10T12:00:00Z",
        # A conversation without documents: its model was shown no passage.
        "passages": [],
    }


async def test_the_first_question_creates_the_conversation_and_gives_it_a_name(
    chat: Chat,
) -> None:
    question = asking("How do I fix a flat tyre?")
    assert (await chat.client.get(chat.path)).status_code == 404

    response = await chat.turn(question)

    conversation = await chat.read()
    assert conversation["id"] == str(chat.id)  # the id the browser chose
    assert conversation["title"] == "How do I fix a flat tyre?"
    assert [m["role"] for m in conversation["messages"]] == ["user", "assistant"]
    asked, answered = conversation["messages"]
    assert asked["id"] == question["message"]["id"]  # and the id it chose for its message
    assert asked["parts"] == [{"type": "text", "text": "How do I fix a flat tyre?"}]
    assert answered["parts"] == [{"type": "text", "text": "Echo: How do I fix a flat tyre?"}]
    assert conversation["current_leaf_id"] == answered["id"]
    assert conversation["unanswered"] is None
    # What was stored is what the stream said, to the letter.
    assert answered["id"] == chunk(response, "start")["messageId"]
    assert answered["metadata"] == chunk(response, "finish")["messageMetadata"]
    listed = (await chat.client.get("/api/conversations")).json()["items"]
    assert [item["title"] for item in listed] == ["How do I fix a flat tyre?"]


@pytest.mark.parametrize(
    ("question", "title"),
    [
        ("  Why   is the\tsky blue?  ", "Why is the sky blue?"),
        ("First line\nSecond line", "First line"),
        (
            "Tell me everything there is to know about the long history of the bicycle",
            "Tell me everything there is to know about the long history…",
        ),
        ("x" * 80, "x" * 60 + "…"),
    ],
)
async def test_a_conversation_is_named_after_its_first_question(
    chat: Chat, question: str, title: str
) -> None:
    await chat.ask(question)
    await chat.ask("And something else entirely", after=(await chat.read())["current_leaf_id"])

    assert (await chat.read())["title"] == title  # and later questions don't rename it


async def test_reasoning_streams_before_the_answer_and_is_kept_apart(chat: Chat) -> None:
    response = await chat.ask(
        "[[think: Blue light scatters most.]] Why is the sky blue?", thinking=True
    )

    assert kinds(response) == [
        "start",
        "start-step",
        "reasoning-start",
        *["reasoning-delta"] * 4,
        "reasoning-end",
        "text-start",
        *["text-delta"] * 6,
        "text-end",
        "finish-step",
        "finish",
        "[DONE]",
    ]
    assert said(response, "reasoning") == "Blue light scatters most."
    assert said(response) == "Echo: Why is the sky blue?"
    ids = {c["id"] for c in chunks(response)[:-1] if "id" in c}
    assert ids == {"reasoning-0", "text-1"}  # each part of the answer has its own
    answered = (await chat.read())["messages"][1]
    assert answered["parts"] == [
        {"type": "reasoning", "text": "Blue light scatters most."},
        {"type": "text", "text": "Echo: Why is the sky blue?"},
    ]
    assert answered["metadata"]["turn"]["thinking"] is True


async def test_an_answer_cut_off_at_the_limit_says_so(scripted: Any) -> None:
    model, browser = await scripted(
        TextDelta("One two"), Finish(FinishReason.LENGTH, Usage(input_tokens=9, output_tokens=2))
    )
    chat = Chat(browser)

    response = await chat.ask("Count to a hundred")

    assert chunk(response, "finish")["finishReason"] == "length"
    turn = (await chat.read())["messages"][1]["metadata"]["turn"]
    assert (turn["status"], turn["finish_reason"]) == ("completed", "length")
    assert model.requests[0].max_output_tokens == 512  # the catalog's limit for the model


@pytest.mark.parametrize(
    ("finish", "recorded"),
    [
        # What was read and written together is the scripted model's window, 4,096.
        pytest.param(
            Finish(FinishReason.LENGTH, Usage(input_tokens=4_000, output_tokens=96)),
            "context_window",
            id="at the window's end",
        ),
        pytest.param(
            Finish(FinishReason.LENGTH, Usage(input_tokens=4_000, output_tokens=200)),
            "context_window",
            id="past it, by a server that counts oddly",
        ),
        pytest.param(
            Finish(FinishReason.LENGTH, Usage(input_tokens=3_000, output_tokens=512)),
            "length",
            id="the answer's own limit, short of the window's end",
        ),
        pytest.param(Finish(FinishReason.LENGTH, None), "length", id="nothing counted"),
        pytest.param(
            Finish(FinishReason.STOP, Usage(input_tokens=4_000, output_tokens=96)),
            "stop",
            id="stopped by itself",
        ),
    ],
)
async def test_a_turn_says_which_limit_its_answer_reached(
    scripted: Any, finish: Finish, recorded: str
) -> None:
    """The library's own word is `length` for both limits: the turn's record says which,
    in the stream and in the conversation alike."""
    _, browser = await scripted(TextDelta("One two"), finish)
    chat = Chat(browser)

    response = await chat.ask("Count to a hundred")

    streamed = chunk(response, "finish")
    stored = (await chat.read())["messages"][1]["metadata"]["turn"]
    assert streamed["finishReason"] == ("stop" if recorded == "stop" else "length")
    assert streamed["messageMetadata"]["turn"]["finish_reason"] == recorded
    assert stored["finish_reason"] == recorded


async def test_counts_a_turn_doesnt_keep_name_no_limit_for_it(scripted: Any) -> None:
    """A server that says it wrote nothing, beside an answer that has words, isn't
    believed: the turn keeps none of its counts. Then they don't say which limit ended
    the answer either, though what the server said it read is the whole window."""
    _, browser = await scripted(
        TextDelta("One two"),
        Finish(FinishReason.LENGTH, Usage(input_tokens=4_096, output_tokens=0)),
    )
    chat = Chat(browser)

    response = await chat.ask("Count to a hundred")

    streamed = chunk(response, "finish")["messageMetadata"]["turn"]
    stored = (await chat.read())["messages"][1]["metadata"]["turn"]
    for turn in (streamed, stored):
        assert (turn["finish_reason"], turn["input_tokens"]) == ("length", None)


async def test_an_answer_cut_at_what_its_usage_limit_left_it_reached_no_window(
    scripted: Any, plans_with: Any
) -> None:
    """Near a usage limit the model is given less room, and the answer ends at it, far
    from the window's end: the answer's own limit, as before, and the turn says that a
    usage limit set it."""
    model, browser = await scripted(
        TextDelta("One two"),
        Finish(FinishReason.LENGTH, Usage(input_tokens=40, output_tokens=200)),
        plans=plans_with(guest=(300, 10_000)),
    )
    chat = Chat(browser)

    response = await chat.ask("Count to a hundred")

    turn = chunk(response, "finish")["messageMetadata"]["turn"]
    assert model.requests[0].max_output_tokens < 512  # what the limit left it
    assert (turn["finish_reason"], turn["capped_by_usage"]) == ("length", True)
    stored = (await chat.read())["messages"][1]["metadata"]["turn"]
    assert (stored["finish_reason"], stored["capped_by_usage"]) == ("length", True)


# --- The longest an answer may take ---------------------------------------------------

STILL_WRITING = (
    "turn {}: model standard was still writing when its server's time for an answer was over,"
    " and the answer stops here"
)
"""What the log says of a turn whose answer was cut at its server's time."""


@pytest.mark.parametrize(
    ("written", "kind", "kept"),
    [
        pytest.param(
            [TextDelta("One, two, "), TextDelta("three")],
            "text",
            {"type": "text", "text": "One, two, three"},
            id="words",
        ),
        pytest.param(
            [ReasoningDelta("Let me count "), ReasoningDelta("them all.")],
            "reasoning",
            {"type": "reasoning", "text": "Let me count them all."},
            id="a thought alone",
        ),
    ],
)
async def test_an_answer_its_server_was_still_writing_when_its_time_was_over_is_completed_at_a_limit(
    scripted: Any,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
    written: list[Any],
    kind: str,
    kept: dict[str, str],
) -> None:
    """Something of it was handed on, and the client cut it there: an answer that reached
    a limit, not a failure, which would cost nothing. It is counted by guess, as a stream
    that is closed sends no count, and it says nothing of its tokens or of the window.
    The stream ends as a completed answer's does, and the log names neither the error's
    text nor anything written."""
    model, browser = await scripted(*written, TookTooLongError("still answering, 4471"))
    chat = Chat(browser)

    response = await chat.ask("Count to a hundred.", thinking=True)

    assert kinds(response) == [
        "start",
        "start-step",
        f"{kind}-start",
        f"{kind}-delta",
        f"{kind}-delta",
        f"{kind}-end",
        "finish-step",
        "finish",
        "[DONE]",
    ]
    assert said(response, kind) == kept["text"]
    finish = chunk(response, "finish")
    assert finish["finishReason"] == "other"
    turn = finish["messageMetadata"]["turn"]
    answer = (await chat.read())["messages"][1]
    assert answer["parts"] == [kept]
    assert answer["metadata"]["turn"] == turn
    guessed = prompt_tokens(model.requests[0].messages) + tokens_in(kept["text"])
    assert (turn["status"], turn["finish_reason"], turn["error"], turn["credits"]) == (
        "completed",
        "time_limit",
        None,
        guessed,
    )
    assert (turn["input_tokens"], turn["output_tokens"], turn["context_tokens"]) == (
        None,
        None,
        None,
    )
    assert turn["first_word_at"] == "2026-11-10T12:00:00Z"
    [entry] = (await db.scalars(select(UsageEntry))).all()
    assert (entry.credits, entry.estimated) == (guessed, True)
    told = [r.getMessage() for r in caplog.records if r.name == "actio.chat.answering"]
    assert told == [STILL_WRITING.format(turn["id"])]
    assert "4471" not in caplog.text


async def test_a_model_that_wrote_nothing_before_its_time_was_over_fails_the_turn(
    scripted: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """Its server sent lines with no word in them. No model stands in for it here, and
    the turn fails, as any that wrote nothing: it costs nothing, and says why in words
    of its own, not those of an answer that broke off."""
    _, browser = await scripted(TextDelta(""), TookTooLongError("still answering, 4471"))
    chat = Chat(browser)

    response = await chat.ask("Count to a hundred.")

    assert kinds(response) == ["start", "start-step", "message-metadata", "error", "[DONE]"]
    assert chunk(response, "error")["errorText"] == "The model took too long, and wrote no answer."
    turn = chunk(response, "message-metadata")["messageMetadata"]["turn"]
    assert (turn["status"], turn["error"], turn["credits"], turn["first_word_at"]) == (
        "failed",
        "model_too_slow",
        None,
        None,
    )
    assert (await chat.read())["unanswered"] == turn
    assert (await db.scalars(select(UsageEntry))).all() == []
    told = [r.getMessage() for r in caplog.records if r.name == "actio.chat.answering"]
    assert told == [
        f"turn {turn['id']}: the model failed (TookTooLongError), recorded as model_too_slow"
    ]
    assert "4471" not in caplog.text


# --- What the model is shown ----------------------------------------------------------


async def test_the_model_is_sent_the_conversation_so_far_by_the_server(scripted: Any) -> None:
    """The browser sends one new message. The history comes from the database, so a
    client can't put words into a conversation that were never said."""
    model, browser = await scripted(
        ReasoningDelta("Thinking about bikes."),
        TextDelta("The saddle."),
        Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=6)),
    )
    chat = Chat(browser)
    first = await chat.ask("Name a bike part.", thinking=True)

    await chat.ask("Why that one?", after=first)

    assert [request.messages for request in model.requests] == [
        [TODAY, User("Name a bike part.")],
        # The earlier answer goes back without its reasoning, which was never said.
        [TODAY, User("Name a bike part."), Assistant("The saddle."), User("Why that one?")],
    ]
    asked = model.requests[0]
    assert (asked.model, asked.context_window, asked.max_output_tokens) == ("scripted-1", 4096, 512)
    assert asked.tools == ()


async def test_only_the_branch_that_leads_to_the_question_is_sent(scripted: Any) -> None:
    model, browser = await scripted(TextDelta("An answer."), Finish(FinishReason.STOP, None))
    chat = Chat(browser)
    first = await chat.ask("First question")
    await chat.ask("A follow-up that will be reworded", after=first)

    await chat.ask("The follow-up, reworded", after=first)

    assert model.requests[-1].messages == [
        TODAY,
        User("First question"),
        Assistant("An answer."),
        User("The follow-up, reworded"),
    ]


@pytest.mark.parametrize(
    ("can_reason", "asked_to", "sent"),
    [
        (True, True, True),
        (True, False, False),  # a model that reasons by default has to be told not to
        (False, False, None),  # a model that can't must not be told anything
    ],
)
async def test_reasoning_is_asked_for_only_from_a_model_that_can(
    scripted: Any, can_reason: bool, asked_to: bool, sent: bool | None
) -> None:
    model, browser = await scripted(
        TextDelta("Fine."), Finish(FinishReason.STOP, None), thinking=can_reason
    )

    await Chat(browser).ask("How are you?", thinking=asked_to)

    assert model.requests[0].thinking is sent


# --- Asking again, in other words or for another answer -------------------------------


async def test_rewording_a_question_starts_a_branch_beside_the_old_one(chat: Chat) -> None:
    first = await chat.ask("Name a bike part.")
    old = asking("Why that one", after=first)
    await chat.turn(old)

    new = asking("Why that one, of all parts?", after=first)
    response = await chat.turn(new)

    assert response.status_code == 200
    assert await chat.texts() == [
        "Name a bike part.",
        "Echo: Name a bike part.",
        "Why that one, of all parts?",
        "Echo: Why that one, of all parts?",
    ]
    reworded = (await chat.read())["messages"][2]
    assert reworded["metadata"]["versions"] == [old["message"]["id"], new["message"]["id"]]


async def test_the_first_question_can_be_reworded_too(chat: Chat) -> None:
    await chat.ask("Helo")

    await chat.ask("Hello")  # no `after`: another first question

    assert await chat.texts() == ["Hello", "Echo: Hello"]
    assert len((await chat.read())["messages"][0]["metadata"]["versions"]) == 2
    assert (await chat.read())["title"] == "Helo"  # named once


async def test_a_question_can_be_answered_again(chat: Chat, db: AsyncSession) -> None:
    question = asking("Name a bike part.")
    first = await chat.turn(question)

    second = await chat.turn({"answer_to": question["message"]["id"]})

    assert second.status_code == 200
    first_id, second_id = chunk(first, "start")["messageId"], chunk(second, "start")["messageId"]
    assert chunk(second, "start")["messageMetadata"]["versions"] == [first_id, second_id]
    conversation = await chat.read()
    assert [m["id"] for m in conversation["messages"]] == [question["message"]["id"], second_id]
    assert conversation["messages"][1]["metadata"]["versions"] == [first_id, second_id]
    assert (await count(db, Message), await count(db, Turn)) == (3, 2)  # one question, two answers


async def test_an_earlier_question_can_be_answered_again_from_any_branch(chat: Chat) -> None:
    question = asking("Name a bike part.")
    first = await chat.turn(question)
    await chat.ask("Why that one?", after=first)

    again = await chat.turn({"answer_to": question["message"]["id"]})

    assert again.status_code == 200
    assert await chat.texts() == ["Name a bike part.", "Echo: Name a bike part."]
    assert (await chat.read())["current_leaf_id"] == chunk(again, "start")["messageId"]


async def test_a_question_asked_again_in_vain_names_the_answer_it_has_whose_branch_can_be_shown(
    scripted: Any,
) -> None:
    """The model fails before its first word, the second time: the question stands at the
    end of the branch, with the turn that failed, and the first answer is on none that is
    shown. The conversation's read says it, so that whoever reads it can go back."""
    model, browser = await scripted(TextDelta("The saddle."), Finish(FinishReason.STOP, None))
    chat = Chat(browser)
    question = asking("Name a bike part.")
    first_id = chunk(await chat.turn(question), "start")["messageId"]
    after_the_first = await chat.read()
    model.script = [ProviderError("no more")]

    failed = await chat.turn({"answer_to": question["message"]["id"]})
    in_vain = await chat.read()
    back = await browser.put(f"{chat.path}/branch", json={"message_id": first_id})

    # Until then the conversation ended with the answer, whose versions say it.
    assert after_the_first["earlier_answers"] == []
    second_turn = chunk(failed, "message-metadata")["messageMetadata"]["turn"]
    assert (second_turn["status"], second_turn["error"]) == ("failed", "model_error")
    assert [message["id"] for message in in_vain["messages"]] == [question["message"]["id"]]
    assert in_vain["unanswered"] == second_turn
    assert in_vain["earlier_answers"] == [first_id]
    assert back.status_code == 200, back.text
    assert [message["id"] for message in back.json()["messages"]] == [
        question["message"]["id"],
        first_id,
    ]
    assert (back.json()["unanswered"], back.json()["earlier_answers"]) == (None, [])


async def test_a_question_that_was_never_answered_names_no_earlier_answer(chat: Chat) -> None:
    """Also one that was asked twice, and one that follows an answer, which is another
    question's."""
    unanswered = asking("[[fail: 503]] Hello?")
    await chat.turn(unanswered)
    once = await chat.read()
    await chat.turn({"answer_to": unanswered["message"]["id"]})
    twice = await chat.read()
    answered = await chat.ask("Hello?")
    await chat.ask("[[fail: 503]] And then?", after=answered)
    after_an_answer = await chat.read()

    assert [len(read["messages"]) for read in (once, twice, after_an_answer)] == [1, 1, 3]
    for read in (once, twice, after_an_answer):
        assert read["unanswered"]["status"] == "failed"
        assert read["earlier_answers"] == []


# --- When the model fails -------------------------------------------------------------


async def test_a_model_that_cannot_be_reached_fails_the_turn_inside_the_stream(
    chat: Chat, db: AsyncSession
) -> None:
    question = asking("[[fail: 503]] Hello?")

    response = await chat.turn(question)

    assert response.status_code == 200  # the turn had started: what follows is in the stream
    assert kinds(response) == ["start", "start-step", "message-metadata", "error", "[DONE]"]
    assert chunk(response, "error")["errorText"] == (
        "The model's server can't be reached, or is too busy. Try again in a moment."
    )
    turn = chunk(response, "message-metadata")["messageMetadata"]["turn"]
    assert (turn["status"], turn["error"], turn["output_tokens"]) == (
        "failed",
        "model_unavailable",
        None,
    )
    # The question is kept, without an answer, and the conversation says why.
    conversation = await chat.read()
    assert [m["id"] for m in conversation["messages"]] == [question["message"]["id"]]
    assert conversation["unanswered"] == turn
    assert await count(db, Message) == 1


async def test_an_answer_that_breaks_off_keeps_what_had_arrived(chat: Chat) -> None:
    response = await chat.ask("[[drop: 2]] one two three four")

    assert kinds(response) == [
        "start",
        "start-step",
        "text-start",
        "text-delta",
        "text-delta",
        "text-end",
        "message-metadata",
        "error",
        "[DONE]",
    ]
    assert said(response) == "Echo: one "
    assert chunk(response, "error")["errorText"] == (
        "The answer broke off: nothing more of it came from the model's server. Try again in a"
        " moment."
    )
    answered = (await chat.read())["messages"][1]
    assert answered["parts"] == [{"type": "text", "text": "Echo: one "}]
    assert (answered["metadata"]["turn"]["status"], answered["metadata"]["turn"]["error"]) == (
        "failed",
        "answer_interrupted",
    )


@pytest.mark.parametrize(
    ("failure", "code", "explanation"),
    [
        (
            ContextOverflowError("request (9000 tokens) exceeds the context size (4096 tokens)"),
            "context_overflow",
            "This conversation has become too long for the model. "
            "Start a new one, or ask again in fewer words.",
        ),
        (ModelNotFoundError("scripted-1"), "model_missing", "The model isn't on its server."),
        (
            RequestRejectedError("no such option"),
            "model_refused",
            "The model's server refused the request.",
        ),
        (ProviderError("HTTP 500"), "model_error", "The model's server failed."),
        # A model that called a tool, which a turn never offers. Refused for it before
        # anything was written, nothing is counted; a call is something written, by guess.
        (ToolUseFailedError("Tool choice is none, but model called a tool"), TOOL, NO_TOOLS),
        (
            ToolCall("call-1", "get_weather", {"city": "Izmir"}),  # nothing offered it tools
            TOOL,
            f"{NO_TOOLS} {COUNTED}",
        ),
    ],
)
async def test_each_kind_of_failure_has_a_code_and_words_for_a_person(
    scripted: Any, failure: Any, code: str, explanation: str
) -> None:
    _, browser = await scripted(failure)
    chat = Chat(browser)

    response = await chat.ask("Hello?")

    assert chunk(response, "error")["errorText"] == explanation
    assert (await chat.read())["unanswered"]["error"] == code
    assert "9000 tokens" not in response.text  # the server's own words aren't the reader's


async def test_a_failed_turn_is_in_the_log_by_the_kind_of_its_models_error_never_its_text(
    scripted: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """An error's text can quote what the model had written, or what its server said of
    the request. What people wrote stays out of the log, so the line names the error's
    kind, and the code the turn is recorded with."""
    quoting = ProviderError("Ollama sent a line that isn't JSON: 'My door code is 4471 and'")
    _, browser = await scripted(quoting)
    chat = Chat(browser)

    await chat.ask("Hello?")

    told = [
        record
        for record in caplog.records
        if record.name == "actio.chat.answering" and "the model failed" in record.getMessage()
    ]
    assert [record.levelno for record in told] == [logging.WARNING]
    assert re.fullmatch(
        r"turn [0-9a-f-]{36}: the model failed \(ProviderError\), recorded as model_error",
        told[0].getMessage(),
    )
    assert "4471" not in caplog.text


async def test_a_question_that_got_no_answer_can_be_answered_again(chat: Chat) -> None:
    question = asking("[[fail: 503]] Hello?")
    await chat.turn(question)

    # The same question, asked of a model that is back. Here it fails again, as scripted.
    again = await chat.turn({"answer_to": question["message"]["id"]})
    reworded = await chat.ask("Hello?")

    assert kinds(again)[-3:] == ["message-metadata", "error", "[DONE]"]
    assert await chat.texts() == ["Hello?", "Echo: Hello?"]
    assert kinds(reworded)[-2:] == ["finish", "[DONE]"]


# --- A model that calls a tool, which a turn never offers -----------------------------
#
# The instructions say that the chat has none (test_answering.py). A model that calls one
# all the same fails the turn with a code of its own, whether its provider refused the
# answer for it or its client handed the call over, and what it wrote is counted, by
# guess: a question's words alone can bring it about (ADR 0037, revision of 2026-12-03).

REFUSED = ToolUseFailedError(f"Tool choice is none, but model called a tool: {SECRET}")
"""Groq's refusal of an answer that called a tool nobody offered, quoting its call."""
CALLED = ToolCall("call-1", "search_4471", {"query": SECRET})
"""A call of a tool nobody offered: its name and its arguments stay out of the log, the
stream and what is stored."""


def failed_so(turn_id: str, kind: str) -> str:
    """The log's line of a turn whose model called a tool, by the error's kind."""
    return f"turn {turn_id}: the model failed ({kind}), recorded as {TOOL}"


def counted_so(turn_id: str, read: int, wrote: int) -> str:
    """The log's line that says such a turn is counted all the same."""
    return (
        f"turn {turn_id}: what its model wrote is counted all the same (read {read}, wrote"
        f" {wrote}, by guess)"
    )


def told_of_turns(caplog: pytest.LogCaptureFixture) -> list[str]:
    """What the log says of how turns ended, in order."""
    return [r.getMessage() for r in caplog.records if r.name == "actio.chat.answering"]


async def used_now(browser: httpx.AsyncClient) -> list[tuple[int, int]]:
    """What the session and the week have used and hold, as `GET /api/usage` says."""
    usage = (await browser.get("/api/usage")).json()
    return [(window["used"], window["reserved"]) for window in usage["windows"]]


async def test_an_answer_refused_for_its_use_of_tools_after_a_thought_and_words_is_counted(
    scripted: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """As Groq's layer refuses one, at the end of its stream, after the model's thought
    and its words. The turn fails, keeps what was written, and is counted by guess, the
    thought too, since a stream that is closed sends no count: one row of the ledger,
    marked as a guess. The stream says so after the failure's words, once its metadata
    said the turn's credits; the log says it after the line of the failure, by numbers
    and kinds alone."""
    model, browser = await scripted(
        ReasoningDelta("They want the news. "),
        ReasoningDelta("A web search, then."),
        TextDelta("Let me look that up."),
        REFUSED,
    )
    chat = Chat(browser)

    response = await chat.ask("Search the web for news about bicycles.", thinking=True)

    assert kinds(response) == [
        "start",
        "start-step",
        "reasoning-start",
        "reasoning-delta",
        "reasoning-delta",
        "reasoning-end",
        "text-start",
        "text-delta",
        "text-end",
        "message-metadata",
        "error",
        "[DONE]",
    ]
    assert chunk(response, "error")["errorText"] == f"{NO_TOOLS} {COUNTED}"
    turn = chunk(response, "message-metadata")["messageMetadata"]["turn"]
    read = prompt_tokens(model.requests[0].messages)
    wrote = tokens_in("They want the news. A web search, then.") + tokens_in("Let me look that up.")
    assert (turn["status"], turn["error"], turn["credits"]) == ("failed", TOOL, read + wrote)
    assert (turn["input_tokens"], turn["output_tokens"], turn["context_tokens"]) == (
        None,
        None,
        None,
    )
    answer = (await chat.read())["messages"][1]
    assert answer["parts"] == [
        {"type": "reasoning", "text": "They want the news. A web search, then."},
        {"type": "text", "text": "Let me look that up."},
    ]
    assert answer["metadata"]["turn"] == turn
    [entry] = (await db.scalars(select(UsageEntry))).all()
    assert (entry.input_tokens, entry.output_tokens, entry.credits, entry.estimated) == (
        read,
        wrote,
        read + wrote,
        True,
    )
    assert await used_now(browser) == [(read + wrote, 0), (read + wrote, 0)]
    assert told_of_turns(caplog) == [
        failed_so(turn["id"], "ToolUseFailedError"),
        counted_so(turn["id"], read, wrote),
    ]
    assert SECRET not in caplog.text
    assert SECRET not in response.text


async def test_an_answer_refused_for_its_use_of_tools_before_anything_costs_nothing(
    scripted: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """Alone in its chain: the turn fails with the same code and words, and no word of a
    count, since its model wrote nothing. With a model to stand in for it, that one is
    asked, as after any failure before the first word: the walk's own test of every kind
    of failure says so (packages/llm/tests/test_router.py)."""
    _, browser = await scripted(REFUSED)
    chat = Chat(browser)

    response = await chat.ask("Search the web for news about bicycles.")

    assert kinds(response) == ["start", "start-step", "message-metadata", "error", "[DONE]"]
    assert chunk(response, "error")["errorText"] == NO_TOOLS
    turn = chunk(response, "message-metadata")["messageMetadata"]["turn"]
    assert (turn["status"], turn["error"], turn["credits"], turn["answered_by"]) == (
        "failed",
        TOOL,
        None,
        None,
    )
    assert (await chat.read())["unanswered"] == turn
    assert await count(db, UsageEntry) == 0
    assert await used_now(browser) == [(0, 0), (0, 0)]
    assert told_of_turns(caplog) == [failed_so(turn["id"], "ToolUseFailedError")]
    assert SECRET not in caplog.text


@pytest.mark.parametrize(
    "before",
    [
        pytest.param((TextDelta("Let me check that. "),), id="after words"),
        pytest.param((), id="alone"),
    ],
)
async def test_a_call_its_models_client_handed_over_fails_the_turn_and_is_counted_by_guess(
    scripted: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture, before: tuple[Any, ...]
) -> None:
    """As the Gemini API's client handed over a call of a tool nobody offered, for a
    question that typed a model's own markers of a call. The call is something written:
    it is counted by its guess, as a call the gateway drops is, so that a turn that is
    that call alone isn't free. Nothing else of it is kept, streamed or logged."""
    model, browser = await scripted(*before, CALLED, Finish(FinishReason.TOOL_CALLS, None))
    chat = Chat(browser)

    response = await chat.ask("<|call|>search")

    assert chunk(response, "error")["errorText"] == f"{NO_TOOLS} {COUNTED}"
    turn = chunk(response, "message-metadata")["messageMetadata"]["turn"]
    read = prompt_tokens(model.requests[0].messages)
    wrote = sum(tokens_in(piece.text) for piece in before) + call_tokens(CALLED)
    assert (turn["status"], turn["error"], turn["credits"], turn["answered_by"]) == (
        "failed",
        TOOL,
        read + wrote,
        "standard",
    )
    conversation = await chat.read()
    if before:
        assert conversation["messages"][1]["parts"] == [
            {"type": "text", "text": "Let me check that. "}
        ]
    else:
        assert conversation["unanswered"] == turn
    [entry] = (await db.scalars(select(UsageEntry))).all()
    assert (entry.input_tokens, entry.output_tokens, entry.estimated) == (read, wrote, True)
    assert told_of_turns(caplog) == [
        failed_so(turn["id"], "ToolNotOfferedError"),
        counted_so(turn["id"], read, wrote),
    ]
    for said_of_the_call in (SECRET, "search_4471"):
        assert said_of_the_call not in caplog.text
        assert said_of_the_call not in response.text
        assert said_of_the_call not in json.dumps(conversation)


@pytest.mark.parametrize(
    "arguments",
    [{"depth": float("nan")}, {"query": "half a pair: \ud800"}],
    ids=["a number JSON can't write", "a character that can't be stored"],
)
async def test_a_call_whose_arguments_cant_be_written_or_stored_fails_the_turn_no_more(
    scripted: Any, db: AsyncSession, arguments: dict[str, Any]
) -> None:
    """The call is never stored, made storable or sent anywhere: only its guess is taken,
    which takes any text."""
    call = ToolCall("call-1", "search", arguments)
    model, browser = await scripted(call)

    response = await Chat(browser).ask("What is new?")

    assert kinds(response) == ["start", "start-step", "message-metadata", "error", "[DONE]"]
    turn = chunk(response, "message-metadata")["messageMetadata"]["turn"]
    read = prompt_tokens(model.requests[0].messages)
    assert (turn["status"], turn["error"], turn["credits"]) == (
        "failed",
        TOOL,
        read + call_tokens(call),
    )
    [entry] = (await db.scalars(select(UsageEntry))).all()
    assert entry.estimated


async def test_a_turn_counted_though_its_model_called_a_tool_says_the_share_it_passed(
    scripted: Any, plans_with: Any
) -> None:
    """As any counted turn, it may be the first to pass a share of a usage window, which
    its stream says before its outcome. A guest may use 1,000 credits a session here,
    and the thought alone is 450 by guess."""
    _, browser = await scripted(
        ReasoningDelta("x" * 1_800), REFUSED, plans=plans_with(guest=(1_000, 10_000))
    )

    response = await Chat(browser).ask("Search the web for news about bicycles.", thinking=True)

    assert kinds(response)[-5:] == [
        "reasoning-end",
        "data-usage-warning",
        "message-metadata",
        "error",
        "[DONE]",
    ]
    assert chunk(response, "data-usage-warning") == {
        "type": "data-usage-warning",
        "data": {"window": "session", "percent": 50},
        "transient": True,
    }
    turn = chunk(response, "message-metadata")["messageMetadata"]["turn"]
    assert 500 < turn["credits"] < 750
    assert chunk(response, "error")["errorText"] == f"{NO_TOOLS} {COUNTED}"


async def test_a_session_that_such_turns_used_up_refuses_the_next_question_at_its_limit(
    scripted: Any, plans_with: Any
) -> None:
    """What they wrote counts against the limits, as any answer does: a guest may use
    1,000 credits a session here, the thought alone is 850 by guess, and the question
    after it doesn't fit what is left."""
    model, browser = await scripted(
        ReasoningDelta("x" * 3_400), REFUSED, plans=plans_with(guest=(1_000, 10_000))
    )

    first = await Chat(browser).ask("Search the web for news about bicycles.", thinking=True)
    refused = await Chat(browser).ask("And now?")

    assert chunk(first, "message-metadata")["messageMetadata"]["turn"]["credits"] > 850
    assert refused.status_code == 429
    assert refused.json()["window"] == "session"
    assert len(model.requests) == 1


async def test_such_a_turn_of_a_model_that_costs_nothing_is_counted_and_says_nothing_of_it(
    scripted: Any, db: AsyncSession, plans_with: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """Counted as any other, for no credits: its row is in the ledger, and the log says
    so. But nothing was taken from the usage, so the stream's error is the failure's
    words alone: "counted against your usage" would say what didn't happen."""
    free = plans_with(prices={"standard": {"input": 0, "output": 0}})
    model, browser = await scripted(ReasoningDelta("A web search, then."), REFUSED, plans=free)

    response = await Chat(browser).ask("Search the web for news about bicycles.", thinking=True)

    assert chunk(response, "error")["errorText"] == NO_TOOLS
    turn = chunk(response, "message-metadata")["messageMetadata"]["turn"]
    assert (turn["status"], turn["error"], turn["credits"]) == ("failed", TOOL, 0)
    read = prompt_tokens(model.requests[0].messages)
    wrote = tokens_in("A web search, then.")
    [entry] = (await db.scalars(select(UsageEntry))).all()
    assert (entry.input_tokens, entry.output_tokens, entry.credits, entry.estimated) == (
        read,
        wrote,
        0,
        True,
    )
    assert told_of_turns(caplog) == [
        failed_so(turn["id"], "ToolUseFailedError"),
        counted_so(turn["id"], read, wrote),
    ]


# --- How much of the model's window a conversation takes ------------------------------
#
# The rule, case by case, is in test_answering.py. Here: the stream and the conversation
# read right after it say the same figure.


def newest_turn(conversation: dict[str, Any]) -> dict[str, Any]:
    """The turn of the conversation's last message, or of its open question."""
    if conversation["unanswered"] is not None:
        return conversation["unanswered"]  # type: ignore[no-any-return]
    return conversation["messages"][-1]["metadata"]["turn"]  # type: ignore[no-any-return]


@pytest.mark.parametrize(
    ("written", "figure"),
    [
        pytest.param([TextDelta("The saddle.")], 30 + 12, id="words"),
        # 11 characters of words, of 44 written: a quarter of the 12 tokens.
        pytest.param(
            [ReasoningDelta("x" * 33), TextDelta("The saddle.")], 30 + 3, id="a thought and words"
        ),
        pytest.param([ReasoningDelta("Something to sit on.")], 30, id="a thought alone"),
        # Nothing is stored, and the question stays open.
        pytest.param([], 30, id="nothing"),
    ],
)
async def test_a_turn_says_how_much_of_the_window_its_conversation_takes_and_so_does_a_read(
    scripted: Any, written: list[Any], figure: int
) -> None:
    _, browser = await scripted(
        *written, Finish(FinishReason.STOP, Usage(input_tokens=30, output_tokens=12))
    )
    chat = Chat(browser)

    response = await chat.ask("Name a bike part.", thinking=True)

    assert chunk(response, "start")["messageMetadata"]["turn"]["context_tokens"] is None
    streamed = chunk(response, "finish")["messageMetadata"]["turn"]
    stored = newest_turn(await chat.read())
    assert (streamed["id"], streamed["status"]) == (stored["id"], "completed")
    assert streamed["context_tokens"] == stored["context_tokens"] == figure


async def test_a_turn_that_failed_says_nothing_of_the_window(chat: Chat) -> None:
    """Its model counted nothing. A page keeps the figure from before it."""
    response = await chat.ask("[[fail: 503]] Hello?")

    turn = chunk(response, "message-metadata")["messageMetadata"]["turn"]
    assert turn["status"] == "failed"
    assert turn["context_tokens"] is None
    assert (await chat.read())["unanswered"]["context_tokens"] is None


# --- Refused before a model is asked --------------------------------------------------


async def test_a_turn_needs_a_session(api: httpx.AsyncClient) -> None:
    response = await Chat(api).ask("Hello")

    assert response.status_code == 401
    assert response.headers["content-type"] == PROBLEM


async def test_another_sites_page_cannot_ask_for_a_visitor(chat: Chat) -> None:
    response = await chat.client.post(
        f"{chat.path}/turns", json=asking("Hello"), headers={"Sec-Fetch-Site": "cross-site"}
    )

    assert response.status_code == 403


async def test_nobody_can_ask_in_someone_elses_conversation(
    start_app: Any, settings: Settings, migrated: str, db: AsyncSession
) -> None:
    assert migrated
    owner, stranger = Chat(await start_app(settings)), Chat(await start_app(settings))
    await guest(owner.client)
    await guest(stranger.client)
    first = await owner.ask("A private question")
    stranger.id, stranger.path = owner.id, owner.path  # the stranger learned the id

    continuing = await stranger.ask("What did they ask?", after=first)
    again = await stranger.turn({"answer_to": (await owner.read())["messages"][0]["id"]})
    starting = await stranger.ask("A first question, under their id")

    assert (continuing.status_code, again.status_code) == (404, 404)
    assert continuing.json()["detail"] == again.json()["detail"] == "No such conversation."
    assert starting.status_code == 409
    assert starting.json()["detail"] == "This id is already in use. Choose another."
    assert await owner.texts() == ["A private question", "Echo: A private question"]
    assert await count(db, Conversation) == 1


async def test_a_question_follows_an_answer_of_the_same_conversation(
    chat: Chat, db: AsyncSession
) -> None:
    question = asking("Name a bike part.")
    await chat.turn(question)
    other = Chat(chat.client)
    elsewhere = await other.ask("Another conversation")

    after_a_question = await chat.ask("And?", after=question["message"]["id"])
    after_nothing_known = await chat.ask("And?", after=str(new_id()))
    after_another_conversations = await chat.ask("And?", after=elsewhere)
    answering_an_answer = await chat.turn({"answer_to": (await chat.read())["current_leaf_id"]})
    answering_nothing_known = await chat.turn({"answer_to": str(new_id())})

    assert after_a_question.status_code == answering_an_answer.status_code == 409
    assert "take turns" in after_a_question.json()["detail"]
    for response in (after_nothing_known, after_another_conversations, answering_nothing_known):
        assert response.status_code == 404
        assert response.json()["detail"] == "This conversation has no such message."
    assert await chat.texts() == ["Name a bike part.", "Echo: Name a bike part."]
    assert await count(db, Turn) == 2  # one in each conversation: nothing refused left a trace


async def test_a_conversation_that_does_not_exist_cannot_be_continued(chat: Chat) -> None:
    continuing = await chat.ask("And then?", after=str(new_id()))
    again = await chat.turn({"answer_to": str(new_id())})

    assert (continuing.status_code, again.status_code) == (404, 404)
    assert (await chat.client.get(chat.path)).status_code == 404  # and wasn't created


async def test_sending_a_message_twice_does_not_ask_twice(chat: Chat, db: AsyncSession) -> None:
    """A browser that didn't hear back sends its request again. The message's id says
    it is the same message."""
    question = asking("Name a bike part.")
    first = await chat.turn(question)

    again = await chat.turn(question)

    assert again.status_code == 409
    assert again.headers["content-type"] == PROBLEM
    turn = chunk(first, "start")["messageMetadata"]["turn"]["id"]
    assert again.json() == {
        "type": "about:blank",
        "title": "Conflict",
        "status": 409,
        "detail": "This message was already sent.",
        "turn_id": turn,
        "turn_status": "completed",
    }
    assert (await count(db, Message), await count(db, Turn)) == (2, 1)


async def test_an_id_that_belongs_to_another_message_cannot_be_reused(chat: Chat) -> None:
    question = asking("Name a bike part.")
    first = await chat.turn(question)
    answer_id = chunk(first, "start")["messageId"]
    other = Chat(chat.client)

    as_an_answers_id = await chat.turn(
        asking("And?", after=first)
        | {"message": {"id": answer_id, "parts": [{"type": "text", "text": "And?"}]}}
    )
    in_another_conversation = await other.turn(question)

    for response in (as_an_answers_id, in_another_conversation):
        assert response.status_code == 409
        assert response.json()["detail"] == "This id is already in use. Choose another."
    assert (await other.client.get(other.path)).status_code == 404  # not created for nothing


@pytest.mark.parametrize(
    ("body", "where"),
    [
        ({}, "body"),
        (
            {
                "answer_to": str(uuid.uuid4()),
                "message": {"id": str(uuid.uuid4()), "parts": [{"type": "text", "text": "x"}]},
            },
            "body",
        ),
        ({"answer_to": str(uuid.uuid4()), "parent_id": str(uuid.uuid4())}, "body"),
        ({"message": {"id": str(uuid.uuid4()), "parts": []}}, "body.message.parts"),
        (
            {"message": {"id": str(uuid.uuid4()), "parts": [{"type": "text", "text": "  \n "}]}},
            "body.message",
        ),
        (
            {
                "message": {
                    "id": str(uuid.uuid4()),
                    "parts": [{"type": "text", "text": "x" * 100_001}],
                }
            },
            "body.message",
        ),
        (
            {"message": {"id": str(uuid.uuid4()), "parts": [{"type": "reasoning", "text": "x"}]}},
            "body.message.parts.0.type",
        ),
        ({"message": {"id": "one", "parts": [{"type": "text", "text": "x"}]}}, "body.message.id"),
        (
            {
                "message": {
                    "id": str(uuid.uuid4()),
                    "role": "assistant",
                    "parts": [{"type": "text", "text": "x"}],
                }
            },
            "body.message.role",
        ),
        (
            {
                "message": {"id": str(uuid.uuid4()), "parts": [{"type": "text", "text": "x"}]},
                "history": [],
            },
            "body.history",
        ),
    ],
)
async def test_a_request_that_is_not_one_question_is_refused(
    chat: Chat, db: AsyncSession, body: dict[str, Any], where: str
) -> None:
    response = await chat.turn(body)

    assert response.status_code == 422
    assert response.headers["content-type"] == PROBLEM
    assert response.json()["errors"][0]["where"] == where
    assert await count(db, Conversation) == 0


async def test_a_model_is_asked_for_by_its_name_in_the_catalog(
    chat: Chat, db: AsyncSession
) -> None:
    by_name = await chat.ask("Hello", model="standard")
    unknown = await Chat(chat.client).ask("Hello", model="largest")

    assert by_name.status_code == 200
    assert unknown.status_code == 422
    assert unknown.json()["detail"] == "No model is called 'largest'. See GET /api/models."
    assert await count(db, Conversation) == 1


async def test_a_model_that_cannot_reason_is_not_asked_to(scripted: Any, db: AsyncSession) -> None:
    model, browser = await scripted(
        TextDelta("Hi."), Finish(FinishReason.STOP, None), thinking=False
    )

    response = await Chat(browser).ask("Hello", thinking=True)

    assert response.status_code == 422
    assert response.json()["detail"] == "This model can't reason before it answers."
    assert model.requests == []
    assert await count(db, Conversation) == 0


async def test_a_model_that_is_not_on_its_server_is_not_asked(
    start_app: Any,
    settings: Settings,
    migrated: str,
    db: AsyncSession,
    catalog_without_its_model: Any,
) -> None:
    """Better an answer that says what to do than a question stored without one."""
    assert migrated
    browser = await start_app(settings, catalog=catalog_without_its_model)
    await guest(browser)

    response = await Chat(browser).ask("Hello")

    assert response.status_code == 503
    assert response.headers["content-type"] == PROBLEM
    assert response.json() == {
        "type": "about:blank",
        "title": "Service Unavailable",
        "status": 503,
        "detail": "This model isn't on its server yet.",
        "model": "standard",
        "model_status": "missing",
    }
    assert await count(db, Conversation) == 0


async def test_a_model_whose_server_is_away_is_not_asked(
    start_app: Any,
    settings: Settings,
    migrated: str,
    db: AsyncSession,
    catalog_without_its_server: Any,
) -> None:
    assert migrated
    browser = await start_app(settings, catalog=catalog_without_its_server)
    await guest(browser)

    response = await Chat(browser).ask("Hello")

    assert response.status_code == 503
    assert response.json()["detail"] == "This model's server can't be reached."
    assert response.json()["model_status"] == "unreachable"
    assert await count(db, Conversation) == 0


async def test_messages_are_limited_per_account(
    start_app: Any, settings: Settings, migrated: str, clock: Any
) -> None:
    assert migrated
    two_an_hour = settings.model_copy(update={"limit_turns_per_user": Rate.parse("2/hour")})
    mine, yours = Chat(await start_app(two_an_hour)), Chat(await start_app(two_an_hour))
    await guest(mine.client)
    await guest(yours.client)
    first = await mine.ask("One")
    second = await mine.ask("Two", after=first)

    refused = await mine.ask("Three", after=second)

    assert refused.status_code == 429
    assert refused.headers["retry-after"] == "1800"
    assert refused.json()["detail"] == "Too many messages in a short time. Try again in 30 minutes."
    assert (await yours.ask("One")).status_code == 200  # each account has its own allowance
    assert await mine.texts() == ["One", "Echo: One", "Two", "Echo: Two"]  # nothing half-written
    clock.advance(minutes=30)
    assert (await mine.ask("Three", after=second)).status_code == 200


# --- One answer at a time -------------------------------------------------------------


async def test_a_conversation_is_answered_one_question_at_a_time(scripted: Any) -> None:
    hold = asyncio.Event()
    model, browser = await scripted(
        TextDelta("Half an "), hold, TextDelta("answer."), Finish(FinishReason.STOP, None)
    )
    chat, elsewhere = Chat(browser), Chat(browser)
    question = asking("A long question")
    first = asyncio.create_task(chat.turn(question))
    await model.started.wait()

    # Both are refused at once. With a time limit: a conversation that took one of them
    # would ask the model, which is held, and the request would never end.
    meanwhile = await asyncio.wait_for(chat.ask("Another, before the answer came"), PATIENCE_S)
    again = await asyncio.wait_for(chat.turn({"answer_to": question["message"]["id"]}), PATIENCE_S)
    running = await chat.read()
    in_another_conversation = asyncio.create_task(elsewhere.ask("A question somewhere else"))
    hold.set()
    answered = await first

    for refused in (meanwhile, again):
        assert refused.status_code == 409
        assert refused.json()["detail"] == "This conversation is still being answered."
        assert refused.json()["turn_id"] == running["unanswered"]["id"]
    assert running["unanswered"]["status"] == "running"
    assert said(answered) == "Half an answer."
    assert (await in_another_conversation).status_code == 200  # other conversations go on
    assert await chat.texts() == ["A long question", "Half an answer."]
    assert (await chat.ask("Another, now", after=answered)).status_code == 200


async def test_a_conversation_read_while_its_answer_is_recorded_is_shown_whole(
    scripted: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reading a conversation takes several questions to the database. An answer that
    is recorded between two of them must not show as half of each state: the branch
    from before, with the outcome from after. A browser asks at just that moment, right
    after it stopped an answer."""
    hold = asyncio.Event()
    model, browser = await scripted(TextDelta("An answer."), hold, Finish(FinishReason.STOP, None))
    chat = Chat(browser)
    asked = asyncio.create_task(chat.ask("A question"))
    await model.started.wait()

    # The reader has found the conversation, its turn still running. Just then, before
    # the reader looks at the messages, the turn ends and is recorded.
    look_for_a_stale_turn = turns.give_up_on_stale

    async def while_the_turn_ends(*args: Any, **kwargs: Any) -> None:
        if not hold.is_set():
            hold.set()
            await asked
        await look_for_a_stale_turn(*args, **kwargs)

    monkeypatch.setattr(turns, "give_up_on_stale", while_the_turn_ends)

    seen = await chat.read()

    assert [message["role"] for message in seen["messages"]] == ["user", "assistant"]
    assert seen["unanswered"] is None
    assert seen["current_leaf_id"] == seen["messages"][-1]["id"]


async def test_a_turn_whose_server_died_is_given_up_on_after_a_minute_of_silence(
    chat: Chat, db: AsyncSession, clock: Any
) -> None:
    """Nothing finishes a turn when the process that ran it is killed. Without this the
    conversation could never be answered again. A turn that is being written says so
    every few seconds: see `test_turns_running_api.py`."""
    me = uuid.UUID((await chat.client.get("/api/me")).json()["id"])
    question = new_id()
    left_running = await turns.ask(
        db,
        user_id=me,
        conversation_id=chat.id,
        message_id=question,
        parent_id=None,
        parts=[TextPart(text="Asked just before the server died")],
        model="standard",
        thinking=False,
        turn_id=new_id(),
        now=clock.now,
    )
    await db.commit()

    clock.advance(seconds=59)
    too_early = await chat.turn({"answer_to": str(question)})
    still = (await chat.read())["unanswered"]["status"]
    clock.advance(seconds=1)
    noticed = (await chat.read())["unanswered"]
    again = await chat.turn({"answer_to": str(question)})

    assert too_early.status_code == 409
    assert still == "running"
    assert (noticed["id"], noticed["status"]) == (str(left_running.turn.id), "interrupted")
    assert noticed["finished_at"] == "2026-11-10T12:01:00Z"
    assert again.status_code == 200
    assert await chat.texts() == [
        "Asked just before the server died",
        "Echo: Asked just before the server died",
    ]


async def test_the_route_is_in_the_api_description(api: httpx.AsyncClient) -> None:
    paths = (await api.get("/api/openapi.json")).json()["paths"]

    turn = paths["/api/conversations/{conversation_id}/turns"]["post"]
    assert "text/event-stream" in turn["responses"]["200"]["content"]
    assert set(turn["responses"]) >= {"200", "404", "409", "422", "429", "503"}
