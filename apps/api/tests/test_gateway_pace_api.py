"""A key's pace at the developer gateway over HTTP (ADR 0039): how many chat completions
one API key may ask for in a minute, as the plan of its account says
(`key_requests_a_minute`). It is a token bucket of the rate limiter's, the key's own, N
at once and then one more every 60/N seconds, asked right after the model's name is
found: what is refused before that takes nothing of it, and every request past it takes
one, however it ends. Every answer from the take on says what it left of the key's
bucket, in OpenAI's three headers of a pace of requests, and the refusal its wait in
milliseconds too (ADR 0048): a message's, in Anthropic's names, are
`test_messages_api.py`'s. What OpenAI's own SDK makes of the refusal, and of the headers,
is `test_gateway_sdk.py`'s, and the rest of a chat completion `test_gateway_api.py`'s.

The models are scripted (`lineup`). The app reads the time from the test's `clock`,
which only the test moves, forward, and by no more than a bucket's minute: a key in
Valkey expires in real time. One test moves it back by 30 ms, as the requests of a burst
are stamped when they reach the limiter in another order than they arrived in. Every
wait has a time limit. The few helpers here are this file's own, as
`test_gateway_sdk.py` writes its own, and `test_gateway_usage_api.py` imports them.

No key is written in this file: each is made when the test runs, through the routes,
or drawn as a key is, for one that no row has."""

import asyncio
import hashlib
import logging
import math
import secrets
import string
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from valkey.asyncio import Valkey

from actio.api import gateway as the_gateway
from actio.api import openai_format
from actio.api.problems import Problem
from actio.catalog import Budget, Catalog
from actio.core.at_once import AtOnce, AtOnceUnavailableError
from actio.core.budget import Budgets
from actio.core.rate_limit import Rate, RateLimiter, Take
from actio.core.settings import Settings
from actio.identity import accounts
from actio.usage.limits import UsageLimits, UsageUnavailableError
from actio.usage.models import UsageEntry
from actio.usage.plans import Plans
from actio_llm import Finish, FinishReason, ProviderError, TextDelta, TookTooLongError, Usage

pytestmark = pytest.mark.anyio

JSON = "application/json"
STREAM = "text/event-stream; charset=utf-8"
COMPLETIONS = "/v1/chat/completions"
PATIENCE_S = 5.0
"""How long a test waits for the app to get somewhere. It takes milliseconds; this only
keeps a broken app from hanging the test run."""
DONE = Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=5))
"""An answer's last event, with its provider's count: 17 tokens in all."""
DENIZ = {"email": "deniz@example.com", "password": "a long password"}
ARDA = {"email": "arda@example.com", "password": "another long password"}
LIMIT = "completions-key"
"""The name the rate limiter keeps a key's pace under."""
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def developer(pace: int | None, **more: Any) -> dict[str, Any]:
    """The plan `dev`, as a plans file states it, beside the tests' two, `guest` and
    `member`, which allow no keys: two keys at once, each with a pace of `pace` chat
    completions a minute, or none for `None`, and `more`."""
    plan: dict[str, Any] = {"title": "Developer", "api_keys": 2} | more
    if pace is not None:
        plan["key_requests_a_minute"] = pace
    return plan


def asked(text: str = "Name a bike part.", *, model: str = "standard", **more: Any) -> Any:
    """A request for a chat completion of one question, with `more` members."""
    return {"model": model, "messages": [{"role": "user", "content": text}], **more}


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def never_made() -> str:
    """A text of a key's form that no key has: drawn now, as a key is."""
    drawn = string.ascii_letters + string.digits

    def run(length: int) -> str:
        return "".join(secrets.choice(drawn) for _ in range(length))

    return f"act_{run(8)}_{run(43)}"


def openais(message: str, *, kind: str, code: str | None, param: str | None = None) -> Any:
    """OpenAI's error, as a program reads it: always the four members."""
    return {"error": {"message": message, "type": kind, "param": param, "code": code}}


def too_fast(title: str, pace: str, wait: str) -> Any:
    """The refusal of a request past its key's pace, as a program reads it."""
    return openais(
        f'This key asks faster than the plan of its account, "{title}", allows: {pace} a'
        f" minute. Try again in {wait}.",
        kind="rate_limit_error",
        code="rate_limit_exceeded",
    )


ONCE_A_MINUTE = too_fast("Developer", "1 chat completion", "60 seconds")
"""The refusal of a key with a pace of one a minute, right after its one request."""


def pace_headers(response: httpx.Response) -> dict[str, str]:
    """The headers of `response` that say a pace, in OpenAI's names or Anthropic's, of
    requests or of tokens: none where nothing is said of one."""
    return {name: value for name, value in response.headers.items() if "ratelimit" in name}


def openais_pace(limit: int, remaining: int, reset: str) -> dict[str, str]:
    """What a chat completion's answer says of its key's pace: the plan's number, the
    tokens the request's take left, and how long until the bucket is full again."""
    return {
        "x-ratelimit-limit-requests": str(limit),
        "x-ratelimit-remaining-requests": str(remaining),
        "x-ratelimit-reset-requests": reset,
    }


@dataclass(frozen=True)
class Key:
    text: str
    id: str
    name: str


@dataclass(frozen=True)
class Opened:
    """An account on `dev`, logged in in `browser`, which has made `key`, and a program
    with no cookie."""

    db: AsyncSession
    email: str
    password: str
    browser: httpx.AsyncClient
    program: httpx.AsyncClient
    key: Key

    async def made(self, name: str) -> Key:
        """One more key of the account's, made in its browser, with its password."""
        made = await self.browser.post("/api/keys", json={"name": name, "password": self.password})
        assert made.status_code == 201, made.text
        return Key(made.json()["key"], made.json()["id"], name)

    def asking(self, body: Any = None, *, key: Key | None = None) -> asyncio.Task[httpx.Response]:
        """Ask for a chat completion with `key`, or the account's first, and go on
        without waiting."""
        sent = asked() if body is None else body
        return asyncio.create_task(
            self.program.post(COMPLETIONS, json=sent, headers=bearer((key or self.key).text))
        )

    async def ask(self, body: Any = None, *, key: Key | None = None) -> httpx.Response:
        """Ask for a chat completion, and wait for the answer."""
        return await asyncio.wait_for(self.asking(body, key=key), PATIENCE_S)

    async def put_on(self, plan: str | None) -> None:
        """Put the account on `plan` of its own, as `actio plan` does, or with `None`
        take its own plan away."""
        await accounts.put_on_plan(self.db, email=self.email, plan=plan)
        await self.db.commit()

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

    def plans(
        self,
        catalog: Catalog,
        pace: int | None,
        *,
        beside: dict[str, Any] | None = None,
        **more: Any,
    ) -> Plans:
        """Plans that price the models of `catalog`, a credit a token, with `dev` at
        `pace` and its `more`, and the plans `beside` it, as a plans file states them."""
        plans: Plans = self.plans_with(
            plans={"dev": developer(pace, **more)} | (beside or {}),
            models=[offered.name for offered in catalog],
        )
        return plans

    async def opened(
        self,
        catalog: Catalog,
        *,
        pace: int | None = None,
        plans: Plans | None = None,
        account: dict[str, str] = DENIZ,
        program_settings: Settings | None = None,
    ) -> Opened:
        """`account`, signed up, on `dev`, at `pace` unless `plans` are given, with a key
        it made, `Script`; and a program, whose app runs with `program_settings` if
        given."""
        plans = plans or self.plans(catalog, pace)
        browser: httpx.AsyncClient = await self.start_app(
            self.settings, catalog=catalog, plans=plans
        )
        signed_up = await browser.post("/api/account", json=account)
        assert signed_up.status_code == 201, signed_up.text
        await accounts.put_on_plan(self.db, email=account["email"], plan="dev")
        await self.db.commit()
        made = await browser.post(
            "/api/keys", json={"name": "Script", "password": account["password"]}
        )
        assert made.status_code == 201, made.text
        program: httpx.AsyncClient = await self.start_app(
            program_settings or self.settings, catalog=catalog, plans=plans
        )
        key = Key(made.json()["key"], made.json()["id"], "Script")
        return Opened(self.db, account["email"], account["password"], browser, program, key)


@pytest.fixture
def gateway(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> Gateway:
    assert migrated == settings.database_url.get_secret_value()
    return Gateway(start_app, settings, plans_with, db)


@pytest.fixture
async def valkey(settings: Settings) -> AsyncIterator[Valkey]:
    """The Valkey the apps under test count in."""
    async with Valkey.from_url(settings.valkey_url.get_secret_value()) as client:
        yield client


async def paces_kept(valkey: Valkey, settings: Settings) -> list[str]:
    """The names of the buckets of keys' paces that Valkey holds, under the test's
    prefix."""
    found = await valkey.keys(f"{settings.valkey_prefix}:rl:{LIMIT}:*")
    return sorted(name.decode() for name in found)


async def rows(db: AsyncSession) -> int:
    counted = await db.scalar(select(func.count()).select_from(UsageEntry)) or 0
    await db.commit()
    return counted


def runners_tasks() -> list[str]:
    """The tasks of this process that a request of the gateway's runs under."""
    kinds = ("request-", "hang-up-", "hold-")
    return [task.get_name() for task in asyncio.all_tasks() if task.get_name().startswith(kinds)]


# --- The pace -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("pace", "said", "wait", "interval"),
    [
        (1, "1 chat completion", "60 seconds", "1m0s"),
        (3, "3 chat completions", "20 seconds", "20s"),
    ],
)
async def test_a_key_is_answered_its_pace_at_one_moment_and_refused_the_next_time(
    gateway: Gateway, lineup: Any, pace: int, said: str, wait: str, interval: str
) -> None:
    """In OpenAI's form, the status's own `code`, no `param`, `Retry-After` in seconds
    and `retry-after-ms` in milliseconds, nothing more of the problem it was raised as,
    and nothing that says not to try again: an SDK waits it out by itself. Each answer
    says what its take left: the first all but one, and an interval from full; the last
    none, and the whole minute; and the refusal the same, nothing taken."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), pace=pace)

    answered = [await opened.ask() for _ in range(pace)]
    refused = await opened.ask()

    assert [response.status_code for response in answered] == [200] * pace
    assert pace_headers(answered[0]) == openais_pace(pace, pace - 1, interval)
    assert pace_headers(answered[-1]) == openais_pace(pace, 0, "1m0s")
    assert refused.status_code == 429
    assert refused.headers["content-type"] == JSON
    assert refused.headers["retry-after"] == wait.split()[0]
    assert refused.headers["retry-after-ms"] == str(int(wait.split()[0]) * 1_000)
    assert pace_headers(refused) == openais_pace(pace, 0, "1m0s")
    assert "x-should-retry" not in refused.headers
    assert refused.json() == too_fast("Developer", said, wait)
    assert len(model.requests) == pace


async def test_a_wait_under_a_second_is_said_as_one(
    gateway: Gateway, lineup: Any, clock: Any, settings: Settings, valkey: Valkey
) -> None:
    """At a pace of 60 a minute, a token a second. The bucket is emptied through the
    limiter, under the app's prefix and the key's id, as 60 answered requests would,
    and the key asks 900 ms later: 100 ms before its next token, which rounded to the
    nearest second would be none. In milliseconds, as it is; and the bucket as it
    stands, none left, 59.1 s from full."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), pace=60)
    limiter = RateLimiter(valkey, prefix=f"{settings.valkey_prefix}:rl")
    for _ in range(60):
        taken = await limiter.spend(Take(LIMIT, opened.key.id, Rate(60, 60_000)), now=clock.now)
        assert taken == timedelta(0)
    clock.advance(milliseconds=900)

    refused = await opened.ask()

    assert refused.headers["retry-after"] == "1"
    assert refused.headers["retry-after-ms"] == "100"
    assert pace_headers(refused) == openais_pace(60, 0, "59.1s")
    assert refused.json() == too_fast("Developer", "60 chat completions", "1 second")


async def test_retry_after_is_the_wait_rounded_up_and_a_token_comes_back_when_it_is_over(
    gateway: Gateway, lineup: Any, clock: Any
) -> None:
    """Seven a minute: one token every 8,571 ms. Never 0 seconds, and once the wait is
    over one request is answered, and only one."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), pace=7)
    assert [(await opened.ask()).status_code for _ in range(7)] == [200] * 7
    waits = []

    for later_ms in (0, 5_000, 3_500):
        clock.advance(milliseconds=later_ms)
        refused = await opened.ask()
        assert refused.status_code == 429
        waits.append(refused.headers["retry-after"])
    clock.advance(milliseconds=71)
    once = await opened.ask()
    again = await opened.ask()

    assert waits == ["9", "4", "1"]
    assert refused.json()["error"]["message"].endswith(" Try again in 1 second.")
    assert once.status_code == 200, once.text
    assert (again.status_code, again.headers["retry-after"]) == (429, "9")


async def test_a_request_refused_for_its_pace_takes_nothing(
    gateway: Gateway, lineup: Any, clock: Any
) -> None:
    """Two a minute: one token every 30 s. However often it is asked again meanwhile, the
    wait is what it was, and the next token comes when it would have."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), pace=2)
    assert [(await opened.ask()).status_code for _ in range(2)] == [200, 200]

    refused = [await opened.ask() for _ in range(3)]
    clock.advance(seconds=10)
    later = await opened.ask()
    clock.advance(seconds=20)
    then = await opened.ask()

    assert [(r.status_code, r.headers["retry-after"]) for r in refused] == [(429, "30")] * 3
    assert (later.status_code, later.headers["retry-after"]) == (429, "20")
    assert then.status_code == 200, then.text


async def test_a_refusal_for_its_pace_leaves_nothing_behind_and_says_nothing(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    settings: Settings,
    valkey: Valkey,
    db: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """No model asked, nothing held, no row of the ledger, nothing taken of the model's
    budget, no task of a request's, and no line in the log: a program can bring a refusal
    about at will, as fast as it asks. All but the log as the request before it left
    them; and one id made, as every request on the gateway is named as it comes in
    (ADR 0050), the one its answer says, and no other."""
    model = lineup.add("standard", TextDelta("Fine."), DONE, budget={"requests_a_minute": 10})
    catalog = lineup.catalog()
    # A session the usage can say: a plan without one has no window to read.
    plans = gateway.plans(catalog, 1, session_credits=100_000, week_credits=1_000_000)
    opened = await gateway.opened(catalog, plans=plans)
    assert (await opened.ask()).status_code == 200
    made = list(server_ids.made)

    with caplog.at_level(logging.DEBUG, logger="actio"):
        refused = await opened.ask()

    assert refused.json() == ONCE_A_MINUTE
    assert len(model.requests) == 1
    assert server_ids.made == [*made, server_ids.number(len(made) + 1)]
    assert refused.headers["x-request-id"] == str(server_ids.made[-1])
    assert await opened.session() == (17, 0)
    assert await rows(db) == 1
    budget = catalog.get("standard").budget
    assert isinstance(budget, Budget)
    [bucket] = budget.buckets
    budgets = Budgets(valkey, prefix=f"{settings.valkey_prefix}:b")
    [wait] = await budgets.look((bucket, bucket.size), now=clock.now)
    # How long until the bucket is full again, in its requests: the first request's one.
    assert round(wait / timedelta(milliseconds=1) * bucket.size / bucket.period_ms) == 1
    assert runners_tasks() == []
    said = [record.getMessage() for record in caplog.records if record.name.startswith("actio")]
    assert said == []


async def test_each_key_has_its_own_pace(gateway: Gateway, lineup: Any) -> None:
    """Never its account's, nor its name's: a second key of the account, of the same
    name, is answered while the first is refused, and so is another account's."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    plans = gateway.plans(catalog, 1)
    opened = await gateway.opened(catalog, plans=plans)
    second = await opened.made("Script")
    elsewhere = await gateway.opened(catalog, plans=plans, account=ARDA)
    assert (await opened.ask()).status_code == 200

    refused = await opened.ask()
    by_the_second = await opened.ask(key=second)
    by_another_account = await elsewhere.ask()

    assert refused.json() == ONCE_A_MINUTE
    assert (by_the_second.status_code, by_another_account.status_code) == (200, 200)
    assert (await opened.ask(key=second)).json() == ONCE_A_MINUTE


async def test_requests_that_come_together_take_no_more_than_the_pace_between_them(
    gateway: Gateway, lineup: Any
) -> None:
    """Four a minute, and seven at the same moment: four answered, and three refused for
    their pace."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), pace=4)

    asking = [opened.asking() for _ in range(7)]
    responses = await asyncio.wait_for(asyncio.gather(*asking), PATIENCE_S)

    assert sorted(response.status_code for response in responses) == [200] * 4 + [429] * 3
    refused = [response.json() for response in responses if response.status_code == 429]
    assert refused == [too_fast("Developer", "4 chat completions", "15 seconds")] * 3
    assert len(model.requests) == 4


async def test_a_request_stamped_before_the_ones_answered_takes_the_last_token(
    gateway: Gateway, lineup: Any, clock: Any
) -> None:
    """Three a minute, two answered, then one stamped 30 ms before them, as the requests
    of a burst reach the limiter in another order than they arrived in: it is answered,
    with the bucket's last token, and the one after it, stamped with the two, is refused
    for the whole of the 20 s a token takes."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), pace=3)
    assert [(await opened.ask()).status_code for _ in range(2)] == [200, 200]

    clock.advance(milliseconds=-30)
    early = await opened.ask()
    clock.advance(milliseconds=30)
    behind = await opened.ask()

    assert early.status_code == 200, early.text
    assert behind.status_code == 429
    assert behind.headers["retry-after"] == "20"
    assert behind.json() == too_fast("Developer", "3 chat completions", "20 seconds")
    assert len(model.requests) == 3


async def test_an_answered_request_takes_one_token(
    gateway: Gateway, lineup: Any, clock: Any, settings: Settings, valkey: Valkey
) -> None:
    """Three a minute: after one request the bucket is full again one interval later,
    20 s, as Valkey holds it: that moment, and the moment it was written at, the
    request's, in milliseconds."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), pace=3)

    assert (await opened.ask()).status_code == 200

    [kept] = await paces_kept(valkey, settings)
    now_ms = (clock.now - EPOCH) // timedelta(milliseconds=1)
    assert await valkey.get(kept) == f"{now_ms + 20_000} {now_ms}".encode()


async def test_the_bucket_is_named_by_the_limit_and_a_hash_of_the_keys_id_alone(
    gateway: Gateway, lineup: Any, settings: Settings, valkey: Valkey
) -> None:
    """As every limit's, the bucket's name is the limit's and a hash of its subject,
    here the key's id: Valkey holds no key's id, prefix or name."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), pace=3)
    named = await opened.made("Nightly import")

    assert (await opened.ask(key=named)).status_code == 200

    hashed = hashlib.sha256(named.id.encode()).hexdigest()[:32]
    assert await paces_kept(valkey, settings) == [f"{settings.valkey_prefix}:rl:{LIMIT}:{hashed}"]
    held = [name.decode() for name in await valkey.keys(f"{settings.valkey_prefix}:*")]
    for told in (named.id, named.id.replace("-", ""), named.text[:12], named.name):
        assert not [name for name in held if told in name], told


@pytest.mark.parametrize(
    ("pace", "answered", "kept"), [(None, 25, 0), (20, 20, 1)], ids=["no pace", "a pace"]
)
async def test_a_plan_without_a_pace_refuses_nothing_and_asks_nothing_of_valkey(
    gateway: Gateway,
    lineup: Any,
    settings: Settings,
    valkey: Valkey,
    pace: int | None,
    answered: int,
    kept: int,
) -> None:
    """25 at one moment: without a pace each is answered, says nothing of a pace, and no
    key's bucket is kept; with one of 20, 20 are, each answer and refusal says what is
    left of it, and its bucket is there."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), pace=pace)

    responses = [await opened.ask() for _ in range(25)]

    assert [response.status_code for response in responses] == [200] * answered + [429] * (
        25 - answered
    )
    assert len(await paces_kept(valkey, settings)) == kept
    if pace is None:
        assert [pace_headers(response) for response in responses] == [{}] * 25
    else:
        assert [
            pace_headers(response)["x-ratelimit-remaining-requests"] for response in responses
        ] == [str(left) for left in range(19, -1, -1)] + ["0"] * 5


async def test_a_change_of_plan_holds_from_the_keys_next_request(
    gateway: Gateway, lineup: Any
) -> None:
    """Asked once on `dev`, three a minute, the key has two more there. Put on a plan of
    one a minute, its next request is refused, for what is left of the 20 s that one
    token takes on `dev`: the limiter takes a bucket's new size at once. Put on a plan
    without a pace, none is."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    catalog = lineup.catalog()
    beside = {
        "slow": {"title": "Slow", "api_keys": 2, "key_requests_a_minute": 1},
        "open": {"title": "Open", "api_keys": 2},
    }
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, 3, beside=beside))
    assert (await opened.ask()).status_code == 200

    await opened.put_on("slow")
    slowed = await opened.ask()
    await opened.put_on("open")
    opened_up = [await opened.ask() for _ in range(5)]

    assert slowed.json() == too_fast("Slow", "1 chat completion", "20 seconds")
    assert [response.status_code for response in opened_up] == [200] * 5


async def test_the_gateways_other_routes_and_get_api_key_take_nothing_of_the_pace(
    gateway: Gateway, lineup: Any
) -> None:
    """More of each than the pace, one a minute, before a chat completion, which is
    answered, and the next refused. None says anything of the pace in its headers."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), pace=1)

    for path in ("/v1/models", "/v1/models/standard", "/api/key"):
        for _ in range(3):
            read = await opened.program.get(path, headers=bearer(opened.key.text))
            assert read.status_code == 200, path
            assert pace_headers(read) == {}, path
    answered = await opened.ask()
    refused = await opened.ask()

    assert answered.status_code == 200, answered.text
    assert refused.json() == ONCE_A_MINUTE


async def test_a_streamed_request_refused_for_its_pace_is_a_status_and_never_a_stream(
    gateway: Gateway, lineup: Any
) -> None:
    """As every refusal before a model is asked: nothing was asked. The stream says what
    its take left from its start, in its headers, and the refusal the same."""
    lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), pace=1)

    streamed = await opened.ask(asked(stream=True))
    refused = await opened.ask(asked(stream=True))

    assert (streamed.status_code, streamed.headers["content-type"]) == (200, STREAM)
    assert pace_headers(streamed) == openais_pace(1, 0, "1m0s")
    assert refused.status_code == 429
    assert refused.headers["content-type"] == JSON
    assert refused.headers["retry-after-ms"] == "60000"
    assert pace_headers(refused) == openais_pace(1, 0, "1m0s")
    assert refused.json() == ONCE_A_MINUTE


async def test_without_valkey_a_key_with_a_pace_is_refused_and_its_model_not_asked(
    gateway: Gateway, lineup: Any, settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    """As every limit: an outage must not be the moment a pace is off. The 503 in
    OpenAI's form, and the limiter's warning, which names no key."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    cut_off = settings.model_copy(update={"valkey_url": SecretStr("valkey://127.0.0.1:1/0")})
    opened = await gateway.opened(lineup.catalog(), pace=60, program_settings=cut_off)

    with caplog.at_level(logging.WARNING, logger="actio"):
        response = await opened.ask()

    assert response.status_code == 503
    assert response.headers["content-type"] == JSON
    assert response.json() == openais(
        "This can't be done right now. Try again in a moment.",
        kind="service_unavailable_error",
        code=None,
    )
    # Nothing was counted, so nothing of the bucket is known to say.
    assert pace_headers(response) == {}
    assert "retry-after-ms" not in response.headers
    assert model.requests == []
    said = [record.getMessage() for record in caplog.records if record.name.startswith("actio")]
    assert "rate limits: Valkey is unreachable (ConnectionError)" in said
    for told in (opened.key.id, opened.key.id.replace("-", ""), opened.key.text[:12]):
        assert told not in caplog.text


# --- What takes a token, and what doesn't ---------------------------------------------


@pytest.mark.parametrize(
    "refusal",
    [
        "no key",
        "a key no row has",
        "a plan that allows no keys",
        "a body of the wrong form",
        "a member refused by name",
        "a model nobody offers",
    ],
)
async def test_a_request_refused_before_its_model_is_found_takes_nothing_of_the_pace(
    gateway: Gateway, lineup: Any, refusal: str
) -> None:
    """Each refused three times, at a pace of one a minute, saying nothing of the pace:
    the next request is answered, and the one after it refused, which shows the pace in
    force."""
    model = lineup.add("standard", TextDelta("Fine."), DONE)
    opened = await gateway.opened(lineup.catalog(), pace=1)
    with_the_key = bearer(opened.key.text)
    match refusal:
        case "no key":
            sent, status = {"json": asked()}, 401
        case "a key no row has":
            sent, status = {"json": asked(), "headers": bearer(never_made())}, 401
        case "a plan that allows no keys":
            await opened.put_on(None)  # the accounts' plan, `member`
            sent, status = {"json": asked(), "headers": with_the_key}, 403
        case "a body of the wrong form":
            sent, status = {"json": asked(messages=[]), "headers": with_the_key}, 400
        case "a member refused by name":
            sent, status = {"json": asked(n=2), "headers": with_the_key}, 400
        case _:
            sent, status = {"json": asked(model="zeppelin"), "headers": with_the_key}, 404

    for _ in range(3):
        response = await asyncio.wait_for(opened.program.post(COMPLETIONS, **sent), PATIENCE_S)
        assert response.status_code == status, response.text
        assert pace_headers(response) == {}
    await opened.put_on("dev")
    answered = await opened.ask()
    refused = await opened.ask()

    assert answered.status_code == 200, answered.text
    assert refused.json() == ONCE_A_MINUTE
    assert len(model.requests) == 1


CANT_REASON = (
    'This model can\'t reason before it answers: leave `reasoning_effort` out, or send "none".'
)


@pytest.mark.parametrize(
    "refusal",
    [
        "a model that isn't ready",
        "reasoning asked of a model that can't",
        "a usage limit reached",
        "a refusal for now",
        "a model that failed",
    ],
)
async def test_a_request_past_its_models_name_takes_its_token_whatever_its_answer(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    settings: Settings,
    valkey: Valkey,
    refusal: str,
) -> None:
    """At a pace of one a minute: each is answered as it was before keys had a pace, and
    the same request after it is refused for its pace, which a request that took nothing
    would not be."""
    body = asked()
    more: dict[str, Any] = {}
    said: Any = None  # for a refusal for now, its words say its wait, read below
    match refusal:
        case "a model that isn't ready":
            lineup.add("standard", state="unreachable")
            status = 503
            said = openais(
                "This model's server can't be reached.", kind="service_unavailable_error", code=None
            )
        case "reasoning asked of a model that can't":
            lineup.add("standard", TextDelta("Never."), DONE, thinking=False)
            body = asked(reasoning_effort="low")
            status = 400
            said = openais(
                CANT_REASON, kind="invalid_request_error", code=None, param="reasoning_effort"
            )
        case "a usage limit reached":
            lineup.add("standard", TextDelta("Never."), DONE)
            more = {"session_credits": 10, "week_credits": 100}
            status = 429
            said = openais(
                "This request alone needs more than the plan of this key's account allows in a"
                " session.",
                kind="rate_limit_error",
                code="insufficient_quota",
            )
        case "a refusal for now":
            lineup.add("standard", TextDelta("Never."), DONE, budget={"requests_a_minute": 10})
            status = 429
        case _:
            lineup.add("standard", ProviderError("broken"))
            status = 502
            said = openais("The model's server failed.", kind="server_error", code=None)
    catalog = lineup.catalog()
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, 1, **more))
    if refusal == "a refusal for now":
        budget = catalog.get("standard").budget
        assert isinstance(budget, Budget)
        budgets = Budgets(valkey, prefix=f"{settings.valkey_prefix}:b")
        await budgets.add(*((bucket, bucket.size) for bucket in budget.buckets), now=clock.now)
        [limit] = budget.buckets
        seconds = max(1, math.ceil(limit.period_ms * 1_000 // limit.size / 1_000_000))
        said = openais(
            "This model can't take this request right now: this installation has reached a"
            f" limit of its models' providers. Try again in {seconds} seconds.",
            kind="rate_limit_error",
            code="rate_limit_exceeded",
        )

    first = await opened.ask(body)
    again = await opened.ask(body)

    assert first.status_code == status
    assert first.json() == said
    assert again.json() == ONCE_A_MINUTE


# --- What an answer says of the pace --------------------------------------------------

WEATHER: dict[str, Any] = {
    "type": "function",
    "function": {"name": "get_weather", "parameters": {"type": "object", "properties": {}}},
}
"""A tool a program offers, as OpenAI's API takes one."""

PAST_THE_PACE: dict[str, int] = {
    "a whole answer": 200,
    "a streamed answer": 200,
    "its number under way": 429,
    "none ready": 503,
    "reasoning asked of a model that can't": 400,
    "tools offered to a model that can't call them": 400,
    "a refusal for now": 429,
    "a usage limit reached": 429,
    "Valkey away at its place": 503,
    "the usage counters away": 503,
    "a model that failed": 502,
    "a model that took too long": 504,
    "a call required and not made": 502,
    "a row that couldn't be written": 503,
}
"""Each way a request that took its token of the pace can end, by its status."""


@pytest.mark.parametrize("pace", [3, None], ids=["a pace", "no pace"])
@pytest.mark.parametrize("case", PAST_THE_PACE)
async def test_every_answer_past_the_take_says_what_it_left_and_none_without_a_pace(
    gateway: Gateway,
    lineup: Any,
    clock: Any,
    server_ids: Any,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    pace: int | None,
) -> None:
    """At three a minute, the first request: answered or refused, failed or ended by a
    store that couldn't be reached, its answer says what its take left, two tokens and a
    bucket full again in 20 s, beside its own headers, in OpenAI's names alone. Refused
    for the number, it is the second, the first under way: one left, 40 s. On a plan
    without a pace, the same answer says nothing of one. Either way, it names its request
    in one line of `x-request-id`, by the id the app made next as it came in, and says no
    `request-id` (ADR 0050)."""
    hold = asyncio.Event()
    script: list[Any] = [TextDelta("Fine."), DONE]
    body = asked()
    more: dict[str, Any] = {}
    kind: dict[str, Any] = {}
    match case:
        case "a streamed answer":
            body = asked(stream=True)
        case "its number under way":
            script = [hold, TextDelta("Fine."), DONE]
            more = {"key_answers_at_once": 1}
        case "none ready":
            kind = {"state": "unreachable"}
        case "reasoning asked of a model that can't":
            body = asked(reasoning_effort="low")
        case "tools offered to a model that can't call them":
            kind = {"tools": False}
            body = asked(tools=[WEATHER])
        case "a usage limit reached":
            more = {"session_credits": 10, "week_credits": 100}
        case "Valkey away at its place":
            more = {"key_answers_at_once": 4}
        case "a model that failed":
            script = [ProviderError("broken")]
        case "a model that took too long":
            script = [TookTooLongError("slow")]
        case "a call required and not made":
            body = asked(tools=[WEATHER], tool_choice="required")
    model = lineup.add("standard", *script, **kind)
    catalog = lineup.catalog()
    if case == "a refusal for now":
        catalog.get("standard").own_wait.told(clock.now + timedelta(seconds=49))
    opened = await gateway.opened(catalog, plans=gateway.plans(catalog, pace, **more))
    match case:
        case "Valkey away at its place":
            monkeypatch.setattr(AtOnce, "take", unanswered(AtOnceUnavailableError))
        case "the usage counters away":
            monkeypatch.setattr(UsageLimits, "reserve", unanswered(UsageUnavailableError))
        case "a row that couldn't be written":
            monkeypatch.setattr(UsageLimits, "record", cannot_write)
    under_way = None
    if case == "its number under way":
        under_way = opened.asking()
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
    request_id = server_ids.number(len(server_ids.made) + 1)

    try:
        response = await opened.ask(body)
    finally:
        hold.set()
    if under_way is not None:
        assert (await asyncio.wait_for(under_way, PATIENCE_S)).status_code == 200

    assert response.status_code == PAST_THE_PACE[case], response.text
    assert response.headers.get_list("x-request-id") == [str(request_id)]
    assert "request-id" not in response.headers
    if pace is None:
        assert pace_headers(response) == {}
    elif case == "its number under way":
        assert pace_headers(response) == openais_pace(3, 1, "40s")
    else:
        assert pace_headers(response) == openais_pace(3, 2, "20s")
    # Only the pace's own refusal says its wait in milliseconds; a problem's own headers
    # stay as they were.
    assert "retry-after-ms" not in response.headers
    if case == "a refusal for now":
        assert response.headers["retry-after"] == "49"
    if case in ("a usage limit reached", "a call required and not made"):
        assert response.headers["x-should-retry"] == "false"


def unanswered(error: type[Exception]) -> Any:
    """A stand-in for a call that Valkey doesn't answer: it raises `error`, from the
    client's own, as the real call does then."""

    async def fails(*_args: Any, **_kwargs: Any) -> Any:
        raise error from ConnectionError("gone")

    return fails


def cannot_write(*_args: Any, **_kwargs: Any) -> Any:
    """A stand-in for writing a request's row of the ledger, whose database is gone."""
    raise OperationalError("INSERT INTO usage_ledger", None, OSError("connection lost"))


def test_a_problems_own_headers_are_left_as_they_were_made() -> None:
    """A problem's headers may be a dict that outlives its request, as the 401s' is: what
    a take left of one key's pace is put beside them in a new one, and never into
    theirs, where the next request's answer would say it too."""
    shared = {"x-should-retry": "false"}
    problem = Problem(429, "Refused.", headers=shared, limit="key_pace")

    the_gateway._said_beside(problem, openais_pace(3, 2, "20s"))

    assert problem.headers == {"x-should-retry": "false", **openais_pace(3, 2, "20s")}
    assert shared == {"x-should-retry": "false"}


async def test_a_request_a_shutdown_ends_says_what_its_take_left(
    open_app: Any,
    settings: Settings,
    migrated: str,
    lineup: Any,
    plans_with: Any,
    db: AsyncSession,
) -> None:
    """Answered 503, as after any shutdown, with what its take left of the pace."""
    assert migrated
    never = asyncio.Event()
    model = lineup.add("standard", TextDelta("Half an "), never, DONE)
    plans = plans_with(plans={"dev": developer(3)}, models=lineup.names)
    async with (
        asyncio.timeout(PATIENCE_S),
        open_app(settings, catalog=lineup.catalog(), plans=plans) as program,
    ):
        assert (await program.post("/api/account", json=DENIZ)).status_code == 201
        await accounts.put_on_plan(db, email=DENIZ["email"], plan="dev")
        await db.commit()
        made = await program.post(
            "/api/keys", json={"name": "Script", "password": DENIZ["password"]}
        )
        assert made.status_code == 201, made.text
        program.cookies.clear()
        asking = asyncio.create_task(
            program.post(COMPLETIONS, json=asked(), headers=bearer(made.json()["key"]))
        )
        await asyncio.wait_for(model.waiting.wait(), PATIENCE_S)
        # Leaving the block is the shutdown.
    response = await asyncio.wait_for(asking, PATIENCE_S)

    assert response.status_code == 503
    assert response.json()["error"]["message"].startswith("This server is stopping")
    assert pace_headers(response) == openais_pace(3, 2, "20s")


@pytest.mark.parametrize(
    ("until", "said"),
    [
        (timedelta(0), "0s"),
        (timedelta(milliseconds=1), "1ms"),
        (timedelta(milliseconds=250), "250ms"),
        (timedelta(milliseconds=999), "999ms"),
        (timedelta(seconds=1), "1s"),
        (timedelta(milliseconds=1_500), "1.5s"),
        (timedelta(milliseconds=1_050), "1.05s"),
        (timedelta(milliseconds=1_001), "1.001s"),
        (timedelta(seconds=20), "20s"),
        (timedelta(milliseconds=59_999), "59.999s"),
        (timedelta(minutes=1), "1m0s"),
        (timedelta(milliseconds=60_500), "1m0.5s"),
        (timedelta(minutes=2, seconds=10), "2m10s"),
        (timedelta(minutes=59, milliseconds=59_999), "59m59.999s"),
        (timedelta(hours=1), "1h0m0s"),
        (timedelta(hours=2, minutes=3, milliseconds=4_100), "2h3m4.1s"),
        (timedelta(hours=30), "30h0m0s"),
        (timedelta(microseconds=1_500), "1ms"),
    ],
)
def test_how_long_until_a_bucket_is_full_is_said_in_gos_notation(
    until: timedelta, said: str
) -> None:
    """As OpenAI's API says it, and Groq's: at whole milliseconds, what is under one
    passed over."""
    assert openai_format.reset_after(until) == said
