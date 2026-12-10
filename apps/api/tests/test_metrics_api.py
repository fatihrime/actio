"""What the API counts of what it answers, said at `GET /metrics` (ADR 0051): every request
the app answers, once, when its response starts, by its method, the route it matched and
its status (`actio_http_requests_total`); and every refusal, a 429, once more, by the
limit that refused it (`actio_refusals_total`), which a 429 names where it is raised, and
can't be made without.

The counts are read through the app, at `GET /metrics`, and the library's own reader
makes exact numbers of them (`counted`). Each test's app counts on its own, from nothing,
so a test knows every number. Each refusal is brought about as its own tests bring it
about: the gateway's as `test_gateway_pace_api.py`, `test_gateway_at_once_api.py` and
`test_gateway_usage_api.py` do, whose helpers are imported, and the page's by a limit
made tight in the test's settings or plans. That the proxy never hands `/metrics` out is
`deploy/tests/test_proxy.py`'s, and through the whole stack `apps/web/e2e/metrics.spec.ts`'s.

The models are scripted (`lineup`). The app reads the time from the test's `clock`, which
only the test moves. A request that waits for a model's answer has a time limit, and so
has every wait for the app to get somewhere.

No key is written in this file: each is made when the test runs, through the routes."""

import asyncio
import json
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Coroutine, Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from apps.api.tests.test_gateway_api import (
    Bare,
    bare,  # noqa: F401 - a fixture, which pytest finds by its name here
    bodies,
)
from apps.api.tests.test_gateway_pace_api import (
    COMPLETIONS,
    DONE,
    PATIENCE_S,
    STREAM,
    Gateway,
    Opened,
    asked,
    bearer,
)
from apps.api.tests.test_gateway_usage_api import MESSAGES, message
from fastapi.responses import StreamingResponse
from prometheus_client.parser import text_string_to_metric_families
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.types import Message, Receive, Scope, Send

from actio.api.metrics import CountedRequests, Counts
from actio.api.problems import LIMITS, Problem
from actio.app import create_app
from actio.catalog import Catalog
from actio.chat import readers as turn_readers
from actio.core.ids import new_id
from actio.core.rate_limit import Rate
from actio.core.settings import Settings
from actio.identity import accounts
from actio_llm import Finish, FinishReason, ProviderError, TextDelta, Usage

pytestmark = pytest.mark.anyio

MEDIA_TYPE = "text/plain; version=0.0.4; charset=utf-8"
"""The text format's, which every scraper reads."""
NOTHING_COUNTED = (
    "# HELP actio_http_requests_total Requests the API answered, by method, route and status.\n"
    "# TYPE actio_http_requests_total counter\n"
    "# HELP actio_refusals_total Requests refused with a 429, by route and by the limit that"
    " refused them.\n"
    "# TYPE actio_refusals_total counter\n"
)
"""What an app that has counted nothing says: the two families, and no series."""
READ = ("GET", "/metrics", "200")
"""A read of the counts, as the next read counts it."""
NOWHERE = Settings(
    database_url=SecretStr("postgresql://actio:unused@127.0.0.1:1/actio"),
    valkey_url=SecretStr("valkey://127.0.0.1:1/0"),
)
"""Settings for an app that reaches neither its database nor Valkey: nothing listens."""

TURNS = "/api/conversations/{conversation_id}/turns"
"""The route of a turn, as the description writes it."""
FORMS = {"a chat completion": (COMPLETIONS, asked), "a message": (MESSAGES, message)}
"""Each route of the gateway that answers a question, and a request of one question."""
DENIZ = {"email": "deniz@example.com", "password": "a long password"}
ARDA = {"email": "arda@example.com", "password": "another long password"}
NOBODY = {"email": "nobody@example.com", "password": "not anyone's password"}
"""A login that no account has: refused 401, and counted as an attempt all the same."""
WRONG = {"current_password": "not the password at all", "new_password": "a new long password"}
"""A change of a password, with the current one wrong: refused 403, counted all the same."""
GETTING_STARTED = Path(__file__).resolve().parents[3] / "docs" / "getting-started.md"


# --- Helpers --------------------------------------------------------------------------


@dataclass(frozen=True)
class Counted:
    """What an app's `/metrics` said, as exact numbers: each series of the requests by
    its method, route and status, and of the refusals by their route and limit."""

    requests: dict[tuple[str, str, str], int]
    refusals: dict[tuple[str, str], int]

    def answered(self, status: str) -> int:
        """How many requests were answered with `status`, whatever their method and route."""
        return sum(count for (_, _, said), count in self.requests.items() if said == status)


def exactly(value: float) -> int:
    """A count, which the text format writes as a float: a whole number, more than 0."""
    assert value == int(value) > 0, value
    return int(value)


def counts_in(text: str) -> Counted:
    """The counts in `text`, in the text format, read by the library's own reader: the two
    families, and nothing else, each series with its own labels and no others."""
    families = {family.name: family for family in text_string_to_metric_families(text)}
    assert set(families) == {"actio_http_requests", "actio_refusals"}
    requests: dict[tuple[str, str, str], int] = {}
    for sample in families["actio_http_requests"].samples:
        assert sample.name == "actio_http_requests_total"
        assert set(sample.labels) == {"method", "route", "status"}
        labels = sample.labels
        requests[labels["method"], labels["route"], labels["status"]] = exactly(sample.value)
    refusals: dict[tuple[str, str], int] = {}
    for sample in families["actio_refusals"].samples:
        assert sample.name == "actio_refusals_total"
        assert set(sample.labels) == {"route", "limit"}
        refusals[sample.labels["route"], sample.labels["limit"]] = exactly(sample.value)
    return Counted(requests, refusals)


async def counted(client: httpx.AsyncClient) -> Counted:
    """What the app of `client` has counted until now: this read is counted by the next."""
    response = await asyncio.wait_for(client.get("/metrics"), PATIENCE_S)
    assert response.status_code == 200, response.text
    return counts_in(response.text)


def since[K](before: Mapping[K, int], after: Mapping[K, int]) -> dict[K, int]:
    """What was counted between two reads: each series that grew, by how much."""
    return {key: n - before.get(key, 0) for key, n in after.items() if n != before.get(key, 0)}


async def refused_once(
    client: httpx.AsyncClient,
    asking: Awaitable[httpx.Response],
    *,
    method: str,
    route: str,
    limit: str,
) -> httpx.Response:
    """Ask, between two reads of the counts of `client`'s app, what is refused by `limit`:
    the refusal is one 429 more of `method` at `route`, and one refusal more there, by
    `limit`; nothing else was counted meanwhile, but the first read; and what the app
    answered before it was no refusal. Each 429 the app answered is a refusal."""
    before = await counted(client)
    response = await asyncio.wait_for(asking, PATIENCE_S)
    after = await counted(client)

    assert response.status_code == 429, response.text
    assert before.refusals == {}
    assert since(before.requests, after.requests) == {(method, route, "429"): 1, READ: 1}
    assert after.refusals == {(route, limit): 1}
    assert sum(after.refusals.values()) == after.answered("429")
    return response


async def posted(opened: Opened, path: str, body: Any) -> httpx.Response:
    """Ask `path` for `body`, with the account's key, and wait for the answer."""
    sending = opened.program.post(path, json=body, headers=bearer(opened.key.text))
    return await asyncio.wait_for(sending, PATIENCE_S)


def turn(
    browser: httpx.AsyncClient, conversation: uuid.UUID | None = None
) -> Coroutine[Any, Any, httpx.Response]:
    """Ask a question in `conversation`, or a new one: a turn, whose response comes once
    its stream has ended, or not at all on a broken app, so it is given a time limit."""
    question = {"id": str(new_id()), "parts": [{"type": "text", "text": "Name a bike part."}]}
    path = f"/api/conversations/{conversation or new_id()}/turns"
    return asyncio.wait_for(browser.post(path, json={"message": question}), PATIENCE_S)


def upload(browser: httpx.AsyncClient) -> Coroutine[Any, Any, httpx.Response]:
    """Upload a short text, with a time limit."""
    sending = browser.post(
        "/api/documents", headers={"Document-Name": "manual.md"}, content=b"Velora"
    )
    return asyncio.wait_for(sending, PATIENCE_S)


def tight(settings: Settings, **rates: str) -> Settings:
    """These settings with some limits made tight: `guests_per_address="1/hour"`."""
    return settings.model_copy(
        update={f"limit_{name}": Rate.parse(rate) for name, rate in rates.items()}
    )


async def held(model: Any) -> None:
    """Wait until the model has yielded everything before its hold, and waits there."""
    await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)


@pytest.fixture
def gateway(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> Gateway:
    """The pace's tests' apps (`test_gateway_pace_api.Gateway`), on this test's database,
    its clock, its ids and its plans."""
    assert migrated == settings.database_url.get_secret_value()
    return Gateway(start_app, settings, plans_with, db)


class _MistakeError(Exception):
    """A mistake of a route's own: no `Problem`, and nothing catches it."""


@pytest.fixture
async def toy() -> AsyncIterator[httpx.AsyncClient]:
    """The app, with routes of the test's own beside its real ones, through a client that
    lets a mistake nobody caught out as the response a program would get from a server.
    None needs the database or Valkey, and nothing starts the app: nothing listens where
    its settings point. `/api/mistake` and `/v1/mistake` raise a mistake nobody catches,
    `/api/mistake/streamed` after its first piece, and `/api/refused` is refused, a 429 of
    `turn_pace`."""
    app = create_app(NOWHERE)

    async def a_mistake() -> None:
        raise _MistakeError

    async def a_piece_then_a_mistake() -> StreamingResponse:
        async def pieces() -> AsyncIterator[bytes]:
            yield b"Half an "
            raise _MistakeError

        return StreamingResponse(pieces(), media_type="text/plain")

    async def refused() -> None:
        raise Problem(429, "Too many messages in a short time.", limit="turn_pace")

    app.add_api_route("/api/mistake", a_mistake)
    app.add_api_route("/v1/mistake", a_mistake)
    app.add_api_route("/api/mistake/streamed", a_piece_then_a_mistake)
    app.add_api_route("/api/refused", refused)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url=NOWHERE.public_url,
    ) as client:
        yield client


# --- The route ------------------------------------------------------------------------


async def test_a_fresh_apps_counts_are_the_two_families_and_nothing_counted(
    client: httpx.AsyncClient,
) -> None:
    """Whole, as text: each family's `# HELP` and `# TYPE` lines, and no series. Kept by
    nothing, as every answer of the API's."""
    response = await client.get("/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"] == MEDIA_TYPE
    assert response.headers.get_list("cache-control") == ["no-store"]
    assert response.text == NOTHING_COUNTED


async def test_the_second_read_counts_the_first(client: httpx.AsyncClient) -> None:
    await client.get("/metrics")

    assert (await counted(client)).requests == {READ: 1}
    assert (await counted(client)).requests == {READ: 2}


async def test_a_scrapers_accept_changes_nothing(start_app: Any) -> None:
    """The text format, whatever is asked for: OpenMetrics, a version that isn't, odd
    values and none. Each app is fresh and asked the same, so the text is the same."""
    accepts = [
        None,
        "application/openmetrics-text;version=1.0.0;q=0.8,text/plain;version=0.0.4;q=0.5",
        "application/openmetrics-text;version=1.0.0;escaping=allow-utf-8",
        "application/openmetrics-text;version=9.9.9",
        "text/plain;version=1.0.0",
        "application/vnd.google.protobuf;proto=io.prometheus.client.MetricFamily",
        ";;;",
        "",
    ]
    said: list[tuple[str, str]] = []

    for accept in accepts:
        app = await start_app(NOWHERE)
        await app.get("/api/healthz")
        headers = {} if accept is None else {"Accept": accept}
        response = await app.get("/metrics", headers=headers)
        assert response.status_code == 200, accept
        said.append((response.headers["content-type"], response.text))

    assert said == [said[0]] * len(accepts)
    assert said[0][0] == MEDIA_TYPE
    assert counts_in(said[0][1]).requests == {("GET", "/api/healthz", "200"): 1}


async def test_the_counts_are_no_operation_of_the_description(client: httpx.AsyncClient) -> None:
    """The recorded description is held whole by `test_api_description.py`: here, that
    no path of it is the route's."""
    described = (await client.get("/api/openapi.json")).json()

    assert "/metrics" not in described["paths"]


async def test_a_post_to_it_is_the_frameworks_405_and_is_counted(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post("/metrics")

    assert response.status_code == 405
    assert response.headers["content-type"] == "application/problem+json"
    assert (await counted(client)).requests == {("POST", "/metrics", "405"): 1}


# --- What a request is counted by -----------------------------------------------------


async def test_each_request_is_counted_by_its_method_route_and_status_exactly(
    api: httpx.AsyncClient,
) -> None:
    """A route with a parameter under its path as the description writes it, two
    conversations' ids one series, and the gateway's path that takes all that follows
    without its converter; a path no route has, the framework's pages, its redirect to a
    path without the last slash and the refusal of another site's page, before any
    route, as `none`; a method a route doesn't take as that route's 405; a body's
    refusal, 422 under `/api/` and 400 under `/v1/`; and a key's 401."""
    assert (await api.post("/api/session/guest")).status_code == 201
    for _ in range(2):
        assert (await api.get(f"/api/conversations/{new_id()}")).status_code == 404
    asked_for: list[tuple[str, str, dict[str, Any], int]] = [
        ("GET", "/api/nowhere", {}, 404),
        ("GET", "/api/docs", {}, 200),
        ("GET", "/api/openapi.json", {}, 200),
        ("GET", "/api/healthz/", {}, 307),
        ("POST", "/api/session/guest", {"headers": {"Sec-Fetch-Site": "cross-site"}}, 403),
        ("POST", "/api/healthz", {}, 405),
        ("POST", "/api/account", {"json": {"email": 1}}, 422),
        (
            "POST",
            COMPLETIONS,
            {"content": b"not json", "headers": {"Content-Type": "application/json"}},
            400,
        ),
        ("GET", "/v1/models", {}, 401),
        ("GET", "/v1/models/openai/gpt-oss-20b", {}, 401),
    ]
    for method, path, more, status in asked_for:
        response = await api.request(method, path, **more)
        assert response.status_code == status, path

    read = await counted(api)

    assert read.requests == {
        ("POST", "/api/session/guest", "201"): 1,
        ("GET", "/api/conversations/{conversation_id}", "404"): 2,
        ("GET", "none", "404"): 1,
        ("GET", "none", "200"): 2,
        ("GET", "none", "307"): 1,
        ("POST", "none", "403"): 1,
        ("POST", "/api/healthz", "405"): 1,
        ("POST", "/api/account", "422"): 1,
        ("POST", COMPLETIONS, "400"): 1,
        ("GET", "/v1/models", "401"): 1,
        ("GET", "/v1/models/{model}", "401"): 1,
    }
    assert read.refusals == {}


async def test_the_seven_methods_are_counted_by_their_names_and_any_other_as_other(
    client: httpx.AsyncClient,
) -> None:
    """Each of the seven at a route that takes one of them; and three methods beside
    them, at the same route and at a path no route has, one series each."""
    seven = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    for method in seven:
        await client.request(method, "/api/healthz")
    for method in ("PURGE", "QUERY", "FOO"):
        await client.request(method, "/api/healthz")
        await client.request(method, "/api/nowhere")

    assert (await counted(client)).requests == {
        ("GET", "/api/healthz", "200"): 1,
        **{(method, "/api/healthz", "405"): 1 for method in seven[1:]},
        ("other", "/api/healthz", "405"): 3,
        ("other", "none", "404"): 3,
    }


async def test_a_path_a_sender_chose_never_becomes_a_label(client: httpx.AsyncClient) -> None:
    """A hundred paths no route has: one series, and none of them in the counts."""
    paths = [f"/api/nowhere-{index}" for index in range(50)]
    paths += [f"/v1/nowhere/{uuid.uuid4()}" for _ in range(50)]
    for path in paths:
        assert (await client.get(path)).status_code == 404

    response = await client.get("/metrics")

    assert counts_in(response.text).requests == {("GET", "none", "404"): 100}
    assert "nowhere" not in response.text


async def test_a_mistake_nobody_caught_is_counted_once_as_the_500_it_is_answered_with(
    toy: httpx.AsyncClient,
) -> None:
    """Under its route, on either surface: answered outside every middleware the app
    adds, and counted as it passes. One that comes after a response has begun is the
    status that began it, once."""
    for path in ("/api/mistake", "/v1/mistake"):
        assert (await toy.get(path)).status_code == 500
    streamed = await toy.get("/api/mistake/streamed")

    assert streamed.status_code == 200
    assert streamed.text == "Half an "
    assert (await counted(toy)).requests == {
        ("GET", "/api/mistake", "500"): 1,
        ("GET", "/v1/mistake", "500"): 1,
        ("GET", "/api/mistake/streamed", "200"): 1,
    }


@pytest.mark.parametrize("form", FORMS)
async def test_a_stream_of_the_gateways_is_counted_once_at_its_start_however_it_ends(
    gateway: Gateway, lineup: Any, form: str
) -> None:
    """A stream to its end, and one whose model fails after its first piece, which ends
    with an error event: each the one 200 it began with."""
    path, body_of = FORMS[form]
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog())

    whole = await posted(opened, path, body_of(stream=True))
    model.script = [TextDelta("Half an "), ProviderError("broken")]
    broke_off = await posted(opened, path, body_of(stream=True))

    for response in (whole, broke_off):
        assert response.status_code == 200
        assert response.headers["content-type"] == STREAM
    assert '"error"' in broke_off.text
    assert '"error"' not in whole.text
    assert (await counted(opened.program)).requests == {("POST", path, "200"): 2}


async def test_a_turns_stream_is_counted_once_at_its_start_however_it_ends(
    start_app: Any, settings: Settings, migrated: str, lineup: Any
) -> None:
    assert migrated
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    browser = await start_app(settings, catalog=lineup.catalog())
    assert (await browser.post("/api/session/guest")).status_code == 201

    answered = await turn(browser)
    model.script = [TextDelta("Half an "), ProviderError("broken")]
    broke_off = await turn(browser)

    for response in (answered, broke_off):
        assert response.status_code == 200
    assert '"type":"error"' in broke_off.text
    assert (await counted(browser)).requests == {
        ("POST", "/api/session/guest", "201"): 1,
        ("POST", TURNS, "200"): 2,
    }


async def test_the_499_of_a_program_that_hung_up_is_counted_as_it_is_answered(
    bare: Any,  # noqa: F811 - the fixture imported above
    gateway: Gateway,
    lineup: Any,
) -> None:
    """Read in process, as a server hands the app a request: the program hangs up while
    its model writes, and the app answers it the empty 499, a response that starts, and
    so is counted, once, and nothing else of it."""
    never = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half an answer"), never, TextDelta("."), DONE)
    catalog = lineup.catalog()
    served: Bare = await bare(catalog, gateway.plans(catalog, None))
    sent: list[Any] = []
    hangs_up = asyncio.Event()
    read = False

    async def receive() -> Any:
        nonlocal read
        if not read:
            read = True
            return {"type": "http.request", "body": json.dumps(asked()).encode()}
        await hangs_up.wait()
        return {"type": "http.disconnect"}

    async def send(sending: Any) -> None:
        sent.append(sending)

    asking = asyncio.create_task(served.app(served.scope(), receive, send))
    await held(model)
    hangs_up.set()
    await asyncio.wait_for(asking, PATIENCE_S)
    await asyncio.wait_for(model.closed.wait(), PATIENCE_S)

    [started] = [m for m in sent if m["type"] == "http.response.start"]
    assert started["status"] == 499
    assert bodies(sent) == ""
    read_ = await counted(served.browser)
    assert {key: n for key, n in read_.requests.items() if key[1] == COMPLETIONS} == {
        ("POST", COMPLETIONS, "499"): 1
    }


# --- Refusals, each by its limit ------------------------------------------------------


def test_a_429_cant_be_made_without_its_limit_nor_another_status_with_one() -> None:
    """So no refusal leaves the app uncounted: the constructor refuses it."""
    with pytest.raises(ValueError, match="429"):
        Problem(429, "Too many.")
    for status in (400, 403, 409, 503):
        with pytest.raises(ValueError, match="429"):
            Problem(status, "Not a refusal.", limit="usage")

    assert Problem(429, "Too many.", limit="readers").limit == "readers"
    assert Problem(503, "Away.").limit is None


def test_the_limits_the_docs_list_are_the_codes_in_its_order() -> None:
    """`docs/getting-started.md` lists each word a refusal is counted by, in a table whose
    first column is the word: the same words, in the same order, as `problems.Limit`."""
    lines = GETTING_STARTED.read_text().splitlines()
    head = lines.index("| `limit` | What refused the request |")
    rows = []
    for line in lines[head + 2 :]:
        if not line.startswith("| "):
            break
        rows.append(line)
    listed = [re.fullmatch(r"\| `(\w+)` \| .+ \|", row) for row in rows]

    assert all(listed), rows
    assert tuple(found.group(1) for found in listed if found) == LIMITS
    assert len(set(LIMITS)) == 13


GATEWAYS = {
    "its pace": "key_pace",
    "its number under way": "key_at_once",
    "a usage limit reached": "usage",
    "a request alone larger than a window": "usage",
    "a refusal for now": "providers_budget",
}
"""Each way the gateway refuses a request with a 429, and the limit it is counted by:
the usage limit's two, with a wait and without one."""


@pytest.mark.parametrize("case", GATEWAYS)
@pytest.mark.parametrize("form", FORMS)
async def test_each_refusal_of_the_gateways_is_counted_once_by_its_limit(
    gateway: Gateway, lineup: Any, clock: Any, form: str, case: str
) -> None:
    """As the gateway's own tests bring each about, in either form: an answered request
    first, where the refusal needs one, which adds no refusal."""
    path, body_of = FORMS[form]
    hold = asyncio.Event()
    script: list[Any] = [TextDelta("Fine."), DONE]
    more: dict[str, Any] = {}
    pace = None
    match case:
        case "its pace":
            pace = 1
        case "its number under way":
            script = [hold, TextDelta("Fine."), DONE]
            more = {"key_answers_at_once": 1}
        case "a usage limit reached":
            spent = Usage(input_tokens=1_200, output_tokens=30)
            script = [TextDelta("Fine."), Finish(FinishReason.STOP, spent)]
            more = {"session_credits": 1_234, "week_credits": 5_678}
        case "a request alone larger than a window":
            more = {"session_credits": 10, "week_credits": 100}
    model = lineup.add("standard", *script)
    catalog = lineup.catalog()
    if case == "a refusal for now":
        catalog.get("standard").own_wait.told(clock.now + timedelta(seconds=49))
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, pace, **more))
    under_way = None
    if case in ("its pace", "a usage limit reached"):
        assert (await posted(opened, path, body_of())).status_code == 200
    if case == "its number under way":
        under_way = asyncio.create_task(posted(opened, path, body_of()))
        await held(model)

    try:
        await refused_once(
            opened.program,
            posted(opened, path, body_of()),
            method="POST",
            route=path,
            limit=GATEWAYS[case],
        )
    finally:
        hold.set()
    if under_way is not None:
        assert (await asyncio.wait_for(under_way, PATIENCE_S)).status_code == 200


async def test_too_many_new_guests_are_counted_as_guests(
    start_app: Any, settings: Settings, migrated: str
) -> None:
    assert migrated
    browser = await start_app(tight(settings, guests_per_address="1/hour"))
    assert (await browser.post("/api/session/guest")).status_code == 201
    browser.cookies.clear()

    await refused_once(
        browser,
        browser.post("/api/session/guest"),
        method="POST",
        route="/api/session/guest",
        limit="guests",
    )


async def test_too_many_sign_ups_are_counted_as_sign_ups(
    start_app: Any, settings: Settings, migrated: str
) -> None:
    assert migrated
    browser = await start_app(tight(settings, signups_per_address="1/hour"))
    assert (await browser.post("/api/account", json=DENIZ)).status_code == 201
    browser.cookies.clear()

    await refused_once(
        browser,
        browser.post("/api/account", json=ARDA),
        method="POST",
        route="/api/account",
        limit="sign_ups",
    )


@pytest.mark.parametrize("by", ["logins_per_address", "logins_per_email"])
async def test_too_many_logins_are_counted_as_logins_by_the_address_or_the_email(
    start_app: Any, settings: Settings, migrated: str, by: str
) -> None:
    assert migrated
    browser = await start_app(tight(settings, **{by: "1/hour"}))
    assert (await browser.post("/api/session", json=NOBODY)).status_code == 401

    await refused_once(
        browser,
        browser.post("/api/session", json=NOBODY),
        method="POST",
        route="/api/session",
        limit="logins",
    )


async def test_too_many_changes_of_a_password_are_counted_as_password_attempts(
    start_app: Any, settings: Settings, migrated: str
) -> None:
    assert migrated
    browser = await start_app(tight(settings, logins_per_email="1/hour"))
    assert (await browser.post("/api/account", json=DENIZ)).status_code == 201
    assert (await browser.put("/api/account/password", json=WRONG)).status_code == 403

    await refused_once(
        browser,
        browser.put("/api/account/password", json=WRONG),
        method="PUT",
        route="/api/account/password",
        limit="password_attempts",
    )


async def test_too_many_keys_made_are_counted_as_password_attempts(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> None:
    """Each making of a key is an attempt at the account's password."""
    assert migrated
    plans = plans_with(plans={"dev": {"title": "Developer", "api_keys": 2}})
    browser = await start_app(tight(settings, logins_per_email="1/hour"), plans=plans)
    assert (await browser.post("/api/account", json=DENIZ)).status_code == 201
    await accounts.put_on_plan(db, email=DENIZ["email"], plan="dev")
    await db.commit()
    making = {"name": "Script", "password": DENIZ["password"]}
    assert (await browser.post("/api/keys", json=making)).status_code == 201

    await refused_once(
        browser,
        browser.post("/api/keys", json=making),
        method="POST",
        route="/api/keys",
        limit="password_attempts",
    )


async def test_too_many_loads_of_a_model_are_counted_as_warm_ups(
    start_app: Any, settings: Settings, migrated: str
) -> None:
    assert migrated
    browser = await start_app(tight(settings, warm_ups_per_user="1/hour"))
    assert (await browser.post("/api/session/guest")).status_code == 201
    assert (await browser.post("/api/models/standard/warm-up")).status_code == 204

    await refused_once(
        browser,
        browser.post("/api/models/standard/warm-up"),
        method="POST",
        route="/api/models/{model_id}/warm-up",
        limit="warm_ups",
    )


async def test_too_many_uploads_are_counted_as_uploads(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any
) -> None:
    assert migrated
    plans = plans_with(documents=3)
    browser = await start_app(tight(settings, uploads_per_user="1/hour"), plans=plans)
    assert (await browser.post("/api/session/guest")).status_code == 201
    assert (await upload(browser)).status_code == 201

    await refused_once(
        browser, upload(browser), method="POST", route="/api/documents", limit="uploads"
    )


async def test_too_many_messages_in_a_short_time_are_counted_as_the_turns_pace(
    start_app: Any, settings: Settings, migrated: str, lineup: Any
) -> None:
    assert migrated
    lineup.add("standard", TextDelta("Fine."), DONE)
    browser = await start_app(tight(settings, turns_per_user="1/hour"), catalog=lineup.catalog())
    assert (await browser.post("/api/session/guest")).status_code == 201
    assert (await turn(browser)).status_code == 200

    await refused_once(browser, turn(browser), method="POST", route=TURNS, limit="turn_pace")


async def test_an_answer_past_the_plans_answers_at_once_is_counted_as_answers_at_once(
    start_app: Any, settings: Settings, migrated: str, lineup: Any, plans_with: Any
) -> None:
    assert migrated
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("Fine."), DONE)
    plans = plans_with(answers_at_once=1)
    browser = await start_app(settings, catalog=lineup.catalog(), plans=plans)
    assert (await browser.post("/api/session/guest")).status_code == 201
    asking = asyncio.create_task(turn(browser))
    await held(model)

    try:
        await refused_once(
            browser, turn(browser), method="POST", route=TURNS, limit="answers_at_once"
        )
    finally:
        hold.set()
    assert (await asyncio.wait_for(asking, PATIENCE_S)).status_code == 200


async def test_a_reader_past_an_accounts_readers_is_counted_as_readers(
    start_app: Any,
    settings: Settings,
    migrated: str,
    lineup: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One reader at once here: the question's own, which is never refused, has it."""
    assert migrated
    monkeypatch.setattr(turn_readers, "READERS_PER_ACCOUNT", 1)
    hold = asyncio.Event()
    model = lineup.add("standard", hold, TextDelta("Fine."), DONE)
    browser = await start_app(settings, catalog=lineup.catalog())
    assert (await browser.post("/api/session/guest")).status_code == 201
    conversation = new_id()
    asking = asyncio.create_task(turn(browser, conversation))
    await held(model)
    read = await browser.get(f"/api/conversations/{conversation}")
    turn_id = read.json()["unanswered"]["id"]

    try:
        await refused_once(
            browser,
            browser.get(f"/api/conversations/{conversation}/turns/{turn_id}/stream"),
            method="GET",
            route="/api/conversations/{conversation_id}/turns/{turn_id}/stream",
            limit="readers",
        )
    finally:
        hold.set()
    assert (await asyncio.wait_for(asking, PATIENCE_S)).status_code == 200


@pytest.mark.parametrize("case", ["reached", "a question alone larger than a window"])
async def test_a_turn_past_the_usage_limit_is_counted_as_usage(
    start_app: Any, settings: Settings, migrated: str, lineup: Any, plans_with: Any, case: str
) -> None:
    """Both of its refusals: with a wait, once a first answer has used nearly all of a
    session, and without one."""
    assert migrated
    spent = Usage(input_tokens=900, output_tokens=90)
    lineup.add("standard", TextDelta("Fine."), Finish(FinishReason.STOP, spent))
    allowance = (1_000, 10_000) if case == "reached" else (10, 100)
    plans = plans_with(guest=allowance)
    browser = await start_app(settings, catalog=lineup.catalog(), plans=plans)
    assert (await browser.post("/api/session/guest")).status_code == 201
    if case == "reached":
        assert (await turn(browser)).status_code == 200

    refused = await refused_once(browser, turn(browser), method="POST", route=TURNS, limit="usage")

    assert (refused.json()["resets_at"] is None) == (case != "reached")


async def test_a_turn_refused_for_now_is_counted_as_the_providers_budget(
    start_app: Any, settings: Settings, migrated: str, lineup: Any, clock: Any
) -> None:
    """Its model's provider said to wait, and no other model stands in for it."""
    assert migrated
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    catalog.get("standard").own_wait.told(clock.now + timedelta(seconds=49))
    browser = await start_app(settings, catalog=catalog)
    assert (await browser.post("/api/session/guest")).status_code == 201

    await refused_once(browser, turn(browser), method="POST", route=TURNS, limit="providers_budget")


# --- No 429 uncounted, and nothing else a refusal --------------------------------------

THE_PAGES = {
    "guests",
    "sign_ups",
    "logins",
    "password_attempts",
    "warm_ups",
    "uploads",
    "turn_pace",
    "answers_at_once",
    "readers",
    "usage",
    "providers_budget",
}
"""The limits a run of the page's requests meets, below."""
THE_GATEWAYS = {"providers_budget", "key_at_once", "usage", "key_pace"}
"""The limits a run of a program's requests meets, below."""


def test_the_two_runs_below_meet_every_limit() -> None:
    assert set(LIMITS) == THE_PAGES | THE_GATEWAYS


async def test_over_a_run_of_the_pages_refusals_every_429_is_one_and_nothing_else(
    start_app: Any,
    settings: Settings,
    migrated: str,
    lineup: Any,
    plans_with: Any,
    clock: Any,
    monkeypatch: pytest.MonkeyPatch,
    catalog: Catalog,
) -> None:
    """One browser on one app, with its limits made tight: a guest who signs up, logs
    in wrong, changes its password wrong, has its model loaded, uploads and asks, each
    until it is refused, among answers of every other kind. Every 429 is counted as a
    refusal, by the limit that made it, and no other answer is. The fake embeds texts
    there, so that the app keeps documents."""
    assert migrated
    monkeypatch.setattr(turn_readers, "READERS_PER_ACCOUNT", 1)
    limits = {
        "guests_per_address": "1/hour",
        "signups_per_address": "1/hour",
        "logins_per_address": "1/hour",
        "logins_per_email": "1/hour",
        "warm_ups_per_user": "1/hour",
        "uploads_per_user": "1/hour",
        "turns_per_user": "5/hour",
    }
    hold = asyncio.Event()
    spent = Usage(input_tokens=900, output_tokens=90)
    model = lineup.add("standard", hold, TextDelta("Fine."), Finish(FinishReason.STOP, spent))
    lined_up = lineup.catalog(embedder=catalog.embedder)
    plans = plans_with(account=(1_000, 10_000), answers_at_once=1, documents=3)
    browser = await start_app(tight(settings, **limits), catalog=lined_up, plans=plans)
    statuses: list[int] = []

    async def asked_for(asking: Awaitable[httpx.Response]) -> httpx.Response:
        response = await asyncio.wait_for(asking, PATIENCE_S)
        statuses.append(response.status_code)
        return response

    async def as_nobody(asking: Awaitable[httpx.Response]) -> None:
        """Asked with no session, as another browser would ask."""
        kept = httpx.Cookies(browser.cookies)
        browser.cookies.clear()
        await asked_for(asking)
        browser.cookies = kept

    await asked_for(browser.post("/api/session/guest"))
    await as_nobody(browser.post("/api/session/guest"))
    await asked_for(browser.post("/api/account", json=DENIZ))
    await as_nobody(browser.post("/api/account", json=ARDA))
    await asked_for(browser.post("/api/session", json=NOBODY))
    await asked_for(browser.post("/api/session", json=NOBODY))
    await asked_for(browser.put("/api/account/password", json=WRONG))
    await asked_for(browser.put("/api/account/password", json=WRONG))
    await asked_for(browser.get("/api/me"))
    await asked_for(browser.post("/api/models/standard/warm-up"))
    await asked_for(browser.post("/api/models/standard/warm-up"))
    await asked_for(upload(browser))
    await asked_for(upload(browser))
    conversation = new_id()
    asking = asyncio.create_task(turn(browser, conversation))
    await held(model)
    turn_id = (await browser.get(f"/api/conversations/{conversation}")).json()["unanswered"]["id"]
    try:
        await asked_for(browser.get(f"/api/conversations/{conversation}/turns/{turn_id}/stream"))
        await asked_for(turn(browser))
    finally:
        hold.set()
    await asked_for(asking)
    await asked_for(browser.get("/api/usage"))
    await asked_for(turn(browser))
    lined_up.get("standard").own_wait.told(clock.now + timedelta(seconds=49))
    await asked_for(turn(browser))
    await asked_for(turn(browser))
    await asked_for(turn(browser))
    await asked_for(browser.get("/api/nowhere"))

    read = await counted(browser)

    assert statuses.count(429) == 12
    assert sum(read.refusals.values()) == read.answered("429") == 12
    assert read.refusals == {
        ("/api/session/guest", "guests"): 1,
        ("/api/account", "sign_ups"): 1,
        ("/api/session", "logins"): 1,
        ("/api/account/password", "password_attempts"): 1,
        ("/api/models/{model_id}/warm-up", "warm_ups"): 1,
        ("/api/documents", "uploads"): 1,
        ("/api/conversations/{conversation_id}/turns/{turn_id}/stream", "readers"): 1,
        (TURNS, "answers_at_once"): 1,
        (TURNS, "usage"): 1,
        (TURNS, "providers_budget"): 2,
        (TURNS, "turn_pace"): 1,
    }
    assert {limit for _, limit in read.refusals} == THE_PAGES


async def test_over_a_run_of_the_gateways_refusals_every_429_is_one_and_nothing_else(
    gateway: Gateway, lineup: Any, clock: Any
) -> None:
    """One key, in both forms, with a pace of four a minute, one answer under way at
    once and a session of 1,234 credits: refused for now, then, the provider's wait over
    and its pace full again, for the number under way, the usage limit, twice, and the
    pace, among answers of other kinds."""
    hold = asyncio.Event()
    spent = Usage(input_tokens=1_200, output_tokens=30)
    model = lineup.add("standard", hold, TextDelta("Fine."), Finish(FinishReason.STOP, spent))
    catalog = lineup.catalog()
    plans = gateway.plans(
        catalog, 4, key_answers_at_once=1, session_credits=1_234, week_credits=5_678
    )
    opened = await gateway.opened(catalog, plans=plans)
    statuses: list[int] = []

    async def asked_for(path: str, body: Any) -> None:
        statuses.append((await posted(opened, path, body)).status_code)

    catalog.get("standard").own_wait.told(clock.now + timedelta(seconds=49))
    await asked_for(COMPLETIONS, asked())
    clock.advance(seconds=50)
    asking = asyncio.create_task(posted(opened, COMPLETIONS, asked()))
    await held(model)
    try:
        await asked_for(MESSAGES, message())
    finally:
        hold.set()
    statuses.append((await asyncio.wait_for(asking, PATIENCE_S)).status_code)
    await asked_for(COMPLETIONS, asked())
    await asked_for(MESSAGES, message())
    await asked_for(COMPLETIONS, asked())
    models = await opened.program.get("/v1/models", headers=bearer(opened.key.text))
    nowhere = await opened.program.get("/v1/nowhere", headers=bearer(opened.key.text))

    read = await counted(opened.program)

    assert (models.status_code, nowhere.status_code) == (200, 404)
    assert statuses == [429, 429, 200, 429, 429, 429]
    assert sum(read.refusals.values()) == read.answered("429") == 5
    assert read.refusals == {
        (COMPLETIONS, "providers_budget"): 1,
        (MESSAGES, "key_at_once"): 1,
        (COMPLETIONS, "usage"): 1,
        (MESSAGES, "usage"): 1,
        (COMPLETIONS, "key_pace"): 1,
    }
    assert {limit for _, limit in read.refusals} == THE_GATEWAYS


# --- No `_created`, and an app's own counts --------------------------------------------


async def test_no_series_says_when_it_was_made(toy: httpx.AsyncClient) -> None:
    """A request answered and one refused, in either format the library writes: no
    `_created` series, which the library writes for a counter of its own by default."""
    assert (await toy.get("/api/healthz")).status_code == 200
    assert (await toy.get("/api/refused")).status_code == 429

    plain = await toy.get("/metrics")
    asked_for_openmetrics = await toy.get(
        "/metrics", headers={"Accept": "application/openmetrics-text;version=1.0.0"}
    )

    for response in (plain, asked_for_openmetrics):
        assert response.headers["content-type"] == MEDIA_TYPE
        assert "_created" not in response.text
    read = counts_in(plain.text)
    assert read.requests == {
        ("GET", "/api/healthz", "200"): 1,
        ("GET", "/api/refused", "429"): 1,
    }
    assert read.refusals == {("/api/refused", "turn_pace"): 1}


async def test_two_apps_in_one_process_count_apart(start_app: Any) -> None:
    one, two = await start_app(NOWHERE), await start_app(NOWHERE)
    for _ in range(3):
        await one.get("/api/healthz")
    await two.get("/api/nowhere")

    assert (await counted(one)).requests == {("GET", "/api/healthz", "200"): 3}
    assert (await counted(two)).requests == {("GET", "none", "404"): 1}


# --- The middleware alone -------------------------------------------------------------


async def test_the_middleware_hands_every_message_on_as_it_came_and_counts_once() -> None:
    """Each message the app sends reaches the server as it was sent, the very object,
    and a request is counted once, at its start. A lifespan and a websocket are handed
    to the app as they came, and counted nowhere."""
    counts = Counts()
    messages: list[Message] = [
        {"type": "http.response.start", "status": 200, "headers": [(b"x-said", b"so")]},
        {"type": "http.response.body", "body": b"Half ", "more_body": True},
        {"type": "http.response.body", "body": b"an answer.", "more_body": False},
    ]
    scopes: list[Scope] = []

    async def app(scope: Scope, _receive: Receive, send: Send) -> None:
        scopes.append(scope)
        if scope["type"] == "http":
            for sending in messages:
                await send(sending)

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    reached: list[Message] = []

    async def server(sent: Message) -> None:
        reached.append(sent)

    counted_ = CountedRequests(app, counts=counts)
    http: Scope = {"type": "http", "method": "GET", "path": "/x", "headers": []}
    others: list[Scope] = [{"type": "lifespan"}, {"type": "websocket", "path": "/x"}]
    for scope in [http, *others]:
        await counted_(scope, receive, server)

    assert len(reached) == len(messages)
    assert all(got is sent for got, sent in zip(reached, messages, strict=True))
    assert all(got is sent for got, sent in zip(scopes, [http, *others], strict=True))
    assert counts_in(counts.written().decode()).requests == {("GET", "none", "200"): 1}


@pytest.mark.parametrize("kind", ["lifespan", "websocket"])
async def test_a_scope_that_is_no_http_request_passes_untouched_and_is_counted_nowhere(
    kind: str,
) -> None:
    """The app is handed the very scope, `receive` and `send` the server gave, and what
    it raises leaves as it came: none of it is a request, and nothing is counted."""
    counts = Counts()
    given: list[tuple[Scope, Receive, Send]] = []

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        given.append((scope, receive, send))
        raise _MistakeError

    async def receive() -> Message:
        return {"type": f"{kind}.disconnect"}

    async def send(_message: Message) -> None:
        raise AssertionError("nothing is sent here")

    scope: Scope = {"type": kind}
    with pytest.raises(_MistakeError):
        await CountedRequests(app, counts=counts)(scope, receive, send)

    [(its_scope, its_receive, its_send)] = given
    assert its_scope is scope
    assert its_receive is receive
    assert its_send is send
    assert counts.written().decode() == NOTHING_COUNTED


async def test_a_request_that_is_cancelled_is_counted_nowhere_and_its_cancellation_passes() -> None:
    """A cancellation is no mistake of a route's, and gets no answer: it leaves the
    middleware as it came, and no 500 is counted for it."""
    counts = Counts()

    async def app(_scope: Scope, _receive: Receive, _send: Send) -> None:
        raise asyncio.CancelledError

    async def receive() -> Message:
        return {"type": "http.disconnect"}

    async def send(_message: Message) -> None:
        raise AssertionError("nothing is sent here")

    http: Scope = {"type": "http", "method": "GET", "path": "/x", "headers": []}
    with pytest.raises(asyncio.CancelledError):
        await CountedRequests(app, counts=counts)(http, receive, send)

    assert counts.written().decode() == NOTHING_COUNTED
