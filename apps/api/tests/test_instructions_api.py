"""An account's instructions over HTTP (ADR 0098): what its owner wrote for every answer in
its conversations to go by, read and replaced through `/api/instructions`, whose they are,
and what a turn of the page tells its model of them, read from what a `lineup`'s models
were asked (`ScriptedModel.requests`). And, last, the same of the style kept beside them,
one of three ready-made ways of answering (ADR 0099).

The words a model is told, and where they stand, are held in `test_answering.py`, and what
a turn that offers tools, one that brings documents, a channel's turn, a chat completion
and a title's request do with them beside each of those (`test_turns_tools_api.py`,
`test_turns_documents_api.py`, `test_channels_api.py`, `test_gateway_api.py`,
`test_titles.py`)."""

import json
import logging
import uuid
from typing import Any

import httpx
import psycopg
import pytest
from apps.api.tests.test_handover import statements
from apps.api.tests.test_turns_api import Chat, asking
from sqlalchemy import Engine, event, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from actio.chat import context
from actio.core.settings import Settings
from actio.identity.accounts import STYLES, Style
from actio.identity.models import User
from actio_llm import (
    Assistant,
    Finish,
    FinishReason,
    ProviderUnavailableError,
    System,
    TextDelta,
    Usage,
)
from actio_llm import User as Asked

pytestmark = pytest.mark.anyio

PROBLEM = "application/problem+json"
PATH = "/api/instructions"
DENIZ = {"email": "deniz@example.com", "password": "correct horse battery staple"}
ECE = {"email": "ece@example.com", "password": "another long password"}
OF_DENIZ = "Always answer in Turkish.\n\nMy name is Deniz."
"""Instructions as they are kept, of two paragraphs."""
OF_ECE = "Keep every answer to two sentences at most."
DONE = Finish(FinishReason.STOP, Usage(input_tokens=12, output_tokens=6))


type Both = tuple[str, str | None]
"""A text and a style, as the API says them together."""


def both_in(response: httpx.Response) -> Both:
    """What an answer of either route says is kept, and it says nothing else."""
    assert response.status_code == 200, response.text
    said = response.json()
    assert list(said) == ["text", "style"]
    return said["text"], said["style"]


async def put_both(browser: httpx.AsyncClient, text: str, style: str | None) -> Both:
    """Replace the account's instructions, its text and its style: what the answer says was
    kept."""
    return both_in(await browser.put(PATH, json={"text": text, "style": style}))


async def read_both(browser: httpx.AsyncClient) -> Both:
    return both_in(await browser.get(PATH))


async def put(browser: httpx.AsyncClient, text: str) -> str:
    """Replace the account's instructions by a text alone: what the answer says was kept,
    with no style."""
    kept, style = both_in(await browser.put(PATH, json={"text": text}))
    assert style is None
    return kept


async def read(browser: httpx.AsyncClient) -> str:
    """The text of an account that chose no style."""
    kept, style = await read_both(browser)
    assert style is None
    return kept


async def in_the_rows(db: AsyncSession) -> dict[uuid.UUID, str | None]:
    """What the database has of each account now, by the account's id."""
    found = await db.execute(select(User.id, User.instructions))
    await db.commit()  # the next look starts from what the database has then
    return {row.id: row.instructions for row in found}


# --- Kept, and read back ----------------------------------------------------------------


async def test_what_was_put_is_read_back_by_every_session_of_the_account(
    start_app: Any, settings: Settings, migrated: str
) -> None:
    assert migrated
    laptop, phone = await start_app(settings), await start_app(settings)
    await laptop.post("/api/account", json=DENIZ)
    await phone.post("/api/session", json=DENIZ)

    at_first = await read(laptop)
    kept = await put(laptop, OF_DENIZ)
    after_one = (await read(laptop), await read(phone))
    await put(phone, OF_ECE)
    after_another = (await read(laptop), await read(phone))

    assert at_first == ""
    assert kept == OF_DENIZ
    assert after_one == (OF_DENIZ, OF_DENIZ)
    assert after_another == (OF_ECE, OF_ECE)


async def test_the_white_space_at_a_texts_ends_is_taken_off_and_inside_it_kept(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    await api.post("/api/session/guest")
    inside = "Always answer in Turkish.\n\n  My name is Deniz.\t"

    kept = await put(api, f" \n\t{inside}\u00a0\r\n ")

    assert kept == inside.rstrip() == "Always answer in Turkish.\n\n  My name is Deniz."
    assert await read(api) == kept
    assert list((await in_the_rows(db)).values()) == [kept]


@pytest.mark.parametrize("nothing", ["", " ", "\n \r\n\t\u00a0"], ids=["empty", "a space", "blank"])
async def test_a_text_of_nothing_takes_them_away_and_the_row_holds_none(
    api: httpx.AsyncClient, db: AsyncSession, nothing: str
) -> None:
    """Null, as before any were kept: never an empty text, which the database refuses."""
    me = uuid.UUID((await api.post("/api/session/guest")).json()["id"])
    await put(api, OF_DENIZ)
    before = await in_the_rows(db)

    kept = await put(api, nothing)

    assert before == {me: OF_DENIZ}
    assert kept == await read(api) == ""
    assert await in_the_rows(db) == {me: None}


@pytest.mark.parametrize("letter", ["a", "ş", "😀"], ids=["ascii", "two bytes", "an emoji"])
async def test_two_thousand_characters_are_kept_and_one_more_is_refused(
    api: httpx.AsyncClient, letter: str
) -> None:
    """Characters, not bytes, nor the halves JSON may spell one in. Spelled so, the longest
    text is still a body the proxy lets through on a short path, 32 KB. White space counts
    as it was sent. A refusal says where it is wrong, repeats nothing of what was sent, and
    changes nothing."""
    await api.post("/api/session/guest")
    longest = json.dumps({"text": letter * 2_000}).encode()

    taken = await api.put(PATH, content=longest, headers={"content-type": "application/json"})
    refused = [
        await api.put(PATH, json={"text": text}) for text in (letter * 2_001, f"{letter * 1_999}  ")
    ]

    assert len(longest) < 32_000
    assert both_in(taken) == (letter * 2_000, None)
    for response in refused:
        assert (response.status_code, response.headers["content-type"]) == (422, PROBLEM)
        assert [error["where"] for error in response.json()["errors"]] == ["body.text"]
        assert letter * 5 not in response.text
    assert await read(api) == letter * 2_000


# --- Whose they are ---------------------------------------------------------------------


@pytest.mark.parametrize("method", ["GET", "PUT"])
async def test_without_a_session_there_are_none_to_read_or_replace(
    api: httpx.AsyncClient, method: str
) -> None:
    response = await api.request(method, PATH, json={"text": OF_DENIZ})
    described = (await api.get("/api/openapi.json")).json()["paths"][PATH][method.lower()]

    assert (response.status_code, response.headers["content-type"]) == (401, PROBLEM)
    assert response.json()["detail"] == (
        "This needs a session. Start one with POST /api/session/guest."
    )
    assert "401" in described["responses"]


async def test_one_account_neither_reads_nor_changes_anothers(
    start_app: Any, settings: Settings, migrated: str
) -> None:
    assert migrated
    deniz, ece = await start_app(settings), await start_app(settings)
    await deniz.post("/api/account", json=DENIZ)
    await ece.post("/api/account", json=ECE)
    await put(deniz, OF_DENIZ)

    at_first = await read(ece)
    await put(ece, OF_ECE)
    both = (await read(deniz), await read(ece))
    await put(ece, "")

    assert at_first == ""
    assert both == (OF_DENIZ, OF_ECE)
    assert (await read(deniz), await read(ece)) == (OF_DENIZ, "")


async def test_a_guest_has_its_own_and_keeps_them_when_it_signs_up(api: httpx.AsyncClient) -> None:
    await api.post("/api/session/guest")
    await put(api, OF_DENIZ)

    signed_up = await api.post("/api/account", json=DENIZ)

    assert signed_up.status_code == 201
    assert await read(api) == OF_DENIZ


@pytest.mark.parametrize("the_accounts", [OF_ECE, ""], ids=["some of its own", "none"])
async def test_a_guest_that_logs_in_finds_the_accounts_as_they_were_and_leaves_its_own(
    start_app: Any, settings: Settings, migrated: str, db: AsyncSession, the_accounts: str
) -> None:
    """Its conversations and documents go with it, and these don't: they are a setting of
    an account's, and the account it logs in to has its own, or has chosen none."""
    assert migrated
    laptop, phone = await start_app(settings), await start_app(settings)
    account = uuid.UUID((await laptop.post("/api/account", json=ECE)).json()["id"])
    await put(laptop, the_accounts)
    await phone.post("/api/session/guest")
    await put(phone, OF_DENIZ)

    logged_in = await phone.post("/api/session", json=ECE)

    assert logged_in.status_code == 200
    assert (await read(phone), await read(laptop)) == (the_accounts, the_accounts)
    assert await in_the_rows(db) == {account: the_accounts or None}


@pytest.mark.parametrize(
    "body",
    [{"text": OF_DENIZ}, {"text": OF_DENIZ, "style": "concise"}, {"text": "", "style": "concise"}],
    ids=["a text", "a text and a style", "a style"],
)
async def test_an_account_gone_while_its_text_came_is_answered_as_no_session(
    api: httpx.AsyncClient, db: AsyncSession, migrated: str, body: dict[str, str]
) -> None:
    """As a guest that logged in to its account from another tab, or that the sweep
    deleted, after its session was read and before its text was kept: the 401 of a request
    without a session, never "none kept", which would read as a text taken away."""
    me = uuid.UUID((await api.post("/api/session/guest")).json()["id"])

    def gone_by_then(*given: Any) -> None:
        """The account's row deleted, by another connection, just before the statement
        that would keep the text is sent."""
        if given[2].startswith("UPDATE users"):
            with psycopg.connect(migrated) as another:
                another.execute("DELETE FROM users WHERE id = %s", (me,))

    event.listen(Engine, "before_cursor_execute", gone_by_then)
    try:
        refused = await api.put(PATH, json=body)
    finally:
        event.remove(Engine, "before_cursor_execute", gone_by_then)

    assert (refused.status_code, refused.headers["content-type"]) == (401, PROBLEM)
    assert refused.json()["detail"] == (
        "This needs a session. Start one with POST /api/session/guest."
    )
    assert await in_the_rows(db) == {}


async def test_only_the_two_routes_and_a_turns_start_ask_the_database_for_them(
    start_app: Any, settings: Settings, migrated: str, lineup: Any
) -> None:
    """A session is read at every request, with its account's whole row, and a login and a
    change of the password read that row too: none of them loads up to 2,000 characters
    that nothing there reads, nor the style beside them. The routes ask once each, for
    both, and a turn's start once."""
    assert migrated
    lineup.add("standard", TextDelta("The saddle."), DONE)
    browser = await start_app(settings, catalog=lineup.catalog())
    await browser.post("/api/account", json=DENIZ)
    await put_both(browser, OF_DENIZ, "concise")
    renewed = {"current_password": DENIZ["password"], "new_password": "a brand new password"}

    def naming_them(sent: list[str]) -> list[str]:
        """The first word of each statement that names either column, and each names both."""
        naming = [each for each in sent if "users.instructions" in each or "users.style" in each]
        assert all("users.instructions" in each and "users.style" in each for each in naming)
        return [statement.split()[0] for statement in naming]

    with statements() as elsewhere:
        answered = [
            await browser.get("/api/me"),
            await browser.get("/api/conversations"),
            await browser.get("/api/usage"),
            await browser.put("/api/account/password", json=renewed),
            await browser.post("/api/session", json=DENIZ | {"password": "a brand new password"}),
        ]
    with statements() as reading:
        await read_both(browser)
    with statements() as replacing:
        await put_both(browser, OF_ECE, "formal")
    with statements() as asked:
        answered.append(await Chat(browser).ask("Name a bike part."))

    assert [response.status_code for response in answered] == [200, 200, 200, 204, 200, 200]
    assert sum("JOIN users" in statement for statement in elsewhere) >= 4  # the sessions' reads
    assert naming_them(elsewhere) == []
    assert naming_them(reading) == ["SELECT"]
    assert naming_them(replacing) == ["UPDATE"]
    assert naming_them(asked) == ["SELECT"]


# --- What a model is told -----------------------------------------------------------------


async def test_a_question_and_an_answer_asked_again_tell_the_model_them(
    start_app: Any, settings: Settings, migrated: str, lineup: Any, clock: Any
) -> None:
    """As they are kept, in the turn's system text and nowhere else: what the conversation
    keeps, and says when it is read, holds nothing of them."""
    assert migrated
    model = lineup.add("standard", TextDelta("Sele."), DONE)
    browser = await start_app(settings, catalog=lineup.catalog())
    await browser.post("/api/session/guest")
    await put(browser, f"\n{OF_DENIZ}\n")
    chat = Chat(browser)
    question = asking("Name a bike part.")

    first = await chat.turn(question)
    again = await chat.turn({"answer_to": question["message"]["id"]})

    assert (first.status_code, again.status_code) == (200, 200)
    told = [
        System(context.instructions(clock.now, personal=OF_DENIZ)),
        Asked("Name a bike part."),
    ]
    assert [request.messages for request in model.requests] == [told, told]
    for said in (first.text, again.text, json.dumps(await chat.read(), ensure_ascii=False)):
        assert "Always answer in Turkish." not in said


async def test_a_turn_is_told_its_own_accounts_instructions_and_never_anothers(
    start_app: Any, settings: Settings, migrated: str, lineup: Any, clock: Any
) -> None:
    """Two accounts that each wrote some, and a guest that wrote none, ask the one model,
    one after the other in one browser: each is told its own, and the guest what a turn is
    told without any, to the character."""
    assert migrated
    model = lineup.add("standard", TextDelta("Sele."), DONE)
    browser = await start_app(settings, catalog=lineup.catalog())
    await browser.post("/api/account", json=DENIZ)
    await put(browser, OF_DENIZ)
    await browser.delete("/api/session")
    await browser.post("/api/account", json=ECE)
    await put(browser, OF_ECE)

    as_ece = await Chat(browser).ask("Name a bike part.")
    await browser.delete("/api/session")
    await browser.post("/api/session/guest")
    as_a_guest = await Chat(browser).ask("Name a bike part.")
    await browser.delete("/api/session")
    await browser.post("/api/session", json=DENIZ)
    as_deniz = await Chat(browser).ask("Name a bike part.")

    assert [response.status_code for response in (as_ece, as_a_guest, as_deniz)] == [200] * 3
    assert [request.messages[0] for request in model.requests] == [
        System(context.instructions(clock.now, personal=OF_ECE)),
        System(context.instructions(clock.now)),
        System(context.instructions(clock.now, personal=OF_DENIZ)),
    ]


async def test_a_change_holds_from_the_next_question_of_a_conversation_that_goes_on(
    start_app: Any, settings: Settings, migrated: str, lineup: Any, clock: Any
) -> None:
    """Begun before there were any, asked on with some, with others, and with none again,
    told what it was before the first to the character. The branch says nothing of which
    held."""
    assert migrated
    model = lineup.add("standard", TextDelta("The saddle."), DONE)
    browser = await start_app(settings, catalog=lineup.catalog())
    await browser.post("/api/session/guest")
    chat = Chat(browser)

    response = await chat.ask("Question 0")
    for number, text in enumerate([OF_DENIZ, OF_ECE, ""], start=1):
        await put(browser, text)
        response = await chat.ask(f"Question {number}", after=response)

    today = context.instructions(clock.now)
    assert [request.messages[0] for request in model.requests] == [
        System(today),
        System(context.instructions(clock.now, personal=OF_DENIZ)),
        System(context.instructions(clock.now, personal=OF_ECE)),
        System(today),
    ]
    assert model.requests[-1].messages[1:] == [
        Asked("Question 0"),
        Assistant("The saddle."),
        Asked("Question 1"),
        Assistant("The saddle."),
        Asked("Question 2"),
        Assistant("The saddle."),
        Asked("Question 3"),
    ]


async def test_a_model_that_stands_in_is_told_them_as_the_one_asked_was(
    start_app: Any, settings: Settings, migrated: str, lineup: Any, clock: Any
) -> None:
    assert migrated
    asked = lineup.add("standard", ProviderUnavailableError("busy"), then=["second"])
    stands_in = lineup.add("second", TextDelta("Sele."), DONE)
    browser = await start_app(settings, catalog=lineup.catalog())
    await browser.post("/api/session/guest")
    await put(browser, OF_DENIZ)

    response = await Chat(browser).ask("Name a bike part.")

    assert response.status_code == 200
    told = System(context.instructions(clock.now, personal=OF_DENIZ))
    assert [model.requests[-1].messages[0] for model in (asked, stands_in)] == [told, told]


async def test_no_line_of_the_log_holds_a_word_of_them(
    start_app: Any,
    settings: Settings,
    migrated: str,
    lineup: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Kept, refused as too long, read, and told to a model that fails and to the one that
    answers in its place, which the log does say, by the turn's id."""
    caplog.set_level(logging.DEBUG)
    assert migrated
    lineup.add("standard", ProviderUnavailableError("busy"), then=["second"])
    model = lineup.add("second", TextDelta("The saddle."), DONE)
    browser = await start_app(settings, catalog=lineup.catalog())
    await browser.post("/api/session/guest")
    text = "Call me Zanzibarhopper."

    await put(browser, text)
    too_long = await browser.put(PATH, json={"text": text * 100})
    assert await read(browser) == text
    response = await Chat(browser).ask("Name a bike part.")

    assert (too_long.status_code, response.status_code) == (422, 200)
    assert text in model.requests[0].messages[0].content
    assert any(record.name == "actio.chat.answering" for record in caplog.records)
    assert "zanzibarhopper" not in caplog.text.lower()


# --- The style kept beside them (ADR 0099) --------------------------------------------------


async def test_a_style_is_kept_beside_the_text_and_a_put_replaces_both(
    start_app: Any, settings: Settings, migrated: str
) -> None:
    """Every style by its name, read back by every session of the account. An empty text
    takes no style with it; no style, `null` or left out, no text."""
    assert migrated
    laptop, phone = await start_app(settings), await start_app(settings)
    await laptop.post("/api/account", json=DENIZ)
    await phone.post("/api/session", json=DENIZ)

    at_first = await read_both(phone)
    of_each = [await put_both(laptop, OF_DENIZ, style) for style in STYLES]
    read_then = await read_both(phone)
    without_a_text = await put_both(laptop, " \n", "concise")
    read_after = await read_both(phone)
    await put_both(laptop, OF_DENIZ, "concise")
    taken_away = await put_both(laptop, OF_DENIZ, None)
    await put_both(laptop, OF_DENIZ, "concise")
    left_out = both_in(await laptop.put(PATH, json={"text": OF_DENIZ}))

    assert at_first == ("", None)
    assert of_each == [(OF_DENIZ, style) for style in STYLES]
    assert read_then == of_each[-1]
    assert without_a_text == read_after == ("", "concise")
    assert taken_away == left_out == await read_both(phone) == (OF_DENIZ, None)


@pytest.mark.parametrize("unknown", ["pirate", "", "Concise", " concise", 3, ["concise"]], ids=str)
async def test_a_style_there_is_none_of_is_refused_and_nothing_changes(
    api: httpx.AsyncClient, unknown: Any
) -> None:
    """The text sent with it neither. The refusal says where it is wrong, and repeats
    nothing of the text."""
    await api.post("/api/session/guest")
    await put_both(api, OF_DENIZ, "formal")

    refused = await api.put(PATH, json={"text": OF_ECE, "style": unknown})

    assert (refused.status_code, refused.headers["content-type"]) == (422, PROBLEM)
    assert [error["where"] for error in refused.json()["errors"]] == ["body.style"]
    assert OF_ECE not in refused.text
    assert await read_both(api) == (OF_DENIZ, "formal")


async def test_a_style_the_code_no_longer_has_is_read_as_none_and_told_to_no_model(
    start_app: Any, settings: Settings, migrated: str, lineup: Any, db: AsyncSession, clock: Any
) -> None:
    """One taken out of the code stays on the rows that hold it, and breaks nothing: the
    account's text is read and told as ever, and the next save writes over the name."""
    assert migrated
    model = lineup.add("standard", TextDelta("Sele."), DONE)
    browser = await start_app(settings, catalog=lineup.catalog())
    await browser.post("/api/session/guest")
    await put_both(browser, OF_DENIZ, "formal")
    await db.execute(update(User).values(style="pirate"))
    await db.commit()

    seen = await read_both(browser)
    answered = await Chat(browser).ask("Name a bike part.")
    kept = await put_both(browser, OF_DENIZ, "concise")

    assert answered.status_code == 200
    assert seen == (OF_DENIZ, None)
    [request] = model.requests
    assert request.messages[0] == System(context.instructions(clock.now, personal=OF_DENIZ))
    assert kept == await read_both(browser) == (OF_DENIZ, "concise")


async def test_a_question_and_an_answer_asked_again_tell_the_model_the_style_of_then(
    start_app: Any, settings: Settings, migrated: str, lineup: Any, clock: Any
) -> None:
    """A change holds from the next turn, in a conversation that goes on and for an answer
    asked again; with none again, the model is told what it was before the first, to the
    character. What the conversation keeps, and says when it is read, holds nothing of
    it."""
    assert migrated
    model = lineup.add("standard", TextDelta("Sele."), DONE)
    browser = await start_app(settings, catalog=lineup.catalog())
    await browser.post("/api/session/guest")
    chat = Chat(browser)
    question = asking("Name a bike part.")
    kept: list[tuple[str, Style | None]] = [("", "concise"), (OF_DENIZ, "formal"), ("", None)]

    answers = [await chat.turn(question)]
    for text, style in kept:
        await put_both(browser, text, style)
        answers.append(await chat.turn({"answer_to": question["message"]["id"]}))

    assert [answer.status_code for answer in answers] == [200] * 4
    today = System(context.instructions(clock.now))
    assert [request.messages[0] for request in model.requests] == [
        today,
        System(context.instructions(clock.now, style="concise")),
        System(context.instructions(clock.now, personal=OF_DENIZ, style="formal")),
        today,
    ]
    for request in model.requests:
        assert request.messages[1:] == [Asked("Name a bike part.")]
    for said in (*(answer.text for answer in answers), json.dumps(await chat.read())):
        assert context.IN_STYLE["concise"] not in said
        assert "concise" not in said


async def test_a_turn_is_told_its_own_accounts_style_and_never_anothers(
    start_app: Any, settings: Settings, migrated: str, lineup: Any, clock: Any
) -> None:
    """Two accounts that each chose one, and a guest that chose none, ask the one model, one
    after the other in one browser."""
    assert migrated
    model = lineup.add("standard", TextDelta("Sele."), DONE)
    browser = await start_app(settings, catalog=lineup.catalog())
    await browser.post("/api/account", json=DENIZ)
    await put_both(browser, "", "explanatory")
    await browser.delete("/api/session")
    await browser.post("/api/account", json=ECE)
    before_any = await read_both(browser)
    await put_both(browser, "", "formal")

    as_ece = await Chat(browser).ask("Name a bike part.")
    await browser.delete("/api/session")
    await browser.post("/api/session/guest")
    as_a_guest = await Chat(browser).ask("Name a bike part.")
    await browser.delete("/api/session")
    await browser.post("/api/session", json=DENIZ)
    as_deniz = await Chat(browser).ask("Name a bike part.")

    assert before_any == ("", None)
    assert [response.status_code for response in (as_ece, as_a_guest, as_deniz)] == [200] * 3
    assert [request.messages[0] for request in model.requests] == [
        System(context.instructions(clock.now, style="formal")),
        System(context.instructions(clock.now)),
        System(context.instructions(clock.now, style="explanatory")),
    ]


async def test_a_guest_keeps_its_style_when_it_signs_up(
    start_app: Any, settings: Settings, migrated: str, lineup: Any, clock: Any
) -> None:
    assert migrated
    model = lineup.add("standard", TextDelta("Sele."), DONE)
    browser = await start_app(settings, catalog=lineup.catalog())
    await browser.post("/api/session/guest")
    await put_both(browser, "", "concise")

    signed_up = await browser.post("/api/account", json=DENIZ)
    answered = await Chat(browser).ask("Name a bike part.")

    assert (signed_up.status_code, answered.status_code) == (201, 200)
    assert await read_both(browser) == ("", "concise")
    assert model.requests[0].messages[0] == System(context.instructions(clock.now, style="concise"))


@pytest.mark.parametrize("the_accounts", ["formal", None], ids=["one of its own", "none"])
async def test_a_guest_that_logs_in_leaves_its_style_behind_and_is_told_the_accounts(
    start_app: Any,
    settings: Settings,
    migrated: str,
    lineup: Any,
    clock: Any,
    the_accounts: Style | None,
) -> None:
    """As its instructions: a setting of an account's, and the account has its own, or has
    chosen none. In the conversation the guest began, too, which goes with it."""
    assert migrated
    model = lineup.add("standard", TextDelta("Sele."), DONE)
    browser = await start_app(settings, catalog=lineup.catalog())
    await browser.post("/api/account", json=ECE)
    await put_both(browser, "", the_accounts)
    await browser.delete("/api/session")
    await browser.post("/api/session/guest")
    await put_both(browser, OF_DENIZ, "concise")
    chat = Chat(browser)
    as_a_guest = await chat.ask("Name a bike part.")

    logged_in = await browser.post("/api/session", json=ECE)
    as_ece = await chat.ask("And another?", after=as_a_guest)

    assert [each.status_code for each in (as_a_guest, logged_in, as_ece)] == [200] * 3
    assert await read_both(browser) == ("", the_accounts)
    assert [request.messages[0] for request in model.requests] == [
        System(context.instructions(clock.now, personal=OF_DENIZ, style="concise")),
        System(context.instructions(clock.now, style=the_accounts)),
    ]
