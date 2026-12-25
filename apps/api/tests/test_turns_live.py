"""Turns over a real connection: answers that arrive piece by piece, and readers who
leave before the end, or come back. And a chat completion of the developer gateway's
whose program hangs up before its answer is whole, which stops its model and gives its
place among its key's back, and a message, asked as one is, the same; one that the
process, told to stop, halts, whose 503 says its account's usage; one that is streamed,
which arrives piece by piece too, and a message streamed, the same; and one that meets
a mistake of Actio's own, which the server logs once, with its trace.

The app runs under uvicorn on a port of this machine, and the test reads the response
as it comes. The model is a `ScriptedModel`, which a test can hold half-way through
its answer.

A turn runs apart from the request that started it. What that means with nobody
leaving, a second reader, a stop, a shutdown, is in `test_turns_running_api.py`, without
a server. Here is what only a connection that closes can show.
"""

import asyncio
import hashlib
import json
import logging
import os
import re
import signal
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx2
import pytest
from apps.api.tests.test_cli import logging_put_back
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from uvicorn.protocols.http.flow_control import HIGH_WATER_LIMIT
from valkey.asyncio import Valkey

from actio import cli
from actio.catalog import Gate
from actio.chat import readers, running
from actio.chat.models import Conversation, Message, Turn
from actio.core.ids import new_id
from actio.core.settings import Settings
from actio.identity import accounts
from actio.usage.models import UsageEntry
from actio_llm import (
    Finish,
    FinishReason,
    ReasoningDelta,
    TextDelta,
    Usage,
    User,
    prompt_tokens,
    tokens_in,
)

pytestmark = pytest.mark.anyio

DONE = Finish(FinishReason.STOP, Usage(input_tokens=5, output_tokens=4))
PATIENCE_S = 5.0
"""How long a test waits for the server to notice something. It takes milliseconds;
this only keeps a broken server from hanging the test run."""


class Reader:
    """A guest's browser, reading one conversation from a served app."""

    def __init__(self, client: httpx2.AsyncClient, address: str) -> None:
        self.client = client
        self.question = new_id()
        self.path = f"{address}/api/conversations/{new_id()}"

    def asking(self, text: str) -> Any:
        """An open request that asks `text`: use it with `async with`."""
        message = {"id": str(self.question), "parts": [{"type": "text", "text": text}]}
        return self.client.stream("POST", f"{self.path}/turns", json={"message": message})

    def reading_along(self, turn_id: str) -> Any:
        """An open request that reads along with a turn: use it with `async with`."""
        return self.client.stream("GET", f"{self.path}/turns/{turn_id}/stream")

    async def conversation_once(self, ready: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
        """The conversation, as soon as `ready` says it is in the state to look at."""
        async with asyncio.timeout(PATIENCE_S):
            while True:
                found: dict[str, Any] = (await self.client.get(self.path)).json()
                if ready(found):
                    return found
                await asyncio.sleep(0.01)

    async def running_turn(self) -> str:
        """The id of the turn that is being written."""
        unanswered = (await self.client.get(self.path)).json()["unanswered"]
        assert unanswered["status"] == "running"
        return unanswered["id"]  # type: ignore[no-any-return]


@dataclass
class Incoming:
    """What has arrived of a response that is being read, and where its reader is. A
    response's content can be iterated only once, so the iterator is kept between reads."""

    pieces: AsyncIterator[str]
    seen: list[str] = field(default_factory=list)


INCOMING = "actio-tests-incoming"
"""Where a response keeps its `Incoming`: in its own `extensions`, so that it goes with
the response, and is never taken for another's. A table of its own, keyed by `id`, was:
a response that was gone left its entry behind, and a later one could get its `id`."""


async def read_until(response: httpx2.Response, marker: str) -> str:
    """Read on until `marker` has arrived, and return everything that came so far."""
    incoming = response.extensions.get(INCOMING)
    if incoming is None:
        incoming = response.extensions[INCOMING] = Incoming(response.aiter_text())
    async with asyncio.timeout(PATIENCE_S):
        while marker not in "".join(incoming.seen):
            try:
                incoming.seen.append(await anext(incoming.pieces))
            except StopAsyncIteration:
                raise AssertionError(
                    f"the response ended without {marker!r}: {incoming.seen!r}"
                ) from None
    return "".join(incoming.seen)


@pytest.fixture
async def browser() -> AsyncIterator[httpx2.AsyncClient]:
    async with httpx2.AsyncClient(timeout=PATIENCE_S) as client:
        yield client


async def guest_at(browser: httpx2.AsyncClient, address: str) -> Reader:
    assert (await browser.post(f"{address}/api/session/guest")).status_code == 201
    return Reader(browser, address)


def settled(conversation: dict[str, Any]) -> bool:
    """Whether the conversation's last turn is over: nothing is being written any more."""
    last = conversation["messages"][-1]
    turn = conversation["unanswered"] or last["metadata"]["turn"]
    return turn is not None and turn["status"] != "running"


async def count(db: AsyncSession, table: type) -> int:
    return await db.scalar(select(func.count()).select_from(table)) or 0


async def test_an_answer_arrives_while_it_is_still_being_written(
    served: Any, browser: httpx2.AsyncClient
) -> None:
    hold = asyncio.Event()
    model, address = await served(
        TextDelta("The first half, "), hold, TextDelta("then the rest."), DONE
    )
    reader = await guest_at(browser, address)

    async with reader.asking("Tell me something") as response:
        early = await read_until(response, "The first half, ")
        written_so_far = model.closed.is_set()
        hold.set()
        rest = await read_until(response, "[DONE]")

    assert response.status_code == 200
    assert not written_so_far  # the model was still at it when the first half was read
    assert "then the rest." not in early
    assert '"type":"finish"' in rest
    conversation = await reader.conversation_once(settled)
    assert conversation["messages"][1]["parts"] == [
        {"type": "text", "text": "The first half, then the rest."}
    ]


async def test_leaving_in_the_middle_ends_nothing(
    served: Any, browser: httpx2.AsyncClient, db: AsyncSession
) -> None:
    """Closing the tab, losing the network, opening another conversation: to the server
    they are the same, and none of them stops the answer. It is written to its end, and
    is there when its reader comes back."""
    hold = asyncio.Event()
    model, address = await served(
        ReasoningDelta("Let me think."),
        TextDelta("Half an "),
        TextDelta("answer"),
        hold,
        TextDelta(" that is read later."),
        DONE,
    )
    reader = await guest_at(browser, address)

    async with reader.asking("Tell me something long") as response:
        await read_until(response, '"delta":"answer"')
        # Leaving the block closes the connection, with the answer unfinished.
    await asyncio.sleep(0.2)  # long enough for a server that minded to have minded
    meanwhile = (await browser.get(reader.path)).json()
    still_asked = not model.closed.is_set()
    hold.set()

    conversation = await reader.conversation_once(settled)
    assert still_asked
    assert meanwhile["unanswered"]["status"] == "running"
    assert conversation["messages"][1]["parts"] == [
        {"type": "reasoning", "text": "Let me think."},
        {"type": "text", "text": "Half an answer that is read later."},
    ]
    turn = conversation["messages"][1]["metadata"]["turn"]
    assert (turn["status"], turn["finish_reason"], turn["output_tokens"]) == (
        "completed",
        "stop",
        4,
    )
    assert (await count(db, Message), await count(db, Turn)) == (2, 1)


async def test_a_reader_who_left_can_read_along_again_from_the_beginning(
    served: Any, browser: httpx2.AsyncClient
) -> None:
    hold = asyncio.Event()
    _, address = await served(
        TextDelta("The first half, "), hold, TextDelta("then the rest."), DONE
    )
    reader = await guest_at(browser, address)
    async with reader.asking("Tell me something") as response:
        before = await read_until(response, "The first half, ")

    async with reader.reading_along(await reader.running_turn()) as again:
        early = await read_until(again, "The first half, ")
        hold.set()
        whole = await read_until(again, "[DONE]")

    assert again.status_code == 200
    assert again.headers["content-type"] == "text/event-stream; charset=utf-8"
    assert early == before  # what was read before is read again, from `start`
    assert whole.startswith('data: {"type":"start",')
    assert '"delta":"then the rest."' in whole
    assert whole.endswith("data: [DONE]\n\n")
    assert '"type":"finish"' in whole


async def test_one_reader_leaving_ends_nothing_for_another(
    served: Any, browser: httpx2.AsyncClient
) -> None:
    """Two windows on one conversation."""
    hold = asyncio.Event()
    _, address = await served(
        TextDelta("The first half, "), hold, TextDelta("then the rest."), DONE
    )
    reader = await guest_at(browser, address)

    async with reader.asking("Tell me something") as first:
        await read_until(first, "The first half, ")
        other_window = reader.reading_along(await reader.running_turn())
        second = await other_window.__aenter__()
        await read_until(second, "The first half, ")
    # The first window is closed. The second reads on.
    hold.set()
    rest = await read_until(second, "[DONE]")
    await other_window.__aexit__(None, None, None)

    assert '"delta":"then the rest."' in rest
    assert '"type":"finish"' in rest


async def test_stopping_ends_the_answer_for_whoever_is_reading_along(
    served: Any, browser: httpx2.AsyncClient
) -> None:
    never = asyncio.Event()
    model, address = await served(TextDelta("Half an "), TextDelta("answer"), never, DONE)
    reader = await guest_at(browser, address)

    async with reader.asking("Tell me something long") as response:
        await read_until(response, '"delta":"answer"')
        stopped = await browser.post(
            f"{reader.path}/turns/{await reader.running_turn()}/cancel",
            headers={"Origin": "http://localhost:8080"},
        )
        rest = await read_until(response, "[DONE]")

    assert (stopped.status_code, stopped.json()["status"]) == (200, "stopped")
    assert model.closed.is_set()
    assert '"status":"stopped"' in rest
    assert '"type":"error"' not in rest
    conversation = await reader.conversation_once(settled)
    assert conversation["messages"][1]["parts"] == [{"type": "text", "text": "Half an answer"}]


async def test_told_to_stop_the_process_ends_an_answer_while_its_reader_is_still_there(
    served: Any, browser: httpx2.AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stop as Docker sends it, all the way: the signal is heard before the web server
    acts on it; the answer gets its moment, and is halted; its reader is told, in the
    stream; and only then is the server gone. The server alone would have waited for
    the reader, who was waiting for the answer."""
    monkeypatch.setattr(running, "GRACE", timedelta(milliseconds=300))
    handled: list[int] = []
    # Whoever started the server gets the signal back when it has stopped. Without a
    # handler of the test's own, that would end the test run.
    before = signal.signal(signal.SIGTERM, lambda received, _: handled.append(received))
    try:
        never = asyncio.Event()
        model, address = await served(TextDelta("Half an "), TextDelta("answer"), never, DONE)
        reader = await guest_at(browser, address)

        async with reader.asking("Tell me something long") as response:
            await read_until(response, '"delta":"answer"')
            os.kill(os.getpid(), signal.SIGTERM)
            rest = await read_until(response, "[DONE]")
        async with asyncio.timeout(PATIENCE_S):
            while True:
                if handled:  # the server has stopped, and handed the signal on
                    break
                await asyncio.sleep(0.01)
    finally:
        signal.signal(signal.SIGTERM, before)

    assert '"status":"interrupted"' in rest
    assert '"type":"error"' not in rest
    assert model.closed.is_set()
    assert handled == [signal.SIGTERM]
    [turn] = (await db.scalars(select(Turn))).all()
    assert (turn.status, turn.credits) == ("interrupted", None)
    answer = await db.get(Message, turn.answer_id)
    assert answer is not None
    assert answer.parts == [{"type": "text", "text": "Half an answer"}]
    with pytest.raises(httpx2.ConnectError):  # nothing listens there any more
        await browser.get(reader.path)


async def joined_when_there_is_room(
    reader: Reader, windows: AsyncExitStack, turn_id: str
) -> httpx2.Response:
    """Read along with the turn, as soon as the account has a reader to spare: the
    server notices a reader that is gone a moment after it went."""
    async with asyncio.timeout(PATIENCE_S):
        while True:
            joined: httpx2.Response = await windows.enter_async_context(
                reader.reading_along(turn_id)
            )
            if joined.status_code != 429:
                return joined
            await joined.aclose()
            await asyncio.sleep(0.01)


async def test_a_reader_who_leaves_in_the_middle_makes_room_for_another(
    served: Any, browser: httpx2.AsyncClient
) -> None:
    hold = asyncio.Event()
    _, address = await served(
        TextDelta("The first half, "), hold, TextDelta("then the rest."), DONE
    )
    reader = await guest_at(browser, address)

    async with AsyncExitStack() as windows:
        asking = await windows.enter_async_context(reader.asking("Tell me something"))
        await read_until(asking, "The first half, ")
        turn_id = await reader.running_turn()
        for _ in range(5):  # six windows read along, as many as an account may
            await read_until(
                await windows.enter_async_context(reader.reading_along(turn_id)),
                "The first half, ",
            )
        refused = await browser.get(f"{reader.path}/turns/{turn_id}/stream")
        await asking.aclose()  # the window that asked is closed, the answer half-written
        joined = await joined_when_there_is_room(reader, windows, turn_id)
        hold.set()
        rest = await read_until(joined, "[DONE]")

    assert refused.status_code == 429
    assert rest.startswith('data: {"type":"start",')
    assert '"delta":"then the rest."' in rest


async def test_a_reader_who_is_gone_before_anything_was_sent_takes_no_room(
    served: Any, browser: httpx2.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A browser that asks to read along, and is closed before the answer comes: the
    response finds nobody to send to."""
    hold = asyncio.Event()
    _, address = await served(
        TextDelta("The first half, "), hold, TextDelta("then the rest."), DONE
    )
    reader = await guest_at(browser, address)
    joins: list[uuid.UUID] = []
    join = readers.TurnReaders.join

    def noted(counted: readers.TurnReaders, account: uuid.UUID) -> readers.Reader:
        joins.append(account)
        return join(counted, account)

    monkeypatch.setattr(readers.TurnReaders, "join", noted)

    async with AsyncExitStack() as windows:
        asking = await windows.enter_async_context(reader.asking("Tell me something"))
        await read_until(asking, "The first half, ")
        turn_id = await reader.running_turn()
        for _ in range(4):  # five readers: room for one more
            await read_until(
                await windows.enter_async_context(reader.reading_along(turn_id)),
                "The first half, ",
            )
        url = urlsplit(address)
        cookie = "; ".join(f"{name}={value}" for name, value in browser.cookies.items())
        for _ in range(3):
            _, writer = await asyncio.open_connection(url.hostname, url.port)
            writer.write(
                f"GET {urlsplit(reader.path).path}/turns/{turn_id}/stream HTTP/1.1\r\n"
                f"Host: {url.netloc}\r\nCookie: {cookie}\r\n\r\n".encode()
            )
            await writer.drain()
            writer.close()  # gone before any answer
            await writer.wait_closed()
        async with asyncio.timeout(PATIENCE_S):
            while True:
                if len(joins) == 7:  # four windows, and the three that left at once
                    break
                await asyncio.sleep(0.01)
        sixth = await joined_when_there_is_room(reader, windows, turn_id)
        hold.set()
        rest = await read_until(sixth, "[DONE]")

    assert '"delta":"then the rest."' in rest


async def test_deleting_a_conversation_while_it_is_being_answered_is_not_an_error(
    served: Any, browser: httpx2.AsyncClient, db: AsyncSession
) -> None:
    never = asyncio.Event()
    model, address = await served(TextDelta("Half an "), never, TextDelta("answer."), DONE)
    reader = await guest_at(browser, address)

    async with reader.asking("Tell me something") as response:
        await read_until(response, "Half an ")
        deleted = await browser.delete(reader.path, headers={"Origin": "http://localhost:8080"})
        rest = await read_until(response, "[DONE]")

    assert deleted.status_code == 204
    assert '"type":"error"' not in rest  # whoever was still reading was told it had stopped
    assert model.closed.is_set()
    assert (await count(db, Conversation), await count(db, Message), await count(db, Turn)) == (
        0,
        0,
        0,
    )


# --- A program that hangs up on the developer gateway ---------------------------------
#
# A chat completion is answered whole, or streamed, and nobody but its program can read
# it (ADR 0035, ADR 0036): a program that closes its connection before the answer is
# whole stops its model.

DEV = {
    "dev": {"title": "Developer", "api_keys": 2, "session_credits": 100_000, "week_credits": 10**6}
}
"""A plan that allows API keys, with limits `GET /api/usage` says."""
QUESTION = "Tell me something long."


async def a_key_at(browser: httpx2.AsyncClient, address: str, db: AsyncSession) -> str:
    """Sign up in `browser` at the served app, put the account on `dev`, and make a key
    there: the key."""
    account = {"email": "deniz@example.com", "password": "a long password"}
    assert (await browser.post(f"{address}/api/account", json=account)).status_code == 201
    await accounts.put_on_plan(db, email=account["email"], plan="dev")
    await db.commit()
    made = await browser.post(
        f"{address}/api/keys", json={"name": "Script", "password": account["password"]}
    )
    assert made.status_code == 201, made.text
    key: str = made.json()["key"]
    return key


async def hung_up_on(
    address: str,
    key: str,
    model: Any,
    *,
    stream: bool = False,
    meanwhile: Callable[[], Awaitable[None]] | None = None,
    path: str = "/v1/chat/completions",
) -> None:
    """Ask for a chat completion over a connection of its own, as a program does, and
    close it once the model waits at its hold, before the answer is whole. `stream`: ask
    for it streamed. `meanwhile` is awaited just before the connection is closed. `path`:
    `/v1/messages` asks for a message instead, whose request has the same two members,
    and `/v1/responses` for a response, whose question is its `input`."""
    asked: dict[str, Any] = {"model": "standard"}
    if path == "/v1/responses":
        asked["input"] = QUESTION
    else:
        asked["messages"] = [{"role": "user", "content": QUESTION}]
    if stream:
        asked["stream"] = True
    body = json.dumps(asked).encode()
    url = urlsplit(address)
    _, writer = await asyncio.open_connection(url.hostname, url.port)
    writer.write(
        f"POST {path} HTTP/1.1\r\nHost: {url.netloc}\r\n"
        f"Authorization: Bearer {key}\r\nContent-Type: application/json\r\n"
        f"Content-Length: {len(body)}\r\n\r\n".encode()
        + body
    )
    await writer.drain()
    await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    if meanwhile is not None:
        await meanwhile()
    writer.close()  # the program hangs up
    await writer.wait_closed()


async def held_now(browser: httpx2.AsyncClient, address: str) -> int:
    """What the account holds of its session, as `GET /api/usage` says it."""
    windows = (await browser.get(f"{address}/api/usage")).json()["windows"]
    [held] = [window["reserved"] for window in windows if window["name"] == "session"]
    return held  # type: ignore[no-any-return]


@pytest.mark.parametrize(
    ("script", "written"), [(("Half an ", "answer"), "Half an answer"), ((), "")]
)
async def test_a_program_that_hangs_up_stops_its_model_which_gives_its_place_back(
    serve: Any,
    browser: httpx2.AsyncClient,
    db: AsyncSession,
    lineup: Any,
    plans_with: Any,
    caplog: pytest.LogCaptureFixture,
    script: tuple[str, ...],
    written: str,
) -> None:
    """After some words, or before any: the prompt its model was sent is counted, and what
    had been written, by guess, and the hold is given back."""
    gate, never = Gate(1), asyncio.Event()
    model = lineup.add(
        "standard", *(TextDelta(text) for text in script), never, TextDelta("."), DONE, gate=gate
    )
    address = await serve(lineup.catalog(), plans=plans_with(plans=DEV, models=lineup.names))
    key = await a_key_at(browser, address, db)

    await hung_up_on(address, key, model)
    await asyncio.wait_for(model.closed.wait(), PATIENCE_S)

    async with asyncio.timeout(PATIENCE_S):
        while True:
            rows = (await db.scalars(select(UsageEntry))).all()
            await db.commit()
            if rows and not gate.full and await held_now(browser, address) == 0:
                break
            await asyncio.sleep(0.01)
    assert (gate.full, gate.waiting, gate.accounts) == (False, 0, 0)
    stopped = [
        m for m in caplog.messages if m.endswith(": its program hung up, and its model was stopped")
    ]
    [entry] = rows
    assert (entry.estimated, entry.input_tokens, entry.output_tokens) == (
        True,
        prompt_tokens([User(QUESTION)]),
        tokens_in(written),
    )
    assert stopped == [
        f"request {entry.reservation_id}: its program hung up, and its model was stopped"
    ]


@pytest.mark.parametrize(
    ("script", "written"), [(("Half an ", "answer"), "Half an answer"), ((), "")]
)
async def test_a_program_that_hangs_up_on_a_message_stops_its_model(
    serve: Any,
    browser: httpx2.AsyncClient,
    db: AsyncSession,
    lineup: Any,
    plans_with: Any,
    caplog: pytest.LogCaptureFixture,
    script: tuple[str, ...],
    written: str,
) -> None:
    """`POST /v1/messages`, asked as a chat completion is (ADR 0044): the same. Its model's
    stream closed, its place at its gate given back, its prompt and what it had written
    counted by guess, and the hold given back."""
    gate, never = Gate(1), asyncio.Event()
    model = lineup.add(
        "standard", *(TextDelta(text) for text in script), never, TextDelta("."), DONE, gate=gate
    )
    address = await serve(lineup.catalog(), plans=plans_with(plans=DEV, models=lineup.names))
    key = await a_key_at(browser, address, db)

    await hung_up_on(address, key, model, path="/v1/messages")
    await asyncio.wait_for(model.closed.wait(), PATIENCE_S)

    async with asyncio.timeout(PATIENCE_S):
        while True:
            rows = (await db.scalars(select(UsageEntry))).all()
            await db.commit()
            if rows and not gate.full and await held_now(browser, address) == 0:
                break
            await asyncio.sleep(0.01)
    assert (gate.full, gate.waiting, gate.accounts) == (False, 0, 0)
    stopped = [
        m for m in caplog.messages if m.endswith(": its program hung up, and its model was stopped")
    ]
    assert len(stopped) == 1
    [entry] = rows
    assert (entry.estimated, entry.input_tokens, entry.output_tokens) == (
        True,
        prompt_tokens([User(QUESTION)]),
        tokens_in(written),
    )


@pytest.mark.parametrize(
    ("script", "written"), [(("Half an ", "answer"), "Half an answer"), ((), "")]
)
async def test_a_program_that_hangs_up_on_a_response_stops_its_model(
    serve: Any,
    browser: httpx2.AsyncClient,
    db: AsyncSession,
    lineup: Any,
    plans_with: Any,
    caplog: pytest.LogCaptureFixture,
    script: tuple[str, ...],
    written: str,
) -> None:
    """`POST /v1/responses`, asked as a chat completion is (ADR 0052): the same. Its
    model's stream closed, its place at its gate given back, its prompt and what it had
    written counted by guess, and the hold given back."""
    gate, never = Gate(1), asyncio.Event()
    model = lineup.add(
        "standard", *(TextDelta(text) for text in script), never, TextDelta("."), DONE, gate=gate
    )
    address = await serve(lineup.catalog(), plans=plans_with(plans=DEV, models=lineup.names))
    key = await a_key_at(browser, address, db)

    await hung_up_on(address, key, model, path="/v1/responses")
    await asyncio.wait_for(model.closed.wait(), PATIENCE_S)

    async with asyncio.timeout(PATIENCE_S):
        while True:
            rows = (await db.scalars(select(UsageEntry))).all()
            await db.commit()
            if rows and not gate.full and await held_now(browser, address) == 0:
                break
            await asyncio.sleep(0.01)
    assert (gate.full, gate.waiting, gate.accounts) == (False, 0, 0)
    stopped = [
        m for m in caplog.messages if m.endswith(": its program hung up, and its model was stopped")
    ]
    assert len(stopped) == 1
    [entry] = rows
    assert (entry.estimated, entry.input_tokens, entry.output_tokens) == (
        True,
        prompt_tokens([User(QUESTION)]),
        tokens_in(written),
    )


async def test_a_program_that_hangs_up_before_a_streams_first_piece_stops_its_model(
    serve: Any,
    browser: httpx2.AsyncClient,
    db: AsyncSession,
    lineup: Any,
    plans_with: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A streamed answer's response hasn't begun before its model's first piece, so
    nothing of the response can hear the hang-up yet: the route's own listener does, as
    for a whole answer. The model is stopped at once, and doesn't write on for nobody
    until its first piece: its stream is closed, its place at its gate given back, its
    prompt alone counted, and the hold given back."""
    gate, never = Gate(1), asyncio.Event()
    model = lineup.add("standard", never, TextDelta("Too late."), DONE, gate=gate)
    address = await serve(lineup.catalog(), plans=plans_with(plans=DEV, models=lineup.names))
    key = await a_key_at(browser, address, db)

    await hung_up_on(address, key, model, stream=True)
    await asyncio.wait_for(model.closed.wait(), PATIENCE_S)

    async with asyncio.timeout(PATIENCE_S):
        while True:
            rows = (await db.scalars(select(UsageEntry))).all()
            await db.commit()
            if rows and not gate.full and await held_now(browser, address) == 0:
                break
            await asyncio.sleep(0.01)
    assert (gate.full, gate.waiting, gate.accounts) == (False, 0, 0)
    [entry] = rows
    assert (entry.estimated, entry.input_tokens, entry.output_tokens) == (
        True,
        prompt_tokens([User(QUESTION)]),
        0,
    )
    stopped = [
        m for m in caplog.messages if m.endswith(": its program hung up, and its model was stopped")
    ]
    assert len(stopped) == 1


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
async def test_a_program_that_hangs_up_gives_its_place_among_its_keys_back(
    serve: Any,
    browser: httpx2.AsyncClient,
    db: AsyncSession,
    lineup: Any,
    plans_with: Any,
    settings: Settings,
    stream: bool,
) -> None:
    """One chat completion under way at once (ADR 0040): once the hang-up has stopped the
    model, nothing of the request is left in Valkey's set of the key's, and the key's
    next request is answered."""
    never = asyncio.Event()
    model = lineup.add("standard", never, TextDelta("Fine."), DONE)
    plans = plans_with(plans={"dev": DEV["dev"] | {"key_answers_at_once": 1}}, models=lineup.names)
    address = await serve(lineup.catalog(), plans=plans)
    key = await a_key_at(browser, address, db)
    with_the_key = {"Authorization": f"Bearer {key}"}
    key_id = (await browser.get(f"{address}/api/key", headers=with_the_key)).json()["id"]
    hashed = hashlib.sha256(key_id.encode()).hexdigest()[:32]
    under_way = f"{settings.valkey_prefix}:ao:completions-key:{hashed}"

    async with Valkey.from_url(settings.valkey_url.get_secret_value()) as valkey:
        held: list[int] = []

        async def look() -> None:
            held.append(await valkey.zcard(under_way))

        await hung_up_on(address, key, model, stream=stream, meanwhile=look)
        await asyncio.wait_for(model.closed.wait(), PATIENCE_S)
        async with asyncio.timeout(PATIENCE_S):
            while True:
                if not await valkey.exists(under_way):
                    break
                await asyncio.sleep(0.01)
        never.set()
        after = await browser.post(
            f"{address}/v1/chat/completions",
            json={"model": "standard", "messages": [{"role": "user", "content": QUESTION}]},
            headers=with_the_key,
        )

    assert held == [1]
    assert after.status_code == 200, after.text


async def test_told_to_stop_the_process_answers_a_chat_completion_with_its_accounts_usage(
    serve: Any,
    browser: httpx2.AsyncClient,
    db: AsyncSession,
    lineup: Any,
    plans_with: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stop as Docker sends it, while a chat completion is written (ADR 0049): the
    answer gets its moment, and is halted, while the server waits for its request; its
    503 says the account's windows, read before anything is closed, its hold back, and
    what it cost, nothing. The session opened at the test's noon, five hours before it
    starts over."""
    monkeypatch.setattr(running, "GRACE", timedelta(milliseconds=300))
    handled: list[int] = []
    # Whoever started the server gets the signal back when it has stopped. Without a
    # handler of the test's own, that would end the test run.
    before = signal.signal(signal.SIGTERM, lambda received, _: handled.append(received))
    try:
        never = asyncio.Event()
        model = lineup.add("standard", TextDelta("Half an "), never, DONE)
        address = await serve(lineup.catalog(), plans=plans_with(plans=DEV, models=lineup.names))
        key = await a_key_at(browser, address, db)
        asking = asyncio.create_task(
            browser.post(
                f"{address}/v1/chat/completions",
                json={"model": "standard", "messages": [{"role": "user", "content": QUESTION}]},
                headers={"Authorization": f"Bearer {key}"},
            )
        )
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        os.kill(os.getpid(), signal.SIGTERM)
        response = await asyncio.wait_for(asking, PATIENCE_S)
        async with asyncio.timeout(PATIENCE_S):
            while True:
                if handled:  # the server has stopped, and handed the signal on
                    break
                await asyncio.sleep(0.01)
    finally:
        signal.signal(signal.SIGTERM, before)

    assert response.status_code == 503
    assert response.json()["error"]["message"].startswith("This server is stopping")
    said = {name: value for name, value in response.headers.items() if name.startswith("x-usage")}
    assert said == {
        "x-usage-session-limit": "100000",
        "x-usage-session-remaining": "100000",
        "x-usage-session-reset": "2026-11-10T17:00:00Z",
        "x-usage-week-limit": "1000000",
        "x-usage-week-remaining": "1000000",
        "x-usage-week-reset": "2026-11-16T00:00:00Z",
        "x-usage-cost": "0",
    }


def streaming(browser: httpx2.AsyncClient, address: str, key: str) -> Any:
    """An open request for a streamed chat completion, as a program asks for one: use
    it with `async with`."""
    return browser.stream(
        "POST",
        f"{address}/v1/chat/completions",
        json={
            "model": "standard",
            "messages": [{"role": "user", "content": QUESTION}],
            "stream": True,
        },
        headers={"Authorization": f"Bearer {key}"},
    )


async def test_a_streamed_answer_arrives_while_its_model_is_still_writing(
    serve: Any, browser: httpx2.AsyncClient, db: AsyncSession, lineup: Any, plans_with: Any
) -> None:
    """The first chunk, and the first piece, are read while the model is held before its
    second: a stream that was the whole answer, cut up once it was over, would have
    neither yet."""
    hold = asyncio.Event()
    model = lineup.add(
        "standard", TextDelta("The first half, "), hold, TextDelta("then the rest."), DONE
    )
    address = await serve(lineup.catalog(), plans=plans_with(plans=DEV, models=lineup.names))
    key = await a_key_at(browser, address, db)

    async with streaming(browser, address, key) as response:
        early = await read_until(response, '"content":"The first half, "')
        still_writing = not model.closed.is_set()
        hold.set()
        rest = await read_until(response, "data: [DONE]")

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/event-stream; charset=utf-8"
    assert still_writing
    assert early.startswith('data: {"id":"chatcmpl-')
    assert '"delta":{"role":"assistant","content":""}' in early
    assert "then the rest." not in early
    assert '"delta":{"content":"then the rest."}' in rest
    assert '"finish_reason":"stop"' in rest


async def test_a_program_that_hangs_up_on_a_stream_that_has_begun_stops_its_model(
    serve: Any,
    browser: httpx2.AsyncClient,
    db: AsyncSession,
    lineup: Any,
    plans_with: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Heard by the response itself, which then stops the model: its stream is closed,
    its place at its gate given back, what it had written counted by guess, the hold
    given back, and the log says so once."""
    gate, never = Gate(1), asyncio.Event()
    model = lineup.add(
        "standard",
        TextDelta("Half an "),
        TextDelta("answer"),
        never,
        TextDelta("."),
        DONE,
        gate=gate,
    )
    address = await serve(lineup.catalog(), plans=plans_with(plans=DEV, models=lineup.names))
    key = await a_key_at(browser, address, db)

    async with streaming(browser, address, key) as response:
        await read_until(response, '"content":"answer"')
        # Leaving the block closes the connection, with the answer unfinished.
    await asyncio.wait_for(model.closed.wait(), PATIENCE_S)

    async with asyncio.timeout(PATIENCE_S):
        while True:
            rows = (await db.scalars(select(UsageEntry))).all()
            await db.commit()
            if rows and not gate.full and await held_now(browser, address) == 0:
                break
            await asyncio.sleep(0.01)
    assert response.status_code == 200
    assert (gate.full, gate.waiting, gate.accounts) == (False, 0, 0)
    [entry] = rows
    assert (entry.estimated, entry.input_tokens, entry.output_tokens) == (
        True,
        prompt_tokens([User(QUESTION)]),
        tokens_in("Half an answer"),
    )
    stopped = [
        m for m in caplog.messages if m.endswith(": its program hung up, and its model was stopped")
    ]
    assert stopped == [
        f"request {entry.reservation_id}: its program hung up, and its model was stopped"
    ]


async def test_a_program_that_hangs_up_before_a_streamed_messages_first_piece_stops_its_model(
    serve: Any,
    browser: httpx2.AsyncClient,
    db: AsyncSession,
    lineup: Any,
    plans_with: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A message asked with `stream: true` (ADR 0045), by the stream a chat completion
    has: heard by its route's own listener, as for a whole message. The model is stopped
    at once: its stream is closed, its place at its gate given back, its prompt alone
    counted, and the hold given back."""
    gate, never = Gate(1), asyncio.Event()
    model = lineup.add("standard", never, TextDelta("Too late."), DONE, gate=gate)
    address = await serve(lineup.catalog(), plans=plans_with(plans=DEV, models=lineup.names))
    key = await a_key_at(browser, address, db)

    await hung_up_on(address, key, model, stream=True, path="/v1/messages")
    await asyncio.wait_for(model.closed.wait(), PATIENCE_S)

    async with asyncio.timeout(PATIENCE_S):
        while True:
            rows = (await db.scalars(select(UsageEntry))).all()
            await db.commit()
            if rows and not gate.full and await held_now(browser, address) == 0:
                break
            await asyncio.sleep(0.01)
    assert (gate.full, gate.waiting, gate.accounts) == (False, 0, 0)
    [entry] = rows
    assert (entry.estimated, entry.input_tokens, entry.output_tokens) == (
        True,
        prompt_tokens([User(QUESTION)]),
        0,
    )
    stopped = [
        m for m in caplog.messages if m.endswith(": its program hung up, and its model was stopped")
    ]
    assert len(stopped) == 1


def streaming_a_message(browser: httpx2.AsyncClient, address: str, key: str) -> Any:
    """An open request for a streamed message, as a program asks for one: use it with
    `async with`."""
    return browser.stream(
        "POST",
        f"{address}/v1/messages",
        json={
            "model": "standard",
            "max_tokens": 64,
            "messages": [{"role": "user", "content": QUESTION}],
            "stream": True,
        },
        headers={"Authorization": f"Bearer {key}"},
    )


async def test_a_streamed_message_arrives_while_its_model_is_still_writing(
    serve: Any, browser: httpx2.AsyncClient, db: AsyncSession, lineup: Any, plans_with: Any
) -> None:
    """`message_start`, and the first piece, are read while the model is held before its
    second: a stream that was the whole answer, cut up once it was over, would have
    neither yet."""
    hold = asyncio.Event()
    model = lineup.add(
        "standard", TextDelta("The first half, "), hold, TextDelta("then the rest."), DONE
    )
    address = await serve(lineup.catalog(), plans=plans_with(plans=DEV, models=lineup.names))
    key = await a_key_at(browser, address, db)

    async with streaming_a_message(browser, address, key) as response:
        early = await read_until(response, '"text":"The first half, "')
        still_writing = not model.closed.is_set()
        hold.set()
        rest = await read_until(response, "event: message_stop")

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/event-stream; charset=utf-8"
    assert still_writing
    assert early.startswith('event: message_start\ndata: {"type":"message_start"')
    assert "then the rest." not in early
    assert '"delta":{"type":"text_delta","text":"then the rest."}' in rest
    assert '"stop_reason":"end_turn"' in rest


async def test_a_program_that_hangs_up_on_a_streamed_message_stops_its_model_and_its_place(
    serve: Any,
    browser: httpx2.AsyncClient,
    db: AsyncSession,
    lineup: Any,
    plans_with: Any,
    settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """In the middle of the stream, heard by the response itself, which then stops the
    model: its stream is closed, its place at its gate given back, what it had written
    counted by guess, the hold given back, the log says so once, and its place among its
    key's under way is back, so that the key's next request is answered, with one at
    once."""
    gate, never = Gate(1), asyncio.Event()
    model = lineup.add(
        "standard",
        TextDelta("Half an "),
        TextDelta("answer"),
        never,
        TextDelta("."),
        DONE,
        gate=gate,
    )
    plans = plans_with(plans={"dev": DEV["dev"] | {"key_answers_at_once": 1}}, models=lineup.names)
    address = await serve(lineup.catalog(), plans=plans)
    key = await a_key_at(browser, address, db)
    with_the_key = {"Authorization": f"Bearer {key}"}
    key_id = (await browser.get(f"{address}/api/key", headers=with_the_key)).json()["id"]
    hashed = hashlib.sha256(key_id.encode()).hexdigest()[:32]
    under_way = f"{settings.valkey_prefix}:ao:completions-key:{hashed}"

    async with Valkey.from_url(settings.valkey_url.get_secret_value()) as valkey:
        async with streaming_a_message(browser, address, key) as response:
            await read_until(response, '"text":"answer"')
            held = await valkey.zcard(under_way)
            # Leaving the block closes the connection, with the answer unfinished.
        await asyncio.wait_for(model.closed.wait(), PATIENCE_S)
        async with asyncio.timeout(PATIENCE_S):
            while True:
                rows = (await db.scalars(select(UsageEntry))).all()
                await db.commit()
                if (
                    rows
                    and not gate.full
                    and await held_now(browser, address) == 0
                    and not await valkey.exists(under_way)
                ):
                    break
                await asyncio.sleep(0.01)
        never.set()
        after = await browser.post(
            f"{address}/v1/messages",
            json={"model": "standard", "messages": [{"role": "user", "content": QUESTION}]},
            headers=with_the_key,
        )

    assert response.status_code == 200
    assert held == 1
    assert (gate.full, gate.waiting, gate.accounts) == (False, 0, 0)
    [entry] = rows
    assert (entry.estimated, entry.input_tokens, entry.output_tokens) == (
        True,
        prompt_tokens([User(QUESTION)]),
        tokens_in("Half an answer"),
    )
    stopped = [
        m for m in caplog.messages if m.endswith(": its program hung up, and its model was stopped")
    ]
    assert stopped == [
        f"request {entry.reservation_id}: its program hung up, and its model was stopped"
    ]
    assert after.status_code == 200, after.text


async def test_a_mistake_of_actios_own_is_answered_in_openais_form_and_logged_once_with_its_trace(
    serve: Any,
    browser: httpx2.AsyncClient,
    db: AsyncSession,
    lineup: Any,
    plans_with: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An exception nobody caught: its program is answered 500 in OpenAI's form, and the
    server logs it once, with its trace, as it always did, and nothing of the app's own
    says it again. uvicorn's own log config keeps the server's records from the root
    logger, where `caplog` listens: so it listens at the server's logger too, for the
    test."""
    lineup.add("standard", RuntimeError("something of Actio's own"))
    address = await serve(lineup.catalog(), plans=plans_with(plans=DEV, models=lineup.names))
    key = await a_key_at(browser, address, db)
    servers = logging.getLogger("uvicorn.error")
    servers.addHandler(caplog.handler)
    try:
        response = await browser.post(
            f"{address}/v1/chat/completions",
            json={"model": "standard", "messages": [{"role": "user", "content": QUESTION}]},
            headers={"Authorization": f"Bearer {key}"},
        )
        async with asyncio.timeout(PATIENCE_S):  # a trace that is lost fails the test here
            while True:
                if any(record.exc_info is not None for record in caplog.records):
                    break
                await asyncio.sleep(0.01)
    finally:
        servers.removeHandler(caplog.handler)

    assert response.status_code == 500
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {
        "error": {
            "message": "Something went wrong on the server. Its log says what happened.",
            "type": "server_error",
            "param": None,
            "code": None,
        }
    }
    traced = [record for record in caplog.records if record.exc_info is not None]
    assert [(record.name, record.getMessage()) for record in traced] == [
        ("uvicorn.error", "Exception in ASGI application\n")
    ]
    exc_info = traced[0].exc_info
    assert exc_info is not None
    assert isinstance(exc_info[1], RuntimeError)
    # Nothing else is said of it, at a warning or above: not by the handler, nor by the
    # relay, which hands a mistake of Actio's own on without a word of its own.
    assert [record for record in caplog.records if record.levelno >= logging.WARNING] == traced


# --- The access line ------------------------------------------------------------------

ACCESS_LINE = re.compile(r'^INFO:     (127\.0\.0\.1:\d+) - "([A-Z]+ \S+ HTTP/1\.1)" (.+)$')
"""uvicorn's access line, as its own config writes it: who asked, the request's line, and
what follows its status."""


async def test_uvicorns_access_line_of_a_request_under_v1_ends_with_its_id(
    serve: Any,
    browser: httpx2.AsyncClient,
    db: AsyncSession,
    lineup: Any,
    plans_with: Any,
    settings: Settings,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Under uvicorn, with the API's own log config (`cli._log_config`), as the `api` role
    sets it up (ADR 0050): a request under `/v1/` writes uvicorn's access line with
    ` request <id>` at its end, the id its answer's header says; a request under `/api/`
    right after, on the same kept connection, uvicorn's own line, exactly; and the 500 of
    a mistake nobody caught, which is sent outside every middleware the app adds, its id
    too. The process's log is put back afterwards."""
    lineup.add("standard", RuntimeError("something of Actio's own"))
    plans = plans_with(plans=DEV, models=lineup.names)
    with logging_put_back():
        address = await serve(lineup.catalog(), plans=plans, log_config=cli._log_config(settings))
        key = await a_key_at(browser, address, db)
        capsys.readouterr()  # the lines of signing up and of the key's making
        with_the_key = {"Authorization": f"Bearer {key}"}
        listed = await browser.get(f"{address}/v1/models", headers=with_the_key)
        healthy = await browser.get(f"{address}/api/healthz")
        mistaken = await browser.post(
            f"{address}/v1/chat/completions",
            json={"model": "standard", "messages": [{"role": "user", "content": QUESTION}]},
            headers=with_the_key,
        )
        written = capsys.readouterr().out

    assert [listed.status_code, healthy.status_code, mistaken.status_code] == [200, 200, 500]
    assert "x-request-id" not in healthy.headers
    lines = [ACCESS_LINE.match(line) for line in written.splitlines()]
    assert all(lines), written
    [(asked_by, *the_list), (kept, *the_health), (_, *the_mistake)] = [
        line.groups() for line in lines if line is not None
    ]
    assert the_list == [
        "GET /v1/models HTTP/1.1",
        f"200 OK request {listed.headers['x-request-id']}",
    ]
    assert (kept, the_health) == (asked_by, ["GET /api/healthz HTTP/1.1", "200 OK"])
    assert the_mistake == [
        "POST /v1/chat/completions HTTP/1.1",
        f"500 Internal Server Error request {mistaken.headers['x-request-id']}",
    ]


async def test_a_request_without_an_id_isnt_named_by_the_large_one_before_it_on_its_connection(
    serve: Any,
    browser: httpx2.AsyncClient,
    db: AsyncSession,
    lineup: Any,
    plans_with: Any,
    settings: Settings,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A request's task doesn't always start with nothing set (ADR 0050, "Measured"). On
    asyncio's own loop, which this test's server runs on, once a request's body is over
    uvicorn's 64 kB the server pauses reading and resumes it from inside that request's
    task, and every later request on the kept connection starts with the context that
    task had, the variable the access line's id is read from among it. So the middleware
    sets the variable for every request, to none for one that has no id: the access line
    of a request under `/api/` right after a large one under `/v1/` is uvicorn's own,
    exactly, and not named by the request before it."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    plans = plans_with(plans=DEV, models=lineup.names)
    large = {"model": "standard", "messages": [{"role": "user", "content": "chain " * 30_000}]}
    # What makes the server pause reading, and the loop that then leaks the context: if
    # either stops being so, this test holds nothing, and should say so.
    assert len(json.dumps(large)) > 2 * HIGH_WATER_LIMIT
    assert type(asyncio.get_running_loop()).__module__.startswith("asyncio.")
    with logging_put_back():
        address = await serve(lineup.catalog(), plans=plans, log_config=cli._log_config(settings))
        key = await a_key_at(browser, address, db)
        capsys.readouterr()  # the lines of signing up and of the key's making
        counted = await browser.post(
            f"{address}/v1/messages/count_tokens",
            json=large,
            headers={"Authorization": f"Bearer {key}"},
        )
        healthy = await browser.get(f"{address}/api/healthz")
        written = capsys.readouterr().out

    assert [counted.status_code, healthy.status_code] == [200, 200], counted.text[:300]
    lines = [ACCESS_LINE.match(line) for line in written.splitlines()]
    assert all(lines), written
    [(asked_by, *the_count), (kept, *the_health)] = [
        line.groups() for line in lines if line is not None
    ]
    assert the_count == [
        "POST /v1/messages/count_tokens HTTP/1.1",
        f"200 OK request {counted.headers['request-id']}",
    ]
    assert (kept, the_health) == (asked_by, ["GET /api/healthz HTTP/1.1", "200 OK"])
