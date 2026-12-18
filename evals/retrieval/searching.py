"""The product's search, asked as a turn's route asks it, on a database of the eval's
own.

**What a question is searched with** is the recipe of `actio.chat.starting._embedded`,
written again here with `actio.knowledge.search`, since that one embeds the texts as it
makes them, and the eval's vectors are recorded (`texts_of`): the question's own text,
`search.asked_with`, and for one with questions before it the second text,
`search.asked_after`, of the question and of those before it, newest first,
`actio.chat.turns.QUESTIONS_BEFORE` at the most. A test holds the two recipes alike.

**The database** holds one account, and each document of the knowledge base as a `ready`
row of `documents` with its passages, each with the vector recorded for what is embedded
of it (`actio.knowledge.embedding.as_embedded`), written straight in, as the API's tests
write a ready document: not through the upload, the queue or the worker's jobs. A
document's id is made of its path, never drawn, so that the search, which breaks ties by
document, orders the same every run.

**Every question is searched among all the documents together,** three ways, each cut to
the six a model is shown (`search.SHOWN_AT_MOST`): `both`, the product's search,
`search.find`; `vectors`, `search.fused` of `search.by_vectors` for each text's vector,
each ranking weighing `search.VECTORS_WEIGH`; `words`, `search.fused` of
`search.by_words` for each text, each weighing `search.WORDS_WEIGH`. Within one way every
ranking weighs the same, so that only the fusion's constant orders it.

**A vector shorter than a passage keeps** (`VECTOR_LENGTH`), as another model than the
shipped one may give, is padded with zeros where it is handed to the search, a passage's
and a question's alike (`padded`): zeros at the end change no cosine distance, by which
the search compares.
"""

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from evals.retrieval.content import Asked, Document, Kind, Question, Section
from sqlalchemy import insert

from actio.chat.turns import QUESTIONS_BEFORE
from actio.core.database import create_engine, create_session_factory
from actio.identity.models import User
from actio.knowledge import search
from actio.knowledge.embedding import as_embedded
from actio.knowledge.models import VECTOR_LENGTH
from actio.knowledge.models import Document as DocumentRow
from actio.knowledge.models import Passage as PassageRow

WAYS = ("both", "vectors", "words")
"""The ways a question is searched: `both` is the product's search."""
PRODUCT = "both"

NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://velora.example/actio/evals/retrieval")
"""What a document's id is made of, with its path."""
ACCOUNT_ID = uuid.uuid5(NAMESPACE, "account")
WRITTEN_AT = datetime(2026, 12, 12, tzinfo=UTC)
"""When the account was made, and the documents uploaded: a time of no account."""


@dataclass(frozen=True, slots=True)
class Case:
    """A question asked in one language."""

    question: Question
    language: str

    @property
    def asked(self) -> Asked:
        return self.question.asked[self.language]

    @property
    def kind(self) -> Kind:
        return self.question.kind


@dataclass(frozen=True, slots=True)
class Searched:
    """A case, and the sections of the passages each way found for it, best first."""

    case: Case
    found: Mapping[str, tuple[Section, ...]]


def cases_of(questions: Sequence[Question], languages: Sequence[str]) -> list[Case]:
    """Each question in each language, language by language, in the questions' order."""
    return [Case(question, language) for language in languages for question in questions]


def document_id(path: str) -> uuid.UUID:
    """A document's id, of its path: the same every run."""
    return uuid.uuid5(NAMESPACE, path)


def texts_of(asked: Asked) -> tuple[str, str | None]:
    """What a question is searched with, as a turn's route makes it: the question's own
    text, and the second text, of the question and the questions before it, newest
    first, `QUESTIONS_BEFORE` at the most, or `None` when there is none."""
    before = list(reversed(asked.before))[:QUESTIONS_BEFORE]
    return search.asked_with(asked.text), search.asked_after(asked.text, before)


def embedded_of(document: Document) -> list[str]:
    """What is embedded of each passage of a document, in its order."""
    return [as_embedded(passage.text, heading=passage.heading) for passage in document.passages]


def passage_texts(knowledge: Iterable[Document]) -> set[str]:
    """What is embedded of each passage of the knowledge base."""
    return {text for document in knowledge for text in embedded_of(document)}


def question_texts(cases: Iterable[Case]) -> set[str]:
    """What each case is searched with: its own text, and the second text of one that
    has questions before it."""
    texts: set[str] = set()
    for case in cases:
        own, second = texts_of(case.asked)
        texts.add(own)
        if second is not None:
            texts.add(second)
    return texts


def texts_asked(knowledge: Iterable[Document], cases: Iterable[Case]) -> set[str]:
    """Every text a run embeds: what is embedded of each passage, and what each case is
    searched with."""
    return passage_texts(knowledge) | question_texts(cases)


def padded(vector: Sequence[float]) -> list[float]:
    """A vector as the search is handed it: of `VECTOR_LENGTH` numbers, one of fewer with
    zeros after its own, which change no cosine distance. One of more can't be kept."""
    if len(vector) > VECTOR_LENGTH:
        raise ValueError(
            f"a vector of {len(vector)} numbers, where a passage keeps {VECTOR_LENGTH}"
        )
    return [*vector, *[0.0] * (VECTOR_LENGTH - len(vector))]


async def searched(
    database_url: str,
    knowledge: Sequence[Document],
    cases: Sequence[Case],
    vectors: Mapping[str, Sequence[float]],
) -> list[Searched]:
    """Each case searched three ways among all the documents of `knowledge`, written
    first into the migrated, empty database at `database_url`, with the vector of
    `vectors` for each text, which must hold each of `texts_asked`, padded to
    `VECTOR_LENGTH` (`padded`)."""
    engine = create_engine(database_url)
    try:
        async with create_session_factory(engine)() as db:
            db.add(
                User(
                    id=ACCOUNT_ID,
                    is_guest=False,
                    created_at=WRITTEN_AT,
                    email="retrieval-eval@velora.example",
                    password_hash="none: nobody logs in",  # noqa: S106 - no password
                )
            )
            sections: dict[search.Place, Section] = {}
            for document in knowledge:
                row_id = document_id(document.path)
                db.add(
                    DocumentRow(
                        id=row_id,
                        user_id=ACCOUNT_ID,
                        name=document.name,
                        kind="text",
                        byte_count=document.size,
                        uploaded_at=WRITTEN_AT,
                        state="ready",
                        failed_for=None,
                        tries=0,
                    )
                )
                await db.flush()
                await db.execute(
                    insert(PassageRow),
                    [
                        {
                            "document_id": row_id,
                            "position": passage.position,
                            "page": passage.page,
                            "heading": passage.heading,
                            "text": passage.text,
                            "embedding": padded(vectors[text]),
                        }
                        for passage, text in zip(
                            document.passages, embedded_of(document), strict=True
                        )
                    ],
                )
                for passage in document.passages:
                    sections[row_id, passage.position] = (document.path, passage.heading or "")
            await db.commit()
            ids = [document_id(document.path) for document in knowledge]
            found: list[Searched] = []
            for case in cases:
                own, second = texts_of(case.asked)
                asked = search.Sought(own, padded(vectors[own]))
                after = None if second is None else search.Sought(second, padded(vectors[second]))
                both = await search.find(db, ids, asked=asked, after=after)
                by_vectors = [await search.by_vectors(db, ids, asked.vector)]
                by_words = [await search.by_words(db, ids, asked.text)]
                if after is not None:
                    by_vectors.append(await search.by_vectors(db, ids, after.vector))
                    by_words.append(await search.by_words(db, ids, after.text))
                ways = {
                    "both": [(each.document_id, each.position) for each in both],
                    "vectors": search.fused(
                        *(search.Ranking(each, search.VECTORS_WEIGH) for each in by_vectors)
                    ),
                    "words": search.fused(
                        *(search.Ranking(each, search.WORDS_WEIGH) for each in by_words)
                    ),
                }
                found.append(
                    Searched(
                        case,
                        {way: tuple(sections[place] for place in ways[way]) for way in WAYS},
                    )
                )
            return found
    finally:
        await engine.dispose()
