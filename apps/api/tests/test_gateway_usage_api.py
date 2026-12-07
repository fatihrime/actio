"""An account's usage, and what an answer cost, in the headers of the developer gateway's
answers (ADR 0049). Every answer of `POST /v1/chat/completions`, `POST /v1/messages` and
`POST /v1/responses` (ADR 0052)
from the hold on the account's credits on says each window of the account's plan as it
stands when the answer's headers are written, `x-usage-session-limit`, `-remaining` and
`-reset`, and the same three for the week, by the same names in either form; and, where
its request had ended with its record by then, what it was counted for, `x-usage-cost`.
Nothing before the hold says any of them. What the read below the API does is
`test_usage_limits.py`'s, what each SDK makes of the headers `test_gateway_sdk.py`'s and
`test_messages_sdk.py`'s, and the key's pace, said beside them, `test_gateway_pace_api.py`'s.

The helpers are `test_gateway_pace_api.py`'s, and `test_gateway_api.py`'s for an app
called by hand, imported: an account on `dev` signs up in a browser and makes a key
there, and a program carries it, with no cookie. The models are scripted (`lineup`). The
app reads the time from the test's `clock`, which only the test moves: the first request
of a test comes 100 ms past a whole second, so that a session's end said from another
moment, or rounded the wrong way, comes out otherwise. A credit is a token, and the
plan's limits are no round numbers. Every wait has a time limit.

No key is written in this file: each is made when the test runs, through the routes, or
drawn as a key is, for one that no row has."""

import asyncio
import json
import logging
import math
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from apps.api.tests.test_gateway_api import (
    Bare,
    bare,  # noqa: F401 - a fixture, which pytest finds by its name here
    bodies,
    resources_opened,  # noqa: F401 - a fixture, which pytest finds by its name here
)
from apps.api.tests.test_gateway_pace_api import (
    COMPLETIONS,
    DONE,
    JSON,
    PATIENCE_S,
    STREAM,
    WEATHER,
    Gateway,
    Opened,
    asked,
    bearer,
    cannot_write,
    never_made,
    openais_pace,
    pace_headers,
    unanswered,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import QueuePool
from valkey.exceptions import ConnectionError as ValkeyConnectionError

from actio.api import gateway as the_gateway
from actio.catalog import Catalog
from actio.core.at_once import AtOnce, AtOnceUnavailableError
from actio.core.resources import Resources
from actio.core.settings import Settings
from actio.usage.limits import Account, UsageLimits, UsageUnavailableError, Window
from actio.usage.plans import Plans
from actio_llm import Finish, FinishReason, ProviderError, TextDelta, TookTooLongError, Usage
from actio_quota.engine import ValkeyQuota

pytestmark = pytest.mark.anyio

MESSAGES = "/v1/messages"
SESSION, WEEK = 1_234, 5_678
"""What `dev` allows here, in credits, a session and a week: numbers that no reading of
another number comes out at."""
SESSION_ENDS = "2026-11-10T17:00:01Z"
"""Five hours after a session opened at 12:00:00.100, the test's clock's noon and 100 ms,
at the whole second after it."""
WEEK_ENDS = "2026-11-16T00:00:00Z"
"""The week's end, Monday's start in UTC, after the test's clock's Tuesday."""
COST = 17
"""What an answer of `DONE` costs: its provider's count, 12 tokens read and 5 written."""


@pytest.fixture
def gateway(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> Gateway:
    """The pace's tests' apps (`test_gateway_pace_api.Gateway`), on this test's database,
    its clock and its plans."""
    assert migrated == settings.database_url.get_secret_value()
    return Gateway(start_app, settings, plans_with, db)


def message(text: str = "Name a bike part.", **more: Any) -> Any:
    """A request for a message of one question, in Anthropic's form, with `more`."""
    return {"model": "standard", "messages": [{"role": "user", "content": text}], **more}


RESPONSES = "/v1/responses"

FORMS = {
    "a chat completion": (COMPLETIONS, asked()),
    "a message": (MESSAGES, message()),
    "a response": (RESPONSES, {"model": "standard", "input": "Name a bike part."}),
}
"""Each route that answers a question, with the question asked of it."""


def metered(gateway: Gateway, catalog: Catalog, pace: int | None = None, **more: Any) -> Plans:
    """Plans whose `dev` allows a session of `SESSION` credits and a week of `WEEK`, at
    `pace`, with `more`, which may say other windows."""
    return gateway.plans(
        catalog, pace, **({"session_credits": SESSION, "week_credits": WEEK} | more)
    )


async def opened_past_a_second(
    gateway: Gateway, catalog: Catalog, clock: Any, plans: Plans | None = None
) -> Opened:
    """An account on `metered` plans, or `plans`, with a key, and the clock 100 ms past a
    whole second for its first request."""
    opened = await gateway.opened(catalog, plans=plans or metered(gateway, catalog))
    clock.advance(milliseconds=100)
    return opened


async def posted(opened: Opened, path: str, body: Any) -> httpx.Response:
    """Ask `path` for an answer to `body`, with the account's key, and wait for it."""
    return await asyncio.wait_for(
        opened.program.post(path, json=body, headers=bearer(opened.key.text)), PATIENCE_S
    )


def usage_said(response: httpx.Response) -> dict[str, str]:
    """The headers of `response` that say its account's usage, or what it cost."""
    return {name: value for name, value in response.headers.items() if name.startswith("x-usage-")}


def window(name: str, limit: int, remaining: int, reset: str | None) -> dict[str, str]:
    """What an answer says of one window of its account's plan: no reset for a session
    that isn't open."""
    said = {f"x-usage-{name}-limit": str(limit), f"x-usage-{name}-remaining": str(remaining)}
    if reset is not None:
        said[f"x-usage-{name}-reset"] = reset
    return said


def cost(credits: int) -> dict[str, str]:
    """What an answer says of what its request was counted for."""
    return {"x-usage-cost": str(credits)}


def both(session_left: int, week_left: int, *, session_ends: str | None = SESSION_ENDS) -> Any:
    """Both windows of `metered` plans, with what is left of each."""
    return window("session", SESSION, session_left, session_ends) | window(
        "week", WEEK, week_left, WEEK_ENDS
    )


async def as_the_browser_reads(opened: Opened) -> dict[str, str]:
    """What `GET /api/usage` says to the account's browser of each window, as an answer's
    headers would say it: its limit, what is left once what is used and what is held are
    taken off it, and the moment it starts over, at the whole second after it."""
    response = await opened.browser.get("/api/usage")
    assert response.status_code == 200, response.text
    said: dict[str, str] = {}
    for each in response.json()["windows"]:
        reset = None
        if each["resets_at"] is not None:
            seconds = math.ceil(datetime.fromisoformat(each["resets_at"]).timestamp())
            reset = datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        left = max(0, each["limit"] - each["used"] - each["reserved"])
        said |= window(each["name"], each["limit"], left, reset)
    return said


class Reads:
    """The reads of an account's windows for an answer of the gateway's, each counted
    once it returns (`done`), with how many database connections each app's pool had out
    while it was made."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, resources: list[Resources] | None = None
    ) -> None:
        self.made = 0
        self.done = asyncio.Event()
        self.connections: list[list[int]] = []
        read = UsageLimits.windows

        async def windows(
            limits: UsageLimits, account: Account, *, now: datetime
        ) -> list[Window] | None:
            pools = [opened.engine.pool for opened in resources or []]
            self.connections.append(
                [pool.checkedout() for pool in pools if isinstance(pool, QueuePool)]
            )
            found = await read(limits, account, now=now)
            self.made += 1
            self.done.set()
            return found

        monkeypatch.setattr(UsageLimits, "windows", windows)


# --- What an answer says --------------------------------------------------------------


@pytest.mark.parametrize("form", FORMS)
async def test_a_whole_answer_says_each_window_less_its_own_cost_and_what_it_cost(
    gateway: Gateway, lineup: Any, clock: Any, form: str
) -> None:
    """Less what it was counted for, never less the hold, which is back by the time the
    answer leaves; the session ending five hours after the request opened it, at the next
    whole second, and the week at Monday's start. The same numbers as the account's
    browser reads right after."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await opened_past_a_second(gateway, lineup.catalog(), clock)

    response = await posted(opened, *FORMS[form])

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == JSON
    assert usage_said(response) == both(SESSION - COST, WEEK - COST) | cost(COST)
    assert usage_said(response) == await as_the_browser_reads(opened) | cost(COST)


async def test_a_second_answer_says_what_the_first_left(
    gateway: Gateway, lineup: Any, clock: Any
) -> None:
    """Each window goes down by each answer's cost, and the session ends when the first
    opened it: the second, asked a minute later, doesn't move it."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await opened_past_a_second(gateway, lineup.catalog(), clock)

    first = await opened.ask()
    clock.advance(minutes=1)
    second = await opened.ask()

    assert usage_said(first) == both(SESSION - COST, WEEK - COST) | cost(COST)
    assert usage_said(second) == both(SESSION - 2 * COST, WEEK - 2 * COST) | cost(COST)


@pytest.mark.parametrize("form", FORMS)
async def test_a_stream_says_the_windows_with_its_hold_in_and_no_cost(
    gateway: Gateway, lineup: Any, clock: Any, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """Its headers leave with its first piece, while its answer is still held for:
    what is left is the limit less the hold, which differs from its cost, and nothing
    says what it cost. Once it has ended, the account's browser reads the windows less
    its cost."""
    hold = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half "), hold, TextDelta("an answer."), DONE)
    opened = await opened_past_a_second(gateway, lineup.catalog(), clock)
    reads = Reads(monkeypatch)
    path, body = FORMS[form]

    asking = asyncio.create_task(posted(opened, path, body | {"stream": True}))
    try:
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        await asyncio.wait_for(reads.done.wait(), PATIENCE_S)
        meanwhile = await opened.session()
    finally:
        hold.set()
    response = await asyncio.wait_for(asking, PATIENCE_S)

    used, held = meanwhile
    assert used == 0
    assert held > COST
    assert (response.status_code, response.headers["content-type"]) == (200, STREAM)
    assert usage_said(response) == both(SESSION - held, WEEK - held)
    assert await opened.session() == (COST, 0)
    assert reads.made == 1


@pytest.mark.parametrize("form", FORMS)
async def test_a_stream_that_completed_without_a_piece_says_what_it_cost(
    gateway: Gateway, lineup: Any, clock: Any, form: str
) -> None:
    """Answered as a stream once its outcome is in: by then it is counted, and its hold
    back."""
    lineup.add("standard", DONE)
    opened = await opened_past_a_second(gateway, lineup.catalog(), clock)
    path, body = FORMS[form]

    response = await posted(opened, path, body | {"stream": True})

    assert (response.status_code, response.headers["content-type"]) == (200, STREAM)
    assert usage_said(response) == both(SESSION - COST, WEEK - COST) | cost(COST)


@pytest.mark.parametrize("form", FORMS)
async def test_a_stream_that_began_says_no_cost_though_it_ended_before_its_windows_were_read(
    gateway: Gateway, lineup: Any, clock: Any, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """A quick answer: its first piece was handed on, and by the time its windows are
    read its request has ended, counted, its hold back. It is a stream that has begun
    all the same, and says no cost, as any does, whenever its model happened to finish:
    the windows it says are less its cost, as they stand by then."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await opened_past_a_second(gateway, lineup.catalog(), clock)
    path, body = FORMS[form]
    ended = asyncio.Event()
    end = the_gateway._Pieces.end
    read = UsageLimits.windows

    def ends(pieces: Any) -> None:
        end(pieces)  # after the outcome is in: nothing of the request is left to do
        ended.set()

    async def reads_late(
        limits: UsageLimits, account: Account, *, now: datetime
    ) -> list[Window] | None:
        await asyncio.wait_for(ended.wait(), PATIENCE_S)
        return await read(limits, account, now=now)

    monkeypatch.setattr(the_gateway._Pieces, "end", ends)
    monkeypatch.setattr(UsageLimits, "windows", reads_late)

    response = await posted(opened, path, body | {"stream": True})

    assert (response.status_code, response.headers["content-type"]) == (200, STREAM)
    assert "Fine." in response.text
    assert usage_said(response) == both(SESSION - COST, WEEK - COST)
    assert await opened.session() == (COST, 0)


@pytest.mark.parametrize("form", FORMS)
async def test_a_model_that_failed_for_nothing_says_the_windows_whole_again_and_no_cost(
    gateway: Gateway, lineup: Any, clock: Any, form: str
) -> None:
    """Its hold is back, and it cost nothing, which it says: 0. The session it opened
    stays open."""
    lineup.add("standard", ProviderError("broken"))
    opened = await opened_past_a_second(gateway, lineup.catalog(), clock)

    response = await posted(opened, *FORMS[form])

    assert response.status_code == 502
    assert usage_said(response) == both(SESSION, WEEK) | cost(0)


@pytest.mark.parametrize(
    ("form", "body"),
    [
        ("a chat completion", asked(tools=[WEATHER], tool_choice="required")),
        (
            "a message",
            message(
                tools=[{"name": "get_weather", "input_schema": {"type": "object"}}],
                tool_choice={"type": "any"},
            ),
        ),
    ],
)
async def test_a_counted_failure_says_its_cost_and_the_windows_less_it(
    gateway: Gateway, lineup: Any, clock: Any, form: str, body: Any
) -> None:
    """A call required and not made: what the model wrote is counted all the same, by its
    server's count, which its words say, and so do its headers, beside its own."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await opened_past_a_second(gateway, lineup.catalog(), clock)

    response = await posted(opened, FORMS[form][0], body)

    assert response.status_code == 502
    assert response.headers["x-should-retry"] == "false"
    assert usage_said(response) == both(SESSION - COST, WEEK - COST) | cost(COST)
    assert await opened.session() == (COST, 0)


@pytest.mark.parametrize("form", FORMS)
async def test_the_usage_limits_refusal_says_the_windows_as_they_stand_and_no_cost(
    gateway: Gateway, lineup: Any, clock: Any, form: str
) -> None:
    """A first answer counted for 1,230 of the session's 1,234: the next request doesn't
    fit what is left, 4, and is refused for the session, with nothing held for it. Its
    own headers are as they were, `x-should-retry` and `Retry-After`, five hours from the
    first request."""
    lineup.add(
        "standard",
        TextDelta("Fine."),
        Finish(FinishReason.STOP, Usage(input_tokens=1_200, output_tokens=30)),
    )
    opened = await opened_past_a_second(gateway, lineup.catalog(), clock)
    path, body = FORMS[form]
    assert (await posted(opened, path, body)).status_code == 200

    refused = await posted(opened, path, body)

    assert refused.status_code == 429
    assert refused.headers["x-should-retry"] == "false"
    assert refused.headers["retry-after"] == str(5 * 60 * 60)
    assert usage_said(refused) == both(SESSION - 1_230, WEEK - 1_230)
    assert usage_said(refused) == await as_the_browser_reads(opened)


@pytest.mark.parametrize("form", FORMS)
async def test_a_request_larger_than_the_plan_allows_says_the_windows_as_they_stand(
    gateway: Gateway, lineup: Any, clock: Any, form: str
) -> None:
    """The usage limit's other refusal, with no wait: its request opened no session, so
    the session has no moment to start over at, and all of it is left."""
    lineup.add("standard", TextDelta("Never."), DONE)
    catalog = lineup.catalog()
    plans = metered(gateway, catalog, session_credits=10, week_credits=100)
    opened = await opened_past_a_second(gateway, catalog, clock, plans)

    refused = await posted(opened, *FORMS[form])

    assert refused.status_code == 429
    assert refused.headers["x-should-retry"] == "false"
    assert "retry-after" not in refused.headers
    assert usage_said(refused) == window("session", 10, 10, None) | window(
        "week", 100, 100, WEEK_ENDS
    )


async def test_a_message_says_the_very_names_a_chat_completion_says(
    gateway: Gateway, lineup: Any, clock: Any
) -> None:
    """One key's chat completion, then its message: the same seven headers, the
    message's one cost lower, and no header of tokens in either form."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await opened_past_a_second(gateway, lineup.catalog(), clock)

    completion = await posted(opened, *FORMS["a chat completion"])
    message_ = await posted(opened, *FORMS["a message"])

    assert usage_said(completion) == both(SESSION - COST, WEEK - COST) | cost(COST)
    assert usage_said(message_) == both(SESSION - 2 * COST, WEEK - 2 * COST) | cost(COST)
    for response in (completion, message_):
        assert [name for name in response.headers if "token" in name] == []


# --- A session that ran out, a plan's windows, and a read that fails ------------------


async def test_a_session_that_ran_out_while_the_model_wrote_is_said_whole_with_no_reset(
    gateway: Gateway, lineup: Any, clock: Any
) -> None:
    """The test's clock moves five hours while the model writes, to the very moment the
    session ends: the answer's headers, written then, say the session's whole limit and
    no moment, as no session is open, and the week less the answer's cost."""
    lineup.add("standard", TextDelta("Fine."), lambda: clock.advance(hours=5), DONE)
    opened = await opened_past_a_second(gateway, lineup.catalog(), clock)

    response = await opened.ask()

    assert response.status_code == 200, response.text
    assert usage_said(response) == both(SESSION, WEEK - COST, session_ends=None) | cost(COST)


@pytest.mark.parametrize(
    ("windows", "said"),
    [
        ({"week_credits": WEEK}, window("week", WEEK, WEEK - COST, WEEK_ENDS)),
        ({}, {}),
    ],
    ids=["the week alone", "neither"],
)
async def test_a_plan_says_the_windows_it_states_and_the_cost_all_the_same(
    gateway: Gateway, lineup: Any, clock: Any, windows: dict[str, Any], said: dict[str, str]
) -> None:
    """A plan with a week and no session says the week's three; one with neither, the
    cost alone."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    plans = gateway.plans(catalog, None, **windows)
    opened = await opened_past_a_second(gateway, catalog, clock, plans)

    response = await opened.ask()

    assert response.status_code == 200, response.text
    assert usage_said(response) == said | cost(COST)


async def test_an_answer_whose_windows_cant_be_read_is_given_as_it_would_have_been(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Valkey doesn't answer the read, once the answer is in: the answer, its status and
    its body, as ever, and its cost, which the record says, without the windows. The log
    says why, by the error's kind."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await opened_past_a_second(gateway, lineup.catalog(), clock)
    monkeypatch.setattr(ValkeyQuota, "snapshot", unanswered(ValkeyConnectionError))

    with caplog.at_level(logging.WARNING, logger="actio"):
        response = await opened.ask()

    assert response.status_code == 200, response.text
    answered = response.json()
    assert answered["choices"][0]["message"] == {"role": "assistant", "content": "Fine."}
    assert answered["usage"]["total_tokens"] == COST
    assert usage_said(response) == cost(COST)
    said = [record.getMessage() for record in caplog.records if record.name.startswith("actio")]
    assert "usage: the windows an answer says couldn't be read in Valkey (ConnectionError)" in said


# --- Beside the pace ------------------------------------------------------------------


async def test_an_answer_says_its_usage_beside_its_keys_pace_each_whole(
    gateway: Gateway, lineup: Any, clock: Any
) -> None:
    """At three a minute: the answer says both, the pace as its take left it and the
    usage as it stands; and the usage limit's refusal both too, beside its own headers,
    each as it was made."""
    lineup.add(
        "standard",
        TextDelta("Fine."),
        Finish(FinishReason.STOP, Usage(input_tokens=1_200, output_tokens=30)),
    )
    catalog = lineup.catalog()
    opened = await opened_past_a_second(gateway, catalog, clock, metered(gateway, catalog, 3))

    answered = await opened.ask()
    refused = await opened.ask()

    assert pace_headers(answered) == openais_pace(3, 2, "20s")
    assert usage_said(answered) == both(SESSION - 1_230, WEEK - 1_230) | cost(1_230)
    assert refused.status_code == 429
    assert pace_headers(refused) == openais_pace(3, 1, "40s")
    assert usage_said(refused) == both(SESSION - 1_230, WEEK - 1_230)
    assert (refused.headers["x-should-retry"], refused.headers["retry-after"]) == (
        "false",
        str(5 * 60 * 60),
    )


# --- Which answers say it, and which don't --------------------------------------------

PAST_THE_HOLD: dict[str, tuple[int, int | None]] = {
    "a whole answer": (200, COST),
    "a streamed answer": (200, None),
    "a stream of no piece": (200, COST),
    "a request larger than the plan allows": (429, None),
    "a model that failed": (502, 0),
    "a model that took too long": (504, 0),
    "a call required and not made": (502, COST),
    "a row that couldn't be written": (503, None),
}
"""Each way a request that held its account's credits can end, by its status and the
cost it says: none where it hadn't ended with its record when its headers were written.
The usage limit's refusal of a window that is full is above, and a shutdown's is
`test_turns_live.py`'s: told to stop as a server is, the app answers before anything of
it is closed, where an app shut down in process closes the counters' connection while
its last answers are still being made."""


@pytest.mark.parametrize("case", PAST_THE_HOLD)
async def test_every_answer_past_the_hold_says_the_windows_and_its_cost_where_it_had_ended(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """Each says the windows, as the account's browser reads them right after, but for a
    stream that has begun, whose headers leave before it ends, and which says the same
    windows; and each says what it cost where its request had ended with its record.
    And each names its request in one line of `x-request-id`, by the id the app made
    next as it came in, and says no `request-id` (ADR 0050)."""
    script: list[Any] = [TextDelta("Fine."), DONE]
    body = asked()
    more: dict[str, Any] = {}
    match case:
        case "a streamed answer":
            body = asked(stream=True)
        case "a stream of no piece":
            script = [DONE]
            body = asked(stream=True)
        case "a request larger than the plan allows":
            more = {"session_credits": 10, "week_credits": 100}
        case "a model that failed":
            script = [ProviderError("broken")]
        case "a model that took too long":
            script = [TookTooLongError("slow")]
        case "a call required and not made":
            body = asked(tools=[WEATHER], tool_choice="required")
        case "a row that couldn't be written":
            monkeypatch.setattr(UsageLimits, "record", cannot_write)
    lineup.add("standard", *script)
    catalog = lineup.catalog()
    opened = await opened_past_a_second(gateway, catalog, clock, metered(gateway, catalog, **more))
    request_id = server_ids.number(len(server_ids.made) + 1)

    response = await opened.ask(body)

    status, counted = PAST_THE_HOLD[case]
    assert response.status_code == status, response.text
    assert response.headers.get_list("x-request-id") == [str(request_id)]
    assert "request-id" not in response.headers
    browser = await as_the_browser_reads(opened)
    said = usage_said(response)
    if case == "a streamed answer":
        assert set(said) == set(browser)
    else:
        assert said == browser | ({} if counted is None else cost(counted))


BEFORE_THE_HOLD: dict[str, int] = {
    "no key": 401,
    "a key no row has": 401,
    "a plan that allows no keys": 403,
    "a body of the wrong form": 400,
    "a member refused by name": 400,
    "a model nobody offers": 404,
    "its pace": 429,
    "its number under way": 429,
    "none ready": 503,
    "reasoning asked of a model that can't": 400,
    "tools offered to a model that can't call them": 400,
    "a refusal for now": 429,
    "Valkey away at its place": 503,
    "the usage counters away": 503,
}
"""Each way a request is refused before its account's credits are held, or as they would
have been, by its status: none of them says anything of the account's usage."""


@pytest.mark.parametrize("case", BEFORE_THE_HOLD)
async def test_nothing_refused_before_the_hold_says_anything_of_the_usage(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """With both windows in the plan, and a pace where the case needs one: the refusal
    says no `x-usage-` header, and no read of the windows is made for it. It names its
    request all the same, a refusal before its key is looked at too: in one line of
    `x-request-id`, by the id the app made next as it came in, and no `request-id`
    (ADR 0050)."""
    hold = asyncio.Event()
    script: list[Any] = [TextDelta("Fine."), DONE]
    kind: dict[str, Any] = {}
    more: dict[str, Any] = {}
    pace = None
    body = asked()
    headers: dict[str, str] | None = None
    match case:
        case "its pace":
            pace = 1
        case "its number under way":
            script = [hold, TextDelta("Fine."), DONE]
            more = {"key_answers_at_once": 1}
        case "none ready":
            kind = {"state": "unreachable"}
        case "reasoning asked of a model that can't":
            kind = {"thinking": False}
            body = asked(reasoning_effort="low")
        case "tools offered to a model that can't call them":
            kind = {"tools": False}
            body = asked(tools=[WEATHER])
        case "a body of the wrong form":
            body = asked(messages=[])
        case "a member refused by name":
            body = asked(n=2)
        case "a model nobody offers":
            body = asked(model="zeppelin")
        case "Valkey away at its place":
            more = {"key_answers_at_once": 4}
    model = lineup.add("standard", *script, **kind)
    catalog = lineup.catalog()
    if case == "a refusal for now":
        catalog.get("standard").own_wait.told(clock.now + timedelta(seconds=49))
    opened = await opened_past_a_second(
        gateway, catalog, clock, metered(gateway, catalog, pace, **more)
    )
    match case:
        case "no key":
            headers = {}
        case "a key no row has":
            headers = bearer(never_made())
        case "a plan that allows no keys":
            await opened.put_on(None)  # the accounts' plan, `member`
        case "Valkey away at its place":
            monkeypatch.setattr(AtOnce, "take", unanswered(AtOnceUnavailableError))
        case "the usage counters away":
            monkeypatch.setattr(UsageLimits, "reserve", unanswered(UsageUnavailableError))
    under_way = None
    if case == "its number under way":
        under_way = opened.asking()
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    elif case == "its pace":
        assert (await opened.ask()).status_code == 200
    reads = Reads(monkeypatch)
    request_id = server_ids.number(len(server_ids.made) + 1)

    try:
        response = await asyncio.wait_for(
            opened.program.post(
                COMPLETIONS,
                json=body,
                headers=bearer(opened.key.text) if headers is None else headers,
            ),
            PATIENCE_S,
        )
    finally:
        hold.set()
    if under_way is not None:
        assert (await asyncio.wait_for(under_way, PATIENCE_S)).status_code == 200

    assert response.status_code == BEFORE_THE_HOLD[case], response.text
    assert usage_said(response) == {}
    assert response.headers.get_list("x-request-id") == [str(request_id)]
    assert "request-id" not in response.headers
    if under_way is None:
        assert reads.made == 0


async def test_the_gateways_other_routes_and_get_api_key_say_nothing_of_the_usage(
    gateway: Gateway, lineup: Any, clock: Any
) -> None:
    """A count of a request's tokens, the list of models, a model, and the key's own
    read: they cost nothing, and hold nothing."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await opened_past_a_second(gateway, lineup.catalog(), clock)
    assert (await opened.ask()).status_code == 200
    with_the_key = bearer(opened.key.text)

    counted = await opened.program.post(
        f"{MESSAGES}/count_tokens", json=message(), headers=with_the_key
    )
    read = [
        await opened.program.get(path, headers=with_the_key)
        for path in ("/v1/models", "/v1/models/standard", "/api/key")
    ]

    for response in (counted, *read):
        assert response.status_code == 200, response.text
        assert usage_said(response) == {}, response.url


# --- What the read holds, and when none is made ---------------------------------------


async def test_no_database_connection_is_held_while_the_windows_are_read(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    monkeypatch: pytest.MonkeyPatch,
    resources_opened: list[Resources],  # noqa: F811 - the fixture imported above
) -> None:
    """For a stream, held after its first piece, so that nothing of its record is being
    written meanwhile; a whole answer, which uses most of the session; and the usage
    limit's refusal of the next request: in either app, the browser's and the program's,
    no connection is out of its pool while the read is made. The request's session was
    committed before its model was asked."""
    hold = asyncio.Event()
    slow = lineup.add("standard", TextDelta("Half "), hold, TextDelta("an answer."), DONE)
    lineup.add(
        "dear",
        TextDelta("Fine."),
        Finish(FinishReason.STOP, Usage(input_tokens=1_200, output_tokens=30)),
    )
    opened = await opened_past_a_second(gateway, lineup.catalog(), clock)
    reads = Reads(monkeypatch, resources_opened)

    asking = opened.asking(asked(stream=True))
    try:
        await asyncio.wait_for(slow.waiting.wait(), PATIENCE_S)
        await asyncio.wait_for(reads.done.wait(), PATIENCE_S)
    finally:
        hold.set()
    streamed = await asyncio.wait_for(asking, PATIENCE_S)
    whole = await opened.ask(asked(model="dear"))
    refused = await opened.ask(asked(model="dear"))

    assert [response.status_code for response in (streamed, whole, refused)] == [200, 200, 429]
    assert reads.connections == [[0, 0]] * 3


async def test_a_program_that_hangs_up_is_answered_the_499_with_nothing_read_for_it(
    bare: Any,  # noqa: F811 - the fixture imported above
    gateway: Gateway,
    lineup: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nobody reads it: no read of the windows is made, and it says nothing of them."""
    never = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half an answer"), never, TextDelta("."), DONE)
    catalog = lineup.catalog()
    served: Bare = await bare(catalog, metered(gateway, catalog))
    reads = Reads(monkeypatch)
    sent: list[Any] = []
    hangs_up = asyncio.Event()
    read = False

    async def receive() -> Any:
        nonlocal read
        if not read:
            read = True
            return {
                "type": "http.request",
                "body": json.dumps(asked()).encode(),
                "more_body": False,
            }
        await hangs_up.wait()
        return {"type": "http.disconnect"}

    async def send(sending: Any) -> None:
        sent.append(sending)

    asking = asyncio.create_task(served.app(served.scope(), receive, send))
    await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    hangs_up.set()
    await asyncio.wait_for(asking, PATIENCE_S)
    await asyncio.wait_for(model.closed.wait(), PATIENCE_S)

    [started] = [m for m in sent if m["type"] == "http.response.start"]
    assert started["status"] == 499
    assert bodies(sent) == ""
    assert [name for name, _ in started["headers"] if name.startswith(b"x-usage-")] == []
    assert reads.made == 0
