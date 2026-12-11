"""The passages of some documents that a question is about (ADR 0058): ranked by their
vectors and by their words, and the rankings fused.

This module knows nothing of conversations: a search is given the ids of the documents
to search, which a turn finds attached on its branch (`actio.chat.attachments`), what
it asks with, each text with the vector its caller had the model that embeds texts make
of it, holding no database connection meanwhile (`Sought`): the question (`asked_with`),
and for a question that follows others on its branch, a second text, the question and
then the questions before it, which its caller hands it (`asked_after`; ADR 0058,
revision "a question that follows others is searched with them too").

- **By vectors** (`by_vectors`): every passage of the documents compared with a text's
  vector, exactly, with no index, nearest first: about 10 ms a thousand passages (ADR
  0057).
- **By words** (`by_words`): the passages that hold any of a text's words, as Postgres
  makes them with the folding of a passage's own (`models.WORDS`), by `ts_rank`,
  highest first.
- **Fused** (`fused`): each text's two rankings, two or four in all, by reciprocal rank
  fusion, the first `SHOWN_AT_MOST`.

Only the passages of `ready` documents are found. Neither a passage's vector nor its
words are ever loaded: the columns read are named. These functions never commit.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

from sqlalchemy import ColumnElement, Float, Text, bindparam, cast, func, literal_column, select
from sqlalchemy import tuple_ as row_of
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession

from actio.knowledge import embedding
from actio.knowledge.models import Document, Kind, Passage

PASSAGES_AT_MOST = 20_000
"""The most passages one answer is searched among: those of every document attached on
a turn's branch, counted where a question brings a document (`passages_in`). On the
development machine an ordinary question was ranked by its words among 20,000 passages
of two documents, beside other documents' passages, in 164 ms, and a vector is compared
with 10 ms a thousand passages (ADR 0057): about 0.4 s for a turn's search at the bound.
A question of 250 different words took 475 ms among 10,000 (ADR 0058, "Measured"). A
question that follows others is ranked twice, the second time with a longer text, which
was not timed (ADR 0058, revision "a question that follows others is searched with them
too")."""

EACH_GIVES = 20
"""How many passages each ranking gives the fusion: its first."""

RRF_K = 60
"""Reciprocal rank fusion's constant: a passage scores `1 / (RRF_K + place)` in each
ranking that holds it, its place from 1, so that a passage near the top of both comes
before one at the very top of one alone."""

SHOWN_AT_MOST = 6
"""How many passages a search finds at the most, and a model is shown: the first three
of each ranking when the two disagree entirely. Six passages of full length, with the
instructions and a short question, were 1,775 to 2,251 tokens by the shipped model's
server's count (ADR 0058, "Measured")."""

type Place = tuple[uuid.UUID, int]
"""A passage, by its document's id and its position there."""


@dataclass(frozen=True, slots=True)
class Found:
    """A passage a search found, with where it is from: its document's id, name and kind,
    its position there, the page of a PDF it begins on, the path of the headings above
    it, and its text, as they are stored."""

    document_id: uuid.UUID
    name: str
    kind: Kind
    position: int
    page: int | None
    heading: str | None
    text: str


@dataclass(frozen=True, slots=True)
class Sought:
    """A text a search asks with, for both its rankings, and the vector the model that
    embeds texts made of it: the question's own (`asked_with`), or the question with
    those before it on its branch (`asked_after`)."""

    text: str
    vector: Sequence[float]


def asked_with(question: str) -> str:
    """What a search asks with, for both rankings: what is embedded of the question's
    text (`embedding.as_embedded`), its white space at either end taken away first. A
    question that began with 1,600 spaces would be embedded as white space alone, which
    the model that embeds refuses, and cut before its first word."""
    return embedding.as_embedded(question.strip())


def asked_after(question: str, before: Sequence[str]) -> str | None:
    """What a search asks with a second time, for a question that follows others on its
    branch, `before`, their words in the order given, newest first: the question's
    words, then each of theirs, a blank line between each two, and of that what is
    embedded (`embedding.as_embedded`), so that the question comes first and is never
    what the cut takes. Each with the white space at its ends taken away, and one that
    has no words then left out.

    `None`, and the search asks once, with the question alone, when there is none
    before, or none with words, and when the cut leaves nothing of theirs, as of a
    question that fills the bound by itself, whose second text would be its own again.

    A follow-up that doesn't name its subject, searched with its own words alone, had its
    section among the six shown 0.13 of the time on the probe's handbooks; searched with
    this too, 0.78 (ADR 0058, revision "a question that follows others is searched with
    them too")."""
    earlier = [said for said in (text.strip() for text in before) if said]
    if not earlier:
        return None
    second = embedding.as_embedded("\n\n".join([question.strip(), *earlier]))
    # The cut can leave nothing of the questions before, or only the blank line after
    # the question: what would be asked is the question's own text again.
    if second.rstrip() == asked_with(question).rstrip():
        return None
    return second


async def passages_in(db: AsyncSession, document_ids: Sequence[uuid.UUID]) -> int:
    """How many passages these documents have, together: one statement, by the passages'
    primary key, 8.8 ms for 20,000."""
    if not document_ids:
        return 0
    counted = await db.scalar(
        select(func.count()).select_from(Passage).where(Passage.document_id.in_(document_ids))
    )
    return counted or 0


async def find(
    db: AsyncSession,
    document_ids: Sequence[uuid.UUID],
    *,
    asked: Sought,
    after: Sought | None = None,
) -> list[Found]:
    """The passages of the documents `document_ids` a question is about, `SHOWN_AT_MOST`
    at the most, best first: ranked by the vector and by the words of `asked`, what the
    search asks with of the question (`asked_with`), and for a question that follows
    others, of `after` too, the question with those before it (`asked_after`), and the
    rankings fused in that order. Five statements at the most: two rankings a text, and
    the read of the passages found; three without `after`."""
    if not document_ids:
        return []
    rankings = [
        await by_vectors(db, document_ids, asked.vector),
        await by_words(db, document_ids, asked.text),
    ]
    if after is not None:
        rankings += [
            await by_vectors(db, document_ids, after.vector),
            await by_words(db, document_ids, after.text),
        ]
    shown = fused(*rankings)
    if not shown:
        return []
    read = await db.execute(
        select(
            Passage.document_id,
            Passage.position,
            Passage.page,
            Passage.heading,
            Passage.text,
            Document.name,
            Document.kind,
        )
        .join(Document, Document.id == Passage.document_id)
        .where(row_of(Passage.document_id, Passage.position).in_(shown))
    )
    by_place = {
        (document_id, position): Found(document_id, name, kind, position, page, heading, said)
        for document_id, position, page, heading, said, name, kind in read
    }
    # A document deleted since the rankings has none of its passages read.
    return [by_place[place] for place in shown if place in by_place]


async def by_vectors(
    db: AsyncSession, document_ids: Sequence[uuid.UUID], vector: Sequence[float]
) -> list[Place]:
    """The `EACH_GIVES` passages of `ready` documents among `document_ids` nearest
    `vector`, by cosine distance, then by document and position: exact, every passage
    compared, without an index."""
    distance = Passage.embedding.op("<=>", return_type=Float())(vector)
    found = await db.execute(
        select(Passage.document_id, Passage.position)
        .join(Document, Document.id == Passage.document_id)
        .where(Passage.document_id.in_(document_ids), Document.state == "ready")
        .order_by(distance, Passage.document_id, Passage.position)
        .limit(EACH_GIVES)
    )
    return [(document_id, position) for document_id, position in found]


async def by_words(db: AsyncSession, document_ids: Sequence[uuid.UUID], asked: str) -> list[Place]:
    """The `EACH_GIVES` passages of `ready` documents among `document_ids` that hold any
    of the words of `asked`, by `ts_rank` highest first, then by document and position.
    A text of no word makes an empty query, which finds nothing: none then."""
    query = _any_word_of(asked)
    found = await db.execute(
        select(Passage.document_id, Passage.position)
        .join(Document, Document.id == Passage.document_id)
        .where(
            Passage.document_id.in_(document_ids),
            Document.state == "ready",
            Passage.words.bool_op("@@")(query),
        )
        .order_by(
            func.ts_rank(Passage.words, query, type_=Float()).desc(),
            Passage.document_id,
            Passage.position,
        )
        .limit(EACH_GIVES)
    )
    return [(document_id, position) for document_id, position in found]


def _any_word_of(asked: str) -> ColumnElement[Any]:
    """Postgres's query for any of the words of `asked`, as it makes a passage's words
    (`models.WORDS`): Turkish's `İ`, `I` and `ı` folded to `i`, then the configuration
    `simple`, which stems none and drops none. `plainto_tsquery` makes the words, and
    asks for all of them, `&` between each two; written out and read back with `|` in
    the place of each `&`, it asks for any. Postgres makes the words, never code here,
    so that quotes, `&`, `|`, `!`, `:*`, `<->`, parentheses and backslashes in a question
    are words or nothing, as in a passage, and never the query's own operators. A text of
    no word, as `?!`, makes an empty query, which finds nothing; Postgres sends two
    notices of it, neither of which holds a word of the text. A word of 2,047 bytes or
    more it leaves out of the query, with a notice too, and never raises for one (ADR
    0058, "Measured")."""
    folded = func.translate(bindparam("asked", asked, type_=Text()), "İIı", "iii")
    every = func.plainto_tsquery(literal_column("'simple'::regconfig"), folded)
    return cast(func.replace(cast(every, Text()), " & ", " | "), TSQUERY())


def fused(*rankings: Sequence[Place]) -> list[Place]:
    """The rankings fused, by reciprocal rank fusion, `SHOWN_AT_MOST` at the most: a
    passage's score is the sum, over the rankings that hold it, of `1 / (RRF_K + place)`,
    its place there from 1, each ranking weighed alike. Highest score first; of equal
    scores, the better place in each ranking in turn, in the order given, a passage a
    ranking doesn't hold counting as one place past that ranking's last; then by document
    and position: the same order every time. The scores are fractions, kept exact, so
    that two equal ones are equal.

    A search gives them in this order (`find`): the question's by vectors and by words,
    then, for a question that follows others, the second text's by vectors and by words.
    Of two rankings, equal scores go by the place by vectors alone, as they always did:
    two passages that score alike never share a place there.

    Weighed alike so that a question that says what it asks about isn't made worse by
    what was asked before it: one that named its model after questions about another
    kept its section among the six 0.99 to 1.00 of the time, where with the second
    text's vectors counted twice it fell to 0.91 (ADR 0058, revision "a question that
    follows others is searched with them too")."""
    scores: dict[Place, Fraction] = {}
    placed: list[tuple[dict[Place, int], int]] = []
    for ranking in rankings:
        at: dict[Place, int] = {}
        for place, passage in enumerate(ranking, start=1):
            scores[passage] = scores.get(passage, Fraction(0)) + Fraction(1, RRF_K + place)
            at.setdefault(passage, place)
        placed.append((at, len(ranking) + 1))
    ordered = sorted(
        scores,
        key=lambda passage: (
            -scores[passage],
            *(at.get(passage, unplaced) for at, unplaced in placed),
            passage,
        ),
    )
    return ordered[:SHOWN_AT_MOST]
