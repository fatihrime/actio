"""The search of some documents' passages for a question (`actio.knowledge.search`),
against a real Postgres with pgvector: what a search asks with, and the second text of a
question that follows others, the ranking by vectors and the ranking by words, each on
its own, a property over any question after any other, the fusion of two rankings and of
four as a pure function, a passage only the second text finds, and what a search reads.

Each passage's vector is the fake model's for what is embedded of it, and a question's
the fake's for what a search asks with (`actio_fakellm.app.vector_of`), which is made of
its words alone: so a test knows beforehand which passage is nearest. Every text here
is made by the test, of fictional words."""

import asyncio
import re
import uuid
from collections.abc import Sequence
from typing import Any

import pytest
from apps.api.tests.test_documents import NOON, an_account
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import event, insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from actio.core.database import create_engine, create_session_factory
from actio.core.ids import new_id
from actio.knowledge import search
from actio.knowledge.embedding import EMBEDDED_AT_MOST, as_embedded
from actio.knowledge.models import Document, Kind, Passage, State
from actio.knowledge.search import EACH_GIVES, RRF_K, SHOWN_AT_MOST, Found, Place, fused
from actio_fakellm.app import vector_of

pytestmark = pytest.mark.anyio


async def a_document(
    db: AsyncSession,
    user_id: uuid.UUID,
    *passages: tuple[str | None, str],
    name: str = "handbook.md",
    kind: Kind = "text",
    state: State = "ready",
    pages: Sequence[int | None] = (),
    document_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """A document of the account `user_id`, made through the database, `state`, with
    these passages, each a heading and a text, by position, on the pages `pages` says
    for a PDF, and each with the fake model's vector for what is embedded of it, as the
    job that embeds them writes it, under `document_id`, or an id of its own. Committed.
    Its id."""
    document = Document(
        id=new_id() if document_id is None else document_id,
        user_id=user_id,
        name=name,
        kind=kind,
        byte_count=100,
        uploaded_at=NOON,
        state=state,
        failed_for="error" if state == "failed" else None,
        tries=0,
    )
    db.add(document)
    await db.flush()
    if passages:
        await db.execute(
            insert(Passage),
            [
                {
                    "document_id": document.id,
                    "position": position,
                    "page": pages[position] if pages else None,
                    "heading": heading,
                    "text": said,
                    "embedding": vector_of(as_embedded(said, heading=heading)),
                }
                for position, (heading, said) in enumerate(passages)
            ],
        )
    await db.commit()
    return document.id


def vector_for(question: str) -> list[float]:
    """The vector of what a search asks with of `question`, as the fake model makes it."""
    return vector_of(search.asked_with(question))


def sought(text: str) -> search.Sought:
    """`text`, as a search asks with it, with the fake model's vector of it."""
    return search.Sought(text, vector_of(text))


def asked_for(question: str) -> search.Sought:
    """What a search asks with of `question`, with its vector, as a turn asks it."""
    return sought(search.asked_with(question))


def places(found: Sequence[Found]) -> list[Place]:
    """The passages found, by their documents and positions, in their order."""
    return [(passage.document_id, passage.position) for passage in found]


CARE = (
    ("Saddle", "The saddle clamp takes five newton metres."),
    ("Chain", "Oil the chain every month with a dry lubricant."),
    ("Tyres", "Pump the tyres to four bar before a long ride."),
)
"""A handbook's three sections, a passage each under its heading."""


# --- What a search asks with ---------------------------------------------------------------


def test_a_search_asks_with_what_is_embedded_of_the_question_without_its_white_space() -> None:
    """A question that begins with 2,000 spaces is asked with its words: cut first, it
    would be white space alone, which the model that embeds refuses."""
    question = " " * 2_000 + "How often do I oil the chain?\n\n"

    written_out = "fit the 1⁄2 turn"  # noqa: RUF001 - NFKC's fraction slash

    assert search.asked_with(question) == "How often do I oil the chain?"
    assert search.asked_with("ﬁt the ½ turn") == as_embedded("ﬁt the ½ turn") == written_out


def test_a_second_text_is_the_question_then_each_before_it_in_the_order_given() -> None:
    """A blank line between each two, each one's white space at its ends taken away, and
    one that has no words then left out: the questions before come newest first, as the
    turn's look reads them."""
    second = search.asked_after(
        "  And its brakes? \n",
        ["\tTell me about the Kestrel.  ", " \n ", "", "Which bikes are there?\n"],
    )

    assert second == "And its brakes?\n\nTell me about the Kestrel.\n\nWhich bikes are there?"


def test_there_is_no_second_text_without_words_before_or_for_a_question_at_the_cut() -> None:
    """None before, none with words, or a question that fills the bound by itself, or
    leaves room for no more than the blank line after it: the second text would be the
    question's own again. One character of room, and there is one."""
    kestrel = ["Tell me about the Kestrel."]
    filling = "spoke " * 400
    a_line_short = "a" * (EMBEDDED_AT_MOST - 1)
    a_letter_short = "a" * (EMBEDDED_AT_MOST - 3)

    assert EMBEDDED_AT_MOST == 1_600
    assert search.asked_after("And its brakes?", []) is None
    assert search.asked_after("And its brakes?", ["", " \n\t"]) is None
    assert search.asked_after(filling, kestrel) is None
    assert search.asked_after(a_line_short, kestrel) is None
    assert search.asked_after(a_letter_short, kestrel) == f"{a_letter_short}\n\nT"


def test_a_second_text_is_written_out_as_nfkc_and_cut_at_the_bound_as_a_question_is() -> None:
    """What is embedded of it, by the one function, so that the question comes first and
    the cut takes the end of what was asked before."""
    before = "Tell me about the Kestrel. " * 100
    written_out = "fit the 1⁄2 turn?"  # noqa: RUF001 - NFKC's fraction slash

    second = search.asked_after("ﬁt the ½ turn?", [before])

    assert second == as_embedded(f"ﬁt the ½ turn?\n\n{before.strip()}")
    assert second is not None
    assert len(second) == EMBEDDED_AT_MOST
    assert second.startswith(f"{written_out}\n\nTell me about the Kestrel. Tell me")


# --- By vectors ----------------------------------------------------------------------------


async def test_the_passage_nearest_the_questions_vector_comes_first(db: AsyncSession) -> None:
    handbook = await a_document(db, await an_account(db), *CARE)

    found = await search.by_vectors(db, [handbook], vector_for("How often do I oil the chain?"))

    assert found[0] == (handbook, 1)
    assert sorted(found) == [(handbook, 0), (handbook, 1), (handbook, 2)]


async def test_the_passages_of_documents_not_named_are_never_found(db: AsyncSession) -> None:
    """The question itself, word for word, in a document of the same account that isn't
    named: not found, by vectors nor by words."""
    me = await an_account(db)
    handbook = await a_document(db, me, *CARE)
    other = await a_document(db, me, (None, "How often do I oil the chain?"))

    by_vectors = await search.by_vectors(
        db, [handbook], vector_for("How often do I oil the chain?")
    )
    by_words = await search.by_words(db, [handbook], "How often do I oil the chain?")

    assert {document for document, _ in [*by_vectors, *by_words]} == {handbook}
    assert other not in {document for document, _ in [*by_vectors, *by_words]}


@pytest.mark.parametrize("state", ["waiting", "embedding", "failed"])
async def test_a_passage_whose_document_isnt_ready_is_never_found(
    db: AsyncSession, state: State
) -> None:
    """Named all the same: a document attached is `ready`, and never goes back, so the
    search guards rather than filters."""
    me = await an_account(db)
    handbook = await a_document(db, me, *CARE)
    unready = await a_document(db, me, (None, "How often do I oil the chain?"), state=state)
    question = "How often do I oil the chain?"

    found = await search.find(db, [handbook, unready], asked=asked_for(question))
    by_vectors = await search.by_vectors(db, [handbook, unready], vector_for(question))
    by_words = await search.by_words(db, [handbook, unready], question)

    assert unready not in {passage.document_id for passage in found}
    assert unready not in {document for document, _ in [*by_vectors, *by_words]}


async def test_each_ranking_gives_its_first_twenty(db: AsyncSession) -> None:
    handbook = await a_document(
        db, await an_account(db), *[(None, f"The chain of model {n}.") for n in range(25)]
    )

    by_vectors = await search.by_vectors(db, [handbook], vector_for("chain"))
    by_words = await search.by_words(db, [handbook], "chain")

    assert len(by_vectors) == len(by_words) == EACH_GIVES == 20


async def test_passages_equally_near_go_by_their_document_and_their_position(
    db: AsyncSession,
) -> None:
    """Two documents that say the same sentence twice each: four passages equally near
    the question, and of equal rank by its words. In the order of the documents' ids,
    then of the positions, whichever way round the documents are named: the same order
    every time."""
    me = await an_account(db)
    twice = ((None, "Oil the chain."), (None, "Oil the chain."))
    lower, higher = sorted([await a_document(db, me, *twice), await a_document(db, me, *twice)])
    in_order = [(lower, 0), (lower, 1), (higher, 0), (higher, 1)]

    by_vectors = await search.by_vectors(db, [higher, lower], vector_for("Oil the chain."))
    by_words = await search.by_words(db, [higher, lower], "Oil the chain.")

    assert by_vectors == in_order
    assert by_words == in_order


# --- By words ----------------------------------------------------------------------------


async def test_any_of_the_questions_words_finds_a_passage(db: AsyncSession) -> None:
    handbook = await a_document(
        db,
        await an_account(db),
        (None, "Ring the bell twice."),
        (None, "Velora Tern handlebar."),
        (None, "Nothing here matches."),
    )

    found = await search.by_words(db, [handbook], "Where is the bell of a Tern?")

    assert sorted(found) == [(handbook, 0), (handbook, 1)]


async def test_a_passage_with_more_of_the_words_is_ranked_first(db: AsyncSession) -> None:
    handbook = await a_document(
        db, await an_account(db), (None, "Ring a bell."), (None, "Ring the bell of the Tern.")
    )

    found = await search.by_words(db, [handbook], "The Tern's bell")

    assert found == [(handbook, 1), (handbook, 0)]


@pytest.mark.parametrize(
    ("question", "held"),
    [
        ("ISI ayarı", "Kabloda ısı kaybı olur."),
        ("istanbul", "Velora opens a shop in İstanbul."),
        ("ısı kaybı?", "ISI YALITIMI gerekmez."),
    ],
    ids=["ISI finds ısı", "istanbul finds İstanbul", "ısı finds ISI"],
)
async def test_turkish_letters_i_are_one_letter_in_a_questions_words(
    db: AsyncSession, question: str, held: str
) -> None:
    """The question's words are folded as a passage's are (`models.WORDS`). The third
    case is the one the question's own folding decides: Postgres makes a capital `I` an
    `i` by itself, and leaves a dotless `ı` in a question as it is, which no passage's
    words hold."""
    handbook = await a_document(db, await an_account(db), (None, "Nothing of it."), (None, held))

    assert await search.by_words(db, [handbook], question) == [(handbook, 1)]


async def test_a_hyphenated_word_finds_by_its_parts_too(db: AsyncSession) -> None:
    """`e-bike` is three words to Postgres, itself and its two parts, in a passage and
    in a question: any of them finds."""
    handbook = await a_document(
        db,
        await an_account(db),
        (None, "The bike is heavy."),
        (None, "An e-bike has a motor."),
        (None, "Nothing of it."),
    )

    assert sorted(await search.by_words(db, [handbook], "e-bike")) == [(handbook, 0), (handbook, 1)]


@pytest.mark.parametrize(
    ("question", "found"),
    [("Ⱥ" * 700, []), ("a" * 2_047, []), ("chain " + "a" * 5_000, [1])],
    ids=["a word that grows past the bound in lower case", "a word at the bound", "beside a word"],
)
async def test_a_word_too_long_for_a_query_is_left_out_and_fails_nothing(
    db: AsyncSession, question: str, found: list[int]
) -> None:
    """Postgres leaves a word of 2,047 bytes or more out of a query, with a notice that
    says nothing of it, one that only grows so long as it is made lower case among them:
    the question is searched by its other words, and nothing is raised."""
    handbook = await a_document(db, await an_account(db), *CARE)

    by_words = await search.by_words(db, [handbook], question)

    assert by_words == [(handbook, position) for position in found]


async def test_a_headings_word_finds_its_passage(db: AsyncSession) -> None:
    handbook = await a_document(
        db,
        await an_account(db),
        ("Saddle > Clamp", "Tighten it to five newton metres."),
        ("Chain", "Oil it monthly."),
    )

    assert await search.by_words(db, [handbook], "clamp?") == [(handbook, 0)]


@pytest.mark.parametrize(
    "question",
    ["?!", "", "  \n ", "&|!:*<>()\\'\"", "<-> & | !"],
    ids=["punctuation", "nothing", "white space", "the query's own signs", "operators"],
)
async def test_a_question_of_no_word_finds_by_vectors_alone(
    db: AsyncSession, question: str
) -> None:
    """Its query is empty, which finds nothing, and raises nothing."""
    handbook = await a_document(db, await an_account(db), *CARE)
    asked = search.asked_with(question)

    found = await search.find(db, [handbook], asked=sought(asked))

    assert await search.by_words(db, [handbook], asked) == []
    vectors = await search.by_vectors(db, [handbook], vector_of(asked))
    assert [(passage.document_id, passage.position) for passage in found] == vectors[:6]


SIGNS = st.sampled_from([*"\"'&|!:*<>()\\ -?,.\n", "<->", ":*", "&&", "||", "!!", "TR-204"])
"""What a query's own syntax is made of, among other things."""

ANY_QUESTION = st.lists(
    st.one_of(SIGNS, st.text(st.characters(codec="utf-8", exclude_characters="\x00"), max_size=8)),
    max_size=30,
).map("".join)
"""Any question, of the characters a body can carry: U+0000 is made U+FFFD where a
body comes in (`actio.api.body`)."""

NO_WORD = st.lists(st.sampled_from(list("\"'&|!:*<>()\\ ?,.\n")), max_size=40).map("".join)
"""A question of no word: signs and white space alone."""


async def _searched_by(
    open_session: async_sessionmaker[AsyncSession],
    documents: list[uuid.UUID],
    question: str,
    before: Sequence[str] = (),
) -> tuple[list[Found], list[list[Place]]]:
    """A search for `question`, after the questions `before`, newest first, and each of
    its rankings, by vectors and by words for each text it asks with, in a transaction
    rolled back."""
    asked = sought(search.asked_with(question))
    second = search.asked_after(question, before)
    after = None if second is None else sought(second)
    async with open_session() as db:
        found = await search.find(db, documents, asked=asked, after=after)
        rankings: list[list[Place]] = []
        for each in (asked, after):
            if each is not None:
                rankings.append(await search.by_vectors(db, documents, each.vector))
                rankings.append(await search.by_words(db, documents, each.text))
        await db.rollback()
    return found, rankings


def test_a_search_never_raises_and_a_question_of_no_word_finds_by_vectors_alone(
    migrated: str,
) -> None:
    """Over any question, quotes, `&`, `|`, `!`, `:`, `*`, `<`, `>`, parentheses and
    backslashes among its characters, after any question before it, which makes a
    second text of any of them: Postgres makes the words, never the query's own
    operators of them."""
    with asyncio.Runner() as runner:
        engine = create_engine(migrated)
        open_session = create_session_factory(engine)

        async def documents() -> list[uuid.UUID]:
            async with open_session() as db:
                me = await an_account(db)
                return [
                    await a_document(db, me, *CARE),
                    await a_document(db, me, (None, "TR-204 & the bell's | ring (twice)!")),
                ]

        try:
            searched = runner.run(documents())

            @settings(deadline=None)  # an example is a few round trips to a server
            @given(question=ANY_QUESTION, before=ANY_QUESTION)
            def any_question(question: str, before: str) -> None:
                found, rankings = runner.run(
                    _searched_by(open_session, searched, question, [before])
                )
                assert 0 < len(found) <= SHOWN_AT_MOST
                assert set(places(found)) <= {place for ranking in rankings for place in ranking}

            @settings(deadline=None)
            @given(question=NO_WORD)
            def no_word(question: str) -> None:
                found, [by_vectors, by_words] = runner.run(
                    _searched_by(open_session, searched, question)
                )
                assert by_words == []
                assert places(found) == by_vectors[:SHOWN_AT_MOST]

            any_question()
            no_word()
        finally:
            runner.run(engine.dispose())


# --- The fusion, as a pure function -------------------------------------------------------

A, B, C, D = ((uuid.UUID(int=1), n) for n in range(4))


def test_a_passage_both_rankings_hold_comes_before_those_one_alone_holds() -> None:
    """B, second in both, scores 2/62, before A and C, first in one each, 1/61."""
    assert fused([A, B], [C, B]) == [B, A, C]


def test_equal_scores_go_by_the_better_place_by_vectors_then_by_passage() -> None:
    """A first by vectors alone and C first by words alone score 1/61 each, and the one
    the vectors hold comes first; A and B, first and second in each but the other way
    round, score the same, and the one better by vectors comes first. Of four in each,
    the other way round, the first and the last score 1/61 + 1/64, more than the middle
    two's 1/62 + 1/63: each pair by its place by vectors. The same order every time."""
    assert fused([A], [C]) == [A, C]
    assert fused([A, B], [B, A]) == [A, B]
    assert fused([B, A], [A, B]) == [B, A]
    assert fused([D, C, B, A], [A, B, C, D]) == fused([D, C, B, A], [A, B, C, D]) == [D, A, C, B]


def test_the_score_is_the_sum_of_a_reciprocal_of_each_place() -> None:
    """A, first by vectors and third by words, 1/61 + 1/63, before B, second in both,
    1/62 + 1/62: by the sum, not by the better place."""
    assert RRF_K == 60
    assert fused([A, B], [C, B, A]) == [A, B, C]


def test_a_place_counts_from_1() -> None:
    """One passage first by vectors and twentieth by words scores 1/61 + 1/80; another,
    fifth and fourteenth, 1/65 + 1/74, a little more, and comes first. Counted from 0,
    1/60 + 1/79 against 1/64 + 1/73, it would come second."""
    others = [(uuid.UUID(int=4), n) for n in range(40)]
    apart, level = (uuid.UUID(int=5), 0), (uuid.UUID(int=5), 1)
    by_vectors = [apart, *others[:3], level, *others[3:18]]
    by_words = [*others[20:33], level, *others[33:38], apart]

    assert (by_vectors.index(apart), by_words.index(apart)) == (0, 19)
    assert (by_vectors.index(level), by_words.index(level)) == (4, 13)
    assert fused(by_vectors, by_words)[:2] == [level, apart]


def test_six_at_the_most_the_first_three_of_each_when_they_disagree_entirely() -> None:
    by_vectors = [(uuid.UUID(int=2), n) for n in range(20)]
    by_words = [(uuid.UUID(int=3), n) for n in range(20)]

    assert SHOWN_AT_MOST == 6
    assert fused(by_vectors, by_words) == [
        by_vectors[0],
        by_words[0],
        by_vectors[1],
        by_words[1],
        by_vectors[2],
        by_words[2],
    ]


def test_fewer_when_fewer_are_found() -> None:
    assert fused([A, B], []) == [A, B]
    assert fused([], [C]) == [C]
    assert fused([], []) == []


def test_four_rankings_are_fused_by_the_sum_over_all_four() -> None:
    """A question's two rankings and its second text's two, each weighed alike. C,
    second in all four, 4/62, before A and B, first in two each, 2/61. A and B, first and
    second in the question's two the other way round, score the same there: the third
    ranking, or the fourth, that holds A as well puts it first, a passage three rankings
    hold before one two hold at the same places, though B is the better by the question's
    vectors."""
    assert fused([A, C], [A, C], [B, C], [B, C]) == [C, A, B]
    assert fused([B, A], [A, B], [A], []) == [A, B]
    assert fused([B, A], [A, B], [], [A]) == [A, B]
    assert fused([B, A], [A, B]) == [B, A]


def test_equal_scores_of_four_rankings_go_by_each_ranking_in_turn() -> None:
    """The better place by the question's vectors, then by its words, then by the second
    text's vectors, then by its words, a passage a ranking doesn't hold counting as one
    place past that ranking's last. B and A, first and second in two rankings the other
    way round, score the same: the first of the two in that order decides, and puts B,
    the later passage, first."""
    assert fused([B, A], [], [A, B], []) == [B, A]
    assert fused([], [B, A], [A, B], []) == [B, A]
    assert fused([], [B, A], [], [A, B]) == [B, A]
    assert fused([], [], [B, A], [A, B]) == [B, A]
    # B held by the question's vectors, A not: one place past their last.
    assert fused([B], [A], [A], [B]) == [B, A]


def test_six_at_the_most_of_four_rankings_the_first_of_each_then_the_second_in_turn() -> None:
    """Four rankings that disagree entirely: the first of each, all 1/61, in the order of
    the rankings, then the second of the first two."""
    rankings = [[(uuid.UUID(int=6 + ranking), n) for n in range(20)] for ranking in range(4)]
    first_vectors, first_words, then_vectors, then_words = rankings

    assert fused(*rankings) == [
        first_vectors[0],
        first_words[0],
        then_vectors[0],
        then_words[0],
        first_vectors[1],
        first_words[1],
    ]


# --- A question that follows others -------------------------------------------------------

ABOUT_THE_KESTREL = "Tell me about the Kestrel."
"""A question that names what it is about."""
WHEN_ARE_BRAKES_CHANGED = "When do the brake pads need changing?"
"""The question after it, which doesn't name the Kestrel, and shares no word with its
section."""
SECTIONS = (
    ("Tern", "Tern brake pads need changing when worn to a millimetre."),
    ("Osprey", "Osprey brake pads need changing when they squeal."),
    ("Merlin", "Merlin brake pads need changing when the wear line shows."),
    ("Harrier", "Harrier brake pads need changing when braking feels soft."),
    ("Falcon", "Falcon brake pads need changing when their grooves are gone."),
    ("Kestrel", "Kestrel: fit new blocks every spring."),
    ("Warranty", "Frames are covered for five years."),
    ("Delivery", "Bikes ship within a week of an order."),
    ("Colours", "Each model comes in red, green or grey."),
)
"""A handbook of nine sections, a passage each under its heading: five models' brakes,
in the words of `WHEN_ARE_BRAKES_CHANGED`; the Kestrel's, in none of them, which only
`ABOUT_THE_KESTREL` names; and three about none of it, which share no word with either
question. By the fake's vectors the three are each nearer the follow-up than the
Kestrel's is: so the follow-up's own two rankings show the five and the nearest of the
three, and leave the Kestrel's out."""
THE_KESTRELS = 5
"""The position of the Kestrel's section in `SECTIONS`."""


async def test_a_passage_only_the_second_text_finds_is_among_the_six(db: AsyncSession) -> None:
    """The follow-up asked after the question that names its subject: its second text
    finds the Kestrel's section by its name, by vectors and by words, and the six hold
    it, beside the five that share the follow-up's words. The control: the question
    alone shows the five and one of the three about none of it."""
    handbook = await a_document(db, await an_account(db), *SECTIONS)
    second = search.asked_after(WHEN_ARE_BRAKES_CHANGED, [ABOUT_THE_KESTREL])
    assert second == f"{WHEN_ARE_BRAKES_CHANGED}\n\n{ABOUT_THE_KESTREL}"

    alone = await search.find(db, [handbook], asked=asked_for(WHEN_ARE_BRAKES_CHANGED))
    with_it = await search.find(
        db, [handbook], asked=asked_for(WHEN_ARE_BRAKES_CHANGED), after=sought(second)
    )

    the_five = {(handbook, position) for position in range(5)}
    assert len(alone) == len(with_it) == SHOWN_AT_MOST
    assert (handbook, THE_KESTRELS) not in places(alone)
    assert set(places(alone)) > the_five
    assert set(places(with_it)) == {*the_five, (handbook, THE_KESTRELS)}


async def test_the_second_text_is_ranked_by_its_words_too(db: AsyncSession) -> None:
    """The search's six are the four rankings fused, the second text's words the last of
    them: without that one, the Kestrel's section, which the second text's words find,
    is seventh, after the nearest of the three that only vectors find."""
    handbook = await a_document(db, await an_account(db), *SECTIONS)
    asked = asked_for(WHEN_ARE_BRAKES_CHANGED)
    second = search.asked_after(WHEN_ARE_BRAKES_CHANGED, [ABOUT_THE_KESTREL])
    assert second is not None
    after = sought(second)

    found = await search.find(db, [handbook], asked=asked, after=after)
    the_other_three = [
        await search.by_vectors(db, [handbook], asked.vector),
        await search.by_words(db, [handbook], asked.text),
        await search.by_vectors(db, [handbook], after.vector),
    ]
    by_its_words = await search.by_words(db, [handbook], after.text)

    kestrels = (handbook, THE_KESTRELS)
    assert kestrels in by_its_words
    assert places(found) == fused(*the_other_three, by_its_words)
    assert kestrels in places(found)
    assert kestrels not in fused(*the_other_three)


async def test_each_text_is_ranked_by_its_own_vector_and_the_questions_rankings_come_first(
    db: AsyncSession,
) -> None:
    """Three passages, and two texts of a word none of them holds, so that the vectors
    alone rank: the question's puts the passages one way round, the second text's the
    other. The first and the last then score alike, 1/61 + 1/63, a little more than the
    middle one's 2/62, and of the two the question's vectors put their own nearest
    first. Were the second text ranked by the question's vector again, the middle one
    would come second; were its rankings fused before the question's, the last would
    come first."""
    shades = await a_document(
        db,
        await an_account(db),
        (None, "Red red red green."),
        (None, "Red and green."),
        (None, "Green green green red."),
    )
    asked = search.Sought("zzz", vector_of("red"))
    after = search.Sought("zzz", vector_of("green"))
    first, middle, last = ((shades, position) for position in range(3))

    assert await search.by_vectors(db, [shades], asked.vector) == [first, middle, last]
    assert await search.by_vectors(db, [shades], after.vector) == [last, middle, first]
    assert await search.by_words(db, [shades], "zzz") == []
    found = await search.find(db, [shades], asked=asked, after=after)

    assert places(found) == [first, last, middle]


# --- What a search reads ------------------------------------------------------------------


async def test_a_passage_found_says_where_it_is_from_and_the_search_is_three_statements(
    db: AsyncSession,
) -> None:
    """Of two documents, a PDF's passage with its page and its heading, and a text's
    without: neither column a passage's vector or words is read, and the search is the
    two rankings and one read of the passages found, never one a passage; with a second
    text, its two rankings more, five statements."""
    me = await an_account(db)
    manual = await a_document(
        db,
        me,
        ("Velora UR-632 > Chain care", "Oil the chain every month."),
        (None, "The saddle clamp takes five newton metres."),
        name="manual.pdf",
        kind="pdf",
        pages=[3, 4],
    )
    notes = await a_document(
        db, me, *[(None, f"Ring the bell {n} times.") for n in range(10)], name="notes.md"
    )
    said: list[str] = []

    def noted(*args: Any) -> None:
        said.append(args[2])  # the statement

    question = "How often do I oil the chain?"
    second = search.asked_after(question, ["Which saddle clamp is it?"])
    assert second is not None
    engine = db.bind.sync_engine  # type: ignore[union-attr]
    event.listen(engine, "before_cursor_execute", noted)
    try:
        found = await search.find(db, [manual, notes], asked=asked_for(question))
        alone = list(said)
        said.clear()
        await search.find(db, [manual, notes], asked=asked_for(question), after=sought(second))
    finally:
        event.remove(engine, "before_cursor_execute", noted)

    assert found[0] == Found(
        document_id=manual,
        name="manual.pdf",
        kind="pdf",
        position=0,
        page=3,
        heading="Velora UR-632 > Chain care",
        text="Oil the chain every month.",
    )
    assert len(found) == SHOWN_AT_MOST
    assert {(passage.document_id, passage.page, passage.heading) for passage in found[1:]} >= {
        (notes, None, None)
    }
    assert (len(alone), len(said)) == (3, 5)
    for statement in [*alone, *said]:
        selected = re.split(r"\sFROM\s", statement, maxsplit=1)[0]
        assert selected.startswith("SELECT ")
        assert "embedding" not in selected
        assert "words" not in selected


async def test_no_documents_are_searched_by_no_statement(db: AsyncSession) -> None:
    assert await search.find(db, [], asked=sought("chain"), after=sought("chain\n\nbell")) == []
    assert await search.passages_in(db, []) == 0


async def test_the_passages_of_documents_are_counted_together(db: AsyncSession) -> None:
    me = await an_account(db)
    one = await a_document(db, me, *CARE)
    two = await a_document(db, me, (None, "Ring the bell."))
    await a_document(db, me, (None, "Not counted."))

    assert await search.passages_in(db, [one, two]) == 4
