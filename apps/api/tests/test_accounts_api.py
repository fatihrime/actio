"""Lasting accounts over HTTP: signing up, logging in, the password, logging out everywhere;
and what else goes on while a password is checked."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from http.cookies import SimpleCookie
from typing import Any

import argon2.profiles
import httpx
import pytest
from apps.api.tests.test_bodies_at_once import PATIENCE_S, until
from argon2 import PasswordHasher
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import QueuePool

import actio.app
from actio.core.rate_limit import Rate
from actio.core.resources import Resources, open_resources
from actio.core.settings import Settings
from actio.identity import accounts
from actio.identity.models import ApiKey, BrowserSession, User
from actio.identity.passwords import Passwords
from actio.usage.plans import Plans

pytestmark = pytest.mark.anyio

DENIZ = {"email": "deniz@example.com", "password": "correct horse battery staple"}
PROBLEM = "application/problem+json"


def max_age(response: httpx.Response) -> int:
    jar: SimpleCookie = SimpleCookie(response.headers["set-cookie"])
    [morsel] = jar.values()
    return int(morsel["max-age"])


async def test_signing_up_creates_an_account_and_logs_in(api: httpx.AsyncClient) -> None:
    response = await api.post("/api/account", json=DENIZ)

    assert response.status_code == 201
    body = response.json()
    assert (body["is_guest"], body["email"]) == (False, "deniz@example.com")
    assert body["session_expires_at"] == "2026-12-10T12:00:00Z"  # 30 days after the clock's noon
    assert max_age(response) == 400 * 24 * 3600  # the cookie outlives the session it carries
    assert "password" not in response.text
    assert (await api.get("/api/me")).json() == body


async def test_a_guest_who_signs_up_keeps_the_same_account(api: httpx.AsyncClient) -> None:
    guest = (await api.post("/api/session/guest")).json()
    guest_token = api.cookies["actio_session"]

    account = (await api.post("/api/account", json=DENIZ)).json()

    assert account["id"] == guest["id"]
    assert (account["is_guest"], account["email"]) == (False, "deniz@example.com")
    assert api.cookies["actio_session"] != guest_token  # a new session for the new standing
    assert (await api.get("/api/me")).json() == account


async def test_an_email_can_only_be_registered_once(
    start_app: Any, settings: Settings, migrated: str
) -> None:
    assert migrated
    one, other = await start_app(settings), await start_app(settings)
    await one.post("/api/account", json=DENIZ)

    response = await other.post("/api/account", json=DENIZ | {"email": "Deniz@Example.COM"})

    assert response.status_code == 409
    assert response.headers["content-type"] == PROBLEM
    assert response.json()["detail"] == "An account with this email address already exists."
    assert "set-cookie" not in response.headers


async def test_someone_with_an_account_cannot_sign_up_again(api: httpx.AsyncClient) -> None:
    await api.post("/api/account", json=DENIZ)

    response = await api.post("/api/account", json=DENIZ | {"email": "other@example.com"})

    assert response.status_code == 409
    assert response.json()["detail"] == "You already have an account. Log out to create another."


@pytest.mark.parametrize(
    ("body", "where"),
    [
        ({"email": "deniz@example.com", "password": "too short"}, "body.password"),
        ({"email": "deniz@example.com", "password": "x" * 257}, "body.password"),
        ({"email": "not an address", "password": "correct horse battery staple"}, "body.email"),
        ({"email": "deniz@example.com"}, "body.password"),
    ],
)
async def test_signing_up_needs_a_real_address_and_a_long_enough_password(
    api: httpx.AsyncClient, body: dict[str, str], where: str
) -> None:
    response = await api.post("/api/account", json=body)

    assert response.status_code == 422
    assert response.headers["content-type"] == PROBLEM
    assert [error["where"] for error in response.json()["errors"]] == [where]
    assert "x" * 257 not in response.text  # what was sent as a password is never echoed


async def test_logging_in_from_another_browser(
    start_app: Any, settings: Settings, migrated: str
) -> None:
    assert migrated
    laptop, phone = await start_app(settings), await start_app(settings)
    account = (await laptop.post("/api/account", json=DENIZ)).json()

    response = await phone.post("/api/session", json=DENIZ)

    assert response.status_code == 200
    assert response.json()["id"] == account["id"]
    assert phone.cookies["actio_session"] != laptop.cookies["actio_session"]
    assert (await phone.get("/api/me")).status_code == 200
    assert (await laptop.get("/api/me")).status_code == 200  # the laptop stays logged in


@pytest.mark.parametrize(
    "attempt",
    [
        {"email": "deniz@example.com", "password": "wrong horse battery staple"},
        {"email": "nobody@example.com", "password": "correct horse battery staple"},
        {"email": "not an address", "password": "x"},
    ],
)
async def test_a_wrong_password_and_an_unknown_email_get_the_same_answer(
    start_app: Any, settings: Settings, migrated: str, attempt: dict[str, str]
) -> None:
    assert migrated
    await (await start_app(settings)).post("/api/account", json=DENIZ)
    stranger = await start_app(settings)

    response = await stranger.post("/api/session", json=attempt)

    assert response.status_code == 401
    assert response.json() == {
        "type": "about:blank",
        "title": "Unauthorized",
        "status": 401,
        "detail": "Wrong email address or password.",
    }
    assert "set-cookie" not in response.headers


async def test_logging_in_ends_the_guest_session_the_browser_had(
    start_app: Any, settings: Settings, migrated: str
) -> None:
    assert migrated
    await (await start_app(settings)).post("/api/account", json=DENIZ)
    browser = await start_app(settings)
    guest = (await browser.post("/api/session/guest")).json()
    guest_token = browser.cookies["actio_session"]

    logged_in = (await browser.post("/api/session", json=DENIZ)).json()

    assert logged_in["id"] != guest["id"]
    browser.cookies.set("actio_session", guest_token)
    assert (await browser.get("/api/me")).status_code == 401  # the guest is gone


async def test_a_failed_login_leaves_the_guest_session_alone(
    api: httpx.AsyncClient,
) -> None:
    guest = (await api.post("/api/session/guest")).json()

    response = await api.post("/api/session", json=DENIZ)  # no such account

    assert response.status_code == 401
    assert (await api.get("/api/me")).json() == guest


async def test_changing_the_password(start_app: Any, settings: Settings, migrated: str) -> None:
    assert migrated
    laptop, phone = await start_app(settings), await start_app(settings)
    await laptop.post("/api/account", json=DENIZ)
    await phone.post("/api/session", json=DENIZ)
    change = {"current_password": DENIZ["password"], "new_password": "a brand new long password"}

    response = await laptop.put("/api/account/password", json=change)

    assert response.status_code == 204
    assert (await laptop.get("/api/me")).status_code == 200  # this browser got a new cookie
    assert (await phone.get("/api/me")).status_code == 401  # every other one is logged out
    assert (await phone.post("/api/session", json=DENIZ)).status_code == 401  # the old password
    renewed = DENIZ | {"password": "a brand new long password"}
    assert (await phone.post("/api/session", json=renewed)).status_code == 200


async def test_the_password_changes_only_with_the_current_one(api: httpx.AsyncClient) -> None:
    await api.post("/api/account", json=DENIZ)
    change = {"current_password": "a guess", "new_password": "a brand new long password"}

    response = await api.put("/api/account/password", json=change)

    assert response.status_code == 403
    assert response.json()["detail"] == "The current password is wrong."
    assert (await api.get("/api/me")).status_code == 200


async def test_a_guest_has_no_password_to_change(api: httpx.AsyncClient) -> None:
    await api.post("/api/session/guest")
    change = {"current_password": "", "new_password": "a brand new long password"}

    response = await api.put("/api/account/password", json=change)

    assert response.status_code == 409
    assert response.json()["detail"] == "A guest has no password. Sign up with POST /api/account."


async def test_nobody_has_no_password_to_change(api: httpx.AsyncClient) -> None:
    change = {"current_password": "x", "new_password": "a brand new long password"}

    assert (await api.put("/api/account/password", json=change)).status_code == 401


async def test_logging_out_everywhere(start_app: Any, settings: Settings, migrated: str) -> None:
    assert migrated
    laptop, phone = await start_app(settings), await start_app(settings)
    await laptop.post("/api/account", json=DENIZ)
    await phone.post("/api/session", json=DENIZ)

    response = await phone.delete("/api/sessions")

    assert response.status_code == 204
    assert (await phone.get("/api/me")).status_code == 401
    assert (await laptop.get("/api/me")).status_code == 401
    assert (await laptop.post("/api/session", json=DENIZ)).status_code == 200  # the account remains


async def test_logging_out_here_leaves_other_browsers_logged_in(
    start_app: Any, settings: Settings, migrated: str
) -> None:
    assert migrated
    laptop, phone = await start_app(settings), await start_app(settings)
    await laptop.post("/api/account", json=DENIZ)
    await phone.post("/api/session", json=DENIZ)

    await phone.delete("/api/session")

    assert (await phone.get("/api/me")).status_code == 401
    assert (await laptop.get("/api/me")).status_code == 200
    assert (await phone.post("/api/session", json=DENIZ)).status_code == 200  # still an account


async def test_an_accounts_session_is_renewed_by_use(api: httpx.AsyncClient, clock: Any) -> None:
    await api.post("/api/account", json=DENIZ)

    clock.advance(days=29)
    assert (await api.get("/api/me")).json()["session_expires_at"] == "2027-01-08T12:00:00Z"
    clock.advance(days=29)
    assert (await api.get("/api/me")).status_code == 200  # 58 days in, used on day 29
    clock.advance(days=31)
    assert (await api.get("/api/me")).status_code == 401  # 31 days without a request


@pytest.mark.parametrize("path", ["/api/account", "/api/session"])
async def test_another_sites_page_cannot_sign_up_or_log_in_for_the_visitor(
    api: httpx.AsyncClient, path: str
) -> None:
    """Otherwise a page could log its visitor in to the attacker's account without their knowing."""
    response = await api.post(path, json=DENIZ, headers={"Sec-Fetch-Site": "cross-site"})

    assert response.status_code == 403


# --- While a password is checked --------------------------------------------------------

NEW = "a brand new long password"
CHANGED = "a password chosen elsewhere"
WRONG = {"log in": 401, "make a key": 403, "change the password": 403}
"""What asks for the account's password, and how each is answered with a wrong one."""


class Watched(Passwords):
    """The tests' cheap hasher, which counts what it is asked, waits when a test tells it
    to, and lets a test do something while a password is checked."""

    def __init__(self) -> None:
        super().__init__(PasswordHasher.from_parameters(argon2.profiles.CHEAPEST))
        self.checks = 0
        self.hashes = 0
        """How many passwords it was asked to check, and to hash: those that wait are
        among them."""
        self.may_hash = asyncio.Event()
        self.may_hash.set()
        self.meanwhile: list[Callable[[], Awaitable[object]]] = []
        """What somebody else does during the next check, during the one after it, and so
        on."""

    async def verify(self, password_hash: str | None, password: str) -> bool:
        self.checks += 1
        matches = await super().verify(password_hash, password)
        if self.meanwhile:
            await self.meanwhile.pop(0)()
        return matches

    async def hash(self, password: str) -> str:
        self.hashes += 1
        await self.may_hash.wait()
        return await super().hash(password)

    @asynccontextmanager
    async def busy(self) -> AsyncIterator[None]:
        """Both places taken, as by two checks that take long: whoever comes waits until
        the block is left."""
        async with self._slots, self._slots:
            yield


def asking(browser: httpx.AsyncClient, what: str) -> asyncio.Task[httpx.Response]:
    """A request that takes Deniz's password, and is sent the one the account began with."""
    password = DENIZ["password"]
    sent = {
        "sign up": ("POST", "/api/account", {"email": "ece@example.com", "password": password}),
        "log in": ("POST", "/api/session", DENIZ),
        "make a key": ("POST", "/api/keys", {"name": "Script", "password": password}),
        "change the password": (
            "PUT",
            "/api/account/password",
            {"current_password": password, "new_password": NEW},
        ),
    }
    method, path, body = sent[what]
    return asyncio.create_task(browser.request(method, path, json=body))


async def ended(*asked: asyncio.Task[httpx.Response]) -> list[httpx.Response]:
    """Their answers, within a time limit, past which they are cut off."""
    async with asyncio.timeout(PATIENCE_S):
        return await asyncio.gather(*asked)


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


Browser = Callable[..., Awaitable[httpx.AsyncClient]]


@pytest.fixture
def browser_with(
    start_app: Any, settings: Settings, migrated: str, plans_with: Any, db: AsyncSession
) -> Browser:
    """Call for a browser on an app of its own, whose passwords `passwords` checks, if
    given, with room for many attempts: logged in to Deniz's account, which is made at the
    first call and may have twenty API keys."""
    assert migrated == settings.database_url.get_secret_value()
    often = Rate.parse("1000/hour")
    roomy = settings.model_copy(
        update={"limit_logins_per_email": often, "limit_logins_per_address": often}
    )
    plans: Plans = plans_with(plans={"dev": {"title": "Developer", "api_keys": 20}})

    async def browser(passwords: Passwords | None = None) -> httpx.AsyncClient:
        client: httpx.AsyncClient = await start_app(roomy, passwords=passwords, plans=plans)
        if (await client.post("/api/account", json=DENIZ)).status_code == 201:
            await accounts.put_on_plan(db, email=DENIZ["email"], plan="dev")
            await db.commit()
        else:
            assert (await client.post("/api/session", json=DENIZ)).status_code == 200
        return client

    return browser


async def count(db: AsyncSession, model: type) -> int:
    found = await db.scalar(select(func.count()).select_from(model)) or 0
    await db.commit()  # the next look starts from what the database has then
    return found


async def rewritten(db: AsyncSession, hasher: PasswordHasher | None = None) -> None:
    """Keep the account's password under another hash, as a login does that finds the
    hash's parameters out of date."""
    hasher = hasher or PasswordHasher.from_parameters(argon2.profiles.CHEAPEST)
    await db.execute(update(User).values(password_hash=hasher.hash(DENIZ["password"])))
    await db.commit()


@pytest.mark.parametrize(
    ("what", "answers"),
    [
        ("log in", [200] * 12),
        ("make a key", [201] * 12),
        # The first ends the session of the others, and what they sent is wrong by then.
        ("change the password", [204] + [403] * 11),
    ],
)
async def test_somebody_else_is_answered_while_more_passwords_wait_than_the_pool_has_connections(
    browser_with: Browser, resources_opened: list[Resources], what: str, answers: list[int]
) -> None:
    """The pool's ten connections are every request's, and a password waits for the ones
    before it: thirty logins at once, which one address may send, took them all."""
    passwords = Watched()
    browser = await browser_with(passwords)
    pool = resources_opened[0].engine.pool
    assert isinstance(pool, QueuePool)

    asked: list[asyncio.Task[httpx.Response]] = []
    try:
        async with passwords.busy():
            asked += [asking(browser, what) for _ in answers]
            await until(lambda: passwords.checks >= 10)
            somebody_else = asyncio.create_task(browser.get("/api/conversations"))
            [answered] = await ended(somebody_else)
            await until(lambda: passwords.checks == len(asked))
            held_meanwhile = pool.checkedout()
        checked = await ended(*asked)
    finally:
        for task in asked:
            task.cancel()

    assert answered.status_code == 200
    assert held_meanwhile == 0
    assert sorted(response.status_code for response in checked) == answers


@pytest.mark.parametrize(
    ("what", "status"), [("sign up", 201), ("log in", 200), ("change the password", 204)]
)
async def test_no_connection_to_the_database_is_held_while_a_new_password_is_hashed(
    browser_with: Browser,
    resources_opened: list[Resources],
    db: AsyncSession,
    what: str,
    status: int,
) -> None:
    """At a login, that is the same password's new hash, made with today's parameters."""
    passwords = Watched()
    browser = await browser_with(passwords)
    await rewritten(db, PasswordHasher(time_cost=2, memory_cost=16, parallelism=1))
    if what == "sign up":
        browser.cookies.clear()
    pool = resources_opened[0].engine.pool
    assert isinstance(pool, QueuePool)
    before = passwords.hashes

    passwords.may_hash.clear()
    asked = asking(browser, what)
    try:
        await until(lambda: passwords.hashes > before)
        held_meanwhile = pool.checkedout()
    finally:
        passwords.may_hash.set()
    [answered] = await ended(asked)

    assert held_meanwhile == 0
    assert answered.status_code == status


@pytest.mark.parametrize("what", ["sign up", *WRONG])
async def test_one_password_more_than_may_wait_is_refused_for_now(
    browser_with: Browser, db: AsyncSession, what: str
) -> None:
    """Thirty-two wait at the most, whoever sent them. Nothing is hashed, changed or made
    for the one after them, and it is taken once they are through."""
    passwords = Watched()
    browser = await browser_with(passwords)
    if what == "sign up":
        browser.cookies.clear()
    sessions_before = await count(db, BrowserSession)

    async with passwords.busy():
        waiting = [asyncio.create_task(passwords.verify(None, "a guess")) for _ in range(32)]
        await until(lambda: passwords.checks == 32)
        [refused] = await ended(asking(browser, what))
        made = (await count(db, BrowserSession) - sessions_before, await count(db, ApiKey))
    async with asyncio.timeout(PATIENCE_S):
        await asyncio.gather(*waiting)
    [taken] = await ended(asking(browser, what))

    assert (refused.status_code, refused.headers["content-type"]) == (503, PROBLEM)
    assert refused.headers["retry-after"] == "1"
    assert refused.json()["detail"] == (
        "Too many people are logging in right now. Try again in a moment."
    )
    assert "set-cookie" not in refused.headers
    assert made == (0, 0)
    assert taken.is_success, taken.text


@pytest.mark.parametrize("what", WRONG)
async def test_the_old_password_is_wrong_when_it_changes_while_it_is_checked(
    browser_with: Browser, db: AsyncSession, what: str
) -> None:
    """A change of the password ends every other session, that of a login which was under
    way among them: whoever had the old password is out."""
    passwords = Watched()
    phone, laptop = await browser_with(passwords), await browser_with()
    change = {"current_password": DENIZ["password"], "new_password": CHANGED}
    passwords.meanwhile = [lambda: laptop.put("/api/account/password", json=change)]

    [refused] = await ended(asking(phone, what))

    assert refused.status_code == WRONG[what]
    assert "set-cookie" not in refused.headers
    assert (await phone.get("/api/me")).status_code == 401
    assert (await laptop.get("/api/me")).status_code == 200
    assert (await count(db, BrowserSession), await count(db, ApiKey)) == (1, 0)
    renewed = DENIZ | {"password": CHANGED}
    assert (await phone.post("/api/session", json=renewed)).status_code == 200


@pytest.mark.parametrize(
    ("what", "status"), [("log in", 200), ("make a key", 201), ("change the password", 204)]
)
async def test_the_same_password_is_right_when_its_hash_changes_while_it_is_checked(
    browser_with: Browser, db: AsyncSession, what: str, status: int
) -> None:
    """As at two logins at once, of which the first replaces a hash made with weaker
    parameters: the password is checked once more, against the hash that is there."""
    passwords = Watched()
    browser = await browser_with(passwords)
    passwords.meanwhile = [lambda: rewritten(db)]

    [answered] = await ended(asking(browser, what))

    assert answered.status_code == status, answered.text
    assert passwords.checks == 2


async def test_a_hash_that_keeps_changing_is_checked_twice_at_the_most(
    browser_with: Browser, db: AsyncSession
) -> None:
    passwords = Watched()
    browser = await browser_with(passwords)
    passwords.meanwhile = [lambda: rewritten(db)] * 3

    [answered] = await ended(asking(browser, "log in"))

    assert (answered.status_code, passwords.checks) == (401, 2)


@pytest.mark.parametrize("what", WRONG)
async def test_an_account_that_goes_while_its_password_is_checked_has_none(
    browser_with: Browser, db: AsyncSession, what: str
) -> None:
    passwords = Watched()
    browser = await browser_with(passwords)

    async def gone() -> None:
        await db.execute(delete(User))
        await db.commit()

    passwords.meanwhile = [gone]

    [refused] = await ended(asking(browser, what))

    assert refused.status_code == WRONG[what]
    assert await count(db, User) == 0
