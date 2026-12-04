"""The developer gateway's messages' paths over HTTP (ADR 0043): `/v1/messages` and every
path below it answer their errors in the form Anthropic's Messages API has, whoever
raised them, where the rest of `/v1/` answers in OpenAI's and everything else a problem
document; and `POST /v1/messages/count_tokens` says how many tokens a request's messages
and instructions are, by Actio's own guess, from the catalog alone, and costs nothing.
What Anthropic's own SDK makes of them is `test_messages_sdk.py`'s, and the rest of the
gateway `test_gateway_api.py`'s.

The models are scripted (`lineup`), and none is asked. The app reads the time from the
test's `clock`, which only the test moves. Every wait has a time limit. The few helpers
here are this file's own, as `test_gateway_pace_api.py` writes its own.

No key is written in this file: each is made when the test runs, through the routes,
or drawn as a key is, for one that no row has."""

import asyncio
import logging
import secrets
import string
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from actio.api import anthropic_format, problems
from actio.api.anthropic_format import AnthropicCountTokensRequest
from actio.api.problems import Problem
from actio.catalog import Catalog
from actio.core.settings import Settings
from actio.identity import accounts
from actio.usage.models import UsageEntry
from actio.usage.plans import Plans
from actio_llm import (
    Assistant,
    Finish,
    FinishReason,
    Message,
    System,
    TextDelta,
    Usage,
    User,
    prompt_tokens,
)

pytestmark = pytest.mark.anyio

JSON = "application/json"
PROBLEM = "application/problem+json"
COUNT = "/v1/messages/count_tokens"
COMPLETIONS = "/v1/chat/completions"
PATIENCE_S = 5.0
"""How long a test waits for the app to get somewhere. It takes milliseconds; this only
keeps a broken app from hanging the test run."""
DONE = Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=5))
"""An answer's last event, with its provider's count: 17 tokens in all."""
DENIZ = {"email": "deniz@example.com", "password": "a long password"}

NO_KEY = (
    "This needs an API key, sent as Authorization: Bearer followed by the key, or in"
    " x-api-key. An account makes one with POST /api/keys."
)
UNKNOWN = "This API key isn't known: it may be mistyped, or revoked."
TWO_KEYS = (
    "This request carries two different API keys, one in Authorization and one in"
    " x-api-key. Send one of them."
)
NO_SUCH_MODEL = "No model is called that. GET /v1/models lists them."
NOT_CAUGHT = "Something went wrong on the server. Its log says what happened."
"""What a mistake of the API's own is answered with, an exception nobody caught."""
WRONG_FORM = "The request doesn't have the expected form"

TOOLS = "`tools`: The tokens of tools aren't counted here: leave `tools` out, or send it empty."
NOT_TEXT = (
    "Only text is taken in a message here: send its `content` as a string, or as a list of"
    " blocks of type `text`."
)
NOT_TEXT_IN_SYSTEM = (
    "Only text is taken in the instructions here: send `system` as a string, or as a list"
    " of blocks of type `text`."
)
ROLE = (
    "A message's role here is `user` or `assistant`: send the instructions as `system`,"
    " beside `messages`."
)

TYPES = {
    400: "invalid_request_error",
    401: "authentication_error",
    403: "permission_error",
    404: "not_found_error",
    409: "invalid_request_error",
    413: "request_too_large",
    422: "invalid_request_error",
    429: "rate_limit_error",
    500: "api_error",
    502: "api_error",
    503: "overloaded_error",
    504: "timeout_error",
    529: "overloaded_error",
}
"""An error's `type` by its status, as Anthropic's form says it here."""


def anthropics(message: str, kind: str) -> Any:
    """Anthropic's error, as a program reads it: its kind and its words, and nothing
    else."""
    return {"type": "error", "error": {"type": kind, "message": message}}


def openais(message: str, *, kind: str, code: str | None, param: str | None = None) -> Any:
    """OpenAI's error, as a program reads it: always the four members."""
    return {"error": {"message": message, "type": kind, "param": param, "code": code}}


def user(content: Any) -> dict[str, Any]:
    return {"role": "user", "content": content}


def assistant(content: Any) -> dict[str, Any]:
    return {"role": "assistant", "content": content}


def text(words: str, **more: Any) -> dict[str, Any]:
    """A block of text, with `more` members."""
    return {"type": "text", "text": words, **more}


def counting(*messages: Any, model: str = "standard", **more: Any) -> dict[str, Any]:
    """A request for the count of `messages`' tokens, with `more` members."""
    return {"model": model, "messages": list(messages), **more}


def counted(*messages: Message) -> Any:
    """What a count of a request that stands for these neutral messages answers: Actio's
    guess at them, as a chat completion's is made."""
    return {"input_tokens": prompt_tokens(messages)}


QUESTION = user("Name a bike part.")
"""One question, as a program asks it."""


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def never_made() -> str:
    """A text of a key's form that no key has: drawn now, as a key is."""
    drawn = string.ascii_letters + string.digits

    def run(length: int) -> str:
        return "".join(secrets.choice(drawn) for _ in range(length))

    return f"act_{run(8)}_{run(43)}"


def developer(**more: Any) -> dict[str, Any]:
    """The plan `dev`, as a plans file states it, beside the tests' two, `guest` and
    `member`, which allow no keys: two keys at once, and `more`."""
    return {"title": "Developer", "api_keys": 2} | more


@dataclass(frozen=True)
class Opened:
    """An account on `dev`, logged in in `browser`, which has made `key`, and a program
    with no cookie."""

    browser: httpx.AsyncClient
    program: httpx.AsyncClient
    key: str

    async def count(self, body: Any, *, headers: dict[str, str] | None = None) -> httpx.Response:
        """Ask for the count of a request's tokens, with the key and `headers`."""
        return await asyncio.wait_for(
            self.program.post(COUNT, json=body, headers=bearer(self.key) | (headers or {})),
            PATIENCE_S,
        )

    def asking(self, body: Any = None) -> asyncio.Task[httpx.Response]:
        """Ask for a chat completion of one question with the key, and go on without
        waiting."""
        sent = body or {"model": "standard", "messages": [QUESTION]}
        return asyncio.create_task(
            self.program.post(COMPLETIONS, json=sent, headers=bearer(self.key))
        )

    async def session(self) -> tuple[int, int]:
        """What the account has used of its session, and has held, as `GET /api/usage`
        says it to its browser."""
        response = await self.browser.get("/api/usage")
        assert response.status_code == 200, response.text
        [window] = [w for w in response.json()["windows"] if w["name"] == "session"]
        return window["used"], window["reserved"]


class Gateway:
    """Apps on this test's database, its clock and its plans: an account signs up in a
    browser and makes a key there, and a program carries it, with no cookie."""

    def __init__(
        self, start_app: Any, settings: Settings, plans_with: Any, db: AsyncSession
    ) -> None:
        self.start_app = start_app
        self.settings = settings
        self.plans_with = plans_with
        self.db = db

    def plans(self, catalog: Catalog, **more: Any) -> Plans:
        """Plans that price the models of `catalog`, a credit a token, with `dev` and its
        `more`, as a plans file states them."""
        plans: Plans = self.plans_with(
            plans={"dev": developer(**more)}, models=[offered.name for offered in catalog]
        )
        return plans

    async def opened(self, catalog: Catalog, *, plans: Plans | None = None) -> Opened:
        """An account, signed up, on `dev`, with a key it made; and a program."""
        plans = plans or self.plans(catalog)
        browser: httpx.AsyncClient = await self.start_app(
            self.settings, catalog=catalog, plans=plans
        )
        signed_up = await browser.post("/api/account", json=DENIZ)
        assert signed_up.status_code == 201, signed_up.text
        await self.put_on("dev")
        made = await browser.post(
            "/api/keys", json={"name": "Script", "password": DENIZ["password"]}
        )
        assert made.status_code == 201, made.text
        program: httpx.AsyncClient = await self.start_app(
            self.settings, catalog=catalog, plans=plans
        )
        return Opened(browser, program, made.json()["key"])

    async def put_on(self, plan: str | None) -> None:
        """Put the account on `plan` of its own, as `actio plan` does, or with `None`
        take its own plan away."""
        await accounts.put_on_plan(self.db, email=DENIZ["email"], plan=plan)
        await self.db.commit()


@pytest.fixture
def gateway(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> Gateway:
    assert migrated == settings.database_url.get_secret_value()
    return Gateway(start_app, settings, plans_with, db)


async def rows(db: AsyncSession) -> int:
    counted = await db.scalar(select(func.count()).select_from(UsageEntry)) or 0
    await db.commit()
    return counted


# --- The count ------------------------------------------------------------------------


COUNTS: dict[str, tuple[dict[str, Any], list[Message]]] = {
    "a string's content": (counting(QUESTION), [User("Name a bike part.")]),
    "a list of text blocks": (
        counting(user([text("Name a bike part."), text("One with teeth, please.")])),
        [User("Name a bike part.\nOne with teeth, please.")],
    ),
    "the instructions as a string": (
        counting(QUESTION, system="Answer in one word."),
        [System("Answer in one word."), User("Name a bike part.")],
    ),
    "the instructions as blocks": (
        counting(QUESTION, system=[text("Answer in one word."), text("Use metric units.")]),
        [System("Answer in one word.\nUse metric units."), User("Name a bike part.")],
    ),
    "an earlier answer": (
        counting(QUESTION, assistant("A chain."), user("And another?")),
        [User("Name a bike part."), Assistant("A chain."), User("And another?")],
    ),
    "several messages, an answer of blocks among them": (
        counting(
            user("Plan a ride for Velora Cycles' club, 40 km along the river."),
            assistant([text("Start at the old mill at 09:00."), text("Stop at km 20.")]),
            user("Make it 55 km."),
            assistant("Add the loop past the bridge: 15 km more."),
            user("Thanks!"),
            system="You plan rides.",
        ),
        [
            System("You plan rides."),
            User("Plan a ride for Velora Cycles' club, 40 km along the river."),
            Assistant("Start at the old mill at 09:00.\nStop at km 20."),
            User("Make it 55 km."),
            Assistant("Add the loop past the bridge: 15 km more."),
            User("Thanks!"),
        ],
    ),
}


@pytest.mark.parametrize("case", COUNTS)
async def test_a_count_is_the_guess_at_the_neutral_messages_the_request_stands_for(
    gateway: Gateway, lineup: Any, case: str
) -> None:
    """Made by the very function a chat completion's guess is made by, of the messages
    as the model would be sent them: the instructions first, then each message in its
    order, a list's texts joined, and nothing added."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())
    sent, stands_for = COUNTS[case]

    response = await opened.count(sent)

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == JSON
    assert response.json() == counted(*stands_for)


@pytest.mark.parametrize("case", COUNTS)
def test_a_requests_neutral_messages_have_their_roles_and_their_order(case: str) -> None:
    """The guess counts a message the same whatever its role and wherever it stands, and
    a line break as nothing: so the count alone holds neither a message's role, nor the
    order, nor what a list's texts are joined by. A later request's models are sent
    these very messages."""
    sent, stands_for = COUNTS[case]
    request = AnthropicCountTokensRequest.model_validate(sent)

    assert anthropic_format.refused(request) is None
    assert anthropic_format.messages_of(request) == stands_for


@pytest.mark.parametrize(
    "system",
    ["", [], None, " \n\t", [text(""), text("")], [text(" "), text("\n")]],
    ids=["empty", "no blocks", "null", "blank", "two empty blocks", "blank blocks"],
)
async def test_instructions_that_hold_no_text_add_no_message(
    gateway: Gateway, lineup: Any, system: Any
) -> None:
    """As instructions left out: an empty message would be counted as a message, whose
    template's tokens are more than none. Two empty blocks are joined to a line break,
    which is no instruction either."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())

    left_out = await opened.count(counting(QUESTION))
    empty = await opened.count(counting(QUESTION, system=system))

    assert left_out.json() == counted(User("Name a bike part."))
    assert empty.json() == left_out.json()
    assert prompt_tokens([System(""), User("Name a bike part.")]) > left_out.json()["input_tokens"]


THOUGHT = "Let me weigh a chain against a belt, at length, before I answer. " * 8
"""What an earlier answer's model thought: long enough to count for many tokens, were it
counted."""

PASSED_OVER: dict[str, tuple[dict[str, Any], dict[str, str]]] = {
    "a thought in an earlier answer": (
        counting(
            QUESTION,
            assistant(
                [
                    {"type": "thinking", "thinking": THOUGHT, "signature": "c2ln", "text": THOUGHT},
                    text("A chain."),
                ]
            ),
            user("And another?"),
        ),
        {},
    ),
    "a thought hidden from view in an earlier answer": (
        counting(
            QUESTION,
            assistant(
                [{"type": "redacted_thinking", "data": THOUGHT, "text": THOUGHT}, text("A chain.")]
            ),
            user("And another?"),
        ),
        {},
    ),
    "a block's other members": (
        counting(
            QUESTION,
            assistant([text("A chain.", cache_control={"type": "ephemeral"}, citations=[THOUGHT])]),
            user("And another?"),
        ),
        {},
    ),
    "the request's other members": (
        counting(
            QUESTION,
            assistant("A chain."),
            user("And another?"),
            thinking={"type": "enabled", "budget_tokens": 2048},
            tool_choice={"type": "any"},
            metadata={"user_id": THOUGHT},
            output_config={"effort": "high"},
            tools=[],
            mcp_servers=[{"name": THOUGHT}],
        ),
        {},
    ),
    "the headers of Anthropic's API": (
        counting(QUESTION, assistant("A chain."), user("And another?")),
        {"anthropic-version": "1999-12-31", "anthropic-beta": "every-feature-there-is"},
    ),
}


@pytest.mark.parametrize("case", PASSED_OVER)
async def test_what_a_model_thought_and_what_is_passed_over_change_the_count_by_nothing(
    gateway: Gateway, lineup: Any, case: str
) -> None:
    """Whatever it says: a thought, as its own member or as text, is never read, and a
    member or a header nobody asked for here is never refused."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())
    sent, headers = PASSED_OVER[case]

    response = await opened.count(sent, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json() == counted(
        User("Name a bike part."), Assistant("A chain."), User("And another?")
    )


A_PICTURE = {
    "type": "image",
    "source": {"type": "base64", "media_type": "image/png", "data": "PNG"},
}

REFUSED: dict[str, tuple[dict[str, Any], str]] = {
    "tools": (
        counting(QUESTION, tools=[{"name": "get_weather", "input_schema": {"type": "object"}}]),
        TOOLS,
    ),
    "an image in a message": (
        counting(user([text("What is this part?"), A_PICTURE])),
        f"`messages[0].content[1].type`: {NOT_TEXT}",
    ),
    "a document in a message": (
        counting(
            QUESTION,
            assistant("A chain."),
            user([{"type": "document", "source": {"type": "text", "data": "MARKER"}}]),
        ),
        f"`messages[2].content[0].type`: {NOT_TEXT}",
    ),
    "a call of a tool in an earlier answer": (
        counting(
            QUESTION,
            assistant(
                [
                    text("Let me look."),
                    {"type": "tool_use", "id": "toolu_1", "name": "find", "input": {}},
                ]
            ),
        ),
        f"`messages[1].content[1].type`: {NOT_TEXT}",
    ),
    "a tool's result": (
        counting(user([{"type": "tool_result", "tool_use_id": "toolu_1", "content": "MARKER"}])),
        f"`messages[0].content[0].type`: {NOT_TEXT}",
    ),
    "a block of a kind nobody knows": (
        counting(user([{"type": "MARKER", "text": "MARKER"}])),
        f"`messages[0].content[0].type`: {NOT_TEXT}",
    ),
    "a thought in a question, which no model wrote": (
        counting(user([{"type": "thinking", "thinking": "MARKER", "signature": "c2ln"}])),
        f"`messages[0].content[0].type`: {NOT_TEXT}",
    ),
    "an image in the instructions": (
        counting(QUESTION, system=[text("Answer in one word."), A_PICTURE]),
        f"`system[1].type`: {NOT_TEXT_IN_SYSTEM}",
    ),
    "a thought in the instructions": (
        counting(QUESTION, system=[{"type": "thinking", "thinking": "MARKER"}]),
        f"`system[0].type`: {NOT_TEXT_IN_SYSTEM}",
    ),
    "the instructions as a message": (
        counting(QUESTION, {"role": "system", "content": "MARKER"}),
        f"`messages[1].role`: {ROLE}",
    ),
    "a role nobody knows": (
        counting({"role": "MARKER", "content": "Name a bike part."}),
        f"`messages[0].role`: {ROLE}",
    ),
}


@pytest.mark.parametrize("case", REFUSED)
async def test_what_is_refused_by_name_is_a_400_that_says_where_and_what_is_taken_instead(
    gateway: Gateway, lineup: Any, case: str
) -> None:
    """In Anthropic's form, which has no member of its own for the place: its words say
    it, as the request wrote it. Never what was sent."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())
    sent, said = REFUSED[case]

    response = await opened.count(sent)

    assert response.status_code == 400
    assert response.headers["content-type"] == JSON
    assert response.json() == anthropics(said, "invalid_request_error")
    assert "MARKER" not in response.text


WRONG_FORMS: dict[str, tuple[Any, str]] = {
    "no messages": ({"model": "standard", "MARKER": 1}, "`messages`: Field required."),
    "no message": (
        counting(),
        "`messages`: List should have at least 1 item after validation, not 0.",
    ),
    "a content that is a number": (
        counting(user(98765)),
        "`messages[0].content`: Input should be a string, or a list of blocks.",
    ),
    "instructions that are a number": (
        counting(QUESTION, system=98765),
        "`system`: Input should be a string, or a list of blocks.",
    ),
    "a block without its type": (
        counting(user([{"text": "MARKER"}])),
        "`messages[0].content[0].type`: Field required.",
    ),
    "a block of text without its text": (
        counting(user([{"type": "text", "cache_control": "MARKER"}])),
        "`messages[0].content[0]`: A block of type `text` needs its `text`.",
    ),
    "tools that aren't a list": (
        counting(QUESTION, tools="MARKER"),
        "`tools`: Input should be a valid list.",
    ),
    "JSON that is no object": (
        ["MARKER"],
        "its body: Input should be a valid dictionary or object to extract fields from.",
    ),
}


@pytest.mark.parametrize("case", WRONG_FORMS)
async def test_a_body_of_the_wrong_form_is_a_400_that_names_the_place_and_never_what_was_sent(
    gateway: Gateway, lineup: Any, case: str
) -> None:
    """In the words a chat completion's refusal has, which name the first thing wrong,
    in Anthropic's form: never the 422 the API's own routes answer."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())
    sent, said = WRONG_FORMS[case]

    response = await opened.count(sent)

    assert response.status_code == 400
    assert response.headers["content-type"] == JSON
    assert response.json() == anthropics(f"{WRONG_FORM}: {said}", "invalid_request_error")
    assert "MARKER" not in response.text
    assert "98765" not in response.text


async def test_a_body_that_is_no_json_is_a_400_that_never_repeats_it(
    gateway: Gateway, lineup: Any
) -> None:
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())

    response = await opened.program.post(
        COUNT,
        content=b'{"model": "MARKER',
        headers=bearer(opened.key) | {"Content-Type": JSON},
    )

    assert response.status_code == 400
    assert response.json() == anthropics(
        f"{WRONG_FORM}: its body: JSON decode error.", "invalid_request_error"
    )
    assert "MARKER" not in response.text


async def test_the_key_is_looked_at_before_the_bodys_form(gateway: Gateway, lineup: Any) -> None:
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())

    response = await opened.program.post(COUNT, json=counting(user(98765)))

    assert response.status_code == 401
    assert response.json() == anthropics(NO_KEY, "authentication_error")


@pytest.mark.parametrize("asked", ["", "zeppelin", "scripted-standard", "openai/gpt-oss-20b"])
async def test_a_model_nobody_offers_is_a_404_that_doesnt_repeat_its_name(
    gateway: Gateway, lineup: Any, asked: str
) -> None:
    """By its name as it is: no name at all is no model, never the default one, and a
    model's name on its server is none of the file's."""
    lineup.add("standard")
    lineup.add("local")
    opened = await gateway.opened(lineup.catalog())

    response = await opened.count(counting(QUESTION, model=asked))
    another = await opened.count(counting(QUESTION, model="local"))

    assert response.status_code == 404
    assert response.headers["content-type"] == JSON
    assert response.json() == anthropics(NO_SUCH_MODEL, "not_found_error")
    if asked:
        assert asked not in response.text
    assert another.status_code == 200
    assert another.json() == counted(User("Name a bike part."))


async def test_a_successful_count_says_that_nothing_may_keep_it(
    gateway: Gateway, lineup: Any
) -> None:
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())

    response = await opened.count(counting(QUESTION))

    assert response.status_code == 200
    assert response.headers.get_list("cache-control") == ["no-store"]


# --- Nothing is asked, waited for or counted -------------------------------------------


async def test_no_models_server_is_asked_and_one_that_isnt_ready_is_counted_all_the_same(
    gateway: Gateway, lineup: Any, asks_ended: Any
) -> None:
    """The catalog alone: neither the model's server nor its status. And a chat
    completion asked of the same model after it, which asks, leaves its trace where the
    count left none."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    lineup.add("away", state="unreachable")
    opened = await gateway.opened(lineup.catalog())

    responses = [
        await opened.count(counting(QUESTION, model=name)) for name in ("standard", "away")
    ]
    await asks_ended()
    asked_after_the_counts = list(lineup.asked)
    answered = await asyncio.wait_for(opened.asking(), PATIENCE_S)

    assert [response.status_code for response in responses] == [200, 200]
    assert asked_after_the_counts == []
    assert answered.status_code == 200
    assert lineup.asked == ["standard"]
    assert len(model.requests) == 1


async def test_a_count_takes_nothing_of_the_keys_pace(gateway: Gateway, lineup: Any) -> None:
    """Two counts in a row with a pace of one a minute; and the pace is there, as the two
    chat completions after them show: the first answered, the second refused."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, key_requests_a_minute=1))

    counts = [await opened.count(counting(QUESTION)) for _ in range(2)]
    first = await asyncio.wait_for(opened.asking(), PATIENCE_S)
    second = await asyncio.wait_for(opened.asking(), PATIENCE_S)

    assert [response.status_code for response in counts] == [200, 200]
    assert first.status_code == 200
    assert second.status_code == 429


async def test_a_count_takes_no_place_among_what_the_key_has_under_way(
    gateway: Gateway, lineup: Any
) -> None:
    """With one at once and a chat completion under way, a count is answered, where one
    more chat completion is refused."""
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, key_answers_at_once=1))

    under_way = opened.asking()
    try:
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        count = await opened.count(counting(QUESTION))
        one_more = await asyncio.wait_for(opened.asking(), PATIENCE_S)
    finally:
        hold.set()
    answered = await asyncio.wait_for(under_way, PATIENCE_S)

    assert count.status_code == 200
    assert one_more.status_code == 429
    assert answered.status_code == 200


async def test_a_count_holds_no_credits_writes_no_row_and_says_nothing_in_the_log(
    gateway: Gateway, lineup: Any, db: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """And a chat completion after it, which does all three, shows that each is
    looked at where it would be."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    plans = gateway.plans(catalog, session_credits=100_000, week_credits=1_000_000)
    opened = await gateway.opened(catalog, plans=plans)

    with caplog.at_level(logging.DEBUG, logger="actio"):
        response = await opened.count(counting(QUESTION, system="Answer in one word."))
    said = [record.getMessage() for record in caplog.records if record.name.startswith("actio")]
    after_the_count = (await opened.session(), await rows(db))
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="actio"):
        answered = await asyncio.wait_for(opened.asking(), PATIENCE_S)

    assert response.status_code == 200
    assert said == []
    assert after_the_count == ((0, 0), 0)
    assert answered.status_code == 200
    assert await opened.session() == (17, 0)
    assert await rows(db) == 1
    assert [r for r in caplog.records if r.name.startswith("actio")] != []


async def test_a_count_is_answered_at_a_usage_limit_where_a_chat_completion_is_refused(
    gateway: Gateway, lineup: Any
) -> None:
    """A plan of one credit a session, fewer than any request holds: a count that held
    credits for a moment, and gave them back before it answered, would be refused there,
    which the look at the usage after it can't see."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    plans = gateway.plans(catalog, session_credits=1, week_credits=1)
    opened = await gateway.opened(catalog, plans=plans)

    count = await opened.count(counting(QUESTION))
    refused = await asyncio.wait_for(opened.asking(), PATIENCE_S)

    assert count.status_code == 200
    assert count.json() == counted(User("Name a bike part."))
    assert refused.status_code == 429
    assert refused.json()["error"]["code"] == "insufficient_quota"


# --- Errors ---------------------------------------------------------------------------


async def test_a_request_without_a_key_that_works_is_refused_in_anthropics_form(
    gateway: Gateway, lineup: Any
) -> None:
    """In the words `GET /api/key` says, with `WWW-Authenticate`, and never the key sent;
    and no id of the request, made up or not."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())
    unknown = never_made()
    sent = {
        "no key": ({}, NO_KEY),
        "a key no row has": (bearer(unknown), UNKNOWN),
        "two different keys": (bearer(opened.key) | {"x-api-key": unknown}, TWO_KEYS),
    }

    for why, (headers, said) in sent.items():
        response = await opened.program.post(COUNT, json=counting(QUESTION), headers=headers)

        assert response.status_code == 401, why
        assert response.headers["content-type"] == JSON, why
        assert response.headers["www-authenticate"] == "Bearer", why
        assert "request-id" not in response.headers, why
        assert response.json() == anthropics(said, "authentication_error"), why
        for key in (unknown, opened.key):
            assert key[12:] not in response.text, why


async def test_a_key_in_x_api_key_counts_as_one_sent_as_a_bearer(
    gateway: Gateway, lineup: Any
) -> None:
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())

    in_x_api_key = await opened.program.post(
        COUNT, json=counting(QUESTION), headers={"x-api-key": opened.key}
    )

    assert in_x_api_key.status_code == 200
    assert in_x_api_key.json() == counted(User("Name a bike part."))


async def test_a_key_whose_accounts_plan_allows_none_is_refused_in_anthropics_form(
    gateway: Gateway, lineup: Any
) -> None:
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())
    await gateway.put_on(None)  # the accounts' plan, `member`

    response = await opened.count(counting(QUESTION))

    assert response.status_code == 403
    assert response.headers["content-type"] == JSON
    assert "www-authenticate" not in response.headers
    assert response.json() == anthropics(
        'Your plan, "Member", allows no API keys.', "permission_error"
    )


async def test_the_frameworks_own_404_and_405_below_the_messages_are_anthropics(
    gateway: Gateway, lineup: Any
) -> None:
    """Asked with no key: a path no route has, and a method the count doesn't take, are
    answered before any key is looked at, in the form of their path."""
    lineup.add("standard")
    opened = await gateway.opened(lineup.catalog())

    nowhere = await opened.program.post("/v1/messages/nothing/here", json=counting(QUESTION))
    read = await opened.program.get(COUNT)

    assert nowhere.status_code == 404
    assert nowhere.headers["content-type"] == JSON
    assert nowhere.json() == anthropics("Not Found", "not_found_error")
    assert read.status_code == 405
    assert read.headers["allow"] == "POST"
    assert read.headers["content-type"] == JSON
    assert read.json() == anthropics("Method Not Allowed", "invalid_request_error")


class ToysOwnMistakeError(Exception):
    """A mistake of the toy's own: no `Problem`, and nothing catches it."""


MISTAKE = "a word someone wrote: Velora"
"""The text of the toy's own mistake: the text of an exception may quote what people
wrote."""


@pytest.fixture
def toy_app() -> FastAPI:
    """A tiny app with the error formats installed, to raise each kind of error on
    demand, on the messages' paths, on the rest of the gateway and beside it."""
    app = FastAPI()
    problems.install(app)

    @app.get("/v1/messages/raised/{status}")
    async def raised(status: int) -> None:
        raise Problem(
            status, "Something happened.", code="its_own", param="its_param", window="session"
        )

    @app.get("/v1/messages/too-fast")
    async def too_fast() -> None:
        raise Problem(
            429,
            "Too fast.",
            headers={"Retry-After": "7", "x-should-retry": "false"},
            code="slow_down",
            param="speed",
            retry_after=7,
        )

    async def in_the_way() -> None:
        raise Problem(409, "In the way.", code="its_own", param="its_param", turn_id="t1")

    for path in ("/v1/messages", "/v1/x", "/api/x"):
        app.add_api_route(path, in_the_way)

    @app.get("/v1/messages/mistake")
    async def a_mistake() -> None:
        raise ToysOwnMistakeError(MISTAKE)

    return app


@pytest.fixture
async def toy(toy_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """A client of the toy that raises a mistake of the app's own into the test."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=toy_app), base_url="http://toy"
    ) as client:
        yield client


@pytest.fixture
async def toy_as_served(toy_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """A client of the toy that lets a mistake of the app's own out as the response a
    program would get from a server, instead of raising it into the test."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=toy_app, raise_app_exceptions=False),
        base_url="http://toy",
    ) as client:
        yield client


@pytest.mark.parametrize("status", TYPES)
async def test_an_errors_type_goes_by_its_status_and_its_code_param_and_extras_never_show(
    toy: httpx.AsyncClient, status: int
) -> None:
    response = await toy.get(f"/v1/messages/raised/{status}")

    assert response.status_code == status
    assert response.headers["content-type"] == JSON
    assert response.json() == anthropics("Something happened.", TYPES[status])


async def test_a_problems_headers_go_out_in_anthropics_form_too(toy: httpx.AsyncClient) -> None:
    response = await toy.get("/v1/messages/too-fast")

    assert response.status_code == 429
    assert response.headers["retry-after"] == "7"
    assert response.headers["x-should-retry"] == "false"
    assert response.json() == anthropics("Too fast.", "rate_limit_error")


async def test_a_mistake_nobody_caught_is_a_500_in_anthropics_form_that_says_nothing_of_it(
    toy: httpx.AsyncClient, toy_as_served: httpx.AsyncClient
) -> None:
    """In the API's own words, for people, and nothing may keep it: neither the
    exception's text nor its kind, in the body or a header. And the exception still
    leaves the app after the response, for the server to log with its trace."""
    response = await toy_as_served.get("/v1/messages/mistake")

    assert response.status_code == 500
    assert response.headers["content-type"] == JSON
    assert response.headers.get_list("cache-control") == ["no-store"]
    assert response.json() == anthropics(NOT_CAUGHT, "api_error")
    for kept_out in (MISTAKE, ToysOwnMistakeError.__name__):
        assert kept_out not in response.text
        assert [value for value in response.headers.values() if kept_out in value] == []
    with pytest.raises(ToysOwnMistakeError, match=MISTAKE):
        await toy.get("/v1/messages/mistake")


async def test_the_same_problem_leaves_in_the_form_of_each_paths_surface(
    toy: httpx.AsyncClient,
) -> None:
    """Anthropic's on the messages' paths, `/v1/messages` itself among them, its words
    alone; OpenAI's on the rest of the gateway, with its code and its param; and a
    problem document beside it, with its extra members."""
    messages = await toy.get("/v1/messages")
    gateway = await toy.get("/v1/x")
    beside = await toy.get("/api/x")

    assert [r.status_code for r in (messages, gateway, beside)] == [409, 409, 409]
    assert messages.headers["content-type"] == JSON
    assert messages.json() == anthropics("In the way.", "invalid_request_error")
    assert gateway.headers["content-type"] == JSON
    assert gateway.json() == openais(
        "In the way.", kind="invalid_request_error", code="its_own", param="its_param"
    )
    assert beside.headers["content-type"] == PROBLEM
    assert beside.json() == {
        "type": "about:blank",
        "title": "Conflict",
        "status": 409,
        "detail": "In the way.",
        "turn_id": "t1",
    }


@pytest.mark.parametrize(
    ("path", "form"),
    [
        ("/v1/messages", "anthropic"),
        ("/v1/messages/", "anthropic"),
        ("/v1/messages/count_tokens", "anthropic"),
        ("/v1/messages/count_tokens/x", "anthropic"),
        ("/v1/messagesx", "openai"),
        ("/v1/messages_x/count_tokens", "openai"),
        ("/v1/Messages/count_tokens", "openai"),
        ("/v1//messages", "openai"),
        ("/v1/models", "openai"),
        ("/v1/chat/completions", "openai"),
        ("/v1/", "openai"),
        ("/api/x", "problem"),
        ("/v10/messages", "problem"),
        ("/messages", "problem"),
        ("/v1", "problem"),
        ("//v1/messages", "problem"),
        ("/V1/messages", "problem"),
    ],
)
def test_the_paths_rule_says_which_form_a_paths_errors_have(path: str, form: str) -> None:
    """Asked as the handlers ask it: the messages' paths first, then the gateway's."""
    if problems.on_the_messages(path):
        said = "anthropic"
    else:
        said = "openai" if problems.on_the_gateway(path) else "problem"

    assert said == form
