"""What the search of an account's conversations is made of (`actio.chat.history`, ADR
0097), below the API: the words Postgres keeps of a message, against a real one, the
expression held to the code's; a property over any search; and what is shown of a text, a
pure function, with no database. What a search finds, and for whom, is in
`test_history_api.py`. Every text here is made by the test, of fictional words."""

import asyncio
import re
import string
from itertools import pairwise
from typing import Any

import pytest
from apps.api.tests.test_conversations import later, sent, someone, started
from apps.api.tests.test_passages import WORDS_OF
from hypothesis import example, given, settings
from hypothesis import strategies as st
from sqlalchemy import inspect, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from actio.chat import history, tree
from actio.chat.history import (
    CUT,
    EXCERPT_BEFORE,
    EXCERPT_CHARS,
    EXCERPT_FROM,
    QUERY_MAX,
    Piece,
    excerpt,
    whole,
)
from actio.chat.models import WORDS, Message
from actio.chat.parts import (
    CalledPart,
    CallFailedPart,
    CallingPart,
    Part,
    ReasoningPart,
    TextPart,
)
from actio.core.database import create_engine, create_session_factory
from actio.core.ids import new_id

pytestmark = pytest.mark.anyio

QUESTION_MAX = 100_000
"""The longest question the API takes, in characters, written here as it is meant."""


async def stored(db: AsyncSession, *parts: Part | str) -> Message:
    """A message of these parts, a text for each string, the first of a new conversation
    of a new account, stored as the code stores one."""
    message = await tree.append(
        db,
        await started(db, await someone(db)),
        message_id=new_id(),
        parent_id=None,
        role="user",
        parts=[TextPart(text=part) if isinstance(part, str) else part for part in parts],
        now=later(1),
    )
    await db.commit()
    return message


async def words_of(db: AsyncSession, message: Message) -> list[str]:
    """The words Postgres keeps of the message, sorted."""
    kept = await db.scalar(
        text("SELECT tsvector_to_array(words) FROM messages WHERE id = :id"), {"id": message.id}
    )
    return sorted(kept)


# --- The words of a message -------------------------------------------------------------


async def test_the_databases_expression_for_a_messages_words_is_the_codes(
    db: AsyncSession,
) -> None:
    """Alembic compares no generated expression: the migration's is held here to the
    code's, as Postgres writes each back, through a table of the test's own."""
    await db.execute(
        text(
            "CREATE TEMPORARY TABLE probe (parts jsonb NOT NULL,"
            f" words tsvector NOT NULL GENERATED ALWAYS AS ({WORDS}) STORED)"
        )
    )

    databases = await db.scalar(text(WORDS_OF), {"table": "messages"})
    codes = await db.scalar(text(WORDS_OF), {"table": "probe"})

    assert databases is not None
    assert databases == codes
    assert "translate" in databases


async def test_a_messages_words_are_those_of_its_texts_alone(db: AsyncSession) -> None:
    """Of every text, none stemmed and none left out, without their positions; and never
    of its reasoning, of a call of a tool, in each of its three shapes, or of the names of
    the stored JSON."""
    called: dict[str, Any] = {"tool_call_id": "tyre", "tool_name": "pump"}
    message = await stored(
        db,
        ReasoningPart(text="Perhaps the derailleur."),
        "Oil the chains,\nthe\tchains.",
        CallingPart(input={"spoke": "hub"}, **called),
        CalledPart(input={"spoke": "hub"}, output={"rim": "wheel"}, **called),
        CallFailedPart(input={}, error_text="The bell broke.", **called),
        "And the saddle.",
    )

    assert await words_of(db, message) == ["and", "chains", "oil", "saddle", "the"]
    assert (
        await db.scalar(text("SELECT words::text FROM messages"))
        == "'and' 'chains' 'oil' 'saddle' 'the'"
    )


async def test_the_end_of_one_text_and_the_start_of_the_next_are_two_words(
    db: AsyncSession,
) -> None:
    assert await words_of(db, await stored(db, "a fly", "wheel")) == ["a", "fly", "wheel"]


async def test_turkish_letters_i_are_one_letter_in_a_messages_words(db: AsyncSession) -> None:
    assert await words_of(db, await stored(db, "ISI ısı Isı isi İstanbul ILIK")) == [
        "ilik",
        "isi",
        "istanbul",
    ]


@pytest.mark.parametrize(
    ("written", "kept"),
    [
        ("List<Saddle> bells", ["bells", "list", "saddle"]),  # a tag, to Postgres's parser
        ("if rim <hub and bell> tyre", ["and", "bell", "hub", "if", "rim", "tyre"]),
        ("fit(&clamp;)", ["clamp", "fit"]),  # an entity
        (
            "https://velora-cycles.example/chain/oil_it",
            ["chain", "cycles", "example", "https", "it", "oil", "velora"],
        ),
        ("deniz@velora.example", ["deniz", "example", "velora"]),
        ("5-6 Nm, 2026-12-30", ["12", "2026", "30", "5", "6", "nm"]),
        ("np.array(x), session.commit()", ["array", "commit", "np", "session", "x"]),
        ("+90 555, in ~5 min", ["5", "555", "90", "in", "min"]),
        ("3.14 in v0.6.0, 1.5e+10", ["0", "1", "10", "14", "3", "5e", "6", "in", "v0"]),
        ("4.5Nm", ["4", "5nm"]),  # a unit written onto its number is one word with it
        ("a8e1f44 8e1f44 1e5", ["1e5", "8e1", "a8e1f44", "f44"]),  # but behind an exponent
        ('"quoted" back\\slash it\'s', ["back", "it", "quoted", "s", "slash"]),
    ],
)
async def test_every_sign_parts_words(db: AsyncSession, written: str, kept: list[str]) -> None:
    """Left to itself, Postgres's parser makes no word of a tag or of an entity, and one
    word of a path, a host or a number with its sign, so that the words in them were found
    by nothing."""
    assert await words_of(db, await stored(db, written)) == kept


async def test_no_ascii_sign_stands_inside_a_word(db: AsyncSession) -> None:
    """Each of the thirty-two, between, before and after letters and digits, in the shapes
    Postgres's parser knows, with a full stop beside it in some."""
    for sign in string.punctuation:
        shapes = (
            *(f"x{sign}y", f"1{sign}2", f"x{sign}2", f"1{sign}y", f"{sign}z", f"{sign}3"),
            *(f"w{sign}", f"4{sign}", f"x{sign}{sign}y", f"a{sign}b{sign}c"),
            *(f"1{sign}2{sign}3", f"x{sign}y.z", f"x.y{sign}z", f"1.5e{sign}10"),
            *(f"http:{sign}{sign}h", f"x{sign}/y", f"&x{sign}", f"<x{sign}>"),
        )

        words = await words_of(db, await stored(db, " ".join(shapes)))

        letters_and_digits = "".join(c if c.isalnum() else " " for c in " ".join(shapes))
        assert words == sorted(set(letters_and_digits.split())), sign


@pytest.mark.parametrize(
    "over_and_over", ["a_", "1@a", "a-a.", "<!--", "/~", "&a", "a.b/", "+1", "a "]
)
async def test_the_longest_question_is_stored_at_once_whatever_it_holds(
    db: AsyncSession, over_and_over: str
) -> None:
    """At each of the first five, Postgres's parser left to itself reads the rest of the
    text again: 100,000 characters of `a_` took it 51 s, and of `<!--` 10 s, and those of
    `1@a` it refuses. So made, they take some twenty milliseconds. A statement that takes
    five seconds is ended, and fails the test."""
    question = (over_and_over * QUESTION_MAX)[:QUESTION_MAX]
    await db.execute(text("SET statement_timeout = '5s'"))

    message = await stored(db, question)

    assert len(await words_of(db, message)) <= 2


async def test_the_longest_question_of_different_words_can_be_stored(db: AsyncSession) -> None:
    """Postgres refuses more than a megabyte of words. 100,000 characters of the longest
    kind, of 4 bytes each, in words that are all different, come to under a half."""
    letters = [chr(0x20000 + place) for place in range(40_000)]
    question = " ".join(
        letters[place % 40_000] + letters[(place * 7 + place // 40_000) % 40_000]
        for place in range(QUESTION_MAX // 3)
    )

    message = await stored(db, question)

    assert len(question) <= QUESTION_MAX
    assert len(await words_of(db, message)) == QUESTION_MAX // 3


async def test_a_message_read_whole_doesnt_carry_its_words(db: AsyncSession) -> None:
    """They are loaded only when asked for by name: a conversation's read reads every
    message of it."""
    message = await stored(db, "Oil the chain.")
    db.expunge_all()

    read = await db.scalar(select(Message).where(Message.id == message.id))

    assert read is not None
    assert inspect(read).unloaded == {"words"}


# --- What a search reads -------------------------------------------------------------------


def texts_read(plan: dict[str, Any]) -> int:
    """How many messages a statement took the text of, by the database's own account of
    how it ran (`EXPLAIN (ANALYZE, FORMAT JSON)`): how often it went through a message's
    texts."""
    here = plan["Actual Loops"] if plan.get("Function Name") == "jsonb_array_elements_text" else 0
    return int(here) + sum(texts_read(below) for below in plan.get("Plans", []))


async def test_the_texts_are_read_of_a_pages_messages_and_the_one_after_them(
    db: AsyncSession,
) -> None:
    """However many match: a message may be long, and its text is read once the page is
    cut. The one after them is what says that more follow."""
    me = await someone(db)
    for minute in range(12):
        await tree.append(
            db,
            await started(db, me, at=later(minute)),
            message_id=new_id(),
            parent_id=None,
            role="user",
            parts=[TextPart(text="Oil the chain.")],
            now=later(minute),
        )

    with sent(db) as statements:
        found, more = await history.find(db, user_id=me, asked="chain", limit=2)

    assert (len(found), more is not None) == (2, True)
    [(statement, parameters)] = statements
    connection = await db.connection()
    explained = await connection.exec_driver_sql(
        f"EXPLAIN (ANALYZE, FORMAT JSON) {statement}", parameters
    )
    assert texts_read(explained.scalar_one()[0]["Plan"]) == 3


# --- Any search ----------------------------------------------------------------------------

SIGNS = st.sampled_from([*"\"'&|!:*<>()\\/ -_@?,.+~%$\n", "<->", ":*", "&&", "\\'", "TR-204"])
"""What a query's own syntax is made of, and an address, among other things."""

ANY_SEARCH = st.lists(
    st.one_of(SIGNS, st.text(st.characters(codec="utf-8", exclude_characters="\x00"), max_size=8)),
    max_size=30,
).map(lambda pieces: "".join(pieces)[:QUERY_MAX])
"""Any search, of the characters a body can carry."""

EXPONENT = re.compile(r"(?<![^\W_])[0-9]+[eE][0-9]+[^\W\d_]")
"""A number with an exponent and a letter written onto it, as in `8e1f44`: the one run of
letters and digits that Postgres makes two words of, `8e1` and `f44`, so that `f44` finds
it, and isn't marked."""

TYPED = st.text(string.printable + "çğıöşüÇĞİÖŞÜâîû", max_size=QUERY_MAX).filter(
    lambda typed: not EXPONENT.search(typed)
)
"""What a keyboard types, in English and in Turkish: every ASCII sign among it."""


def test_a_search_finds_the_message_it_is_the_text_of_and_never_raises(migrated: str) -> None:
    """For any text, quotes, backslashes and a query's own operators among its characters:
    a message of that text is found by it, when it holds a word, and nothing is when it
    holds none; and the same text as a title. So Postgres makes the words of a message, of
    a title and of a search alike, and none of the text is ever read as a query's syntax.

    And of what a keyboard types, exactly the letters and digits are marked: so Python
    reads where a word starts, and which letters it has, as Postgres does. Of more words
    than are looked for, some of the letters and digits, and never a sign."""
    with asyncio.Runner() as runner:
        engine = create_engine(migrated)
        open_session = create_session_factory(engine)

        async def searched(asked: str) -> tuple[int, list[history.Found]]:
            """How many words the text has, and what it finds of a conversation whose
            message and whose title it is."""
            async with open_session() as db:
                conversation = await started(db, await someone(db))
                conversation.title = asked
                message = await tree.append(
                    db,
                    conversation,
                    message_id=new_id(),
                    parent_id=None,
                    role="user",
                    parts=[TextPart(text=asked)],
                    now=later(1),
                )
                words = await words_of(db, message)
                found, _ = await history.find(
                    db, user_id=conversation.user_id, asked=asked, limit=10
                )
                await db.rollback()
                return len(words), found

        try:

            @settings(deadline=None)  # an example is a few round trips to a server
            @given(asked=ANY_SEARCH)
            @example(
                asked="it's http://velora.example/a'b?x=1 /usr/lo\\cal a&b|c!d (x) :* <-> 3.14"
            )
            @example(asked="?!")
            def any_search(asked: str) -> None:
                words, found = runner.run(searched(asked))
                if words == 0:
                    assert found == []
                    return
                [one] = found
                assert one.message is not None
                assert one.title_found != []

            @settings(deadline=None)
            @given(asked=TYPED)
            @example(asked="np.array +90 ~5 3.14 4.5Nm 1e5 1.5e+10 v0.6.0 x&y; <b>")
            def what_is_typed(asked: str) -> None:
                words, found = runner.run(searched(asked))
                assert (words == 0) == (found == [])
                for one in found:
                    marked = [piece.found for piece in one.title_found for _ in piece.text]
                    letters = [character.isalnum() for character in asked]
                    if words <= history.MARKED_AT_MOST:
                        assert marked == letters
                    else:  # the longest of them alone, and never a sign
                        assert any(marked)
                        assert all(
                            letter
                            for is_marked, letter in zip(marked, letters, strict=True)
                            if is_marked
                        )

            any_search()
            what_is_typed()
        finally:
            runner.run(engine.dispose())


# --- What is shown of a text ----------------------------------------------------------------


def shown(pieces: list[Piece]) -> str:
    """The pieces side by side, those found between square brackets."""
    return "".join(f"[{piece.text}]" if piece.found else piece.text for piece in pieces)


def said(pieces: list[Piece]) -> str:
    return "".join(piece.text for piece in pieces)


@pytest.mark.parametrize(
    ("text", "words", "marked"),
    [
        ("Refund policy", ["ref", "pol"], "[Ref]und [pol]icy"),
        ("Isı pompası ve ISI", ["isi"], "[Isı] pompası ve [ISI]"),
        ("İstanbul'da ILIK", ["istanbul", "ilik"], "[İstanbul]'da [ILIK]"),
        ("A chain, unchained", ["chain"], "A [chain], unchained"),
        ("oil the tail-oil", ["oil"], "[oil] the tail-[oil]"),
        ("a_b/chain@oil", ["b", "chain", "oil"], "a_[b]/[chain]@[oil]"),
        ("np.array", ["array"], "np.[array]"),
        ("+90 in ~5 min", ["5", "90"], "+[90] in ~[5] min"),
        ("3.14159", ["3", "14"], "[3].[14]159"),
        ("bicycle", ["bi", "bicyc"], "[bicyc]le"),  # one mark where two begin
        # And where two overlap, behind an accent written apart from its letter.
        ("e\u0301ab", ["e\u0301a", "ab"], "[e\u0301ab]"),
        ("The saddle", ["bell"], "The saddle"),
        ("The saddle", [], "The saddle"),
        ("(*)! [a]", ["(*)", "["], "[(*)]! [[]a]"),  # words are never a pattern
        ("\N{BICYCLE} chain \N{BICYCLE}", ["chain"], "\N{BICYCLE} [chain] \N{BICYCLE}"),
        ("", ["chain"], ""),
    ],
)
def test_a_word_is_marked_where_it_stands_at_a_words_start(
    text: str, words: list[str], marked: str
) -> None:
    """The letters asked for, in the text's own, and not the rest of the word."""
    assert shown(whole(text, words)) == marked
    assert shown(excerpt(text, words)) == marked


def test_of_a_search_of_many_words_the_twelve_longest_are_marked() -> None:
    """Postgres finds a message by every word of a search; the look for the marks tries
    twelve at the most, the longest, and of those as long as each other the first by
    their letters, the same ones whatever order they come in: what a page's excerpts cost
    the one thread goes by how many are tried at each word's start (ADR 0097)."""
    assert history.MARKED_AT_MOST == 12
    longest = [f"word{letter}" for letter in "abcdefghijk"]  # eleven of five letters
    text = "on ox " + " ".join(longest)

    with_twelve = [*longest, "ox"]
    with_thirteen = [*longest, "ox", "on"]

    assert shown(whole(text, with_twelve)) == "on [ox] " + " ".join(f"[{w}]" for w in longest)
    # Of the two of two letters, the first by its letters is the twelfth.
    for asked in (with_thirteen, with_thirteen[::-1]):
        assert shown(whole(text, asked)) == "[on] ox " + " ".join(f"[{w}]" for w in longest)
        assert shown(excerpt(text, asked)) == shown(whole(text, asked))


def test_an_excerpt_has_one_space_for_each_run_of_white_space_and_a_title_is_as_it_is() -> None:
    text = "  Oil\n\nthe \t chain. "

    assert excerpt(text, ["chain"]) == [
        Piece("Oil the ", found=False),
        Piece("chain", found=True),
        Piece(".", found=False),
    ]
    assert said(whole(text, ["chain"])) == text


def test_a_text_as_long_as_an_excerpt_is_shown_whole() -> None:
    """The bound is written here as it is meant, never read from the code."""
    text = "a" * 193 + " chain."

    assert len(text) == 200 == EXCERPT_CHARS
    assert shown(excerpt(text, ["chain"])) == "a" * 193 + " [chain]."


def test_a_long_text_is_cut_around_its_first_mark() -> None:
    """It begins at a word's start, at most forty characters before the mark, and ends at
    the bound, with an ellipsis at each end."""
    text = "The bell rings. " * 20 + "Oil the chain. " + "Then ride on. " * 30

    pieces = excerpt(text, ["oil", "chain"])

    assert shown(pieces) == (
        "…rings. The bell rings. The bell rings. [Oil] the [chain]. "
        + "Then ride on. " * 10
        + "Then…"
    )
    assert len(said(pieces)) == EXCERPT_CHARS
    assert said(pieces).index("Oil") <= EXCERPT_BEFORE + len(CUT)


def test_no_space_is_left_before_the_ellipsis_at_the_end() -> None:
    assert said(excerpt("a" * 198 + " chain", [])) == "a" * 198 + CUT


def test_a_mark_near_the_beginning_or_the_end_leaves_that_end_uncut() -> None:
    long = "wheel " * 60

    at_the_beginning = said(excerpt(f"Oil the chain. {long}", ["chain"]))
    at_the_end = said(excerpt(f"{long}Oil the chain.", ["chain"]))

    assert at_the_beginning.startswith("Oil the chain. wheel")
    assert at_the_beginning.endswith("wheel whee…")
    assert len(at_the_beginning) == EXCERPT_CHARS
    assert at_the_end == "…wheel wheel wheel wheel wheel Oil the chain."


def test_a_text_without_a_space_near_the_mark_is_cut_within_a_word() -> None:
    text = "a" * 300 + "/chain/" + "b" * 300

    pieces = excerpt(text, ["chain"])

    assert shown(pieces) == "…" + "a" * 39 + "/[chain]/" + "b" * 152 + "…"
    assert len(said(pieces)) == EXCERPT_CHARS


def test_a_mark_longer_than_the_excerpt_is_cut_with_it() -> None:
    text = "The wheel turns. " * 10 + "a" * 300

    pieces = excerpt(text, ["a" * 190])

    assert [piece.found for piece in pieces] == [False, True, False]
    assert set(pieces[1].text) == {"a"}
    assert pieces[2].text == CUT
    assert len(said(pieces)) == EXCERPT_CHARS


def test_with_nothing_to_mark_the_excerpt_is_the_texts_beginning() -> None:
    text = "The wheel turns. " * 100

    pieces = excerpt(text, ["chain"])

    assert [piece.found for piece in pieces] == [False]
    assert said(pieces) == ("The wheel turns. " * 12)[:199].rstrip() + CUT


def test_a_text_as_long_as_what_is_read_of_a_message_is_taken_to_go_on() -> None:
    """What the statement cut is no end of the message's."""
    text = "wheel " * 4_000

    read = said(excerpt(text[: EXCERPT_FROM - 6] + " chain", ["chain"]))
    shorter = said(excerpt(text[: EXCERPT_FROM - 7] + " chain", ["chain"]))
    of_spaces = said(excerpt("wheel".ljust(EXCERPT_FROM), []))

    assert read.endswith("chain…")
    assert shorter.endswith("chain")
    assert of_spaces == "wheel…"


LETTERS = "aAbiIıİşŞß1٣.,-_/@<&+~' \n\t…\N{BICYCLE}é\u0301"
ANY_TEXT = st.one_of(
    st.text(),
    st.text(LETTERS),
    # Longer than an excerpt.
    st.builds(
        lambda piece, times: piece * times, st.text(LETTERS, max_size=60), st.integers(1, 40)
    ),
    st.builds("".join, st.lists(st.sampled_from(["chain", " ", "oil ", "a" * 70]), max_size=40)),
)
ANY_WORDS = st.lists(
    st.one_of(st.text(max_size=5), st.text("abiş1\u0301", max_size=3), st.just("chain")),
    max_size=5,
)


def marks_by_hand(text: str, words: list[str]) -> list[bool]:
    """Whether each character of `text` is one that was asked for, worked out the plain
    way: at each place that no letter and no digit stands before, the letters of every
    word that stands there."""
    folded = "".join("i" if letter in "İIı" else letter for letter in text).lower()
    folded = "".join(" " if sign in "-_/@<&.+~" else sign for sign in folded)
    marked = [False] * len(text)
    for at in range(len(text)):
        if at and folded[at - 1].isalnum():
            continue
        for word in words:
            if word and folded.startswith(word, at):
                marked[at : at + len(word)] = [True] * len(word)
    return marked


@given(text=ANY_TEXT, words=ANY_WORDS)
def test_the_pieces_of_any_text_are_the_text_and_mark_what_was_asked_for(
    text: str, words: list[str]
) -> None:
    pieces = whole(text, words)

    assert said(pieces) == text
    assert [piece.found for piece in pieces for _ in piece.text] == marks_by_hand(text, words)


@given(text=ANY_TEXT, words=ANY_WORDS)
@example(text="", words=["chain"])
@example(text=" \n ", words=[])
def test_the_excerpt_of_any_text_is_a_part_of_it_in_pieces_that_differ(
    text: str, words: list[str]
) -> None:
    """For any text and any words nothing is raised; joined, but for an ellipsis at either
    end, the pieces are a part of the text with its white space made one space; none is
    empty, two side by side differ, and together they are no longer than the bound."""
    pieces = excerpt(text, words)

    spaced = " ".join(text.split())
    joined = said(pieces)
    bare = {joined, joined.removeprefix(CUT), joined.removesuffix(CUT), joined[1:-1]}
    assert any(part in spaced for part in bare)
    assert len(joined) <= EXCERPT_CHARS
    assert (joined == "") == (spaced == "")
    assert len(spaced) > EXCERPT_CHARS or joined == spaced
    assert all(piece.text for piece in pieces)
    assert all(one.found != next_one.found for one, next_one in pairwise(pieces))
    if any(marks_by_hand(spaced, words)):
        assert any(piece.found for piece in pieces)


@given(text=st.text())
def test_a_text_is_as_long_as_it_is_looked_at(text: str) -> None:
    """So a place in what is looked through is that place in the text."""
    assert len(history._looked_at(text)) == len(text)


def test_no_character_grows_as_it_is_looked_at() -> None:
    """Every one there is: `İ` alone is two characters in lower case, and is folded."""
    grown = [code for code in range(0x110000) if len(history._looked_at(chr(code))) != 1]

    assert grown == []
    assert len("İ".lower()) == 2
