"""Recorded turns: what the API streams, kept as files, for the web app's tests to read.

Each scenario runs a turn with known ids and a fixed clock, and compares the stream,
byte for byte, with a file in `fixtures/turns/`. Six of the files are not streams: a
conversation read back, one whose question brought documents read back, two whose answers
used the chat's tools read back, the refusal of a turn at a usage limit, and the refusal
of one that no model has budget left for. The
web app's test
suite (`apps/web/tests/contract/`) parses the same files with the real `ai` package,
the library the browser will read them with, and its component tests answer with them.
So the two sides can't drift apart silently:

- change what the API streams, and the comparison here fails;
- record the files again, and the web app's test fails if the library can't make the
  expected message of them.

To record them again, after a change to the stream that is meant:

    ACTIO_RECORD_TURNS=1 uv run pytest apps/api/tests/test_turn_fixtures.py
    pnpm --dir apps/web run test

and review the difference in the files.
"""

import asyncio
import json
import os
import re
import uuid
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import httpx2
import pytest
from apps.api.tests.test_fetching import Names, Network, answer, serving
from apps.api.tests.test_search import a_document
from apps.api.tests.test_searching import Answering, found, json_answer
from sqlalchemy.ext.asyncio import AsyncSession
from valkey.asyncio import Valkey

from actio.api import turns as turn_routes
from actio.api import ui_stream
from actio.catalog import Gate
from actio.chat import events, tools
from actio.core.budget import Budgets
from actio.core.fetching import Fetcher
from actio.core.searching import Searcher
from actio.core.settings import Settings
from actio_llm import (
    Finish,
    FinishReason,
    ProviderUnavailableError,
    ReasoningDelta,
    TextDelta,
    Timings,
    TookTooLongError,
    ToolCall,
    ToolUseFailedError,
    Usage,
)

pytestmark = pytest.mark.anyio

FIXTURES = Path(__file__).parent / "fixtures" / "turns"
RECORD = os.environ.get("ACTIO_RECORD_TURNS") == "1"
PATIENCE_S = 5.0
DONE = Finish(FinishReason.STOP, Usage(input_tokens=10, output_tokens=5))

# What a browser would have chosen. The turn's and the answer's ids come from the
# test's `server_ids`: 01900000-0000-7000-8000-000000000001 and …002.
CONVERSATION = uuid.UUID("01900000-0000-7000-8000-0000000000c1")
QUESTION = uuid.UUID("01900000-0000-7000-8000-0000000000a1")
TURN = uuid.UUID("01900000-0000-7000-8000-000000000001")
# What an upload would have made: the documents a question brings.
MANUAL = uuid.UUID("01900000-0000-7000-8000-0000000000d1")
NOTES = uuid.UUID("01900000-0000-7000-8000-0000000000d2")


def as_recorded(name: str, produced: str) -> None:
    """Compare `produced` with the file `name`, or write the file when recording."""
    path = FIXTURES / name
    if RECORD:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(produced)
        return
    assert path.exists(), f"{path} is missing. Record it: see this file's first lines."
    assert produced == path.read_text(), (
        f"What the API streams no longer matches {path.name}. If the change is meant, "
        "record the files again: see this file's first lines."
    )


async def turn(browser: httpx.AsyncClient, text: str, **more: Any) -> httpx.Response:
    await browser.post("/api/session/guest")
    message = {"id": str(QUESTION), "parts": [{"type": "text", "text": text}]}
    response = await browser.post(
        f"/api/conversations/{CONVERSATION}/turns", json={"message": message, **more}
    )
    assert response.status_code == 200, response.text
    return response


async def until(condition: Callable[[], bool]) -> None:
    """Wait until `condition` holds: the app gets there in a moment."""
    async with asyncio.timeout(PATIENCE_S):
        while True:
            if condition():
                return
            await asyncio.sleep(0.005)


@pytest.mark.parametrize(
    ("name", "question", "more"),
    [
        ("answer", "Why is the sky blue?", {}),
        (
            "reasoning",
            "[[think: Blue light scatters most.]] Why is the sky blue?",
            {"thinking": True},
        ),
        ("model_unavailable", "[[fail: 503]] Hello?", {}),
        ("broke_off", "[[drop: 3]] one two three four five", {}),
        # The API passes markdown on as it is. This one is for the web app, which shows
        # it: here a piece ends in the middle of what is bold.
        (
            "markdown",
            "[[think: A *bike* has parts.]] Name **two bike** parts.",
            {"thinking": True},
        ),
    ],
)
async def test_a_turn_streams_what_was_recorded(
    api: httpx.AsyncClient, name: str, question: str, more: dict[str, Any]
) -> None:
    response = await turn(api, question, **more)

    as_recorded(f"{name}.sse", response.text)


async def test_another_answer_to_a_question_streams_what_was_recorded(
    api: httpx.AsyncClient,
) -> None:
    """The question of `answer.sse`, answered there, asked again: the stream of its second
    answer, under a turn and an answer of their own, …003 and …004, whose first chunk and
    last say the question's two answers, the first one's id and then its own. For the web
    app, which says under the answer that it is the second of two, by this stream alone."""
    await turn(api, "Why is the sky blue?")

    again = await api.post(
        f"/api/conversations/{CONVERSATION}/turns", json={"answer_to": str(QUESTION)}
    )

    assert again.status_code == 200, again.text
    as_recorded("again.sse", again.text)


async def test_an_answer_cut_off_at_the_limit_streams_what_was_recorded(scripted: Any) -> None:
    _, browser = await scripted(
        TextDelta("One, two, "),
        TextDelta("three"),
        Finish(FinishReason.LENGTH, Usage(input_tokens=10, output_tokens=5)),
    )

    response = await turn(browser, "Count to a hundred.")

    as_recorded("cut_off.sse", response.text)


async def test_an_answer_cut_at_its_servers_time_streams_what_was_recorded(scripted: Any) -> None:
    """Its model was still writing when its server's time for a whole answer was over:
    the turn completes at a limit of its own, which the library's words can't say, and
    is counted by guess, with none of a model's counts. For the web app, which says so,
    and offers another try."""
    _, browser = await scripted(
        TextDelta("One, two, "), TextDelta("three"), TookTooLongError("still answering")
    )

    response = await turn(browser, "Count to a hundred.")

    as_recorded("took_too_long.sse", response.text)


async def test_an_answer_by_a_model_that_stood_in_streams_what_was_recorded(
    start_app: Any, settings: Settings, migrated: str, lineup: Any
) -> None:
    """The model asked failed before its first word, and the one it names to stand in for
    it answered: the turn is the asked model's, `standard`, and its record says that
    `second` wrote the answer, and why. The stream says both before the answer's first
    words too, in a chunk no other recording has in its middle. The stand-in has a window
    of its own, half the asked one's. For the web app, which says under the answer who
    wrote it and why, while it arrives and after, and how full the asked model's window is
    by the stand-in's count, as an estimate: 1,500 tokens read and 36 written."""
    assert migrated
    lineup.add("standard", ProviderUnavailableError("busy"), then=["second"])
    lineup.add(
        "second",
        TextDelta("From the model "),
        TextDelta("that stood in."),
        Finish(FinishReason.STOP, Usage(input_tokens=1_500, output_tokens=36)),
        context_window=2048,
    )
    browser = await start_app(settings, catalog=lineup.catalog())

    response = await turn(browser, "Who answers?")

    as_recorded("stood_in.sse", response.text)


async def test_an_answer_that_waited_its_turn_streams_what_was_recorded(
    start_app: Any, settings: Settings, migrated: str, lineup: Any, appended: Any
) -> None:
    """Its model's server writes one answer at a time. This test holds the place, as an
    account of its own, and another account's answer waits before the turn's: the turn
    waits behind two. The test lets its place go, and the other answer has it: behind
    one. That one ends, and the turn's turn has come. For the web app, which says behind
    how many other answers an answer waits, in place of the wait for the model.

    Each number is in the stream before the line changes again: a turn hands them on
    from a task of its own, and skips one that a newer one overtook."""
    assert migrated
    gate = Gate(1)
    lineup.add("standard", TextDelta("Your turn "), TextDelta("came."), DONE, gate=gate)
    browser = await start_app(settings, catalog=lineup.catalog())
    theirs_passed, theirs_go = asyncio.Event(), asyncio.Event()

    async def theirs() -> None:
        async with gate.passing("another account"):
            theirs_passed.set()
            await theirs_go.wait()

    async with asyncio.timeout(PATIENCE_S):
        async with gate.passing("this test"):
            other = asyncio.create_task(theirs())
            await until(lambda: gate.waiting == 1)
            asked = asyncio.create_task(turn(browser, "Is it my turn?"))
            await until(lambda: appended.waits(TURN) == [2])
        await theirs_passed.wait()
        await until(lambda: appended.waits(TURN) == [2, 1])
        theirs_go.set()
        response = await asked
        await other

    as_recorded("waited.sse", response.text)


async def test_a_thought_that_used_up_the_answer_streams_what_was_recorded(
    scripted: Any,
) -> None:
    """A model asked to think, that was still thinking when it reached the longest a
    single answer may be, far from the window's end: it wrote no answer. For the web
    app, which says so, and offers to ask again."""
    _, browser = await scripted(
        ReasoningDelta("Let me count them all, "),
        ReasoningDelta("one by one."),
        Finish(FinishReason.LENGTH, Usage(input_tokens=30, output_tokens=512)),
    )

    response = await turn(browser, "How many words are there?", thinking=True)

    as_recorded("thought_too_long.sse", response.text)


async def test_an_answer_that_says_what_it_took_streams_what_was_recorded(
    scripted: Any, clock: Any
) -> None:
    """Every figure the page shows under an answer: a model that says how long it took
    to write, as Ollama does, and a clock that moves between the question, the first
    word and the end. The numbers are worded at a glance:

    - 34 tokens written in the model's own 4 seconds: "8.5 tokens a second". By the
      clock, 2 seconds from the first word to the end, it would be 17: the page takes
      the model's time first;
    - the first word 1.2 seconds after the question: "first word after 1.2 s";
    - 1,200 tokens read and 34 written, at a credit a token: "1,234 credits".
    """
    _, browser = await scripted(
        lambda: clock.advance(seconds=1.2),
        TextDelta("Thirty-four tokens, "),
        TextDelta("in four seconds."),
        lambda: clock.advance(seconds=2),
        Finish(
            FinishReason.STOP,
            Usage(input_tokens=1_200, output_tokens=34),
            Timings(load_ms=10, prompt_ms=300, generation_ms=4_000, total_ms=4_310),
        ),
    )

    response = await turn(browser, "How fast was that?")

    as_recorded("figures.sse", response.text)


async def test_an_answer_whose_model_thought_unseen_before_its_first_piece_streams_what_was_recorded(
    scripted: Any, clock: Any
) -> None:
    """A model's server that says nothing of how long it took to write, and counts as it
    writes, as the Gemini API's layer does, of a model asked to think, that thought
    unseen before its first piece: by then its server had counted most of what it
    wrote, and the turn keeps that count beside the whole answer's. The figures are
    the first such answer that was measured, rounded to what the test's clock moves by,
    and worded at a glance:

    - 1,678 tokens written, 1,444 of them by the first piece, and the end 0.9 seconds
      after it: "260 tokens a second", the 234 written after the first piece over those
      0.9 seconds. All of them over that time would read 1,864;
    - the first piece 4.1 seconds after the question: "first word after 4.1 s";
    - 22 tokens read and 1,678 written, at a credit a token: "1,700 credits".
    """
    _, browser = await scripted(
        lambda: clock.advance(seconds=4.1),
        TextDelta("Most of it was thought, "),
        TextDelta("and never shown."),
        lambda: clock.advance(seconds=0.9),
        Finish(
            FinishReason.STOP,
            Usage(input_tokens=22, output_tokens=1_678),
            first_piece_tokens=1_444,
        ),
    )

    response = await turn(browser, "How fast was that, after the thinking?", thinking=True)

    as_recorded("thought_unseen.sse", response.text)


async def test_an_answer_of_no_words_that_was_counted_streams_what_was_recorded(
    scripted: Any,
) -> None:
    """A model that answered with nothing, and said what it had read: the turn completes,
    and costs what was read. For the web app, which says what an answer took under its
    words: here there are none to say it under."""
    _, browser = await scripted(Finish(FinishReason.STOP, Usage(input_tokens=30, output_tokens=0)))

    response = await turn(browser, "Say nothing.")

    as_recorded("no_words.sse", response.text)


async def test_an_answer_refused_for_its_use_of_tools_streams_what_was_recorded(
    scripted: Any,
) -> None:
    """Its model thought, and then called a tool, which a turn never offers: its server
    refused the answer at the end of its stream, as Groq's does. The turn fails with a
    code of its own, and is counted by guess for the thought, which its error says after
    its own words. For the web app, which says both under the thought, with what the
    answer cost, and offers another try."""
    _, browser = await scripted(
        ReasoningDelta("They want the news. "),
        ReasoningDelta("A web search would do."),
        ToolUseFailedError("Tool choice is none, but model called a tool"),
    )

    response = await turn(browser, "Search the web for news about bicycles.", thinking=True)

    as_recorded("tool_not_offered.sse", response.text)


async def test_an_answer_that_passes_half_of_a_usage_limit_streams_what_was_recorded(
    scripted: Any, plans_with: Any
) -> None:
    """The one chunk of Actio's own in the stream: a data part, which the library has to
    accept and hand to the page without making it part of the message."""
    _, browser = await scripted(
        TextDelta("That was "),
        TextDelta("half of it."),
        Finish(FinishReason.STOP, Usage(input_tokens=300, output_tokens=250)),
        plans=plans_with(guest=(1_000, 10_000)),
    )

    response = await turn(browser, "How much may I still ask?")

    as_recorded("usage_warning.sse", response.text)


async def test_an_answer_that_was_stopped_streams_what_was_recorded(scripted: Any) -> None:
    """What whoever reads along is sent when the answer is stopped: it ends as a whole
    answer does, and the turn in its last chunk says that it was stopped."""
    never = asyncio.Event()
    model, browser = await scripted(TextDelta("One, two, "), TextDelta("three"), never)
    asked = asyncio.create_task(turn(browser, "Count to a hundred."))
    await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)

    stopped = await browser.post(f"/api/conversations/{CONVERSATION}/turns/{TURN}/cancel")
    response = await asyncio.wait_for(asked, PATIENCE_S)

    assert stopped.status_code == 200, stopped.text
    as_recorded("stopped.sse", response.text)


async def test_an_answer_that_ends_after_it_was_given_up_on_streams_what_was_recorded(
    scripted: Any, clock: Any
) -> None:
    """Its process was only slow: someone read the conversation a minute after the turn
    last said it was alive, and gave up on it. The answer that ends after that is not
    the turn's record, so its reader isn't told that it completed: the stream ends in an
    error, in the API's words, and the page reads the conversation."""
    hold = asyncio.Event()
    model, browser = await scripted(TextDelta("Sorry, "), hold, TextDelta("I'm late."), DONE)
    asked = asyncio.create_task(turn(browser, "Are you there?"))
    await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)

    clock.advance(seconds=60)  # no beat in the meantime: under test they are 15 real seconds apart
    given_up_on = (await browser.get(f"/api/conversations/{CONVERSATION}")).json()
    hold.set()
    response = await asyncio.wait_for(asked, PATIENCE_S)

    assert given_up_on["unanswered"]["status"] == "interrupted"
    as_recorded("given_up.sse", response.text)


async def test_reading_along_with_a_turn_whose_stream_is_gone_streams_what_was_recorded(
    scripted: Any, settings: Settings, valkey_url: str
) -> None:
    """What whoever joins is sent when the turn's stream is gone while the turn runs on,
    as after a restart of Valkey: an error in the API's words, and the end. The page
    then reads the conversation instead."""
    hold = asyncio.Event()
    model, browser = await scripted(TextDelta("Half an "), hold, TextDelta("answer."), DONE)
    asked = asyncio.create_task(turn(browser, "Say half an answer."))
    await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)

    async with Valkey.from_url(valkey_url) as valkey:
        await valkey.delete(f"{settings.valkey_prefix}:turn:{TURN}")
    joined = await asyncio.wait_for(
        browser.get(f"/api/conversations/{CONVERSATION}/turns/{TURN}/stream"), PATIENCE_S
    )
    # The turn is written to its end all the same.
    hold.set()
    await asyncio.wait_for(asked, PATIENCE_S)
    await asyncio.wait_for(model.closed.wait(), PATIENCE_S)

    assert joined.status_code == 200, joined.text
    as_recorded("lost.sse", joined.text)


async def test_an_answer_that_keeps_its_reader_waiting_streams_what_was_recorded(
    served: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While the model is silent, the reader is sent a line that is no event, so that
    nothing on the way closes the connection. The library has to skip it.

    This one takes a real connection, to see the line arrive before the model goes on.
    However many of these lines a silence brings, the file keeps one."""
    monkeypatch.setattr(events, "TICK", timedelta(milliseconds=10))
    monkeypatch.setattr(turn_routes, "KEEP_ALIVE_AFTER", timedelta(milliseconds=30))
    hold = asyncio.Event()
    _, address = await served(hold, TextDelta("Sorry to keep you "), TextDelta("waiting."), DONE)
    message = {"id": str(QUESTION), "parts": [{"type": "text", "text": "Are you there?"}]}
    keep_alive = ui_stream.KEEP_ALIVE.decode()

    async with httpx2.AsyncClient(timeout=PATIENCE_S) as browser:
        await browser.post(f"{address}/api/session/guest")
        asking = browser.stream(
            "POST", f"{address}/api/conversations/{CONVERSATION}/turns", json={"message": message}
        )
        async with asking as response, asyncio.timeout(PATIENCE_S):
            arrived = ""
            async for piece in response.aiter_text():
                arrived += piece
                if keep_alive in arrived:
                    hold.set()

    assert arrived.count(keep_alive) >= 1
    silence = re.compile(f"({re.escape(keep_alive)})+")
    as_recorded("keep_alive.sse", silence.sub(keep_alive, arrived))


async def test_a_question_refused_at_a_usage_limit_answers_what_was_recorded(
    scripted: Any, plans_with: Any
) -> None:
    """Not a stream: the refusal a page reads when a limit is reached. It names the
    window that is full, the moment it starts over, and the model that costs nothing:
    here `local`, offered beside the scripted one."""
    _, browser = await scripted(
        TextDelta("A long answer."),
        Finish(FinishReason.STOP, Usage(input_tokens=600, output_tokens=390)),
        plans=plans_with(guest=(1_000, 10_000), free_models=["local"]),
        also=["local"],
    )
    first = await turn(browser, "Name a bike part.")  # 990 of the session's 1,000
    [answer] = [line for line in first.text.splitlines() if '"type":"start"' in line]
    follow_up = {
        "id": "01900000-0000-7000-8000-0000000000a2",
        "parts": [{"type": "text", "text": "And one more?"}],
    }

    refused = await browser.post(
        f"/api/conversations/{CONVERSATION}/turns",
        json={
            "message": follow_up,
            "parent_id": json.loads(answer.removeprefix("data: "))["messageId"],
        },
    )

    assert refused.status_code == 429
    as_recorded("limit_reached.json", json.dumps(refused.json(), indent=2) + "\n")


async def test_a_question_no_model_has_budget_for_answers_what_was_recorded(
    start_app: Any, settings: Settings, migrated: str, lineup: Any, clock: Any, valkey_url: str
) -> None:
    """Not a stream: the refusal a page reads when no model has budget left for a
    question. Its one model's budget is one request a minute, spent at the test's own
    moment: a minute to wait. It names the model asked, and no window."""
    assert migrated
    lineup.add("standard", TextDelta("Never."), DONE, budget={"requests_a_minute": 1})
    catalog = lineup.catalog()
    browser = await start_app(settings, catalog=catalog)
    await browser.post("/api/session/guest")
    budget = catalog.get("standard").budget
    assert budget is not None
    async with Valkey.from_url(valkey_url) as valkey:
        budgets = Budgets(valkey, prefix=f"{settings.valkey_prefix}:b")
        await budgets.add(*((bucket, bucket.size) for bucket in budget.buckets), now=clock.now)
    message = {"id": str(QUESTION), "parts": [{"type": "text", "text": "Hello?"}]}

    refused = await browser.post(
        f"/api/conversations/{CONVERSATION}/turns", json={"message": message}
    )

    assert refused.status_code == 429
    as_recorded("no_budget.json", json.dumps(refused.json(), indent=2) + "\n")


TIMES = (
    "[[think: They want the time in two places.]]"
    ' [[call: current_time {"timezone": "Mars/Olympus_Mons"}]]'
    ' [[call: current_time {"timezone": "Asia/Tokyo"}]]'
    " What time is it on Mars, and in Tokyo?"
)
"""A question that has the fake think, then call the shipped `current_time` twice in one
request, for a zone there is none of and for one there is, as a model asked for tools
would; asked again with the results, the fake echoes the last one, Tokyo's time."""


async def test_an_answer_that_used_the_chats_tools_streams_what_was_recorded(
    api: httpx.AsyncClient,
) -> None:
    """A turn that asks for tools, at the test's fixed clock: the model thinks, calls
    `current_time` twice, the calls are run, one refused for its zone and one answered,
    the step ends and the next begins, and the model answers in words. Each call is a
    part of the answer of its own, as the library keeps a tool it wasn't told of. For the
    web app, which reads the parts as it reads them back (`with_tools.json`)."""
    response = await turn(api, TIMES, thinking=True, tools=True)

    as_recorded("tools.sse", response.text)


async def test_a_conversation_whose_answer_used_the_chats_tools_reads_back_as_it_was_recorded(
    api: httpx.AsyncClient,
) -> None:
    """The conversation above, read back: the answer's parts, its calls among them, as
    they were streamed. The web app's test checks that the `ai` package accepts them as
    its own kind of message, and that they are the stream's."""
    await turn(api, TIMES, thinking=True, tools=True)

    conversation = (await api.get(f"/api/conversations/{CONVERSATION}")).json()

    as_recorded("with_tools.json", json.dumps(conversation, indent=2) + "\n")


SEARCHED = [
    {
        "url": "https://www.example.com/reviews/velora-tern-3",
        "title": "Velora Tern 3, ridden for a year",
        "content": "A year on the Tern 3, in the city and on its hills.",
    },
    {
        "url": "http://example.org/velora/saddle-height",
        "title": "Saddle height | Velora Cycles",
        "content": "How high the saddle of a Velora bicycle should stand.",
    },
    {
        "url": "https://forum.example.net/t/tern-3-saddle",
        "title": "Tern 3 saddle: too high?",
        "content": "",
    },
]
"""What the search finds, in SearXNG's form: three results of fictional sites."""

READ = "http://example.org/velora/saddle-height"
"""The result the model reads: the second, which the test's own server serves."""
UNREAD = "https://forum.example.net/t/tern-3-saddle"
"""The result the model can't read: the third, a name the test's resolver has no address
for, as a site nobody knows."""
PAGE = (
    b"<title>Saddle height | Velora Cycles</title>"
    b"<p>Set the saddle so that your leg is almost straight at the bottom of a turn.</p>"
)
"""The page at `READ`."""


async def asked_for_sources(
    start_app: Any, settings: Settings, lineup: Any
) -> tuple[httpx.AsyncClient, httpx.Response]:
    """A guest's turn that asks for the chat's tools, the shipped ones with a searcher and
    a fetcher of the test's own, so that nothing reaches the web: the model searches the
    web, which finds three results; asked again, it reads the second, looking for words,
    which is read, and the third, which isn't; and asked again, it answers in words. For
    the web app, which says under the answer what its tools did, and the places they read
    and found."""
    lineup.add(
        "standard",
        ToolCall("call_1", "search_web", {"query": "velora tern 3 saddle height"}),
        Finish(FinishReason.TOOL_CALLS, Usage(input_tokens=640, output_tokens=21)),
        later=[
            [
                ToolCall("call_2", "read_page", {"url": READ, "find": "saddle height"}),
                ToolCall("call_3", "read_page", {"url": UNREAD}),
                Finish(FinishReason.TOOL_CALLS, Usage(input_tokens=820, output_tokens=48)),
            ],
            [
                TextDelta("Set the saddle so that your leg is "),
                TextDelta("almost straight at the bottom of a turn."),
                Finish(FinishReason.STOP, Usage(input_tokens=1_010, output_tokens=17)),
            ],
        ],
    )
    transport = Answering(json_answer(found(SEARCHED)))
    searcher = Searcher("http://searxng:8080", transport=lambda: transport)
    async with serving(answer(200, ("Content-Type", "text/html"), body=PAGE)) as server:
        fetcher = Fetcher(resolve=Names({"example.org": ["8.8.8.8"]}), transport=Network(server))
        browser = await start_app(
            settings, catalog=lineup.catalog(), toolbox=tools.shipped(fetcher, searcher)
        )
        response = await turn(
            browser, "How high should a Velora Tern 3's saddle stand?", tools=True
        )
    return browser, response


async def test_an_answer_whose_tools_searched_and_read_streams_what_was_recorded(
    start_app: Any, settings: Settings, migrated: str, lineup: Any
) -> None:
    """Three requests: a search's call and its end, with the query and the three
    results' addresses and titles, then a step; two calls of `read_page`, one read, with
    the address and the page's title, and one that ends in its sentence, then a step;
    then the words. From a `lineup`, whose model the test scripts a request at a time."""
    assert migrated
    _, response = await asked_for_sources(start_app, settings, lineup)

    as_recorded("sources.sse", response.text)


async def test_a_conversation_whose_tools_searched_and_read_reads_back_as_it_was_recorded(
    start_app: Any, settings: Settings, migrated: str, lineup: Any
) -> None:
    """The conversation above, read back: the answer's three calls, as they were
    streamed. The web app's test checks that the `ai` package accepts them as its own
    kind of message, and that they are the stream's."""
    assert migrated
    browser, _ = await asked_for_sources(start_app, settings, lineup)

    conversation = (await browser.get(f"/api/conversations/{CONVERSATION}")).json()

    as_recorded("with_sources.json", json.dumps(conversation, indent=2) + "\n")


async def test_a_conversation_reads_back_as_it_was_recorded(api: httpx.AsyncClient) -> None:
    """The messages a browser gets when it opens a conversation again. The web app's
    test checks that the `ai` package accepts them as its own kind of message."""
    await turn(api, "[[think: Blue light scatters most.]] Why is the sky blue?", thinking=True)

    conversation = (await api.get(f"/api/conversations/{CONVERSATION}")).json()

    as_recorded("conversation.json", json.dumps(conversation, indent=2) + "\n")


async def asked_with_documents(browser: httpx.AsyncClient, db: AsyncSession) -> httpx.Response:
    """A guest's first question, which brings two documents of its own, made through the
    database as an upload, a reading and an embedding would leave them: a PDF's manual of
    two sections, each a passage with its page and the path of its headings, and a note
    of one passage under no heading. Its model is shown passages of both, after the
    manual's outline, its headings, and the fake echoes what it was shown last: the
    outline, a blank line, the blocks, a blank line and the question."""
    me = uuid.UUID((await browser.post("/api/session/guest")).json()["id"])
    await a_document(
        db,
        me,
        ("Tern 3 > Chain care", "Oil the chain every month with a dry lubricant."),
        ("Tern 3 > Saddle", "The saddle clamp takes five newton metres."),
        name="Tern 3 manual.pdf",
        kind="pdf",
        pages=[3, 4],
        document_id=MANUAL,
    )
    await a_document(
        db,
        me,
        (None, "Pump the tyres to four bar before a long ride."),
        name="notes.md",
        document_id=NOTES,
    )
    message = {
        "id": str(QUESTION),
        "parts": [{"type": "text", "text": "How often do I oil the chain?"}],
        "documents": [str(MANUAL), str(NOTES)],
    }
    response = await browser.post(
        f"/api/conversations/{CONVERSATION}/turns", json={"message": message}
    )
    assert response.status_code == 200, response.text
    return response


async def test_an_answer_from_documents_streams_what_was_recorded(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    """The turn's record says each passage its model was shown, from the stream's first
    chunk to its last: a PDF's with its page and its heading, and a note's with neither,
    never their text. No chunk of a new kind: the message's parts are the answer's. For
    the web app, which will name the passages an answer was written from."""
    response = await asked_with_documents(api, db)

    as_recorded("passages.sse", response.text)


async def test_a_conversation_with_documents_reads_back_as_it_was_recorded(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    """The conversation above, read back: its question says the two documents it
    brought, and its answer's turn the passages its model was shown. The web app's test
    checks that the `ai` package accepts them as its own kind of message."""
    await asked_with_documents(api, db)

    conversation = (await api.get(f"/api/conversations/{CONVERSATION}")).json()

    as_recorded("with_documents.json", json.dumps(conversation, indent=2) + "\n")
