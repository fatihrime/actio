"""The passages of some documents that a question is about (ADR 0058): ranked twice, by
their vectors and by their words, and the two rankings fused.

This module knows nothing of conversations: a search is given the ids of the documents
to search, which a turn finds attached on its branch (`actio.chat.attachments`), what
it asks with (`asked_with`), and the vector of that, which its caller had the model that
embeds texts make, holding no database connection meanwhile.

- **By vectors** (`by_vectors`): every passage of the documents compared with the
  question's vector, exactly, with no index, nearest first: about 10 ms a thousand
  passages (ADR 0057).
- **By words** (`by_words`): the passages that hold any of the question's words, as
  Postgres makes them with the folding of a passage's own (`models.WORDS`), by
  `ts_rank`, highest first.
- **Fused** (`fused`): by reciprocal rank fusion, the first `SHOWN_AT_MOST` of the two.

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
A question of 250 different words took 475 ms among 10,000 (ADR 0058, "Measured")."""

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


def asked_with(question: str) -> str:
    """What a search asks with, for both rankings: what is embedded of the question's
    text (`embedding.as_embedded`), its white space at either end taken away first. A
    question that began with 1,600 spaces would be embedded as white space alone, which
    the model that embeds refuses, and cut before its first word."""
    return embedding.as_embedded(question.strip())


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
    asked: str,
    vector: Sequence[float],
) -> list[Found]:
    """The passages of the documents `document_ids` a question is about, `SHOWN_AT_MOST`
    at the most, best first: ranked by `vector`, the vector of `asked`, and by the words
    of `asked`, what the search asks with (`asked_with`), and the rankings fused. Three
    statements at the most: the two rankings, and the read of the passages found."""
    if not document_ids:
        return []
    shown = fused(
        await by_vectors(db, document_ids, vector), await by_words(db, document_ids, asked)
    )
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


def fused(by_vectors: Sequence[Place], by_words: Sequence[Place]) -> list[Place]:
    """The two rankings fused, by reciprocal rank fusion, `SHOWN_AT_MOST` at the most: a
    passage's score is the sum, over the rankings that hold it, of `1 / (RRF_K + place)`,
    its place there from 1. Highest score first, then the better place by vectors, a
    passage the vectors hold before one they don't, then by document and position: the
    same order every time. The scores are fractions, kept exact, so that two equal ones
    are equal."""
    scores: dict[Place, Fraction] = {}
    for ranking in (by_vectors, by_words):
        for place, passage in enumerate(ranking, start=1):
            scores[passage] = scores.get(passage, Fraction(0)) + Fraction(1, RRF_K + place)
    by_vectors_at = {passage: place for place, passage in enumerate(by_vectors, start=1)}
    unplaced = len(by_vectors) + 1
    ordered = sorted(
        scores,
        key=lambda passage: (
            -scores[passage],
            by_vectors_at.get(passage, unplaced),
            passage,
        ),
    )
    return ordered[:SHOWN_AT_MOST]
