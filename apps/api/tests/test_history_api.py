"""The search of an account's conversations over HTTP, `POST /api/conversations/search`
(ADR 0097): who finds what, how the words match, what is searched and what never is, the
order and the pages, what each conversation found says, and what is stored for it, by a
turn as the API stores one. How a text is cut and marked is in `test_history.py`.

Whatever a test here does, no line of the log holds the words `PRIVATE`, which some
search for and find, at any level."""

import logging
import traceback
import uuid
from datetime import datetime
from typing import Any

import httpx
import pytest
from apps.api.tests.test_cli import logging_put_back
from apps.api.tests.test_conversations_api import (
    DENIZ,
    PROBLEM,
    BikeParts,
    guest,
    later,
    said,
    started,
)
from apps.api.tests.test_handover import statements
from sqlalchemy import func, literal_column, select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from actio import cli
from actio.catalog import Catalog
from actio.chat import history, tree
from actio.chat.models import WORDS, Conversation, Message
from actio.chat.parts import CalledPart, CallFailedPart, CallingPart, Part, ReasoningPart, TextPart
from actio.core.ids import new_id
from actio.core.settings import Settings

pytestmark = pytest.mark.anyio

PATH = "/api/conversations/search"
SELIN = {"email": "selin@example.com", "password": "another long password"}

PRIVATE = ("zephyrine", "quillfeather")
"""Two words that stand in no code, no address and no name: what a person wrote, and what
another searched for."""


@pytest.fixture(autouse=True)
def _no_word_searched_for_or_found_in_the_log(caplog: pytest.LogCaptureFixture, logged: Any) -> Any:
    caplog.set_level(logging.DEBUG)
    yield
    lines = logged().lower()
    for word in PRIVATE:
        assert word not in lines


async def searched(client: httpx.AsyncClient, query: str, **more: Any) -> dict[str, Any]:
    """What a search for `query` answers."""
    response = await client.post(PATH, json={"query": query, **more})
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


async def found_by(client: httpx.AsyncClient, query: str) -> list[str]:
    """The ids of the conversations a search for `query` finds, in its order."""
    return [item["id"] for item in (await searched(client, query))["items"]]


async def talk(
    db: AsyncSession, user_id: uuid.UUID, *texts: str, at: datetime | None = None, **more: Any
) -> Conversation:
    """A conversation of the account, begun at `at`, noon unless given, that says these
    texts, a question and an answer by turns, a second apart."""
    begun = at or later(0)
    conversation = await started(db, user_id, at=begun, **more)
    last = None
    for place, each in enumerate(texts):
        role = "assistant" if place % 2 else "user"
        moment = begun + (later(1 / 60) - later(0)) * place
        last = await said(db, conversation, role, each, last, at=moment)
    return conversation


async def saying(db: AsyncSession, conversation: Conversation, *parts: Part) -> Message:
    """A question of these parts, a first message of the conversation."""
    message = await tree.append(
        db,
        conversation,
        message_id=new_id(),
        parent_id=None,
        role="user",
        parts=list(parts),
        now=later(1),
    )
    await db.commit()
    return message


def shown(pieces: list[dict[str, Any]]) -> str:
    """The pieces side by side, those found between square brackets."""
    return "".join(f"[{piece['text']}]" if piece["found"] else piece["text"] for piece in pieces)


# --- Who finds what -------------------------------------------------------------------


async def test_another_sites_page_cannot_search_a_visitors_conversations(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    await talk(db, await guest(api), "How tight is the saddle?")

    response = await api.post(
        PATH, json={"query": "saddle"}, headers={"Sec-Fetch-Site": "cross-site"}
    )

    assert response.status_code == 403
    assert response.headers["content-type"] == PROBLEM
    assert "saddle" not in response.text


@pytest.mark.parametrize("who", ["guests", "accounts"])
async def test_only_the_accounts_own_conversations_are_found(
    start_app: Any, settings: Settings, db: AsyncSession, who: str
) -> None:
    """By a word both wrote, and by a title both gave; also with a cursor of the other's
    page, which says a place in the order and nothing of whose it is."""
    mine, yours = await start_app(settings), await start_app(settings)
    me, you = await guest(mine), await guest(yours)
    if who == "accounts":
        assert (await mine.post("/api/account", json=DENIZ)).status_code == 201
        assert (await yours.post("/api/account", json=SELIN)).status_code == 201
    my_newer = await talk(db, me, "The saddle is loose.", at=later(9))
    my_older = await talk(db, me, "Which saddle?", at=later(3), title="Chain")
    your_newest = await talk(db, you, "The saddle creaks.", at=later(12))
    your_newer = await talk(db, you, "A saddle bag?", at=later(6), title="Chain")
    your_oldest = await talk(db, you, "Saddle height", at=later(1))

    assert await found_by(mine, "saddle") == [str(my_newer.id), str(my_older.id)]
    assert await found_by(mine, "chain") == [str(my_older.id)]
    assert await found_by(yours, "saddle") == [
        str(your_newest.id),
        str(your_newer.id),
        str(your_oldest.id),
    ]
    assert await found_by(yours, "chain") == [str(your_newer.id)]
    # And the message each is found by is one of its own: what the other wrote is said
    # under neither's conversations.
    assert [
        "".join(piece["text"] for piece in item["message"]["excerpt"])
        for item in (await searched(mine, "saddle"))["items"]
    ] == ["The saddle is loose.", "Which saddle?"]
    assert [
        "".join(piece["text"] for piece in item["message"]["excerpt"])
        for item in (await searched(yours, "saddle"))["items"]
    ] == ["The saddle creaks.", "A saddle bag?", "Saddle height"]
    my_page = await searched(mine, "saddle", limit=1)
    with_my_cursor = await searched(yours, "saddle", cursor=my_page["next_cursor"])
    assert [item["id"] for item in with_my_cursor["items"]] == [
        str(your_newer.id),
        str(your_oldest.id),
    ]


async def test_a_guest_who_signs_up_finds_what_they_wrote_as_a_guest(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    conversation = await talk(db, await guest(api), "How tight is the saddle?")

    assert (await api.post("/api/account", json=DENIZ)).status_code == 201

    assert await found_by(api, "saddle") == [str(conversation.id)]


async def test_a_guest_who_logs_in_finds_what_they_wrote_as_a_guest_and_before(
    start_app: Any, settings: Settings, db: AsyncSession
) -> None:
    """The guest's conversations go to the account at the login, and are found there at
    once: nothing kept of a message says whose it is."""
    at_home, at_work = await start_app(settings), await start_app(settings)
    account = uuid.UUID((await at_home.post("/api/account", json=DENIZ)).json()["id"])
    before = await talk(db, account, "A saddle from before", at=later(1))
    as_guest = await talk(db, await guest(at_work), "How tight is the saddle?", at=later(5))

    assert await found_by(at_home, "saddle") == [str(before.id)]
    assert (await at_work.post("/api/session", json=DENIZ)).status_code == 200

    assert await found_by(at_work, "saddle") == [str(as_guest.id), str(before.id)]
    assert await found_by(at_home, "saddle") == [str(as_guest.id), str(before.id)]


# --- How the words match ----------------------------------------------------------------


@pytest.mark.parametrize("asked", ["ISI", "ısı", "Isı", "isi"])
async def test_turkish_letters_i_are_one_letter(
    api: httpx.AsyncClient, db: AsyncSession, asked: str
) -> None:
    me = await guest(api)
    for minute, spelled in enumerate(["ISI", "ısı", "Isı", "isi"]):
        await talk(db, me, f"Bir {spelled} pompası", at=later(minute))
        await talk(db, me, at=later(minute + 0.5), title=f"{spelled} pompası")
    await talk(db, me, "Bir su pompası", at=later(9))

    items = (await searched(api, asked))["items"]

    marked = [shown(item["title_found"] or item["message"]["excerpt"]) for item in items]
    assert marked == [
        "[isi] pompası",
        "Bir [isi] pompası",
        "[Isı] pompası",
        "Bir [Isı] pompası",
        "[ısı] pompası",
        "Bir [ısı] pompası",
        "[ISI] pompası",
        "Bir [ISI] pompası",
    ]


@pytest.mark.parametrize("asked", ["İstanbul", "istanbul", "ISTANBUL", "ıstan"])
async def test_a_capital_i_with_its_dot_is_found_without_it(
    api: httpx.AsyncClient, db: AsyncSession, asked: str
) -> None:
    me = await guest(api)
    dotted = await talk(db, me, "Velora Cycles opens in İstanbul.", at=later(2))
    plain = await talk(db, me, "Velora Cycles opens in istanbul.", at=later(1))

    assert await found_by(api, asked) == [str(dotted.id), str(plain.id)]


@pytest.mark.parametrize(
    ("asked", "found"),
    [
        ("bisikletler", True),
        ("bisiklet", True),
        ("B", True),
        ("ref pol", True),
        ("POL ref", True),  # in any order
        ("isikletler", False),
        ("ikl", False),
        ("ler", False),
        ("bisikletlerin", False),
        ("refund bell", False),
    ],
)
async def test_every_word_asked_for_has_to_begin_a_word(
    api: httpx.AsyncClient, db: AsyncSession, asked: str, found: bool
) -> None:
    conversation = await talk(db, await guest(api), "Bisikletler: the refund policy?")

    assert await found_by(api, asked) == ([str(conversation.id)] if found else [])


async def test_every_word_has_to_be_in_one_text(api: httpx.AsyncClient, db: AsyncSession) -> None:
    """Not one in each of two messages, nor one in the title and one in a message."""
    me = await guest(api)
    await talk(db, me, "The saddle is loose.", "Tighten the clamp.", title="Torque")
    together = await talk(db, me, "Is the saddle clamp loose?", at=later(-5))

    assert await found_by(api, "saddle clamp") == [str(together.id)]
    assert await found_by(api, "torque saddle") == []
    assert len(await found_by(api, "saddle")) == 2
    assert len(await found_by(api, "torque")) == 1


SAID = (
    "it's a&b | c!d (x) at http://velora.example/chain?x=1 by deniz@velora.example,"
    " \\lo\\cal 3.14 \N{BICYCLE} 5-6 <hub>"
)


@pytest.mark.parametrize(
    ("asked", "found"),
    [
        (SAID, True),
        ("it's", True),
        ('"3.14"', True),
        ("a & b", True),
        ("a | nothing", False),  # words, and no operator: both are asked for
        ("!hub", True),
        ("(x) :*", True),
        ("hub:*", True),
        ("b <-> a", True),
        ("\\lo\\cal", True),
        ("lo\\", True),
        ("http://velora.example/chain?x=1", True),
        ("http://velora.example/saddle", False),
        ("deniz@velora.example", True),
        ("selin@velora.example", False),
        ("\N{BICYCLE} hub", True),
        ("<hub>", True),
        ("6-5", True),
        (" ".join(["a"] * 100), True),
        (" ".join(["z"] * 100), False),
        # No word at all, which finds nothing.
        ("?!", False),
        ("'", False),
        ("\\", False),
        (":*", False),
        ("<->", False),
        ("&", False),
        ("()", False),
        ("\N{BICYCLE}", False),
        ("%", False),
        ("\x00", False),
    ],
)
async def test_signs_in_a_search_are_words_or_nothing(
    api: httpx.AsyncClient, db: AsyncSession, asked: str, found: bool
) -> None:
    conversation = await talk(db, await guest(api), SAID, title="?! ' \\ :* <-> & ()")

    assert await found_by(api, asked) == ([str(conversation.id)] if found else [])


@pytest.mark.parametrize(
    ("asked", "marked"),
    [
        ("array", "np.[array]"),
        ("commit", "session.[commit]()"),
        ("np.array", "[np].[array]"),
        ("90", "+[90]"),
        ("+90", "+[90]"),
        ("5", "~[5]"),
        ("~5", "~[5]"),
        ("3.14", "[3].[14]"),
        ("3", "[3].14"),
        ("14", "3.[14]"),
        ("14.3", "[3].[14]"),  # its words, in any order
        ("5n", "4.[5N]m"),
        ("nm", None),  # a unit written onto its number is one word with it
        ("ommit", None),
    ],
)
async def test_every_sign_parts_words(
    api: httpx.AsyncClient, db: AsyncSession, asked: str, marked: str | None
) -> None:
    """A word is letters and digits, in what is searched and in what is asked."""
    me = await guest(api)
    for each in ("np.array", "session.commit()", "+90", "~5", "3.14", "4.5Nm"):
        await talk(db, me, each)

    items = (await searched(api, asked))["items"]

    excerpts = [shown(item["message"]["excerpt"]) for item in items]
    assert (marked in excerpts) if marked else (excerpts == [])


async def test_a_message_of_several_texts_is_found_by_a_word_of_each(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    """And by words of both. The end of one text and the start of the next are two words,
    and a blank line apart in the message, a space in its excerpt."""
    conversation = await started(db, await guest(api))
    await saying(db, conversation, TextPart(text="Oil the fly"), TextPart(text="wheel twice"))

    [item] = (await searched(api, "wheel oil"))["items"]

    assert shown(item["message"]["excerpt"]) == "[Oil] the fly [wheel] twice"
    assert await found_by(api, "twice") == [str(conversation.id)]
    assert await found_by(api, "flywheel") == []


# --- What is searched, and what never is ---------------------------------------------------


@pytest.mark.parametrize(
    "asked",
    [
        "derailleur",  # what the model thought
        "search_web",
        "spoke",  # a call's input, by its name and its value
        "hub",
        "rim",  # what it gave
        "tyre",
        "broke",  # why it failed
        "text",  # the stored JSON's own names
        "reasoning",
        "type",
        "toolName",
        "dynamic",
        "input",
        "output",
        "errorText",
    ],
)
async def test_neither_reasoning_nor_a_call_nor_a_name_of_the_stored_json_is_searched(
    api: httpx.AsyncClient, db: AsyncSession, asked: str
) -> None:
    conversation = await started(db, await guest(api))
    called: dict[str, Any] = {"tool_call_id": "call-1", "tool_name": "search_web"}
    await saying(
        db,
        conversation,
        ReasoningPart(text="Perhaps the derailleur."),
        TextPart(text="Oil the chain."),
        CallingPart(input={"spoke": "hub"}, **called),
        CalledPart(input={"spoke": "hub"}, output={"rim": "tyre"}, **called),
        CallFailedPart(input={}, error_text="It broke.", **called),
    )

    assert await found_by(api, asked) == []
    [item] = (await searched(api, "chain"))["items"]
    assert shown(item["message"]["excerpt"]) == "Oil the [chain]."


async def test_a_message_on_a_branch_that_isnt_shown_is_found_and_named(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    bike = await BikeParts.of(db, await guest(api))

    [item] = (await searched(api, "saddle"))["items"]

    assert item["id"] == str(bike.conversation.id)
    assert item["message"]["id"] == str(bike.saddle.id)
    assert bike.conversation.current_leaf_id == bike.chain.id
    branch = await api.put(
        f"/api/conversations/{item['id']}/branch", json={"message_id": item["message"]["id"]}
    )
    assert str(bike.saddle.id) in [message["id"] for message in branch.json()["messages"]]


async def test_a_conversation_that_was_deleted_is_not_found(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    me = await guest(api)
    deleted = await talk(db, me, "The saddle is loose.", title="Saddle")
    kept = await talk(db, me, "The saddle creaks.", at=later(-1))
    assert len(await found_by(api, "saddle")) == 2

    assert (await api.delete(f"/api/conversations/{deleted.id}")).status_code == 204

    assert await found_by(api, "saddle") == [str(kept.id)]


# --- The order, and the pages -------------------------------------------------------------


async def test_the_pages_follow_from_each_other_in_the_lists_order(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    """The most recently active first, two of them at the same moment among them, with
    conversations between that aren't found: as the list shows the same ones. They were
    begun in no order of their times, as a conversation gone on with later is: a page is
    cut by when each was last active, never by which was begun last."""
    me = await guest(api)
    for minute in (4, 0, 7, 2, 8, 1, 5, 3, 6):
        talked = "The saddle is loose." if minute % 3 else "The bell rings."
        await talk(db, me, talked, at=later(minute - minute % 2))
    titled = await talk(db, me, at=later(2.5), title="Saddle height")
    listed = [
        item["id"]
        for item in (await api.get("/api/conversations")).json()["items"]
        if item["id"] in await found_by(api, "saddle")
    ]

    seen: list[str] = []
    sizes: list[int] = []
    cursor: str | None = None
    while not sizes or cursor is not None:
        page = await searched(api, "saddle", limit=3, cursor=cursor)
        seen += [item["id"] for item in page["items"]]
        sizes.append(len(page["items"]))
        cursor = page["next_cursor"]
        assert len(sizes) < 5

    assert sizes == [3, 3, 1]
    assert seen == listed
    assert str(titled.id) in seen


async def test_a_page_that_ends_exactly_at_the_end_says_so(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    me = await guest(api)
    for minute in range(3):
        await talk(db, me, "The saddle is loose.", at=later(minute))

    page = await searched(api, "saddle", limit=3)

    assert len(page["items"]) == 3
    assert page["next_cursor"] is None


async def test_a_conversation_that_moves_to_the_top_between_pages_changes_no_page(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    """The one that ended the first page isn't shown again, and none after it is
    skipped: a page is found by where the one before it ended."""
    me = await guest(api)
    made = [await talk(db, me, "The saddle is loose.", at=later(minute)) for minute in range(4)]
    first = await searched(api, "saddle", limit=2)

    [message] = await tree.shown_branch(db, made[2])
    await said(db, made[2], "assistant", "Tighten the saddle.", message, at=later(60))
    second = await searched(api, "saddle", limit=2, cursor=first["next_cursor"])

    assert [item["id"] for item in first["items"]] == [str(made[3].id), str(made[2].id)]
    assert [item["id"] for item in second["items"]] == [str(made[1].id), str(made[0].id)]
    assert second["next_cursor"] is None


async def test_the_newest_message_that_holds_every_word_is_named(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    """By when it was written, then by its id, on whatever branch; a newer one that
    doesn't hold them all is passed over. Not by the id alone, though one made later is
    larger: a question's is its sender's to choose, and an answer kept from a process that
    died is dated at its last beat. Here the largest is an older message's."""
    conversation = await started(db, await guest(api))
    question = await said(db, conversation, "user", "A loose saddle?", None, at=later(1))
    again = [
        await said(db, conversation, "assistant", "The saddle.", question, at=later(5))
        for _ in range(2)
    ]
    await said(db, conversation, "assistant", "The chain.", question, at=later(7))
    older = await said(db, conversation, "assistant", "A saddle bag.", question, at=later(3))

    async def named(query: str) -> str:
        [item] = (await searched(api, query))["items"]
        return str(item["message"]["id"])

    assert older.id > max(message.id for message in again)
    assert await named("saddle") == str(max(message.id for message in again))
    assert await named("saddle loose") == str(question.id)


async def test_a_page_has_thirty_unless_asked_and_a_hundred_at_the_most(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    me = await guest(api)
    for minute in range(31):
        await started(db, me, at=later(minute), title="Saddle height")

    assert len((await searched(api, "saddle"))["items"]) == 30
    assert len((await searched(api, "saddle", limit=1))["items"]) == 1
    assert len((await searched(api, "saddle", limit=100))["items"]) == 31


@pytest.mark.parametrize(
    ("body", "where"),
    [
        ({}, "body.query"),
        ({"query": ""}, "body.query"),
        ({"query": "  \n "}, "body.query"),
        ({"query": "x" * 201}, "body.query"),
        ({"query": None}, "body.query"),
        ({"query": "saddle", "limit": 0}, "body.limit"),
        ({"query": "saddle", "limit": 101}, "body.limit"),
        ({"query": "saddle", "limit": "many"}, "body.limit"),
        ({"query": "saddle", "cursor": "x" * 201}, "body.cursor"),
    ],
)
async def test_a_search_that_isnt_of_the_form_is_refused(
    api: httpx.AsyncClient, body: dict[str, Any], where: str
) -> None:
    await guest(api)

    response = await api.post(PATH, json=body)

    assert response.status_code == 422
    assert [error["where"] for error in response.json()["errors"]] == [where]


async def test_the_longest_search_is_taken_without_the_white_space_around_it(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    conversation = await talk(db, await guest(api), "x" * 200)

    assert await found_by(api, "  " + "x" * 200 + "\n") == [str(conversation.id)]


@pytest.mark.parametrize(
    "cursor", ["", "made-up", "!!!", "/w", "é", "MjAyNi0xMS0xMFQxMjowMDowMCswMDowMA"]
)
async def test_a_cursor_that_this_api_never_gave_out_is_refused(
    api: httpx.AsyncClient, cursor: str
) -> None:
    """In the list's own words."""
    await guest(api)

    response = await api.post(PATH, json={"query": "saddle", "cursor": cursor})

    assert response.status_code == 422
    assert response.headers["content-type"] == PROBLEM
    assert response.json()["detail"] == "This cursor didn't come from this API."


# --- What a conversation found says -----------------------------------------------------


async def test_what_is_found_is_said_with_its_title_its_message_and_an_excerpt(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    """One found by its title alone, one by both, one by a message alone, and one
    without a title, by a message."""
    me = await guest(api)
    by_title = await talk(db, me, "How often?", at=later(4), title="Chain oil")
    by_both = await talk(db, me, "Oil the  chain?", "Monthly.", at=later(3), title="The chain: oil")
    by_message = await talk(db, me, "Which oil?", "A dry chain oil.", at=later(2), title="Chain")
    untitled = await talk(db, me, "Is the chain oily?", at=later(1))

    found = await searched(api, "chain oil")

    asked = [(await tree.shown_branch(db, each))[-1] for each in (by_message, untitled)]
    [question, _] = await tree.shown_branch(db, by_both)
    assert found == {
        "items": [
            {
                "id": str(by_title.id),
                "title": "Chain oil",
                "title_pending": False,
                "created_at": "2026-11-10T12:04:00Z",
                "last_active_at": "2026-11-10T12:04:00Z",
                "title_found": [
                    {"text": "Chain", "found": True},
                    {"text": " ", "found": False},
                    {"text": "oil", "found": True},
                ],
                "message": None,
            },
            {
                "id": str(by_both.id),
                "title": "The chain: oil",
                "title_pending": False,
                "created_at": "2026-11-10T12:03:00Z",
                "last_active_at": "2026-11-10T12:03:01Z",
                "title_found": [
                    {"text": "The ", "found": False},
                    {"text": "chain", "found": True},
                    {"text": ": ", "found": False},
                    {"text": "oil", "found": True},
                ],
                "message": {
                    "id": str(question.id),
                    "role": "user",
                    "created_at": "2026-11-10T12:03:00Z",
                    "excerpt": [
                        {"text": "Oil", "found": True},
                        {"text": " the ", "found": False},
                        {"text": "chain", "found": True},
                        {"text": "?", "found": False},
                    ],
                },
            },
            {
                "id": str(by_message.id),
                "title": "Chain",
                "title_pending": False,
                "created_at": "2026-11-10T12:02:00Z",
                "last_active_at": "2026-11-10T12:02:01Z",
                "title_found": [],
                "message": {
                    "id": str(asked[0].id),
                    "role": "assistant",
                    "created_at": "2026-11-10T12:02:01Z",
                    "excerpt": [
                        {"text": "A dry ", "found": False},
                        {"text": "chain", "found": True},
                        {"text": " ", "found": False},
                        {"text": "oil", "found": True},
                        {"text": ".", "found": False},
                    ],
                },
            },
            {
                "id": str(untitled.id),
                "title": None,
                "title_pending": False,
                "created_at": "2026-11-10T12:01:00Z",
                "last_active_at": "2026-11-10T12:01:00Z",
                "title_found": [],
                "message": {
                    "id": str(asked[1].id),
                    "role": "user",
                    "created_at": "2026-11-10T12:01:00Z",
                    "excerpt": [
                        {"text": "Is the ", "found": False},
                        {"text": "chain", "found": True},
                        {"text": " ", "found": False},
                        {"text": "oil", "found": True},
                        {"text": "y?", "found": False},
                    ],
                },
            },
        ],
        "next_cursor": None,
    }


async def test_a_search_that_finds_nothing_says_so(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    await talk(db, await guest(api), "The saddle is loose.")

    assert await searched(api, "bell") == {"items": [], "next_cursor": None}


async def test_a_long_message_is_found_by_its_end_and_no_more_of_it_is_read_than_the_bound(
    api: httpx.AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its words are kept whole. Its excerpt is made of its first 20,000 characters,
    which the database cuts it to: where the words stand only after those, it is the
    text's beginning, with nothing marked."""
    me = await guest(api)
    text_of_it = "The wheel turns. " * 5_800
    assert 98_000 < len(text_of_it) < 100_000
    conversation = await started(db, me)
    await saying(db, conversation, TextPart(text=text_of_it), TextPart(text="A saddle."))
    read: list[str] = []

    def noting(said: str, words: Any) -> list[history.Piece]:
        read.append(said)
        return made(said, words)

    made = history.excerpt
    monkeypatch.setattr(history, "excerpt", noting)

    [item] = (await searched(api, "saddle"))["items"]

    assert read == [text_of_it[:20_000]]
    [piece] = item["message"]["excerpt"]
    assert piece["found"] is False
    assert piece["text"].startswith("The wheel turns. The wheel")
    assert piece["text"].endswith("…")
    assert len(piece["text"]) <= 200


async def test_a_search_is_one_statement_and_changes_nothing(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    """Beside the session's own, which every route asks."""
    me = await guest(api)
    for minute in range(3):
        await talk(db, me, "The saddle is loose.", at=later(minute))
    listed = (await api.get("/api/conversations")).json()

    with statements() as asked:
        await searched(api, "saddle")

    of_the_search = [each for each in asked if "messages" in each or "conversations" in each]
    assert len(of_the_search) == 1
    assert of_the_search[0].lstrip().startswith("WITH")
    assert (await api.get("/api/conversations")).json() == listed


# --- What is stored ------------------------------------------------------------------------


async def test_a_turns_messages_are_stored_with_their_words_and_send_none_back(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    """As the API stores them: the question and the answer are found as soon as the turn
    has ended, with the words Postgres made of each, and neither insert has them sent
    back to the API, which has no use for them."""
    await guest(api)
    conversation_id = new_id()

    with statements() as asked:
        answered = await api.post(
            f"/api/conversations/{conversation_id}/turns",
            json={
                "message": {
                    "id": str(new_id()),
                    "parts": [{"type": "text", "text": "[[think: Maybe a bell.]]Isı pompası?"}],
                }
            },
        )

    assert answered.status_code == 200
    stored = [each for each in asked if each.startswith("INSERT INTO messages")]
    assert len(stored) == 2
    assert [each for each in stored if "RETURNING" in each or "words" in each] == []
    kept = await db.execute(
        select(
            Message.role,
            func.tsvector_to_array(Message.words),
            Message.words == literal_column(WORDS),
        )
    )
    words = {role: set(of_it) for role, of_it, as_the_code_says in kept if as_the_code_says}
    assert set(words) == {"user", "assistant"}
    assert words["user"] >= {"isi", "pompasi", "maybe", "bell"}  # the directive is its text
    assert words["assistant"] == {"echo", "isi", "pompasi"}
    assert await found_by(api, "echo ISI") == [str(conversation_id)]
    assert await found_by(api, "echo bell") == []


# --- The log ----------------------------------------------------------------------------------


async def test_a_search_that_fails_in_the_database_says_no_word_of_it(
    api: httpx.AsyncClient, db: AsyncSession
) -> None:
    """The error's text and its trace, which the server's log writes, hold the statement
    and none of its values."""
    await talk(db, await guest(api), f"A {PRIVATE[0]} bell.", title=PRIVATE[1])
    await db.execute(text("ALTER TABLE messages DROP COLUMN words"))
    await db.commit()

    with pytest.raises(ProgrammingError) as failed:
        await api.post(PATH, json={"query": " ".join(PRIVATE)})

    said_of_it = "".join(traceback.format_exception(failed.value)).lower()
    assert "words" in said_of_it
    for word in PRIVATE:
        assert word not in said_of_it


async def test_no_line_of_a_servers_log_holds_what_was_searched_for_or_found(
    serve: Any,
    catalog: Catalog,
    settings: Settings,
    db: AsyncSession,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Over a real server, with the API's own log config, access lines and all, and its
    lines down to the finest: a search that finds, one of a wrong form, and one that fails
    in the database, whose trace is there. The server's access line writes a request's
    address with its query, which is why the words are in the body."""
    finest = settings.model_copy(update={"log_level": "debug"})
    with logging_put_back():
        address = await serve(catalog, log_config=cli._log_config(finest))
        async with httpx.AsyncClient(base_url=address) as browser:
            me = uuid.UUID((await browser.post("/api/session/guest")).json()["id"])
            await talk(db, me, f"A {PRIVATE[0]} bell.", title=PRIVATE[1])
            found = await searched(browser, PRIVATE[0])
            wrong = await browser.post(PATH, json={"query": PRIVATE[0], "limit": 0})
            await db.execute(text("ALTER TABLE messages DROP COLUMN words"))
            await db.commit()
            failed = await browser.post(PATH, json={"query": " ".join(PRIVATE)})
        captured = capsys.readouterr()
    written = (captured.out + captured.err).lower()

    assert PRIVATE[0] in found["items"][0]["message"]["excerpt"][1]["text"]
    assert (wrong.status_code, failed.status_code) == (422, 500)
    assert written.count(f'"post {PATH} http/1.1"') == 3, written
    assert "traceback" in written
    for word in PRIVATE:
        assert word not in written
        assert word not in (wrong.text + failed.text).lower()
