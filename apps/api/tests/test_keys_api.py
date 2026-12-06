"""API keys over HTTP: making, listing and revoking them in a session, and a request that
carries one recognized as its account, as long as the account's plan allows keys.

No key is written in this file: each is made when the test runs, through the routes,
or drawn as a key is, for one that no row has."""

import asyncio
import re
import secrets
import string
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import argon2.profiles
import httpx
import psycopg
import pytest
from argon2 import PasswordHasher
from pydantic import SecretStr
from sqlalchemy import event, func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncSession

from actio.api.keys import REVOKED_LISTED
from actio.core.database import create_engine, create_session_factory
from actio.core.ids import new_id
from actio.core.rate_limit import Rate
from actio.core.settings import Settings
from actio.identity import accounts, keys
from actio.identity.models import ApiKey
from actio.identity.passwords import Passwords
from actio.usage.plans import Plans

pytestmark = pytest.mark.anyio

PROBLEM = "application/problem+json"
PATIENCE_S = 5.0
DENIZ = {"email": "deniz@example.com", "password": "a long password"}
ECE = {"email": "ece@example.com", "password": "another long password"}
DEV = {"dev": {"title": "Developer", "api_keys": 2}}
"""A plan beside the tests' two, `guest` and `member`, which allow no keys: two at once."""
GUESTS_WITH_KEYS = {"title": "Guest", "api_keys": 2}
"""The guests' plan, in the place of the tests' own, as a file that gives guests keys."""
ROOMY = {"dev": {"title": "Developer", "api_keys": 10}}
"""`dev` with room for more keys than a test's attempts allow it to make."""
GUESS = "a guess at the password"
"""A password that is no account's."""
WRONG_PASSWORD = "The password is wrong."

FORM = re.compile(r"act_[0-9A-Za-z]{8}_[0-9A-Za-z]{43}")
"""A key's form, as ADR 0033 states it."""

UNKNOWN = "This API key isn't known: it may be mistyped, or revoked."
NO_KEY = (
    "This needs an API key, sent as Authorization: Bearer followed by the key, or in"
    " x-api-key. An account makes one with POST /api/keys."
)
TWO_KEYS = (
    "This request carries two different API keys, one in Authorization and one in"
    " x-api-key. Send one of them."
)
NO_SUCH_KEY = "You have no API key with this id, or it is revoked already."


def attempts(settings: Settings, rate: str) -> Settings:
    """These settings with the password attempts for one account at `rate`, such as
    `"2/hour"`: what logins, changes of the password and makings of a key share."""
    return settings.model_copy(update={"limit_logins_per_email": Rate.parse(rate)})


class CountingPasswords(Passwords):
    """The cheap hasher, counting how many passwords it was asked to check."""

    def __init__(self) -> None:
        super().__init__(PasswordHasher.from_parameters(argon2.profiles.CHEAPEST))
        self.checked = 0

    async def verify(self, password_hash: str | None, password: str) -> bool:
        self.checked += 1
        return await super().verify(password_hash, password)


def never_made() -> str:
    """A text of a key's form that no key has: drawn now, as a key is."""
    drawn = string.ascii_letters + string.digits

    def run(length: int) -> str:
        return "".join(secrets.choice(drawn) for _ in range(length))

    return f"act_{run(8)}_{run(43)}"


class Keys:
    """Browsers and programs on apps that share this test's database, its clock and its
    plans: an account signs up in a browser, and a program carries a key, with no
    cookie. The apps check passwords with `passwords`, or the tests' cheap hasher."""

    def __init__(
        self,
        start_app: Any,
        settings: Settings,
        plans: Plans,
        db: AsyncSession,
        passwords: Passwords | None = None,
    ) -> None:
        self.start_app = start_app
        self.settings = settings
        self.plans = plans
        self.db = db
        self.passwords = passwords
        self._program: httpx.AsyncClient | None = None
        self._password_of: dict[httpx.AsyncClient, str] = {}

    async def browser(self) -> httpx.AsyncClient:
        client: httpx.AsyncClient = await self.start_app(
            self.settings, plans=self.plans, passwords=self.passwords
        )
        return client

    async def account(
        self, who: dict[str, str] = DENIZ, plan: str | None = "dev"
    ) -> httpx.AsyncClient:
        """A browser logged in to a new account, on `plan` of its own, unless `None`."""
        browser = await self.browser()
        signed_up = await browser.post("/api/account", json=who)
        assert signed_up.status_code == 201, signed_up.text
        self._password_of[browser] = who["password"]
        if plan is not None:
            await self.put_on(who, plan)
        return browser

    def making(self, browser: httpx.AsyncClient, name: str = "Script") -> dict[str, str]:
        """The body that makes a key called `name` in `browser`, with the password of the
        account it signed up as."""
        return {"name": name, "password": self._password_of[browser]}

    async def put_on(self, who: dict[str, str], plan: str | None) -> None:
        """Put the account on `plan` of its own, as `actio plan` does, or with `None`
        take its own plan away."""
        await accounts.put_on_plan(self.db, email=who["email"], plan=plan)
        await self.db.commit()

    async def made(self, browser: httpx.AsyncClient, name: str = "Script") -> dict[str, Any]:
        response = await browser.post("/api/keys", json=self.making(browser, name))
        assert response.status_code == 201, response.text
        made: dict[str, Any] = response.json()
        return made

    async def listed(self, browser: httpx.AsyncClient) -> dict[str, Any]:
        response = await browser.get("/api/keys")
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        return body

    async def use(self, key: str) -> httpx.Response:
        """`GET /api/key` from a program that has no cookie, with `key` as a bearer."""
        return await self.sent({"Authorization": f"Bearer {key}"})

    async def sent(self, headers: dict[str, str]) -> httpx.Response:
        """`GET /api/key` from a program that has no cookie, with these headers."""
        if self._program is None:
            self._program = await self.browser()
        assert not self._program.cookies
        return await self._program.get("/api/key", headers=headers)

    async def count(self) -> int:
        found = await self.db.scalar(select(func.count()).select_from(ApiKey))
        await self.db.commit()
        return found or 0


@pytest.fixture
def lot(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> Keys:
    """An app whose plan `dev` allows two keys, on this test's migrated database."""
    assert migrated == settings.database_url.get_secret_value()
    return Keys(start_app, settings, plans_with(plans=DEV), db)


# --- Making, listing and revoking -----------------------------------------------------


async def test_a_key_is_made_and_shown_whole_this_once(
    lot: Keys, server_ids: Any, clock: Any
) -> None:
    browser = await lot.account()

    response = await browser.post("/api/keys", json=lot.making(browser, "  Nightly export  "))
    listed = await lot.listed(browser)

    assert response.status_code == 201
    made = response.json()
    key = made.pop("key")
    assert FORM.fullmatch(key), key[:12]
    assert (
        made
        == {
            "id": str(server_ids.number(1)),
            "name": "Nightly export",  # without the spaces around it
            "prefix": key[:12],
            "created_at": "2026-11-10T12:00:00Z",
            "last_used_at": None,
            "spent": {"credits": 0, "requests": 0},
        }
    )
    assert clock.now.isoformat() == "2026-11-10T12:00:00+00:00"
    assert listed == {"keys": [made], "at_most": 2, "revoked": [], "more_revoked": False}
    assert key[12:] not in str(listed)


async def test_keys_are_listed_oldest_first_and_two_may_share_a_name(lot: Keys, clock: Any) -> None:
    browser = await lot.account()
    first = await lot.made(browser)
    clock.advance(minutes=5)
    second = await lot.made(browser)

    listed = await lot.listed(browser)

    assert [key["id"] for key in listed["keys"]] == [first["id"], second["id"]]
    assert [key["name"] for key in listed["keys"]] == ["Script", "Script"]
    assert first["key"] != second["key"]


@pytest.mark.parametrize(
    "name", ["", "   ", "x" * 65, 7], ids=["empty", "spaces", "too long", "a number"]
)
async def test_a_key_needs_a_name_of_1_to_64_characters(lot: Keys, name: object) -> None:
    browser = await lot.account()

    refused = await browser.post("/api/keys", json=lot.making(browser) | {"name": name})
    longest = await browser.post("/api/keys", json=lot.making(browser, "x" * 64))

    assert refused.status_code == 422
    assert [error["where"] for error in refused.json()["errors"]] == ["body.name"]
    assert longest.status_code == 201
    assert await lot.count() == 1


async def test_a_revoked_key_is_answered_as_one_that_never_was(lot: Keys) -> None:
    """At `GET /api/key` and at the gateway, in the same words and with the same header,
    though its row is kept: the list says it under `revoked`. Revoked a second time, it is
    the 404 of a key the account doesn't have."""
    browser = await lot.account()
    made = await lot.made(browser)
    worked = await lot.use(made["key"])
    program = await lot.browser()

    revoked = await browser.delete(f"/api/keys/{made['id']}")
    after = await lot.use(made["key"])
    never = await lot.use(never_made())
    at_the_gateway, never_at_the_gateway = [
        await program.get("/v1/models", headers={"Authorization": f"Bearer {key}"})
        for key in (made["key"], never_made())
    ]
    again = await browser.delete(f"/api/keys/{made['id']}")
    listed = await lot.listed(browser)

    assert worked.status_code == 200
    assert revoked.status_code == 204
    assert (after.status_code, after.json()["detail"]) == (401, UNKNOWN)
    assert after.json() == never.json()
    assert after.headers["www-authenticate"] == "Bearer"
    assert at_the_gateway.status_code == 401
    assert at_the_gateway.headers["www-authenticate"] == "Bearer"
    assert at_the_gateway.json()["error"]["message"] == UNKNOWN
    assert at_the_gateway.json() == never_at_the_gateway.json()
    assert (again.status_code, again.json()["detail"]) == (404, NO_SUCH_KEY)
    assert listed["keys"] == []
    assert [key["id"] for key in listed["revoked"]] == [made["id"]]


async def test_another_accounts_key_is_not_revoked_and_still_works(lot: Keys) -> None:
    deniz = await lot.account(DENIZ)
    ece = await lot.account(ECE)
    made = await lot.made(deniz)

    refused = await ece.delete(f"/api/keys/{made['id']}")
    still = await lot.use(made["key"])

    assert (refused.status_code, refused.headers["content-type"]) == (404, PROBLEM)
    assert refused.json()["detail"] == NO_SUCH_KEY
    assert still.status_code == 200
    ece_listed, deniz_listed = await lot.listed(ece), await lot.listed(deniz)
    assert (ece_listed["keys"], ece_listed["revoked"]) == ([], [])
    assert [key["id"] for key in deniz_listed["keys"]] == [made["id"]]
    assert deniz_listed["revoked"] == []


async def test_a_revoked_key_is_listed_with_every_member_by_the_tests_clock(
    lot: Keys, clock: Any
) -> None:
    """When it was revoked is the time of the request that revoked it, after it was made
    and last used; and the rest is as the key was."""
    browser = await lot.account()
    made = await lot.made(browser, "Nightly export")
    clock.advance(minutes=10)
    assert (await lot.use(made["key"])).status_code == 200
    await keys.spent(lot.db, key_id=uuid.UUID(made["id"]), credits=9)
    await lot.db.commit()
    clock.advance(hours=1)
    revoked = await browser.delete(f"/api/keys/{made['id']}")
    clock.advance(hours=1)

    listed = await lot.listed(browser)

    assert revoked.status_code == 204
    assert listed == {
        "keys": [],
        "at_most": 2,
        "revoked": [
            {
                "id": made["id"],
                "name": "Nightly export",
                "prefix": made["key"][:12],
                "created_at": "2026-11-10T12:00:00Z",
                "last_used_at": "2026-11-10T12:10:00Z",
                "spent": {"credits": 9, "requests": 1},
                "revoked_at": "2026-11-10T13:10:00Z",
            }
        ],
        "more_revoked": False,
    }


async def test_a_key_never_used_is_kept_and_listed_when_revoked(lot: Keys) -> None:
    browser = await lot.account()
    made = await lot.made(browser)

    revoked = await browser.delete(f"/api/keys/{made['id']}")
    listed = await lot.listed(browser)

    assert revoked.status_code == 204
    assert listed["keys"] == []
    [kept] = listed["revoked"]
    assert (kept["id"], kept["last_used_at"], kept["spent"]) == (
        made["id"],
        None,
        {"credits": 0, "requests": 0},
    )


async def test_a_revoked_key_counts_for_nothing_against_the_plans_number(lot: Keys) -> None:
    """Of a plan of two: at the number, a key revoked makes room for another; with more
    revoked than the number, two more are made, and a third is refused, counting two."""
    browser = await lot.account()
    first, second = await lot.made(browser, "First"), await lot.made(browser, "Second")
    assert (await browser.delete(f"/api/keys/{first['id']}")).status_code == 204
    third = await lot.made(browser, "Third")
    for made in (second, third):
        assert (await browser.delete(f"/api/keys/{made['id']}")).status_code == 204
    await lot.made(browser, "Fourth")
    await lot.made(browser, "Fifth")

    refused = await browser.post("/api/keys", json=lot.making(browser, "Sixth"))
    listed = await lot.listed(browser)

    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        'You have 2 API keys, as many as your plan, "Developer", allows. Revoke one to make'
        " another.",
    )
    assert [key["name"] for key in listed["keys"]] == ["Fourth", "Fifth"]
    assert sorted(key["name"] for key in listed["revoked"]) == ["First", "Second", "Third"]


async def test_the_list_says_the_keys_revoked_last_up_to_its_number_and_whether_there_are_more(
    lot: Keys, clock: Any
) -> None:
    """`REVOKED_LISTED` of them, 50, the one revoked last first: with as many revoked, all
    of them and no more; with one more, the one revoked first is left out. The keys are
    made and revoked by the rule, a minute apart, which is quicker than by the routes."""
    browser = await lot.account()
    me = uuid.UUID((await browser.get("/api/me")).json()["id"])

    async def revoked_one(minutes: int) -> str:
        _, row = await keys.make(
            lot.db, user_id=me, name="Script", at_most=1, key_id=new_id(), now=clock.now
        )
        revoking_at = clock.now + timedelta(minutes=minutes)
        assert await keys.revoke(lot.db, key_id=row.id, user_id=me, now=revoking_at)
        await lot.db.commit()
        return str(row.id)

    first = [await revoked_one(minutes) for minutes in range(REVOKED_LISTED)]
    as_many = await lot.listed(browser)
    one_more = await revoked_one(REVOKED_LISTED)
    past = await lot.listed(browser)

    assert REVOKED_LISTED == 50
    assert [key["id"] for key in as_many["revoked"]] == first[::-1]
    assert as_many["more_revoked"] is False
    assert [key["id"] for key in past["revoked"]] == [one_more, *first[:0:-1]]
    assert past["more_revoked"] is True
    assert past["keys"] == []


async def test_a_key_revoked_between_its_read_and_the_write_of_its_last_use_is_answered(
    lot: Keys, clock: Any, migrated: str
) -> None:
    """The request has read the key's row, and waits to write when the key was last used,
    while a revoking holds the row; once that is committed, the request writes to the
    row, which is there, and is answered as one that read its key before the revoking.
    The program's client lets a mistake of the app's out as the response a program would
    get, instead of raising it into the test: with the row deleted, as revoking did before
    ADR 0042, the write finds no row, and the answer is a 500. The key's next request is
    refused."""
    browser = await lot.account()
    made = await lot.made(browser)  # never used: the request writes when it was
    key_id = uuid.UUID(made["id"])
    me = uuid.UUID((await browser.get("/api/me")).json()["id"])
    opened = (await lot.browser())._transport
    assert isinstance(opened, httpx.ASGITransport)
    program = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=opened.app, raise_app_exceptions=False),
        base_url=lot.settings.public_url,
    )
    revoking_at = clock.now + timedelta(seconds=1)
    engine = create_engine(migrated)
    try:
        async with create_session_factory(engine)() as revoking, program:
            assert await keys.revoke(revoking, key_id=key_id, user_id=me, now=revoking_at)
            asking = asyncio.create_task(
                program.get("/api/key", headers={"Authorization": f"Bearer {made['key']}"})
            )
            try:
                await until_waiting_for_a_lock(lot.db, 1)
                waited = not asking.done()
                await revoking.commit()
                async with asyncio.timeout(PATIENCE_S):
                    answered = await asking
            finally:
                asking.cancel()  # whatever happened: nothing is left waiting
                await revoking.rollback()
    finally:
        await engine.dispose()
    row = await lot.db.scalar(
        select(ApiKey).where(ApiKey.id == key_id).execution_options(populate_existing=True)
    )
    await lot.db.commit()
    after = await lot.use(made["key"])

    assert waited
    assert answered.status_code == 200, answered.text
    assert answered.json()["id"] == made["id"]
    assert row is not None
    assert (row.revoked_at, row.key_hash, row.last_used_at) == (revoking_at, None, clock.now)
    assert (after.status_code, after.json()["detail"]) == (401, UNKNOWN)


async def test_the_list_beside_a_revoking_says_each_key_once(
    lot: Keys, clock: Any, migrated: str
) -> None:
    """A revoking is committed, from a connection of its own, right after the list's
    first statement that reads the keys' table, before anything else of the request
    runs. The list is of one moment, and says the key once, under `keys` or under
    `revoked`; the next one says it revoked. Read in two statements, the second found the
    key revoked while the session handed back its object from the first as it was. The
    browser's client lets a mistake of the app's out as the response a browser would
    get, instead of raising it into the test."""
    browser = await lot.account()
    made = await lot.made(browser)
    opened = browser._transport
    assert isinstance(opened, httpx.ASGITransport)
    beside = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=opened.app, raise_app_exceptions=False),
        base_url=lot.settings.public_url,
        cookies=browser.cookies,
    )
    revoked_after: list[str] = []

    def revoking_after_the_first_read(**executed: Any) -> None:
        statement = str(executed["statement"])
        if revoked_after or "FROM api_keys" not in statement:
            return
        with psycopg.connect(migrated) as revoking:  # committed as the block ends
            revoking.execute(
                "UPDATE api_keys SET revoked_at = %s, key_hash = NULL WHERE id = %s",
                (clock.now, uuid.UUID(made["id"])),
            )
        revoked_after.append(statement)

    event.listen(Engine, "after_cursor_execute", revoking_after_the_first_read, named=True)
    try:
        async with beside, asyncio.timeout(PATIENCE_S):
            answered = await beside.get("/api/keys")
    finally:
        event.remove(Engine, "after_cursor_execute", revoking_after_the_first_read)
    after = await lot.listed(browser)

    assert len(revoked_after) == 1
    assert answered.status_code == 200, answered.text
    listed = answered.json()
    assert [key["id"] for key in [*listed["keys"], *listed["revoked"]]] == [made["id"]]
    assert (after["keys"], [key["id"] for key in after["revoked"]]) == ([], [made["id"]])


# --- Recognizing a key ----------------------------------------------------------------


async def test_a_key_says_what_it_is_whose_and_on_which_plan(lot: Keys, clock: Any) -> None:
    browser = await lot.account()
    me = (await browser.get("/api/me")).json()
    made = await lot.made(browser, "Nightly export")
    clock.advance(hours=1)

    response = await lot.use(made["key"])

    assert response.status_code == 200
    assert response.json() == {
        "id": made["id"],
        "name": "Nightly export",
        "prefix": made["key"][:12],
        "created_at": "2026-11-10T12:00:00Z",
        "last_used_at": "2026-11-10T13:00:00Z",  # this very use
        "spent": {"credits": 0, "requests": 0},
        "account": {"id": me["id"], "email": "deniz@example.com"},
        "plan": {"id": "dev", "title": "Developer"},
        # This plan states neither, and sets no such limit.
        "limits": {"requests_a_minute": None, "answers_at_once": None},
    }


async def test_a_key_says_how_often_and_how_many_at_once_its_plan_lets_it_ask(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> None:
    """The plan's two numbers, as the plans file states them, each by its own name; and
    on another plan, from the key's next request, that plan's, the one it doesn't state
    empty."""
    assert migrated == settings.database_url.get_secret_value()
    stated = {
        "dev": DEV["dev"] | {"key_requests_a_minute": 60, "key_answers_at_once": 4},
        "slow": {"title": "Slow", "api_keys": 2, "key_requests_a_minute": 1},
    }
    lot = Keys(start_app, settings, plans_with(plans=stated), db)
    browser = await lot.account()
    made = await lot.made(browser)

    on_dev = await lot.use(made["key"])
    await lot.put_on(DENIZ, "slow")
    on_slow = await lot.use(made["key"])

    assert on_dev.json()["limits"] == {"requests_a_minute": 60, "answers_at_once": 4}
    assert on_slow.json()["plan"] == {"id": "slow", "title": "Slow"}
    assert on_slow.json()["limits"] == {"requests_a_minute": 1, "answers_at_once": None}


async def test_each_key_says_what_it_has_spent_as_its_row_has_it(lot: Keys) -> None:
    """In the account's list, and at `GET /api/key`, where a key says its own sums and
    never another's: here added to its row as the gateway adds them, by the rule."""
    deniz = await lot.account(DENIZ)
    ece = await lot.account(ECE)
    first, second = await lot.made(deniz, "First"), await lot.made(deniz, "Second")
    others = await lot.made(ece, "Ece's")
    for credits in (40, 3):
        await keys.spent(lot.db, key_id=uuid.UUID(first["id"]), credits=credits)
    await keys.spent(lot.db, key_id=uuid.UUID(others["id"]), credits=500)
    await lot.db.commit()

    listed = await lot.listed(deniz)
    asked_with = {
        made["name"]: (await lot.use(made["key"])).json()["spent"]
        for made in (first, second, others)
    }

    assert [(key["name"], key["spent"]) for key in listed["keys"]] == [
        ("First", {"credits": 43, "requests": 2}),
        ("Second", {"credits": 0, "requests": 0}),
    ]
    assert asked_with == {
        "First": {"credits": 43, "requests": 2},
        "Second": {"credits": 0, "requests": 0},
        "Ece's": {"credits": 500, "requests": 1},
    }


SENT: dict[str, Callable[[str], dict[str, str]]] = {
    "as a bearer": lambda key: {"Authorization": f"Bearer {key}"},
    "as a bearer, in lower case": lambda key: {"authorization": f"bearer {key}"},
    "as a bearer, in capitals": lambda key: {"Authorization": f"BEARER {key}"},
    "as a bearer, with spaces around it": lambda key: {"Authorization": f"Bearer   {key}  "},
    "in x-api-key": lambda key: {"x-api-key": key},
    "in x-api-key, with spaces around it": lambda key: {"x-api-key": f"  {key} "},
    "in both": lambda key: {"Authorization": f"Bearer {key}", "x-api-key": key},
    "in both, with spaces around one": lambda key: {
        "Authorization": f"Bearer {key}",
        "x-api-key": f" {key}  ",
    },
    "in x-api-key, beside another scheme": lambda key: {
        "Authorization": "Basic not-a-key",
        "x-api-key": key,
    },
}


@pytest.mark.parametrize("way", SENT)
async def test_a_key_is_recognized_however_it_is_sent(lot: Keys, way: str) -> None:
    browser = await lot.account()
    made = await lot.made(browser)

    response = await lot.sent(SENT[way](made["key"]))

    assert response.status_code == 200, response.text
    assert response.json()["id"] == made["id"]


async def test_two_different_keys_in_the_two_headers_are_refused(lot: Keys) -> None:
    """Though one of them works, and whichever it is."""
    browser = await lot.account()
    made = await lot.made(browser)

    refused = [
        await lot.sent({"Authorization": f"Bearer {made['key']}", "x-api-key": other})
        for other in (never_made(), "something else")
    ] + [await lot.sent({"Authorization": f"Bearer {never_made()}", "x-api-key": made["key"]})]

    for response in refused:
        assert response.status_code == 401
        assert response.json()["detail"] == TWO_KEYS


def not_of_a_keys_form() -> list[str]:
    """Texts that aren't a key's form, made from one that is."""
    key = never_made()
    return [
        "act_",
        "Bearer",
        key[:-1],  # a character short
        key + "x",  # one too many
        "Act_" + key[4:],
        key[:20] + "-" + key[21:],  # a sign a key never has
        key[:20] + "é" + key[21:],  # a letter that isn't ASCII
        key[:12] + "-" + key[13:],
    ]


async def test_a_text_that_isnt_a_keys_form_is_refused_without_the_database(
    client: httpx.AsyncClient,
) -> None:
    """The app of `client` has no database: a query would fail the request. Each text is
    sent as its UTF-8 bytes: a header's text is ASCII."""
    for sent in not_of_a_keys_form():
        for headers in (
            {b"x-api-key": sent.encode()},
            {b"Authorization": f"Bearer {sent}".encode()},
        ):
            response = await client.get("/api/key", headers=headers)

            assert (response.status_code, response.json()["detail"]) == (401, UNKNOWN), sent[:12]
            assert response.headers["www-authenticate"] == "Bearer"


async def test_a_sessions_cookie_is_no_key_and_a_key_is_no_session(lot: Keys) -> None:
    browser = await lot.account()
    made = await lot.made(browser)
    program = await lot.browser()
    as_bearer = {"Authorization": f"Bearer {made['key']}"}

    with_a_cookie = await browser.get("/api/key")
    with_a_key = [
        await program.post("/api/keys", json=lot.making(browser, "Another"), headers=as_bearer),
        await program.get("/api/keys", headers=as_bearer),
        await program.delete(f"/api/keys/{made['id']}", headers=as_bearer),
        await program.get("/api/keys", headers={"x-api-key": made["key"]}),
    ]

    assert (with_a_cookie.status_code, with_a_cookie.json()["detail"]) == (401, NO_KEY)
    for response in with_a_key:
        assert response.status_code == 401
        assert response.json()["detail"] == (
            "This needs a session. Start one with POST /api/session/guest."
        )
    assert [key["id"] for key in (await lot.listed(browser))["keys"]] == [made["id"]]


async def test_a_key_outlives_a_change_of_password_and_a_log_out_everywhere(lot: Keys) -> None:
    """Both end the account's sessions, and neither touches its keys: a key is revoked
    by itself (ADR 0010, revision "an API key outlives a change of password")."""
    browser = await lot.account()
    made = await lot.made(browser)

    changed = await browser.put(
        "/api/account/password",
        json={"current_password": DENIZ["password"], "new_password": "a longer password"},
    )
    after_the_change = await lot.use(made["key"])
    logged_out = await browser.delete("/api/sessions")
    after_the_log_out = await lot.use(made["key"])

    assert (changed.status_code, logged_out.status_code) == (204, 204)
    assert (after_the_change.status_code, after_the_log_out.status_code) == (200, 200)
    assert (await browser.get("/api/keys")).status_code == 401  # no session is left
    assert await lot.count() == 1


async def test_every_refusal_of_a_key_says_bearer_and_never_repeats_the_key(
    lot: Keys,
) -> None:
    browser = await lot.account()
    made = await lot.made(browser)
    revoked = await lot.made(browser, "Revoked")
    await browser.delete(f"/api/keys/{revoked['id']}")
    unknown, malformed = never_made(), made["key"][:-1] + "-"

    unauthorized = {
        "no key": await lot.sent({}),
        "an empty one": await lot.sent({"x-api-key": "  ", "Authorization": "Bearer"}),
        "one of no key's form": await lot.sent({"x-api-key": malformed}),
        "one no row has": await lot.use(unknown),
        "one revoked": await lot.use(revoked["key"]),
        "two different": await lot.sent(
            {"Authorization": f"Bearer {made['key']}", "x-api-key": unknown}
        ),
    }
    await lot.put_on(DENIZ, None)
    forbidden = await lot.use(made["key"])

    for why, response in unauthorized.items():
        assert response.status_code == 401, why
        assert response.headers["content-type"] == PROBLEM, why
        assert response.headers["www-authenticate"] == "Bearer", why
    assert forbidden.status_code == 403
    for response in [*unauthorized.values(), forbidden]:
        for sent in (made["key"], revoked["key"], unknown, malformed):
            assert sent[12:] not in response.text


# --- Who may have keys ----------------------------------------------------------------


async def test_a_guest_has_no_keys_and_cannot_make_one(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> None:
    """Whatever its plan says: here the guests' plan allows two. Whatever password is
    sent, nothing is checked: a guest has none."""
    assert migrated
    passwords = CountingPasswords()
    lot = Keys(start_app, settings, plans_with(plans={"guest": GUESTS_WITH_KEYS}), db, passwords)
    guest = await lot.browser()
    await guest.post("/api/session/guest")

    refused = await guest.post("/api/keys", json={"name": "Script", "password": GUESS})
    listed = await lot.listed(guest)

    assert (refused.status_code, refused.json()["detail"]) == (
        403,
        "A guest can't make API keys. Sign up first, with POST /api/account.",
    )
    assert listed == {"keys": [], "at_most": 0, "revoked": [], "more_revoked": False}
    assert await lot.count() == 0
    assert passwords.checked == 0


async def test_a_key_a_guests_row_was_given_by_hand_is_no_key(
    start_app: Any,
    settings: Settings,
    migrated: str,
    plans_with: Any,
    db: AsyncSession,
    clock: Any,
) -> None:
    """No route makes one, and it is answered as a key that isn't known all the same,
    whatever the guests' plan says: here it allows two."""
    assert migrated
    lot = Keys(start_app, settings, plans_with(plans={"guest": GUESTS_WITH_KEYS}), db)
    guest = await lot.browser()
    me = (await guest.post("/api/session/guest")).json()
    key, _ = await keys.make(
        db, user_id=uuid.UUID(me["id"]), name="By hand", at_most=2, key_id=new_id(), now=clock.now
    )
    await db.commit()

    refused = await lot.use(key)

    assert (refused.status_code, refused.json()["detail"]) == (401, UNKNOWN)
    assert refused.headers["www-authenticate"] == "Bearer"


async def test_an_account_whose_plan_allows_none_cannot_make_one(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> None:
    """With the right password and a wrong one alike: nothing is checked, and no attempt
    is counted, so the one attempt its address has left still logs it in."""
    assert migrated
    passwords = CountingPasswords()
    lot = Keys(start_app, attempts(settings, "1/hour"), plans_with(plans=DEV), db, passwords)
    browser = await lot.account(plan=None)  # the accounts' plan, `member`

    refused = [
        await browser.post("/api/keys", json=lot.making(browser)),
        await browser.post("/api/keys", json={"name": "Script", "password": GUESS}),
    ]
    listed = await lot.listed(browser)
    checked = passwords.checked
    logged_in = await (await lot.browser()).post("/api/session", json=DENIZ)

    for each in refused:
        assert (each.status_code, each.json()["detail"]) == (
            403,
            'Your plan, "Member", allows no API keys.',
        )
    assert listed == {"keys": [], "at_most": 0, "revoked": [], "more_revoked": False}
    assert await lot.count() == 0
    assert checked == 0
    assert logged_in.status_code == 200


async def test_an_account_at_its_plans_number_makes_no_more(lot: Keys) -> None:
    browser = await lot.account()
    made = [await lot.made(browser), await lot.made(browser)]

    refused = await browser.post("/api/keys", json=lot.making(browser, "A third"))

    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        'You have 2 API keys, as many as your plan, "Developer", allows. Revoke one to make'
        " another.",
    )
    assert [key["id"] for key in (await lot.listed(browser))["keys"]] == [key["id"] for key in made]
    assert await lot.count() == 2


async def test_an_account_with_the_one_key_its_plan_allows_is_told_of_one_key(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> None:
    assert migrated
    one = Keys(
        start_app, settings, plans_with(plans={"dev": {"title": "Developer", "api_keys": 1}}), db
    )
    browser = await one.account()
    await one.made(browser)

    refused = await browser.post("/api/keys", json=one.making(browser, "A second"))

    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        'You have 1 API key, as many as your plan, "Developer", allows. Revoke one to make'
        " another.",
    )
    assert await one.count() == 1


async def test_an_account_past_its_plans_number_is_told_how_many_to_revoke(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> None:
    """As after the plan's number was lowered under keys that were made before."""
    assert migrated
    roomy = Keys(
        start_app, settings, plans_with(plans={"dev": {"title": "Big", "api_keys": 4}}), db
    )
    browser = await roomy.account()
    for _ in range(4):
        await roomy.made(browser)
    lowered = Keys(
        start_app, settings, plans_with(plans={"dev": {"title": "Small", "api_keys": 1}}), db
    )
    again = await lowered.browser()  # the same session, on an app that read the new file
    again.cookies.set("actio_session", browser.cookies["actio_session"])

    refused = await again.post("/api/keys", json=roomy.making(browser, "A fifth"))

    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        'You have 4 API keys, and your plan, "Small", allows 1. Revoke 4 to make another.',
    )
    assert (await lowered.listed(again))["at_most"] == 1
    assert await roomy.count() == 4


async def test_an_account_taken_off_its_plan_has_its_keys_refused_listed_and_revocable(
    lot: Keys,
) -> None:
    """The plan is asked at every use of a key: taken off it, the account's keys stop
    working at their next request, and work again once it is put back."""
    browser = await lot.account()
    first, second = await lot.made(browser, "First"), await lot.made(browser, "Second")

    await lot.put_on(DENIZ, None)
    refused = await lot.use(first["key"])
    listed = await lot.listed(browser)
    revoked = await browser.delete(f"/api/keys/{second['id']}")
    await lot.put_on(DENIZ, "dev")
    back = await lot.use(first["key"])

    assert (refused.status_code, refused.json()["detail"]) == (
        403,
        'Your plan, "Member", allows no API keys.',
    )
    assert "www-authenticate" not in refused.headers
    assert [key["name"] for key in listed["keys"]] == ["First", "Second"]
    assert listed["at_most"] == 0
    assert revoked.status_code == 204
    assert back.status_code == 200
    assert back.json()["plan"] == {"id": "dev", "title": "Developer"}
    assert [key["name"] for key in (await lot.listed(browser))["keys"]] == ["First"]


async def test_an_account_on_a_plan_the_file_does_not_have_is_held_to_the_accounts_plan(
    lot: Keys,
) -> None:
    """The file was changed, and the account's row was not: the accounts' plan, which
    allows no keys, decides for its keys too."""
    browser = await lot.account()
    made = await lot.made(browser)

    await lot.put_on(DENIZ, "gold")
    used = await lot.use(made["key"])
    another = await browser.post("/api/keys", json=lot.making(browser, "Another"))

    assert (used.status_code, used.json()["detail"]) == (
        403,
        'Your plan, "Member", allows no API keys.',
    )
    assert (another.status_code, another.json()["detail"]) == (
        403,
        'Your plan, "Member", allows no API keys.',
    )
    assert (await lot.listed(browser))["at_most"] == 0


async def until_waiting_for_a_lock(db: AsyncSession, transactions: int) -> None:
    """Until `transactions` transactions on this test's database wait for a lock another
    holds, as Postgres says. With a time limit: the test fails if they never do."""
    async with asyncio.timeout(PATIENCE_S):
        while True:
            waiting = await db.scalar(
                text(
                    "SELECT count(DISTINCT pid) FROM pg_locks WHERE NOT granted AND pid IN"
                    " (SELECT pid FROM pg_stat_activity WHERE datname = current_database())"
                )
            )
            await db.commit()  # the next look starts from what the database has then
            if waiting == transactions:
                return
            await asyncio.sleep(0.01)


async def test_two_keys_made_at_once_one_short_of_the_plans_number_make_one(
    lot: Keys, migrated: str
) -> None:
    """Each request counts the account's keys after it has taken the account's row: the
    second counts once the first has committed, and finds its key."""
    browser = await lot.account()
    await lot.made(browser, "First")
    engine = create_engine(migrated)
    try:
        async with create_session_factory(engine)() as holder:
            await holder.execute(
                text("SELECT id FROM users WHERE email = :email FOR UPDATE"),
                {"email": DENIZ["email"]},
            )
            asked = [
                asyncio.create_task(browser.post("/api/keys", json=lot.making(browser, name)))
                for name in ("Second", "Also second")
            ]
            try:
                await until_waiting_for_a_lock(lot.db, 2)
                assert not any(task.done() for task in asked)
            finally:
                await holder.rollback()  # whatever happened: the row is let go
            async with asyncio.timeout(PATIENCE_S):
                answered = await asyncio.gather(*asked)
    finally:
        await engine.dispose()

    assert sorted(response.status_code for response in answered) == [201, 409]
    assert await lot.count() == 2


# --- The account's password, and its attempts ------------------------------------------


@pytest.fixture
def counted(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> Callable[[str], tuple[Keys, CountingPasswords]]:
    """Call with a rate of password attempts for one account, such as `"2/hour"`, for
    apps at that rate whose plan `dev` allows ten keys, and the hasher they check
    passwords with, which counts its checks."""
    assert migrated == settings.database_url.get_secret_value()

    def make(rate: str) -> tuple[Keys, CountingPasswords]:
        passwords = CountingPasswords()
        return Keys(start_app, attempts(settings, rate), plans_with(plans=ROOMY), db, passwords), (
            passwords
        )

    return make


async def test_a_key_asked_for_without_a_password_is_refused_for_its_form_and_costs_no_attempt(
    counted: Callable[[str], tuple[Keys, CountingPasswords]],
) -> None:
    """The 422, which names the member, and nothing is made or counted: the one attempt
    the account has then makes the key."""
    lot, passwords = counted("1/hour")
    browser = await lot.account()

    refused = await browser.post("/api/keys", json={"name": "Script"})
    made = await browser.post("/api/keys", json=lot.making(browser))

    assert refused.status_code == 422
    assert [error["where"] for error in refused.json()["errors"]] == ["body.password"]
    assert made.status_code == 201, made.text
    assert await lot.count() == 1
    assert passwords.checked == 1


async def test_a_wrong_password_makes_no_key_and_the_right_one_makes_one_that_works(
    lot: Keys, caplog: pytest.LogCaptureFixture
) -> None:
    """The 403 names the member that is wrong, so that a page can say it under its box,
    and holds nothing of what was sent, nor does the log."""
    browser = await lot.account()

    with caplog.at_level("DEBUG"):
        refused = await browser.post("/api/keys", json={"name": "Script", "password": GUESS})
    nothing = await lot.count()
    made = await lot.made(browser)

    assert refused.status_code == 403
    assert refused.headers["content-type"] == PROBLEM
    assert refused.json() == {
        "type": "about:blank",
        "title": "Forbidden",
        "status": 403,
        "detail": WRONG_PASSWORD,
        "errors": [{"where": "body.password", "problem": WRONG_PASSWORD}],
    }
    assert GUESS not in refused.text
    assert GUESS not in caplog.text
    assert nothing == 0
    assert (await lot.use(made["key"])).status_code == 200
    assert [key["id"] for key in (await lot.listed(browser))["keys"]] == [made["id"]]


async def test_a_making_its_accounts_attempts_refuse_is_never_checked_and_makes_nothing(
    counted: Callable[[str], tuple[Keys, CountingPasswords]],
) -> None:
    """Counted before the work, as a login is: with the account's one attempt spent by a
    wrong login elsewhere, the right password is refused too, unchecked."""
    lot, passwords = counted("1/hour")
    browser = await lot.account()
    elsewhere = await lot.browser()
    assert (await elsewhere.post("/api/session", json=DENIZ | {"password": GUESS})).status_code == (
        401
    )
    checked = passwords.checked

    refused = await browser.post("/api/keys", json=lot.making(browser))

    assert refused.status_code == 429
    assert refused.headers["content-type"] == PROBLEM
    assert refused.headers["retry-after"] == "3600"
    assert refused.json() == {
        "type": "about:blank",
        "title": "Too Many Requests",
        "status": 429,
        "detail": "Too many password attempts. Try again in 60 minutes.",
        "retry_after": 3600,
    }
    assert passwords.checked == checked == 1
    assert await lot.count() == 0


async def test_makings_spend_the_attempts_a_login_has_and_not_another_accounts(
    counted: Callable[[str], tuple[Keys, CountingPasswords]],
) -> None:
    lot, _ = counted("2/hour")
    deniz = await lot.account(DENIZ)
    await lot.account(ECE)
    await lot.made(deniz, "First")
    await lot.made(deniz, "Second")
    elsewhere = await lot.browser()

    deniz_logs_in = await elsewhere.post("/api/session", json=DENIZ)
    ece_logs_in = await elsewhere.post("/api/session", json=ECE)

    assert deniz_logs_in.status_code == 429
    assert deniz_logs_in.json()["detail"] == "Too many login attempts. Try again in 30 minutes."
    assert ece_logs_in.status_code == 200


async def test_a_making_takes_nothing_of_the_login_attempts_its_clients_address_has(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> None:
    """The account's own attempts alone, as a change of the password takes them: with
    one login an hour from an address, a making leaves that one to a login from it."""
    assert migrated == settings.database_url.get_secret_value()
    one_from_an_address = settings.model_copy(
        update={"limit_logins_per_address": Rate.parse("1/hour")}
    )
    lot = Keys(start_app, one_from_an_address, plans_with(plans=ROOMY), db)
    deniz = await lot.account(DENIZ)
    await lot.made(deniz, "First")
    elsewhere = await lot.browser()

    logs_in = await elsewhere.post("/api/session", json=DENIZ)
    once_more = await elsewhere.post("/api/session", json=DENIZ)

    assert logs_in.status_code == 200, logs_in.text
    # The address had the one: a second login from it is refused, so the limit held.
    assert once_more.status_code == 429


async def test_logins_and_a_change_of_the_password_spend_the_attempts_a_making_has(
    counted: Callable[[str], tuple[Keys, CountingPasswords]],
) -> None:
    """A wrong login elsewhere and a wrong current password leave the account no attempt
    to make a key with; another account makes its own."""
    lot, _ = counted("2/hour")
    deniz = await lot.account(DENIZ)
    ece = await lot.account(ECE)
    elsewhere = await lot.browser()
    wrong_login = await elsewhere.post("/api/session", json=DENIZ | {"password": GUESS})
    wrong_change = await deniz.put(
        "/api/account/password",
        json={"current_password": GUESS, "new_password": "a longer password still"},
    )

    refused = await deniz.post("/api/keys", json=lot.making(deniz))
    ece_makes = await ece.post("/api/keys", json=lot.making(ece))

    assert (wrong_login.status_code, wrong_change.status_code) == (401, 403)
    assert refused.status_code == 429
    assert refused.json()["detail"] == "Too many password attempts. Try again in 30 minutes."
    assert ece_makes.status_code == 201, ece_makes.text
    assert await lot.count() == 1


async def test_every_making_is_an_attempt_whether_its_password_is_right_or_wrong(
    counted: Callable[[str], tuple[Keys, CountingPasswords]],
) -> None:
    """Of three attempts an hour, a plan of ten keys: right, wrong and right spend them,
    and the next, with the right password, is refused before it is checked."""
    lot, passwords = counted("3/hour")
    browser = await lot.account()

    answers = [
        await browser.post("/api/keys", json=lot.making(browser)),
        await browser.post("/api/keys", json={"name": "Script", "password": GUESS}),
        await browser.post("/api/keys", json=lot.making(browser)),
        await browser.post("/api/keys", json=lot.making(browser)),
    ]

    assert [answer.status_code for answer in answers] == [201, 403, 201, 429]
    assert passwords.checked == 3
    assert await lot.count() == 2


async def test_a_making_whose_attempt_cant_be_counted_is_refused_and_makes_nothing(
    lot: Keys, start_app: Any, settings: Settings
) -> None:
    """Valkey away, the 503 in the limits' words, with the right password: an outage is
    not the moment the attempts go uncounted."""
    browser = await lot.account()
    cut_off = settings.model_copy(update={"valkey_url": SecretStr("valkey://127.0.0.1:1/0")})
    away: httpx.AsyncClient = await start_app(cut_off, plans=lot.plans)
    away.cookies.set("actio_session", browser.cookies["actio_session"])

    refused = await away.post("/api/keys", json=lot.making(browser))

    assert refused.status_code == 503
    assert refused.json()["detail"] == "This can't be done right now. Try again in a moment."
    assert await lot.count() == 0


async def test_the_password_is_checked_before_the_keys_are_counted(lot: Keys) -> None:
    """At the plan's number, a wrong password is its 403, and the right one the 409."""
    browser = await lot.account()
    await lot.made(browser, "First")
    await lot.made(browser, "Second")

    wrong = await browser.post("/api/keys", json={"name": "Third", "password": GUESS})
    right = await browser.post("/api/keys", json=lot.making(browser, "Third"))

    assert (wrong.status_code, wrong.json()["detail"]) == (403, WRONG_PASSWORD)
    assert right.status_code == 409
    assert await lot.count() == 2


async def test_a_password_longer_than_any_accounts_is_refused_for_its_form_unchecked(
    counted: Callable[[str], tuple[Keys, CountingPasswords]],
) -> None:
    """256 characters at the most, as at a login: one request can't make the server hash
    megabytes. One of 256 is checked, and wrong."""
    lot, passwords = counted("10/hour")
    browser = await lot.account()

    too_long = await browser.post("/api/keys", json={"name": "Script", "password": "x" * 257})
    checked = passwords.checked
    longest = await browser.post("/api/keys", json={"name": "Script", "password": "x" * 256})

    assert too_long.status_code == 422
    assert [error["where"] for error in too_long.json()["errors"]] == ["body.password"]
    assert checked == 0
    assert longest.status_code == 403
    assert passwords.checked == 1
    assert await lot.count() == 0


# --- When a key was last used ---------------------------------------------------------


async def test_last_used_is_empty_until_used_and_written_at_most_once_a_minute(
    lot: Keys, clock: Any
) -> None:
    browser = await lot.account()
    made = await lot.made(browser)

    async def last_used() -> str | None:
        [key] = (await lot.listed(browser))["keys"]
        used: str | None = key["last_used_at"]
        return used

    seen = [await last_used()]
    clock.advance(minutes=10)
    await lot.use(made["key"])
    seen.append(await last_used())
    clock.advance(seconds=59)
    await lot.use(made["key"])
    seen.append(await last_used())
    clock.advance(seconds=1)
    await lot.use(made["key"])
    seen.append(await last_used())

    assert seen == [
        None,
        "2026-11-10T12:10:00Z",
        "2026-11-10T12:10:00Z",  # within the minute
        "2026-11-10T12:11:00Z",
    ]


# --- The API's description ------------------------------------------------------------


async def test_the_routes_are_in_the_api_description(client: httpx.AsyncClient) -> None:
    description = (await client.get("/api/openapi.json")).json()
    paths = description["paths"]

    named = {
        (path, method): operation["operationId"]
        for path, methods in paths.items()
        for method, operation in methods.items()
        if path.startswith(("/api/keys", "/api/key"))
    }
    get_key = paths["/api/key"]["get"]

    assert named == {
        ("/api/keys", "post"): "make_key",
        ("/api/keys", "get"): "list_keys",
        ("/api/keys/{key_id}", "delete"): "revoke_key",
        ("/api/key", "get"): "get_key",
    }
    assert description["components"]["securitySchemes"] == {
        "bearer": {
            "type": "http",
            "scheme": "bearer",
            "description": "An API key, sent as `Authorization: Bearer act_…`.",
        },
        "x-api-key": {
            "type": "apiKey",
            "in": "header",
            "name": "x-api-key",
            "description": "An API key, sent in the `x-api-key` header.",
        },
    }
    assert get_key["security"] == [{"bearer": []}, {"x-api-key": []}]
    assert {"401", "403"} <= set(get_key["responses"])
    for made_with_a_session in ("post", "get"):
        assert "security" not in paths["/api/keys"][made_with_a_session]
    assert "security" not in paths["/api/keys/{key_id}"]["delete"]
    assert (
        "the only one that ever holds it"
        in (description["components"]["schemas"]["NewKey"]["properties"]["key"]["description"])
    )
    spent = description["components"]["schemas"]["KeySpent"]["properties"]
    # A key's sum never starts over, and the account's usage does, by window: the one is
    # no part of the other, and a key older than the sums has more requests than it says.
    kept = description["components"]["schemas"]["KeySpent"]["description"]
    assert "for a key made before these sums were kept" in kept
    assert "It never starts over" in spent["credits"]["description"]
    assert "part of what" not in spent["credits"]["description"]
    assert "One that was refused, or whose model" in spent["requests"]["description"]
    assert "since the key was made" not in kept + str(spent)
    # The revoked keys are listed apart from those that count, up to the route's number,
    # and a revoked key is no key to revoke: no description inherited says it is.
    schemas = description["components"]["schemas"]

    def said(where: dict[str, Any]) -> str:
        """A description, on one line."""
        return " ".join(str(where["description"]).split())

    listed = schemas["KeyList"]["properties"]
    assert "Your keys that aren't revoked" in said(listed["keys"])
    assert f"{REVOKED_LISTED} at the most" in said(listed["revoked"])
    assert "none can be brought back" in said(listed["revoked"])
    assert "kept all the same" in said(listed["more_revoked"])
    assert "under way when it was revoked is added" in said(schemas["RevokedKey"])
    for name in ("KeyOut", "RevokedKey"):
        assert "unless it is revoked already" in said(schemas[name]["properties"]["id"])
        assert "while it worked" in said(schemas[name]["properties"]["last_used_at"])
    assert "revoked already" in said(paths["/api/keys/{key_id}"]["delete"]["responses"]["404"])
    # Making one takes the account's password, as many characters at the most as a
    # login's and no least length, a wrong one being simply wrong; and says each refusal.
    making = schemas["MakeKey"]
    assert making["required"] == ["name", "password"]
    password = making["properties"]["password"]
    assert (password["type"], password["maxLength"]) == ("string", 256)
    assert "minLength" not in password
    assert "a session alone, as a browser left logged in" in said(password)
    assert "Each try counts against the password attempts" in said(password)
    made_with = paths["/api/keys"]["post"]["responses"]
    assert {"401", "403", "409", "422", "429", "503"} <= set(made_with)
    assert "the password is wrong, and `errors` names `body.password`" in said(made_with["403"])
    assert said(made_with["429"])
    assert said(made_with["503"])
    # A key says the two numbers its plan sets on it, each there and empty where the plan
    # sets none.
    assert "limits" in schemas["KeyInUse"]["required"]
    assert "a change of plan holds" in said(schemas["KeyInUse"]["properties"]["limits"])
    limits = schemas["KeyLimits"]
    assert limits["required"] == ["requests_a_minute", "answers_at_once"]
    assert "counted together" in said(limits)
    assert "one a second for 60" in said(limits["properties"]["requests_a_minute"])
    assert "under way at once" in said(limits["properties"]["answers_at_once"])
    for member in ("requests_a_minute", "answers_at_once"):
        assert "Empty when the plan sets no such limit" in said(limits["properties"][member])
