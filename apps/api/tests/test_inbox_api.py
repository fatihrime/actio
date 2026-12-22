"""The inbox's two routes, through an app: who may read them, by the plan of their account,
asked at every request; the chats of the installation's channels that asked for a person,
and what was said in one, as the app's own Telegram bot left them, against a stand-in for
Telegram; and that reading them asks and sends nothing, and changes nothing. How the chats
and their lines are read, in every case, is in `test_handover.py`.

Whatever a test here does, no line of the log holds a chat's id on its channel, a person's
phone number among them, at any level."""

import logging
import uuid
from datetime import timedelta
from typing import Any

import httpx
import pytest
from apps.api.tests.test_channels_api import (
    ADA,
    DONE,
    bot,  # noqa: F401 - a fixture, which pytest finds by its name here
    quiets,  # noqa: F401 - as `bot`: `waits` asks for it
    settled,
    stand_in,  # noqa: F401 - as `bot`
    until,
    waits,  # noqa: F401 - as `bot`
    with_bot,  # noqa: F401 - as `bot`
)
from apps.api.tests.test_handover import BOT, NUMBER, a_chat, asked
from apps.api.tests.test_keys_api import DENIZ, PROBLEM
from apps.api.tests.test_telegram import StandIn
from apps.api.tests.test_whatsapp import PHONE
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from actio.api import inbox as inbox_routes
from actio.api.dependencies import NEEDS_A_SESSION, inbox_allowed
from actio.channels.models import ChannelChat
from actio.core.settings import Settings
from actio.identity import accounts
from actio_llm import TextDelta

# Each test's app works on a migrated database of its own.
pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("migrated")]

DESK = {"desk": {"title": "Desk", "inbox": True}}
"""A plan beside the tests' two, `guest` and `member`, which don't open the inbox: one for
the people who answer the chats."""

NO_SUCH_CHAT = "No chat with this id has asked for a person."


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


async def sign_up(browser: httpx.AsyncClient, db: AsyncSession, *, plan: str | None) -> uuid.UUID:
    """A new account in the browser, put on `plan`, unless `None`. Its id."""
    signed_up = await browser.post("/api/account", json=DENIZ)
    assert signed_up.status_code == 201, signed_up.text
    if plan is not None:
        await put_on(db, plan)
    return uuid.UUID(signed_up.json()["id"])


async def put_on(db: AsyncSession, plan: str | None) -> None:
    """Put the account on `plan` of its own, as `actio plan` does, or with `None` take its
    own plan away."""
    await accounts.put_on_plan(db, email=DENIZ["email"], plan=plan)
    await db.commit()


async def both(browser: httpx.AsyncClient, chat_id: uuid.UUID) -> list[httpx.Response]:
    """The list, and the chat `chat_id`."""
    return [await browser.get("/api/inbox"), await browser.get(f"/api/inbox/{chat_id}")]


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


async def test_without_a_session_neither_route_is_answered(
    start_app: Any, settings: Settings, plans_with: Any, db: AsyncSession, clock: Any
) -> None:
    chat_id = await a_chat(db, "1")
    await asked(db, chat_id, clock.now, "Get me a human")
    browser = await start_app(settings, plans=plans_with(plans=DESK))

    for response in await both(browser, chat_id):
        assert (response.status_code, response.headers["content-type"]) == (401, PROBLEM)
        assert response.json()["detail"] == NEEDS_A_SESSION


async def test_a_guest_is_refused_whatever_the_guests_plan_says(
    start_app: Any, settings: Settings, plans_with: Any, db: AsyncSession, clock: Any
) -> None:
    chat_id = await a_chat(db, "1")
    await asked(db, chat_id, clock.now, "Get me a human")
    browser = await start_app(
        settings, plans=plans_with(plans={"guest": {"title": "Guest", "inbox": True}})
    )
    await browser.post("/api/session/guest")

    for response in await both(browser, chat_id):
        assert (response.status_code, response.headers["content-type"]) == (403, PROBLEM)
        assert response.json()["detail"] == (
            "A guest can't open the inbox. Sign up first, with POST /api/account."
        )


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
    chat = {"id": str(chat_id), "channel": "telegram", "asked_at": "2026-11-10T12:01:00Z"}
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
    """The plan gives the chats that asked, and no other."""
    never = await a_chat(db, "1")

    for chat_id in (never, uuid.uuid4()):
        response = await desk.get(f"/api/inbox/{chat_id}")
        assert (response.status_code, response.headers["content-type"]) == (404, PROBLEM)
        assert response.json()["detail"] == NO_SUCH_CHAT
    assert (await desk.get("/api/inbox")).json() == {"chats": [], "more": False}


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
