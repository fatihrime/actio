"""The inbox's routes, through an app: who may ask them, by the plan of their account, at
every request; the chats of the installation's channels that asked for a person, and what
was said in one, as the app's own Telegram bot left them, against a stand-in for Telegram;
that reading them asks and sends nothing, and changes nothing; and one taken over, answered
in and handed back, with what the chat is sent, once, and what comes of a send that fails.
How the chats and their lines are read and changed, in every case, is in
`test_handover.py`, and what the bot does with what a taken chat writes in
`test_channels_api.py`.

Whatever a test here does, no line of the log holds a chat's id on its channel, a person's
phone number among them, at any level."""

import asyncio
import logging
import uuid
from datetime import timedelta
from typing import Any

import httpx
import pytest
from apps.api.tests.test_channels import lines_kept
from apps.api.tests.test_channels_api import (
    ADA,
    DONE,
    PATIENCE_S,
    HeldQuiet,
    bot,  # noqa: F401 - a fixture, which pytest finds by its name here
    held_quiet,  # noqa: F401 - as `bot`
    history,
    quiets,  # noqa: F401 - as `bot`: `waits` asks for it
    settled,
    stand_in,  # noqa: F401 - as `bot`
    until,
    waits,  # noqa: F401 - as `bot`
    with_bot,  # noqa: F401 - as `bot`
)
from apps.api.tests.test_documents_api import (
    resources_opened,  # noqa: F401 - as `bot`
)
from apps.api.tests.test_handover import (
    ANOTHER_BOT,
    BOT,
    NUMBER,
    a_chat,
    asked,
    handed_back,
    row_of,
    taken,
)
from apps.api.tests.test_keys_api import DENIZ, PROBLEM
from apps.api.tests.test_telegram import StandIn, refusal
from apps.api.tests.test_whatsapp import PHONE
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.pool import QueuePool

from actio.api import inbox as inbox_routes
from actio.api.dependencies import NEEDS_A_SESSION, inbox_allowed
from actio.channels.models import ChannelChat
from actio.channels.replies import HANDED_BACK, NO_PERSON, TAKEN_OVER
from actio.core.resources import Resources
from actio.core.settings import Settings
from actio.identity import accounts
from actio_llm import TextDelta
from actio_llm import User as Asked

# Each test's app works on a migrated database of its own.
pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("migrated")]

DESK = {"desk": {"title": "Desk", "inbox": True}}
"""A plan beside the tests' two, `guest` and `member`, which don't open the inbox: one for
the people who answer the chats."""

EMRE = {"email": "emre@example.com", "password": "another long password"}
"""Another of them."""

NO_SUCH_CHAT = "No chat with this id has asked for a person."

TAKEN_BY_ANOTHER = "Another account has taken this chat over."

NOT_CONNECTED = (
    "This chat's channel isn't connected to this installation now, so nothing can be sent to it."
)


@pytest.fixture(autouse=True)
def _no_chats_own_id_in_the_log(caplog: pytest.LogCaptureFixture, logged: Any) -> Any:
    caplog.set_level(logging.DEBUG)
    yield
    said = logged()
    for secret in (str(ADA), PHONE):
        assert secret not in said


@pytest.fixture
async def desk(
    start_app: Any, settings: Settings, plans_with: Any, db: AsyncSession
) -> httpx.AsyncClient:
    """A browser logged in to an account that may open the inbox, on an app without a
    channel: a chat of a test's is one it makes itself."""
    browser: httpx.AsyncClient = await start_app(settings, plans=plans_with(plans=DESK))
    await sign_up(browser, db, plan="desk")
    return browser


@pytest.fixture
def model(lineup: Any) -> Any:
    """The default model of the app `answering` is on: it answers "A saddle." to whatever
    it is asked."""
    return lineup.add("standard", TextDelta("A saddle."), DONE)


@pytest.fixture
async def answering(
    bot: Any,  # noqa: F811 - the fixture imported above
    model: Any,  # noqa: ARG001 - offered before the app starts
    plans_with: Any,
    db: AsyncSession,
) -> httpx.AsyncClient:
    """As `desk`, on an app with the installation's Telegram bot: a chat of `ADA`'s with
    it is connected."""
    browser: httpx.AsyncClient = await bot(plans=plans_with(plans=DESK))
    await sign_up(browser, db, plan="desk")
    return browser


async def sign_up(
    browser: httpx.AsyncClient,
    db: AsyncSession,
    *,
    plan: str | None,
    who: dict[str, str] = DENIZ,
) -> uuid.UUID:
    """A new account in the browser, put on `plan`, unless `None`. Its id."""
    signed_up = await browser.post("/api/account", json=who)
    assert signed_up.status_code == 201, signed_up.text
    if plan is not None:
        await put_on(db, plan, who=who)
    return uuid.UUID(signed_up.json()["id"])


async def put_on(db: AsyncSession, plan: str | None, *, who: dict[str, str] = DENIZ) -> None:
    """Put the account on `plan` of its own, as `actio plan` does, or with `None` take its
    own plan away."""
    await accounts.put_on_plan(db, email=who["email"], plan=plan)
    await db.commit()


async def another(browser: httpx.AsyncClient, db: AsyncSession) -> httpx.AsyncClient:
    """Another browser on the same app, logged in to an account of `EMRE`'s that may open
    the inbox too."""
    other = httpx.AsyncClient(transport=browser._transport, base_url=browser.base_url)
    await sign_up(other, db, plan="desk", who=EMRE)
    return other


async def account_of(browser: httpx.AsyncClient) -> uuid.UUID:
    return uuid.UUID((await browser.get("/api/me")).json()["id"])


async def an_asking_chat(
    db: AsyncSession, clock: Any, said: str = "Get me a human", *, account: str = BOT
) -> uuid.UUID:
    """Ada's chat with the bot `account`, which asked for a person now. Its id."""
    chat_id = await a_chat(db, str(ADA), account=account)
    await asked(db, chat_id, clock.now, said)
    return chat_id


async def both(browser: httpx.AsyncClient, chat_id: uuid.UUID) -> list[httpx.Response]:
    """The list, and the chat `chat_id`."""
    return [await browser.get("/api/inbox"), await browser.get(f"/api/inbox/{chat_id}")]


async def take(browser: httpx.AsyncClient, chat_id: uuid.UUID) -> httpx.Response:
    return await browser.post(f"/api/inbox/{chat_id}/take-over")


async def answer(
    browser: httpx.AsyncClient, chat_id: uuid.UUID, said: str = "Good morning"
) -> httpx.Response:
    return await browser.post(f"/api/inbox/{chat_id}/lines", json={"text": said})


async def hand_back(browser: httpx.AsyncClient, chat_id: uuid.UUID) -> httpx.Response:
    return await browser.post(f"/api/inbox/{chat_id}/hand-back")


async def each_change(browser: httpx.AsyncClient, chat_id: uuid.UUID) -> list[httpx.Response]:
    """The chat taken over, answered in and handed back, one after the other."""
    return [await each(browser, chat_id) for each in (take, answer, hand_back)]


def refused_with(response: httpx.Response, status: int, detail: str) -> None:
    """The response is a problem document of `status` that says `detail`."""
    assert (response.status_code, response.headers["content-type"]) == (status, PROBLEM)
    assert response.json()["detail"] == detail


def plain(said: str) -> dict[str, Any]:
    """What Telegram is asked with to send `said` to Ada as one plain message."""
    return {"chat_id": ADA, "text": said, "link_preview_options": {"is_disabled": True}}


def inbox_lines(caplog: pytest.LogCaptureFixture) -> list[tuple[int, str]]:
    """The lines of the inbox's routes, each with its level, but those of a chat read."""
    return [
        (record.levelno, record.getMessage())
        for record in caplog.records
        if record.name == inbox_routes.__name__ and " read chat " not in record.getMessage()
    ]


async def every_row(db: AsyncSession) -> dict[str, list[str]]:
    """What the database holds: each table's rows, written as text."""
    tables = await db.scalars(
        text(
            "SELECT table_name FROM information_schema.tables"
            " WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'"
        )
    )
    found = {
        table: sorted(
            await db.scalars(text(f'SELECT t::text FROM "{table}" AS t'))  # noqa: S608 - the database's own names
        )
        for table in tables.all()
    }
    await db.commit()
    return found


# --- Who may --------------------------------------------------------------------------


async def test_without_a_session_no_route_is_answered(
    start_app: Any, settings: Settings, plans_with: Any, db: AsyncSession, clock: Any
) -> None:
    chat_id = await a_chat(db, "1")
    await asked(db, chat_id, clock.now, "Get me a human")
    before = await row_of(db, chat_id)
    browser = await start_app(settings, plans=plans_with(plans=DESK))

    for response in [*await both(browser, chat_id), *await each_change(browser, chat_id)]:
        refused_with(response, 401, NEEDS_A_SESSION)
    assert await row_of(db, chat_id) == before


async def test_a_guest_is_refused_whatever_the_guests_plan_says(
    start_app: Any, settings: Settings, plans_with: Any, db: AsyncSession, clock: Any
) -> None:
    chat_id = await a_chat(db, "1")
    await asked(db, chat_id, clock.now, "Get me a human")
    before = await row_of(db, chat_id)
    browser = await start_app(
        settings, plans=plans_with(plans={"guest": {"title": "Guest", "inbox": True}})
    )
    await browser.post("/api/session/guest")

    for response in [*await both(browser, chat_id), *await each_change(browser, chat_id)]:
        refused_with(
            response, 403, "A guest can't open the inbox. Sign up first, with POST /api/account."
        )
    assert await row_of(db, chat_id) == before


async def test_an_account_whose_plan_hasnt_the_inbox_changes_nothing_in_it(
    start_app: Any, settings: Settings, plans_with: Any, db: AsyncSession, clock: Any
) -> None:
    """The plan's one key gives the reading and the answering alike."""
    chat_id = await a_chat(db, "1")
    await asked(db, chat_id, clock.now, "Get me a human")
    before = await row_of(db, chat_id)
    browser = await start_app(settings, plans=plans_with(plans=DESK))
    await sign_up(browser, db, plan=None)

    for response in await each_change(browser, chat_id):
        refused_with(response, 403, 'Your plan, "Member", doesn\'t include the inbox.')
    assert await row_of(db, chat_id) == before


def test_who_may_is_asked_of_the_plan_and_never_of_a_guests(plans_with: Any) -> None:
    """`inbox_allowed`, which says it for whoever asks, a route or another: a guest never,
    though the guests' plan includes the inbox; an account by the plan it is on, the
    accounts' or one of its own."""
    plans = plans_with(plans={"guest": {"title": "Guest", "inbox": True}} | DESK)

    asked_of = [
        inbox_allowed(plans, is_guest=is_guest, own_plan=own_plan)
        for is_guest, own_plan in ((True, None), (False, None), (False, "desk"))
    ]

    assert [(plan.title, may) for plan, may in asked_of] == [
        ("Guest", False),
        ("Member", False),
        ("Desk", True),
    ]


async def test_an_account_opens_the_inbox_for_as_long_as_its_plan_includes_it(
    start_app: Any, settings: Settings, plans_with: Any, db: AsyncSession, clock: Any
) -> None:
    """Refused on the accounts' plan, by that plan's title; answered from its next request
    once it is put on one that includes the inbox, with no restart and in the session it
    had; and refused again from the next once it is taken off."""
    chat_id = await a_chat(db, "1")
    await asked(db, chat_id, clock.now, "Get me a human")
    browser = await start_app(settings, plans=plans_with(plans=DESK))
    await sign_up(browser, db, plan=None)

    before = await both(browser, chat_id)
    await put_on(db, "desk")
    on_it = await both(browser, chat_id)
    await put_on(db, None)
    after = await both(browser, chat_id)

    for response in [*before, *after]:
        assert (response.status_code, response.headers["content-type"]) == (403, PROBLEM)
        assert response.json()["detail"] == 'Your plan, "Member", doesn\'t include the inbox.'
    assert [response.status_code for response in on_it] == [200, 200]


# --- What is read ---------------------------------------------------------------------


async def test_a_chat_the_bot_answered_is_read_with_its_question_its_answer_and_its_request(
    bot: Any,  # noqa: F811 - the fixture imported above
    stand_in: StandIn,  # noqa: F811 - the fixture imported above
    lineup: Any,
    plans_with: Any,
    db: AsyncSession,
    clock: Any,
) -> None:
    """As the app's own channel left them, by Actio's own id: the request whole, by when
    it came, and what the bot answered to it in no line; and nothing of the chat's id on
    Telegram, the person's name there, or the bot's account."""
    lineup.add("standard", TextDelta("A **saddle**."), DONE)
    browser = await bot(plans=plans_with(plans=DESK))
    await sign_up(browser, db, plan="desk")
    empty = await browser.get("/api/inbox")
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: len(stand_in.messages(ADA)) == 1)
    await settled(db)
    clock.advance(minutes=1)
    stand_in.message(ADA, "I want to talk to a human, please.")
    await until(lambda: len(stand_in.messages(ADA)) == 2)
    await settled(db)
    clock.advance(minutes=1)
    chat_id = await db.scalar(select(ChannelChat.id))
    assert chat_id is not None

    listed, read = await both(browser, chat_id)

    assert (empty.status_code, empty.json()) == (200, {"chats": [], "more": False})
    chat = {
        "id": str(chat_id),
        "channel": "telegram",
        "asked_at": "2026-11-10T12:01:00Z",
        "taken_at": None,
        "taken_by_you": False,
    }
    assert (listed.status_code, listed.json()) == (
        200,
        {"chats": [chat | {"request": "I want to talk to a human, please."}], "more": False},
    )
    assert (read.status_code, read.json()) == (
        200,
        chat
        | {
            "lines": [
                {"at": "2026-11-10T12:00:00Z", "by": "person", "text": "Name a bike part."},
                {"at": "2026-11-10T12:00:00Z", "by": "assistant", "text": "A **saddle**."},
                {
                    "at": "2026-11-10T12:01:00Z",
                    "by": "person",
                    "text": "I want to talk to a human, please.",
                },
            ],
            "earlier": False,
        },
    )
    for response in (listed, read):
        for secret in (str(ADA), "Ada", BOT):
            assert secret not in response.text


async def test_a_whatsapp_chat_is_read_without_the_persons_number_or_the_installations(
    desk: httpx.AsyncClient, db: AsyncSession, clock: Any
) -> None:
    chat_id = await a_chat(db, PHONE, channel="whatsapp", account=NUMBER)
    await asked(db, chat_id, clock.now, "temsilci lütfen")

    listed, read = await both(desk, chat_id)

    assert [chat["channel"] for chat in listed.json()["chats"]] == ["whatsapp"]
    assert read.json()["channel"] == "whatsapp"
    assert [line["text"] for line in read.json()["lines"]] == ["temsilci lütfen"]
    for response in (listed, read):
        assert PHONE not in response.text
        assert NUMBER not in response.text


async def test_the_list_says_the_hundred_that_asked_first_and_a_chat_its_newest_200_lines(
    desk: httpx.AsyncClient, db: AsyncSession, clock: Any
) -> None:
    """And each says that there are more; with a hundred, and with two hundred, neither
    does."""
    asking = [await a_chat(db, str(n)) for n in range(101)]
    for n, chat_id in enumerate(asking[1:100], 1):
        await asked(db, chat_id, clock.now + timedelta(minutes=n), "Get me a human")
    said = [f"Request {n}" for n in range(201)]
    for n, each in enumerate(said[:200]):
        await asked(db, asking[0], clock.now + timedelta(seconds=n), each)

    async def looked() -> tuple[list[str], bool, list[str], bool]:
        listed, read = [response.json() for response in await both(desk, asking[0])]
        return (
            [chat["id"] for chat in listed["chats"]],
            listed["more"],
            [line["text"] for line in read["lines"]],
            read["earlier"],
        )

    at_the_bounds = await looked()
    await asked(db, asking[100], clock.now + timedelta(hours=2), "Get me a human")
    await asked(db, asking[0], clock.now + timedelta(seconds=200), said[200])
    past_them = await looked()

    ids = [str(chat_id) for chat_id in asking[:100]]
    assert at_the_bounds == (ids, False, said[:200], False)
    assert past_them == (ids, True, said[1:], True)


async def test_a_chat_that_isnt_there_and_one_that_never_asked_are_answered_alike(
    desk: httpx.AsyncClient, db: AsyncSession
) -> None:
    """Read, taken over, answered in and handed back alike: the plan gives the chats that
    asked, and no other."""
    never = await a_chat(db, "1")
    before = await row_of(db, never)

    for chat_id in (never, uuid.uuid4()):
        read = await desk.get(f"/api/inbox/{chat_id}")
        for response in (read, *await each_change(desk, chat_id)):
            refused_with(response, 404, NO_SUCH_CHAT)
    assert (await desk.get("/api/inbox")).json() == {"chats": [], "more": False}
    assert await row_of(db, never) == before


# --- What reading leaves --------------------------------------------------------------


async def test_the_log_says_who_read_which_chat_and_nothing_of_what_was_said(
    start_app: Any,
    settings: Settings,
    plans_with: Any,
    db: AsyncSession,
    clock: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """One line at `info` for each chat read, by Actio's own ids, and none for the list,
    for a chat that isn't there or for one who may not read; no text in any line at any
    level, and no chat's id on its channel, which the fixture of every test here holds."""
    chat_id = await a_chat(db, PHONE, channel="whatsapp", account=NUMBER)
    await asked(db, chat_id, clock.now, "Please connect me with a staff member.")
    browser = await start_app(settings, plans=plans_with(plans=DESK))
    account = await sign_up(browser, db, plan=None)
    await both(browser, chat_id)
    await put_on(db, "desk")

    await both(browser, chat_id)
    await browser.get(f"/api/inbox/{uuid.uuid4()}")

    assert [
        (record.levelno, record.getMessage())
        for record in caplog.records
        if record.name == inbox_routes.__name__
    ] == [(logging.INFO, f"inbox: account {account} read chat {chat_id}")]
    assert "staff member" not in caplog.text


async def test_reading_asks_no_model_sends_nothing_and_changes_no_row(
    bot: Any,  # noqa: F811 - the fixture imported above
    stand_in: StandIn,  # noqa: F811 - the fixture imported above
    lineup: Any,
    plans_with: Any,
    db: AsyncSession,
) -> None:
    """Every table is as it was, and the chat was sent what it was sent before."""
    model = lineup.add("standard", TextDelta("A saddle."), DONE)
    browser = await bot(plans=plans_with(plans=DESK))
    await sign_up(browser, db, plan="desk")
    for said in ("Name a bike part.", "Get me a human"):
        stand_in.message(ADA, said)
    await until(lambda: len(stand_in.messages(ADA)) == 2)
    await settled(db)
    chat_id = await db.scalar(select(ChannelChat.id))
    assert chat_id is not None
    before = await every_row(db)
    sent = [call for call in stand_in.asked if call[0] != "getUpdates"]

    responses = await both(browser, chat_id)

    assert [response.status_code for response in responses] == [200, 200]
    assert before["channel_lines"]
    assert await every_row(db) == before
    assert [call for call in stand_in.asked if call[0] != "getUpdates"] == sent
    assert len(model.requests) == 1


# --- A chat taken over ----------------------------------------------------------------

FAILURES = pytest.mark.parametrize(
    ("failure", "why"),
    [
        (refusal(403), "refused"),
        (refusal(500), "for_now"),
        (refusal(429, retry_after=5), "wait"),
    ],
    ids=["refused", "failed for now", "told to wait"],
)
"""Each way Telegram takes no message, and the kind `replies` knows it by."""


@pytest.mark.parametrize(
    ("said", "language"),
    [("Get me a human", "en"), ("bir insanla görüşmek istiyorum", "tr")],
    ids=["in English", "in Turkish"],
)
async def test_a_chat_is_taken_over_and_told_so_in_its_requests_language(
    answering: httpx.AsyncClient,
    stand_in: StandIn,  # noqa: F811 - the fixture imported above
    db: AsyncSession,
    clock: Any,
    caplog: pytest.LogCaptureFixture,
    said: str,
    language: str,
) -> None:
    """In one plain message to its id on the channel; since when it is taken is said, one
    line at `info` says by whom, and the reads say it is this account's."""
    account = await account_of(answering)
    chat_id = await an_asking_chat(db, clock, said)
    clock.advance(minutes=5)

    response = await take(answering, chat_id)

    since = "2026-11-10T12:05:00Z"
    assert (response.status_code, response.json()) == (200, {"taken_at": since, "told": True})
    assert stand_in.messages(ADA) == [("text", TAKEN_OVER["tr" if language == "tr" else "en"])]
    assert stand_in.sent() == [plain(TAKEN_OVER["tr" if language == "tr" else "en"])]
    row = await row_of(db, chat_id)
    assert (row["taken_at"], row["taken_by"]) == (clock.now, account)
    listed, read = await both(answering, chat_id)
    for found in (listed.json()["chats"][0], read.json()):
        assert (found["taken_at"], found["taken_by_you"]) == (since, True)
    assert inbox_lines(caplog) == [
        (logging.INFO, f"inbox: account {account} took chat {chat_id} over")
    ]


async def test_another_accounts_reads_say_a_chat_is_taken_and_not_by_whom(
    answering: httpx.AsyncClient, db: AsyncSession, clock: Any
) -> None:
    """Since when, that it isn't the one who asks, and nobody's id: neither the account's
    that took it, which wrote a line in it too, nor where the chat is."""
    account = await account_of(answering)
    chat_id = await an_asking_chat(db, clock)
    await take(answering, chat_id)
    await answer(answering, chat_id)
    other = await another(answering, db)

    for response in await both(other, chat_id):
        found = response.json()
        found = found["chats"][0] if "chats" in found else found
        assert (found["taken_at"], found["taken_by_you"]) == ("2026-11-10T12:00:00Z", False)
        for secret in (str(account), str(ADA), BOT):
            assert secret not in response.text


async def test_a_chat_that_is_taken_is_taken_over_by_nobody_else_and_not_twice(
    answering: httpx.AsyncClient,
    stand_in: StandIn,  # noqa: F811 - the fixture imported above
    db: AsyncSession,
    clock: Any,
) -> None:
    """Each told apart, the chat as it was and told nothing more."""
    chat_id = await an_asking_chat(db, clock)
    await take(answering, chat_id)
    before = await row_of(db, chat_id)
    other = await another(answering, db)
    clock.advance(minutes=5)

    refused_with(await take(answering, chat_id), 409, "You have taken this chat over already.")
    refused_with(await take(other, chat_id), 409, TAKEN_BY_ANOTHER)

    assert await row_of(db, chat_id) == before
    assert len(stand_in.sent()) == 1


@FAILURES
async def test_a_chat_that_cant_be_told_is_taken_over_all_the_same(
    answering: httpx.AsyncClient,
    stand_in: StandIn,  # noqa: F811 - the fixture imported above
    db: AsyncSession,
    clock: Any,
    caplog: pytest.LogCaptureFixture,
    waits: list[float],  # noqa: F811 - the fixture imported above
    failure: Any,
    why: str,
) -> None:
    """The sentence is asked for once, never waited for nor tried again; the answer says
    that the chat wasn't told, and one warning why, by its kind."""
    account = await account_of(answering)
    chat_id = await an_asking_chat(db, clock)
    stand_in.fail("sendMessage", failure)

    response = await take(answering, chat_id)

    assert (response.status_code, response.json()["told"]) == (200, False)
    assert (await row_of(db, chat_id))["taken_by"] == account
    assert stand_in.calls("sendMessage") == 1
    assert waits == []
    assert inbox_lines(caplog) == [
        (logging.INFO, f"inbox: account {account} took chat {chat_id} over"),
        (
            logging.WARNING,
            f"inbox: chat {chat_id} couldn't be told who answers in it now ({why})",
        ),
    ]


async def test_a_chat_is_taken_over_and_handed_back_before_it_is_told_and_holds_no_connection(
    resources_opened: list[Resources],  # noqa: F811 - the fixture imported above
    answering: httpx.AsyncClient,
    stand_in: StandIn,  # noqa: F811 - the fixture imported above
    db: AsyncSession,
    clock: Any,
) -> None:
    """While Telegram is still asked to take each sentence: whatever comes of the send, or
    of the process meanwhile, the bot knows already who answers the chat."""
    chat_id = await an_asking_chat(db, clock)
    [resources] = resources_opened
    pool = resources.engine.pool
    assert isinstance(pool, QueuePool)

    async def taken_while_told(change: Any, sends: int) -> Any:
        """Since when the chat is taken, while its `sends`th message, of `change`, is
        being sent."""
        sending = stand_in.hold("sendMessage")
        asking = asyncio.create_task(change(answering, chat_id))
        try:
            await until(lambda: stand_in.calls("sendMessage") == sends)
            taken_at = (await row_of(db, chat_id))["taken_at"]
            # The chat's own task, which the take-over woke, reads it, and ends.
            await until(lambda: pool.checkedout() == 0)
        finally:
            sending.set()
        assert (await asyncio.wait_for(asking, PATIENCE_S)).json()["told"] is True
        return taken_at

    assert await taken_while_told(take, 1) == clock.now
    assert await taken_while_told(hand_back, 2) is None


async def test_what_waited_for_its_chat_to_fall_quiet_is_whoever_takes_the_chats(
    answering: httpx.AsyncClient,
    stand_in: StandIn,  # noqa: F811 - the fixture imported above
    model: Any,
    db: AsyncSession,
    held_quiet: HeldQuiet,  # noqa: F811 - the fixture imported above
) -> None:
    """The take-over wakes the chat's task, whose wait would never run out here: it reads
    the chat again, and keeps the question as a line, unanswered."""
    held_quiet.over.set()
    stand_in.message(ADA, "Get me a human")
    await until(lambda: len(stand_in.sent(ADA)) == 1)
    await settled(db)
    held_quiet.over.clear()
    asked_before = len(held_quiet.asked)
    stand_in.message(ADA, "My brakes squeak")
    await until(lambda: len(held_quiet.asked) == asked_before + 1)
    chat_id = await db.scalar(select(ChannelChat.id))
    assert chat_id is not None

    response = await take(answering, chat_id)
    await settled(db)

    assert response.status_code == 200
    assert {line for _, _, line, _ in await lines_kept(db)} == {
        "Get me a human",
        "My brakes squeak",
    }
    assert stand_in.messages(ADA) == [("text", NO_PERSON["en"]), ("text", TAKEN_OVER["en"])]
    assert model.requests == []


async def test_a_chat_of_a_channel_that_isnt_connected_is_handed_back_and_no_more(
    answering: httpx.AsyncClient,
    stand_in: StandIn,  # noqa: F811 - the fixture imported above
    db: AsyncSession,
    clock: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Held with another bot than the one whose token the installation has now: not taken
    over, and nothing of it changed; not answered in by the account that took it while it
    was connected, nothing kept; and handed back, though it can't be told."""
    account = await account_of(answering)
    chat_id = await an_asking_chat(db, clock, account=ANOTHER_BOT)
    before = await row_of(db, chat_id)

    refused_with(await take(answering, chat_id), 409, NOT_CONNECTED)
    assert await row_of(db, chat_id) == before
    await taken(db, chat_id, account, clock.now)
    refused_with(await answer(answering, chat_id), 409, NOT_CONNECTED)
    response = await hand_back(answering, chat_id)

    assert (response.status_code, response.json()) == (200, {"told": False})
    assert (await row_of(db, chat_id))["taken_at"] is None
    assert [line for _, _, line, _ in await lines_kept(db)] == ["Get me a human"]
    assert stand_in.sent() == []
    assert inbox_lines(caplog) == [
        (logging.INFO, f"inbox: account {account} handed chat {chat_id} back"),
        (
            logging.WARNING,
            f"inbox: chat {chat_id} couldn't be told who answers in it now (not_connected)",
        ),
    ]


# --- An answer in it --------------------------------------------------------------------


async def test_an_answer_is_sent_as_it_is_written_and_kept_as_the_staffs_line(
    answering: httpx.AsyncClient,
    stand_in: StandIn,  # noqa: F811 - the fixture imported above
    db: AsyncSession,
    clock: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """In one plain message, its Markdown not drawn and its address without a preview, but
    for the white space at its ends; dated by when it had been sent, not by when it was
    asked for; the line the answer says is the one the read says after it, and one line of
    the log says who answered in which chat, and none what."""
    account = await account_of(answering)
    chat_id = await an_asking_chat(db, clock)
    await take(answering, chat_id)
    said = "**Good morning**,\n\nsee https://example.org"
    sending = stand_in.hold("sendMessage")

    asking = asyncio.create_task(answer(answering, chat_id, f" \n{said}\t\n"))
    await until(lambda: stand_in.calls("sendMessage") == 2)
    clock.advance(seconds=7)
    sending.set()
    response = await asyncio.wait_for(asking, PATIENCE_S)

    line = {"at": "2026-11-10T12:00:07Z", "by": "staff", "text": said}
    assert (response.status_code, response.json()) == (201, line)
    assert stand_in.sent() == [plain(TAKEN_OVER["en"]), plain(said)]
    assert stand_in.drawn() == []
    _, read = await both(answering, chat_id)
    assert read.json()["lines"] == [
        {"at": "2026-11-10T12:00:00Z", "by": "person", "text": "Get me a human"},
        line,
    ]
    assert inbox_lines(caplog)[1:] == [
        (logging.INFO, f"inbox: account {account} answered in chat {chat_id}")
    ]
    assert "Good morning" not in caplog.text


async def test_no_connection_to_the_database_is_held_while_an_answer_is_sent(
    resources_opened: list[Resources],  # noqa: F811 - the fixture imported above
    answering: httpx.AsyncClient,
    stand_in: StandIn,  # noqa: F811 - the fixture imported above
    db: AsyncSession,
    clock: Any,
) -> None:
    """The channel is given seconds to take it, and the pool's connections are every
    request's; and the chat's row is free meanwhile: another account hands it back, and
    the answer, which was sent, is kept all the same."""
    chat_id = await an_asking_chat(db, clock)
    await taken(db, chat_id, await account_of(answering), clock.now)
    [resources] = resources_opened
    pool = resources.engine.pool
    assert isinstance(pool, QueuePool)
    sending = stand_in.hold("sendMessage")

    asking = asyncio.create_task(answer(answering, chat_id))
    try:
        await until(lambda: stand_in.calls("sendMessage") == 1)
        held_meanwhile = pool.checkedout()
        await asyncio.wait_for(handed_back(db, chat_id), PATIENCE_S)
        clock.advance(seconds=1)
    finally:
        sending.set()
    response = await asyncio.wait_for(asking, PATIENCE_S)

    assert held_meanwhile == 0
    assert response.status_code == 201
    assert [line for _, _, line, _ in await lines_kept(db)] == ["Get me a human", "Good morning"]


async def test_only_the_account_that_took_a_chat_over_answers_in_it(
    answering: httpx.AsyncClient,
    stand_in: StandIn,  # noqa: F811 - the fixture imported above
    db: AsyncSession,
    clock: Any,
) -> None:
    """Nobody does in one that isn't taken, and another account doesn't in one that is:
    nothing is sent, and no line kept."""
    chat_id = await an_asking_chat(db, clock)
    other = await another(answering, db)

    refused_with(
        await answer(answering, chat_id), 409, "Take this chat over before you answer in it."
    )
    await take(answering, chat_id)
    refused_with(await answer(other, chat_id), 409, TAKEN_BY_ANOTHER)

    assert stand_in.texts(ADA) == [TAKEN_OVER["en"]]
    assert [line for _, _, line, _ in await lines_kept(db)] == ["Get me a human"]


@FAILURES
async def test_an_answer_the_channel_doesnt_take_is_said_so_and_kept_nowhere(
    answering: httpx.AsyncClient,
    stand_in: StandIn,  # noqa: F811 - the fixture imported above
    db: AsyncSession,
    clock: Any,
    waits: list[float],  # noqa: F811 - the fixture imported above
    failure: Any,
    why: str,
) -> None:
    """Refused, that it was, with what may be behind it; for now, that it may be sent
    again. Asked once: neither waited for nor tried again; and the chat stays the
    account's."""
    chat_id = await an_asking_chat(db, clock)
    await take(answering, chat_id)
    stand_in.fail("sendMessage", failure)

    response = await answer(answering, chat_id)

    if why == "refused":
        refused_with(
            response,
            409,
            "The channel refused the message, and it wasn't sent. On Telegram the person may"
            " have blocked the bot; on WhatsApp a message is taken only within 24 hours of the"
            " person's last one.",
        )
    else:
        refused_with(response, 503, "The message couldn't be sent for now. Try again in a moment.")
    assert stand_in.calls("sendMessage") == 2
    assert waits == []
    assert [line for _, _, line, _ in await lines_kept(db)] == ["Get me a human"]
    assert (await answer(answering, chat_id)).status_code == 201


@pytest.mark.parametrize(
    "said",
    ["", " \n\t ", "a" * 4_097, "🚲" * 2_049],
    ids=["nothing", "white space alone", "4,097 letters", "2,049 emoji"],
)
async def test_an_answer_that_makes_no_one_message_is_refused_before_anything_is_sent(
    answering: httpx.AsyncClient,
    stand_in: StandIn,  # noqa: F811 - the fixture imported above
    db: AsyncSession,
    clock: Any,
    said: str,
) -> None:
    """An emoji is two UTF-16 code units, of which a message takes 4,096. The refusal says
    where it is wrong, and never what was sent."""
    chat_id = await an_asking_chat(db, clock)
    await taken(db, chat_id, await account_of(answering), clock.now)

    response = await answer(answering, chat_id, said)

    assert (response.status_code, response.headers["content-type"]) == (422, PROBLEM)
    assert [error["where"] for error in response.json()["errors"]] == ["body.text"]
    for sent in ("aaaa", "🚲"):
        assert sent not in response.text
    assert stand_in.sent() == []
    assert [line for _, _, line, _ in await lines_kept(db)] == ["Get me a human"]


@pytest.mark.parametrize("said", ["a" * 4_096, "🚲" * 2_048], ids=["letters", "emoji"])
async def test_an_answer_of_4096_code_units_is_sent_as_one_message(
    answering: httpx.AsyncClient,
    stand_in: StandIn,  # noqa: F811 - the fixture imported above
    db: AsyncSession,
    clock: Any,
    said: str,
) -> None:
    """Counted without the white space at its ends."""
    chat_id = await an_asking_chat(db, clock)
    await taken(db, chat_id, await account_of(answering), clock.now)

    response = await answer(answering, chat_id, f"  {said}\n")

    assert response.status_code == 201
    assert stand_in.texts(ADA) == [said]


# --- Handed back ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "sentence"),
    [("Get me a human", HANDED_BACK["en"]), ("temsilci lütfen", HANDED_BACK["tr"])],
    ids=["in English", "in Turkish"],
)
async def test_a_chat_handed_back_by_another_account_is_told_so_and_answered_by_the_bot_again(
    answering: httpx.AsyncClient,
    stand_in: StandIn,  # noqa: F811 - the fixture imported above
    model: Any,
    db: AsyncSession,
    clock: Any,
    caplog: pytest.LogCaptureFixture,
    said: str,
    sentence: str,
) -> None:
    """In its request's language, in one plain message; the chat is off the list, and a
    404 by its id, until it asks again; and its next message is the bot's to answer, in a
    conversation that holds nothing of what was written meanwhile."""
    chat_id = await an_asking_chat(db, clock, said)
    await take(answering, chat_id)
    await answer(answering, chat_id)
    other = await another(answering, db)
    account = await account_of(other)

    response = await hand_back(other, chat_id)

    assert (response.status_code, response.json()) == (200, {"told": True})
    assert stand_in.sent()[-1] == plain(sentence)
    assert len(stand_in.sent()) == 3
    assert inbox_lines(caplog)[-1] == (
        logging.INFO,
        f"inbox: account {account} handed chat {chat_id} back",
    )
    listed, read = await both(answering, chat_id)
    assert listed.json() == {"chats": [], "more": False}
    refused_with(read, 404, NO_SUCH_CHAT)
    refused_with(await hand_back(answering, chat_id), 404, NO_SUCH_CHAT)
    stand_in.message(ADA, "Name a bike part.")
    await until(lambda: len(stand_in.drawn(ADA)) == 1)
    [request] = model.requests
    assert history(request) == [Asked("Name a bike part.")]


async def test_a_chat_nobody_has_taken_over_isnt_handed_back(
    answering: httpx.AsyncClient,
    stand_in: StandIn,  # noqa: F811 - the fixture imported above
    db: AsyncSession,
    clock: Any,
) -> None:
    chat_id = await an_asking_chat(db, clock)
    before = await row_of(db, chat_id)

    refused_with(await hand_back(answering, chat_id), 409, "This chat isn't taken over.")

    assert await row_of(db, chat_id) == before
    assert stand_in.sent() == []


@FAILURES
async def test_a_chat_that_cant_be_told_is_handed_back_all_the_same(
    answering: httpx.AsyncClient,
    stand_in: StandIn,  # noqa: F811 - the fixture imported above
    db: AsyncSession,
    clock: Any,
    caplog: pytest.LogCaptureFixture,
    waits: list[float],  # noqa: F811 - the fixture imported above
    failure: Any,
    why: str,
) -> None:
    """As at the take-over: once, with one warning."""
    chat_id = await an_asking_chat(db, clock)
    await take(answering, chat_id)
    stand_in.fail("sendMessage", failure)

    response = await hand_back(answering, chat_id)

    assert (response.status_code, response.json()) == (200, {"told": False})
    assert (await row_of(db, chat_id))["taken_at"] is None
    assert stand_in.calls("sendMessage") == 2
    assert waits == []
    assert inbox_lines(caplog)[-1] == (
        logging.WARNING,
        f"inbox: chat {chat_id} couldn't be told who answers in it now ({why})",
    )
